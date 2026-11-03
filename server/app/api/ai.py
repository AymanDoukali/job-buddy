import time

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.ai import AIError, EdenClient
from app.config import CV_ROLES
from app.security import require_token

router = APIRouter(prefix="/ai", tags=["ai"], dependencies=[Depends(require_token)])


class AIStatus(BaseModel):
    configured: bool
    reason: str | None = None
    base_url: str | None = None
    chat_model: str | None = None
    embedding_model: str | None = None


class PingPart(BaseModel):
    ok: bool
    model: str
    latency_ms: int | None = None
    detail: str  # what came back, or why it failed (never contains the key or any prompt)
    kind: str | None = None  # error kind when not ok: auth, rate-limit, network, ...
    source: str | None = None  # when not ok: "ai" (provider/model) or "server" (our setup)
    hint: str | None = None  # what to do about it
    role: str | None = None  # CV models only: which steps use it ("planner", "composer", "judge")


class PingOut(BaseModel):
    chat: PingPart
    embedding: PingPart
    # One check per distinct model used by CV tailoring (cv.default_model, cv.models), if any.
    cv: list[PingPart] = []


class _Pong(BaseModel):
    word: str


@router.get("/status", response_model=AIStatus)
def status(request: Request) -> AIStatus:
    """Which models are configured. Never returns the API key."""
    cfg = request.app.state.ai_config
    return AIStatus(
        configured=request.app.state.ai is not None,
        reason=request.app.state.ai_reason,
        base_url=cfg.base_url if cfg else None,
        chat_model=cfg.chat_model if cfg else None,
        embedding_model=cfg.embedding_model if cfg else None,
    )


@router.post("/ping", response_model=PingOut)
def ping(request: Request) -> PingOut:
    """Tiny real call to each model (one word in, one word out) to check the key and the models."""
    client: EdenClient | None = request.app.state.ai
    cfg = request.app.state.ai_config
    reason = request.app.state.ai_reason or "AI is not configured."
    if client is None or cfg is None:
        no = _failed("-", AIError("not-configured", reason))
        return PingOut(chat=no, embedding=no, cv=[])

    try:
        r = client.chat(
            [{"role": "user", "content": "Reply with the single word: pong"}], max_tokens=10
        )
        chat = PingPart(ok=True, model=r.model, latency_ms=r.latency_ms, detail=r.text.strip()[:40])
    except AIError as e:
        chat = _failed(cfg.chat_model, e)
    try:
        e = client.embed(["bonjour"])
        embedding = PingPart(
            ok=True,
            model=e.model,
            latency_ms=e.latency_ms,
            detail=f"{len(e.vectors[0])} dimensions",
        )
    except AIError as err:
        embedding = _failed(cfg.embedding_model, err)
    return PingOut(chat=chat, embedding=embedding, cv=_ping_cv_models(request, client))


def _ping_cv_models(request: Request, client: EdenClient) -> list[PingPart]:
    """A tiny structured call to each model set for CV tailoring. It confirms in one click that the
    id exists on Eden, accepts the temperature setting and can answer in the structured mode."""
    cfg = request.app.state.cv_config
    roles: dict[str, list[str]] = {}
    for role in CV_ROLES:
        if model := cfg.model_for(role):
            roles.setdefault(model, []).append(role)
    parts = []
    for model, names in roles.items():
        label = ", ".join(names)
        try:
            started = time.monotonic()
            parsed, _ = client.chat_json(
                [{"role": "user", "content": 'Answer with JSON: {"word": "pong"}'}],
                _Pong,
                model=model,
                retries=1,
                temperature=cfg.temperature,
                timeout=cfg.ai_timeout_seconds,
            )
            parts.append(
                PingPart(
                    ok=True,
                    model=model,
                    latency_ms=int((time.monotonic() - started) * 1000),
                    detail=f"structured answer: {parsed.word[:20]}",
                    role=label,
                )
            )
        except AIError as err:
            failed = _failed(model, err)
            failed.role = label
            parts.append(failed)
    return parts


def _failed(model: str, err: AIError) -> PingPart:
    """A failed check: who failed ("ai" = provider/model, "server" = our setup) and what to do."""
    return PingPart(
        ok=False,
        model=model,
        detail=err.message,
        kind=err.kind,
        source=err.source,
        hint=err.hint,
    )
