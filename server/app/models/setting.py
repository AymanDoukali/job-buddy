from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class Setting(Base):
    """Key/value app settings (model names, rate limits, ...)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[str]
