import re
import unicodedata


def fold(text: str | None) -> str:
    """Lowercase, accents removed, apostrophes straightened, whitespace collapsed.

    "Île-de-France" -> "ile-de-france". Used to compare French and English text loosely.
    """
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFKD", text.replace("’", "'"))
    stripped = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", stripped.lower()).strip()


def term_pattern(term: str) -> re.Pattern[str]:
    """`term` as a whole token: "java" is not found in "javascript", "c++" is in "c, c++ and r"."""
    return re.compile(rf"(?<![a-z0-9+#]){re.escape(term)}(?![a-z0-9+#])")


def contains_term(haystack: str, term: str) -> bool:
    """`term` appears in `haystack` as a whole token (both already folded)."""
    return bool(term) and term_pattern(term).search(haystack) is not None


def sentences(text: str) -> list[str]:
    """Sentences and bullets of a text; negation never reaches across one."""
    parts = re.split(r"(?<=[.!?;:])\s+|[\n\r•·]+", text)
    return [p.strip() for p in parts if p and p.strip()]


def words(folded: str) -> list[str]:
    return re.findall(r"[a-z0-9]+(?:['+#][a-z0-9]+)*", folded)


# Words that turn a nearby skill into its opposite ("sans expérience en Java", "no Kubernetes").
_NEGATORS = {
    "sans",
    "no",
    "not",
    "without",
    "aucun",
    "aucune",
    "jamais",
    "never",
    "pas",
    "non",
    "lack",
    "lacking",
    "ni",
    "neither",
    "nor",
    "absence",
}
# A contrast word ends the negation's reach: "pas de Java mais du Python" still has Python.
_CONTRAST = {"mais", "but", "however", "cependant", "toutefois", "although", "though", "whereas"}
_NEGATION_REACH = 5  # words before the term that can negate it


def is_negated(folded_sentence: str, start: int) -> bool:
    """Is the term starting at `start` inside a negation ("pas d'expérience en", "without")?"""
    before = words(folded_sentence[:start])[-_NEGATION_REACH:]
    for w in reversed(before):
        if w in _CONTRAST:
            return False
        if w in _NEGATORS:
            return True
    return False


def quote_supported(quote: str, source: str, threshold: float = 0.8) -> bool:
    """Is `quote` really in `source`? Exact (loosely folded) or nearly: models paraphrase slightly.

    Quotes of fewer than 4 words must appear whole; longer ones may miss a few words.
    """
    q, src = fold(quote), fold(source)
    if not q:
        return False
    if q in src:
        return True
    q_words = words(q)
    if len(q_words) < 4:
        return False
    src_words = set(words(src))
    return sum(w in src_words for w in q_words) / len(q_words) >= threshold
