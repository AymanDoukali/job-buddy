from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.ai import AIError, EdenClient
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


class PingOut(BaseModel):
    chat: PingPart
    embedding: PingPart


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
        return PingOut(chat=no, embedding=no)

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
    return PingOut(chat=chat, embedding=embedding)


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
