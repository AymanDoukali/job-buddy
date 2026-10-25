"""Compiling a CV with XeLaTeX and measuring what came out.

TeX itself tells us whether the CV fits: the build prints how many pages it made and, through a
one-line probe added at the very end of the document, how full the last page is (`\\pagetotal`
against `\\textheight`). The probe prints to the log only; it changes nothing on the page.

Safety: no shell escape, input restricted to the working folder, a time limit, and the working
folder holds only a copy of the CV and its photo.
"""

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from app.config import CvConfig
from app.cv.errors import CvError
from app.cv.latex import MasterCv

PROBE = r"\par\typeout{CVFILL:\the\pagetotal:\the\textheight}"
# TeX Live prints "! message" for the first error; this is all we ever surface of the log.
_ERROR = re.compile(r"^! (.{0,120})", re.M)


@dataclass
class Build:
    ok: bool
    pages: int = 0
    used_pt: float | None = None  # height of the content on the last page
    text_height_pt: float | None = None  # height available on a page
    overfull: int = 0  # lines that stick out of the margin (compare with the master's own count)
    missing_glyphs: list[str] = field(default_factory=list)
    error: str | None = None
    pdf: Path | None = None
    log: str = ""  # TeX's log, for the measuring run (cv/measure.py) to read its numbers from

    @property
    def free_pt(self) -> float | None:
        if self.used_pt is None or self.text_height_pt is None:
            return None
        return self.text_height_pt - self.used_pt


def find_xelatex(cfg: CvConfig) -> str:
    exe = shutil.which(cfg.xelatex or "xelatex")
    if not exe:
        raise CvError("no-latex", "XeLaTeX was not found on this computer.")
    return exe


def collect_assets(master: MasterCv, cfg: CvConfig) -> dict[str, Path]:
    """The files the master includes (its photo), looked up next to it. Missing ones fail early."""
    assets: dict[str, Path] = {}
    if master.photo_on and master.photo_file:
        if Path(master.photo_file).name != master.photo_file:
            raise CvError("photo-missing", "The photo must be a file name, not a path.")
        path = cfg.assets_path() / master.photo_file
        if not path.is_file():
            raise CvError("photo-missing", f"The photo {master.photo_file} was not found.")
        assets[master.photo_file] = path
    return assets


def with_probe(source: str) -> str:
    i = source.rfind(r"\end{document}")
    if i < 0:
        raise CvError("master-unreadable", "The CV has no \\end{document}.")
    return source[:i] + PROBE + "\n" + source[i:]


def compile_source(
    source: str, workdir: Path, assets: dict[str, Path], cfg: CvConfig, *, probe: bool = True
) -> Build:
    """Compile `source` in `workdir`. With `probe`, also measure how full the last page is."""
    exe = find_xelatex(cfg)
    workdir.mkdir(parents=True, exist_ok=True)
    for name, path in assets.items():
        shutil.copyfile(path, workdir / name)
    tex = workdir / "cv.tex"
    pdf = workdir / "cv.pdf"
    pdf.unlink(missing_ok=True)
    with tex.open("w", encoding="utf-8", newline="") as f:
        f.write(with_probe(source) if probe else source)

    env = {**os.environ, "openin_any": "p", "openout_any": "p"}  # paranoid file access
    try:
        run = subprocess.run(
            [exe, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", "cv.tex"],
            cwd=workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=cfg.timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return Build(False, error="The LaTeX build took too long and was stopped.")
    except OSError:
        raise CvError("no-latex", "XeLaTeX could not be started.") from None

    log_path = workdir / "cv.log"
    log = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    if run.returncode != 0 or not pdf.exists():
        m = _ERROR.search(log)
        return Build(False, error=f"LaTeX stopped: {m.group(1)}" if m else "LaTeX failed.")
    return parse_log(log, pdf)


def parse_log(log: str, pdf: Path) -> Build:
    pages = re.search(r"Output written on .*? \((\d+) pages?", log)
    fill = re.search(r"CVFILL:([\d.]+)pt:([\d.]+)pt", log)
    return Build(
        ok=True,
        pages=int(pages.group(1)) if pages else 0,
        used_pt=float(fill.group(1)) if fill else None,
        text_height_pt=float(fill.group(2)) if fill else None,
        overfull=len(re.findall(r"^Overfull \\hbox", log, re.M)),
        missing_glyphs=sorted(
            set(re.findall(r"Missing character: There is no (.+?) in font", log))
        ),
        pdf=pdf,
        log=log,
    )
