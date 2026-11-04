"""What the writer returns, and the tailored CV the panel receives (and the database stores)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from app.cv.schemas import CvLayout
from app.matching.schemas import Out

Use = Literal["tailored", "master"]  # the writer's text, or the master CV's own


# -- what the writer returns (field order = writing order: the Profil sums up the bullets) ---------
class TailorColumn(Out):
    label: str
    items: list[str]


class WrittenEntry(BaseModel):
    ref: str  # E1, P3... as in the candidate's data
    bullets: list[str]  # most important first


class WriteAnswer(BaseModel):
    experiences: list[WrittenEntry]
    projects: list[WrittenEntry]
    skills: list[TailorColumn]
    profil: str
    to_check: list[str] = []  # what the writer says goes beyond the data


# -- the tailored CV --------------------------------------------------------------------------
class TailorBullet(Out):
    id: str  # "E2.b1"
    text: str
    included: bool
    priority: int  # from the writer's order: 5 = its first bullet
    figures: list[str] = []  # figures of the text that the candidate's data never states


class TailorEntry(Out):
    id: str  # profile id
    ref: str
    kind: Literal["experience", "project"]
    title: str
    subtitle: str
    master_index: int | None  # position among the master's entries of this kind
    included: bool
    use: Use = "tailored"  # an experience can go back to the master's own bullets
    stack: list[str]  # a project's technologies (used when it is not on the master)
    bullets: list[TailorBullet]
    master_bullets: list[str] = []  # what the master says about it today, for the comparison


class TailorProfil(Out):
    master: str
    text: str | None = None
    use: Use = "tailored"
    figures: list[str] = []


class TailorSkills(Out):
    master: list[TailorColumn]
    tailored: list[TailorColumn] | None = None
    use: Use = "tailored"
    outside: list[str] = []  # items that are not among the profile's skills

    @property
    def columns(self) -> list[TailorColumn]:
        return self.tailored if self.use == "tailored" and self.tailored else self.master


class TailorBody(Out):
    """Everything a draft stores."""

    language: str
    model: str
    entries: list[TailorEntry]
    profil: TailorProfil | None
    skills: TailorSkills | None
    to_check: list[str]  # the writer's own list of statements beyond the data
    layout: CvLayout
    notes: list[str]
    stats: dict[str, float]  # calls, tokens, ms, compiles


class TailorCv(TailorBody):
    id: int
    job_id: int
    profile_version: int
    stale: bool
    cost_usd: float | None
    created_at: datetime
    updated_at: datetime


# -- the user's edits -------------------------------------------------------------------------
class TailorBulletEdit(BaseModel):
    id: str
    included: bool


class TailorEntryEdit(BaseModel):
    id: str
    included: bool | None = None  # projects only
    use: Use | None = None  # experiences only
    bullets: list[TailorBulletEdit] = []


class TailorEdits(BaseModel):
    entries: list[TailorEntryEdit] = []
    profil: Use | None = None
    skills: Use | None = None
