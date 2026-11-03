"""Measuring, in the master's own layout, how tall every candidate piece of the CV is.

Guessing line counts from characters is what the old fit loop did, and it needed a compile per
bullet it removed. Here ONE extra XeLaTeX run of a throwaway document (the master's preamble and
macros, then a box per candidate) makes TeX print the real height of each candidate:

    CVM:<key>:<height>pt:<depth>pt

The document is never shown or saved. Heights add up, because the master has no floats and one
column: an entry is its header plus one `c(X)` per bullet, where `c(X)` is what X adds as a second
item of an itemize (its lines and the gap above it). Whatever stays the same between candidates
(header, education, skills, languages, section gaps) is never measured: `fixed` is calibrated from
the unchanged master and later from each real compile.
"""

import re
from dataclasses import dataclass, field

from app.cv.build import skills_latex, summary_latex, variant_latex
from app.cv.latex import (
    MasterCv,
    escape,
    render_experience,
    render_project,
    replace_spans,
    stack_line,
)
from app.cv.schemas import CvBullet, CvEntry, Sections

DUMMY = "x"  # a one-line item
_MEASURE = re.compile(r"CVM:([A-Za-z0-9]+):(-?[\d.]+)pt:(-?[\d.]+)pt")


def _box(key: str, body: str) -> str:
    return "\\setbox0\\vbox{" + body + "}\\typeout{CVM:" + key + ":\\the\\ht0:\\the\\dp0}\n"


def _items(items: list[str]) -> str:
    return "\\begin{itemize}" + "".join(f"\\item {t}\n" for t in items) + "\\end{itemize}"


@dataclass
class Probes:
    source: str
    master_keys: list[str]  # the master's own entries, as they are today
    overhead_key: dict[int, str]  # entry index -> its header with one dummy bullet
    bullet_key: dict[tuple[int, int, str], str]  # (entry, bullet, use) -> dummy + that bullet
    # ("summary" | "skills", use) -> the box of that wording of the Profil / of the Skills block
    section_key: dict[tuple[str, str], str] = field(default_factory=dict)


def available_uses(b: CvBullet) -> list[str]:
    """The wordings of a bullet the layout may choose from. A refused rewrite is never one."""
    uses = ["original"]
    if b.verification == "verified":
        uses.append("tailored")
    if b.short_verification == "verified" and b.short:
        uses.append("short")
    return uses


def section_uses(section) -> list[str]:
    """The wordings of the Profil / Skills the layout may choose from (never a refused one)."""
    return section.uses()


def _section_boxes(master: MasterCv, sections: Sections | None):
    """(boxes, master keys, section_key) for the Profil and the Skills block, when they may vary."""
    boxes: list[str] = []
    master_keys: list[str] = []
    section_key: dict[tuple[str, str], str] = {}
    src = master.source
    if sections is None:
        return boxes, master_keys, section_key
    s, k = sections.summary, sections.skills
    if s is not None and master.profile is not None:
        boxes.append(_box("msum", src[master.profile.start : master.profile.end]))
        master_keys.append("msum")
        section_key[("summary", "original")] = "msum"
        for use in section_uses(s):
            if use != "original":
                key = f"su{use[0]}"
                boxes.append(_box(key, summary_latex(s, use)))
                section_key[("summary", use)] = key
    if k is not None and master.skillcats and master.skills_span is not None:
        a, b = master.skills_span
        boxes.append(_box("mskl", src[a:b]))
        master_keys.append("mskl")
        section_key[("skills", "original")] = "mskl"
        for use in section_uses(k):
            if use != "original":
                spans = [
                    (c.start - a, c.end - a, skills_latex(master, k, use, i))
                    for i, c in enumerate(master.skillcats)
                ]
                key = f"sk{use[0]}"
                boxes.append(_box(key, replace_spans(src[a:b], spans)))
                section_key[("skills", use)] = key
    return boxes, master_keys, section_key


def build_probes(
    master: MasterCv, entries: list[CvEntry], sections: Sections | None = None
) -> Probes:
    src = master.source
    boxes: list[str] = [_box("d1", _items([DUMMY])), _box("d2", _items([DUMMY, DUMMY]))]
    section_boxes, section_master_keys, section_key = _section_boxes(master, sections)
    boxes.extend(section_boxes)

    master_keys: list[str] = list(section_master_keys)
    for i, call in enumerate(master.experiences):
        boxes.append(_box(f"m{i}", src[call.start : call.end]))
        boxes.append(_box(f"mh{i}", render_experience(call.args[:4], [DUMMY])))
        master_keys.append(f"m{i}")
    for j, call in enumerate(master.projects):
        boxes.append(_box(f"q{j}", src[call.start : call.end]))
        boxes.append(_box(f"qh{j}", render_project(call.args[0], call.args[1], [DUMMY])))
        master_keys.append(f"q{j}")

    overhead_key: dict[int, str] = {}
    bullet_key: dict[tuple[int, int, str], str] = {}
    for ei, e in enumerate(entries):
        if e.kind == "experience" and e.master_index is not None:
            overhead_key[ei] = f"mh{e.master_index}"
        elif e.master_index is not None and e.stack == e.stack_original:
            overhead_key[ei] = f"qh{e.master_index}"
        else:
            name = (
                master.projects[e.master_index].args[0]
                if e.master_index is not None
                else escape(e.title)
            )
            overhead_key[ei] = f"ph{ei}"
            boxes.append(_box(f"ph{ei}", render_project(name, stack_line(e.stack), [DUMMY])))
        for bi, b in enumerate(e.bullets):
            for use in available_uses(b):
                key = f"b{ei}x{bi}{use[0]}"
                bullet_key[(ei, bi, use)] = key
                item = variant_latex(b, use)
                boxes.append(_box(key + "a", _items([DUMMY, item])))  # X last: its depth shows
                boxes.append(_box(key + "c", _items([DUMMY, item, DUMMY])))  # X in the middle

    start = src.find(r"\begin{document}") + len(r"\begin{document}")
    source = src[:start] + "\n" + "".join(boxes) + "\\mbox{}\n\\end{document}\n"
    return Probes(source, master_keys, overhead_key, bullet_key, section_key)


@dataclass
class Heights:
    master_var: float  # what the master's own experiences and projects take today
    overhead: dict[int, float]  # entry index -> height of the entry without its bullets
    cost: dict[tuple[int, int, str], float]  # (entry, bullet, use) -> what that bullet adds
    line_pt: float = 11.0  # what one more one-line bullet adds (its line plus the gap above)
    # ("summary" | "skills", use) -> height of that wording of the Profil / Skills block
    section_cost: dict[tuple[str, str], float] = field(default_factory=dict)

    def entry_height(self, ei: int, bullets: list[tuple[int, str]]) -> float:
        return self.overhead[ei] + sum(self.cost[(ei, bi, use)] for bi, use in bullets)

    def variable(self, entries: list[CvEntry]) -> float | None:
        """The height of the shown experiences and projects, or None if one is unmeasured."""
        total = 0.0
        for ei, e in enumerate(entries):
            shown = [(bi, b.use) for bi, b in enumerate(e.bullets) if b.included]
            if not e.included or not shown:
                continue
            if ei not in self.overhead or any((ei, bi, u) not in self.cost for bi, u in shown):
                return None
            total += self.entry_height(ei, shown)
        return total


def parse_measures(log: str) -> dict[str, tuple[float, float]]:
    """key -> (height, depth) in pt, as TeX printed them."""
    return {k: (float(h), float(d)) for k, h, d in _MEASURE.findall(log)}


def read_heights(probes: Probes, log: str) -> Heights | None:
    """The measured heights, or None when TeX did not report every one (never guess)."""
    raw = parse_measures(log)
    needed = {
        "d1",
        "d2",
        *probes.master_keys,
        *probes.overhead_key.values(),
        *probes.section_key.values(),
    }
    for key in probes.bullet_key.values():
        needed |= {key + "a", key + "c"}
    if not needed <= raw.keys():
        return None
    d1, d2 = raw["d1"][0], raw["d2"][0]
    second_item = d2 - d1  # what an extra one-line item adds: its line plus the gap above it
    cost: dict[tuple[int, int, str], float] = {}
    depth: dict[int, float] = {}
    for (ei, bi, use), key in probes.bullet_key.items():
        # Lines stack by their baselines, so a bullet in the middle adds exactly its lines and the
        # gap above it. The depth of the LAST line (descenders) is added once, at the entry's end.
        cost[(ei, bi, use)] = raw[key + "c"][0] - d2
        depth[ei] = max(depth.get(ei, 0.0), raw[key + "a"][0] - d1 - cost[(ei, bi, use)])
    return Heights(
        master_var=sum(raw[k][0] + raw[k][1] for k in probes.master_keys),
        overhead={
            # header + one dummy item, minus that item counted as a second item; plus the deepest
            # last line any of its bullets could end with (which one is last is not known).
            ei: max(0.0, raw[key][0] - second_item) + depth.get(ei, 0.0)
            for ei, key in probes.overhead_key.items()
        },
        cost=cost,
        line_pt=second_item if second_item > 0 else 11.0,
        section_cost={k: raw[v][0] + raw[v][1] for k, v in probes.section_key.items()},
    )
