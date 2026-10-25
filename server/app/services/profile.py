from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ProfileVersion
from app.profile_schema import Profile


def latest_version(db: Session) -> ProfileVersion | None:
    return db.scalar(select(ProfileVersion).order_by(ProfileVersion.id.desc()).limit(1))


def is_empty(profile: Profile) -> bool:
    """Nothing to build a score or a CV from."""
    return not (profile.experiences or profile.projects or profile.skills or profile.education)
