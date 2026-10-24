import re
import secrets

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

_bearer = HTTPBearer(auto_error=False)
_EXTENSION_ORIGIN = re.compile(r"^chrome-extension://[a-p]{32}$")


def load_or_create_token() -> str:
    """Return the pairing token, generating it on first run."""
    path = settings.token_path
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        token = path.read_text(encoding="utf-8").strip()
        if token:
            return token
    token = secrets.token_urlsafe(32)
    path.write_text(token, encoding="utf-8")
    return token


def origin_allowed(origin: str | None) -> bool:
    """Requests with no Origin (curl, tests) pass; browser origins must be our extension."""
    if origin is None:
        return True
    if settings.extension_id:
        return origin == f"chrome-extension://{settings.extension_id}"
    return bool(_EXTENSION_ORIGIN.match(origin))


def require_token(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> None:
    if not origin_allowed(request.headers.get("origin")):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Origin not allowed")
    expected = request.app.state.token
    if creds is None or not secrets.compare_digest(creds.credentials, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing token")
