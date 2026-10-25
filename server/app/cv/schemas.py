"""The tailored CV as the panel sees it: entries, bullets, the checks each passed, the layout."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.matching.schemas import Models, Out

# unchanged: same words as the original. verified: reworded, and it passed every check.
# rejected: the rewrite failed a check, so the original wording is used (the rewrite is kept
# only so the user can see what was refused and why).
Verification = Literal["unchanged", "verified", "rejected"]


class CvBullet(Out):
    id: str
    sources: list[str]  # fact ids it was made from
    source_texts: list[str]  # those facts, in plain text
    original: str  # the wording used if the rewrite is not (the first source, CV wording if any)
    original_latex: str | None  # the master's own LaTeX for it, when it is on the CV today
    tailored: str  # the AI's rewrite
    use: Literal["tailored", "short", "original"]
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


class BulletEdit(BaseModel):
    id: str
    included: bool | None = None
    use: Literal["tailored", "short", "original"] | None = None


class EntryEdit(BaseModel):
    id: str
    included: bool | None = None
    bullets: list[BulletEdit] = []


class CvEdits(BaseModel):
    entries: list[EntryEdit] = []
