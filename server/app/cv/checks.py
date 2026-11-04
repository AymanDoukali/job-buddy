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

import math
import re

from app.cv.latex import normalize_text
from app.matching.normalize import contains_term, fold
from app.matching.skills import _VARIANTS, canon, listed_in, mentions

MAX_BULLET_CHARS = 260  # about two lines of the master's layout

_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")
# 1 000 / 12 500 000 written with (non-breaking) spaces; "2024 150" is not one figure because the
# first group must not follow a digit and each later group has exactly three digits.
_THOUSANDS = re.compile(r"(?<![\d.,])(\d{1,3})((?:[   ]\d{3})+)(?!\d)")
# "40ms", "3ème", "10k", "2Go": a figure and its unit, not a name (the figure is checked as such).
_UNIT_TOKEN = re.compile(r"^\d+(?:[.,]\d+)?(?:[a-zA-Zµ°%éèê]{1,4})$")
# French elision glued to a name: l'IA, d'Instructor, qu'OpenAI.
_ELISION = re.compile(r"^(?:qu|[ldjmnstc])['’]", re.IGNORECASE)
# Words that contain an outcome stem without being an outcome ("doublons", "saveur").
_FALSE_FRIENDS = re.compile(
    r"\b(?:doublons?|saveurs?|cutting[- ]edge|dimensionality reduction|réduction de dimension\w*"
    r"|reduction de dimension\w*)\b"
)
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
    """Figures in a text, decimal comma unified with the point and trailing zeros dropped.

    "1 000" and "1000" are one figure (a space or a non-breaking space between thousands)."""
    out = set()
    for n in _NUMBER.findall(
        _THOUSANDS.sub(lambda m: m.group(1) + m.group(2).replace(" ", ""), text)
    ):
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
        if len(tok) < 2 or _UNIT_TOKEN.match(tok):
            continue
        elided = _ELISION.sub("", tok)
        if elided != tok:  # "l'IA" names IA; "l'équipe" names nothing
            tok = elided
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

    low = _FALSE_FRIENDS.sub(" ", _without_names(fold(clean)))
    src_low = _FALSE_FRIENDS.sub(" ", _without_names(haystack))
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


# -- qualifiers and scope (the claims words most often change without a number or a name) --------
# A family is satisfied by ANY of its spellings. If a cited fact carries a qualifier, the bullet
# must carry it too; otherwise a limited claim reads as a finished or broader one.
_QUALIFIERS = [
    ("en cours", "in progress", "ongoing", "en développement", "en developpement", "wip"),
    ("backtest",),
    ("prototype", "poc", "proof of concept", "preuve de concept"),
    ("non déployé", "non deploye", "pas déployé", "pas deploye", "not deployed", "hors production"),
    ("expériment", "experiment"),
    ("projet personnel", "personal project", "académique", "academique", "academic"),
]


def qualifier_problems(text: str, sources: list[str]) -> list[str]:
    """Qualifiers the CITED facts carry that `text` leaves out. Context shared by a whole entry
    (a project's description) is left to the judge: it would otherwise fail every bullet."""
    low, src = fold(text), fold(" ".join(sources))
    problems = []
    for family in _QUALIFIERS:
        in_sources = next((q for q in family if _word_start(src, q)), None)
        if in_sources and not any(_word_start(low, q) for q in family):
            problems.append(f"Drops the qualifier '{in_sources}' that the cited facts carry.")
    return problems


def _word_start(folded: str, stem: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(fold(stem))}", folded) is not None


# Words that claim more ownership or reach than a contributor's bullet may. Each needs a cited fact
# (or the entry's context) with a word of the same family.
_SCOPE = [
    (
        "lead",
        "led",
        "leading",
        "dirig",
        "encadr",
        "supervis",
        "mentor",
        "manag",
        "pilotage d'equipe",
    ),
    ("owner", "ownership", "responsable de", "porteur"),
    ("architect",),
    ("en production", "in production", "mise en production", "mis en production"),
    ("grande echelle", "large-scale", "large scale", "at scale", "a l'echelle"),
    ("bout en bout", "end-to-end", "end to end"),
    ("entreprise", "enterprise"),
]


def scope_problems(text: str, evidence: list[str]) -> list[str]:
    """Scope words in `text` that none of `evidence` (cited facts, entry context, skills) uses."""
    low, src = fold(text), fold(" ".join(evidence))
    problems = []
    for family in _SCOPE:
        hit = next((s for s in family if _word_start(low, s)), None)
        if hit and not any(_word_start(src, s) for s in family):
            problems.append(f"Claims a scope the cited facts do not state ('{hit}').")
    return problems


# -- a rewrite must not be WORSE than its fact (it can be true and still be a regression) -------
def lost_figure_problems(text: str, fact_text: str) -> list[str]:
    """Figures the fact states that `text` no longer shows. A figure is the strongest proof a bullet
    has: "86,7 %" must not become "a high score"."""
    lost = numbers(fact_text) - numbers(text)
    return [f"Loses the figure(s) the fact states: {', '.join(sorted(lost))}."] if lost else []


def dropped_keyword_problems(text: str, keep: list[str]) -> list[str]:
    """Posting keywords the plan said THIS fact carries (and the fact shows) that `text` dropped."""
    gone = [k for k in dict.fromkeys(k.strip() for k in keep if k.strip()) if not mentions(k, text)]
    return [f"Drops the posting keyword(s) the fact carries: {', '.join(gone)}."] if gone else []


# Padding that sounds good and says nothing; allowed only if the facts use the word themselves.
_FILLER = (
    "successfully", "extensive", "extensively", "seamless", "seamlessly", "cutting-edge",
    "state-of-the-art", "innovative", "impactful", "leveraging", "avec succes",
    "de maniere efficace", "de maniere optimale", "de pointe",
)  # fmt: skip


def filler_problems(text: str, evidence: list[str]) -> list[str]:
    low, src = fold(text), fold(" ".join(evidence))
    used = [w for w in _FILLER if _word_start(low, w) and not _word_start(src, w)]
    return [f"Uses filler the facts do not support ('{used[0]}')."] if used else []


# -- keep what makes the bullet specific, and never claim what the profile cannot back -------------
def lost_names_problems(text: str, fact_text: str, keep_share: float = 0.7) -> list[str]:
    """Tools, products and organisations the fact names that `text` dropped. A rewrite may leave
    out a minor one, not most of them: "(Jira et Microsoft Teams)" is what makes the bullet
    concrete. At least `keep_share` of the fact's names must survive (aliases count)."""
    names = list(dict.fromkeys(n for n in named_terms(fact_text) if len(n) >= 2))
    if not names:
        return []
    folded = fold(text)

    def kept(name: str) -> bool:
        f = fold(name)
        return (
            contains_term(folded, f)
            or contains_term(folded, f.rstrip("s"))
            or any(contains_term(folded, v) for v in _VARIANTS.get(canon(name), ()))
        )

    gone = [n for n in names if not kept(n)]
    allowed = len(names) - math.ceil(keep_share * len(names))
    if len(gone) > allowed:
        return [f"Drops the specifics the fact names: {', '.join(gone)}."]
    return []


def unbacked_problems(text: str, groups: list[list[str]]) -> list[str]:
    """Asks of the posting that NO fact of the profile shows (each group = the spellings of one
    ask) must not appear in the text: they would be a claim without a source."""
    said = [g[0] for g in groups if g and any(mentions(t, text) for t in g)]
    return [f"Claims what the profile cannot back: {', '.join(said)}."] if said else []
