"""Three families of models: what the writer returns, what the auditor returns, and the tailored
CV the panel receives (and the database stores). Field order of `WriteAnswer` is deliberate: the
model analyses the employer before it writes."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.config import Faithfulness
from app.cv.schemas import CvLayout
from app.matching.schemas import Out

ClaimKind = Literal["emphasis", "inference", "addition"]
Label = Literal["faithful", "emphasis", "inference", "addition", "violation"]
Use = Literal["tailored", "original"]


# -- what the writer returns ----------------------------------------------------------------
class TailorClaim(Out):
    kind: ClaimKind
    span: str  # the exact words of the text that go beyond the cited facts


class TailorKeyword(Out):
    term: str
    must: bool


class TailorEvidence(Out):
    term: str
    fact_ids: list[str] = []
    strength: Literal["demonstrated", "listed", "inferred", "unsupported"] = "unsupported"
    action: Literal["emphasize", "maintain", "compress", "omit"] = "maintain"


class TailorAnalysis(Out):
    company_summary: str
    values: list[str]
    tone: str
    target_title: str
    themes: list[str]
    keywords: list[TailorKeyword]
    evidence: list[TailorEvidence] = []
    positioning: str = ""


class WrittenBullet(BaseModel):
    text: str
    priority: int  # 5 = essential for this posting, 1 = first to drop
    supporting_fact_ids: list[str]
    original_emphasis: str = ""
    target_emphasis: str = ""
    transformation_reason: str = ""
    materially_improved: bool = False
    claims: list[TailorClaim] = []


class WrittenEntry(BaseModel):
    ref: str  # E1, P3...
    bullets: list[WrittenBullet]


class WrittenProfil(BaseModel):
    text: str
    supporting_fact_ids: list[str] = []
    claims: list[TailorClaim] = []


class TailorColumn(Out):
    label: str
    items: list[str]


class TailorSuggestion(Out):
    """Stretch level: something that would help, for the candidate to confirm. Never in the CV."""

    suggested_claim: str
    related_fact_ids: list[str] = []
    reason: str
    requires_candidate_confirmation: bool = True


class WriteAnswer(BaseModel):
    analysis: TailorAnalysis
    entries: list[WrittenEntry]
    profil: WrittenProfil
    skills: list[TailorColumn]
    suggestions: list[TailorSuggestion] = []


# -- what the auditor returns ---------------------------------------------------------------
class Verdict(BaseModel):
    key: str
    label: Label
    span: str = ""
    why: str = ""


class AuditAnswer(BaseModel):
    results: list[Verdict]


# -- the tailored CV --------------------------------------------------------------------------
class TailorFlag(Out):
    """A place where the kept text goes beyond the facts, as the auditor labelled it."""

    kind: ClaimKind
    span: str
    why: str = ""
    declared: bool = True  # the writer said so itself; False = the auditor found it


class TailorBullet(Out):
    id: str  # "E2.b1"
    facts: list[str]  # fact ids it was made from
    source_texts: list[str]
    original: str  # the wording used when the rewrite is not (the master's own if it has one)
    original_latex: str | None
    text: str  # the writer's rewrite
    use: Use
    included: bool
    priority: int
    flags: list[TailorFlag] = []
    problems: list[str] = []  # why the rewrite was not kept (then use is "original")
    reason: str = ""  # why the writer changed it
    improved: bool = False
    audited: bool = False

    @property
    def shown(self) -> str:
        return self.text if self.use == "tailored" else self.original


class TailorEntry(Out):
    id: str  # profile id
    ref: str
    kind: Literal["experience", "project"]
    title: str
    subtitle: str
    master_index: int | None  # position among the master's entries of this kind
    included: bool
    stack: list[str]  # a project's technologies, as the master prints them
    bullets: list[TailorBullet]


class TailorProfil(Out):
    original: str
    text: str | None = None
    use: Use = "original"
    flags: list[TailorFlag] = []
    problems: list[str] = []
    audited: bool = False


class TailorSkills(Out):
    original: list[TailorColumn]
    tailored: list[TailorColumn] | None = None
    use: Use = "original"
    flags: list[TailorFlag] = []
    problems: list[str] = []  # items dropped, or why the whole block was not kept
    audited: bool = False

    @property
    def columns(self) -> list[TailorColumn]:
        return self.tailored if self.use == "tailored" and self.tailored else self.original


class TailorKeywordHit(Out):
    term: str
    must: bool
    in_master: bool
    in_cv: bool


class TailorBody(Out):
    """Everything a draft stores."""

    level: Faithfulness
    language: str
    model: str
    analysis: TailorAnalysis
    keywords: list[TailorKeywordHit]
    entries: list[TailorEntry]
    profil: TailorProfil | None
    skills: TailorSkills | None
    suggestions: list[TailorSuggestion]
    layout: CvLayout
    notes: list[str]
    audited: bool  # False = no auditor call succeeded: the writer's own claims were used
    stats: dict[str, float]  # calls, tokens, ms, compiles


class TailorCv(TailorBody):
    id: int
    job_id: int
    profile_version: int
    stale: bool
    cost_usd: float | None
    created_at: datetime
    updated_at: datetime
    flag_counts: dict[str, int]  # emphasis / inference / addition kept on this CV


# -- the user's edits -------------------------------------------------------------------------
class TailorBulletEdit(BaseModel):
    id: str
    included: bool | None = None
    use: Use | None = None


class TailorEntryEdit(BaseModel):
    id: str
    included: bool | None = None
    bullets: list[TailorBulletEdit] = []


class TailorEdits(BaseModel):
    entries: list[TailorEntryEdit] = []
    profil: Use | None = None
    skills: Use | None = None
