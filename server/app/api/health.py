from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.security import require_token

router = APIRouter()


class Health(BaseModel):
    status: str
    version: str


@router.get("/health", response_model=Health)
def health() -> Health:
    """Unauthenticated liveness probe. Reveals nothing beyond 'the server is up'."""
    return Health(status="ok", version="0.1.0")


@router.get("/auth/check", response_model=Health, dependencies=[Depends(require_token)])
def auth_check() -> Health:
    """Authenticated probe used by the extension to confirm the pairing token."""
    return Health(status="ok", version="0.1.0")
