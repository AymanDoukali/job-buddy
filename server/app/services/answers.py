from sqlalchemy import select
from sqlalchemy.orm import Session

from app.apply.plan import STABLE_TOPICS, Saved
from app.apply.schemas import AnswerIn, AnswerOut
from app.models import StandingAnswer


def _clean(values: list[str]) -> list[str]:
    return [v.strip() for v in values if v.strip()]


def remember(db: Session, items: list[AnswerIn]) -> list[StandingAnswer]:
    """Save (or update) each answer, per question and, for stable topics, per topic too."""
    saved: list[StandingAnswer] = []
    for item in items:
        value = (item.value or "").strip() or None
        values = _clean(item.values)
        if value is None and not values:
            continue  # nothing was answered
        keys = [f"q:{item.fingerprint}"]
        if item.topic in STABLE_TOPICS:
            keys.append(f"t:{item.topic}")
        for key in keys:
            row = db.scalar(select(StandingAnswer).where(StandingAnswer.key == key))
            if row is None:
                row = StandingAnswer(key=key, label="", topic=item.topic, values=[])
                db.add(row)
            row.label = item.label[:600]
            row.topic = item.topic
            row.value = value
            row.values = values
            saved.append(row)
    db.commit()
    return saved


def all_rows(db: Session) -> list[StandingAnswer]:
    return list(db.scalars(select(StandingAnswer).order_by(StandingAnswer.updated_at.desc())))


def lookup(db: Session) -> dict[str, Saved]:
    """Every saved answer by key, in the shape the planner wants."""
    return {
        row.key: Saved(row.value, list(row.values or []))
        for row in db.scalars(select(StandingAnswer))
    }


def to_out(row: StandingAnswer) -> AnswerOut:
    return AnswerOut(
        id=row.id,
        scope="question" if row.key.startswith("q:") else "topic",
        label=row.label,
        topic=row.topic,
        value=row.value,
        values=list(row.values or []),
        updated_at=row.updated_at,
    )


def forget(db: Session, answer_id: int) -> bool:
    row = db.get(StandingAnswer, answer_id)
    if row is None:
        return False
    db.delete(row)
    db.commit()
    return True
