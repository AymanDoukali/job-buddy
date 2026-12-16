"""Cover letters: write one for a job, keep it (and the user's edits), and print it as a Word file.

One letter per job, stored in `ai_cache` (kind "letter", key derived from the job id): no migration,
and the user's edits live next to what the AI wrote. The identity (name, contact details) is only
read here, when the Word file is made; it never goes to the AI.
"""

import hashlib
import re
from datetime import UTC, date, datetime
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.config import TailorConfig
from app.letter.docx import Sheet, render
from app.letter.pdf import to_pdf
from app.letter.writer import signature, write_letter
from app.matching.texts import profile_items
from app.models import AICache, Job, ProfileVersion
from app.profile_schema import Profile
from app.services.cv import detect_language, safe_filename
from app.services.profile import is_empty, latest_version

KIND = "letter"
_MONTHS = {
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre",
    "en": "January February March April May June July August September October November December",
}
_WORDING = {
    "fr": {
        "subject": "Objet : ",
        "greeting": "Madame, Monsieur,",
        "closing": (
            "Je vous prie d'agréer, Madame, Monsieur, l'expression de mes salutations distinguées."
        ),
        "date": "{city}, le {day}",
        "file": "Lettre",
    },
    "en": {
        "subject": "Subject: ",
        "greeting": "Dear Hiring Team,",
        "closing": "Kind regards,",
        "date": "{city}, {day}",
        "file": "Cover-letter",
    },
}


class LetterOut(BaseModel):
    job_id: int
    language: Literal["fr", "en"]
    company: str  # printed in the recipient block; corrected with the job's Edit form
    city: str
    unit: str
    subject: str
    paragraphs: list[str]
    sources: list[str]  # the profile items the letter rests on
    to_check: list[str]  # what to read twice before sending
    stale: bool  # the job or the profile changed since it was written
    edited: bool  # the user changed the text
    filename: str


class LetterEdits(BaseModel):
    subject: str | None = Field(default=None, max_length=200)
    unit: str | None = Field(default=None, max_length=120)
    paragraphs: list[str] | None = Field(default=None, min_length=1, max_length=12)


def letter_key(job_id: int) -> str:
    return hashlib.sha256(f"{KIND}:{job_id}".encode()).hexdigest()


def _city(place: str | None) -> str:
    """ "54000 Nancy, France" -> "Nancy" (first part, without a postcode)."""
    first = (place or "").split(",")[0].strip()
    return re.sub(r"^\d{4,5}\s*", "", first)


def _out(row: AICache, job: Job, version: int) -> LetterOut:
    d = row.payload
    lang = d["language"]
    return LetterOut(
        job_id=job.id,
        language=lang,
        company=job.company or "",
        city=_city(job.location),
        unit=d["unit"],
        subject=d["subject"],
        paragraphs=d["paragraphs"],
        sources=d["sources"],
        to_check=d["to_check"],
        stale=d["job_hash"] != job.content_hash or d["profile_version"] != version,
        edited=d["edited"],
        filename=f"{_WORDING[lang]['file']}-{safe_filename(job)[3:]}.docx",
    )


def _version_id(db: Session) -> int:
    v = latest_version(db)
    return v.id if v else 0


def get_letter(db: Session, job: Job) -> LetterOut | None:
    row = db.get(AICache, letter_key(job.id))
    return _out(row, job, _version_id(db)) if row else None


def create_letter(
    db: Session,
    client: EdenClient,
    tcfg: TailorConfig,
    job: Job,
    version: ProfileVersion,
    force: bool,
) -> LetterOut:
    """The stored letter when nothing changed (no new spend), else a new one."""
    language = detect_language(job)
    sig = signature(tcfg, language)
    row = db.get(AICache, letter_key(job.id))
    if (
        row is not None
        and not force
        and row.payload["signature"] == sig
        and row.payload["job_hash"] == job.content_hash
        and row.payload["profile_version"] == version.id
    ):
        return _out(row, job, version.id)
    profile = Profile.model_validate(version.data)
    if is_empty(profile):
        raise HTTPException(409, "Your profile is empty")
    written = write_letter(client, tcfg, job, profile_items(profile), language)
    if not written.ok:
        raise HTTPException(422, f"No letter: {written.reason}")
    payload = {
        "language": language,
        "subject": written.subject,
        "unit": written.unit,
        "paragraphs": written.paragraphs,
        "sources": written.sources,
        "to_check": written.to_check,
        "signature": sig,
        "job_hash": job.content_hash,
        "profile_version": version.id,
        "edited": False,
        "created_at": datetime.now(UTC).isoformat(),
    }
    return _store(db, job, version.id, payload)


def _store(db: Session, job: Job, version: int, payload: dict) -> LetterOut:
    row = db.get(AICache, letter_key(job.id))
    if row is None:
        row = AICache(key=letter_key(job.id), kind=KIND, payload=payload)
        db.add(row)
    else:
        row.payload = payload  # a new dict: SQLAlchemy does not see changes inside a JSON value
    db.commit()
    return _out(row, job, version)


def edit_letter(db: Session, job: Job, edits: LetterEdits) -> LetterOut:
    row = db.get(AICache, letter_key(job.id))
    if row is None:
        raise HTTPException(404, "No letter for this job yet")
    payload = dict(row.payload)
    if edits.subject is not None:
        payload["subject"] = edits.subject.strip()
    if edits.unit is not None:
        payload["unit"] = edits.unit.strip()
    if edits.paragraphs is not None:
        paragraphs = [p.strip() for p in edits.paragraphs if p.strip()]
        if not paragraphs:
            raise HTTPException(422, "The letter needs at least one paragraph")
        payload["paragraphs"] = paragraphs
    payload["edited"] = True
    return _store(db, job, _version_id(db), payload)


def _link(profile: Profile, word: str) -> str:
    """The first profile link that names `word` (linkedin), as a full URL."""
    for link in profile.identity.links:
        url = link.url.strip()
        if url and word in f"{link.label} {url}".lower():
            return url if re.match(r"https?://", url) else "https://" + url
    return ""


def _long_date(day: date, language: str) -> str:
    month = _MONTHS[language].split()[day.month - 1]
    return (
        f"{day.day} {month} {day.year}"
        if language == "en"
        else (f"{'1er' if day.day == 1 else day.day} {month} {day.year}")
    )


def docx_for(db: Session, job: Job, today: date | None = None) -> tuple[bytes, str]:
    """The stored letter as a Word file, with the header taken from the profile's identity."""
    row = db.get(AICache, letter_key(job.id))
    version = latest_version(db)
    if row is None or version is None:
        raise HTTPException(404, "No letter for this job yet")
    letter = _out(row, job, version.id)
    profile = Profile.model_validate(version.data)
    ident = profile.identity
    words = _WORDING[letter.language]
    home = _city(ident.location)
    day = _long_date(today or date.today(), letter.language)
    sheet = Sheet(
        language=letter.language,
        name=ident.full_name.strip(),
        link=_link(profile, "linkedin"),
        contact=[c for c in (home, ident.phone.strip(), ident.email.strip()) if c],
        recipient=[x for x in (letter.company, letter.unit, letter.city) if x],
        dateline=words["date"].format(city=home, day=day) if home else day,
        subject=words["subject"] + letter.subject,
        greeting=words["greeting"],
        paragraphs=letter.paragraphs,
        closing=words["closing"],
        signature=ident.full_name.strip(),
    )
    return render(sheet), letter.filename


def pdf_for(db: Session, job: Job) -> tuple[bytes, str]:
    """The same letter as a PDF (Word makes it, so it is the .docx exactly)."""
    data, filename = docx_for(db, job)
    return to_pdf(data), filename.removesuffix(".docx") + ".pdf"
