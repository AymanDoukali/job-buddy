from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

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


class JobOut(JobIn):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class JobSaved(BaseModel):
    job: JobOut
    created: bool
