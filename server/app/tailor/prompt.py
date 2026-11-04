"""Builds the two prompts. The wording lives in prompts/*.md so it can be read and edited as plain
text; this file only fills the blanks, keeps the selected level and lays out the user messages."""

import hashlib
import re
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

from app.config import Faithfulness, TailorConfig
from app.tailor.schemas import TailorClaim

PROMPTS = Path(__file__).parent / "prompts"
LANGUAGES = {"fr": "French", "en": "English"}


@cache
def _read(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def fill(template: str, **values: object) -> str:
    for key, value in values.items():
        template = template.replace("{{" + key + "}}", str(value))
    left = sorted(set(re.findall(r"\{\{(\w+)\}\}", template)))
    if left:
        raise ValueError(f"Unfilled placeholders in a prompt: {left}")
    return template


def level_text(level: Faithfulness, *, judge: bool) -> str:
    """levels.md reduced to the selected level. The writer does not get the judge's rules (§5)."""
    text = re.sub(r"(?m)^<text[^>]*>.*</text>\n?", "", _read("levels.md"))  # editor markup
    out = []
    for part in re.split(r"(?m)^(?=# \d+\. )", text):
        if part.startswith("# 2."):
            head, *levels = re.split(r"(?m)^(?=## )", part)
            chosen = next((x for x in levels if x.startswith(f"## {level.upper()}")), None)
            if chosen is None:
                raise ValueError(f"levels.md has no section for the level {level!r}")
            part = head + chosen
        elif part.startswith("# 5.") and not judge:
            continue
        out.append(part.rstrip() + "\n\n")
    return fill("".join(out).strip(), level=level)


def signature(tcfg: TailorConfig, level: str, language: str, max_projects: int) -> str:
    """Changes whenever a prompt, a model or a setting that shapes the result changes."""
    parts = [_read(n) for n in ("write.md", "levels.md", "audit.md")]
    parts += [
        level, language, str(max_projects), tcfg.model or "", tcfg.audit_model or "",
        str(tcfg.audit), str(tcfg.temperature),
    ]  # fmt: skip
    return hashlib.sha256("\x1f".join(parts).encode()).hexdigest()[:16]


# -- the writer -------------------------------------------------------------------------------
@dataclass
class WriteInput:
    language: str  # fr | en
    level: Faithfulness
    company: str
    posting: str
    facts: str
    education: str
    profile_skills: str
    master_profil: str
    master_skills: str
    n_columns: int
    max_projects: int
    profil_chars: int


def write_messages(w: WriteInput) -> list[dict[str, str]]:
    system = fill(
        _read("write.md"),
        language_name=LANGUAGES.get(w.language, "French"),
        level=w.level,
        n_columns=w.n_columns,
        max_projects=w.max_projects,
        profil_chars=w.profil_chars,
    )
    system += "\n\n" + level_text(w.level, judge=False)
    user = "\n".join(
        f"<{tag}>\n{body.strip()}\n</{tag}>"
        for tag, body in (
            ("company", w.company),
            ("posting", w.posting),
            ("facts", w.facts),
            ("education", w.education),
            ("profile_skills", w.profile_skills),
            ("master_profil", w.master_profil),
            ("master_skills", w.master_skills),
        )
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


# -- the auditor ------------------------------------------------------------------------------
@dataclass
class AuditItem:
    key: str
    kind: str  # bullet | profil | skill
    text: str
    cited: list[str]  # "E1.2: the fact"
    context: list[str] = field(default_factory=list)
    skills: list[str] = field(default_factory=list)  # the entry's own skills
    original: str | None = None  # the master's wording, when it has one
    claims: list[TailorClaim] = field(default_factory=list)  # the writer's own declaration


def _item_block(i: AuditItem) -> str:
    claims = "; ".join(f'{c.kind} "{c.span}"' for c in i.claims) or "none"
    lines = [f'<item key="{i.key}" item_type="{i.kind}">', f"text: {i.text}", "cited_facts:"]
    lines += [f"- {c}" for c in i.cited] or ["- (none)"]
    if i.context:
        lines += ["context_facts:", *[f"- {c}" for c in i.context]]
    if i.skills:
        lines.append("entry_skills: " + ", ".join(i.skills))
    if i.original:
        lines.append(f"original_text: {i.original}")
    lines += [f"writer_claims: {claims}", "</item>"]
    return "\n".join(lines)


def audit_messages(
    level: Faithfulness, items: list[AuditItem], profile_facts: str
) -> list[dict[str, str]]:
    system = _read("audit.md") + "\n\n" + level_text(level, judge=True)
    user = "<items>\n" + "\n".join(_item_block(i) for i in items) + "\n</items>"
    if any(i.kind != "bullet" for i in items):
        user += f"\n<profile_facts>\n{profile_facts.strip()}\n</profile_facts>"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
