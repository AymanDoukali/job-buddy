"""Tailoring a CV for one job: the stored drafts, the user's edits, the files.

The pipeline itself (brief, strategy, writers, checks, summary and skills, layout, review) lives in
`app/cv/pipeline.py`.
"""

import hashlib
import re
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.config import CvConfig, settings
from app.cv.ats import ats_report, text_of_cv, text_of_master
from app.cv.brief import JobBrief
from app.cv.build import render_cv
from app.cv.compiler import Build, collect_assets, compile_source
from app.cv.edit import original_sections
from app.cv.errors import CvError
from app.cv.evidence import Evidence
from app.cv.latex import MasterCv, parse_master
from app.cv.metrics import compute as compute_metrics
from app.cv.pipeline import PipelineResult, run_pipeline, run_pipeline_v2
from app.cv.schemas import (
    AtsReport,
    BriefOut,
    CvDraft,
    CvEdits,
    CvEntry,
    CvLayout,
    CvSkills,
    CvSummary,
    Diagnostics,
    RequirementOut,
    ReviewOut,
    Sections,
    StrategyOut,
)
from app.cv.versions import signature
from app.matching.schemas import Models
from app.models import CvDraftRecord, Job, ProfileVersion
from app.profile_schema import Profile

_BASELINES: dict[str, Build] = {}  # the unchanged master's build, per master content


# -- the master -----------------------------------------------------------------------------
def load_master(cfg: CvConfig) -> tuple[MasterCv, str]:
    path = cfg.master_path()
    if not path.is_file():
        raise CvError("no-master", f"No master CV found at {path.name}.")
    with path.open(encoding="utf-8", newline="") as f:  # keep the master's line endings
        source = f.read()
    try:
        master = parse_master(source)
    except ValueError:
        raise CvError("master-unreadable", "The master CV has no document body.") from None
    if not master.experiences:
        raise CvError("master-unreadable", "The master CV has no \\cvexperience entry.")
    return master, hashlib.sha256(source.encode()).hexdigest()


def baseline(master: MasterCv, master_hash: str, assets: dict[str, Path], cfg: CvConfig) -> Build:
    """How the UNCHANGED master compiles: its page count and how full its page is."""
    if master_hash not in _BASELINES:
        with tempfile.TemporaryDirectory(prefix="cvbase") as work:
            built = compile_source(master.source, Path(work), assets, cfg)
        if not built.ok:
            raise CvError("compile-failed", built.error or "The master CV does not compile.")
        built.pdf = None
        built.log = ""
        _BASELINES[master_hash] = built
    return _BASELINES[master_hash]


def make_layout(build: Build, base: Build) -> CvLayout:
    warnings: list[str] = []
    fits = build.ok and build.pages <= base.pages and not build.missing_glyphs
    if build.pages > base.pages:
        warnings.append(f"The CV is {build.pages} pages long; the master is {base.pages}.")
    if build.missing_glyphs:
        warnings.append("Characters missing from the font: " + ", ".join(build.missing_glyphs))
    if build.overfull > base.overfull:
        warnings.append(
            f"{build.overfull} line(s) stick out of the margin (the master has {base.overfull})."
        )
    return CvLayout(
        pages=build.pages,
        master_pages=base.pages,
        fits=fits,
        used_pt=build.used_pt,
        free_pt=build.free_pt,
        master_free_pt=base.free_pt,
        overfull=build.overfull,
        master_overfull=base.overfull,
        warnings=warnings,
    )


# -- language -------------------------------------------------------------------------------
_FR = (" le ", " la ", " les ", " des ", " et ", " pour ", " une ", " vous ", " nous ", " dans ")
_EN = (" the ", " and ", " for ", " with ", " you ", " our ", " will ", " are ", " to ", " of ")


def detect_text_language(text: str) -> str:
    """fr or en, by counting common words (French when it is a tie)."""
    text = f" {text.lower()} "
    fr = sum(text.count(w) for w in _FR)
    en = sum(text.count(w) for w in _EN)
    return "en" if en > fr else "fr"


def detect_language(job: Job) -> str:
    declared = (job.language or "").lower()[:2]
    if declared in ("fr", "en"):
        return declared
    return detect_text_language(job.description_text[:3000])


def cv_language(cfg: CvConfig, job: Job, master: MasterCv) -> str:
    """The language the tailored text is written in (`cv.language`): the master's own by default."""
    if cfg.language in ("fr", "en"):
        return cfg.language
    if cfg.language == "posting":
        return detect_language(job)
    text = text_of_master(master, original_sections(master))
    return detect_text_language(f"{text.summary} {text.bullets}"[:4000])


# -- drafts ---------------------------------------------------------------------------------
def draft_dir(draft_id: int) -> Path:
    return settings.cv_dir / str(draft_id)


def master_pdf(cfg: CvConfig) -> Path:
    """The user's ORIGINAL CV as a PDF: the master compiled as it is (no probe, no changes).

    Cached under data/cv/master/ by the master's content hash, so it is built once per version of
    the master and always matches the .tex it came from."""
    master, master_hash = load_master(cfg)
    cached = settings.cv_dir / "master" / f"{master_hash[:16]}.pdf"
    if cached.is_file():
        return cached
    assets = collect_assets(master, cfg)
    with tempfile.TemporaryDirectory(prefix="cvmaster") as work:
        built = compile_source(master.source, Path(work), assets, cfg, probe=False)
        if not built.ok or built.pdf is None:
            raise CvError("compile-failed", built.error or "The master CV does not compile.")
        cached.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(built.pdf, cached)
    return cached


def _state(
    entries: list[CvEntry],
    layout: CvLayout,
    notes: list[str],
    models: Models,
    sections: Sections | None = None,
    extras: dict | None = None,
) -> dict:
    """What a draft stores. `extras` = brief, evidence, strategy, ats, review (kept on edits)."""
    state = {
        "entries": [e.model_dump(mode="json") for e in entries],
        "layout": layout.model_dump(mode="json"),
        "notes": notes,
        "models": models.model_dump(mode="json"),
        "summary": sections.summary.model_dump(mode="json")
        if sections and sections.summary
        else None,
        "skills": sections.skills.model_dump(mode="json") if sections and sections.skills else None,
    }
    state.update(extras or {})
    return state


_EXTRA_KEYS = ("brief", "evidence", "strategy", "ats", "review", "diagnostics", "signature")


def _extras(result: PipelineResult, sig: dict) -> dict:
    return {
        "brief": result.brief.model_dump(mode="json"),
        "evidence": {rid: ev.level for rid, ev in result.evidence.items()},
        "strategy": result.strategy.out().model_dump(mode="json"),
        "ats": result.ats.model_dump(mode="json"),
        "review": result.review.model_dump(mode="json") if result.review else None,
        "diagnostics": result.diagnostics.model_dump(mode="json") if result.diagnostics else None,
        "signature": sig,
    }


def _sections_of(state: dict) -> Sections:
    return Sections(
        CvSummary.model_validate(state["summary"]) if state.get("summary") else None,
        CvSkills.model_validate(state["skills"]) if state.get("skills") else None,
    )


def _brief_out(state: dict) -> BriefOut | None:
    if not state.get("brief"):
        return None
    brief = JobBrief.model_validate(state["brief"])
    levels = state.get("evidence", {})
    return BriefOut(
        role_title=brief.role_title,
        seniority=brief.seniority,
        language=brief.language,
        requirements=[
            RequirementOut(
                id=r.id,
                term=r.term,
                kind=r.kind,
                importance=r.importance,
                quote=r.quote,
                level=levels.get(r.id, "unmapped"),
            )
            for r in brief.requirements
        ],
        duties=brief.duties,
        proof_expected=brief.proof_expected,
        tone=brief.tone,
    )


def to_draft(
    rec: CvDraftRecord, job: Job, current_version: int, master_hash: str | None
) -> CvDraft:
    s = rec.state
    sections = _sections_of(s)
    return CvDraft(
        id=rec.id,
        job_id=rec.job_id,
        profile_version=rec.profile_version,
        language=rec.language,
        entries=[CvEntry.model_validate(e) for e in s["entries"]],
        layout=CvLayout.model_validate(s["layout"]),
        notes=s["notes"],
        models=Models.model_validate(s["models"]),
        cost_usd=rec.cost_usd,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
        stale=(
            rec.profile_version != current_version
            or rec.job_hash != job.content_hash
            or (master_hash is not None and rec.master_hash != master_hash)
        ),
        summary=sections.summary,
        skills=sections.skills,
        brief=_brief_out(s),
        strategy=StrategyOut.model_validate(s["strategy"]) if s.get("strategy") else None,
        ats=AtsReport.model_validate(s["ats"]) if s.get("ats") else None,
        review=ReviewOut.model_validate(s["review"]) if s.get("review") else None,
        diagnostics=Diagnostics.model_validate(s["diagnostics"]) if s.get("diagnostics") else None,
    )


def latest_record(db: Session, job_id: int, engine: str | None = "legacy") -> CvDraftRecord | None:
    """The newest draft of a job made by `engine` ("legacy" or "tailor"); None = any engine."""
    query = select(CvDraftRecord).where(CvDraftRecord.job_id == job_id)
    if engine is not None:
        query = query.where(CvDraftRecord.engine == engine)
    return db.scalar(query.order_by(CvDraftRecord.id.desc()).limit(1))


def _write_files(
    draft_id: int, master: MasterCv, entries: list[CvEntry], sections: Sections | None,
    assets: dict[str, Path], cfg: CvConfig, fits: bool,
) -> None:  # fmt: skip
    """Save cv.tex (always) and cv.pdf (only when it keeps the master's page count)."""
    folder = draft_dir(draft_id)
    source = render_cv(master, entries, sections)
    if fits:
        # Compile the exact text that is saved (no probe): the PDF then matches the .tex.
        built = compile_source(source, folder, assets, cfg, probe=False)
        if not built.ok:
            raise CvError("compile-failed", built.error or "The final build failed.")
    else:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cv.pdf").unlink(missing_ok=True)
        with (folder / "cv.tex").open("w", encoding="utf-8", newline="") as f:
            f.write(source)


def create_draft(
    db: Session, client: EdenClient, job: Job, version: ProfileVersion, cfg: CvConfig, force: bool
) -> CvDraft:
    master, master_hash = load_master(cfg)
    assets = collect_assets(master, cfg)
    baseline_ran = master_hash not in _BASELINES
    base = baseline(master, master_hash, assets, cfg)
    # A draft is only "the same" if the prompts, models and settings that made it are the same too.
    sig = signature(cfg, client.cfg.chat_model, cfg.pipeline)

    existing = latest_record(db, job.id)
    if (
        existing
        and not force
        and (existing.profile_version, existing.job_hash, existing.master_hash)
        == (version.id, job.content_hash, master_hash)
        and ((existing.state or {}).get("signature") or {}).get("digest") == sig["digest"]
    ):
        return to_draft(existing, job, version.id, master_hash)

    profile = Profile.model_validate(version.data)
    language = cv_language(cfg, job, master)
    run = run_pipeline_v2 if cfg.pipeline == "v2" else run_pipeline
    result = run(db, client, job, profile, master, assets, base, cfg, language)

    layout = make_layout(result.build, base)
    if result.diagnostics is not None:  # the runs outside the pipeline
        if baseline_ran:
            result.diagnostics.compiles["baseline"] = 1
        if layout.fits:
            result.diagnostics.compiles["final"] = 1
    notes = result.notes
    if not layout.fits:
        notes.append("It could not be made to fit the master's layout: remove content to export.")
    models = Models(
        chat=client.cfg.chat_model, embedding=client.cfg.embedding_model, roles=result.roles
    )
    rec = CvDraftRecord(
        job_id=job.id,
        profile_version=version.id,
        job_hash=job.content_hash,
        master_hash=master_hash,
        language=language,
        state=_state(result.entries, layout, notes, models, result.sections, _extras(result, sig)),
        cost_usd=result.cost,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    _write_files(rec.id, master, result.entries, result.sections, assets, cfg, layout.fits)
    return to_draft(rec, job, version.id, master_hash)


# -- the user's edits -----------------------------------------------------------------------
def _edit_section(name: str, section, use: str) -> None:
    if section is None:
        raise HTTPException(422, f"This CV has no {name} to change.")
    if use not in section.uses():
        raise HTTPException(
            422, f"There is no checked '{use}' wording of the {name} (available: {section.uses()})."
        )
    section.use = use


def apply_edits(
    db: Session, rec: CvDraftRecord, job: Job, edits: CvEdits, current_version: int, cfg: CvConfig
) -> CvDraft:
    master, master_hash = load_master(cfg)
    if master_hash != rec.master_hash:
        raise CvError("master-changed", "The master CV changed since this draft was made.")
    assets = collect_assets(master, cfg)
    base = baseline(master, master_hash, assets, cfg)

    entries = [CvEntry.model_validate(e) for e in rec.state["entries"]]
    sections = _sections_of(rec.state)
    if edits.summary is not None:
        _edit_section("Profil", sections.summary, edits.summary.use)
    if edits.skills is not None:
        _edit_section("Skills block", sections.skills, edits.skills.use)
    by_id = {e.id: e for e in entries}
    for ee in edits.entries:
        entry = by_id.get(ee.id)
        if entry is None:
            raise HTTPException(422, f"Unknown entry {ee.id}")
        if ee.included is not None:
            if entry.kind == "experience" and not ee.included:
                raise HTTPException(422, "A job cannot be removed from the CV.")
            entry.included = ee.included
        bullets = {b.id: b for b in entry.bullets}
        for be in ee.bullets:
            bullet = bullets.get(be.id)
            if bullet is None:
                raise HTTPException(422, f"Unknown bullet {be.id}")
            if be.included is not None:
                bullet.included = be.included
                if be.included:
                    entry.included = True
            if be.use is not None:
                if be.use == "tailored" and bullet.verification == "rejected":
                    raise HTTPException(
                        422,
                        "That rewrite failed its checks and cannot be used.",
                    )
                if be.use == "short" and not (
                    bullet.short and bullet.short_verification == "verified"
                ):
                    raise HTTPException(422, "There is no checked one-line version of that bullet.")
                bullet.use = be.use
    for entry in entries:
        if entry.kind == "experience" and not any(b.included for b in entry.bullets):
            raise HTTPException(
                422,
                f"Keep at least one bullet for “{entry.title}”.",
            )

    with tempfile.TemporaryDirectory(prefix="cvedit") as work:
        build = compile_source(render_cv(master, entries, sections), Path(work), assets, cfg)
    if not build.ok:
        raise CvError("compile-failed", build.error or "The edited CV does not compile.")
    layout = make_layout(build, base)
    notes = [n for n in rec.state["notes"] if not n.startswith("Not exportable")]
    if not layout.fits:
        notes.append("Not exportable: this selection no longer fits the master's layout.")
    extras = {k: rec.state.get(k) for k in _EXTRA_KEYS}
    if rec.state.get("brief") and rec.state.get("ats"):
        # The wording changed, so which asks of the posting the CV words changed too.
        brief = JobBrief.model_validate(rec.state["brief"])
        evidence = {rid: Evidence(level) for rid, level in rec.state.get("evidence", {}).items()}
        report = ats_report(
            brief,
            evidence,
            text_of_cv(entries, sections),
            text_of_master(master, original_sections(master)),
        )
        extras["ats"] = report.model_dump(mode="json")
        if extras.get("diagnostics"):  # the quality figures follow the user's selection
            extras["diagnostics"] = {
                **extras["diagnostics"],
                "metrics": compute_metrics(entries, brief, report).model_dump(mode="json"),
            }
    rec.state = _state(
        entries, layout, notes, Models.model_validate(rec.state["models"]), sections, extras
    )
    rec.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(rec)
    _write_files(rec.id, master, entries, sections, assets, cfg, layout.fits)
    return to_draft(rec, job, current_version, master_hash)


def remove_files(draft_id: int) -> None:
    shutil.rmtree(draft_dir(draft_id), ignore_errors=True)


def safe_filename(job: Job) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "-", f"{job.company or ''} {job.title}").strip("-")[:60]
    return f"CV-{base or 'job'}"
