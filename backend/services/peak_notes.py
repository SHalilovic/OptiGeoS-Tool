# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Notes on peak loads read on a joint run's common time step (batch T3).

A BHE system with a monthly load table runs on 730-h steps; its peaks are added as
pulses afterwards (``optigeos_v2.peak_pulse``).  In a joint run the common step is the
smallest step of the systems, so a neighbour with an hourly profile can put the peak
system on 2- to 24-h steps.  The pulses are then taken at the true window ends, while
the run's monthly values are read at a step next to each peak, inside its month
(``PeakEvents.end_h`` / ``true_end_h``).  A window that begins at its month start, where
the month start or the window end is not a step, stays approximate (the step over the
month start mixes two months' loads): ``PeakEvents.approximate``.

* :func:`peak_step_info` -- the facts of one system's events, plain JSON data, stored as
  ``metadata["peak_step"]`` of the system's result (only when the reading is not exact);
* :func:`peak_step_note` -- the run note made from them (a warning when an event is
  approximate, else the note on the reading);
* :func:`peak_step_warning` -- the warning line of a result for the results windows.

The notes are ``UiText`` (``backend.i18n``): the event list is joined with ``ui_join``,
so a note stays language-neutral and renders in the language it is shown in.  Qt-free.
"""
from __future__ import annotations

from typing import Optional

import numpy as np

from ..i18n import ui_join, ui_text
from ..models.peaks import month_name, peak_kind_text
from ..models.timestep import MONTH_HOURS

__all__ = ["peak_step_info", "peak_step_note", "peak_step_warning"]

#: event pairs (load type, month) a note names; more are shown as "…"
MAX_NAMED_EVENTS = 3


def peak_step_info(events) -> Optional[dict]:
    """The reading of one system's peak events on its run axis, or None.

    None without events, on a 1-h or a monthly axis, and when no read node moved and no
    event is approximate.  Else ``{"step_h": int, "max_shift_h": float, "count": int,
    "events": [[kind, month], ...]}``: the step [h], the largest distance between a
    window end and the step it is read at [h], the number of approximate events and
    their distinct (load type, calendar month) pairs -- kind +1 heating / -1 cooling,
    month 1..12 -- by month, heating first.  ``events``: a ``PeakEvents``.
    """
    if events is None or not int(getattr(events, "K", 0) or 0):
        return None
    step = int(events.step_h)
    if step <= 1 or step >= MONTH_HOURS:
        return None
    shift = np.abs(np.asarray(events.shift_h, dtype=float))
    max_shift = float(np.max(shift)) if shift.size else 0.0
    approx = np.asarray(getattr(events, "approximate", np.zeros(shift.size, bool)), bool)
    count = int(np.count_nonzero(approx))
    if max_shift == 0.0 and count == 0:
        return None
    pairs = {(int(k), int(m)) for k, m in zip(np.asarray(events.kind)[approx],
                                              np.asarray(events.calendar_month)[approx])}
    ordered = sorted(pairs, key=lambda pair: (pair[1], -pair[0]))
    return {"step_h": step, "max_shift_h": max_shift, "count": count,
            "events": [[kind, month] for kind, month in ordered]}


def _events_text(pairs) -> str:
    """"heating peak, February; cooling peak, July" (at most :data:`MAX_NAMED_EVENTS`
    pairs, then "…"), language-neutral (``ui_join``)."""
    items = [ui_join(", ", [peak_kind_text(kind), month_name(month)])
             for kind, month in list(pairs)[:MAX_NAMED_EVENTS]]
    if len(pairs) > MAX_NAMED_EVENTS:
        items.append("…")
    return ui_join("; ", items)


def peak_step_note(info: dict) -> str:
    """The run note of :func:`peak_step_info`'s ``info``: the warning when an event is
    approximate (``info["count"] > 0``), else the note on where the monthly values are
    read."""
    step = int(info["step_h"])
    if int(info.get("count") or 0) > 0:
        return ui_text("Peaks at the start of a month on a {h}-h common step ({events}): their "
                       "outlet temperature is approximate and can be off by up to a few tenths "
                       "of a kelvin. A 1-h common step, or the peaks in the middle or at the end "
                       "of the month, give exact values.").format(
            h=step, events=_events_text(info.get("events") or []))
    return ui_text("Monthly values on a {h}-h common step: the peaks are calculated at their "
                   "own times; the monthly values are read at a step next to each peak, inside "
                   "its month (up to {s:g} h away).").format(
        h=step, s=float(info.get("max_shift_h") or 0.0))


def peak_step_warning(result) -> tuple:
    """``("approx", peak_step_note(info))`` when ``result.metadata["peak_step"]`` has
    approximate events (``count`` > 0), else ``(None, "")`` -- also for a result without
    metadata or with a damaged entry (a stored run)."""
    meta = getattr(result, "metadata", None)
    info = meta.get("peak_step") if isinstance(meta, dict) else None
    if not isinstance(info, dict):
        return None, ""
    try:
        if int(info.get("count") or 0) <= 0:
            return None, ""
        return "approx", peak_step_note(info)
    except (TypeError, ValueError, KeyError):
        return None, ""
