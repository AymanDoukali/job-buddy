from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import EdenClient, get_ai
from app.db import get_session
from app.matching.schemas import MatchOut, MatchSummary
from app.models import Job
from app.profile_schema import Profile
from app.security import require_token
from app.services.matching import (
    compute_match,
    is_stale,
    latest_for_job,
    store,
    summaries,
    to_out,
)
from app.services.profile import latest_version

router = APIRouter(tags=["matching"], dependencies=[Depends(require_token)])


def _job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


def _current_version(db: Session) -> int:
    version = latest_version(db)
    return version.id if version else 0


@router.get("/matches", response_model=list[MatchSummary])
def list_matches(limit: int = 50, db: Session = Depends(get_session)) -> list[MatchSummary]:
    """The newest score of each recently saved job (same order and size as GET /jobs)."""
    jobs = list(
        db.scalars(
            select(Job).order_by(Job.updated_at.desc(), Job.id.desc()).limit(min(limit, 200))
        )
    )
    return summaries(db, jobs, _current_version(db))


@router.get("/jobs/{job_id}/match", response_model=MatchOut)
def get_match(job_id: int, db: Session = Depends(get_session)) -> MatchOut:
    """The stored score for this job (404 if none yet). No AI call."""
    job = _job(db, job_id)
    row = latest_for_job(db, job_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This job has not been scored yet")
    out = to_out(row, job, _current_version(db))
    if out is None:  # written by an older scoring whose shape has changed
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "The stored score is from an older version: score again"
        )
    return out


@router.post("/jobs/{job_id}/match", response_model=MatchOut)
def run_match(
    request: Request,
    job_id: int,
    force: bool = False,
    db: Session = Depends(get_session),
    client: EdenClient = Depends(get_ai),
) -> MatchOut:
    """Score the job against the current profile. Reuses the stored score unless the job or the
    profile changed (or `force`); otherwise calls the AI (embeddings + two chat calls)."""
    job = _job(db, job_id)
    version = latest_version(db)
    if version is None or _is_empty(Profile.model_validate(version.data)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Your profile is empty")
    row = latest_for_job(db, job_id)
    if row is not None and row.profile_version == version.id and not force:
        if not is_stale(row, job, version.id) and (out := to_out(row, job, version.id)):
            return out
    cfg = request.app.state.match_config
    fresh = store(db, job, compute_match(db, client, job, version, cfg))
    return to_out(fresh, job, version.id)  # type: ignore[return-value]


def _is_empty(profile: Profile) -> bool:
    return not (profile.experiences or profile.projects or profile.skills or profile.education)
