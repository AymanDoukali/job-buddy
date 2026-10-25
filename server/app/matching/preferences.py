"""Preference filters: the job against what the user said they want.

Only clear cases are decided here. A region like "Île-de-France" vs a city, or a free-text
deal-breaker, need judgement: those stay "unknown" until the LLM pass answers (see scoring.py).
"""

from app.matching.normalize import fold
from app.matching.schemas import PrefCheck
from app.models import Job
from app.profile_schema import Preferences

PENALTY = {"location": 15, "work_mode": 10, "contract": 15}
# A job paying a bit under your minimum is a smaller problem than one paying far under it.
SALARY_PENALTY_NEAR, SALARY_PENALTY_FAR = 15, 25
SALARY_NEAR_RATIO = 0.9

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


def check_location(job: Job, prefs: Preferences) -> PrefCheck:
    if not prefs.locations:
        return PrefCheck(key="location", status="n/a", detail="No preferred location set.")
    if job.remote_mode == "remote":
        return PrefCheck(
            key="location", status="ok", detail="Remote job: location does not matter."
        )
    if not job.location:
        return PrefCheck(key="location", status="unknown", detail="The job gives no location.")
    where = fold(job.location)
    for pref in prefs.locations:
        if fold(pref) and fold(pref) in where:
            return PrefCheck(key="location", status="ok", detail=f"{job.location} matches {pref}.")
    # Cities vs regions (Nanterre in Île-de-France) cannot be decided by text alone.
    return PrefCheck(
        key="location",
        status="unknown",
        detail=f"{job.location}: not obviously within {', '.join(prefs.locations)}.",
    )


def check_work_mode(job: Job, prefs: Preferences) -> PrefCheck:
    if not prefs.remote_modes:
        return PrefCheck(key="work_mode", status="n/a", detail="No work-mode preference set.")
    if not job.remote_mode:
        return PrefCheck(key="work_mode", status="unknown", detail="The job does not say.")
    if job.remote_mode in prefs.remote_modes:
        return PrefCheck(key="work_mode", status="ok", detail=f"{job.remote_mode} is acceptable.")
    return PrefCheck(
        key="work_mode",
        status="mismatch",
        detail=f"Job is {job.remote_mode}; you accept {', '.join(prefs.remote_modes)}.",
        penalty=PENALTY["work_mode"],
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
        return PrefCheck(key="contract", status="ok", detail=f"{', '.join(sorted(offered))}.")
    return PrefCheck(
        key="contract",
        status="mismatch",
        detail=f"Job is {', '.join(sorted(offered))}; you want {', '.join(prefs.contract_types)}.",
        penalty=PENALTY["contract"],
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
        )
    penalty = (
        SALARY_PENALTY_NEAR if offered_top >= wanted * SALARY_NEAR_RATIO else SALARY_PENALTY_FAR
    )
    return PrefCheck(
        key="salary",
        status="mismatch",
        detail=f"Up to {offered_top:,.0f} {cur}/year, below your {wanted:,.0f} minimum.",
        penalty=penalty,
    )


def check_preferences(job: Job, prefs: Preferences) -> list[PrefCheck]:
    """Everything decidable without the LLM. Deal-breakers come from the rubric pass."""
    return [
        check_location(job, prefs),
        check_work_mode(job, prefs),
        check_contract(job, prefs),
        check_salary(job, prefs),
    ]
