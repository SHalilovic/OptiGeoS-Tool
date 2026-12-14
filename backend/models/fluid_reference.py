# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Where the fluid temperature limits T_min / T_max apply (batch P1, OW-01 / V-03).

Three points of the fluid loop can carry the limits (the "reference"):

* ``"outlet"``: the BHE outlet = the heat pump inlet (the default, and the only point
  before batch P1);
* ``"inlet"``: the BHE inlet = the heat pump outlet (VDI style: the coldest fluid in
  heating, and a limit there does not move when the spread changes);
* ``"mean"``: the mean of the BHE inlet and outlet (the EED / GHEtool convention).

The core computes the outlet.  The inlet comes from the energy balance of the whole field
(``q`` > 0 extraction, W per field, ``m c_p`` of the total flow), so every reference is the
outlet minus a shift that does not depend on the design (L, x, y)::

    T_checked = T_out - w q / (m c_p),   w = 0 (outlet), 1 (inlet), 0.5 (mean)

With a variable flow ``m(t)`` the shift uses the flow of the step on the steps the pump
runs (0 elsewhere: those steps do not count for the limits).  A limit on ``T_checked`` is a
time-varying bound on the outlet, ``T_min + s(t) <= T_out(t) <= T_max + s(t)``; the
optimizers keep their outlet rows and only shift the bounds and choose the critical hours
on ``T_out - s`` (the ``fluid_shift`` arguments of the core, see ``optigeos_v2``).

Stored keys (sparse: an absent key is the outlet): ``SimulationConfig`` /
``OptimizationConfig`` / ``SystemSpec.fluid_reference``; ``metadata["limits"]
["fluid_reference"]`` of a result (:func:`of_metadata`); the "reference" of a violation
entry; the "reference" of a stored fluid series (``backend.io.result_record``).

Every label of the batch that names a fluid temperature checked against the limits is
built here (B-07b): :func:`label`, :func:`short`, :func:`point`.  numpy only (texts through
:func:`backend.i18n.ui_text`, context "Backend").
"""
from __future__ import annotations

from typing import Optional

import numpy as np

from ..i18n import UiText, ui_text

#: the points the limits can apply to
REFERENCES = ("outlet", "inlet", "mean")
#: the point of a project, a system or a result without the key (today's behaviour)
DEFAULT = "outlet"
#: the label kinds of :func:`label`
KINDS = ("min", "max", "plain")

_WEIGHTS = {"outlet": 0.0, "inlet": 1.0, "mean": 0.5}


def normalise(ref) -> str:
    """``ref`` as one of :data:`REFERENCES` (None, an unknown value or another type:
    :data:`DEFAULT`)."""
    if isinstance(ref, str):
        text = ref.strip().lower()
        if text in _WEIGHTS:
            return text
    return DEFAULT


def weight(ref) -> float:
    """The weight ``w`` of the inlet in the checked temperature: 0 (outlet), 1 (inlet),
    0.5 (mean)."""
    return _WEIGHTS[normalise(ref)]


def is_default(ref) -> bool:
    """``ref`` is the outlet (today's behaviour; nothing to shift, no key to store)."""
    return normalise(ref) == DEFAULT


def of_metadata(metadata: Optional[dict]) -> str:
    """The reference of a result from its ``metadata["limits"]["fluid_reference"]``
    (a result without the key: the outlet)."""
    limits = (metadata or {}).get("limits") if isinstance(metadata, dict) else None
    if not isinstance(limits, dict):
        return DEFAULT
    return normalise(limits.get("fluid_reference"))


def shift_series(q_w, mcp_w_per_k, ref, flow=None, design_flow=None, cp=None):
    """The shift ``s`` [K] of the checked temperature (``T_checked = T_out - s``), or None
    for the outlet (no shift).

    ``q_w``: the ground load of every step [W] (> 0 extraction, the whole field);
    ``mcp_w_per_k``: m c_p of the total design flow [W/K].  With ``flow`` (the total mass
    flow of every step of a variable flow [kg/s], 0 = pump off) the shift is
    ``w q / (m(t) c_p)`` on the steps the pump runs and 0 on the others; ``cp`` [J/(kg K)]
    defaults to ``mcp_w_per_k / design_flow``.  The inlet's shift (w = 1) is exactly the
    term the services subtract for the inlet (``q / (m c_p)``), so ``T_out - s`` is their
    inlet bit for bit.
    """
    w = weight(ref)
    if w == 0.0:
        return None
    q = np.asarray(q_w, dtype=float).ravel()
    if flow is None:
        base = q / float(mcp_w_per_k)
        return base if w == 1.0 else w * base
    m = np.asarray(flow, dtype=float).ravel()
    if m.size != q.size:
        raise ValueError("fluid_reference.shift_series: the flow needs one value per load step")
    if cp is None:
        if design_flow is None or not float(design_flow) > 0.0:
            raise ValueError("fluid_reference.shift_series: a variable flow needs cp or the "
                             "design flow")
        cp = float(mcp_w_per_k) / float(design_flow)
    on = m > 0.0
    out = np.zeros(q.size, dtype=float)
    base = q[on] / (m[on] * float(cp))
    out[on] = base if w == 1.0 else w * base
    return out


def checked(outlet, inlet, ref):
    """The checked temperature ``(1 - w) outlet + w inlet`` (same unit as the inputs):
    ``outlet`` itself for the outlet, ``inlet`` itself for the inlet (no round-off)."""
    w = weight(ref)
    if w == 0.0:
        return outlet
    if w == 1.0:
        return inlet
    return (1.0 - w) * np.asarray(outlet, dtype=float) + w * np.asarray(inlet, dtype=float)


#: the days of the calendar months of a run year (the run drops 29 February: 8760 h a year)
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
#: the hour of the year each calendar month starts at (13 values, the last is 8760)
MONTH_START_H = tuple(int(24 * d) for d in np.concatenate([[0], np.cumsum(MONTH_DAYS)]))
_YEAR_H = 8760
_BLOCK_H = 730          # one twelfth of the year (a monthly profile's step)


def monthly_means(series, step_hours, pump_on=None, start_hour=0, calendar: bool = True):
    """The monthly means of a fluid temperature series (batch P1, V-06a: the base load).

    ``series``: one value per run step [°C] (the checked temperature of a result; with a
    monthly profile and peak loads the series without the peaks, which is the fluid
    temperature of the monthly mean load); ``step_hours``: the length of a step [h];
    ``pump_on``: bool per step (only those steps count; None: every step); ``start_hour``:
    where the series starts after 1 January 00:00 of the run's first year [h].  Values that
    are not finite do not count either.

    Returns ``(means, months)``: the mean of every month with at least one counted step and
    its index, counted from January of the first year (0 = January of year 1: calendar month
    ``months % 12 + 1`` of year ``months // 12 + 1``).

    Which months: the run's years have 8760 h (the run drops 29 February) and start on
    1 January, so the calendar is known for every step of the app when ``start_hour`` is a
    whole number of steps:

    * steps of 1 ... 24 h (they divide a day): the calendar months
      (:data:`MONTH_DAYS`: 744 h for January, 672 h for February, ...);
    * steps of 730 h (a monthly profile): every step is one calendar month;
    * otherwise (another step, a start inside a step), and with ``calendar`` False: blocks of
      730 h (8760 h / 12) from 1 January, a step belonging to the block its start falls in.
    """
    values = np.asarray(series, dtype=float).ravel()
    n = values.size
    keep = np.isfinite(values)
    if pump_on is not None:
        on = np.asarray(pump_on, dtype=bool).ravel()
        if on.size == n:
            keep &= on
    h = float(step_hours)
    if not (np.isfinite(h) and h > 0.0):
        raise ValueError("fluid_reference.monthly_means: the step must be a positive number of "
                         "hours")
    start = float(start_hour)
    begin = start + np.arange(n, dtype=float) * h          # the hour each step starts at
    aligned = float(np.round(start / h)) * h == start
    if calendar and aligned and h <= 24.0 and float(24.0 % h) == 0.0:
        year = np.floor(begin / _YEAR_H)
        in_year = begin - year * _YEAR_H
        month = np.searchsorted(np.asarray(MONTH_START_H, dtype=float), in_year, side="right") - 1
        index = (year * 12 + np.clip(month, 0, 11)).astype(np.int64)
    else:
        # a monthly profile's steps (730 h) are its calendar months; else 730-h blocks
        index = np.floor(begin / _BLOCK_H + 1e-9).astype(np.int64)
    if not np.any(keep):
        return np.zeros(0, dtype=float), np.zeros(0, dtype=np.int64)
    idx, vals = index[keep], values[keep]
    first = int(idx.min())
    sums = np.bincount(idx - first, weights=vals)
    counts = np.bincount(idx - first)
    found = np.flatnonzero(counts > 0)
    return sums[found] / counts[found], (found + first).astype(np.int64)


def label(ref, kind: str = "min", peaks: bool = False) -> UiText:
    """The label of the fluid temperature the limits apply to (results, report, log).

    ``kind``: "min", "max" or "plain"; ``peaks``: the value includes the peak loads
    (" (incl. peak loads)" appended).
    """
    ref = normalise(ref)
    if kind not in KINDS:
        raise ValueError(f"fluid_reference.label: kind must be one of {KINDS}, got {kind!r}")
    if ref == "inlet":
        if kind == "min":
            text = ui_text("Min. fluid temperature at the BHE inlet (heat pump outlet)")
        elif kind == "max":
            text = ui_text("Max. fluid temperature at the BHE inlet (heat pump outlet)")
        else:
            text = ui_text("Fluid temperature at the BHE inlet (heat pump outlet)")
    elif ref == "mean":
        if kind == "min":
            text = ui_text("Min. mean fluid temperature")
        elif kind == "max":
            text = ui_text("Max. mean fluid temperature")
        else:
            text = ui_text("Mean fluid temperature")
    else:
        if kind == "min":
            text = ui_text("Min. fluid temperature at the BHE outlet (heat pump inlet)")
        elif kind == "max":
            text = ui_text("Max. fluid temperature at the BHE outlet (heat pump inlet)")
        else:
            text = ui_text("Fluid temperature at the BHE outlet (heat pump inlet)")
    if peaks:
        return ui_text("{label} (incl. peak loads)").format(label=text)
    return text


def short(ref) -> UiText:
    """A short name of the point (legends, violation texts): "BHE outlet", "BHE inlet",
    "mean fluid"."""
    ref = normalise(ref)
    if ref == "inlet":
        return ui_text("BHE inlet")
    if ref == "mean":
        return ui_text("mean fluid")
    return ui_text("BHE outlet")


def point(ref) -> UiText:
    """The point as a choice ("Limits apply to: ..."): "BHE outlet (heat pump inlet)",
    "BHE inlet (heat pump outlet)", "Mean fluid temperature"."""
    ref = normalise(ref)
    if ref == "inlet":
        return ui_text("BHE inlet (heat pump outlet)")
    if ref == "mean":
        return ui_text("Mean fluid temperature")
    return ui_text("BHE outlet (heat pump inlet)")


__all__ = ["REFERENCES", "DEFAULT", "KINDS", "MONTH_DAYS", "MONTH_START_H", "normalise",
           "weight", "is_default", "of_metadata", "shift_series", "checked", "monthly_means",
           "label", "short", "point"]
