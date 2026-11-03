"""Profile -> the text that answers a classified question. Pure, no AI, nothing invented.

A rule returns None when the profile cannot answer; the caller then asks the user. Everything here
comes from `Profile` (the single source of truth) plus the job's company ("have you worked here?").
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

from app.apply.classify import fold
from app.apply.options import LANGUAGES, candidates, language_wordings, level_candidates
from app.apply.schemas import FormField
from app.matching.texts import experience_months
from app.profile_schema import Education, Experience, Profile


@dataclass
class Raw:
    """What a rule found, before it is fitted to the control."""

    text: str | None = None
    texts: list[str] | None = None  # several answers (checkbox groups)
    groups: list[list[str]] | None = None  # per answer in `texts`: the wordings to look for
    wordings: list[str] | None = None  # other ways to write it, for matching an option
    source: str = ""
    review: bool = False  # worth a look: shown but not pre-accepted
    note: str = ""


@dataclass
class Ctx:
    profile: Profile
    field: FormField
    company: str | None = None
    today: date = field(default_factory=date.today)

    @property
    def label(self) -> str:
        return fold(f"{self.field.label} {self.field.placeholder}")


# ---------------------------------------------------------------------------- names


def split_name(full: str) -> tuple[str, str, bool]:
    """(first, last, certain). "Ayman DOUKALI" and two-word names are certain, longer ones not."""
    tokens = full.split()
    if len(tokens) < 2:
        return full.strip(), "", False
    upper = [t for t in tokens if len(t) > 1 and t.isupper()]
    if upper and len(upper) < len(tokens):
        first = " ".join(t for t in tokens if t not in upper)
        return first, " ".join(upper), True
    if len(tokens) == 2:
        return tokens[0], tokens[1], True
    return tokens[0], " ".join(tokens[1:]), False


def _first(c: Ctx) -> Raw | None:
    full = c.profile.identity.full_name.strip()
    if not full:
        return None
    first, _, certain = split_name(full)
    return Raw(
        first,
        source="identity.full_name",
        review=not certain,
        note="" if certain else "name split guessed",
    )


def _last(c: Ctx) -> Raw | None:
    full = c.profile.identity.full_name.strip()
    _, last, certain = split_name(full)
    if not last:
        return None
    return Raw(
        last,
        source="identity.full_name",
        review=not certain,
        note="" if certain else "name split guessed",
    )


def _full(c: Ctx) -> Raw | None:
    full = c.profile.identity.full_name.strip()
    return Raw(full, source="identity.full_name") if full else None


def _preferred(c: Ctx) -> Raw | None:
    raw = _first(c)
    if raw:
        raw.review, raw.note = True, "your profile has no preferred name: first name used"
    return raw


def _simple(path: str, value_of: Callable[[Profile], str]) -> Callable[[Ctx], Raw | None]:
    def rule(c: Ctx) -> Raw | None:
        value = value_of(c.profile).strip()
        return Raw(value, source=path) if value else None

    return rule


# ---------------------------------------------------------------------------- location


_POSTAL = re.compile(r"\b\d{4,5}\b")


def _parts(location: str) -> tuple[str, str, str]:
    """(city, postal code, country) as far as the free-text location says."""
    found = _POSTAL.search(location)
    postal = found.group(0) if found else ""
    cleaned = _POSTAL.sub("", location).strip(" ,-")
    pieces = [p.strip() for p in re.split(r"[,/]", cleaned) if p.strip()]
    city = pieces[0] if pieces else ""
    country = pieces[-1] if len(pieces) > 1 else ""
    return city, postal, country


def _city(c: Ctx) -> Raw | None:
    city, _, _ = _parts(c.profile.identity.location)
    return (
        Raw(city, source="identity.location", review=True, note="taken from your location")
        if city
        else None
    )


def _postal(c: Ctx) -> Raw | None:
    _, postal, _ = _parts(c.profile.identity.location)
    return Raw(postal, source="identity.location") if postal else None


def _country(c: Ctx) -> Raw | None:
    _, _, country = _parts(c.profile.identity.location)
    if not country:
        return None
    return Raw(country, wordings=candidates(country), source="identity.location", review=True)


def _location(c: Ctx) -> Raw | None:
    loc = c.profile.identity.location.strip()
    return Raw(loc, source="identity.location") if loc else None


# ---------------------------------------------------------------------------- links


def _link(c: Ctx, wanted: str) -> Raw | None:
    links = c.profile.identity.links
    for i, link in enumerate(links):
        hay = f"{fold(link.label)} {link.url.lower()}"
        social = any(k in hay for k in ("linkedin", "github", "gitlab"))
        if wanted in {"linkedin", "github"}:
            if wanted in hay:
                return Raw(link.url, source=f"identity.links[{i}]")
        elif not social and (wanted == "any" or re.search(r"portfolio|site|web|perso", hay)):
            return Raw(link.url, source=f"identity.links[{i}]", review=wanted == "any")
    return None


# ---------------------------------------------------------------------------- work, education


def _current_experience(profile: Profile) -> tuple[Experience, bool] | None:
    """The current role if there is one, else the most recent (flagged for review)."""
    if not profile.experiences:
        return None
    current = [e for e in profile.experiences if e.end is None]
    if current:
        return max(current, key=lambda e: e.start or ""), True
    return max(profile.experiences, key=lambda e: (e.end or "", e.start or "")), False


def _company(c: Ctx) -> Raw | None:
    found = _current_experience(c.profile)
    if not found or not found[0].company:
        return None
    e, current = found
    return Raw(
        e.company,
        source=f"experiences[{e.id}].company",
        review=not current,
        note="" if current else "your most recent employer (no current job in your profile)",
    )


def _title(c: Ctx) -> Raw | None:
    found = _current_experience(c.profile)
    if not found or not found[0].title:
        return None
    e, current = found
    return Raw(
        e.title,
        source=f"experiences[{e.id}].title",
        review=not current,
        note="" if current else "your most recent title (no current job in your profile)",
    )


_GENERIC_EXPERIENCE = {
    "professional",
    "relevant",
    "work",
    "working",
    "total",
    "overall",
    "industry",
    "hands on",
    "",
}


def _years(c: Ctx) -> Raw | None:
    """Total years only when the question is about experience in general, never about one skill."""
    m = re.search(r"years? of (.+?) experience", c.label) or re.search(
        r"annees? d experience (?:en|dans|avec|de|comme) (.+)", c.label
    )
    if m and m.group(1).strip() not in _GENERIC_EXPERIENCE:
        return None
    months = experience_months(c.profile, c.today)
    if months <= 0:
        return None
    return Raw(
        str(round(months / 12)),
        source="experiences",
        review=True,
        note="total from your experience dates (internships and work-study included)",
    )


def _education(profile: Profile) -> Education | None:
    if not profile.education:
        return None
    return max(profile.education, key=lambda e: (e.end or "9999", e.start or ""))


def _edu(attr: str) -> Callable[[Ctx], Raw | None]:
    def rule(c: Ctx) -> Raw | None:
        e = _education(c.profile)
        value = getattr(e, attr, "") if e else ""
        if not value:
            return None
        wordings = candidates(value) if attr == "degree" else None
        return Raw(value, wordings=wordings, source=f"education[{e.id}].{attr}", review=True)

    return rule


# ---------------------------------------------------------------------------- availability, salary


def _notice(c: Ctx) -> Raw | None:
    text = c.profile.preferences.notice_period.strip()
    return Raw(text, source="preferences.notice_period", review=True) if text else None


_PER_MONTH = re.compile(r"\b(mois|month|monthly|mensuel\w*)\b")
_PER_DAY = re.compile(r"\b(jour|day|daily|tjm|journalier\w*)\b")


def _salary(c: Ctx) -> Raw | None:
    prefs = c.profile.preferences
    if not prefs.min_salary:
        return None
    wanted = (
        "month" if _PER_MONTH.search(c.label) else "day" if _PER_DAY.search(c.label) else "year"
    )
    amount = prefs.min_salary
    if prefs.salary_period != wanted:
        if (prefs.salary_period, wanted) == ("year", "month"):
            amount /= 12
        elif (prefs.salary_period, wanted) == ("month", "year"):
            amount *= 12
        else:
            return None  # day/hour rates are not converted: that needs a working-days assumption
    return Raw(
        str(round(amount)),
        source="preferences.min_salary",
        review=True,
        note=f"your minimum ({prefs.salary_currency}, per {wanted}); raise it if you want more",
    )


# ---------------------------------------------------------------------------- languages


def _language_level(c: Ctx) -> Raw | None:
    asked = next((names for names in LANGUAGES.values() if any(n in c.label for n in names)), None)
    if not asked:
        return None
    for lang in c.profile.languages:
        if set(language_wordings(lang.name)) & set(asked):
            if lang.level.strip():
                return Raw(
                    lang.level,
                    wordings=level_candidates(lang.level),
                    source=f"languages[{lang.name}]",
                    review=True,
                )
    return None


def _languages_spoken(c: Ctx) -> Raw | None:
    names = [lang.name for lang in c.profile.languages if lang.name.strip()]
    if not names:
        return None
    return Raw(
        texts=names, groups=[language_wordings(n) for n in names], source="languages", review=True
    )


# ---------------------------------------------------------------------------- facts


def _previous_employee(c: Ctx) -> Raw | None:
    """Yes/No from the profile only: has the user listed this company as an employer?"""
    if not c.company or len(fold(c.company)) < 3:
        return None
    target = fold(c.company)
    hit = next(
        (
            e
            for e in c.profile.experiences
            if e.company and (target in fold(e.company) or fold(e.company) in target)
        ),
        None,
    )
    if hit:
        return Raw(
            "Yes",
            wordings=candidates("Yes"),
            source=f"experiences[{hit.id}].company",
            review=True,
            note="this company is in your experience list",
        )
    return Raw(
        "No",
        wordings=candidates("No"),
        source="experiences",
        review=True,
        note="this company is not in your experience list",
    )


RULES: dict[str, Callable[[Ctx], Raw | None]] = {
    "identity.first_name": _first,
    "identity.last_name": _last,
    "identity.full_name": _full,
    "identity.preferred_name": _preferred,
    "identity.email": _simple("identity.email", lambda p: p.identity.email),
    "identity.phone": _simple("identity.phone", lambda p: p.identity.phone),
    "identity.location": _location,
    "identity.city": _city,
    "identity.postal_code": _postal,
    "identity.country": _country,
    "links.linkedin": lambda c: _link(c, "linkedin"),
    "links.github": lambda c: _link(c, "github"),
    "links.portfolio": lambda c: _link(c, "portfolio"),
    "links.website": lambda c: _link(c, "portfolio") or _link(c, "any"),
    "work.current_company": _company,
    "work.current_title": _title,
    "work.years_experience": _years,
    "availability.start": _notice,
    "salary.expectation": _salary,
    "education.degree": _edu("degree"),
    "education.school": _edu("school"),
    "education.field": _edu("field"),
    "language.level": _language_level,
    "language.spoken": _languages_spoken,
    "question.previous_employee": _previous_employee,
}


def resolve(
    key: str, field_: FormField, profile: Profile, company: str | None = None
) -> Raw | None:
    rule = RULES.get(key)
    return rule(Ctx(profile, field_, company)) if rule else None
