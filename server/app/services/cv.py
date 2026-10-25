"""Tailoring a CV for one job: the pipeline, the stored drafts, the user's edits, the files."""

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
from app.cv.build import fit, render_cv
from app.cv.compiler import Build, collect_assets, compile_source
from app.cv.errors import CvError
from app.cv.facts import build_pool, describe_pool
from app.cv.latex import MasterCv, parse_master
from app.cv.optimize import fit_measured
from app.cv.plan import build_entries, judge, make_plan
from app.cv.schemas import CvDraft, CvEdits, CvEntry, CvLayout
from app.matching.llm import extract_requirements
from app.matching.schemas import Models
from app.matching.texts import job_text
from app.models import CvDraftRecord, Job, ProfileVersion
from app.profile_schema import Profile

_BASELINES: dict[str, Build] = {}  # the unchanged master's build, per master content


# -- the master ----------------------------------------------------------------------------------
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


# -- language --------------------------------------------------------------------------------------
_FR = (" le ", " la ", " les ", " des ", " et ", " pour ", " une ", " vous ", " nous ", " dans ")
_EN = (" the ", " and ", " for ", " with ", " you ", " our ", " will ", " are ", " to ", " of ")


def detect_language(job: Job) -> str:
    declared = (job.language or "").lower()[:2]
    if declared in ("fr", "en"):
        return declared
    text = f" {job.description_text[:3000].lower()} "
    fr = sum(text.count(w) for w in _FR)
    en = sum(text.count(w) for w in _EN)
    return "en" if en > fr else "fr"


# -- drafts ----------------------------------------------------------------------------------------
def draft_dir(draft_id: int) -> Path:
    return settings.cv_dir / str(draft_id)


def _state(entries: list[CvEntry], layout: CvLayout, notes: list[str], models: Models) -> dict:
    return {
        "entries": [e.model_dump(mode="json") for e in entries],
        "layout": layout.model_dump(mode="json"),
        "notes": notes,
        "models": models.model_dump(mode="json"),
    }


def to_draft(
    rec: CvDraftRecord, job: Job, current_version: int, master_hash: str | None
) -> CvDraft:
    s = rec.state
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
    )


def latest_record(db: Session, job_id: int) -> CvDraftRecord | None:
    return db.scalar(
        select(CvDraftRecord)
        .where(CvDraftRecord.job_id == job_id)
        .order_by(CvDraftRecord.id.desc())
        .limit(1)
    )


def _write_files(
    draft_id: int, master: MasterCv, entries: list[CvEntry], assets: dict[str, Path],
    cfg: CvConfig, fits: bool,
) -> None:  # fmt: skip
    """Save cv.tex (always) and cv.pdf (only when it keeps the master's page count)."""
    folder = draft_dir(draft_id)
    source = render_cv(master, entries)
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


def _summary_notes(entries: list[CvEntry]) -> list[str]:
    bullets = [b for e in entries for b in e.bullets if b.included]
    counts = {
        k: sum(b.verification == k for b in bullets) for k in ("unchanged", "verified", "rejected")
    }
    notes = [
        f"{len(bullets)} bullets: {counts['verified']} reworded and checked, "
        f"{counts['unchanged']} kept as they are, {counts['rejected']} rewrite(s) refused."
    ]
    return notes


def create_draft(
    db: Session, client: EdenClient, job: Job, version: ProfileVersion, cfg: CvConfig, force: bool
) -> CvDraft:
    master, master_hash = load_master(cfg)
    assets = collect_assets(master, cfg)
    base = baseline(master, master_hash, assets, cfg)

    existing = latest_record(db, job.id)
    if (
        existing
        and not force
        and (existing.profile_version, existing.job_hash, existing.master_hash)
        == (version.id, job.content_hash, master_hash)
    ):
        return to_draft(existing, job, version.id, master_hash)

    profile = Profile.model_validate(version.data)
    pool = build_pool(profile, master)
    if not any(e.kind == "experience" for e in pool):
        raise CvError(
            "master-unreadable",
            "None of the master CV's experiences matches your profile (compared by their dates).",
        )
    language = detect_language(job)
    jtext = job_text(job)
    req, cost_req = extract_requirements(db, client, jtext)
    skills = [*req.required_skills, *req.nice_to_have_skills]

    plan, chat_plan = make_plan(
        client,
        job_text=jtext,
        skills=skills,
        pool=pool,
        pool_text=describe_pool(pool),
        language=language,
        max_projects=cfg.max_projects,
    )
    entries, notes = build_entries(pool, plan, cfg.max_projects)
    chat_judge = judge(client, entries, pool, language)

    with tempfile.TemporaryDirectory(prefix="cvfit") as work:

        def compile_(src: str) -> Build:
            return compile_source(src, Path(work), assets, cfg)

        def measure_(src: str) -> Build:  # the throwaway measuring document has no probe
            return compile_source(src, Path(work), assets, cfg, probe=False)

        # Measured selection first; the drop-one-bullet loop only if TeX could not measure.
        result = fit_measured(
            master, entries, compile_, measure_, base, cfg.max_compiles, cfg.max_projects
        ) or fit(master, entries, compile_, base.pages, cfg.max_compiles)
    if not result.build.ok:
        raise CvError("compile-failed", result.build.error or "The tailored CV does not compile.")
    layout = make_layout(result.build, base)
    notes = _summary_notes(entries) + notes + result.notes
    if not layout.fits:
        notes.append("It could not be made to fit the master's layout: remove content to export.")

    costs = [
        c
        for c in (cost_req, chat_plan.cost, chat_judge.cost if chat_judge else None)
        if c is not None
    ]
    models = Models(chat=client.cfg.chat_model, embedding=client.cfg.embedding_model)
    rec = CvDraftRecord(
        job_id=job.id,
        profile_version=version.id,
        job_hash=job.content_hash,
        master_hash=master_hash,
        language=language,
        state=_state(entries, layout, notes, models),
        cost_usd=sum(costs) if costs else None,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    _write_files(rec.id, master, entries, assets, cfg, layout.fits)
    return to_draft(rec, job, version.id, master_hash)


# -- the user's edits ------------------------------------------------------------------------------
def apply_edits(
    db: Session, rec: CvDraftRecord, job: Job, edits: CvEdits, current_version: int, cfg: CvConfig
) -> CvDraft:
    master, master_hash = load_master(cfg)
    if master_hash != rec.master_hash:
        raise CvError("master-changed", "The master CV changed since this draft was made.")
    assets = collect_assets(master, cfg)
    base = baseline(master, master_hash, assets, cfg)

    entries = [CvEntry.model_validate(e) for e in rec.state["entries"]]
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
        build = compile_source(render_cv(master, entries), Path(work), assets, cfg)
    if not build.ok:
        raise CvError("compile-failed", build.error or "The edited CV does not compile.")
    layout = make_layout(build, base)
    notes = [n for n in rec.state["notes"] if not n.startswith("Not exportable")]
    if not layout.fits:
        notes.append("Not exportable: this selection no longer fits the master's layout.")
    rec.state = _state(entries, layout, notes, Models.model_validate(rec.state["models"]))
    rec.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(rec)
    _write_files(rec.id, master, entries, assets, cfg, layout.fits)
    return to_draft(rec, job, current_version, master_hash)


def remove_files(draft_id: int) -> None:
    shutil.rmtree(draft_dir(draft_id), ignore_errors=True)


def safe_filename(job: Job) -> str:
    base = re.sub(r"[^A-Za-z0-9]+", "-", f"{job.company or ''} {job.title}").strip("-")[:60]
    return f"CV-{base or 'job'}"
