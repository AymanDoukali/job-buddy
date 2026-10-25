from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, Float, Integer, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class EmbeddingCache(Base):
    """One embedding per (model, text), so unchanged jobs and profile items are never re-embedded.

    `key` is a SHA-256 of the model name and the text: the text itself is not stored.
    """

    __tablename__ = "embedding_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    model: Mapped[str]
    dim: Mapped[int] = mapped_column(Integer)
    vector: Mapped[bytes] = mapped_column(LargeBinary)  # float32, little endian
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AICache(Base):
    """Structured LLM results that depend on one input only (e.g. the skills a job asks for)."""

    __tablename__ = "ai_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class JobMatch(Base):
    """A score for one job against one profile version. Recomputing replaces the row."""

    __tablename__ = "job_matches"
    __table_args__ = (UniqueConstraint("job_id", "profile_version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        index=True
    )  # no FK: SQLite FKs are off; deleted with the job
    profile_version: Mapped[int] = mapped_column(Integer)
    job_hash: Mapped[str]  # the job's content hash when scored: a change makes the match stale
    scoring_version: Mapped[int] = mapped_column(Integer)
    score: Mapped[int] = mapped_column(Integer)
    result: Mapped[dict] = mapped_column(JSON)  # the full MatchOut
    cost_usd: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
