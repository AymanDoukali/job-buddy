"""The tailored CV as the panel sees it: entries, bullets, the checks each passed, the layout."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.matching.schemas import Models, Out

# unchanged: same words as the original. verified: reworded, and it passed every check.
# rejected: the rewrite failed a check, so the original wording is used (the rewrite is kept
# only so the user can see what was refused and why).
Verification = Literal["unchanged", "verified", "rejected"]
Use = Literal["tailored", "short", "original"]


class CvBullet(Out):
    id: str
    sources: list[str]  # fact ids it was made from
    source_texts: list[str]  # those facts, in plain text
    original: str  # the wording used if the rewrite is not (the first source, CV wording if any)
    original_latex: str | None  # the master's own LaTeX for it, when it is on the CV today
    tailored: str  # the AI's rewrite
    use: Use
    included: bool
    priority: int  # 5 = essential for this posting, 1 = first to go when space is short
    verification: Verification
    problems: list[str]
    judge: str | None  # the AI judge's reason when it refused the rewrite
    # A one-line version of the same bullet, offered to the layout when space is short. It is
    # checked exactly like the rewrite: None = there is none.
    short: str | None = None
    short_verification: Verification | None = None
    short_problems: list[str] = []

    @property
    def text(self) -> str:
        if self.use == "short" and self.short is not None:
            return self.short
        return self.tailored if self.use == "tailored" else self.original


class CvEntry(Out):
    id: str  # profile id
    ref: str
    kind: Literal["experience", "project"]
    title: str
    subtitle: str
    master_index: int | None  # position among the master's entries of this kind, if it has one
    included: bool
    stack: list[str]  # projects: technologies shown, most relevant first
    stack_original: list[str]
    bullets: list[CvBullet]


class CvSummary(Out):
    """The Profil paragraph: the master's own, a tailored one, and a shorter one for tight pages."""

    original: str
    tailored: str | None = None
    short: str | None = None
    use: Use
    verification: Verification  # of the tailored text
    problems: list[str] = []
    judge: str | None = None
    short_verification: Verification | None = None
    short_problems: list[str] = []

    def uses(self) -> list[str]:
        """The wordings the layout may choose from. A refused one is never offered."""
        out = ["original"]
        if self.tailored and self.verification == "verified":
            out.append("tailored")
        if self.short and self.short_verification == "verified":
            out.append("short")
        return out

    def text_for(self, use: str) -> str:
        return {"tailored": self.tailored, "short": self.short}.get(use) or self.original

    @property
    def text(self) -> str:
        return self.text_for(self.use)


class SkillColumn(Out):
    label: str
    items: list[str]


class CvSkills(Out):
    """The Skills block, column by column (the master's three `\\cvskillcat`)."""

    original: list[SkillColumn]
    tailored: list[SkillColumn] | None = None
    short: list[SkillColumn] | None = None
    use: Use
    verification: Verification
    problems: list[str] = []
    short_verification: Verification | None = None
    dropped: list[str] = []  # items the AI proposed that are not in the profile's skills
    declared_only: list[str] = []  # shown, but no experience or project backs them (information)

    def uses(self) -> list[str]:
        out = ["original"]
        if self.tailored and self.verification == "verified":
            out.append("tailored")
        if self.short and self.short_verification == "verified":
            out.append("short")
        return out

    def columns_for(self, use: str) -> list[SkillColumn]:
        return {"tailored": self.tailored, "short": self.short}.get(use) or self.original

    @property
    def columns(self) -> list[SkillColumn]:
        return self.columns_for(self.use)


@dataclass
class Sections:
    """The parts of the CV besides experiences and projects that the pipeline may rewrite."""

    summary: CvSummary | None = None
    skills: CvSkills | None = None

    def copy(self) -> "Sections":
        return Sections(
            self.summary.model_copy(deep=True) if self.summary else None,
            self.skills.model_copy(deep=True) if self.skills else None,
        )


class RequirementOut(Out):
    id: str
    term: str
    kind: str
    importance: str
    quote: str
    # How well the profile backs it: demonstrated (a bullet), listed (a skills group),
    # declared (only in "Added from job matches"), none, or unmapped (not a keyword).
    level: str


class BriefOut(Out):
    """What the AI understood of the posting, with the evidence the profile has for each ask."""

    role_title: str
    seniority: str
    language: str
    requirements: list[RequirementOut]
    duties: list[str]
    proof_expected: list[str]
    tone: str


class StrategyTheme(Out):
    name: str
    requirement_ids: list[str]


class StrategyGap(Out):
    requirement_id: str
    term: str
    importance: str
    note: str


class StrategyOut(Out):
    angle: str
    themes: list[StrategyTheme]
    gaps: list[StrategyGap]
    summary_points: list[str]
    source: Literal["ai", "master"]  # master = the AI step failed, the master's selection was kept


class AtsItem(Out):
    id: str
    term: str
    importance: str
    level: str
    in_master: bool
    in_cv: bool
    where: list[str]  # sections of the tailored CV that contain it


class AtsReport(Out):
    """Which of the posting's asks the CV words, before (master) and after (tailored)."""

    items: list[AtsItem]
    must_total: int
    must_in_master: int
    must_in_cv: int
    should_total: int
    should_in_master: int
    should_in_cv: int


class ReviewIssue(Out):
    kind: Literal[
        "missing_proof", "weak_verb", "redundant", "inconsistent_style", "irrelevant", "order"
    ]
    target_id: str  # a bullet id, "summary", "skills" or "cv"
    instruction: str
    fixed: bool = False  # the repair round changed it


class ReviewOut(Out):
    summary: str
    scores: dict[str, int]  # relevance, proof, clarity: 0-100
    issues: list[ReviewIssue]


class CvLayout(Out):
    """Whether the CV still looks like the master: same page count, nothing sticking out."""

    pages: int
    master_pages: int
    fits: bool
    used_pt: float | None
    free_pt: float | None  # blank space left at the bottom of the last page
    master_free_pt: float | None
    overfull: int  # lines sticking out of the margin
    master_overfull: int
    warnings: list[str]


class MasterInfo(Out):
    """The master CV tailoring uses, and what was found in it (profile editor, Master CV)."""

    source: Literal["uploaded", "config", "none"]  # config = the path in config.yaml
    filename: str | None
    updated_at: datetime | None
    experiences: int  # \cvexperience entries found
    projects: int  # \cvproject entries found
    photo_file: str | None  # the photo the master asks for, if it is switched on
    photo_present: bool
    assets: list[str]  # files imported next to the master
    # Master experiences whose dates match none of the profile's experiences (they are skipped).
    unmatched_dates: list[str]
    compiles: bool | None  # None = not checked (no LaTeX, or the photo is missing)
    pages: int | None
    free_pt: float | None
    warnings: list[str]


class MasterUpload(BaseModel):
    tex: str | None = None  # None = only add or replace files (e.g. the photo)
    filename: str | None = None
    assets: dict[str, str] = {}  # file name -> base64


class CvDraft(Out):
    id: int
    job_id: int
    profile_version: int
    language: str
    entries: list[CvEntry]
    layout: CvLayout
    notes: list[str]
    models: Models
    cost_usd: float | None
    created_at: datetime
    updated_at: datetime
    # The profile or the job changed since this draft was made.
    stale: bool = False
    # The other parts of the pipeline (None on a draft made before they existed).
    summary: CvSummary | None = None
    skills: CvSkills | None = None
    brief: BriefOut | None = None
    strategy: StrategyOut | None = None
    ats: AtsReport | None = None
    review: ReviewOut | None = None


class BulletEdit(BaseModel):
    id: str
    included: bool | None = None
    use: Literal["tailored", "short", "original"] | None = None


class EntryEdit(BaseModel):
    id: str
    included: bool | None = None
    bullets: list[BulletEdit] = []


class SectionEdit(BaseModel):
    use: Use


class CvEdits(BaseModel):
    entries: list[EntryEdit] = []
    summary: SectionEdit | None = None
    skills: SectionEdit | None = None
