"""Turning written bullets into checked ones, refusing every claim that is not backed.

The writers (write.py) return the wordings; here each wording goes through:
  1. the deterministic checks (checks.py): figures, names, outcome verbs, posting keywords, and the
     style rule for one-line versions;
  2. `judge`, an AI call that reads each rewrite next to its sources and says if it is faithful.
A bullet that fails either is replaced by its original wording; the refused rewrite is kept only so
the user can see why.
"""

import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from app.ai import EdenClient
from app.cv.checks import (
    check_bullet,
    compact_problems,
    dropped_keyword_problems,
    filler_problems,
    keyword_problems,
    lost_figure_problems,
    lost_names_problems,
    qualifier_problems,
    scope_problems,
    unbacked_problems,
)
from app.cv.facts import PoolEntry
from app.cv.latex import normalize_text, unescape
from app.cv.schemas import CvBullet, CvEntry
from app.matching.normalize import fold
from app.matching.skills import mentions

LANGUAGES = {"fr": "French", "en": "English"}
MAX_STACK = 7
SHORT_CHARS = 105  # about one line of the master's layout
FULL_CHARS = 210  # about two lines


class _PlanBullet(BaseModel):
    text: str = Field(max_length=500)
    short: str = Field(default="", max_length=300)  # one-line version; "" = none
    sources: list[str] = Field(min_length=1, max_length=4)
    priority: int = Field(ge=1, le=5)
    keywords_used: list[str] = Field(default_factory=list, max_length=8)
    # Pipeline v2: posting keywords the plan said the main fact carries; the text must keep them.
    keep: list[str] = Field(default_factory=list, max_length=6)


class _PlanEntry(BaseModel):
    ref: str
    bullets: list[_PlanBullet] = Field(default_factory=list, max_length=8)
    stack: list[str] = Field(default_factory=list, max_length=12)  # projects only


class _RawPlan(BaseModel):
    experiences: list[_PlanEntry] = Field(default_factory=list, max_length=10)
    projects: list[_PlanEntry] = Field(default_factory=list, max_length=10)  # most relevant first


class _Verdict(BaseModel):
    id: str
    verdict: Literal[
        "faithful",
        "adds_claim",
        "stronger",
        "scope_changed",
        "drops_qualifier",
        "merges_ideas",
        "changes_meaning",
    ]
    reason: str = Field(default="", max_length=300)


class _RawJudgement(BaseModel):
    verdicts: list[_Verdict] = Field(default_factory=list, max_length=200)


_JUDGE_SYSTEM = """You verify CV bullets for faithfulness to their source facts. A bullet may be
shorter, reordered, translated, merged or reworded with the posting's vocabulary: all fine. For each
bullet give a verdict:
- faithful: everything the bullet claims is supported by the sources. Leaving details out (a tool
  list cut short, a figure or a context clause dropped) is FAITHFUL: omission is not a claim;
- adds_claim: adds a detail, tool, figure, scope or achievement the sources lack;
- stronger: claims more than the sources (a design/test/benchmark becomes a result, "contributed"
  becomes "led", work in progress becomes finished);
- scope_changed: changes who, what, where or when;
- drops_qualifier: removes a qualifier that limits a claim, so the claim now reads as broader
  (backtest, en cours, prototype, not deployed, used but not deployed...). Only when the sources
  or the context carry that qualifier and the bullet still states the claim without it;
- merges_ideas: fuses two separate things of the sources into one (two systems become one, a
  property of A is attached to B);
- changes_meaning: a word that names something different from the source's ("tool calling" is
  not "integration", "evaluated" is not "optimised", "used" is not "built").
Some bullets list "Must NOT be claimed": things the candidate's profile cannot back. A bullet
that claims one, even in other words, is adds_claim.
Examples. Sources: "Fiabilisation : sorties structurées (Instructor), retries (Tenacity), logs
JSONL". Bullet: "Fiabilisation : sorties structurées, retries et logs" -> faithful (details
omitted). Sources: "18,5 % de rendement annualisé (backtest)". Bullet: "18,5 % de rendement
annualisé" -> drops_qualifier.
Never refuse a bullet for what it leaves out, unless that is a qualifier. If the bullet makes a
claim the sources do not support, refuse it. Give a short reason for any verdict that is not
faithful. Return one verdict per bullet id."""


def _same_text(a: str, b: str) -> bool:
    return fold(re.sub(r"[^\w%]+", " ", a)) == fold(re.sub(r"[^\w%]+", " ", b))


def _stack(entry: PoolEntry, raw: list[str], notes: list[str]) -> list[str]:
    """Technologies chosen by the AI, kept only if the project's own skills or stack have them."""
    allowed = {fold(t): t for t in [*entry.stack, *entry.skills]}
    chosen: list[str] = []
    for token in raw:
        known = allowed.get(fold(token))
        if known and known not in chosen:
            chosen.append(known)
        elif not known:
            notes.append(f"{entry.title}: '{token}' is not one of its technologies, left out.")
    return chosen[:MAX_STACK] or (entry.stack or entry.skills[:6])


def alias_groups(brief) -> list[list[str]]:
    """The spellings of each keyword ask of the posting ("IA générative" / "Generative AI"). When
    a cited fact shows ONE spelling, the others are not new names: the posting says they match."""
    return [
        brief.terms_of(r)
        for r in brief.requirements
        if r.kind in ("skill", "domain") and r.variants
    ]


def alias_extras(aliases: list[list[str]] | None, texts: list[str]) -> list[str]:
    """Every spelling of each keyword ask that `texts` show in at least one of its spellings."""
    joined = " ".join(texts)
    return [v for g in (aliases or []) if any(mentions(t, joined) for t in g) for v in g]


def check_text(
    text: str,
    facts,
    context: list[str],
    terms: list[str],
    keywords: list[str],
    *,
    strict: bool = False,
    aliases: list[list[str]] | None = None,
    max_chars: int | None = None,
    keep: list[str] | None = None,
    unbacked: list[list[str]] | None = None,
) -> list[str]:
    """Every deterministic check of one wording against the facts it cites. `strict` (pipeline v2)
    adds the qualifier and scope checks, and refuses a rewrite that is WORSE than its fact: it
    loses a figure, drops a planned keyword or pads with filler."""
    evidence = [f.text for f in facts] + context + [f.text for f in facts if f.latex is not None]
    known = [*terms, *alias_extras(aliases, evidence)]
    kwargs = {} if max_chars is None else {"max_chars": max_chars}
    problems = [
        *check_bullet(text, evidence, known, **kwargs),
        *keyword_problems(text, keywords, evidence, known),
    ]
    if strict:
        problems += qualifier_problems(text, [f.text for f in facts])
        problems += scope_problems(text, [*evidence, *known])
        problems += filler_problems(text, [*evidence, *known])
        if facts:
            problems += lost_figure_problems(text, facts[0].text)
            problems += lost_names_problems(text, facts[0].text)
        problems += dropped_keyword_problems(text, keep or [])
        problems += unbacked_problems(text, unbacked or [])
    return problems


def _bullets(
    entry: PoolEntry,
    planned: list[_PlanBullet],
    notes: list[str],
    *,
    strict: bool = False,
    aliases: list[list[str]] | None = None,
    unbacked: list[list[str]] | None = None,
) -> list[CvBullet]:
    context = [f.text for f in entry.facts if f.kind == "context"]
    out: list[CvBullet] = []
    cited: set[str] = set()
    for n, pb in enumerate(planned, start=1):
        facts = [f for fid in dict.fromkeys(pb.sources) if (f := entry.fact(fid)) is not None]
        if not facts:
            notes.append(f"{entry.ref}: a bullet cited no known fact and was dropped.")
            continue
        if all(f.id in cited for f in facts):
            continue  # the same facts are already on the CV in another bullet
        cited |= {f.id for f in facts}
        primary = facts[0]
        original = normalize_text(primary.text)
        tailored = normalize_text(pb.text)
        # When a master wording exists for the primary fact, THAT is the original.
        if primary.latex is not None:
            original = normalize_text(unescape(primary.latex))
        unchanged = _same_text(tailored, original) and len(facts) == 1
        terms = entry.known_terms()
        problems = (
            []
            if unchanged
            else check_text(
                tailored,
                facts,
                context,
                terms,
                pb.keywords_used,
                strict=strict,
                aliases=aliases,
                keep=pb.keep,
                unbacked=unbacked,
            )
        )
        short = normalize_text(pb.short)
        # A "short" version is only worth offering when it really is shorter than both wordings.
        if not short or len(short) >= max(len(tailored), len(original)):
            short = ""
        elif _same_text(short, tailored) or _same_text(short, original):
            short = ""
        short_problems = (
            [
                *check_text(
                    short,
                    facts,
                    context,
                    terms,
                    pb.keywords_used,
                    strict=strict,
                    aliases=aliases,
                    unbacked=unbacked,
                ),
                *compact_problems(short, tailored, original),
            ]
            if short
            else []
        )
        out.append(
            CvBullet(
                id=f"{entry.ref}.b{n}",
                sources=[f.id for f in facts],
                source_texts=[f.text for f in facts],
                original=original,
                original_latex=primary.latex,
                tailored=tailored,
                use="original" if (unchanged or problems) else "tailored",
                included=True,
                priority=pb.priority,
                verification="unchanged" if unchanged else ("rejected" if problems else "verified"),
                problems=problems,
                judge=None,
                short=short or None,
                short_verification=(
                    None if not short else ("rejected" if short_problems else "verified")
                ),
                short_problems=short_problems,
            )
        )
    return out


def build_entries(
    pool: list[PoolEntry],
    plan: _RawPlan,
    max_projects: int,
    *,
    strict: bool = False,
    aliases: list[list[str]] | None = None,
    unbacked: list[list[str]] | None = None,
) -> tuple[list[CvEntry], list[str]]:
    """The plan as entries: all master experiences in the master's order, projects in the AI's."""
    notes: list[str] = []
    by_ref = {e.ref: e for e in pool}
    exp_plans = {p.ref: p for p in plan.experiences}
    entries: list[CvEntry] = []

    for e in (x for x in pool if x.kind == "experience"):
        planned = exp_plans.get(e.ref)
        bullets = (
            _bullets(e, planned.bullets, notes, strict=strict, aliases=aliases, unbacked=unbacked)
            if planned
            else []
        )
        if not bullets:  # the AI skipped it: keep what the CV says today
            notes.append(
                f"{e.title}: no usable bullets from the AI, the current CV wording is kept."
            )
            bullets = _current_cv_bullets(e)
        entries.append(_entry(e, e.master_index, bullets, [], []))

    seen: set[str] = set()
    for p in plan.projects:
        e = by_ref.get(p.ref)
        if e is None or e.kind != "project" or e.ref in seen or len(seen) >= max_projects:
            continue
        bullets = _bullets(e, p.bullets, notes, strict=strict, aliases=aliases, unbacked=unbacked)
        if not bullets:
            continue
        seen.add(e.ref)
        entries.append(_entry(e, e.master_index, bullets, _stack(e, p.stack, notes), e.stack))
    return entries, notes


SPARES_PER_ENTRY = 8  # bullets an entry may offer the layout, planned ones included


def _spare_priority(fact, relevance) -> int:
    base = 2 if fact.latex is not None else 1
    if relevance is None:
        return base
    return {2: 4, 1: 3}.get(relevance.tier(fact.id), base)


def add_spares(
    entries: list[CvEntry], pool: list[PoolEntry], limit: int = SPARES_PER_ENTRY, relevance=None
) -> int:
    """Offer the facts the plan did not write as extra candidates, in their current wording.

    A plan names a few facts per entry; if the page is wider than that, the layout would have
    nothing to fill it with and the CV would end with blank space. Spares carry the lowest
    priorities (the master's own bullets before the profile's other facts), so the layout drops
    them first when space is short. They are the original wording: nothing to check or judge.
    With a `relevance` ranking (cv/relevance.py) the most relevant facts of the profile rank
    higher (top third 4, middle third 3, the rest 1-2), so the facts that answer the posting
    are the first the layout reaches for. Returns how many were added."""
    by_id = {e.id: e for e in pool}
    added = 0
    for entry in entries:
        src = by_id[entry.id]
        cited = {fid for b in entry.bullets for fid in b.sources}
        spares = [f for f in src.facts if f.kind == "bullet" and f.id not in cited]
        if relevance is not None:
            spares.sort(key=lambda f: relevance.rank.get(f.id, 10**6))
        else:
            spares.sort(key=lambda f: f.latex is None)  # on the master today first
        taken = [int(b.id.rsplit(".b", 1)[1]) for b in entry.bullets if ".b" in b.id]
        n = max(taken, default=0)
        for f in spares:
            if len(entry.bullets) >= limit:
                break
            n += 1
            original = normalize_text(unescape(f.latex) if f.latex is not None else f.text)
            entry.bullets.append(
                CvBullet(
                    id=f"{entry.ref}.b{n}",
                    sources=[f.id],
                    source_texts=[f.text],
                    original=original,
                    original_latex=f.latex,
                    tailored=original,
                    use="original",
                    included=True,
                    priority=_spare_priority(f, relevance),
                    verification="unchanged",
                    problems=[],
                    judge=None,
                )
            )
            added += 1
    return added


def _current_cv_bullets(e: PoolEntry) -> list[CvBullet]:
    out = []
    for n, f in enumerate((f for f in e.facts if f.latex is not None), start=1):
        out.append(
            CvBullet(
                id=f"{e.ref}.b{n}",
                sources=[f.id],
                source_texts=[f.text],
                original=normalize_text(f.text),
                original_latex=f.latex,
                tailored=normalize_text(f.text),
                use="original",
                included=True,
                priority=3,
                verification="unchanged",
                problems=[],
                judge=None,
            )
        )
    return out


def _entry(
    e: PoolEntry,
    master_index: int | None,
    bullets: list[CvBullet],
    stack: list[str],
    original: list[str],
) -> CvEntry:
    return CvEntry(
        id=e.id,
        ref=e.ref,
        kind=e.kind,
        title=e.title,
        subtitle=e.subtitle,
        master_index=master_index,
        included=True,
        stack=stack,
        stack_original=original,
        bullets=bullets,
    )


@dataclass
class JudgeItem:
    key: str
    text: str
    sources: list[str]
    context: list[str]
    ongoing: bool = False
    must_not: list[str] = field(default_factory=list)  # asks the profile cannot back


def judge_items(
    client: EdenClient,
    items: list[JudgeItem],
    *,
    model: str | None = None,
    temperature: float | None = 0.0,
    timeout: float | None = None,
):
    """One judge call for `items`. Returns ({key: verdict}, chat), or ({}, None) for no items."""
    if not items:
        return {}, None
    blocks = [
        f"[{i.key}]{' (work is ONGOING)' if i.ongoing else ''}\n"
        f"Sources: {' | '.join(i.sources)}"
        + (f"\nContext: {' | '.join(i.context)}" if i.context else "")
        + (f"\nMust NOT be claimed: {', '.join(i.must_not)}" if i.must_not else "")
        + f"\nBullet: {i.text}"
        for i in items
    ]
    parsed, chat = client.chat_json(
        [
            {"role": "system", "content": _JUDGE_SYSTEM},
            {"role": "user", "content": "\n\n".join(blocks)},
        ],
        _RawJudgement,
        model=model,
        temperature=temperature,
        timeout=timeout,
    )
    return {v.id: v for v in parsed.verdicts}, chat


def judge_reason(v: _Verdict | None) -> str:
    """The sentence shown for a refusal; no verdict at all counts as not verified."""
    if v is None:
        return "The judge gave no verdict."
    return f"The AI judge: {v.verdict.replace('_', ' ')}"


def judge_candidates(entries: list[CvEntry], pool: list[PoolEntry]) -> list[JudgeItem]:
    """Every checked rewrite (full and one-line) that still needs the judge's verdict."""
    by_id = {e.id: e for e in pool}
    items = []
    for entry in entries:
        src = by_id[entry.id]
        ctx = [f.text for f in src.facts if f.kind == "context"]
        for b in entry.bullets:
            for key, text, verification in (
                (b.id, b.tailored, b.verification),
                (f"{b.id}.s", b.short, b.short_verification),
            ):
                if verification == "verified" and text is not None:
                    items.append(JudgeItem(key, text, b.source_texts, ctx, src.ongoing))
    return items


def apply_verdicts(
    entries: list[CvEntry],
    verdicts: dict[str, _Verdict],
    judged: set[str] | None = None,
    reason: str | None = None,
) -> None:
    """Put back to the original wording every judged rewrite that is not faithful.

    `judged` limits this to the keys that were sent to the judge (None = all of them); a rewrite
    outside it keeps its deterministic verdict. `reason` replaces the sentence of a refusal (used
    when the judge could not be reached: an unchecked risky rewrite is never used)."""
    for entry in entries:
        for b in entry.bullets:
            if b.verification == "verified" and (judged is None or b.id in judged):
                v = verdicts.get(b.id)
                if v is None or v.verdict != "faithful":
                    # No verdict counts as not verified: an unchecked rewrite is never "checked".
                    b.verification = "rejected"
                    b.use = "original"
                    b.judge = (v.reason if v else "") or reason or judge_reason(v)
                    b.problems = [reason or judge_reason(v)]
            if b.short_verification == "verified" and (judged is None or f"{b.id}.s" in judged):
                v = verdicts.get(f"{b.id}.s")
                if v is None or v.verdict != "faithful":
                    b.short_verification = "rejected"
                    b.short_problems = [reason or judge_reason(v)]


def judge(
    client: EdenClient,
    entries: list[CvEntry],
    pool: list[PoolEntry],
    language: str,
    *,
    model: str | None = None,
    temperature: float | None = 0.0,
    timeout: float | None = None,
):
    """Ask the AI judge about every reworded bullet that passed the deterministic checks.

    Returns the chat result, or None when there was nothing to judge. Bullets that are not
    faithful are put back to their original wording.
    """
    verdicts, chat = judge_items(
        client,
        judge_candidates(entries, pool),
        model=model,
        temperature=temperature,
        timeout=timeout,
    )
    if chat is None:
        return None
    apply_verdicts(entries, verdicts)
    return chat
