# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The monthly table of the demand window (batch 13): monthly energies and peak loads.

Qt-free apart from the translations (``QCoreApplication.translate``, context
"MonthlyTable"): the demand window, the dashboard card, the project summary and the
GUI adapter all read the demand dict through these helpers.

Energies.  The monthly energies are the existing demand keys, written as a template
writes them: ``profile_values`` (the net monthly means [W] on the side of
``demand["source"]``, 12 per stored year), and ``profile_heat`` / ``profile_cool``
(heating and cooling means, both >= 0) when a month may hold both.  Without that split
the sign parts of ``profile_values`` are the heating and cooling means
(:func:`year_means`).  A month's energy is ``mean * 730 h`` (:func:`energy_mwh`,
:func:`mean_w`).

Peaks.  One key, :data:`PEAKS_KEY` ("monthly_peaks"), written only when at least one
peak power is set::

    {"heat": {"1": {"power_w": 64950.0, "hours": 6, "position": "end"}, ...},
     "cool": {"8": {"power_w": 131760.0, "hours": 6, "position": "middle"}}}

Month keys "1".."12"; ``power_w`` > 0 on the side of ``demand["source"]``, without
domestic hot water; the duration a whole number of hours from 1 to 729 (default 6);
the position "end" (default), "middle" or "start".  The peaks apply to every year of a
monthly profile (each stored year is checked against its own means; the years added by
"Repeat the last year" repeat the last stored year).  The key is ignored for hourly or
daily profiles (the GUI adapter says so in a note).

Validation (:func:`problems`): per month, load type and stored year; every problem
blocks the start of a run (:func:`peak_problem`), like a problem of the hot water.

Ground side (:func:`peak_loads`): the run's ground load of the month stays
``q = g_h * Q_h - g_c * Q_c + q_DHW`` (``g_h = 1 - 1/COP``, ``g_c = 1 + 1/EER`` for a
building load, 1 for a ground load; batch T2: per month and per cooling type from
``gui.core.demand_model.peak_factors``, the hot water per month).  During a peak the other
load type pauses (its energy moves into the other hours of the month, the EED / GHEtool net
rule) and the hot water keeps running: heating ``P* = g_h * P_h + q_DHW``, cooling
``P* = -g_c * P_c + q_DHW``.  :class:`backend.models.peaks.PeakLoads` keeps the change
``P* - q`` per month.

Batch P1.  A heating peak that includes the hot water (``demand["peak_dhw_included"]``
True, V-05b, :func:`gui.core.demand_model.peak_dhw_source_w`) counts with its heating part
``P_h - D`` (D: the hot water of the month on the side of the load type) in the rules, the
base load and on the ground side: ``P* = g_h * (P_h - D) + q_DHW`` (a ground load: P_h).  A
building load with the cooling type "No cooling" (``cooling_mode`` "none") has no cooling
peaks here: they stay in the key (choosing a cooling type again uses them) but
:func:`has_peaks`, :func:`peak_counts`, :func:`problems` and :func:`peak_loads` skip them.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PySide6.QtCore import QCoreApplication

from backend.models import timestep
from backend.models.peaks import (
    DEFAULT_PEAK_HOURS,
    DEFAULT_PEAK_POSITION,
    MAX_PEAK_HOURS,
    PEAK_POSITIONS,
    PeakLoads,
    month_name,
    window_end_h,
)

#: the demand key of the peaks
PEAKS_KEY = "monthly_peaks"
#: the load types of the table (keys of :data:`PEAKS_KEY` and of :func:`read_peaks`)
KINDS = ("heat", "cool")
MONTH_HOURS = timestep.MONTH_HOURS
#: the validation codes of :class:`Problem`, in the order they are checked
PROBLEM_CODES = ("hours", "position", "no_energy", "below_mean", "above_energy")
# relative tolerance of the rules P >= Q and P * d <= E (equal is allowed)
_REL_TOL = 1e-9


@dataclass(frozen=True)
class MonthPeak:
    """The peak of one month and load type, as entered (source side, without hot water).

    ``hours`` and ``position`` are kept as read, also when they are not valid
    (:func:`problems` reports them)."""

    power_w: float
    hours: int = DEFAULT_PEAK_HOURS
    position: str = DEFAULT_PEAK_POSITION


@dataclass(frozen=True)
class Problem:
    """A peak that breaks a rule of the monthly table (:func:`problems`).

    ``kind`` "heat" / "cool", ``month`` 1..12, ``year`` the stored year (1..; None for one
    year of data), ``code`` one of :data:`PROBLEM_CODES`, ``limit_w`` the bound the peak
    power broke [W] (below_mean: the monthly mean; above_energy: the largest peak the
    month's energy allows, ``730 h * mean / hours``; NaN otherwise).  ``power_w`` /
    ``mean_w`` / ``hours``: the peak power, the month's mean of that type [W] and the
    duration, for the text (:func:`problem_text`).  ``dhw_w``: the hot water a heating peak
    includes (batch P1, V-05b; 0 otherwise): the rules use ``power_w - dhw_w`` and the
    limits include it."""

    kind: str
    month: int
    year: Optional[int]
    code: str
    limit_w: float = float("nan")
    power_w: float = float("nan")
    mean_w: float = float("nan")
    hours: object = None
    dhw_w: float = 0.0


# ---------------------------------------------------------------------------
# reading and writing the key
# ---------------------------------------------------------------------------
def _finite(value) -> Optional[float]:
    """``value`` as a finite float, else None (blank, text, NaN, a bool)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _month_key(key) -> Optional[int]:
    """A month key ("1".."12" or 1..12) as an int, else None."""
    if isinstance(key, bool):
        return None
    try:
        month = int(str(key).strip())
    except (TypeError, ValueError):
        return None
    return month if 1 <= month <= 12 else None


def _hours_value(raw):
    """A stored duration: an int when it is a whole number (6, 6.0, "6"), else as stored."""
    if raw is None or raw == "":
        return DEFAULT_PEAK_HOURS
    if isinstance(raw, bool):
        return raw
    value = _finite(raw)
    if value is not None and value == round(value):
        return int(round(value))
    return raw


def _valid_hours(hours) -> Optional[int]:
    """``hours`` as an int when it is a whole number from 1 to 729, else None."""
    if isinstance(hours, bool):
        return None
    value = _finite(hours)
    if value is None or value != round(value) or not 1 <= value <= MAX_PEAK_HOURS:
        return None
    return int(round(value))


def read_peaks(demand) -> dict:
    """``{"heat": {month: MonthPeak}, "cool": {...}}`` of ``demand[PEAKS_KEY]``, months
    1..12 in order.

    Tolerant: a missing or malformed key gives no peaks; an entry without a finite
    power > 0 is no peak; a missing duration or position takes the default (6 h, "end");
    a duration or position that is not valid is kept as it is (:func:`problems`)."""
    out = {kind: {} for kind in KINDS}
    raw = (demand or {}).get(PEAKS_KEY)
    if not isinstance(raw, dict):
        return out
    for kind in KINDS:
        months = raw.get(kind)
        if not isinstance(months, dict):
            continue
        found = {}
        for key, entry in months.items():
            month = _month_key(key)
            if month is None or not isinstance(entry, dict):
                continue
            power = _finite(entry.get("power_w"))
            if power is None or power <= 0.0:
                continue
            position = entry.get("position")
            if position is None or position == "":
                position = DEFAULT_PEAK_POSITION
            found[month] = MonthPeak(power, _hours_value(entry.get("hours")), position)
        out[kind] = {m: found[m] for m in sorted(found)}
    return out


def _as_month_peak(peak) -> Optional[MonthPeak]:
    if isinstance(peak, MonthPeak):
        return peak
    if isinstance(peak, dict):
        position = peak.get("position")
        return MonthPeak(
            peak.get("power_w"),
            _hours_value(peak.get("hours")),
            DEFAULT_PEAK_POSITION if position in (None, "") else position,
        )
    return None


def peaks_value(peaks) -> Optional[dict]:
    """The JSON value of :data:`PEAKS_KEY` for ``peaks`` (the form of :func:`read_peaks`;
    month keys int or str, entries :class:`MonthPeak` or dicts); None when no month has a
    peak power > 0.  The power is kept as the float it is; a load type without peaks is
    left out."""
    out = {}
    for kind in KINDS:
        months = (peaks or {}).get(kind) or {}
        entries = {}
        for key in sorted(months, key=lambda k: _month_key(k) or 0):
            month = _month_key(key)
            peak = _as_month_peak(months[key])
            if month is None or peak is None:
                continue
            power = _finite(peak.power_w)
            if power is None or power <= 0.0:
                continue
            entries[str(month)] = {
                "power_w": float(power),
                "hours": _hours_value(peak.hours),
                "position": peak.position,
            }
        if entries:
            out[kind] = entries
    return out or None


def _cooling_off(demand) -> bool:
    """A building load with the cooling type "No cooling" (batch P1, V-10): its cooling
    peaks are not used.  Read from the raw keys (``demand_model`` imports this module)."""
    demand = demand or {}
    return demand.get("source") == "building" and demand.get("cooling_mode") == "none"


def used_peaks(demand) -> dict:
    """:func:`read_peaks` without the cooling peaks of "No cooling" (the peaks a run uses)."""
    peaks = read_peaks(demand)
    if _cooling_off(demand):
        peaks["cool"] = {}
    return peaks


def has_peaks(demand) -> bool:
    """True when ``demand`` has at least one peak a run uses (:func:`used_peaks`)."""
    peaks = used_peaks(demand)
    return any(peaks[kind] for kind in KINDS)


def peak_counts(demand) -> tuple:
    """``(months with a heating peak, months with a cooling peak)`` a run uses."""
    peaks = used_peaks(demand)
    return len(peaks["heat"]), len(peaks["cool"])


def _dhw_in_peaks(demand, n_values: int) -> np.ndarray:
    """The hot water D [W] the heating peaks include (``demand_model.peak_dhw_source_w``:
    12 values or ``n_values``; zeros unless ``peak_dhw_included``).  Imported here:
    ``demand_model`` imports this module."""
    if (demand or {}).get("peak_dhw_included") is not True:
        return np.zeros(12)
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # demand_model imports us
    from gui.core import demand_model

    return np.asarray(demand_model.peak_dhw_source_w(demand, n_values), dtype=float).ravel()


def _month_value(values: np.ndarray, index: int, month: int) -> float:
    """Value ``index`` of the run's monthly load (``values`` of that length), else its month
    (12 values)."""
    if values.size == 12:
        return float(values[month])
    return float(values[min(index, values.size - 1)])


# ---------------------------------------------------------------------------
# energies
# ---------------------------------------------------------------------------
def _profile(demand) -> Optional[np.ndarray]:
    """``demand["profile_values"]`` as a float array, None without values."""
    values = (demand or {}).get("profile_values")
    if values is None:
        return None
    try:
        arr = np.asarray(values, dtype=float).ravel()
    except (TypeError, ValueError):
        return None
    return arr if arr.size else None


def _split(demand, size: int):
    """``(heat, cool)`` of ``profile_heat`` / ``profile_cool`` when both have ``size``
    values (as ``gui_adapter.profile_split``), else None."""
    heat, cool = (demand or {}).get("profile_heat"), (demand or {}).get("profile_cool")
    if heat is None or cool is None:
        return None
    try:
        heat = np.asarray(heat, dtype=float).ravel()
        cool = np.asarray(cool, dtype=float).ravel()
    except (TypeError, ValueError):
        return None
    if heat.size != int(size) or cool.size != int(size):
        return None
    return heat, cool


def is_monthly(demand, years=None) -> bool:
    """True when ``demand`` has ``profile_values`` of monthly resolution (730 h per value;
    ``years``: the operating years, as ``timestep.guess_resolution`` reads them)."""
    values = _profile(demand)
    if values is None:
        return False
    found = timestep.guess_resolution(values.size, years)
    return found is not None and int(found[0]) == MONTH_HOURS


def stored_years(demand) -> int:
    """The years of monthly values stored in ``profile_values`` (0 without values or
    without whole years)."""
    values = _profile(demand)
    if values is None or values.size % 12:
        return 0
    return values.size // 12


def year_means(demand, year: int = 0) -> tuple:
    """``(heat_w, cool_w)``: the twelve monthly means [W] of stored year ``year`` (0 is the
    first), source side, both >= 0: the split (``profile_heat`` / ``profile_cool``) when
    it is stored, else the sign parts of ``profile_values``.  Zeros without values."""
    values = _profile(demand)
    if values is None:
        return np.zeros(12), np.zeros(12)
    year = int(year)
    if year < 0 or 12 * (year + 1) > values.size:
        raise IndexError(f"year {year} is not stored ({values.size} monthly values)")
    part = slice(12 * year, 12 * (year + 1))
    split = _split(demand, values.size)
    if split is not None:
        return np.array(split[0][part], dtype=float), np.array(split[1][part], dtype=float)
    v = values[part]
    return np.where(v > 0.0, v, 0.0), np.where(v < 0.0, -v, 0.0)


def energy_mwh(mean_w):
    """A month's energy [MWh] of its mean power ``mean_w`` [W] (730 h)."""
    return mean_w * MONTH_HOURS / 1e6


def mean_w(energy_mwh):
    """A month's mean power [W] of its energy ``energy_mwh`` [MWh] (730 h)."""
    return energy_mwh * 1e6 / MONTH_HOURS


# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
def _month_problems(kind, month, year, peak: MonthPeak, mean: float, dhw: float = 0.0) -> list:
    """The problems of one peak against its month's mean ``mean`` [W] (source side);
    ``dhw``: the hot water the peak includes (its heating part is ``P - dhw``)."""
    found = []
    base = {"kind": kind, "month": month, "year": year, "power_w": float(peak.power_w),
            "mean_w": float(mean), "hours": peak.hours}
    if dhw:
        base["dhw_w"] = float(dhw)
    hours = _valid_hours(peak.hours)
    if hours is None:
        found.append(Problem(code="hours", **base))
    if peak.position not in PEAK_POSITIONS:
        found.append(Problem(code="position", **base))
    power = float(peak.power_w) - dhw if dhw else float(peak.power_w)
    if not mean > 0.0:
        found.append(Problem(code="no_energy", **base))
    elif power < mean * (1.0 - _REL_TOL):
        found.append(Problem(code="below_mean", limit_w=float(mean) + dhw, **base))
    elif hours is not None and power * hours > MONTH_HOURS * mean * (1.0 + _REL_TOL):
        found.append(Problem(code="above_energy", limit_w=MONTH_HOURS * mean / hours + dhw,
                             **base))
    return found


def problems(demand, years=None) -> list:
    """Every :class:`Problem` of the peaks of ``demand``, by year, month and load type.

    Each stored year of a monthly profile is checked against its own means (the years
    "Repeat the last year" adds repeat the last stored year).  Without a load profile
    the energies are 0 (a peak then needs energy).  No problem for a profile that is not
    monthly, or only a file path of an older project: the peaks are not used then
    (``years``: the operating years, to read the profile's resolution, :func:`is_monthly`).
    The cooling peaks of "No cooling" are skipped; a heating peak that includes the hot
    water is checked with its heating part (:class:`Problem` ``dhw_w``)."""
    peaks = used_peaks(demand)
    if not any(peaks[kind] for kind in KINDS):
        return []
    values = _profile(demand)
    if values is None:
        if (demand or {}).get("profile_path"):
            return []  # an older project's profile file: its resolution is not known here
        n_years = 1
    elif is_monthly(demand, years) and values.size % 12 == 0:
        n_years = values.size // 12
    else:
        return []
    dhw = _dhw_in_peaks(demand, 12 * n_years) if peaks["heat"] else np.zeros(12)
    found = []
    for y in range(n_years):
        year = None if n_years == 1 else y + 1
        heat, cool = year_means(demand, y)
        for month in range(1, 13):
            for kind, means in (("heat", heat), ("cool", cool)):
                peak = peaks[kind].get(month)
                if peak is None:
                    continue
                d = _month_value(dhw, 12 * y + month - 1, month - 1) if kind == "heat" else 0.0
                found += _month_problems(kind, month, year, peak, float(means[month - 1]), d)
    return found


def _kind_text(kind: str, source) -> str:
    """The load type in a problem text: heating / cooling for a building load, extraction /
    injection for a ground load."""
    if source == "building":
        if kind == "heat":
            return QCoreApplication.translate("MonthlyTable", "heating")
        return QCoreApplication.translate("MonthlyTable", "cooling")
    if kind == "heat":
        return QCoreApplication.translate("MonthlyTable", "extraction")
    return QCoreApplication.translate("MonthlyTable", "injection")


def _above_energy_text() -> str:
    return QCoreApplication.translate(
        "MonthlyTable", "peak × duration ({Pd} MWh) is more than the month's energy ({E} MWh).")


def _rule_text(problem: Problem) -> str:
    """The rule a problem breaks, in the app language."""
    code = problem.code
    if code == "no_energy":
        return QCoreApplication.translate("MonthlyTable", "a peak needs energy in this month.")
    dhw = float(problem.dhw_w or 0.0)
    if code == "below_mean":
        if dhw:
            text = QCoreApplication.translate("MonthlyTable", "the peak ({P} kW) is below the monthly mean including hot water ({Q} kW).")
        else:
            text = QCoreApplication.translate(
                "MonthlyTable", "the peak ({P} kW) is below the monthly mean ({Q} kW).")
        mean = problem.mean_w + dhw if dhw else problem.mean_w
        return text.format(P=f"{problem.power_w / 1e3:.2f}", Q=f"{mean / 1e3:.2f}")
    if code == "above_energy":
        hours = _valid_hours(problem.hours) or 0
        power = problem.power_w - dhw if dhw else problem.power_w
        return _above_energy_text().format(Pd=f"{power * hours / 1e6:.3f}",
                                           E=f"{energy_mwh(problem.mean_w):.3f}")
    if code == "hours":
        return QCoreApplication.translate(
            "MonthlyTable", "the duration must be a whole number of hours from 1 to 729.")
    if code == "position":
        return QCoreApplication.translate("MonthlyTable", "unknown position of the peak.")
    return str(code)


def problem_text(problem: Problem, source) -> str:
    """The text of ``problem``: "{Month} {kind}: {rule}", with "Year {y}, " in front for a
    profile over several years; ``source`` is ``demand["source"]`` (the load type is
    heating / cooling for "building", extraction / injection otherwise)."""
    rule = _rule_text(problem)
    month = month_name(problem.month)
    kind = _kind_text(problem.kind, source)
    if problem.year is None:
        text = QCoreApplication.translate("MonthlyTable", "{month} {kind}: {problem}")
        return text.format(month=month, kind=kind, problem=rule)
    text = QCoreApplication.translate("MonthlyTable", "Year {year}, {month} {kind}: {problem}")
    return text.format(year=problem.year, month=month, kind=kind, problem=rule)


def peak_problem(demand, years=None) -> str:
    """"" when the peaks of ``demand`` are valid (:func:`problems`), else the text of the
    first problem, with "(and N more)" when there are more."""
    found = problems(demand, years)
    if not found:
        return ""
    first = problem_text(found[0], (demand or {}).get("source"))
    if len(found) == 1:
        return first
    text = QCoreApplication.translate("MonthlyTable", "{problem} (and {n} more)")
    return text.format(problem=first, n=len(found) - 1)


# ---------------------------------------------------------------------------
# ground side
# ---------------------------------------------------------------------------
def _not_monthly() -> ValueError:
    return ValueError(QCoreApplication.translate(
        "MonthlyTable", "The peak loads of the monthly table need a monthly load profile."))


def _month_factors(factors) -> tuple:
    """``(g_heat, g_cool)``: twelve floats each of ``factors`` (:func:`peak_loads`)."""
    try:
        heat, cool = factors
        heat = [float(value) for value in np.asarray(heat, dtype=float).ravel()]
        cool = [float(value) for value in np.asarray(cool, dtype=float).ravel()]
    except (TypeError, ValueError) as exc:
        raise ValueError("factors must be (g_heat, g_cool) with 12 numbers each") from exc
    if len(heat) != 12 or len(cool) != 12:
        raise ValueError("factors must be (g_heat, g_cool) with 12 numbers each")
    return heat, cool


def _dhw_of(dhw_w, n: int):
    """``f(i, m)``: the hot water's ground load [W] of value ``i`` (month ``m``) of the run's
    monthly load: a number (``dhw_w`` scalar, as before T2), its month (12 values) or its
    value (``n`` values)."""
    if np.ndim(dhw_w) == 0:
        dhw = float(dhw_w or 0.0)
        return lambda _i, _m: dhw
    values = np.asarray(dhw_w, dtype=float).ravel()
    if values.size == 12:
        return lambda _i, m: float(values[m])
    if values.size == n:
        return lambda i, _m: float(values[i])
    raise ValueError(f"dhw_w must be a number, 12 values or {n} values, not {values.size}")


def peak_loads(demand, n_values: int, *, cop: float, eer: float,
               dhw_w, factors=None) -> Optional[PeakLoads]:
    """The peaks of ``demand`` on the ground side (:class:`PeakLoads`), one entry per value
    of the run's monthly load of ``n_values`` values; None without peaks.

    The stored years are used in order and the last one is repeated up to ``n_values``
    (the rule of "Repeat the last year").  ``factors`` None: ``cop`` / ``eer`` convert a
    building load (``demand["source"] == "building"``; a value <= 0 leaves that type
    unconverted, as ``gui_adapter.split_building_to_ground``), the same in every month (as
    before T2).  ``factors`` ``(g_heat, g_cool)``: twelve factors each, one per month
    (``demand_model.peak_factors``: monthly COP / EER, the cooling type), used as given
    (``cop`` / ``eer`` are then not used).  ``dhw_w`` is the hot water's ground load [W]:
    a number (constant, 0 when off), 12 values (per month) or ``n_values`` values (per value
    of the run's monthly load).  Per month (see the module doc), with the mean ground load
    ``q = g_h Q_h - g_c Q_c + q_DHW``: heating ``dp = g_h (P_h - Q_h) + g_c Q_c``, cooling
    ``dp = -(g_c (P_c - Q_c) + g_h Q_h)``, the load during the peak ``q + dp``; ``dp == 0``
    is no peak.  ValueError when the profile is not monthly, does not fit ``n_values``,
    or a peak breaks a rule (:func:`peak_problem`).  Batch P1: a heating peak that includes
    the hot water uses ``P_h - D`` for ``P_h`` (the load during the peak is then
    ``g_h (P_h - D) + q_DHW``); the cooling peaks of "No cooling" are skipped and its
    cooling factor is 0 (``factors`` None)."""
    peaks = used_peaks(demand)
    if not any(peaks[kind] for kind in KINDS):
        return None
    n = int(n_values)
    values = _profile(demand)
    if values is None or n <= 0 or n % 12 or values.size % 12:
        raise _not_monthly()
    run_years, n_stored = n // 12, values.size // 12
    if run_years < n_stored or not is_monthly(demand, run_years):
        raise _not_monthly()
    problem = peak_problem(demand, run_years)
    if problem:
        raise ValueError(problem)
    if factors is None:
        building = (demand or {}).get("source") == "building"
        g_h = 1.0 - 1.0 / cop if building and cop and cop > 0 else 1.0
        g_c = 1.0 + 1.0 / eer if building and eer and eer > 0 else 1.0
        if _cooling_off(demand):
            g_c = 0.0
        heat_factors, cool_factors = [g_h] * 12, [g_c] * 12
    else:
        heat_factors, cool_factors = _month_factors(factors)
    dhw_of = _dhw_of(dhw_w, n)
    included = _dhw_in_peaks(demand, n) if peaks["heat"] else np.zeros(12)

    arrays = {f"{kind}_{name}": np.zeros(n) for kind in KINDS
              for name in ("dp", "hours", "end_h")}
    arrays.update({f"{kind}_load_w": np.full(n, np.nan) for kind in KINDS})
    year_cache = {}
    for y in range(run_years):
        stored = min(y, n_stored - 1)
        if stored not in year_cache:
            year_cache[stored] = year_means(demand, stored)
        q_h, q_c = year_cache[stored]
        for month in range(1, 13):
            i, m = 12 * y + month - 1, month - 1
            g_h, g_c = heat_factors[m], cool_factors[m]
            dhw = dhw_of(i, m)
            mean = g_h * q_h[m] - g_c * q_c[m] + dhw
            for kind in KINDS:
                peak = peaks[kind].get(month)
                if peak is None:
                    continue
                if kind == "heat":
                    power = float(peak.power_w)
                    d = _month_value(included, i, m)
                    if d:
                        power -= d  # the peak includes the hot water (V-05b)
                    dp = max(g_h * (power - q_h[m]) + g_c * q_c[m], 0.0)
                else:
                    dp = min(-(g_c * (float(peak.power_w) - q_c[m]) + g_h * q_h[m]), 0.0)
                if dp == 0.0:
                    continue
                hours = _valid_hours(peak.hours)
                arrays[f"{kind}_dp"][i] = dp
                arrays[f"{kind}_hours"][i] = hours
                arrays[f"{kind}_end_h"][i] = window_end_h(peak.position, hours)
                arrays[f"{kind}_load_w"][i] = mean + dp
    return PeakLoads(**arrays)


def summary_text(demand) -> str:
    """A short description of the peaks, e.g. "peaks in 7 heating and 12 cooling months"
    ("" without peaks)."""
    n_heat, n_cool = peak_counts(demand)
    if n_heat and n_cool:
        text = QCoreApplication.translate(
            "MonthlyTable", "peaks in {heating} heating and {cooling} cooling months")
        return text.format(heating=n_heat, cooling=n_cool)
    if n_heat:
        text = QCoreApplication.translate("MonthlyTable", "peaks in {n} heating months")
        return text.format(n=n_heat)
    if n_cool:
        text = QCoreApplication.translate("MonthlyTable", "peaks in {n} cooling months")
        return text.format(n=n_cool)
    return ""


__all__ = [
    "PEAKS_KEY",
    "KINDS",
    "PROBLEM_CODES",
    "MonthPeak",
    "Problem",
    "read_peaks",
    "peaks_value",
    "used_peaks",
    "has_peaks",
    "peak_counts",
    "is_monthly",
    "stored_years",
    "year_means",
    "energy_mwh",
    "mean_w",
    "problems",
    "problem_text",
    "peak_problem",
    "peak_loads",
    "summary_text",
]
