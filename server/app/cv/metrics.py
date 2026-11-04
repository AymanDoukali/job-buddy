"""Measured quality of a finished tailoring. Pure code, no AI, no database.

The point is to tell a CV that CHANGED from a CV that IMPROVED. A bullet counts as materially
changed when its content words moved enough (`MATERIAL_DISTANCE`); as improved only when the change
brings something the facts back: a keyword of the posting the original did not word, a figure the
original did not show, or a figure that moved to the front. A change that brings none of these is
reported as "changed, not improved", and a change that drops a figure or a posting keyword as a
regression. Run the same function on two pipelines' output to compare them.
"""

import re

from app.cv.brief import JobBrief
from app.cv.checks import numbers
from app.cv.schemas import AtsReport, CvBullet, CvEntry, EntrySpace, Metrics
from app.matching.normalize import fold
from app.matching.skills import mentions

MATERIAL_DISTANCE = 0.30  # share of content words that differ (Jaccard distance)
FIGURE_FRONT = 0.25  # a figure that moves this much closer to the start counts as improved
RELEVANT_PRIORITY = 4
BACKED = ("demonstrated", "listed", "declared")  # evidence levels at which the profile backs an ask

_STOP = frozenset(
    """a au aux avec ce ces dans de des du elle en et il ils je la le les leur lui ma mais me
    mes mon nous ou par pas pour qu que qui sa se ses son sur ta te tes ton tu un une vos votre
    vous the and for with from into of on or to in by an as at is are was were be this that its
    our their using via les d l s""".split()
)

# problem text (checks.py) -> rule name
_RULES = (
    ("Figure(s) not in", "figure"),
    ("Name(s) not in", "name"),
    ("Claims a result", "result"),
    ("Too long", "length"),
    ("The keyword '", "keyword"),
    ("must open like", "opening"),
    ("is empty", "empty"),
    ("Drops the qualifier", "qualifier"),
    ("Claims a scope", "scope"),
    ("Loses the figure", "lost_figure"),
    ("Drops the posting keyword", "dropped_keyword"),
    ("Uses filler", "filler"),
    ("Not checked", "unjudged"),
)


def content_words(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+(?:['+#][a-z0-9]+)*", fold(text))
    out = set()
    for w in words:
        if w in _STOP or len(w) < 2:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


def distance(a: str, b: str) -> float:
    """0 = same content words, 1 = nothing in common."""
    wa, wb = content_words(a), content_words(b)
    if not wa and not wb:
        return 0.0
    return 1 - len(wa & wb) / len(wa | wb)


def _first_figure_position(text: str) -> float | None:
    m = re.search(r"\d", text)
    return m.start() / max(1, len(text)) if m else None


def classify_problem(problem: str) -> str:
    for needle, rule in _RULES:
        if needle in problem:
            return rule
    return "other"


def _keywords(brief: JobBrief) -> list[list[str]]:
    return [brief.terms_of(r) for r in brief.requirements if r.kind in ("skill", "domain")]


def _words_any(terms: list[str], text: str) -> bool:
    return any(mentions(t, text) for t in terms)


def judge_change(bullet: CvBullet, final: str, keywords: list[list[str]]) -> tuple[str, bool]:
    """(verdict, materially_changed) for one shown bullet. Verdicts: same (not materially
    changed), improved, regressed (lost a figure or a posting keyword), changed (neither)."""
    original = bullet.original
    if distance(original, final) < MATERIAL_DISTANCE:
        return "same", False
    sources = " . ".join(bullet.source_texts)
    n_orig, n_final = numbers(original), numbers(final)
    lost_figure = bool(n_orig - n_final)
    lost_keyword = any(_words_any(t, original) and not _words_any(t, final) for t in keywords)
    if lost_figure or lost_keyword:
        return "regressed", True
    gained_keyword = any(
        _words_any(t, final) and not _words_any(t, original) and _words_any(t, sources)
        for t in keywords
    )
    gained_figure = bool((n_final - n_orig) & numbers(sources))
    po, pf = _first_figure_position(original), _first_figure_position(final)
    figure_earlier = po is not None and pf is not None and po - pf >= FIGURE_FRONT
    if gained_keyword or gained_figure or figure_earlier:
        return "improved", True
    return "changed", True


def _unchanged_reason(b: CvBullet) -> str:
    if b.verification == "rejected":
        return "rejected_judge" if b.judge else "rejected_checks"
    if b.verification == "verified":
        return "not_selected"  # a checked rewrite exists, the layout kept the original
    return "same_wording"  # the writer gave the original wording back (or had no rewrite)


def compute(
    entries: list[CvEntry],
    brief: JobBrief,
    report: AtsReport,
) -> Metrics:
    keywords = _keywords(brief)
    shown_entries = [e for e in entries if e.included]
    shown = [(e, b) for e in shown_entries for b in e.bullets if b.included]

    changed = improved = not_improved = regressed = 0
    unchanged: dict[str, int] = {}
    for _, b in shown:
        verdict, was_changed = judge_change(b, b.text, keywords)
        if not was_changed:
            reason = _unchanged_reason(b)
            unchanged[reason] = unchanged.get(reason, 0) + 1
            continue
        changed += 1
        if verdict == "improved":
            improved += 1
        elif verdict == "regressed":
            regressed += 1
        else:
            not_improved += 1

    offered = selected = 0
    rejected: dict[str, int] = {}
    judge_rejected = 0
    for e in entries:
        for b in e.bullets:
            if b.verification == "verified" and b.tailored.strip() != b.original.strip():
                offered += 1
                if b.included and e.included and b.use in ("tailored", "short"):
                    selected += 1
            for p in [*b.problems, *b.short_problems]:
                rule = classify_problem(p)
                rejected[rule] = rejected.get(rule, 0) + 1
            if b.judge:
                judge_rejected += 1

    space: list[EntrySpace] = []
    for e in shown_entries:
        picked = [b for b in e.bullets if b.included]
        space.append(
            EntrySpace(
                ref=e.ref,
                title=e.title,
                kind=e.kind,
                shown=len(picked),
                candidates=len(e.bullets),
                avg_priority=round(sum(b.priority for b in picked) / len(picked), 2)
                if picked
                else None,
                share=round(len(picked) / len(shown), 3) if shown else 0.0,
            )
        )

    asks = list(report.items)
    backed = [i for i in asks if i.level in BACKED]

    def backed_count(importance: str, attr: str | None = None) -> int:
        return sum(
            1 for i in backed if i.importance == importance and (attr is None or getattr(i, attr))
        )

    return Metrics(
        must_total=report.must_total,
        must_in_master=report.must_in_master,
        must_in_cv=report.must_in_cv,
        should_total=report.should_total,
        should_in_master=report.should_in_master,
        should_in_cv=report.should_in_cv,
        asks_total=len(asks),
        asks_backed=len(backed),
        asks_worded=sum(i.in_cv for i in asks),
        must_backed=backed_count("must"),
        must_backed_in_cv=backed_count("must", "in_cv"),
        must_backed_in_master=backed_count("must", "in_master"),
        should_backed=backed_count("should"),
        should_backed_in_cv=backed_count("should", "in_cv"),
        backed_not_worded=[i.term for i in backed if not i.in_cv and i.importance != "nice"],
        bullets_shown=len(shown),
        bullets_changed=changed,
        bullets_improved=improved,
        bullets_changed_not_improved=not_improved,
        bullets_regressed=regressed,
        unchanged=unchanged,
        rewrites_offered=offered,
        rewrites_selected=selected,
        claims_rejected=rejected,
        judge_rejected=judge_rejected,
        space=space,
        relevant_share=(
            round(sum(b.priority >= RELEVANT_PRIORITY for _, b in shown) / len(shown), 3)
            if shown
            else None
        ),
    )
