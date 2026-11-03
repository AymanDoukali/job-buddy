from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.cv.schemas import MasterInfo, MasterUpload
from app.db import get_session
from app.profile_schema import Profile
from app.security import require_token
from app.services.cv import master_pdf
from app.services.master import describe, effective_config, import_master
from app.services.profile import latest_version

router = APIRouter(prefix="/cv-master", tags=["cv"], dependencies=[Depends(require_token)])


def _profile(db: Session) -> Profile | None:
    version = latest_version(db)
    return Profile.model_validate(version.data) if version else None


@router.get("", response_model=MasterInfo)
def get_master(request: Request, db: Session = Depends(get_session)) -> MasterInfo:
    """The master CV tailoring uses and what was found in it (no LaTeX run)."""
    return describe(request.app.state.cv_config, _profile(db))


@router.get("/pdf")
def get_master_pdf(request: Request) -> Response:
    """The master CV as a PDF (built once per version of the master). Used to apply with the
    original CV when no tailored one exists."""
    path = master_pdf(effective_config(request.app.state.cv_config))
    return Response(
        path.read_bytes(),
        media_type="application/pdf",
        headers={"Content-Disposition": 'inline; filename="CV.pdf"'},
    )


@router.put("", response_model=MasterInfo)
def put_master(
    request: Request, upload: MasterUpload, db: Session = Depends(get_session)
) -> MasterInfo:
    """Import the master .tex and/or its photo. It is checked first; a master that does not parse
    or compile is refused and the previous one stays."""
    return import_master(request.app.state.cv_config, _profile(db), upload)
