from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Site = Literal[
    "linkedin",
    "indeed",
    "wttj",
    "greenhouse",
    "lever",
    "workday",
    "apec",
    "francetravail",
    "hellowork",
    "other",
]
RemoteMode = Literal["onsite", "hybrid", "remote"]
SalaryPeriod = Literal["hour", "day", "week", "month", "year"]


class JobIn(BaseModel):
    """Job fields extracted in the browser. Limits protect the DB from a runaway page."""

    source_url: str = Field(max_length=2048)
    canonical_url: str | None = Field(default=None, max_length=2048)
    apply_url: str | None = Field(default=None, max_length=2048)
    site: Site = "other"

    title: str = Field(min_length=1, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=300)
    remote_mode: RemoteMode | None = None
    employment_type: str | None = Field(default=None, max_length=100)
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_currency: str | None = Field(default=None, max_length=8)
    salary_period: SalaryPeriod | None = None
    description_text: str = Field(min_length=1, max_length=60_000)
    description_html: str | None = Field(default=None, max_length=200_000)
    posted_at: str | None = Field(default=None, max_length=40)
    valid_through: str | None = Field(default=None, max_length=40)
    language: str | None = Field(default=None, max_length=16)

    extractor: Literal["json-ld", "site", "heuristic"]
    confidence: Literal["high", "low"]


class JobUpdate(BaseModel):
    """What the user may correct by hand after an extraction (not the source, site or extractor)."""

    title: str = Field(min_length=1, max_length=300)
    company: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=300)
    remote_mode: RemoteMode | None = None
    employment_type: str | None = Field(default=None, max_length=100)
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_currency: str | None = Field(default=None, max_length=8)
    salary_period: SalaryPeriod | None = None
    description_text: str = Field(min_length=1, max_length=60_000)
    posted_at: str | None = Field(default=None, max_length=40)
    valid_through: str | None = Field(default=None, max_length=40)
    language: str | None = Field(default=None, max_length=16)
    apply_url: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def _salary_range(self) -> "JobUpdate":
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            raise ValueError("salary_min must not exceed salary_max")
        return self


class JobOut(JobIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    # True once the user corrected the job by hand: a later re-analysis no longer overwrites it.
    user_edited: bool = False
    created_at: datetime
    updated_at: datetime


class JobSaved(BaseModel):
    job: JobOut
    created: bool


# ---------------------------------------------------------------- application tracking

AppStatus = Literal["saved", "applied", "interview", "offer", "rejected", "withdrawn"]
CvKind = Literal["tailored", "master"]
EventKind = Literal["status_change", "note"]


class ApplicationIn(BaseModel):
    """What the user declares about a job. Only the fields sent are changed (a PATCH-like PUT):
    an omitted field is kept, `applied_at: null` clears the date, `notes: ""` clears the notes."""

    status: AppStatus = "saved"
    notes: str = Field(default="", max_length=10_000)
    applied_at: datetime | None = None
    # When the status change happened, if not now (the user may record it afterwards).
    at: datetime | None = None
    # A line for the timeline entry of the status change, e.g. "Phone screen with HR".
    note: str | None = Field(default=None, max_length=2000)
    cv_kind: CvKind | None = None
    cv_draft_id: int | None = Field(default=None, ge=1)


class EventIn(BaseModel):
    note: str = Field(min_length=1, max_length=2000)
    at: datetime | None = None


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: EventKind
    from_status: AppStatus | None
    to_status: AppStatus | None
    note: str | None
    at: datetime


class ApplicationOut(BaseModel):
    job_id: int
    status: AppStatus
    applied_at: datetime | None
    notes: str
    cv_kind: CvKind | None
    cv_draft_id: int | None
    score_at_apply: int | None
    profile_version: int | None
    updated_at: datetime | None  # None while the job has no application row yet
    events: list[EventOut]


class ApplicationRow(BaseModel):
    """One line of the tracking list: the job's headline facts plus where it stands."""

    job_id: int
    title: str
    company: str | None
    site: Site
    location: str | None
    source_url: str
    status: AppStatus
    applied_at: datetime | None
    notes: str
    score: int | None  # the newest stored match score, if the job was scored
    cv_kind: CvKind | None
    last_activity: datetime  # newest of: last event, last change to the application
