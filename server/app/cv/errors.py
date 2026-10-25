from typing import Literal

CvErrorKind = Literal[
    "no-master",
    "master-unreadable",
    "master-changed",
    "photo-missing",
    "no-latex",
    "compile-failed",
    "not-found",
]

_HINTS: dict[str, str] = {
    "no-master": (
        "Import your master CV (.tex) in Edit profile > Master CV "
        "(or set cv.master_tex in server/config.yaml)."
    ),
    "master-unreadable": (
        "The master CV must contain \\cvexperience and \\cvproject entries, like the template."
    ),
    "master-changed": "Tailor the CV again for this job: the master CV was edited since.",
    "photo-missing": (
        "Import the photo together with the master CV in Edit profile > Master CV, or switch it "
        "off with \\cvphotofalse in the master."
    ),
    "no-latex": (
        "Install TeX Live / MiKTeX and make sure xelatex is on PATH, or set cv.xelatex in "
        "server/config.yaml."
    ),
    "compile-failed": "Open the master CV in your editor and check that it compiles on its own.",
    "not-found": "Create a tailored CV for this job first.",
}


class CvError(Exception):
    """A problem with the CV tooling itself (files, LaTeX), never with the AI."""

    def __init__(self, kind: CvErrorKind, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message

    @property
    def hint(self) -> str:
        return _HINTS[self.kind]
