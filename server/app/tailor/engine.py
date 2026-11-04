"""Tailoring in one call: the candidate's data and the posting go to the writer, its CV comes back,
code maps it onto the master, flags figures the data never states, and fits the page."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from app.ai import EdenClient
from app.config import CvConfig, TailorConfig
from app.cv.compiler import Build
from app.cv.errors import CvError
from app.cv.facts import PoolEntry, unmatched_master_experiences
from app.cv.latex import MasterCv
from app.matching.skills import canon, split_skills
from app.matching.texts import job_text
from app.models import Job
from app.profile_schema import Profile
from app.tailor.document import Material, build, master_bullets
from app.tailor.fit import fit
from app.tailor.guard import new_figures
from app.tailor.prompt import messages
from app.tailor.render import render
from app.tailor.schemas import (
    TailorBody,
    TailorBullet,
    TailorColumn,
    TailorEntry,
    TailorProfil,
    TailorSkills,
    WriteAnswer,
    WrittenEntry,
)

MAX_BULLETS = 6  # per entry; the fit keeps what the page holds


@dataclass
class Draft:
    entries: list[TailorEntry]
    profil: TailorProfil | None
    skills: TailorSkills | None
    to_check: list[str]
    notes: list[str]
    stats: dict[str, float]
    build: Build
    cost: float | None


def _clean(text: str) -> str:
    return " ".join(text.split()).lstrip("-•· ")


def _entry(e: PoolEntry, written: WrittenEntry | None, master: MasterCv) -> TailorEntry:
    sources = (
        [f.text for f in e.facts] + master_bullets(master, e) + [e.title, e.subtitle, *e.skills]
    )
    texts = [t for t in (_clean(b) for b in (written.bullets if written else [])) if t]
    bullets = [
        TailorBullet(
            id=f"{e.ref}.b{n}",
            text=t,
            included=True,
            priority=max(1, 5 - n + 1),
            figures=new_figures(t, sources),
        )
        for n, t in enumerate(dict.fromkeys(texts[:MAX_BULLETS]), start=1)
    ]
    return TailorEntry(
        id=e.id,
        ref=e.ref,
        kind=e.kind,
        title=e.title,
        subtitle=e.subtitle,
        master_index=e.master_index,
        included=True,
        use="tailored" if bullets else "master",
        stack=(e.stack or e.skills[:6]) if e.kind == "project" else [],
        bullets=bullets,
        master_bullets=master_bullets(master, e),
    )


def _entries(answer: WriteAnswer, m: Material, master: MasterCv, max_projects: int, notes):
    by_ref = {e.ref: e for e in m.pool}
    written = {w.ref.strip(): w for w in [*answer.experiences, *answer.projects]}
    entries = []
    for e in (e for e in m.pool if e.kind == "experience"):
        entry = _entry(e, written.get(e.ref), master)
        if entry.use == "master":
            notes.append(f"{e.title}: the writer gave no bullet, so the master's are kept.")
        entries.append(entry)
    chosen = [w.ref.strip() for w in answer.projects]
    refs = [r for r in dict.fromkeys(chosen) if r in by_ref and by_ref[r].kind == "project"]
    for ref in refs[:max_projects]:
        entry = _entry(by_ref[ref], written[ref], master)
        if entry.bullets:
            entries.append(entry)
    return entries


def _skills(answer: WriteAnswer, m: Material) -> TailorSkills | None:
    if not m.columns:
        return None
    skills = TailorSkills(master=m.columns)
    if len(answer.skills) != len(m.columns):
        skills.use = "master"
        return skills
    columns, seen = [], set()
    for col, orig in zip(answer.skills, m.columns, strict=True):
        items = []
        for item in split_skills(col.items):
            if canon(item) in seen:
                continue
            seen.add(canon(item))
            items.append(m.skill_pool.get(canon(item), item))
            if canon(item) not in m.skill_pool:
                skills.outside.append(item)
        columns.append(
            TailorColumn(label=col.label.strip() or orig.label, items=items or orig.items)
        )
    skills.tailored = columns
    return skills


def tailor(
    client: EdenClient,
    job: Job,
    profile: Profile,
    master: MasterCv,
    base: Build,
    compile_: Callable[[str], Build],
    cfg: CvConfig,
    tcfg: TailorConfig,
    language: str,
) -> Draft:
    started = time.monotonic()
    m = build(profile, master, cfg.max_projects)
    if not any(e.kind == "experience" for e in m.pool):
        raise CvError(
            "master-unreadable",
            "None of the master CV's experiences matches your profile (compared by their dates).",
        )
    notes: list[str] = []
    if skipped := unmatched_master_experiences(profile, master):
        notes.append(
            "These master experiences match none of your profile's, so they are left exactly as "
            "they are: " + ", ".join(skipped) + "."
        )
    answer, chat = client.chat_json(
        messages(m, job_text(job), language, cfg.max_projects),
        WriteAnswer,
        model=tcfg.model,
        temperature=tcfg.temperature,
        timeout=tcfg.timeout_seconds,
        max_tokens=tcfg.max_output_tokens,
    )

    entries = _entries(answer, m, master, cfg.max_projects, notes)
    profil = None
    if m.master_profil:
        text = _clean(answer.profil)
        profil = TailorProfil(
            master=m.master_profil,
            text=text or None,
            use="tailored" if text else "master",
            figures=new_figures(text, m.sources),
        )
    skills = _skills(answer, m)

    compiles = 0

    def compile_now() -> Build:
        nonlocal compiles
        compiles += 1
        return compile_(render(master, entries, profil, skills))

    built, fit_notes = fit(entries, profil, skills, base, compile_now)
    return Draft(
        entries=entries,
        profil=profil,
        skills=skills,
        to_check=[t for t in (_clean(x) for x in answer.to_check) if t],
        notes=notes + fit_notes,
        stats={
            "calls": 1,
            "tokens_in": chat.prompt_tokens or 0,
            "tokens_out": chat.completion_tokens or 0,
            "ms": round((time.monotonic() - started) * 1000),
            "compiles": compiles,
        },
        build=built,
        cost=chat.cost,
    )


def plain_text(body: TailorBody | Draft, *, master: bool = False) -> str:
    """The CV as plain text, as it is on the page (`master`: what the master says instead)."""
    lines: list[str] = []
    if body.profil is not None:
        p = body.profil
        lines += ["PROFIL", p.master if master or p.use == "master" else p.text or "", ""]
    if body.skills is not None:
        cols = body.skills.master if master else body.skills.columns
        lines += ["SKILLS", *[f"{c.label}: {', '.join(c.items)}" for c in cols], ""]
    for kind, title in (("experience", "EXPERIENCE"), ("project", "PROJECTS")):
        shown = [
            e
            for e in body.entries
            if e.kind == kind and (e.master_index is not None if master else e.included)
        ]
        if not shown:
            continue
        lines.append(title)
        for e in shown:
            lines.append(f"{e.title} | {e.subtitle}".strip(" |"))
            if master or e.use == "master":
                lines += [f"  - {b}" for b in e.master_bullets]
            else:
                lines += [f"  - {b.text}" for b in e.bullets if b.included]
        lines.append("")
    return "\n".join(lines).strip()
