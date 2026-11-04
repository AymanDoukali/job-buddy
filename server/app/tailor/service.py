"""Tailored CVs of the new engine: create, read and edit one, and keep its files.

Drafts live in the same table and folder as the legacy ones (`engine = "tailor"`), so downloading
a PDF, attaching it to an application form and tracking it work unchanged."""

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.config import CvConfig, Faithfulness, TailorConfig
from app.cv.compiler import collect_assets, compile_source
from app.cv.errors import CvError
from app.models import CvDraftRecord, Job, ProfileVersion
from app.profile_schema import Profile
from app.services.cv import (
    baseline,
    cv_language,
    draft_dir,
    latest_record,
    load_master,
    make_layout,
)
from app.tailor.engine import keyword_hits, tailor
from app.tailor.prompt import signature
from app.tailor.render import render
from app.tailor.schemas import TailorBody, TailorCv, TailorEdits

ENGINE = "tailor"


def _flag_counts(body: TailorBody) -> dict[str, int]:
    """The emphases, inferences and additions that are on the CV as it is now."""
    counts = {"emphasis": 0, "inference": 0, "addition": 0}
    flags = [
        f
        for e in body.entries
        for b in e.bullets
        if b.included and b.use == "tailored"
        for f in b.flags
    ]
    if body.profil and body.profil.use == "tailored":
        flags += body.profil.flags
    if body.skills and body.skills.use == "tailored":
        flags += body.skills.flags
    for f in flags:
        counts[f.kind] += 1
    return counts


def to_cv(rec: CvDraftRecord, job: Job, current_version: int, master_hash: str | None) -> TailorCv:
    body = TailorBody.model_validate(rec.state)
    return TailorCv.model_validate(
        {
            **body.model_dump(),
            "id": rec.id,
            "job_id": rec.job_id,
            "profile_version": rec.profile_version,
            "stale": (
                rec.profile_version != current_version
                or rec.job_hash != job.content_hash
                or (master_hash is not None and rec.master_hash != master_hash)
            ),
            "cost_usd": rec.cost_usd,
            "created_at": rec.created_at,
            "updated_at": rec.updated_at,
            "flag_counts": _flag_counts(body),
        }
    )


def _write_files(
    draft_id: int, master, body: TailorBody, assets: dict[str, Path], cfg: CvConfig
) -> None:
    """cv.tex always; cv.pdf only when it keeps the master's page count (compiled without the
    fit probe, so the PDF is exactly what the .tex says)."""
    folder = draft_dir(draft_id)
    source = render(master, body.entries, body.profil, body.skills)
    if body.layout.fits:
        built = compile_source(source, folder, assets, cfg, probe=False)
        if not built.ok:
            raise CvError("compile-failed", built.error or "The final build failed.")
        return
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cv.pdf").unlink(missing_ok=True)
    with (folder / "cv.tex").open("w", encoding="utf-8", newline="") as f:
        f.write(source)


def create_cv(
    db: Session,
    client: EdenClient,
    job: Job,
    version: ProfileVersion,
    cfg: CvConfig,
    tcfg: TailorConfig,
    level: Faithfulness,
    force: bool,
) -> TailorCv:
    master, master_hash = load_master(cfg)
    assets = collect_assets(master, cfg)
    base = baseline(master, master_hash, assets, cfg)
    language = cv_language(cfg, job, master)
    sig = signature(tcfg, level, language, cfg.max_projects)

    existing = latest_record(db, job.id, ENGINE)
    if (
        existing
        and not force
        and (existing.profile_version, existing.job_hash, existing.master_hash)
        == (version.id, job.content_hash, master_hash)
        and existing.state.get("signature") == sig
    ):
        return to_cv(existing, job, version.id, master_hash)

    profile = Profile.model_validate(version.data)
    with tempfile.TemporaryDirectory(prefix="tailor") as work:

        def compile_(src: str):
            return compile_source(src, Path(work), assets, cfg)

        draft = tailor(client, job, profile, master, base, compile_, cfg, tcfg, level, language)
    if not draft.build.ok:
        raise CvError("compile-failed", draft.build.error or "The tailored CV does not compile.")

    layout = make_layout(draft.build, base)
    notes = draft.notes
    if not layout.fits:
        notes.append("It could not be made to fit the master's layout: remove content to export.")
    draft.stats["compiles"] += 1 if layout.fits else 0  # the final build without the probe
    body = TailorBody(
        level=level,
        language=language,
        model=tcfg.model or client.cfg.chat_model,
        analysis=draft.analysis,
        keywords=draft.keywords,
        entries=draft.entries,
        profil=draft.profil,
        skills=draft.skills,
        suggestions=draft.suggestions,
        layout=layout,
        notes=notes,
        audited=draft.audited,
        stats=draft.stats,
    )
    rec = CvDraftRecord(
        job_id=job.id,
        profile_version=version.id,
        job_hash=job.content_hash,
        master_hash=master_hash,
        language=language,
        engine=ENGINE,
        state={**body.model_dump(mode="json"), "signature": sig},
        cost_usd=draft.cost,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    _write_files(rec.id, master, body, assets, cfg)
    return to_cv(rec, job, version.id, master_hash)


# -- the user's edits -------------------------------------------------------------------------
def _apply(body: TailorBody, edits: TailorEdits) -> None:
    by_id = {e.id: e for e in body.entries}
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
                entry.included = entry.included or be.included
            if be.use is not None:
                if be.use == "tailored" and bullet.problems:
                    raise HTTPException(422, "That rewrite was not kept and cannot be used.")
                bullet.use = be.use
    for entry in body.entries:
        if entry.kind == "experience" and not any(b.included for b in entry.bullets):
            raise HTTPException(422, f"Keep at least one bullet for “{entry.title}”.")
    if edits.profil is not None:
        p = body.profil
        if p is None or (edits.profil == "tailored" and (p.problems or not p.text)):
            raise HTTPException(422, "There is no kept rewrite of the Profil.")
        p.use = edits.profil
    if edits.skills is not None:
        s = body.skills
        if s is None or (edits.skills == "tailored" and s.tailored is None):
            raise HTTPException(422, "There is no rewrite of the Skills block.")
        s.use = edits.skills


def edit_cv(
    db: Session,
    rec: CvDraftRecord,
    job: Job,
    edits: TailorEdits,
    current_version: int,
    cfg: CvConfig,
) -> TailorCv:
    master, master_hash = load_master(cfg)
    if master_hash != rec.master_hash:
        raise CvError("master-changed", "The master CV changed since this draft was made.")
    assets = collect_assets(master, cfg)
    base = baseline(master, master_hash, assets, cfg)
    body = TailorBody.model_validate(rec.state)
    _apply(body, edits)

    with tempfile.TemporaryDirectory(prefix="tailoredit") as work:
        build = compile_source(
            render(master, body.entries, body.profil, body.skills), Path(work), assets, cfg
        )
    if not build.ok:
        raise CvError("compile-failed", build.error or "The edited CV does not compile.")
    body.layout = make_layout(build, base)
    body.notes = [n for n in body.notes if not n.startswith("Not exportable")]
    if not body.layout.fits:
        body.notes.append("Not exportable: this selection no longer fits the master's layout.")
    body.keywords = keyword_hits(
        master, body.entries, body.profil, body.skills, [(k.term, k.must) for k in body.keywords]
    )
    rec.state = {**body.model_dump(mode="json"), "signature": rec.state.get("signature")}
    rec.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(rec)
    _write_files(rec.id, master, body, assets, cfg)
    return to_cv(rec, job, current_version, master_hash)
