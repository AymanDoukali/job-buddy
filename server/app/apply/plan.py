"""Turn a scanned form into proposals: classify each field, answer it from the profile, fit the
answer to the control. Pure and deterministic; nothing leaves the machine and no AI is involved."""

import re
from dataclasses import dataclass, field

from app.apply.classify import classify_form
from app.apply.options import candidates, choose
from app.apply.rules import Raw, resolve
from app.apply.schemas import FieldGuess, FormField, PlanOut, Proposal
from app.profile_schema import Profile

# Topics whose answer does not change with the wording of the question, so one saved answer serves
# every form. Everything else is remembered per exact question: "Are you authorized to work?" and
# "Do you need sponsorship?" have opposite answers for the same person.
STABLE_TOPICS = frozenset(
    {"sensitive.gender", "sensitive.birthdate", "sensitive.nationality", "identity.salutation"}
)

_CHOICE = {"select", "radio", "combobox"}
_TEXTLIKE = {"text", "email", "tel", "url", "number", "textarea"}
_MAX_ALTERNATIVES = 12

_ASK = {
    "text.": "An open question: Job Buddy can draft an answer from your profile.",
    "documents.": "Attach this file yourself.",
    "pref.": "No saved answer yet: give one and it can be remembered.",
    "source.": "No saved answer yet: give one and it can be remembered.",
}


@dataclass(frozen=True)
class Saved:
    """An answer the user gave before (see StandingAnswer)."""

    value: str | None = None
    values: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class CvAttachment:
    """The CV that can go into an upload field: the job's tailored CV, else the original one."""

    filename: str
    fresh: bool  # False: the profile, job or master changed since it was tailored
    draft_id: int | None = None  # None: the ORIGINAL (master) CV, no tailored one exists


def _ask_note(key: str) -> str:
    if key == "unknown":
        return "Job Buddy does not recognise this question."
    for prefix, note in _ASK.items():
        if key.startswith(prefix):
            return note
    return "Your profile has no answer for this."


def _base(f: FormField, g: FieldGuess, **kw) -> Proposal:
    return Proposal(
        id=f.id, key=g.key, confidence=g.confidence, sensitive=g.sensitive, consent=g.consent, **kw
    )


# Questions the AI may draft an answer to (free text), and the kinds of multiple-choice question it
# may answer when the facts of the profile say so. Everything sensitive, consent, files and fields
# the profile or the saved answers can answer is excluded. "text.additional" (a message to the
# recruiter, "anything else?") gets the button too; the panel never drafts it by itself.
OPEN_KEYS = frozenset(
    {"text.motivation", "text.about", "text.cover_letter", "text.open", "text.additional"}
)
_OPEN_KINDS = {"textarea", "text"}
_CHOOSE_KINDS = {"select", "radio", "combobox", "checkbox-group"}


def ai_mode(f: FormField, g: FieldGuess) -> str | None:
    """ "draft" (write an answer), "choose" (pick an option from the facts) or None."""
    if g.skip or g.consent or g.sensitive or f.kind == "file":
        return None
    if g.key in OPEN_KEYS and f.kind in _OPEN_KINDS:
        return "draft"
    if g.key == "unknown" and f.kind in _CHOOSE_KINDS and len(f.options) >= 2:
        return "choose"
    return None


def _needs_input(f: FormField, g: FieldGuess, note: str = "") -> Proposal:
    return _base(
        f,
        g,
        status="needs_input",
        note=note or _ask_note(g.key),
        alternatives=f.options[:_MAX_ALTERNATIVES],
        ai=ai_mode(f, g),
    )


def _fit(f: FormField, g: FieldGuess, raw: Raw, *, trusted: bool = False) -> Proposal:
    """Fit an answer (from the profile, or one the user saved) to the control it goes into.

    `trusted`: the user gave this answer for exactly this kind of question, so the classifier's
    confidence does not matter."""
    review = raw.review or (g.confidence < 0.9 and not trusted) or f.has_value
    status = "review" if review else "ready"
    note = raw.note
    if f.has_value:
        note = (note + "; " if note else "") + "already filled on the page"
    common = {"source": raw.source, "note": note, "status": status}

    if f.kind in _CHOICE and f.options:
        wanted = raw.wordings or ([raw.text] if raw.text else [])
        pick = choose(f.options, wanted)
        if pick is None:
            shown = raw.text or ""
            return _needs_input(f, g, f"None of the options matches “{shown}”: pick one.")
        return _base(f, g, value=pick, **common)
    if f.kind == "combobox":  # options are only known when the list is opened
        return _base(
            f,
            g,
            value=raw.text,
            **{**common, "status": "review", "note": note or "picked from the list when filled"},
        )
    if f.kind == "checkbox-group":
        if not raw.texts:
            return _needs_input(f, g)
        groups = raw.groups or [[t] for t in raw.texts]
        picks = [p for wordings in groups if (p := choose(f.options, wordings))]
        if not picks:
            return _needs_input(
                f, g, "None of the options matches your profile: tick them yourself."
            )
        partial = len(picks) < len(raw.texts)
        return _base(
            f, g, values=picks, **{**common, "status": "review" if partial or review else "ready"}
        )
    if f.kind in _TEXTLIKE and raw.text:
        if f.maxlength and len(raw.text) > f.maxlength:
            return _needs_input(
                f, g, f"The answer is longer than the field's {f.maxlength} characters."
            )
        if f.kind == "number" and not re.fullmatch(r"\d+(\.\d+)?", raw.text):
            return _needs_input(f, g, "This field wants a number.")
        return _base(f, g, value=raw.text, **common)
    return _needs_input(f, g)


def _saved_for(f: FormField, g: FieldGuess, saved: dict[str, Saved]) -> Saved | None:
    """This exact question first, then (stable topics only) the topic."""
    found = saved.get(f"q:{f.fingerprint}") if f.fingerprint else None
    if found is None and g.key in STABLE_TOPICS:
        found = saved.get(f"t:{g.key}")
    return found


def _from_saved(f: FormField, g: FieldGuess, answer: Saved) -> Proposal:
    if f.kind == "checkbox-group":
        raw = Raw(texts=answer.values, source="saved answer", note="your saved answer")
    else:
        text = answer.value or (answer.values[0] if answer.values else None)
        raw = Raw(
            text,
            wordings=candidates(text) if text else None,
            source="saved answer",
            note="your saved answer",
        )
    proposal = _fit(f, g, raw, trusted=True)
    if proposal.status == "needs_input" and (answer.value or answer.values):
        shown = answer.value or ", ".join(answer.values)
        proposal.note = f"Your saved answer “{shown}” does not fit this form: choose one."
    return proposal


def _file(f: FormField, g: FieldGuess, cv: CvAttachment | None) -> Proposal:
    """Only the user's own CV goes into an upload field, and only into one that asks for a CV."""
    if g.key != "documents.resume":
        return _base(f, g, status="unsupported", note=_ask_note("documents."))
    if cv is None:
        return _base(
            f,
            g,
            status="needs_input",
            note="No CV to attach: import your master CV (Edit profile & master CV) or tailor "
            "one in the CV tab, then scan again.",
        )
    attached = "; a file is already attached" if f.has_value else ""
    status = "ready" if cv.fresh and not f.has_value else "review"
    if cv.draft_id is None:
        return _base(
            f,
            g,
            status=status,
            value=cv.filename,
            cv_kind="master",
            source="master CV",
            note="No tailored CV for this job: your ORIGINAL CV will be attached. Make a tailored "
            "one in the CV tab and scan again for a version adapted to this job" + attached,
        )
    note = "your tailored CV" if cv.fresh else "this CV is out of date: tailor it again first"
    return _base(
        f,
        g,
        status=status,
        value=cv.filename,
        draft_id=cv.draft_id,
        cv_kind="tailored",
        source=f"CV draft {cv.draft_id}",
        note=note + attached,
    )


def propose(
    f: FormField,
    g: FieldGuess,
    profile: Profile,
    company: str | None,
    saved: dict[str, Saved] | None = None,
    cv: CvAttachment | None = None,
) -> Proposal:
    if g.skip:
        return _base(
            f, g, status="skipped", skip=g.skip, note="Never filled: " + g.skip.replace("-", " ")
        )
    if g.consent:
        return _base(
            f,
            g,
            status="user_only",
            note="Consent is yours to give: tick it yourself if you agree.",
        )
    if f.kind == "file":
        return _file(f, g, cv)
    answer = _saved_for(f, g, saved or {})
    if answer is not None:
        return _from_saved(f, g, answer)
    if g.sensitive:
        return _needs_input(f, g, "You decide this one: Job Buddy never guesses it.")
    raw = resolve(g.key, f, profile, company)
    if raw is None:
        return _needs_input(f, g)
    return _fit(f, g, raw)


def build_plan(
    fields: list[FormField],
    profile: Profile,
    company: str | None,
    version: int,
    saved: dict[str, Saved] | None = None,
    cv: CvAttachment | None = None,
) -> PlanOut:
    guesses = classify_form(fields)
    return PlanOut(
        proposals=[
            propose(f, g, profile, company, saved, cv) for f, g in zip(fields, guesses, strict=True)
        ],
        profile_version=version,
    )
