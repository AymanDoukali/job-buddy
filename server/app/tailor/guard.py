"""The one thing code checks for certain: a figure the candidate's data never states."""

import re
from collections.abc import Iterable

_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_SPACE_THOUSANDS = re.compile(r"(?<=\d)[   ](?=\d{3}(?!\d))")  # 2 000
_SEP_THOUSANDS = re.compile(r"(?<![\d.,])([1-9]\d{0,2})[.,](?=\d{3}(?!\d))")  # 2,000 / 2.000


def figures(text: str) -> set[str]:
    """Every number of a text, normalised: "2 000", "2,000" and "2000" are one figure; so are
    "86,7" and "86.7"."""
    t = _SEP_THOUSANDS.sub(r"\1", _SPACE_THOUSANDS.sub("", text))
    out = set()
    for m in _NUM.findall(t):
        m = m.replace(",", ".")
        out.add(m.rstrip("0").rstrip(".") if "." in m else str(int(m)))
    return out


def new_figures(text: str, sources: Iterable[str]) -> list[str]:
    known: set[str] = set()
    for s in sources:
        known |= figures(s)
    return sorted(figures(text) - known, key=float)
