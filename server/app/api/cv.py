from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.ai import EdenClient, get_ai
from app.cv.errors import CvError
from app.cv.schemas import CvDraft, CvEdits
from app.db import get_session
from app.models import CvDraftRecord, Job
from app.profile_schema import Profile
from app.security import require_token
from app.services.cv import (
    apply_edits,
    create_draft,
    draft_dir,
    latest_record,
    load_master,
    safe_filename,
    to_draft,
)
from app.services.master import effective_config
from app.services.profile import is_empty, latest_version

router = APIRouter(tags=["cv"], dependencies=[Depends(require_token)])


def _job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


def _record(db: Session, draft_id: int) -> CvDraftRecord:
    rec = db.get(CvDraftRecord, draft_id)
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tailored CV not found")
    return rec


def _version(db: Session) -> int:
    version = latest_version(db)
    return version.id if version else 0


def _master_hash(request: Request) -> str | None:
    try:
        return load_master(effective_config(request.app.state.cv_config))[1]
    except CvError:
        return None  # reported when the user acts on the draft


@router.post("/jobs/{job_id}/cv", response_model=CvDraft)
def tailor(
    request: Request,
    job_id: int,
    force: bool = False,
    db: Session = Depends(get_session),
    client: EdenClient = Depends(get_ai),
) -> CvDraft:
    """Tailor the master CV to this job (two AI calls). Returns the existing draft when the job,
    the profile and the master CV are unchanged, unless `force`."""
    job = _job(db, job_id)
    version = latest_version(db)
    if version is None or is_empty(Profile.model_validate(version.data)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Your profile is empty")
    cfg = effective_config(request.app.state.cv_config)
    return create_draft(db, client, job, version, cfg, force)


@router.get("/jobs/{job_id}/cv", response_model=CvDraft)
def latest_cv(request: Request, job_id: int, db: Session = Depends(get_session)) -> CvDraft:
    job = _job(db, job_id)
    rec = latest_record(db, job_id)
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No tailored CV for this job yet")
    return to_draft(rec, job, _version(db), _master_hash(request))


@router.put("/cv/{draft_id}", response_model=CvDraft)
def edit_cv(
    request: Request, draft_id: int, edits: CvEdits, db: Session = Depends(get_session)
) -> CvDraft:
    """Include/exclude bullets and entries, or switch a bullet between the rewrite and the
    original wording. Rebuilds the CV and re-checks that it fits."""
    rec = _record(db, draft_id)
    if rec.engine != "legacy":
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, "This CV is edited through /tailor/{id}"
        )
    job = _job(db, rec.job_id)
    cfg = effective_config(request.app.state.cv_config)
    return apply_edits(db, rec, job, edits, _version(db), cfg)


def _file(rec: CvDraftRecord, name: str) -> bytes:
    path = draft_dir(rec.id) / name
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{name} is not available")
    return path.read_bytes()


@router.get("/cv/{draft_id}/pdf")
def cv_pdf(draft_id: int, db: Session = Depends(get_session)) -> Response:
    rec = _record(db, draft_id)
    if not rec.state["layout"]["fits"]:
        raise HTTPException(status.HTTP_409_CONFLICT, "This CV does not fit the master's layout")
    name = safe_filename(_job(db, rec.job_id))
    return Response(
        _file(rec, "cv.pdf"),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{name}.pdf"'},
    )


@router.get("/cv/{draft_id}/tex")
def cv_tex(draft_id: int, db: Session = Depends(get_session)) -> Response:
    rec = _record(db, draft_id)
    name = safe_filename(_job(db, rec.job_id))
    return Response(
        _file(rec, "cv.tex"),
        media_type="application/x-tex; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.tex"'},
    )
