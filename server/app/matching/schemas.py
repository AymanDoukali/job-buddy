"""API shapes for matching. The extension's types are generated from these (npm run gen:api)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Verdict = Literal["strong", "good", "partial", "weak"]
PrefKey = Literal["location", "work_mode", "contract", "salary", "deal_breakers"]
# ok: compatible. mismatch: not compatible. unknown: the job does not say (or cannot be compared).
# n/a: you set no preference for it.
PrefStatus = Literal["ok", "mismatch", "unknown", "n/a"]


class Out(BaseModel):
    """Base of every response model: fields with defaults are still always sent, so the generated
    TypeScript types mark them required instead of optional."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Component(Out):
    """One ingredient of the base score. `weight` is the share it really got (0 if unavailable)."""

    key: Literal["similarity", "coverage", "rubric"]
    label: str
    score: int | None
    weight: float


class TopItem(Out):
    id: str
    label: str
    cosine: float


class Similarity(Out):
    score: int | None
    mean_top_cosine: float | None  # raw value, to tune the mapping to a score
    top_items: list[TopItem]


class SkillHit(Out):
    skill: str  # as written in the job
    via: Literal["skill-list", "text"]  # listed as a skill, or only mentioned in a bullet
    evidence_ids: list[str]


class Coverage(Out):
    score: int | None
    required_matched: list[SkillHit]
    required_missing: list[str]
    nice_matched: list[SkillHit]
    nice_missing: list[str]


class PrefCheck(Out):
    key: PrefKey
    status: PrefStatus
    detail: str
    penalty: int = 0  # points taken off the base score
    caps_score: bool = False  # a triggered deal-breaker caps the whole score


class Point(Out):
    text: str
    evidence_ids: list[str] = Field(default_factory=list)  # profile item ids, see MatchOut.evidence


class Rubric(Out):
    fit: int
    summary: str
    strengths: list[Point]
    gaps: list[Point]
    red_flags: list[str]
    dropped_ungrounded: int = 0  # strengths removed because they cited nothing in the profile


class Models(Out):
    chat: str
    embedding: str


class MatchOut(Out):
    job_id: int
    profile_version: int
    score: int
    verdict: Verdict
    base_score: int
    penalty: int
    capped: bool
    components: list[Component]
    similarity: Similarity
    coverage: Coverage
    preferences: list[PrefCheck]
    rubric: Rubric
    evidence: dict[str, str]  # profile item id -> readable label, for the ids cited above
    models: Models
    cost_usd: float | None
    created_at: datetime
    # True when the job or your profile changed since this was computed (recompute to refresh).
    stale: bool = False


class MatchSummary(Out):
    job_id: int
    score: int
    verdict: Verdict
    stale: bool
