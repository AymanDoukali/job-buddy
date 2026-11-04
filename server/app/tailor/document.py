"""The candidate's data as one readable document, and the room the master CV gives each part.

Everything the profile holds about experiences, projects and skills goes in: the writer picks.
The master CV only says how much room each part has and how it reads today. No fact ids: entries
keep a short ref (E1, P3) so the answer can be mapped back. Identity and preferences never go in."""

from dataclasses import dataclass

from app.cv.facts import PoolEntry, build_pool
from app.cv.latex import MasterCv, split_items, unescape
from app.matching.skills import canon, split_skills
from app.profile_schema import Profile
from app.tailor.schemas import TailorColumn


@dataclass
class Material:
    document: str  # what the writer reads
    budget: str  # the room of each part, from the master
    pool: list[PoolEntry]
    columns: list[TailorColumn]  # the master's Skills columns
    master_profil: str | None
    skill_pool: dict[str, str]  # canonical skill -> display spelling
    sources: list[str]  # every text of the data and the master (where a figure may come from)


def _items(raw: str) -> list[str]:
    return [i.strip() for i in unescape(raw).split("·") if i.strip()]


def master_bullets(master: MasterCv, e: PoolEntry) -> list[str]:
    if e.call is None:
        return []
    raw = e.call.args[4] if e.kind == "experience" else e.call.args[2]
    return [unescape(i) for i in split_items(raw)]


def _skill_pool(profile: Profile, columns: list[TailorColumn]) -> dict[str, str]:
    pool: dict[str, str] = {}
    groups = [c.items for c in columns] + [g.items for g in profile.skills]
    groups += [e.skills for e in [*profile.experiences, *profile.projects]]
    for items in groups:
        for item in split_skills(items):
            pool.setdefault(canon(item), item)
    return pool


def _head(e: PoolEntry) -> str:
    parts = [e.ref, e.title, e.subtitle, (e.dates + (" (ongoing)" if e.ongoing else "")).strip()]
    return "### " + " | ".join(p for p in parts if p)


def _budget(master: MasterCv, pool: list[PoolEntry], columns, profil, max_projects) -> str:
    exps = [
        f"{e.ref} {len(master_bullets(master, e))} bullets" for e in pool if e.kind == "experience"
    ]
    lines = [f"- Experiences: {', '.join(exps)} (one more where the job warrants it)"]
    n = len(master.projects)
    lines.append(
        f"- Projects: {n or 2} (fewer if the others do not fit the job, at most {max_projects}), "
        "1 bullet each, 2 for a project that matters a lot for this job"
    )
    if profil:
        lines.append(f"- Profil: at most {len(profil)} characters")
    if columns:
        labels = ", ".join(f'"{c.label}"' for c in columns)
        lines.append(
            f"- Skills: {len(columns)} columns, labels {labels}, about as many items as now"
        )
    return "\n".join(lines)


def build(profile: Profile, master: MasterCv, max_projects: int) -> Material:
    pool = build_pool(profile, master)
    columns = [
        TailorColumn(label=unescape(c.args[0]), items=_items(c.args[1])) for c in master.skillcats
    ]
    profil = unescape(master.profile.args[0]) if master.profile else None
    skill_pool = _skill_pool(profile, columns)

    lines = ["# CANDIDATE DATA", "", "## EXPERIENCES (keep all of them, in this order)"]
    for e in (e for e in pool if e.kind == "experience"):
        lines.append(_head(e))
        if e.skills:
            lines.append("Skills: " + ", ".join(e.skills))
        lines += [f"- {f.text}" for f in e.facts if f.kind == "bullet"]
    lines += ["", f"## PROJECTS (choose up to {max_projects})"]
    for e in (e for e in pool if e.kind == "project"):
        lines.append(_head(e))
        if e.stack or e.skills:
            lines.append("Stack: " + ", ".join(e.stack or e.skills))
        lines += [f"About: {f.text}" for f in e.facts if f.kind == "context"]
        lines += [f"- {f.text}" for f in e.facts if f.kind == "bullet"]
    groups = [g for g in profile.skills if g.items]
    lines += ["", "## SKILLS"]
    lines += [f"{g.name}: {', '.join(g.items)}" for g in groups] or [", ".join(skill_pool.values())]
    education = [
        " ".join(f"- {e.degree} {e.field} — {e.school} ({span}) {e.notes}".split())
        for e in profile.education
        if (span := f"{e.start or '?'} → {e.end or 'now'}")
    ]
    if education:
        lines += ["", "## EDUCATION (context only, not part of the answer)", *education]

    lines += ["", "# CURRENT CV (reference for length, structure and tone only)"]
    if profil:
        lines.append(f"Profil: {profil}")
    for e in (e for e in pool if e.call is not None):
        lines.append(f"{e.ref} ({e.title}):")
        lines += [f"- {b}" for b in master_bullets(master, e)]
    if columns:
        lines.append("Skills: " + " | ".join(f"{c.label}: {', '.join(c.items)}" for c in columns))

    sources = [f.text for e in pool for f in e.facts]
    sources += [b for e in pool for b in master_bullets(master, e)]
    sources += [t for e in pool for t in (e.title, e.subtitle, e.dates, *e.skills)]
    sources += [*education, profil or ""]
    return Material(
        document="\n".join(lines),
        budget=_budget(master, pool, columns, profil, max_projects),
        pool=pool,
        columns=columns,
        master_profil=profil,
        skill_pool=skill_pool,
        sources=sources,
    )
