"""Step 2 of tailoring: what the profile can prove of each ask of the posting. Pure code, no AI.

For every keyword-like ask (skill, domain) it finds the facts that show it, with the same alias,
whole-token and negation rules as the matching score (`matching/skills.py`). The strategist is
shown this table instead of being trusted to say what the profile contains, and every keyword that
reaches a bullet is checked against it again.
"""

from dataclasses import dataclass, field
from typing import Literal

from app.cv.brief import BriefRequirement, JobBrief
from app.cv.facts import PoolEntry
from app.matching.normalize import fold
from app.matching.skills import listed_in, mentions
from app.profile_schema import Profile

# The skills group the panel's "+" button fills: skills the user declares, backed by no experience.
DECLARED_GROUP = "added from job matches"

Level = Literal["demonstrated", "listed", "declared", "none", "unmapped"]
_RANK = {"demonstrated": 3, "listed": 2, "declared": 1, "none": 0, "unmapped": 0}


@dataclass
class Evidence:
    level: Level
    fact_ids: list[str] = field(default_factory=list)  # facts of the pool that show it
    entry_refs: list[str] = field(default_factory=list)  # entries whose own skills list it
    groups: list[str] = field(default_factory=list)  # profile skill groups that list it

    @property
    def usable(self) -> bool:
        """Can a CV honestly say it? (declared skills count: the user chose that policy)."""
        return _RANK[self.level] > 0


def evidence_for_term(terms: list[str], pool: list[PoolEntry], profile: Profile) -> Evidence:
    fact_ids = [f.id for e in pool for f in e.facts if any(mentions(t, f.text) for t in terms)]
    entry_refs = [e.ref for e in pool if any(listed_in(t, [*e.skills, *e.stack]) for t in terms)]
    if fact_ids or entry_refs:
        return Evidence("demonstrated", fact_ids, entry_refs)
    groups = [g for g in profile.skills if any(listed_in(t, g.items) for t in terms)]
    real = [g.name for g in groups if fold(g.name) != DECLARED_GROUP]
    if real:
        return Evidence("listed", groups=real)
    if groups:
        return Evidence("declared", groups=[g.name for g in groups])
    return Evidence("none")


def map_evidence(brief: JobBrief, pool: list[PoolEntry], profile: Profile) -> dict[str, Evidence]:
    """Requirement id -> what the profile proves of it. Proof and soft asks are not keywords: they
    are `unmapped` here and the strategist maps them (its answer is checked against the pool)."""
    out: dict[str, Evidence] = {}
    for req in brief.requirements:
        if req.kind in ("proof", "soft"):
            out[req.id] = Evidence("unmapped")
        else:
            out[req.id] = evidence_for_term(brief.terms_of(req), pool, profile)
    return out


def evidence_table(brief: JobBrief, evidence: dict[str, Evidence]) -> str:
    """The table the strategist reads."""
    lines = []
    for req in brief.requirements:
        ev = evidence[req.id]
        where = ", ".join(ev.fact_ids[:8] + [f"{r} (skills line)" for r in ev.entry_refs[:4]])
        if ev.level in ("listed", "declared"):
            where = "skills group: " + ", ".join(ev.groups)
        lines.append(
            f"{req.id} [{req.importance}/{req.kind}] {req.term} -> {ev.level}"
            + (f": {where}" if where else "")
        )
    return "\n".join(lines)


def requirement_of(brief: JobBrief, req_id: str) -> BriefRequirement | None:
    return brief.by_id().get(req_id)
