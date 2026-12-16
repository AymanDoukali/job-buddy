"""Cover letter: one AI call writes it from the posting and the profile's facts, code checks it.

What the model sees: the posting and the profile facts (`matching.texts.profile_items`). Never the
identity block (name, contact details, links) nor the preferences: the greeting, signature, header
and date are put on by code (`services/letter.py`, `docx.py`).

A letter is not a CV bullet, so a failed check does not throw it away: one repair round feeds the
problems back, and what still fails (figures or names the cited facts lack, an AI reviewer's
objection) is listed under "points to check" for the user, who edits the text anyway. Only a model
that says it cannot write an honest letter produces no letter.
"""

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.ai import EdenClient
from app.apply.llm import facts_block
from app.config import TailorConfig
from app.cv.checks import check_bullet, numbers
from app.matching.normalize import fold
from app.matching.texts import ProfileItem, job_text

PROMPT = Path(__file__).parent / "prompts" / "letter.md"
LANGUAGES = {"fr": "French", "en": "English"}
MIN_CHARS, MAX_CHARS = 1800, 3200  # the model letter has 3150: one page at 10 pt with these margins
MAX_PARAGRAPH = 900
POSTING_CHARS = 6_000


class _Para(BaseModel):
    text: str
    fact_ids: list[str] = Field(default_factory=list)


class _Raw(BaseModel):
    can_write: bool
    reason: str = ""
    subject: str = ""
    unit: str = ""
    paragraphs: list[_Para] = Field(default_factory=list)
    to_check: list[str] = Field(default_factory=list)


class _Verdict(BaseModel):
    verdict: Literal["faithful", "adds_claim", "stronger", "scope_changed", "company_claim"]
    paragraph: int | None = Field(default=None, description="1-based number of the worst paragraph")
    reason: str = ""


_JUDGE = """You check a cover letter against the candidate's FACTS and the job POSTING. Verdict:
- faithful: every statement about the candidate is supported by the FACTS (leaving details out,
  rephrasing and translating are fine) and every statement about the company or role is something
  the POSTING says;
- adds_claim: adds a tool, figure, employer, scope, achievement or experience the FACTS lack;
- stronger: claims more than the facts (a design or test becomes a result, "took part" becomes
  "led", work in progress becomes finished, a student becomes an engineer);
- scope_changed: changes who, what, where or when;
- company_claim: says something about the company that the POSTING does not say.
For anything not faithful give the number of the paragraph and a short reason."""


@dataclass
class Written:
    ok: bool
    reason: str = ""
    subject: str = ""
    unit: str = ""
    paragraphs: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)  # labels of the profile items used
    to_check: list[str] = field(default_factory=list)


def _system(language: str, company: str) -> str:
    text = PROMPT.read_text(encoding="utf-8")
    values = {
        "language": LANGUAGES.get(language, "French"),
        "company": company or "the company",
        "min_chars": MIN_CHARS,
        "max_chars": MAX_CHARS,
    }
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", str(value))
    left = sorted(set(re.findall(r"\{\{(\w+)\}\}", text)))
    if left:
        raise ValueError(f"Unfilled placeholders in the letter prompt: {left}")
    return text


def signature(tcfg: TailorConfig, language: str) -> str:
    """Changes whenever the prompt, the model or a setting that shapes the letter changes."""
    parts = [PROMPT.read_text(encoding="utf-8"), _JUDGE, language, tcfg.model or ""]
    parts += [str(tcfg.temperature), str(MIN_CHARS), str(MAX_CHARS)]
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


def problems_of(raw: _Raw, items: list[ProfileItem], job, posting: str) -> list[str]:
    """Everything that can be checked without a model, one line per problem."""
    by_id = {i.id: i for i in items}
    extras = [t for t in (job.company, job.title, raw.unit) if t]
    out: list[str] = []
    if not raw.paragraphs:
        return ["The letter has no paragraph."]
    for n, p in enumerate(raw.paragraphs, 1):
        cited = [i for i in dict.fromkeys(p.fact_ids) if i in by_id]
        unknown = [i for i in p.fact_ids if i not in by_id]
        found = []
        if unknown:
            found.append("cites facts that do not exist: " + ", ".join(unknown[:3]))
        facts = [by_id[i].text for i in cited]
        # The posting may back what is said about the company and the role, so its names and words
        # are allowed here; figures about the candidate still have to come from a cited fact.
        found += check_bullet(p.text, [*facts, posting], extras, max_chars=MAX_PARAGRAPH)
        if cited:
            new = numbers(p.text) - numbers(" ".join([*facts, *extras]))
            if new:
                found.append("Figure(s) not in the cited facts: " + ", ".join(sorted(new)))
        out += [f"Paragraph {n}: {f}" for f in found]
    total = sum(len(p.text) for p in raw.paragraphs)
    if total > MAX_CHARS:
        out.append(f"The letter is too long ({total} characters, at most {MAX_CHARS}): shorten it.")
    return out


def _unit(unit: str, posting: str) -> str:
    """A department or team only when the posting names it (every word of it is in the posting)."""
    words = re.findall(r"[a-z0-9]+", fold(unit))
    haystack = set(re.findall(r"[a-z0-9]+", fold(posting)))
    return unit.strip() if words and all(w in haystack for w in words) else ""


def _subject(raw: str, job) -> str:
    text = re.sub(r"^\s*(objet|subject)\s*:\s*", "", raw.strip(), flags=re.I)
    return text or job.title


def write_letter(
    client: EdenClient,
    tcfg: TailorConfig,
    job,
    items: list[ProfileItem],
    language: str,
) -> Written:
    posting = job_text(job, POSTING_CHARS)
    messages = [
        {"role": "system", "content": _system(language, job.company or "")},
        {"role": "user", "content": f"POSTING:\n{posting}\n\nFACTS:\n{facts_block(items)}"},
    ]

    def ask(msgs) -> _Raw:
        raw, _ = client.chat_json(
            msgs,
            _Raw,
            model=tcfg.model,
            temperature=tcfg.temperature,
            timeout=tcfg.timeout_seconds,
            max_tokens=tcfg.max_output_tokens,
        )
        return raw

    raw = ask(messages)
    problems = problems_of(raw, items, job, posting) if raw.can_write else []
    if raw.can_write and problems:
        feedback = "That letter failed these checks:\n- " + "\n- ".join(problems[:8])
        feedback += "\nRewrite the whole letter fixing them, using only the facts and the posting."
        messages += [
            {"role": "assistant", "content": raw.model_dump_json()},
            {"role": "user", "content": feedback},
        ]
        raw = ask(messages)
        problems = problems_of(raw, items, job, posting) if raw.can_write else []
    if not raw.can_write or not raw.paragraphs:
        why = raw.reason.strip() or "Your profile does not give the facts for an honest letter."
        return Written(False, reason=why)

    by_id = {i.id: i for i in items}
    cited = list(dict.fromkeys(i for p in raw.paragraphs for i in p.fact_ids if i in by_id))
    numbered = "\n\n".join(f"[{n}] {p.text}" for n, p in enumerate(raw.paragraphs, 1))
    verdict, _ = client.chat_json(
        [
            {"role": "system", "content": _JUDGE},
            {
                "role": "user",
                "content": f"FACTS:\n{facts_block([by_id[i] for i in cited])}\n\n"
                f"POSTING:\n{posting}\n\nLETTER:\n{numbered}",
            },
        ],
        _Verdict,
        model=tcfg.model,
        temperature=tcfg.temperature,
        timeout=tcfg.timeout_seconds,
    )
    notes = [*problems]
    if verdict.verdict != "faithful":
        where = f"Paragraph {verdict.paragraph}: " if verdict.paragraph else ""
        why = verdict.reason.strip() or verdict.verdict.replace("_", " ")
        notes.append(f"{where}the AI reviewer says: {why}")
    notes += [t.strip() for t in raw.to_check if t.strip()]
    return Written(
        True,
        subject=_subject(raw.subject, job),
        unit=_unit(raw.unit, posting),
        paragraphs=[re.sub(r"\s+", " ", p.text).strip() for p in raw.paragraphs if p.text.strip()],
        sources=[by_id[i].label for i in cited],
        to_check=notes,
    )
