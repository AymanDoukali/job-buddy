"""The tailoring pipeline, end to end: one posting + one profile + the master CV -> a checked CV.

    BRIEF      read the posting (AI)                      brief.py
    EVIDENCE   what the profile proves of each ask        evidence.py
    STRATEGY   angle, which facts lead, which projects    strategy.py     (AI)
    WRITE      the bullets of each entry, in parallel     write.py        (AI)
    VERIFY     deterministic checks + faithfulness judge  plan.py         (AI judge)
    EDIT       Profil summary and Skills block            edit.py         (AI)
    FIT        measure, let the AI compose, compile       optimize.py     (AI composer)
    REVIEW     ATS coverage + recruiter critique, repair  review.py       (AI)

Every AI stage degrades to the previous stage's result instead of failing the draft (the judge is
the exception: an unchecked rewrite is never used, so its failure stops the draft). The worst case
is the master CV unchanged, with a note saying why.
"""

import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.ai.eden import AIError
from app.config import CvConfig
from app.cv.ats import CvText, ats_report, text_of_cv, text_of_master
from app.cv.brief import JobBrief, build_brief, from_requirements
from app.cv.build import fit, master_budget, render_cv
from app.cv.compiler import Build, compile_source
from app.cv.compose import Composer
from app.cv.diag import Recorder
from app.cv.edit import edit_sections, original_sections
from app.cv.errors import CvError
from app.cv.evidence import Evidence, map_evidence
from app.cv.facts import build_pool, describe_pool, unmatched_master_experiences
from app.cv.latex import MasterCv
from app.cv.metrics import compute as compute_metrics
from app.cv.optimize import fit_composed, fit_measured, prepare
from app.cv.plan import build_entries, judge
from app.cv.review import (
    accept_repair,
    apply_repairs,
    mark_fixed,
    repairable,
    review_cv,
)
from app.cv.schemas import AtsReport, CvEntry, Diagnostics, ReviewOut, Sections
from app.cv.strategy import Strategy, clean_strategy, make_strategy, master_strategy
from app.cv.v2 import stages_v2
from app.cv.write import write_all
from app.matching.llm import extract_requirements
from app.matching.texts import job_text
from app.models import Job
from app.profile_schema import Profile

PIPELINE = "legacy"  # the default variant; `variant` is recorded in diagnostics and the signature


@dataclass
class PipelineResult:
    entries: list[CvEntry]
    sections: Sections
    build: Build
    notes: list[str]
    cost: float | None
    roles: dict[str, str]  # role -> the model that served it
    brief: JobBrief
    evidence: dict[str, Evidence]
    strategy: Strategy
    ats: AtsReport
    review: ReviewOut | None
    fitted_by: str = "solver"
    steps: list[str] = field(default_factory=list)
    diagnostics: Diagnostics | None = None


def reset_sections(sections: Sections) -> None:
    """Back to the master's own Profil and Skills (used when they were not measured)."""
    if sections.summary is not None:
        sections.summary.use = "original"
    if sections.skills is not None:
        sections.skills.use = "original"


def _fits(build: Build, base: Build) -> bool:
    return build.ok and build.pages <= base.pages and not build.missing_glyphs


def _shown_count(entries: list[CvEntry]) -> tuple[int, int]:
    bullets = [b for e in entries if e.included for b in e.bullets]
    return sum(b.included for b in bullets), len(bullets)


def _stages_legacy(rec, db, client, job, jtext, profile, master, pool, cfg, language, ai, used,
                   costs, notes):  # fmt: skip
    """Legacy stages 1-6: brief, evidence, strategy, one writer per entry, checks, editor."""
    rec.mark("requirements", cacheable=True)
    req, cost_req = extract_requirements(db, client, jtext)
    costs.append(cost_req)
    skills = [*req.required_skills, *req.nice_to_have_skills]
    sections = original_sections(master)

    # -- 1 the posting -----------------------------------------------------------------------
    rec.mark("brief", cacheable=True)
    try:
        brief, cost = build_brief(db, client, jtext, language, model=used("brief"), **ai)
        costs.append(cost)
    except AIError as e:
        rec.count("fallback")
        brief = from_requirements(req, language, job.title)
        notes.append(
            f"The AI could not read the posting in depth ({e.message}); its skills list is used."
        )
    if not brief.requirements:
        brief = from_requirements(req, language, brief.role_title or job.title).model_copy(
            update={
                "duties": brief.duties,
                "proof_expected": brief.proof_expected,
                "tone": brief.tone,
            }
        )

    # -- 2 what the profile proves -----------------------------------------------------------
    rec.mark("evidence")
    evidence = map_evidence(brief, pool, profile)

    # -- 3 the strategy ----------------------------------------------------------------------
    rec.mark("strategy")
    try:
        raw, chat = make_strategy(
            client,
            brief=brief,
            evidence=evidence,
            pool_text=describe_pool(pool),
            language=language,
            max_projects=cfg.max_projects,
            page_lines=master_budget(master),
            model=used("strategist"),
            **ai,
        )
        costs.append(chat.cost)
        strategy = clean_strategy(raw, pool, brief, evidence, cfg.max_projects)
    except AIError as e:
        rec.count("fallback")
        strategy = master_strategy(pool, brief, evidence)
        notes.append(f"The AI could not plan the CV ({e.message}); the master's selection is used.")
    notes += strategy.notes

    # -- 4 the words -------------------------------------------------------------------------
    rec.mark("write")
    written = write_all(
        client,
        pool=pool,
        strategy=strategy,
        brief=brief,
        language=language,
        model=used("writer"),
        parallelism=cfg.writer_parallelism,
        **ai,
    )
    costs.append(written.cost)
    notes += written.notes
    rec.mark("verify")
    entries, plan_notes = build_entries(pool, written.plan, cfg.max_projects)
    notes += plan_notes
    chat_judge = judge(client, entries, pool, language, model=used("judge"), **ai)
    costs.append(chat_judge.cost if chat_judge else None)

    # -- 6 the Profil and the Skills ---------------------------------------------------------
    rec.mark("edit")
    edited = edit_sections(
        client,
        master=master,
        profile=profile,
        pool=pool,
        entries=entries,
        brief=brief,
        strategy=strategy,
        language=language,
        edit_model=used("editor"),
        judge_model=used("judge"),
        **ai,
    )
    sections = edited.sections
    costs.append(edited.cost)
    notes += edited.notes
    return brief, evidence, strategy, entries, sections, skills


def run_pipeline(
    db: Session,
    client: EdenClient,
    job: Job,
    profile: Profile,
    master: MasterCv,
    assets: dict[str, Path],
    base: Build,
    cfg: CvConfig,
    language: str,
    variant: str = PIPELINE,
) -> PipelineResult:
    notes: list[str] = []
    costs: list[float | None] = []
    roles: dict[str, str] = {}
    ai = {"temperature": cfg.temperature, "timeout": cfg.ai_timeout_seconds}
    rec = Recorder(variant, client.cfg.chat_model)
    client = rec.wrap(client)  # every AI call below is logged by stage, with tokens and latency

    def used(role: str) -> str | None:
        roles[role] = cfg.model_for(role) or client.cfg.chat_model
        return cfg.model_for(role)

    # -- 0 the facts -------------------------------------------------------------------------
    rec.mark("facts")
    pool = build_pool(profile, master)
    if not any(e.kind == "experience" for e in pool):
        raise CvError(
            "master-unreadable",
            "None of the master CV's experiences matches your profile (compared by their dates).",
        )
    skipped = unmatched_master_experiences(profile, master)
    if skipped:
        notes.append(
            "These master experiences match none of your profile's (compared by their dates), so "
            "they are left exactly as they are: " + ", ".join(skipped) + "."
        )
    jtext = job_text(job)
    if variant == "v2":
        staged = stages_v2(
            rec,
            db,
            client,
            job,
            jtext,
            profile,
            master,
            pool,
            cfg,
            language,
            ai,
            used,
            costs,
            notes,
            _stages_legacy,
        )
    else:
        staged = _stages_legacy(
            rec,
            db,
            client,
            job,
            jtext,
            profile,
            master,
            pool,
            cfg,
            language,
            ai,
            used,
            costs,
            notes,
        )
    brief, evidence, strategy, entries, sections, skills = staged
    master_text: CvText = text_of_master(master, original_sections(master))

    # -- 7 the page --------------------------------------------------------------------------
    composer: Composer | None = None
    fitted_by = "solver"
    review: ReviewOut | None = None
    rec.mark("fit")
    with tempfile.TemporaryDirectory(prefix="cvfit") as work:

        def raw_compile(src: str) -> Build:
            return compile_source(src, Path(work), assets, cfg)

        compile_ = rec.counted("fit")(raw_compile)
        repair_compile = rec.counted("repair")(raw_compile)

        @rec.counted("measure")
        def measure_(src: str) -> Build:  # the throwaway measuring document has no probe
            return compile_source(src, Path(work), assets, cfg, probe=False)

        prepared = prepare(master, entries, measure_, base, sections)
        measured = prepared.heights.section_cost if prepared is not None else {}
        if ("summary", "original") not in measured and sections.summary is not None:
            sections.summary.use = "original"  # a part nobody measured stays the master's own
        if ("skills", "original") not in measured and sections.skills is not None:
            sections.skills.use = "original"
        result = None
        if cfg.ai_compose and prepared is not None:
            composer = Composer(client, model=used("composer"), **ai)
            result, fallback_notes = fit_composed(
                master, entries, compile_, base, prepared, composer,
                job_text=jtext, skills=skills, max_projects=cfg.max_projects,
                max_repairs=cfg.max_repair_rounds, sections=sections, angle=strategy.angle,
            )  # fmt: skip
            notes += fallback_notes
            costs.append(composer.cost)
            if result is not None:
                fitted_by = "ai"
            else:
                rec.count("fallback")
        if result is None:
            result = fit_measured(
                master, entries, compile_, measure_, base, cfg.max_compiles, cfg.max_projects,
                prepared, sections,
            )  # fmt: skip
        if result is None:
            reset_sections(sections)  # nothing was measured for them: keep the master's own
            result = fit(master, entries, compile_, base.pages, cfg.max_compiles)
            fitted_by = "drop-one"
        if not result.build.ok:
            raise CvError(
                "compile-failed", result.build.error or "The tailored CV does not compile."
            )
        build = result.build
        notes_fit = result.notes

        # -- 8 the review --------------------------------------------------------------------
        rec.mark("review")
        report = ats_report(brief, evidence, text_of_cv(entries, sections), master_text)
        if cfg.review and _fits(build, base):
            try:
                review, cost = review_cv(
                    client,
                    brief=brief,
                    report=report,
                    strategy=strategy,
                    entries=entries,
                    sections=sections,
                    model=used("reviewer"),
                    **ai,
                )
                costs.append(cost)
            except AIError as e:
                notes.append(f"The reviewer could not read the CV ({e.message}).")
        if review is not None and cfg.review_repairs and repairable(review):
            rec.mark("repair")
            fixed_entries, changed, cost = apply_repairs(
                client,
                issues=repairable(review),
                entries=entries,
                pool=pool,
                brief=brief,
                language=language,
                writer_model=used("writer"),
                judge_model=used("judge"),
                **ai,
            )
            costs.append(cost)
            if changed:
                trial = repair_compile(render_cv(master, fixed_entries, sections))
                new_report = ats_report(
                    brief, evidence, text_of_cv(fixed_entries, sections), master_text
                )
                if _fits(trial, base) and accept_repair(report, new_report):
                    entries[:] = fixed_entries
                    build, report = trial, new_report
                    mark_fixed(review, changed)
                    notes.append(f"The reviewer's fixes were applied to {len(changed)} bullet(s).")
                else:
                    notes.append("The reviewer's fixes were not kept: they did not fit the page.")

    rec.mark("metrics")
    rec.fitted_by = fitted_by
    metrics = compute_metrics(entries, brief, report)
    shown, total = _shown_count(entries)
    notes_head = [
        f"{shown} of {total} candidate bullets shown; "
        f"{sum(b.verification == 'verified' and b.included for e in entries for b in e.bullets)} "
        "reworded and checked, "
        f"{sum(b.verification == 'rejected' and b.included for e in entries for b in e.bullets)} "
        "kept in the master's wording after a refused rewrite."
    ]
    if report.must_total:
        notes_head.append(
            f"Posting keywords (must) worded on the CV: {report.must_in_cv}/{report.must_total} "
            f"(master: {report.must_in_master}/{report.must_total})."
        )
    if composer is not None and composer.calls and fitted_by == "ai":
        notes_head.append(f"Layout chosen by the AI in {composer.calls} call(s).")
    known = [c for c in costs if c is not None]
    return PipelineResult(
        entries=entries,
        sections=sections,
        build=build,
        notes=notes_head + notes + notes_fit,
        cost=sum(known) if known else None,
        roles=roles,
        brief=brief,
        evidence=evidence,
        strategy=strategy,
        ats=report,
        review=review,
        fitted_by=fitted_by,
        diagnostics=rec.finish(metrics),
    )


def run_pipeline_v2(*args, **kwargs) -> PipelineResult:
    """The v2 variant: one positioning call, one batched rewrite, risk-based verification."""
    return run_pipeline(*args, variant="v2", **kwargs)
