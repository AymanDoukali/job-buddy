import re
import unicodedata

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.ai import EdenClient, get_ai
from app.apply.classify import classify_form
from app.apply.plan import CvAttachment, build_plan
from app.apply.schemas import (
    AnswerOut,
    AnswersIn,
    ClassifyIn,
    ClassifyOut,
    DraftIn,
    PlanOut,
    Proposal,
)
from app.cv.errors import CvError
from app.db import get_session
from app.models import Job
from app.profile_schema import Profile
from app.security import require_token
from app.services.answers import all_rows, forget, lookup, remember, to_out
from app.services.apply import answer_with_ai
from app.services.cv import draft_dir, latest_record, load_master, safe_filename
from app.services.master import effective_config
from app.services.profile import latest_version

router = APIRouter(tags=["apply"], dependencies=[Depends(require_token)])


@router.post("/apply/classify", response_model=ClassifyOut)
def classify(body: ClassifyIn) -> ClassifyOut:
    """What each scanned form field is asking for. Rules only: no AI, no profile, no stored data."""
    return ClassifyOut(guesses=classify_form(body.fields))


def _master_filename(profile: Profile) -> str:
    name = re.sub(r"[^A-Za-z0-9]+", "-", unicodedata.normalize("NFKD", profile.identity.full_name))
    name = name.encode("ascii", "ignore").decode().strip("-")[:60]
    return f"CV-{name}.pdf" if name else "CV.pdf"


def _cv_attachment(
    db: Session, request: Request, job: Job, profile: Profile, profile_version: int
) -> CvAttachment | None:
    """The CV for an upload field: this job's tailored one (and whether it is still current), else
    the user's original (master) CV, else nothing."""
    cfg = effective_config(request.app.state.cv_config)
    master_hash: str | None = None
    try:
        _, master_hash = load_master(cfg)
    except CvError:
        pass  # no readable master: judge freshness by the profile and the job only
    rec = latest_record(db, job.id, None)  # the newest tailored CV, whichever engine made it
    if rec is not None and rec.state["layout"]["fits"] and (draft_dir(rec.id) / "cv.pdf").is_file():
        fresh = (
            rec.profile_version == profile_version
            and rec.job_hash == job.content_hash
            and (master_hash is None or rec.master_hash == master_hash)
        )
        return CvAttachment(f"{safe_filename(job)}.pdf", fresh, rec.id)
    if master_hash is not None:
        return CvAttachment(_master_filename(profile), True, None)
    return None


@router.post("/jobs/{job_id}/apply/plan", response_model=PlanOut)
def plan(
    request: Request, job_id: int, body: ClassifyIn, db: Session = Depends(get_session)
) -> PlanOut:
    """Proposed values for a scanned form, from the profile, the user's saved answers and a CV
    (the job's tailored one, else the original). No AI, nothing is stored.

    Identity fields are answered here and never leave the server; the extension decides what
    reaches the page after the user's review."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    version = latest_version(db)
    if version is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your profile is empty")
    profile = Profile.model_validate(version.data)
    return build_plan(
        body.fields,
        profile,
        job.company,
        version.id,
        saved=lookup(db),
        cv=_cv_attachment(db, request, job, profile, version.id),
    )


@router.post("/jobs/{job_id}/apply/draft", response_model=Proposal)
def draft(
    request: Request,
    job_id: int,
    body: DraftIn,
    db: Session = Depends(get_session),
    client: EdenClient = Depends(get_ai),
) -> Proposal:
    """Let the AI answer ONE open or unrecognised multiple-choice question from the profile's facts.

    Sensitive questions, consent boxes, files and anything the profile or a saved answer can answer
    are refused (422). Identity and preferences are never sent. The answer is checked before it is
    returned and is always a suggestion for the user to read."""
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    version = latest_version(db)
    if version is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Your profile is empty")
    return answer_with_ai(
        db,
        client,
        request.app.state.apply_config,
        job,
        Profile.model_validate(version.data),
        version.id,
        body.field,
        force=body.regenerate,
    )


@router.get("/apply/answers", response_model=list[AnswerOut])
def list_answers(db: Session = Depends(get_session)) -> list[AnswerOut]:
    """Every answer remembered for next time (newest first)."""
    return [to_out(r) for r in all_rows(db)]


@router.put("/apply/answers", response_model=list[AnswerOut])
def save_answers(body: AnswersIn, db: Session = Depends(get_session)) -> list[AnswerOut]:
    """Remember what the user answered (only answers they ticked "remember" on are sent)."""
    return [to_out(r) for r in remember(db, body.answers)]


@router.delete("/apply/answers/{answer_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_answer(answer_id: int, db: Session = Depends(get_session)) -> Response:
    if not forget(db, answer_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Answer not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
