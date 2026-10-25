"""The master CV imported by the user in the profile editor.

It lives in `data/cv_master/` (the .tex as `cv_master.tex`, plus the photo next to it). When it is
there, tailoring uses it; otherwise the path in config.yaml (`cv.master_tex`) still works, so an
existing setup keeps running. An import is checked in a scratch folder first (it must parse, and
compile when LaTeX and the photo are available) and only then replaces the previous one, so a bad
file never leaves the user without a working master.
"""

import base64
import binascii
import re
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from fastapi import HTTPException

from app.config import CvConfig, settings
from app.cv.compiler import compile_source
from app.cv.errors import CvError
from app.cv.latex import MasterCv, parse_dates, parse_master
from app.cv.schemas import MasterInfo, MasterUpload
from app.profile_schema import Profile

MASTER_NAME = "cv_master.tex"
MAX_TEX_BYTES = 1_000_000
MAX_ASSET_BYTES = 8_000_000
ASSET_EXTENSIONS = {".png", ".jpg", ".jpeg", ".pdf"}
_ASSET_NAME = re.compile(r"^[\w][\w .\-]{0,100}$")


def effective_config(cfg: CvConfig) -> CvConfig:
    """`cfg`, pointed at the imported master when there is one."""
    tex = settings.master_dir / MASTER_NAME
    if tex.is_file():
        return cfg.model_copy(update={"master_tex": tex, "assets_dir": settings.master_dir})
    return cfg


def _read(path: Path) -> str:
    with path.open(encoding="utf-8", newline="") as f:
        return f.read()


def _parse(source: str) -> MasterCv:
    if "\x00" in source:
        raise CvError("master-unreadable", "That file is not a LaTeX text file.")
    try:
        master = parse_master(source)
    except ValueError:
        raise CvError("master-unreadable", "The master CV has no document body.") from None
    if not master.experiences:
        raise CvError("master-unreadable", "The master CV has no \\cvexperience entry.")
    return master


def _assets_in(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file() and p.name != MASTER_NAME)


def _unmatched(master: MasterCv, profile: Profile | None) -> list[str]:
    if profile is None or not profile.experiences:
        return []
    matched = {(e.start, e.end) for e in profile.experiences}
    return [
        c.args[0].strip()
        for c in master.experiences
        if (d := parse_dates(c.args[0])) is None or d not in matched
    ]


def describe(cfg: CvConfig, profile: Profile | None, checked: dict | None = None) -> MasterInfo:
    """What master tailoring would use right now, parsed (no LaTeX run) unless `checked`."""
    eff = effective_config(cfg)
    path = eff.master_path()
    uploaded = (settings.master_dir / MASTER_NAME).is_file()
    warnings: list[str] = []
    if not path.is_file():
        return MasterInfo(
            source="none", filename=None, updated_at=None, experiences=0, projects=0,
            photo_file=None, photo_present=False, assets=[], unmatched_dates=[], compiles=None,
            pages=None, free_pt=None, warnings=[],
        )  # fmt: skip
    try:
        master = _parse(_read(path))
    except CvError as e:
        return MasterInfo(
            source="uploaded" if uploaded else "config", filename=path.name, updated_at=None,
            experiences=0, projects=0, photo_file=None, photo_present=False, assets=[],
            unmatched_dates=[], compiles=None, pages=None, free_pt=None, warnings=[e.message],
        )  # fmt: skip
    photo = master.photo_file if master.photo_on else None
    present = photo is not None and (eff.assets_path() / photo).is_file()
    if photo and not present:
        warnings.append(f"The master asks for the photo {photo}: import it too, or switch it off.")
    unmatched = _unmatched(master, profile)
    if unmatched:
        warnings.append(
            "These master experiences match none of your profile's (compared by dates), so "
            "tailoring will leave them as they are: " + ", ".join(unmatched)
        )
    if profile is not None and profile.experiences and len(unmatched) == len(master.experiences):
        warnings.append("No experience of the master matches your profile: tailoring will refuse.")
    checked = checked or {}
    return MasterInfo(
        source="uploaded" if uploaded else "config",
        filename=path.name,
        updated_at=datetime.fromtimestamp(path.stat().st_mtime, UTC),
        experiences=len(master.experiences),
        projects=len(master.projects),
        photo_file=photo,
        photo_present=present,
        assets=_assets_in(eff.assets_path()) if uploaded else [],
        unmatched_dates=unmatched,
        compiles=checked.get("compiles"),
        pages=checked.get("pages"),
        free_pt=checked.get("free_pt"),
        warnings=[*warnings, *checked.get("warnings", [])],
    )


def _decode_assets(raw: dict[str, str]) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for name, b64 in raw.items():
        if not _ASSET_NAME.match(name) or Path(name).suffix.lower() not in ASSET_EXTENSIONS:
            raise HTTPException(
                422, f"'{name[:40]}' is not an accepted file name (png, jpg or pdf, no folders)."
            )
        try:
            data = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(422, f"'{name}' is not valid file data.") from None
        if not data or len(data) > MAX_ASSET_BYTES:
            raise HTTPException(422, f"'{name}' is empty or larger than 8 MB.")
        out[name] = data
    return out


def import_master(cfg: CvConfig, profile: Profile | None, upload: MasterUpload) -> MasterInfo:
    """Check the upload in a scratch folder, then make it the master."""
    eff = effective_config(cfg)
    current = eff.master_path()
    if upload.tex is None and not upload.assets:
        raise HTTPException(422, "Nothing to import.")
    if upload.tex is None:
        if not current.is_file():
            raise HTTPException(422, "Import the master .tex first, then its photo.")
        source = _read(current)
    else:
        source = upload.tex
        if len(source.encode("utf-8")) > MAX_TEX_BYTES:
            raise HTTPException(422, "That .tex file is larger than 1 MB.")
    master = _parse(source)
    assets = _decode_assets(upload.assets)

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="cv_master_", dir=settings.data_dir))
    try:
        # Start from what is already imported (the photo survives a .tex-only import).
        if settings.master_dir.is_dir():
            for name in _assets_in(settings.master_dir):
                shutil.copyfile(settings.master_dir / name, stage / name)
        elif upload.tex is None:
            for name in _assets_in(eff.assets_path()):
                shutil.copyfile(eff.assets_path() / name, stage / name)
        for name, data in assets.items():
            (stage / name).write_bytes(data)
        with (stage / MASTER_NAME).open("w", encoding="utf-8", newline="") as f:
            f.write(source)

        checked = _check(master, stage, cfg)
        if settings.master_dir.is_dir():
            shutil.rmtree(settings.master_dir)
        stage.replace(settings.master_dir)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return describe(cfg, profile, checked)


def _check(master: MasterCv, folder: Path, cfg: CvConfig) -> dict:
    """Compile the master as it will be used. A master that cannot compile is refused."""
    photo = master.photo_file if master.photo_on else None
    if photo and not (folder / photo).is_file():
        return {"compiles": None, "warnings": []}  # reported by describe(): import the photo too
    assets = {photo: folder / photo} if photo else {}
    with tempfile.TemporaryDirectory(prefix="cvcheck") as work:
        try:
            built = compile_source(master.source, Path(work), assets, cfg)
        except CvError as e:
            if e.kind != "no-latex":
                raise
            return {"compiles": None, "warnings": ["XeLaTeX was not found: not test-compiled."]}
    if not built.ok:  # the user's file is at fault, not the server: a refusal, not a 500
        raise HTTPException(
            422,
            f"This master CV does not compile ({built.error or 'LaTeX failed'}). "
            "Check that it builds on its own, then import it again.",
        )
    return {
        "compiles": True,
        "pages": built.pages,
        "free_pt": built.free_pt,
        "warnings": [] if built.pages == 1 else [f"The master is {built.pages} pages long."],
    }
