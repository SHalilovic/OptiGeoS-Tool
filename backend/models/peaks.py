# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Peak loads of a monthly load profile (batch 13): one short peak per month and load type.

A monthly profile gives the mean power of each month (730 h).  The monthly table of the
demand window adds, per month and load type, a peak power held for a few hours (default
6 h at the end of the month).  The run keeps its monthly steps; each peak is added as a
short pulse on top of them (``optigeos_v2.peak_pulse``), and the month's energy is kept:
the other hours of the month carry the lowered base load
``(730 h * mean - peak * hours) / (730 h - hours)`` (:func:`base_load_w`).  Heating peaks
and cooling peaks are separate scenarios, as in EED.

:class:`PeakLoads` holds the peaks on the ground side, one entry per value of a MONTHLY
``demand_w`` [W]: the change of the ground load against the month's mean during the
peak (``*_dp``, heating >= 0, cooling <= 0), the peak's duration and the end of its
window after the month start [h], and the ground load during the peak (mean + change,
NaN where the month has no peak).  The GUI builds it (``gui.core.monthly_table.peak_loads``);
the configs carry it as ``peaks`` (:func:`checked_peaks`).

numpy only (texts through :func:`backend.i18n.ui_text`).
"""
from __future__ import annotations

from dataclasses import dataclass, fields

import numpy as np

from ..i18n import ui_text
from .timestep import MONTH_HOURS

#: where in the month a peak lies (its window ends at the end, in the middle or after
#: ``hours`` from the start of the month; :func:`window_end_h`)
PEAK_POSITIONS = ("end", "middle", "start")
DEFAULT_PEAK_HOURS = 6
DEFAULT_PEAK_POSITION = "end"
#: the longest peak [h]: one hour less than a month (730 h), so a base load remains
MAX_PEAK_HOURS = MONTH_HOURS - 1
#: the load types of a peak (``PeakResult.kind``)
HEATING = 1
COOLING = -1


def _whole_hours(hours) -> int:
    """``hours`` as an int when it is a whole number from 1 to :data:`MAX_PEAK_HOURS`,
    else ValueError."""
    if isinstance(hours, bool):
        raise ValueError(f"peak duration must be a whole number of hours, got {hours!r}")
    try:
        value = float(hours)
    except (TypeError, ValueError):
        raise ValueError(f"peak duration must be a whole number of hours, got {hours!r}") from None
    if not (np.isfinite(value) and value == round(value) and 1 <= value <= MAX_PEAK_HOURS):
        raise ValueError(
            f"peak duration must be a whole number of hours from 1 to {MAX_PEAK_HOURS}, "
            f"got {hours!r}"
        )
    return int(round(value))


def window_end_h(position: str, hours: int) -> int:
    """The end of a peak's window after the start of its month [h].

    "end": 730 (the window is the last ``hours`` of the month), "middle":
    ``(730 + hours) // 2`` (centred, rounded down to a whole hour), "start": ``hours``.
    ValueError for another position or a duration that is not a whole number of
    hours from 1 to :data:`MAX_PEAK_HOURS`.
    """
    d = _whole_hours(hours)
    if position == "end":
        return MONTH_HOURS
    if position == "middle":
        return (MONTH_HOURS + d) // 2
    if position == "start":
        return d
    raise ValueError(f"unknown peak position {position!r}: expected one of {PEAK_POSITIONS}")


def base_load_w(mean_w, peak_w, hours):
    """The load in the other hours of a month with a peak [W]: the month's energy kept,
    ``(730 * mean - peak * hours) / (730 - hours)``.  A float for numbers, an array when
    any argument is an array."""
    if np.ndim(mean_w) or np.ndim(peak_w) or np.ndim(hours):
        mean = np.asarray(mean_w, dtype=float)
        peak = np.asarray(peak_w, dtype=float)
        h = np.asarray(hours, dtype=float)
        return (MONTH_HOURS * mean - peak * h) / (MONTH_HOURS - h)
    h = float(hours)
    return (MONTH_HOURS * float(mean_w) - float(peak_w) * h) / (MONTH_HOURS - h)


def month_name(m: int) -> str:
    """The name of month ``m`` (1 = January ... 12 = December) in the app language."""
    names = (
        ui_text("January"),
        ui_text("February"),
        ui_text("March"),
        ui_text("April"),
        ui_text("May"),
        ui_text("June"),
        ui_text("July"),
        ui_text("August"),
        ui_text("September"),
        ui_text("October"),
        ui_text("November"),
        ui_text("December"),
    )
    try:
        index = int(m)
    except (TypeError, ValueError):
        raise ValueError(f"month must be 1 to 12, got {m!r}") from None
    if not 1 <= index <= 12:
        raise ValueError(f"month must be 1 to 12, got {m!r}")
    return names[index - 1]


def peak_kind_text(kind) -> str:
    """"heating peak" / "cooling peak" in the app language.  ``kind``: +1 / -1
    (:data:`HEATING` / :data:`COOLING`, ``PeakResult.kind``) or "heating" / "cooling"
    (also "heat" / "cool", ``PeakEvents.describe``)."""
    if isinstance(kind, str):
        key = kind.strip().lower()
        if key in ("heating", "heat"):
            return ui_text("heating peak")
        if key in ("cooling", "cool"):
            return ui_text("cooling peak")
        raise ValueError(f"unknown peak kind {kind!r}")
    value = float(kind)
    if value > 0:
        return ui_text("heating peak")
    if value < 0:
        return ui_text("cooling peak")
    raise ValueError(f"unknown peak kind {kind!r}")


def _float_array(values) -> np.ndarray:
    """A 1-D float64 copy of ``values`` (never the caller's array)."""
    return np.array(values, dtype=float, copy=True).ravel()


@dataclass(frozen=True, eq=False)
class PeakLoads:
    """The peaks of a monthly load profile on the ground side, one entry per month [W].

    Each entry belongs to one value of a MONTHLY ``demand_w`` (the run's step load,
    already with COP / EER and domestic hot water):

    * ``heat_dp`` (>= 0) / ``cool_dp`` (<= 0): the ground load during the heating /
      cooling peak minus the month's mean ground load (0: no peak of that type);
    * ``*_hours``: the peak's duration [h], a whole number from 1 to 729;
    * ``*_end_h``: the end of the peak's window after the start of its month [h],
      ``hours <= end_h <= 730`` (:func:`window_end_h`);
    * ``*_load_w``: the ground load during the peak, mean + change (DHW included).

    Where a type has no peak (``dp == 0``) its hours and end are 0 and its load is NaN
    (set so on construction).  The arrays are read-only copies.
    """

    heat_dp: np.ndarray
    heat_hours: np.ndarray
    heat_end_h: np.ndarray
    heat_load_w: np.ndarray
    cool_dp: np.ndarray
    cool_hours: np.ndarray
    cool_end_h: np.ndarray
    cool_load_w: np.ndarray

    def __post_init__(self):
        n = None
        for kind, sign in (("heat", 1.0), ("cool", -1.0)):
            dp = _float_array(getattr(self, f"{kind}_dp"))
            hours = _float_array(getattr(self, f"{kind}_hours"))
            end = _float_array(getattr(self, f"{kind}_end_h"))
            load = _float_array(getattr(self, f"{kind}_load_w"))
            if n is None:
                n = dp.size
            if not dp.size == hours.size == end.size == load.size == n:
                raise ValueError("PeakLoads: all arrays need the same length")
            if not np.all(np.isfinite(dp)):
                raise ValueError(f"PeakLoads: {kind}_dp must be finite")
            if np.any(dp * sign < 0.0):
                rule = ">= 0" if sign > 0 else "<= 0"
                raise ValueError(f"PeakLoads: {kind}_dp must be {rule}")
            on = dp != 0.0
            h, e = hours[on], end[on]
            if not (np.all(np.isfinite(h)) and np.all(h == np.round(h))
                    and np.all((h >= 1) & (h <= MAX_PEAK_HOURS))):
                raise ValueError(
                    f"PeakLoads: {kind}_hours must be whole hours from 1 to {MAX_PEAK_HOURS} "
                    "where there is a peak"
                )
            if not (np.all(np.isfinite(e)) and np.all(e == np.round(e))
                    and np.all((e >= h) & (e <= MONTH_HOURS))):
                raise ValueError(
                    f"PeakLoads: {kind}_end_h must be whole hours from the duration to "
                    f"{MONTH_HOURS} where there is a peak"
                )
            hours_i = np.where(on, hours, 0.0).astype(np.int64)
            end_i = np.where(on, end, 0.0).astype(np.int64)
            load = np.where(on, load, np.nan)
            for name, arr in (("dp", dp), ("hours", hours_i), ("end_h", end_i),
                              ("load_w", load)):
                arr.setflags(write=False)
                object.__setattr__(self, f"{kind}_{name}", arr)

    def __len__(self) -> int:
        return int(self.heat_dp.size)

    def __eq__(self, other) -> bool:
        if not isinstance(other, PeakLoads):
            return NotImplemented
        return all(
            np.array_equal(getattr(self, f.name), getattr(other, f.name), equal_nan=True)
            for f in fields(self)
        )

    __hash__ = None

    def any(self) -> bool:
        """True when at least one month has a peak (a change of the ground load)."""
        return bool(np.any(self.heat_dp != 0.0) or np.any(self.cool_dp != 0.0))

    def counts(self) -> tuple:
        """``(months with a heating peak, months with a cooling peak)``."""
        return int(np.count_nonzero(self.heat_dp)), int(np.count_nonzero(self.cool_dp))

    def _map(self, func) -> "PeakLoads":
        return PeakLoads(**{f.name: func(getattr(self, f.name), f.name) for f in fields(self)})

    def tiled(self, reps: int) -> "PeakLoads":
        """The entries repeated ``reps`` times (a one-year table over the operating years)."""
        reps = int(reps)
        if reps < 1:
            raise ValueError(f"PeakLoads.tiled: reps must be >= 1, got {reps}")
        return self._map(lambda arr, _name: np.tile(arr, reps))

    def padded(self, n_idle_months: int) -> "PeakLoads":
        """The entries followed by ``n_idle_months`` months without a peak (idle years)."""
        n = int(n_idle_months)
        if n < 0:
            raise ValueError(f"PeakLoads.padded: n_idle_months must be >= 0, got {n}")

        def pad(arr, name):
            fill = np.nan if name.endswith("load_w") else 0
            return np.concatenate([arr, np.full(n, fill, dtype=arr.dtype)])

        return self._map(pad)


def no_peaks(n: int) -> PeakLoads:
    """``n`` months without a peak (every ``dp`` 0)."""
    zeros = np.zeros(int(n), dtype=float)
    nan = np.full(int(n), np.nan)
    return PeakLoads(zeros, zeros, zeros, nan, zeros, zeros, zeros, nan)


def design_loads_w(demand_w, peaks: "PeakLoads | None") -> tuple:
    """``(heat_w, cool_w)``: the largest heating (ground load > 0) and the largest cooling
    (ground load < 0, as a positive number) ground load [W], both >= 0 (0.0 without such a
    load).  ``demand_w`` and, with ``peaks``, the ground load during every peak
    (``heat_load_w`` and ``cool_load_w``, by their sign) count.  The fixed-spread flow is
    sized with them (the soil and flow batch)."""
    values = [] if demand_w is None else [np.asarray(demand_w, dtype=float).ravel()]
    if peaks is not None:
        for load in (peaks.heat_load_w, peaks.cool_load_w):
            values.append(load[np.isfinite(load)])
    heat = cool = 0.0
    for v in values:
        if not v.size:
            continue
        hi, lo = float(np.max(v)), float(np.min(v))
        if hi > heat:
            heat = hi
        if -lo > cool:
            cool = -lo
    return heat, cool


def design_load_w(demand_w, peaks: "PeakLoads | None") -> float:
    """The largest ground load [W] in magnitude: ``max(|demand_w|)`` and, with ``peaks``,
    the ground load during every peak (``|heat_load_w|``, ``|cool_load_w|``), i.e.
    ``max(design_loads_w(demand_w, peaks))``.  Without peaks it is
    ``float(np.max(np.abs(demand_w)))`` exactly; 0.0 without a load."""
    return max(design_loads_w(demand_w, peaks))


def checked_peaks(peaks: "PeakLoads | None", demand_w: np.ndarray,
                  hours_per_value: int) -> "PeakLoads | None":
    """``peaks`` as a config keeps them: None for None or peaks without any peak; ValueError
    unless the load profile ``demand_w`` is monthly (``hours_per_value`` 730) with one value
    per entry of ``peaks``."""
    if peaks is None:
        return None
    if not isinstance(peaks, PeakLoads):
        raise TypeError(f"peaks must be a PeakLoads or None, got {type(peaks).__name__}")
    if not peaks.any():
        return None
    size = int(np.asarray(demand_w).size)
    if int(hours_per_value) != MONTH_HOURS or len(peaks) != size:
        raise ValueError(ui_text(
            "The peak loads need a monthly load profile with one value per month "
            "({n} values, {m} peak entries).").format(n=size, m=len(peaks)))
    return peaks


__all__ = [
    "PEAK_POSITIONS",
    "DEFAULT_PEAK_HOURS",
    "DEFAULT_PEAK_POSITION",
    "MAX_PEAK_HOURS",
    "HEATING",
    "COOLING",
    "window_end_h",
    "base_load_w",
    "month_name",
    "peak_kind_text",
    "PeakLoads",
    "no_peaks",
    "design_loads_w",
    "design_load_w",
    "checked_peaks",
]
