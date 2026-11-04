"""The pool of facts a tailored CV may draw from.

Facts are the profile's bullets (plus a project's description, which carries qualifiers such as
"in progress" or "from backtests") and the master CV's own wording of them. Every bullet of a
tailored CV must cite the facts it comes from; checks.py verifies the bullet against them.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from app.cv.latex import Call, MasterCv, parse_dates, split_items, unescape
from app.matching.normalize import fold, words
from app.profile_schema import Profile

_SAME_MIN_WORDS = 5
_SAME_OVERLAP = 0.8


@dataclass
class Fact:
    id: str  # "E2.4", "P1.2", "P1.d"
    text: str  # plain text
    latex: str | None = None  # the master's own LaTeX if this fact is on the CV today
    kind: Literal["bullet", "context"] = "bullet"


@dataclass
class PoolEntry:
    ref: str  # "E1", "P3": what the AI sees
    id: str  # profile id
    kind: Literal["experience", "project"]
    title: str
    subtitle: str  # company; empty for projects
    dates: str
    skills: list[str]
    ongoing: bool
    call: Call | None  # the master's entry, if it has one
    master_index: int | None = None  # its position among the master's entries of this kind
    stack: list[str] = field(default_factory=list)  # a project's tokens as the master prints them
    facts: list[Fact] = field(default_factory=list)

    def fact(self, fact_id: str) -> Fact | None:
        return next((f for f in self.facts if f.id == fact_id), None)

    def known_terms(self) -> list[str]:
        """Names this entry may use freely: its skills, its stack and its own title (the CV prints
        the project's name, so "PII" in "Détection de PII" is not a name a rewrite invents)."""
        return [*self.skills, *self.stack, self.title, self.subtitle]

    @property
    def on_cv(self) -> bool:
        return self.call is not None


def _name_key(name: str) -> str:
    """A project's name by its words, so '--', an en dash and an em dash compare equal."""
    return " ".join(words(fold(name)))


def _same(a: str, b: str) -> bool:
    """Are two bullets one fact in two wordings (the master condenses the profile's)?"""
    wa, wb = set(words(fold(a))), set(words(fold(b)))
    small = min(len(wa), len(wb))
    return small >= _SAME_MIN_WORDS and len(wa & wb) / small >= _SAME_OVERLAP


def _ongoing(*texts: str) -> bool:
    joined = fold(" ".join(texts))
    return "en cours" in joined or "in progress" in joined or "ongoing" in joined


def _stack_tokens(raw: str) -> list[str]:
    parts = re.split(r"\\textperiodcentered\\?\s*", raw)
    return [unescape(p) for p in parts if p.strip()]


def same_period(master_dates: tuple[str, str | None] | None, start: str | None, end: str | None):
    """Is the master's period the profile's? The start must be the same; an end that is open on
    either side matches any end (a contract printed as 09/2026 -- 02/2027 is current in the
    profile until it is over)."""
    if master_dates is None or master_dates[0] != start:
        return False
    return master_dates[1] == end or master_dates[1] is None or end is None


def unmatched_master_experiences(profile: Profile, master: MasterCv) -> list[str]:
    """Dates of the master's experiences that no profile experience matches: they stay as they
    are in the master."""
    return [
        c.args[0].strip()
        for c in master.experiences
        if not any(same_period(parse_dates(c.args[0]), e.start, e.end) for e in profile.experiences)
    ]


def build_pool(profile: Profile, master: MasterCv) -> list[PoolEntry]:
    """Experiences (only those the master CV has, in its order) then every profile project."""
    pool: list[PoolEntry] = []

    for n, exp in enumerate(profile.experiences, start=1):
        found = next(
            (
                (i, c)
                for i, c in enumerate(master.experiences)
                if same_period(parse_dates(c.args[0]), exp.start, exp.end)
            ),
            None,
        )
        if found is None:
            continue
        master_index, call = found
        entry = PoolEntry(
            ref=f"E{n}",
            id=exp.id,
            kind="experience",
            title=exp.title,
            subtitle=exp.company,
            dates=f"{exp.start or '?'} → {exp.end or 'present'}",
            skills=list(exp.skills),
            ongoing=exp.end is None,
            call=call,
            master_index=master_index,
        )
        entry.facts = _facts(entry.ref, exp.bullets, split_items(call.args[4]))
        pool.append(entry)

    for n, proj in enumerate(profile.projects, start=1):
        found = next(
            (
                (i, c)
                for i, c in enumerate(master.projects)
                if _name_key(unescape(c.args[0])) == _name_key(proj.name)
            ),
            None,
        )
        master_index, call = found if found else (None, None)
        entry = PoolEntry(
            ref=f"P{n}",
            id=proj.id,
            kind="project",
            title=proj.name,
            subtitle="",
            dates=f"{proj.start or ''} → {proj.end or ''}".strip(" →"),
            skills=list(proj.skills),
            ongoing=_ongoing(proj.description, *proj.bullets),
            call=call,
            master_index=master_index,
            stack=_stack_tokens(call.args[1]) if call else [],
        )
        entry.facts = _facts(entry.ref, proj.bullets, split_items(call.args[2]) if call else [])
        if proj.description.strip():
            entry.facts.append(Fact(f"{entry.ref}.d", proj.description.strip(), None, "context"))
        pool.append(entry)
    return pool


def _facts(ref: str, profile_bullets: list[str], master_items: list[str]) -> list[Fact]:
    """Profile bullets as facts; those the master says in its own words carry its LaTeX. Master
    bullets with no profile twin (the user wrote them only on the CV) become facts too."""
    facts = [Fact(f"{ref}.{k}", text) for k, text in enumerate(profile_bullets, start=1)]
    for k, raw in enumerate(master_items, start=1):
        plain = unescape(raw)
        twin = next((f for f in facts if f.latex is None and _same(f.text, plain)), None)
        if twin is not None:
            twin.latex = raw
        else:
            facts.append(Fact(f"{ref}.m{k}", plain, raw))
    return facts


STUB_CHARS = 70


def describe_pool(
    pool: list[PoolEntry], ranks: dict[str, int] | None = None, full_per_entry: int = 8
) -> str:
    """The pool as the AI reads it. With `ranks` (fact id -> 1 = most relevant to the posting)
    each fact is tagged with its rank, and the facts beyond the `full_per_entry` most relevant
    of an entry (and not on the CV today) shrink to a one-line stub: the model still sees
    that they exist, at a fraction of the tokens."""
    blocks = []
    for e in pool:
        head = f"## {e.ref} [{e.kind}] {e.title}"
        if e.subtitle:
            head += f" — {e.subtitle}"
        if e.dates:
            head += f" ({e.dates})"
        head += "  [on the CV today]" if e.on_cv else "  [not on the CV today]"
        if e.ongoing:
            head += "  [ONGOING: never describe it as finished]"
        lines = [head]
        if e.skills:
            lines.append("Skills: " + ", ".join(e.skills))
        for f in e.facts:
            tag = {"bullet": "", "context": " (context, not a bullet)"}[f.kind]
            cv = "  [current CV wording]" if f.latex is not None else ""
            if ranks is None or f.kind != "bullet":
                lines.append(f"{f.id}{tag}{cv}: {f.text}")
                continue
            rank = ranks.get(f.id)
            top = sorted(ranks.get(x.id, 10**6) for x in e.facts if x.kind == "bullet")
            keep = f.latex is not None or rank is None or rank <= top[:full_per_entry][-1]
            mark = f" [relevance #{rank}]" if rank is not None else ""
            if keep:
                lines.append(f"{f.id}{mark}{cv}: {f.text}")
            else:
                lines.append(f"{f.id}{mark} (stub): {f.text[:STUB_CHARS].rstrip()}...")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)
