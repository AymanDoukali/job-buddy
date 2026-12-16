from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.ai import EdenClient, get_ai
from app.db import get_session
from app.models import Job
from app.security import require_token
from app.services.letter import (
    LetterEdits,
    LetterOut,
    create_letter,
    docx_for,
    edit_letter,
    get_letter,
    pdf_for,
)
from app.services.profile import latest_version

router = APIRouter(tags=["letter"], dependencies=[Depends(require_token)])

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


@router.post("/jobs/{job_id}/letter", response_model=LetterOut)
def write(
    request: Request,
    job_id: int,
    force: bool = False,
    db: Session = Depends(get_session),
    client: EdenClient = Depends(get_ai),
) -> LetterOut:
    """Write a cover letter for this job from the profile's facts (two or three AI calls). Returns
    the stored letter when the job, the profile and the prompt are unchanged, unless `force`."""
    job = _job(db, job_id)
    version = latest_version(db)
    if version is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your profile is empty")
    return create_letter(db, client, request.app.state.tailor_config, job, version, force)


@router.get("/jobs/{job_id}/letter", response_model=LetterOut)
def read(job_id: int, db: Session = Depends(get_session)) -> LetterOut:
    letter = get_letter(db, _job(db, job_id))
    if letter is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No letter for this job yet")
    return letter


@router.put("/jobs/{job_id}/letter", response_model=LetterOut)
def edit(job_id: int, edits: LetterEdits, db: Session = Depends(get_session)) -> LetterOut:
    """Keep the user's corrections to the subject, the team line and the paragraphs."""
    return edit_letter(db, _job(db, job_id), edits)


@router.get("/jobs/{job_id}/letter/docx")
def download(job_id: int, db: Session = Depends(get_session)) -> Response:
    """The letter as a Word file in the layout of the user's model letter."""
    data, filename = docx_for(db, _job(db, job_id))
    return Response(
        data, media_type=DOCX, headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )


@router.get("/jobs/{job_id}/letter/pdf")
def download_pdf(job_id: int, db: Session = Depends(get_session)) -> Response:
    """The same letter as a PDF (made by Word, so it matches the .docx exactly)."""
    data, filename = pdf_for(db, _job(db, job_id))
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return Response(data, media_type="application/pdf", headers=headers)
