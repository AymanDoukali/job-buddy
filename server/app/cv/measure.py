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
from dataclasses import dataclass

from app.cv.build import variant_latex
from app.cv.latex import MasterCv, escape, render_experience, render_project, stack_line
from app.cv.schemas import CvBullet, CvEntry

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


def available_uses(b: CvBullet) -> list[str]:
    """The wordings of a bullet the layout may choose from. A refused rewrite is never one."""
    uses = ["original"]
    if b.verification == "verified":
        uses.append("tailored")
    if b.short_verification == "verified" and b.short:
        uses.append("short")
    return uses


def build_probes(master: MasterCv, entries: list[CvEntry]) -> Probes:
    src = master.source
    boxes: list[str] = [_box("d1", _items([DUMMY])), _box("d2", _items([DUMMY, DUMMY]))]

    master_keys: list[str] = []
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
    return Probes(source, master_keys, overhead_key, bullet_key)


@dataclass
class Heights:
    master_var: float  # what the master's own experiences and projects take today
    overhead: dict[int, float]  # entry index -> height of the entry without its bullets
    cost: dict[tuple[int, int, str], float]  # (entry, bullet, use) -> what that bullet adds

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
    needed = {"d1", "d2", *probes.master_keys, *probes.overhead_key.values()}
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
    )
