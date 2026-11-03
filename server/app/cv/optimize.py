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
from dataclasses import dataclass

from app.ai.eden import AIError
from app.cv.build import MIN_FILL_PT, FitResult, render_cv
from app.cv.compiler import Build
from app.cv.compose import (
    Composer,
    Selection,
    apply_selection,
    room_for_more,
    start_messages,
    validate,
)
from app.cv.latex import MasterCv
from app.cv.measure import Heights, available_uses, build_probes, read_heights
from app.cv.schemas import CvBullet, CvEntry, Sections
from app.cv.solve import Choice, Group, Solution, solve

MARGIN_PT = 0.5  # slack kept below the page bottom
MAX_ROUNDS = 4
ROOM_LEFT_LINES = 1.5  # the AI composition is accepted when less than this is left blank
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


def _signature(entries: list[CvEntry], sections: Sections | None = None) -> tuple:
    parts = tuple((e.included, tuple((b.included, b.use) for b in e.bullets)) for e in entries)
    if sections is None:
        return parts
    summary = sections.summary.use if sections.summary else None
    skills = sections.skills.use if sections.skills else None
    return (*parts, summary, skills)


def section_combos(
    heights: Heights, sections: Sections | None
) -> list[tuple[str | None, str | None, float]]:
    """The (summary use, skills use, height) combinations for the solver, richest wording first.

    The solver only knows bullets; the Profil and the Skills are settled around it: the tailored
    wordings if the page has room, then the one-line ones, then the master's own."""
    if sections is None:
        return [(None, None, 0.0)]
    out: list[tuple[str | None, str | None, float]] = []
    for preferred in ("tailored", "short", "original"):
        uses: list[str | None] = []
        cost = 0.0
        for name, section in (("summary", sections.summary), ("skills", sections.skills)):
            if section is None or (name, "original") not in heights.section_cost:
                uses.append(None)
                continue
            use = preferred if preferred in section.uses() else "original"
            uses.append(use)
            cost += heights.section_cost[(name, use)]
        combo = (uses[0], uses[1], cost)
        if combo not in out:
            out.append(combo)
    return out


def _set_sections(sections: Sections | None, summary_use: str | None, skills_use: str | None):
    if sections is None:
        return
    if sections.summary is not None and summary_use is not None:
        sections.summary.use = summary_use  # type: ignore[assignment]
    if sections.skills is not None and skills_use is not None:
        sections.skills.use = skills_use  # type: ignore[assignment]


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


@dataclass
class Prepared:
    """What one measuring run tells us about this master and these candidates."""

    heights: Heights
    th: float  # text height of one page, pt
    page_total: float  # the master's pages times th
    fixed: float  # everything that does not change with tailoring, pt


def prepare(
    master: MasterCv,
    entries: list[CvEntry],
    measure_fn: Callable[[str], Build],
    base: Build,
    sections: Sections | None = None,
) -> Prepared | None:
    """Measure every candidate in the master's layout (one TeX run). None = could not measure."""
    th = base.text_height_pt
    if base.used_pt is None or th is None or not entries:
        return None
    probes = build_probes(master, entries, sections)
    measured = measure_fn(probes.source)
    if not measured.ok:
        return None
    heights = read_heights(probes, measured.log)
    if heights is None:
        return None
    base_total = (base.pages - 1) * th + base.used_pt
    return Prepared(heights, th, base.pages * th, base_total - heights.master_var)


def fit_composed(
    master: MasterCv,
    entries: list[CvEntry],
    compile_fn: Callable[[str], Build],
    base: Build,
    prepared: Prepared,
    composer: Composer,
    *,
    job_text: str,
    skills: list[str],
    max_projects: int,
    max_repairs: int,
    sections: Sections | None = None,
    angle: str = "",
) -> tuple[FitResult | None, list[str]]:
    """Let the AI choose from the measured menu, and correct it with the real outcome.

    Each round the code re-adds the heights (`compose.validate`), compiles what was chosen, and
    when it does not fit (or leaves a lot of room) tells the model exactly by how much. Sets
    `entries` in place and returns the result, or None with the reason in the notes when the AI
    failed or never produced a fitting selection: the caller then falls back to the knapsack.
    """
    heights, th, page_total = prepared.heights, prepared.th, prepared.page_total
    fixed = prepared.fixed
    margin = MARGIN_PT
    budget = page_total - fixed - margin
    messages = start_messages(
        job_text=job_text,
        skills=skills,
        entries=entries,
        heights=heights,
        budget=budget,
        max_projects=max_projects,
        sections=sections,
        angle=angle,
    )
    rounds = 1 + max_repairs
    best: tuple[float, list[CvEntry], Sections | None, Build, Selection] | None = None
    seen: set[tuple] = set()
    compiles = 0
    last_problem = ""

    for n in range(rounds):
        budget = page_total - fixed - margin
        try:
            comp = composer.ask(messages)
        except AIError as e:
            return None, [f"The AI layout step failed ({e.message}); the solver chose instead."]
        messages.append({"role": "assistant", "content": comp.model_dump_json()})
        last = n == rounds - 1

        sel, problems = validate(entries, heights, comp, budget, max_projects, sections)
        if problems or sel is None:
            last_problem = problems[0] if problems else "The answer could not be read."
            if last:
                break
            messages.append(
                {
                    "role": "user",
                    "content": "That selection cannot be used:\n- "
                    + "\n- ".join(problems)
                    + f"\nAnswer again with a corrected selection (budget {budget:.1f} pt).",
                }
            )
            continue

        chosen, chosen_sections = apply_selection(entries, sel, sections)
        sig = _signature(chosen, chosen_sections)
        if sig in seen:  # it answered the same thing again: nothing more to learn
            break
        seen.add(sig)
        build = compile_fn(render_cv(master, chosen, chosen_sections))
        compiles += 1
        if not build.ok:
            return FitResult(build, compiles, []), []
        total = (build.pages - 1) * th + (build.used_pt if build.used_pt is not None else th)
        fixed = total - sel.cost  # what this compile says the unchanged parts really take
        fits = build.pages <= base.pages and not build.missing_glyphs

        if fits:
            if best is None or sel.cost >= best[0]:
                best = (sel.cost, chosen, chosen_sections, build, sel)
            free = build.free_pt or 0.0
            if (
                free < ROOM_LEFT_LINES * heights.line_pt
                or last
                or not room_for_more(entries, heights, sel, free - margin, max_projects)
            ):
                break
            messages.append(
                {
                    "role": "user",
                    "content": f"It compiles on {build.pages} page(s) with {free:.1f} pt "
                    f"(about {free / heights.line_pt:.1f} lines) still free. If a more relevant "
                    "bullet, a fuller wording or another project from the menu fits in that room "
                    f"(budget now {page_total - fixed - margin:.1f} pt), use it; otherwise answer "
                    "with the same selection.",
                }
            )
        else:
            over = max(0.0, total - page_total)
            last_problem = f"the real page overflows by {over:.1f} pt"
            if last:
                break
            new_budget = page_total - fixed - margin
            messages.append(
                {
                    "role": "user",
                    "content": f"Compiled for real: the CV is too long ({build.pages} page(s) "
                    f"instead of {base.pages}, over by about {over:.1f} pt). The menu heights "
                    "undercounted by a little, so the real budget is "
                    f"{new_budget:.1f} pt. Your selection was {sel.cost:.1f} pt: remove or shorten "
                    f"at least {max(sel.cost - new_budget, 0.0):.1f} pt, then answer again.",
                }
            )

    if best is None:
        why = f" ({last_problem})" if last_problem else ""
        return None, [f"The AI's layout did not fit the page{why}; the solver chose instead."]
    _, chosen, chosen_sections, build, sel = best
    entries[:] = chosen
    if sections is not None and chosen_sections is not None:
        sections.summary, sections.skills = chosen_sections.summary, chosen_sections.skills
    notes = _notes(entries, compiles, base.pages)
    notes[0] = notes[0].replace("(measured", "(chosen by the AI, measured")
    if composer.calls > 1:
        notes.append(
            f"The AI corrected its layout {composer.calls - 1} time(s) after real measurements."
        )
    if sel.reasoning:
        notes.append("AI layout choice: " + sel.reasoning[:300])
    return FitResult(build, compiles, notes), []


def fit_measured(
    master: MasterCv,
    entries: list[CvEntry],
    compile_fn: Callable[[str], Build],
    measure_fn: Callable[[str], Build],
    base: Build,
    max_compiles: int,
    max_projects: int,
    prepared: Prepared | None = None,
    sections: Sections | None = None,
) -> FitResult | None:
    """Select and fit `entries` (in place). None = could not measure or no fit: use `build.fit`.

    `prepared` is the measuring done by the caller when it already has it (see `prepare`)."""
    prepared = prepared or prepare(master, entries, measure_fn, base, sections)
    if prepared is None:
        return None
    heights, th = prepared.heights, prepared.th

    initial = [e.model_copy(deep=True) for e in entries]
    initial_sections = sections.copy() if sections is not None else None
    combos = section_combos(heights, sections)
    page_total = prepared.page_total
    fixed = prepared.fixed  # everything that does not change with tailoring
    has_projects = any(e.kind == "project" for e in entries)

    best: tuple[float, list[CvEntry], Sections | None, Build] | None = None
    seen: set[tuple] = set()
    compiles = 0
    margin = MARGIN_PT
    for _ in range(MAX_ROUNDS):
        if compiles >= max_compiles:
            break
        groups, uses = groups_for(entries, heights)
        sol = None
        picked: tuple[str | None, str | None, float] = combos[0]
        for combo in combos:
            sol = solve(
                groups,
                page_total - fixed - margin - combo[2],
                max_projects=max_projects,
                min_projects=1 if has_projects else 0,
            )
            if sol is not None:
                picked = combo
                break
        if sol is None:
            break
        summary_use, skills_use, section_cost = picked
        apply_solution(entries, sol, uses)
        _set_sections(sections, summary_use, skills_use)
        sig = _signature(entries, sections)
        if sig in seen:
            break
        seen.add(sig)
        build = compile_fn(render_cv(master, entries, sections))
        compiles += 1
        if not build.ok:
            return FitResult(build, compiles, [])
        total = (build.pages - 1) * th + (build.used_pt if build.used_pt is not None else th)
        fixed = total - sol.cost - section_cost  # what the compile says the unchanged parts take
        if build.pages <= base.pages and not build.missing_glyphs:
            if best is None or sol.value >= best[0]:
                kept = sections.copy() if sections is not None else None
                best = (sol.value, [e.model_copy(deep=True) for e in entries], kept, build)
            if (build.free_pt or 0.0) < MIN_FILL_PT:
                break
        else:
            margin += 2.0  # still too long after calibrating: leave more slack and solve again
    if best is None:
        entries[:] = initial
        if sections is not None and initial_sections is not None:
            sections.summary, sections.skills = initial_sections.summary, initial_sections.skills
        return None
    entries[:] = best[1]
    if sections is not None and best[2] is not None:
        sections.summary, sections.skills = best[2].summary, best[2].skills
    return FitResult(best[3], compiles, _notes(entries, compiles, base.pages))
