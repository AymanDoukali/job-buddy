from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.ai import EdenClient, get_ai
from app.config import Faithfulness
from app.cv.errors import CvError
from app.db import get_session
from app.models import CvDraftRecord, Job
from app.profile_schema import Profile
from app.security import require_token
from app.services.cv import latest_record, load_master
from app.services.master import effective_config
from app.services.profile import is_empty, latest_version
from app.tailor.schemas import TailorCv, TailorEdits
from app.tailor.service import ENGINE, create_cv, edit_cv, to_cv

router = APIRouter(tags=["tailor"], dependencies=[Depends(require_token)])


def _job(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


def _version(db: Session) -> int:
    version = latest_version(db)
    return version.id if version else 0


def _master_hash(request: Request) -> str | None:
    try:
        return load_master(effective_config(request.app.state.cv_config))[1]
    except CvError:
        return None  # reported when the user acts on the draft


@router.post("/jobs/{job_id}/tailor", response_model=TailorCv)
def tailor(
    request: Request,
    job_id: int,
    level: Faithfulness | None = None,
    force: bool = False,
    db: Session = Depends(get_session),
    client: EdenClient = Depends(get_ai),
) -> TailorCv:
    """Tailor the master CV to this job: one writing call and one fact-checking call. Returns the
    existing draft when the job, profile, master, prompts and level are unchanged, unless `force`.
    `level` = how far the writer may go beyond your facts (default: `tailor.faithfulness`)."""
    job = _job(db, job_id)
    version = latest_version(db)
    if version is None or is_empty(Profile.model_validate(version.data)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Your profile is empty")
    tcfg = request.app.state.tailor_config
    cfg = effective_config(request.app.state.cv_config)
    return create_cv(db, client, job, version, cfg, tcfg, level or tcfg.faithfulness, force)


@router.get("/jobs/{job_id}/tailor", response_model=TailorCv)
def latest_tailor(request: Request, job_id: int, db: Session = Depends(get_session)) -> TailorCv:
    job = _job(db, job_id)
    rec = latest_record(db, job_id, ENGINE)
    if rec is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No tailored CV for this job yet")
    return to_cv(rec, job, _version(db), _master_hash(request))


@router.put("/tailor/{draft_id}", response_model=TailorCv)
def edit_tailor(
    request: Request, draft_id: int, edits: TailorEdits, db: Session = Depends(get_session)
) -> TailorCv:
    """Include or exclude bullets, or switch a text between the rewrite and the original wording.
    Rebuilds the CV and re-checks that it fits."""
    rec = db.get(CvDraftRecord, draft_id)
    if rec is None or rec.engine != ENGINE:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tailored CV not found")
    job = _job(db, rec.job_id)
    cfg = effective_config(request.app.state.cv_config)
    return edit_cv(db, rec, job, edits, _version(db), cfg)
