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


def contains_term(haystack: str, term: str) -> bool:
    """`term` appears in `haystack` as a whole token (both already folded).

    "java" is not found in "javascript"; "c++" is found in "c, c++ and rust".
    """
    if not term:
        return False
    pattern = rf"(?<![a-z0-9+#]){re.escape(term)}(?![a-z0-9+#])"
    return re.search(pattern, haystack) is not None
