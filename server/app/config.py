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


CV_ROLES = (
    "brief",
    "strategist",
    "positioner",
    "writer",
    "editor",
    "judge",
    "composer",
    "reviewer",
)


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

    # Models of the AI steps (provider/model, as in `ai.chat_model`). A role without a model uses
    # `default_model`, and without that `ai.chat_model`. Roles, in pipeline order:
    #   brief       reads the posting (requirements with quotes, duties, proof expected, tone)
    #   strategist  decides the angle and which facts, projects and skills to put forward
    #   positioner  (pipeline v2) reads the posting AND plans the whole CV in one call; falls back
    #               to `strategist`, then to the default
    #   writer      writes the bullets of one experience or project (v2: all of them, the Profil
    #               and the Skills in one call)
    #   editor      (legacy) writes the Profil summary and the Skills block
    #   judge       checks the rewrites for faithfulness (v2: only the risky ones)
    #   composer    chooses bullets, wordings and projects within the measured layout
    #   reviewer    reads the finished CV like a recruiter and an ATS
    default_model: str | None = None
    models: dict[str, str] = Field(default_factory=dict)
    # Which tailoring pipeline `POST /jobs/{id}/cv` runs: "legacy" (brief, strategy, one writer
    # per entry, editor) or "v2" (one positioning call, one batched rewrite, risk-based judge).
    pipeline: Literal["legacy", "v2"] = "legacy"
    # The language of the tailored bullets, Profil and Skills: "master" = the master CV's own
    # language (default: no translation, so no figure or tool gets lost in it), "posting" = the
    # posting's language, or "fr" / "en" to force one.
    language: Literal["master", "posting", "fr", "en"] = "master"
    # v2: send EVERY changed rewrite to the judge (a few hundredths of a cent), not only the ones
    # a lexical risk score flags: a rewrite can distort meaning using only familiar words.
    judge_all: bool = True
    # Off = the reviewer only reports; it no longer rewrites bullets (its repairs made some worse).
    review_repairs: bool = True
    # Upper bound on the answer of the big v2 calls (positioning, batched rewrite), in tokens.
    max_output_tokens: int = Field(default=8000, ge=1000, le=32000)
    # How many writer calls run at once (one per experience or project).
    writer_parallelism: int = Field(default=4, ge=1, le=8)
    # None = not sent, so the provider's default applies (reasoning-class models reject others).
    temperature: float | None = Field(default=None, ge=0, le=2)
    ai_timeout_seconds: float = Field(
        default=180, ge=10, le=900
    )  # per call: strong models are slow
    # After the first composition, how many times the AI may correct it when it does not fit.
    max_repair_rounds: int = Field(default=2, ge=0, le=4)
    # Off = the knapsack solver chooses alone (no composer call).
    ai_compose: bool = True
    # Off = no reviewer call and no repair round after the CV is built.
    review: bool = True

    @model_validator(mode="after")
    def _known_roles(self) -> "CvConfig":
        unknown = sorted(set(self.models) - set(CV_ROLES))
        if unknown:
            raise ValueError(f"cv.models: unknown role(s) {unknown}; roles are {list(CV_ROLES)}")
        return self

    def model_for(self, role: str) -> str | None:
        """The model of an AI step; None = the client's default chat model."""
        model = self.models.get(role)
        if model is None and role == "positioner":
            model = self.models.get("strategist")  # the v2 call replaces brief + strategy
        return model or self.default_model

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


APPLY_ROLES = ("writer", "judge", "chooser")


class ApplyConfig(BaseModel):
    """Application-form answers written by the AI (config.yaml, section `apply`).

    Only open questions ("why this company?", cover letter) and unrecognised multiple-choice
    questions use the AI. Identity, preferences and sensitive questions never do."""

    # Models by role; a role without one uses `default_model`, and without that `ai.chat_model`.
    #   writer   drafts an answer from the profile's facts and the posting
    #   judge    checks the draft: nothing about the candidate that the facts do not say
    #   chooser  picks an option of a multiple-choice question, only with evidence from the profile
    default_model: str | None = None
    models: dict[str, str] = Field(default_factory=dict)
    # None = not sent, so the provider's default applies (reasoning-class models reject others).
    temperature: float | None = Field(default=None, ge=0, le=2)
    ai_timeout_seconds: float = Field(default=120, ge=10, le=900)
    # Longest answer to an open question without a limit of its own; letters get the larger one.
    max_answer_chars: int = Field(default=1200, ge=200, le=5000)
    max_letter_chars: int = Field(default=2200, ge=400, le=8000)

    @model_validator(mode="after")
    def _known_roles(self) -> "ApplyConfig":
        unknown = sorted(set(self.models) - set(APPLY_ROLES))
        if unknown:
            raise ValueError(
                f"apply.models: unknown role(s) {unknown}; roles are {list(APPLY_ROLES)}"
            )
        return self

    def model_for(self, role: str) -> str | None:
        return self.models.get(role) or self.default_model


def load_apply_config(path: Path | None = None) -> ApplyConfig:
    raw = yaml.safe_load((path or settings.config_path).read_text(encoding="utf-8")) or {}
    return ApplyConfig.model_validate(raw.get("apply") or {})


def load_cv_config(path: Path | None = None) -> CvConfig:
    raw = yaml.safe_load((path or settings.config_path).read_text(encoding="utf-8")) or {}
    return CvConfig.model_validate(raw.get("cv") or {})


Faithfulness = Literal["strict", "balanced", "bold", "stretch"]


class TailorConfig(BaseModel):
    """The new CV tailoring (config.yaml, section `tailor`). The master, LaTeX and project limit
    still come from `cv`."""

    # How far the writer may go beyond the profile's facts (see app/tailor/prompts/levels.md).
    faithfulness: Faithfulness = "balanced"
    # Models; None = `ai.chat_model`. A bigger model must EARN its cost (python -m app.cv_eval).
    model: str | None = None
    audit_model: str | None = None
    # Off = no fact-checking call: the writer's own claims decide what is kept.
    audit: bool = True
    temperature: float | None = Field(default=None, ge=0, le=2)  # None = not sent
    max_output_tokens: int = Field(default=8000, ge=1000, le=32000)
    timeout_seconds: float = Field(default=180, ge=10, le=900)


def load_tailor_config(path: Path | None = None) -> TailorConfig:
    raw = yaml.safe_load((path or settings.config_path).read_text(encoding="utf-8")) or {}
    return TailorConfig.model_validate(raw.get("tailor") or {})


settings = Settings()
