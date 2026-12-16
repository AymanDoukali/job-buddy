"""PDF of the letter: Word itself opens the .docx and saves it as PDF, so the PDF is exactly
what the user sees in Word (same fonts, same spacing). Needs Microsoft Word
on this machine (Windows)."""

import subprocess
import tempfile
from pathlib import Path

from fastapi import HTTPException

# SaveAs2 format 17 = PDF. Quit in `finally` so a failure never leaves a hidden Word running.
_SCRIPT = """
$ErrorActionPreference = 'Stop'
$word = New-Object -ComObject Word.Application
try {
  $word.Visible = $false
  $word.DisplayAlerts = 0
  $doc = $word.Documents.Open($args[0], $false, $true)
  $doc.SaveAs2($args[1], 17)
  $doc.Close($false)
} finally { $word.Quit() }
"""
TIMEOUT_SECONDS = 90


def to_pdf(docx: bytes) -> bytes:
    with tempfile.TemporaryDirectory() as folder:
        src, dst = Path(folder, "letter.docx"), Path(folder, "letter.pdf")
        src.write_bytes(docx)
        cmd = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            f"& {{{_SCRIPT}}}",
            str(src),
            str(dst),
        ]
        try:
            done = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_SECONDS)
        except (FileNotFoundError, subprocess.TimeoutExpired):
            done = None
        if done is None or done.returncode != 0 or not dst.is_file():
            raise HTTPException(
                501,
                "The PDF could not be made: it needs Microsoft Word on this computer. "
                "Download the .docx and save it as PDF from Word.",
            )
        return dst.read_bytes()
