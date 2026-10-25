from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class ProfileVersion(Base):
    """Every save of the profile is a new row; the highest id is current.

    Matches and tailored CVs record which version they were computed from.
    """

    __tablename__ = "profile_versions"

    id: Mapped[int] = mapped_column(primary_key=True)  # the version number
    data: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
