"""Choosing what goes on the page: the best set of bullets, wordings and projects for a height.

A pure function, no LaTeX and no AI. Each entry (a job or a project) is a group; each bullet of it
is an item with a few ways to show it (its own wording, the rewrite, a one-line version), each with
a measured height (`cost`) and a worth to this posting (`value`). The solver maximises the total
worth within the height budget, so it can leave a bullet out to fit a project, drop a project to
give a job more room, or shorten a bullet so one more fits.

Rules it enforces: every experience keeps at least one bullet, a project is shown with at least one,
at most `max_projects` projects and at least `min_projects` of them (relaxed if impossible).

Method: for each group, the best (height, worth) combinations of its bullets (a small knapsack, kept
as a Pareto frontier); then one knapsack over the groups. Heights are rounded to a quarter point.
"""

from dataclasses import dataclass
from typing import Literal

UNIT = 0.25  # pt


@dataclass
class Choice:
    cost: float  # height this wording adds, in pt
    value: float


@dataclass
class Group:
    kind: Literal["experience", "project"]
    overhead: float  # height of the entry without its bullets, in pt
    items: list[list[Choice]]  # per bullet, the ways to show it


@dataclass
class Solution:
    picks: list[list[int]]  # per group, per bullet: the chosen choice index, -1 = left out
    shown: list[bool]  # per group: on the page (a project can be left out entirely)
    cost: float
    value: float


def _q(pt: float) -> int:
    return max(0, round(pt / UNIT))


def _put(states: dict, key, value: float, picks: tuple) -> None:
    old = states.get(key)
    if old is None or value > old[0] + 1e-9:
        states[key] = (value, picks)


def _pareto(rows: list[tuple[int, float, tuple]]) -> list[tuple[int, float, tuple]]:
    """Keep a row only when it is worth more than every cheaper row."""
    out: list[tuple[int, float, tuple]] = []
    best = -1.0
    for cost, value, picks in sorted(rows, key=lambda r: (r[0], -r[1])):
        if value > best + 1e-9:
            out.append((cost, value, picks))
            best = value
    return out


def _frontier(group: Group, limit: int) -> list[tuple[int, float, tuple[int, ...]]]:
    """The best (cost, worth, picks) with at least one bullet shown, cheapest first."""
    states: dict[int, tuple[float, tuple[int, ...]]] = {0: (0.0, ())}
    for item in group.items:
        nxt: dict[int, tuple[float, tuple[int, ...]]] = {}
        for cost, (value, picks) in states.items():
            _put(nxt, cost, value, (*picks, -1))
            for k, ch in enumerate(item):
                c = cost + _q(ch.cost)
                if c <= limit:
                    _put(nxt, c, value + ch.value, (*picks, k))
        states = nxt
    head = _q(group.overhead)
    rows = [
        (cost + head, value, picks)
        for cost, (value, picks) in states.items()
        if any(p >= 0 for p in picks) and cost + head <= limit
    ]
    return _pareto(rows)


def solve(
    groups: list[Group], budget: float, *, max_projects: int, min_projects: int = 0
) -> Solution | None:
    """The best selection within `budget` pt, or None when even the minimum does not fit."""
    limit = _q(budget)
    if limit <= 0:
        return None
    frontiers = [_frontier(g, limit) for g in groups]
    if any(g.kind == "experience" and not f for g, f in zip(groups, frontiers, strict=True)):
        return None  # a job cannot even show one bullet

    for floor in dict.fromkeys((min_projects, 0)):
        best = _knapsack(groups, frontiers, limit, max_projects, floor)
        if best is not None:
            cost, value, chosen = best
            picks: list[list[int]] = []
            shown: list[bool] = []
            for g, f, option in zip(groups, frontiers, chosen, strict=True):
                if option < 0:
                    picks.append([-1] * len(g.items))
                    shown.append(False)
                else:
                    picks.append(list(f[option][2]))
                    shown.append(True)
            return Solution(picks, shown, cost * UNIT, value)
    return None


def _knapsack(groups, frontiers, limit: int, max_projects: int, min_projects: int):
    # state: (cost, projects shown) -> (worth, option chosen per group so far; -1 = left out)
    states: dict[tuple[int, int], tuple[float, tuple[int, ...]]] = {(0, 0): (0.0, ())}
    for g, front in zip(groups, frontiers, strict=True):
        is_project = g.kind == "project"
        nxt: dict[tuple[int, int], tuple[float, tuple[int, ...]]] = {}
        for (cost, n), (value, chosen) in states.items():
            if is_project:
                _put(nxt, (cost, n), value, (*chosen, -1))
            for k, (c, v, _) in enumerate(front):
                if cost + c > limit or (is_project and n + 1 > max_projects):
                    continue
                _put(nxt, (cost + c, n + (1 if is_project else 0)), value + v, (*chosen, k))
        states = _prune(nxt)
        if not states:
            return None
    ok = [(k, s) for k, s in states.items() if k[1] >= min_projects]
    if not ok:
        return None
    # Worth first; among equals the cheaper page.
    (cost, _), (value, chosen) = max(ok, key=lambda x: (x[1][0], -x[0][0]))
    return cost, value, chosen


def _prune(states: dict) -> dict:
    """Per project count, drop a state when a cheaper one is worth at least as much."""
    by_n: dict[int, list[tuple[int, float, tuple]]] = {}
    for (cost, n), (value, chosen) in states.items():
        by_n.setdefault(n, []).append((cost, value, chosen))
    out = {}
    for n, rows in by_n.items():
        for cost, value, chosen in _pareto(rows):
            out[(cost, n)] = (value, chosen)
    return out
