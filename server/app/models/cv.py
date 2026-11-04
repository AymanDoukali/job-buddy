from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class CvDraftRecord(Base):
    """A tailored CV for one job and one profile version.

    `state` holds the entries, layout and notes (see app.cv.schemas.CvDraft). The .tex and .pdf
    are files under data/cv/<id>/.
    """

    __tablename__ = "cv_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(index=True)  # no FK: deleted with the job
    profile_version: Mapped[int] = mapped_column(Integer)
    job_hash: Mapped[str]  # the job's content hash when tailored
    master_hash: Mapped[str] = mapped_column(String(64))  # the master CV it was built from
    language: Mapped[str] = mapped_column(String(8))
    # Which engine made it: "legacy" (app/cv, frozen) or "tailor" (app/tailor). Same table, same
    # files under data/cv/<id>/, so autofill and application tracking treat both alike.
    engine: Mapped[str] = mapped_column(String(16), default="legacy", server_default="legacy")
    state: Mapped[dict] = mapped_column(JSON)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )
