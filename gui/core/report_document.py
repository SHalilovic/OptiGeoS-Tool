# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The two report documents of batch T2: "Bericht" and "Kurzbericht" from one data basis.

:func:`build_html` collects the facts once (:func:`gui.core.report_facts.collect_report`)
and writes either document as a self-contained HTML string (charts as embedded PNGs, the
CSS of ``report.css``), following the project partner's outlines (:mod:`gui.core.report_outline`): the
Bericht answers "how was this result reached?" (11 chapters and annexes), the
Kurzbericht "what is the result and can we plan with it?" (5 blocks and the release).
Both state the result first.

What the tool cannot know comes from the report details (:mod:`gui.core.report_details`);
an empty text is a marked gap "[Angaben ergänzen: …]" while the status is "draft" or
"checked".  Chapters, tables and figures are numbered in the order they are written; an
unticked optional chapter is left out and the rest renumbered.

Batch T3:

- **Language.**  The document is written in the report's language (``language``: "de" /
  "en"; :mod:`gui.core.report_lang`): every text, the chart labels included, is a pair
  ``T("Deutsch", "English")``; numbers, dates and months follow it.  The German texts are
  those of before.  Run notes stored language-neutral are shown in the report's language
  (``report_lang.note``); a note stored as text stays as it is, and the protocol then says
  so in one line.
- **BHE systems.**  ``systems`` (:class:`gui.core.report_facts.ReportSystem` s) are the
  systems reported in full; the other systems of a joint run are named as neighbouring
  systems with their key data (the "BHE systems in the project" table, the summary, the
  variants chapter, the preconditions and the site plans, grey).  With one system the
  layout is that of before; with k ≥ 2 key–value tables get one value column per system,
  row tables a group row per system (``tr.group > th[colspan]``), chapters 4 and 9 an
  ``<h3>`` per system, the validity box a paragraph per system (``p.vsys``), the site
  plans and the ground temperature map are combined, and the Kurzbericht's outlet chart
  shows every system in its colour.
- **Page.**  The head carries ``<html lang>``, the running footer (``<meta
  name="ogs-footer">``) and the page-number format (``<meta name="ogs-page-format">``)
  for :mod:`gui.core.report_docx`, and the ``@page`` rule of
  :func:`gui.core.report_layout.page_css` with that footer; every table is fitted to the
  page (:func:`gui.core.report_layout.fit_tables`).  The variant table of chapter 8 is
  written with one column per variant (at most four per table, continued after that).
- **Figure cache.**  The charts of a run are kept (:data:`FIGURE_CACHE_SIZE` of them) by
  their part, the language, the run, the recommended variant, the systems, the colours,
  their size and a digest of the data they draw, so a refresh of the report window
  redraws only what changed.
"""

from __future__ import annotations

import base64
import collections
import hashlib
import html
import logging

import matplotlib.pyplot as plt
import numpy as np

from gui.core import demand_model, monthly_table, plots, report_details, report_facts
from gui.core import report_builder as rb
from gui.core import report_lang, report_layout, report_outline
from gui.core.report_facts import de
from gui.core.report_lang import T

_log = logging.getLogger(__name__)

#: shown instead of the overview map when no map tile could be loaded (German; English:
#: :data:`OVERVIEW_MISSING_EN`)
OVERVIEW_MISSING = "Übersichtskarte nicht verfügbar (keine Internetverbindung)"
OVERVIEW_MISSING_EN = "Overview map not available (no internet connection)"
#: the overview map shows at least this much ground around the field [m]
OVERVIEW_MIN_M = 400.0
#: at most this many variant layouts side by side (b8_geometry)
GEOMETRY_MAX = 4
#: the width of the cross section on paper [mm]
SECTION_WIDTH_MM = 55.0
#: the charts kept between two builds (PNG and width, a few hundred KB each)
FIGURE_CACHE_SIZE = 48
#: the project name in the running footer is cut to this many characters
FOOTER_NAME_MAX = 60

_FIGURE_CACHE = collections.OrderedDict()


class _Raw(str):
    """A table cell that is HTML already (not escaped)."""


def _esc(value) -> str:
    return html.escape("" if value is None else str(value))


def _attr(value) -> str:
    """``value`` escaped for an HTML attribute (quotes too)."""
    return html.escape("" if value is None else str(value), quote=True)


def _cell(value) -> str:
    if isinstance(value, _Raw):
        return str(value)
    if value is None or (isinstance(value, str) and not value.strip()):
        return "–"
    return _esc(value)


def _empty(value) -> bool:
    return value is None or (isinstance(value, str) and value.strip() in ("", "–"))


def _status_html(ok) -> _Raw:
    """The status of a criterion (as the report shows it everywhere)."""
    return _Raw(rb._status(ok))  # pylint: disable=protected-access


def _verdict_html(result) -> _Raw:
    cls = {True: "pass", False: "fail"}.get(result["overall"], "na")
    return _Raw(f'<span class="{cls}">{_esc(result["verdict"])}</span>')


def _user_html(text) -> str:
    """A text of the report details as entered: paragraphs at blank lines, line breaks
    kept (HTML; "" for an empty text)."""
    text = str(text or "").strip()
    if not text:
        return ""
    blocks = [block.strip() for block in text.replace("\r\n", "\n").split("\n\n") if block.strip()]
    return "".join("<p>" + _esc(block).replace("\n", "<br/>") + "</p>" for block in blocks)


def _first_sentence(text) -> str:
    text = " ".join(str(text or "").split())
    for end in (". ", "! ", "? "):
        if end in text:
            return text[: text.index(end) + 1]
    return text


def _ul(items, cls=None) -> str:
    if not items:
        return ""
    attr = f' class="{cls}"' if cls else ""
    return f"<ul{attr}>" + "".join(f"<li>{_esc(item)}</li>" for item in items) + "</ul>"


def _names(names) -> str:
    """Names as a list: "A, B und C" / "A, B and C"."""
    names = [str(name) for name in names if name]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + T(" und ", " and ") + names[-1]


def _feed(digest, value):
    if isinstance(value, np.ndarray):
        digest.update(str((value.dtype.str, value.shape)).encode())
        digest.update(np.ascontiguousarray(value).tobytes())
    elif isinstance(value, (list, tuple)):
        digest.update(b"[")
        for item in value:
            _feed(digest, item)
        digest.update(b"]")
    elif isinstance(value, dict):
        digest.update(b"{")
        for key in sorted(value, key=str):
            _feed(digest, str(key))
            _feed(digest, value[key])
        digest.update(b"}")
    else:
        digest.update(repr(value).encode("utf-8", "replace"))
        digest.update(b"|")


def _digest(*values) -> str:
    """A digest of the data a chart draws (arrays by their bytes), for the figure cache."""
    digest = hashlib.sha1()
    for value in values:
        _feed(digest, value)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# chart texts (the report's language; German as the app's "ReportBuilder" translation)
# ---------------------------------------------------------------------------
def _site_texts(*, depths=False) -> dict:
    texts = {
        "area": T("Freifläche", "Open area"),
        "boreholes": T("Erdwärmesonden", "Borehole heat exchangers"),
        "pair": T("Kleinster Sondenabstand", "Smallest BHE distance"),
        "edge": T("Kleinster Abstand zur Fläche", "Smallest distance to the area"),
        "north": "N",
        "decimal": report_lang.decimal(),
        "neighbours": T("Nachbaranlagen", "Neighbouring systems"),
    }
    if depths:
        texts["depth_all"] = T("Tiefe jeder Sonde: %1 m", "Depth of every BHE: %1 m")
    return texts


def _month_texts() -> list:
    return [report_lang.month_short(m) for m in range(1, 13)]


# ---------------------------------------------------------------------------
# figures
# ---------------------------------------------------------------------------
def _area_color(f):
    return f.get("color")


def _size_label(name, f) -> str:
    """"EWS-Anlage 2 (8 × 100 m)": a system's name with its size (the name alone when the
    size is not known)."""
    r = f["result"]
    if r["n_bhe"] and r["length"] is not None:
        return f"{name} ({r['n_bhe']} × {de(r['length'])} m)"
    return name


def _site_others(w, *, sizes=False) -> list:
    """The other systems of a site plan of the primary system: the other reported systems
    in their colour with their IDs (named with their size on a plan with depths), the
    neighbouring systems of the joint run grey."""
    others = []
    for name, f in zip(w.names[1:], w.fs[1:]):
        pos = f["positions"]
        if not len(pos["xy"]):
            continue
        others.append(plots.SiteSystem(
            xy=pos["xy"], names=tuple(pos["names"]), rings=tuple(pos["rings"]),
            color=_area_color(f), label=_size_label(name, f) if sizes else name, muted=False,
        ))
    for row in w.neighbours:
        if row["joint"] and row["xy"] is not None and len(row["xy"]):
            others.append(plots.SiteSystem(xy=row["xy"], rings=tuple(row["rings"]), muted=True))
    return others


def _site_key(w, f, others, *extra):
    pos = f["positions"]
    shapes = [(o.xy, o.names, o.rings, o.color, o.label, o.muted) for o in others]
    return (_digest(pos["xy"], pos["names"], pos["rings"], f["result"]["lengths"],
                    _area_color(f), shapes, w.names), *extra)


def _fig_site(w, f, *, size=(5.6, 4.3), compact=False, depths=False, others=None):
    """The site plan of the recommended variant (:func:`plots.draw_site_plan`): the
    primary system with the other systems of the plan (``others``,
    :func:`_site_others`)."""
    pos = f["positions"]
    if not len(pos["xy"]):
        return None
    fig, ax = plt.subplots(figsize=size, layout="constrained")
    lengths = f["result"]["lengths"] if depths and f["result"]["lengths"] else None
    texts = _site_texts(depths=bool(lengths))
    if w.multi:
        # every system is named in the legend; the depths are in the names
        texts["boreholes"] = _size_label(w.names[0], f) if depths else w.names[0]
        texts.pop("depth_all", None)
    plots.draw_site_plan(
        ax,
        pos["xy"],
        pos["names"],
        rings=pos["rings"],
        depths=lengths,
        texts=texts,
        style=plots.REPORT,
        compact=compact,
        color=_area_color(f),
        others=others or None,
        smallest=not w.multi,
    )
    return fig


def _site_figure(w, caption, part, *, size=(5.6, 4.3), compact=False, depths=False):
    """A site plan of the report (combined: every reported system and the neighbouring
    systems of a joint run)."""
    f = w.f
    others = _site_others(w, sizes=depths)
    key = _site_key(w, f, others, size, compact, depths)
    return w.figure(lambda: _fig_site(w, f, size=size, compact=compact, depths=depths,
                                      others=others),
                    caption, part, key=key)


def _fig_overview(f, missing, others=None):
    """The overview map: the field and its area over an OpenStreetMap background (at least
    :data:`OVERVIEW_MIN_M` around the field); None and ``missing[0]`` True when no tile
    could be loaded."""
    from gui.core import basemap

    pos = f["positions"]
    if not len(pos["xy"]):
        return None
    fig, ax = plt.subplots(figsize=(rb._PAGE_WIDTH_IN, 4.0))  # pylint: disable=protected-access
    texts = _site_texts()
    texts.pop("north", None)
    plots.draw_site_plan(
        ax,
        pos["xy"],
        [],
        rings=pos["rings"],
        texts=texts,
        style=plots.REPORT,
        compact=True,
        smallest=False,
        color=_area_color(f),
        others=others or None,
    )
    shapes = [pos["xy"]] + [np.asarray(r, dtype=float).reshape(-1, 2) for r in pos["rings"]]
    for other in others or []:
        shapes.append(np.asarray(other.xy, dtype=float).reshape(-1, 2))
        shapes.extend(np.asarray(r, dtype=float).reshape(-1, 2) for r in other.rings)
    every = np.vstack([s for s in shapes if len(s)])
    centre = (every.min(axis=0) + every.max(axis=0)) / 2.0
    span = float(max(np.max(every.max(axis=0) - every.min(axis=0)) * 1.6, OVERVIEW_MIN_M))
    fig.tight_layout()
    box = ax.get_position()
    width_in = box.width * fig.get_figwidth()
    height_in = box.height * fig.get_figheight()
    aspect = width_in / max(height_in, 1e-6)
    half_w = span / 2.0 if aspect >= 1.0 else span * aspect / 2.0
    half_h = half_w / aspect
    view = (centre[0] - half_w, centre[0] + half_w, centre[1] - half_h, centre[1] + half_h)
    image = basemap.load_blocking(view, pos["georef"], width_in * 110.0, timeout_s=8.0)
    if image is None:
        plt.close(fig)
        missing[0] = True
        return None
    plots.draw_basemap(
        ax, image, T("© OpenStreetMap-Mitwirkende", "© OpenStreetMap contributors"),
        style=plots.REPORT,
    )
    ax.set_xlim(view[0], view[1])
    ax.set_ylim(view[2], view[3])
    ax.set_aspect("equal", adjustable="box")
    return fig


def _monthly_texts() -> dict:
    return {
        "extraction": T("Wärmeentzug (Erdreich)", "Heat extraction (ground)"),
        "injection": T("Wärmeeintrag (Erdreich)", "Heat injection (ground)"),
        "energy": T("Energie Erdreich [MWh]", "Ground energy [MWh]"),
        "months": _month_texts(),
    }


def _fig_monthly(w, size=(rb._PAGE_WIDTH_IN, 2.5)):  # pylint: disable=protected-access
    """The monthly energies of the ground; with k ≥ 2 systems one panel per system side by
    side (one legend below)."""
    shown = [(name, f["loads"]["summary"]) for name, f in zip(w.names, w.fs)]
    shown = [(name, s) for name, s in shown
             if s is not None and s.ground_mwh.get("extraction") is not None]
    if not shown:
        return None
    if not w.multi:
        summary = shown[0][1]
        fig, ax = plt.subplots(figsize=size, layout="constrained")
        plots.draw_monthly_energy(
            ax,
            summary.ground_mwh["extraction"],
            summary.ground_mwh["injection"],
            texts=_monthly_texts(),
            style=plots.REPORT,
        )
        return fig
    fig, axes = plt.subplots(1, len(shown), figsize=size, layout="constrained", sharey=True,
                             squeeze=False)
    handles = labels = None
    for k, (ax, (name, summary)) in enumerate(zip(axes[0], shown)):
        plots.draw_monthly_energy(ax, summary.ground_mwh["extraction"],
                                  summary.ground_mwh["injection"], texts=_monthly_texts(),
                                  style=plots.REPORT)
        if handles is None:
            handles, labels = ax.get_legend_handles_labels()
        if ax.get_legend() is not None:
            ax.get_legend().remove()
        if k:
            ax.set_ylabel("")
        ax.set_title(name, fontsize=8)
    if handles:
        fig.legend(handles, labels, loc="outside lower center", ncol=2, frameon=False,
                   fontsize=7.5)
    return fig


def _monthly_key(w, size):
    values = []
    for f in w.fs:
        s = f["loads"]["summary"]
        values.append(None if s is None else (s.ground_mwh.get("extraction"),
                                               s.ground_mwh.get("injection")))
    return (_digest(values, w.names), size)


def _fig_profile(f):
    ground = f["ground"]
    if not ground["layers"]:
        return None
    layers = [(l["top"], l["bottom"], l["material"], l["lam"]) for l in ground["layers"]]
    measured = None
    if ground["tlog"]:
        depths, temps = zip(*ground["tlog"])
        measured = (depths, temps)
    fig, ax = plt.subplots(figsize=(4.6, 4.4), layout="constrained")
    plots.draw_ground_profile(
        ax,
        layers,
        t0=ground["t0"],
        profile=ground["profile"],
        measured=measured,
        texts={
            "depth": T("Tiefe [m]", "Depth [m]"),
            "temperature": T("Temperatur [°C]", "Temperature [°C]"),
            "profile": T("Angesetzte Untergrundtemperatur", "Ground temperature used"),
            "measured": T("Gemessen (T-Log)", "Measured (T-log)"),
            "lambda": "λ = %1 W/(m·K)",
            "decimal": report_lang.decimal(),
        },
        style=plots.REPORT,
    )
    return fig


def _chain_steps(f):
    """The boxes of the calculation chain: ``[(title, detail)]`` (chart texts)."""
    loads, method = f["loads"], f["method"]
    building = loads["kind"] == demand_model.KIND_BUILDING
    steps = []
    if building:
        steps.append((T("Gebäudelast", "Building load"),
                      loads["origin_de"] if loads["origin"] != "none" else "–"))
        steps.append((T("Erdreichlast", "Ground load"),
                      demand_model.conversion_text(loads["demand"], lang=report_lang.code())
                      or "–"))
    else:
        steps.append((T("Erdreichlast", "Ground load"),
                      loads["origin_de"] if loads["origin"] != "none" else "–"))
    steps.append((T("Lastprofil", "Load profile"), loads["resolution_de"] or "–"))
    steps.append((T("Thermisches Modell", "Thermal model"), method["model_short"]))
    if method["optimized"]:
        steps.append((T("Optimierung", "Optimization"), method["goal"] or "–"))
    years = f["result"]["period"] or method["years"]
    steps.append((T("Simulation", "Simulation"), f"{years} a" if years else "–"))
    steps.append((T("Grenzwertprüfung", "Limit check"),
                  "T_min / T_max" + (" / ΔT" if f["limits"].get("dt_max") is not None else "")))
    return steps


def _fig_chain(f):
    from matplotlib.patches import FancyBboxPatch

    steps = _chain_steps(f)
    n = len(steps)
    fig, ax = plt.subplots(figsize=(rb._PAGE_WIDTH_IN, 1.35))  # pylint: disable=protected-access
    ax.set_xlim(0, n)
    ax.set_ylim(0, 1)
    ax.axis("off")
    for k, (title, detail) in enumerate(steps):
        box = FancyBboxPatch((k + 0.06, 0.12), 0.74, 0.76,
                             boxstyle="round,pad=0.02,rounding_size=0.06",
                             fc="#F0F4EA", ec="#3E6313", lw=0.8)
        ax.add_patch(box)
        ax.text(k + 0.43, 0.62, title, ha="center", va="center", fontsize=6.8, weight="bold",
                wrap=True)
        ax.text(k + 0.43, 0.33, _short(detail, 22), ha="center", va="center", fontsize=5.6,
                color="#334155")
        if k < n - 1:
            ax.annotate("", xy=(k + 1.05, 0.5), xytext=(k + 0.81, 0.5),
                        arrowprops={"arrowstyle": "-|>", "lw": 0.8, "color": "#3E6313"})
    return fig


def _short(text, size) -> str:
    text = str(text or "")
    return text if len(text) <= size else text[: size - 1].rstrip() + "…"


def _geometry_shown(rows) -> list:
    """``[(row, xy, rings)]`` of the variants whose layout can be drawn (at most
    :data:`GEOMETRY_MAX`)."""
    from gui.core import basemap

    shown = []
    for row in rows:
        run = row.get("run")
        result = None if run is None else (run.get("sim") or run.get("opt"))
        if result is None:
            continue
        xy = getattr(result, "positions", None)
        if xy is None:
            xy = getattr(result, "optimal_positions", None)
        if xy is None:
            continue
        georef = (getattr(result, "metadata", None) or {}).get("georef")
        try:
            rings = basemap.area_rings_in_frame(row["states"], georef)
        except Exception:
            rings = []
        shown.append((row, np.asarray(xy, dtype=float).reshape(-1, 2), rings))
        if len(shown) >= GEOMETRY_MAX:
            break
    return shown


def _fig_geometry(shown):
    """The layouts of up to :data:`GEOMETRY_MAX` variants side by side."""
    if not shown:
        return None
    width = rb._PAGE_WIDTH_IN  # pylint: disable=protected-access
    fig, axes = plt.subplots(1, len(shown), figsize=(width, 2.9), layout="constrained",
                             squeeze=False)
    texts = _site_texts()
    texts.pop("north", None)
    for ax, (row, xy, rings) in zip(axes[0], shown):
        plots.draw_site_plan(ax, xy, [], rings=rings, texts={**texts, "edge": None},
                             style=plots.REPORT, compact=True)
        if ax.get_legend() is not None:
            ax.get_legend().remove()
        size = f"{row['n']} × {de(row['length'])} m" if row["n"] and row["length"] else ""
        ax.set_title(_short(row["name"], 28) + ("\n" + size if size else ""), fontsize=7)
    return fig


def _cross_section_b64(bhe):
    """``(PNG as base64, width [mm])`` of the BHE cross section
    (:func:`gui.widgets.bhe_section.draw_cross_section` into an image); None without the
    dimensions."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    from gui.widgets.bhe_section import draw_cross_section

    d_p, dist, d_b = bhe["d_a_mm"], bhe["pipe_value_used"], bhe["d_b_mm"]
    if not d_p or dist is None or not d_b:
        return None
    # the borehole with room for the dimension lines and their labels (1 px = 1 mm)
    logical, scale = int(max(120.0, float(d_b) + 90.0)), 3
    image = QImage(logical * scale, logical * scale, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    try:
        painter.scale(scale, scale)
        font = QFont(painter.font())
        font.setPixelSize(11)
        painter.setFont(font)
        draw_cross_section(painter, logical, logical, d_p, dist, d_b, bhe["layout"],
                           bhe["pipe_definition_used"])
    finally:
        painter.end()
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    buffer.close()
    return base64.b64encode(bytes(data)).decode("ascii"), SECTION_WIDTH_MM


def _fig_ground_load(f):
    """The ground load of the first year as the run uses it (:func:`rb._fig_demand`):
    ``(make, caption, key data)``; ``(None, "", None)`` without one."""
    states, years = f["states"], f["years"]
    if not (states.get("demand") or {}).get("profile_values"):
        return None, "", None
    ground = rb._ground_load(states, years)  # pylint: disable=protected-access
    if ground is None:
        return None, "", None
    peaks = rb._ground_peaks(states, ground)  # pylint: disable=protected-access
    hours = ground[1]
    if hours == 24:
        caption = T("Erdlast, Tageswerte (erstes Jahr)", "Ground load, daily values (first year)")
    elif hours == 730:
        caption = (T("Erdlast, Monatswerte", "Ground load, monthly values")
                   + (T(" und Spitzenlasten", " and peak loads") if peaks is not None else "")
                   + T(" (erstes Jahr)", " (first year)"))
    else:
        caption = T("Stündliche Erdlast (erstes Jahr)", "Hourly ground load (first year)")
    data = _digest(np.asarray(ground[0], dtype=float), hours, years, repr(peaks))
    # pylint: disable-next=protected-access
    return (lambda: rb._fig_demand(ground[0], years, peaks)), caption, data


def _fig_soil_systems(soil_field, own_xy, areas):
    """The ground temperature map of a report on k ≥ 2 systems: the reported systems'
    BHEs as their own ("Berichtete EWS-Anlagen"), the others as neighbouring systems."""
    fig, ax = plt.subplots(figsize=(5.8, 4.3))
    plots.draw_soil_map(
        fig,
        ax,
        soil_field,
        texts={
            "temperature": T("Temperatur [°C]", "Temperature [°C]"),
            "own": T("Berichtete EWS-Anlagen", "Reported BHE systems"),
            "others": T("Nachbaranlagen", "Neighbouring systems"),
        },
        style=plots.REPORT,
        own=rb._own_boreholes(soil_field.positions, own_xy),  # pylint: disable=protected-access
        areas=areas,
    )
    return fig


def _fig_fluid_systems(w):
    """The outlet temperature of every reported system over the whole period in one chart
    (the Kurzbericht with k ≥ 2 systems): each system in its colour, its peaks marked,
    each system's limits dashed (a value shared by several systems once)."""
    texts = rb._fluid_texts()  # pylint: disable=protected-access
    curves, limits, spans, rates = [], [], [], []
    # batch P1 (OW-01): the temperature the limits apply to when every system has the same
    # point, else the outlet (as before)
    refs = {f["reference"] for f in w.fs if f["sim"] is not None}
    ref = refs.pop() if len(refs) == 1 else "outlet"
    for name, f in zip(w.names, w.fs):
        sim = f["sim"]
        if sim is None:
            continue
        series = plots.fluid_series(sim)
        curves.append(plots.FluidCurves(series, label=name, color=_area_color(f) or None))
        limits.append(f["limits"])
        spans.append(plots.valid_span(series))
        rates.append(rb._values_per_year(series))  # pylint: disable=protected-access
    if not curves:
        return None
    # pylint: disable-next=protected-access
    fig, ax = plt.subplots(figsize=(rb._PAGE_WIDTH_IN, 3.1), layout="constrained")
    plots.draw_fluid(
        ax,
        curves,
        texts=texts,
        style=plots.REPORT,
        kinds=(ref,),
        limits=limits,
        widths=rb._fluid_widths(max(rates)),  # pylint: disable=protected-access
        title=T("Gesamter Simulationszeitraum", "Entire simulation period"),
        legend=False,
        labels=True,
        order=(ref,),
        peak_kinds=(ref,),
        limit_note=rb._limit_note(ref),  # pylint: disable=protected-access
    )
    for line in ax.get_lines():
        if line.get_linestyle() == ":":
            line.set_linestyle("-")  # one temperature per system: solid in its colour
    first = min(span[0] for span in spans)
    last = max(span[1] for span in spans)
    start = float(np.floor(first + 1e-6))
    if last > start:
        ax.set_xlim(start, last)
    from matplotlib.ticker import MaxNLocator

    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    handles, labels = ax.get_legend_handles_labels()
    if handles:
        fig.legend(handles, labels, loc="outside lower center", ncol=min(2, len(handles)),
                   frameon=False, handlelength=2.4, columnspacing=2.0)
    return fig


def _figure_png(make, key):
    """``(PNG as base64, width [mm])`` of ``make()`` (None: no figure), from the cache when
    ``key`` was drawn before (None: not cached)."""
    if key is None:
        return rb._chart_png(make)  # pylint: disable=protected-access
    found = _FIGURE_CACHE.get(key)
    if found is not None:
        _FIGURE_CACHE.move_to_end(key)
        return found
    drawn = rb._chart_png(make)  # pylint: disable=protected-access
    if drawn is not None:
        _FIGURE_CACHE[key] = drawn
        while len(_FIGURE_CACHE) > FIGURE_CACHE_SIZE:
            _FIGURE_CACHE.popitem(last=False)
    return drawn


def clear_figure_cache():
    """Forget every cached chart."""
    _FIGURE_CACHE.clear()


# ---------------------------------------------------------------------------
# the writer
# ---------------------------------------------------------------------------
def _with_part(drawn, part) -> str:
    """A figure marked with the outline key it shows (``data-part``)."""
    if not part:
        return drawn
    return drawn.replace('<figure class="chart">', f'<figure class="chart" data-part="{part}">', 1)


class _Writer:
    """Writes one document: numbering of chapters, tables and figures, gaps; the reported
    systems (``fs``: their facts, ``f`` the primary one, ``names``) and the other systems
    (``rows``, ``neighbours``)."""

    def __init__(self, report, details, document, parts):
        self.report = report
        self.fs = list(report["systems"])
        self.f = self.fs[0]
        self.names = [f["array_name"] for f in self.fs]
        self.multi = len(self.fs) >= 2
        self.rows = list(report.get("rows") or [])
        self.neighbours = list(report.get("neighbours") or [])
        self.joint = bool(report.get("joint"))
        self.d = details
        self.document = document
        self.parts = list(parts)
        self.chosen = set(parts)
        self.out = []
        self.tables = 0
        self.figures = 0
        self.annexes = 0
        self.gaps = report_details.shows_gaps(details)
        self.numbers = {}
        run = self.f["run"] or {}
        self._cache_base = None
        if run.get("run_id"):
            self._cache_base = (
                run.get("run_id"),
                run.get("finished_utc"),
                self.f["recommended_id"],
                tuple(report.get("reported") or ()),
                tuple(f.get("color") for f in self.fs),
            )
        number = 0
        for entry in report_outline.chapters(document):
            if entry.key in self.chosen and entry.number is not None:
                number += 1
                self.numbers[entry.key] = number

    # -- parts ----------------------------------------------------------------------------
    def has(self, key) -> bool:
        return key in self.chosen

    def add(self, text):
        if text:
            self.out.append(text)

    def heading(self, key):
        entry = report_outline.item(key)
        number = self.numbers.get(key)
        title = _esc(report_outline.title(entry))
        text = f"{number}&nbsp;&nbsp;{title}" if number else title
        cls = ' class="annex-start"' if entry.key == "b_annex" else ""
        self.out.append(f'<h2 id="{entry.key}"{cls}>{text}</h2>')

    def sub(self, text):
        self.out.append(f"<h3>{_esc(text)}</h3>")

    def system_heading(self, name):
        """The heading of one system's part of a chapter (only with k ≥ 2 systems)."""
        if self.multi:
            self.out.append(f"<h3>{_esc(name)}</h3>")

    def p(self, text_html):
        if text_html:
            self.out.append(f"<p>{text_html}</p>")

    def text(self, text):
        if text:
            self.out.append(f"<p>{_esc(text)}</p>")

    def text_systems(self, items):
        """``[(label, text)]`` as paragraphs "<b>label:</b> text" (empty texts left out)."""
        for label, text in items:
            if text:
                self.out.append(f"<p><b>{_esc(label)}:</b> {_esc(text)}</p>")

    def texts(self, per_system):
        """One text per system: the text itself with one system, else a paragraph per
        system named by it (:meth:`text_systems`)."""
        if not self.multi:
            self.text(per_system[0] if per_system else "")
            return
        self.text_systems(list(zip(self.names, per_system)))

    def muted(self, text):
        if text:
            self.out.append(f'<p class="muted">{_esc(text)}</p>')

    def note(self, text, bold=None):
        if text:
            head = f"<b>{_esc(bold)}</b> " if bold else ""
            self.out.append(f'<div class="note">{head}{_esc(text)}</div>')

    def gap(self, key):
        """The gap of an empty report details text (nothing once the report is released)."""
        if self.gaps:
            what = _esc(report_details.gap_text(key))
            self.out.append(T(f'<p class="todo">[Angaben ergänzen: {what}]</p>',
                              f'<p class="todo">[To be completed: {what}]</p>'))

    def user(self, key):
        """A text of the report details as entered, else its gap."""
        text = _user_html(self.d.get(key))
        if text:
            self.out.append(text)
        else:
            self.gap(key)

    def _caption(self, number, caption) -> str:
        return T(f"Tabelle {number}: {caption}", f"Table {number}: {caption}")

    def table(self, caption, headers, rows, *, part=None, widths=None, row_classes=None,
              by_columns=False, corner="", continued=""):
        """A numbered table "Tabelle n: …" (its caption above it).  ``by_columns``: each row
        is written as a column (its first value the column's head, ``headers[1:]`` the row
        names, ``corner`` above them); a row of ``row_classes`` "recommended" marks its
        column (``th`` / ``td`` class); at most ``report_layout.MAX_VARIANT_COLUMNS``
        columns per table, the further ones in parts with the same number, captioned
        "… (``continued``)"."""
        if not rows:
            return
        if by_columns:
            self._table_by_columns(caption, headers, rows, part=part, row_classes=row_classes,
                                   corner=corner, continued=continued)
            return
        self.tables += 1
        cols = ""
        if widths:
            cols = "".join(f'<col style="width:{w}"/>' for w in widths)
            cols = f"<colgroup>{cols}</colgroup>"
        head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
        body = []
        for k, row in enumerate(rows):
            cls = (row_classes or {}).get(k)
            attr = f' class="{cls}"' if cls else ""
            body.append(f"<tr{attr}>" + "".join(f"<td>{_cell(c)}</td>" for c in row) + "</tr>")
        data = f' data-part="{part}"' if part else ""
        self.out.append(
            f'<div class="tcap keep-next">{_esc(self._caption(self.tables, caption))}</div>'
            f"<table{data}>{cols}<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody>"
            "</table>"
        )

    def _table_by_columns(self, caption, headers, rows, *, part, row_classes, corner,
                          continued):
        self.tables += 1
        number = self.tables
        names = list(headers[1:])
        data = f' data-part="{part}"' if part else ""
        step = max(1, int(report_layout.MAX_VARIANT_COLUMNS))
        for start in range(0, len(rows), step):
            chunk = rows[start:start + step]
            marks = []
            for k in range(len(chunk)):
                cls = (row_classes or {}).get(start + k)
                marks.append(f' class="{cls}"' if cls else "")
            head = f"<th>{_esc(corner)}</th>" + "".join(
                f"<th{mark}>{_cell(row[0])}</th>" for mark, row in zip(marks, chunk)
            )
            body = []
            for i, name in enumerate(names, start=1):
                cells = "".join(
                    f"<td{mark}>{_cell(row[i] if i < len(row) else None)}</td>"
                    for mark, row in zip(marks, chunk)
                )
                body.append(f"<tr><td>{_esc(name)}</td>{cells}</tr>")
            text = caption if start == 0 else f"{caption} ({continued})"
            self.out.append(
                f'<div class="tcap keep-next">{_esc(self._caption(number, text))}</div>'
                f"<table{data}><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody>"
                "</table>"
            )

    def table_systems(self, caption, headers, groups, *, part=None, widths=None):
        """A numbered table of the reported systems: ``groups`` ``[(name, rows,
        row_classes)]``; with one group a plain table, else a group row
        ``<tr class="group"><th colspan=n>name</th></tr>`` before each system's rows."""
        groups = [(name, rows, classes) for name, rows, classes in groups if rows]
        if not groups:
            return
        if len(groups) == 1 or not self.multi:
            _name, rows, classes = groups[0]
            self.table(caption, headers, rows, part=part, widths=widths, row_classes=classes)
            return
        self.tables += 1
        cols = ""
        if widths:
            cols = "".join(f'<col style="width:{w}"/>' for w in widths)
            cols = f"<colgroup>{cols}</colgroup>"
        head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
        body = []
        for name, rows, classes in groups:
            body.append(f'<tr class="group"><th colspan="{len(headers)}">{_esc(name)}</th></tr>')
            for k, row in enumerate(rows):
                cls = (classes or {}).get(k)
                attr = f' class="{cls}"' if cls else ""
                body.append(f"<tr{attr}>" + "".join(f"<td>{_cell(c)}</td>" for c in row) + "</tr>")
        data = f' data-part="{part}"' if part else ""
        self.out.append(
            f'<div class="tcap keep-next">{_esc(self._caption(self.tables, caption))}</div>'
            f"<table{data}>{cols}<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody>"
            "</table>"
        )

    def kv(self, caption, pairs, *, part=None, keep_empty=False):
        """A numbered two-column table of ``(name, value)``; rows without a value are
        left out unless ``keep_empty`` (then they show "–")."""
        rows = [(name, value) for name, value in pairs if keep_empty or not _empty(value)]
        self.table(caption, T(["Kenngröße", "Wert"], ["Parameter", "Value"]), rows, part=part,
                   widths=["45%", "55%"])

    def kv_systems(self, caption, pairs_per_system, *, part=None, keep_empty=False):
        """A key–value table of the reported systems: with one system :meth:`kv`, else one
        value column per system (the rows in the order they first appear; a row is left
        out only when it is empty for every system, unless ``keep_empty``)."""
        if not self.multi:
            self.kv(caption, pairs_per_system[0] if pairs_per_system else [], part=part,
                    keep_empty=keep_empty)
            return
        order, values = [], {}
        for k, pairs in enumerate(pairs_per_system):
            for name, value in pairs:
                if name not in values:
                    order.append(name)
                    values[name] = [None] * len(pairs_per_system)
                values[name][k] = value
        rows = []
        for name in order:
            cells = values[name]
            if not keep_empty and all(_empty(value) for value in cells):
                continue
            rows.append((name, *cells))
        n = len(pairs_per_system)
        widths = (["34%", "33%", "33%"] if n == 2 else ["28%", "24%", "24%", "24%"] if n == 3
                  else None)
        self.table(caption, [T("Kenngröße", "Parameter"), *self.names[:n]], rows, part=part,
                   widths=widths)

    def figure(self, make, caption, part=None, key=None):
        """A numbered figure "Abbildung n: …" (nothing when ``make()`` gives none).
        ``key``: what the chart depends on besides the run (its size, a digest of its data):
        the chart is then kept for the next build of the same run (:data:`_FIGURE_CACHE`)."""
        full = None
        if key is not None and self._cache_base is not None:
            full = (part, report_lang.code(), *self._cache_base, *key)
        try:
            drawn = _figure_png(make, full)
        except Exception:
            _log.warning("report figure %s failed", part, exc_info=True)
            drawn = None
        if drawn is None:
            return False
        self.figures += 1
        b64, width_mm = drawn
        text = T(f"Abbildung {self.figures}: {caption}", f"Figure {self.figures}: {caption}")
        # pylint: disable-next=protected-access
        self.out.append(_with_part(rb._img(b64, text, width_mm), part))
        return True

    def image(self, b64, width_mm, caption, part=None):
        self.figures += 1
        text = T(f"Abbildung {self.figures}: {caption}", f"Figure {self.figures}: {caption}")
        # pylint: disable-next=protected-access
        self.out.append(_with_part(rb._img(b64, text, width_mm), part))

    def annex(self, key):
        self.annexes += 1
        title = _esc(report_outline.title(key))
        self.out.append(T(f'<h3 id="{key}">Anlage {self.annexes}: {title}</h3>',
                          f'<h3 id="{key}">Annex {self.annexes}: {title}</h3>'))

    def html(self) -> str:
        return "".join(self.out)


# ---------------------------------------------------------------------------
# shared texts and rows
# ---------------------------------------------------------------------------
def _project_name(f) -> str:
    return f["meta"]["name"] or T("das Projekt", "the project")


def _result_sentence(f, *, condition=True) -> str:
    """R.4: the result first (plain text)."""
    r, flow = f["result"], f["flow"]
    n, length = r["n_bhe"], r["length"]
    if not n or length is None:
        return T("Für das Projekt ist noch kein Sondenfeld festgelegt.",
                 "No BHE field has been defined for the project yet.")
    name, size, total = _project_name(f), de(length), de(r["total_m"])
    if r["has_result"]:
        variant = ""
        if f["recommended_id"]:
            quoted = report_lang.quote(f["variant_name"])
            variant = T(f" (Vorzugsvariante {quoted})", f" (recommended variant {quoted})")
        text = T(
            f"Für {name} werden {n} Erdwärmesonden mit je {size} m Tiefe ({total} Bohrmeter) "
            f"empfohlen{variant}.",
            f"For {name}, {n} borehole heat exchangers of {size} m each ({total} m drilled in "
            f"total) are recommended{variant}.",
        )
        if r["t_min"] is not None and r["t_max"] is not None:
            years = r["period"]
            low, high = de(r["t_min"], 1), de(r["t_max"], 1)
            if years:
                text += T(f" Über {years} Betriebsjahre", f" Over {years} operating years")
            else:
                text += T(" Im Simulationszeitraum", " Over the simulation period")
            what = report_lang.fluid_in_text(f["reference"])
            text += T(
                f" liegt die {what} zwischen {low} °C und {high} °C; {r['verdict']}.",
                f" the {what} lies between {low} °C and {high} °C; {r['verdict']}.",
            )
        if r["pending"]:
            text += " " + rb._pending_note()  # pylint: disable=protected-access
    else:
        text = T(
            f"Für {name} sind {n} Erdwärmesonden mit je {size} m Tiefe ({total} Bohrmeter) "
            "vorgesehen. Es liegt noch keine Simulation vor; die Bewertung steht aus.",
            f"For {name}, {n} borehole heat exchangers of {size} m each ({total} m drilled in "
            "total) are planned. No simulation is available yet; the evaluation is pending.",
        )
    if condition and flow["min_m3h"] is not None:
        rate = de(flow["min_m3h"], 2)
        text += T(f" Wichtigste Betriebsbedingung: ein Volumenstrom von mindestens {rate} m³/h "
                  "je Sonde.",
                  f" Main operating condition: a flow rate of at least {rate} m³/h per BHE.")
    return text


def _lead_sentence(w) -> str:
    """The first sentence of a report on k ≥ 2 systems."""
    names = _names(w.names)
    if w.joint:
        m = sum(1 for row in w.rows if row["joint"])
        name = _project_name(w.f)
        return T(f"Für {name} wurden {m} EWS-Anlagen gemeinsam berechnet; dieser Bericht "
                 f"behandelt {names}.",
                 f"For {name}, {m} BHE systems were calculated together; this report covers "
                 f"{names}.")
    return T(f"Dieser Bericht behandelt {names}.", f"This report covers {names}.")


def _neighbour_text(row) -> str:
    """A neighbouring system with its key data: "EWS-Anlage 2 (Simulation, 8 × 100 m,
    Fluidtemperatur am Sondenausgang 7,79 … 24,97 °C, alle Kriterien eingehalten)" (batch
    P1: the point its limits apply to)."""
    bits = []
    if row["role"]:
        bits.append(T("Optimierung", "optimization") if row["role"] == "opt"
                    else T("Simulation", "simulation"))
    if row["n"] and row["length"] is not None:
        bits.append(f"{row['n']} × {de(row['length'])} m")
    if row["t_min"] is not None and row["t_max"] is not None:
        bits.append(report_lang.fluid_in_text(row.get("reference"))
                    + f" {de(row['t_min'], 2)} … {de(row['t_max'], 2)} °C")
    if row["verdict"]:
        bits.append(row["verdict"])
    return f"{row['name']} ({', '.join(bits)})" if bits else row["name"]


def _joint_neighbours(w) -> list:
    """The rows of the systems calculated together with the reported ones but not reported
    in detail."""
    return [row for row in w.neighbours if row["joint"] and row["in_run"]]


def _neighbour_sentence(w) -> str:
    rows = _joint_neighbours(w)
    if not rows:
        return ""
    return (T("Gemeinsam berechnete Nachbaranlage(n), nicht im Einzelnen berichtet: ",
              "Neighbouring system(s) calculated together, not reported in detail: ")
            + "; ".join(_neighbour_text(row) for row in rows) + ".")


def _distance_text(r) -> str:
    parts = []
    if r["d_min"] is not None:
        parts.append(f"d_min {de(r['d_min'])} m")
    if r["smallest_m"] is not None:
        smallest = de(r["smallest_m"], 2)
        text = T(f"kleinster Abstand {smallest} m", f"smallest distance {smallest} m")
        if r["smallest_pair"]:
            text += f" ({r['smallest_pair'][0]} – {r['smallest_pair'][1]})"
        parts.append(text)
    return " / ".join(parts) or None


def _flow_text(flow, minimum=False):
    if minimum:
        if flow["min_m3h"] is None:
            return flow["entered"]
        rate, mass = de(flow["min_m3h"], 2), de(flow["min_kg_s"], 3)
        text = T(f"{rate} m³/h je Sonde ({mass} kg/s)", f"{rate} m³/h per BHE ({mass} kg/s)")
        if flow["min_total_m3h"] is not None:
            total = de(flow["min_total_m3h"], 1)
            text += T(f", gesamt {total} m³/h", f", total {total} m³/h")
        return text
    if flow["per_m3h"] is None:
        return flow["entered"]
    rate, mass = de(flow["per_m3h"], 2), de(flow["per_kg_s"], 3)
    text = T(f"{rate} m³/h je Sonde ({mass} kg/s)", f"{rate} m³/h per BHE ({mass} kg/s)")
    if flow["total_m3h"] is not None:
        total = de(flow["total_m3h"], 1)
        text += T(f", gesamt {total} m³/h", f", total {total} m³/h")
    return text


def _regime_text(flow):
    """The regime with its Re, a variable flow's at the minimum and at the design flow
    (``report_facts.regime_text``)."""
    return flow["regime_de"]


def _spread_text(flow):
    heat, cool = flow["spread_heat_k"], flow["spread_cool_k"]
    if heat is None and cool is None:
        return None
    heating, cooling = de(heat, 1, "K"), de(cool, 1, "K")
    return T(f"Heizen {heating} / Kühlen {cooling}", f"heating {heating} / cooling {cooling}")


def _fluid_text(bhe):
    if bhe["fluid_name"]:
        return bhe["fluid_name"]
    if bhe["fluid_rho"]:
        rho = de(bhe["fluid_rho"])
        return T(f"Projektangabe (ρ {rho} kg/m³)", f"project input (ρ {rho} kg/m³)")
    return None


def _result_rows(f, *, minimum=False) -> list:
    """The result block (b1) and the design result (k1): 11 rows, "–" when not known."""
    r, flow, bhe = f["result"], f["flow"], f["bhe"]
    n, length = r["n_bhe"], r["length"]
    temps = None
    if r["t_min"] is not None and r["t_max"] is not None:
        temps = f"{de(r['t_min'], 2)} / {de(r['t_max'], 2)} °C"
    period = None
    if r["period"]:
        period = T(f"{r['period']} Jahre", f"{r['period']} years")
    return [
        (T("Anzahl × Tiefe", "Number × depth"),
         f"{n} × {de(length)} m" if n and length is not None else None),
        (T("Gesamtbohrmeter", "Total m drilled"),
         de(r["total_m"], None, "m") if r["total_m"] else None),
        (T("Sondenabstand (d_min / kleinster Abstand)", "BHE distance (d_min / smallest distance)"),
         _distance_text(r)),
        (T("Sondentyp", "BHE type"), bhe["type_name"] or bhe["type_de"]),
        (T("Rohrabstand", "Pipe distance"), bhe["pipe"]),
        (T("Wärmeträgerfluid", "Heat carrier fluid"), _fluid_text(bhe)),
        (T("Mindestvolumenstrom", "Minimum flow rate") if minimum
         else T("Volumenstrom", "Flow rate"), _flow_text(flow, minimum)),
        (T("Strömungsregime (Re)", "Flow regime (Re)"), _regime_text(flow)),
        (T("Simulationszeitraum", "Simulation period"), period),
        (report_lang.fluid_label(f["reference"], "range"), temps),
        (T("Bewertung", "Assessment"), _verdict_html(r)),
    ]


def _source_de(source) -> str:
    if source in ("simulation", "boundary"):
        return T("Projektvorgabe", "project specification")
    return T("Standardwert", "default value")


def _criteria_def_rows(f) -> list:
    """Kriterium / Grenzwert / Bezug / Quelle (the criteria the run was judged with)."""
    limits, method, r = f["limits"], f["method"], f["result"]
    sources = method["limit_sources"]
    peaks = ""
    if getattr(f["sim"], "peaks", None) is not None:
        peaks = T(" (mit Spitzenlast)", " (with peak load)")
    unchecked = T("nicht geprüft", "not checked")
    # batch P1 (OW-01): the point the fluid limits apply to
    outlet = report_lang.fluid_point(f["reference"]) + peaks
    rows = [
        (T("Min. Fluidtemperatur T_min", "Min. fluid temperature T_min"),
         de(limits.get("t_min"), None, "°C") if limits.get("t_min") is not None else unchecked,
         outlet, _source_de(sources.get("t_min"))),
        (T("Max. Fluidtemperatur T_max", "Max. fluid temperature T_max"),
         de(limits.get("t_max"), None, "°C") if limits.get("t_max") is not None else unchecked,
         outlet, _source_de(sources.get("t_max"))),
        (T("Max. ΔT an der Grundstücksgrenze", "Max. ΔT at the property boundary"),
         de(limits.get("dt_max"), None, "K") if limits.get("dt_max") is not None else unchecked,
         T(f"Untergrund an der Grundstücksgrenze ({method['soil_depth_text']})",
           f"ground at the property boundary ({method['soil_depth_text']})")
         if limits.get("dt_max") is not None else "–",
         _source_de(sources.get("dt_max")) if limits.get("dt_max") is not None else "–"),
    ]
    if r["d_min"] is not None:
        rows.append((T("Sondenabstand d_min", "BHE distance d_min"), de(r["d_min"], None, "m"),
                     T("Abstand der Sondenachsen", "distance of the BHE axes"),
                     _source_de("boundary" if r["d_min_source"] != "default" else "default")))
    if r["boundary_distance"] is not None:
        how = (T("Projektvorgabe", "project specification") if r["boundary_source"] == "config"
               else "d_min / 2")
        rows.append((T("Grenzabstand", "Property distance"), de(r["boundary_distance"], None, "m"),
                     T("Abstand der Sonden zur Grenze der verfügbaren Fläche",
                       "distance of the BHEs to the boundary of the available area"), how))
    return rows


def _evaluation_rows(f) -> list:
    """Kriterium / Grenzwert / Ergebnis / Zeitpunkt / Reserve / Status."""
    rows = []
    critical = f["critical"]
    for row in f["result"]["criteria"]:
        unit = row["unit"]
        value, limit = row["value"], row["limit"]
        when = "–"
        reserve = None
        if row["kind"] == "T_min":
            when = critical.get("min") or "–"
            reserve = None if limit is None else value - limit
        elif row["kind"] == "T_max":
            when = critical.get("max") or "–"
            reserve = None if limit is None else limit - value
        elif row["kind"] in ("soil", "hull") and limit is not None and value is not None:
            when = T("Ende des Betriebs", "end of operation")
            reserve = limit - value
        rows.append((
            row["name"],
            T("nicht geprüft", "not checked") if limit is None else de(limit, 1, unit),
            de(value, 2, unit) if value is not None else "–",
            when,
            "–" if reserve is None else de(reserve, 2, "K"),
            _status_html(row["ok"]),
        ))
    return rows


def _trend_sentence(f) -> str:
    trend = f["trend"]
    if len(trend) < 2:
        return ""
    first, last = trend[0], trend[-1]
    low = last[1] - first[1]
    high = last[2] - first[2]

    def change(delta, what, a, b):
        a, b = de(a, 1), de(b, 1)
        if abs(delta) < 0.05:
            return T(f"{what} bleibt nahezu gleich ({a} °C im ersten, {b} °C im letzten "
                     "Betriebsjahr)",
                     f"{what} stays almost the same ({a} °C in the first, {b} °C in the last "
                     "operating year)")
        size = de(abs(delta), 1)
        verb = (T("sinkt", "falls") if delta < 0 else T("steigt", "rises"))
        return T(f"{what} {verb} vom ersten zum letzten Betriebsjahr um {size} K (von {a} °C "
                 f"auf {b} °C)",
                 f"{what} {verb} from the first to the last operating year by {size} K (from "
                 f"{a} °C to {b} °C)")

    peaks = getattr(f["sim"], "peaks", None) is not None
    return (
        T("Langfristige Entwicklung", "Long-term development")
        + (T(" (Monatsmittel der Last, ohne Spitzenlast)",
             " (monthly mean load, without peak load)") if peaks else "")
        + ": "
        + change(low, T("die niedrigste ", "the lowest ")
                 + report_lang.fluid_in_text(f["reference"])
                 + T(" eines Jahres", " of a year"), first[1], last[1])
        + "; "
        + change(high, T("die höchste", "the highest"), first[2], last[2])
        + "."
    )


def _critical_sentence(f) -> str:
    critical = f["critical"]
    r = f["result"]
    if not critical or r["t_min"] is None:
        return ""
    parts = []
    if critical.get("min"):
        parts.append(T("Minimum", "minimum") + f" {de(r['t_min'], 2)} °C ({critical['min']})")
    if critical.get("max"):
        parts.append(T("Maximum", "maximum") + f" {de(r['t_max'], 2)} °C ({critical['max']})")
    if not parts:
        return ""
    head = T("Kritische Betriebszustände: ", "Critical operating states: ")
    return head + ", ".join(parts) + "."


def _reserve_sentence(f) -> str:
    reserves = f["reserves"]
    parts = []
    if reserves["t_min"] is not None:
        value = de(reserves["t_min"], 2)
        parts.append(T(f"{value} K bis T_min", f"{value} K to T_min"))
    if reserves["t_max"] is not None:
        value = de(reserves["t_max"], 2)
        parts.append(T(f"{value} K bis T_max", f"{value} K to T_max"))
    if reserves["soil"] is not None:
        value = de(reserves["soil"], 2)
        parts.append(T(f"{value} K bis zum ΔT-Grenzwert an der Grundstücksgrenze",
                       f"{value} K to the ΔT limit at the property boundary"))
    return (T("Reserven: ", "Reserves: ") + ", ".join(parts) + ".") if parts else ""


def _variant_sentence(f) -> str:
    rows = [row for row in f["variants"] if not row["recommended"]]
    if not rows:
        return ""
    parts = []
    for row in rows:
        if row["t_min"] is None:
            continue
        parts.append(f"{row['name']}: T_min {de(row['t_min'], 2)} °C, T_max "
                     f"{de(row['t_max'], 2)} °C ({row['status']})")
    if not parts:
        return ""
    return T("Weitere Varianten: ", "Further variants: ") + "; ".join(parts) + "."


def _variant_rows(f, short=False):
    rows, classes = [], {}
    for k, row in enumerate(f["variants"]):
        name = row["name"] + (T(" (Vorzugsvariante)", " (recommended variant)")
                              if row["recommended"] else "")
        if row["recommended"]:
            classes[k] = "recommended"
        if short:
            size = f"{row['n']} × {de(row['length'])} m" if row["n"] and row["length"] else None
            rows.append((name, size, de(row["t_min"], 2, "°C"), de(row["t_max"], 2, "°C"),
                         row["status"]))
            continue
        cop = None
        if row["kind"] == demand_model.KIND_BUILDING and row["cop"] is not None:
            cop = f"COP {de(row['cop'])}"
        elif row["kind"] == demand_model.KIND_GROUND:
            cop = T("Erdlast vorgegeben", "ground load given")
        rows.append((
            name,
            row["n"],
            de(row["length"]) if row["length"] is not None else None,
            de(row["total"]) if row["total"] is not None else None,
            de(row["d_min"]) if row["d_min"] is not None else None,
            de(row["flow_kg_s"], 3) if row["flow_kg_s"] is not None else None,
            row["regime"],
            cop,
            row["cooling"],
            de(row["t_min"], 2) if row["t_min"] is not None else None,
            de(row["t_max"], 2) if row["t_max"] is not None else None,
            row["status"],
        ))
    return rows, classes


_VARIANT_HEADERS = ["Variante", "Sonden", "Tiefe [m]", "Bohrmeter [m]", "Abstand d_min [m]",
                    "Volumenstrom je Sonde [kg/s]", "Regime", "WP-Betrieb (COP)", "Kühlung",
                    "T_min [°C]", "T_max [°C]", "Status"]
_VARIANT_HEADERS_EN = ["Variant", "BHEs", "Depth [m]", "Drilled length [m]",
                       "Distance d_min [m]", "Flow rate per BHE [kg/s]", "Regime",
                       "HP operation (COP)", "Cooling", "T_min [°C]", "T_max [°C]", "Status"]
_SHORT_VARIANT_HEADERS = ["Variante", "Anzahl × Tiefe", "T_min", "T_max", "Status"]
_SHORT_VARIANT_HEADERS_EN = ["Variant", "Number × depth", "T_min", "T_max", "Status"]


def _energy_rows(f) -> list:
    """Betriebsart / Leistung (Spitze) / Jahresarbeit / Volllaststunden / JAZ bzw. EER / Quelle."""
    loads = f["loads"]
    s = loads["summary"]
    if s is None:
        return []
    building = s.kind == demand_model.KIND_BUILDING
    origin = loads["origin_de"]

    def kw(watts):
        return None if watts is None else de(watts / 1e3, 1)

    def mwh(value):
        return None if value is None else de(value, 1)

    def hours(value):
        return None if value is None else de(value, 0)

    cop = eer = None
    if building:
        if s.cop_monthly:
            span = f"{de(min(s.cop_monthly), 2)}–{de(max(s.cop_monthly), 2)}"
            cop = T(f"Monats-COP {span}", f"monthly COP {span}")
        else:
            cop = f"COP {de(s.cop)}"
    if building:
        if s.cooling_mode == "passive":
            eer = T("freie Kühlung", "free cooling")
        elif s.eer_monthly:
            span = f"{de(min(s.eer_monthly), 2)}–{de(max(s.eer_monthly), 2)}"
            eer = T(f"Monats-EER {span}", f"monthly EER {span}")
        else:
            eer = f"EER {de(s.eer)}"
            if s.cooling_mode == "mixed":
                share = de(s.free_share)
                eer += T(f", {share} % freie Kühlung", f", {share} % free cooling")
    in_ground = T("in der Erdlast enthalten", "included in the ground load")
    computed = T("berechnet (Nettowert je Zeitschritt)", "calculated (net value per time step)")
    rows = [
        (_heating_name(loads), kw(s.peak_w.get("heat")) if building else None,
         mwh(s.annual.get("heat")) if building else None,
         hours(s.full_load_hours.get("heat")) if building else None,
         cop, origin if building else in_ground),
    ]
    dhw_annual = s.annual.get("dhw")
    dhw_sources = T({"profile": "Lastdatei", "total": "Jahresmenge"},
                    {"profile": "load file", "total": "annual amount"})
    rows.append((
        T("Warmwasser", "Domestic hot water"),
        None if dhw_annual is None
        else de(dhw_annual * 1e3 / 8760.0, 1) + T(" (Mittel)", " (mean)"),
        mwh(dhw_annual),
        None,
        None if s.dhw_cop is None else f"COP {de(s.dhw_cop)}",
        dhw_sources.get(s.dhw_source, T("nicht berücksichtigt", "not considered")),
    ))
    rows.append((
        T("Kühlen", "Cooling"), kw(s.peak_w.get("cool")) if building else None,
        mwh(s.annual.get("cool")) if building else None,
        hours(s.full_load_hours.get("cool")) if building else None,
        eer if building else None, origin if building else in_ground,
    ))
    rows.append((T("Erdreich: Wärmeentzug", "Ground: heat extraction"),
                 kw(s.peak_w.get("extraction")), mwh(s.annual.get("extraction")),
                 hours(s.full_load_hours.get("extraction")), None,
                 computed if building else origin))
    rows.append((T("Erdreich: Wärmeeintrag", "Ground: heat injection"),
                 kw(s.peak_w.get("injection")), mwh(s.annual.get("injection")),
                 hours(s.full_load_hours.get("injection")), None,
                 computed if building else origin))
    return rows


def _heating_name(loads) -> str:
    """The name of the heating row of an energy table: "Heizen", or "Heizen (Spitze inkl.
    Warmwasser)" when its peak (a heating peak of the monthly table, ``demand_model.summary``)
    includes the hot water (batch P1, V-05: hot water on; its full-load hours then count the
    hot water's energy too)."""
    s = loads.get("summary")
    if (loads.get("heat_peak_dhw") is not None and s is not None
            and s.kind == demand_model.KIND_BUILDING and s.peak_w.get("heat") is not None
            and s.hours_per_value == demand_model.MONTH_HOURS):
        return T("Heizen (Spitze inkl. Warmwasser)", "Heating (peak incl. domestic hot water)")
    return T("Heizen", "Heating")


_ENERGY_HEADERS = ["Betriebsart", "Leistung (Spitze) [kW]", "Jahresarbeit [MWh/a]",
                   "Volllaststunden [h/a]", "JAZ bzw. EER", "Quelle / Status"]
_ENERGY_HEADERS_EN = ["Operating mode", "Power (peak) [kW]", "Annual energy [MWh/a]",
                      "Full-load hours [h/a]", "SPF or EER", "Source / status"]


def _geo_rows(f) -> list:
    """Parameter / Wert / Einheit / Quelle / Unsicherheit."""
    g = f["ground"]
    src = g["sources"]
    lam_source = src["lam"]
    if g["depth"]:
        depth = de(g["depth"])
        lam_source += T(f", bis {depth} m", f", down to {depth} m")
    heat = (T("Geothermischer Wärmestrom qGEO", "Geothermal heat flux qGEO"), de(g["qgeo"]),
            "W/m²", src["qgeo"], "–")
    rows = [
        (T("Ungestörte Untergrundtemperatur T0", "Undisturbed ground temperature T0"),
         de(g["t0"]), "°C", src["t0"], "–"),
        heat,
        (T("Effektive Wärmeleitfähigkeit λ", "Effective thermal conductivity λ"),
         de(g["lam"], 3), "W/(m·K)", lam_source, "–"),
        (T("Volumetrische Wärmekapazität cᵥ", "Volumetric heat capacity cᵥ"),
         de(g["cv_mj"], 2), "MJ/(m³·K)", src["cv"], "–"),
        (T("Bohrlochwiderstand Rb", "Borehole thermal resistance Rb"), de(g["rb"], 3), "m·K/W",
         src["rb"] if g["rb"] is not None else "–", "–"),
    ]
    if g["gw_on"]:
        source = src["gw"]
        if g.get("gw_darcy") is not None and g.get("gw_factor") is not None:
            factor = de(float(f"{g['gw_factor']:.3g}"))
            source = T(f"berechnet aus q: v = {factor} · q",
                       f"calculated from q: v = {factor} · q")
        rows.append((T("Grundwasser: Wärmetransportgeschwindigkeit v",
                       "Groundwater: heat-transport velocity v"),
                     de(g["gw_velocity"]), "m/s", source, "–"))
        if g.get("gw_scope") == "aquifer":
            # batch P2 (decision 6): the flow acts only in the aquifer layers
            if g.get("gw_joint"):
                eff_source = T("berechnet: kleinste wirksame Geschwindigkeit der EWS-Anlagen",
                               "calculated: smallest effective velocity of the BHE systems")
            else:
                h, length = (_metres_text(g.get("gw_aquifer_m")),
                             _metres_text(g.get("gw_aquifer_depth")))
                eff_source = T(f"berechnet: v · {h}/{length} "
                               f"(Grundwasserleiter {h} von {length} m)",
                               f"calculated: v · {h}/{length} (aquifer {h} of {length} m)")
            rows.append((T("Grundwasser: wirksame Geschwindigkeit v_eff",
                           "Groundwater: effective velocity v_eff"),
                         de(g["gw_effective"]), "m/s", eff_source, "–"))
        if g.get("gw_kf") is not None:
            # batch P1 (V-25): k_f and i as entered (q = k_f · i)
            rows.append((T("Grundwasser: k_f (Eingabe)", "Groundwater: k_f (entered)"),
                         de(g["gw_kf"]), "m/s", T("Projektangabe", "project input"), "–"))
        if g.get("gw_gradient") is not None:
            rows.append((T("Grundwasser: hydraulischer Gradient i (Eingabe)",
                           "Groundwater: hydraulic gradient i (entered)"),
                         de(g["gw_gradient"]), "–", T("Projektangabe", "project input"), "–"))
        if g.get("gw_darcy") is not None:
            rows.append((T("Grundwasser: Darcy-Geschwindigkeit q (Eingabe)",
                           "Groundwater: Darcy velocity q (entered)"),
                         de(g["gw_darcy"]), "m/s", T("Projektangabe", "project input"), "–"))
        # batch P1 (PE-08 / V-24): the direction as an azimuth with its compass point
        rows.append((T("Grundwasser: Fließrichtung (Azimut, 0° = Nord, im Uhrzeigersinn)",
                       "Groundwater: flow direction (azimuth, 0° = north, clockwise)"),
                     _azimuth_text(g), "–", src["gw"], "–"))
    else:
        rows.append((T("Grundwasserströmung", "Groundwater flow"),
                     T("nicht berücksichtigt", "not considered"), "–", src["gw"], "–"))
    return rows


def _azimuth_text(g) -> str:
    """The groundwater direction as the report shows it: "225° (SW)" ("–" when not known;
    batch P1, PE-08 / V-24)."""
    if g.get("gw_azimuth") is None:
        return "–"
    compass = g.get("gw_compass")
    return f"{de(g['gw_azimuth'])}°" + (f" ({compass})" if compass else "")


def _metres_text(value) -> str:
    """A thickness or depth [m] of the aquifer sentences (0.1 m, the report's decimal sign;
    "–" when not known; batch P2)."""
    try:
        return de(round(float(value), 1))
    except (TypeError, ValueError):
        return "–"


def _aquifer_sentences(g) -> list:
    """The sentences on how the calculation applies the groundwater flow (batch P2, decision
    6; ``g["gw_scope"]`` of ``report_facts._groundwater_scope``): only in the aquifer layers
    (v_eff, a joint run's one velocity), no flow above the averaging depth, over the whole
    length (a result stored before batch P2, or every layer marked; with the note when a new
    calculation would use v_eff), or blocked (no layer marked)."""
    scope = g.get("gw_scope")
    if scope == "blocked":
        return [T("Keine Schicht ist als Grundwasserleiter markiert: So wird nicht gerechnet "
                  "(mindestens eine Schicht markieren oder Grundwasser abwählen).",
                  "No layer is marked as aquifer: the calculation is blocked (mark at least one "
                  "layer or untick Groundwater).")]
    if scope == "aquifer":
        h, length = _metres_text(g.get("gw_aquifer_m")), _metres_text(g.get("gw_aquifer_depth"))
        v = de(g.get("gw_effective"))
        if g.get("gw_joint"):
            return [T("In der gemeinsamen Berechnung gilt eine Geschwindigkeit für alle "
                      "EWS-Anlagen, die kleinste ihrer wirksamen Geschwindigkeiten: v_eff = "
                      f"{v} m/s (diese Anlage: Grundwasserleiter {h} von {length} m).",
                      "In the joint calculation one velocity applies to all BHE systems, the "
                      f"smallest of their effective velocities: v_eff = {v} m/s (this system: "
                      f"aquifer {h} of {length} m).")]
        if not g.get("gw_effective"):
            return [T(f"Oberhalb der Mittelungstiefe ({length} m) liegt keine als "
                      "Grundwasserleiter markierte Schicht; die Berechnung verwendet keine "
                      "Grundwasserströmung.",
                      f"No layer marked as aquifer lies above the averaging depth ({length} m); "
                      "the calculation uses no groundwater flow.")]
        return [T("Die Grundwasserströmung wirkt nur in den als Grundwasserleiter markierten "
                  f"Schichten ({h} von {length} m bis zur Mittelungstiefe); die Berechnung "
                  f"verwendet die wirksame Geschwindigkeit v_eff = v · {h}/{length} = {v} m/s.",
                  "The groundwater flow acts only in the layers marked as aquifer "
                  f"({h} of {length} m down to the averaging depth); the calculation uses the "
                  f"effective velocity v_eff = v · {h}/{length} = {v} m/s.")]
    out = [T("In der Berechnung wirkt die Grundwasserströmung über die gesamte Sondenlänge.",
             "In the calculation the groundwater flow acts on the whole borehole length.")]
    now = g.get("gw_now")
    if now:
        h, length = _metres_text(now.get("gw_aquifer")), _metres_text(now.get("gw_depth"))
        v = de(now.get("gw_effective"))
        out.append(T("Dieses Ergebnis wurde mit v über die gesamte Sondenlänge berechnet; eine "
                     "neue Berechnung verwendet nur die als Grundwasserleiter markierten "
                     f"Schichten ({h} von {length} m): v_eff = {v} m/s.",
                     "This result was calculated with v over the whole borehole length; a new "
                     "calculation uses only the layers marked as aquifer "
                     f"({h} of {length} m): v_eff = {v} m/s."))
    return out


def _merged_rows(w, rows_of) -> list:
    """Rows of a table that describes the shared ground or the inputs once: with k ≥ 2
    systems a row that differs between them is repeated per system, its name followed by
    "(system)"."""
    lists = [rows_of(f) for f in w.fs]
    if not w.multi:
        return lists[0]
    labels = []
    for rows in lists:
        for row in rows:
            if row[0] not in labels:
                labels.append(row[0])
    out = []
    for label in labels:
        found = [(name, row) for name, rows in zip(w.names, lists) for row in rows
                 if row[0] == label]
        values = [tuple(row[1:]) for _name, row in found]
        if len(found) == len(lists) and all(value == values[0] for value in values):
            out.append(found[0][1])
        else:
            out.extend((f"{label} ({name})",) + tuple(row[1:]) for name, row in found)
    return out


def _technique_pairs(f) -> list:
    bhe, flow, hp, loads = f["bhe"], f["flow"], f["heat_pump"], f["loads"]
    s = loads["summary"]
    pump = None
    if s is not None and s.kind == demand_model.KIND_BUILDING:
        pump = demand_model.conversion_text(loads["demand"], lang=report_lang.code())
    elif s is not None:
        pump = T("Erdlast vorgegeben (COP/EER darin enthalten)",
                 "ground load given (COP/EER included)")
    if hp and (hp.get("scop") is not None or hp.get("seer") is not None):
        kind, scop, seer = hp["type"] or "", de(hp.get("scop")), de(hp.get("seer"))
        pump = (pump + "; " if pump else "") + T(
            f"Wärmepumpe {kind}: SCOP {scop}, SEER {seer}",
            f"heat pump {kind}: SCOP {scop}, SEER {seer}",
        ).replace("  ", " ")
    return [
        (T("Wärmepumpe (COP / JAZ, EER)", "Heat pump (COP / SPF, EER)"), pump),
        (T("Sonde", "BHE"), bhe["type_name"] or bhe["type_de"]),
        (T("Rohrabstand", "Pipe distance"), bhe["pipe"]),
        (T("Verpressung λ", "Grout λ"),
         de(bhe["grout_lambda"], 2, "W/(m·K)") if bhe["grout_lambda"] else None),
        (T("Fluid", "Fluid"), _fluid_text(bhe)),
        (T("Volumenstrom", "Flow rate"), _flow_text(flow)),
        (T("Spreizung", "Temperature spread"), _spread_text(flow)),
    ]


def _method_text(f, *, short=False) -> str:
    """R.4: the calculation chain."""
    sw, method, loads = f["software"], f["method"], f["loads"]
    app = sw.get("app") or T("Programmstand unbekannt", "program version unknown")
    core = sw.get("core") or T("unbekannt", "unknown")
    if loads["kind"] == demand_model.KIND_BUILDING:
        first = (T("Gebäudelast → Erdreichlast (", "building load → ground load (")
                 + (loads["conversion_de"] or "–") + ")")
    else:
        first = T("Erdreichlast (direkt vorgegeben)", "ground load (given directly)")
    resolution, model = loads["resolution_de"] or "–", method["model_short"]
    chain = [first, T(f"Lastprofil ({resolution})", f"load profile ({resolution})"),
             T(f"thermisches Modell ({model})", f"thermal model ({model})")]
    if method["optimized"]:
        goal = method["goal"] or T("Sondenlänge", "borehole length")
        chain.append(T(f"Optimierung ({goal})", f"optimization ({goal})"))
    years = f["result"]["period"] or method["years"]
    if years:
        chain.append(T(f"Simulation über {years} Jahre", f"simulation over {years} years"))
    else:
        chain.append(T("Simulation", "simulation"))
    checks = ["T_min", "T_max"]
    if f["limits"].get("dt_max") is not None:
        checks.append(T("ΔT an der Grundstücksgrenze", "ΔT at the property boundary"))
    chain.append(T("Grenzwertprüfung (", "limit check (") + ", ".join(checks) + ")")
    text = T(f"Berechnet mit OptiGeoS ({app}; Rechenkern {core}). Kette: ",
             f"Calculated with OptiGeoS ({app}; computation core {core}). Chain: ")
    text += " → ".join(chain) + "."
    if short:
        return text
    step = method["step_h"]
    text += T(f" Modell: {method['model_de']}.", f" Model: {method['model_de']}.")
    if step:
        text += T(f" Zeitschritt {de(step)} h", f" Time step {de(step)} h")
        if method["profile_h"] and method["profile_h"] != step:
            profile = de(method["profile_h"])
            text += T(f" (Lastprofil {profile} h je Wert)",
                      f" (load profile {profile} h per value)")
        text += "."
    if f["ground"]["gw_on"]:
        text += T(" Die Sonden werden in ihrer Lage berechnet; ihre gegenseitige thermische "
                  "Beeinflussung und die Grundwasserströmung sind im Modell enthalten.",
                  " The BHEs are calculated in their positions; their mutual thermal influence "
                  "and the groundwater flow are included in the model.")
    else:
        text += T(" Die Sonden werden in ihrer Lage berechnet; ihre gegenseitige thermische "
                  "Beeinflussung ist im Modell enthalten.",
                  " The BHEs are calculated in their positions; their mutual thermal influence "
                  "is included in the model.")
    if method["optimized"]:
        bounds = ""
        if method["l_min"] is not None and method["l_max"] is not None:
            low, high = de(method["l_min"]), de(method["l_max"])
            bounds = T(f" zwischen {low} m und {high} m", f" between {low} m and {high} m")
        text += T(f" Die Sondenlänge wurde iterativ{bounds} so bestimmt, dass alle Grenzwerte "
                  "eingehalten werden; die Simulation der Endanordnung prüft das Ergebnis.",
                  f" The borehole length was determined iteratively{bounds} so that all limits "
                  "are met; the simulation of the final layout checks the result.")
    else:
        text += T(" Sondenanordnung und -länge sind vorgegeben; die Simulation prüft sie gegen "
                  "die Grenzwerte.",
                  " The BHE layout and length are given; the simulation checks them against the "
                  "limits.")
    return text


def _joint_sentence(w) -> str:
    """The sentence of a joint run in the method chapters."""
    if not w.joint:
        return ""
    names = _names([str(row["index"]) for row in w.rows if row["joint"]])
    return T(f"Die EWS-Anlagen {names} wurden gemeinsam in einem Modell berechnet; ihre "
             "gegenseitige thermische Beeinflussung über den gemeinsamen Untergrund ist "
             "enthalten.",
             f"The BHE systems {names} were calculated together in one model; their mutual "
             "thermal influence through the shared ground is included.")


def _peak_step_note(sim) -> str:
    """The note of a joint run whose peaks at the start of a month lie on a coarse common
    time step (``metadata["peak_step"]``, ``count`` > 0; "" otherwise)."""
    info = (getattr(sim, "metadata", None) or {}).get("peak_step") or {}
    try:
        count = int(info.get("count") or 0)
        step = float(info.get("step_h"))
    except (TypeError, ValueError):
        return ""
    if count <= 0:
        return ""
    kinds = T(rb._PEAK_KINDS_DE, rb._PEAK_KINDS_EN)  # pylint: disable=protected-access
    named = []
    for pair in info.get("events") or []:
        try:
            kind, month = int(pair[0]), int(pair[1])
        except (TypeError, ValueError, IndexError):
            continue
        named.append(f"{kinds.get(kind, T('Spitzenlast', 'peak load'))} {report_lang.month(month)}")
    events = "; ".join(named[:3]) + ("; …" if len(named) > 3 else "")
    hours = f"{step:g}"
    if events:
        return T(f"Spitzenlasten am Monatsanfang ({events}) liegen auf einem gemeinsamen "
                 f"{hours}-h-Zeitschritt: Ihre Austrittstemperaturen sind Näherungen (Abweichung "
                 "bis zu einigen Zehntel Kelvin).",
                 f"Peaks at the start of a month ({events}) lie on a {hours}-h common time step: "
                 "their outlet temperatures are approximate (up to a few tenths of a kelvin).")
    return T(f"Spitzenlasten am Monatsanfang liegen auf einem gemeinsamen {hours}-h-Zeitschritt: "
             "Ihre Austrittstemperaturen sind Näherungen (Abweichung bis zu einigen Zehntel "
             "Kelvin).",
             f"Peaks at the start of a month lie on a {hours}-h common time step: their outlet "
             "temperatures are approximate (up to a few tenths of a kelvin).")


# ---------------------------------------------------------------------------
# the title block and the footer
# ---------------------------------------------------------------------------
def _document_name(document) -> str:
    return T("Bericht", "Report") if document == report_outline.BERICHT else T("Kurzbericht",
                                                                               "Short report")


def _title(w: _Writer):
    f, d = w.f, w.d
    company = str(d.get("company") or "").strip()
    if company:
        company_html = _esc(company)
    elif w.gaps:
        company_html = f'<span class="todo">{T("[Firma]", "[Company]")}</span>'
    else:
        company_html = ""
    systems = ", ".join(w.names) if w.multi else f["array_name"]
    bits = [_esc(f["meta"]["name"] or T("Projekt", "Project")), _esc(systems)]
    if f["calculated"]:
        calculated = _esc(f["calculated"])
        bits.append(T(f"Berechnung vom {calculated}", f"Calculated on {calculated}"))
    variant = _esc(f["variant_name"])
    bits.append(T(f"Variante: {variant}", f"Variant: {variant}"))
    date = str(d.get("doc_date") or "").strip() or f["today"]
    status = report_details.status_text(d.get("status"))
    heads = T(["Firma", "Version", "Stand", "Status"], ["Company", "Version", "Date", "Status"])
    version = _esc(d.get("doc_version") or "–")
    w.add(
        '<div class="titlebar">'
        + (f'<div class="company">{company_html}</div>' if company_html else "")
        + f"<h1>{_esc(report_outline.document_title(w.document))}</h1>"
        + f'<div class="sub">{" · ".join(bits)}</div></div>'
    )
    w.add(
        '<table class="titletable"><thead><tr>'
        + "".join(f"<th>{_esc(h)}</th>" for h in heads)
        + "</tr></thead><tbody><tr>"
        f"<td>{_esc(company) if company else '–'}</td><td>{version}</td>"
        f"<td>{_esc(date)}</td><td>{_esc(status)}</td></tr></tbody></table>"
    )
    meta = f["meta"]
    w.add(rb._kv([  # pylint: disable=protected-access
        (T("Projekt", "Project"), meta["name"]),
        (T("Auftraggeber", "Client"), meta["customer"]),
        (T("Adresse", "Address"), meta["address"]),
        (T("Projektnummer", "Project number"), meta["number"]),
        (T("EWS-Anlagen", "BHE systems") if w.multi else T("EWS-Anlage", "BHE system"), systems),
        (T("Standort (WGS 84)", "Location (WGS 84)"), meta["location"]),
        (T("Bearbeitet", "Prepared by"), str(d.get("author") or "").strip() or None),
    ]))


def _footer(w: _Writer):
    f, d = w.f, w.d
    status = report_details.status_text(d.get("status"))
    title = _document_name(w.document)
    name = _esc(f["meta"]["name"] or T("Projekt", "Project"))
    version = _esc(d.get("doc_version") or "–")
    created, status = _esc(f["created"]), _esc(status)
    w.add(T(
        f"<footer>OptiGeoS · {name} · {title} · Version {version} · {status} · erstellt am "
        f"{created}</footer>",
        f"<footer>OptiGeoS · {name} · {title} · Version {version} · {status} · created on "
        f"{created}</footer>",
    ))


def _running_footer(project, details, document) -> str:
    """The running footer's text (bottom left of every page): project · document ·
    version · status, the project name cut to :data:`FOOTER_NAME_MAX` characters."""
    meta = (project or {}).get("meta") or {}
    name = str(meta.get("name") or "").strip() or T("Projekt", "Project")
    if len(name) > FOOTER_NAME_MAX:
        name = name[: FOOTER_NAME_MAX - 1].rstrip() + "…"
    status = report_details.status_text(details.get("status"))
    version = str(details.get("doc_version") or "–")
    return f"{name} · {_document_name(document)} · Version {version} · {status}"


# ---------------------------------------------------------------------------
# Bericht
# ---------------------------------------------------------------------------
def _systems_table(w):
    """"EWS-Anlagen im Projekt": every system with its role in the report and its key
    data (when the project or the run has more than one system)."""
    if len(w.rows) < 2:
        return
    rows = []
    for row in w.rows:
        if row["in_run"] and row["joint"]:
            calc = (T("Optimierung (gemeinsam)", "optimization (joint)") if row["role"] == "opt"
                    else T("Simulation (gemeinsam)", "simulation (joint)"))
        elif row["in_run"]:
            calc = (T("Optimierung", "optimization") if row["role"] == "opt"
                    else T("Simulation", "simulation"))
        else:
            calc = T("nicht gemeinsam berechnet", "not calculated together")
        size = None
        if row["n"] and row["length"] is not None:
            size = f"{row['n']} × {de(row['length'])} m"
        years = None
        if row["years"]:
            years = str(row["years"])
            if row["start"]:
                years = T(f"{row['years']} (ab Jahr {row['start']})",
                          f"{row['years']} (from year {row['start']})")
        temps = None
        if row["t_min"] is not None and row["t_max"] is not None:
            temps = f"{de(row['t_min'], 2)} / {de(row['t_max'], 2)}"
        verdict = None
        if row["verdict"]:
            verdict = _verdict_html({"overall": row["overall"], "verdict": row["verdict"]})
        rows.append((
            row["name"],
            T("vollständig", "in full") if row["reported"] else T("Nachbaranlage", "neighbour"),
            calc,
            size,
            years,
            temps,
            verdict,
        ))
    w.table(T("EWS-Anlagen im Projekt", "BHE systems in the project"),
            T(["EWS-Anlage", "Im Bericht", "Berechnung", "Sonden × Tiefe", "Betriebsjahre",
               "T_min / T_max [°C]", "Bewertung"],
              ["BHE system", "In the report", "Calculation", "BHEs × depth", "Operating years",
               "T_min / T_max [°C]", "Assessment"]),
            rows)


def _validity_lines(w) -> list:
    """The further validity conditions of the report details (one per line)."""
    return [line.strip() for line in str(w.d.get("validity") or "").splitlines() if line.strip()]


def _validity_box(w, title, groups):
    """The box of the validity conditions (``groups``: ``[(system name, items)]``): with
    one system a list, with k ≥ 2 the conditions shared by every system under "Alle
    EWS-Anlagen" and each system's own under its name (``p.vsys``)."""
    extra = _validity_lines(w)
    if not w.multi:
        lines = list(groups[0][1] if groups else []) + extra
        if not lines:
            return
        w.add(f'<div class="validity"><div class="vtitle">{_esc(title)}</div>{_ul(lines)}</div>')
        return
    first = list(groups[0][1]) if groups else []
    shared = [item for item in first if all(item in items for _name, items in groups[1:])]
    shared += [line for line in extra if line not in shared]
    parts = []
    if shared:
        parts.append(f'<p class="vsys"><b>{_esc(T("Alle EWS-Anlagen", "All BHE systems"))}</b></p>'
                     + _ul(shared))
    for name, items in groups:
        own = [item for item in items if item not in shared]
        if own:
            parts.append(f'<p class="vsys"><b>{_esc(name)}</b></p>' + _ul(own))
    if parts:
        boxes = "".join(parts)
        w.add(f'<div class="validity"><div class="vtitle">{_esc(title)}</div>{boxes}</div>')


def _b1(w: _Writer):
    f = w.f
    w.heading("b1_summary")
    if any(not x["result"]["has_result"] for x in w.fs):
        w.note(T("Es liegt keine berechnete Simulation vor. Der Bericht enthält die Eingangsdaten "
                 "und die geplante Anordnung; Ergebnisse und Bewertung fehlen.",
                 "No calculated simulation is available. The report contains the input data and "
                 "the planned layout; results and evaluation are missing."),
               T("Hinweis:", "Note:"))
    if w.multi:
        w.text(_lead_sentence(w))
    w.texts([_result_sentence(x) for x in w.fs])
    w.text(_neighbour_sentence(w))
    w.user("task")
    blocks = [(name, x["validity"][:3]) for name, x in zip(w.names, w.fs)]
    if any(items for _name, items in blocks):
        w.p(T("<b>Wesentliche Randbedingungen:</b>", "<b>Main boundary conditions:</b>"))
        if w.multi:
            for name, items in blocks:
                if items:
                    w.p(f"<b>{_esc(name)}:</b>")
                    w.add(_ul(items))
        else:
            w.add(_ul(blocks[0][1]))
    open_points = len(w.d.get("open_points") or [])
    number = w.numbers.get("b11_conclusion")
    w.text(T(f"Offene Punkte: {open_points}" + (f" (Kapitel {number})." if number else "."),
             f"Open points: {open_points}" + (f" (chapter {number})." if number else ".")))
    caption = T("Ergebnisblock", "Result block")
    if w.multi:
        w.kv_systems(caption, [_result_rows(x) for x in w.fs], part="b1_result", keep_empty=True)
    else:
        w.table(caption, T(["Kenngröße", "Wert"], ["Parameter", "Value"]), _result_rows(f),
                part="b1_result", widths=["45%", "55%"])
    if w.has("b1_site_small"):
        _site_figure(w, report_outline.title("b1_site_small"), "b1_site_small", size=(4.4, 3.3),
                     compact=True)


def _b2(w: _Writer):
    d = w.d
    w.heading("b2_basis")
    w.sub(T("Aufgabenstellung", "Task"))
    w.user("task")
    w.sub(T("Untersuchungsumfang, Datenstand und Annahmen", "Scope, data status and assumptions"))
    w.user("scope")
    if not w.has("b2_documents"):
        return
    documents = d.get("documents") or []
    if documents:
        w.table(T("Unterlagenverzeichnis", "List of documents"),
                T(["Unterlage", "Herausgeber", "Stand", "Verwendung"],
                  ["Document", "Issuer", "Date", "Use"]),
                [(row.get("title"), row.get("issuer"), row.get("date"), row.get("use"))
                 for row in documents], part="b2_documents")
    else:
        w.muted(T("Keine Unterlagen erfasst (Berichtsangaben).",
                  "No documents entered (report details)."))
    w.table(T("Status der Eingangsdaten", "Status of the input data"),
            T(["Eingangsdaten", "Herkunft", "Stand"], ["Input data", "Origin", "Date"]),
            _merged_rows(w, lambda x: x["inputs_status"]), part="b2_documents")


def _per_system(w, values) -> str | None:
    """One value of a site table for every reported system: the value itself with one
    system, else "name: value; …" (None when no system has one)."""
    if not w.multi:
        return values[0] if values else None
    shown = [f"{name}: {value}" for name, value in zip(w.names, values) if value]
    return "; ".join(shown) or None


def _b3(w: _Writer):
    f = w.f
    w.heading("b3_site")
    w.user("site")
    meta, nb = f["meta"], f["neighbours"]
    bits = []
    if meta["location"]:
        address = f" ({meta['address']})" if meta["address"] else ""
        bits.append(T(f"Der Standort liegt bei {meta['location']}{address}.",
                      f"The site is located at {meta['location']}{address}."))
    areas = [de(x["positions"]["area_m2"], 0) if x["positions"]["area_m2"] else None for x in w.fs]
    if w.multi:
        listed = "; ".join(f"{name}: {area} m²" for name, area in zip(w.names, areas) if area)
        if listed:
            bits.append(T(f"Die verfügbaren Flächen für die Sondenfelder betragen {listed}.",
                          f"The areas available for the BHE fields are {listed}."))
    elif areas[0]:
        bits.append(T(f"Die verfügbare Fläche für das Sondenfeld beträgt {areas[0]} m².",
                      f"The area available for the BHE field is {areas[0]} m²."))
    count = max(nb["systems"], len(w.fs))
    bits.append(T(f"Das Projekt umfasst {count} EWS-Anlage(n).",
                  f"The project comprises {count} BHE system(s)."))
    joint_names = [row["name"] for row in w.rows if row["joint"]]
    if w.multi and w.joint:
        names = _names(joint_names)
        bits.append(T(f"Gemeinsam berechnet wurden: {names}.", f"Calculated together: {names}."))
    elif nb["joint"]:
        bits.append(T("Gemeinsam berechnet mit: ", "Calculated together with: ")
                    + ", ".join(nb["joint"]) + ".")
    elif nb["others"]:
        bits.append(T("Die weiteren EWS-Anlagen des Projekts wurden nicht gemeinsam mit dieser "
                      "berechnet.",
                      "The other BHE systems of the project were not calculated together with "
                      "this one."))
    w.text(" ".join(bits))
    coords = None
    if meta["crs"] and meta["east"] is not None:
        east, north = de(meta["east"], 1), de(meta["north"], 1)
        coords = T(f"Ostwert {east} m, Nordwert {north} m", f"easting {east} m, northing {north} m")
    if w.multi:
        others = [row["name"] for row in w.neighbours]
        neighbours = ", ".join(others) or T("keine", "none")
    else:
        neighbours = (", ".join(nb["joint"]) or ", ".join(o["name"] for o in nb["others"])
                      or T("keine", "none"))
    edges = []
    for x in w.fs:
        xr = x["result"]
        edge = None
        if xr["boundary_distance"] is not None:
            edge = f"{de(xr['boundary_distance'])} m"
            if xr["edge_m"] is not None:
                smallest = de(xr["edge_m"], 2)
                edge += T(f" (kleinster Abstand einer Sonde zur Fläche: {smallest} m)",
                          f" (smallest distance of a BHE to the area: {smallest} m)")
        edges.append(edge)
    crs_label = (T(f"Koordinaten ({meta['crs']})", f"Coordinates ({meta['crs']})") if meta["crs"]
                 else T("Koordinaten", "Coordinates"))
    w.kv(T("Standortdaten", "Site data"), [
        (T("Standort (WGS 84)", "Location (WGS 84)"), meta["location"]),
        (crs_label, coords),
        (T("Adresse", "Address"), meta["address"]),
        (T("Fläche", "Area"), _per_system(w, [f"{a} m²" if a else None for a in areas])),
        (T("Grenzabstand", "Property distance"), _per_system(w, edges)),
        (T("Nachbaranlagen", "Neighbouring systems"), neighbours),
    ], keep_empty=True)
    _systems_table(w)
    if w.has("b3_site_plan"):
        _site_figure(w, report_outline.title("b3_site_plan"), "b3_site_plan")
    if w.has("b3_overview_map"):
        missing = [False]
        others = _site_others(w)
        pos = f["positions"]
        key = (_digest(pos["xy"], pos["rings"], repr(pos["georef"]), _area_color(f),
                       [(o.xy, o.rings, o.color, o.muted) for o in others]),)
        drawn = w.figure(lambda: _fig_overview(f, missing, others),
                         report_outline.title("b3_overview_map"), "b3_overview_map", key=key)
        if not drawn and len(f["positions"]["xy"]):
            w.muted(T(OVERVIEW_MISSING, OVERVIEW_MISSING_EN))


def _b4_texts(w, f) -> list:
    """The paragraphs of chapter 4 of one system: BHEs, bore, grout, fluid, hydraulics; the
    heat pump; the operating mode."""
    bhe, r, hp, loads = f["bhe"], f["result"], f["heat_pump"], f["loads"]
    s = loads["summary"]
    lines = []
    if r["n_bhe"]:
        length = (T(f" mit je {de(r['length'])} m Länge", f" of {de(r['length'])} m each")
                  if r["length"] is not None else "")
        kind = (T(f", Typ {bhe['type_name']}", f", type {bhe['type_name']}")
                if bhe["type_name"] else "")
        lines.append(T(f"Sonden: {r['n_bhe']} {bhe['type_de']}-Sonden",
                       f"BHEs: {r['n_bhe']} {bhe['type_de']} BHEs") + length + kind + ".")
    if bhe["d_b_mm"]:
        lines.append(T(f"Bohrung: Durchmesser {de(bhe['d_b_mm'])} mm.",
                       f"Borehole: diameter {de(bhe['d_b_mm'])} mm."))
    if bhe["grout_lambda"]:
        grout = de(bhe["grout_lambda"], 2)
        name = f" ({bhe['grout_name']})" if bhe["grout_name"] else ""
        lines.append(T(f"Verfüllung: λ = {grout} W/(m·K){name}.",
                       f"Grout: λ = {grout} W/(m·K){name}."))
    fluid = _fluid_text(bhe) or T("Projektangabe", "project input")
    if bhe["freezing"] is None:
        freezing = T("Gefrierpunkt nicht angegeben", "freezing point not given")
    else:
        freezing = T(f"Gefrierpunkt {de(bhe['freezing'])} °C",
                     f"freezing point {de(bhe['freezing'])} °C")
    lines.append(T(f"Wärmeträger: {fluid} ({freezing}).", f"Heat carrier: {fluid} ({freezing})."))
    hyd = T(f"Hydraulik: {f['flow']['entered']}", f"Hydraulics: {f['flow']['entered']}")
    if bhe["flow_config_de"]:
        hyd += T(f"; Doppel-U-Anschluss der Vorläufe {bhe['flow_config_de']}",
                 f"; double-U connection of the supply pipes {bhe['flow_config_de']}")
    lines.append(hyd + ".")
    out = [" ".join(lines)]
    if hp:
        text = T("Wärmepumpe: ", "Heat pump: ") + (hp["type"] or T("Projektangabe",
                                                                     "project input"))
        if hp.get("scop") is not None:
            text += f", SCOP {de(hp['scop'])}"
        if hp.get("seer") is not None:
            text += f", SEER {de(hp['seer'])}"
        text += T(f"; Umwälzpumpe {hp['pump_mode_de']}.",
                  f"; circulation pump {hp['pump_mode_de']}.")
        out.append(text)
    else:
        out.append(None)  # the gap of the heat pump (a draft)
    if s is not None:
        if s.kind == demand_model.KIND_BUILDING:
            modes = []
            if (s.annual.get("heat") or 0) > 0:
                modes.append(T("Heizen", "heating"))
            if (s.annual.get("cool") or 0) > 0:
                cooling = T("Kühlen", "cooling")
                if loads["cooling_de"]:
                    cooling += f" ({loads['cooling_de']})"
                modes.append(cooling)
            if s.dhw_on:
                modes.append(T("Warmwasser", "domestic hot water"))
            out.append(T("Betriebsweise: ", "Operating mode: ") + (", ".join(modes) or "–") + ".")
        else:
            out.append(T("Betriebsweise: Erdlast vorgegeben (Wärmeentzug und Wärmeeintrag des "
                         "Sondenfeldes).",
                         "Operating mode: ground load given (heat extraction and heat injection "
                         "of the BHE field)."))
    return out


def _b4_write_texts(w, texts):
    w.text(texts[0])
    if texts[1] is not None:
        w.text(texts[1])
    elif w.gaps:
        w.add(T('<p class="todo">[Angaben ergänzen: Wärmepumpe (Fenster Wärmepumpe)]</p>',
                '<p class="todo">[To be completed: heat pump (window Heat pump)]</p>'))
    for text in texts[2:]:
        w.text(text)


def _bhe_pairs(f) -> list:
    bhe, r = f["bhe"], f["result"]
    fluid = _fluid_text(bhe) or T("Projektangabe", "project input")
    return [
        (T("Sondentyp", "BHE type"), bhe["type_name"] or bhe["type_de"]),
        (T("Rohr d_a × s", "Pipe d_a × s"), f"{de(bhe['d_a_mm'])} × {de(bhe['s_mm'])} mm"
         if bhe["d_a_mm"] and bhe["s_mm"] else None),
        (T("Wärmeleitfähigkeit Rohr", "Thermal conductivity of the pipe"),
         de(bhe["pipe_lambda"], 2, "W/(m·K)") if bhe["pipe_lambda"] else None),
        (T("Rohrabstand", "Pipe distance"), bhe["pipe"]),
        (T("Bohrlochdurchmesser", "Borehole diameter"),
         de(bhe["d_b_mm"], None, "mm") if bhe["d_b_mm"] else None),
        (T("Doppel-U-Anschluss", "Double-U connection"), bhe["flow_config_de"]),
        (T("Sondenlänge", "Borehole length"),
         de(r["length"], None, "m") if r["length"] is not None else None),
        (T("Verfüllung", "Grout"), bhe["grout_name"]),
        (T("Verfüllung λ", "Grout λ"),
         de(bhe["grout_lambda"], 2, "W/(m·K)") if bhe["grout_lambda"] else None),
        (T("Verfüllung cᵥ", "Grout cᵥ"),
         de(bhe["grout_cv"], 2, "MJ/(m³·K)") if bhe["grout_cv"] else None),
        (T("Wärmeträgerfluid", "Heat carrier fluid"), fluid),
        (T("Fluid λ", "Fluid λ"),
         de(bhe["fluid_lambda"], 3, "W/(m·K)") if bhe["fluid_lambda"] else None),
        (T("Fluid c_p", "Fluid c_p"),
         de(bhe["fluid_cp"], 0, "J/(kg·K)") if bhe["fluid_cp"] else None),
        (T("Fluid ρ", "Fluid ρ"),
         de(bhe["fluid_rho"], 0, "kg/m³") if bhe["fluid_rho"] else None),
        (T("Gefrierpunkt", "Freezing point"),
         de(bhe["freezing"], None, "°C") if bhe["freezing"] is not None
         else T("nicht angegeben", "not given")),
    ]


def _heat_pump_pairs(f) -> list:
    hp = f["heat_pump"]
    if not hp:
        return []

    def unit(key, text):
        return None if hp[key] is None else de(hp[key], None, text)

    return [
        (T("Wärmepumpe", "Heat pump"), hp["type"]),
        (T("Kälteleistung", "Cooling capacity"), unit("cooling_kw", "kW")),
        (T("Sole-Durchfluss max.", "Brine flow max."), unit("flow_max", "m³/h")),
        (T("Sole-Durchfluss opt.", "Brine flow opt."), unit("flow_opt", "m³/h")),
        ("SCOP", unit("scop", "")),
        ("SEER", unit("seer", "")),
        (T("Restförderhöhe Umwälzpumpe", "Residual head of the circulation pump"),
         unit("head_kpa", "kPa")),
        (T("Leistungsaufnahme Verdichter", "Compressor power input"), unit("compressor_kw", "kW")),
        (T("Vollbenutzungsstunden", "Full-load hours"), unit("full_load_hours", "h/a")),
        (T("Umwälzpumpe", "Circulation pump"), hp["pump_mode_de"]),
    ]


def _geometry_note(w, f, name=None):
    if f["bhe"]["geometry_valid"] is False:
        text = T("Die Sondengeometrie wurde als ungültig markiert (siehe Sondenfenster).",
                 "The BHE geometry was marked as not valid (see the BHE window).")
        w.note(f"{name}: {text}" if name else text, T("Hinweis:", "Note:"))


def _cross_sections(w):
    """The cross section of each distinct BHE geometry of the reported systems."""
    drawn_for = []
    for name, f in zip(w.names, w.fs):
        bhe = f["bhe"]
        geometry = (bhe["d_a_mm"], bhe["pipe_value_used"], bhe["d_b_mm"], bhe["layout"],
                    bhe["pipe_definition_used"])
        known = next((entry for entry in drawn_for if entry[0] == geometry), None)
        if known is not None:
            known[1].append(name)
            continue
        drawn_for.append((geometry, [name], f))
    for _geometry, names, f in drawn_for:
        drawn = None
        try:
            drawn = _cross_section_b64(f["bhe"])
        except Exception:
            _log.warning("the cross section of the report could not be drawn", exc_info=True)
        if drawn is None:
            continue
        caption = report_outline.title("b4_cross_section")
        if f["bhe"]["pipe"]:
            caption += T(f"; Rohrabstand {f['bhe']['pipe']}", f"; pipe distance {f['bhe']['pipe']}")
        if w.multi:
            caption += f" ({', '.join(names)})"
        w.image(drawn[0], drawn[1], caption, "b4_cross_section")


def _b4(w: _Writer):
    w.heading("b4_system")
    if not w.multi:
        f = w.f
        _b4_write_texts(w, _b4_texts(w, f))
        w.kv(T("Sondendaten", "BHE data"), _bhe_pairs(f))
        if f["heat_pump"]:
            w.kv(T("Wärmepumpendaten", "Heat pump data"), _heat_pump_pairs(f))
        _geometry_note(w, f)
    else:
        for name, f in zip(w.names, w.fs):
            w.system_heading(name)
            _b4_write_texts(w, _b4_texts(w, f))
            _geometry_note(w, f)
        w.sub(T("Kenndaten der EWS-Anlagen", "Key data of the BHE systems"))
        w.kv_systems(T("Sondendaten", "BHE data"), [_bhe_pairs(f) for f in w.fs])
        if any(f["heat_pump"] for f in w.fs):
            w.kv_systems(T("Wärmepumpendaten", "Heat pump data"),
                         [_heat_pump_pairs(f) for f in w.fs])
    if w.has("b4_cross_section"):
        _cross_sections(w)


def _ground_text(w) -> str:
    """The paragraph of chapter 5 on the ground (once; the averaging depth per system)."""
    f = w.f
    g = f["ground"]
    bits = []
    if g["layers"]:
        count, bottom = len(g["layers"]), de(g["layers"][-1]["bottom"])
        bits.append(T(f"Der Untergrund ist mit {count} Schichten bis {bottom} m beschrieben.",
                      f"The ground is described by {count} layers down to {bottom} m."))
    depths = [(name, x["ground"]["depth"]) for name, x in zip(w.names, w.fs)
              if x["ground"]["depth"]]
    if w.multi and len({depth for _name, depth in depths}) > 1:
        listed = ", ".join(f"{de(depth)} m ({name})" for name, depth in depths)
        bits.append(T(f"Für die Berechnung werden die Schichten gemittelt bis {listed}.",
                      f"For the calculation the layers are averaged down to {listed}."))
    elif g["depth"]:
        depth = de(g["depth"])
        bits.append(T(f"Für die Berechnung werden die Schichten bis {depth} m gemittelt.",
                      f"For the calculation the layers are averaged down to {depth} m."))
    if g["extension"] is not None:
        bottom, depth, material = g["extension"]
        material = material or "–"
        bits.append(T(f"Die Schichttabelle endet bei {de(bottom)} m; die tiefste Schicht "
                      f"({material}) wird bis {de(depth)} m verlängert.",
                      f"The layer table ends at {de(bottom)} m; the deepest layer ({material}) is "
                      f"extended down to {de(depth)} m."))
    if g["gradients"]:
        gradients = g["gradients"]
        bits.append(T("Die ungestörte Untergrundtemperatur folgt den Schichten (qGEO / λ je "
                      f"Schicht: {gradients.replace('.', ',')} mK/m).",
                      "The undisturbed ground temperature follows the layers (qGEO / λ per "
                      f"layer: {gradients} mK/m)."))
    elif g["qgeo"] and g["lam"]:
        gradient = de(g["qgeo"] / g["lam"] * 1000.0, 1)
        bits.append(T(f"Temperaturgradient qGEO / λ = {gradient} mK/m.",
                      f"Temperature gradient qGEO / λ = {gradient} mK/m."))
    if g["gw_on"]:
        velocity = de(g["gw_velocity"])
        # batch P1 (PE-08 / V-24): the direction as an azimuth
        direction = de(g.get("gw_azimuth"))
        compass = f"{g['gw_compass']}, " if g.get("gw_compass") else ""
        text = T(f"Grundwasserströmung: Wärmetransportgeschwindigkeit v = {velocity} m/s in "
                 f"Richtung {direction}° ({compass}Azimut)",
                 f"Groundwater flow: heat-transport velocity v = {velocity} m/s towards "
                 f"{direction}° ({compass}azimuth)")
        if g.get("gw_kf") is not None and g.get("gw_gradient") is not None:
            kf, gradient = de(g["gw_kf"]), de(g["gw_gradient"])
            darcy = de(g.get("gw_darcy"))
            text += T(f"; eingegeben als k_f = {kf} m/s und i = {gradient} (Darcy-"
                      f"Geschwindigkeit q = k_f · i = {darcy} m/s)",
                      f"; entered as k_f = {kf} m/s and i = {gradient} (Darcy velocity "
                      f"q = k_f · i = {darcy} m/s)")
        elif g.get("gw_darcy") is not None:
            darcy = de(g["gw_darcy"])
            text += T(f"; eingegeben als Darcy-Geschwindigkeit q = {darcy} m/s",
                      f"; entered as Darcy velocity q = {darcy} m/s")
        bits.append(text + ".")
        bits += _aquifer_sentences(g)
    else:
        bits.append(T("Eine Grundwasserströmung wird nicht berücksichtigt.",
                      "A groundwater flow is not considered."))
    if g["tlog"]:
        count = len(g["tlog"])
        bits.append(T(f"Ein gemessenes Temperaturprofil (T-Log, {count} Messpunkte) liegt vor; es "
                      "dient nur zur Information, die Berechnung verwendet T0 und den "
                      "Temperaturgradienten.",
                      f"A measured temperature profile (T-log, {count} measuring points) is "
                      "available; it is for information only, the calculation uses T0 and the "
                      "temperature gradient."))
    bits.append(T("Ein Thermal Response Test (TRT) ist im Projekt nicht erfasst.",
                  "A thermal response test (TRT) is not recorded in the project."))
    return " ".join(bits)


def _averaging_pairs(f) -> list:
    # pylint: disable-next=protected-access
    coupling = rb._coupling_text(f["states"], f["run"], f["array_index"], f["project"])
    pairs = list(f["ground"]["depth_rows"])
    if coupling:
        pairs.append((T("Kopplung mit anderen EWS-Anlagen", "Coupling with other BHE systems"),
                      coupling))
    return pairs


def _b5(w: _Writer):
    f = w.f
    w.heading("b5_geology")
    w.user("geology")
    g = f["ground"]
    w.text(_ground_text(w))
    w.table(T("Geothermische Kennwerte", "Geothermal parameters"),
            T(["Parameter", "Wert", "Einheit", "Quelle", "Unsicherheit"],
              ["Parameter", "Value", "Unit", "Source", "Uncertainty"]),
            _merged_rows(w, _geo_rows))
    layer_rows = []
    library = T(" (Bibliothek)", " (library)")
    for layer in g["layers"]:
        def value(v, source):
            if v is None:
                return "–"
            text = de(v, 2)
            return text if source == "project" else f"{text}{library}"
        layer_rows.append((
            f"{de(layer['top'])}–{de(layer['bottom'])}",
            de(layer["bottom"] - layer["top"]),
            layer["material"],
            value(layer["lam"], layer["lam_from"]),
            value(layer["cv"], layer["cv_from"]),
            T("ja", "yes") if layer["gw"] else T("nein", "no"),
        ))
    # the layers marked as aquifer: since batch P2 the flow acts only in them (v_eff = v · h_aq / L)
    w.table(T("Schichtenfolge", "Layer sequence"),
            T(["Tiefe [m]", "Mächtigkeit [m]", "Material", "λ [W/(m·K)]", "cᵥ [MJ/(m³·K)]",
               "grundwasserführend (markiert)"],
              ["Depth [m]", "Thickness [m]", "Material", "λ [W/(m·K)]", "cᵥ [MJ/(m³·K)]",
               "water-bearing (marked)"]),
            layer_rows)
    w.kv_systems(T("Mittelung der Bodenkennwerte", "Averaging of the ground properties"),
                 [_averaging_pairs(x) for x in w.fs])
    if w.has("b5_profile"):
        layers = [(l["top"], l["bottom"], l["material"], l["lam"]) for l in g["layers"]]
        key = (_digest(layers, g["t0"], g["profile"], g["tlog"]),)
        w.figure(lambda: _fig_profile(f), report_outline.title("b5_profile"), "b5_profile",
                 key=key)


def _loads_text(f) -> str:
    loads = f["loads"]
    s = loads["summary"]
    text = T(f"Lastart: {loads['kind_de']} ({loads['origin_de']})",
             f"Load type: {loads['kind_de']} ({loads['origin_de']})")
    if loads["resolution_de"]:
        text += f", {loads['resolution_de']}"
        if s is not None and s.stored_years > 1:
            text += T(f" für {s.stored_years} Jahre", f" for {s.stored_years} years")
    text += "."
    if loads["kind"] == demand_model.KIND_BUILDING:
        conversion = loads["conversion_de"] or "–"
        cooling, dhw = loads["cooling_de"] or "–", loads["dhw_de"] or "–"
        text += T(f" Umrechnung in die Erdreichlast: {conversion}; Kühlung: {cooling}; "
                  f"Warmwasser: {dhw}.",
                  f" Conversion to the ground load: {conversion}; cooling: {cooling}; domestic "
                  f"hot water: {dhw}.")
        peak = _heat_peak_text(loads)
        if peak:
            text += " " + peak
        text += T(" Gebäudeseite (Heizen, Kühlen, Warmwasser) und Untergrundseite "
                  "(Wärmeentzug, Wärmeeintrag) werden getrennt ausgewiesen; die Erdreichwerte "
                  "sind Nettowerte je Zeitschritt.",
                  " The building side (heating, cooling, domestic hot water) and the ground side "
                  "(heat extraction, heat injection) are shown separately; the ground values are "
                  "net values per time step.")
    else:
        text += T(" Die Daten sind die Erdreichlast und werden unverändert verwendet",
                  " The data are the ground load and are used unchanged")
        if loads["dhw_de"] and loads["dhw_de"] != T("nicht berücksichtigt", "not considered"):
            dhw = loads["dhw_de"]
            text += T(f"; Warmwasser: {dhw}", f"; domestic hot water: {dhw}")
        text += "."
        peak = _heat_peak_text(loads)
        if peak:
            text += " " + peak
    found = report_facts.free_cooling_sentence(loads.get("free_cooling"))
    if found:
        # batch P1 (V-23): the run's estimate replaces the planning assumption
        text += " " + found
    elif loads["free_cooling_limit"] is not None and loads["kind"] == demand_model.KIND_BUILDING:
        limit = de(loads["free_cooling_limit"])
        text += T(f" Planungsannahme: freie Kühlung bis {limit} °C Fluidtemperatur.",
                  f" Planning assumption: free cooling up to a fluid temperature of {limit} °C.")
    return text


def _heat_peak_text(loads) -> str:
    """What the heating peaks of the monthly table mean while hot water is on (batch P1,
    V-05a): "Heizspitzen: Gebäudeheizlast, Warmwasser addiert." or "Heizspitzen:
    Wärmepumpenleistung inkl. Warmwasser." (a ground load: the ground load's words); ""
    without hot water or without a heating peak."""
    meaning = loads.get("heat_peak_dhw")
    if meaning is None:
        return ""
    if loads["kind"] == demand_model.KIND_BUILDING:
        if meaning == "included":
            return T("Heizspitzen: Wärmepumpenleistung inkl. Warmwasser.",
                     "Heating peaks: heat pump capacity incl. domestic hot water.")
        return T("Heizspitzen: Gebäudeheizlast, Warmwasser addiert.",
                 "Heating peaks: building heating load, domestic hot water added.")
    if meaning == "included":
        return T("Heizspitzen: Erdlast inkl. Warmwasser.",
                 "Heating peaks: ground load incl. domestic hot water.")
    return T("Heizspitzen: Erdlast, Warmwasser addiert.",
             "Heating peaks: ground load, domestic hot water added.")


def _monthly_without_peaks(f) -> bool:
    s = f["loads"]["summary"]
    return bool(s is not None and s.hours_per_value == demand_model.MONTH_HOURS
                and any(s.peak_w.get(key) is None for key in ("extraction", "injection")))


def _monthly_figure(w, part, caption, size):
    w.figure(lambda: _fig_monthly(w, size=size), caption, part, key=_monthly_key(w, size))


def _b6(w: _Writer):
    w.heading("b6_loads")
    w.user("building")
    w.texts([_loads_text(f) for f in w.fs])
    groups = [(name, _energy_rows(f), None) for name, f in zip(w.names, w.fs)]
    headers = T(_ENERGY_HEADERS, _ENERGY_HEADERS_EN)
    if any(rows for _name, rows, _c in groups):
        w.table_systems(T("Energiebilanz (Jahr 1)", "Energy balance (year 1)"), headers, groups)
        if any(_monthly_without_peaks(f) for f in w.fs):
            w.muted(T("Monatswerte: Ein Monatsmittel ist keine Leistungsspitze. Spitze und "
                      "Volllaststunden stehen nur bei Spitzenlasten der Monatstabelle; ohne sie "
                      "setzt die Berechnung keine Lastspitzen an.",
                      "Monthly values: a monthly mean is not a peak power. Peak and full-load "
                      "hours are given only with peak loads of the monthly table; without them "
                      "the calculation applies no load peaks."))
    else:
        w.muted(T("Kein Lastprofil erfasst.", "No load profile entered."))
    for name, f in zip(w.names, w.fs):
        demand = f["loads"]["demand"]
        if monthly_table.has_peaks(demand) and monthly_table.peak_problem(demand, f["years"]):
            # batch P1 (V-19): the inputs check is called "Zusammenfassung" / "Summary"
            text = T("Mindestens eine Spitzenlast der Monatstabelle verletzt eine Regel (siehe "
                     "Zusammenfassung); so startet die Berechnung nicht.",
                     "At least one peak load of the monthly table breaks a rule (see the "
                     "summary); the calculation does not start like this.")
            w.note(f"{name}: {text}" if w.multi else text, T("Hinweis:", "Note:"))
    if w.has("b6_monthly"):
        _monthly_figure(w, "b6_monthly", report_outline.title("b6_monthly"),
                        (rb._PAGE_WIDTH_IN, 2.5))  # pylint: disable=protected-access


def _parameter_pairs(f) -> list:
    method, ground, sw = f["method"], f["ground"], f["software"]
    bounds = None
    if method["optimized"] and method["l_min"] is not None and method["l_max"] is not None:
        bounds = f"{de(method['l_min'])} / {de(method['l_max'])} m"
    app = sw.get("app") or T("Programmstand unbekannt", "program version unknown")
    core = sw.get("core") or T("unbekannt", "unknown")
    years = f["result"]["period"] or method["years"]
    return [
        ("Software", T(f"OptiGeoS ({app}); Rechenkern {core}",
                       f"OptiGeoS ({app}); computation core {core}")),
        (T("Modell", "Model"), method["model_de"]),
        (T("Zeitschritt", "Time step"),
         de(method["step_h"], None, "h") if method["step_h"] else None),
        (T("Lastprofil", "Load profile"), f["loads"]["resolution_de"]),
        (T("Simulationszeitraum", "Simulation period"),
         T(f"{years} Jahre", f"{years} years") if years else None),
        (T("Mittelungstiefe der Bodenkennwerte", "Averaging depth of the ground properties"),
         de(ground["depth"], None, "m") if ground["depth"] else None),
        (T("Untergrundtemperaturkarte", "Ground temperature map"),
         T("berechnet", "calculated") if method["map"] else T("nicht berechnet", "not calculated")),
        (T("Optimierung", "Optimization"),
         method["goal"] if method["optimized"] else T("keine (Simulation)", "none (simulation)")),
        (T("Sondenlänge L_min / L_max", "Borehole length L_min / L_max"), bounds),
        (T("Konvergenzschwellen", "Convergence thresholds"), method["thresholds"]),
    ]


def _hydraulic_pairs(f) -> list:
    flow = f["flow"]
    pairs = [
        (T("Volumenstrom (Eingabe)", "Flow rate (entered)"), flow["entered"]),
        (T("Volumenstrom (Auslegung)", "Flow rate (design)"),
         _flow_text(flow) if flow["per_m3h"] is not None else None),
        (T("Reynolds-Zahl je Rohr (Auslegung)", "Reynolds number per pipe (design)"),
         de(flow["re"], 0) if flow["re"] is not None else None),
        (T("Strömungsregime", "Flow regime"), _regime_text(flow)),
        (T("Spreizung bei Spitzenlast", "Temperature spread at peak load"), _spread_text(flow)),
        (T("Bohrlochwiderstand Rb", "Borehole thermal resistance Rb"),
         de(flow["rb"], 3, "m·K/W") if flow["rb"] is not None else None),
    ]
    if f["sim"] is not None:
        pairs += rb._flow_rows(f["sim"])  # pylint: disable=protected-access
    return pairs


def _criteria_table(w, caption, headers, part=None):
    """The criteria (:func:`_criteria_def_rows`): once when every system has the same,
    else grouped by system."""
    lists = [_criteria_def_rows(f) for f in w.fs]
    if not w.multi or all(rows == lists[0] for rows in lists[1:]):
        w.table(caption, headers, lists[0], part=part)
        return
    w.table_systems(caption, headers, [(name, rows, None) for name, rows in zip(w.names, lists)],
                    part=part)


def _b7(w: _Writer):
    f = w.f
    w.heading("b7_method")
    w.text(_method_text(f))
    w.text(_joint_sentence(w))
    w.kv_systems(T("Berechnungsparameter", "Calculation parameters"),
                 [_parameter_pairs(x) for x in w.fs])
    w.kv_systems(T("Hydraulik", "Hydraulics"), [_hydraulic_pairs(x) for x in w.fs])
    for name, x in zip(w.names, w.fs):
        if x["flow"]["laminar_text"]:
            w.note(f"{name}: {x['flow']['laminar_text']}" if w.multi else x["flow"]["laminar_text"])
    _criteria_table(w, T("Kriterien", "Criteria"),
                    T(["Kriterium", "Grenzwert", "Bezug", "Quelle"],
                      ["Criterion", "Limit", "Reference", "Source"]))
    w.muted(T("Ein Grenzwert gilt bis 0,02 K darüber als eingehalten (Toleranz der Berechnung).",
              "A limit counts as met up to 0.02 K beyond it (tolerance of the calculation)."))
    if w.has("b7_chain"):
        w.figure(lambda: _fig_chain(f), report_outline.title("b7_chain"), "b7_chain",
                 key=(_digest(_chain_steps(f)),))


def _variant_differences(f) -> list:
    """The sentences on how each variant differs from the recommended one."""
    out = []
    for row in f["variants"]:
        if row["recommended"]:
            continue
        if row["diff"]:
            changes = "; ".join(
                f"{entry['path']} ({_short(entry['a'], 24)} → {_short(entry['b'], 24)})"
                for entry in row["diff"]
            )
            more = row.get("diff_count", 0) - len(row["diff"])
            count = row.get("diff_count", len(row["diff"]))
            text = T(f"{row['name']}: unterscheidet sich von der Vorzugsvariante in {count} "
                     f"Eingabe(n), u. a. {changes}",
                     f"{row['name']}: differs from the recommended variant in {count} input(s), "
                     f"among them {changes}")
            if more > 0:
                text += T(f" und {more} weitere", f" and {more} more")
            out.append(text + ".")
        else:
            out.append(T(f"{row['name']}: dieselben Eingaben wie die Vorzugsvariante.",
                         f"{row['name']}: the same inputs as the recommended variant."))
    return out


def _b8(w: _Writer):
    w.heading("b8_variants")
    counts = [len(f["variants"]) for f in w.fs]
    if max(counts) > 1:
        w.user("variants")
        for name, f in zip(w.names, w.fs):
            for text in _variant_differences(f):
                if w.multi:
                    w.text_systems([(name, text)])
                else:
                    w.text(text)
    elif max(counts) == 1:
        w.text(T("Berechnet wurde nur die Vorzugsvariante.",
                 "Only the recommended variant was calculated."))
    else:
        w.muted(T("Keine berechneten Varianten.", "No calculated variants."))
    headers = T(_VARIANT_HEADERS, _VARIANT_HEADERS_EN)
    for name, f in zip(w.names, w.fs):
        if not f["variants"]:
            continue
        rows, classes = _variant_rows(f)
        caption = T("Untersuchte Varianten", "Variants examined")
        if w.multi:
            caption += f" – {name}"
        w.table(caption, headers, rows, part="b8_variants", row_classes=classes,
                by_columns=True, corner=T("Kenngröße", "Parameter"),
                continued=T("Fortsetzung", "continued"))
    neighbours = _joint_neighbours(w)
    if neighbours:
        w.muted(T("Nachbaranlagen der Vorzugsvariante: ",
                  "Neighbouring systems of the recommended variant: ")
                + "; ".join(_neighbour_text(row) for row in neighbours) + ".")
    if w.has("b8_geometry"):
        for name, f in zip(w.names, w.fs):
            variants = f["variants"]
            if not variants:
                continue
            unread = [row["name"] for row in variants if row.get("run") is None]
            shown = _geometry_shown(variants)
            caption = report_outline.title("b8_geometry") + (f" – {name}" if w.multi else "")
            key = (_digest([(row["name"], row["n"], row["length"], xy, rings)
                            for row, xy, rings in shown]),)
            w.figure(lambda shown=shown: _fig_geometry(shown), caption, "b8_geometry", key=key)
            if unread:
                w.muted(T("Nicht dargestellt (gespeicherte Ergebnisse nicht lesbar): ",
                          "Not shown (stored results not readable): ")
                        + ", ".join(unread) + ".")


def _peak_parts(sim) -> list:
    """The "Fluidtemperatur bei Spitzenlast" parts with the note of approximate peaks on a
    coarse common time step under its heading."""
    parts = list(rb._peak_temperature_tables(sim))  # pylint: disable=protected-access
    note = _peak_step_note(sim)
    if parts and note:
        parts.insert(1, f'<div class="note">{_esc(note)}</div>')
    return parts


def _b9_system(w, f, *, soil_map):
    sim, opt = f["sim"], f["opt"]
    if f["pending"]:
        w.note(rb._pending_note())  # pylint: disable=protected-access
    elif sim is None:
        w.note(T("Es liegt keine berechnete Simulation vor. Bitte zuerst Berechnung → Simulation "
                 "ausführen.",
                 "No calculated simulation is available. Please run Calculation → Simulation "
                 "first."),
               T("Hinweis:", "Note:"))
    if sim is not None:
        w.p(rb._outlet_sentence(sim, opt))  # pylint: disable=protected-access
        for sentence in (_trend_sentence(f), _critical_sentence(f), _reserve_sentence(f),
                         _variant_sentence(f)):
            w.text(sentence)
        # pylint: disable-next=protected-access
        coupling = rb._coupling_text(f["states"], f["run"], f["array_index"], f["project"])
        if coupling:
            w.text(T(f"Kopplung mit anderen EWS-Anlagen: {coupling}.",
                     f"Coupling with other BHE systems: {coupling}."))
    rows = _evaluation_rows(f)
    if rows:
        w.table(T("Bewertung der Ergebnisse", "Evaluation of the results"),
                T(["Kriterium", "Grenzwert", "Ergebnis", "Zeitpunkt", "Reserve", "Status"],
                  ["Criterion", "Limit", "Result", "Time", "Reserve", "Status"]), rows,
                part="b9_results")
        overall = f["result"]["overall"]
        w.p(T("<b>Gesamtbewertung:</b> ", "<b>Overall assessment:</b> ")
            + rb._status(overall))  # pylint: disable=protected-access
    if sim is not None:
        frost = rb._frost_note(sim, f["states"])  # pylint: disable=protected-access
        w.note(frost)
        w.kv(T("Kennwerte der Simulation", "Key figures of the simulation"),
             rb._duration_rows(sim)  # pylint: disable=protected-access
             + [(T("Anzahl Sonden", "Number of BHEs"), sim.n_boreholes),
                (T("Sondenlänge", "Borehole length"), f"{de(sim.length)} m")]
             + rb._outlet_rows(sim, opt)  # pylint: disable=protected-access
             + rb._frost_rows(sim, f["states"])  # pylint: disable=protected-access
             + [(T("Rechenzeit", "Computing time"), None if sim.runtime_seconds is None
                 else f"{de(sim.runtime_seconds, 1)} s")])
        for part in _peak_parts(sim):
            w.add(part)
    if opt is not None and (getattr(opt, "metadata", None) or {}).get("final_check_warning"):
        # pylint: disable-next=protected-access
        w.note(rb._final_check_note(opt, sim), T("Achtung:", "Caution:"))
    others = [row for row in f["variants"] if not row["recommended"]]
    if others:
        rows, classes = _variant_rows(f, short=True)
        w.table(T("Variantenvergleich der Temperaturen",
                  "Comparison of the variants' temperatures"),
                T(_SHORT_VARIANT_HEADERS, _SHORT_VARIANT_HEADERS_EN), rows, row_classes=classes)
    index = f["array_index"]
    if sim is not None and w.has("b9_fluid"):
        w.figure(lambda: rb._fig_fluid(sim, f["limits"], opt),  # pylint: disable=protected-access
                 report_outline.title("b9_fluid"), "b9_fluid",
                 key=(index, _digest(f["limits"])))
    if sim is not None and w.has("b9_fluid_year"):
        w.figure(lambda: rb._fig_fluid_year(sim),  # pylint: disable=protected-access
                 report_outline.title("b9_fluid_year"), "b9_fluid_year", key=(index,))
    if (soil_map and sim is not None and w.has("b9_soil_map")
            and getattr(sim, "soil_field", None) is not None):
        areas = None
        pos = f["positions"]
        if pos["rings"] and pos["source"] == "result":
            color = _area_color(f) or "#2E7D32"
            areas = [plots.MapArea(pos["rings"], color, T("Freifläche", "Open area"))]
        caption = rb._soil_caption(sim.soil_field)  # pylint: disable=protected-access
        own = getattr(sim, "positions", None)
        key = (index, _digest(own, pos["rings"], _area_color(f), str(f["array_name"] or "")))
        w.figure(
            lambda: rb._fig_soil(  # pylint: disable=protected-access
                sim.soil_field, own, str(f["array_name"] or ""), areas
            ),
            caption,
            "b9_soil_map",
            key=key,
        )


def _soil_map_systems(w):
    """The one ground temperature map of a report on k ≥ 2 systems."""
    shown = [f for f in w.fs if f["sim"] is not None
             and getattr(f["sim"], "soil_field", None) is not None]
    if not shown or not w.has("b9_soil_map"):
        return
    field = shown[0]["sim"].soil_field
    own = [np.asarray(f["sim"].positions, dtype=float).reshape(-1, 2) for f in shown]
    own_xy = np.vstack(own) if own else None
    areas = []
    for name, f in zip(w.names, w.fs):
        pos = f["positions"]
        if pos["rings"] and pos["source"] == "result":
            areas.append(plots.MapArea(pos["rings"], _area_color(f) or "#2E7D32", name))
    caption = rb._soil_caption(field)  # pylint: disable=protected-access
    key = (_digest(own_xy, [(a.rings, a.color, a.label) for a in areas]),)
    w.figure(lambda: _fig_soil_systems(field, own_xy, areas or None), caption, "b9_soil_map",
             key=key)


def _b9(w: _Writer):
    w.heading("b9_results")
    for name, f in zip(w.names, w.fs):
        w.system_heading(name)
        _b9_system(w, f, soil_map=not w.multi)
    if w.multi:
        _soil_map_systems(w)


def _recommendation_text(f) -> str:
    r, flow, bhe = f["result"], f["flow"], f["bhe"]
    if not r["n_bhe"] or r["length"] is None:
        return ""
    if f["recommended_id"]:
        quoted = report_lang.quote(f["variant_name"])
        head = T(f"Empfohlen wird die Variante {quoted}: ", f"Recommended variant {quoted}: ")
    else:
        head = T("Empfohlen werden ", "Recommended: ")
    size, total = de(r["length"]), de(r["total_m"])
    text = T(f"{head}{r['n_bhe']} × {size} m ({total} Bohrmeter)",
             f"{head}{r['n_bhe']} × {size} m ({total} m drilled in total)")
    if bhe["type_name"]:
        text += f", {bhe['type_name']}"
    text += "."
    if r["d_min"] is not None:
        distance = de(r["d_min"])
        text += T(f" Die Sonden sind mit mindestens {distance} m Abstand anzuordnen",
                  f" The BHEs are to be placed at least {distance} m apart")
        if r["boundary_distance"] is not None:
            edge = de(r["boundary_distance"])
            text += T(f" und mindestens {edge} m von der Grenze der Fläche",
                      f" and at least {edge} m from the boundary of the area")
        text += "."
    if flow["min_m3h"] is not None:
        rate = de(flow["min_m3h"], 2)
        text += T(f" Der Volumenstrom muss je Sonde mindestens {rate} m³/h betragen.",
                  f" The flow rate per BHE must be at least {rate} m³/h.")
    if not r["has_result"]:
        text += T(" Die Empfehlung ist durch eine Simulation zu bestätigen.",
                  " The recommendation is to be confirmed by a simulation.")
    elif r["overall"] is False:
        text += T(" Achtung: Die Variante hält nicht alle Kriterien ein; vor der weiteren Planung "
                  "ist sie anzupassen.",
                  " Caution: the variant does not meet all criteria; it is to be adapted before "
                  "further planning.")
    return text


def _final_pairs(w, f) -> list:
    r, bhe = f["result"], f["bhe"]
    lengths = r["lengths"]
    length_text = None
    if lengths:
        if len(set(lengths)) == 1:
            length_text = T(f"{de(lengths[0])} m je Sonde", f"{de(lengths[0])} m per BHE")
        else:
            length_text = ", ".join(de(v) for v in lengths) + " m"
    edge = None
    if r["boundary_distance"] is not None:
        edge = f"{de(r['boundary_distance'])} m"
        if r["edge_m"] is not None:
            smallest = de(r["edge_m"], 2)
            edge += T(f" (kleinster Abstand zur Fläche {smallest} m)",
                      f" (smallest distance to the area {smallest} m)")
    where = None
    if w.has("a_coords") and len(f["positions"]["xy"]):
        where = T("siehe Anlage „Sondenkoordinaten“", "see the annex “BHE coordinates”")
    return [
        (T("Anzahl Sonden", "Number of BHEs"), r["n_bhe"]),
        (T("Sondenlänge", "Borehole length"), length_text),
        (T("Gesamtbohrmeter", "Total m drilled"),
         de(r["total_m"], None, "m") if r["total_m"] else None),
        (T("Sondentyp", "BHE type"), bhe["type_name"] or bhe["type_de"]),
        (T("Rohrabstand", "Pipe distance"), bhe["pipe"]),
        (T("Sondenabstand", "BHE distance"), _distance_text(r)),
        (T("Grenzabstand", "Property distance"), edge),
        (T("Lage der Sonden", "Position of the BHEs"), where),
    ]


def _hydraulic_requirements(f) -> list:
    flow = f["flow"]
    return [
        (T("Volumenstrom je Sonde / gesamt", "Flow rate per BHE / total"), _flow_text(flow)),
        (T("Mindestvolumenstrom", "Minimum flow rate"), _flow_text(flow, minimum=True)),
        (T("Spreizung bei Spitzenlast", "Temperature spread at peak load"), _spread_text(flow)),
        (T("Reynolds-Zahl / Regime", "Reynolds number / regime"), _regime_text(flow)),
        (T("Bohrlochwiderstand Rb", "Borehole thermal resistance Rb"),
         de(flow["rb"], 3, "m·K/W") if flow["rb"] is not None else None),
    ]


def _recommendation(w):
    text = _user_html(w.d.get("recommendation"))
    if text:
        w.add(text)
    else:
        w.texts([_recommendation_text(f) for f in w.fs])


def _b10(w: _Writer):
    w.heading("b10_preferred")
    _recommendation(w)
    w.kv_systems(T("Finaler Ergebnisdatensatz", "Final result data set"),
                 [_final_pairs(w, f) for f in w.fs], keep_empty=True)
    w.kv_systems(T("Hydraulische Anforderungen", "Hydraulic requirements"),
                 [_hydraulic_requirements(f) for f in w.fs], keep_empty=True)
    if w.has("b10_final_plan"):
        _site_figure(w, report_outline.title("b10_final_plan"), "b10_final_plan", depths=True)


def _open_points(w: _Writer):
    points = w.d.get("open_points") or []
    if points:
        w.table(T("Offene Punkte", "Open points"),
                T(["Offener Punkt", "Verantwortlich", "Relevanz / Frist"],
                  ["Open point", "Responsible", "Relevance / deadline"]),
                [(p.get("point"), p.get("responsible"), p.get("due")) for p in points])
    else:
        w.muted(T("Keine offenen Punkte erfasst.", "No open points entered."))


def _conclusion(f) -> str:
    if f["result"]["has_result"]:
        return _result_sentence(f, condition=False)
    return T("Die Anordnung ist geplant; eine Simulation steht noch aus.",
             "The layout is planned; a simulation is still pending.")


def _b11(w: _Writer):
    w.heading("b11_conclusion")
    if w.multi:
        label = T("Fazit", "Conclusion")
        w.text_systems([(f"{label} – {name}", _conclusion(f)) for name, f in zip(w.names, w.fs)])
    else:
        w.text(T("Fazit: ", "Conclusion: ") + _conclusion(w.f))
    recommendation = _first_sentence(w.d.get("recommendation"))
    if recommendation:
        number = w.numbers.get("b10_preferred")
        w.text(T(f"Empfehlung{f' (Kapitel {number})' if number else ''}: {recommendation}",
                 f"Recommendation{f' (chapter {number})' if number else ''}: {recommendation}"))
    _validity_box(w, T("Gültigkeitsbedingungen", "Validity conditions"),
                  [(name, f["validity"]) for name, f in zip(w.names, w.fs)])
    _open_points(w)
    w.text(T("Weitere Planung: Die Gültigkeitsbedingungen sind in der weiteren Planung "
             "(Hydraulik und Anbindung, Wärmepumpe, Genehmigung) einzuhalten; ändert sich eine "
             "von ihnen, ist die Dimensionierung zu wiederholen. Die offenen Punkte sind mit den "
             "Verantwortlichen zu klären.",
             "Further planning: the validity conditions are to be met in the further planning "
             "(hydraulics and connection, heat pump, permit); if one of them changes, the design "
             "is to be repeated. The open points are to be clarified with those responsible."))


def _h4(w, name):
    """A system's heading inside an annex (only with k ≥ 2 systems)."""
    if w.multi:
        w.add(f'<h4 class="keep-next">{_esc(name)}</h4>')


def _annex(w: _Writer):
    f = w.f
    w.heading("b_annex")
    if w.has("a_site_plan"):
        w.annex("a_site_plan")
        _site_figure(w, T("Lageplan mit Sonden-IDs, Tiefen und Abständen",
                          "Site plan with BHE IDs, depths and distances"), "a_site_plan",
                     size=(rb._PAGE_WIDTH_IN, 8.2), depths=True)  # pylint: disable=protected-access
    if w.has("a_coords"):
        w.annex("a_coords")
        _coords_table(w)
    if w.has("a_inputs"):
        w.annex("a_inputs")
        rows = []
        for x in w.fs:
            depth = x["ground"]["depth"] or 0.0
            # pylint: disable-next=protected-access
            rows.append(rb._input_overview(x["states"], x["array_index"], x["years"], x["limits"],
                                           depth))
        w.kv_systems(T("Eingangsdaten im Überblick", "Input data at a glance"), rows)
    if w.has("a_simparams"):
        w.annex("a_simparams")
        w.kv_systems(T("Simulationsparameter", "Simulation parameters"),
                     [_simparams_pairs(x) for x in w.fs])
    if w.has("a_monthly"):
        w.annex("a_monthly")
        for name, x in zip(w.names, w.fs):
            _h4(w, name)
            _monthly_annex(w, x)
    if w.has("a_protocol"):
        w.annex("a_protocol")
        for name, x in zip(w.names, w.fs):
            _h4(w, name)
            _protocol_system(w, x)
        _protocol_notes(w, f)
    if w.has("a_photos"):
        w.annex("a_photos")
        # pylint: disable-next=protected-access
        parts = rb._photo_parts(f["project"], systems=[x["array_index"] for x in w.fs])
        if parts:
            for part in parts:
                w.add(part)
        else:
            w.muted(T("Keine Fotos oder Pläne erfasst (Karte „Bilddokumentation“ der "
                      "EWS-Anlage).",
                      "No photos or plans entered (card “Photo documentation” of the BHE "
                      "system)."))


def _coords_rows(f) -> list:
    pos = f["positions"]
    en = pos["en"]
    length = f["result"]["length"]
    rows = []
    for k, (x, y) in enumerate(pos["xy"]):
        lon, lat = pos["lonlat"][k]
        rows.append((
            pos["names"][k] if k < len(pos["names"]) else f"EWS-{k + 1}",
            de(x, 2),
            de(y, 2),
            de(en[k][0], 2) if en is not None else None,
            de(en[k][1], 2) if en is not None else None,
            de(lat, 7),
            de(lon, 7),
            de(length) if length is not None else None,
        ))
    return rows


def _coords_table(w: _Writer):
    f = w.f
    groups = [(name, _coords_rows(x), None) for name, x in zip(w.names, w.fs)]
    if not any(rows for _name, rows, _c in groups):
        w.muted(T("Keine Sondenpositionen.", "No BHE positions."))
        return
    crs_name = f["meta"]["crs"] or "–"
    w.table_systems(T("Sondenkoordinaten", "BHE coordinates"),
                    T(["Name", "x [m]", "y [m]", "Ostwert [m]", "Nordwert [m]", "Breite [°]",
                       "Länge [°]", "Tiefe [m]"],
                      ["Name", "x [m]", "y [m]", "Easting [m]", "Northing [m]", "Latitude [°]",
                       "Longitude [°]", "Depth [m]"]),
                    groups)
    w.muted(T(f"x / y: Rechenrahmen der Berechnung (UTM, um das Sondenfeld zentriert); Ost- und "
              f"Nordwert in {crs_name}.",
              f"x / y: frame of the calculation (UTM, centred on the BHE field); easting and "
              f"northing in {crs_name}."))


def _simparams_pairs(f) -> list:
    states, method = f["states"], f["method"]
    sim = f["sim"]
    simparams = states.get("simparams") or {}
    limits = f["limits"]
    unchecked = T("nicht geprüft", "not checked")
    pairs = [(T("Modell", "Model"), method["model_de"]),
             (T("Zeitschritt", "Time step"),
              de(method["step_h"], None, "h") if method["step_h"] else None)]
    if sim is not None:
        pairs += rb._duration_rows(sim)  # pylint: disable=protected-access
    pairs += list(f["ground"]["depth_rows"])
    pad, grid = _num(simparams.get("plot_pad")), _num(simparams.get("plot_coarsity"))
    pairs += [
        (T("Untergrundtemperaturkarte", "Ground temperature map"),
         T("berechnet", "calculated") if method["map"] else T("nicht berechnet", "not calculated")),
        (T("Kartenrand", "Map margin"), de(pad, None, "m") if pad is not None else None),
        (T("Kartenraster", "Map grid"), de(grid, None, "m") if grid is not None else None),
        (report_lang.fluid_label(f["reference"], "permitted"),
         unchecked if limits.get("t_min") is None or limits.get("t_max") is None
         else f"{de(limits['t_min'])} … {de(limits['t_max'])} °C"),
        (T("Max. ΔT an der Grundstücksgrenze", "Max. ΔT at the property boundary"),
         unchecked if limits.get("dt_max") is None else de(limits["dt_max"], None, "K")),
        (T("Tiefe der Bodenrandbedingung", "Depth of the ground boundary condition"),
         unchecked if limits.get("dt_max") is None else method["soil_depth_text"]),
    ]
    pairs += rb._distance_rows(states)  # pylint: disable=protected-access
    return pairs


def _num(value):
    return report_facts._finite(value)  # pylint: disable=protected-access


def _monthly_annex(w: _Writer, f):
    s = f["loads"]["summary"]
    demand = f["loads"]["demand"]
    if s is not None and s.ground_mwh.get("extraction") is not None:
        rows = []

        def month(key, m):
            values = s.building_mwh.get(key)
            return None if values is None else de(values[m], 2)

        for m in range(12):
            rows.append((
                report_lang.month(m + 1),
                month("heat", m),
                month("cool", m),
                month("dhw", m),
                de(s.ground_mwh["extraction"][m], 2),
                de(s.ground_mwh["injection"][m], 2),
            ))
        rows.append((
            T("Jahr", "Year"),
            de(s.annual.get("heat"), 1) if s.annual.get("heat") is not None else None,
            de(s.annual.get("cool"), 1) if s.annual.get("cool") is not None else None,
            de(s.annual.get("dhw"), 1) if s.annual.get("dhw") is not None else None,
            de(s.annual.get("extraction"), 1),
            de(s.annual.get("injection"), 1),
        ))
        w.table(T("Monatswerte (Jahr 1, Blöcke zu 730 h)",
                  "Monthly values (year 1, blocks of 730 h)"),
                T(["Monat", "Heizen [MWh]", "Kühlen [MWh]", "Warmwasser [MWh]",
                   "Erdreich Wärmeentzug [MWh]", "Erdreich Wärmeeintrag [MWh]"],
                  ["Month", "Heating [MWh]", "Cooling [MWh]", "Domestic hot water [MWh]",
                   "Ground heat extraction [MWh]", "Ground heat injection [MWh]"]),
                rows)
    if monthly_table.has_peaks(demand) and monthly_table.is_monthly(demand, f["years"]):
        w.add(rb._monthly_peak_table(demand))  # pylint: disable=protected-access
        peak = _heat_peak_text(f["loads"])
        w.muted(T("Werte wie in der Monatstabelle eingegeben (ohne Warmwasser). ",
                  "Values as entered in the monthly table (without domestic hot water). ")
                + (peak + " " if peak else "")
                + rb._peak_method())  # pylint: disable=protected-access
    make, caption, data = _fig_ground_load(f)
    if make is not None:
        w.figure(make, caption, "a_monthly", key=(f["array_index"], data))


def _protocol_system(w: _Writer, f):
    """The calculation record of one system: its optimization (or simulation)."""
    opt, sim = f["opt"], f["sim"]
    if opt is not None:
        goal = (f["states"].get("optimization") or {}).get("goal")
        goal = report_lang.goal_text(goal) if goal else "–"
        meta = getattr(opt, "metadata", None) or {}
        rounding = meta.get("length_rounding") or {}
        correction = rb._length_correction(opt)  # pylint: disable=protected-access
        length_text = de(opt.optimal_length, 2, "m")
        if rb._length_corrected(correction):  # pylint: disable=protected-access
            # pylint: disable-next=protected-access
            length_text = rb._corrected_length_text(opt, correction)
        elif rounding.get("step"):
            step = de(rounding["step"], None, "m")
            most = de(rounding.get("max_up") or 0.0, 2, "m")
            raw = de(rounding["raw"], 2, "m")
            length_text += T(f" (aufgerundet auf volle {step}, um höchstens {most}; berechnet "
                             f"{raw})",
                             f" (rounded up to whole {step}, by at most {most}; calculated {raw})")
        w.kv(T("Optimierung", "Optimization"), [
            (T("Optimierungsziel", "Optimization goal"), goal),
            (T("Optimale Sondenlänge", "Optimal borehole length"), length_text),
            (T("Anzahl Sonden", "Number of BHEs"), opt.n_boreholes),
            (T("Iterationen", "Iterations"), opt.n_iterations),
            (T("Konvergenzschwellen", "Convergence thresholds"),
             rb._opt_thresholds(opt)),  # pylint: disable=protected-access
            ("Status", rb._opt_status(opt)),  # pylint: disable=protected-access
            (T("Rechenzeit", "Computing time"),
             None if opt.runtime_seconds is None else de(opt.runtime_seconds, 1, "s")),
        ])
        averaging = rb.gui_adapter._plant_soil_averaging(  # pylint: disable=protected-access
            meta.get("soil_averaging"), meta.get("index")
        )
        if averaging:
            used, final = averaging["optimization"], averaging["final"]
            a, b = de(used["depth"], None, "m"), de(used["conductivity"], 3, "W/(m·K)")
            c, d = de(final["depth"], None, "m"), de(final["conductivity"], 3, "W/(m·K)")
            w.muted(T(f"Bodenkennwerte: in der Optimierung bis {a} gemittelt (λ = {b}), in der "
                      f"Endkontrolle bis zur optimierten Länge {c} (λ = {d}).",
                      f"Ground properties: averaged down to {a} in the optimization (λ = {b}), "
                      f"down to the optimized length {c} in the final check (λ = {d})."))
        for part in rb._correction_parts(correction):  # pylint: disable=protected-access
            w.add(part)
        if meta.get("final_check_warning"):
            # pylint: disable-next=protected-access
            w.note(rb._final_check_note(opt, sim), T("Achtung:", "Caution:"))
        w.figure(lambda: rb._fig_convergence(opt),  # pylint: disable=protected-access
                 T("Konvergenz der Sondenlänge", "Convergence of the borehole length"),
                 "a_protocol", key=(f["array_index"],))
    elif sim is not None:
        # pylint: disable-next=protected-access
        w.kv(T("Simulation", "Simulation"), rb._duration_rows(sim) + [
            (T("Rechenzeit", "Computing time"),
             None if sim.runtime_seconds is None else de(sim.runtime_seconds, 1, "s")),
        ])
    else:
        w.muted(T("Keine Berechnung vorhanden.", "No calculation available."))


def _protocol_notes(w: _Writer, f):
    """The notes of the calculation (once): in the report's language when they were stored
    language-neutral, else as stored (then one line says so)."""
    run = f["run"]
    notes, plain = [], False
    for key in ("opt_notes", "sim_notes"):
        stored = (run or {}).get(key) or {}
        for group in ("setup", "run"):
            for line in stored.get(group) or []:
                text, translated = report_lang.note(line)
                text = str(text).strip()
                if text and text not in notes:
                    notes.append(text)
                    plain = plain or not translated
    if notes:
        w.sub(T("Hinweise der Berechnung", "Notes of the calculation"))
        w.add(_ul(notes, "notes"))
        if plain:
            w.muted(T("Einige Hinweise stehen in der Sprache, in der die Berechnung lief.",
                      "Some notes are given in the language the calculation ran in."))


BERICHT_CHAPTERS = {
    "b1_summary": _b1,
    "b2_basis": _b2,
    "b3_site": _b3,
    "b4_system": _b4,
    "b5_geology": _b5,
    "b6_loads": _b6,
    "b7_method": _b7,
    "b8_variants": _b8,
    "b9_results": _b9,
    "b10_preferred": _b10,
    "b11_conclusion": _b11,
    "b_annex": _annex,
}


# ---------------------------------------------------------------------------
# Kurzbericht
# ---------------------------------------------------------------------------
def _k1(w: _Writer):
    f = w.f
    w.heading("k1_result")
    task = _user_html(w.d.get("task"))
    if task:
        w.add(task)
    else:
        w.gap("task")
    if any(not x["result"]["has_result"] for x in w.fs):
        w.note(T("Es liegt keine berechnete Simulation vor; Ergebnis und Bewertung fehlen.",
                 "No calculated simulation is available; result and evaluation are missing."),
               T("Hinweis:", "Note:"))
    if w.multi:
        w.text(_lead_sentence(w))
    w.texts([_result_sentence(x) for x in w.fs])
    w.text(_neighbour_sentence(w))
    caption = report_outline.title("k1_table")
    if w.multi:
        w.kv_systems(caption, [_result_rows(x, minimum=True) for x in w.fs], part="k1_table",
                     keep_empty=True)
    else:
        w.table(caption, T(["Kenngröße", "Wert"], ["Parameter", "Value"]),
                _result_rows(f, minimum=True), part="k1_table", widths=["45%", "55%"])
    if w.has("k1_site_plan"):
        _site_figure(w, report_outline.title("k1_site_plan"), "k1_site_plan", size=(4.2, 3.0),
                     compact=True)


def _k2_ground(f) -> str:
    g = f["ground"]
    if not g["layers"]:
        return ""
    count, t0, q, depth = len(g["layers"]), de(g["t0"]), de(g["qgeo"]), de(g["depth"])
    return T(f" Untergrund: {count} Schichten (Projektangabe), T0 {t0} °C, qGEO {q} W/m²; λ und "
             f"cᵥ als Schichtmittel bis {depth} m.",
             f" Ground: {count} layers (project input), T0 {t0} °C, qGEO {q} W/m²; λ and cᵥ "
             f"as layer means down to {depth} m.")


def _k2_technical(f) -> str:
    bhe = f["bhe"]
    return T(f" Technische Daten: Sonde {bhe['sources']['bhe']}, Fluid {bhe['sources']['fluid']}.",
             f" Technical data: BHE {bhe['sources']['bhe']}, fluid {bhe['sources']['fluid']}.")


def _k2_energy(w):
    def mwh(value):
        return None if value is None else de(value, 1)

    def kw(value):
        return None if value is None else de(value / 1e3, 1)

    if not w.multi:
        s = w.f["loads"]["summary"]
        if s is None:
            return

        def row(name, energy, peak):
            return (name, mwh(energy), kw(peak))

        rows = [
            row(_heating_name(w.f["loads"]), s.annual.get("heat"), s.peak_w.get("heat")),
            row(T("Warmwasser", "Domestic hot water"), s.annual.get("dhw"), None),
            row(T("Kühlen", "Cooling"), s.annual.get("cool"), s.peak_w.get("cool")),
            row(T("Erdreich: Wärmeentzug", "Ground: heat extraction"), s.annual.get("extraction"),
                s.peak_w.get("extraction")),
            row(T("Erdreich: Wärmeeintrag", "Ground: heat injection"), s.annual.get("injection"),
                s.peak_w.get("injection")),
        ]
        w.table(T("Energie (Jahr 1)", "Energy (year 1)"),
                T(["Betriebsart", "Jahresarbeit [MWh/a]", "Spitze [kW]"],
                  ["Operating mode", "Annual energy [MWh/a]", "Peak [kW]"]), rows,
                part="k2_basis")
        return
    rows = []
    for name, f in zip(w.names, w.fs):
        s = f["loads"]["summary"]
        if s is None:
            continue

        def pair(key):
            energy, peak = mwh(s.annual.get(key)), kw(s.peak_w.get(key))
            if energy is None and peak is None:
                return None
            return f"{energy or '–'} / {peak or '–'}"

        rows.append((name, mwh(s.annual.get("heat")), mwh(s.annual.get("dhw")),
                     mwh(s.annual.get("cool")), pair("extraction"), pair("injection")))
    w.table(T("Energie (Jahr 1)", "Energy (year 1)"),
            T(["EWS-Anlage", "Heizen [MWh/a]", "Warmwasser [MWh/a]", "Kühlen [MWh/a]",
               "Erdreich Entzug [MWh/a] / Spitze [kW]", "Erdreich Eintrag [MWh/a] / Spitze [kW]"],
              ["BHE system", "Heating [MWh/a]", "Hot water [MWh/a]", "Cooling [MWh/a]",
               "Ground extraction [MWh/a] / peak [kW]", "Ground injection [MWh/a] / peak [kW]"]),
            rows, part="k2_basis")


def _k2(w: _Writer):
    f = w.f
    w.heading("k2_basis")
    if w.multi:
        w.text_systems([(name, _loads_text(x) + _k2_technical(x))
                        for name, x in zip(w.names, w.fs)])
        w.text(_k2_ground(f).strip())
    else:
        w.text(_loads_text(f) + _k2_ground(f) + _k2_technical(f))
    building = _user_html(w.d.get("building"))
    if building:
        w.add(building)
    else:
        w.gap("building")
    _k2_energy(w)
    w.table(T("Geothermische Parameter", "Geothermal parameters"),
            T(["Parameter", "Wert", "Quelle"], ["Parameter", "Value", "Source"]),
            [(name, f"{value} {unit}" if value != "–" and unit != "–" else value, source)
             for name, value, unit, source, _u in _merged_rows(w, _geo_rows)], part="k2_basis")
    w.kv_systems(T("Technik", "Technical data"), [_technique_pairs(x) for x in w.fs],
                 part="k2_basis", keep_empty=True)
    if w.has("k2_monthly"):
        _monthly_figure(w, "k2_monthly", report_outline.title("k2_monthly"),
                        (rb._PAGE_WIDTH_IN, 2.2))  # pylint: disable=protected-access


def _k3_extra(f) -> str:
    method = f["method"]
    extra = T(f"Modell: {method['model_de']}.", f"Model: {method['model_de']}.")
    if method["optimized"]:
        extra += T(" Die Sondenlänge wurde iterativ so bestimmt, dass alle Grenzwerte eingehalten "
                   "werden.",
                   " The borehole length was determined iteratively so that all limits are met.")
    else:
        extra += T(" Die vorgegebene Anordnung wurde gegen die Grenzwerte geprüft.",
                   " The given layout was checked against the limits.")
    return extra


def _k3(w: _Writer):
    f = w.f
    w.heading("k3_method")
    w.text(_method_text(f, short=True))
    w.text(_joint_sentence(w))
    w.texts([_k3_extra(x) for x in w.fs])
    _criteria_table(w, T("Bewertungskriterien", "Assessment criteria"),
                    T(["Kriterium", "Grenzwert", "Bezugsgröße", "Quelle"],
                      ["Criterion", "Limit", "Reference quantity", "Source"]), part="k3_method")
    if w.has("k3_chain"):
        w.figure(lambda: _fig_chain(f), report_outline.title("k3_chain"), "k3_chain",
                 key=(_digest(_chain_steps(f)),))


def _k4_sentences(f) -> str:
    sentences = [_trend_sentence(f), _critical_sentence(f), _reserve_sentence(f)]
    flow, sim = f["flow"], f["sim"]
    if flow["regime"]:
        re, mass = de(flow["re"], 0), de(flow["per_kg_s"], 3)
        hydraulics = T(f"Hydraulik: Strömung {flow['regime']} (Re {re}) beim "
                       f"Auslegungsvolumenstrom von {mass} kg/s je Sonde",
                       f"Hydraulics: {flow['regime']} flow (Re {re}) at the design flow rate of "
                       f"{mass} kg/s per BHE")
        if flow["regime_min"]:
            re_min, low = de(flow["re_min"], 0), de(flow["min_kg_s"], 3)
            hydraulics += T(f", {flow['regime_min']} (Re {re_min}) beim Mindestvolumenstrom von "
                            f"{low} kg/s je Sonde",
                            f", {flow['regime_min']} (Re {re_min}) at the minimum flow rate of "
                            f"{low} kg/s per BHE")
        sentences.append(hydraulics + ".")
    if sim is not None:
        frost = rb._frost_note(sim, f["states"])  # pylint: disable=protected-access
        if frost:
            sentences.append(frost)
    return " ".join(s for s in sentences if s)


def _k4_proof(w):
    if not w.multi:
        rows = [(row["name"],
                 de(row["value"], 2, row["unit"]) if row["value"] is not None else "–",
                 _status_html(row["ok"])) for row in w.f["result"]["criteria"]]
        if rows:
            w.table(T("Nachweis", "Proof"),
                    T(["Kriterium", "Ergebnis", "Status"], ["Criterion", "Result", "Status"]),
                    rows, part="k4_results")
        return
    rows = []
    for name, f in zip(w.names, w.fs):
        by_kind = {row["kind"]: row for row in f["result"]["criteria"]}
        soil = by_kind.get("soil") or by_kind.get("soil_unchecked")
        r = f["result"]
        rows.append((
            name,
            de(r["t_min"], 2) if r["t_min"] is not None else None,
            de(r["t_max"], 2) if r["t_max"] is not None else None,
            de(soil["value"], 2) if soil is not None and soil["value"] is not None else None,
            _status_html(r["overall"]),
        ))
    if rows:
        w.table(T("Nachweis", "Proof"),
                T(["EWS-Anlage", "T_min [°C]", "T_max [°C]", "ΔT Grundstücksgrenze [K]",
                   "Status"],
                  ["BHE system", "T_min [°C]", "T_max [°C]", "ΔT property boundary [K]",
                   "Status"]),
                rows, part="k4_results")


def _k4(w: _Writer):
    f = w.f
    w.heading("k4_results")
    for name, x in zip(w.names, w.fs):
        prefix = f"{name}: " if w.multi else ""
        if x["pending"]:
            w.note(prefix + rb._pending_note())  # pylint: disable=protected-access
        elif x["sim"] is None:
            w.note(prefix + T("Es liegt keine berechnete Simulation vor.",
                              "No calculated simulation is available."), T("Hinweis:", "Note:"))
    w.texts([_k4_sentences(x) for x in w.fs])
    _k4_proof(w)
    if w.has("k4_variants") and any(x["variants"] for x in w.fs):
        groups = []
        for name, x in zip(w.names, w.fs):
            rows, classes = _variant_rows(x, short=True)
            groups.append((name, rows, classes))
        w.table_systems(report_outline.title("k4_variants"),
                        T(_SHORT_VARIANT_HEADERS, _SHORT_VARIANT_HEADERS_EN), groups,
                        part="k4_variants")
    if not w.has("k4_fluid"):
        return
    if w.multi:
        if any(x["sim"] is not None for x in w.fs):
            key = (_digest([x["limits"] for x in w.fs], w.names),)
            w.figure(lambda: _fig_fluid_systems(w), report_outline.title("k4_fluid"), "k4_fluid",
                     key=key)
    elif f["sim"] is not None:
        sim = f["sim"]
        w.figure(lambda: rb._fig_fluid(sim, f["limits"]),  # pylint: disable=protected-access
                 report_outline.title("k4_fluid"), "k4_fluid",
                 key=(f["array_index"], _digest(f["limits"])))


def _preconditions(f) -> list:
    r, flow, bhe, g, loads = f["result"], f["flow"], f["bhe"], f["ground"], f["loads"]
    s = loads["summary"]
    items = []
    if s is not None and s.annual.get("extraction") is not None:
        extraction, injection = de(s.annual["extraction"], 1), de(s.annual["injection"], 1)
        items.append(T(f"Lasten: Wärmeentzug {extraction} MWh/a, Wärmeeintrag {injection} MWh/a "
                       f"(Jahr 1), {loads['kind_de']}.",
                       f"Loads: heat extraction {extraction} MWh/a, heat injection {injection} "
                       f"MWh/a (year 1), {loads['kind_de']}."))
    parts = [f"T0 {de(g['t0'])} °C" if g["t0"] is not None else None,
             f"λ {de(g['lam'], 2)} W/(m·K)" if g["lam"] is not None else None,
             f"qGEO {de(g['qgeo'])} W/m²" if g["qgeo"] is not None else None]
    if any(parts):
        items.append(T("Untergrundparameter: ", "Ground parameters: ")
                     + ", ".join(p for p in parts if p) + ".")
    if r["n_bhe"] and r["length"] is not None:
        size = de(r["length"])
        text = T(f"Sondenkonfiguration: {r['n_bhe']} × {size} m",
                 f"BHE configuration: {r['n_bhe']} × {size} m")
        if bhe["type_name"]:
            text += f", {bhe['type_name']}"
        if bhe["pipe"]:
            text += T(f", Rohrabstand {bhe['pipe']}", f", pipe distance {bhe['pipe']}")
        if r["d_min"] is not None:
            distance = de(r["d_min"])
            text += T(f", Sondenabstand ≥ {distance} m", f", BHE distance ≥ {distance} m")
        items.append(text + ".")
    if loads["kind"] == demand_model.KIND_BUILDING:
        conversion, dhw = loads["conversion_de"] or "–", loads["dhw_de"] or "–"
        items.append(T(f"WP-Betrieb: {conversion}; Warmwasser {dhw}.",
                       f"HP operation: {conversion}; domestic hot water {dhw}."))
    else:
        items.append(T("WP-Betrieb: in der vorgegebenen Erdlast enthalten.",
                       "HP operation: included in the given ground load."))
    if flow["min_m3h"] is not None:
        minimum = _flow_text(flow, minimum=True)
        items.append(T(f"Volumenstrom: mindestens {minimum}.", f"Flow rate: at least {minimum}."))
    return items


def _k5(w: _Writer):
    w.heading("k5_recommendation")
    _recommendation(w)
    groups = [(name, _preconditions(f)) for name, f in zip(w.names, w.fs)]
    neighbours = _joint_neighbours(w)
    if neighbours:
        item = (T("Nachbaranlagen: ", "Neighbouring systems: ")
                + "; ".join(_neighbour_text(row) for row in neighbours) + ".")
        groups = [(name, items + [item]) for name, items in groups]
    _validity_box(w, T("Voraussetzungen", "Preconditions"), groups)
    _open_points(w)
    w.text(T("Nächste Schritte: Ausführungsplanung von Anbindung und Hydraulik unter "
             "Einhaltung der Voraussetzungen; ändert sich eine Voraussetzung, ist die "
             "Dimensionierung zu wiederholen.",
             "Next steps: detailed planning of the connection and the hydraulics in compliance "
             "with the preconditions; if a precondition changes, the design is to be repeated."))


def _ka_rows(f) -> list:
    limits = f["limits"]
    rows = []
    for year, low, high in f["trend"]:
        ok_low = None if limits.get("t_min") is None else low >= limits["t_min"] - 0.02
        ok_high = None if limits.get("t_max") is None else high <= limits["t_max"] + 0.02
        judged = [v for v in (ok_low, ok_high) if v is not None]
        rows.append((year, de(low, 2), de(high, 2),
                     _status_html(all(judged) if judged else None)))
    return rows


def _k6(w: _Writer):
    d = w.d
    w.heading("k6_release")
    place = str(d.get("place") or "").strip()
    rows = [
        (T("Bearbeitet", "Prepared"), d.get("author"), place, "", ""),
        (T("Geprüft", "Checked"), d.get("checker"), place, "", ""),
        (T("Freigegeben", "Released"), d.get("approver"), place, "", ""),
    ]
    heads = T(["", "Name", "Ort", "Datum", "Unterschrift"],
              ["", "Name", "Place", "Date", "Signature"])
    w.add('<table class="release" data-part="k6_release"><thead><tr>'
          + "".join(f"<th>{_esc(h)}</th>" for h in heads) + "</tr></thead><tbody>"
          + "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in row) + "</tr>" for row in rows)
          + "</tbody></table>")
    if w.has("ka_site_large"):
        w.annex("ka_site_large")
        _site_figure(w, T("Lageplan mit Sonden-IDs, Tiefen und Abständen",
                          "Site plan with BHE IDs, depths and distances"), "ka_site_large",
                     size=(rb._PAGE_WIDTH_IN, 6.5), depths=True)  # pylint: disable=protected-access
    if w.has("ka_results"):
        w.annex("ka_results")
        groups = [(name, _ka_rows(f), None) for name, f in zip(w.names, w.fs)]
        if any(rows for _name, rows, _c in groups):
            # the point the limits apply to when every system has the same one
            refs = {f["reference"] for f in w.fs}
            title = (report_lang.fluid_label(refs.pop(), "plain") if len(refs) == 1
                     else T("Fluidtemperatur", "Fluid temperature"))
            w.table_systems(title + T(" je Betriebsjahr", " per operating year"),
                            T(["Betriebsjahr", "T_min [°C]", "T_max [°C]", "Status"],
                              ["Operating year", "T_min [°C]", "T_max [°C]", "Status"]), groups)
            w.muted(T("Status je Jahr gegen T_min / T_max (Monatsmittel der Last; mit "
                      "Spitzenlasten siehe Kapitel 4).",
                      "Status per year against T_min / T_max (monthly mean load; with peak loads "
                      "see chapter 4)."))
        else:
            w.muted(T("Keine Simulationsergebnisse.", "No simulation results."))
    if w.has("ka_sources"):
        w.annex("ka_sources")
        documents = d.get("documents") or []
        if documents:
            w.table(T("Quellenverzeichnis", "List of sources"),
                    T(["Unterlage", "Herausgeber", "Stand", "Verwendung"],
                      ["Document", "Issuer", "Date", "Use"]),
                    [(row.get("title"), row.get("issuer"), row.get("date"), row.get("use"))
                     for row in documents])
        else:
            w.gap("documents")


KURZBERICHT_CHAPTERS = {
    "k1_result": _k1,
    "k2_basis": _k2,
    "k3_method": _k3,
    "k4_results": _k4,
    "k5_recommendation": _k5,
    "k6_release": _k6,
}


# ---------------------------------------------------------------------------
# the document
# ---------------------------------------------------------------------------
def build_html(
    project,
    states,
    run,
    *,
    document,
    parts=None,
    details=None,
    array_index=1,
    array_name="EWS-Anlage 1",
    years=None,
    recommended_id=None,
    current=None,
    language=None,
    systems=None,
) -> str:
    """The report ``document`` ("bericht" or "kurzbericht") as a self-contained HTML string.

    ``parts``: the ticked keys of the outline (None: the document's defaults; required ones
    are always written, :func:`report_outline.normalize_parts`); ``details``: the report
    details (None: the project's, :func:`report_details.details_of`); ``run``: the results
    the report recommends (the current results, or with ``recommended_id`` a scenario's
    stored run); ``current``: the project window's current results (a row of the variant
    table when a scenario is recommended); ``language``: "de" / "en" (None: German);
    ``systems``: the BHE systems reported in full (:class:`report_facts.ReportSystem` s;
    None: system ``array_index`` with its inputs ``states`` and operating ``years``, as
    before).  ``array_name`` is kept for the callers: a system is named by its own name
    (batch P1, V-18), else by its number in the report's language."""
    del array_name  # the systems are named by report_lang.system_name(index, project)
    if document not in report_outline.DOCUMENTS:
        document = report_outline.DEFAULT_DOCUMENT
    lang = report_lang.normalize(language) or report_lang.DEFAULT
    if systems is None:
        systems = [report_facts.ReportSystem(array_index, states or {}, years)]
    with report_lang.use(lang):
        chosen = report_outline.normalize_parts(document, parts)
        details = report_details.normalize(
            details if details is not None else report_details.details_of(project)
        )
        report = report_facts.collect_report(
            project, run, systems, recommended_id=recommended_id, current=current, lang=lang
        )
        writer = _Writer(report, details, document, chosen)
        _title(writer)
        chapters = BERICHT_CHAPTERS if document == report_outline.BERICHT else KURZBERICHT_CHAPTERS
        for entry in report_outline.chapters(document):
            if entry.key in writer.chosen:
                chapters[entry.key](writer)
        _footer(writer)
        meta = (project or {}).get("meta") or {}
        title = (f"{meta.get('name') or T('Bericht', 'Report')} – "
                 f"{report_outline.document_title(document)}")
        footer = _running_footer(project, details, document)
        page_format = T("Seite %1 von %2", "Page %1 of %2")
        author = str(details.get("author") or "").strip()
        body = report_layout.fit_tables(writer.html())
    return (
        f"<!DOCTYPE html><html lang=\"{lang}\"><head><meta charset='utf-8'>"
        f'<meta name="ogs-footer" content="{_attr(footer)}">'
        f'<meta name="ogs-page-format" content="{_attr(page_format)}">'
        + (f'<meta name="author" content="{_attr(author)}">' if author else "")
        + f"<title>{_esc(title)}</title>"
        f"<style>{rb.document_css()}\n{report_layout.page_css(footer, page_format)}</style></head>"
        f'<body class="ogs-report">{body}</body></html>'
    )


__all__ = [
    "OVERVIEW_MISSING",
    "OVERVIEW_MISSING_EN",
    "FIGURE_CACHE_SIZE",
    "BERICHT_CHAPTERS",
    "KURZBERICHT_CHAPTERS",
    "build_html",
    "clear_figure_cache",
]
