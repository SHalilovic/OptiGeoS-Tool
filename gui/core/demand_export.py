# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export of the demand window's table (CSV, XLSX) and chart (PNG, SVG, PDF) (batch T2).

Qt-free apart from the translations (context "DemandExport"); the demand window asks for
the file and shows the messages (:func:`saved_text`, :func:`failed_text`, as
``gui.core.summary_export`` words them).

Both sides of the load are exported at the view's resolution and period
(:func:`table_rows`), from the run's series (29 February dropped, 730-h months):

* hourly / daily: Year, Hour (Day), Month, Heating, Cooling, Hot water [kW, mean power] and
  the Ground load [kW] the run uses (net per step, hot water included);
* monthly: Year, Month, Heating, Cooling, Hot water, Extraction, Injection [MWh] (the
  ground side as the sums of the positive and of the negative steps) and the peaks of
  heating and cooling (the monthly table's peak, its duration and position for monthly
  data; the highest power of the month for hourly or daily data) [kW, h];
* annual: the energies per operating year [MWh] and its peak extraction / injection [kW].

A ground load has no Heating / Cooling columns; Hot water only while it is on.  A ground
load with hot water has its ground columns twice: Ground load (Extraction, Injection) as
entered, without the hot water, and "… with hot water", the run's (the import assistant
reads the hot-water columns as no load of a ground load, so a re-import with hot water
still on counts it once).  Hourly and
daily exports of the whole simulation cover the stored years, monthly and annual ones all
operating years (one year of data repeated, "Repeat the last year" applied).  The column
headers name the load and its unit, so the import assistant reads an export again.  CSV is
German (``;`` and a decimal comma) or English (``,`` and a point), UTF-8 with BOM; an XLSX
workbook holds the sheets "Load profile", "Monthly values" and "Settings" (:func:`workbook`;
written by the app's own XLSX writer, :mod:`gui.core.xlsx_writer`, batch T3: 50 years of
hourly values in about 5 s instead of about 50 s with openpyxl).
"""

from __future__ import annotations

import csv
import datetime as _dt
import math
import os
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from backend.models import timestep
from gui.core import demand_model, monthly_table, paths, xlsx_writer

#: the resolutions of an export
RESOLUTIONS = ("hourly", "daily", "monthly", "annual")
#: the period "whole simulation" (else a year number from 1)
PERIOD_ALL = "all"
#: CSV styles: (separator, decimal mark)
CSV_STYLES = {"de": (";", ","), "en": (",", ".")}
#: the table and chart formats (file name extensions)
TABLE_FORMATS = ("csv", "xlsx")
CHART_FORMATS = ("png", "svg", "pdf")
#: resolution of a PNG chart [dpi]
PNG_DPI = 200
#: significant digits of a number in a CSV file (a re-import is exact to 1e-12)
CSV_DIGITS = 12

_POSITIONS = {
    "end": QT_TRANSLATE_NOOP("DemandExport", "End of month"),
    "middle": QT_TRANSLATE_NOOP("DemandExport", "Middle of month"),
    "start": QT_TRANSLATE_NOOP("DemandExport", "Start of month"),
}
_FILE_RESOLUTIONS = {
    "hourly": QT_TRANSLATE_NOOP("DemandExport", "hourly"),
    "daily": QT_TRANSLATE_NOOP("DemandExport", "daily"),
    "monthly": QT_TRANSLATE_NOOP("DemandExport", "monthly"),
    "annual": QT_TRANSLATE_NOOP("DemandExport", "annual"),
}
_ORIGINS = {
    "file": QT_TRANSLATE_NOOP("DemandExport", "Imported file"),
    "template": QT_TRANSLATE_NOOP("DemandExport", "Load template"),
    "table": QT_TRANSLATE_NOOP("DemandExport", "Monthly table (entered values)"),
    "saved": QT_TRANSLATE_NOOP("DemandExport", "Saved profile"),
    "none": QT_TRANSLATE_NOOP("DemandExport", "No load data"),
}
_RESOLUTION_NAMES = {
    "hourly": QT_TRANSLATE_NOOP("DemandExport", "Hourly values"),
    "daily": QT_TRANSLATE_NOOP("DemandExport", "Daily values"),
    "monthly": QT_TRANSLATE_NOOP("DemandExport", "Monthly values"),
    "annual": QT_TRANSLATE_NOOP("DemandExport", "Annual values"),
}


@dataclass(frozen=True)
class _Series:
    """The run's series of a demand (29 February dropped) [W per value]; ``entered``: the
    ground load as entered (without the hot water) of a ground load with hot water, else
    None (``ground`` is then the same)."""

    kind: str
    hours: int
    per_year: int
    stored_years: int
    heat: np.ndarray
    cool: np.ndarray
    dhw: Optional[np.ndarray]
    ground: np.ndarray
    repeat: bool
    entered: Optional[np.ndarray] = None


def _series(demand, years) -> _Series:
    demand = demand or {}
    values = demand.get("profile_values")
    arr = np.asarray(values if values is not None else [], dtype=float).ravel()
    if not arr.size:
        raise ValueError(QCoreApplication.translate("DemandExport", "There is no load profile to export."))
    found = timestep.guess_resolution(arr.size, years)
    if found is None:
        text = QCoreApplication.translate("DemandExport", "The load profile has %1 values: it is no hourly, daily or monthly profile.")
        raise ValueError(text.replace("%1", str(arr.size)))
    split = demand_model.profile_split(demand, arr.size)
    parts = demand_model.building_parts(demand, arr, split)
    ground = demand_model.ground_load(demand, arr, split, years=years)

    def drop(series):
        return timestep.guess_drop_leap_day(series, years)[0]

    hours = int(found[0])
    per_year = timestep.HOURS_PER_YEAR // hours
    heat = drop(parts.heat_w)
    dhw = drop(parts.dhw_w) if demand_model.dhw_building_w(demand, arr.size) is not None else None
    kind = demand_model.kind_of(demand)
    entered = None
    if kind == demand_model.KIND_GROUND and dhw is not None:
        # the stored ground load (extraction − injection, as ground_load takes it)
        entered = drop(parts.heat_w - parts.cool_w)
    return _Series(
        kind=kind,
        hours=hours,
        per_year=per_year,
        stored_years=max(1, heat.size // per_year),
        heat=heat,
        cool=drop(parts.cool_w),
        dhw=dhw,
        ground=drop(ground),
        repeat=bool(demand.get("repeat_last_year")),
        entered=entered,
    )


def _extended(series: _Series, values: np.ndarray, years) -> tuple:
    """``(values over the operating years, years)``: one stored year repeated, the last year
    repeated with "Repeat the last year" (2 to N − 1 stored years), else as stored."""
    operating = int(years) if years else series.stored_years
    stored = series.stored_years
    if stored == 1 and operating > 1:
        return np.tile(values, operating), operating
    if series.repeat and 2 <= stored < operating:
        last = values[-series.per_year:]
        return np.concatenate([values, np.tile(last, operating - stored)]), operating
    return values, stored


def _selection(series: _Series, resolution: str, period, years) -> tuple:
    """``(first year, number of years, {name: values})`` of the period: a year (1-based) of
    the series over the operating years, or the whole simulation (hourly / daily: the
    stored years; monthly / annual: all operating years)."""
    whole = period is None or period == PERIOD_ALL
    names = ("heat", "cool", "dhw", "ground", "entered")
    arrays = {name: getattr(series, name) for name in names}
    count = series.stored_years
    if not whole or resolution in ("monthly", "annual"):
        extended = {}
        for name, values in arrays.items():
            if values is None:
                extended[name] = None
            else:
                extended[name], count = _extended(series, values, years)
        arrays = extended
    if whole:
        return 1, count, arrays
    year = int(period)
    if not 1 <= year <= count:
        text = QCoreApplication.translate("DemandExport", "Year %1 is not part of the load profile (years 1 to %2).")
        raise ValueError(text.replace("%1", str(year)).replace("%2", str(count)))
    part = slice((year - 1) * series.per_year, year * series.per_year)
    return year, 1, {name: None if v is None else v[part] for name, v in arrays.items()}


def _kw(values) -> list:
    return [None if v is None else float(v) / 1e3 for v in values]


def _mwh(values) -> list:
    return [float(v) for v in values]


def _headers_power(series: _Series, step: str) -> list:
    out = [QCoreApplication.translate("DemandExport", "Year"), step,
           QCoreApplication.translate("DemandExport", "Month")]
    if series.kind == demand_model.KIND_BUILDING:
        out += [QCoreApplication.translate("DemandExport", "Heating [kW]"),
                QCoreApplication.translate("DemandExport", "Cooling [kW]")]
    if series.dhw is not None:
        out.append(QCoreApplication.translate("DemandExport", "Hot water [kW]"))
    out.append(QCoreApplication.translate("DemandExport", "Ground load [kW]"))
    if series.entered is not None:
        out.append(QCoreApplication.translate("DemandExport", "Ground load with hot water [kW]"))
    return out


def _power_rows(series, first_year, arrays, target) -> list:
    """Hourly or daily rows: mean power per step [kW]."""
    columns = []
    agg = {name: None if v is None else demand_model.aggregate(v, series.hours, target)
           for name, v in arrays.items()}
    steps = agg["ground"].size
    per_year = timestep.HOURS_PER_YEAR // target
    index = np.arange(steps)
    within = index % per_year
    columns.append((first_year + index // per_year).tolist())
    columns.append((within + 1).tolist())
    columns.append(((within * 12) // per_year + 1).tolist())
    if series.kind == demand_model.KIND_BUILDING:
        columns += [_kw(agg["heat"]), _kw(agg["cool"])]
    if agg["dhw"] is not None:
        columns.append(_kw(agg["dhw"]))
    if agg["entered"] is not None:  # a ground load with hot water: as entered, then the run's
        columns.append(_kw(agg["entered"]))
    columns.append(_kw(agg["ground"]))
    return [list(row) for row in zip(*columns)]


def _peak_labels(series: _Series) -> list:
    if series.kind == demand_model.KIND_BUILDING:
        return [QCoreApplication.translate("DemandExport", "Heating peak [kW]"),
                QCoreApplication.translate("DemandExport", "Heating peak duration [h]"),
                QCoreApplication.translate("DemandExport", "Heating peak position"),
                QCoreApplication.translate("DemandExport", "Cooling peak [kW]"),
                QCoreApplication.translate("DemandExport", "Cooling peak duration [h]"),
                QCoreApplication.translate("DemandExport", "Cooling peak position")]
    return [QCoreApplication.translate("DemandExport", "Extraction peak [kW]"),
            QCoreApplication.translate("DemandExport", "Extraction peak duration [h]"),
            QCoreApplication.translate("DemandExport", "Extraction peak position"),
            QCoreApplication.translate("DemandExport", "Injection peak [kW]"),
            QCoreApplication.translate("DemandExport", "Injection peak duration [h]"),
            QCoreApplication.translate("DemandExport", "Injection peak position")]


def _position_text(position) -> str:
    source = _POSITIONS.get(position)
    return str(position) if source is None else QCoreApplication.translate("DemandExport", source)


def _month_peaks(demand, series: _Series, arrays, months: int) -> Optional[list]:
    """Per month of the selection: [heat kW, hours, position, cool kW, hours, position], or
    None when there is nothing to show (monthly data without peaks)."""
    if series.hours == timestep.MONTH_HOURS:
        peaks = monthly_table.read_peaks(demand)
        if not any(peaks[kind] for kind in monthly_table.KINDS):
            return None
        rows = []
        for i in range(months):
            row = []
            for kind in monthly_table.KINDS:
                peak = peaks[kind].get(i % 12 + 1)
                if peak is None:
                    row += [None, None, None]
                else:
                    row += [float(peak.power_w) / 1e3, peak.hours, _position_text(peak.position)]
            rows.append(row)
        return rows
    heat_max = demand_model.bucket_peaks(arrays["heat"], series.hours, "monthly")[0]
    cool_max = demand_model.bucket_peaks(arrays["cool"], series.hours, "monthly")[0]
    return [[float(heat_max[i]) / 1e3, series.hours, None,
             float(cool_max[i]) / 1e3, series.hours, None] for i in range(months)]


def _monthly_rows(demand, series, first_year, arrays) -> tuple:
    headers = [QCoreApplication.translate("DemandExport", "Year"),
               QCoreApplication.translate("DemandExport", "Month")]
    columns = []
    building = series.kind == demand_model.KIND_BUILDING
    if building:
        headers += [QCoreApplication.translate("DemandExport", "Heating [MWh]"),
                    QCoreApplication.translate("DemandExport", "Cooling [MWh]")]
        columns += [_mwh(demand_model.energies(arrays["heat"], series.hours, "monthly")[0]),
                    _mwh(demand_model.energies(arrays["cool"], series.hours, "monthly")[0])]
    if arrays["dhw"] is not None:
        headers.append(QCoreApplication.translate("DemandExport", "Hot water [MWh]"))
        columns.append(_mwh(demand_model.energies(arrays["dhw"], series.hours, "monthly")[0]))
    extraction, injection = demand_model.energies(arrays["ground"], series.hours, "monthly")
    if arrays["entered"] is not None:  # a ground load with hot water: as entered, then the run's
        entered = demand_model.energies(arrays["entered"], series.hours, "monthly")
        headers += [QCoreApplication.translate("DemandExport", "Extraction [MWh]"),
                    QCoreApplication.translate("DemandExport", "Injection [MWh]"),
                    QCoreApplication.translate("DemandExport", "Extraction with hot water [MWh]"),
                    QCoreApplication.translate("DemandExport", "Injection with hot water [MWh]")]
        columns += [_mwh(entered[0]), _mwh(entered[1])]
    else:
        headers += [QCoreApplication.translate("DemandExport", "Extraction [MWh]"),
                    QCoreApplication.translate("DemandExport", "Injection [MWh]")]
    columns += [_mwh(extraction), _mwh(injection)]
    months = extraction.size
    index = np.arange(months)
    rows = [[first_year + int(i) // 12, int(i) % 12 + 1] for i in index]
    for r, row in enumerate(rows):
        row.extend(column[r] for column in columns)
    peaks = _month_peaks(demand, series, arrays, months)
    if peaks is not None:
        headers += _peak_labels(series)
        for row, extra in zip(rows, peaks):
            row.extend(extra)
    return headers, rows


def _pulse_loads(demand, series: _Series, years) -> Optional[tuple]:
    """``(heat_load_w, cool_load_w)`` of the monthly table's peaks over the operating years
    of a monthly profile (ground side, NaN without a peak), or None."""
    if series.hours != timestep.MONTH_HOURS or not monthly_table.has_peaks(demand):
        return None
    _values, count = _extended(series, series.ground, years)
    n = 12 * count
    try:
        g_heat, g_cool, dhw = demand_model.peak_factors(demand, n)
        conv = demand_model.conversion(demand)
        found = monthly_table.peak_loads(
            demand, n, cop=conv.cop or demand_model.FALLBACK_COP,
            eer=conv.eer or demand_model.FALLBACK_EER, dhw_w=dhw, factors=(g_heat, g_cool))
    except ValueError:
        return None
    if found is None:
        return None
    return found.heat_load_w, found.cool_load_w


def _annual_rows(demand, series, first_year, arrays, years) -> tuple:
    headers = [QCoreApplication.translate("DemandExport", "Year")]
    columns = []
    if series.kind == demand_model.KIND_BUILDING:
        headers += [QCoreApplication.translate("DemandExport", "Heating [MWh]"),
                    QCoreApplication.translate("DemandExport", "Cooling [MWh]")]
        columns += [_mwh(demand_model.energies(arrays["heat"], series.hours, "annual")[0]),
                    _mwh(demand_model.energies(arrays["cool"], series.hours, "annual")[0])]
    if arrays["dhw"] is not None:
        headers.append(QCoreApplication.translate("DemandExport", "Hot water [MWh]"))
        columns.append(_mwh(demand_model.energies(arrays["dhw"], series.hours, "annual")[0]))
    extraction, injection = demand_model.energies(arrays["ground"], series.hours, "annual")
    means_ext, means_inj = demand_model.bucket_peaks(arrays["ground"], series.hours, "annual")
    # a monthly mean is no peak: monthly data has one only from the monthly table (an empty
    # cell otherwise, as demand_model.summary)
    monthly = series.hours == timestep.MONTH_HOURS
    peak_ext = [None if monthly else float(v) for v in means_ext]
    peak_inj = [None if monthly else float(v) for v in means_inj]
    pulses = _pulse_loads(demand, series, years)
    if pulses is not None:
        heat_load, cool_load = pulses
        for i in range(extraction.size):
            part = slice(12 * (first_year - 1 + i), 12 * (first_year + i))
            heat, cool = heat_load[part], cool_load[part]
            if np.any(np.isfinite(heat)):
                peak_ext[i] = max(float(means_ext[i]), float(np.nanmax(heat)))
            if np.any(np.isfinite(cool)):
                peak_inj[i] = max(float(means_inj[i]), float(-np.nanmin(cool)))
    if arrays["entered"] is not None:  # a ground load with hot water: as entered, then the run's
        entered = demand_model.energies(arrays["entered"], series.hours, "annual")
        headers += [QCoreApplication.translate("DemandExport", "Extraction [MWh]"),
                    QCoreApplication.translate("DemandExport", "Injection [MWh]"),
                    QCoreApplication.translate("DemandExport", "Extraction with hot water [MWh]"),
                    QCoreApplication.translate("DemandExport", "Injection with hot water [MWh]"),
                    QCoreApplication.translate("DemandExport", "Peak extraction with hot water [kW]"),
                    QCoreApplication.translate("DemandExport", "Peak injection with hot water [kW]")]
        columns += [_mwh(entered[0]), _mwh(entered[1])]
    else:
        headers += [QCoreApplication.translate("DemandExport", "Extraction [MWh]"),
                    QCoreApplication.translate("DemandExport", "Injection [MWh]"),
                    QCoreApplication.translate("DemandExport", "Peak extraction [kW]"),
                    QCoreApplication.translate("DemandExport", "Peak injection [kW]")]
    columns += [_mwh(extraction), _mwh(injection), _kw(peak_ext), _kw(peak_inj)]
    rows = []
    for i in range(extraction.size):
        rows.append([first_year + i] + [column[i] for column in columns])
    return headers, rows


def table_rows(demand, *, resolution, period, years) -> tuple:
    """``(headers, rows)`` of the export of ``demand`` at ``resolution`` (one of
    :data:`RESOLUTIONS`) for ``period`` (a year from 1, or :data:`PERIOD_ALL` / None for the
    whole simulation) of a BHE system of ``years`` operating years (None: not known; the
    stored years are used).  Numbers are floats (kW or MWh), whole numbers (year, step,
    month, duration) ints, an empty cell None.  ValueError without a profile of a known
    length or for a year outside the profile."""
    if resolution not in RESOLUTIONS:
        raise ValueError(f"unknown resolution {resolution!r}")
    series = _series(demand, years)
    first_year, _count, arrays = _selection(series, resolution, period, years)
    if resolution in ("hourly", "daily"):
        target = demand_model.VIEW_RESOLUTIONS[resolution]
        if resolution == "hourly":
            step = QCoreApplication.translate("DemandExport", "Hour")
        else:
            step = QCoreApplication.translate("DemandExport", "Day")
        return _headers_power(series, step), _power_rows(series, first_year, arrays, target)
    if resolution == "monthly":
        return _monthly_rows(demand, series, first_year, arrays)
    return _annual_rows(demand, series, first_year, arrays, years)


# ---------------------------------------------------------------------------
# settings sheet
# ---------------------------------------------------------------------------
def _fmt(value) -> str:
    if value is None:
        return ""
    return f"{float(value):g}"


def _app_version() -> str:
    try:
        from backend.io import run_log

        return str(run_log.environment().get("app") or "")
    # the version comes from git (a subprocess); without it the row stays empty
    except Exception:  # pylint: disable=broad-exception-caught
        return ""


def settings_rows(demand, *, years=None, app_version=None) -> tuple:
    """``(headers, rows)`` of the sheet "Settings": the data's origin and assignment (the
    ``import`` record or what the stored keys say) and the conversion to ground load, the
    export date and the app version (``app_version``; default: from the run log)."""
    demand = demand or {}
    info = demand_model.summary(demand, years)
    record = demand.get(demand_model.IMPORT_KEY)
    record = record if isinstance(record, dict) else {}
    building = info.kind == demand_model.KIND_BUILDING
    rows = []

    def add(label, value):
        if value not in (None, ""):
            rows.append([label, value])

    add(QCoreApplication.translate("DemandExport", "Data"), QCoreApplication.translate("DemandExport", _ORIGINS[info.origin]))
    if info.origin == "file":
        add(QCoreApplication.translate("DemandExport", "File"), info.source_name)
        add(QCoreApplication.translate("DemandExport", "Sheet"), record.get("sheet"))
    elif info.origin == "template":
        add(QCoreApplication.translate("DemandExport", "Load template"), info.source_name)
    if info.resolution:
        add(QCoreApplication.translate("DemandExport", "Resolution"), QCoreApplication.translate("DemandExport", _RESOLUTION_NAMES[info.resolution]))
    if record.get("resolution") == "annual" and record.get("curve"):
        add(QCoreApplication.translate("DemandExport", "Monthly distribution of annual values"), record.get("curve"))
    if info.stored_years:
        add(QCoreApplication.translate("DemandExport", "Years in the data"), info.stored_years)
    if building:
        add(QCoreApplication.translate("DemandExport", "Load type"), QCoreApplication.translate("DemandExport", "Building load"))
    else:
        add(QCoreApplication.translate("DemandExport", "Load type"), QCoreApplication.translate("DemandExport", "Ground load"))
    columns = record.get("columns")
    if isinstance(columns, dict) and columns:
        kind = info.kind
        names = {
            "heat": QCoreApplication.translate("DemandExport", "Heating") if kind == demand_model.KIND_BUILDING else QCoreApplication.translate("DemandExport", "Extraction"),
            "cool": QCoreApplication.translate("DemandExport", "Cooling") if kind == demand_model.KIND_BUILDING else QCoreApplication.translate("DemandExport", "Injection"),
            "dhw": QCoreApplication.translate("DemandExport", "Hot water"),
            "net": QCoreApplication.translate("DemandExport", "Net load"),
        }
        text = "; ".join(f"{names.get(role, role)}: {header}" for role, header in columns.items())
        add(QCoreApplication.translate("DemandExport", "Columns"), text)
    add(QCoreApplication.translate("DemandExport", "Unit"), record.get("unit"))
    add(QCoreApplication.translate("DemandExport", "Imported on"), record.get("date"))
    if building:
        if info.cop_monthly is not None:
            add(QCoreApplication.translate("DemandExport", "COP (monthly)"), "; ".join(_fmt(v) for v in info.cop_monthly))
        else:
            add(QCoreApplication.translate("DemandExport", "COP"), _fmt(info.cop))
        add(QCoreApplication.translate("DemandExport", "Cooling"), demand_model.cooling_text(demand))
        if info.cooling_mode in ("active", "mixed"):
            if info.eer_monthly is not None:
                add(QCoreApplication.translate("DemandExport", "EER (monthly)"), "; ".join(_fmt(v) for v in info.eer_monthly))
            else:
                add(QCoreApplication.translate("DemandExport", "EER"), _fmt(info.eer))
        if info.cooling_mode == "mixed":
            add(QCoreApplication.translate("DemandExport", "Free-cooling share [%]"), _fmt(info.free_share))
        add(QCoreApplication.translate("DemandExport", "Max. temperature for free cooling [°C]"), str(demand.get("limit_temperature") or ""))
    else:
        add(QCoreApplication.translate("DemandExport", "Conversion"), QCoreApplication.translate("DemandExport", "none: the data is the ground load"))
    if not info.dhw_on:
        dhw = QCoreApplication.translate("DemandExport", "off")
    elif info.dhw_source == "profile":
        dhw = QCoreApplication.translate("DemandExport", "from the file")
    else:
        dhw = QCoreApplication.translate("DemandExport", "annual total %1 MWh/a").replace("%1", str(demand.get("dhw_total") or ""))
    add(QCoreApplication.translate("DemandExport", "Domestic hot water"), dhw)
    if info.dhw_on:
        add(QCoreApplication.translate("DemandExport", "COP hot water"), _fmt(info.dhw_cop))
    add(QCoreApplication.translate("DemandExport", "Exported on"), _dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
    add(QCoreApplication.translate("DemandExport", "App version"), app_version if app_version is not None else _app_version())
    headers = [QCoreApplication.translate("DemandExport", "Setting"), QCoreApplication.translate("DemandExport", "Value")]
    return headers, rows


def workbook(demand, *, resolution, period, years, app_version=None) -> list:
    """The sheets of the XLSX export: ``[(name, headers, rows), ...]`` for "Load profile"
    (:func:`table_rows` at ``resolution``), "Monthly values" (monthly, the same period) and
    "Settings" (:func:`settings_rows`)."""
    profile = table_rows(demand, resolution=resolution, period=period, years=years)
    monthly = table_rows(demand, resolution="monthly", period=period, years=years)
    settings = settings_rows(demand, years=years, app_version=app_version)
    return [
        (QCoreApplication.translate("DemandExport", "Load profile"), *profile),
        (QCoreApplication.translate("DemandExport", "Monthly values"), *monthly),
        (QCoreApplication.translate("DemandExport", "Settings"), *settings),
    ]


# ---------------------------------------------------------------------------
# writers
# ---------------------------------------------------------------------------
def _csv_cell(value, decimal: str) -> str:
    if value is None:
        return ""
    if isinstance(value, (bool, np.bool_)):
        return str(bool(value))
    if isinstance(value, (int, np.integer)):
        return str(int(value))
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if not math.isfinite(number):
            return ""
        text = format(number, f".{CSV_DIGITS}g")
        return text.replace(".", decimal) if decimal != "." else text
    return str(value)


def write_csv(path, headers, rows, *, delimiter, decimal) -> str:
    """Write ``headers`` and ``rows`` to the CSV file ``path`` (UTF-8 with BOM) with the
    separator ``delimiter`` and the decimal mark ``decimal`` (:data:`CSV_STYLES`); numbers
    with :data:`CSV_DIGITS` significant digits.  Returns ``path``."""
    if delimiter == decimal:
        raise ValueError("the separator and the decimal mark must differ")
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter)
        writer.writerow([str(h) for h in headers])
        for row in rows:
            writer.writerow([_csv_cell(value, decimal) for value in row])
    return path


def _sheet_title(name: str, used: set) -> str:
    """A valid, unique Excel sheet title of ``name`` (31 characters, no ``[]:*?/\\``)."""
    title = "".join("_" if c in "[]:*?/\\" else c for c in str(name)).strip() or "Sheet"
    title = title[:31]
    base, number = title, 2
    while title.casefold() in used:
        suffix = f" ({number})"
        title = base[: 31 - len(suffix)] + suffix
        number += 1
    used.add(title.casefold())
    return title


def write_xlsx(path, sheets) -> str:
    """Write ``sheets`` (``[(name, headers, rows), ...]``, :func:`workbook`) to the XLSX file
    ``path`` (the app's own writer, :func:`gui.core.xlsx_writer.write_workbook`: the header
    row bold and frozen; numbers with 16 significant digits, NaN as an empty cell).
    Returns ``path``."""
    used = set()
    named = [(_sheet_title(name, used), headers, rows) for name, headers, rows in sheets]
    return xlsx_writer.write_workbook(path, named)


def save_chart(figure, path) -> str:
    """Save the Matplotlib ``figure`` as it is shown to ``path`` (PNG at 200 dpi, SVG or PDF
    by the extension; white background, tight bounding box).  Returns ``path``."""
    ext = os.path.splitext(str(path))[1].lower().lstrip(".")
    if ext not in CHART_FORMATS:
        raise ValueError(f"unknown chart format {ext!r}: use PNG, SVG or PDF")
    options = {"format": ext, "facecolor": "white", "bbox_inches": "tight"}
    if ext == "png":
        options["dpi"] = PNG_DPI
    figure.savefig(path, **options)
    return path


# ---------------------------------------------------------------------------
# file names and messages
# ---------------------------------------------------------------------------
def _name_part(text) -> str:
    out = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(text or "").strip())
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")


def default_file_name(project_name, system_name, resolution, ext) -> str:
    """``<project>_<system>_<load_profile|Lastprofil>_<resolution>.<ext>`` (empty parts
    left out; characters other than letters, digits, ``-`` and ``_`` become ``_``)."""
    token = QCoreApplication.translate("DemandExport", "load_profile")
    res = _FILE_RESOLUTIONS.get(resolution)
    res = QCoreApplication.translate("DemandExport", res) if res else str(resolution or "")
    parts = [_name_part(part) for part in (project_name, system_name, token, res)]
    return "_".join(part for part in parts if part) + "." + str(ext).lstrip(".").lower()


def default_path(project_name, system_name, resolution, ext) -> str:
    """:func:`default_file_name` in the start folder of file dialogs (``paths.data_dir``)."""
    return os.path.join(paths.data_dir(), default_file_name(project_name, system_name, resolution, ext))


def file_filter(kind: str) -> str:
    """The file dialog filter of ``kind``: "csv", "xlsx" or "chart" (PNG, SVG, PDF)."""
    if kind == "csv":
        return QCoreApplication.translate("DemandExport", "CSV file (*.csv)")
    if kind == "xlsx":
        return QCoreApplication.translate("DemandExport", "Excel workbook (*.xlsx)")
    return QCoreApplication.translate("DemandExport", "PNG image (*.png);;SVG image (*.svg);;PDF document (*.pdf)")


def saved_text(path, *, chart: bool = False) -> str:
    """The message after an export: where the file is and its size."""
    if chart:
        text = QCoreApplication.translate("DemandExport", "The chart was saved:\n\n%1\n(%2 KB)")
    else:
        text = QCoreApplication.translate("DemandExport", "The table was saved:\n\n%1\n(%2 KB)")
    try:
        size_kb = os.path.getsize(path) / 1024
    except OSError:
        size_kb = 0.0
    return text.replace("%1", str(path)).replace("%2", f"{size_kb:,.0f}")


def failed_text(error) -> str:
    """The message when the file could not be written."""
    return QCoreApplication.translate("DemandExport", "The file could not be written:\n%1").replace("%1", str(error))


__all__ = [
    "RESOLUTIONS",
    "PERIOD_ALL",
    "CSV_STYLES",
    "TABLE_FORMATS",
    "CHART_FORMATS",
    "PNG_DPI",
    "CSV_DIGITS",
    "table_rows",
    "settings_rows",
    "workbook",
    "write_csv",
    "write_xlsx",
    "save_chart",
    "default_file_name",
    "default_path",
    "file_filter",
    "saved_text",
    "failed_text",
]
