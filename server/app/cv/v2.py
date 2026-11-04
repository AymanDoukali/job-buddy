"""Pipeline v2, stages 1-6: position, write everything at once, verify by risk.

    POSITION   one call: read the posting AND plan the CV (position.py)       AI, positioner
    WRITE      one call: every entry, the Profil, the Skills (write.py)       AI, writer
    VERIFY     deterministic checks on every wording (plan.py, checks.py)
    FIX        one call to correct what the checks refused, re-checked        AI, writer (if needed)
    JUDGE      one call on the RISKY rewrites and the Profil only (risk.py)   AI, judge (if needed)

The stages after this (measure, fit, review) are the legacy pipeline's own. Every AI step degrades:
no positioning -> the legacy brief + strategy + writers + editor run instead; no batched rewrite ->
the legacy per-entry writers and the editor; a missing entry -> its legacy writer; a judge outage ->
the risky rewrites go back to the master's wording (an unchecked rewrite is never used).
"""

import dataclasses

from app.ai.eden import AIError
from app.cv.build import master_budget
from app.cv.edit import (
    Edited,
    apply_columns,
    edit_context,
    edit_sections,
    finish_summary,
    summary_candidates,
    summary_judge_items,
)
from app.cv.facts import describe_pool
from app.cv.plan import (
    JudgeItem,
    add_spares,
    alias_extras,
    alias_groups,
    apply_verdicts,
    build_entries,
    judge_candidates,
    judge_items,
)
from app.cv.position import (
    KEYWORD_KINDS,
    clean_positioning,
    education_facts,
    make_positioning,
)
from app.cv.relevance import hints, rank_facts
from app.cv.risk import risk_reasons
from app.cv.write import repair_rejected, write_all, write_batch

UNJUDGED = "Not checked: the AI judge was unavailable."


def _merge(plan, extra) -> None:
    plan.experiences += extra.experiences
    plan.projects += extra.projects


def stages_v2(
    rec, db, client, job, jtext, profile, master, pool, cfg, language, ai, used, costs, notes,
    fallback,
):  # fmt: skip
    big = {**ai, "max_tokens": cfg.max_output_tokens}
    ctx = edit_context(master, profile, pool)
    master_profil = ctx.sections.summary.original if ctx.sections.summary else ""

    # -- 0 which facts answer the posting, by meaning (advice, never a filter) -----------------
    rec.mark("relevance")
    rel = None
    try:
        rel = rank_facts(db, client, jtext, pool)
    except AIError:
        rec.count("fallback")  # the plan is then made without the ranking

    # -- 1 position --------------------------------------------------------------------------
    rec.mark("position")
    try:
        raw, chat = make_positioning(
            client,
            job_text=jtext,
            language=language,
            pool_text=describe_pool(pool, rel.rank if rel else None),
            education="\n".join(f"{i}: {t}" for i, t in education_facts(profile)),
            hints=hints(rel, pool) if rel else "",
            master_profil=master_profil,
            max_projects=cfg.max_projects,
            page_lines=master_budget(master),
            model=used("positioner"),
            **big,
        )
        costs.append(chat.cost)
        brief, evidence, strategy = clean_positioning(
            raw,
            job_text=jtext,
            language=language,
            pool=pool,
            profile=profile,
            max_projects=cfg.max_projects,
        )
        if not brief.requirements:
            raise AIError("bad-response", "no ask of the posting could be matched to its text")
        # Asks that NO fact of the profile shows: nothing on the CV may claim them.
        unbacked = [
            brief.terms_of(r)
            for r in brief.requirements
            if r.kind in KEYWORD_KINDS and evidence[r.id].level == "none"
        ]
    except AIError as e:
        rec.count("fallback")
        notes.append(
            f"The AI could not position the CV in one step ({e.message}); the step-by-step "
            "pipeline was used instead."
        )
        return fallback(
            rec, db, client, job, jtext, profile, master, pool, cfg, language, ai, used, costs,
            notes,
        )  # fmt: skip
    notes += strategy.notes

    # -- 2 write ------------------------------------------------------------------------------
    rec.mark("write")
    raw_edit = None
    try:
        batch = write_batch(
            client,
            pool=pool,
            strategy=strategy,
            brief=brief,
            ctx=ctx,
            profile=profile,
            language=language,
            model=used("writer"),
            **big,
        )
        costs.append(batch.cost)
        plan, raw_edit = batch.plan, batch.edit
        if batch.missing:
            rec.count("entries_rewritten_one_by_one", len(batch.missing))
            only = dataclasses.replace(
                strategy,
                experiences={r: p for r, p in strategy.experiences.items() if r in batch.missing},
                projects=[(r, p) for r, p in strategy.projects if r in batch.missing],
            )
            extra = write_all(
                client, pool=pool, strategy=only, brief=brief, language=language,
                model=used("writer"), parallelism=cfg.writer_parallelism, **ai,
            )  # fmt: skip
            costs.append(extra.cost)
            notes += extra.notes
            _merge(plan, extra.plan)
            order = {r: i for i, (r, _) in enumerate(strategy.projects)}
            plan.projects.sort(key=lambda p: order.get(p.ref, len(order)))
    except AIError as e:
        rec.count("fallback")
        notes.append(
            f"The AI could not write the CV in one step ({e.message}); entries were written "
            "one by one."
        )
        written = write_all(
            client, pool=pool, strategy=strategy, brief=brief, language=language,
            model=used("writer"), parallelism=cfg.writer_parallelism, **ai,
        )  # fmt: skip
        costs.append(written.cost)
        notes += written.notes
        plan = written.plan

    # -- 3 verify -----------------------------------------------------------------------------
    rec.mark("verify")
    aliases = alias_groups(brief)
    entries, plan_notes = build_entries(
        pool, plan, cfg.max_projects, strict=True, aliases=aliases, unbacked=unbacked
    )
    notes += plan_notes
    refused = sum(b.verification == "rejected" for e in entries for b in e.bullets)
    rec.count("refused_by_checks", refused)
    rec.count("spares_added", add_spares(entries, pool, relevance=rel))  # fills the page

    # -- 4 fix: one chance for what the checks refused -----------------------------------------
    if refused:
        rec.mark("fix_rejected")
        try:
            fixed, cost, fix_notes = repair_rejected(
                client, entries, pool, language=language, aliases=aliases, unbacked=unbacked,
                model=used("writer"), **ai,
            )  # fmt: skip
            costs.append(cost)
            notes += fix_notes
            rec.count("corrected", fixed)
        except AIError as e:
            notes.append(f"Refused rewrites could not be corrected ({e.message}).")

    # -- 5 the Profil and the Skills, then the judge on what is risky ---------------------------
    rec.mark("judge")
    edited = Edited(ctx.sections)
    candidates: list = []
    if raw_edit is None:  # the batch failed: the legacy editor writes them (and judges them)
        edited = edit_sections(
            client, master=master, profile=profile, pool=pool, entries=entries, brief=brief,
            strategy=strategy, language=language, edit_model=used("editor"),
            judge_model=used("judge"), **ai,
        )  # fmt: skip
        costs.append(edited.cost)
        notes += edited.notes
    else:
        apply_columns(raw_edit, ctx, edited)
        candidates = summary_candidates(
            raw_edit, ctx, profile, pool, entries, strict=True,
            extra_terms=[strategy.target_title] if strategy.target_title else [],
            unbacked=unbacked,
        )  # fmt: skip

    items = judge_candidates(entries, pool)
    flagged = _risky(items, entries, pool, aliases)  # the lexical risk score: diagnostics
    risky = items if cfg.judge_all else flagged
    rec.count("judged", len(risky))
    rec.count("judge_skipped", len(items) - len(risky))
    rec.count("flagged_by_risk_score", len(flagged))
    must_not = [g[0] for g in unbacked if g]
    to_judge = [
        *risky,
        *summary_judge_items(candidates, ctx, profile, pool, entries, must_not=must_not),
    ]
    verdicts: dict = {}
    unjudged = None
    if to_judge:
        try:
            verdicts, chat = judge_items(
                client, to_judge, model=used("judge"), temperature=ai["temperature"],
                timeout=ai["timeout"],
            )  # fmt: skip
            costs.append(chat.cost if chat else None)
        except AIError as e:
            unjudged = UNJUDGED
            rec.count("judge_outage")
            notes.append(
                f"The AI judge could not be reached ({e.message}): the rewrites that needed it "
                "keep the master's wording."
            )
    apply_verdicts(entries, verdicts, {i.key for i in risky}, reason=unjudged)
    if candidates:
        finish_summary(edited, candidates, verdicts, unjudged)
        notes += edited.notes

    skills = [r.term for r in brief.requirements if r.kind in ("skill", "domain")]
    return brief, evidence, strategy, entries, edited.sections, skills


def _risky(items: list[JudgeItem], entries, pool, aliases) -> list[JudgeItem]:
    """The items worth a judge call: what no deterministic check can vouch for."""
    by_bullet = {b.id: e for e in entries for b in e.bullets}
    by_id = {e.id: e for e in pool}
    out = []
    for item in items:
        entry = by_bullet.get(item.key.removesuffix(".s"))
        src = by_id.get(entry.id) if entry else None
        if src is None:
            out.append(item)
            continue
        known = [*src.known_terms(), *alias_extras(aliases, [*item.sources, *item.context])]
        reasons = risk_reasons(
            item.text,
            item.sources,
            item.context,
            ongoing=item.ongoing and src.kind == "project",
            known_terms=known,
        )
        if reasons:
            out.append(item)
    return out
