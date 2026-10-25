from pathlib import Path
from typing import Literal

import yaml
from pydantic import AliasChoices, BaseModel, Field, model_validator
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


class MatchConfig(BaseModel):
    """Tunable parts of the matching score (config.yaml, section `match`)."""

    # Mean cosine of the job with your best profile items is mapped linearly from [low, high] to
    # 0-100. First-guess values; calibrate them from your own ratings: `python -m app.evaluate`.
    cosine_low: float = Field(default=0.30, ge=-1, le=1)
    cosine_high: float = Field(default=0.70, ge=-1, le=1)
    top_k: int = Field(default=3, ge=1, le=10)  # how many best-matching profile items are averaged

    @model_validator(mode="after")
    def _ordered(self) -> "MatchConfig":
        if self.cosine_low >= self.cosine_high:
            raise ValueError("match.cosine_low must be smaller than match.cosine_high")
        return self


class CvConfig(BaseModel):
    """CV tailoring (config.yaml, section `cv`)."""

    # The master CV (XeLaTeX). Relative paths are from the repository root.
    master_tex: Path = Path("data/raw/cv_master.tex")
    # Where the photo and other files the master includes live. Default: next to the master.
    assets_dir: Path | None = None
    # Full path of xelatex if it is not on PATH.
    xelatex: str | None = None
    timeout_seconds: float = Field(default=90, ge=10, le=600)
    max_projects: int = Field(default=5, ge=1, le=8)
    max_compiles: int = Field(default=12, ge=2, le=30)  # safety bound for the fit loop

    def master_path(self) -> Path:
        return self.master_tex if self.master_tex.is_absolute() else REPO_DIR / self.master_tex

    def assets_path(self) -> Path:
        if self.assets_dir is None:
            return self.master_path().parent
        return self.assets_dir if self.assets_dir.is_absolute() else REPO_DIR / self.assets_dir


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
    def cv_dir(self) -> Path:
        return self.data_dir / "cv"

    @property
    def master_dir(self) -> Path:
        """The master CV (and its photo) imported in the profile editor."""
        return self.data_dir / "cv_master"

    @property
    def token_path(self) -> Path:
        return self.data_dir / "token.txt"


def load_ai_config(path: Path | None = None) -> AIConfig:
    raw = yaml.safe_load((path or settings.config_path).read_text(encoding="utf-8")) or {}
    return AIConfig.model_validate(raw.get("ai") or {})


def load_match_config(path: Path | None = None) -> MatchConfig:
    raw = yaml.safe_load((path or settings.config_path).read_text(encoding="utf-8")) or {}
    return MatchConfig.model_validate(raw.get("match") or {})


def load_cv_config(path: Path | None = None) -> CvConfig:
    raw = yaml.safe_load((path or settings.config_path).read_text(encoding="utf-8")) or {}
    return CvConfig.model_validate(raw.get("cv") or {})


settings = Settings()
