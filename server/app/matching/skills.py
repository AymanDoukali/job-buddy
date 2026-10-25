"""Skill coverage: how many of the skills a job asks for does the profile show?

Deterministic and explainable. The job's skills come from an LLM extraction (see llm.py); here
they are compared with the profile through an alias table, so "k8s" matches "Kubernetes" and
"apprentissage automatique" matches "machine learning". Anything not found is only "not found in
your profile": the LLM rubric pass then judges whether a related skill covers it.
"""

import re
from dataclasses import dataclass, field

from app.matching.normalize import contains_term, fold
from app.profile_schema import Profile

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

# Spellings shorter than this are too ambiguous in running text ("go", "ai", "r", "c"): they only
# count when they are an entry of a skills list, never when found inside a sentence.
_MIN_TEXT_LEN = 3

_NICE_WEIGHT = 0.35  # a nice-to-have skill counts this much compared to a required one
_TEXT_WEIGHT = 0.85  # mentioned in a bullet but not listed as a skill


def canon(skill: str) -> str:
    s = re.sub(r"[\s.,;:]+$", "", fold(skill))
    return _CANON.get(s, s)


def split_skills(raw: list[str]) -> list[str]:
    """The LLM sometimes returns "Python, SQL" as one entry: split on commas and semicolons."""
    out: list[str] = []
    for item in raw:
        out.extend(p.strip() for p in re.split(r"[;,]|\s/\s", item) if p.strip())
    seen: set[str] = set()
    unique = []
    for s in out:
        if canon(s) not in seen:
            seen.add(canon(s))
            unique.append(s)
    return unique


@dataclass
class _Source:
    id: str
    listed: list[str] = field(default_factory=list)  # folded entries of its skills lists
    text: str = ""  # folded bullets / description


def _sources(profile: Profile) -> list[_Source]:
    sources: list[_Source] = []
    for e in profile.experiences:
        text = fold(" ".join([e.title, *e.bullets]))
        sources.append(_Source(e.id, [fold(s) for s in e.skills], text))
    for p in profile.projects:
        text = fold(" ".join([p.name, p.description, *p.bullets]))
        sources.append(_Source(p.id, [fold(s) for s in p.skills], text))
    for g in profile.skills:
        sources.append(_Source(g.id, [fold(s) for s in g.items], ""))
    for edu in profile.education:
        sources.append(_Source(edu.id, [], fold(" ".join([edu.degree, edu.field, edu.notes]))))
    sources.append(_Source("summary", [], fold(profile.summary)))
    return sources


@dataclass
class SkillMatch:
    skill: str
    via: str  # "skill-list" | "text"
    evidence_ids: list[str]


@dataclass
class Coverage:
    required_matched: list[SkillMatch]
    required_missing: list[str]
    nice_matched: list[SkillMatch]
    nice_missing: list[str]
    score: int | None  # None when the job lists no skills


def _find(skill: str, sources: list[_Source]) -> SkillMatch | None:
    c = canon(skill)
    variants = _VARIANTS.get(c, {c})
    listed_ids: list[str] = []
    text_ids: list[str] = []
    for src in sources:
        if any(entry == v or contains_term(entry, v) for entry in src.listed for v in variants):
            listed_ids.append(src.id)
        elif any(len(v) >= _MIN_TEXT_LEN and contains_term(src.text, v) for v in variants):
            text_ids.append(src.id)
    if listed_ids:
        return SkillMatch(skill, "skill-list", listed_ids + text_ids)
    if text_ids:
        return SkillMatch(skill, "text", text_ids)
    return None


def skill_coverage(required: list[str], nice: list[str], profile: Profile) -> Coverage:
    sources = _sources(profile)
    required, nice = split_skills(required), split_skills(nice)
    cov = Coverage([], [], [], [], None)
    total = earned = 0.0
    for skills, weight, matched, missing in (
        (required, 1.0, cov.required_matched, cov.required_missing),
        (nice, _NICE_WEIGHT, cov.nice_matched, cov.nice_missing),
    ):
        for skill in skills:
            hit = _find(skill, sources)
            total += weight
            if hit is None:
                missing.append(skill)
            else:
                matched.append(hit)
                earned += weight * (1.0 if hit.via == "skill-list" else _TEXT_WEIGHT)
    if total:
        cov.score = round(100 * earned / total)
    return cov
