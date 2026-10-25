from fastapi import Request

from app.ai.eden import AIError, EdenClient
from app.config import AIConfig, load_ai_config, settings

__all__ = ["AIError", "EdenClient", "build_client", "get_ai"]


def build_client() -> tuple[EdenClient | None, AIConfig | None, str | None]:
    """(client, config, reason-if-unavailable). Never raises: the rest of the app must keep working
    when the AI is not configured (jobs and profile need no AI)."""
    try:
        cfg = load_ai_config()
    except Exception as e:  # missing/invalid config.yaml
        return None, None, f"config.yaml problem: {type(e).__name__}: {str(e)[:200]}"
    if not settings.edenai_api_key:
        return None, cfg, "EDENAI_API_KEY is not set (server/.env)."
    return EdenClient(cfg, settings.edenai_api_key), cfg, None


def get_ai(request: Request) -> EdenClient:
    client = request.app.state.ai
    if client is None:
        raise AIError("not-configured", request.app.state.ai_reason or "AI is not configured.")
    return client
