from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ProfileVersion
from app.profile_schema import Profile, ProfileOut
from app.security import require_token

router = APIRouter(prefix="/profile", tags=["profile"], dependencies=[Depends(require_token)])


def _latest(db: Session) -> ProfileVersion | None:
    return db.scalar(select(ProfileVersion).order_by(ProfileVersion.id.desc()).limit(1))


def _out(row: ProfileVersion | None) -> ProfileOut:
    if row is None:
        return ProfileOut(version=0, updated_at=None, profile=Profile())
    return ProfileOut(
        version=row.id, updated_at=row.created_at, profile=Profile.model_validate(row.data)
    )


@router.get("", response_model=ProfileOut)
def get_profile(db: Session = Depends(get_session)) -> ProfileOut:
    """The current profile (an empty one, version 0, until the first save)."""
    return _out(_latest(db))


@router.put("", response_model=ProfileOut)
def save_profile(profile: Profile, db: Session = Depends(get_session)) -> ProfileOut:
    """Save as a new version. Saving identical data again does not create a version."""
    data = profile.model_dump(mode="json")
    latest = _latest(db)
    if latest is not None and latest.data == data:
        return _out(latest)
    row = ProfileVersion(data=data)
    db.add(row)
    db.commit()
    db.refresh(row)
    return _out(row)
