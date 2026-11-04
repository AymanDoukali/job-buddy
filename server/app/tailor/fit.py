"""Keeping the master's page count by choosing how many candidate bullets to show.

Nothing is shrunk (no fonts, margins or spacing): bullets are ranked by priority and the largest
prefix that still compiles to the master's page count is kept, found by binary search. Each
experience (and the best project) keeps its strongest bullet whatever happens.
"""

from collections.abc import Callable

from app.cv.compiler import Build
from app.tailor.schemas import TailorBullet, TailorEntry, TailorProfil, TailorSkills

MIN_FILL_PT = 11.0  # less blank space than one line: nothing more can be added
EXTRA_TRIES = 3  # after the search, bullets further down the ranking that may still fit


def fits(build: Build, base: Build) -> bool:
    return build.ok and build.pages <= base.pages and not build.missing_glyphs


def order(entries: list[TailorEntry]) -> tuple[list[TailorBullet], list[TailorBullet]]:
    """(pinned, rest). Pinned: each experience's best bullet and the best project's. The rest is
    in the order bullets are given up, last first: priority, then position."""
    pinned: list[TailorBullet] = []
    tops: list[tuple[tuple[int, int, int], TailorBullet]] = []  # each project's best
    rest: list[tuple[tuple[int, int, int], TailorBullet]] = []
    for ei, e in enumerate(entries):
        if e.use == "master":  # shown as the master has it: nothing to choose
            continue
        ranked = sorted(enumerate(e.bullets), key=lambda t: (-t[1].priority, t[0]))
        for rank, (bi, b) in enumerate(ranked):
            key = (-b.priority, ei, bi)
            if rank > 0:
                rest.append((key, b))
            elif e.kind == "experience":
                pinned.append(b)
            else:
                tops.append((key, b))
    tops.sort(key=lambda t: t[0])
    if tops:
        pinned.append(tops[0][1])
        rest += tops[1:]
    rest.sort(key=lambda t: t[0])
    return pinned, [b for _, b in rest]


def _select(entries: list[TailorEntry], chosen: list[TailorBullet]) -> None:
    keep = {id(b) for b in chosen}
    for e in entries:
        for b in e.bullets:
            b.included = id(b) in keep
        e.included = any(b.included for b in e.bullets)


def fit(
    entries: list[TailorEntry],
    profil: TailorProfil | None,
    skills: TailorSkills | None,
    base: Build,
    compile_: Callable[[], Build],
) -> tuple[Build, list[str]]:
    """Set `included` on the bullets (and, if needed, fall back to the master's own Profil and
    Skills). `compile_` renders the current state and compiles it. Returns the last good build."""
    pinned, rest = order(entries)
    notes: list[str] = []

    def attempt(extra: list[TailorBullet]) -> Build:
        _select(entries, [*pinned, *extra])
        return compile_()

    build = attempt([])
    tailored = [s for s in (profil, skills) if s is not None and s.use == "tailored"]
    if not fits(build, base) and tailored:
        for s in tailored:  # the master's own Profil and Skills are the safe floor
            s.use = "master"
        notes.append(
            "The rewritten Profil and Skills made the page too long: the master's are used."
        )
        build = attempt([])
    if not fits(build, base):
        notes.append("Even the strongest bullets of each entry do not fit the master's page.")
        return build, notes

    lo, hi, best = 0, len(rest), build
    while lo < hi:
        mid = (lo + hi + 1) // 2
        trial = attempt(rest[:mid])
        if fits(trial, base):
            lo, best = mid, trial
        else:
            hi = mid - 1
    chosen = rest[:lo]
    for b in rest[lo + 1 : lo + 1 + EXTRA_TRIES]:  # a shorter bullet further down may still fit
        if best.free_pt is not None and best.free_pt < MIN_FILL_PT:
            break
        trial = attempt([*chosen, b])
        if fits(trial, base):
            chosen, best = [*chosen, b], trial
    _select(entries, [*pinned, *chosen])
    shown = len(pinned) + len(chosen)
    notes.append(f"{shown} of {len(pinned) + len(rest)} candidate bullets fit the master's page.")
    return best, notes
