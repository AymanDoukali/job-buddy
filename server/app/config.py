from pathlib import Path
from typing import Literal

import yaml
from pydantic import AliasChoices, BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = SERVER_DIR.parent


class AIConfig(BaseModel):
    """Models and limits, from config.yaml. The API key is NOT here (see Settings)."""

    base_url: str = "https://api.edenai.run/v3"
    chat_model: str
    embedding_model: str
    timeout_seconds: float = 60
    # Transport retries (429 / 5xx / connection errors), handled by the OpenAI SDK.
    max_retries: int = Field(default=2, ge=0, le=5)
    # How Instructor asks for structured output. "json" = JSON mode (verified with gpt-4o-mini);
    # "md_json" = JSON in a fenced block (models without JSON mode); "tools" = function calling.
    structured_mode: Literal["json", "md_json", "tools"] = "json"


class Settings(BaseSettings):
    # .env is looked up next to the server code, not in the current directory.
    model_config = SettingsConfigDict(
        env_prefix="JOB_BUDDY_", env_file=SERVER_DIR / ".env", extra="ignore"
    )

    host: str = "127.0.0.1"
    port: int = 8765
    data_dir: Path = REPO_DIR / "data"
    # Optional: pin the server to one extension ID. Empty = any chrome-extension:// origin
    # (the bearer token is still required).
    extension_id: str = ""
    config_path: Path = SERVER_DIR / "config.yaml"
    # The key keeps its natural name (EDENAI_API_KEY); the prefixed form also works.
    edenai_api_key: str = Field(
        default="", validation_alias=AliasChoices("EDENAI_API_KEY", "JOB_BUDDY_EDENAI_API_KEY")
    )

    @property
    def db_path(self) -> Path:
        return self.data_dir / "job_buddy.sqlite"

    @property
    def db_url(self) -> str:
        return f"sqlite:///{self.db_path.as_posix()}"

    @property
    def token_path(self) -> Path:
        return self.data_dir / "token.txt"


def load_ai_config(path: Path | None = None) -> AIConfig:
    raw = yaml.safe_load((path or settings.config_path).read_text(encoding="utf-8")) or {}
    return AIConfig.model_validate(raw.get("ai") or {})


settings = Settings()
