from datetime import UTC, datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class Application(Base):
    """Where one saved job stands in the user's own search (applied, interview...).

    Kept apart from `jobs` on purpose: a status change must not touch `jobs.updated_at` (it orders
    the Saved list and re-keys the match and CV panels). A job with no row is simply "saved".
    Nothing here is detected from a page: every value is something the user declared.
    """

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    # no FK: SQLite FKs are off; deleted with the job
    job_id: Mapped[int] = mapped_column(index=True, unique=True)
    status: Mapped[str] = mapped_column(String(20), default="saved")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(Text, default="")
    # What was used when the user declared the application (None until then).
    cv_kind: Mapped[str | None] = mapped_column(String(20))  # tailored | master
    cv_draft_id: Mapped[int | None] = mapped_column(Integer)
    score_at_apply: Mapped[int | None] = mapped_column(Integer)
    profile_version: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


class ApplicationEvent(Base):
    """One dated line of a job's timeline: a status change or a note. `at` is when it happened
    (the user may backdate it); `created_at` is when it was recorded."""

    __tablename__ = "application_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(index=True)  # no FK, deleted with the job
    kind: Mapped[str] = mapped_column(String(20))  # status_change | note
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(2000))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
