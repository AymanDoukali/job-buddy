"""Deterministic fact-check of a rewritten bullet against the facts it cites.

A rewrite may shorten, reorder, translate and use the posting's vocabulary for something the facts
already say. It may not add. Three things are checked here, the ones a model most often gets wrong
and a reader can least afford:

  numbers   every figure in the bullet is in the cited facts (86,7 and 86.7 are the same figure)
  names     every technology / product / organisation named is in the cited facts or the entry's
            skills, directly or as a known alias ("RAG" = "Retrieval-Augmented Generation")
  results   no outcome verb (reduced, improved, gained...) unless a cited fact has one: an
            objective or a design never becomes a result

The AI judge (plan.py) covers what words cannot (meaning, scope, finished vs in progress).
"""

import re

from app.cv.latex import normalize_text
from app.matching.normalize import contains_term, fold
from app.matching.skills import _VARIANTS, canon, listed_in, mentions

MAX_BULLET_CHARS = 260  # about two lines of the master's layout

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
_TOKEN = re.compile(r"[A-Za-zÀ-ÿ0-9][A-Za-zÀ-ÿ0-9+#./'’-]*")
_SENTENCE_END = re.compile(r"[.:;!?]\s*$")
# Outcome words by family (French and English stems, matched at the start of a word). A bullet
# using a family needs a cited fact in the same family: a design or an objective is not a result.
_RESULT_FAMILIES = [
    ("reduc", "réduc", "réduis", "reduis", "diminu", "decreas", "cut"),
    ("amélior", "amelior", "improv", "enhanc"),
    ("augment", "increas", "boost", "hausse"),
    ("accél", "accel", "faster", "plus rapide", "speed"),
    ("économ", "econom", "save", "saving", "gain"),
    ("doubl", "tripl"),
]


# Multi-word names ("Retrieval-Augmented Generation") contain result-like stems ("augment") that
# are not claims: they are blanked out before the result words are looked for.
_NAME_PHRASES = sorted(
    {v for vs in _VARIANTS.values() for v in vs if " " in v or "-" in v}, key=len, reverse=True
)


def _without_names(folded: str) -> str:
    for phrase in _NAME_PHRASES:
        folded = re.sub(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", " ", folded)
    return folded


def _has_family(text: str, family: tuple[str, ...]) -> str | None:
    for stem in family:
        if re.search(rf"\b{re.escape(stem)}", text):
            return stem
    return None


def numbers(text: str) -> set[str]:
    """Figures in a text, decimal comma unified with the point and trailing zeros dropped."""
    out = set()
    for n in _NUMBER.findall(text):
        n = n.replace(",", ".")
        if "." in n:
            n = n.rstrip("0").rstrip(".")
        out.add(n)
    return out


def named_terms(text: str) -> list[str]:
    """Words that name something: capitalised mid-sentence, ALL-CAPS, or with inner capitals/digits.

    The first word of a sentence is skipped (it is capitalised anyway).
    """
    terms: list[str] = []
    tokens = list(_TOKEN.finditer(text))
    for i, m in enumerate(tokens):
        tok = m.group().strip("-./'’")
        if len(tok) < 2:
            continue
        before = text[: m.start()]
        sentence_start = i == 0 or _SENTENCE_END.search(before) is not None
        inner_caps = any(c.isupper() for c in tok[1:])
        has_digit = any(c.isdigit() for c in tok) and any(c.isalpha() for c in tok)
        capitalised = tok[0].isupper()
        if inner_caps or has_digit or (capitalised and not sentence_start):
            terms.append(tok)
    return terms


def _alias_word_sets(bullet: str, haystack: str) -> list[set[str]]:
    """Word sets of alias phrases the bullet uses whose skill the sources also name.

    "Retrieval-Augmented Generation" in the bullet is covered when the sources say "RAG":
    each of its words then counts as supported.
    """
    folded = fold(bullet)
    sets = []
    for variants in _VARIANTS.values():
        if not any(contains_term(haystack, v) for v in variants):
            continue
        for v in variants:
            if (" " in v or "-" in v) and contains_term(folded, v):
                sets.append(set(re.findall(r"[a-z0-9]+", v)))
    return sets


def _supported(term: str, haystack: str, words_in: set[str], aliases: list[set[str]]) -> bool:
    f = fold(term)
    if contains_term(haystack, f) or contains_term(haystack, f.rstrip("s")):
        return True
    # A known alias of the same skill ("rag" / "retrieval augmented generation").
    c = canon(term)
    if any(contains_term(haystack, v) for v in _VARIANTS.get(c, ())):
        return True
    # "Microsoft Teams" when both words are there; hyphenated or dotted names as separate words.
    parts = [p for p in re.split(r"[\s./-]+", f) if len(p) >= 3]
    if parts and all(p in words_in or p.rstrip("s") in words_in for p in parts):
        return True
    term_words = set(re.findall(r"[a-z0-9]+", f))
    return any(term_words <= phrase for phrase in aliases)


def check_bullet(
    text: str,
    sources: list[str],
    extra_terms: list[str] | None = None,
    max_chars: int = MAX_BULLET_CHARS,
) -> list[str]:
    """Problems with `text` given the plain-text `sources` (cited facts) and the entry's skills.

    Returns an empty list when the bullet adds nothing the sources do not support.
    """
    problems: list[str] = []
    clean = normalize_text(text)
    if not clean:
        return ["The bullet is empty."]
    if len(clean) > max_chars:
        problems.append(f"Too long ({len(clean)} characters, at most {max_chars}).")

    source_text = " ".join([*sources, *(extra_terms or [])])
    haystack = fold(source_text)
    words_in = set(re.findall(r"[a-z0-9]+", haystack))

    new_numbers = numbers(clean) - numbers(source_text)
    if new_numbers:
        problems.append("Figure(s) not in the cited facts: " + ", ".join(sorted(new_numbers)))

    aliases = _alias_word_sets(clean, haystack)
    unsupported = []
    for term in dict.fromkeys(named_terms(clean)):
        if not _supported(term, haystack, words_in, aliases):
            unsupported.append(term)
    if unsupported:
        problems.append("Name(s) not in the cited facts: " + ", ".join(unsupported))

    low, src_low = _without_names(fold(clean)), _without_names(haystack)
    for family in _RESULT_FAMILIES:
        hit = _has_family(low, family)
        if hit and not _has_family(src_low, family):
            problems.append(f"Claims a result the cited facts do not state ('{hit}').")
            break
    return problems


def keyword_problems(
    text: str, keywords: list[str], sources: list[str], extra_terms: list[str] | None = None
) -> list[str]:
    """Posting keywords the writer worked into `text` must be backed by the cited facts.

    A keyword that does not appear in the text is simply not used (no problem). One that does
    appear must be shown by a cited fact, or be one of the entry's own skills."""
    joined = " ".join(sources)
    problems = []
    for kw in dict.fromkeys(k.strip() for k in keywords if k.strip()):
        if not mentions(kw, text):
            continue
        if mentions(kw, joined) or listed_in(kw, extra_terms or []):
            continue
        problems.append(f"The keyword '{kw}' is used but no cited fact shows it.")
    return problems


def _opener(text: str) -> str:
    words_ = re.findall(r"[A-Za-zÀ-ÿ0-9]+", text)
    return fold(words_[0]) if words_ else ""


def compact_problems(compact: str, *wordings: str) -> list[str]:
    """A one-line version keeps the opening word of the full wording (or of the original): the
    CV then reads as one style ("Conception de...", "Développement de...") instead of mixing
    sentences and fragments."""
    if not compact:
        return []
    allowed = {_opener(w) for w in wordings if w}
    if _opener(compact) not in allowed:
        return ["The one-line version must open like the bullet does, with its action noun."]
    return []
