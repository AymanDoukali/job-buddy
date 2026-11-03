from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.apply.classify import classify_form
from app.apply.plan import build_plan
from app.apply.schemas import ClassifyIn, ClassifyOut, PlanOut
from app.db import get_session
from app.models import Job
from app.profile_schema import Profile
from app.security import require_token
from app.services.profile import latest_version

router = APIRouter(tags=["apply"], dependencies=[Depends(require_token)])


@router.post("/apply/classify", response_model=ClassifyOut)
def classify(body: ClassifyIn) -> ClassifyOut:
    """What each scanned form field is asking for. Rules only: no AI, no profile, no stored data."""
    return ClassifyOut(guesses=classify_form(body.fields))


@router.post("/jobs/{job_id}/apply/plan", response_model=PlanOut)
def plan(job_id: int, body: ClassifyIn, db: Session = Depends(get_session)) -> PlanOut:
    """Proposed values for a scanned form, from the profile only (no AI, nothing is stored).

    Identity fields are answered here and never leave the server; the extension decides what
    reaches the page after the user's review."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    version = latest_version(db)
    if version is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your profile is empty")
    return build_plan(body.fields, Profile.model_validate(version.data), job.company, version.id)
