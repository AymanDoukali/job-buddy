from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Application, ApplicationEvent, Job, JobMatch
from app.schemas import ApplicationIn, ApplicationOut, ApplicationRow, EventIn, EventOut

DEFAULT_STATUS = "saved"


def _utc(value: datetime | None) -> datetime | None:
    """SQLite hands datetimes back without a zone; everything we store is UTC."""
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _row(db: Session, job_id: int) -> Application | None:
    return db.scalar(select(Application).where(Application.job_id == job_id))


def events_for(db: Session, job_id: int) -> list[ApplicationEvent]:
    return list(
        db.scalars(
            select(ApplicationEvent)
            .where(ApplicationEvent.job_id == job_id)
            .order_by(ApplicationEvent.at.desc(), ApplicationEvent.id.desc())
        )
    )


def _event_out(event: ApplicationEvent) -> EventOut:
    out = EventOut.model_validate(event)
    out.at = _utc(event.at)  # type: ignore[assignment]
    return out


def to_out(db: Session, job_id: int) -> ApplicationOut:
    """The application of a job, or the default "saved" one when the user has declared nothing."""
    row = _row(db, job_id)
    events = [_event_out(e) for e in events_for(db, job_id)]
    if row is None:
        return ApplicationOut(
            job_id=job_id,
            status=DEFAULT_STATUS,
            applied_at=None,
            notes="",
            cv_kind=None,
            cv_draft_id=None,
            score_at_apply=None,
            profile_version=None,
            updated_at=None,
            events=events,
        )
    return ApplicationOut(
        job_id=job_id,
        status=row.status,  # type: ignore[arg-type]
        applied_at=_utc(row.applied_at),
        notes=row.notes or "",
        cv_kind=row.cv_kind,  # type: ignore[arg-type]
        cv_draft_id=row.cv_draft_id,
        score_at_apply=row.score_at_apply,
        profile_version=row.profile_version,
        updated_at=_utc(row.updated_at),
        events=events,
    )


def newest_match(db: Session, job_id: int) -> JobMatch | None:
    return db.scalar(
        select(JobMatch)
        .where(JobMatch.job_id == job_id)
        .order_by(JobMatch.profile_version.desc())
        .limit(1)
    )


def save(db: Session, job_id: int, data: ApplicationIn) -> ApplicationOut:
    """Apply what the user declared. A changed status adds a timeline entry; becoming "applied"
    stamps the date (unless given) and remembers the CV used and the score at that moment."""
    sent = data.model_fields_set
    row = _row(db, job_id)
    previous = row.status if row else DEFAULT_STATUS
    when = _utc(data.at) or datetime.now(UTC)
    if row is None:
        row = Application(job_id=job_id, status=DEFAULT_STATUS, notes="")
        db.add(row)

    if "notes" in sent:
        row.notes = data.notes
    if "applied_at" in sent:
        row.applied_at = _utc(data.applied_at)

    if "status" in sent and data.status != previous:
        row.status = data.status
        db.add(
            ApplicationEvent(
                job_id=job_id,
                kind="status_change",
                from_status=previous,
                to_status=data.status,
                note=(data.note or "").strip() or None,
                at=when,
            )
        )
        if data.status == "applied":
            if row.applied_at is None:
                row.applied_at = when
            match = newest_match(db, job_id)
            if match is not None:
                row.score_at_apply = match.score
                row.profile_version = match.profile_version
    if data.cv_kind is not None and (row.status == "applied" or "status" not in sent):
        row.cv_kind = data.cv_kind
        row.cv_draft_id = data.cv_draft_id if data.cv_kind == "tailored" else None
    db.commit()
    return to_out(db, job_id)


def add_event(db: Session, job_id: int, data: EventIn) -> ApplicationOut:
    db.add(
        ApplicationEvent(
            job_id=job_id,
            kind="note",
            note=data.note.strip(),
            at=_utc(data.at) or datetime.now(UTC),
        )
    )
    db.commit()
    return to_out(db, job_id)


def delete_event(db: Session, job_id: int, event_id: int) -> bool:
    event = db.get(ApplicationEvent, event_id)
    if event is None or event.job_id != job_id:
        return False
    db.delete(event)
    db.commit()
    return True


def remove_for_job(db: Session, job_id: int) -> None:
    """Part of deleting a job (SQLite FKs are off, so nothing cascades). The caller commits."""
    db.execute(delete(ApplicationEvent).where(ApplicationEvent.job_id == job_id))
    db.execute(delete(Application).where(Application.job_id == job_id))


def list_rows(db: Session, limit: int = 500) -> list[ApplicationRow]:
    """Every job the user declared something about, most recently active first."""
    apps = list(db.scalars(select(Application)))
    if not apps:
        return []
    ids = [a.job_id for a in apps]
    jobs = {j.id: j for j in db.scalars(select(Job).where(Job.id.in_(ids)))}

    last_event: dict[int, datetime] = {}
    for event in db.scalars(select(ApplicationEvent).where(ApplicationEvent.job_id.in_(ids))):
        at = _utc(event.at)
        if at is not None and (event.job_id not in last_event or at > last_event[event.job_id]):
            last_event[event.job_id] = at

    scores: dict[int, int] = {}
    matches = db.scalars(
        select(JobMatch).where(JobMatch.job_id.in_(ids)).order_by(JobMatch.profile_version.desc())
    )
    for match in matches:
        scores.setdefault(match.job_id, match.score)

    rows: list[ApplicationRow] = []
    for app in apps:
        job = jobs.get(app.job_id)
        if job is None:  # a leftover of a job deleted by other means: ignore it
            continue
        touched = _utc(app.updated_at) or datetime.now(UTC)
        activity = max(touched, last_event.get(app.job_id, touched))
        rows.append(
            ApplicationRow(
                job_id=app.job_id,
                title=job.title,
                company=job.company,
                site=job.site,  # type: ignore[arg-type]
                location=job.location,
                source_url=job.source_url,
                status=app.status,  # type: ignore[arg-type]
                applied_at=_utc(app.applied_at),
                notes=app.notes or "",
                score=scores.get(app.job_id),
                cv_kind=app.cv_kind,  # type: ignore[arg-type]
                last_activity=activity,
            )
        )
    rows.sort(key=lambda r: r.last_activity, reverse=True)
    return rows[:limit]
