from datetime import UTC, datetime

from sqlalchemy import DateTime, Index, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class Job(Base):
    """A job posting extracted by the extension from a page the user was viewing."""

    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_canonical_url", "canonical_url"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    # Dedupe keys: normalised URL first, content hash as a fallback (same job on a different URL).
    canonical_url: Mapped[str]
    content_hash: Mapped[str] = mapped_column(index=True)
    source_url: Mapped[str]
    apply_url: Mapped[str | None]
    site: Mapped[str]

    title: Mapped[str]
    company: Mapped[str | None]
    location: Mapped[str | None]
    remote_mode: Mapped[str | None]  # onsite | hybrid | remote
    employment_type: Mapped[str | None]
    salary_min: Mapped[float | None]
    salary_max: Mapped[float | None]
    salary_currency: Mapped[str | None]
    salary_period: Mapped[str | None]  # hour | day | week | month | year
    description_text: Mapped[str] = mapped_column(Text)
    description_html: Mapped[str | None] = mapped_column(Text)
    posted_at: Mapped[str | None]
    valid_through: Mapped[str | None]
    language: Mapped[str | None]

    extractor: Mapped[str]  # json-ld | heuristic
    confidence: Mapped[str]  # high | low

    # Set when the user corrected the extraction by hand; re-analysing the page keeps their text.
    user_edited: Mapped[bool] = mapped_column(default=False, server_default="0")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )
