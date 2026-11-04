"""The whole tailoring in one place: facts -> one writing call -> the checks -> one fact-checking
call -> page fit.

The writer failing stops the draft (there is nothing to show). The auditor failing only costs its
reassurance: a rewrite is then kept only as far as the writer's own declaration allows."""

import time
from collections.abc import Callable
from dataclasses import dataclass

from app.ai import EdenClient
from app.ai.eden import AIError
from app.config import CvConfig, Faithfulness, TailorConfig
from app.cv.compiler import Build
from app.cv.errors import CvError
from app.cv.facts import PoolEntry, build_pool, describe_pool, unmatched_master_experiences
from app.cv.latex import MasterCv, unescape
from app.matching.normalize import contains_term, fold
from app.matching.skills import canon, split_skills
from app.matching.texts import job_text
from app.models import Job
from app.profile_schema import Profile
from app.tailor.audit import decide, run_audit
from app.tailor.fit import fit
from app.tailor.guard import new_figures, new_names
from app.tailor.prompt import AuditItem, WriteInput, write_messages
from app.tailor.render import render
from app.tailor.schemas import (
    TailorAnalysis,
    TailorBody,
    TailorBullet,
    TailorColumn,
    TailorEntry,
    TailorKeywordHit,
    TailorProfil,
    TailorSkills,
    TailorSuggestion,
    Verdict,
    WriteAnswer,
    WrittenBullet,
)

MAX_BULLET_FACTS = 2  # a bullet merges at most two facts
MAX_BULLETS = {"experience": 5, "project": 3}
MAX_EXTRA_SKILLS = 6  # skills outside the profile's pool that bold/stretch may propose
MAX_SUGGESTIONS = 8


@dataclass
class Draft:
    analysis: TailorAnalysis
    keywords: list[TailorKeywordHit]
    entries: list[TailorEntry]
    profil: TailorProfil | None
    skills: TailorSkills | None
    suggestions: list[TailorSuggestion]
    notes: list[str]
    audited: bool
    stats: dict[str, float]
    build: Build
    cost: float | None


# -- what the writer is given ---------------------------------------------------------------
def _items(raw: str) -> list[str]:
    return [i.strip() for i in unescape(raw).split("·") if i.strip()]


def _master_columns(master: MasterCv) -> list[TailorColumn]:
    return [
        TailorColumn(label=unescape(c.args[0]), items=_items(c.args[1])) for c in master.skillcats
    ]


def _skill_pool(profile: Profile, columns: list[TailorColumn]) -> dict[str, str]:
    """canonical skill -> display spelling: the master's own spellings first, then the profile's."""
    pool: dict[str, str] = {}
    for item in (i for c in columns for i in c.items):
        pool.setdefault(canon(item), item)
    sources = [g.items for g in profile.skills] + [
        e.skills for e in [*profile.experiences, *profile.projects]
    ]
    for items in sources:
        for item in split_skills(items):
            pool.setdefault(canon(item), item)
    return pool


def _education(profile: Profile) -> dict[str, str]:
    out = {}
    for n, e in enumerate(profile.education, start=1):
        span = f"{e.start or ''}–{e.end or ''}".strip("–")
        out[f"EDU{n}"] = " ".join(f"{e.degree} {e.field} — {e.school} ({span}) {e.notes}".split())
    return out


def _fact_texts(pool: list[PoolEntry]) -> dict[str, str]:
    return {f.id: f.text for e in pool for f in e.facts}


# -- the checks on what the writer returned -----------------------------------------------------
def _bullet(e: PoolEntry, wb: WrittenBullet, n: int, level: Faithfulness, seen: set[str]):
    """-> (TailorBullet, AuditItem | None, names). `names` are technical names the facts lack,
    kept for the audit to judge when the level allows inferences."""
    facts = [
        f for i in dict.fromkeys(wb.supporting_fact_ids) if (f := e.fact(i)) and f.kind == "bullet"
    ]
    facts = facts[:MAX_BULLET_FACTS]
    text = " ".join(wb.text.split())
    if not facts or not text or fold(text) in seen:
        return None
    seen.add(fold(text))
    context = [f for f in e.facts if f.kind == "context"]
    first = facts[0]
    original = unescape(first.latex) if first.latex else first.text
    sources = [f.text for f in [*facts, *context]] + [unescape(f.latex) for f in facts if f.latex]
    problems = []
    if figures := new_figures(text, sources):
        problems.append("Figure(s) not in the facts: " + ", ".join(figures))
    names = new_names(text, [*sources, *e.known_terms()])
    if names and level in ("strict", "balanced"):
        problems.append("Name(s) not in the facts: " + ", ".join(names))
        names = []
    bullet = TailorBullet(
        id=f"{e.ref}.b{n}",
        facts=[f.id for f in facts],
        source_texts=[f.text for f in facts],
        original=original,
        original_latex=first.latex,
        text=text,
        use="tailored",
        included=False,
        priority=max(1, min(5, wb.priority)),
        problems=problems,
        reason=wb.transformation_reason,
        improved=wb.materially_improved,
    )
    if problems or fold(text) == fold(original):
        bullet.use = "original"
        return bullet, None, []
    item = AuditItem(
        key=bullet.id,
        kind="bullet",
        text=text,
        cited=[f"{f.id}: {f.text}" for f in facts],
        context=[f"{f.id}: {f.text}" for f in context],
        skills=e.skills,
        original=original if first.latex else None,
        claims=wb.claims,
    )
    return bullet, item, names


def _fallback(e: PoolEntry) -> list[TailorBullet]:
    """An experience the writer left out keeps what the master says about it."""
    return [
        TailorBullet(
            id=f"{e.ref}.b{n}", facts=[f.id], source_texts=[f.text], original=unescape(f.latex),
            original_latex=f.latex, text=unescape(f.latex), use="original", included=False,
            priority=3,
        )
        for n, f in enumerate((f for f in e.facts if f.kind == "bullet" and f.latex), start=1)
    ]  # fmt: skip


def _entries(answer, pool, cfg, level, notes):
    """-> (entries, audit items, bullets by key, names to judge by key)."""
    by_ref = {e.ref: e for e in pool}
    written = {}
    for we in answer.entries:
        if we.ref in by_ref and we.ref not in written:
            written[we.ref] = we
    refs = [e.ref for e in pool if e.kind == "experience"]
    refs += [r for r in written if by_ref[r].kind == "project"][: cfg.max_projects]
    entries, items, bullets, names = [], [], {}, {}
    for ref in refs:
        e = by_ref[ref]
        seen: set[str] = set()
        made = []
        for wb in (written[ref].bullets if ref in written else [])[: MAX_BULLETS[e.kind]]:
            if (r := _bullet(e, wb, len(made) + 1, level, seen)) is not None:
                made.append(r)
        if not made and e.kind == "experience":
            notes.append(f"{e.title}: the writer gave no usable bullet; the master's are kept.")
            made = [(b, None, []) for b in _fallback(e)]
        for b, item, nm in made:
            bullets[b.id] = b
            if item:
                items.append(item)
            if nm:
                names[b.id] = nm
        if made:
            entries.append(TailorEntry(
                id=e.id, ref=e.ref, kind=e.kind, title=e.title, subtitle=e.subtitle,
                master_index=e.master_index, included=True,
                stack=(e.stack or e.skills[:6]) if e.kind == "project" else [],
                bullets=[b for b, _, _ in made],
            ))  # fmt: skip
    return entries, items, bullets, names


def _profil(answer, ctx, level, notes):
    """-> (TailorProfil | None, AuditItem | None)."""
    if ctx["profil"] is None:
        return None, None
    wp = answer.profil
    text = " ".join(wp.text.split())
    profil = TailorProfil(original=ctx["profil"], text=text or None)
    if not text:
        return profil, None
    problems = []
    if figures := new_figures(text, ctx["profil_sources"]):
        problems.append("Figure(s) not in the facts: " + ", ".join(figures))
    names = new_names(text, [*ctx["profil_sources"], ctx["target_title"]])
    if names and level in ("strict", "balanced"):
        problems.append("Name(s) not in the facts: " + ", ".join(names))
    if problems:
        profil.problems = problems
        return profil, None
    cited = [
        f"{i}: {ctx['facts'][i]}"
        for i in dict.fromkeys(wp.supporting_fact_ids)
        if i in ctx["facts"]
    ]
    item = AuditItem(
        key="profil",
        kind="profil",
        text=text,
        cited=cited,
        original=ctx["profil"],
        claims=wp.claims,
    )
    return profil, item


def _skills(answer, ctx, level):
    """-> (TailorSkills | None, AuditItems for skills outside the pool, {key: (column, item)})."""
    original = ctx["columns"]
    if not original:
        return None, [], {}
    skills = TailorSkills(original=original)
    if len(answer.skills) != len(original):
        skills.problems.append(
            "The writer returned another number of columns; the master's are kept."
        )
        return skills, [], {}
    pool, seen, extra = ctx["skill_pool"], set(), {}
    columns = []
    for col, orig in zip(answer.skills, original, strict=True):
        items = []
        for raw in split_skills(col.items):
            key = canon(raw)
            if key in seen:
                continue
            seen.add(key)
            if key in pool:
                items.append(pool[key])
            elif level in ("bold", "stretch") and len(extra) < MAX_EXTRA_SKILLS:
                extra[f"S:{key}"] = (len(columns), raw)
                items.append(raw)
            else:
                skills.problems.append(f"{raw}: not one of your skills, left out.")
        columns.append(
            TailorColumn(label=col.label.strip() or orig.label, items=items or orig.items)
        )
    skills.tailored = columns
    skills.use = "tailored" if columns != original else "original"
    audit = [
        AuditItem(key=k, kind="skill", text=raw, cited=[], claims=[])
        for k, (_, raw) in extra.items()
    ]
    return skills, audit, extra


# -- the whole run -------------------------------------------------------------------------------
def tailor(
    client: EdenClient,
    job: Job,
    profile: Profile,
    master: MasterCv,
    base: Build,
    compile_: Callable[[str], Build],
    cfg: CvConfig,
    tcfg: TailorConfig,
    level: Faithfulness,
    language: str,
) -> Draft:
    started = time.monotonic()
    pool = build_pool(profile, master)
    if not any(e.kind == "experience" for e in pool):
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

    columns = _master_columns(master)
    master_profil = unescape(master.profile.args[0]) if master.profile else None
    skill_pool = _skill_pool(profile, columns)
    education = _education(profile)
    facts = _fact_texts(pool)
    write = WriteInput(
        language=language,
        level=level,
        company=job.company or "",
        posting=job_text(job),
        facts=describe_pool(pool),
        education="\n".join(f"{k}: {v}" for k, v in education.items()),
        profile_skills=", ".join(skill_pool.values()),
        master_profil=master_profil or "",
        master_skills="\n".join(f"{c.label}: {', '.join(c.items)}" for c in columns),
        n_columns=len(columns),
        max_projects=cfg.max_projects,
        profil_chars=max(200, round(len(master_profil) * 1.15)) if master_profil else 330,
    )
    answer, chat = client.chat_json(
        write_messages(write),
        WriteAnswer,
        model=tcfg.model,
        temperature=tcfg.temperature,
        timeout=tcfg.timeout_seconds,
        max_tokens=tcfg.max_output_tokens,
    )
    chats = [chat]

    entries, items, bullets, names = _entries(answer, pool, cfg, level, notes)
    profil_sources = [
        *facts.values(), *[unescape(f.latex) for e in pool for f in e.facts if f.latex],
        *education.values(), master_profil or "", *skill_pool.values(),
        *[t for e in pool for t in (*e.known_terms(), e.dates)],
    ]  # fmt: skip
    ctx = {
        "profil": master_profil, "profil_sources": profil_sources, "facts": {**facts, **education},
        "target_title": answer.analysis.target_title, "columns": columns, "skill_pool": skill_pool,
    }  # fmt: skip
    profil, profil_item = _profil(answer, ctx, level, notes)
    skills, skill_items, extra = _skills(answer, ctx, level)
    items += [i for i in (profil_item, *skill_items) if i]

    # -- fact-check what the checks could not settle ----------------------------------------------
    verdicts: dict[str, Verdict] = {}
    audited = False
    if items and tcfg.audit:
        profile_facts = "\n".join(
            [f"{k}: {v}" for k, v in {**facts, **education}.items()] + [master_profil or ""]
        )
        try:
            verdicts, chat2 = run_audit(client, items, level, profile_facts, tcfg)
            chats.append(chat2)
            audited = True
        except AIError as e:
            notes.append(
                f"The fact-checker could not be reached ({e.message}): only what the writer "
                "declared itself was used, and anything declared beyond the level was dropped."
            )
    for item in items:
        d = decide(level, item, verdicts.get(item.key))
        if item.kind == "bullet":
            b = bullets[item.key]
            b.audited = d.audited
            if d.kept and not d.audited and item.key in names:
                d.kept, d.problem = (
                    False,
                    "Name(s) not in the facts and not checked: " + ", ".join(names[item.key]),
                )
            if d.kept:
                b.flags = d.flags
            else:
                b.use, b.problems = "original", [*b.problems, d.problem or ""]
        elif item.kind == "profil" and profil is not None:
            profil.audited, profil.flags = d.audited, d.flags
            profil.use = "tailored" if d.kept else "original"
            profil.problems = [] if d.kept else [d.problem or ""]
        elif item.kind == "skill" and skills is not None and skills.tailored is not None:
            col, raw = extra[item.key]
            if d.kept:
                skills.flags += d.flags
            else:
                skills.tailored[col].items = [i for i in skills.tailored[col].items if i != raw]
                skills.problems.append(f"{raw}: {d.problem}")
            skills.audited = skills.audited or d.audited

    _drop_duplicates(entries)

    # -- the page -------------------------------------------------------------------------------
    compiles = 0

    def compile_now() -> Build:
        nonlocal compiles
        compiles += 1
        return compile_(render(master, entries, profil, skills))

    build, fit_notes = fit(entries, profil, skills, base, compile_now)
    notes += fit_notes

    hits = keyword_hits(
        master, entries, profil, skills, [(k.term, k.must) for k in answer.analysis.keywords]
    )
    known = [c.cost for c in chats if c.cost is not None]
    stats = {
        "calls": len(chats),
        "tokens_in": sum(c.prompt_tokens or 0 for c in chats),
        "tokens_out": sum(c.completion_tokens or 0 for c in chats),
        "ms": round((time.monotonic() - started) * 1000),
        "compiles": compiles,
    }
    return Draft(
        analysis=answer.analysis,
        keywords=hits,
        entries=entries,
        profil=profil,
        skills=skills,
        suggestions=answer.suggestions[:MAX_SUGGESTIONS] if level == "stretch" else [],
        notes=notes,
        audited=audited,
        stats=stats,
        build=build,
        cost=sum(known) if known else None,
    )


def _drop_duplicates(entries: list[TailorEntry]) -> None:
    """A refused rewrite falls back to its fact's own wording. If another bullet of the entry
    already says that fact, the fallback would only repeat it, so it is not offered."""
    for e in entries:
        said = {b.facts[0] for b in e.bullets if b.use == "tailored"}
        kept = []
        for b in e.bullets:
            if b.use == "original":
                if b.facts[0] in said:
                    continue
                said.add(b.facts[0])
            kept.append(b)
        e.bullets = kept


def _words_of(source: str) -> str:
    """The text of a LaTeX document's body, folded for whole-word matching."""
    return fold(unescape(source[source.find(r"\begin{document}") :]))


def keyword_hits(
    master: MasterCv,
    entries: list[TailorEntry],
    profil: TailorProfil | None,
    skills: TailorSkills | None,
    keywords: list[tuple[str, bool]],
) -> list[TailorKeywordHit]:
    """Which of the posting's keywords the master says today, and which the tailored CV says."""
    before = _words_of(master.source)
    after = _words_of(render(master, entries, profil, skills))
    return [
        TailorKeywordHit(
            term=term,
            must=must,
            in_master=contains_term(before, fold(term)),
            in_cv=contains_term(after, fold(term)),
        )
        for term, must in keywords
    ]


def plain_text(body: TailorBody | Draft, *, original: bool = False) -> str:
    """The CV as plain text, as it is on the page (`original`: the master's wording instead)."""
    lines: list[str] = []
    profil, skills = body.profil, body.skills
    if profil is not None:
        lines += [
            "PROFIL",
            profil.original if original or profil.use == "original" else profil.text or "",
            "",
        ]
    if skills is not None:
        cols = skills.original if original else skills.columns
        lines += ["SKILLS", *[f"{c.label}: {', '.join(c.items)}" for c in cols], ""]
    for kind, title in (("experience", "EXPERIENCE"), ("project", "PROJECTS")):
        shown = [e for e in body.entries if e.kind == kind and (e.included or original)]
        if original:
            shown = [e for e in shown if e.master_index is not None]
        if not shown:
            continue
        lines.append(title)
        for e in shown:
            lines.append(f"{e.title} | {e.subtitle}".strip(" |"))
            for b in e.bullets:
                if original and b.original_latex is None:
                    continue
                if original or b.included:
                    lines.append(f"  - {b.original if original else b.shown}")
        lines.append("")
    return "\n".join(lines).strip()
