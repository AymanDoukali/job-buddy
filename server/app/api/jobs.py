from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AICache, CvDraftRecord, Job, JobMatch
from app.schemas import JobIn, JobOut, JobSaved, JobUpdate
from app.security import require_token
from app.services.applications import remove_for_job as remove_applications
from app.services.cv import remove_files
from app.services.jobs import update_job, upsert_job
from app.services.letter import letter_key

router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(require_token)])


@router.post("", response_model=JobSaved)
def save_job(data: JobIn, db: Session = Depends(get_session)) -> JobSaved:
    """Create the job, or update it if the same posting was already saved."""
    job, created = upsert_job(db, data)
    return JobSaved(job=JobOut.model_validate(job), created=created)


@router.get("", response_model=list[JobOut])
def list_jobs(limit: int = 50, db: Session = Depends(get_session)) -> list[Job]:
    stmt = select(Job).order_by(Job.updated_at.desc(), Job.id.desc()).limit(min(limit, 200))
    return list(db.scalars(stmt))


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: int, db: Session = Depends(get_session)) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


@router.put("/{job_id}", response_model=JobOut)
def edit_job(job_id: int, data: JobUpdate, db: Session = Depends(get_session)) -> Job:
    """Let the user correct a wrong extraction (any field except where it came from)."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return update_job(db, job, data)


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_job(job_id: int, db: Session = Depends(get_session)) -> Response:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    db.execute(delete(JobMatch).where(JobMatch.job_id == job_id))
    for draft_id in db.scalars(select(CvDraftRecord.id).where(CvDraftRecord.job_id == job_id)):
        remove_files(draft_id)
    db.execute(delete(CvDraftRecord).where(CvDraftRecord.job_id == job_id))
    remove_applications(db, job_id)
    db.execute(delete(AICache).where(AICache.key == letter_key(job_id)))
    db.delete(job)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
