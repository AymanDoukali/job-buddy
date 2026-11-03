"""Shapes exchanged with the extension for application-form prefill.

The extension sends what it SCANNED on the page: labels, types and option texts, never the values
already typed in a field (only a `has_value` flag). Nothing here carries personal data.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

FieldKind = Literal[
    "text",
    "email",
    "tel",
    "url",
    "number",
    "date",
    "textarea",
    "select",
    "combobox",
    "radio",
    "checkbox",
    "checkbox-group",
    "file",
]

Source = Literal["autocomplete", "name", "label", "kind", "skip", "none"]


class FormField(BaseModel):
    """One question on the form (a radio or checkbox group is ONE field with several options)."""

    id: str = Field(min_length=1, max_length=40)
    kind: FieldKind
    label: str = Field(default="", max_length=600)
    hint: str = Field(default="", max_length=600)
    name: str = Field(default="", max_length=300)
    element_id: str = Field(default="", max_length=300)
    autocomplete: str = Field(default="", max_length=120)
    placeholder: str = Field(default="", max_length=300)
    section: str = Field(default="", max_length=200)
    input_type: str = Field(default="", max_length=40)
    required: bool = False
    has_value: bool = False
    maxlength: int | None = Field(default=None, ge=1, le=1_000_000)
    # Same question => same fingerprint on any page (label + type + options); keys saved answers.
    fingerprint: str = Field(default="", max_length=32)
    options: list[str] = Field(default_factory=list, max_length=400)
    skip: str | None = Field(default=None, max_length=40)


class ClassifyIn(BaseModel):
    fields: list[FormField] = Field(max_length=400)


class FieldGuess(BaseModel):
    """What the form is asking for, as a key from a closed vocabulary (see classify.py)."""

    id: str
    key: str
    confidence: float = Field(ge=0, le=1)
    source: Source
    # The user decides these: never inferred, never sent to an AI, never pre-accepted.
    sensitive: bool = False
    consent: bool = False
    # Never filled (password, payment, identity number, one-time code, captcha...).
    skip: str | None = None
    alternatives: list[str] = Field(default_factory=list)
    note: str = ""


class ClassifyOut(BaseModel):
    guesses: list[FieldGuess]


ProposalStatus = Literal[
    "ready",  # confident and from the profile: pre-accepted in the panel
    "review",  # a value, but worth a look: shown, not pre-accepted
    "needs_input",  # nothing safe to propose: the user types or picks
    "user_only",  # consent boxes: only the user ticks them
    "skipped",  # never filled
    "unsupported",  # the control cannot be driven yet (file upload, custom widgets)
]


class Proposal(BaseModel):
    """What to write in one field. For a select/radio/combobox `value` is the option's own text
    as shown on the page; for a checkbox group `values` are option texts; a lone checkbox uses
    `checked`."""

    id: str
    key: str
    status: ProposalStatus
    value: str | None = None
    values: list[str] = Field(default_factory=list)
    checked: bool | None = None
    confidence: float = Field(default=0, ge=0, le=1)
    # Where the value comes from: a profile path ("identity.email", "experiences[exp1].company").
    source: str = ""
    note: str = ""
    sensitive: bool = False
    consent: bool = False
    skip: str | None = None
    # Options worth offering when no single one fits.
    alternatives: list[str] = Field(default_factory=list)
    # A file field: the tailored CV draft to attach (fetched with GET /cv/{id}/pdf).
    draft_id: int | None = None
    # Which CV a file field gets: the job's tailored one, or the user's original (master) CV.
    cv_kind: Literal["tailored", "master"] | None = None
    # The AI can draft (open question) or choose (multiple choice, from the facts) an answer here.
    ai: Literal["draft", "choose"] | None = None
    # The profile items an AI answer is based on, by their readable names.
    evidence: list[str] = Field(default_factory=list)


class AnswerIn(BaseModel):
    """What the user answered, to remember for next time."""

    fingerprint: str = Field(min_length=1, max_length=32)
    topic: str = Field(default="unknown", max_length=80)
    label: str = Field(default="", max_length=600)
    value: str | None = Field(default=None, max_length=5000)
    values: list[str] = Field(default_factory=list, max_length=100)


class DraftIn(BaseModel):
    """One question to answer with the AI."""

    field: FormField
    regenerate: bool = False


class AnswersIn(BaseModel):
    answers: list[AnswerIn] = Field(max_length=200)


class AnswerOut(BaseModel):
    id: int
    scope: Literal["question", "topic"]
    label: str
    topic: str
    value: str | None
    values: list[str]
    updated_at: datetime


class PlanOut(BaseModel):
    proposals: list[Proposal]
    profile_version: int
