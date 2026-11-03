from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class StandingAnswer(Base):
    """An answer the user gave once to a form question, reused when the same question comes back.

    `key` is "q:<fingerprint>" (this exact question, wording and options) or "t:<topic>" (a stable
    topic such as the user's gender or birth date, safe to reuse across forms). Questions whose
    meaning flips with the wording ("authorized to work?" vs "need sponsorship?") are only ever
    saved per question. Stored locally, in clear, and never sent to an AI.
    """

    __tablename__ = "standing_answers"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(80), unique=True)
    label: Mapped[str] = mapped_column(String(600))  # the question as the user saw it
    topic: Mapped[str] = mapped_column(String(80))  # classifier key at save time
    value: Mapped[str | None] = mapped_column(String(5000))
    values: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )
