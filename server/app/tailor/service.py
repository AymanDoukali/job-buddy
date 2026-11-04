"""Tailored CVs of the new engine: create, read and edit one, and keep its files.

Drafts live in the same table and folder as the legacy ones (`engine = "tailor"`), so downloading
a PDF, attaching it to an application form and tracking it work unchanged."""

import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.config import CvConfig, TailorConfig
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
from app.tailor.engine import tailor
from app.tailor.prompt import signature
from app.tailor.render import render
from app.tailor.schemas import TailorBody, TailorCv, TailorEdits

ENGINE = "tailor"


def readable(rec: CvDraftRecord) -> bool:
    """False for a draft saved by an earlier version of this engine (another shape): it is ignored,
    and the next tailoring replaces it (its signature differs too)."""
    try:
        TailorBody.model_validate(rec.state)
    except ValidationError:
        return False
    return True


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
        }
    )


def _write_files(draft_id: int, master, body: TailorBody, assets: dict[str, Path], cfg) -> None:
    """cv.tex always; cv.pdf only when it keeps the master's page count."""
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
    force: bool,
) -> TailorCv:
    master, master_hash = load_master(cfg)
    assets = collect_assets(master, cfg)
    base = baseline(master, master_hash, assets, cfg)
    language = cv_language(cfg, job, master)
    sig = signature(tcfg, language, cfg.max_projects)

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
        draft = tailor(
            client, job, profile, master, base,
            lambda src: compile_source(src, Path(work), assets, cfg),
            cfg, tcfg, language,
        )  # fmt: skip
    if not draft.build.ok:
        raise CvError("compile-failed", draft.build.error or "The tailored CV does not compile.")
    layout = make_layout(draft.build, base)
    if not layout.fits:
        draft.notes.append("It does not fit the master's layout: remove content to export it.")
    body = TailorBody(
        language=language,
        model=tcfg.model or client.cfg.chat_model,
        entries=draft.entries,
        profil=draft.profil,
        skills=draft.skills,
        to_check=draft.to_check,
        layout=layout,
        notes=draft.notes,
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
        if ee.use is not None:
            if ee.use == "tailored" and not entry.bullets:
                raise HTTPException(422, f"There is no rewrite of “{entry.title}”.")
            entry.use = ee.use
        bullets = {b.id: b for b in entry.bullets}
        for be in ee.bullets:
            if be.id not in bullets:
                raise HTTPException(422, f"Unknown bullet {be.id}")
            bullets[be.id].included = be.included
    for entry in body.entries:
        if (
            entry.use == "tailored"
            and entry.included
            and not any(b.included for b in entry.bullets)
        ):
            if entry.kind == "experience":
                raise HTTPException(422, f"Keep at least one bullet for “{entry.title}”.")
            entry.included = False
    if edits.profil is not None:
        if body.profil is None or (edits.profil == "tailored" and not body.profil.text):
            raise HTTPException(422, "There is no rewrite of the Profil.")
        body.profil.use = edits.profil
    if edits.skills is not None:
        if body.skills is None or (edits.skills == "tailored" and not body.skills.tailored):
            raise HTTPException(422, "There is no rewrite of the Skills block.")
        body.skills.use = edits.skills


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
    rec.state = {**body.model_dump(mode="json"), "signature": rec.state.get("signature")}
    rec.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(rec)
    _write_files(rec.id, master, body, assets, cfg)
    return to_cv(rec, job, current_version, master_hash)
