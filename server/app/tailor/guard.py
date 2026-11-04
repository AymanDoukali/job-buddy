"""The deterministic floor under every rewrite: code can be sure about two things only, a number
and a technical name. Whatever the facts do not contain is refused here; meaning (emphasis,
inference, ownership...) is the auditor's job."""

import re
from collections.abc import Iterable

from app.matching.normalize import fold

_NUM = re.compile(r"\d+(?:[.,]\d+)?")
_SPACE_THOUSANDS = re.compile(r"(?<=\d)[   ](?=\d{3}(?!\d))")  # 2 000
_SEP_THOUSANDS = re.compile(r"(?<![\d.,])([1-9]\d{0,2})[.,](?=\d{3}(?!\d))")  # 2,000 / 2.000
_TOKEN = re.compile(r"[^\W_][\w+#./-]*")
_NUMBER_UNIT = re.compile(r"\d+(?:[.,]\d+)?[A-Za-z]{1,3}")  # 40ms, 150M: a figure, not a name
_ALIASES = {"ia": "ai"}  # the French and English spellings of the same acronym
_EDGES = ".,;:/-_"


def figures(text: str) -> set[str]:
    """Every number of a text, normalised: "2 000", "2,000" and "2000" are one figure; so are
    "86,7" and "86.7"."""
    t = _SEP_THOUSANDS.sub(r"\1", _SPACE_THOUSANDS.sub("", text))
    out = set()
    for m in _NUM.findall(t):
        m = m.replace(",", ".")
        out.add(m.rstrip("0").rstrip(".") if "." in m else str(int(m)))
    return out


def _canon(token: str) -> str:
    t = fold(token).strip(_EDGES)
    t = _ALIASES.get(t, t)
    return t[:-1] if len(t) > 3 and t.endswith("s") and not t.endswith("ss") else t  # LLMs = LLM


def _parts(canon: str) -> list[str]:
    return [p for p in (_canon(x) for x in re.split(r"[/\-_.]", canon)) if len(p) >= 2]


def vocabulary(texts: Iterable[str]) -> set[str]:
    """Every word of the texts (and the pieces of "CI/CD", "Node.js"), in comparable form."""
    vocab: set[str] = set()
    for text in texts:
        for token in _TOKEN.findall(text):
            c = _canon(token)
            vocab.add(c)
            vocab.update(_parts(c))
    return vocab


def _technical(token: str) -> bool:
    """Does it look like a tool, an acronym or a product name (FastAPI, RAG, C++, Qwen3, CI/CD)?"""
    t = token.strip(_EDGES)
    if "/" in t:
        return any(_technical(p) for p in t.split("/"))
    letters = sum(c.isalpha() for c in t)
    if len(t) < 2 or not letters or _NUMBER_UNIT.fullmatch(t):
        return False
    return bool(
        any(c.isdigit() for c in t)
        or any(c in "+#" for c in t)
        or re.search(r"[A-Za-z]{2,}\.[A-Za-z]", t)
        or (t.isupper() and letters >= 2)
        or re.search(r"[a-zà-ÿ][A-Z]", t)
    )


def _proper(text: str, m: re.Match[str]) -> bool:
    """A capitalised word in the middle of a sentence: Kubernetes, Terraform, Airflow. (A plain
    French or English word is lower case there; a sentence's first word is capitalised anyway.)"""
    t = m.group().strip(_EDGES)
    if len(t) < 3 or not t.isalpha() or not t[0].isupper() or not t[1:].islower():
        return False
    before = text[: m.start()].rstrip()
    return bool(before) and before[-1] not in ".!?:;"


def new_figures(text: str, sources: Iterable[str]) -> list[str]:
    known: set[str] = set()
    for s in sources:
        known |= figures(s)
    return sorted(figures(text) - known, key=float)


def new_names(text: str, sources: Iterable[str]) -> list[str]:
    """Technical names of `text` that none of the sources contains."""
    vocab = vocabulary(sources)
    bad = []
    for m in _TOKEN.finditer(text):
        token = m.group()
        if not (_technical(token) or _proper(text, m)):
            continue
        c = _canon(token)
        name = token.strip(_EDGES)
        if c not in vocab and not all(p in vocab for p in _parts(c)) and name not in bad:
            bad.append(name)
    return bad
