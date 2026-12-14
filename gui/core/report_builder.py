# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Bericht (report) generation — builds a real document from real project data.

The report is assembled as a **self-contained HTML document**: charts are
rendered with matplotlib and embedded as base64 PNGs, so the file has no external
dependencies and can be opened, mailed or archived on its own.  That same HTML is
what the preview shows and what gets printed to PDF, so preview and export can
never drift apart.

The HTML document itself stays free of a running window so it can be built and saved on
its own.

Batch T2: the two documents of the report ("Bericht" and "Kurzbericht", the project partner's outlines)
are written by :mod:`gui.core.report_document` from the facts of
:mod:`gui.core.report_facts`; this module keeps the building blocks they use (charts,
tables, the texts of the run's checks, notes and corrections), the CSS, the HTML and DOCX
writers, and :func:`build_html` as a compatibility wrapper.  The four templates and the
section picker of earlier versions are gone (a project's stored ``template`` /
``sections`` are ignored).

Batch T3: every text, the chart labels included, is a pair ``T("Deutsch", "English")``
of :mod:`gui.core.report_lang` in the report's language (German outside a build, so the
German texts are those of before); numbers and dates follow it (:func:`_de` is
``report_lang.num``).  The page is :mod:`gui.core.report_layout`'s
(:func:`document_css` adds its ``@page`` rule); the DOCX is rendered from the same HTML
(:mod:`gui.core.report_docx`).
"""

from __future__ import annotations

import base64
import datetime as _dt
import functools
import html
import io
import re
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties, findfont
from matplotlib.ticker import MaxNLocator
from backend.models import fluid_reference, timestep
from backend.models.peaks import base_load_w
from gui.core import demand_model, gui_adapter, monthly_table, photos, plots
from gui.core import report_lang, report_layout
from gui.core.report_lang import T

_REPORT_CSS = Path(__file__).resolve().parents[1] / "style" / "report.css"
_PREVIEW_MARKER = "/* @preview */"
#: the ``@page`` block of report.css (the page rule is :func:`report_layout.page_css`'s)
_PAGE_BLOCK = re.compile(r"@page\s*\{[^{}]*\}\s*", re.S)


# --- small helpers ---------------------------------------------------------
def _f(value, default=None):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return default


def _esc(value):
    return html.escape("" if value is None else str(value))


#: ``value`` in the report's language (:func:`gui.core.report_lang.num`: ``digits``
#: decimals, None as short as ``:g``; the ``unit`` after a space; "–" when it is no
#: number): a decimal comma in German, a decimal point in English
_de = report_lang.num


def _entered_de(value) -> str:
    """A number as entered in a text field ("1.2" or "1,2") with the report's decimal sign;
    any other text as it is."""
    number = _f(value)
    if number is None or not np.isfinite(number):
        return str(value).strip()
    return _de(number)


# --- charts on the page ------------------------------------------------------
#: the text width of the report's A4 page [in] (178 mm: ``report_layout.TEXT_WIDTH_MM``,
#: 16 mm side margins).  A chart is drawn at most this wide and shown at its own size, so
#: a font of n pt in the chart is n pt on paper, next to the report's 10.5 pt text
#: (:data:`_CHART_RC`).
_PAGE_WIDTH_IN = 7.0
_CHART_DPI = 200  # print resolution of the chart images
#: the sizes of every report chart (fonts in pt on paper, lines in pt)
_CHART_RC = {
    "font.size": 8.0,
    "axes.titlesize": 9.0,
    "axes.labelsize": 8.0,
    "xtick.labelsize": 7.5,
    "ytick.labelsize": 7.5,
    "legend.fontsize": 7.5,
    "axes.linewidth": 0.6,
    "axes.titlepad": 4.0,
    "xtick.major.width": 0.6,
    "ytick.major.width": 0.6,
    "xtick.minor.width": 0.5,
    "ytick.minor.width": 0.5,
    "xtick.major.size": 3.0,
    "ytick.major.size": 3.0,
    "grid.linewidth": 0.5,
}
#: the charts' font: the report's (report.css), when Matplotlib finds it
_CHART_FONT = "Segoe UI"


@functools.lru_cache(maxsize=1)
def _chart_font() -> list:
    """The font families of the report's charts: the report's font first when it is
    installed (no warning when it is not), then Matplotlib's default."""
    try:
        findfont(FontProperties(family=_CHART_FONT), fallback_to_default=False)
    except ValueError:
        return ["DejaVu Sans"]
    return [_CHART_FONT, "DejaVu Sans"]


def _fig_png(fig, dpi=_CHART_DPI):
    """``(PNG as base64, width on paper [mm])`` of ``fig`` (cropped to what is drawn), which
    is closed."""
    buf = io.BytesIO()
    fig.savefig(
        buf, format="png", dpi=dpi, bbox_inches="tight", pad_inches=0.04, facecolor="white"
    )
    plt.close(fig)
    data = buf.getvalue()
    width_px = int.from_bytes(data[16:20], "big")  # the PNG's IHDR chunk
    return base64.b64encode(data).decode("ascii"), width_px / dpi * 25.4


def _chart_png(make):
    """``(PNG as base64, width on paper [mm])`` of the chart ``make()`` draws (None when it
    returns no figure), drawn and saved with the report's chart sizes (:data:`_CHART_RC`);
    a figure cache of the document keeps these."""
    with plt.rc_context({**_CHART_RC, "font.family": _chart_font()}):
        fig = make()
        if fig is None:
            return None
        return _fig_png(fig)


def _chart(make, caption=""):
    """A chart of the report as a figure with its caption (HTML; "" when ``make()`` returns
    no figure): :func:`_chart_png`, shown at its own width (at most the text width,
    report.css)."""
    drawn = _chart_png(make)
    if drawn is None:
        return ""
    b64, width_mm = drawn
    return _img(b64, caption, width_mm)


def _img(b64, caption="", width_mm=None):
    cap = f'<div class="cap">{_esc(caption)}</div>' if caption else ""
    size = f' style="width:{width_mm:.1f}mm"' if width_mm else ""
    return (
        f'<figure class="chart"><img src="data:image/png;base64,{b64}"{size} alt=""/>'
        f"{cap}</figure>"
    )


def _table(headers, rows, widths=None):
    if not rows:
        return f'<p class="muted">{T("Keine Daten erfasst.", "No data entered.")}</p>'
    cols = ""
    if widths:
        cols = "<colgroup>" + "".join(f'<col style="width:{w}"/>' for w in widths) + "</colgroup>"
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table>{cols}<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _kv(pairs):
    rows = [(k, v) for k, v in pairs if v not in (None, "", "–")]
    return _table([T("Parameter", "Parameter"), T("Wert", "Value")], rows,
                  widths=["55%", "45%"])


# The report's own wording of the broken limits (backend: violation_templates), filled by
# :func:`_violations_de` with the report's decimal sign.
_VIOLATION_DE = {
    "T_min": "Fluidtemperatur am Sondenausgang {v} °C < T_min {l} °C",
    "T_max": "Fluidtemperatur am Sondenausgang {v} °C > T_max {l} °C",
    # batch P1 (OW-01): an entry with "reference" "inlet" / "mean"
    "T_min_inlet": "Fluidtemperatur am Sondeneingang {v} °C < T_min {l} °C",
    "T_max_inlet": "Fluidtemperatur am Sondeneingang {v} °C > T_max {l} °C",
    "T_min_mean": "Mittlere Fluidtemperatur {v} °C < T_min {l} °C",
    "T_max_mean": "Mittlere Fluidtemperatur {v} °C > T_max {l} °C",
    "soil": "Boden-ΔT an der Grundstücksgrenze {v} K > {l} K",
    "hull": "Boden-ΔT auf der Hülle aller Flächen {v} K > {l} K",
    # batch P1 (U2): a reading that is not a number
    "invalid": "Fluidtemperatur ungültig (NaN): Die Grenzwerte können nicht geprüft werden.",
    "invalid_soil": ("Boden-ΔT an der Grundstücksgrenze ungültig (NaN): Die Bodengrenze kann "
                     "nicht geprüft werden."),
}
_VIOLATION_EN = {
    "T_min": "fluid temperature at the BHE outlet {v} °C < T_min {l} °C",
    "T_max": "fluid temperature at the BHE outlet {v} °C > T_max {l} °C",
    "T_min_inlet": "fluid temperature at the BHE inlet {v} °C < T_min {l} °C",
    "T_max_inlet": "fluid temperature at the BHE inlet {v} °C > T_max {l} °C",
    "T_min_mean": "mean fluid temperature {v} °C < T_min {l} °C",
    "T_max_mean": "mean fluid temperature {v} °C > T_max {l} °C",
    "soil": "ground ΔT at the property boundary {v} K > {l} K",
    "hull": "ground ΔT on the hull of all areas {v} K > {l} K",
    "invalid": "fluid temperature not valid (NaN): the limits cannot be checked",
    "invalid_soil": ("ground ΔT at the property boundary not valid (NaN): the soil limit cannot "
                     "be checked"),
}


def _violation_kind(d) -> str:
    """The key of :data:`_VIOLATION_DE` of a violation entry ``d`` (as
    ``optimization_service.violations_text``): "T_min_inlet" … for a fluid limit at another
    point than the outlet (``d["reference"]``), "invalid_soil" for a soil reading that is
    not a number."""
    kind = str(d.get("kind"))
    if kind == "invalid" and d.get("key") == "soil_dt":
        return "invalid_soil"
    if kind in ("T_min", "T_max"):
        ref = report_lang.fluid_reference_of(d.get("reference"))
        return kind if ref == "outlet" else f"{kind}_{ref}"
    return kind


def _violations_de(violations) -> str:
    """The broken limits in the report's words and decimal sign, in one line (the system's
    name first, when there is one; as ``optimization_service.violations_text``).  Batch P1:
    the fluid limits name their point (``"reference"``), a reading that is not a number
    ("invalid") has its own words; an entry
    of another kind shows its stored text (``"text"``, in the report's language when it was
    stored language-neutral), else it is left out; the same line twice is shown once."""
    words = T(_VIOLATION_DE, _VIOLATION_EN)
    items = []
    for d in violations or []:
        kind = _violation_kind(d)
        template = words.get(kind)
        if template is not None:
            text = template.format(v=_de(d.get("value"), 2), l=_de(d.get("limit")))
        elif d.get("text"):
            text = report_lang.note(d.get("text"))[0]
        else:
            continue
        item = (f"{d['system']}: " if d.get("system") else "") + text
        if item not in items:
            items.append(item)
    return "; ".join(items)


def _opt_status(opt) -> str:
    """Status line of an optimization: converged, not converged, cancelled, limits exceeded
    (the optimizer's message in the report's language when it was stored language-neutral,
    else as stored: :func:`gui.core.report_lang.note`)."""
    meta = getattr(opt, "metadata", None) or {}
    if meta.get("cancelled"):
        return report_lang.opt_state_text("cancelled")
    violations = meta.get("violations") or []
    if violations:
        return f"{report_lang.opt_state_text('limits')} – {_violations_de(violations)}"
    if opt.success:
        stop = meta.get("early_stop")
        if stop and stop.get("kind") == "length_search":
            known = _de(stop["length_threshold"])
            return T(
                f"konvergiert (Längensuche beendet, als die Länge auf {known} m genau bekannt "
                "war; Konvergenzschwelle)",
                f"converged (length search ended when the length was known to within {known} m;"
                " convergence threshold)",
            )
        if stop:
            moved = ""
            if stop.get("position") is not None:
                position = _de(stop["position"], 3)
                moved = T(f", Lageänderung ≤ {position} m", f", position change ≤ {position} m")
            length, streak = _de(stop["length"], 3), int(stop.get("streak") or 2)
            return T(
                f"konvergiert (vor der max. Iterationszahl beendet: Längenänderung ≤ {length} m"
                f"{moved} in den letzten {streak} Iterationen; Konvergenzschwellen)",
                f"converged (ended before the max. number of iterations: length change ≤ "
                f"{length} m{moved} in the last {streak} iterations; convergence thresholds)",
            )
        return report_lang.opt_state_text("converged")
    state = report_lang.opt_state_text("not converged")
    message = report_lang.note(opt.message)[0] if opt.message else ""
    return f"{state} – {message}" if message else state


def _opt_thresholds(opt):
    """The convergence thresholds of an optimization run (None: not recorded, e.g. older runs)."""
    stops = (getattr(opt, "metadata", None) or {}).get("convergence_thresholds")
    if not stops:
        return None
    if not stops.get("active"):
        return T("aus", "off")
    length, position = _de(stops["stop_length"]), _de(stops["stop_position"])
    return T(f"Längenänderung {length} m, Lageänderung {position} m",
             f"length change {length} m, position change {position} m")


# While the final layout of an optimization is simulated in the background, the report
# judges with the run's own readings and says so in this sentence (German; the report
# language's: :func:`_pending_note`).
_PENDING_NOTE = (
    "Die Simulation der letzten Anordnung läuft noch; bis sie fertig ist, beruht "
    "die Bewertung auf den Werten der Optimierung."
)


def _pending_note() -> str:
    """:data:`_PENDING_NOTE` in the report's language."""
    return T(_PENDING_NOTE, "The simulation of the final layout is still running; until it "
             "has finished, the evaluation is based on the values of the optimization.")


def _final_pending(sim, opt) -> bool:
    """The final layout of ``opt`` is still being simulated (no simulation result yet)."""
    meta = getattr(opt, "metadata", None) or {}
    return sim is None and opt is not None and meta.get("simulation_status") == "pending"


def _status(ok):
    if ok is None:
        return f'<span class="na">{T("nicht bewertet", "not assessed")}</span>'
    if ok:
        return f'<span class="pass">{T("erfüllt", "met")}</span>'
    return f'<span class="fail">{T("nicht erfüllt", "not met")}</span>'


# --- figures ---------------------------------------------------------------
def _fig_layout(positions, polygon_latlon=None, *, area_rings=None, pilots=None, color=None):
    """Borehole layout in the local metric frame.

    ``area_rings`` are the outlines (outer rings and holes) of every part of the
    available area, already in the frame of ``positions``; without them the single
    ``polygon_latlon`` ring is centred on the borehole field.  ``pilots`` is a
    boolean mask over ``positions``.  ``color``: the system's colour
    (:class:`gui.core.system_colors.SystemColor`), whose dark ``line`` shade outlines the
    area (None: the green of system 1).
    """

    fig, ax = plt.subplots(figsize=(5.4, 4.3))
    pos = np.asarray(positions, dtype=float).reshape(-1, 2)
    rings = [np.asarray(ring, dtype=float) for ring in area_rings or []]
    if not area_rings and polygon_latlon:
        try:
            ring = np.asarray([[p[1], p[0]] for p in polygon_latlon], dtype=float)
            x, y = _latlon_ring_to_metric(ring, pos)
            rings = [np.column_stack([x[:-1], y[:-1]])]  # draw_layout closes it again
        except Exception:
            rings = []
    plots.draw_layout(
        ax,
        pos,
        texts={
            "area": T("Freifläche", "Open area"),
            "boreholes": T("Erdwärmesonden", "Borehole heat exchangers"),
            "pilots": T("Pilotbohrungen", "Pilot boreholes"),
        },
        style=plots.REPORT,
        rings=rings,
        pilots=pilots,
        area_color=color.line if color is not None else None,
    )
    return fig


def _latlon_ring_to_metric(ring_lonlat, reference_positions):
    """Project a lat/lon ring into the same metric frame as the boreholes."""
    lat0 = float(np.mean(ring_lonlat[:, 1]))
    m_lat = 111320.0
    m_lon = 111320.0 * np.cos(np.radians(lat0))
    x = (ring_lonlat[:, 0] - np.mean(ring_lonlat[:, 0])) * m_lon
    y = (ring_lonlat[:, 1] - lat0) * m_lat
    # centre the ring on the borehole field so both share an origin
    x = x - x.mean() + float(np.mean(reference_positions[:, 0]))
    y = y - y.mean() + float(np.mean(reference_positions[:, 1]))
    return np.append(x, x[0]), np.append(y, y[0])


def _fluid_texts():
    """The fluid chart's labels in the report's language."""
    return {
        "inlet": T("Sondeneingang", "Borehole inlet"),
        "outlet": T("Sondenausgang", "Borehole outlet"),
        "mean": T("Mitteltemperatur", "Mean temperature"),
        # batch P1 (V-09): the unit as everywhere else in the app ("Duration [a]")
        "time": T("Zeit [a]", "Time [a]"),
        "temperature": T("Temperatur [°C]", "Temperature [°C]"),
        # the markers at the peak loads of a monthly table
        "outlet_peak": T("Austritt bei Spitzenlast", "Outlet at peak load"),
        "inlet_peak": T("Eintritt bei Spitzenlast", "Inlet at peak load"),
    }


#: the fluid chart's drawing order: the outlet (judged against the limits) on top; with the
#: limits at another point that temperature on top (:func:`_fluid_order`)
_FLUID_ORDER = ("mean", "inlet", "outlet")
#: the order of the fluid chart's legend (keys of :func:`_fluid_texts`)
_FLUID_LEGEND = ("inlet", "outlet", "mean", "outlet_peak", "inlet_peak")


def _values_per_year(series) -> float:
    """Values per year of a fluid series (8760 hourly, 365 daily, 12 monthly; 0 when not
    known), from its values (a system of a joint run has none outside its years)."""
    t = np.asarray(series.get("t", []), dtype=float)
    out = np.asarray(series.get("outlet", t), dtype=float)
    valid = t[np.isfinite(out)] if out.shape == t.shape else t
    if valid.size < 2 or valid[-1] <= valid[0]:
        return 0.0
    return (valid.size - 1) / float(valid[-1] - valid[0])


def _fluid_widths(per_year, zoom=False) -> tuple:
    """Line widths [pt] of inlet / outlet and of the mean: thin for hourly and daily values
    (a dense band on paper, its swings stay apart), wider for monthly values; ``zoom``: the
    chart of one year."""
    if per_year > 2000:
        return (0.35, 0.4) if zoom else (0.25, 0.3)
    if per_year > 100:
        return (0.5, 0.6) if zoom else (0.35, 0.45)
    return (0.9, 1.2)


def _month_axis(ax, end):
    """The x axis of the year ending at ``end`` [years] by month (batch P1, V-09: the one
    drawing of :func:`gui.core.plots.month_axis`, shared with the results pages), labelled
    "Monat des Jahres" / "Month of the year"."""
    plots.month_axis(ax, end, T("Monat des Jahres", "Month of the year"))


def _result_reference(result, opt=None) -> str:
    """Where the fluid limits of ``result`` apply (batch P1, OW-01): "outlet", "inlet" or
    "mean" from ``metadata["limits"]["fluid_reference"]`` of ``result`` or of ``opt`` (the
    optimization whose final layout ``result`` simulates), else the result's own
    ``fluid_reference``; "outlet" for a result without it (every run before batch P1)."""
    for item in (result, opt):
        limits = (getattr(item, "metadata", None) or {}).get("limits")
        if isinstance(limits, dict):
            return report_lang.fluid_reference_of(limits.get("fluid_reference"))
    for item in (result, opt):
        ref = getattr(item, "fluid_reference", None)
        if ref:
            return report_lang.fluid_reference_of(ref)
    return "outlet"


def _fluid_order(ref) -> tuple:
    """The drawing order of a fluid chart: the temperature the limits apply to on top."""
    ref = report_lang.fluid_reference_of(ref)
    return tuple(kind for kind in _FLUID_ORDER if kind != ref) + (ref,)


def _limit_note(ref):
    """The note after "T_min" / "T_max" of a fluid chart's limit lines: the point the limits
    apply to when it is not the outlet (" (Sondeneingang)"), else None (as before)."""
    ref = report_lang.fluid_reference_of(ref)
    return None if ref == "outlet" else f" ({report_lang.fluid_short(ref)})"


def _fluid_legend(fig, ax, texts):
    """The legend of a fluid chart below its plot (it covers no curve): the entries of
    ``ax`` in :data:`_FLUID_LEGEND` order, read by rows, lines drawn wider than in the
    plot so their colours can be told apart."""
    found = {}
    for handle, label in zip(*ax.get_legend_handles_labels()):
        found.setdefault(label, handle)
    names = [texts[key] for key in _FLUID_LEGEND if texts.get(key) in found]
    if not names:
        return
    ncol = min(3, len(names))
    # Matplotlib fills a legend by columns: this order reads by rows
    names = [name for c in range(ncol) for name in names[c::ncol]]
    legend = fig.legend(
        [found[name] for name in names],
        names,
        loc="outside lower center",
        ncol=ncol,
        frameon=False,
        handlelength=2.4,
        columnspacing=2.0,
    )
    for line in legend.get_lines():
        if line.get_linestyle() not in ("None", "none", ""):
            line.set_linewidth(1.6)


def _fluid_chart(result):
    """``(curves, first, last, values per year, temperatures drawn)`` of a fluid chart of
    ``result``: ``first`` / ``last`` the years with values (a system of a joint run: its
    own, on the project's time axis); hourly values: inlet and outlet only (on paper the
    mean lies hidden in their band)."""
    series = plots.fluid_series(result)
    first, last = plots.valid_span(series)
    per_year = _values_per_year(series)
    kinds = ("inlet", "outlet") if per_year > 2000 else plots.FLUID_KINDS
    if _result_reference(result) == "mean" and "mean" not in kinds:
        kinds = plots.FLUID_KINDS  # the limits apply to the mean: it is drawn
    return [plots.FluidCurves(series)], first, last, per_year, kinds


def _fig_fluid(result, limits, opt=None):
    """The fluid temperatures of ``result`` over the whole period with the limits
    (:func:`plots.draw_fluid`), the text width wide, the legend below the plot.  Peak loads
    of a monthly table: the outlet's (the inlet's would crowd the plot; they are in the last
    year's chart, :func:`_fig_fluid_year`).  Batch P1: with the limits at another point
    than the outlet (``opt``: the optimization of a final layout) that temperature is drawn
    on top and the limit lines name it."""
    curves, first, last, per_year, kinds = _fluid_chart(result)
    ref = _result_reference(result, opt)
    texts = _fluid_texts()
    fig, ax = plt.subplots(figsize=(_PAGE_WIDTH_IN, 3.1), layout="constrained")
    plots.draw_fluid(
        ax,
        curves,
        texts=texts,
        style=plots.REPORT,
        kinds=kinds,
        limits=limits,
        widths=_fluid_widths(per_year),
        title=T("Gesamter Simulationszeitraum", "Entire simulation period"),
        legend=False,
        labels=True,
        order=_fluid_order(ref),
        peak_kinds=("outlet",),
        limit_note=_limit_note(ref),
    )
    start = float(np.floor(first + 1e-6))  # each value is at the end of its step
    if last > start:
        ax.set_xlim(start, last)
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    _fluid_legend(fig, ax, texts)
    return fig


def _fig_fluid_year(result):
    """The fluid temperatures of ``result`` in its last year by month (with the outlet and
    the inlet at the peak loads of a monthly table), as :func:`_fig_fluid`."""
    curves, _first, last, per_year, kinds = _fluid_chart(result)
    texts = _fluid_texts()
    fig, ax = plt.subplots(figsize=(_PAGE_WIDTH_IN, 2.9), layout="constrained")
    plots.draw_fluid(
        ax,
        curves,
        texts=texts,
        style=plots.REPORT,
        kinds=kinds,
        span=(last - 1.0, last),
        widths=_fluid_widths(per_year, zoom=True),
        title=T("Letztes Jahr (%1)", "Last year (%1)").replace("%1", str(int(round(last)))),
        legend=False,
        labels=True,
        order=_fluid_order(_result_reference(result)),
    )
    _month_axis(ax, last)
    _fluid_legend(fig, ax, texts)
    return fig


def _own_boreholes(positions, own):
    """A boolean mask over the map's ``positions``: those of ``own`` (the system reported;
    a joint run's map has every system's); None when ``own`` is not known."""
    if own is None:
        return None
    pos = np.asarray(positions, dtype=float).reshape(-1, 2)
    mine = np.asarray(own, dtype=float).reshape(-1, 2)
    if not len(pos) or not len(mine):
        return None
    dist = np.hypot(pos[:, None, 0] - mine[None, :, 0], pos[:, None, 1] - mine[None, :, 1])
    return dist.min(axis=1) < 1e-3


def _fig_soil(soil_field, own=None, own_name="", areas=None):
    """The ground temperature map (:func:`plots.draw_soil_map`, the report's look).  ``own``:
    the positions of the system reported (a joint run's map: its boreholes as crosses, the
    other systems' as circles, ``own_name`` and "Other BHE systems" in a legend).
    ``areas``: :class:`plots.MapArea` outlines of the available area (batch T2)."""
    fig, ax = plt.subplots(figsize=(5.8, 4.3))
    plots.draw_soil_map(
        fig,
        ax,
        soil_field,
        texts={
            "temperature": T("Temperatur [°C]", "Temperature [°C]"),
            "own": own_name or T("Erdwärmesonden", "Borehole heat exchangers"),
            "others": T("Andere EWS-Anlagen", "Other BHE systems"),
        },
        style=plots.REPORT,
        own=_own_boreholes(soil_field.positions, own),
        areas=areas,
    )
    return fig


def _soil_caption(soil_field) -> str:
    """The caption of the ground temperature map: the end of the run and the depth of
    its horizontal section (in the report's language)."""
    caption = T("Untergrundtemperatur am Ende des Simulationszeitraums",
                "Ground temperature at the end of the simulation period")
    depth = plots.soil_map_depth(soil_field)
    if depth is None:
        return caption
    return T(f"{caption}, Horizontalschnitt in z = {_de(depth)} m Tiefe",
             f"{caption}, horizontal section at a depth of z = {_de(depth)} m")


def profile_years(timeline_years, sim=None, opt=None, n_values=None):
    """The operating years a display reads the plant's load profile for, as the run does.

    ``timeline_years``: the plant's years on the project timeline (what the run
    uses as its operating years; the summary and the demand window read them
    too), first.  Not known (None): the years a cached result of the plant
    shown read it for.  That is ``sim`` (the cached simulation is always the
    plant's), else ``opt`` (then the cache's last run); never an optimization
    next to a simulation of another plant.  None when neither is known (the
    profile's length decides).

    ``n_values``: the profile's number of values, when known.  A profile that
    no longer fits the timeline (changed after the run) but fits the cached
    result's years is read for those, as the run read it.
    """
    meta = getattr(sim if sim is not None else opt, "metadata", None) or {}
    # a single plant's run: its time step; a plant of a joint run: its operating years
    cached = (meta.get("time_step") or {}).get("profile_years", meta.get("operate_years"))
    if not (isinstance(cached, int) and not isinstance(cached, bool) and cached >= 1):
        cached = None
    if timeline_years:
        years = int(timeline_years)
        if (
            n_values
            and cached is not None
            and cached != years
            and not _profile_fits(n_values, years)
            and _profile_fits(n_values, cached)
        ):
            return cached
        return years
    return cached


def _profile_fits(n_values, years) -> bool:
    """True when a run with ``years`` operating years reads ``n_values`` values
    (one year or all years, a leap-year profile without 29 February)."""
    from backend.models.timestep import _resolution, leap_resolution

    n, y = int(n_values), int(years)
    return _resolution(n, y) is not None or leap_resolution(n, y) is not None


def profile_size(states):
    """The number of values of the load profile stored in the plant's ``states``
    (``demand.profile_values``, as the report shows it); None without them (a
    profile only kept as a file path is not read here)."""
    try:
        values = ((states or {}).get("demand") or {}).get("profile_values")
        return int(np.asarray(values).size) if values else None
    except Exception:
        return None


def _profile_hours(values, years=None) -> int:
    """Hours per value of a load profile (8760 hourly, 365 daily, 12 monthly per year); 1 otherwise.

    ``years``: the plant's operating years (None: not known), read as in the run.
    """
    from backend.models.timestep import guess_resolution

    found = guess_resolution(np.asarray(values).size, years)
    return 1 if found is None else int(found[0])


def _run_profile(values, years=None):
    """``(values, dropped)``: the load profile as the run uses it (a leap-year profile
    without 29 February, ``dropped`` True then), read for the plant's ``years``."""
    from backend.models.timestep import guess_drop_leap_day

    v, note = guess_drop_leap_day(values, years)
    return v, note is not None


def _fig_demand(values, years=None, peaks=None):
    """The first year of the load profile ``values`` (:func:`plots.draw_demand`); ``peaks``:
    the peak loads of a monthly table on the side of ``values`` (``PeakLoads``, one entry
    per value), drawn as markers."""
    hours = _profile_hours(values, years)
    v, _dropped = _run_profile(values, years)  # the first year as calculated
    per_year = 8760 // hours
    year = v[:per_year] if v.size >= per_year else v
    fig, ax = plt.subplots(figsize=(_PAGE_WIDTH_IN, 2.5), layout="constrained")
    plots.draw_demand(
        ax,
        year,
        hours,
        texts={
            "hour": T("Stunde des Jahres", "Hour of the year"),
            "day": T("Tag des Jahres", "Day of the year"),
            "month": T("Monat des Jahres", "Month of the year"),
            "load": T("Erdlast [kW]", "Ground load [kW]"),
            "peak_heat": T("Spitzenlast (Heizen)", "Peak load (heating)"),
            "peak_cool": T("Spitzenlast (Kühlen)", "Peak load (cooling)"),
        },
        style=plots.REPORT,
        peaks=peaks,
        scale=1e-3,  # in kW, as the report's tables
    )
    return fig


# --- peak loads of a monthly table (batch 13; in the report's language since T3) ----------
#: the German month names (kept for callers; the report's language: ``report_lang.month``)
_MONTHS_DE = (
    "Januar", "Februar", "März", "April", "Mai", "Juni",
    "Juli", "August", "September", "Oktober", "November", "Dezember",
)
_POSITIONS_DE = {"end": "Monatsende", "middle": "Monatsmitte", "start": "Monatsanfang"}
_POSITIONS_EN = {"end": "end of month", "middle": "middle of month", "start": "start of month"}
_PEAK_KINDS_DE = {1: "Heizspitze", -1: "Kühlspitze"}
_PEAK_KINDS_EN = {1: "heating peak", -1: "cooling peak"}
#: the method of the peak loads (German; the report language's: :func:`_peak_method`)
_PEAK_METHOD = (
    "Spitzenlasten werden als kurze Lastpulse auf die Monatsschritte überlagert (Dauer und "
    "Lage je Monat; die Monatsenergie bleibt erhalten; Wärme- und Kältespitzen getrennt, "
    "wie in EED)."
)


def _peak_method() -> str:
    """:data:`_PEAK_METHOD` in the report's language."""
    return T(_PEAK_METHOD, "Peak loads are superimposed on the monthly steps as short load "
             "pulses (duration and position per month; the monthly energy is kept; heating "
             "and cooling peaks separately, as in EED).")


def _ground_peaks(states, ground):
    """The peak loads of the plant's monthly table on the ground side, one entry per value
    of the run's monthly load ``ground`` (:func:`_ground_load`; ``gui_adapter.plant_peaks``);
    None without peaks, for a profile that is not monthly, or for peaks that break a rule
    of the monthly table (the run refuses them)."""
    if ground is None or ground[1] != timestep.MONTH_HOURS:
        return None
    if not monthly_table.has_peaks((states or {}).get("demand")):
        return None
    try:
        peaks, _notes = gui_adapter.plant_peaks(states, ground[0], "")
    except ValueError:
        return None
    return peaks


def _peak_event_de(event) -> str:
    """"Heizspitze im Februar, Jahr 1" / "heating peak in February, year 1": a peak of
    ``PeakResult.event`` in the report's language ("" for None)."""
    if not event:
        return ""
    kinds = T(_PEAK_KINDS_DE, _PEAK_KINDS_EN)
    kind = kinds.get(int(event["kind"]), T("Spitzenlast", "peak load"))
    month = report_lang.month(int(event["month"]))
    year = int(event["year"])
    return T(f"{kind} im {month}, Jahr {year}", f"{kind} in {month}, year {year}")


def _with_event(text, event) -> str:
    """``text`` with the peak it is reached at in brackets (as it is for None)."""
    described = _peak_event_de(event)
    return f"{text} ({described})" if described else text


def _monthly_peak_table(demand) -> str:
    """The "Monatswerte" table of a monthly profile with peak loads: per month the energy,
    the peak, its duration and position and the base load, for heating and cooling, as
    entered in the monthly table (the side of ``demand["source"]``, without hot water;
    the first stored year); a Jahr row with the sums and the largest peaks.

    Batch P1: only the peaks a run uses (``monthly_table.used_peaks``: "No cooling" lists no
    cooling peak); a heating peak that includes the hot water (``peak_dhw_included``) is
    shown as entered, and its base load is that of the peak without the hot water (P - D,
    ``demand_model.peak_dhw_source_w``), as in the demand window."""
    peaks = monthly_table.used_peaks(demand)
    heat, cool = monthly_table.year_means(demand, 0)
    dhw = np.asarray(demand_model.peak_dhw_source_w(demand, 12), dtype=float).ravel()
    positions = T(_POSITIONS_DE, _POSITIONS_EN)
    rows = []
    for month in range(1, 13):
        row = [report_lang.month(month)]
        for kind, means in (("heat", heat), ("cool", cool)):
            mean = float(means[month - 1])
            peak = peaks[kind].get(month)
            energy = _de(monthly_table.energy_mwh(mean), 2)
            if peak is None:
                row += [energy, "–", "–", "–", _de(mean / 1e3, 2)]
                continue
            power = float(peak.power_w)
            if kind == "heat" and dhw.size:
                power -= float(dhw[(month - 1) % dhw.size])  # the peak without the hot water
            try:
                base = _de(base_load_w(mean, power, peak.hours) / 1e3, 2)
            except (TypeError, ValueError, ZeroDivisionError):
                base = "–"  # a duration that is not valid (the summary blocks the run)
            row += [
                energy,
                _de(float(peak.power_w) / 1e3, 2),
                _de(peak.hours),
                positions.get(peak.position, str(peak.position)),
                base,
            ]
        rows.append(row)
    total = [T("Jahr", "Year")]
    for kind, means in (("heat", heat), ("cool", cool)):
        largest = max((float(p.power_w) for p in peaks[kind].values()), default=None)
        total += [
            _de(monthly_table.energy_mwh(float(np.sum(means))), 1),
            "–" if largest is None else _de(largest / 1e3, 2),
            "",
            "",
            "",
        ]
    rows.append(total)
    if demand.get("source") == "building":
        side = T("Gebäudelast", "building load")
    else:
        side = T("Erdreich", "ground")
    if monthly_table.stored_years(demand) > 1:
        side += T(", erstes Jahr", ", first year")
    headers = T(
        ["Monat", "Wärme [MWh]", "Spitze [kW]", "Dauer [h]", "Lage", "Grundlast [kW]",
         "Kälte [MWh]", "Spitze [kW]", "Dauer [h]", "Lage", "Grundlast [kW]"],
        ["Month", "Heat [MWh]", "Peak [kW]", "Duration [h]", "Position", "Base load [kW]",
         "Cooling [MWh]", "Peak [kW]", "Duration [h]", "Position", "Base load [kW]"],
    )
    title = T(f"Monatswerte ({side})", f"Monthly values ({side})")
    return f"<h3>{title}</h3>" + _table(headers, rows)


def _peak_temperature_tables(sim) -> list:
    """The "Fluidtemperatur bei Spitzenlast" parts of a simulation with peak loads: for the
    first and the last operating year with peaks, per month the outlet at the month's end
    with the monthly mean loads (the series value at or before it) and the outlet at the
    heating and the cooling peak ([] without peaks)."""
    peaks = getattr(sim, "peaks", None)
    if peaks is None or not len(peaks):
        return []
    t = np.asarray(sim.time_years, dtype=float)
    outlet = np.asarray(sim.outlet_temperature, dtype=float)
    years = np.asarray(peaks.year, dtype=int)
    months = np.asarray(peaks.month, dtype=int)
    kinds = np.asarray(peaks.kind, dtype=int)
    values = np.asarray(peaks.outlet, dtype=float)
    # the start of the first operating year: every peak ends within its month
    base = np.asarray(peaks.time_years, dtype=float) - (years - 1) - (months - 1) / 12.0
    start = float(np.round(np.median(base - 1.0 / 24.0)))

    def at_peak(kind, year, month):
        hit = np.flatnonzero((kinds == kind) & (years == year) & (months == month))
        if not hit.size or not np.isfinite(values[hit[0]]):
            return "–"
        return _de(values[hit[0]], 2)

    def at_month_end(year, month):
        end = start + (year - 1) + month / 12.0
        index = int(np.searchsorted(t, end + 1e-9, side="right")) - 1
        if index < 0 or not np.isfinite(outlet[index]):
            return "–"
        return _de(outlet[index], 2)

    parts = [f'<h3>{T("Fluidtemperatur bei Spitzenlast", "Fluid temperature at peak load")}</h3>']
    headers = T(
        [
            "Monat",
            "Austritt am Monatsende (Monatsmittel) [°C]",
            "Austritt Heizspitze [°C]",
            "Austritt Kühlspitze [°C]",
        ],
        [
            "Month",
            "Outlet at the end of the month (monthly mean) [°C]",
            "Outlet at the heating peak [°C]",
            "Outlet at the cooling peak [°C]",
        ],
    )
    for year in sorted({int(years.min()), int(years.max())}):
        rows = [
            [report_lang.month(m), at_month_end(year, m), at_peak(1, year, m),
             at_peak(-1, year, m)]
            for m in range(1, 13)
        ]
        label = T(f"Betriebsjahr {year}", f"Operating year {year}")
        parts.append(f'<p class="muted keep-next">{label}</p>')
        parts.append(_table(headers, rows))
    return parts


def _fig_convergence(result):
    """The borehole length of each iteration, from iteration 0 (the initial layout, as on
    the optimization page); after a length correction that changed the length, a dashed
    line at the corrected length."""
    lengths = np.asarray(getattr(result, "length_history", []), dtype=float)
    if lengths.size == 0:
        return None
    fig, ax = plt.subplots(figsize=(6.0, 2.4), layout="constrained")
    ax.plot(np.arange(lengths.size), lengths, color="#1565C0", lw=1.0, marker="o", ms=2.5)
    correction = _length_correction(result)
    if _length_corrected(correction):
        corrected = float(correction["to"])
        ax.axhline(corrected, color="#EF6C00", ls="--", lw=1.0)
        ax.annotate(
            T("nach Längenkorrektur", "After the length correction"),
            xy=(1.0, corrected),
            xycoords=("axes fraction", "data"),
            xytext=(-3, 2),
            textcoords="offset points",
            ha="right",
            va="bottom",
            fontsize=7,
            color="#EF6C00",
        )
    ax.set_xlabel(T("Iteration", "Iteration"))
    ax.set_ylabel(T("Sondenlänge [m]", "Borehole length [m]"))
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.grid(True, ls="--", lw=0.5, alpha=0.4)
    return fig


def _split_report_css() -> tuple[str, str]:
    text = _REPORT_CSS.read_text(encoding="utf-8")
    document, marker, preview = text.partition(_PREVIEW_MARKER)
    if not marker:
        return text.strip(), ""
    return document.strip(), preview.strip()


def document_css() -> str:
    """Return the CSS embedded in the exported report: report.css (without an ``@page``
    block of its own) and the page rule of :func:`gui.core.report_layout.page_css` (A4,
    the report's margins)."""
    document, _preview = _split_report_css()
    document = _PAGE_BLOCK.sub("", document).strip()
    return f"{document}\n\n{report_layout.page_css()}"


def preview_css() -> str:
    """Return the extra CSS used only by the on-screen HTML preview (the fallback when the
    PDF preview is not available): the sheet's padding is the page's margins."""
    _document, preview = _split_report_css()
    return f"{preview}\n\n.ogs-preview-page {{\n    padding: {report_layout.margin_css()};\n}}\n"


def _run_check(result):
    """``(readings, own broken limits)`` of a run's limits check, None otherwise.

    ``result`` is an optimization, or a simulation that checked its limits (a
    simulation of its own; the simulation of an optimization's final layout has no
    check: the optimization judges it).  ``readings`` are the values the run
    checked (``t_out_min``/``t_out_max`` [°C], ``soil_dt`` [K] at the property
    boundary); in a joint run the plant's own broken limits and the hull's count.
    """
    meta = getattr(result, "metadata", None) or {}
    if result is None or "final_readings" not in meta:
        return None
    idx = meta.get("index")
    own = [v for v in meta.get("violations") or [] if idx is None or v.get("index") in (idx, None)]
    return dict(meta.get("final_readings") or {}), own


def _criteria_rows(result, limits, opt=None):
    """``(rows, overall)``: the permit criteria as numbers, judged as the run did.

    Each row is ``{"kind", "name", "short", "value", "unit", "limit", "ok"}``: ``kind``
    "T_min" / "T_max" (the fluid temperature the limits apply to [°C]: the outlet, or since
    batch P1 the BHE inlet or the mean, :func:`_result_reference`; its name says which),
    "soil" (ΔT at the property boundary [K], checked),
    "soil_unchecked" (its reading when there is one, ``limit`` None) or "hull" (a joint
    run's soil on the hull of all areas, broken); ``ok`` True / False / None (not judged).
    ``overall``: every judged row kept (None: nothing judged).

    A simulation of its own is judged by its check, the final layout of an optimization
    (``opt``) by the optimization's (its readings, its boundary soil reading), always with
    the run's tolerance (a limit counts as kept up to ``LIMIT_TOL_K`` beyond it), so the
    report and the run agree.  While the final layout is still simulated (``result``
    None), the run's own readings are judged alone.
    """
    from backend.services.optimization_service import LIMIT_TOL_K

    rows, all_ok = [], []
    check = _run_check(result) or _run_check(opt)
    if result is None and not (check is not None and _final_pending(result, opt)):
        return rows, None
    readings, broken = (check[0], {v.get("kind") for v in check[1]}) if check else ({}, set())
    tol = LIMIT_TOL_K

    def judged(kind, value, lim, sign):
        if lim is None:
            return None
        return sign * (value - lim) <= tol and kind not in broken

    # the readings are the temperature the limits apply to (batch P1: "t_out_*" keep their
    # names); without readings the result's own design values of that temperature
    ref = _result_reference(result, opt)
    low, high = (None, None) if result is None else checked_range(result, ref)
    tmin = readings.get("t_out_min", low)
    tmax = readings.get("t_out_max", high)
    # with peak loads of a monthly table the run's values include the peaks
    with_peaks = _with_peaks(result)
    low_name = report_lang.fluid_label(ref, "min") + with_peaks
    high_name = report_lang.fluid_label(ref, "max") + with_peaks
    for name, value, lim, kind, sign in (
        (low_name, tmin, limits.get("t_min"), "T_min", -1.0),
        (high_name, tmax, limits.get("t_max"), "T_max", 1.0),
    ):
        if value is None:
            continue
        ok = judged(kind, value, lim, sign)
        rows.append(
            {"kind": kind, "name": name, "short": kind, "value": float(value), "unit": "°C",
             "limit": lim, "ok": ok}
        )
        if ok is not None:
            all_ok.append(ok)

    boundary = T("Max. ΔT an der Grundstücksgrenze", "Max. ΔT at the property boundary")
    boundary_short = T("ΔT Grundstücksgrenze", "ΔT property boundary")
    if readings.get("soil_dt") is not None and limits.get("dt_max") is not None:
        # the run's sensors on the property boundary
        dt, lim = float(readings["soil_dt"]), limits.get("dt_max")
        ok = judged("soil", dt, lim, 1.0)
        rows.append(
            {"kind": "soil", "name": boundary, "short": boundary_short, "value": dt,
             "unit": "K", "limit": lim, "ok": ok}
        )
        if ok is not None:
            all_ok.append(ok)
    else:
        # no soil limit checked: the boundary reading when there is one, not judged
        dt = readings.get("soil_dt")
        if dt is None:
            dt = (getattr(result, "metadata", None) or {}).get("boundary_dt")
        rows.append(
            {"kind": "soil_unchecked", "name": boundary, "short": boundary_short,
             "value": None if dt is None else float(dt), "unit": "K", "limit": None, "ok": None}
        )
    for v in (check[1] if check else []):
        if v.get("kind") == "hull":  # joint run: the soil on the hull of all areas
            rows.append(
                {"kind": "hull",
                 "name": T("Max. ΔT auf der Hülle aller Flächen",
                           "Max. ΔT on the hull of all areas"),
                 "short": T("ΔT Hülle aller Flächen", "ΔT hull of all areas"),
                 "value": float(v["value"]), "unit": "K", "limit": float(v["limit"]), "ok": False}
            )
            all_ok.append(False)
    return rows, (all(all_ok) if all_ok else None)


def checked_range(result, ref=None) -> tuple:
    """``(min, max)`` [°C] of the fluid temperature the limits apply to (batch P1, OW-01;
    ``ref`` None: :func:`_result_reference`): the design values, the series and, with peak
    loads, every peak (the outlet's ``min/max_mean_fluid_temperature`` for the outlet)."""
    ref = _result_reference(result) if ref is None else report_lang.fluid_reference_of(ref)
    if ref == "outlet":
        return float(result.min_mean_fluid_temperature), float(result.max_mean_fluid_temperature)
    series = fluid_reference.checked(result.outlet_temperature, result.inlet_temperature, ref)
    # pylint: disable-next=protected-access  # the series' extremes as the result takes them
    low, high = result._series_extreme(series, True), result._series_extreme(series, False)
    peaks = getattr(result, "peaks", None)
    if peaks is not None:
        p_low, p_high = peaks.checked_min(ref), peaks.checked_max(ref)
        low = p_low if p_low < low else low  # NaN (no finite event) never wins
        high = p_high if p_high > high else high
    return float(low), float(high)


def _with_peaks(result) -> str:
    """" (mit Spitzenlast)" / " (with peak load)" after a value of a result with peak loads
    of a monthly table ("" otherwise)."""
    if getattr(result, "peaks", None) is None:
        return ""
    return T(" (mit Spitzenlast)", " (with peak load)")


def _criteria(result, limits, opt=None):
    """Permit criteria table rows: (name, value, limit, pass/fail) as text
    (:func:`_criteria_rows`, which judges as the run did)."""
    rows, overall = _criteria_rows(result, limits, opt)
    out = []
    for row in rows:
        value, lim = row["value"], row["limit"]
        if row["kind"] in ("T_min", "T_max", "base_min", "base_max"):
            out.append((row["name"], _de(value, 2, "°C"), "–" if lim is None else _de(lim, 1, "°C"),
                        row["ok"]))
        elif row["kind"] == "soil_unchecked":
            out.append((row["name"], "–" if value is None else _de(value, 2, "K"),
                        T("nicht geprüft", "not checked"), None))
        else:
            out.append((row["name"], _de(value, 2, "K"), _de(lim, 1, "K"), row["ok"]))
    return out, overall


def _distance_rows(states) -> list:
    """Rows of the BHE distance d_min and of the property distance of the System
    configuration (``gui_adapter.plant_limits``): d_min as entered (blank: the template's,
    marked), the property distance as entered or else d_min/2, with its source."""
    limits = gui_adapter.plant_limits(states, "opt")
    d_min, edge = limits["d_min"], limits["boundary_distance"]
    shown = None if d_min is None else _de(d_min, None, "m")
    if shown is not None and limits["source"]["d_min"] == "default":
        shown += T(" (Standard)", " (default)")
    rows = [(T("Sondenabstand d_min", "BHE distance d_min"), shown)]
    if edge is not None:
        if limits["source"]["d_neigh"] == "config":
            how = T("eingegeben", "entered")
        else:
            how = T("leer: d_min/2", "blank: d_min/2")
        rows.append((T("Grenzabstand", "Property distance"), f"{_de(edge, None, 'm')} ({how})"))
    return rows


# The depth rules of an optimization's soil limit (gui_adapter.soil_depth_rule), in German
# and in English.
_SOIL_DEPTH_REPORT = {
    "argmax": "Ungünstigste Tiefe an jedem Messpunkt",
    "moving": "Mitte der aktuellen Länge (L/2)",
    "start": "Mitte der Startlänge",
    "fixed": "Feste Tiefe",
}
_SOIL_DEPTH_REPORT_EN = {
    "argmax": "Worst depth at each sensor point",
    "moving": "Middle of the current length (L/2)",
    "start": "Middle of the initial length",
    "fixed": "Fixed depth",
}


def _soil_depth_text(states, judge) -> str:
    """The depth the soil limit is read at: a simulation's check at half the borehole length,
    an optimization's by the plant's depth rule (``judge`` "opt"; a plant of a project saved
    by an earlier version keeps the rule it computed with, and the text says so)."""
    if judge != "opt":
        return T("Mitte der Sondenlänge (L/2)", "Middle of the BHE length (L/2)")
    mode, source = gui_adapter.soil_depth_rule(states)
    text = T(_SOIL_DEPTH_REPORT, _SOIL_DEPTH_REPORT_EN).get(mode, str(mode))
    if mode == "fixed":
        depth = _f(((states or {}).get("optimization") or {}).get("soil_depth"))
        text += f" ({_de(50.0 if depth is None else depth, None, 'm')})"
    if source == "legacy":
        text += T(" (aus einem mit einer früheren Version gespeicherten Projekt übernommen)",
                  " (taken from a project saved with an earlier version)")
    return text


def fluid_extremes(result, ref=None):
    """:func:`gui.core.plots.outlet_extremes` of the fluid temperature the limits apply to
    (batch P1, OW-01; ``ref`` None: :func:`_result_reference`): ``{"min", "max",
    "min_event", "max_event", "series_min", "series_max"}`` for a result with peak loads,
    None without them (the outlet's own for the outlet)."""
    ref = _result_reference(result) if ref is None else report_lang.fluid_reference_of(ref)
    if ref == "outlet":
        return plots.outlet_extremes(result)
    peaks = getattr(result, "peaks", None)
    if result is None or peaks is None:
        return None
    series = fluid_reference.checked(result.outlet_temperature, result.inlet_temperature, ref)
    # pylint: disable-next=protected-access  # the series' extremes as the result takes them
    s_lo, s_hi = result._series_extreme(series, True), result._series_extreme(series, False)
    lo, hi = checked_range(result, ref)
    values = peaks.checked(ref)

    def event(lowest):
        k = peaks._extreme(values, lowest)  # pylint: disable=protected-access
        return None if k is None else peaks.event(k)

    return {
        "min": lo,
        "max": hi,
        "min_event": event(True) if lo < s_lo else None,
        "max_event": event(False) if hi > s_hi else None,
        "series_min": float(s_lo),
        "series_max": float(s_hi),
    }


def _outlet_rows(sim, opt=None) -> list:
    """The rows of the min / max of the fluid temperature the limits apply to (the outlet;
    batch P1: the BHE inlet or the mean, :func:`_result_reference`, ``opt`` the optimization
    of a final layout): with peak loads of a monthly table those with the peaks (and the
    peak they are reached at) and the series' own (the monthly mean loads)."""
    ref = _result_reference(sim, opt)
    extremes = fluid_extremes(sim, ref)
    low_name = report_lang.fluid_label(ref, "min")
    high_name = report_lang.fluid_label(ref, "max")
    if extremes is None:
        low, high = checked_range(sim, ref)
        return [
            (low_name, _de(low, 2, "°C")),
            (high_name, _de(high, 2, "°C")),
        ]
    peak = T(" (mit Spitzenlast)", " (with peak load)")
    return [
        (low_name + peak, _with_event(_de(extremes["min"], 2, "°C"), extremes["min_event"])),
        (high_name + peak, _with_event(_de(extremes["max"], 2, "°C"), extremes["max_event"])),
        (
            report_lang.fluid_label(ref, "range")
            + T(" (Monatsmittel der Last)", " (monthly mean load)"),
            f"{_de(extremes['series_min'], 2)} / {_de(extremes['series_max'], 2)} °C",
        ),
    ]


def _outlet_sentence(sim, opt=None) -> str:
    """The summary's sentence on the fluid temperature the limits apply to (HTML; batch P1:
    it names the point, :func:`_result_reference`); with peak loads of a monthly table it
    names the peaks the extremes are reached at and gives the range with the monthly mean
    loads."""
    ref = _result_reference(sim, opt)
    what = report_lang.fluid_in_text(ref)
    extremes = fluid_extremes(sim, ref)
    if extremes is None:
        low, high = (_de(value, 1, "°C") for value in checked_range(sim, ref))
        return T(
            f"Die {what} bewegt sich zwischen <b>{low}</b> und <b>{high}</b>.",
            f"The {what} lies between <b>{low}</b> and <b>{high}</b>.",
        )
    low = _esc(_with_event("", extremes["min_event"]).strip())
    high = _esc(_with_event("", extremes["max_event"]).strip())
    t_min, t_max = _de(extremes["min"], 1, "°C"), _de(extremes["max"], 1, "°C")
    s_min, s_max = _de(extremes["series_min"], 1, "°C"), _de(extremes["series_max"], 1, "°C")
    low = " " + low if low else ""
    high = " " + high if high else ""
    return T(
        f"Die {what} bewegt sich mit den Spitzenlasten zwischen "
        f"<b>{t_min}</b>{low} und <b>{t_max}</b>{high}, mit den Monatsmitteln der Last "
        f"zwischen {s_min} und {s_max}.",
        f"With the peak loads, the {what} lies between "
        f"<b>{t_min}</b>{low} and <b>{t_max}</b>{high}; with the monthly mean loads between "
        f"{s_min} and {s_max}.",
    )


def _frost_rows(sim, states) -> list:
    """Rows of the lowest fluid temperature (borehole inlet or outlet) and of the fluid's
    freezing point (the run's, else the plant's; "unbekannt" / "unknown" when blank)."""
    t_min = gui_adapter.min_fluid_temperature(sim)
    freezing = gui_adapter.result_freezing_point(sim, states)
    return [
        (
            T("Niedrigste Fluidtemperatur", "Lowest fluid temperature") + _with_peaks(sim),
            None if t_min is None else _de(t_min, 2, "°C"),
        ),
        (
            T("Gefrierpunkt der Wärmeträgerflüssigkeit",
              "Freezing point of the heat carrier fluid"),
            T("unbekannt", "unknown") if freezing is None else _de(freezing, None, "°C"),
        ),
    ]


def _frost_note(sim, states) -> str:
    """The report's warning of a lowest fluid temperature below the freezing point, or less
    than 1 K above it ("" otherwise; ``gui_adapter.freezing_level``)."""
    t_min = gui_adapter.min_fluid_temperature(sim)
    freezing = gui_adapter.result_freezing_point(sim, states)
    level = gui_adapter.freezing_level(t_min, freezing)
    lowest, point = _de(t_min, 1, "°C"), _de(freezing, None, "°C")
    if level == "below":
        return T(
            f"Achtung: Die niedrigste Fluidtemperatur ({lowest}) liegt unter dem "
            f"Gefrierpunkt der Wärmeträgerflüssigkeit ({point}).",
            f"Caution: the lowest fluid temperature ({lowest}) is below the freezing point of "
            f"the heat carrier fluid ({point}).",
        )
    if level == "near":
        margin = _de(gui_adapter.FREEZING_MARGIN_K, None, "K")
        return T(
            f"Hinweis: Die niedrigste Fluidtemperatur ({lowest}) liegt weniger "
            f"als {margin} über dem Gefrierpunkt der "
            f"Wärmeträgerflüssigkeit ({point}).",
            f"Note: the lowest fluid temperature ({lowest}) is less than {margin} above the "
            f"freezing point of the heat carrier fluid ({point}).",
        )
    return ""


def _soil_depth_rows(states, sim=None, opt=None):
    """``(depth [m], rows)``: the depth the report's effective soil values are averaged down
    to and the rows naming it.  An optimization reported: both depths of its run (the
    optimization's and the final check's at the optimized length; the values of the final
    check are shown), a simulation: its borehole length, before a run: the depth the plant's
    calculation would use (``gui_adapter.soil_averaging_depth``).  A system of a joint run
    has its own depths."""
    meta = getattr(opt, "metadata", None) or {}
    # pylint: disable-next=protected-access
    averaging = gui_adapter._plant_soil_averaging(meta.get("soil_averaging"), meta.get("index"))
    name = T("Mittelungstiefe", "Averaging depth")
    if averaging:
        used, final = averaging["optimization"], averaging["final"]
        return float(final["depth"]), [
            (T("Mittelungstiefe in der Optimierung", "Averaging depth in the optimization"),
             _de(used["depth"], None, "m")),
            (
                T("Mittelungstiefe der Endkontrolle (optimierte Länge)",
                  "Averaging depth of the final check (optimized length)"),
                _de(final["depth"], None, "m"),
            ),
            (
                T("Wärmeleitfähigkeit λ in der Optimierung",
                  "Thermal conductivity λ in the optimization"),
                _de(used["conductivity"], 3, "W/(m·K)"),
            ),
        ]
    average = (getattr(sim, "metadata", None) or {}).get("soil_average") if opt is None else None
    if average and average.get("depth") is not None:
        return float(average["depth"]), [
            (name, f"{_de(average['depth'], None, 'm')} {T('(Sondenlänge)', '(BHE length)')}")
        ]
    optimized = opt is not None or ((states or {}).get("options") or {}).get("optimierung")
    if optimized:
        depth, source = gui_adapter.optimization_soil_depth(states)
        if source == "reference":
            how = T("Referenztiefe", "reference depth")
        else:
            how = T("Startlänge der Optimierung", "initial length of the optimization")
    else:
        depth, how = gui_adapter.simulation_soil_depth(states), T("Sondenlänge", "BHE length")
    return float(depth), [(name, f"{_de(depth, None, 'm')} ({how})")]


def _operation(sim):
    """``(start, years)``: the year the system starts on the project's timeline and its
    operating years; a system of a joint run has its own (its series has no values outside
    them), a run of its own ``(0, sim.years)``."""
    meta = getattr(sim, "metadata", None) or {}
    try:
        start = int(meta.get("start_year") or 0)
        years = int(meta.get("operate_years") or sim.years)
    except (TypeError, ValueError):
        return 0, int(sim.years)
    return start, years


def _duration_rows(sim) -> list:
    """The rows of the simulated period: a system of a joint run that operates for fewer
    years than the joint run also its own years on the timeline."""
    start, years = _operation(sim)
    name = T("Simulationsdauer", "Simulation period")
    if (start, years) == (0, int(sim.years)):
        return [(name, T(f"{sim.years} Jahre", f"{sim.years} years"))]
    return [
        (name, T(f"{sim.years} Jahre (gemeinsame Simulation)",
                 f"{sim.years} years (joint simulation)")),
        (
            T("Betriebszeitraum der Anlage", "Operating period of the system"),
            T(f"{years} Jahre, Jahr {start}–{start + years} der Zeitleiste",
              f"{years} years, year {start}–{start + years} of the timeline"),
        ),
    ]


def _local_time(iso_utc):
    """An ISO time (UTC) of a run as local time in the report's language ("dd.mm.yyyy
    HH:MM" / "yyyy-mm-dd HH:MM"; None when not known)."""
    if not iso_utc:
        return None
    try:
        moment = _dt.datetime.fromisoformat(str(iso_utc))
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=_dt.timezone.utc)
    return report_lang.datetime_text(moment.astimezone())


def _dhw_text(demand, years=None) -> str:
    """The domestic hot water of the demand window in the report's language: the annual
    total (``gui_adapter.dhw_load``) or a column of the load file (its year 1 read for the
    operating ``years`` as the run reads it, ``gui_adapter._dhw_file_mwh``); "ungültig" /
    "not valid" only when the run refuses the inputs (``gui_adapter.dhw_problem``)."""
    if not gui_adapter.dhw_on(demand):
        return T("nicht berücksichtigt", "not considered")
    from_file = demand_model.dhw_source_of(demand) == "profile"
    if gui_adapter.dhw_problem(demand):
        if from_file:
            return T("eingeschaltet (aus der Lastdatei), Angaben ungültig (Warmwasserwerte und "
                     "COP prüfen)",
                     "on (from the load file), inputs not valid (check the hot water values "
                     "and the COP)")
        return T("eingeschaltet, Angaben ungültig (Jahresmenge und COP prüfen)",
                 "on, inputs not valid (check the annual amount and the COP)")
    if from_file:
        cop = _f(demand.get("dhw_cop"))
        # pylint: disable-next=protected-access
        building = gui_adapter._dhw_file_mwh(demand, years)
        total, factor = _de(building, 1, "MWh/a"), _de(cop)
        ground = _de(building * (1.0 - 1.0 / cop), 1, "MWh/a")
        return T(
            f"aus der Lastdatei, {total} im Jahr 1, COP {factor}, Entzug {ground} (je Zeitschritt)",
            f"from the load file, {total} in year 1, COP {factor}, extraction {ground} "
            "(per time step)",
        )
    load = gui_adapter.dhw_load(demand)
    total, factor = _de(load.total_mwh, None, "MWh/a"), _de(load.cop)
    ground = _de(load.ground_mwh, 1, "MWh/a")
    return T(
        f"{total}, COP {factor}, Entzug {ground} (konstant über das Jahr)",
        f"{total}, COP {factor}, extraction {ground} (constant over the year)",
    )


def _flow_text(ews) -> str:
    """The flow rate as entered in the borehole window (heat carrier) in the report's
    language: a fixed spread with both spreads (a blank cooling spread is the heating one)
    and, chosen there, the variable flow with its minimum
    (``gui_adapter.flow_control_from_state``)."""
    thermo = (ews or {}).get("thermo") or {}
    option = str(thermo.get("flow_option") or "pro_sonde")
    volume = str(thermo.get("volumenstrom") or "").strip()
    spread = str(thermo.get("spreizung") or "").strip()
    if option == "fest_spreizung" and spread:
        fc = gui_adapter.flow_control_from_state({"ews": ews})
        if fc is None:  # not a positive number: as entered
            entered = _entered_de(spread)
            return T(f"feste Spreizung {entered} K bei Spitzenlast",
                     f"fixed temperature spread {entered} K at peak load")
        heat, cool = _de(fc.spread_heat_k), _de(fc.spread_cool_k)
        if fc.variable:
            share = _de(fc.min_fraction * 100)
            return T(
                f"variabler Volumenstrom bei fester Spreizung (Heizen {heat} K, Kühlen {cool} K, "
                f"mind. {share} % des Auslegungsvolumenstroms)",
                f"variable flow rate at a fixed temperature spread (heating {heat} K, cooling "
                f"{cool} K, at least {share} % of the design flow rate)",
            )
        return T(
            f"feste Spreizung Heizen {heat} K / Kühlen {cool} K bei Spitzenlast "
            "(ein konstanter Volumenstrom)",
            f"fixed temperature spread heating {heat} K / cooling {cool} K at peak load "
            "(one constant flow rate)",
        )
    if option != "fest_spreizung" and volume:
        entered = _entered_de(volume)
        if option == "pro_anlage":
            return T(f"{entered} m³/h für das Sondenfeld", f"{entered} m³/h for the BHE field")
        return T(f"{entered} m³/h je Sonde", f"{entered} m³/h per BHE")
    return T("nicht angegeben (Vorlagewert)", "not given (template value)")


# --- the flow of a result (the soil and flow batch) -------------------------------------
# why a variable flow was not used (metadata["flow"]["reason"]), German and English
_FLOW_NOT_APPLIED = {
    "profile": "das Lastprofil hat keine Stundenwerte",
    "step": "der Zeitschritt ist größer als 1 h",
    "convention": "die gemeinsame Berechnung verwendet die frühere Volumenstrom-Konvention",
}
_FLOW_NOT_APPLIED_EN = {
    "profile": "the load profile has no hourly values",
    "step": "the time step is longer than 1 h",
    "convention": "the joint calculation uses the earlier flow rate convention",
}


def _flow_rows(sim) -> list:
    """The results' rows of a variable flow (``metadata["flow"]``): the flow per borehole
    and the share of the hours the pump is off, the inlet's min / max over the hours the
    pump runs; a variable flow that was not used: the constant flow and why.  [] for a
    constant flow or an older result."""
    info = gui_adapter.result_flow_info(sim)
    if not info:
        return []
    mode = info.get("mode")
    name = T("Volumenstrom", "Flow rate")
    if mode == "variable_not_applied":
        why = T(_FLOW_NOT_APPLIED, _FLOW_NOT_APPLIED_EN).get(info.get("reason"), "")
        design = _f(info.get("design_kg_s"))
        text = T("konstanter Auslegungsvolumenstrom", "constant design flow rate") + (
            "" if design is None else f" {_de(design, 3, 'kg/s')}"
        )
        if why:
            text += T(f" (variabel gewählt, aber {why})", f" (variable chosen, but {why})")
        return [(name, text)]
    per, fraction = _f(info.get("per_borehole_kg_s")), _f(info.get("min_fraction"))
    heat = _f(info.get("spread_heat_k"))
    if mode != "variable" or per is None or fraction is None or heat is None:
        return []
    cool = _f(info.get("spread_cool_k"), heat)
    on = _f(info.get("pump_on_share"), 1.0)
    heat_k, cool_k = _de(heat), _de(cool)
    low_kg, high_kg, off = _de(fraction * per, 3), _de(per, 3), _de((1.0 - on) * 100, 0)
    rows = [
        (
            name,
            T(
                f"variabel bei fester Spreizung (Heizen {heat_k} K, Kühlen {cool_k} K), "
                f"{low_kg} bis {high_kg} kg/s je Sonde; Pumpe aus in "
                f"{off} % der Stunden (nicht gegen die Grenzwerte geprüft)",
                f"variable at a fixed temperature spread (heating {heat_k} K, cooling {cool_k} K),"
                f" {low_kg} to {high_kg} kg/s per BHE; pump off in {off} % of the hours (not "
                "checked against the limits)",
            ),
        )
    ]
    try:
        low, high = float(sim.min_inlet_series), float(sim.max_inlet_series)
    except (AttributeError, TypeError, ValueError):
        low = high = float("nan")
    if np.isfinite(low) and np.isfinite(high):
        rows.append((T("Eintritt min./max. (Pumpe in Betrieb)", "Inlet min./max. (pump running)"),
                     f"{_de(low, 2)} / {_de(high, 2)} °C"))
    return rows


def _laminar_text(result) -> str:
    """The report's warning of laminar flow in the borehole pipes (Re per pipe < 2300; a
    variable flow: in some of the hours the pump runs), in the report's language; ""
    otherwise (``flow_control.laminar_note`` decides)."""
    from backend.services.flow_control import laminar_note

    info = gui_adapter.result_flow_info(result)
    if not laminar_note(info):
        return ""
    re_design = _de(_f(info.get("re_design"), 0.0), 0)
    if info.get("mode") == "variable":
        share = _de(_f(info.get("laminar_share"), 0.0) * 100, 0)
        below = _de(_f(info.get("laminar_below_kg_s"), 0.0), 3)
        re_min = _de(_f(info.get("re_min"), 0.0), 0)
        return T(
            f"Laminare Strömung in den Sondenrohren in {share} % der Stunden mit "
            f"laufender Pumpe: unter {below} kg/s je "
            "Sonde liegt die Reynolds-Zahl je Rohr unter 2300 (Re "
            f"{re_design} beim Auslegungsvolumenstrom, "
            f"{re_min} beim Mindestvolumenstrom). Der "
            "Bohrlochwiderstand ist dann der bei laminarer Strömung.",
            f"Laminar flow in the BHE pipes in {share} % of the hours with the pump running: "
            f"below {below} kg/s per BHE the Reynolds number per pipe is below 2300 (Re "
            f"{re_design} at the design flow rate, {re_min} at the minimum flow rate). The "
            "borehole thermal resistance is then the one for laminar flow.",
        )
    per = _de(_f(info.get("per_borehole_kg_s"), 0.0), 3)
    text = T(
        f"Laminare Strömung in den Sondenrohren: Re = {re_design} "
        f"je Rohr bei {per} kg/s je Sonde (turbulent "
        "ab etwa 2300). Der Bohrlochwiderstand ist der bei laminarer Strömung",
        f"Laminar flow in the BHE pipes: Re = {re_design} per pipe at {per} kg/s per BHE "
        "(turbulent from about 2300). The borehole thermal resistance is the one for laminar "
        "flow",
    )
    rb = _f(info.get("rb_design"))
    text += "" if rb is None else f" (Rb = {_de(rb, 3, 'm·K/W')})"
    return text + T(
        "; ein höherer Volumenstrom ergibt turbulente Strömung und einen besseren "
        "Wärmeübergang.",
        "; a higher flow rate gives turbulent flow and a better heat transfer.",
    )


# --- the length correction (the soil and flow batch) --------------------------------------
# what a length correction checked with: (after "für", after "mit"); English: one form
_BASIS_EN = {
    ("soil",): "the ground properties averaged down to the final length",
    ("flow",): "the variable flow rate of the final check",
    ("soil", "flow"): "the ground properties averaged down to the final length and the "
    "variable flow rate of the final check",
}
_BASIS_DE = {
    ("soil",): (
        "die bis zur Endlänge gemittelten Bodenkennwerte",
        "den bis zur Endlänge gemittelten Bodenkennwerten",
    ),
    ("flow",): (
        "den variablen Volumenstrom der Endkontrolle",
        "dem variablen Volumenstrom der Endkontrolle",
    ),
    ("soil", "flow"): (
        "die bis zur Endlänge gemittelten Bodenkennwerte und den variablen Volumenstrom der "
        "Endkontrolle",
        "den bis zur Endlänge gemittelten Bodenkennwerten und dem variablen Volumenstrom der "
        "Endkontrolle",
    ),
}


def _basis_de(basis, dative=False) -> str:
    """The basis of a length correction in the report's language (German ``dative``: after
    "mit")."""
    key = tuple(k for k in ("soil", "flow") if k in (basis or []))
    if report_lang.english():
        return _BASIS_EN.get(key, _BASIS_EN[("soil",)])
    return _BASIS_DE.get(key, _BASIS_DE[("soil",)])[1 if dative else 0]


def _length_correction(opt):
    """``metadata["length_correction"]`` of ``opt`` in the form of a single run's (a system of
    a joint run: its own entry, ``gui_adapter._plant_correction``); None without one."""
    meta = getattr(opt, "metadata", None) or {}
    # pylint: disable-next=protected-access
    return gui_adapter._plant_correction(meta.get("length_correction"), meta.get("index"))


def _length_corrected(correction) -> bool:
    """The length correction moved the optimizer's length."""
    if not correction or correction.get("status") in (None, "kept", "cancelled"):
        return False
    if correction.get("from") is None or correction.get("to") is None:
        return False
    return abs(float(correction["to"]) - float(correction["from"])) > 1e-6


def _len_de(value) -> str:
    """A length of the correction texts ("71", "70,7", "61,12"; without the unit)."""
    return _de(round(float(value), 2))


def _limits_de(violations) -> str:
    """The broken limits in the report's words ("" for none)."""
    if not violations:
        return ""
    return _violations_de(violations)


def _corrected_length_text(opt, correction) -> str:
    """The "Optimale Sondenlänge" after a length correction: the corrected length, from
    which length and with what it was corrected, the optimizer's own length."""
    meta = getattr(opt, "metadata", None) or {}
    rounding = meta.get("length_rounding") or {}
    l_from = _de(round(float(correction["from"]), 2))
    l_to = _de(round(float(correction["to"]), 2))
    basis = _basis_de(correction.get("basis"))
    raw = _f(correction.get("raw"))
    if raw is None:
        raw = _f(rounding.get("raw"))
    if rounding.get("step") and raw is not None:
        optimized = _de(raw, 2)
        return T(
            f"{l_to} m (Längenkorrektur von {l_from} m für {basis}; Optimierung "
            f"{optimized} m, aufgerundet {l_from} m)",
            f"{l_to} m (length correction from {l_from} m for {basis}; optimization "
            f"{optimized} m, rounded up {l_from} m)",
        )
    return T(f"{l_to} m (Längenkorrektur von {l_from} m für {basis})",
             f"{l_to} m (length correction from {l_from} m for {basis})")


def _joint_limits_de(joint) -> str:
    """The joint limits a joint run's correction broke, in the report's language ("" when
    not known)."""
    parts = []
    hull, limit = _f((joint or {}).get("hull_dt")), _f((joint or {}).get("limit"))
    if hull is not None and limit is not None and hull > limit:
        hull_k, limit_k = _de(hull, 2), _de(limit)
        parts.append(T(
            f"den Grenzwert auf der Hülle aller Flächen (ΔT {hull_k} K > {limit_k} K)",
            f"the limit on the hull of all areas (ΔT {hull_k} K > {limit_k} K)",
        ))
    names = [str(n) for n in (joint or {}).get("systems") or []]
    if names:
        listed = ", ".join(names)
        parts.append(T(f"die Fluidgrenzwerte von {listed}", f"the fluid limits of {listed}"))
    return T(" und ", " and ").join(parts)


def _optimizer_de(correction, joint=None) -> str:
    """The report's sentence of a correction that lengthened a layout whose optimizer result
    already broke a limit with the optimization's own values (" …", "" otherwise): the
    system's own limits (``correction["optimizer_broken"]``) or, with ``joint`` (a joint
    run's joint limits), the hull (``joint["optimizer_hull_dt"]``) and the fluid limits of
    the simulated BHE systems (``joint["optimizer_broken"]``).  As
    ``final_check.optimizer_sentence``: only when the length grew."""
    from backend.services.optimization_service import LIMIT_TOL_K

    l_from, l_to = _f(correction.get("from")), _f(correction.get("to"))
    if l_from is None or l_to is None or l_to <= l_from + 1e-9:
        return ""
    if joint is not None:
        parts = []
        hull, limit = _f(joint.get("optimizer_hull_dt")), _f(joint.get("limit"))
        if hull is not None and limit is not None and hull - limit > LIMIT_TOL_K:
            hull_k, limit_k = _de(hull, 2), _de(limit)
            parts.append(T(f"Boden-ΔT auf der Hülle aller Flächen {hull_k} K > {limit_k} K",
                           f"ground ΔT on the hull of all areas {hull_k} K > {limit_k} K"))
        if joint.get("optimizer_broken"):
            parts.append(_limits_de(joint["optimizer_broken"]))
        limits = "; ".join(parts)
    else:
        limits = _limits_de(correction.get("optimizer_broken"))
    if not limits:
        return ""
    if correction.get("optimizer_converged") is False:
        return T(
            " Die Optimierung endete ohne Konvergenz bei einer Anordnung, die schon mit den "
            f"eigenen Werten der Optimierung einen Grenzwert verletzt ({limits}).",
            " The optimization ended without convergence at a layout that already breaks a "
            f"limit with the optimization's own values ({limits}).",
        )
    return T(
        " Schon das Ergebnis der Optimierung verletzt mit den eigenen Werten der Optimierung "
        f"einen Grenzwert ({limits}).",
        " The result of the optimization already breaks a limit with the optimization's own "
        f"values ({limits}).",
    )


def _correction_parts(correction) -> list:
    """The report's paragraph on a length correction (HTML; [] when it kept the length)."""
    if not correction:
        return []
    status = correction.get("status")
    basis = _basis_de(correction.get("basis"), dative=True)
    kept_layout = T("die Lage der Sonden ist die der Optimierung.",
                    "the positions of the BHEs are those of the optimization.")
    l_from = _len_de(correction["from"]) if correction.get("from") is not None else "–"
    l_to = _len_de(correction["to"]) if correction.get("to") is not None else "–"
    joint = correction.get("joint") if correction.get("reason") == "joint" else None
    if status == "at_max":
        broken = correction.get("broken_at_to") or correction.get("broken_at_from")
        limits = _limits_de(broken) or _joint_limits_de(joint)
        l_max = _len_de(correction.get("l_max") or correction["to"])
        named = f" ({limits})" if limits else ""
        text = T(
            f"Bis L_max = {l_max} m hält keine Länge alle Grenzwerte ein{named}; angegeben ist "
            f"{l_to} m.",
            f"Up to L_max = {l_max} m no length keeps every limit{named}; {l_to} m is given.",
        )
        return [
            f'<div class="note"><b>{T("Achtung:", "Caution:")}</b> '
            + _esc(text + _optimizer_de(correction, joint=joint))
            + "</div>"
        ]
    if status == "lengthened" and joint:
        what = _joint_limits_de(joint) or T("einen gemeinsamen Grenzwert", "a joint limit")
        percent = _de(_f(joint.get("percent"), 0.0), 1)
        text = T(
            f"Längenkorrektur: Mit {basis} verletzt die gemeinsame Anordnung bei den Längen der "
            f"Optimierung {what}. Alle optimierten EWS-Anlagen wurden um {percent} % "
            f"verlängert, diese von {l_from} m auf {l_to} m; {kept_layout}",
            f"Length correction: with {basis}, the joint layout at the lengths of the "
            f"optimization breaks {what}. Every optimized BHE system was lengthened by "
            f"{percent} %, this one from {l_from} m to {l_to} m; {kept_layout}",
        ) + _optimizer_de(correction, joint=joint)
    elif status == "lengthened":
        limits = _limits_de(correction.get("broken_at_from"))
        named = f" ({limits})" if limits else ""
        step = _f(correction.get("step"))
        whole = step is not None and step >= 1.0 and float(step).is_integer()
        text = T(
            f"Längenkorrektur: Bei {l_from} m verletzt die Anordnung mit {basis} einen "
            f"Grenzwert{named}. {l_to} m ist die kürzeste "
            f"{'ganze ' if whole else ''}Länge, die alle Grenzwerte einhält; {kept_layout}",
            f"Length correction: at {l_from} m the layout breaks a limit with {basis}{named}. "
            f"{l_to} m is the shortest {'whole-metre ' if whole else ''}length that keeps every "
            f"limit; {kept_layout}",
        )
        lam_from, lam_to = _f(correction.get("lambda_from")), _f(correction.get("lambda_to"))
        soil = "soil" in (correction.get("basis") or [])
        if soil and lam_from is not None and lam_to is not None:
            low, high = _de(lam_from, 3), _de(lam_to, 3)
            text += T(
                f" Bodenkennwerte bis {l_from} m gemittelt: λ = {low} W/(m·K); bis "
                f"{l_to} m: λ = {high} W/(m·K).",
                f" Ground properties averaged down to {l_from} m: λ = {low} W/(m·K); down to "
                f"{l_to} m: λ = {high} W/(m·K).",
            )
        text += _optimizer_de(correction)
    elif status == "shortened":
        below = correction.get("below")
        if below is None:
            gone = ""
        else:
            gone = T(f" (bei {_len_de(below)} m nicht mehr)", f" (no longer at {_len_de(below)} m)")
        text = T(
            f"Längenkorrektur: Mit {basis} hält die Anordnung alle Grenzwerte schon bei "
            f"{l_to} m ein{gone}; {kept_layout}",
            f"Length correction: with {basis} the layout keeps every limit already at "
            f"{l_to} m{gone}; {kept_layout}",
        )
    elif status == "max_evals":
        text = T(
            f"Längenkorrektur: nach der Höchstzahl an Prüfungen beendet; {l_to} m ist die "
            f"kürzeste gefundene Länge, die mit {basis} alle Grenzwerte einhält.",
            f"Length correction: ended after the maximum number of checks; {l_to} m is the "
            f"shortest length found that keeps every limit with {basis}.",
        ) + _optimizer_de(correction)
    elif status == "cancelled":
        text = T(
            f"Die Längenkorrektur wurde abgebrochen: Die Länge ist die der Optimierung "
            f"({l_from} m), nicht mit {basis} geprüft.",
            f"The length correction was cancelled: the length is the optimization's "
            f"({l_from} m), not checked with {basis}.",
        )
    else:
        return []
    return [f'<p class="muted">{_esc(text)}</p>']


def _final_check_note(opt, sim) -> str:
    """The report's note of a limit only the final check broke (``final_check_warning``):
    with the soil averaged down to the final length (a result without a length
    correction, e.g. stored before the soil and flow batch), else with the variable flow."""
    from backend.services.final_check import averaging_changed

    meta = getattr(opt, "metadata", None) or {}
    # pylint: disable-next=protected-access
    averaging = gui_adapter._plant_soil_averaging(meta.get("soil_averaging"), meta.get("index"))
    flow = gui_adapter.result_flow_info(sim) or gui_adapter.result_flow_info(opt) or {}
    variable = flow.get("mode") == "variable"
    soil = meta.get("length_correction") is None and averaging_changed(averaging)
    if variable and not soil:
        return T(
            "Mit dem variablen Volumenstrom verletzt die Anordnung in der Endkontrolle einen "
            "Grenzwert, den die Optimierung mit dem konstanten Auslegungsvolumenstrom "
            "eingehalten hat.",
            "With the variable flow rate the layout breaks a limit in the final check that the "
            "optimization kept with the constant design flow rate.",
        )
    text = T(
        "Mit den bis zur optimierten Länge gemittelten Bodenkennwerten verletzt die Anordnung "
        "in der Endkontrolle einen Grenzwert, den die Optimierung eingehalten hat. Die "
        "optimierte Länge als Referenztiefe eintragen und erneut optimieren.",
        "With the ground properties averaged down to the optimized length the layout breaks a "
        "limit in the final check that the optimization kept. Enter the optimized length as "
        "the reference depth and optimize again.",
    )
    if variable:
        text += T(
            " Die Endkontrolle verwendet außerdem den variablen Volumenstrom (die Optimierung "
            "den konstanten Auslegungsvolumenstrom).",
            " The final check also uses the variable flow rate (the optimization the constant "
            "design flow rate).",
        )
    return text


# --- the soil of a joint run (the soil and flow batch) -----------------------------------
def _layer_gradients(sub) -> str:
    """The temperature gradients qGEO / λ of the layers from the top down ("38.2 / 28.3 /
    19.1"), as the calculation uses them (``geothermal_profile``); "" with one λ or no
    heat flow (one gradient)."""
    # pylint: disable-next=protected-access
    rows = gui_adapter._geothermal_rows(sub)
    return gui_adapter.layer_gradients_text(rows) if rows else ""


def _coupling_text(states, run, index, project=None) -> str:
    """The row "Kopplung mit anderen EWS-Anlagen" of a system of a joint run with a layered
    ground: between two BHE systems the layers are averaged down to the shallower depth
    (each system's own depth: its result's ``soil_average``).  "" for a run of one system,
    a ground of one soil or a result stored before the soil and flow batch.  ``project``:
    for the systems' own names (batch P1, V-18)."""
    from backend.models.soil_profile import is_homogeneous

    plants = (run or {}).get("plants") or {}
    if len(plants) < 2:
        return ""
    profile = gui_adapter.soil_profile_of(states)
    if not profile or is_homogeneous(profile):
        return ""

    def depth_of(entry):
        average = (getattr((entry or {}).get("sim"), "metadata", None) or {}).get(
            "soil_average"
        ) or {}
        return _f(average.get("depth"))

    by_index = {int(k): e for k, e in plants.items()}
    try:
        own = depth_of(by_index.get(int(index)))
    except (TypeError, ValueError):
        return ""
    if own is None:
        return ""
    pairs = []
    for other, entry in sorted(by_index.items()):
        depth = depth_of(entry)
        if other == int(index) or depth is None:
            continue
        # the system's own name, else its name by number in the report's language
        pairs.append((min(own, depth), report_lang.system_name(other, project)))
    if not pairs:
        return ""
    if len({d for d, _n in pairs}) == 1:
        depth = _de(pairs[0][0], None, "m")
        return T(f"Schichten gemittelt bis {depth} (flachere EWS-Anlage)",
                 f"Layers averaged down to {depth} (shallower BHE system)")
    listed = ", ".join(f"{_de(d, None, 'm')} {T('(mit', '(with')} {n})" for d, n in pairs)
    return T("Schichten gemittelt bis ", "Layers averaged down to ") + listed


def _ground_load(states, years):
    """``(values [W], hours per value)``: the plant's load profile as the run uses it
    (``gui_adapter.demand_from_state``: a building load converted with COP / EER, the
    domestic hot water added, 29 February dropped, a repeated last year); None when the
    run would refuse it."""
    try:
        values, _note = gui_adapter.demand_from_state(states, years)
    except ValueError:
        return None
    values = np.asarray(values, dtype=float).ravel()
    if not values.size:
        return None
    return values, _profile_hours(values, years)


def _profile_points_text(demand, raw, years) -> str:
    """The "Stützstellen" row: the stored values, without 29 February, a repeated last year."""
    hours = _profile_hours(raw, years)
    kinds = T({24: "Tageswerte", 730: "Monatswerte"}, {24: "daily values", 730: "monthly values"})
    kind = kinds.get(hours, T("Stundenwerte", "hourly values"))
    text = f"{raw.size} {kind}"
    partial = None
    if gui_adapter.repeat_last_year_on(demand):
        partial = timestep.partial_years(raw.size, years)
    if partial is not None:
        first, last = int(partial[1]) + 1, int(years)
        text += T(f", letztes Jahr wiederholt für Jahre {first}–{last}",
                  f", last year repeated for years {first}–{last}")
    else:
        v, dropped = _run_profile(raw, years)
        if dropped:
            text += T(f" (ohne 29. Februar: {v.size})", f" (without 29 February: {v.size})")
    return text


def _pipe_text(ews) -> str | None:
    """The pipe distance with its definition in the report's language ("70 mm
    (Mittelpunktabstand benachbarter Rohre)", :func:`gui.core.pipe_spacing.describe`); None
    when blank."""
    from gui.core import pipe_spacing

    ews = ews or {}
    bhe_type = gui_adapter.bhe_type_from_name(ews.get("ews_type_name"))
    value = (ews.get("ews") or {}).get("Mittenabstand U-Rohr")
    return pipe_spacing.describe(value, pipe_spacing.definition_of(ews, bhe_type),
                                 lang=report_lang.code())


def _demand_summary_rows(demand, years) -> list:
    """The rows "Kühlung", "COP/JAZ" and "Erdlast (Jahr 1)" of a demand
    (:func:`gui.core.demand_model.summary`) in the report's language and decimal sign."""
    from gui.core import demand_model

    try:
        summary = demand_model.summary(demand, years)
    except Exception:  # an unreadable demand: the rows above say what is entered
        return []

    def de(value, digits=1):
        return f"{float(value):.{digits}f}".replace(".", report_lang.decimal())

    rows = []
    if summary.kind == demand_model.KIND_BUILDING:
        cooling = demand_model.cooling_text(demand, lang=report_lang.code()) or None
        rows.append((T("Kühlung", "Cooling"), cooling))
        if summary.cop_monthly:
            low, high = de(min(summary.cop_monthly), 2), de(max(summary.cop_monthly), 2)
            rows.append((T("COP/JAZ", "COP/SPF"), T(f"monatlich {low}–{high}",
                                                    f"monthly {low}–{high}")))
        elif summary.cop is not None:
            rows.append((T("COP/JAZ", "COP/SPF"),
                         f"{summary.cop:g}".replace(".", report_lang.decimal())))
    if summary.annual.get("extraction") is not None:
        extraction, injection = de(summary.annual["extraction"]), de(summary.annual["injection"])
        rows.append((
            T("Erdlast (Jahr 1)", "Ground load (year 1)"),
            T(f"Wärmeentzug {extraction} MWh, Wärmeeintrag {injection} MWh",
              f"heat extraction {extraction} MWh, heat injection {injection} MWh"),
        ))
    return rows


def _input_overview(st, array_index, years, limits, depth) -> list:
    """The rows of the input summary: the main inputs of the plant in one table.
    ``depth``: the depth its effective soil values are averaged down to."""
    cfg = st.get("config", {}) or {}
    ews = st.get("ews", {}) or {}
    sub = st.get("subsurface", {}) or {}
    dem = st.get("demand", {}) or {}
    opts = st.get("options") or {}
    if opts.get("optimierung"):
        goal = (st.get("optimization") or {}).get("goal")
        calculation = T("Optimierung", "Optimization")
        if goal:
            calculation += f" ({report_lang.goal_text(goal)})"
    else:
        # an active system without a choice is simulated (batch P1, decision 8)
        simulated = opts.get("simulation") or opts.get("aktiv")
        calculation = T("Simulation", "Simulation") if simulated else None
    nb = gui_adapter.configured_borehole_count(st, array_index)
    length = _f(cfg.get("depth"))
    diameter = str((ews.get("ews") or {}).get("Bohrlochdurchmesser") or "").strip()
    rows = [
        (T("Berechnung", "Calculation"), calculation),
        (T("Betrachtungszeitraum", "Period considered"),
         T(f"{int(years)} Jahre", f"{int(years)} years") if years else None),
        (T("Anzahl Erdwärmesonden", "Number of BHEs"), nb or None),
        (T("Sondentiefe", "BHE depth"), None if length is None else _de(length, None, "m")),
        (T("Sondentyp", "BHE type"), ews.get("ews_type_name") or None),
        (T("Bohrlochdurchmesser", "Borehole diameter"),
         f"{_entered_de(diameter)} mm" if diameter else None),
        (T("Rohrabstand", "Pipe distance"), _pipe_text(ews)),
        (T("Hinterfüllmaterial", "Grout"), ews.get("grout_name") or None),
        (T("Wärmeträgerflüssigkeit", "Heat carrier fluid"), ews.get("fluid_name") or None),
        (T("Volumenstrom", "Flow rate"), _flow_text(ews) if ews else None),
    ]
    layers = gui_adapter.resolve_layers(sub.get("layers") or [])
    if layers:
        bottom = _de(layers[-1].bottom, None, "m")
        rows.append((T("Untergrund", "Ground"),
                     T(f"{len(layers)} Schichten bis {bottom}",
                       f"{len(layers)} layers down to {bottom}")))
    eff = gui_adapter.effective_soil_properties(sub.get("layers") or [], max_depth=depth)
    if eff:
        value, down = _de(eff[0], 3, "W/(m·K)"), _de(depth, None, "m")
        rows.append((T("Effektive Wärmeleitfähigkeit λ", "Effective thermal conductivity λ"),
                     T(f"{value} (bis {down})", f"{value} (down to {down})")))
    t0 = _f(sub.get("t0"))
    rows.append((T("Ungestörte Bodentemperatur T0", "Undisturbed ground temperature T0"),
                 None if t0 is None else _de(t0, None, "°C")))
    if sub:
        if sub.get("gw_enabled"):
            flow = T("berücksichtigt", "considered")
        else:
            flow = T("nicht berücksichtigt", "not considered")
        rows.append((T("Grundwasserströmung", "Groundwater flow"), flow))
    if dem:
        if dem.get("source") == "ground":
            source = T("Erdlast", "Ground load")
        else:
            source = T("Gebäudelast", "Building load")
        rows += [
            (T("Lastquelle", "Load source"), source),
            (
                T("Wärmebedarf gesamt", "Total heat demand"),
                None if not dem.get("total_heating")
                else f"{_entered_de(dem['total_heating'])} MWh/a",
            ),
            (
                T("Kältebedarf gesamt", "Total cooling demand"),
                None if not dem.get("total_cooling")
                else f"{_entered_de(dem['total_cooling'])} MWh/a",
            ),
            (T("Trinkwarmwasser", "Domestic hot water"), _dhw_text(dem, years)),
        ]
        rows += _demand_summary_rows(dem, years)
    t_lo, t_hi, dt = limits.get("t_min"), limits.get("t_max"), limits.get("dt_max")
    unchecked = T("nicht geprüft", "not checked")
    rows += [
        (
            # batch P1 (OW-01): where the limits apply (the run's, else the plant's choice)
            report_lang.fluid_label(limits.get("fluid_reference"), "permitted"),
            unchecked if t_lo is None or t_hi is None else f"{_de(t_lo)} … {_de(t_hi)} °C",
        ),
        (T("Max. ΔT an der Grundstücksgrenze", "Max. ΔT at the property boundary"),
         unchecked if dt is None else _de(dt, None, "K")),
    ]
    return rows


def _photo_figure(entry, caption) -> str:
    """One photo or plan of the photo documentation with its caption."""
    cap = f'<div class="cap">{_esc(caption)}</div>' if caption else ""
    return f'<figure class="photo"><img src="{photos.data_uri(entry)}" alt=""/>{cap}</figure>'


def _photo_parts(project, systems=None) -> list:
    """The photo documentation: the photos and plans of each system (``systems``: the
    numbers of the BHE systems reported; None: every system) under its name ("EWS-Anlage
    n" / "BHE system n", a heading below the annex's "Anlage n: …") with their captions,
    numbered through ([] when no such system has any)."""
    wanted = None
    if systems is not None:
        wanted = set()
        for system in systems:
            try:
                wanted.add(int(system))
            except (TypeError, ValueError):
                continue
    parts, number = [], 0
    for system in photos.systems_with_photos(project):
        if wanted is not None:
            try:
                if int(system) not in wanted:
                    continue
            except (TypeError, ValueError):
                continue
        parts.append(
            f'<h4 class="keep-next">{_esc(report_lang.system_name(system, project))}</h4>'
        )
        for entry in photos.photos_of(project, system):
            number += 1
            caption = str(entry.get("caption") or "").strip()
            label = T(f"Bild {number}", f"Photo {number}") + (f": {caption}" if caption else "")
            parts.append(_photo_figure(entry, label))
    return parts


def build_html(
    project,
    array_states,
    last_result=None,
    template=None,
    array_index=1,
    array_name="EWS-Anlage 1",
    years=None,
    sections=None,
):
    """Render the report as a self-contained HTML string (compatibility wrapper of
    :func:`gui.core.report_document.build_html`).

    ``template``: a name of the earlier templates; one containing "Kurz" writes the
    "Kurzbericht", every other the "Bericht", with the document's default parts.
    ``sections`` is ignored.  The report details and the recommended variant are those
    stored in the project.  ``years``: the system's operating years the load profile is
    read for (as in the run; None: not known, the profile's length decides).
    """
    del sections  # the section picker of earlier versions: replaced by the outline
    from gui.core import report_details, report_document

    document = "kurzbericht" if "kurz" in str(template or "").lower() else "bericht"
    return report_document.build_html(
        project,
        array_states,
        last_result,
        document=document,
        details=report_details.details_of(project),
        array_index=array_index,
        array_name=array_name,
        years=years,
    )


def write_html(path, html_text):
    """Write the report HTML to a file and return that path."""
    with open(path, "w", encoding="utf-8") as f:
        f.write(html_text)
    return path


def docx_available() -> bool:
    """Return whether python-docx can be imported."""
    try:
        import docx  # noqa: F401

        return True
    except ImportError:
        return False


def write_docx(
    path,
    project,
    array_states,
    last_result=None,
    template=None,
    array_index=1,
    array_name="EWS-Anlage 1",
    years=None,
    sections=None,
    *,
    html_text=None,
):
    """Write the report as a Word document (python-docx) to ``path`` and return ``path``:
    ``html_text`` (None: the report :func:`build_html` writes with these arguments) rendered
    by :func:`gui.core.report_docx.write_docx`, the same content as the PDF and the HTML
    (headings, tables with their fitted widths, charts and photos, captions, the note and
    validity boxes, the running footer with page numbers)."""
    from gui.core import report_docx  # deferred: python-docx only for a DOCX

    text = html_text
    if text is None:
        text = build_html(
            project,
            array_states,
            last_result,
            template,
            array_index,
            array_name,
            years=years,
            sections=sections,
        )
    return report_docx.write_docx(path, text)
