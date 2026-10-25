from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

# Free text caps: a CV is small. Limits keep a bad import from filling the database.
Short = Field(default="", max_length=300)
Long = Field(default="", max_length=5_000)
Month = Field(
    default=None, max_length=7, pattern=r"^\d{4}-\d{2}$"
)  # YYYY-MM; None = unknown/present


class Link(BaseModel):
    label: str = Short
    url: str = Field(default="", max_length=2048)


class Identity(BaseModel):
    full_name: str = Short
    email: str = Short
    phone: str = Short
    location: str = Short
    links: list[Link] = Field(default_factory=list, max_length=20)


class Experience(BaseModel):
    """One professional experience. `id` is stable: CV blocks and tailoring refer to it."""

    id: str = Field(min_length=1, max_length=64)
    company: str = Short
    title: str = Short
    location: str = Short
    start: str | None = Month
    end: str | None = Month  # None = current position
    bullets: list[str] = Field(default_factory=list, max_length=40)
    skills: list[str] = Field(default_factory=list, max_length=60)


class Project(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Short
    url: str = Field(default="", max_length=2048)
    description: str = Long
    start: str | None = Month
    end: str | None = Month
    bullets: list[str] = Field(default_factory=list, max_length=40)
    skills: list[str] = Field(default_factory=list, max_length=60)


class Education(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    school: str = Short
    degree: str = Short
    field: str = Short
    location: str = Short
    start: str | None = Month
    end: str | None = Month
    notes: str = Long


class SkillGroup(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Short
    items: list[str] = Field(default_factory=list, max_length=100)


class Language(BaseModel):
    name: str = Short
    level: str = Short  # free text: "Courant", "C1", "Natif"...


class Certification(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    name: str = Short
    issuer: str = Short
    date: str | None = Month


class Preferences(BaseModel):
    """What the user wants. Drives the matching score's filters (step 5)."""

    target_titles: list[str] = Field(default_factory=list, max_length=30)
    locations: list[str] = Field(default_factory=list, max_length=30)
    remote_modes: list[Literal["onsite", "hybrid", "remote"]] = Field(default_factory=list)
    contract_types: list[str] = Field(default_factory=list, max_length=10)  # CDI, CDD, Stage...
    min_salary: float | None = Field(default=None, ge=0)
    salary_currency: str = Field(default="EUR", max_length=8)
    salary_period: Literal["hour", "day", "month", "year"] = "year"
    deal_breakers: list[str] = Field(default_factory=list, max_length=30)
    work_authorization: str = Short
    notice_period: str = Short


class Profile(BaseModel):
    summary: str = Long
    identity: Identity = Field(default_factory=Identity)
    experiences: list[Experience] = Field(default_factory=list, max_length=50)
    projects: list[Project] = Field(default_factory=list, max_length=50)
    education: list[Education] = Field(default_factory=list, max_length=30)
    skills: list[SkillGroup] = Field(default_factory=list, max_length=30)
    languages: list[Language] = Field(default_factory=list, max_length=20)
    certifications: list[Certification] = Field(default_factory=list, max_length=30)
    preferences: Preferences = Field(default_factory=Preferences)


class ProfileOut(BaseModel):
    version: int  # 0 = nothing saved yet
    updated_at: datetime | None
    profile: Profile
