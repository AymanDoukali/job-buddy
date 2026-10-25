"""Preference filters: the job against what the user said they want.

A penalty needs a CONFIRMED incompatibility: an explicit value in the posting that contradicts an
explicit preference of the user, found by a deterministic rule. Anything weaker is reported as
"uncertain" or "unknown" and costs nothing:

- the job does not say              -> unknown
- the extractor was only guessing   -> uncertain (job.confidence == "low")
- cities vs regions (Nanterre in Île-de-France): text cannot decide; the AI may, but an AI-only
  verdict is penalised less and only when the posting states a physical presence is required.
- deal-breakers: only a keyword the posting states (not negated), or an AI verdict backed by an
  excerpt that really is in the posting, can cap the score (see `rule_deal_breakers` and llm.py).
"""

from app.matching.normalize import fold, is_negated, sentences, term_pattern, words
from app.matching.schemas import PrefCheck
from app.models import Job
from app.profile_schema import Preferences

PENALTY = {"work_mode": 10, "contract": 15}
LOCATION_PENALTY_AI = 8  # an AI-judged location mismatch, which no rule confirms
# A job paying a bit under your minimum is a smaller problem than one paying far under it.
SALARY_PENALTY_NEAR, SALARY_PENALTY_FAR = 15, 25
SALARY_NEAR_RATIO = 0.9
# Deal-breakers of at most this many words are also searched as keywords in the posting.
KEYWORD_MAX_WORDS = 3

# Hours/days/weeks/months in a working year (French conventions: 35 h weeks, 218 working days).
_PER_YEAR = {"hour": 1820, "day": 218, "week": 52, "month": 12, "year": 1}

_CONTRACTS = [  # (canonical, folded substrings). Order matters: "indetermin" before "determin".
    ("CDI", ("cdi", "permanent", "indetermin")),
    ("CDD", ("cdd", "fixed-term", "fixed term", "determin", "temporaire")),
    ("Stage", ("stage", "stagiaire", "internship")),
    ("Alternance", ("alternance", "apprenti", "professionnalisation", "work-study")),
    ("Freelance", ("freelance", "independant", "contractor", "portage")),
    ("Interim", ("interim", "travail temporaire")),
]


def contract_kinds(text: str | None) -> set[str]:
    """Canonical contract kinds named in a free-text value ("CDI, temps plein" -> {"CDI"})."""
    s = fold(text)
    kinds: set[str] = set()
    for kind, needles in _CONTRACTS:
        if any(n in s for n in needles):
            kinds.add(kind)
            if kind == "CDI":  # "indeterminee" also contains "determin": it is not a CDD
                s = s.replace("indetermin", "")
    return kinds


def yearly(amount: float, period: str | None) -> float | None:
    factor = _PER_YEAR.get(period or "")
    if factor is None:
        # No period stated: a number this large can only be a yearly figure.
        return amount if amount >= 10_000 else None
    return amount * factor


def _currency(c: str | None) -> str:
    return {"€": "EUR", "$": "USD", "£": "GBP"}.get((c or "").strip(), (c or "").strip().upper())


def _reliable(job: Job) -> bool:
    """Were the job's structured fields read from the page, or guessed by the fallback extractor?"""
    return job.confidence != "low"


def _mismatch(job: Job, key: str, detail: str, penalty: int) -> PrefCheck:
    """A contradiction between explicit values; 'uncertain' if the fields were only guessed."""
    if _reliable(job):
        return PrefCheck(key=key, status="mismatch", detail=detail, penalty=penalty, basis="rule")
    return PrefCheck(
        key=key,
        status="uncertain",
        detail=f"{detail} Not counted: the page had no structured data, so this may be wrong.",
        basis="rule",
    )


def check_location(job: Job, prefs: Preferences) -> PrefCheck:
    if not prefs.locations:
        return PrefCheck(key="location", status="n/a", detail="No preferred location set.")
    if job.remote_mode == "remote":
        return PrefCheck(
            key="location",
            status="ok",
            detail="Remote job: location does not matter.",
            basis="rule",
        )
    if not job.location:
        return PrefCheck(key="location", status="unknown", detail="The job gives no location.")
    where = fold(job.location)
    for pref in prefs.locations:
        if fold(pref) and fold(pref) in where:
            return PrefCheck(
                key="location",
                status="ok",
                detail=f"{job.location} matches {pref}.",
                basis="rule",
            )
    # Cities vs regions (Nanterre in Île-de-France) cannot be decided by text alone: left to the AI.
    return PrefCheck(
        key="location",
        status="uncertain",
        detail=f"{job.location}: not obviously within {', '.join(prefs.locations)}.",
    )


def settle_location(check: PrefCheck, job: Job, fit: str) -> PrefCheck:
    """Fold the AI's judgement into a location check the text could not decide."""
    if check.status != "uncertain" or check.basis == "rule":
        return check
    if fit == "match":
        return PrefCheck(
            key="location", status="ok", detail=check.detail + " AI: within them.", basis="ai"
        )
    if fit == "no_match":
        # Penalised only when the posting itself says presence on site is expected.
        if job.remote_mode in ("onsite", "hybrid") and _reliable(job):
            return PrefCheck(
                key="location",
                status="mismatch",
                detail=f"{check.detail} AI: outside them, and the job is {job.remote_mode}.",
                penalty=LOCATION_PENALTY_AI,
                basis="ai",
            )
        return PrefCheck(
            key="location",
            status="uncertain",
            detail=(
                f"{check.detail} AI: probably outside them, but the job does not state that "
                "presence on site is required, so it is not counted."
            ),
            basis="ai",
        )
    return check


def check_work_mode(job: Job, prefs: Preferences) -> PrefCheck:
    if not prefs.remote_modes:
        return PrefCheck(key="work_mode", status="n/a", detail="No work-mode preference set.")
    if not job.remote_mode:
        return PrefCheck(key="work_mode", status="unknown", detail="The job does not say.")
    if job.remote_mode in prefs.remote_modes:
        return PrefCheck(
            key="work_mode",
            status="ok",
            detail=f"{job.remote_mode} is acceptable.",
            basis="rule",
        )
    return _mismatch(
        job,
        "work_mode",
        f"Job is {job.remote_mode}; you accept {', '.join(prefs.remote_modes)}.",
        PENALTY["work_mode"],
    )


def check_contract(job: Job, prefs: Preferences) -> PrefCheck:
    if not prefs.contract_types:
        return PrefCheck(key="contract", status="n/a", detail="No contract preference set.")
    wanted: set[str] = set()
    for c in prefs.contract_types:
        wanted |= contract_kinds(c) or {fold(c)}
    offered = contract_kinds(job.employment_type)
    if not offered:
        return PrefCheck(
            key="contract",
            status="unknown",
            detail=f"Contract type not recognised ({job.employment_type or 'not stated'}).",
        )
    if offered & wanted:
        return PrefCheck(
            key="contract", status="ok", detail=f"{', '.join(sorted(offered))}.", basis="rule"
        )
    return _mismatch(
        job,
        "contract",
        f"Job is {', '.join(sorted(offered))}; you want {', '.join(prefs.contract_types)}.",
        PENALTY["contract"],
    )


def check_salary(job: Job, prefs: Preferences) -> PrefCheck:
    if prefs.min_salary is None:
        return PrefCheck(key="salary", status="n/a", detail="No minimum salary set.")
    top = job.salary_max or job.salary_min
    if not top:
        return PrefCheck(key="salary", status="unknown", detail="The job states no salary.")
    if job.salary_currency and _currency(job.salary_currency) != _currency(prefs.salary_currency):
        return PrefCheck(
            key="salary",
            status="unknown",
            detail=f"Salary is in {job.salary_currency}, your minimum in {prefs.salary_currency}.",
        )
    offered_top = yearly(top, job.salary_period)
    wanted = yearly(prefs.min_salary, prefs.salary_period)
    if offered_top is None or wanted is None:
        return PrefCheck(key="salary", status="unknown", detail="Salary period is unclear.")
    cur = prefs.salary_currency
    if offered_top >= wanted:
        low = job.salary_min and yearly(job.salary_min, job.salary_period)
        note = " (the bottom of the range is below it)" if low and low < wanted else ""
        return PrefCheck(
            key="salary",
            status="ok",
            detail=f"Up to {offered_top:,.0f} {cur}/year vs your {wanted:,.0f} minimum{note}.",
            basis="rule",
        )
    near = offered_top >= wanted * SALARY_NEAR_RATIO
    return _mismatch(
        job,
        "salary",
        f"Up to {offered_top:,.0f} {cur}/year, below your {wanted:,.0f} minimum.",
        SALARY_PENALTY_NEAR if near else SALARY_PENALTY_FAR,
    )


def check_preferences(job: Job, prefs: Preferences) -> list[PrefCheck]:
    """Everything decidable without the LLM. Deal-breakers are handled separately."""
    return [
        check_location(job, prefs),
        check_work_mode(job, prefs),
        check_contract(job, prefs),
        check_salary(job, prefs),
    ]


# -- deal-breakers --------------------------------------------------------------------------------
def rule_deal_breakers(job: Job, deal_breakers: list[str]) -> list[tuple[str, str]]:
    """Short deal-breakers (a word or two: "astreinte") found in the posting, not negated.

    Returns (deal-breaker, the sentence that contains it). "Pas d'astreinte" does not trigger
    "astreinte". Long, descriptive deal-breakers cannot be matched by words: the AI judges those,
    and must quote the posting to be believed (llm.py).
    """
    hits: list[tuple[str, str]] = []
    posting = f"{job.title}. {job.description_text}"
    for db in deal_breakers:
        folded_db = fold(db)
        if not folded_db or len(words(folded_db)) > KEYWORD_MAX_WORDS:
            continue
        pattern = term_pattern(folded_db)
        for sentence in sentences(posting):
            f = fold(sentence)
            if any(not is_negated(f, m.start()) for m in pattern.finditer(f)):
                hits.append((db, sentence[:240]))
                break
    return hits
