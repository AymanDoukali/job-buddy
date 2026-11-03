"""Turn a scanned form into proposals: classify each field, answer it from the profile, fit the
answer to the control. Pure and deterministic; nothing leaves the machine and no AI is involved."""

import re

from app.apply.classify import classify_form
from app.apply.options import choose
from app.apply.rules import Raw, resolve
from app.apply.schemas import FieldGuess, FormField, PlanOut, Proposal
from app.profile_schema import Profile

_CHOICE = {"select", "radio", "combobox"}
_TEXTLIKE = {"text", "email", "tel", "url", "number", "textarea"}
_MAX_ALTERNATIVES = 12

_ASK = {
    "text.": "An open question: AI drafts come in a later step. Write it yourself for now.",
    "documents.": "Attach the file yourself (uploading your CV comes in a later step).",
    "pref.": "No answer stored for this yet.",
    "source.": "No answer stored for this yet.",
}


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


def _needs_input(f: FormField, g: FieldGuess, note: str = "") -> Proposal:
    return _base(
        f,
        g,
        status="needs_input",
        note=note or _ask_note(g.key),
        alternatives=f.options[:_MAX_ALTERNATIVES],
    )


def _fit(f: FormField, g: FieldGuess, raw: Raw) -> Proposal:
    """Fit what the profile says to the control it goes into."""
    review = raw.review or g.confidence < 0.9 or f.has_value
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


def propose(f: FormField, g: FieldGuess, profile: Profile, company: str | None) -> Proposal:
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
    if g.sensitive:
        return _needs_input(f, g, "You decide this one: Job Buddy never guesses it.")
    if f.kind == "file":
        return _base(f, g, status="unsupported", note=_ask_note("documents."))
    raw = resolve(g.key, f, profile, company)
    if raw is None:
        return _needs_input(f, g)
    return _fit(f, g, raw)


def build_plan(
    fields: list[FormField], profile: Profile, company: str | None, version: int
) -> PlanOut:
    guesses = classify_form(fields)
    return PlanOut(
        proposals=[propose(f, g, profile, company) for f, g in zip(fields, guesses, strict=True)],
        profile_version=version,
    )
