"""Tailored entries -> the master's LaTeX. Only the experiences, projects, Profil and Skills are
replaced, each as a span of the master's own source; the rest is byte-identical, and an entry whose
bullets are all the master's own is copied from the master untouched."""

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
)
from app.tailor.schemas import TailorBullet, TailorEntry, TailorProfil, TailorSkills


def _item(b: TailorBullet) -> str:
    if b.use == "original":
        return b.original_latex if b.original_latex is not None else escape(b.original)
    return escape(b.text)


def _items(entry: TailorEntry | None) -> list[str]:
    if entry is None or not entry.included:
        return []
    return [_item(b) for b in entry.bullets if b.included]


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
        if not items or items == split_items(call.args[4]):
            blocks.append(src[call.start : call.end])
        else:
            blocks.append(render_experience(call.args[:4], items))
    spans.append(run_span(src, master.experiences, blocks))

    blocks = []
    for e in entries:
        items = _items(e) if e.kind == "project" else []
        if not items:
            continue
        if e.master_index is None:
            blocks.append(render_project(escape(e.title), stack_line(e.stack), items))
            continue
        call = master.projects[e.master_index]
        same = items == split_items(call.args[2])
        blocks.append(src[call.start : call.end] if same else render_project(*call.args[:2], items))
    if blocks and master.projects:  # nothing chosen: the master's projects stay as they are
        spans.append(run_span(src, master.projects, blocks))

    if profil and profil.use == "tailored" and profil.text and master.profile:
        spans.append((master.profile.start, master.profile.end, render_profile(profil.text)))
    if skills and skills.use == "tailored" and skills.tailored and master.skillcats:
        for call, col in zip(master.skillcats, skills.tailored, strict=True):
            spans.append((call.start, call.end, render_skillcat(col.label, col.items)))
    return replace_spans(src, spans)
