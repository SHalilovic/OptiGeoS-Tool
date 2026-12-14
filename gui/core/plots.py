# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""One drawing function per plot: the results windows and the report draw with the same code.

Each function draws into a Matplotlib axes (or figure) it is given, so a window draws on
its canvas and the report on a figure of its own size.  ``style`` switches the look:

* :data:`SCREEN`: font sizes through :func:`gui.style.chart_pt` (they follow the Text size
  setting), slightly wider lines, borehole markers that scale with the zoom;
* :data:`REPORT`: the fixed sizes of the report (``gui/core/report_builder.py``, which
  draws each chart at its size on the A4 page: a font of n pt is n pt on paper), legends
  outside the plots, opaque lines.  Only the report draws in this style.

The texts are passed in by the caller (``texts``), so each keeps its own translation
context: the report's chart labels are those of "ReportBuilder", the windows' their own.

Plots here: the fluid temperatures (:func:`draw_fluid`, with markers at the peak loads of
a monthly profile), the ground temperature map (:func:`draw_soil_map`, with
:func:`draw_boreholes` and :class:`BoreholePicker`), the borehole layout
(:func:`draw_layout`) and the load profile (:func:`draw_demand`, with its peak loads).
The report's figures of batch T2: the site plan with BHE IDs, the area and the smallest
distances (:func:`draw_site_plan`; batch T3: with the other BHE systems of a joint run,
:class:`SiteSystem`), the monthly ground energies (:func:`draw_monthly_energy`) and the
geological profile with the ground temperature (:func:`draw_ground_profile`).

The ground temperature map of the results windows (batch T2) is a map view: the available
areas as outlines (:class:`MapArea`), the heat map over a muted OpenStreetMap background
(:func:`draw_basemap`, an image of :mod:`gui.core.basemap` placed in the run frame by an
affine transform), centred and filling its axes (:func:`fit_map_view`), with a slim colour
bar next to it.  A call without the map-view arguments (``areas``, ``overlay``,
``basemap``) draws the map as before (the report).

Batch P1: a map shows the temperature or its change ΔT from the undisturbed ground
(``quantity`` of :func:`draw_soil_map`), :func:`map_value_at` reads it at a point
(bilinear) for the cursor text, :func:`month_axis` labels a one-year chart by month, and
the limit lines of :func:`draw_fluid` can say where the limits apply (``limit_note``).

Batch P2 (item 4): a map of points with triangles (rings around the boreholes and a grid
between them, ``SoilField.triangles``) is drawn and read through its triangulation
(:func:`map_triangulation`); a meshgrid map (results before batch P2) as before.
"""

from __future__ import annotations

import logging
import weakref
from dataclasses import dataclass
from typing import Optional

import numpy as np
from matplotlib.collections import EllipseCollection
from matplotlib.colors import TwoSlopeNorm
from matplotlib.layout_engine import ConstrainedLayoutEngine

from gui.style import chart_pt

SCREEN = "screen"
REPORT = "report"

#: the temperatures of a fluid chart, in drawing order (the mean on top of the others)
FLUID_KINDS = ("inlet", "outlet", "mean")
#: one colour per temperature when a chart shows one result
KIND_COLORS = {"inlet": "#2E7D32", "outlet": "#C62828", "mean": "#212121"}
#: the line style per temperature when the colour stands for a system or a version
KIND_DASHES = {"mean": "-", "inlet": "--", "outlet": ":"}
#: the dashed limit lines (T_max, T_min)
LIMIT_LINES = (("t_max", "#C62828", "T_max"), ("t_min", "#1565C0", "T_min"))
#: borehole markers: normal and pilot fill, and the ring of the selected one
BOREHOLE_COLOR = "#D32F2F"
PILOT_COLOR = "#7C3AED"
HIGHLIGHT_COLOR = "#FFB300"
_SCREEN_LINE = 1.5  # screen lines are this much wider than the report's
#: the fluid temperature at a peak load (batch 13): ▼ at a heating peak (+1), ▲ at a cooling
#: peak (-1), by ``PeakResult.kind``
FLUID_PEAK_MARKERS = ((1, "v"), (-1, "^"))
#: the peaks of a monthly load profile (as in the demand window): ▲ heating, ▼ cooling
DEMAND_PEAK_MARKERS = (("heat", "^", "#D32F2F"), ("cool", "v", "#1565C0"))
_MONTH_HOURS = 730
#: the map view of a ground temperature map: the margin around the map's region (each
#: side, a share of its size), the heat map's opacity over a background map, and the face
#: of the axes where the background is missing or still loading
MAP_MARGIN = 0.06
OVERLAY_ALPHA = 0.75
MAP_PENDING_FACE = "#F1F5F9"
#: what a ground temperature map shows (batch P1, V-08): the temperature [°C] or its change
#: from the undisturbed ground at the map's depth ΔT [K]
TEMPERATURE = "temperature"
CHANGE = "change"
MAP_QUANTITIES = (TEMPERATURE, CHANGE)
#: the number of colour levels of a ground temperature map
MAP_LEVELS = 40
#: the artists of a background map, found again by their gid (:func:`clear_basemap`)
BASEMAP_GID = "basemap"
ATTRIBUTION_GID = "basemap_attribution"
NOTE_GID = "basemap_note"
_AREA_WIDTH = 1.6
_FADED_AREA_ALPHA = 0.45
_FADED_AREA_DASHES = (0, (4, 3))
_NOTE_COLOR = "#64748B"
_ATTRIBUTION_COLOR = "#334155"


class _AspectLimitsFilter(logging.Filter):
    """Matplotlib logs "Ignoring fixed x limits to fulfill fixed data aspect …" whenever a
    zoom to a rectangle meets an equal-aspect map view (``adjustable="datalim"``): the
    view is widened as intended, so the message is dropped (the app's log stays clean)."""

    def filter(self, record):
        try:
            return not str(record.getMessage()).startswith("Ignoring fixed")
        except Exception:
            return True


_MPL_AXES_LOG = logging.getLogger("matplotlib.axes._base")
if not any(isinstance(f, _AspectLimitsFilter) for f in _MPL_AXES_LOG.filters):
    _MPL_AXES_LOG.addFilter(_AspectLimitsFilter())


def _pt(size, style):
    """A font size of ``style``: the report's fixed size, on screen :func:`chart_pt`."""
    return size if style == REPORT else chart_pt(size)


def _screen_axes(ax) -> None:
    """Tick labels of a screen chart in the chosen text size."""
    ax.tick_params(labelsize=chart_pt(8))


# ---------------------------------------------------------------------------
# fluid temperatures
# ---------------------------------------------------------------------------
def fluid_series(result) -> dict:
    """``{"t", "inlet", "outlet", "mean"}`` of a simulation result (arrays, NaN kept), and
    ``"peaks"`` (:func:`peak_series`) when the result has peak loads (``result.peaks``)."""
    t = np.asarray(result.time_years, dtype=float)
    inlet = np.asarray(result.inlet_temperature, dtype=float)
    outlet = np.asarray(result.outlet_temperature, dtype=float)
    out = {"t": t, "inlet": inlet, "outlet": outlet, "mean": (inlet + outlet) / 2.0}
    peaks = peak_series(getattr(result, "peaks", None))
    if peaks is not None:
        out["peaks"] = peaks
    return out


def peak_series(peaks) -> Optional[dict]:
    """The fluid temperatures at the peak loads of a run (a ``PeakResult``) as arrays:
    ``{"t", "kind", "month", "year", "hours", "load_w", "outlet", "inlet"}`` (``t``: the
    end of each peak [years, the frame of the series]; ``kind`` +1 heating, -1 cooling);
    None without peaks."""
    if peaks is None or not len(peaks):
        return None
    return {
        "t": np.asarray(peaks.time_years, dtype=float),
        "kind": np.asarray(peaks.kind, dtype=int),
        "month": np.asarray(peaks.month, dtype=int),
        "year": np.asarray(peaks.year, dtype=int),
        "hours": np.asarray(peaks.hours, dtype=int),
        "load_w": np.asarray(peaks.load_w, dtype=float),
        "outlet": np.asarray(peaks.outlet, dtype=float),
        "inlet": np.asarray(peaks.inlet, dtype=float),
    }


def outlet_extremes(result) -> Optional[dict]:
    """The outlet key figures of a result with peak loads, for the results windows and the
    report; None without peaks (``result.peaks``).

    ``{"min", "max"}``: the design values (``min/max_mean_fluid_temperature``: the series
    and every peak); ``{"min_event", "max_event"}``: the peak a design value is reached at
    (``PeakResult.event``: kind, month, year, hours, ...), None when the series reaches it;
    ``{"series_min", "series_max"}``: the series alone (the monthly mean loads)."""
    peaks = getattr(result, "peaks", None)
    if result is None or peaks is None:
        return None
    lo, hi = float(result.min_mean_fluid_temperature), float(result.max_mean_fluid_temperature)
    s_lo, s_hi = float(result.min_outlet_series), float(result.max_outlet_series)
    return {
        "min": lo,
        "max": hi,
        "min_event": peaks.at_min() if lo < s_lo else None,
        "max_event": peaks.at_max() if hi > s_hi else None,
        "series_min": s_lo,
        "series_max": s_hi,
    }


def valid_span(series) -> tuple:
    """``(first, last)`` year with values of ``series`` (a plant of a joint run has NaN
    outside its own years); ``(0, 0)`` without values."""
    t = np.asarray(series.get("t", []), dtype=float)
    if not t.size:
        return 0.0, 0.0
    out = np.asarray(series.get("outlet", t), dtype=float)
    valid = t[np.isfinite(out)] if out.shape == t.shape else t
    if not valid.size:
        valid = t
    return float(valid[0]), float(valid[-1])


@dataclass
class FluidCurves:
    """The fluid temperatures of one result in a chart.

    ``series``: :func:`fluid_series` (or a stored run's ``run_cache.series_of``);
    ``label``: the name of the system or version ("" for the one result a chart shows);
    ``color``: one colour for every temperature (a system or a version, the temperatures
    then differ by :data:`KIND_DASHES`); None: by temperature (:data:`KIND_COLORS`);
    ``peaks``: the temperatures at the peak loads (:func:`peak_series`); None: the
    series' own ``"peaks"`` (none without them).
    """

    series: dict
    label: str = ""
    color: Optional[str] = None
    peaks: Optional[dict] = None


def draw_fluid(
    ax,
    curves,
    *,
    texts,
    style=SCREEN,
    kinds=FLUID_KINDS,
    span=None,
    limits=None,
    widths=(0.6, 0.9),
    title=None,
    legend=True,
    ylabel=True,
    labels=None,
    order=FLUID_KINDS,
    peak_kinds=None,
    limit_note=None,
):
    """Draw fluid temperatures into ``ax``.

    ``curves``: :class:`FluidCurves`, drawn in that order.  ``texts``: ``{"inlet",
    "outlet", "mean", "time", "temperature"}`` (the temperatures' names and the axis
    labels).  ``kinds``: the temperatures to draw.  ``span``: ``(from, to)`` [years]
    (None: all).  ``limits``: a dict ``{"t_min", "t_max"}`` or a list of them (one per
    system); each value is drawn once, dashed.  ``widths``: the line widths of inlet /
    outlet and of the mean (report sizes; a screen chart draws them wider).  ``legend``:
    name the lines and show the legend; ``labels``: name the lines (default: ``legend``),
    for a caller that adds more lines and shows the legend itself.  ``order``: the
    temperatures' drawing order (the last on top; default: the mean on top).
    ``limit_note`` (batch P1, OW-01): appended to the names "T_min" / "T_max" of the limit
    lines, e.g. " (BHE inlet)" (None: the names alone).

    Peak loads (a curve's ``peaks`` or its series' ``"peaks"``, :func:`peak_series`): the
    outlet (and the inlet) at the end of each peak as markers in the temperature's colour,
    ▼ at a heating peak and ▲ at a cooling peak, the inlet's hollow; only the
    temperatures drawn (of ``peak_kinds``, None: all) and the peaks within ``span``.
    Their legend entries are ``texts["outlet_peak"]`` / ``texts["inlet_peak"]`` (no
    entry without the text).
    """
    if labels is None:
        labels = legend
    if peak_kinds is not None:
        peak_kinds = tuple(kind for kind in kinds if kind in peak_kinds)
    thin, thick = widths
    if style != REPORT:
        thin, thick = thin * _SCREEN_LINE, thick * _SCREEN_LINE
    for curve in curves:
        series = curve.series or {}
        t = np.asarray(series.get("t", []), dtype=float)
        if not t.size:
            continue
        mask = np.ones(t.shape, dtype=bool)
        if span is not None:
            mask = (t >= span[0]) & (t <= span[1])
        for kind in order:
            if kind not in kinds:
                continue
            values = np.asarray(series.get(kind, []), dtype=float)
            if values.shape != t.shape:
                continue
            name = texts[kind] if not curve.label else f"{curve.label} · {texts[kind]}"
            options = {"lw": thick if kind == "mean" else thin}
            if curve.color is None:
                options["color"] = KIND_COLORS[kind]
                if kind != "mean" and style != REPORT:
                    # the report draws them opaque: a dense series stays in its colour
                    options["alpha"] = 0.75
            else:
                options.update(color=curve.color, linestyle=KIND_DASHES[kind])
            if labels:
                options["label"] = name
            ax.plot(t[mask], values[mask], **options)
        peaks = curve.peaks if curve.peaks is not None else series.get("peaks")
        if peaks:
            marked = kinds if peak_kinds is None else peak_kinds
            _draw_fluid_peaks(ax, peaks, curve, texts, style, marked, span, labels)
    _draw_limits(ax, limits, style, limit_note)
    if style == REPORT:
        ax.set_xlabel(texts["time"])
        if ylabel:
            ax.set_ylabel(texts["temperature"])
        if title:
            ax.set_title(title, fontsize=9)
        ax.grid(True, ls="--", lw=0.5, alpha=0.4)
        if legend:
            ax.legend(fontsize=7)
        return
    ax.set_xlabel(texts["time"], fontsize=chart_pt(9))
    if ylabel:
        ax.set_ylabel(texts["temperature"], fontsize=chart_pt(9))
    if title:
        ax.set_title(title, fontsize=chart_pt(10))
    ax.grid(True, ls="--", alpha=0.4)
    _screen_axes(ax)
    if span is not None:
        ax.set_xlim(*span)
    if legend and ax.get_legend_handles_labels()[0]:
        ax.legend(loc="upper right", fontsize=chart_pt(7), framealpha=0.85)


def _draw_fluid_peaks(ax, peaks, curve, texts, style, kinds, span, labels):
    """The markers of the peak loads of one curve (see :func:`draw_fluid`)."""
    t = np.asarray(peaks.get("t", []), dtype=float)
    sign = np.asarray(peaks.get("kind", []))
    if not t.size or sign.shape != t.shape:
        return
    shown = np.ones(t.shape, dtype=bool)
    report = style == REPORT
    if span is not None:
        # the report: a peak at the start of the span ends the year before it
        shown = ((t > span[0]) if report else (t >= span[0])) & (t <= span[1])
    size = 3.5 if report else 5.0
    for temp in ("outlet", "inlet"):
        values = np.asarray(peaks.get(temp, []), dtype=float)
        if temp not in kinds or values.shape != t.shape:
            continue
        color = KIND_COLORS[temp] if curve.color is None else curve.color
        text = texts.get(f"{temp}_peak")
        name = text if not (curve.label and text) else f"{curve.label} · {text}"
        named = False
        for kind, marker in FLUID_PEAK_MARKERS:
            chosen = shown & (sign == kind) & np.isfinite(values)
            if not chosen.any():
                continue
            options = {
                "linestyle": "None",
                "marker": marker,
                "markersize": size,
                "markeredgecolor": color,
                "markerfacecolor": color if temp == "outlet" else "none",
                "markeredgewidth": 0.8,
                "zorder": 3,
            }
            if report:
                options["clip_on"] = False  # a peak at the axis' end is shown whole
            if labels and name and not named:
                options["label"] = name
                named = True
            ax.plot(t[chosen], values[chosen], **options)


def _draw_limits(ax, limits, style, note=None):
    """The dashed T_max / T_min lines of ``limits`` (a dict or a list of dicts), each value
    once, named at the left edge (a screen chart: it stays in view when the chart is
    moved; the report: also when the values start later than the axis, e.g. a system of a
    joint run that starts in a later year); ``note`` follows the name (where the limits
    apply, e.g. " (BHE inlet)")."""
    if not limits:
        return
    note = str(note) if note else ""
    sets = [limits] if isinstance(limits, dict) else [lim for lim in limits if lim]
    done = set()
    for key, color, label in LIMIT_LINES:
        for lim in sets:
            value = lim.get(key)
            if value is None or (key, float(value)) in done:
                continue
            done.add((key, float(value)))
            report = style == REPORT
            ax.axhline(value, color=color, ls="--", lw=0.8 if report else 1)
            name = ax.text(
                0.005,
                value,
                f" {label}{note}",
                transform=ax.get_yaxis_transform(),
                fontsize=7 if report else chart_pt(8),
                color=color,
                va="bottom",
                clip_on=True,  # a limit zoomed out of view is not drawn outside the axes
            )
            name.set_in_layout(False)  # nor does it move the chart's frame


def keep_frame_on_zoom(fig) -> None:
    """Lay ``fig`` (constrained layout) out when it is drawn after being built or resized,
    and keep that frame while the chart is zoomed or moved: the axes box and the legend
    stay where they are (the layout otherwise runs at every draw and moves them as the
    tick labels change).  Call it after ``fig.set_layout_engine("constrained")``; once per
    figure is enough (later calls do nothing)."""
    if getattr(fig, "_optigeos_keep_frame", False):
        return
    fig._optigeos_keep_frame = True  # pylint: disable=protected-access

    def laid_out(_event):
        # the draw that just ended laid the chart out: keep its frame from now on
        if isinstance(fig.get_layout_engine(), ConstrainedLayoutEngine):
            fig.set_layout_engine("none")

    def resized(_event):
        fig.set_layout_engine("constrained")  # a new size: lay it out again

    fig.canvas.mpl_connect("draw_event", laid_out)
    fig.canvas.mpl_connect("resize_event", resized)


def month_axis(ax, end, label) -> None:
    """The x axis of the year ending at ``end`` [years] by month (batch P1, V-09; the
    report's axis, ``report_builder._month_axis``): 1 … 12 in the middle of each month, the
    grid at the month boundaries (a year starts with January, as the load profiles do),
    ``label`` as the axis label (None: the label stays); years as they are when ``end`` is
    no whole year.  The label keeps the font size the chart gave its axis label."""
    base = end - 1.0
    ax.set_xlim(base, end)
    if abs(end - round(end)) > 1e-6:
        return
    ax.set_xticks([base + (m - 0.5) / 12.0 for m in range(1, 13)])
    ax.set_xticklabels([str(m) for m in range(1, 13)])
    ax.set_xticks([base + m / 12.0 for m in range(13)], minor=True)
    ax.tick_params(axis="x", which="major", length=0)
    ax.tick_params(axis="x", which="minor", length=3.0)
    ax.grid(False, axis="x", which="major")
    ax.grid(True, axis="x", which="minor", ls="--", lw=0.5, alpha=0.4)
    if label is not None:
        ax.set_xlabel(label)


# ---------------------------------------------------------------------------
# ground temperature map
# ---------------------------------------------------------------------------
def soil_map_depth(soil_field) -> Optional[float]:
    """The depth [m] of the horizontal section a ground temperature map shows (a joint
    run's ``z``, else half the borehole length the map was made with); None: not known."""
    model = getattr(soil_field, "depth_model", None) or {}
    try:
        if model.get("z") is not None:
            return float(model["z"])
        if model.get("length") is not None:
            return float(model["length"]) / 2.0
    except (TypeError, ValueError):
        return None
    return None


def borehole_diameter(positions) -> float:
    """The diameter [m] of a screen borehole marker: a third of the typical distance to the
    nearest neighbour, between 0.6 m and 3 m (1.5 m for a single borehole).  In metres, so
    a marker grows when the chart is zoomed in and crowded fields stay readable."""
    pos = np.asarray(positions, dtype=float).reshape(-1, 2)
    if len(pos) < 2:
        return 1.5
    diff = pos[:, None, :] - pos[None, :, :]
    dist = np.hypot(diff[..., 0], diff[..., 1])
    np.fill_diagonal(dist, np.inf)
    nearest = dist.min(axis=1)
    nearest = nearest[np.isfinite(nearest) & (nearest > 0)]
    if not nearest.size:
        return 1.5
    return float(np.clip(np.median(nearest) / 3.0, 0.6, 3.0))


def draw_boreholes(ax, positions, *, pilots=None, style=SCREEN, labels=None):
    """Borehole markers in ``ax``; the collections drawn.

    Screen: semi-transparent circles sized in metres (:func:`borehole_diameter`), so
    they scale with the zoom; pilot boreholes in :data:`PILOT_COLOR`.  Report: the
    black crosses of the report's map.  ``labels``: ``(boreholes, pilots)`` legend
    texts (None: no legend entries).
    """
    pos = np.asarray(positions, dtype=float).reshape(-1, 2)
    if not len(pos):
        return []
    if style == REPORT:
        # above the map (contours at zorder 2, area outlines at 3), as on screen
        return [
            ax.scatter(
                pos[:, 0], pos[:, 1], c="black", marker="x", s=26, linewidths=0.8, zorder=4
            )
        ]
    mask = np.asarray(pilots if pilots is not None else [], dtype=bool)
    if mask.shape != (len(pos),):
        mask = np.zeros(len(pos), dtype=bool)
    size = borehole_diameter(pos)
    drawn = []
    for chosen, face, label in (
        (~mask, "#000000", None if labels is None else labels[0]),
        (mask, PILOT_COLOR, None if labels is None else labels[1]),
    ):
        if not chosen.any():
            continue
        n = int(chosen.sum())
        markers = EllipseCollection(
            np.full(n, size),
            np.full(n, size),
            np.zeros(n),
            units="xy",
            offsets=pos[chosen],
            offset_transform=ax.transData,
            facecolors=face,
            edgecolors="black",
            linewidths=0.6,
            alpha=0.55,
            zorder=4,
        )
        if label:
            markers.set_label(label)
        ax.add_collection(markers)
        drawn.append(markers)
    return drawn


@dataclass(frozen=True)
class MapArea:
    """An available area on a ground temperature map: ``rings`` ((N, 2) arrays in the run
    frame, outer rings and holes; :func:`gui.core.basemap.area_rings_in_frame`), drawn as
    outlines in ``color`` (a system's ``line`` shade); ``label``: its legend entry (None:
    none); ``faded``: paler and dashed (another system of a joint run while one is shown)."""

    rings: list
    color: str
    label: Optional[str] = None
    faded: bool = False


def _draw_areas(ax, areas, style) -> list:
    """The outlines of :class:`MapArea` s (closed rings, no fill: the heat map stays
    readable); the lines drawn."""
    drawn = []
    width = _AREA_WIDTH if style != REPORT else _AREA_WIDTH * 0.75
    for area in areas or []:
        named = False
        for ring in area.rings or []:
            ring = np.asarray(ring, dtype=float).reshape(-1, 2)
            if len(ring) < 2:
                continue
            if not np.allclose(ring[0], ring[-1]):
                ring = np.vstack([ring, ring[:1]])
            options = {"color": area.color, "lw": width, "zorder": 3}
            if area.faded:
                options.update(alpha=_FADED_AREA_ALPHA, linestyle=_FADED_AREA_DASHES)
            if area.label and not named:
                options["label"] = area.label
                named = True
            (line,) = ax.plot(ring[:, 0], ring[:, 1], **options)
            drawn.append(line)
    return drawn


def _change_colors(values):
    """``(cmap, norm)`` of a map of temperature changes: cooled and warmed ground ->
    "RdBu_r" centred at 0 K (white), the same colour scale on both sides (a warming of a
    few hundredths of a kelvin next to a cooling of several kelvin stays near white, not
    deep red); only cooled -> "Blues_r", only warmed -> "Reds" (0 K white in both); norm
    None: the colour range of the data."""
    finite = values[np.isfinite(values)]
    if not finite.size:
        return "RdBu_r", None
    low, high = float(finite.min()), float(finite.max())
    if low < 0.0 < high:
        span = max(-low, high)
        return "RdBu_r", TwoSlopeNorm(vcenter=0.0, vmin=-span, vmax=span)
    if high <= 0.0:
        return "Blues_r", None
    return "Reds", None


def draw_soil_map(
    fig, ax, soil_field, *, texts, style=SCREEN, pilots=None, title=None, colorbar=True,
    own=None, areas=None, overlay=False, basemap=None, quantity=TEMPERATURE, cbar_label=None,
):
    """The ground temperature map of ``soil_field`` in ``ax`` (filled contours, NaN
    outside its region) with its boreholes and a colour bar; the contour set.  A map of
    points with triangles (batch P2: rings around the boreholes, a grid between them) is
    drawn through its triangulation (``tricontourf``, :func:`map_triangulation`: only its
    triangles are filled), a meshgrid map (results before batch P2) with ``contourf``;
    colours, levels and the rest are the same.

    ``quantity`` (batch P1, V-08): :data:`TEMPERATURE` the temperature [°C] (colours
    "RdYlBu_r"); :data:`CHANGE` the change from the undisturbed ground ``grid -
    soil_field.t_soil_base`` [K] (:func:`map_values`): cooled and warmed ground in
    "RdBu_r" with 0 K white in the middle (``TwoSlopeNorm``), only cooled "Blues_r", only
    warmed "Reds"; :data:`MAP_LEVELS` levels either way.  ``cbar_label``: the colour bar's
    label (None: ``texts["temperature"]``).

    ``texts``: ``{"temperature"}`` (the colour bar's label, None: none) and on screen
    ``{"boreholes", "pilots"}`` (legend entries of the markers).  ``title``: the
    chart title (screen; the report states the section in its caption).  ``own``
    (report): a boolean mask over the map's boreholes, those of the system reported (a
    joint run's map has every system's); the others are drawn as grey circles, named
    ``texts["own"]`` / ``texts["others"]`` in a legend above the map.

    The map view (batch T2; any of these arguments given): ``areas``: :class:`MapArea` s
    drawn as outlines; ``overlay``: the heat map at :data:`OVERLAY_ALPHA` over a
    background map (the colour bar too), the axes face :data:`MAP_PENDING_FACE` where
    the background is missing; ``basemap``: a :class:`gui.core.basemap.BasemapImage`
    drawn under the map (:func:`draw_basemap`, with ``texts["attribution"]``), the view
    set to the one it was made for.  Without a complete background,
    ``texts["basemap_note"]`` (loading, not available, incomplete) is written at the
    lower edge.  On screen the map keeps its axes box (equal aspect by the data limits:
    the caller centres it with :func:`fit_map_view` after the layout), the colour bar is
    slim, and the legend (areas, pilots) sits upper left.
    """
    mapped = areas is not None or bool(overlay) or basemap is not None
    values = map_values(soil_field, quantity)
    grid = np.ma.masked_invalid(values)
    options = {"cmap": "RdYlBu_r"}
    if quantity == CHANGE:
        cmap, norm = _change_colors(values)
        options["cmap"] = cmap
        if norm is not None:
            options["norm"] = norm
    if mapped:
        options.update(zorder=2, alpha=OVERLAY_ALPHA if overlay else 1.0)
    triangulation = map_triangulation(soil_field)
    if triangulation is not None:
        contours = ax.tricontourf(
            triangulation, np.asarray(values, dtype=float).ravel(), levels=MAP_LEVELS, **options
        )
    else:
        contours = ax.contourf(soil_field.xv, soil_field.yv, grid, levels=MAP_LEVELS, **options)
    bar_label = cbar_label if cbar_label is not None else texts.get("temperature")
    area_lines = _draw_areas(ax, areas, style)
    if overlay or basemap is not None:
        ax.set_facecolor(MAP_PENDING_FACE)
    if basemap is not None:
        draw_basemap(ax, basemap, texts.get("attribution"), style=style)
        x0, x1, y0, y1 = basemap.view
        ax.set_xlim(x0, x1)
        ax.set_ylim(y0, y1)
        ax.set_autoscale_on(False)
    if (overlay or basemap is not None) and (basemap is None or not basemap.complete):
        set_basemap_note(
            ax, texts.get("basemap_note"), beside_attribution=basemap is not None, style=style
        )
    positions = np.asarray(soil_field.positions, dtype=float).reshape(-1, 2)
    if style == REPORT:
        handles, names = [], []
        mine = np.asarray(own if own is not None else [], dtype=bool)
        if mine.shape == (len(positions),) and mine.any() and not mine.all():
            drawn = draw_boreholes(ax, positions[mine], style=REPORT)
            drawn.append(
                ax.scatter(
                    positions[~mine, 0],
                    positions[~mine, 1],
                    marker="o",
                    s=14,
                    facecolors="none",
                    edgecolors="#374151",
                    linewidths=0.7,
                    zorder=4,
                )
            )
            own_names = (texts.get("own"), texts.get("others"))
            if all(own_names):
                handles, names = drawn, list(own_names)
        else:
            draw_boreholes(ax, positions, style=REPORT)
        for line in area_lines:
            if not str(line.get_label()).startswith("_"):
                handles.append(line)
                names.append(line.get_label())
        if handles:
            ax.legend(
                handles,
                names,
                loc="lower center",
                bbox_to_anchor=(0.5, 1.0),
                ncol=min(3, len(handles)),
                frameon=False,
                fontsize=7.5,
            )
        ax.set_aspect("equal")
        ax.set_xlabel("x [m]")
        ax.set_ylabel("y [m]")
        if colorbar:
            fig.colorbar(contours, ax=ax, label=bar_label, shrink=0.9)
        return contours
    mask = np.asarray(pilots if pilots is not None else [], dtype=bool)
    has_pilots = mask.shape == (len(positions),) and bool(mask.any())
    labels = (texts.get("boreholes"), texts.get("pilots")) if has_pilots else None
    draw_boreholes(ax, positions, pilots=mask if has_pilots else None, labels=labels)
    if mapped:
        # the axes keep their box; the view widens around the map (fit_map_view)
        ax.set_aspect("equal", adjustable="datalim")
    else:
        ax.set_aspect("equal")
    ax.set_xlabel("x [m]", fontsize=chart_pt(9))
    ax.set_ylabel("y [m]", fontsize=chart_pt(9))
    _screen_axes(ax)
    if title:
        ax.set_title(title, fontsize=chart_pt(10))
    if mapped:
        if ax.get_legend_handles_labels()[0]:
            ax.legend(loc="upper left", fontsize=chart_pt(7), framealpha=0.85)
    elif has_pilots:
        ax.legend(loc="upper right", fontsize=chart_pt(7), framealpha=0.85)
    if colorbar:
        if mapped:
            bar = fig.colorbar(contours, ax=ax, fraction=0.035, pad=0.015)
        else:
            bar = fig.colorbar(contours, ax=ax)
        if bar_label:
            bar.set_label(bar_label, fontsize=chart_pt(9))
        bar.ax.tick_params(labelsize=chart_pt(8))
    return contours


def fit_map_view(ax, soil_field, *, margin=MAP_MARGIN) -> tuple:
    """Centre the ground temperature map in ``ax`` and let it fill the axes box: the
    bounding box of the map's points (its meshgrid, or the points of a triangulated map)
    plus ``margin`` on each side, its short side widened
    to the aspect of the axes box (in pixels, after the figure's layout).  Sets the view
    (autoscale off) and returns it as ``(x0, x1, y0, y1)`` [m]."""
    xv = np.asarray(soil_field.xv, dtype=float)
    yv = np.asarray(soil_field.yv, dtype=float)
    finite = np.isfinite(xv) & np.isfinite(yv)
    if xv.shape != yv.shape or not finite.any():
        x0, x1 = ax.get_xlim()
        y0, y1 = ax.get_ylim()
        return float(x0), float(x1), float(y0), float(y1)
    x_lo, x_hi = float(xv[finite].min()), float(xv[finite].max())
    y_lo, y_hi = float(yv[finite].min()), float(yv[finite].max())
    cx, cy = (x_lo + x_hi) / 2.0, (y_lo + y_hi) / 2.0
    width, height = x_hi - x_lo, y_hi - y_lo
    if width <= 0 and height <= 0:
        width = height = 1.0
    width = max(width, 1e-6) * (1.0 + 2.0 * margin)
    height = max(height, 1e-6) * (1.0 + 2.0 * margin)
    # the box the axes are given (with adjustable="box" the drawn box may be smaller)
    box = ax.get_position(original=True)
    fig_box = ax.figure.bbox
    box_w = max(1.0, box.width * fig_box.width)
    box_h = max(1.0, box.height * fig_box.height)
    aspect = box_w / box_h
    if width / height < aspect:
        width = height * aspect
    else:
        height = width / aspect
    view = (cx - width / 2.0, cx + width / 2.0, cy - height / 2.0, cy + height / 2.0)
    ax.set_xlim(view[0], view[1], auto=False)
    ax.set_ylim(view[2], view[3], auto=False)
    ax.set_autoscale_on(False)
    return view


def draw_basemap(ax, image, attribution=None, *, style=SCREEN):
    """A background map (:class:`gui.core.basemap.BasemapImage`) under everything else in
    ``ax``, placed in the run frame by its affine (bilinear, the axes clip it), and
    ``attribution`` at the lower right; the image artist."""
    from matplotlib.image import AxesImage
    from matplotlib.transforms import Affine2D

    rgba = np.asarray(image.rgba)
    height, width = rgba.shape[:2]
    # the extent in image pixels (the corner of pixel (0, 0) at (0, 0)), which the affine
    # maps into the run frame; given to the constructor, it leaves the data limits alone
    picture = AxesImage(
        ax,
        interpolation="bilinear",
        origin="upper",
        extent=(0, width, height, 0),
        zorder=0,
    )
    picture.set_data(rgba)
    picture.set_transform(Affine2D(np.asarray(image.to_frame, dtype=float)) + ax.transData)
    picture.set_clip_path(ax.patch)
    picture.set_gid(BASEMAP_GID)
    # no cursor data: the toolbar showed the picture's RGBA as a second, cut line (B-02)
    picture.set_mouseover(False)
    picture.set_in_layout(False)
    ax.add_image(picture)
    if attribution:
        text = ax.text(
            0.995,
            0.005,
            attribution,
            transform=ax.transAxes,
            ha="right",
            va="bottom",
            fontsize=_pt(7, style),
            color=_ATTRIBUTION_COLOR,
            zorder=6,
            bbox={"facecolor": "white", "alpha": 0.7, "edgecolor": "none", "pad": 1.5},
        )
        text.set_gid(ATTRIBUTION_GID)
        text.set_in_layout(False)
    return picture


def set_basemap_note(ax, text, *, beside_attribution=False, style=SCREEN):
    """The note on a map's background (loading, not available, incomplete) at the lower
    edge of ``ax``: at the right, or at the left ``beside_attribution`` (a drawn map
    names its source at the right).  An earlier note goes; no ``text``: none."""
    for artist in list(ax.texts):
        if artist.get_gid() == NOTE_GID:
            artist.remove()
    if not text:
        return None
    note = ax.text(
        0.005 if beside_attribution else 0.995,
        0.005,
        text,
        transform=ax.transAxes,
        ha="left" if beside_attribution else "right",
        va="bottom",
        fontsize=_pt(7, style),
        color=_NOTE_COLOR,
        zorder=6,
    )
    note.set_gid(NOTE_GID)
    note.set_in_layout(False)
    return note


def clear_basemap(ax) -> None:
    """Remove a background map from ``ax``: its image, attribution and note."""
    gids = (BASEMAP_GID, ATTRIBUTION_GID, NOTE_GID)
    for artist in list(ax.images) + list(ax.texts):
        if artist.get_gid() in gids:
            artist.remove()


def has_basemap(ax) -> bool:
    """A background map is drawn in ``ax``."""
    return any(image.get_gid() == BASEMAP_GID for image in ax.images)


def map_values(soil_field, quantity=TEMPERATURE) -> np.ndarray:
    """The values a ground temperature map shows: the temperature [°C] of its grid, or
    (``quantity`` :data:`CHANGE`) its change from the undisturbed ground at the map's depth
    ``t_soil_base`` [K] (NaN where the map has no value or the base is not known)."""
    grid = np.asarray(soil_field.temp_grid, dtype=float)
    if quantity != CHANGE:
        return grid
    base = getattr(soil_field, "t_soil_base", None)
    try:
        base = float(base)
    except (TypeError, ValueError):
        base = float("nan")
    return grid - base


#: the triangulations of the triangulated maps drawn or read lately (batch P2,
#: :func:`map_triangulation`): id(field) -> {"field": weak reference, "triangulation",
#: "interpolator" (made on the first reading)}; at most _TRIANGULATIONS_MAX
_TRIANGULATIONS: dict = {}
_TRIANGULATIONS_MAX = 8


def _triangulation_entry(soil_field) -> Optional[dict]:
    """The cached triangulation of ``soil_field`` (made when missing); None for a map
    without triangles."""
    triangles = getattr(soil_field, "triangles", None)
    if triangles is None:
        return None
    key = id(soil_field)
    entry = _TRIANGULATIONS.get(key)
    if entry is not None and entry["field"]() is soil_field:
        return entry
    from matplotlib.tri import Triangulation  # pylint: disable=import-outside-toplevel

    tri = np.asarray(triangles, dtype=np.int32).reshape(-1, 3)
    triangulation = Triangulation(
        np.asarray(soil_field.xv, dtype=float).ravel(),
        np.asarray(soil_field.yv, dtype=float).ravel(),
        tri,
    )
    values = np.asarray(soil_field.temp_grid, dtype=float).ravel()
    if values.size == triangulation.x.size and not np.isfinite(values).all():
        # a point without a value: its triangles are not drawn or read
        triangulation.set_mask((~np.isfinite(values))[tri].any(axis=1))
    try:
        ref = weakref.ref(soil_field)
    except TypeError:  # an object without weak references: not cached
        return {"field": lambda: soil_field, "triangulation": triangulation, "interpolator": None}
    entry = {"field": ref, "triangulation": triangulation, "interpolator": None}
    _TRIANGULATIONS.pop(key, None)
    _TRIANGULATIONS[key] = entry
    while len(_TRIANGULATIONS) > _TRIANGULATIONS_MAX:
        _TRIANGULATIONS.pop(next(iter(_TRIANGULATIONS)))
    return entry


def map_triangulation(soil_field):
    """The ``matplotlib.tri.Triangulation`` of a map of points with triangles (batch P2,
    ``soil_field.triangles``; the triangles at a point without a value masked), cached
    for the last few maps; None for a meshgrid map (results before batch P2)."""
    entry = _triangulation_entry(soil_field)
    return None if entry is None else entry["triangulation"]


def _triangle_value(soil_field, entry, x, y, quantity) -> Optional[float]:
    """:func:`map_value_at` of a triangulated map: linear in the triangle under (x, y)."""
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return None
    if not (np.isfinite(x) and np.isfinite(y)):
        return None
    if entry["interpolator"] is None:
        from matplotlib.tri import LinearTriInterpolator  # pylint: disable=import-outside-toplevel

        try:
            entry["interpolator"] = LinearTriInterpolator(
                entry["triangulation"], np.asarray(soil_field.temp_grid, dtype=float).ravel()
            )
        except RuntimeError:  # an invalid triangulation (e.g. a map of an older run)
            entry["interpolator"] = False
    if entry["interpolator"] is False:
        # the nearest map point instead of the triangle (no readout error)
        tri = entry["triangulation"]
        values = np.asarray(soil_field.temp_grid, dtype=float).ravel()
        found = values[int(np.argmin(np.hypot(tri.x - x, tri.y - y)))]
    else:
        found = entry["interpolator"](x, y)
    if np.ma.is_masked(found):
        return None
    value = float(np.asarray(found).ravel()[0])
    if quantity == CHANGE:
        base = getattr(soil_field, "t_soil_base", None)
        try:
            value -= float(base)
        except (TypeError, ValueError):
            return None
    return value if np.isfinite(value) else None


def _grid_axis(values, along):
    """The coordinates of a meshgrid's axis (``along`` 1: the columns, 0: the rows) when
    every row (column) holds the same ones, else None."""
    line = values[0, :] if along == 1 else values[:, 0]
    full = np.broadcast_to(line[None, :] if along == 1 else line[:, None], values.shape)
    if line.size and np.all(np.isfinite(line)) and np.allclose(values, full, rtol=0, atol=1e-9):
        return line
    return None


def _bracket(coords, value):
    """``(i, t)`` with ``value`` = coords[i] + t (coords[i + 1] - coords[i]), 0 <= t <= 1,
    for monotonic ``coords``; None outside them."""
    n = coords.size
    if n == 1:
        return (0, 0.0) if np.isclose(value, coords[0]) else None
    ascending = coords[-1] > coords[0]
    ordered = coords if ascending else coords[::-1]
    if not ordered[0] <= value <= ordered[-1]:
        return None
    i = int(np.clip(np.searchsorted(ordered, value, side="right") - 1, 0, n - 2))
    span = ordered[i + 1] - ordered[i]
    t = 0.0 if span == 0 else float((value - ordered[i]) / span)
    if not ascending:  # back to the original order
        i, t = n - 2 - i, 1.0 - t
    return i, t


def map_value_at(soil_field, x, y, *, quantity=TEMPERATURE) -> Optional[float]:
    """The map's value at (``x``, ``y``) [m], interpolated bilinearly between the four grid
    points around it: the temperature [°C], or the change [K] for ``quantity``
    :data:`CHANGE` (:func:`map_values`).  None outside the grid, or where the grid point
    nearest to it has no value (outside the map's region); a cell at the region's edge
    uses its points with a value.  A grid that is not a meshgrid: the nearest point.
    A map of points with triangles (batch P2, :func:`map_triangulation`): linear in the
    triangle under (x, y); None outside its triangles (also in a notch of the region)."""
    entry = _triangulation_entry(soil_field)
    if entry is not None:
        return _triangle_value(soil_field, entry, x, y, quantity)
    xv = np.asarray(soil_field.xv, dtype=float)
    yv = np.asarray(soil_field.yv, dtype=float)
    grid = map_values(soil_field, quantity)
    if grid.ndim != 2 or not grid.size or xv.shape != grid.shape or yv.shape != grid.shape:
        return None
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return None
    if not (np.isfinite(x) and np.isfinite(y)):
        return None
    xs, ys = _grid_axis(xv, 1), _grid_axis(yv, 0)
    if xs is None or ys is None:
        distance = (xv - x) ** 2 + (yv - y) ** 2
        if not np.isfinite(distance).any():
            return None
        value = grid[np.unravel_index(np.nanargmin(distance), grid.shape)]
        return float(value) if np.isfinite(value) else None
    found_x, found_y = _bracket(xs, x), _bracket(ys, y)
    if found_x is None or found_y is None:
        return None
    (j, tx), (i, ty) = found_x, found_y
    j1, i1 = min(j + 1, grid.shape[1] - 1), min(i + 1, grid.shape[0] - 1)
    corners = np.array([grid[i, j], grid[i, j1], grid[i1, j], grid[i1, j1]])
    weights = np.array([(1 - tx) * (1 - ty), tx * (1 - ty), (1 - tx) * ty, tx * ty])
    if not np.isfinite(corners[int(np.argmax(weights))]):
        return None
    usable = np.isfinite(corners) & (weights > 0)
    return float(np.sum(corners[usable] * weights[usable]) / np.sum(weights[usable]))


class BoreholePicker:
    """Click a borehole on a screen chart to highlight it (a ring and its name); a click
    elsewhere, or on it again, clears the highlight.  Only while no pan or zoom tool of
    the chart toolbar is on.  The chart can be drawn again: :meth:`attach` names the
    axes and boreholes of the new drawing and the highlight is drawn again there.
    """

    def __init__(self, canvas, toolbar=None):
        self._canvas = canvas
        self._toolbar = toolbar
        self._ax = None
        self._positions = np.zeros((0, 2))
        self._names = []
        self._describe = None
        self._artists = []
        self.selected = None  # number of the borehole highlighted (None: none)
        canvas.mpl_connect("button_press_event", self._on_press)

    def attach(self, ax, positions, names=None, describe=None):
        """The boreholes now drawn in ``ax``; ``names``: one per borehole (default
        "BHE-1", ...); ``describe(i)``: further text for borehole ``i`` ("" or None)."""
        self._ax = ax
        self._positions = np.asarray(positions, dtype=float).reshape(-1, 2)
        n = len(self._positions)
        self._names = list(names) if names is not None and len(names) == n else [
            f"BHE-{i + 1}" for i in range(n)
        ]
        self._describe = describe
        self._artists = []
        if self.selected is not None and self.selected >= n:
            self.selected = None
        self._draw()

    def _tool_active(self) -> bool:
        mode = getattr(self._toolbar, "mode", None)
        if mode is not None and getattr(mode, "name", "") not in ("", "NONE"):
            return True
        return bool(getattr(self._toolbar, "_cropping", False))

    def _on_press(self, event):
        if (
            self._ax is None
            or event.inaxes is not self._ax
            or event.button != 1
            or getattr(event, "dblclick", False)
            or self._tool_active()
            or not len(self._positions)
        ):
            return
        point = self._ax.transData.transform(self._positions)
        dist = np.hypot(point[:, 0] - event.x, point[:, 1] - event.y)
        nearest = int(np.argmin(dist))
        # within the marker or 12 px of its centre
        radius = abs(
            self._ax.transData.transform((borehole_diameter(self._positions) / 2.0, 0))[0]
            - self._ax.transData.transform((0, 0))[0]
        )
        hit = dist[nearest] <= max(12.0, radius)
        self.selected = None if (not hit or nearest == self.selected) else nearest
        self._draw()
        self._canvas.draw_idle()

    def _draw(self):
        for artist in self._artists:
            try:
                artist.remove()
            except (ValueError, AttributeError, NotImplementedError):
                pass
        self._artists = []
        if self.selected is None or self._ax is None:
            return
        x, y = self._positions[self.selected]
        # a ring of a fixed size on screen: it stays visible at every zoom
        ring = self._ax.scatter(
            [x],
            [y],
            s=200,
            facecolors="none",
            edgecolors=HIGHLIGHT_COLOR,
            linewidths=2.2,
            zorder=6,
        )
        text = self._names[self.selected]
        extra = self._describe(self.selected) if callable(self._describe) else ""
        if extra:
            text = f"{text}\n{extra}"
        note = self._ax.annotate(
            text,
            (x, y),
            xytext=(10, 10),
            textcoords="offset points",
            fontsize=chart_pt(8),
            zorder=7,
            bbox={"boxstyle": "round,pad=0.25", "fc": "white", "ec": HIGHLIGHT_COLOR, "alpha": 0.9},
        )
        note.set_in_layout(False)
        self._artists = [ring, note]


# ---------------------------------------------------------------------------
# borehole layout
# ---------------------------------------------------------------------------
def draw_layout(ax, positions, *, texts, style=REPORT, rings=None, pilots=None, area_color=None):
    """The borehole layout in its local metric frame.

    ``rings``: outlines of the open area in that frame (open rings, each closed here;
    the first one is named ``texts["area"]``).  ``pilots``: a boolean mask over
    ``positions``.  ``area_color``: the outline colour (the system's ``line`` shade;
    None: the green of system 1).  ``texts``: ``{"area", "boreholes", "pilots"}``.
    """
    color = area_color or "#2E7D32"
    pos = np.asarray(positions, dtype=float).reshape(-1, 2)
    for i, ring in enumerate(rings or []):
        ring = np.asarray(ring, dtype=float)
        ax.plot(
            np.append(ring[:, 0], ring[0, 0]),
            np.append(ring[:, 1], ring[0, 1]),
            color=color,
            lw=1.5,
            label=texts["area"] if i == 0 else None,
        )
    ax.scatter(
        pos[:, 0],
        pos[:, 1],
        c=BOREHOLE_COLOR,
        marker="o",
        s=42,
        edgecolors="black",
        linewidths=0.6,
        zorder=3,
        label=texts["boreholes"],
    )
    mask = np.asarray(pilots if pilots is not None else [], dtype=bool)
    if mask.shape == (len(pos),) and mask.any():
        ax.scatter(
            pos[mask, 0],
            pos[mask, 1],
            c=PILOT_COLOR,
            marker="o",
            s=42,
            edgecolors="black",
            linewidths=0.6,
            zorder=4,
            label=texts["pilots"],
        )
    for i, (x, y) in enumerate(pos, start=1):
        ax.annotate(
            str(i),
            (x, y),
            fontsize=6.5 if style == REPORT else chart_pt(6),
            xytext=(3, 3),
            textcoords="offset points",
            color="#333",
        )
    ax.set_aspect("equal")
    if style == REPORT:
        ax.set_xlabel("x [m]")
        ax.set_ylabel("y [m]")
        ax.grid(True, linestyle="--", lw=0.5, alpha=0.4)
        # above the plot: inside, "best" may still cover a borehole or the area's outline
        ax.legend(
            fontsize=7.5,
            loc="lower center",
            bbox_to_anchor=(0.5, 1.0),
            ncol=3,
            frameon=False,
        )
        return
    ax.set_xlabel("x [m]", fontsize=chart_pt(9))
    ax.set_ylabel("y [m]", fontsize=chart_pt(9))
    _screen_axes(ax)
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(fontsize=_pt(8, style), loc="best")


# ---------------------------------------------------------------------------
# load profile
# ---------------------------------------------------------------------------
def draw_demand(ax, year, hours, *, texts, style=REPORT, peaks=None, scale=1.0):
    """One year of a load profile (``year``: the values; ``hours``: hours per value, 1 /
    24 / 730).  ``texts``: ``{"hour", "day", "month", "load"}`` (the x label by the
    resolution, the y label).  ``scale``: the factor of the values drawn (and of the
    peaks; 1e-3: W in kW).

    ``peaks``: the peak loads of a monthly profile on the side of ``year``
    (``backend.models.peaks.PeakLoads``, its first ``year.size`` entries; monthly values
    only), drawn as in the demand window: ▲ red for heating, ▼ blue for cooling, at their
    month shifted by their position and at the load during the peak; legend entries
    ``texts["peak_heat"]`` / ``texts["peak_cool"]``.

    Monthly values are drawn at 0 … 11 (each month from -0.5 to +0.5 around it), the
    ticks named 1 … 12."""
    year = np.asarray(year, dtype=float).ravel() * scale
    report = style == REPORT
    ax.plot(
        np.arange(year.size),
        year,
        color="#C62828",
        lw=(0.3 if report else 0.4) if hours == 1 else (1.0 if report else 0.9),
    )
    ax.axhline(0, color="black", lw=0.6 if report else 0.8)
    xlabel = {24: texts["day"], 730: texts["month"]}.get(hours, texts["hour"])
    if report:
        ax.set_xlabel(xlabel)
        ax.set_ylabel(texts["load"])
        ax.grid(True, ls="--", lw=0.5, alpha=0.4)
    else:
        ax.set_xlabel(xlabel, fontsize=chart_pt(9))
        ax.set_ylabel(texts["load"], fontsize=chart_pt(9))
        _screen_axes(ax)
        ax.grid(True, ls="--", alpha=0.4)
    x_first = 0.0
    if peaks is not None and hours == _MONTH_HOURS:
        x_first = _draw_demand_peaks(ax, peaks, year.size, texts, style, scale)
    if hours == _MONTH_HOURS and 1 < year.size <= 12:
        ax.set_xticks(np.arange(year.size))
        ax.set_xticklabels([str(m) for m in range(1, year.size + 1)])
        ax.set_xlim(min(-0.5, x_first), year.size - 0.5 + 0.2)
        return
    ax.set_xlim(min(0.0, x_first), max(1, year.size))


def _draw_demand_peaks(ax, peaks, size, texts, style, scale=1.0) -> float:
    """The markers of :func:`draw_demand` (loads times ``scale``); returns the smallest x
    drawn (0.0: none left of the first month), less a margin."""
    x_first, named = 0.0, False
    for kind, marker, color in DEMAND_PEAK_MARKERS:
        load = np.asarray(getattr(peaks, f"{kind}_load_w"), dtype=float).ravel()[:size] * scale
        end = np.asarray(getattr(peaks, f"{kind}_end_h"), dtype=float).ravel()[:size]
        if end.shape != load.shape:
            continue
        month = np.flatnonzero(np.isfinite(load) & (end > 0))
        if not month.size:
            continue
        x = month + end[month] / _MONTH_HOURS - 0.5
        x_first = min(x_first, float(x.min()) - 0.2)
        options = {
            "linestyle": "None",
            "marker": marker,
            "markersize": 5.0 if style == REPORT else 7.0,
            "color": color,
            "zorder": 4,
        }
        text = texts.get(f"peak_{kind}")
        if text:
            options["label"] = text
            named = True
        ax.plot(x, load[month], **options)
    if named and style == REPORT:
        # above the plot, right: inside it would cover markers
        ax.legend(
            fontsize=7.5,
            loc="lower right",
            bbox_to_anchor=(1.0, 1.0),
            ncol=2,
            frameon=False,
        )
    elif named:
        ax.legend(fontsize=chart_pt(8), loc="best")
    return x_first


# ---------------------------------------------------------------------------
# report figures of batch T2 (gui/core/report_document.py): site plan, monthly ground
# energies, ground profile
# ---------------------------------------------------------------------------
#: the site plan: the closest pair of BHEs and the smallest distance to the area
SITE_PAIR_COLOR = "#1565C0"
SITE_EDGE_COLOR = "#EF6C00"
#: the monthly energies: extraction (heating) and injection (cooling)
EXTRACTION_COLOR = "#C62828"
INJECTION_COLOR = "#1565C0"
#: the layers of a ground profile (repeated from the top down)
LAYER_COLORS = ("#E8D9A8", "#C9DDB7", "#B9CCE0", "#E3C6B5", "#D7D2E8", "#CFE3DF")
#: a neighbouring BHE system on a site plan (named, not reported in detail)
NEIGHBOUR_COLOR = "#9E9E9E"


@dataclass(frozen=True)
class SiteSystem:
    """Another BHE system on a site plan (:func:`draw_site_plan`, ``others``): ``xy`` its
    BHE positions [m] in the plan's frame, ``names`` their IDs, ``rings`` the outlines of
    its area in the same frame, ``color`` its colour (a hex string; None: the green of
    system 1), ``label`` its legend entry.  ``muted``: a neighbouring system, drawn grey
    without IDs; all of them share one legend entry (``texts["neighbours"]``)."""

    xy: object
    names: tuple = ()
    rings: tuple = ()
    color: Optional[str] = None
    label: Optional[str] = None
    muted: bool = False


def _decimal(value, digits, texts) -> str:
    """``value`` with ``digits`` decimals and the decimal sign of ``texts["decimal"]``."""
    text = f"{float(value):.{int(digits)}f}"
    return text.replace(".", texts.get("decimal") or ".")


def _number_g(value, texts) -> str:
    """``value`` as ``:g`` with the decimal sign of ``texts["decimal"]``."""
    return f"{float(value):g}".replace(".", texts.get("decimal") or ".")


def _short_names(names) -> list:
    """The BHE names of a compact plan: without the prefix they all share ("BHE-12" ->
    "12"), as they are when nothing would be left of one."""
    names = [str(name) for name in names]
    if len(names) < 2:
        return names
    prefix = names[0]
    for name in names[1:]:
        while prefix and not name.startswith(prefix):
            prefix = prefix[:-1]
    while prefix and prefix[-1].isdigit():
        prefix = prefix[:-1]
    if not prefix or any(name == prefix for name in names):
        return names
    return [name[len(prefix):] for name in names]


def _closed_rings(rings) -> list:
    out = []
    for ring in rings or []:
        ring = np.asarray(ring, dtype=float).reshape(-1, 2)
        if len(ring) < 2 or not np.all(np.isfinite(ring)):
            continue
        if not np.allclose(ring[0], ring[-1]):
            ring = np.vstack([ring, ring[:1]])
        out.append(ring)
    return out


def closest_pair(xy) -> Optional[tuple]:
    """``(i, j, metres)`` of the two closest points of ``xy`` (None for fewer than two)."""
    pos = np.asarray(xy, dtype=float).reshape(-1, 2)
    if len(pos) < 2:
        return None
    diff = pos[:, None, :] - pos[None, :, :]
    dist = np.hypot(diff[..., 0], diff[..., 1])
    np.fill_diagonal(dist, np.inf)
    i, j = np.unravel_index(int(np.argmin(dist)), dist.shape)
    i, j = (int(i), int(j)) if i < j else (int(j), int(i))
    return i, j, float(dist[i, j])


def nearest_edge(xy, rings) -> Optional[tuple]:
    """``(i, (x, y), metres)``: the point of ``xy`` closest to an outline of ``rings``
    (outer rings and holes) and the nearest point on that outline; None without points
    or rings."""
    pos = np.asarray(xy, dtype=float).reshape(-1, 2)
    closed = _closed_rings(rings)
    if not len(pos) or not closed:
        return None
    best = None
    for ring in closed:
        a, b = ring[:-1], ring[1:]
        ab = b - a
        length2 = np.einsum("ij,ij->i", ab, ab)
        length2 = np.where(length2 > 0, length2, 1.0)
        # every point against every segment of the ring
        ap = pos[:, None, :] - a[None, :, :]
        t = np.clip(np.einsum("pij,ij->pi", ap, ab) / length2[None, :], 0.0, 1.0)
        foot = a[None, :, :] + t[..., None] * ab[None, :, :]
        delta = pos[:, None, :] - foot
        dist = np.hypot(delta[..., 0], delta[..., 1])
        k = np.unravel_index(int(np.argmin(dist)), dist.shape)
        found = float(dist[k])
        if best is None or found < best[2]:
            best = (int(k[0]), (float(foot[k][0]), float(foot[k][1])), found)
    return best


def draw_site_plan(
    ax,
    xy,
    names,
    *,
    rings=None,
    depths=None,
    texts,
    style=REPORT,
    compact=False,
    smallest=True,
    color=None,
    others=None,
):
    """The site plan of a BHE field in its metric frame (the report's plans of the field:
    Bericht chapters 1, 3 and 10, its annex and the Kurzbericht).

    ``xy``: the BHE positions [m]; ``names``: their IDs (a ``compact`` plan drops the
    prefix they share); ``rings``: the outlines of the available area in the same frame
    (outer rings and holes; the first is named ``texts["area"]``) in ``color`` (None: the
    green of system 1).  ``depths``: the depth of each BHE [m] (None: not shown): one
    value for every BHE is written once in the corner (``texts["depth_all"]``, ``%1`` the
    depth), different depths next to each ID.  ``smallest``: the closest pair is joined
    (``texts["pair"]``) and the smallest distance of a BHE to an outline drawn dashed
    (``texts["edge"]``), each named with its length.  ``texts["north"]``: a north arrow
    (not on a compact plan); ``texts["decimal"]``: the decimal sign ("," for the German
    report).  ``others``: the other BHE systems of the plan (:class:`SiteSystem`, drawn
    first, below the main system): a muted one grey without IDs (one legend entry for all,
    ``texts["neighbours"]``), another one in its colour with its IDs and its own legend
    entry; ``smallest`` measures the main system only.  The axis limits cover every system.
    Returns ``{"pair": (i, j, m) | None, "edge": (i, m) | None}``.
    """
    pos = np.asarray(xy, dtype=float).reshape(-1, 2)
    report = style == REPORT
    found = {"pair": None, "edge": None}
    area_color = color or "#2E7D32"
    closed = _closed_rings(rings)
    other_shapes = _draw_site_others(ax, others, texts, compact=compact, report=report)
    for k, ring in enumerate(closed):
        ax.plot(
            ring[:, 0],
            ring[:, 1],
            color=area_color,
            lw=1.0 if compact else 1.3,
            zorder=2,
            label=texts.get("area") if k == 0 else None,
        )
    if len(pos):
        ax.scatter(
            pos[:, 0],
            pos[:, 1],
            s=14 if compact else (22 if len(pos) > 30 else 30),
            c=BOREHOLE_COLOR,
            edgecolors="black",
            linewidths=0.5,
            zorder=4,
            label=texts.get("boreholes"),
        )
    shown = _short_names(names) if compact else [str(name) for name in names]
    depth = None if depths is None else np.asarray(depths, dtype=float).ravel()
    uniform = bool(depth is not None and depth.size and np.allclose(depth, depth[0]))
    small = (5.0 if compact else 5.5) if report else chart_pt(6)
    for k, (x, y) in enumerate(pos):
        if k >= len(shown):
            break
        label = shown[k]
        if depth is not None and not uniform and k < depth.size and np.isfinite(depth[k]):
            label += f" ({_number_g(round(float(depth[k]), 1), texts)} m)"
        ax.annotate(
            label,
            (x, y),
            xytext=(2.5, 2.5),
            textcoords="offset points",
            fontsize=small,
            color="#333333",
            zorder=6,
        )
    if smallest:
        pair = closest_pair(pos)
        if pair is not None:
            i, j, metres = pair
            found["pair"] = pair
            name = texts.get("pair")
            ax.plot(
                pos[[i, j], 0],
                pos[[i, j], 1],
                color=SITE_PAIR_COLOR,
                lw=1.2,
                zorder=5,
                label=f"{name}: {_decimal(metres, 1, texts)} m" if name else None,
            )
        edge = nearest_edge(pos, closed)
        if edge is not None:
            i, (fx, fy), metres = edge
            found["edge"] = (i, metres)
            name = texts.get("edge")
            ax.plot(
                [pos[i, 0], fx],
                [pos[i, 1], fy],
                color=SITE_EDGE_COLOR,
                lw=1.2,
                ls="--",
                zorder=5,
                label=f"{name}: {_decimal(metres, 1, texts)} m" if name else None,
            )
    if uniform and texts.get("depth_all"):
        ax.text(
            0.01,
            0.99,
            texts["depth_all"].replace("%1", _number_g(depth[0], texts)),
            transform=ax.transAxes,
            ha="left",
            va="top",
            fontsize=small + 1.0,
            zorder=7,
            bbox={"facecolor": "white", "alpha": 0.8, "edgecolor": "none", "pad": 1.5},
        )
    shapes = [p for p in [pos] + closed + other_shapes if len(p)]
    if shapes:
        every = np.vstack(shapes)
        lo, hi = every.min(axis=0), every.max(axis=0)
        pad = 0.06 * float(max(np.max(hi - lo), 1.0))
        ax.set_xlim(lo[0] - pad, hi[0] + pad)
        ax.set_ylim(lo[1] - pad, hi[1] + pad)
    ax.set_aspect("equal", adjustable="datalim")
    if not compact and texts.get("north"):
        ax.annotate(
            texts["north"],
            xy=(0.975, 0.97),
            xytext=(0.975, 0.86),
            xycoords="axes fraction",
            textcoords="axes fraction",
            ha="center",
            va="center",
            fontsize=7,
            arrowprops={"arrowstyle": "-|>", "lw": 0.8, "color": "black"},
            zorder=7,
        )
    handles = ax.get_legend_handles_labels()[0]
    if report:
        ax.set_xlabel("x [m]")
        ax.set_ylabel("y [m]")
        ax.grid(True, linestyle="--", lw=0.5, alpha=0.4)
        if handles:
            ax.legend(
                fontsize=6.5 if compact else 7.0,
                loc="lower center",
                bbox_to_anchor=(0.5, 1.0),
                ncol=2 if compact else min(4, len(handles)),
                frameon=False,
            )
    else:
        ax.set_xlabel("x [m]", fontsize=chart_pt(9))
        ax.set_ylabel("y [m]", fontsize=chart_pt(9))
        _screen_axes(ax)
        ax.grid(True, linestyle="--", alpha=0.4)
        if handles:
            ax.legend(fontsize=chart_pt(7), loc="best")
    return found


def _draw_site_others(ax, others, texts, *, compact, report) -> list:
    """Draw the other BHE systems of a site plan (:func:`draw_site_plan`); returns their
    points and outlines (for the axis limits)."""
    shapes = []
    neighbours_named = False
    small = (5.0 if compact else 5.5) if report else chart_pt(6)
    for other in others or ():
        pos = np.asarray(other.xy if other.xy is not None else [], dtype=float).reshape(-1, 2)
        rings = _closed_rings(other.rings)
        if other.muted:
            colour, edge = NEIGHBOUR_COLOR, NEIGHBOUR_COLOR
            label = None
            if not neighbours_named and texts.get("neighbours") and (len(pos) or rings):
                label, neighbours_named = texts["neighbours"], True
        else:
            colour = other.color or "#2E7D32"
            edge, label = "black", other.label
        for k, ring in enumerate(rings):
            ax.plot(
                ring[:, 0],
                ring[:, 1],
                color=colour,
                lw=0.9 if (compact or other.muted) else 1.3,
                alpha=0.8 if other.muted else 1.0,
                zorder=1.5,
                label=label if (k == 0 and not len(pos)) else None,
            )
        if len(pos):
            ax.scatter(
                pos[:, 0],
                pos[:, 1],
                s=10 if (compact or other.muted) else (22 if len(pos) > 30 else 30),
                c=colour,
                edgecolors=edge,
                linewidths=0.4,
                zorder=3,
                label=label,
            )
        if not other.muted:
            names = _short_names(other.names) if compact else [str(n) for n in other.names]
            for k, (x, y) in enumerate(pos):
                if k >= len(names):
                    break
                ax.annotate(
                    names[k],
                    (x, y),
                    xytext=(2.5, 2.5),
                    textcoords="offset points",
                    fontsize=small,
                    color="#333333",
                    zorder=6,
                )
        shapes.extend(p for p in [pos] + rings if len(p))
    return shapes


def draw_monthly_energy(ax, extraction, injection, *, texts, style=REPORT):
    """The monthly energies of the ground [MWh], January to December, as bars side by
    side: ``extraction`` (heating, :data:`EXTRACTION_COLOR`) and ``injection`` (cooling,
    :data:`INJECTION_COLOR`), 12 values each (None: no bars of that kind).  ``texts``:
    ``{"extraction", "injection", "energy"}`` (legend entries, y label) and ``"months"``
    (12 tick labels)."""
    x = np.arange(12)
    report = style == REPORT
    drawn = 0
    for values, offset, color, key in (
        (extraction, -0.2, EXTRACTION_COLOR, "extraction"),
        (injection, 0.2, INJECTION_COLOR, "injection"),
    ):
        if values is None:
            continue
        v = np.asarray(values, dtype=float).ravel()[:12]
        if v.size < 12:
            v = np.concatenate([v, np.zeros(12 - v.size)])
        ax.bar(x + offset, np.nan_to_num(v), 0.4, color=color, label=texts.get(key), zorder=3)
        drawn += 1
    months = list(texts.get("months") or [str(m) for m in range(1, 13)])
    ax.set_xticks(x)
    ax.set_xticklabels(months[:12])
    ax.set_xlim(-0.6, 11.6)
    ax.axhline(0, color="black", lw=0.6)
    if report:
        ax.set_ylabel(texts.get("energy") or "")
        ax.grid(True, axis="y", ls="--", lw=0.5, alpha=0.4)
        if drawn:
            ax.legend(
                loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False, fontsize=7.5
            )
    else:
        ax.set_ylabel(texts.get("energy") or "", fontsize=chart_pt(9))
        _screen_axes(ax)
        ax.grid(True, axis="y", ls="--", alpha=0.4)
        if drawn:
            ax.legend(fontsize=chart_pt(8), loc="best")


def draw_ground_profile(ax, layers, *, t0=None, profile=None, texts, style=REPORT, measured=None):
    """A geological profile: the layers as bands over the depth (named, with their λ) and
    the undisturbed ground temperature the calculation uses.

    ``layers``: ``[(top, bottom, name, λ or None), ...]`` [m, W/(m·K)] from the top down;
    ``profile``: ``(depths, temperatures)`` of the temperature line (None: ``t0`` as a
    vertical line, when given); ``measured``: ``(depths, temperatures)`` of a measured
    log (T-log), drawn as points.  ``texts``: ``{"depth", "temperature"}`` (axis labels),
    ``{"profile", "measured"}`` (legend entries), ``"lambda"`` (the λ line of a layer,
    ``%1`` the value) and ``"decimal"``.  The depth axis points down."""
    report = style == REPORT
    rows = [row for row in layers or [] if row is not None]
    bottom = max((float(row[1]) for row in rows), default=0.0)
    temps = []
    line = mark = None
    if profile is not None:
        line = tuple(np.asarray(v, dtype=float).ravel() for v in profile)
        if line[0].size and line[0].size == line[1].size:
            temps.extend(line[1][np.isfinite(line[1])].tolist())
            bottom = max(bottom, float(np.nanmax(line[0])))
        else:
            line = None
    if measured is not None:
        mark = tuple(np.asarray(v, dtype=float).ravel() for v in measured)
        if mark[0].size and mark[0].size == mark[1].size:
            temps.extend(mark[1][np.isfinite(mark[1])].tolist())
            bottom = max(bottom, float(np.nanmax(mark[0])))
        else:
            mark = None
    if t0 is not None:
        temps.append(float(t0))
    low, high = (min(temps), max(temps)) if temps else (0.0, 1.0)
    span = max(high - low, 1.0)
    x0, x1 = low - 1.1 * span - 0.5, high + 0.15 * span + 0.5
    small = 6.5 if report else chart_pt(7)
    for k, row in enumerate(rows):
        top, base, name, lam = float(row[0]), float(row[1]), str(row[2] or ""), row[3]
        ax.axhspan(
            top, base, color=LAYER_COLORS[k % len(LAYER_COLORS)], alpha=0.85, lw=0, zorder=1
        )
        ax.axhline(base, color="#6B7280", lw=0.5, zorder=2)
        text = name
        if lam is not None and texts.get("lambda"):
            text += "\n" + texts["lambda"].replace("%1", _decimal(lam, 2, texts))
        ax.text(
            x0 + 0.02 * (x1 - x0),
            (top + base) / 2.0,
            text,
            ha="left",
            va="center",
            fontsize=small,
            color="#1F2937",
            zorder=3,
            clip_on=True,
        )
    if line is not None:
        ax.plot(line[1], line[0], color="#C62828", lw=1.3, zorder=4, label=texts.get("profile"))
    elif t0 is not None:
        ax.axvline(float(t0), color="#C62828", lw=1.3, zorder=4, label=texts.get("profile"))
    if mark is not None:
        ax.plot(mark[1], mark[0], "o", color="black", ms=2.5, zorder=5, label=texts.get("measured"))
    ax.set_xlim(x0, x1)
    ax.set_ylim(max(bottom, 1.0), 0.0)
    handles = ax.get_legend_handles_labels()[0]
    if report:
        ax.set_xlabel(texts.get("temperature") or "")
        ax.set_ylabel(texts.get("depth") or "")
        ax.grid(True, axis="x", ls="--", lw=0.5, alpha=0.4)
        if handles:
            ax.legend(
                loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False, fontsize=7.0
            )
    else:
        ax.set_xlabel(texts.get("temperature") or "", fontsize=chart_pt(9))
        ax.set_ylabel(texts.get("depth") or "", fontsize=chart_pt(9))
        _screen_axes(ax)
        if handles:
            ax.legend(fontsize=chart_pt(8), loc="best")
