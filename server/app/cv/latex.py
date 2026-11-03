"""Reading the master CV and writing a tailored one WITHOUT touching its layout.

The master is the user's hand-tuned LaTeX file. Tailoring never regenerates it: it finds the
`\\cvexperience` and `\\cvproject` calls, replaces only those, and copies every other byte (the
preamble with all sizes, colours and spacings, the header, education, skills, languages) as it is.
An unchanged entry is re-emitted from its original text, so a tailoring that changes nothing
reproduces the master exactly.

Text that comes from the AI is plain text and goes through `escape` before it enters the file, so
a bullet can never inject a LaTeX command.
"""

import re
from dataclasses import dataclass, field

# -- escaping --------------------------------------------------------------------------------------
_SPECIALS = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}
# Characters the master's font (Latin Modern Sans) lacks or that the master avoids: mapped to what
# it uses instead (its apostrophes and quotes are straight).
_SAFE = {
    "\u2019": "'", "\u2018": "'", "\u201c": '"', "\u201d": '"', "\u00ab": '"', "\u00bb": '"',
    "\u2026": "...", "\u2192": "->", "\u2265": ">=", "\u2264": "<=", "\u00a0": " ",
    "\u202f": " ", "\u2009": " ", "\u2022": "-", "\u00d7": "x",
}  # fmt: skip


def normalize_text(text: str) -> str:
    """Plain text with the typographic characters replaced by the ones the master uses."""
    out = "".join(_SAFE.get(c, c) for c in text)
    return re.sub(r"[ \t]+", " ", out).strip()


def escape(text: str) -> str:
    """Plain text -> LaTeX. "86,7 %" becomes "86,7 \\%", exactly like the master writes it."""
    return "".join(_SPECIALS.get(c, c) for c in normalize_text(text))


_UNESCAPE = [
    (r"\textperiodcentered\ ", "\u00b7 "),
    (r"\textperiodcentered", "\u00b7"),
    (r"\%", "%"),
    (r"\&", "&"),
    (r"\$", "$"),
    (r"\#", "#"),
    (r"\_", "_"),
    (r"\{", "{"),
    (r"\}", "}"),
    ("--", "\u2013"),
    ("~", " "),
    (r"\ ", " "),
]


def unescape(latex: str) -> str:
    """The inverse for the few commands the master's bullets use: LaTeX -> plain text."""
    out = latex
    for a, b in _UNESCAPE:
        out = out.replace(a, b)
    return re.sub(r"\s+", " ", out).strip()


# -- reading macro calls ---------------------------------------------------------------------------
@dataclass
class Call:
    """One `\\macro{a}{b}...` in the source: where it is and its raw arguments."""

    macro: str
    start: int
    end: int
    args: list[str] = field(default_factory=list)


def _line_is_commented(s: str, pos: int) -> bool:
    line_start = s.rfind("\n", 0, pos) + 1
    return re.search(r"(?<!\\)%", s[line_start:pos]) is not None


def _skip_blank(s: str, i: int) -> int:
    while i < len(s):
        if s[i].isspace():
            i += 1
        elif s[i] == "%":
            while i < len(s) and s[i] != "\n":
                i += 1
        else:
            break
    return i


def _read_group(s: str, i: int) -> tuple[str, int] | None:
    """The content of the balanced {...} starting at s[i], and the index after it."""
    if i >= len(s) or s[i] != "{":
        return None
    depth = 0
    j = i
    while j < len(s):
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "%":
            while j < len(s) and s[j] != "\n":
                j += 1
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1 : j], j + 1
        j += 1
    return None


def find_calls(source: str, macro: str, nargs: int, after: int = 0) -> list[Call]:
    """Every real call of `\\macro` with `nargs` arguments after position `after`.

    The macro's own definition (`\\newcommand{\\macro}...`) and commented-out calls are skipped.
    """
    calls: list[Call] = []
    for m in re.finditer(rf"\\{macro}(?![A-Za-z])", source[after:]):
        start = after + m.start()
        if _line_is_commented(source, start):
            continue
        i = after + m.end()
        args: list[str] = []
        for _ in range(nargs):
            i = _skip_blank(source, i)
            group = _read_group(source, i)
            if group is None:
                break
            arg, i = group
            args.append(arg)
        if len(args) == nargs:
            calls.append(Call(macro, start, i, args))
    return calls


def split_items(raw: str) -> list[str]:
    """The `\\item` texts of an itemize body, in order, as raw LaTeX."""
    parts = re.split(r"(?<!\\)\\item(?![A-Za-z])", raw)
    return [p.strip() for p in parts[1:] if p.strip()]


# -- the master -----------------------------------------------------------------------------------
@dataclass
class MasterCv:
    source: str
    experiences: list[Call]
    projects: list[Call]
    photo_file: str | None  # file named by \cvphotofile, if the photo is switched on
    photo_on: bool
    profile: Call | None = None  # the \cvprofile{...} summary, if the master has one
    skillcats: list[Call] = field(default_factory=list)  # its \cvskillcat{label}{items} columns
    skills_span: tuple[int, int] | None = None  # the whole skills block (columns included)

    @property
    def n_pages_hint(self) -> int:  # the master is one page; compile measures the truth
        return 1


def parse_master(source: str) -> MasterCv:
    body_start = source.find(r"\begin{document}")
    if body_start < 0:
        raise ValueError("No \\begin{document} in the master CV")
    photo_file = None
    m = re.search(r"\\newcommand\{\\cvphotofile\}\{([^}]*)\}", source)
    if m:
        photo_file = m.group(1).strip()
    photo_on = bool(re.search(r"^\s*\\cvphototrue", source, re.M)) and not re.search(
        r"^\s*\\cvphotofalse", source, re.M
    )
    profiles = find_calls(source, "cvprofile", 1, body_start)
    skillcats = find_calls(source, "cvskillcat", 2, body_start)
    return MasterCv(
        source=source,
        experiences=find_calls(source, "cvexperience", 5, body_start),
        projects=find_calls(source, "cvproject", 3, body_start),
        photo_file=photo_file,
        photo_on=photo_on,
        profile=profiles[0] if profiles else None,
        skillcats=skillcats,
        skills_span=_skills_span(source, skillcats),
    )


def _skills_span(source: str, cats: list[Call]) -> tuple[int, int] | None:
    """The skills block: from the `\\noindent` that opens the first column to the end of the last
    column's minipage. None when the columns are not laid out as minipages (then only the column
    texts can be replaced, and the block's height is not measured)."""
    if not cats:
        return None
    start = source.rfind("\\noindent", 0, cats[0].start)
    if start < 0 or source.count("\\cvsection", start, cats[0].start):
        return None
    close = source.find("\\end{minipage}", cats[-1].end)
    if close < 0:
        return None
    return start, close + len("\\end{minipage}")


_DATES = re.compile(r"(\d{2})/(\d{4})\s*(?:--|\u2013|-)\s*(?:(\d{2})/(\d{4})|\S+)")


def parse_dates(raw: str) -> tuple[str, str | None] | None:
    """ "09/2026 -- 02/2027" -> ("2026-09", "2027-02"); an open end ("Présent") -> end None."""
    m = _DATES.search(raw)
    if not m:
        return None
    end = f"{m.group(4)}-{m.group(3)}" if m.group(3) else None
    return f"{m.group(2)}-{m.group(1)}", end


# -- writing entries (same shape as the master's own) ----------------------------------------------
def _items_block(items: list[str]) -> str:
    return "    {\n" + "".join(f"        \\item {t}\n" for t in items) + "    }"


def render_experience(header: list[str], items: list[str]) -> str:
    """`header` = the master's own dates, title, company and place arguments, kept as they are."""
    dates, title, company, place = header
    return (
        "\\cvexperience\n"
        f"    {{{dates}}}\n    {{{title}}}\n    {{{company}}}\n    {{{place}}}\n"
        + _items_block(items)
    )


def render_project(name: str, stack: str, items: list[str]) -> str:
    return f"\\cvproject\n    {{{name}}}\n    {{{stack}}}\n" + _items_block(items)


def stack_line(tokens: list[str]) -> str:
    """Technology names as the master prints them: separated by a middle dot."""
    return r" \textperiodcentered\ ".join(escape(t) for t in tokens)


def render_profile(text: str) -> str:
    return f"\\cvprofile{{{escape(text)}}}"


def render_skillcat(label: str, items: list[str]) -> str:
    return f"\\cvskillcat{{{escape(label)}}}{{{stack_line(items)}}}"


def replace_spans(source: str, spans: list[tuple[int, int, str]]) -> str:
    """Replace several non-overlapping `(start, end, text)` spans of `source` at once."""
    out = source
    for start, end, text in sorted(spans, key=lambda s: s[0], reverse=True):
        out = out[:start] + text + out[end:]
    return out


BLANK_LINE = "\n\n"  # what the master puts between two entries


def run_span(source: str, calls: list[Call], blocks: list[str]) -> tuple[int, int, str]:
    """The span (start, end, new text) that replaces the run of consecutive entries `calls`.

    Only the text from the first call to the end of the last one changes. When the number of
    blocks is unchanged, the original text between entries is kept too, so writing back each
    entry's own original text reproduces the source exactly.
    """
    gaps = [source[a.end : b.start] for a, b in zip(calls, calls[1:], strict=False)]
    default_gap = gaps[0] if gaps else BLANK_LINE
    if len(blocks) == len(calls):
        joined = "".join(b + (gaps[i] if i < len(gaps) else "") for i, b in enumerate(blocks))
    else:
        joined = default_gap.join(blocks)
    return calls[0].start, calls[-1].end, joined


def replace_run(source: str, calls: list[Call], blocks: list[str]) -> str:
    """Replace the run of consecutive entries `calls` by `blocks` (the new texts, in order)."""
    if not calls:
        return source
    return replace_spans(source, [run_span(source, calls, blocks)])
