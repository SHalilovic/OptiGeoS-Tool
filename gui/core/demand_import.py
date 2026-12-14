# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Load data for the demand window: reading files, the import assistant's guesses and the
demand keys of an import or a template (batch T2).

Qt-free apart from the translations (context "DemandImport"); the dialogs
(``gui.dialogs.demand_import_dialog``) show what this module reads and guesses and let the
user correct it.

* :func:`read_table` reads a CSV / TXT file (``gui.core.table_import``: encoding,
  separator ``;`` / tab / ``,`` / spaces, decimal comma or point) or an XLSX sheet (pandas
  with openpyxl: the sheet with the most numeric rows unless one is given; the header is
  the last row without a number above the data).  ``.xls`` is refused with a message.
* :func:`guess_spec` guesses what the data is (:class:`ImportSpec`): load type, time
  resolution, years, unit and the use of each column, from the column headers and the
  number of rows.
* :func:`apply_spec` turns the table and the (checked) spec into demand keys
  (:class:`ImportResult`); :func:`problems` lists what blocks the import (the same texts
  :class:`ImportProblem` carries).
* :func:`template_result` does the same for a load template (12 monthly energies).

Storage, W per value: a power unit is mean power (value × unit factor), an energy unit is
the energy of the value's hours (value × unit factor / hours).  ``profile_values`` is
heating − cooling (extraction − injection) or the net column × its sign; the amounts of a
heating, cooling or hot-water column are used.  ``profile_heat`` / ``profile_cool`` are
written only when some value has both (otherwise the sign parts of ``profile_values`` are
the same); ``profile_dhw`` only for a hot-water column of a building load.  Annual values
are spread over 12 months with a load template's curve (:func:`template_split`), the hot
water evenly.  One year of data is used for every operating year; data for several years
must cover the operating years, or 2 or more of them with "Repeat the last year"
(:func:`fit_values`); extra values are cut with a message.
"""

from __future__ import annotations

import datetime as _dt
import math
import os
import re
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from backend.models import timestep
from gui.core import demand_model, table_import

#: the resolutions of imported data
RESOLUTIONS = ("hourly", "daily", "monthly", "annual")
#: hours per value of each resolution
HOURS = {"hourly": 1, "daily": 24, "monthly": timestep.MONTH_HOURS,
         "annual": timestep.HOURS_PER_YEAR}
#: values per (non-leap) year of each resolution
VALUES_PER_YEAR = {"hourly": timestep.HOURS_PER_YEAR, "daily": 365, "monthly": 12, "annual": 1}
#: values per leap year (29 February kept; the run drops it)
LEAP_VALUES = {"hourly": timestep.HOURS_PER_YEAR + 24, "daily": 366}
#: power units (mean power, W per unit) and energy units (Wh per unit and value)
POWER_UNITS = {"W": 1.0, "kW": 1e3, "MW": 1e6}
ENERGY_UNITS = {"Wh": 1.0, "kWh": 1e3, "MWh": 1e6}
UNITS = tuple(POWER_UNITS) + tuple(ENERGY_UNITS)
#: the use of a column: not used, heating / extraction, cooling / injection, hot water (a
#: building load only), net load (heating / extraction positive)
ROLES = ("none", "heat", "cool", "dhw", "net")
BUILDING_ROLES = ("none", "heat", "cool", "dhw", "net")
GROUND_ROLES = ("none", "heat", "cool", "net")
#: data rows kept as text for the assistant's preview
PREVIEW_ROWS = 6
#: cells that are not numbers kept per column for the message (the rest is counted)
BAD_KEEP = 10
#: a column is numeric when at least this share of its data cells are numbers
NUMERIC_SHARE = 0.5
#: the most rows read as annual values (one per year) when no other resolution fits
MAX_ANNUAL_ROWS = 100
#: file name extensions read as Excel workbooks
EXCEL_EXTENSIONS = (".xlsx", ".xlsm")

_RESOLUTION_NAMES = {
    "hourly": QT_TRANSLATE_NOOP("DemandImport", "Hourly values"),
    "daily": QT_TRANSLATE_NOOP("DemandImport", "Daily values"),
    "monthly": QT_TRANSLATE_NOOP("DemandImport", "Monthly values"),
    "annual": QT_TRANSLATE_NOOP("DemandImport", "Annual values"),
}
_OPTION_NAMES = {
    ("hourly", True): QT_TRANSLATE_NOOP("DemandImport", "Hourly values (1 year)"),
    ("hourly", False): QT_TRANSLATE_NOOP("DemandImport", "Hourly values (whole simulation)"),
    ("daily", True): QT_TRANSLATE_NOOP("DemandImport", "Daily values (1 year)"),
    ("daily", False): QT_TRANSLATE_NOOP("DemandImport", "Daily values (whole simulation)"),
    ("monthly", True): QT_TRANSLATE_NOOP("DemandImport", "Monthly values (1 year)"),
    ("monthly", False): QT_TRANSLATE_NOOP("DemandImport", "Monthly values (whole simulation)"),
    ("annual", True): QT_TRANSLATE_NOOP("DemandImport", "Annual values (1 year)"),
    ("annual", False): QT_TRANSLATE_NOOP("DemandImport", "Annual values (whole simulation)"),
}
_ROLE_NAMES = {
    ("building", "heat"): QT_TRANSLATE_NOOP("DemandImport", "Heating"),
    ("building", "cool"): QT_TRANSLATE_NOOP("DemandImport", "Cooling"),
    ("building", "dhw"): QT_TRANSLATE_NOOP("DemandImport", "Hot water"),
    ("building", "net"): QT_TRANSLATE_NOOP("DemandImport", "Net load"),
    ("ground", "heat"): QT_TRANSLATE_NOOP("DemandImport", "Extraction"),
    ("ground", "cool"): QT_TRANSLATE_NOOP("DemandImport", "Injection"),
    ("ground", "net"): QT_TRANSLATE_NOOP("DemandImport", "Net load"),
}


class ImportProblem(ValueError):
    """The data cannot be imported as specified; ``problems``: the reasons, in the app
    language (the message is them joined by line breaks)."""

    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else [str(p) for p in problems]
        super().__init__("\n".join(self.problems))


@dataclass(frozen=True)
class RawTable:
    """A table as read (:func:`read_table`).

    ``data``: the data rows × columns as floats, NaN where a cell is not a number;
    ``row_numbers``: the line (text file) or row (workbook) of each data row, 1-based;
    ``header``: one text per column ("" for an empty cell), None without a header row
    (``header_row`` its line / row); ``preview``: the first :data:`PREVIEW_ROWS` data rows
    as texts; ``bad`` / ``bad_count``: per column, the first :data:`BAD_KEEP` cells that are
    not numbers as ``(row number, text)`` and how many there are; ``sheets``: the sheet
    names of a workbook; ``delimiter``: a text file's separator (None: spaces);
    ``decimal``: "," when numbers use a decimal comma, else ".".
    """

    path: str
    file_type: str
    sheet: Optional[str]
    sheets: tuple
    header: Optional[tuple]
    header_row: Optional[int]
    data: np.ndarray
    row_numbers: np.ndarray
    preview: tuple
    bad: tuple
    bad_count: tuple
    delimiter: Optional[str] = None
    decimal: str = "."

    @property
    def n_rows(self) -> int:
        """The number of data rows."""
        return int(self.data.shape[0])

    @property
    def width(self) -> int:
        """The number of columns."""
        return int(self.data.shape[1]) if self.data.ndim == 2 else 0

    @property
    def first_row(self) -> Optional[int]:
        """The line / row of the first data row (None without data)."""
        return int(self.row_numbers[0]) if self.row_numbers.size else None

    def column_name(self, column: int) -> str:
        """The header of ``column`` (0-based), else "#<number>"."""
        if self.header and column < len(self.header) and str(self.header[column]).strip():
            return str(self.header[column]).strip()
        return f"#{column + 1}"

    def numeric(self, column: int) -> bool:
        """True when at least :data:`NUMERIC_SHARE` of the column's data cells are numbers."""
        if not self.n_rows:
            return False
        return float(np.isfinite(self.data[:, column]).mean()) >= NUMERIC_SHARE


@dataclass
class ImportSpec:
    """What the data is (the import assistant's choices; :func:`guess_spec`).

    ``kind`` "building" / "ground"; ``resolution`` one of :data:`RESOLUTIONS`; ``years``
    the years the data covers (1: one year, used for every operating year); ``repeat``:
    repeat the last year when the data covers 2 to N − 1 of the N operating years;
    ``unit`` one of :data:`UNITS`; ``roles`` one of :data:`ROLES` per column (columns with
    the same use are added; for a ground load "heat" / "cool" are extraction / injection,
    and "dhw" is not used); ``sign`` +1 (heating / extraction positive) or −1 for the net
    column; ``curve`` the load template that spreads annual values over the months."""

    kind: str = demand_model.KIND_BUILDING
    resolution: str = "hourly"
    years: int = 1
    repeat: bool = False
    unit: str = "kW"
    roles: tuple = ()
    sign: int = 1
    curve: Optional[str] = None


@dataclass(frozen=True)
class ImportResult:
    """The demand keys of an import or a template.

    ``keys``: every demand key it sets; a value None means the key is removed (a new import
    replaces ``profile_*``, ``template_name``, ``profile_path``, ``source``,
    ``repeat_last_year``, ``resolution``, ``dhw_source`` and ``import``; a hot-water column
    also sets ``dhw``).  ``record``: the ``import`` record (also in ``keys``).
    ``messages``: notes for the user after the import (values cut, columns with both
    signs).  ``totals``: year 1 [MWh] {"heat", "cool", "dhw"} (heating / extraction,
    cooling / injection, hot water; None without that part); ``n_values`` /
    ``hours_per_value`` / ``years``: the stored profile."""

    keys: dict
    record: dict
    messages: tuple = ()
    totals: dict = field(default_factory=dict)
    n_values: int = 0
    hours_per_value: int = 1
    years: int = 1


# ---------------------------------------------------------------------------
# texts
# ---------------------------------------------------------------------------
def resolution_name(resolution: str) -> str:
    """"Hourly values", "Daily values", ... in the app language."""
    return QCoreApplication.translate("DemandImport", _RESOLUTION_NAMES[resolution])


def option_name(resolution: str, one_year: bool) -> str:
    """"Hourly values (1 year)", "Hourly values (whole simulation)", ... in the app language."""
    return QCoreApplication.translate("DemandImport", _OPTION_NAMES[(resolution, bool(one_year))])


def role_name(role: str, kind: str) -> str:
    """The use of a column in the app language ("" for "none")."""
    key = (demand_model.KIND_BUILDING if kind == demand_model.KIND_BUILDING else "ground", role)
    source = _ROLE_NAMES.get(key)
    return "" if source is None else QCoreApplication.translate("DemandImport", source)


def years_text(years: int) -> str:
    """"1 year" / "N years" in the app language."""
    if int(years) == 1:
        return QCoreApplication.translate("DemandImport", "1 year")
    return QCoreApplication.translate("DemandImport", "%1 years").replace("%1", str(int(years)))


def years_unknown_text(resolution: str) -> str:
    """The message on data for several years when the operating years are not known."""
    text = QCoreApplication.translate("DemandImport", "The BHE system's operating years are not known: %1 cannot be used.")
    return text.replace("%1", option_name(resolution, False))


def short_text(count: int, resolution: str, needed: int, *, one_year: bool, repeat: bool,
               from_file: bool = True) -> str:
    """The message on ``count`` values, fewer than the ``needed`` of ``resolution`` (data
    for one year or for the whole simulation), with the hint on "Repeat the last year"."""
    if from_file:
        text = QCoreApplication.translate("DemandImport", "The file has %1 values. %2 needs %3.")
    else:
        text = QCoreApplication.translate("DemandImport", "The load profile has %1 values. %2 needs %3.")
    text = table_import.fill(text, count, option_name(resolution, one_year), needed)
    if one_year:
        return text
    if repeat:
        hint = QCoreApplication.translate("DemandImport", "With 'Repeat the last year' at least 2 whole years are needed.")
    elif count >= 2 * VALUES_PER_YEAR[resolution]:
        hint = QCoreApplication.translate("DemandImport", "Tick 'Repeat the last year' to repeat the last year for the rest.")
    else:
        return text
    return text + " " + hint


def cut_text(count: int, resolution: str, kept: int, *, one_year: bool,
             from_file: bool = True) -> str:
    """The message on ``count`` values of which ``kept`` are used."""
    if from_file:
        text = QCoreApplication.translate("DemandImport", "The file has %1 values. As %2, the first %3 values are used and the remaining %4 are ignored.")
    else:
        text = QCoreApplication.translate("DemandImport", "The load profile has %1 values. As %2, the first %3 values are used and the remaining %4 are ignored.")
    return table_import.fill(text, count, option_name(resolution, one_year), kept, count - kept)


def totals_text(totals: dict, kind: str) -> str:
    """Year 1 of an import (:attr:`ImportResult.totals`) in one line, in the app language."""
    def mwh(key):
        value = (totals or {}).get(key)
        return "–" if value is None else f"{value:.1f}"

    if kind == demand_model.KIND_BUILDING:
        text = QCoreApplication.translate("DemandImport", "year 1: heating %1 · cooling %2 · hot water %3 MWh")
        return table_import.fill(text, mwh("heat"), mwh("cool"), mwh("dhw"))
    text = QCoreApplication.translate("DemandImport", "year 1: extraction %1 · injection %2 MWh")
    return table_import.fill(text, mwh("heat"), mwh("cool"))


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------
def _read_error(exc) -> ImportProblem:
    text = QCoreApplication.translate("DemandImport", "The file could not be read:\n%1")
    return ImportProblem(text.replace("%1", str(exc) or exc.__class__.__name__))


def _no_values() -> ImportProblem:
    return ImportProblem(QCoreApplication.translate("DemandImport", "No values found in the file."))


def _split_cells(line: str, delimiter) -> list:
    """The cells of one line as ``table_import.split_cells`` gives them (a plain split for a
    line without quotes: the same cells, faster)."""
    if '"' in line:
        return table_import.split_cells(line, delimiter)
    cells = line.split() if delimiter is None else [cell.strip() for cell in line.split(delimiter)]
    while cells and not cells[-1]:
        cells.pop()
    return cells


_WHOLE = re.compile(r"[+-]?\d+")
_DIGITS = re.compile(r"\d+")


def _choose_delimiter(lines: list):
    """The separator of the text (``lines``: its non-empty lines): ``table_import.parse_text``
    on the first 2000 lines (a row counts when it holds a number); a comma that only marks
    the decimals of one column of numbers is no separator (:func:`_decimal_comma_column`,
    on all lines)."""
    sample = "\n".join(lines[:2000])

    def parse_row(cells):
        if any(table_import.number(cell) is not None for cell in cells):
            return cells
        raise table_import.RowError("")

    found = table_import.parse_text(sample, parse_row)
    delimiter = found.delimiter
    if delimiter == "," and found.rows:
        first = found.rows[0][0] - 1  # the first data line (header and title lines above)
        if _decimal_comma_column(lines[:first], lines[first:]):
            return ";"  # one column of numbers with a decimal comma: no cell is split
    return delimiter


def _decimal_comma_column(above: list, data: list) -> bool:
    """True when the commas of the lines ``data`` are the decimal commas of one column of
    numbers ("12,5", "-3,5", "0,8"; whole numbers such as "0" or "13" between them), not a
    separator.  ``above``: the header and title lines.

    A separator when a line above the data has a comma, a data line splits into more than
    two cells or into two that form no number with a decimal comma ("12.5,3"), or no line
    splits at all.  Of lines that all split into two whole numbers (no line with a single
    number): a separator when the first parts count up (a counter column next to the values,
    "1,5000", "2,5001", …: :func:`_index_like`) or when the second parts differ in length and
    one of two or more digits ends in 0 (two columns of whole numbers, "7,10" next to "14,5":
    decimals written as Excel or Python write them never end in 0 unless they all have the
    same number of digits); a second part with a leading 0 ("12,05") is a decimal part."""
    if any("," in line for line in above):
        return False
    firsts, seconds, singles = [], [], 0
    for line in data:
        cells = _split_cells(line, ",")
        if not any(table_import.number(cell) is not None for cell in cells):
            continue  # no data (a remark between the rows)
        if len(cells) == 1:
            singles += 1
            continue
        if len(cells) != 2 or not (_WHOLE.fullmatch(cells[0]) and _DIGITS.fullmatch(cells[1])):
            return False
        firsts.append(int(cells[0]))
        seconds.append(cells[1])
    if not seconds:
        return False
    if singles:
        return True
    if _index_like(np.asarray(firsts, dtype=float)):
        return False
    if any(len(part) > 1 and part.startswith("0") for part in seconds):
        return True
    lengths = {len(part) for part in seconds}
    return not (len(lengths) > 1 and any(len(part) > 1 and part.endswith("0") for part in seconds))


def _read_text_table(path: str) -> RawTable:
    text = table_import.read_text(path)
    lines = text.splitlines()
    delimiter = _choose_delimiter([line for line in lines if line.strip()])
    entries = []  # (line number, cells)
    for no, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        cells = _split_cells(line, delimiter)
        if cells:
            entries.append((no, cells))
    numeric = [
        any(table_import.number(cell) is not None for cell in cells) for _no, cells in entries
    ]
    if not any(numeric):
        raise _no_values()
    first = numeric.index(True)
    last = len(numeric) - 1 - numeric[::-1].index(True)
    header, header_row = None, None
    if first > 0:
        header_row, header_cells = entries[first - 1]
        header = tuple(header_cells)
    rows = entries[first:last + 1]
    width = max(max(len(cells) for _no, cells in rows), len(header or ()))
    data = np.full((len(rows), width), np.nan)
    decimal = "."
    bad = [[] for _ in range(width)]
    bad_count = [0] * width
    for r, (no, cells) in enumerate(rows):
        for c in range(width):
            cell = cells[c] if c < len(cells) else ""
            value = table_import.number(cell)
            if value is None:
                bad_count[c] += 1
                if len(bad[c]) < BAD_KEEP:
                    bad[c].append((no, cell))
            else:
                data[r, c] = value
                if decimal == "." and "," in cell:
                    decimal = ","
    preview = tuple(tuple(cells[c] if c < len(cells) else "" for c in range(width))
                    for _no, cells in rows[:PREVIEW_ROWS])
    if header is not None:
        header = tuple(header[c] if c < len(header) else "" for c in range(width))
    return RawTable(
        path=str(path), file_type="text", sheet=None, sheets=(), header=header,
        header_row=header_row, data=data,
        row_numbers=np.array([no for no, _cells in rows], dtype=int), preview=preview,
        bad=tuple(tuple(items) for items in bad), bad_count=tuple(bad_count),
        delimiter=delimiter, decimal=decimal,
    )


def _cell_text(value) -> str:
    """A workbook cell as the preview shows it."""
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:g}"
    text = str(value)
    return "" if text in ("nan", "NaT", "None") else text


def _numeric_column(values) -> np.ndarray:
    """The numbers of one workbook column (an object array): numbers as they are, text with
    a decimal comma or point read, anything else (dates, times, booleans, text) NaN."""
    out = np.full(len(values), np.nan)
    for i, value in enumerate(values):
        if value is None or isinstance(value, (bool, np.bool_)):
            continue
        if isinstance(value, (int, float, np.integer, np.floating)):
            number = float(value)
            if math.isfinite(number):
                out[i] = number
        elif isinstance(value, str):
            number = table_import.number(value)
            if number is not None:
                out[i] = number
    return out


def _sheet_numbers(frame) -> np.ndarray:
    """The numbers of a whole sheet (rows × columns, NaN elsewhere)."""
    if frame.shape[1] == 0:
        return np.zeros((frame.shape[0], 0))
    columns = [
        _numeric_column(frame.iloc[:, c].to_numpy(dtype=object)) for c in range(frame.shape[1])
    ]
    return np.column_stack(columns)


def _read_workbook(path: str, sheet=None) -> RawTable:
    try:
        import pandas as pd  # the workbook reader (pandas with openpyxl)
    except ImportError as exc:
        raise _read_error(exc) from exc
    try:
        import openpyxl  # noqa: F401  (pandas reads .xlsx with it)
    except ImportError as exc:
        text = QCoreApplication.translate("DemandImport", "Reading .xlsx files needs the Python package openpyxl (pip install openpyxl).")
        raise ImportProblem(text) from exc
    frames = pd.read_excel(path, sheet_name=None, header=None, engine="openpyxl")
    names = tuple(str(name) for name in frames)
    if not frames:
        raise _no_values()
    numbers = {}
    if sheet is not None and str(sheet) in names:
        chosen = str(sheet)
        numbers[chosen] = _sheet_numbers(frames[chosen])
    else:
        best = -1
        chosen = names[0]
        for name in names:
            numbers[name] = _sheet_numbers(frames[name])
            count = int(np.isfinite(numbers[name]).any(axis=1).sum()) if numbers[name].size else 0
            if count > best:
                best, chosen = count, name
    frame = frames[chosen]
    nums = numbers[chosen]
    has_number = np.isfinite(nums).any(axis=1) if nums.size else np.zeros(0, dtype=bool)
    if not has_number.any():
        raise _no_values()
    first = int(np.flatnonzero(has_number)[0])
    last = int(np.flatnonzero(has_number)[-1])
    cells = frame.to_numpy(dtype=object)
    header, header_row = None, None
    for r in range(first - 1, -1, -1):
        texts = [_cell_text(value) for value in cells[r]]
        if any(text.strip() for text in texts):
            header, header_row = tuple(texts), r + 1
            break
    data = nums[first:last + 1]
    rows = cells[first:last + 1]
    row_numbers = np.arange(first + 1, last + 2, dtype=int)
    # columns empty in every data row and in the header are dropped at the right
    width = data.shape[1]
    while width > 0 and not np.isfinite(data[:, width - 1]).any() and not any(
        _cell_text(value).strip() for value in rows[:, width - 1]
    ) and not (header and header[width - 1].strip()):
        width -= 1
    data = data[:, :width]
    bad = []
    bad_count = []
    for c in range(width):
        missing = np.flatnonzero(~np.isfinite(data[:, c]))
        bad_count.append(int(missing.size))
        bad.append(tuple((int(row_numbers[r]), _cell_text(rows[r, c])) for r in missing[:BAD_KEEP]))
    preview = tuple(
        tuple(_cell_text(value) for value in row[:width]) for row in rows[:PREVIEW_ROWS]
    )
    if header is not None:
        header = tuple(header[:width])
    return RawTable(
        path=str(path), file_type="xlsx", sheet=chosen, sheets=names, header=header,
        header_row=header_row, data=data, row_numbers=row_numbers, preview=preview,
        bad=tuple(bad), bad_count=tuple(bad_count), delimiter=None, decimal=".",
    )


def read_table(path, sheet=None) -> RawTable:
    """The table in the file at ``path`` (:class:`RawTable`): a CSV / TXT file or a sheet of
    an XLSX workbook (``sheet``: its name; default the sheet with the most rows that hold a
    number).  Raises :class:`ImportProblem` with a message for an ``.xls`` file, a file that
    cannot be read and a file without numbers."""
    ext = os.path.splitext(str(path))[1].lower()
    if ext == ".xls":
        raise ImportProblem(QCoreApplication.translate("DemandImport", ".xls files cannot be read: save as .xlsx."))
    try:
        if ext in EXCEL_EXTENSIONS:
            return _read_workbook(str(path), sheet)
        return _read_text_table(str(path))
    except ImportProblem:
        raise
    # the readers (files, csv, pandas and openpyxl, zip) raise many kinds: all are shown
    except Exception as exc:  # pylint: disable=broad-exception-caught
        raise _read_error(exc) from exc


# ---------------------------------------------------------------------------
# guessing
# ---------------------------------------------------------------------------
_SKIP = re.compile(r"peak|spitze|duration|dauer|position|\blage\b", re.I)
_DHW = re.compile(r"tww|\bdhw\b|warmwasser|warm\s*wasser|hot\s*water|trinkw|brauchw|domestic", re.I)
_NET = re.compile(r"\bnet\b|netto|net\s*load|ground\s*load|erdlast|erd-?\s*last", re.I)
_EXTRACTION = re.compile(r"entzug|entzieh|extract|entnahme", re.I)
_INJECTION = re.compile(r"einspeis|eintrag|inject|rückspeis|rueckspeis|recharge", re.I)
_HEAT = re.compile(r"heiz|heat|wärme|waerme", re.I)
_COOL = re.compile(r"kühl|kuehl|cool|kälte|kaelte|cold|klima", re.I)
_GROUND = re.compile(r"erdreich|ground|\bsonde|\bbhe\b|\bews\b|geotherm|erdwärme|erdwaerme", re.I)
_TIME = re.compile(
    r"zeit|time|datum|date|stunde|\bhour|^\s*h\s*$|\btag\b|\bday|monat|month|jahr|year|"
    r"woche|week|index|\bnr\b|\bno\b|\bnum",
    re.I,
)
_GROUND_LOAD = re.compile(r"ground\s*load|erd-?\s*last", re.I)
#: a unit in a column header: W, kW, MW, Wh, kWh, MWh (not inside a word)
_UNIT = re.compile(r"(?<![^\W\d_])([kKmM]?)[Ww]([hH]?)(?![^\W\d_])")


def _category(header: str) -> tuple:
    """``(category, evidence)`` of a column header: category "skip" (a peak, its duration or
    position), "dhw", "net", "extraction", "injection", "heat", "cool", "time" or None;
    evidence "building", "ground" or None (what the header says about the load type)."""
    text = str(header or "")
    if not text.strip():
        return None, None
    if _SKIP.search(text):
        return "skip", None
    if _DHW.search(text):
        return "dhw", None
    if _NET.search(text):
        if _HEAT.search(text) or _COOL.search(text):
            return "net", "building"
        if _EXTRACTION.search(text) or _INJECTION.search(text) or _GROUND.search(text):
            return "net", "ground"
        if _GROUND_LOAD.search(text):
            return "net", "ground"
        return "net", None
    if _EXTRACTION.search(text):
        return "extraction", "ground"
    if _INJECTION.search(text):
        return "injection", "ground"
    if _HEAT.search(text):
        return "heat", "building"
    if _COOL.search(text):
        return "cool", "building"
    if _GROUND.search(text):
        return "net", "ground"
    if _TIME.search(text):
        return "time", None
    return None, None


def _index_like(column: np.ndarray) -> bool:
    """A counter column (1, 2, 3, ... or any whole numbers with a constant positive step)."""
    if column.size < 3 or not np.all(np.isfinite(column)):
        return False
    if not np.all(column == np.round(column)):
        return False
    steps = np.diff(column)
    return bool(steps[0] > 0 and np.all(steps == steps[0]))


def _unit_of(text: str) -> Optional[str]:
    """The first unit (:data:`UNITS`) in ``text``, else None."""
    match = _UNIT.search(str(text or ""))
    if match is None:
        return None
    prefix = {"k": "k", "K": "k", "m": "M", "M": "M"}.get(match.group(1), "")
    return f"{prefix}W" + ("h" if match.group(2) else "")


def _guess_resolution(n: int, years) -> tuple:
    """``(resolution, years in the data, exact)`` of ``n`` rows."""
    found = timestep.guess_resolution(n, years)
    if found is not None:
        hours, covered = int(found[0]), int(found[1])
        return demand_model.RESOLUTION_OF_HOURS[hours], covered, True
    if 1 <= n <= MAX_ANNUAL_ROWS and n % 12:
        return "annual", n, True
    for resolution in ("hourly", "daily", "monthly"):
        per_year = VALUES_PER_YEAR[resolution]
        if n >= per_year:
            return resolution, max(1, n // per_year), False
    return "annual", max(1, n), False


def guess_spec(raw: RawTable, years=None) -> tuple:
    """``(spec, notes)``: the guessed :class:`ImportSpec` of ``raw`` for a BHE system of
    ``years`` operating years (None: not known), and notes in the app language by field:
    "resolution", "unit", "columns" ("" when there is nothing to say).

    Load type: a ground load only when no header names heating or cooling and one names the
    ground (extraction, injection, ground load).  Columns: by the header words; time-like
    columns, counters and peak columns are not used; a net column only without heating /
    cooling columns; without a header (or no known word) the first numeric column is the net
    load (as before T2).  Resolution: ``timestep.guess_resolution`` of the rows, else annual
    values for up to 100 rows that are no multiple of 12.  Unit: from the headers of the
    used columns, else kW for hourly / daily and MWh for monthly / annual values."""
    width = raw.width
    numeric = [raw.numeric(c) for c in range(width)]
    categories = [(None, None)] * width
    if raw.header is not None:
        categories = [_category(raw.header[c]) for c in range(width)]
    evidence = {kind for _cat, kind in categories if kind}
    kind = demand_model.KIND_BUILDING
    if "building" not in evidence and "ground" in evidence:
        kind = demand_model.KIND_GROUND
    mapping = {
        demand_model.KIND_BUILDING: {"heat": "heat", "cool": "cool", "dhw": "dhw", "net": "net"},
        demand_model.KIND_GROUND: {"extraction": "heat", "injection": "cool", "net": "net"},
    }[kind]
    roles = []
    for c in range(width):
        category = categories[c][0]
        role = mapping.get(category, "none") if numeric[c] else "none"
        roles.append(role)
    if any(role in ("heat", "cool") for role in roles):
        roles = ["none" if role == "net" else role for role in roles]
    notes = {"resolution": "", "unit": "", "columns": ""}
    if not any(role in ("heat", "cool", "net") for role in roles):
        for c in range(width):
            category = categories[c][0]
            if numeric[c] and category in (None, "net") and not _index_like(raw.data[:, c]):
                roles[c] = "net"
                if raw.header is None:
                    notes["columns"] = QCoreApplication.translate("DemandImport", "No header row: the first column of numbers is used as the net load.")
                else:
                    notes["columns"] = QCoreApplication.translate("DemandImport", "No column header names the load: the first column of numbers is used as the net load.")
                break
    resolution, data_years, exact = _guess_resolution(raw.n_rows, years)
    description = f"{resolution_name(resolution)}, {years_text(data_years)}"
    if exact:
        text = QCoreApplication.translate("DemandImport", "Detected from %1 rows: %2. Please check.")
    else:
        text = QCoreApplication.translate("DemandImport", "%1 rows fit no resolution exactly: %2 assumed. Please check.")
    notes["resolution"] = table_import.fill(text, raw.n_rows, description)
    unit, source = None, None
    used = [c for c in range(width) if roles[c] != "none"]
    if raw.header is not None:
        for c in used + [c for c in range(width) if c not in used]:
            unit = _unit_of(raw.header[c])
            if unit is not None:
                source = raw.header[c]
                break
    if unit is None:
        unit = "kW" if resolution in ("hourly", "daily") else "MWh"
        notes["unit"] = QCoreApplication.translate("DemandImport", "No unit in the column headers: please check.")
    else:
        notes["unit"] = QCoreApplication.translate("DemandImport", "From the column headers („%1“).").replace("%1", str(source).strip())
    operating = int(years) if years else 0
    spec = ImportSpec(
        kind=kind,
        resolution=resolution,
        years=int(data_years),
        repeat=bool(operating and 2 <= data_years < operating),
        unit=unit,
        roles=tuple(roles),
        sign=1,
        curve=_default_curve() if resolution == "annual" else None,
    )
    return spec, notes


def _default_curve() -> str:
    from database.load_templates import SHIPPED

    return SHIPPED[0]["name"]


# ---------------------------------------------------------------------------
# fitting the years
# ---------------------------------------------------------------------------
def template_split(heat_share, cool_share, heat_mwh, cool_mwh) -> tuple:
    """``(heating, cooling)``: one year of monthly mean power [W], each zero or greater.

    A month's share of the annual energy [MWh], spread over 730 h.  A month may have
    both, so heating and cooling are kept apart and each annual total stays as entered;
    the stored profile is heating minus cooling.  A total for a curve without shares of
    its kind raises a ValueError.
    """
    heat = np.zeros(12, dtype=float)
    cool = np.zeros(12, dtype=float)
    if heat_mwh > 0:
        share = np.asarray(heat_share, dtype=float)
        if not share.sum() > 0:
            raise ValueError("the curve has no heating months")
        heat = share / share.sum() * (heat_mwh * 1e6) / timestep.MONTH_HOURS
    if cool_mwh > 0:
        share = np.asarray(cool_share, dtype=float)
        if not share.sum() > 0:
            raise ValueError("the curve has no cooling months")
        cool = share / share.sum() * (cool_mwh * 1e6) / timestep.MONTH_HOURS
    return heat, cool


def partial_values(values, resolution: str, *, years, repeat: bool):
    """The whole years (2 or more, fewer than the ``years`` operating years) of ``values``
    for data over the whole simulation when ``repeat`` is on: every year with 29 February
    kept whole, else the first whole years (the rest is ignored).  None otherwise."""
    if not repeat:
        return None
    per_year = VALUES_PER_YEAR[resolution]
    operating = int(years or 0)
    count = len(values)
    leap = LEAP_VALUES.get(resolution)
    if leap and count % leap == 0 and 2 <= count // leap < operating:
        return values
    whole = count // per_year
    if whole < 2 or whole >= operating:
        return None
    return values[: whole * per_year]


def fit_values(values, resolution: str, *, one_year: bool, years, repeat: bool) -> tuple:
    """``(values kept, values needed)`` of data in ``resolution`` for one year
    (``one_year``) or the whole simulation of ``years`` operating years.

    The first ``needed`` values are kept, more are ignored (leap-year data, 8784 hourly or
    366 daily values per year, is kept whole).  Fewer values for the whole simulation:
    with ``repeat`` the whole years they hold (2 or more, :func:`partial_values`).  Kept is
    None when there are too few values; both are None for the whole simulation when the
    operating years are not known."""
    per_year = VALUES_PER_YEAR[resolution]
    leap = LEAP_VALUES.get(resolution)
    count = len(values)
    if one_year:
        needed = per_year
        if count == needed or (leap and count == leap):
            return values, needed
    else:
        if not years or int(years) < 1:
            return None, None
        needed = per_year * int(years)
        if count == needed or (leap and count == leap * int(years)):
            return values, needed
        if count < needed:
            return partial_values(values, resolution, years=years, repeat=repeat), needed
    if count < needed:
        return None, needed
    return values[:needed], needed


# ---------------------------------------------------------------------------
# applying
# ---------------------------------------------------------------------------
def _curve(curve) -> tuple:
    """``(name, heating shares, cooling shares)`` of a load template (a dict with "name",
    "heat", "cool" or a name of ``database.load_templates.load_templates``)."""
    if isinstance(curve, dict):
        name = str(curve.get("name") or "")
        return name, list(curve.get("heat") or []), list(curve.get("cool") or [])
    from database.load_templates import load_templates

    name = str(curve or "")
    for item in load_templates():
        if item["name"] == name:
            return name, list(item["heat"]), list(item["cool"])
    text = QCoreApplication.translate("DemandImport", "Unknown load template: %1")
    raise ImportProblem(text.replace("%1", name or "–"))


def _curve_problem(name: str, heating: bool) -> str:
    if heating:
        text = QCoreApplication.translate("DemandImport", "The curve „%1“ has no heating months.")
    else:
        text = QCoreApplication.translate("DemandImport", "The curve „%1“ has no cooling months.")
    return text.replace("%1", name)


def _bad_cells_text(raw: RawTable, columns) -> str:
    """The cells that are not numbers in ``columns``: "" when there are none."""
    found, total = [], 0
    for c in columns:
        total += raw.bad_count[c]
        name = raw.column_name(c)
        for row, text in raw.bad[c]:
            cell = text if str(text).strip() else QCoreApplication.translate("DemandImport", "empty")
            found.append((row, f"{name}: „{cell}“"))
    if not total:
        return ""
    found.sort(key=lambda item: item[0])
    found = found[:BAD_KEEP]
    heading = QCoreApplication.translate("DemandImport", "Cells that are not numbers in the columns used (%1):")
    if raw.file_type == "xlsx":
        line_text = QCoreApplication.translate("DemandImport", "Row %1: %2")
    else:
        line_text = QCoreApplication.translate("DemandImport", "Line %1: %2")
    lines = [table_import.fill(heading, total)]
    lines += [table_import.fill(line_text, row, text) for row, text in found]
    if total > len(found):
        more = QCoreApplication.translate("DemandImport", "… and %1 more.")
        lines.append(table_import.fill(more, total - len(found)))
    return "\n".join(lines)


def _prepare(raw: RawTable, spec: ImportSpec, years, path):
    """``(problems, result)``: the blocking problems, else the :class:`ImportResult`."""
    if spec.kind not in (demand_model.KIND_BUILDING, demand_model.KIND_GROUND):
        raise ValueError(f"unknown load type {spec.kind!r}")
    if spec.resolution not in RESOLUTIONS:
        raise ValueError(f"unknown resolution {spec.resolution!r}")
    if spec.unit not in UNITS:
        raise ValueError(f"unknown unit {spec.unit!r}")
    building = spec.kind == demand_model.KIND_BUILDING
    roles = list(spec.roles)[: raw.width] + ["none"] * max(0, raw.width - len(spec.roles))
    if not building:
        roles = ["none" if role == "dhw" else role for role in roles]
    columns = {role: [c for c, r in enumerate(roles) if r == role] for role in ROLES}
    problems = []
    if not (columns["heat"] or columns["cool"] or columns["net"]):
        problems.append(QCoreApplication.translate("DemandImport", "Choose a column for heating, cooling or the net load."))
    elif columns["net"] and (columns["heat"] or columns["cool"]):
        problems.append(QCoreApplication.translate("DemandImport", "Use either a net column or heating and cooling columns."))
    annual = spec.resolution == "annual"
    if annual and spec.unit in POWER_UNITS:
        problems.append(QCoreApplication.translate("DemandImport", "Annual values need kWh or MWh."))
    used = [c for c, role in enumerate(roles) if role != "none"]
    bad = _bad_cells_text(raw, used)
    if bad:
        problems.append(bad)
    if problems:
        return problems, None

    messages = []

    def column_sum(role, amounts):
        total = np.zeros(raw.n_rows)
        for c in columns[role]:
            values = raw.data[:, c]
            if amounts and np.any(values > 0) and np.any(values < 0):
                text = QCoreApplication.translate("DemandImport", "Column %1 has positive and negative values: their amounts are used.")
                messages.append(text.replace("%1", raw.column_name(c)))
            total = total + (np.abs(values) if amounts else values)
        return total

    if columns["net"]:
        net = column_sum("net", False) * (-1.0 if spec.sign < 0 else 1.0)
        heat = np.where(net > 0, net, 0.0)
        cool = np.where(net < 0, -net, 0.0)
    else:
        heat = column_sum("heat", True)
        cool = column_sum("cool", True)
        net = None
    dhw = column_sum("dhw", True) if columns["dhw"] else None

    # the years: the first values for one year, all operating years or the whole years
    one_year = int(spec.years) <= 1
    count = raw.n_rows
    kept, needed = fit_values(np.arange(count), spec.resolution, one_year=one_year, years=years,
                              repeat=bool(spec.repeat))
    if needed is None:
        return [years_unknown_text(spec.resolution)], None
    if kept is None:
        return [short_text(count, spec.resolution, needed, one_year=one_year,
                           repeat=bool(spec.repeat))], None
    n_kept = len(kept)
    if n_kept < count:
        messages.insert(0, cut_text(count, spec.resolution, n_kept, one_year=one_year))
    heat, cool = heat[:n_kept], cool[:n_kept]
    net = None if net is None else net[:n_kept]
    dhw = None if dhw is None else dhw[:n_kept]

    curve_name = None
    if annual:
        curve_name, heat_share, cool_share = _curve(spec.curve)
        factor = ENERGY_UNITS[spec.unit] / 1e6  # MWh per value
        heat_w, cool_w, dhw_w = [], [], []
        for y in range(n_kept):
            heat_mwh, cool_mwh = float(heat[y]) * factor, float(cool[y]) * factor
            try:
                month_heat, month_cool = template_split(heat_share, cool_share, heat_mwh, cool_mwh)
            except ValueError:
                return [_curve_problem(curve_name, heat_mwh > 0 and not sum(heat_share) > 0)], None
            heat_w.append(month_heat)
            cool_w.append(month_cool)
            if dhw is not None:
                dhw_w.append(np.full(12, float(dhw[y]) * factor * 1e6 / timestep.HOURS_PER_YEAR))
        heat_w, cool_w = np.concatenate(heat_w), np.concatenate(cool_w)
        dhw_w = np.concatenate(dhw_w) if dhw is not None else None
        values = heat_w - cool_w
        stored_resolution = "monthly"
    else:
        hours = HOURS[spec.resolution]
        if spec.unit in POWER_UNITS:
            factor = POWER_UNITS[spec.unit]
            to_w = lambda v: v * factor  # noqa: E731
        else:
            factor = ENERGY_UNITS[spec.unit]
            to_w = lambda v: v * factor / hours  # noqa: E731
        heat_w, cool_w = to_w(heat), to_w(cool)
        dhw_w = None if dhw is None else to_w(dhw)
        values = to_w(net) if net is not None else heat_w - cool_w
        stored_resolution = spec.resolution
    both = bool(np.any((heat_w > 0) & (cool_w > 0)))
    stored_years = 1 if one_year else max(1, len(values) // VALUES_PER_YEAR[stored_resolution])
    leap = LEAP_VALUES.get(stored_resolution)
    if leap and len(values) % leap == 0 and len(values) // leap >= 1:
        stored_years = len(values) // leap
    partial = (not one_year and years and 2 <= stored_years < int(years))

    # year 1 as the run uses it (29 February dropped)
    hours_per_value = HOURS[stored_resolution]
    per_year = timestep.HOURS_PER_YEAR // hours_per_value

    def year1_mwh(series):
        if series is None:
            return None
        first = timestep.guess_drop_leap_day(series, years)[0][:per_year]
        return float(np.sum(first)) * hours_per_value / 1e6

    totals = {"heat": year1_mwh(heat_w), "cool": year1_mwh(cool_w),
              "dhw": year1_mwh(dhw_w) if building else None}

    labels = {}
    for role in ("heat", "cool", "dhw", "net"):
        if columns[role]:
            labels[role] = " + ".join(raw.column_name(c) for c in columns[role])
    record = {
        "origin": "file",
        "file": os.path.basename(str(path)) if path else os.path.basename(raw.path),
        "resolution": spec.resolution,
        "years": int(stored_years),
        "kind": spec.kind,
        "columns": labels,
        "unit": spec.unit,
        "rows": raw.n_rows,
        "date": _dt.date.today().isoformat(),
    }
    if raw.sheet is not None:
        record["sheet"] = raw.sheet
    if columns["net"]:
        record["sign"] = -1 if spec.sign < 0 else 1
    if annual:
        record["curve"] = curve_name
    keys = {
        "source": spec.kind,
        "profile_values": [float(v) for v in values],
        "profile_heat": [float(v) for v in heat_w] if both else None,
        "profile_cool": [float(v) for v in cool_w] if both else None,
        "profile_path": str(path) if path else raw.path,
        "template_name": None,
        "repeat_last_year": True if partial and spec.repeat else None,
        "resolution": f"{stored_resolution}_{'1' if one_year else 'sim'}",
        demand_model.DHW_PROFILE_KEY: None,
        demand_model.DHW_SOURCE_KEY: None,
        demand_model.IMPORT_KEY: record,
    }
    if building and dhw_w is not None:
        keys["dhw"] = True
        keys[demand_model.DHW_SOURCE_KEY] = "profile"
        keys[demand_model.DHW_PROFILE_KEY] = [float(v) for v in dhw_w]
    result = ImportResult(
        keys=keys,
        record=record,
        messages=tuple(messages),
        totals=totals,
        n_values=len(values),
        hours_per_value=hours_per_value,
        years=int(stored_years),
    )
    return [], result


def problems(raw: RawTable, spec: ImportSpec, years=None) -> list:
    """What blocks the import of ``raw`` as ``spec`` for ``years`` operating years: the texts
    of :class:`ImportProblem` (empty when :func:`apply_spec` works)."""
    try:
        found, _result = _prepare(raw, spec, years, raw.path)
    except ImportProblem as exc:
        return list(exc.problems)
    return found


def apply_spec(raw: RawTable, spec: ImportSpec, years=None, *, path=None) -> ImportResult:
    """The demand keys of ``raw`` imported as ``spec`` for a BHE system of ``years``
    operating years (:class:`ImportResult`; ``path``: the file, stored as ``profile_path``
    and its name in the record; default ``raw.path``).

    Raises :class:`ImportProblem` (Import stays disabled) when no column is used for
    heating, cooling or the net load, a net column is used with heating or cooling columns,
    annual values have a power unit, a used column has a cell that is not a number (the
    first 10 are listed), the values are too few for one year or the whole simulation
    (:func:`short_text`), the operating years are not known for data over several years,
    or the template curve of annual values lacks the months of a load type."""
    found, result = _prepare(raw, spec, years, path if path else raw.path)
    if found:
        raise ImportProblem(found)
    return result


def _amount(value) -> Optional[float]:
    """An annual total from a field: 0 when blank, None when not a finite number."""
    if value is None or str(value).strip() == "":
        return 0.0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if math.isfinite(value) else None
    return table_import.number(value)


def template_result(curve, heat_mwh, cool_mwh, kind, *, edited: bool = False) -> ImportResult:
    """The demand keys of a load template: ``curve`` (a dict with "name", "heat", "cool" or a
    template name) spreads the annual totals ``heat_mwh`` / ``cool_mwh`` [MWh/a, building or
    ground load as ``kind`` says] over 12 months (:func:`template_split`).  Raises
    :class:`ImportProblem` for a total below 0 or not a number, no total, or a total of a
    type the curve has no months for.

    Batch P1 (V-01a): ``edited`` - the curve's shares were edited in the template window
    (``curve`` is a dict with them, e.g. in %): the ``import`` record then also keeps them,
    ``"distribution": {"heat": [12], "cool": [12]}`` and ``"edited": True`` (display only;
    the record is no run input)."""
    name, heat_share, cool_share = _curve(curve)
    heat, cool = _amount(heat_mwh), _amount(cool_mwh)
    if heat is None or cool is None or heat < 0 or cool < 0 or (heat == 0 and cool == 0):
        raise ImportProblem(QCoreApplication.translate("DemandImport", "Enter a heating or a cooling total."))
    if heat > 0 and not sum(heat_share) > 0:
        raise ImportProblem(_curve_problem(name, True))
    if cool > 0 and not sum(cool_share) > 0:
        raise ImportProblem(_curve_problem(name, False))
    heat_w, cool_w = template_split(heat_share, cool_share, heat, cool)
    both = bool(np.any((heat_w > 0) & (cool_w > 0)))
    if kind != demand_model.KIND_BUILDING:
        kind = demand_model.KIND_GROUND
    record = {
        "origin": "template",
        "template": name,
        "kind": kind,
        "heat_mwh": float(heat),
        "cool_mwh": float(cool),
        "date": _dt.date.today().isoformat(),
    }
    if edited:
        record["distribution"] = {
            "heat": [float(v) for v in heat_share],
            "cool": [float(v) for v in cool_share],
        }
        record["edited"] = True
    keys = {
        "source": kind,
        "profile_values": [float(v) for v in heat_w - cool_w],
        "profile_heat": [float(v) for v in heat_w] if both else None,
        "profile_cool": [float(v) for v in cool_w] if both else None,
        "profile_path": None,
        "template_name": name,
        "repeat_last_year": None,
        "resolution": "monthly_1",
        demand_model.DHW_PROFILE_KEY: None,
        demand_model.DHW_SOURCE_KEY: None,
        demand_model.IMPORT_KEY: record,
    }
    return ImportResult(
        keys=keys,
        record=record,
        messages=(),
        totals={"heat": float(heat), "cool": float(cool), "dhw": None},
        n_values=12,
        hours_per_value=timestep.MONTH_HOURS,
        years=1,
    )


__all__ = [
    "RESOLUTIONS",
    "HOURS",
    "VALUES_PER_YEAR",
    "LEAP_VALUES",
    "POWER_UNITS",
    "ENERGY_UNITS",
    "UNITS",
    "ROLES",
    "BUILDING_ROLES",
    "GROUND_ROLES",
    "PREVIEW_ROWS",
    "ImportProblem",
    "RawTable",
    "ImportSpec",
    "ImportResult",
    "resolution_name",
    "option_name",
    "role_name",
    "years_text",
    "years_unknown_text",
    "short_text",
    "cut_text",
    "totals_text",
    "read_table",
    "guess_spec",
    "template_split",
    "partial_values",
    "fit_values",
    "problems",
    "apply_spec",
    "template_result",
]
