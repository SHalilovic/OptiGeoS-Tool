# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The report as a Word document (batch T3): rendered from the same HTML as the PDF.

The finished HTML of a report (``report_document.build_html``) is the one document model.
:func:`write_docx` reads it with lxml and walks its body in order; every element of the
report's fixed vocabulary has its Word equivalent:

- A4 section with the margins of :mod:`gui.core.report_layout`, the report font (Segoe UI
  10.5 pt), heading styles, captions, and a running footer: the footer text of the HTML
  (``<meta name="ogs-footer">``) left, "Seite n von N" / "Page n of N"
  (``<meta name="ogs-page-format">``, %1 / %2 as PAGE / NUMPAGES fields) right;
- the title block (``div.titlebar``: company, title, line below), headings h2–h4 (the
  annexes start on a new page), paragraphs with bold, italic, line breaks and the status
  spans, lists, the end footer;
- tables with their fitted column widths and font size (``report_layout.fit_tables``:
  ``colgroup`` percentages, ``data-fit``), header rows repeated on each page, zebra rows,
  the recommended variant (row or column) shaded and bold, group rows of a system
  (``tr.group > th[colspan]``, one merged shaded cell), the title and release tables;
- the charts and photos (the embedded PNG/JPEG at their width in mm) with their captions;
- the note and the validity box (with a system's line ``p.vsys``) as one-cell boxes.

An element outside the vocabulary becomes a plain paragraph, so no content is lost.  Word
sets its own page breaks.  :func:`html_blocks` and :func:`docx_blocks` give the ordered
content of both files (headings, tables with every cell, figures, captions, boxes, texts;
white space removed) for the parity check: they are equal for a document written here.
"""

from __future__ import annotations

import base64
import io
import re

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor
from lxml import html as lxml_html

from gui.core import report_lang, report_layout

#: the mark of a note / validity box (``w:tblDescription``, read by :func:`docx_blocks`)
BOX_MARK = "ogs-box"

FONT = "Segoe UI"
INK, MUTED, LINE, HEAD, ROW = "1A1D21", "5C6672", "C9D0D9", "F0F2F5", "FAFBFC"
PASS, FAIL, NA, TODO = "2E7D32", "C62828", "8A93A0", "B26A00"
NOTE_BG, NOTE_EDGE, RECOMMENDED = "FFF8E1", "E6A700", "EEF4E2"
VALIDITY_BG, VALIDITY_EDGE = "F3F6EC", "3E6313"
#: the language tags of Word's spelling and hyphenation
_WORD_LANG = {"de": "de-DE", "en": "en-GB"}
_TEXT_MM = report_layout.TEXT_WIDTH_MM
_PHOTO_MAX_H_MM = 120.0  # report.css: figure.photo img max-height
_SOFT_HYPHEN = "­"
_BLOCK_TAGS = {"div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "table", "figure", "ul", "ol",
               "footer", "header", "section", "article", "main", "aside", "nav", "blockquote",
               "pre", "li", "dl"}

# the order of the children of the WordprocessingML property elements (ECMA-376)
_SEQUENCES = {
    "w:tblPr": ("w:tblStyle", "w:tblpPr", "w:tblOverlap", "w:bidiVisual", "w:tblStyleRowBandSize",
                "w:tblStyleColBandSize", "w:tblW", "w:jc", "w:tblCellSpacing", "w:tblInd",
                "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook", "w:tblCaption",
                "w:tblDescription", "w:tblPrChange"),
    "w:tcPr": ("w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders", "w:shd",
               "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark",
               "w:headers", "w:cellIns", "w:cellDel", "w:cellMerge", "w:tcPrChange"),
    "w:trPr": ("w:cnfStyle", "w:divId", "w:gridBefore", "w:gridAfter", "w:wBefore", "w:wAfter",
               "w:cantSplit", "w:trHeight", "w:tblHeader", "w:tblCellSpacing", "w:jc", "w:hidden",
               "w:ins", "w:del", "w:trPrChange"),
    "w:pPr": ("w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr",
              "w:widowControl", "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs",
              "w:suppressAutoHyphens", "w:kinsoku", "w:wordWrap", "w:overflowPunct",
              "w:topLinePunct", "w:autoSpaceDE", "w:autoSpaceDN", "w:bidi", "w:adjustRightInd",
              "w:snapToGrid", "w:spacing", "w:ind", "w:contextualSpacing", "w:mirrorIndents",
              "w:suppressOverlap", "w:jc", "w:textDirection", "w:textAlignment",
              "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr", "w:sectPr",
              "w:pPrChange"),
    "w:rPr": ("w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps",
              "w:strike", "w:dstrike", "w:outline", "w:shadow", "w:emboss", "w:imprint",
              "w:noProof", "w:snapToGrid", "w:vanish", "w:webHidden", "w:color", "w:spacing",
              "w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect",
              "w:bdr", "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang",
              "w:eastAsianLayout", "w:specVanish", "w:oMath"),
}
_ORDER = {qn(parent): [qn(tag) for tag in tags] for parent, tags in _SEQUENCES.items()}


# ---------------------------------------------------------------------------
# XML helpers
# ---------------------------------------------------------------------------
def _child(parent, tag, **attrs):
    """The child ``tag`` of ``parent`` (created in its schema position when missing) with
    ``attrs`` set."""
    name = qn(tag)
    element = parent.find(name)
    if element is None:
        element = OxmlElement(tag)
        order = _ORDER.get(parent.tag)
        placed = False
        if order and name in order:
            rank = order.index(name)
            for sibling in parent:
                if sibling.tag in order and order.index(sibling.tag) > rank:
                    sibling.addprevious(element)
                    placed = True
                    break
        if not placed:
            parent.append(element)
    for key, value in attrs.items():
        element.set(qn(key), str(value))
    return element


def _shade(props, fill) -> None:
    _child(props, "w:shd", **{"w:val": "clear", "w:color": "auto", "w:fill": fill})


def _borders(props, tag, sides) -> None:
    """``sides``: ``(side, size in eighths of a point, colour)`` in schema order."""
    box = _child(props, tag)
    for side, size, color in sides:
        _child(box, f"w:{side}",
               **{"w:val": "single", "w:sz": size, "w:space": 0, "w:color": color})


def _twips(mm) -> int:
    return int(round(float(mm) / 25.4 * 1440))


def _rgb(hexcolor) -> RGBColor:
    return RGBColor.from_string(hexcolor)


def _run_props(run_element, *, size=None, color=None, bold=False) -> None:
    """Font, size and colour of a raw ``w:r`` (a field's result)."""
    props = _child(run_element, "w:rPr")
    _child(props, "w:rFonts", **{"w:ascii": FONT, "w:hAnsi": FONT, "w:cs": FONT})
    if bold:
        _child(props, "w:b")
    if color:
        _child(props, "w:color", **{"w:val": color})
    if size:
        _child(props, "w:sz", **{"w:val": int(round(size * 2))})


def _field(paragraph, code, *, size=None, color=None) -> None:
    """A simple field (``w:fldSimple``, e.g. PAGE or NUMPAGES) at the end of ``paragraph``."""
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), f" {code} ")
    run = OxmlElement("w:r")
    _run_props(run, size=size, color=color)
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    field.append(run)
    paragraph._p.append(field)  # pylint: disable=protected-access  # python-docx has no field API


def _classes(element) -> set:
    return set((element.get("class") or "").split())


def _tag(element) -> str:
    return element.tag.lower() if isinstance(element.tag, str) else ""


# ---------------------------------------------------------------------------
# the document
# ---------------------------------------------------------------------------
def _setup(doc, *, lang, footer_left, page_format) -> None:
    section = doc.sections[0]
    section.page_width, section.page_height = (Mm(v) for v in report_layout.PAGE_SIZE_MM)
    top, right, bottom, left = report_layout.PAGE_MARGINS_MM
    section.top_margin, section.right_margin = Mm(top), Mm(right)
    section.bottom_margin, section.left_margin = Mm(bottom), Mm(left)
    section.footer_distance = Mm(9)
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name, normal.font.size = FONT, Pt(10.5)
    normal.font.color.rgb = _rgb(INK)
    props = normal.element.get_or_add_rPr()
    _child(props, "w:rFonts",
           **{"w:ascii": FONT, "w:hAnsi": FONT, "w:eastAsia": FONT, "w:cs": FONT})
    word_lang = _WORD_LANG.get(lang, "de-DE")
    _child(props, "w:lang", **{"w:val": word_lang, "w:eastAsia": word_lang, "w:bidi": word_lang})
    normal.paragraph_format.space_after = Mm(2)
    normal.paragraph_format.line_spacing = 1.2
    for name, size, before in (("Title", 20, 0), ("Heading 1", 13, 7), ("Heading 2", 11, 4),
                               ("Heading 3", 10.5, 3)):
        style = styles[name]
        style.font.name, style.font.size, style.font.bold = FONT, Pt(size), True
        style.font.italic = False
        style.font.color.rgb = _rgb(INK)
        _child(style.element.get_or_add_rPr(), "w:rFonts",
               **{"w:ascii": FONT, "w:hAnsi": FONT, "w:eastAsia": FONT, "w:cs": FONT})
        style.paragraph_format.space_before = Mm(before)
        style.paragraph_format.space_after = Mm(2)
        style.paragraph_format.keep_with_next = True
    _borders(styles["Heading 1"].element.get_or_add_pPr(), "w:pBdr", [("bottom", 4, LINE)])
    title_props = styles["Title"].element.get_or_add_pPr()
    old = title_props.find(qn("w:pBdr"))
    if old is not None:
        title_props.remove(old)
    caption = styles["Caption"]
    caption.font.name, caption.font.size = FONT, Pt(8.5)
    caption.font.italic, caption.font.bold = False, False
    caption.font.color.rgb = _rgb(MUTED)
    caption.paragraph_format.space_before, caption.paragraph_format.space_after = Mm(1.5), Mm(1)
    # the running footer: the footer text left, "Seite n von N" right
    footer_style = styles["Footer"]
    footer_style.paragraph_format.tab_stops.clear_all()
    footer = section.footer.paragraphs[0]
    footer.style = footer_style
    footer.paragraph_format.tab_stops.add_tab_stop(Mm(_TEXT_MM), WD_TAB_ALIGNMENT.RIGHT)
    before, _, rest = page_format.partition("%1")
    middle, _, after = rest.partition("%2")
    for text in (footer_left + "\t", before):
        footer.add_run(text)
    _field(footer, "PAGE", size=8, color=MUTED)
    footer.add_run(middle)
    _field(footer, "NUMPAGES", size=8, color=MUTED)
    footer.add_run(after)
    for run in footer.runs:
        run.font.size, run.font.name = Pt(8), FONT
        run.font.color.rgb = _rgb(MUTED)


# ---------------------------------------------------------------------------
# inline text
# ---------------------------------------------------------------------------
#: span classes: (colour, bold, italic)
_SPAN_STYLES = {"pass": (PASS, True, False), "fail": (FAIL, True, False), "na": (NA, False, False),
                "todo": (TODO, False, True), "muted": (MUTED, False, True)}


def _squash(text):
    return re.sub(r"[ \t\r\n]+", " ", text).replace(_SOFT_HYPHEN, "") if text else text


def _inline(paragraph, element, *, bold=False, italic=False, color=None, size=None, script=None):
    """The text of ``element`` (its children inline) as runs of ``paragraph``."""

    def add(text, b, i, c, s):
        if not text:
            return
        run = paragraph.add_run(text)
        run.bold = True if b else None
        run.italic = True if i else None
        if c:
            run.font.color.rgb = _rgb(c)
        if size:
            run.font.size = Pt(size)
        if s == "sub":
            run.font.subscript = True
        elif s == "sup":
            run.font.superscript = True

    add(_squash(element.text), bold, italic, color, script)
    for child in element:
        tag = _tag(child)
        b, i, c, s = bold, italic, color, script
        if tag in ("b", "strong", "th"):
            b = True
        elif tag in ("i", "em"):
            i = True
        elif tag in ("sub", "sup"):
            s = tag
        elif tag == "span":
            for cls in _classes(child):
                if cls in _SPAN_STYLES:
                    c, span_bold, span_italic = _SPAN_STYLES[cls]
                    b, i = b or span_bold, i or span_italic
        if tag == "br":
            paragraph.add_run().add_break()
        elif tag:
            _inline(paragraph, child, bold=b, italic=i, color=c, size=size, script=s)
        add(_squash(child.tail), bold, italic, color, script)


def _trim(paragraph) -> None:
    runs = paragraph.runs
    if runs and runs[0].text:
        runs[0].text = runs[0].text.lstrip()
    if runs and runs[-1].text:
        runs[-1].text = runs[-1].text.rstrip()


def _paragraph(container, element, style=None, **kwargs):
    paragraph = container.add_paragraph(style=style)
    _inline(paragraph, element, **kwargs)
    _trim(paragraph)
    return paragraph


def _text_paragraph(container, text):
    """A plain paragraph of loose text (the tail of a block, text directly in a container)."""
    text = _squash(text or "").strip()
    if text:
        container.add_paragraph(text)


# ---------------------------------------------------------------------------
# tables
# ---------------------------------------------------------------------------
def _table_rows(element) -> list:
    """``(in thead, tr)`` of a table in order."""
    rows = []
    for child in element:
        tag = _tag(child)
        if tag == "tr":
            rows.append((False, child))
        elif tag in ("thead", "tbody", "tfoot"):
            rows.extend((tag == "thead", tr) for tr in child if _tag(tr) == "tr")
    return rows


def _cells(tr) -> list:
    return [cell for cell in tr if _tag(cell) in ("td", "th")]


def _span(cell) -> int:
    try:
        return max(1, int(cell.get("colspan") or 1))
    except ValueError:
        return 1


def _widths(element, n) -> list:
    """The column widths [mm] of a table: its colgroup percentages of the text width, else
    equal columns."""
    pct = []
    for col in element.iter("col"):
        match = re.search(r"width\s*:\s*([\d.]+)\s*%", col.get("style") or "")
        if match:
            pct.append(float(match.group(1)))
    if len(pct) == n and sum(pct) > 0:
        scale = 100.0 / sum(pct) if sum(pct) > 100.5 else 1.0
        return [_TEXT_MM * p * scale / 100.0 for p in pct]
    return [_TEXT_MM / n] * n


def _font_size(element) -> float:
    fit = element.get("data-fit")
    try:
        if fit:
            return float(fit)
    except ValueError:
        pass
    match = re.search(r"font-size\s*:\s*([\d.]+)\s*pt", element.get("style") or "")
    return float(match.group(1)) if match else report_layout.FONT_STEPS[0][0]


def _spacer(doc) -> None:
    """The small gap after a table or a box (2 pt)."""
    gap = doc.add_paragraph()
    gap.paragraph_format.space_before = Pt(0)
    gap.paragraph_format.space_after = Pt(0)
    gap.paragraph_format.line_spacing = Pt(2)


def _table(doc, element) -> None:
    rows = _table_rows(element)
    if not rows:
        return
    n = max(sum(_span(cell) for cell in _cells(tr)) for _head, tr in rows)
    if n == 0:
        return
    widths = _widths(element, n)
    size = _font_size(element)
    kind = _classes(element)
    compact = "compact" in kind
    table = doc.add_table(rows=len(rows), cols=n)
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.autofit = False
    props = table._tbl.tblPr  # pylint: disable=protected-access  # python-docx table XML
    _child(props, "w:tblW", **{"w:w": _twips(sum(widths)), "w:type": "dxa"})
    _borders(props, "w:tblBorders", [(side, 4, LINE) for side in
                                     ("top", "left", "bottom", "right", "insideH", "insideV")])
    _child(props, "w:tblLayout", **{"w:type": "fixed"})
    margins = _child(props, "w:tblCellMar")
    vertical, horizontal = (1.0, 1.2) if compact else (1.4, 2.0)
    for side, value in (("top", vertical), ("left", horizontal), ("bottom", vertical),
                        ("right", horizontal)):
        _child(margins, f"w:{side}", **{"w:w": _twips(value), "w:type": "dxa"})
    grid = table._tbl.tblGrid  # pylint: disable=protected-access
    for column, width in zip(grid.gridCol_lst, widths):
        column.w = Mm(width)
    keep = "keep" in kind
    body = 0
    for r, (is_head, tr) in enumerate(rows):
        row = table.rows[r]
        row_props = row._tr.get_or_add_trPr()  # pylint: disable=protected-access
        _child(row_props, "w:cantSplit")
        if is_head:
            _child(row_props, "w:tblHeader")
        else:
            body += 1
        if "release" in kind:
            row.height = Mm(7)
        row_classes = _classes(tr)
        group = "group" in row_classes
        sources = _cells(tr)
        cells = list(row.cells)
        column = 0
        for source in sources:
            if column >= n:
                break
            span = min(_span(source), n - column)
            cell = cells[column]
            if span > 1:
                cell = cell.merge(cells[column + span - 1])
            cell.width = Mm(sum(widths[column:column + span]))
            recommended = "recommended" in row_classes or "recommended" in _classes(source)
            bold = (is_head or _tag(source) == "th" or recommended or group
                    or ("titletable" in kind and _tag(source) == "td")
                    or ("release" in kind and column == 0))
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.space_after = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.1
            if keep and r < len(rows) - 1:
                paragraph.paragraph_format.keep_with_next = True
            _inline(paragraph, source, bold=bold, size=size)
            _trim(paragraph)
            cell_props = cell._tc.get_or_add_tcPr()  # pylint: disable=protected-access
            if recommended:  # report.css: the recommended colour wins (!important)
                _shade(cell_props, RECOMMENDED)
            elif is_head or group:
                _shade(cell_props, HEAD)
            elif body % 2 == 0:
                _shade(cell_props, ROW)
            column += span
    _spacer(doc)


def _box(doc, element, kind) -> None:
    """A note or the validity box: a one-cell table in its colours (marked for the check)."""
    table = doc.add_table(rows=1, cols=1)
    table.autofit = False
    props = table._tbl.tblPr  # pylint: disable=protected-access
    _child(props, "w:tblW", **{"w:w": _twips(_TEXT_MM), "w:type": "dxa"})
    edge, fill = (NOTE_EDGE, NOTE_BG) if kind == "note" else (VALIDITY_EDGE, VALIDITY_BG)
    if kind == "note":
        sides = [("left", 24, edge)]
    else:
        sides = [("top", 6, edge), ("left", 24, edge), ("bottom", 6, edge), ("right", 6, edge)]
    _borders(props, "w:tblBorders", sides)
    margins = _child(props, "w:tblCellMar")
    for side, value in (("top", 2.0), ("left", 3.0), ("bottom", 1.5), ("right", 3.0)):
        _child(margins, f"w:{side}", **{"w:w": _twips(value), "w:type": "dxa"})
    _child(props, "w:tblDescription", **{"w:val": f"{BOX_MARK}:{kind}"})
    (table._tbl.tblGrid.gridCol_lst[0]).w = Mm(_TEXT_MM)  # pylint: disable=protected-access
    cell = table.rows[0].cells[0]
    cell.width = Mm(_TEXT_MM)
    _shade(cell._tc.get_or_add_tcPr(), fill)  # pylint: disable=protected-access
    first = cell.paragraphs[0]
    if kind == "note":
        _inline(first, element, size=9.5)
        _trim(first)
    else:
        used = False
        if element.text and element.text.strip():
            _inline_text(first, element.text)
            used = True
        for child in element:
            tag, classes = _tag(child), _classes(child)
            if tag == "div" and "vtitle" in classes and not used:
                _inline(first, child, bold=True)
                _trim(first)
                used = True
            elif tag in ("ul", "ol"):
                for item in child:
                    if _tag(item) == "li":
                        _paragraph(cell, item, style="List Bullet")
            elif tag:
                bold = "vtitle" in classes or "vsys" in classes
                _paragraph(cell, child, bold=bold)
            _text_paragraph(cell, child.tail)
    _spacer(doc)


def _inline_text(paragraph, text) -> None:
    text = _squash(text).strip()
    if text:
        paragraph.add_run(text)


# ---------------------------------------------------------------------------
# figures
# ---------------------------------------------------------------------------
def _image_blob(src):
    """``(bytes, pixel width, pixel height)`` of a data URI that Word can show (PNG / JPEG
    as they are, another format converted to PNG by Qt); None when it cannot be read."""
    if not src.startswith("data:") or "," not in src:
        return None
    try:
        blob = base64.b64decode(src.split(",", 1)[1])
    except (ValueError, TypeError):
        return None
    from docx.image.image import Image as DocxImage  # deferred: only for a figure

    try:
        info = DocxImage.from_blob(blob)
        return blob, info.px_width, info.px_height
    except Exception:  # pylint: disable=broad-exception-caught  # an image type Word lacks
        pass
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtGui import QImage
    except ImportError:
        return None
    image = QImage.fromData(QByteArray(blob))
    if image.isNull():
        return None
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data()), image.width(), image.height()


def _figure(doc, element) -> None:
    image = next((child for child in element.iter("img")), None)
    caption = next((child for child in element.iter("div") if "cap" in _classes(child)), None)
    if image is not None:
        found = _image_blob(image.get("src") or "")
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.keep_with_next = caption is not None
        if found is None:
            paragraph.add_run(image.get("alt") or "[–]")
        else:
            blob, px_w, px_h = found
            match = re.search(r"width\s*:\s*([\d.]+)\s*mm", image.get("style") or "")
            if match:
                width = min(float(match.group(1)), _TEXT_MM)
            else:  # a photo: at most the text width and 120 mm high (report.css)
                aspect = px_h / max(px_w, 1)
                width = min(_TEXT_MM, _PHOTO_MAX_H_MM / aspect if aspect > 0 else _TEXT_MM)
            paragraph.add_run().add_picture(io.BytesIO(blob), width=Mm(width))
    if caption is not None:
        captioned = _paragraph(doc, caption, style="Caption")
        captioned.alignment = WD_ALIGN_PARAGRAPH.CENTER


# ---------------------------------------------------------------------------
# the walk
# ---------------------------------------------------------------------------
def _is_container(element) -> bool:
    """An element outside the vocabulary that holds blocks (else it is one paragraph)."""
    return any(_tag(child) in _BLOCK_TAGS for child in element)


def _block(doc, element) -> None:
    tag, classes = _tag(element), _classes(element)
    if not tag:
        return
    if tag == "div" and "titlebar" in classes:
        _container(doc, element)
    elif tag == "div" and "company" in classes:
        _paragraph(doc, element, bold=True, size=11)
    elif tag == "h1":
        _paragraph(doc, element, style="Title")
    elif tag == "div" and "sub" in classes:
        _paragraph(doc, element, color=MUTED, size=10)
    elif tag in ("h2", "h3", "h4"):
        style = {"h2": "Heading 1", "h3": "Heading 2", "h4": "Heading 3"}[tag]
        paragraph = _paragraph(doc, element, style=style)
        if "annex-start" in classes:
            paragraph.paragraph_format.page_break_before = True
    elif tag == "div" and "tcap" in classes:
        paragraph = _paragraph(doc, element, style="Caption")
        paragraph.paragraph_format.keep_with_next = True
    elif tag == "table":
        _table(doc, element)
    elif tag == "figure":
        _figure(doc, element)
    elif tag == "div" and "note" in classes:
        _box(doc, element, "note")
    elif tag == "div" and "validity" in classes:
        _box(doc, element, "validity")
    elif tag in ("ul", "ol"):
        small = "notes" in classes
        style = "List Number" if tag == "ol" else "List Bullet"
        for item in element:
            if _tag(item) == "li":
                _paragraph(doc, item, style=style, color=MUTED if small else None,
                           size=9.5 if small else None)
            _text_paragraph(doc, item.tail)
    elif tag == "p":
        color, italic = None, False
        if "todo" in classes:
            color, italic = TODO, True
        elif "muted" in classes:
            color, italic = MUTED, True
        paragraph = _paragraph(doc, element, color=color, italic=italic)
        if "keep-next" in classes:
            paragraph.paragraph_format.keep_with_next = True
    elif tag == "footer":
        paragraph = _paragraph(doc, element, color=MUTED, size=8.5)
        props = paragraph._p.get_or_add_pPr()  # pylint: disable=protected-access
        _borders(props, "w:pBdr", [("top", 4, LINE)])
    elif tag in ("style", "script", "meta", "title", "link", "colgroup", "col"):
        return
    elif _is_container(element):
        _container(doc, element)
    else:
        _paragraph(doc, element)  # never drop content


def _container(doc, element) -> None:
    _text_paragraph(doc, element.text)
    for child in element:
        _block(doc, child)
        _text_paragraph(doc, child.tail)


def _head(root) -> dict:
    """Title, language, footer text, page format, document title and author of the HTML."""
    metas = {(meta.get("name") or "").lower(): meta.get("content") or ""
             for meta in root.iter("meta") if meta.get("name")}
    title = root.find(".//title")
    heading = root.find(".//h1")
    company = next((el for el in root.iter("div") if "company" in _classes(el)), None)
    lang = report_lang.normalize(root.get("lang")) or report_lang.DEFAULT
    with report_lang.use(lang):
        default_format = report_lang.T("Seite %1 von %2", "Page %1 of %2")
    def text_of(element):
        return "" if element is None else re.sub(r"\s+", " ", element.text_content()).strip()

    return {
        "title": text_of(title),
        "lang": lang,
        "footer": metas.get("ogs-footer", ""),
        "page_format": metas.get("ogs-page-format") or default_format,
        "subject": text_of(heading),
        "author": metas.get("author") or text_of(company),
    }


def _parse(html_text):
    return lxml_html.document_fromstring(html_text)


def write_docx(path, html_text) -> str:
    """Write the report HTML ``html_text`` as a Word document to ``path``; returns ``path``.
    Tables the HTML has not fitted yet are fitted first (``report_layout.fit_tables``)."""
    root = _parse(report_layout.fit_tables(html_text))
    head = _head(root)
    body = root.find(".//body")
    doc = Document()
    properties = doc.core_properties
    properties.title = head["title"][:255]
    properties.subject = head["subject"][:255]
    properties.author = head["author"][:255]
    properties.language = _WORD_LANG.get(head["lang"], "de-DE")
    _setup(doc, lang=head["lang"], footer_left=head["footer"], page_format=head["page_format"])
    first = doc.paragraphs[0] if doc.paragraphs else None
    if body is not None:
        _container(doc, body)
    if first is not None and not first.text and len(doc.paragraphs) > 1:
        first._p.getparent().remove(first._p)  # pylint: disable=protected-access
    doc.save(path)
    return path


# ---------------------------------------------------------------------------
# parity: the content of both files in order
# ---------------------------------------------------------------------------
def _norm(text) -> str:
    """``text`` without white space and soft hyphens (layout differs, content must not)."""
    return re.sub(r"\s+", "", (text or "").replace(_SOFT_HYPHEN, ""))


def html_blocks(html_text) -> list:
    """The ordered content of a report's HTML: ``("heading", level, text)``, ``("table",
    rows, columns, cells)``, ``("figure", images)``, ``("caption", text)``, ``("box", kind,
    text)``, ``("text", text)``; texts without white space."""
    root = _parse(html_text)
    out = []

    def loose(text):
        if _norm(text):
            out.append(("text", _norm(text)))

    def walk(element):
        tag, classes = _tag(element), _classes(element)
        if not tag or tag in ("style", "script", "meta", "title", "link", "colgroup", "col"):
            return
        if tag in ("h1", "h2", "h3", "h4"):
            out.append(("heading", int(tag[1]), _norm(element.text_content())))
        elif tag == "table":
            rows = [tuple(_norm(cell.text_content()) for cell in _cells(tr))
                    for _head, tr in _table_rows(element)]
            out.append(("table", len(rows), max((len(r) for r in rows), default=0), tuple(rows)))
        elif tag == "figure":
            images = list(element.iter("img"))
            if images:
                out.append(("figure", len(images[:1])))
            caption = next((c for c in element.iter("div") if "cap" in _classes(c)), None)
            if caption is not None:
                out.append(("caption", _norm(caption.text_content())))
        elif tag == "div" and "tcap" in classes:
            out.append(("caption", _norm(element.text_content())))
        elif tag == "div" and ("note" in classes or "validity" in classes):
            kind = "note" if "note" in classes else "validity"
            out.append(("box", kind, _norm(element.text_content())))
        elif tag in ("ul", "ol"):
            for item in element:
                if _tag(item) == "li":
                    loose(item.text_content())
                loose(item.tail)
        elif tag in ("p", "footer") or (tag == "div" and classes & {"company", "sub"}):
            loose(element.text_content())
        elif (tag == "div" and "titlebar" in classes) or _is_container(element) or tag == "body":
            loose(element.text)
            for child in element:
                walk(child)
                loose(child.tail)
        else:
            loose(element.text_content())

    body = root.find(".//body")
    if body is not None:
        walk(body)
    return out


def _docx_cell_text(tc) -> str:
    parts = []
    for node in tc.iter(qn("w:t"), qn("w:br"), qn("w:p")):
        if node.tag == qn("w:t"):
            parts.append(node.text or "")
        else:
            parts.append(" ")
    return "".join(parts)


def docx_blocks(path) -> list:
    """The ordered content of a DOCX written by :func:`write_docx`, in the form of
    :func:`html_blocks`."""
    from docx.text.paragraph import Paragraph  # deferred: only for the check

    doc = Document(path)
    out = []
    levels = {"Title": 1, "Heading 1": 2, "Heading 2": 3, "Heading 3": 4}
    for child in doc.element.body.iterchildren():
        if child.tag == qn("w:p"):
            drawings = child.findall(".//" + qn("w:drawing"))
            if drawings:
                out.append(("figure", len(drawings)))
                continue
            paragraph = Paragraph(child, doc)
            style = paragraph.style.name if paragraph.style is not None else ""
            text = _norm(_docx_cell_text(child))
            if style in levels:
                out.append(("heading", levels[style], text))
            elif style == "Caption":
                out.append(("caption", text))
            elif text:
                out.append(("text", text))
        elif child.tag == qn("w:tbl"):
            description = child.find(".//" + qn("w:tblDescription"))
            mark = "" if description is None else description.get(qn("w:val"), "")
            rows = [tuple(_norm(_docx_cell_text(tc)) for tc in tr.findall(qn("w:tc")))
                    for tr in child.findall(qn("w:tr"))]
            if mark.startswith(BOX_MARK + ":"):
                out.append(("box", mark.split(":", 1)[1], "".join(rows[0]) if rows else ""))
                continue
            out.append(("table", len(rows), max((len(r) for r in rows), default=0), tuple(rows)))
    return out


__all__ = ["BOX_MARK", "write_docx", "html_blocks", "docx_blocks"]
