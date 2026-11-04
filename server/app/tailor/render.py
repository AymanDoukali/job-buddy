"""Tailored entries -> the master's LaTeX. Only the experiences, projects, Profil and Skills are
replaced, each as a span of the master's own source; everything else stays byte-identical, and an
experience set back to the master's version is copied from the master untouched."""

from app.cv.latex import (
    MasterCv,
    escape,
    render_experience,
    render_profile,
    render_project,
    render_skillcat,
    replace_spans,
    run_span,
    stack_line,
)
from app.tailor.schemas import TailorEntry, TailorProfil, TailorSkills


def _items(entry: TailorEntry | None) -> list[str]:
    if entry is None or not entry.included or entry.use == "master":
        return []
    return [escape(b.text) for b in entry.bullets if b.included]


def render(
    master: MasterCv,
    entries: list[TailorEntry],
    profil: TailorProfil | None,
    skills: TailorSkills | None,
) -> str:
    src = master.source
    spans = []

    by_index = {e.master_index: e for e in entries if e.kind == "experience"}
    blocks = []
    for i, call in enumerate(master.experiences):
        items = _items(by_index.get(i))
        blocks.append(
            render_experience(call.args[:4], items) if items else src[call.start : call.end]
        )
    spans.append(run_span(src, master.experiences, blocks))

    blocks = []
    for e in entries:
        items = _items(e) if e.kind == "project" else []
        if not items:
            continue
        if e.master_index is None:
            blocks.append(render_project(escape(e.title), stack_line(e.stack), items))
        else:
            blocks.append(render_project(*master.projects[e.master_index].args[:2], items))
    if blocks and master.projects:  # no project chosen: the master's stay as they are
        spans.append(run_span(src, master.projects, blocks))

    if profil and profil.use == "tailored" and profil.text and master.profile:
        spans.append((master.profile.start, master.profile.end, render_profile(profil.text)))
    if skills and skills.use == "tailored" and skills.tailored and master.skillcats:
        for call, col in zip(master.skillcats, skills.tailored, strict=True):
            spans.append((call.start, call.end, render_skillcat(col.label, col.items)))
    return replace_spans(src, spans)
