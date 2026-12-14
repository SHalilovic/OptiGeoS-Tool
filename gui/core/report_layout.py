# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The page of the report documents (batch T3): one set of page dimensions and the table fit.

**Page.**  A4 portrait with the margins :data:`PAGE_MARGINS_MM` (top 18, right 16, bottom
20, left 16 mm; the bottom margin holds the running footer).  The text is
:data:`TEXT_WIDTH_MM` = 178 mm wide (``report_builder._PAGE_WIDTH_IN`` = 7 in draws the
charts at this width).  The PDF printer (``report_print.page_layout``), the CSS ``@page``
rule (:func:`page_css`), the HTML fallback preview (``report_builder.preview_css``) and the
DOCX section (``report_docx``) all read these numbers.  :func:`page_css` with a footer
text and a page format adds the running footer as ``@page`` margin boxes: the footer text
bottom left, "Seite n von N" / "Page n of N" bottom right (Chromium ≥ 131, Qt WebEngine
6.10; an older one prints the margins without the footer).

**Tables.**  :func:`fit_tables` is one pass over the finished HTML of a document, so it
also covers the tables the ``report_builder`` helpers write.  For each table it measures
the longest unbreakable word (``lo``) and the longest line (``hi``) of each column with
Qt's font metrics of the report font (an estimate of 0.55 em per character without a
QGuiApplication), picks the largest font step of :data:`FONT_STEPS` whose words fit
:data:`FIT_SAFETY` × 178 mm (9.5 pt; 8.5 or 7.5 pt with compact padding), and sets the
column widths: proportional to ``hi`` when every line fits, else ``lo`` plus a share of the
room left.  The writer's own column widths are kept when every one of them holds its
words.  Only when nothing fits at 7.5 pt are words broken (class ``breakall``); a table is
never wider than the page and landscape pages are never used.  A table of at most
:data:`KEEP_ROWS` body rows (and the title and release tables) is kept on one page
(class ``keep``); longer tables may break between rows, their header row repeating
(report.css).  A cell spanning several columns (``colspan``, e.g. a system's group row)
is not measured per column; it only needs the table's whole width.

Attributes written: ``data-fit="9.5|8.5|7.5"``, ``style="font-size:…pt"`` for a smaller
step, the classes ``compact``, ``breakall`` and ``keep`` (existing classes, ``data-part``
and other attributes stay), and a ``<colgroup>`` of percentages.  A table that already
has ``data-fit`` is left as it is, so the pass can run twice.
"""

from __future__ import annotations

import functools
import html as _html
import re
from dataclasses import dataclass, field

#: A4 portrait [mm]
PAGE_SIZE_MM = (210.0, 297.0)
#: the page margins [mm]: top, right, bottom, left
PAGE_MARGINS_MM = (18.0, 16.0, 20.0, 16.0)
#: the width of the text [mm] (210 − 16 − 16)
TEXT_WIDTH_MM = PAGE_SIZE_MM[0] - PAGE_MARGINS_MM[1] - PAGE_MARGINS_MM[3]
#: the font steps of a table: (font size [pt], horizontal cell padding [mm])
FONT_STEPS = ((9.5, 2.0), (8.5, 1.2), (7.5, 1.2))
#: the share of the text width the words of a table may take (Qt measures, Chromium renders)
FIT_SAFETY = 0.97
#: a table of at most this many body rows stays on one page
KEEP_ROWS = 6
#: the most variant columns of one part of the transposed variant table (report_document)
MAX_VARIANT_COLUMNS = 4

#: the report font (report.css) and the size the widths are measured at
_FONT_FAMILY = "Segoe UI"
_BASE_PT = 9.5
#: the cell border and rounding allowance [mm]
_CELL_EXTRA_MM = 0.3
#: the running footer: font, size and colour (report.css's muted ink)
_FOOTER_FONT = '"Segoe UI", Arial, sans-serif'
_FOOTER_PT = 8
_FOOTER_COLOR = "#5C6672"


# ---------------------------------------------------------------------------
# page
# ---------------------------------------------------------------------------
def _mm(value) -> str:
    return f"{float(value):g}mm"


def margin_css() -> str:
    """The page margins as a CSS value: "18mm 16mm 20mm 16mm" (top, right, bottom, left)."""
    return " ".join(_mm(value) for value in PAGE_MARGINS_MM)


def css_string(text) -> str:
    """``text`` as a CSS string (quoted; backslash and quote escaped, line breaks as
    spaces)."""
    value = "" if text is None else str(text)
    value = value.replace("\\", "\\\\").replace('"', '\\"')
    value = re.sub(r"[\r\n\f]+", " ", value)
    return f'"{value}"'


def _page_content(page_format) -> str:
    """The CSS ``content`` of a page format with %1 (page) and %2 (pages)."""
    parts = []
    for token in re.split(r"(%1|%2)", str(page_format)):
        if token == "%1":
            parts.append("counter(page)")
        elif token == "%2":
            parts.append("counter(pages)")
        elif token:
            parts.append(css_string(token))
    return " ".join(parts) or '""'


def page_css(footer_left: str = "", page_format: str = "") -> str:
    """The ``@page`` rule of the report: A4 with :data:`PAGE_MARGINS_MM`; with
    ``footer_left`` a footer text bottom left, with ``page_format`` ("Seite %1 von %2",
    %1 the page, %2 the pages) the page number bottom right (8 pt, muted)."""
    box = (
        f"font-family: {_FOOTER_FONT}; font-size: {_FOOTER_PT}pt; color: {_FOOTER_COLOR}; "
        "vertical-align: top; padding-top: 4mm;"
    )
    lines = ["@page {", "    size: A4;", f"    margin: {margin_css()};"]
    if footer_left:
        lines.append(f"    @bottom-left {{ content: {css_string(footer_left)}; {box} }}")
    if page_format:
        lines.append(
            f"    @bottom-right {{ content: {_page_content(page_format)}; "
            f"text-align: right; {box} }}"
        )
    lines.append("}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# measuring
# ---------------------------------------------------------------------------
_METRICS = {}


def _metrics(bold: bool):
    """Qt's font metrics of the report font at :data:`_BASE_PT` (None without a
    QGuiApplication: the widths are then estimated; kept once there is one)."""
    found = _METRICS.get(bold)
    if found is not None:
        return found
    try:
        from PySide6.QtGui import QFont, QFontMetricsF, QGuiApplication  # Qt only when measuring
    except ImportError:
        return None
    if QGuiApplication.instance() is None:
        return None
    font = QFont(_FONT_FAMILY)
    font.setPointSizeF(_BASE_PT)
    if bold:
        font.setWeight(QFont.Weight.DemiBold)
    _METRICS[bold] = QFontMetricsF(font)
    return _METRICS[bold]


@functools.lru_cache(maxsize=8192)
def _measured_mm(text: str, bold: bool, real: bool) -> float:
    if real:
        metrics = _metrics(bold)
        return metrics.horizontalAdvance(text) * 25.4 / metrics.fontDpi()
    em = _BASE_PT * 25.4 / 72.0
    return len(text) * em * (0.58 if bold else 0.55)


def _width_mm(text: str, bold: bool) -> float:
    """The width of ``text`` at :data:`_BASE_PT` [mm] (Qt's metrics, else the estimate)."""
    if not text:
        return 0.0
    return _measured_mm(text, bold, _metrics(bold) is not None)


#: break opportunities of a cell's text: white space (not a no-break space), after an en
#: dash, after a hyphen that is not part of a number ("-3,0" stays whole); never at "/"
_SPACES = re.compile(r"[^\S   ]+")
_AFTER_DASH = re.compile(r"(?<=–)|(?<=[A-Za-zÄÖÜäöüß)\]]-)(?=\D)")


def _words(line: str) -> list:
    out = []
    for chunk in _SPACES.split(line):
        out.extend(word for word in _AFTER_DASH.split(chunk) if word)
    return out


def _needs(text: str, bold: bool, pt: float, pad: float) -> tuple:
    """``(lo, hi)`` [mm] of a cell at ``pt`` with ``pad`` on each side: its longest word and
    its longest line."""
    scale = pt / _BASE_PT
    lines = text.split("\n")
    word = max((_width_mm(w, bold) for line in lines for w in _words(line)), default=0.0)
    line = max((_width_mm(" ".join(_SPACES.split(ln.strip())), bold) for ln in lines), default=0.0)
    extra = 2.0 * pad + _CELL_EXTRA_MM
    return word * scale + extra, line * scale + extra


@dataclass
class TableFit:
    """The fit of one table: the font size [pt] and horizontal padding [mm] of its step, the
    column widths in % of the text width, ``keep`` (kept on one page) and ``break_words``
    (nothing fits at the smallest step: words are broken)."""

    font_pt: float
    padding_mm: float
    widths_pct: list = field(default_factory=list)
    keep: bool = False
    break_words: bool = False


def _cell_parts(cell) -> tuple:
    """``(text, bold, colspan)`` of a cell given as ``(text, bold)`` or
    ``(text, bold, colspan)``."""
    text, bold = str(cell[0] or ""), bool(cell[1])
    span = int(cell[2]) if len(cell) > 2 and cell[2] else 1
    return text, bold, max(1, span)


def fit_table(rows, widths_pct=None, *, text_width_mm=TEXT_WIDTH_MM, body_rows=None) -> TableFit:
    """The fit of a table: ``rows`` of cells ``(text, bold)`` (or ``(text, bold, colspan)``;
    a line break is "\\n"), ``widths_pct`` the writer's column widths in % (kept when each
    holds its words; None: none).  ``body_rows``: the rows below the header (None: all but
    the first); a table of at most :data:`KEEP_ROWS` is kept on one page."""
    cells = [[_cell_parts(cell) for cell in row] for row in rows]
    n = max((sum(span for _t, _b, span in row) for row in cells), default=0)
    if body_rows is None:
        body_rows = max(len(cells) - 1, 0)
    keep = body_rows <= KEEP_ROWS
    if n == 0:
        return TableFit(FONT_STEPS[0][0], FONT_STEPS[0][1], [], keep, False)
    width = float(text_width_mm)
    chosen = None
    for pt, pad in FONT_STEPS:
        lo, hi = [0.0] * n, [0.0] * n
        spanned = 0.0
        for row in cells:
            column = 0
            for text, bold, span in row:
                need_lo, need_hi = _needs(text, bold, pt, pad)
                if span == 1 and column < n:
                    lo[column] = max(lo[column], need_lo)
                    hi[column] = max(hi[column], need_hi)
                else:
                    spanned = max(spanned, need_lo)  # needs only the table's whole width
                column += span
        if sum(lo) <= FIT_SAFETY * width and spanned <= FIT_SAFETY * width:
            chosen = (pt, pad, lo, hi)
            break
    if chosen is None:
        pt, pad = FONT_STEPS[-1]
        total = sum(hi) or float(n)
        widths = [(h if sum(hi) else 1.0) * 100.0 / total for h in hi]
        return TableFit(pt, pad, [round(w, 2) for w in widths], keep, True)
    pt, pad, lo, hi = chosen
    given = _valid_widths(widths_pct, lo, n, width)
    if given is not None:
        return TableFit(pt, pad, given, keep, False)
    if sum(hi) <= width:
        widths = [h * width / sum(hi) for h in hi]
    else:
        flex = [max(h - low, 0.0) for h, low in zip(hi, lo)]
        room = width - sum(lo)
        if sum(flex) > 0:
            widths = [low + room * f / sum(flex) for low, f in zip(lo, flex)]
        else:
            widths = [low + room / n for low in lo]
    return TableFit(pt, pad, [round(100.0 * w / width, 2) for w in widths], keep, False)


def _valid_widths(widths_pct, lo, n, width):
    """The writer's widths (% of the text width) when there is one per column and each holds
    the column's longest word; None otherwise."""
    if not widths_pct or len(widths_pct) != n:
        return None
    try:
        values = [float(w) for w in widths_pct]
    except (TypeError, ValueError):
        return None
    if any(v * width / 100.0 + 1e-6 < low for v, low in zip(values, lo)):
        return None
    return [round(v, 2) for v in values]


# ---------------------------------------------------------------------------
# the HTML pass
# ---------------------------------------------------------------------------
_TABLE = re.compile(r"<table\b[^>]*>.*?</table>", re.S | re.I)
_OPEN = re.compile(r"<table\b([^>]*)>", re.I)
_ROW = re.compile(r"<tr\b([^>]*)>(.*?)</tr>", re.S | re.I)
_CELL = re.compile(r"<(t[hd])\b([^>]*)>(.*?)</\1>", re.S | re.I)
_COLGROUP = re.compile(r"<colgroup\b[^>]*>.*?</colgroup>", re.S | re.I)
_COL_WIDTH = re.compile(r"<col\b[^>]*?width\s*:\s*([\d.]+)\s*(%|[a-z]*)", re.I)
_THEAD = re.compile(r"<thead\b.*?</thead>", re.S | re.I)
_BOLD_CELL = re.compile(r'<(b|strong)\b|class="[^"]*\b(pass|fail)\b', re.I)


def _attr(attrs: str, name: str):
    match = re.search(rf'\b{name}\s*=\s*"([^"]*)"', attrs, re.I)
    return None if match is None else match.group(1)


def _classes(attrs: str) -> set:
    return set((_attr(attrs, "class") or "").split())


def _cell_text(inner: str) -> str:
    text = re.sub(r"<br\s*/?>", "\n", inner, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = _html.unescape(text).replace("­", "")
    return "\n".join(" ".join(_SPACES.split(line.strip())) for line in text.split("\n"))


def _read_table(table_html: str, table_classes: set) -> tuple:
    """``(rows, body_rows)`` of a table: rows of cells ``(text, bold, colspan)``."""
    head = _THEAD.search(table_html)
    head_rows = len(_ROW.findall(head.group(0))) if head else 0
    rows = []
    title = "titletable" in table_classes
    for row_attrs, row in _ROW.findall(table_html):
        row_rec = "recommended" in _classes(row_attrs)
        cells = []
        for tag, attrs, inner in _CELL.findall(row):
            bold = (
                tag.lower() == "th"
                or row_rec
                or "recommended" in _classes(attrs)
                or _BOLD_CELL.search(inner) is not None
                or (title and tag.lower() == "td")
            )
            try:
                span = int(_attr(attrs, "colspan") or 1)
            except ValueError:
                span = 1
            cells.append((_cell_text(inner), bold, span))
        rows.append(cells)
    return rows, max(len(rows) - head_rows, 0)


def _writer_widths(table_html: str):
    """The percentages of the writer's colgroup (None without one or with another unit)."""
    group = _COLGROUP.search(table_html)
    if group is None:
        return None
    out = []
    for value, unit in _COL_WIDTH.findall(group.group(0)):
        if unit != "%":
            return None
        out.append(float(value))
    return out or None


def _set_attr(attrs: str, name: str, value: str) -> str:
    if _attr(attrs, name) is not None:
        return re.sub(rf'\b{name}\s*=\s*"[^"]*"', f'{name}="{value}"', attrs, count=1, flags=re.I)
    return f'{attrs} {name}="{value}"'


def _fit_one(table_html: str, text_width_mm: float) -> str:
    opened = _OPEN.match(table_html)
    if opened is None:
        return table_html
    attrs = opened.group(1)
    if _attr(attrs, "data-fit") is not None:
        return table_html  # fitted already
    table_classes = _classes(attrs)
    rows, body_rows = _read_table(table_html, table_classes)
    if not rows:
        return table_html
    fit = fit_table(rows, _writer_widths(table_html), text_width_mm=text_width_mm,
                    body_rows=body_rows)
    keep = fit.keep or bool(table_classes & {"titletable", "release"})
    fit_classes = ("compact", "breakall", "keep")
    classes = [c for c in (_attr(attrs, "class") or "").split() if c not in fit_classes]
    if fit.padding_mm < FONT_STEPS[0][1]:
        classes.append("compact")
    if fit.break_words:
        classes.append("breakall")
    if keep:
        classes.append("keep")
    new = attrs
    if classes:
        new = _set_attr(new, "class", " ".join(classes))
    new = _set_attr(new, "data-fit", f"{fit.font_pt:g}")
    if fit.font_pt != FONT_STEPS[0][0]:
        style = (_attr(new, "style") or "").strip().rstrip(";")
        style = re.sub(r"font-size\s*:[^;]*;?\s*", "", style).strip().rstrip(";")
        style = (style + "; " if style else "") + f"font-size:{fit.font_pt:g}pt"
        new = _set_attr(new, "style", style)
    rest = _COLGROUP.sub("", table_html[opened.end():], count=1)
    cols = ""
    if fit.widths_pct:
        cols = "<colgroup>" + "".join(f'<col style="width:{w:.2f}%"/>' for w in fit.widths_pct)
        cols += "</colgroup>"
    return f"<table{new}>{cols}{rest}"


def fit_tables(html_fragment: str, *, text_width_mm: float = TEXT_WIDTH_MM) -> str:
    """``html_fragment`` with every table fitted to ``text_width_mm`` (see the module
    docstring)."""
    if not html_fragment or "<table" not in html_fragment.lower():
        return html_fragment
    return _TABLE.sub(lambda m: _fit_one(m.group(0), text_width_mm), html_fragment)


__all__ = [
    "PAGE_SIZE_MM",
    "PAGE_MARGINS_MM",
    "TEXT_WIDTH_MM",
    "FONT_STEPS",
    "FIT_SAFETY",
    "KEEP_ROWS",
    "MAX_VARIANT_COLUMNS",
    "TableFit",
    "css_string",
    "margin_css",
    "page_css",
    "fit_table",
    "fit_tables",
]
