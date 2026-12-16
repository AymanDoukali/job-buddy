"""The letter as a Word file, laid out like the user's own model letter.

`base.docx` is that model without its text and without personal metadata: it carries the styles
(Lato 10 pt), the theme and the page setup (A4, narrow margins). Only `word/document.xml` is
written here, paragraph by paragraph, with the spacing, sizes and colours of the model:
name in a ruled box, grey contact lines, right-aligned recipient and date, bold blue subject,
body, closing formula, signature. Plain strings are XML-escaped, so nothing can inject markup.
"""

import io
import zipfile
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

BASE = Path(__file__).parent / "base.docx"
LANG = {"fr": "fr-FR", "en": "en-GB"}
NAVY, GREY, GREY2, INK = "1F3751", "555F69", "5F6975", "2D3741"


@dataclass
class Sheet:
    """Everything printed on the letter."""

    language: str
    name: str  # as the user writes it ("Ayman DOUKALI")
    contact: list[str]  # up to two lines, parts already joined (" |  ")
    recipient: list[str]  # company, unit, city (empty ones left out)
    dateline: str  # "Nancy, le 15/12/2026"
    subject: str  # "Objet : Candidature au poste de ..."
    greeting: str
    paragraphs: list[str]
    closing: str
    signature: str


def _run(
    text: str, lang: str, *, bold=False, color: str | None = None, size: int | None = None
) -> str:
    props = ("<w:b/>" if bold else "") + (f'<w:color w:val="{color}"/>' if color else "")
    props += f'<w:sz w:val="{size}"/>' if size else ""
    props += f'<w:lang w:val="{lang}"/>'
    return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def _para(runs: str, *, before=None, after=None, line240=False, right=False, keep=False) -> str:
    spacing = (f' w:before="{before}"' if before is not None else "") + (
        f' w:after="{after}"' if after is not None else ""
    )
    spacing += ' w:line="240" w:lineRule="auto"' if line240 else ""
    pr = ("<w:keepLines/>" if keep else "") + (f"<w:spacing{spacing}/>" if spacing else "")
    pr += '<w:jc w:val="right"/>' if right else ""
    return f"<w:p><w:pPr>{pr}</w:pPr>{runs}</w:p>"


_NAME_BOX = (
    '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:jc w:val="center"/>'
    '<w:tblLayout w:type="fixed"/><w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" '
    'w:firstColumn="1" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/></w:tblPr>'
    '<w:tblGrid><w:gridCol w:w="3969"/></w:tblGrid><w:tr><w:trPr><w:trHeight w:val="68"/>'
    '<w:jc w:val="center"/></w:trPr><w:tc><w:tcPr><w:tcW w:w="3969" w:type="dxa"/><w:tcBorders>'
    '<w:top w:val="nil"/><w:left w:val="nil"/><w:bottom w:val="single" w:sz="8" w:space="4" '
    'w:color="D8DEE6"/><w:right w:val="nil"/></w:tcBorders><w:tcMar><w:top w:w="0" w:type="dxa"/>'
    '<w:left w:w="0" w:type="dxa"/><w:bottom w:w="100" w:type="dxa"/><w:right w:w="0" '
    'w:type="dxa"/></w:tcMar><w:vAlign w:val="center"/></w:tcPr>{para}</w:tc></w:tr></w:tbl>'
)

_PAGE = (
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="850" w:right="992" '
    'w:bottom="794" w:left="992" w:header="340" w:footer="340" w:gutter="0"/>'
    '<w:cols w:space="720"/><w:docGrid w:linePitch="360"/></w:sectPr>'
)


def body_xml(s: Sheet) -> str:
    lang = LANG.get(s.language, "fr-FR")
    out = [
        _NAME_BOX.replace(
            "{para}",
            _para(
                _run(s.name.upper(), lang, bold=True, color=NAVY, size=32), after=0, line240=True
            ),
        )
    ]
    # The model leaves a gap after its first contact line and none after the second.
    for i, text in enumerate(s.contact[:2]):
        out.append(
            _para(_run(text, lang, color=GREY, size=18), after=160 if i == 0 else 0, line240=True)
        )
    if s.recipient:
        runs = "".join(
            ("<w:r><w:br/></w:r>" if i else "") + _run(t, lang, color=GREY2, size=18)
            for i, t in enumerate(s.recipient)
        )
        out.append(_para(runs, before=120, after=20, line240=True, right=True))
    out.append(_para(_run(s.dateline, lang, color=GREY, size=18), before=40, after=160, right=True))
    out.append(
        _para(
            _run(s.subject, lang, bold=True, color=NAVY, size=21),
            before=100,
            after=160,
            line240=True,
        )
    )
    out.append(_para(_run(s.greeting, lang), after=120, keep=True))
    last = len(s.paragraphs) - 1
    for i, text in enumerate(s.paragraphs):
        out.append(_para(_run(text, lang), after=80 if i == last else 112, keep=True))
    out.append(_para(_run(s.closing, lang), after=80, keep=True))
    out.append(
        _para(_run(s.signature, lang, bold=True, color=NAVY), before=20, after=0, line240=True)
    )
    return "".join(out) + _PAGE


def render(s: Sheet) -> bytes:
    """The .docx bytes: the model's package with this letter as its document."""
    with zipfile.ZipFile(BASE) as base:
        stub = base.read("word/document.xml").decode("utf-8")
        assert "<w:body/>" in stub  # base.docx is rebuilt from the model, never edited by hand
        document = stub.replace("<w:body/>", f"<w:body>{body_xml(s)}</w:body>")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as out:
            for item in base.infolist():
                data = (
                    document.encode("utf-8")
                    if item.filename == "word/document.xml"
                    else base.read(item)
                )
                out.writestr(item.filename, data)
    return buf.getvalue()
