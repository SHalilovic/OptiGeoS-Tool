# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A small, fast XLSX writer (batch T3): tables of numbers and texts, nothing else.

openpyxl builds an object per cell even in its write-only mode: a demand export of 50
years of hourly values (438,000 rows x 6 columns) took about 50 s.  This writer streams
the SpreadsheetML of each sheet straight into the ZIP file, one ``%`` template per row
of numbers, in about 5 s.  Qt-free (standard library and numpy).

What a workbook holds: one sheet per table, the first row (the headers) bold and frozen,
column widths from the header lengths (10 to 40 characters, as the demand export had).
Cells: ``None``, NaN and infinite numbers are empty; a bool is a logical value; an int is
written exactly; a float with 16 significant digits (``%.16g``, as openpyxl writes it);
a text is an inline string (XML-escaped, characters XML cannot hold dropped); any other
value its text.  The file is written to ``<path>.part`` first and then renamed, so a
failed export never leaves half a workbook under the chosen name.  Read back by openpyxl,
pandas and Excel 365 (``test/checks/data_hygiene_check.py``).
"""
from __future__ import annotations

import datetime as _dt
import math
import os
import zipfile
from xml.sax.saxutils import escape

import numpy as np

# rows of a sheet written to the ZIP stream at once
_CHUNK_ROWS = 5000
# number formats of the fast row templates: int exact, float as openpyxl (16 digits)
_FORMATS = {"i": "%d", "f": "%.16g"}

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/xl/workbook.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
    '<Override PartName="/xl/styles.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
    "{sheets}"
    '<Override PartName="/docProps/core.xml" '
    'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '<Override PartName="/docProps/app.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    "</Types>"
)
_CONTENT_TYPE_SHEET = (
    '<Override PartName="/xl/worksheets/sheet{i}.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
)
_ROOT_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
    'Target="xl/workbook.xml"/>'
    '<Relationship Id="rId2" '
    'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
    'Target="docProps/core.xml"/>'
    '<Relationship Id="rId3" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
    'extended-properties" Target="docProps/app.xml"/>'
    "</Relationships>"
)
_CORE = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<cp:coreProperties '
    'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
    "<dc:creator>OptiGeoS</dc:creator>"
    '<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
    "</cp:coreProperties>"
)
_APP = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Properties '
    'xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
    "<Application>OptiGeoS</Application></Properties>"
)
_WORKBOOK = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    "<sheets>{sheets}</sheets></workbook>"
)
_WORKBOOK_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    "{sheets}"
    '<Relationship Id="rIdS" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
    'Target="styles.xml"/>'
    "</Relationships>"
)
_WORKBOOK_REL_SHEET = (
    '<Relationship Id="rId{i}" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
    'Target="worksheets/sheet{i}.xml"/>'
)
# style 0: normal; style 1: bold (the header row)
_STYLES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
    '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>'
    '<fills count="2"><fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill></fills>'
    '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
    '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
    "</styleSheet>"
)
_SHEET_HEAD = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<sheetViews><sheetView workbookViewId="0">'
    '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
    "</sheetView></sheetViews>"
    "<cols>{cols}</cols><sheetData>"
)
_SHEET_TAIL = "</sheetData></worksheet>"


def column_letter(n: int) -> str:
    """The column name of the 1-based column ``n`` ("A", …, "Z", "AA", …)."""
    letters = ""
    while n > 0:
        n, rest = divmod(n - 1, 26)
        letters = chr(65 + rest) + letters
    return letters


def column_width(header) -> int:
    """The width of a column from its header: its length + 2, at least 10, at most 40."""
    return max(10, min(40, len(str(header)) + 2))


def _xml_text(value, quote: bool = False) -> str:
    """``value`` as XML text: characters XML 1.0 cannot hold dropped, the rest escaped."""
    text = "".join(
        ch for ch in str(value)
        if (ch in "\t\n\r" or ord(ch) >= 0x20)
        and not 0xD800 <= ord(ch) <= 0xDFFF and ch not in "￾￿"
    )
    return escape(text, {'"': "&quot;"}) if quote else escape(text)


# the kind of a value of the fast path by its exact type ("i": int, "f": float)
_TYPE_KIND = {int: "i", float: "f", np.int64: "i", np.int32: "i", np.float64: "f",
              np.float32: "f"}


def _kind(value) -> str:
    """"i" (an int), "f" (a finite float) or "" (anything else: the per-cell path)."""
    if isinstance(value, (bool, np.bool_)):
        return ""
    if isinstance(value, (int, np.integer)):
        return "i"
    if isinstance(value, (float, np.floating)) and math.isfinite(value):
        return "f"
    return ""


def _signature(row):
    """The kinds of a row of ints and finite floats (a tuple of "i" / "f"), or None when
    a cell needs the per-cell path (a text, a bool, None, NaN, an infinite number)."""
    kinds = []
    for value in row:
        kind = _TYPE_KIND.get(type(value)) or _kind(value)
        # x - x is NaN for NaN and an infinite x
        if not kind or (kind == "f" and value - value != 0):
            return None
        kinds.append(kind)
    return tuple(kinds) if kinds else None


def _cell(ref: str, value, style: str = "") -> str:
    """One cell (``style``: ' s="1"' or ""); "" for an empty cell."""
    if value is None:
        return ""
    if isinstance(value, (bool, np.bool_)):
        return f'<c r="{ref}" t="b"{style}><v>{int(bool(value))}</v></c>'
    if isinstance(value, (int, np.integer)):
        return f'<c r="{ref}"{style}><v>{int(value)}</v></c>'
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if not math.isfinite(number):
            return ""
        return f'<c r="{ref}"{style}><v>{number:.16g}</v></c>'
    if not isinstance(value, str):
        value = str(value)
    return (f'<c r="{ref}" t="inlineStr"{style}><is><t xml:space="preserve">'
            f"{_xml_text(value)}</t></is></c>")


def _sheet_parts(headers, rows):
    """The XML of one sheet in parts of :data:`_CHUNK_ROWS` rows."""
    headers = [str(h) for h in headers]
    width = len(headers)
    letters = [column_letter(c) for c in range(1, width + 1)]
    cols = "".join(f'<col min="{c}" max="{c}" width="{column_width(h)}" customWidth="1"/>'
                   for c, h in enumerate(headers, start=1))
    yield _SHEET_HEAD.format(cols=cols)
    head = "".join(_cell(f"{letters[c]}1", h, ' s="1"') for c, h in enumerate(headers))
    yield f'<row r="1">{head}</row>'
    templates = {}
    chunk = []
    for number, row in enumerate(rows, start=2):
        row = list(row)
        while len(letters) < len(row):  # a row longer than the header row
            letters.append(column_letter(len(letters) + 1))
        signature = _signature(row)
        if signature is not None:
            template = templates.get(signature)
            if template is None:
                template = templates[signature] = (
                    '<row r="%d">'
                    + "".join(f'<c r="{letters[c]}%d"><v>{_FORMATS[k]}</v></c>'
                              for c, k in enumerate(signature))
                    + "</row>")
            values = [number]
            for value in row:
                values.append(number)
                values.append(value)
            chunk.append(template % tuple(values))
        else:
            cells = "".join(_cell(f"{letters[c]}{number}", value) for c, value in enumerate(row))
            chunk.append(f'<row r="{number}">{cells}</row>')
        if len(chunk) >= _CHUNK_ROWS:
            yield "".join(chunk)
            chunk = []
    if chunk:
        yield "".join(chunk)
    yield _SHEET_TAIL


def write_workbook(path: str, sheets, *, compresslevel: int = 1) -> str:
    """Write ``sheets`` (``[(title, headers, rows), ...]``; the titles valid Excel sheet
    names, unique) to the XLSX file ``path`` and return ``path``.  ``rows``: any iterable
    of rows (lists of values); ``compresslevel``: the ZIP deflate level (1: fast, the
    file about a quarter larger than at 6)."""
    sheets = list(sheets)
    now = _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    numbers = range(1, len(sheets) + 1)
    part = f"{path}.part"
    try:
        with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=compresslevel) as archive:
            archive.writestr("[Content_Types].xml", _CONTENT_TYPES.format(
                sheets="".join(_CONTENT_TYPE_SHEET.format(i=i) for i in numbers)))
            archive.writestr("_rels/.rels", _ROOT_RELS)
            archive.writestr("docProps/core.xml", _CORE.format(now=now))
            archive.writestr("docProps/app.xml", _APP)
            archive.writestr("xl/workbook.xml", _WORKBOOK.format(sheets="".join(
                f'<sheet name="{_xml_text(title, quote=True)}" sheetId="{i}" r:id="rId{i}"/>'
                for i, (title, _headers, _rows) in zip(numbers, sheets))))
            archive.writestr("xl/_rels/workbook.xml.rels", _WORKBOOK_RELS.format(
                sheets="".join(_WORKBOOK_REL_SHEET.format(i=i) for i in numbers)))
            archive.writestr("xl/styles.xml", _STYLES)
            for i, (_title, headers, rows) in zip(numbers, sheets):
                with archive.open(f"xl/worksheets/sheet{i}.xml", "w", force_zip64=True) as sheet:
                    for text in _sheet_parts(headers, rows):
                        sheet.write(text.encode("utf-8"))
        os.replace(part, path)
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
    return path


__all__ = ["column_letter", "column_width", "write_workbook"]
