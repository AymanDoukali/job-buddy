"""Pick the option of a select / radio group / list that says what we want to say.

A choice is returned only when exactly one option fits: an ambiguous answer is left to the user.
"""

import re
from collections.abc import Iterable

from app.apply.classify import fold

_YES = ["yes", "oui", "true", "vrai"]
_NO = ["no", "non", "false", "faux"]

# Groups of names for the same thing in French and English (folded).
_SYNONYMS = [
    ["france", "fr", "french republic"],
    ["belgique", "belgium", "be"],
    ["suisse", "switzerland", "ch"],
    ["allemagne", "germany", "de"],
    ["espagne", "spain", "es"],
    ["italie", "italy", "it"],
    ["royaume uni", "united kingdom", "uk", "great britain", "gb"],
    ["etats unis", "united states", "usa", "us", "united states of america"],
    ["canada", "ca"],
    ["luxembourg", "lu"],
    ["maroc", "morocco", "ma"],
    ["tunisie", "tunisia", "tn"],
    ["algerie", "algeria", "dz"],
    ["portugal", "pt"],
    ["pays bas", "netherlands", "nl", "holland"],
    ["irlande", "ireland", "ie"],
    ["master", "bac 5", "bac+5", "msc", "m2", "ms", "mastere", "master s degree", "masters"],
    ["licence", "bachelor", "bac 3", "bac+3", "l3", "bachelor s degree"],
    ["doctorat", "phd", "doctorate"],
    ["bac 2", "bac+2", "dut", "bts", "but", "associate degree"],
    ["ingenieur", "engineer", "engineering degree", "diplome d ingenieur"],
]
_GROUP = {fold(w): g for g in _SYNONYMS for w in g}

_CEFR = {
    "native": [
        "native",
        "natif",
        "bilingue",
        "bilingual",
        "langue maternelle",
        "mother tongue",
        "c2",
    ],
    "c2": ["c2", "proficient", "maitrise", "native", "natif", "bilingue"],
    "c1": ["c1", "advanced", "avance", "courant", "fluent", "professional"],
    "b2": ["b2", "upper intermediate", "intermediaire superieur", "good", "bon"],
    "b1": ["b1", "intermediate", "intermediaire"],
    "a2": ["a2", "elementary", "notions", "basic", "basique", "debutant"],
    "a1": ["a1", "beginner", "debutant"],
}


# A language in the ways a profile (often French) and a form (often English) name it.
LANGUAGES = {
    "english": ("english", "anglais"),
    "french": ("french", "francais"),
    "spanish": ("spanish", "espagnol"),
    "german": ("german", "allemand"),
    "italian": ("italian", "italien"),
    "arabic": ("arabic", "arabe"),
    "portuguese": ("portuguese", "portugais"),
}


def language_wordings(name: str) -> list[str]:
    """Every wording of a language name ("Anglais" -> anglais, english)."""
    n = fold(name)
    for names in LANGUAGES.values():
        if any(w == n or w in n for w in names):
            return list(names)
    return [n]


def candidates(wanted: str) -> list[str]:
    """The wanted text plus the other ways to write it (yes/oui, France/FR, Master/Bac+5...)."""
    w = fold(wanted)
    out = [w]
    if w in _YES:
        out += [x for x in _YES if x != w]
    elif w in _NO:
        out += [x for x in _NO if x != w]
    group = _GROUP.get(w)
    if group:
        out += [fold(x) for x in group if fold(x) != w]
    return out


def level_candidates(level_text: str) -> list[str]:
    """A free-text language level ("Avancé (C1 - IELTS 7.5/9)", "Natif") as option wordings."""
    t = fold(level_text)
    out = [t]
    code = re.search(r"\b([abc][12])\b", t)
    if code:
        out += _CEFR.get(code.group(1), [code.group(1)])
    for key, words in _CEFR.items():
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words if len(w) > 2):
            out += words
            if key == "native":
                break
    seen: set[str] = set()
    return [c for c in out if not (c in seen or seen.add(c))]


def _matches(option: str, wanted: str) -> bool:
    o = fold(option)
    if not o or not wanted:
        return False
    if o == wanted:
        return True
    # "Yes, I consent" for "yes"; "C1 - Advanced" for "c1": the wanted text as whole words inside
    return re.search(rf"(^| ){re.escape(wanted)}( |$)", o) is not None


def choose(options: Iterable[str], wanted: Iterable[str] | str) -> str | None:
    """The one option matching the first wording that matches anything (exact before contained)."""
    opts = list(options)
    wordings = [fold(wanted)] if isinstance(wanted, str) else [fold(w) for w in wanted]
    for w in wordings:
        exact = [o for o in opts if fold(o) == w]
        if len(exact) == 1:
            return exact[0]
        if len(exact) > 1:
            return None
        # Short codes ("de", "it", "ca") only ever match a whole option, never a word inside one.
        loose = [o for o in opts if len(w) > 2 and _matches(o, w)]
        if len(loose) == 1:
            return loose[0]
        if len(loose) > 1:
            return None
    return None
