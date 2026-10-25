"""Fitting the CV to the master's page by measuring, not by trial and error.

1. One TeX run measures every candidate bullet, wording and project header (measure.py).
2. The solver picks the combination that serves the posting best within the height the master
   leaves for experiences and projects (solve.py).
3. One compile confirms it. That compile also tells us the true height of everything that did not
   change, so if the page is off (or has room) the budget is corrected and the solver runs again.

Typically a single compile instead of the up to a dozen of the drop-one-bullet loop. When the
measurement is unavailable the caller falls back to that loop (`build.fit`).
"""

from collections.abc import Callable

from app.cv.build import MIN_FILL_PT, FitResult, render_cv
from app.cv.compiler import Build
from app.cv.latex import MasterCv
from app.cv.measure import Heights, available_uses, build_probes, read_heights
from app.cv.schemas import CvBullet, CvEntry
from app.cv.solve import Choice, Group, Solution, solve

MARGIN_PT = 0.5  # slack kept below the page bottom
MAX_ROUNDS = 4
# What a wording is worth relative to the bullet's full value.
_FACTOR = {"tailored": 1.0, "original": 1.0, "short": 0.7}
_REWRITE_BONUS = 0.05  # a checked rewrite in the posting's vocabulary beats the plain original
_RANK_DECAY = 0.03  # within an entry the planner lists the most relevant first


def bullet_value(b: CvBullet, rank: int) -> float:
    """Worth of showing this bullet in full: priority squared, so a 5 outweighs two 3s."""
    return (b.priority**2) * max(0.5, 1 - _RANK_DECAY * rank)


def _choices(
    b: CvBullet, ei: int, bi: int, rank: int, heights: Heights
) -> list[tuple[str, Choice]]:
    base = bullet_value(b, rank)
    rewritten = "tailored" in available_uses(b)
    out = []
    for use in available_uses(b):
        factor = _FACTOR[use] * (1 - _REWRITE_BONUS if use == "original" and rewritten else 1.0)
        out.append((use, Choice(heights.cost[(ei, bi, use)], base * factor)))
    return out


def groups_for(
    entries: list[CvEntry], heights: Heights
) -> tuple[list[Group], list[list[list[str]]]]:
    """The solver's view of the entries, and per group/bullet the wording each choice means."""
    groups: list[Group] = []
    uses: list[list[list[str]]] = []
    for ei, e in enumerate(entries):
        order = sorted(range(len(e.bullets)), key=lambda i: (-e.bullets[i].priority, i))
        rank = {bi: r for r, bi in enumerate(order)}
        items, names = [], []
        for bi, b in enumerate(e.bullets):
            pairs = _choices(b, ei, bi, rank[bi], heights)
            items.append([c for _, c in pairs])
            names.append([u for u, _ in pairs])
        groups.append(Group(e.kind, heights.overhead[ei], items))
        uses.append(names)
    return groups, uses


def apply_solution(entries: list[CvEntry], sol: Solution, uses: list[list[list[str]]]) -> None:
    for ei, e in enumerate(entries):
        if sol.shown[ei]:
            e.included = True
            for bi, b in enumerate(e.bullets):
                pick = sol.picks[ei][bi]
                b.included = pick >= 0
                if pick >= 0:
                    b.use = uses[ei][bi][pick]  # type: ignore[assignment]
        else:
            # A project left out keeps its best bullet ticked, so switching it back on shows it.
            e.included = False
            best = max(range(len(e.bullets)), key=lambda i: (e.bullets[i].priority, -i))
            for bi, b in enumerate(e.bullets):
                b.included = bi == best


def _signature(entries: list[CvEntry]) -> tuple:
    return tuple((e.included, tuple((b.included, b.use) for b in e.bullets)) for e in entries)


def _notes(entries: list[CvEntry], compiles: int, pages: int) -> list[str]:
    bullets = [b for e in entries if e.included for b in e.bullets]
    shown = [b for b in bullets if b.included]
    candidates = [b for e in entries for b in e.bullets]
    notes = [
        f"Layout: {len(shown)} of {len(candidates)} candidate bullets fit the master's "
        f"{pages}-page layout (measured, {compiles} compile{'s' if compiles != 1 else ''})."
    ]
    short = sum(b.use == "short" for b in shown)
    if short:
        notes.append(f"{short} bullet(s) shown in their one-line version to make room.")
    left = [e.title for e in entries if e.kind == "project" and not e.included]
    if left:
        notes.append("Projects left out for lack of room or relevance: " + ", ".join(left) + ".")
    return notes


def fit_measured(
    master: MasterCv,
    entries: list[CvEntry],
    compile_fn: Callable[[str], Build],
    measure_fn: Callable[[str], Build],
    base: Build,
    max_compiles: int,
    max_projects: int,
) -> FitResult | None:
    """Select and fit `entries` (in place). None = could not measure or no fit: use `build.fit`."""
    th = base.text_height_pt
    if base.used_pt is None or th is None or not entries:
        return None
    probes = build_probes(master, entries)
    measured = measure_fn(probes.source)
    if not measured.ok:
        return None
    heights = read_heights(probes, measured.log)
    if heights is None:
        return None

    initial = [e.model_copy(deep=True) for e in entries]
    page_total = base.pages * th
    base_total = (base.pages - 1) * th + base.used_pt
    fixed = base_total - heights.master_var  # everything that does not change with tailoring
    has_projects = any(e.kind == "project" for e in entries)

    best: tuple[float, list[CvEntry], Build] | None = None
    seen: set[tuple] = set()
    compiles = 0
    margin = MARGIN_PT
    for _ in range(MAX_ROUNDS):
        if compiles >= max_compiles:
            break
        groups, uses = groups_for(entries, heights)
        sol = solve(
            groups,
            page_total - fixed - margin,
            max_projects=max_projects,
            min_projects=1 if has_projects else 0,
        )
        if sol is None:
            break
        apply_solution(entries, sol, uses)
        sig = _signature(entries)
        if sig in seen:
            break
        seen.add(sig)
        build = compile_fn(render_cv(master, entries))
        compiles += 1
        if not build.ok:
            return FitResult(build, compiles, [])
        total = (build.pages - 1) * th + (build.used_pt if build.used_pt is not None else th)
        fixed = total - sol.cost  # what this compile says the unchanged parts really take
        if build.pages <= base.pages and not build.missing_glyphs:
            if best is None or sol.value >= best[0]:
                best = (sol.value, [e.model_copy(deep=True) for e in entries], build)
            if (build.free_pt or 0.0) < MIN_FILL_PT:
                break
        else:
            margin += 2.0  # still too long after calibrating: leave more slack and solve again
    if best is None:
        entries[:] = initial
        return None
    entries[:] = best[1]
    return FitResult(best[2], compiles, _notes(entries, compiles, base.pages))
