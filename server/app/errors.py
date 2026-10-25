"""One error shape for the whole API, with the right HTTP status for each kind of failure.

Every error response is
    {"detail": str, "error": kind, "source": "server" | "ai", "upstream_status": int | null,
     "retryable": bool, "hint": str | null}
`source` makes the origin explicit: "ai" means the AI provider or its models failed (key
rejected, rate limit, unreachable, provider error, unusable output); "server" means this API did
(pairing token, validation, not found, database, a bug, or the AI not being configured). So a
rejected pairing token (401, server/"unauthorized") can never be mistaken for a rejected Eden AI
key (502, ai/"auth"). Messages never include request data, prompts or model output.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.ai.eden import AIError
from app.cv.errors import CvError

log = logging.getLogger("app.errors")

# Upstream (Eden AI) problems are 5xx/429 from our point of view: the request itself was fine.
AI_STATUS = {
    "not-configured": 503,
    "auth": 502,
    "rate-limit": 429,
    "network": 504,
    "http": 502,
    "bad-response": 502,
}

CV_STATUS = {
    "no-master": 409,
    "master-unreadable": 409,
    "master-changed": 409,
    "photo-missing": 409,
    "no-latex": 503,
    "compile-failed": 500,
    "not-found": 404,
}

_HTTP_KIND = {
    400: "bad-request",
    401: "unauthorized",
    403: "forbidden",
    404: "not-found",
    409: "conflict",
}
_HTTP_HINT = {
    409: "Fill in your profile (Edit profile in the panel), then score the job again.",
    401: "Pair the extension again with the token from the server (data/token.txt).",
    403: "Requests must come from the Job Buddy extension.",
}


def error_response(
    status: int,
    detail: str,
    error: str,
    *,
    source: str = "server",
    upstream_status: int | None = None,
    retryable: bool = False,
    hint: str | None = None,
) -> JSONResponse:
    """`source` says who failed: "server" (this API) or "ai" (the AI provider or its models).
    `upstream_status` is the provider's own HTTP status, when it gave one: it is NOT our status."""
    return JSONResponse(
        status_code=status,
        content={
            "detail": detail,
            "error": error,
            "source": source,
            "upstream_status": upstream_status,
            "retryable": retryable,
            "hint": hint,
        },
    )


def _validation_summary(exc: RequestValidationError) -> str:
    """Field paths and messages only: FastAPI's default body echoes the offending input."""
    parts = []
    for err in exc.errors()[:5]:
        loc = ".".join(str(p) for p in err.get("loc", ()) if p != "body")
        msg = str(err.get("msg", "invalid"))
        parts.append(f"{loc}: {msg}" if loc else msg)
    return "; ".join(parts) or "Invalid request."


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AIError)
    async def _ai(_: Request, exc: AIError):
        return error_response(
            AI_STATUS[exc.kind],
            exc.message,
            exc.kind,
            source=exc.source,
            upstream_status=exc.status,
            retryable=exc.retryable,
            hint=exc.hint,
        )

    @app.exception_handler(CvError)
    async def _cv(_: Request, exc: CvError):
        return error_response(CV_STATUS[exc.kind], exc.message, exc.kind, hint=exc.hint)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException):
        kind = _HTTP_KIND.get(exc.status_code, "http")
        return error_response(
            exc.status_code, str(exc.detail), kind, hint=_HTTP_HINT.get(exc.status_code)
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError):
        return error_response(
            422, _validation_summary(exc), "validation", hint="Check the field values and lengths."
        )

    @app.exception_handler(OperationalError)
    async def _db_busy(request: Request, exc: OperationalError):
        log.error(
            "database error on %s %s: %s", request.method, request.url.path, type(exc).__name__
        )
        return error_response(
            503,
            "The database is busy.",
            "database-busy",
            retryable=True,
            hint="Try again in a moment.",
        )

    @app.exception_handler(SQLAlchemyError)
    async def _db(request: Request, exc: SQLAlchemyError):
        log.error(
            "database error on %s %s: %s", request.method, request.url.path, type(exc).__name__
        )
        return error_response(
            500, "Database error.", "database", hint="See the server log for details."
        )

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        # Log the type and route only: the message could contain user data.
        log.error("unhandled %s on %s %s", type(exc).__name__, request.method, request.url.path)
        return error_response(
            500, "Internal server error.", "internal", hint="See the server log for details."
        )
