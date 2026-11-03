"""Skill coverage: how much of what the job asks for does the profile document?

Deterministic and explainable. The job's skills come from an LLM extraction (see llm.py); here
they are compared with the profile through an alias table ("k8s" = "Kubernetes").

Each skill ends in one of five states, from strongest evidence to none:
  demonstrated  used in an experience or project (its skills list or its text)
  listed        only declared in a skills group, with no experience attached
  mentioned     only in the summary or education text
  contradicted  the profile says the opposite ("sans expérience en Kubernetes")
  undocumented  nothing found. This is NOT proof the candidate lacks it: only that the profile
                does not say so. The "+" button in the panel lets the user document it.

False positives are limited three ways: whole-token matching, negation detection inside a
sentence, and extra conditions for ambiguous spellings (R, C, Go, AI...; see `_is_ambiguous`).
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from app.matching.normalize import (
    contains_term,
    fold,
    is_negated,
    sentences,
    term_pattern,
    words,
)
from app.profile_schema import Profile

Level = Literal["demonstrated", "listed", "mentioned"]

# One group = one skill: the first name is canonical, the others are spellings, abbreviations and
# French/English variants. Folded form (no accents, lowercase). Extend as real postings show gaps.
_GROUPS: list[tuple[str, ...]] = [
    ("javascript", "js", "ecmascript", "es6"),
    ("typescript", "ts"),
    ("python", "python3", "python 3"),
    ("react", "react.js", "reactjs", "react js"),
    ("node.js", "nodejs", "node js", "node"),
    ("vue.js", "vue", "vuejs"),
    ("angular", "angularjs", "angular.js"),
    ("next.js", "nextjs"),
    ("postgresql", "postgres", "psql"),
    ("mongodb", "mongo"),
    ("kubernetes", "k8s", "kube"),
    ("docker", "conteneurisation", "containerisation", "containerization", "conteneurs"),
    ("aws", "amazon web services"),
    ("gcp", "google cloud", "google cloud platform"),
    ("azure", "microsoft azure"),
    ("machine learning", "ml", "apprentissage automatique", "apprentissage machine"),
    ("deep learning", "apprentissage profond"),
    ("artificial intelligence", "ai", "ia", "intelligence artificielle"),
    (
        "generative ai",
        "genai",
        "gen ai",
        "ia generative",
        "intelligence artificielle generative",
    ),
    ("llm", "llms", "large language models", "grands modeles de langage", "modeles de langage"),
    ("nlp", "natural language processing", "traitement du langage naturel"),
    ("computer vision", "vision par ordinateur", "vision artificielle"),
    ("rag", "retrieval augmented generation", "retrieval-augmented generation"),
    ("data science", "science des donnees"),
    ("data engineering", "ingenierie des donnees"),
    ("data analysis", "analyse de donnees", "data analyse"),
    ("mlops", "ml ops"),
    ("devops", "dev ops"),
    ("ci/cd", "cicd", "ci cd", "ci-cd", "integration continue", "deploiement continu"),
    ("gitlab ci", "gitlab-ci"),
    ("rest api", "api rest", "apis rest", "restful", "api restful"),
    ("sql", "langage sql"),
    ("c++", "cpp"),
    ("c#", "csharp", "c sharp"),
    (".net", "dotnet", "dot net"),
    ("project management", "gestion de projet", "gestion de projets", "pilotage de projet"),
    ("agile", "methodes agiles", "methode agile", "agilite"),
    ("english", "anglais"),
    ("french", "francais"),
    ("german", "allemand"),
    ("spanish", "espagnol"),
    ("scikit-learn", "sklearn", "scikit learn"),
    ("pytorch", "torch"),
    ("fastapi", "fast api"),
    ("power bi", "powerbi"),
    ("excel", "microsoft excel"),
    ("unit testing", "tests unitaires"),
    ("test automation", "tests automatises", "automatisation des tests"),
    ("microservices", "micro-services", "micro services", "architecture microservices"),
    ("oop", "poo", "object oriented programming", "programmation orientee objet"),
    ("data visualization", "dataviz", "data visualisation", "visualisation de donnees"),
    ("spark", "apache spark", "pyspark"),
    ("airflow", "apache airflow"),
    ("kafka", "apache kafka"),
    ("vector database", "vector db", "vector store", "base de donnees vectorielle"),
    ("prompt engineering", "ingenierie de prompt"),
    ("fine-tuning", "fine tuning", "finetuning"),
    ("cybersecurity", "cybersecurite", "securite informatique"),
    ("html", "html5"),
    ("css", "css3"),
    ("tailwind css", "tailwind", "tailwindcss"),
    ("spring boot", "springboot"),
    ("ruby on rails", "rails"),
    ("golang", "go"),
    ("bash", "shell scripting", "scripts shell"),
]

_CANON: dict[str, str] = {}
_VARIANTS: dict[str, set[str]] = {}
for _group in _GROUPS:
    for _name in _group:
        _CANON[_name] = _group[0]
    _VARIANTS[_group[0]] = set(_group)

# How much each kind of evidence earns of a skill's weight. First-guess values: the benchmark
# (`python -m app.evaluate report`) shows whether they rank real jobs better than a flat 1.
LEVEL_WEIGHT: dict[Level, float] = {"demonstrated": 1.0, "listed": 0.85, "mentioned": 0.5}
_LEVEL_RANK: dict[Level, int] = {"demonstrated": 3, "listed": 2, "mentioned": 1}
NICE_WEIGHT = 0.35  # a nice-to-have skill counts this much compared to a required one

# Spellings that are also ordinary words or letters. In running text they only count with a
# technical neighbour ("Python, R and SQL", "langage Go") and, when very short, the right casing
# ("R", "Go", "AI", never "ai"/"go"): so "j'ai", "let's go", "R&D" do not match. In a skills list
# they count only as the whole entry.
_WORDLIKE = {"node", "spark", "rails", "torch", "kube", "mongo", "shell", "rest", "go"}
_SHORT = 2  # spellings this short need the exact uppercase/capitalised form in text
_WINDOW = 4  # words on each side searched for a technical neighbour
_CUES = {
    "language", "langage", "programming", "programmation", "scripting", "code", "coding",
    "developpement", "development", "developer", "developpeur", "engineer", "ingenieur", "stack",
    "framework", "library", "librairie", "package", "data", "donnees", "model", "modele",
    "modeles", "models", "algorithm", "algorithme", "technologies", "outils", "tools", "using",
    "utilisant", "microservice", "backend", "api", "rust", "java", "kotlin", "swift", "scala",
    "perl", "matlab", "julia", "linux", "git", "php", "ruby", "typescript", "javascript",
}  # fmt: skip


def _is_ambiguous(variant: str) -> bool:
    return len(variant) <= _SHORT or variant in _WORDLIKE


_KNOWN: set[str] = {v for vs in _VARIANTS.values() for v in vs if not _is_ambiguous(v)}


def canon(skill: str) -> str:
    s = re.sub(r"[\s.,;:]+$", "", fold(skill))
    return _CANON.get(s, s)


def _split(raw: str) -> list[str]:
    return [p.strip() for p in re.split(r"[;,|]|\s/\s", raw) if p.strip()]


def split_skills(raw: list[str]) -> list[str]:
    """The LLM sometimes returns "Python, SQL" as one entry: split on commas and semicolons."""
    seen: set[str] = set()
    unique = []
    for item in raw:
        for s in _split(item):
            if canon(s) not in seen:
                seen.add(canon(s))
                unique.append(s)
    return unique


@dataclass
class _Source:
    id: str
    kind: Literal["experience", "project", "group", "education", "summary"]
    listed: list[str] = field(default_factory=list)  # folded entries of its skills lists
    text: list[tuple[str, str]] = field(default_factory=list)  # (original, folded) sentences

    @property
    def level(self) -> Level:
        return {
            "experience": "demonstrated",
            "project": "demonstrated",
            "group": "listed",
            "education": "mentioned",
            "summary": "mentioned",
        }[self.kind]


def _prose(*parts: str) -> list[tuple[str, str]]:
    return [(s, fold(s)) for part in parts for s in sentences(part)]


def _entries(items: list[str]) -> list[str]:
    return [fold(p) for item in items for p in _split(item)]


def _sources(profile: Profile) -> list[_Source]:
    out: list[_Source] = []
    for e in profile.experiences:
        out.append(_Source(e.id, "experience", _entries(e.skills), _prose(e.title, *e.bullets)))
    for p in profile.projects:
        prose = _prose(p.name, p.description, *p.bullets)
        out.append(_Source(p.id, "project", _entries(p.skills), prose))
    for g in profile.skills:
        out.append(_Source(g.id, "group", _entries(g.items)))
    for edu in profile.education:
        out.append(_Source(edu.id, "education", [], _prose(edu.degree, edu.field, edu.notes)))
    out.append(_Source("summary", "summary", [], _prose(profile.summary)))
    return out


@dataclass
class SkillMatch:
    skill: str
    level: Level
    evidence_ids: list[str]  # best evidence first
    snippet: str | None  # the sentence that shows it, when it comes from text


@dataclass
class Coverage:
    required_matched: list[SkillMatch]
    required_undocumented: list[str]
    nice_matched: list[SkillMatch]
    nice_undocumented: list[str]
    contradicted: list[str]  # required or nice skills the profile explicitly says it lacks
    score: int | None  # None when the job lists no skills


def _list_hit(entries: list[str], variants: set[str]) -> bool:
    for entry in entries:
        for v in variants:
            if entry == v:
                return True
            if not _is_ambiguous(v) and contains_term(entry, v):  # "python (pandas)"
                return True
    return False


def _has_cue(folded: str, start: int, end: int) -> bool:
    """A technical word near the match: it is about technology, not the ordinary word."""
    near = words(folded[:start])[-_WINDOW:] + words(folded[end:])[:_WINDOW]
    if any(w in _CUES for w in near):
        return True
    joined = " ".join(near)
    return any(contains_term(joined, k) for k in _KNOWN)


def _exact_case(original: str, variant: str) -> bool:
    """Short spellings must appear as "R", "Go", "AI": uppercase or capitalised."""
    for form in {variant.upper(), variant.capitalize()}:
        if re.search(rf"(?<![A-Za-z0-9+#']){re.escape(form)}(?![A-Za-z0-9+#])", original):
            return True
    return False


def _text_hit(sents: list[tuple[str, str]], variants: set[str]) -> tuple[str | None, bool]:
    """(sentence that shows the skill, whether it was only found negated)."""
    negated_seen = False
    for original, folded in sents:
        for v in variants:
            for m in term_pattern(v).finditer(folded):
                if _is_ambiguous(v):
                    if len(v) <= _SHORT and not _exact_case(original, v):
                        continue
                    if not _has_cue(folded, m.start(), m.end()):
                        continue
                if is_negated(folded, m.start()):
                    negated_seen = True
                    continue
                return original, False
    return None, negated_seen


def _find(skill: str, sources: list[_Source]) -> tuple[SkillMatch | None, bool]:
    """(match or None, True when the only mentions were negated)."""
    variants = _VARIANTS.get(canon(skill), {canon(skill)})
    found: list[tuple[Level, str, str | None]] = []
    negated = False
    for src in sources:
        if _list_hit(src.listed, variants):
            found.append((src.level, src.id, None))
            continue
        snippet, neg = _text_hit(src.text, variants)
        negated = negated or neg
        if snippet is not None:
            found.append((src.level, src.id, snippet))
    if not found:
        return None, negated
    found.sort(key=lambda f: _LEVEL_RANK[f[0]], reverse=True)
    best = found[0][0]
    snippet = next((sn for lvl, _, sn in found if lvl == best and sn), None)
    return SkillMatch(skill, best, [i for _, i, _ in found], snippet), negated


def skill_coverage(required: list[str], nice: list[str], profile: Profile) -> Coverage:
    sources = _sources(profile)
    required, nice = split_skills(required), split_skills(nice)
    cov = Coverage([], [], [], [], [], None)
    total = earned = 0.0
    for skills, weight, matched, undocumented in (
        (required, 1.0, cov.required_matched, cov.required_undocumented),
        (nice, NICE_WEIGHT, cov.nice_matched, cov.nice_undocumented),
    ):
        for skill in skills:
            hit, negated = _find(skill, sources)
            total += weight
            if hit is None:
                undocumented.append(skill)
                if negated:
                    cov.contradicted.append(skill)
            else:
                matched.append(hit)
                earned += weight * LEVEL_WEIGHT[hit.level]
    if total:
        cov.score = round(100 * earned / total)
    return cov


# -- single-text checks, for the CV pipeline -----------------------------------------------------
def mentions(skill: str, text: str) -> bool:
    """Does `text` (a bullet, a summary...) show `skill`? Same alias, whole-token, negation and
    ambiguity rules as the coverage score."""
    variants = _VARIANTS.get(canon(skill), {canon(skill)})
    snippet, _ = _text_hit(_prose(text), variants)
    return snippet is not None


def listed_in(skill: str, entries: list[str]) -> bool:
    """Is `skill` one of the entries of a skills list (aliases included)?"""
    variants = _VARIANTS.get(canon(skill), {canon(skill)})
    return _list_hit(_entries(entries), variants)
