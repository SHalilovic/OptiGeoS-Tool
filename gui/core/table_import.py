# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read small tables (materials, grouts, T-logs) from CSV or text files.

No Qt here: the dialogs pass a ``parse_row`` function that turns the cells of one
line into a value or raises :class:`RowError` with the reason (already in the
app language), and show the result.

* Encoding: UTF-16 when the file starts with a UTF-16 byte-order mark (Excel
  "Unicode Text"), otherwise UTF-8 (with or without BOM) and, when that fails,
  Windows-1252 (German Excel CSV).
* Separator: semicolon, tab, comma or spaces; the one that gives the most valid
  rows is used (ties in that order).
* Decimal comma or point. The first line is a header when none of its cells is
  a number. Empty lines and Excel's trailing empty cells are ignored.
"""

from __future__ import annotations

import codecs
import csv
import math
import re
from typing import Callable, NamedTuple

# None: split at any whitespace (several spaces count as one separator)
DELIMITERS = (";", "\t", ",", None)

# what read_rows raises when a file cannot be read (callers show "Could not read the file")
READ_ERRORS = (OSError, UnicodeDecodeError, csv.Error, ValueError)


class RowError(ValueError):
    """A line that cannot be used. The message is the reason shown to the user."""


class TableRows(NamedTuple):
    """The result of :func:`read_rows`."""

    rows: list  # [(line number, value returned by parse_row)]
    skipped: list  # [(line number, reason)]
    header_line: int | None  # line number of the header, None without one
    delimiter: str | None  # None: whitespace


def number(text) -> float | None:
    """The number in ``text`` (decimal comma allowed); None for blank, NaN, inf or text."""
    if text is None:
        return None
    s = str(text).strip().replace(",", ".")
    if not s:
        return None
    try:
        value = float(s)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def plain(value: float):
    """``value`` as an int when it is a whole number (fields then show "1000", not "1000.0")."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def fill(template: str, *values) -> str:
    """Put ``values`` into the %1, %2, ... placeholders of a translated ``template``.

    One pass, so a value that itself contains "%2" is not filled again.
    """

    def value(match):
        """The value of one placeholder; an unknown one stays as it is."""
        index = int(match.group(1))
        return str(values[index - 1]) if 0 < index <= len(values) else match.group(0)

    return re.sub(r"%(\d)", value, template)


def read_text(path) -> str:
    """The text of the file at ``path``.

    NUL characters are dropped (so a UTF-16 file without byte-order mark still
    reads, and no NUL ends up in a name). Raises ``OSError`` when the file cannot
    be read and ``UnicodeDecodeError`` when it is not a text file in one of the
    encodings above.
    """
    with open(path, "rb") as handle:
        raw = handle.read()
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text = raw.decode("utf-16")
    else:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252")
    return text.replace("\x00", "")


def split_cells(line: str, delimiter: str | None) -> list:
    """Stripped cells of one line; trailing empty cells are dropped, inner ones kept."""
    if delimiter is None:
        cells = line.split()
    else:
        cells = [cell.strip() for cell in next(csv.reader([line], delimiter=delimiter), [])]
    while cells and not cells[-1]:
        cells.pop()
    return cells


def parse_text(text: str, parse_row: Callable[[list], object]) -> TableRows:
    """Rows of ``text``; see :func:`read_rows`. Raises ``csv.Error`` on malformed text."""
    lines = [(no, line) for no, line in enumerate(text.splitlines(), start=1) if line.strip()]
    best = None
    best_key = None
    for delimiter in DELIMITERS:
        rows, skipped, header = [], [], None
        split_lines = 0  # lines with more than one cell: a tie goes to the separator that splits
        first = True
        for no, line in lines:
            cells = split_cells(line, delimiter)
            if not cells:  # only separators (e.g. ";;;")
                continue
            if len(cells) > 1:
                split_lines += 1
            if first:
                first = False
                if all(number(cell) is None for cell in cells):
                    header = no
                    continue
            try:
                rows.append((no, parse_row(cells)))
            except RowError as exc:
                skipped.append((no, str(exc)))
        key = (len(rows), split_lines)
        if best_key is None or key > best_key:
            best_key = key
            best = TableRows(rows, skipped, header, delimiter)
    return best or TableRows([], [], None, DELIMITERS[0])


def read_rows(path, parse_row: Callable[[list], object]) -> TableRows:
    """Read the file at ``path`` and parse every non-empty line with ``parse_row``.

    ``parse_row(cells)`` returns the value of a line or raises :class:`RowError`.
    Line numbers are 1-based physical lines of the file. Raises ``OSError``,
    ``UnicodeDecodeError`` or ``csv.Error`` when the file cannot be read.
    """
    return parse_text(read_text(path), parse_row)


def skipped_report(skipped, heading: str, line_text: str, more_text: str, limit: int = 10) -> str:
    """The list of skipped lines for a message box ("" when nothing was skipped).

    The templates are translated by the caller: ``heading`` "Skipped lines (%1):",
    ``line_text`` "Line %1: %2", ``more_text`` "… and %1 more.".
    """
    if not skipped:
        return ""
    out = [fill(heading, len(skipped))]
    out.extend(fill(line_text, no, reason) for no, reason in skipped[:limit])
    if len(skipped) > limit:
        out.append(fill(more_text, len(skipped) - limit))
    return "\n".join(out)
