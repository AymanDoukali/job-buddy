"""The text sent to the AI for a job and for the profile.

The identity block (name, email, phone, links) is never included: matching does not need it, and
it should not leave the machine for no reason.
"""

from dataclasses import dataclass
from datetime import date

from app.models import Job
from app.profile_schema import Profile

JOB_CHARS = 6_000  # a posting's description is cut here, for both embedding and prompts
ITEM_CHARS = 2_500


@dataclass
class ProfileItem:
    id: str
    kind: str  # summary | experience | project | education | skills | languages | certification
    label: str  # readable name shown to the user
    text: str  # what the AI sees
    embed: bool = True  # False for items that say nothing about fit on their own


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def _span(start: str | None, end: str | None) -> str:
    if not start and not end:
        return ""
    return f"{start or '?'} → {end or 'present'}"


def job_text(job: Job, limit: int = JOB_CHARS) -> str:
    head = [f"Title: {job.title}"]
    for label, value in (
        ("Company", job.company),
        ("Location", job.location),
        ("Work mode", job.remote_mode),
        ("Contract", job.employment_type),
    ):
        if value:
            head.append(f"{label}: {value}")
    return "\n".join(head) + "\n\n" + _clip(job.description_text, limit)


def profile_items(profile: Profile) -> list[ProfileItem]:
    items: list[ProfileItem] = []
    if profile.summary.strip():
        items.append(ProfileItem("summary", "summary", "Summary", profile.summary.strip()))
    for e in profile.experiences:
        lines = [f"{e.title} at {e.company} ({e.location}) {_span(e.start, e.end)}".strip()]
        lines += [f"- {b}" for b in e.bullets]
        if e.skills:
            lines.append("Skills: " + ", ".join(e.skills))
        items.append(ProfileItem(e.id, "experience", f"{e.title} — {e.company}", "\n".join(lines)))
    for p in profile.projects:
        lines = [f"Project {p.name} {_span(p.start, p.end)}".strip(), p.description]
        lines += [f"- {b}" for b in p.bullets]
        if p.skills:
            lines.append("Skills: " + ", ".join(p.skills))
        items.append(ProfileItem(p.id, "project", f"Project — {p.name}", "\n".join(lines).strip()))
    for edu in profile.education:
        text = f"{edu.degree} {edu.field} — {edu.school} {_span(edu.start, edu.end)}\n{edu.notes}"
        items.append(ProfileItem(edu.id, "education", f"{edu.degree} — {edu.school}", text.strip()))
    groups = [f"{g.name}: {', '.join(g.items)}" for g in profile.skills if g.items]
    if groups:
        # Not embedded: a bare keyword list vs the posting is what skill coverage already
        # measures, so embedding it too would count the same evidence twice.
        items.append(ProfileItem("skills", "skills", "Skills", "\n".join(groups), embed=False))
    if profile.languages:
        langs = ", ".join(f"{lang.name} ({lang.level})" for lang in profile.languages)
        items.append(ProfileItem("languages", "languages", "Languages", langs, embed=False))
    for c in profile.certifications:
        items.append(
            ProfileItem(c.id, "certification", c.name, f"{c.name} ({c.issuer})", embed=False)
        )
    for item in items:
        item.text = _clip(item.text, ITEM_CHARS)
    return items


def experience_months(
    profile: Profile, today: date | None = None, only_ids: set[str] | None = None
) -> int:
    """Months covered by experiences (overlaps counted once). Includes internships and work-study:
    the user's roles are mostly those, so the rubric is told what the number contains.
    `only_ids` restricts the count to those experiences (the relevant ones)."""
    today = today or date.today()
    spans: list[tuple[int, int]] = []
    for e in profile.experiences:
        if not e.start or (only_ids is not None and e.id not in only_ids):
            continue
        start = int(e.start[:4]) * 12 + int(e.start[5:7])
        end = int(e.end[:4]) * 12 + int(e.end[5:7]) if e.end else today.year * 12 + today.month
        if end >= start:
            spans.append((start, end))
    total, last_end = 0, None
    for start, end in sorted(spans):
        if last_end is None or start > last_end:
            total += end - start + 1
            last_end = end
        elif end > last_end:
            total += end - last_end
            last_end = end
    return total
