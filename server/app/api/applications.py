from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Job
from app.schemas import ApplicationIn, ApplicationOut, ApplicationRow, EventIn
from app.security import require_token
from app.services import applications as service

router = APIRouter(tags=["applications"], dependencies=[Depends(require_token)])


def _check_job(db: Session, job_id: int) -> None:
    if db.get(Job, job_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")


@router.get("/applications", response_model=list[ApplicationRow])
def list_applications(limit: int = 500, db: Session = Depends(get_session)) -> list[ApplicationRow]:
    """Every job the user has declared something about (a status, notes), newest activity first.
    Jobs with no entry here are simply "saved"."""
    return service.list_rows(db, max(1, min(limit, 500)))


@router.get("/jobs/{job_id}/application", response_model=ApplicationOut)
def get_application(job_id: int, db: Session = Depends(get_session)) -> ApplicationOut:
    _check_job(db, job_id)
    return service.to_out(db, job_id)


@router.put("/jobs/{job_id}/application", response_model=ApplicationOut)
def put_application(
    job_id: int, data: ApplicationIn, db: Session = Depends(get_session)
) -> ApplicationOut:
    """Record the user's own declaration (status, notes, date). Only the fields sent change."""
    _check_job(db, job_id)
    return service.save(db, job_id, data)


@router.post("/jobs/{job_id}/application/events", response_model=ApplicationOut)
def add_event(job_id: int, data: EventIn, db: Session = Depends(get_session)) -> ApplicationOut:
    _check_job(db, job_id)
    return service.add_event(db, job_id, data)


@router.delete("/jobs/{job_id}/application/events/{event_id}", status_code=204)
def delete_event(job_id: int, event_id: int, db: Session = Depends(get_session)) -> Response:
    _check_job(db, job_id)
    if not service.delete_event(db, job_id, event_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entry not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
