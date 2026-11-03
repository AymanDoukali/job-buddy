"""API shapes for matching. The extension's types are generated from these (npm run gen:api)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Verdict = Literal["strong", "good", "partial", "weak"]
PrefKey = Literal["location", "work_mode", "contract", "salary", "deal_breakers"]
# ok: compatible.
# mismatch: a CONFIRMED incompatibility; the only status that costs points (or caps the score).
# uncertain: a possible incompatibility that could not be confirmed; shown, never penalised.
# unknown: the job does not say (or the values cannot be compared).
# n/a: you set no preference for it.
PrefStatus = Literal["ok", "mismatch", "uncertain", "unknown", "n/a"]
# Who decided: a deterministic rule on explicit data, the AI (with the posting quoted where it
# matters), or nobody (n/a, unknown).
Basis = Literal["rule", "ai", "none"]
# demonstrated: used in an experience/project. listed: only in a skills group.
# mentioned: only in the summary or education text.
SkillLevel = Literal["demonstrated", "listed", "mentioned"]


class Out(BaseModel):
    """Base of every response model: fields with defaults are still always sent, so the generated
    TypeScript types mark them required instead of optional."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class Component(Out):
    """One ingredient of the base score.

    `weight` is the share it really got; it differs from `default_weight` when another component
    was unavailable. `points` = weight x score, so the points of all components add up to the base.
    """

    key: Literal["similarity", "coverage", "rubric"]
    label: str
    description: str
    score: int | None
    default_weight: float
    weight: float  # 0 when unavailable
    points: float
    available: bool


class TopItem(Out):
    id: str
    label: str
    cosine: float


class Similarity(Out):
    """Semantic relevance: how close the posting is to your CV's wording and topics. This is not a
    match percentage: a high value only says the CV talks about the same things."""

    score: int | None
    mean_top_cosine: float | None  # the raw value the score comes from
    top_items: list[TopItem]
    bounds_low: float  # cosine that maps to 0
    bounds_high: float  # cosine that maps to 100
    saturated: Literal["low", "high"] | None  # raw value outside the bounds: the score is clamped


class SkillHit(Out):
    skill: str  # as written in the job
    level: SkillLevel
    evidence_ids: list[str]  # best evidence first
    snippet: str | None  # the sentence of your profile that shows it, when from text


class Coverage(Out):
    """How much of what the job asks for your profile documents. "Undocumented" means the profile
    does not say, not that you lack the skill."""

    score: int | None
    required_matched: list[SkillHit]
    required_undocumented: list[str]
    nice_matched: list[SkillHit]
    nice_undocumented: list[str]
    contradicted: list[str]  # the profile explicitly says you lack these (a confirmed lack)


class PrefCheck(Out):
    key: PrefKey
    status: PrefStatus
    detail: str
    penalty: int = 0  # points taken off the base score (only for a confirmed mismatch)
    caps_score: bool = False  # a confirmed deal-breaker caps the whole score
    basis: Basis = "none"
    evidence: str | None = None  # the excerpt of the posting that supports a mismatch


class Point(Out):
    text: str
    evidence_ids: list[str]  # profile item ids, see MatchOut.evidence
    quote: str | None = None  # excerpt of the cited profile text, checked against it


class Gap(Out):
    text: str
    requirement: str  # what the posting asks for
    # not_documented: the profile does not show it. confirmed: the profile shows the opposite
    # (a lower level, a different degree...) and evidence_ids point to it.
    status: Literal["not_documented", "confirmed"]
    severity: Literal["major", "minor"]
    evidence_ids: list[str]


class Dimension(Out):
    key: Literal["relevant_experience", "proficiency", "seniority", "transferability"]
    label: str
    score: int
    weight: float
    reason: str
    evidence_ids: list[str]
    grounded: bool  # False: it cited no real profile item, so its score was capped


class Rubric(Out):
    fit: int  # weighted mean of the dimensions
    summary: str
    dimensions: list[Dimension]
    strengths: list[Point]
    gaps: list[Gap]
    red_flags: list[str]
    dropped_ungrounded: int  # strengths removed: no real citation, or a quote not in the item


class ExperienceSummary(Out):
    """Total vs relevant experience (internships and work-study included)."""

    total_months: int
    relevant_months: int
    relevant_ids: list[str]  # experiences the AI judged relevant
    required_years: int | None  # what the posting asks for, if it says


class Models(Out):
    chat: str
    embedding: str
    # CV tailoring only: the model each AI step used, by role (empty on a match or an older draft).
    roles: dict[str, str] = Field(default_factory=dict)


class MatchOut(Out):
    job_id: int
    profile_version: int
    score: int
    verdict: Verdict
    base_score: int
    penalty: int
    capped: bool
    score_before_cap: int  # base - penalty, before a deal-breaker cap
    cap: int | None  # the ceiling a confirmed deal-breaker imposes, else None
    components: list[Component]
    weights_adjusted: bool  # effective weights differ from the defaults
    notes: list[str]  # plain-language remarks, e.g. which component was unavailable and why
    similarity: Similarity
    coverage: Coverage
    preferences: list[PrefCheck]
    rubric: Rubric
    experience: ExperienceSummary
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
