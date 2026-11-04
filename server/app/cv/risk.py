"""Which checked rewrites still deserve the AI judge. Pure code, no AI.

The deterministic checks (checks.py) already refuse new figures, new names, unsupported outcome
verbs, lost qualifiers and unsupported scope words. What is left is meaning: a causal link nobody
stated, a stronger action, two facts fused into one claim, a lot of vocabulary the facts never used.
A rewrite that is a plain paraphrase of ONE fact (nothing new in it) is not worth a judge call, so
the judge is asked about the rest, with the reason it was picked. Cheap to be wrong in the safe
direction: a risky rewrite that cannot be judged goes back to the original wording.
"""

import re

from app.cv.metrics import content_words
from app.matching.normalize import fold

# Words that link a cause to an effect or promise an outcome (French and English).
_CAUSAL = (
    "permettant",
    "permet de",
    "afin de",
    "afin d'",
    "grace a",
    "garantissant",
    "assurant",
    "resultant",
    "entrainant",
    "ce qui",
    "enabling",
    "ensuring",
    "resulting in",
    "leading to",
    "so that",
    "thereby",
    "which allows",
    "in order to",
)
# Actions stronger than a contributor's: caught here when the exact word is absent from the facts
# (the scope check refuses the most explicit ones; these are softer verbs a judge should weigh).
_STRONG_VERBS = (
    "optimis",
    "industrialis",
    "automatis",
    "deploy",
    "deplo",
    "fiabilis",
    "securis",
    "orchestr",
    "pilot",
    "drove",
    "spearhead",
    "transform",
    "revolution",
    "scal",
)
NEW_WORDS_SHARE = 0.34  # share of the bullet's content words that no source uses


def _has(folded: str, stems: tuple[str, ...]) -> list[str]:
    return [s for s in stems if re.search(rf"(?<![a-z0-9]){re.escape(s)}", folded)]


def risk_reasons(
    text: str,
    sources: list[str],
    context: list[str],
    *,
    ongoing: bool = False,
    known_terms: list[str] | None = None,
) -> list[str]:
    """Why `text` should be judged ([] = a plain paraphrase of its sources: skip the judge).

    `known_terms` are words the entry may use freely (its skills, the posting's spellings of the
    keywords its facts show)."""
    low = fold(text)
    src = fold(" ".join([*sources, *context]))
    reasons: list[str] = []
    if len(sources) > 1:
        reasons.append("merges several facts into one claim")
    if ongoing:
        reasons.append("describes work that is still in progress")
    causal = [c for c in _has(low, _CAUSAL) if not _has(src, (c,))]
    if causal:
        reasons.append(f"links cause and effect ({causal[0].strip()}) without the facts doing so")
    strong = [v for v in _has(low, _STRONG_VERBS) if not _has(src, (v,))]
    if strong:
        reasons.append(f"uses an action the facts do not use ({strong[0]})")
    words = content_words(text)
    if words:
        known = content_words(" ".join([*sources, *context, *(known_terms or [])]))
        new = words - known
        if len(new) / len(words) >= NEW_WORDS_SHARE:
            reasons.append(
                f"{len(new)} of {len(words)} content words are new ({', '.join(sorted(new)[:4])})"
            )
    return reasons
