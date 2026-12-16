"""The letter as a Word file, laid out like the user's own model letter.

`base.docx` is that model without its text and without personal data: it carries the styles
(Lato 10 pt, the Hyperlink style), the theme and the page setup (A4, narrow margins). Only
`word/document.xml` is written here, paragraph by paragraph, with the spacing, indents and colours
of the model: bold sender lines at the left (name, LinkedIn link, city, phone, email), the
recipient block and the date indented to the right, the subject in bold blue, the body, the closing
formula and the signature. Text is XML-escaped, so nothing can inject markup.
"""

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

BASE = Path(__file__).parent / "base.docx"
LANG = {"fr": "fr-FR", "en": "en-GB"}
NAVY = "1F3751"
RIGHT_BLOCK = 6900  # left indent (twips) of the recipient block and of the date
LINK_ID = "rIdLetterLink"
HYPERLINK = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink"


@dataclass
class Sheet:
    """Everything printed on the letter."""

    language: str
    name: str  # as the user writes it ("Ayman DOUKALI")
    link: str  # LinkedIn URL, "" for none
    contact: list[str]  # city, phone, email: one line each, empty ones left out
    recipient: list[str]  # company, unit, city (empty ones left out)
    dateline: str  # "Nancy, le 15 décembre 2026"
    subject: str  # "Objet : Candidature au poste de ..."
    greeting: str
    paragraphs: list[str]
    closing: str
    signature: str


def _run(
    text: str, lang: str, *, bold=False, color: str | None = None, size: int | None = None
) -> str:
    props = "<w:b/><w:bCs/>" if bold else ""
    props += f'<w:color w:val="{color}"/>' if color else ""
    props += f'<w:sz w:val="{size}"/>' if size else ""
    props += f'<w:lang w:val="{lang}"/>'
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _para(runs: str, *, before=None, after=None, line240=False, indent=None, keep="") -> str:
    spacing = (f' w:before="{before}"' if before is not None else "") + (
        f' w:after="{after}"' if after is not None else ""
    )
    spacing += ' w:line="240" w:lineRule="auto"' if line240 else ""
    pr = keep + (f"<w:spacing{spacing}/>" if spacing else "")
    pr += f'<w:ind w:left="{indent}"/>' if indent else ""
    return f"<w:p><w:pPr>{pr}</w:pPr>{runs}</w:p>"


def _lines(
    texts: list[str], lang: str, *, first_before: int | None, indent: int | None
) -> list[str]:
    """Bold one-line paragraphs glued together (the model keeps them on the same page)."""
    return [
        _para(
            _run(t, lang, bold=True),
            before=first_before if i == 0 else None,
            after=0,
            line240=True,
            indent=indent,
            keep="<w:keepNext/>",
        )
        for i, t in enumerate(texts)
    ]


_PAGE = (
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="850" w:right="992" '
    'w:bottom="794" w:left="992" w:header="340" w:footer="340" w:gutter="0"/>'
    '<w:cols w:space="720"/><w:docGrid w:linePitch="360"/></w:sectPr>'
)


def body_xml(s: Sheet) -> str:
    lang = LANG.get(s.language, "fr-FR")
    out = _lines([s.name.upper()], lang, first_before=None, indent=None)
    if s.link:
        link = (
            f'<w:hyperlink r:id="{LINK_ID}" w:history="1"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/>'
            f'<w:b/><w:bCs/><w:lang w:val="{lang}"/></w:rPr>'
            f'<w:t xml:space="preserve">{escape(s.link)}</w:t></w:r></w:hyperlink>'
        )
        out.append(_para(link, after=0, line240=True, keep="<w:keepNext/>"))
    out += _lines(s.contact, lang, first_before=None, indent=None)
    out += _lines(s.recipient, lang, first_before=360, indent=RIGHT_BLOCK)
    out.append(
        _para(_run(s.dateline, lang), before=240, after=240, line240=True, indent=RIGHT_BLOCK)
    )
    out.append(
        _para(
            _run(s.subject, lang, bold=True, color=NAVY, size=21),
            before=100,
            after=160,
            line240=True,
        )
    )
    out.append(_para(_run(s.greeting, lang), after=120, keep="<w:keepLines/>"))
    last = len(s.paragraphs) - 1
    for i, text in enumerate(s.paragraphs):
        after = 80 if i == last else 112
        out.append(_para(_run(text, lang), after=after, keep="<w:keepLines/>"))
    out.append(_para(_run(s.closing, lang), after=80, keep="<w:keepLines/>"))
    signature = _run(s.signature, lang, bold=True, color=NAVY)
    out.append(_para(signature, before=20, after=0, line240=True))
    return "".join(out) + _PAGE


def render(s: Sheet) -> bytes:
    """The .docx bytes: the model's package with this letter as its document."""
    with zipfile.ZipFile(BASE) as base:
        stub = base.read("word/document.xml").decode("utf-8")
        assert "<w:body/>" in stub  # base.docx is rebuilt from the model, never edited by hand
        document = stub.replace("<w:body/>", f"<w:body>{body_xml(s)}</w:body>")
        rels = base.read("word/_rels/document.xml.rels").decode("utf-8")
        if s.link:
            target = quoteattr(s.link)
            attrs = f'Id="{LINK_ID}" Type="{HYPERLINK}" Target={target} TargetMode="External"'
            rel = f"<Relationship {attrs}/>"
            rels = rels.replace("</Relationships>", rel + "</Relationships>")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for item in base.infolist():
                if item.filename == "word/document.xml":
                    data = document.encode("utf-8")
                elif item.filename == "word/_rels/document.xml.rels":
                    data = rels.encode("utf-8")
                else:
                    data = base.read(item)
                out.writestr(item.filename, data)
    return buf.getvalue()
