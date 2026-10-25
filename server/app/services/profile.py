from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ProfileVersion


def latest_version(db: Session) -> ProfileVersion | None:
    return db.scalar(select(ProfileVersion).order_by(ProfileVersion.id.desc()).limit(1))
