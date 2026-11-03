"""AI answers to application-form questions: eligibility, cache, and the shape the panel shows.

The checks and prompts are in `app/apply/llm.py`. This layer decides WHICH questions the AI may
touch (never sensitive ones, consent, files, anything a rule or a saved answer already answers),
remembers verified answers so a re-scan costs nothing, and builds the `Proposal`.
"""

import hashlib

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import EdenClient
from app.apply.classify import classify_field
from app.apply.llm import MIN_ANSWER_CHARS, choose_option, draft_answer
from app.apply.plan import ai_mode
from app.apply.schemas import FormField, Proposal
from app.config import ApplyConfig
from app.matching.texts import ProfileItem, profile_items
from app.models import AICache, Job
from app.profile_schema import Profile
from app.services.cv import detect_language

ANSWER_VERSION = 1  # bump when prompts or checks change: cached answers are then ignored

_GREETING = {"fr": "Madame, Monsieur,", "en": "Dear Hiring Team,"}
_CLOSING = {"fr": "Cordialement,", "en": "Kind regards,"}


def _cache_key(
    mode: str, model: str, job: Job, version: int, f: FormField, limit: int, language: str
) -> str:
    raw = "\0".join(
        ["apply-answer", str(ANSWER_VERSION), mode, model, job.content_hash, str(version)]
        + [f.fingerprint or f.label, str(limit), language, "|".join(f.options)]
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def frame_letter(body: str, language: str, full_name: str, limit: int) -> str:
    """Greeting and signature around a cover letter's body, added by code (the name never goes to
    the AI). Left off when they would not fit the field's limit."""
    framed = f"{_GREETING[language]}\n\n{body}\n\n{_CLOSING[language]}"
    if full_name.strip():
        framed += f"\n{full_name.strip()}"
    return framed if len(framed) <= limit else body


def _labels(items: list[ProfileItem], ids: list[str]) -> list[str]:
    names = {i.id: i.label for i in items}
    return [names[i] for i in ids if i in names]


def answer_with_ai(
    db: Session,
    client: EdenClient,
    cfg: ApplyConfig,
    job: Job,
    profile: Profile,
    profile_version: int,
    f: FormField,
    *,
    force: bool = False,
) -> Proposal:
    """A proposal written by the AI for one question, or a "needs your input" saying why not."""
    g = classify_field(f)
    mode = ai_mode(f, g)
    if mode is None:
        raise HTTPException(
            422,
            "This question is not one the AI may answer (sensitive, consent, a file, or already "
            "answered from your profile).",
        )
    language = detect_language(job)
    letter = g.key == "text.cover_letter"
    limit = f.maxlength or (cfg.max_letter_chars if letter else cfg.max_answer_chars)

    def ask(note: str, **kw) -> Proposal:
        return Proposal(
            id=f.id,
            key=g.key,
            status="needs_input",
            confidence=g.confidence,
            note=note,
            ai=mode,  # type: ignore[arg-type]
            alternatives=f.options[:12],
            **kw,
        )

    if mode == "draft" and limit < MIN_ANSWER_CHARS:
        return ask(f"The field only takes {limit} characters: too short for an AI draft.")

    key = _cache_key(mode, cfg.model_for("writer") or "", job, profile_version, f, limit, language)
    cached = None if force else db.scalar(select(AICache).where(AICache.key == key))
    if cached is not None:
        return Proposal.model_validate(cached.payload | {"id": f.id})

    items = profile_items(profile)
    if mode == "draft":
        label = f.label or f.placeholder or "Open question"
        draft = draft_answer(
            client,
            cfg,
            question=label,
            hint=f.hint,
            items=items,
            job=job,
            language=language,
            limit=limit,
            letter=letter,
        )
        if not draft.ok:
            return ask("No safe draft: " + " ".join(draft.problems[:2]))
        text = (
            frame_letter(draft.text, language, profile.identity.full_name, limit)
            if letter
            else draft.text
        )
        result = Proposal(
            id=f.id,
            key=g.key,
            status="review",
            value=text,
            confidence=g.confidence,
            source="AI draft from your profile",
            note="AI draft: read it and correct anything that is not exactly right.",
            ai="draft",
            evidence=_labels(items, draft.fact_ids),
        )
    else:
        choice = choose_option(
            client, cfg, question=f.label or f.placeholder, options=f.options, items=items
        )
        if not choice.ok:
            return ask("Your profile does not settle this one: " + " ".join(choice.problems[:1]))
        result = Proposal(
            id=f.id,
            key=g.key,
            status="review",
            value=choice.option,
            confidence=g.confidence,
            source="AI, from your profile",
            note=f"Based on your profile: “{choice.quote}”",
            ai="choose",
            evidence=_labels(items, [choice.fact_id]),
        )

    row = db.get(AICache, key)
    payload = result.model_dump(mode="json")
    if row is None:
        db.add(AICache(key=key, kind="apply-answer", payload=payload))
    else:
        row.payload = payload
    db.commit()
    return result
