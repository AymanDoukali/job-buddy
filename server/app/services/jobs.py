import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job
from app.schemas import JobIn, JobUpdate

_REQUIRED_TEXT = {"title", "description_text"}

# Query params that never identify a job; dropped when comparing URLs.
_TRACKING_PARAMS = re.compile(
    r"^(utm_.*|fbclid|gclid|ref|refid|trk|trackingid|src|source|from|origin|lipi|midtoken)$", re.I
)
# Params that DO identify the job on sites that keep the id in the query string.
_ID_PARAMS = {"jk", "vjk", "currentjobid", "gh_jid", "jobid", "id", "job", "jid"}


def normalize_url(url: str) -> str:
    """Stable form of a URL for dedupe: no fragment, tracking params or trailing slash."""
    parts = urlsplit(url.strip())
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if k.lower() in _ID_PARAMS or not _TRACKING_PARAMS.match(k)
    ]
    query.sort()
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, urlencode(query), ""))


def _norm_text(s: str | None) -> str:
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def content_hash(job: JobIn | JobUpdate) -> str:
    """Hash of what makes a posting the same posting, independent of URL."""
    raw = "\n".join(
        [_norm_text(job.title), _norm_text(job.company), _norm_text(job.description_text)[:4000]]
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def upsert_job(db: Session, data: JobIn) -> tuple[Job, bool]:
    canonical = normalize_url(data.canonical_url or data.source_url)
    chash = content_hash(data)

    job = db.scalar(select(Job).where(Job.canonical_url == canonical))
    if job is None:
        job = db.scalar(select(Job).where(Job.content_hash == chash))
    created = job is None
    fields = data.model_dump(exclude={"canonical_url"})
    if job is None:
        job = Job(canonical_url=canonical, content_hash=chash, **fields)
        db.add(job)
    elif not job.user_edited:
        for field, value in fields.items():
            setattr(job, field, value)
        job.canonical_url = canonical
        job.content_hash = chash
    # A job the user corrected keeps their text: analysing the same page again must not undo it.
    db.commit()
    db.refresh(job)
    return job, created


def update_job(db: Session, job: Job, data: JobUpdate) -> Job:
    """Apply the user's corrections; the new content hash makes older scores and CVs stale."""
    fields = data.model_dump()
    for field, value in fields.items():
        if isinstance(value, str):
            value = value.strip()
            if field not in _REQUIRED_TEXT:
                value = value or None
        setattr(job, field, value)
    job.content_hash = content_hash(data)
    job.description_html = None  # no longer matches the edited text
    job.user_edited = True
    job.confidence = "high"  # the user has reviewed the fields, so preferences can rely on them
    db.commit()
    db.refresh(job)
    return job
