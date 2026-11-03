"""Entries -> LaTeX, and keeping the CV on the master's page count.

Rendering never changes a style: it writes `\\cvexperience` / `\\cvproject` calls with the master's
header arguments and its own bullet LaTeX wherever the wording is unchanged.

Fitting never shrinks anything either. The master is a full page with a few points to spare, so when
the tailored content is too long the lowest-priority bullets are removed (and when there is room,
the best removed one is put back), compiling each time, until it fits.
"""

from collections.abc import Callable
from dataclasses import dataclass
from math import ceil

from app.cv.compiler import Build
from app.cv.latex import (
    MasterCv,
    escape,
    render_experience,
    render_profile,
    render_project,
    render_skillcat,
    replace_spans,
    run_span,
    split_items,
    stack_line,
    unescape,
)
from app.cv.schemas import CvBullet, CvEntry, CvSkills, CvSummary, Sections

# Characters per line of a bullet in the master's layout (measured on the master itself) and the
# lines a header takes. Estimates only, to avoid wasting compiles: the compile decides.
CHARS_PER_LINE = 104
SLACK_LINES = 1
MIN_FILL_PT = 11.0  # less blank space than one line: nothing more can be added
MAX_FILL_TRIES = 3


def variant_latex(b: CvBullet, use: str) -> str:
    """The LaTeX of one wording of a bullet: the master's own text when it is the original."""
    if use == "original":
        return b.original_latex if b.original_latex is not None else escape(b.original)
    if use == "short" and b.short is not None:
        return escape(b.short)
    return escape(b.tailored)


def item_latex(b: CvBullet) -> str:
    return variant_latex(b, b.use)


def _included(entry: CvEntry) -> list[CvBullet]:
    return [b for b in entry.bullets if b.included]


def summary_latex(s: CvSummary, use: str) -> str:
    return render_profile(s.text_for(use))


def skills_latex(master: MasterCv, k: CvSkills, use: str, index: int) -> str:
    """Column `index` of the skills block in one wording; the master's own text when unchanged."""
    call = master.skillcats[index]
    columns = k.columns_for(use)
    if use == "original" or index >= len(columns):
        return master.source[call.start : call.end]
    return render_skillcat(columns[index].label, columns[index].items)


def section_spans(
    master: MasterCv,
    sections: Sections | None,
    summary_use: str | None = None,
    skills_use: str | None = None,
) -> list[tuple[int, int, str]]:
    """The (start, end, new text) of the Profil and Skills when they are not the master's own."""
    spans: list[tuple[int, int, str]] = []
    if sections is None:
        return spans
    s, k = sections.summary, sections.skills
    if s is not None and master.profile is not None:
        use = summary_use or s.use
        if use != "original" and s.text_for(use) != s.original:
            spans.append((master.profile.start, master.profile.end, summary_latex(s, use)))
    if k is not None and master.skillcats:
        use = skills_use or k.use
        if use != "original":
            for i, call in enumerate(master.skillcats):
                spans.append((call.start, call.end, skills_latex(master, k, use, i)))
    return spans


def render_cv(master: MasterCv, entries: list[CvEntry], sections: Sections | None = None) -> str:
    """The master with its experiences, projects, Profil and Skills replaced by the tailored ones.

    Every replacement is a span of the master's own source, applied together, so whatever lies
    between them (preamble, header, education, languages, the gaps) stays byte-identical."""
    src = master.source
    spans: list[tuple[int, int, str]] = []

    exp_blocks: list[str] = []
    for i, call in enumerate(master.experiences):
        entry = next((e for e in entries if e.kind == "experience" and e.master_index == i), None)
        items = [item_latex(b) for b in _included(entry)] if entry and entry.included else []
        if not items or items == split_items(call.args[4]):
            exp_blocks.append(src[call.start : call.end])  # unchanged: the master's own text
        else:
            exp_blocks.append(render_experience(call.args[:4], items))
    if master.experiences:
        spans.append(run_span(src, master.experiences, exp_blocks))

    proj_blocks: list[str] = []
    for e in entries:
        items = [item_latex(b) for b in _included(e)]
        if e.kind != "project" or not e.included or not items:
            continue
        if e.master_index is not None:
            call = master.projects[e.master_index]
            same_items = items == split_items(call.args[2])
            same_stack = e.stack == e.stack_original
            if same_items and same_stack:
                proj_blocks.append(src[call.start : call.end])
            else:
                stack = call.args[1] if same_stack else stack_line(e.stack)
                proj_blocks.append(render_project(call.args[0], stack, items))
        else:
            proj_blocks.append(render_project(escape(e.title), stack_line(e.stack), items))
    if proj_blocks and master.projects:  # nothing chosen: leave the master's projects as they are
        spans.append(run_span(src, master.projects, proj_blocks))
    spans.extend(section_spans(master, sections))
    return replace_spans(src, spans)


# -- space estimates ----------
def _lines(text: str) -> int:
    return max(1, ceil(len(text) / CHARS_PER_LINE))


def entry_cost(entry: CvEntry) -> int:
    """Lines an entry takes: header (2), gap (1), a second stack line when it is long, bullets."""
    header = 3
    if entry.kind == "project" and len(" · ".join(entry.stack)) > 95:
        header += 1
    return header + sum(_lines(b.text) for b in _included(entry))


def master_budget(master: MasterCv) -> int:
    """The same estimate for what the master has today: the space tailoring may use."""
    total = 0
    for call in master.experiences:
        total += 3 + sum(_lines(unescape(i)) for i in split_items(call.args[4]))
    for call in master.projects:
        stack_extra = 1 if len(unescape(call.args[1])) > 95 else 0
        total += 3 + stack_extra + sum(_lines(unescape(i)) for i in split_items(call.args[2]))
    return total


def total_cost(entries: list[CvEntry]) -> int:
    return sum(entry_cost(e) for e in entries if e.included)


# -- choosing what to drop or restore ----------
def _can_drop(entries: list[CvEntry], e: CvEntry) -> bool:
    if e.kind == "experience":
        return len(_included(e)) > 1  # every job on the CV keeps at least one bullet
    others = [x for x in entries if x.kind == "project" and x.included and x is not e]
    return len(_included(e)) > 1 or bool(others)  # at least one project stays


def drop_one(entries: list[CvEntry]) -> bool:
    """Remove the least important included bullet. False when nothing more can go."""
    best: tuple[int, int, int, CvEntry, CvBullet] | None = None
    for ei, e in enumerate(entries):
        if not e.included or not _can_drop(entries, e):
            continue
        for bi, b in enumerate(e.bullets):
            if not b.included:
                continue
            # Lowest priority first; among equals the later entry, then the later bullet.
            key = (b.priority, -ei, -bi)
            if best is None or key < best[:3]:
                best = (*key, e, b)
    if best is None:
        return False
    _, _, _, entry, bullet = best
    bullet.included = False
    if not _included(entry):
        entry.included = False
    return True


def restore_one(entries: list[CvEntry]) -> tuple[CvEntry, CvBullet] | None:
    """The most important removed bullet of an entry that is still on the CV."""
    best: tuple[int, int, int, CvEntry, CvBullet] | None = None
    for ei, e in enumerate(entries):
        if not e.included:
            continue
        for bi, b in enumerate(e.bullets):
            if b.included:
                continue
            key = (-b.priority, ei, bi)
            if best is None or key < best[:3]:
                best = (*key, e, b)
    if best is None:
        return None
    _, _, _, entry, bullet = best
    bullet.included = True
    return entry, bullet


@dataclass
class FitResult:
    build: Build
    compiles: int
    notes: list[str]


def fit(
    master: MasterCv,
    entries: list[CvEntry],
    compile_fn: Callable[[str], Build],
    master_pages: int,
    max_compiles: int,
) -> FitResult:
    """Trim `entries` (in place) until the CV compiles to `master_pages` pages, then use spare room.

    Order of events: estimate-trim to the master's size (free), compile, drop one bullet per
    compile while it overflows, then try to restore the best removed bullets while there is room.
    """
    notes: list[str] = []
    budget = master_budget(master) + SLACK_LINES * 2
    dropped = 0
    while total_cost(entries) > budget and drop_one(entries):
        dropped += 1

    build = compile_fn(render_cv(master, entries))
    compiles = 1
    while build.ok and build.pages > master_pages and compiles < max_compiles:
        if not drop_one(entries):
            break
        dropped += 1
        build = compile_fn(render_cv(master, entries))
        compiles += 1
    if dropped:
        notes.append(
            f"{dropped} lower-priority bullet(s) left out so the CV keeps the master's "
            f"{master_pages}-page layout."
        )

    tries = 0
    while build.ok and build.pages <= master_pages and tries < MAX_FILL_TRIES:
        if compiles >= max_compiles or (build.free_pt or 0) < MIN_FILL_PT:
            break
        restored = restore_one(entries)
        if restored is None:
            break
        entry, bullet = restored
        trial = compile_fn(render_cv(master, entries))
        compiles += 1
        tries += 1
        if trial.ok and trial.pages <= master_pages and not trial.missing_glyphs:
            build = trial
        else:
            bullet.included = False  # it did not fit: put it back out and stop trying
            if not _included(entry):
                entry.included = False
            break
    return FitResult(build, compiles, notes)
