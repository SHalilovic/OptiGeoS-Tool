# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Time step of a calculation and the resolution of a load profile.

Each plant has one time step setting (:data:`STEP_HOURS`; 1 h is the smallest
and the default, 730 h = 8760 h / 12 is one month).  A load profile has 8760
(hourly), 365 (daily) or 12 (monthly) values per year [W, mean power of each
value's period], either for one year (repeated every operating year) or for
every operating year.  A leap-year profile (8784 hourly or 366 daily values per
year) loses 29 February before the run (:func:`drop_leap_day`, with a note).
A profile of 2 to N - 1 whole years of an N-year run is refused, unless the
demand window's option "Repeat the last year" extends it (:func:`partial_years`,
:func:`repeat_last_year`; the GUI's builders do that before the run).
Displays read a profile with the ``guess_*`` helpers and :func:`mixed_leap_message`
(with the plant's operating years when they know them, so they agree with the run).

A plant is calculated in steps of the COARSER of its setting and its profile:
a daily profile always runs in 24-h steps, a monthly one in 730-h steps (the
self term is never convolved finer than the input).  The load is averaged onto
the step (mean power, so the energy is kept); a year stays 8760 h, so a run
has ``years * 8760 / step`` steps.  Joint runs put every plant on one axis
with the smallest calculation step of the plants (:func:`common_step`).

The core lumps the inter-borehole term into blocks of about a month,
``optigeos_v2.step_kernel.BLOCK_HOURS`` (730 h): ``round(730 h / step)`` steps.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from ..i18n import ui_text

HOURS_PER_YEAR = 8760
SECONDS_PER_HOUR = 3600.0
MONTH_HOURS = HOURS_PER_YEAR // 12          # 730 h
#: the time steps a plant can be calculated at [h]
STEP_HOURS = (1, 2, 3, 4, 6, 8, 12, 24, MONTH_HOURS)
DEFAULT_STEP_HOURS = 1
#: values per year of a load profile -> hours per value
RESOLUTIONS = {HOURS_PER_YEAR: 1, 365: 24, 12: MONTH_HOURS}
#: values per leap year -> (hours per value, index of the first value of 29 February,
#: values of that day): hours 1416-1439 or day 60 (index 59), counted from 1 January
LEAP_YEAR = {HOURS_PER_YEAR + 24: (1, 59 * 24, 24), 366: (24, 59, 1)}


def nearest_step(hours) -> Optional[int]:
    """The allowed step closest to ``hours`` (a tie goes to the finer one); None for no number."""
    try:
        h = float(hours)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(h):
        return None
    return min(STEP_HOURS, key=lambda s: (abs(s - h), s))


def is_step(hours) -> bool:
    """True when ``hours`` is one of :data:`STEP_HOURS`."""
    try:
        return any(math.isclose(float(hours), s, rel_tol=0.0, abs_tol=1e-9) for s in STEP_HOURS)
    except (TypeError, ValueError):
        return False


def step_hours(dt_seconds) -> int:
    """The step setting ``dt_seconds`` [s] in hours; ValueError unless it is allowed."""
    try:
        h = float(dt_seconds) / SECONDS_PER_HOUR
    except (TypeError, ValueError):
        raise ValueError(ui_text("Time step {dt!r} s is not a number.").format(dt=dt_seconds)) from None
    if not is_step(h):
        raise ValueError(ui_text("Time step {h:g} h is not possible: allowed are {allowed} h and "
                                 "1 month (730 h).").format(
            h=h, allowed=", ".join(str(s) for s in STEP_HOURS[:-1])))
    return int(round(h))


def _resolution(n: int, years: int) -> Optional[tuple[int, int]]:
    """``(hours per value, years covered)`` of ``n`` values for one year or all ``years``, or None."""
    for per_year, hours in RESOLUTIONS.items():
        if n == per_year:
            return hours, 1
    if years > 1:
        for per_year, hours in RESOLUTIONS.items():
            if n == per_year * years:
                return hours, years
    return None


def profile_resolution(n_values: int, years: Optional[int] = None) -> tuple[int, int]:
    """``(hours per value, years covered)`` of a profile with ``n_values`` values.

    One year (8760, 365 or 12 values) comes first; a profile over all ``years``
    operating years has that number times ``years``.  Any other length raises a
    ValueError (in the app language, it is shown before the run).  A leap-year
    profile must have lost 29 February first (:func:`drop_leap_day`; the configs
    do that); the message names the leap-year lengths as well.
    """
    n = int(n_values)
    y = int(years) if years else 1
    found = _resolution(n, y)
    if found is not None:
        return found
    if y > 1:
        mixed = _mixed_leap_years(n, y)
        if mixed is not None:
            hours, leap = mixed
            raise ValueError(_mixed_message(n, hours, y, leap))
        raise ValueError(ui_text(
            "Load profile with {n} values: expected are 8760 hourly, 365 daily or 12 monthly values "
            "for one year, or {hourly}, {daily} or {monthly} values for all {years} operating "
            "years. Leap-year profiles are accepted too (29 February is dropped): 8784 hourly or "
            "366 daily values for one year, or {hourly_leap} or {daily_leap} values for all "
            "years.").format(n=n, years=y, hourly=HOURS_PER_YEAR * y, daily=365 * y, monthly=12 * y,
                             hourly_leap=(HOURS_PER_YEAR + 24) * y, daily_leap=366 * y))
    raise ValueError(ui_text("Load profile with {n} values: expected are 8760 hourly, 365 daily or "
                             "12 monthly values for one year (a leap year with 8784 hourly or 366 "
                             "daily values is accepted too, 29 February is dropped).").format(n=n))


def _mixed_leap_years(n: int, years: int) -> Optional[tuple[int, int]]:
    """``(hours per value, leap years)`` when ``n`` values are ``years`` calendar years of
    which some, not all, have 29 February (8760 and 8784 hourly or 365 and 366 daily
    values mixed); None otherwise."""
    for per_year, (hours, _first, day) in LEAP_YEAR.items():
        extra = n - (per_year - day) * years
        if extra > 0 and extra % day == 0 and extra // day < years:
            return hours, extra // day
    return None


def _mixed_message(n: int, hours: int, years: int, leap: int) -> str:
    """The run's message on ``n`` values that are ``years`` calendar years, ``leap`` of
    them with 29 February (:func:`_mixed_leap_years`), in the app language."""
    if hours == 1:
        if leap == 1:
            text = ui_text(
                "Load profile with {n} values: {years} years of hourly values, one of them a leap "
                "year with 8784 values. 29 February is dropped only when every year has 8784 "
                "values: please remove 29 February from the leap year ({expected} values in all).")
        else:
            text = ui_text(
                "Load profile with {n} values: {years} years of hourly values, {leap} of them leap "
                "years with 8784 values. 29 February is dropped only when every year has 8784 "
                "values: please remove 29 February from the leap years ({expected} values in all).")
    elif leap == 1:
        text = ui_text(
            "Load profile with {n} values: {years} years of daily values, one of them a leap "
            "year with 366 values. 29 February is dropped only when every year has 366 "
            "values: please remove 29 February from the leap year ({expected} values in all).")
    else:
        text = ui_text(
            "Load profile with {n} values: {years} years of daily values, {leap} of them leap "
            "years with 366 values. 29 February is dropped only when every year has 366 "
            "values: please remove 29 February from the leap years ({expected} values in all).")
    return text.format(n=n, years=years, leap=leap, expected=(HOURS_PER_YEAR // hours) * years)


#: the most years :func:`guess_resolution` reads a profile as (12 values divide
#: almost any length: 8784 leap-year hours are not "732 years of monthly values")
GUESS_MAX_YEARS = 100


def _guess_standard(n: int) -> Optional[tuple[int, int]]:
    for per_year, hours in RESOLUTIONS.items():
        if n == per_year:
            return hours, 1
    for per_year, hours in RESOLUTIONS.items():
        if n > per_year and n % per_year == 0 and n // per_year <= GUESS_MAX_YEARS:
            return hours, n // per_year
    return None


def guess_resolution(n_values: int, years: Optional[int] = None) -> Optional[tuple[int, int]]:
    """``(hours per value, years)`` of a profile for displays, or None.

    For displays (demand dialog, summary, report, results, run log).  With the
    plant's operating ``years`` (when the display knows them) the run's reading
    comes first: one year or all ``years`` (:func:`profile_resolution`), then
    the leap-year lengths for those years (:func:`leap_resolution`), so 732
    values of a 2-year plant are 2 leap years of daily values, as in the run.
    Then, and without ``years``: one year, whole years (up to
    :data:`GUESS_MAX_YEARS`) of hourly, daily, monthly values, then leap-year
    lengths (the same hours per value; the run drops 29 February first).  The
    run itself checks the length against the operating years.
    """
    n = int(n_values)
    if years:
        y = int(years)
        found = _resolution(n, y) or leap_resolution(n, y)
        if found is not None:
            return found
    return _guess_standard(n) or leap_resolution(n)


def guess_leap_resolution(n_values: int, years: Optional[int] = None) -> Optional[tuple[int, int]]:
    """``(hours per value, years)`` when :func:`guess_resolution` (with the same
    ``years``) reads ``n_values`` as leap years (29 February is dropped before the
    run), None otherwise."""
    n = int(n_values)
    if years:
        y = int(years)
        if _resolution(n, y) is not None:
            return None
        found = leap_resolution(n, y)
        if found is not None:
            return found
    return leap_resolution(n)


def guess_drop_leap_day(values, years: Optional[int] = None) -> tuple[np.ndarray, Optional[str]]:
    """:func:`drop_leap_day` as the displays read the profile (:func:`guess_leap_resolution`):
    ``(values, note)``, the values as the run uses them."""
    v = np.asarray(values, dtype=float).ravel()
    found = guess_leap_resolution(v.size, years)
    if found is None:
        return v, None
    return drop_leap_day(v, found[1])


def guess_mixed_leap_years(n_values: int, years: Optional[int] = None) -> Optional[tuple[int, int, int]]:
    """``(hours per value, years, leap years)`` when ``n_values`` are calendar years of
    which some, not all, have 29 February (8760 and 8784 hourly or 365 and 366 daily
    values mixed); None otherwise, and for any length :func:`guess_resolution` reads.

    The run refuses such a profile (:func:`profile_resolution` says how to fix it).
    With the plant's operating ``years`` their reading comes first; otherwise the
    years are found from the length (hourly first, up to :data:`GUESS_MAX_YEARS`).
    """
    n = int(n_values)
    if guess_resolution(n, years) is not None:
        return None
    if years and int(years) > 1:
        found = _mixed_leap_years(n, int(years))
        if found is not None:
            return found[0], int(years), found[1]
    for per_year, (hours, _first, day) in LEAP_YEAR.items():
        y = n // (per_year - day)
        if 2 <= y <= GUESS_MAX_YEARS:
            found = _mixed_leap_years(n, y)
            if found is not None and found[0] == hours:
                return hours, y, found[1]
    return None


def mixed_leap_message(n_values: int, years: Optional[int] = None) -> Optional[str]:
    """For displays: the run's message on a profile of calendar years with 29 February in
    some of them (:func:`guess_mixed_leap_years`), in the app language; None otherwise."""
    found = guess_mixed_leap_years(n_values, years)
    if found is None:
        return None
    hours, y, leap = found
    return _mixed_message(int(n_values), hours, y, leap)


def leap_resolution(n_values: int, years: Optional[int] = None) -> Optional[tuple[int, int]]:
    """``(hours per value, years)`` of a profile with 29 February in every year, or None.

    8784 hourly or 366 daily values for one year, or that times ``years`` for
    all operating years (``years`` not known: whole years up to
    :data:`GUESS_MAX_YEARS`).  A length that is a valid profile as it is (for
    example 732 = 61 years of monthly values) is not a leap-year profile.
    """
    n = int(n_values)
    if years is None:
        if _guess_standard(n) is not None:
            return None
    elif _resolution(n, int(years) if years else 1) is not None:
        return None
    for per_year, (hours, _first, _day) in LEAP_YEAR.items():
        if n == per_year:
            return hours, 1
        if n > per_year and n % per_year == 0:
            k = n // per_year
            if (years is None and k <= GUESS_MAX_YEARS) or (years is not None and k == int(years)):
                return hours, k
    return None


def drop_leap_day(values, years: Optional[int] = None) -> tuple[np.ndarray, Optional[str]]:
    """``(values, note)``: a leap-year profile without 29 February; ``note`` None otherwise.

    A profile of 8784 hourly values per year loses hours 1416-1439, one of 366
    daily values day 60 (index 59), in every year it covers (:func:`leap_resolution`
    with the operating ``years``, or whole years when they are not known).  The
    day is removed, the other values are not rescaled.  Any other profile comes
    back as it is (as a float array) with no note.
    """
    v = np.asarray(values, dtype=float).ravel()
    found = leap_resolution(v.size, years)
    if found is None:
        return v, None
    hours, k = found
    per_year = v.size // k
    _hours, first, day = LEAP_YEAR[per_year]
    keep = np.ones(per_year, dtype=bool)
    keep[first:first + day] = False
    out = v.reshape(k, per_year)[:, keep].ravel()
    if hours == 1:
        if k == 1:
            text = ui_text("Load profile with {n} hourly values (leap year): 29 February is dropped, "
                           "{used} values are used.")
        else:
            text = ui_text("Load profile with {n} hourly values ({years} leap years): 29 February is "
                           "dropped in each year, {used} values are used.")
    elif k == 1:
        text = ui_text("Load profile with {n} daily values (leap year): 29 February is dropped, "
                       "{used} values are used.")
    else:
        text = ui_text("Load profile with {n} daily values ({years} leap years): 29 February is "
                       "dropped in each year, {used} values are used.")
    return out, text.format(n=v.size, years=k, used=out.size)


def partial_years(n_values: int, years: Optional[int] = None) -> Optional[tuple[int, int]]:
    """``(hours per value, years covered)`` of ``n_values`` values that are whole years of
    hourly, daily or monthly values (also every year with 29 February: 8784 or 366) for at
    least 2 but fewer than the ``years`` operating years; None otherwise: one year, all
    ``years`` (:func:`profile_resolution`, :func:`leap_resolution`) or any other length.

    Such a profile is refused by the run unless its last year is repeated
    (:func:`repeat_last_year`, the demand window's option "Repeat the last year").
    """
    n = int(n_values)
    y = int(years) if years else 0
    if y < 3 or _resolution(n, y) is not None or leap_resolution(n, y) is not None:
        return None
    for per_year, hours in RESOLUTIONS.items():
        if n % per_year == 0 and 2 <= n // per_year < y:
            return hours, n // per_year
    for per_year, (hours, _first, _day) in LEAP_YEAR.items():
        if n % per_year == 0 and 2 <= n // per_year < y:
            return hours, n // per_year
    return None


def repeat_last_year(values, years: Optional[int] = None) -> tuple[np.ndarray, Optional[str]]:
    """``(values, note)``: a profile of 2 to ``years`` - 1 whole years (:func:`partial_years`,
    without 29 February: :func:`drop_leap_day` with the years it covers first) extended to
    all ``years`` operating years by repeating its last year; the note says so.  Any other
    profile comes back as it is (as a float array) with no note.
    """
    v = np.asarray(values, dtype=float).ravel()
    found = partial_years(v.size, years)
    if found is None or v.size // found[1] not in RESOLUTIONS:
        return v, None
    hours, covered = found
    per_year = v.size // covered
    y = int(years)
    out = np.concatenate([v, np.tile(v[-per_year:], y - covered)])
    if y - covered == 1:
        text = ui_text("Load profile with {n} {kind} covers {covered} of {years} operating years: "
                       "its last year is repeated for year {years}.")
    else:
        text = ui_text("Load profile with {n} {kind} covers {covered} of {years} operating years: "
                       "its last year is repeated for years {first} to {years}.")
    return out, text.format(n=v.size, kind=resolution_label(hours), covered=covered, years=y,
                            first=covered + 1)


def calculation_step(setting_hours: int, profile_hours: int) -> int:
    """The step a plant is calculated at: the coarser of its setting and its profile [h]."""
    return int(max(int(setting_hours), int(profile_hours)))


def common_step(steps) -> int:
    """The step of a joint run: the smallest calculation step of the plants [h]."""
    return int(min(int(s) for s in steps))


def steps_per_year(step: int) -> int:
    """Steps of ``step`` hours in one year (8760 h)."""
    step = int(step)
    if HOURS_PER_YEAR % step:
        raise ValueError(f"step {step} h does not divide a year of {HOURS_PER_YEAR} h")
    return HOURS_PER_YEAR // step


def to_step(values, from_hours: int, to_hours: int) -> np.ndarray:
    """A load series of ``from_hours`` per value on steps of ``to_hours`` [W].

    The series is held over each of its values' hours, then averaged over each
    step: mean power, the energy is kept.  A coarser input on a finer step is
    held constant over each of its values.  The series must span whole years.
    Same resolution: the input itself (no arithmetic).
    """
    v = np.asarray(values, dtype=float).ravel()
    a, b = int(from_hours), int(to_hours)
    if a == b:
        return v
    if a % b == 0:                         # finer step inside each value: held constant
        return np.repeat(v, a // b)
    hourly = np.repeat(v, a) if a > 1 else v
    if hourly.size % b:
        raise ValueError(f"{v.size} values of {a} h do not fill whole steps of {b} h")
    return hourly.reshape(-1, b).mean(axis=1)


def year_energy_wh(values, hours_per_value: int) -> tuple[float, float]:
    """``(sum of positive, sum of negative)`` energy [Wh] of the first year of a profile."""
    v = np.asarray(values, dtype=float).ravel()
    year = v[: HOURS_PER_YEAR // int(hours_per_value)]
    year = np.where(np.isfinite(year), year, 0.0) * float(hours_per_value)
    return float(year[year > 0].sum()), float(year[year < 0].sum())


def step_label(hours) -> str:
    """Label of a step for notes ("1 h", "24 h", "1 month (730 h)"), in the app language."""
    h = int(round(float(hours)))
    return ui_text("1 month (730 h)") if h == MONTH_HOURS else f"{h} h"


def resolution_label(hours_per_value) -> str:
    """Name of a profile resolution for notes ("hourly values", ...), in the app language."""
    h = int(hours_per_value)
    if h == 1:
        return ui_text("hourly values")
    if h == 24:
        return ui_text("daily values")
    if h == MONTH_HOURS:
        return ui_text("monthly values")
    return ui_text("{h}-h values").format(h=hours_per_value)


__all__ = [
    "HOURS_PER_YEAR", "MONTH_HOURS", "STEP_HOURS", "DEFAULT_STEP_HOURS", "RESOLUTIONS",
    "LEAP_YEAR", "nearest_step", "is_step", "step_hours", "profile_resolution", "guess_resolution",
    "guess_leap_resolution", "guess_drop_leap_day", "guess_mixed_leap_years", "mixed_leap_message",
    "leap_resolution", "drop_leap_day", "partial_years", "repeat_last_year", "calculation_step",
    "common_step", "steps_per_year", "to_step", "year_energy_wh", "step_label",
    "resolution_label",
]
