# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the results pages of batch P1, unit U13 (about 40 s, of which the S1
simulation takes about 10 s).

    python -B test/checks/results_view_check.py [--part v09,map,reference,invalid,checks,load,permit,names,german]

S1 is simulated once as the stage checks build it; the other results are made from it
(``dataclasses.replace``: another limit point, NaN values, the metadata of the
free-cooling check).  The web map of the "Borehole layout" tab is not drawn, the tiles
of the background maps are asked from a closed local port, the settings and logs live in
new temporary folders.  It asserts:

1. ``v09`` (V-09): the "Fluid temperature" tab of the results window: the last-year chart
   has the y label "Temperature [°C]", both charts a legend below the plot (outside the
   axes, never over the curves), the x axis "Time [a]" on the first and the months
   ("Month of year N", ticks 1 … 12) on the last-year chart; the simulation results
   window: "Time [a]", and "Last simulation year" by month;
2. ``map`` (V-08, B-02): the combo "soilMapQuantity" left of "Background map"; the cursor
   text over the map is one line "x = … m   y = … m   T = … °C" (also with a background
   image), without a value outside the map; the fluid chart's "t = … a   T = … °C";
   "Change ΔT [K]" draws grid - base (levels, colour bar "ΔT [K]", title, cursor
   "ΔT = …", picker), the setting is saved (``settings.reload``) and the other window
   follows both ways;
3. ``reference`` (B-07b / OW-01): a result whose limits apply at the BHE inlet: the key
   figures are named "… at the BHE inlet …" with the inlet's values and the outlet's as a
   second line; the limit lines say "(BHE inlet)" and the inlet curve is drawn on top; the
   summary card of the results window too; ``limit_report`` names the inlet / the mean;
   the live optimization chart titles (``OptimizationDialog._fluid_titles``);
4. ``invalid`` (V-26a): a result with NaN values (with and without the backend's
   "invalid" entries) is never "met": "not valid", the permit button "not met", the card
   value "–" in red, ``limit_report`` "(no valid result)";
5. ``checks`` (V-23): the free-cooling key figure of a result with that metadata (built
   here: U12 makes it in the backend), the note when the demand's free-cooling temperature
   changed since; a stored base-load entry of batch P1 is ignored (batch P3: removed);
6. ``load`` (WF-06b): ``gui.core.load_figures`` on a made-up year; both windows show
   "Extraction / injection" and "Peak extraction / injection" instead of the summed ground
   energy, no "Specific" (batch P3);
7. ``permit`` (WF-06c, WF-06d): no limits -> "Permit criteria: no limits", neutral grey
   (not red); the rows of the temperature choice are compact;
8. ``names`` (V-18): a system's own name in the window title, the key figures' heading
   and the export of the results window;
9. ``german``: the same windows in German (no error, every key figure's value with a
   no-break space before its unit, the combo filled).

Exit code 1 on a failure.
"""

from __future__ import annotations

import argparse
import dataclasses
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if sys.platform == "win32" and os.path.isdir(_FONTS):
    os.environ.setdefault("QT_QPA_FONTDIR", _FONTS)
for _env in ("OPTIGEOS_DATA_DIR", "OPTIGEOS_LOG_DIR"):
    os.environ[_env] = tempfile.mkdtemp(prefix="results_view_check_")
os.environ.setdefault("NUMBA_CACHE_DIR", tempfile.mkdtemp(prefix="results_view_numba_"))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

PARTS = ("v09", "map", "reference", "invalid", "checks", "load", "permit", "names", "german")
_PARSER = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
_PARSER.add_argument("--part", default=",".join(PARTS), help="comma-separated: " + ", ".join(PARTS))
ARGS = _PARSER.parse_args()

import numpy as np  # noqa: E402
from PySide6 import QtWebEngineWidgets  # noqa: E402,F401  (before the QApplication)

import run_checks  # noqa: E402  (the project is read and simulated as the stage checks do)

NBSP = chr(0xA0)
FAILED = []
CALLBACK_ERRORS = []
CLOSED_PORT_URL = "http://127.0.0.1:9/{z}/{x}/{y}.png"


def _record_error(kind, value, trace):
    CALLBACK_ERRORS.append(f"{kind.__name__}: {value}"[:240])
    sys.__excepthook__(kind, value, trace)


sys.excepthook = _record_error


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return ok


def settle(ms=300):
    from PySide6.QtCore import QCoreApplication

    end = time.perf_counter() + ms / 1000.0
    while True:
        try:
            QCoreApplication.processEvents()
        except Exception as exc:  # noqa: BLE001  (an error raised in a Qt callback)
            import traceback

            CALLBACK_ERRORS.append(f"{type(exc).__name__}: {exc}"[:240])
            traceback.print_exc()
        if time.perf_counter() >= end:
            break
        time.sleep(0.01)


# ---------------------------------------------------------------------------
# the results
# ---------------------------------------------------------------------------
def simulate_s1():
    """``(run, result, states)`` of S1 as the stage checks build it."""
    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter, run_cache

    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    states = run_checks._plant_states(project, "1")
    start, years, operate, plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants
    )
    started = time.perf_counter()
    result = run_simulation(cfg)
    print(f"      S1 simulated in {time.perf_counter() - started:.1f} s", flush=True)
    run = run_cache.new_run("simulation", inputs=run_cache.copy_inputs(project))
    run.update(sim=result, array_index=1, array_name="BHE system 1", array_states=states)
    return run, result, states


def variant(result, **changes):
    """A copy of ``result`` with other fields (the arrays shared) and its own metadata."""
    meta = dict(result.metadata or {})
    meta.update(changes.pop("meta", {}))
    for key in changes.pop("drop", ()):
        meta.pop(key, None)
    return dataclasses.replace(result, metadata=meta, **changes)


def with_run(run, result):
    """A copy of the run cache ``run`` that shows ``result``."""
    out = dict(run)
    out["sim"] = result
    out["run_id"] = f"{run.get('run_id')}-{id(result)}"
    return out


def inlet_result(result):
    """S1 checked at the BHE inlet (as the backend stores such a result)."""
    from backend.services.optimization_service import limit_violations

    shown = dataclasses.replace(result, fluid_reference="inlet")
    limits = dict((result.metadata or {}).get("limits") or {})
    limits["fluid_reference"] = "inlet"
    readings = {"t_out_min": shown.min_checked_temperature, "t_out_max": shown.max_checked_temperature}
    con = {
        "T_min": float(limits.get("t_min") if limits.get("t_min") is not None else -3.0) + 273.15,
        "T_max": float(limits.get("t_max") if limits.get("t_max") is not None else 40.0) + 273.15,
        "Delta_T_max_border": 3.0,
    }
    violations = limit_violations(readings, con, soil=False, reference="inlet")
    return variant(shown, meta={"limits": limits, "final_readings": readings, "violations": violations})


def opt_window(run, parent=None):
    """The results window (Results button) of ``run``, its web map left out."""
    from gui.dialogs import opt_results_dialog

    original = opt_results_dialog.OptResultsDialog._render_positions
    opt_results_dialog.OptResultsDialog._render_positions = lambda self: None
    try:
        opt = opt_results_dialog.OptResultsDialog(parent, run=run)
        opt.resize(1500, 820)
        opt.show()
        settle(300)
    finally:
        opt_results_dialog.OptResultsDialog._render_positions = original
    return opt


def sim_window(run, result, parent=None, size=(1500, 820)):
    """The simulation results window of ``result``."""
    from gui.core import gui_adapter
    from gui.dialogs.results_dialog import ResultsDialog

    dlg = ResultsDialog(parent, array_name="BHE system 1", run=run)
    dlg.set_result(result, pilots=gui_adapter.pilot_mask(run.get("array_states")))
    dlg.resize(*size)
    dlg.show()
    settle(400)
    return dlg


def close(window):
    """Close a results window and delete it (as the project window does with a page), so
    later language changes and settings do not reach it."""
    from PySide6.QtCore import QCoreApplication, QEvent

    from gui.core.chart_toolbar import quiet_canvases

    window.done(0)
    # a chart drawing still queued must not reach the deleted canvases (as the project
    # window closes a page)
    quiet_canvases(window)
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settle(50)


def kpi_texts(dlg):
    """``[(name, value line, second line)]`` of the key figures of the results window."""
    from PySide6.QtWidgets import QFrame, QLabel

    out = []
    for block in dlg._left_holder.findChildren(QFrame, "kpiBlock"):  # noqa: SLF001
        if not block.isVisibleTo(dlg):
            continue
        name = block.findChild(QLabel, "kpiName")
        value = block.findChild(QLabel, "kpiValue")
        sub = block.findChild(QLabel, "kpiSub")
        out.append((name.text() if name else "", value.text() if value else "", sub.text() if sub else ""))
    return out


def card_rows(opt):
    """``[(name, value, error, second line)]`` of the summary card of the results window."""
    from PySide6.QtWidgets import QFrame, QLabel

    out = []
    for box in opt._summary_card.findChildren(QFrame, "kpiRow"):  # noqa: SLF001
        name = box.findChild(QLabel, "fieldLabel")
        value = box.findChild(QLabel, "kpiValue")
        sub = box.findChild(QLabel, "hintLabel")
        out.append(
            (
                name.text() if name else "",
                value.text() if value else "",
                value is not None and value.property("state") == "error",
                sub.text() if sub else "",
            )
        )
    return out


def find(rows, start):
    return next((row for row in rows if row[0].startswith(start)), None)


# ---------------------------------------------------------------------------
# 1 V-09
# ---------------------------------------------------------------------------
def part_v09(run, result):
    opt = opt_window(run)
    opt.tabs.setCurrentIndex(1)
    settle(800)
    fig1, fig2 = opt._fluid_canvas_1.figure, opt._fluid_canvas_2.figure  # noqa: SLF001
    ax1, ax2 = fig1.axes[0], fig2.axes[0]
    check(ax2.get_ylabel() == "Temperature [°C]", f"1 the last-year chart has the y label ({ax2.get_ylabel()!r})")
    check(ax1.get_ylabel() == "Temperature [°C]", "1 the first chart has the y label")
    check(bool(fig1.legends) and bool(fig2.legends), f"1 a legend on both figures ({len(fig1.legends)}, {len(fig2.legends)})")
    for name, fig, ax in (("entire period", fig1, ax1), ("last year", fig2, ax2)):
        fig.canvas.draw()
        if not fig.legends:
            continue
        legend_box = fig.legends[0].get_window_extent()
        axes_box = ax.get_window_extent()
        check(legend_box.y1 <= axes_box.y0 + 0.5, f"1 {name}: the legend is below the plot (legend top {legend_box.y1:.0f} <= axes bottom {axes_box.y0:.0f})")
    check(ax1.get_xlabel().endswith("[a]"), f"1 the first chart's x axis: {ax1.get_xlabel()!r}")
    t_end = max(np.asarray(result.time_years, dtype=float))
    year = int(round(t_end))
    ticks = [t.get_text() for t in ax2.get_xticklabels()]
    check(
        ax2.get_xlabel() == f"Month of year {year}" and ticks == [str(m) for m in range(1, 13)],
        f"1 the last-year chart by month: {ax2.get_xlabel()!r}, ticks {ticks[:3]}…{ticks[-1:]}",
    )
    texts = [t.get_text() for t in ax1.texts]
    check(any("T_min (BHE outlet)" in t for t in texts) or not texts, f"1 the limit lines name the point: {texts}")
    title = ax2.get_title()
    check(title.endswith(f"(year {year})"), f"1 last-year title: {title!r}")
    close(opt)
    dlg = sim_window(run, result)
    check(dlg.ax.get_xlabel() == "Time [a]", f"1 the simulation results' chart: {dlg.ax.get_xlabel()!r}")
    dlg.cb_zeitraum.setCurrentIndex(1)
    settle(200)
    check(dlg.ax.get_xlabel() == f"Month of year {year}", f"1 'Last simulation year' by month: {dlg.ax.get_xlabel()!r}")
    # batch P3 (V-09): the legend below the plot, not in it
    dlg.figure.canvas.draw()
    legends = dlg.figure.legends
    below = bool(legends) and legends[0].get_window_extent().y1 <= dlg.ax.get_window_extent().y0 + 0.5
    check(below and dlg.ax.get_legend() is None,
          f"1 the simulation results' chart: the legend below the plot ({len(legends)} legend)")
    from gui.dialogs.results_dialog import last_year

    years = [last_year(t) for t in (29.99989, 30.0, 10.0, 0.9999)]
    check(years == [30, 30, 10, 1], f"1 last_year: the year the axis ends in (timeline from year 20: 30): {years}")
    dlg.cb_zeitraum.setCurrentIndex(0)
    settle(100)
    close(dlg)
    settle(100)


# ---------------------------------------------------------------------------
# 2 V-08 / B-02
# ---------------------------------------------------------------------------
def _message(panel_or_bar, canvas, ax, xy=None, pixel=None):
    from matplotlib.backend_bases import MouseEvent

    if pixel is None:
        pixel = ax.transData.transform(xy)
    px, py = pixel
    return panel_or_bar._mouse_event_to_message(MouseEvent("motion_notify_event", canvas, px, py))


def part_map(run, result):
    from PySide6.QtCore import QPoint

    from gui.core import basemap, plots, settings
    from gui.dialogs import results_dialog

    dlg = sim_window(run, result)
    dlg.tabs.setCurrentIndex(1)
    settle(900)
    panel = dlg.soil_panel
    combo = panel.cmb_quantity
    check(combo.objectName() == "soilMapQuantity" and combo.count() == 2, f"2 the combo soilMapQuantity ({combo.count()} choices)")
    x_combo = combo.mapTo(panel, QPoint(0, 0)).x()
    x_check = panel.chk_background.mapTo(panel, QPoint(0, 0)).x()
    check(x_combo < x_check, f"2 the combo is left of 'Background map' (x {x_combo} < {x_check})")
    check(panel.quantity() == plots.TEMPERATURE and combo.currentData() == plots.TEMPERATURE, "2 the default: the temperature")
    field = panel.content().field
    ax = panel._ax  # noqa: SLF001
    toolbar = panel.toolbar
    middle = (float(np.mean(field.positions[:, 0])), float(np.mean(field.positions[:, 1])))
    message = _message(toolbar, panel.canvas, ax, middle)
    check(bool(message) and "\n" not in message and message.startswith("x =") and "T =" in message and "°C" in message,
          f"2 the cursor text over the map is one line with the temperature ({message!r})")
    box = ax.get_window_extent()
    corner = _message(toolbar, panel.canvas, ax, pixel=(box.x0 + 2, box.y0 + 2))
    inside_grid = plots.map_value_at(field, *ax.transData.inverted().transform((box.x0 + 2, box.y0 + 2)))
    check(inside_grid is None and corner.startswith("x =") and "T =" not in corner,
          f"2 outside the map: no value ({corner!r})")
    # with a background image (the image gives no cursor data)
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    dx, dy = (x1 - x0) / 20.0, (y1 - y0) / 20.0
    to_frame = np.array([[dx, 0.0, x0], [0.0, -dy, y1], [0.0, 0.0, 1.0]])
    rgba = np.full((20, 20, 4), 0.9, dtype=np.float32)
    rgba[..., 3] = 1.0
    image = basemap.BasemapImage(rgba, to_frame, 18, (x0, x1, y0, y1), True, 0.0)
    plots.draw_basemap(ax, image, "© OpenStreetMap contributors")
    panel.canvas.draw()
    message = _message(toolbar, panel.canvas, ax, middle)
    check("\n" not in message and "T =" in message, f"2 with a background image: still one line ({message!r})")
    plots.clear_basemap(ax)
    # the fluid chart
    dlg.tabs.setCurrentIndex(0)
    settle(300)
    dlg.canvas.draw()
    fbox = dlg.ax.get_window_extent()
    fluid = _message(dlg.chart_bar, dlg.canvas, dlg.ax, pixel=((fbox.x0 + fbox.x1) / 2, (fbox.y0 + fbox.y1) / 2))
    check(fluid.startswith("t = ") and " a   T = " in fluid and "\n" not in fluid, f"2 the fluid chart's cursor text ({fluid!r})")
    dlg.tabs.setCurrentIndex(1)
    settle(300)
    # the other window, its map shown
    opt = opt_window(run)
    opt.tabs.setCurrentIndex(2)
    settle(800)
    # change ΔT
    combo.setCurrentIndex(combo.findData(plots.CHANGE))
    settle(400)
    ax = panel._ax  # noqa: SLF001
    check(panel.quantity() == plots.CHANGE and settings.get("soil_map_quantity") == plots.CHANGE, "2 'Change ΔT [K]': the setting is saved")
    settings.reload()
    check(settings.get("soil_map_quantity") == plots.CHANGE, "2 the setting survives settings.reload()")
    check(results_dialog.map_quantity() == plots.CHANGE, "2 map_quantity() reads it")
    change = plots.map_values(field, plots.CHANGE)
    levels = np.asarray(panel._contours.levels, dtype=float)  # noqa: SLF001
    low, high = float(np.nanmin(change)), float(np.nanmax(change))
    span = high - low
    check(levels[0] <= low + 0.05 * span and levels[-1] >= high - 0.05 * span and levels[0] > -abs(high) - 1.0,
          f"2 the ΔT map: levels {levels[0]:.3f} … {levels[-1]:.3f} K span grid - base {low:.3f} … {high:.3f} K")
    bar_labels = [a.get_ylabel() for a in panel.figure.axes if a is not ax]
    check("ΔT [K]" in bar_labels, f"2 colour bar label {bar_labels}")
    check(ax.get_title().startswith("Ground temperature change ΔT [K]"), f"2 title {ax.get_title()!r}")
    message = _message(toolbar, panel.canvas, ax, middle)
    check("ΔT = " in message and message.endswith(" K") and "\n" not in message, f"2 the cursor text shows ΔT ({message!r})")
    describe = panel.picker._describe  # noqa: SLF001
    text = describe(0) if callable(describe) else ""
    check(text.startswith("ΔT = ") and text.endswith(" K"), f"2 the picker shows ΔT ({text!r})")
    other = opt.soil_panel
    check(other.quantity() == plots.CHANGE and other.cmb_quantity.currentData() == plots.CHANGE,
          "2 the other window followed (ΔT)")
    other_bar = [a.get_ylabel() for a in other.figure.axes if a is not other._ax]  # noqa: SLF001
    check("ΔT [K]" in other_bar, f"2 the other window's map shows ΔT {other_bar}")
    # back from the other window
    other.cmb_quantity.setCurrentIndex(other.cmb_quantity.findData(plots.TEMPERATURE))
    settle(400)
    check(panel.quantity() == plots.TEMPERATURE and combo.currentData() == plots.TEMPERATURE
          and settings.get("soil_map_quantity") == plots.TEMPERATURE, "2 back to the temperature from the other window: both follow")
    bar_labels = [a.get_ylabel() for a in panel.figure.axes if a is not panel._ax]  # noqa: SLF001
    check("Temperature [°C]" in bar_labels, f"2 the temperature map again {bar_labels}")
    close(opt)
    close(dlg)
    settle(100)


# ---------------------------------------------------------------------------
# 3 the limits at the BHE inlet
# ---------------------------------------------------------------------------
def part_reference(run, result):
    from backend.models import fluid_reference
    from gui.dialogs.optimization_dialog import OptimizationDialog
    from gui.widgets import limit_report
    from types import MethodType, SimpleNamespace

    r_in = inlet_result(result)
    run_in = with_run(run, r_in)
    dlg = sim_window(run_in, r_in)
    rows = kpi_texts(dlg)
    min_name = str(fluid_reference.label("inlet", "min"))
    row = find(rows, min_name)
    want = f"{r_in.min_checked_temperature:.1f}{NBSP}°C"
    check(row is not None and want in row[1], f"3 '{min_name}': {row[1][:90] if row else None!r} has {want!r}")
    outlet = f"BHE outlet: {result.min_mean_fluid_temperature:.1f}{NBSP}°C"
    check(row is not None and row[2] == outlet, f"3 the outlet's value as the second line ({row[2] if row else None!r})")
    check(abs(r_in.min_checked_temperature - float(np.nanmin(result.inlet_temperature))) < 1e-9,
          f"3 the inlet's min is the checked value ({r_in.min_checked_temperature:.3f} °C)")
    check(not any("outlet temperature" in name.lower() for name, _v, _s in rows), "3 no key figure says 'outlet temperature'")
    texts = [t.get_text() for t in dlg.ax.texts]
    check(any("(BHE inlet)" in t for t in texts), f"3 the limit lines say where they apply: {texts}")
    current = [ln for ln in dlg.ax.get_lines() if str(ln.get_label()).startswith("Current")]
    check(bool(current) and str(current[-1].get_label()).endswith("Borehole inlet"),
          f"3 the inlet curve is drawn on top ({current[-1].get_label() if current else None!r})")
    close(dlg)
    opt = opt_window(run_in)
    rows = card_rows(opt)
    name = f"{fluid_reference.label('inlet', 'plain')}: min. / max."
    row = find(rows, name)
    check(row is not None and row[3].startswith("BHE outlet: "), f"3 the summary card names the inlet: {row}")
    opt.tabs.setCurrentIndex(1)
    settle(500)
    texts = [t.get_text() for t in opt._fluid_canvas_1.figure.axes[0].texts]  # noqa: SLF001
    check(any("(BHE inlet)" in t for t in texts), f"3 the results window's limit lines: {texts}")
    close(opt)
    lines = limit_report.violation_lines(
        [
            {"system": "A", "kind": "T_min", "value": -4.0, "limit": -3.0, "reference": "inlet"},
            {"system": "A", "kind": "T_max", "value": 41.0, "limit": 40.0, "reference": "mean"},
            {"system": "A", "kind": "T_min", "value": -4.0, "limit": -3.0},
        ]
    )
    check(lines == ["A: BHE inlet -4.00 °C < T_min -3 °C", "A: mean fluid 41.00 °C > T_max 40 °C",
                    "A: outlet -4.00 °C < T_min -3 °C"], f"3 limit_report per point: {lines}")
    page = SimpleNamespace(cfg=None, _plants=[], array_states={"fluid_limits": {"reference": "inlet"}}, tr=lambda s: s)
    page._fluid_reference = MethodType(OptimizationDialog._fluid_reference, page)  # noqa: SLF001
    # batch P3 (B-07a): short titles, the symbol in math mode
    titles = OptimizationDialog._fluid_titles(page)  # noqa: SLF001
    check(titles[0] == "$T^{fluid}_{min}$ at the BHE inlet (°C)", f"3 the live charts' titles: {titles}")
    page.array_states = {}
    titles = OptimizationDialog._fluid_titles(page)  # noqa: SLF001
    check(titles[1] == "$T^{fluid}_{max}$ at the BHE outlet (°C)", f"3 … at the outlet: {titles[1]!r}")
    page._plants = [{"states": {"fluid_limits": {"reference": "inlet"}}}, {"states": {}}]
    titles = OptimizationDialog._fluid_titles(page)  # noqa: SLF001
    check(titles[0] == "$T^{fluid}_{min}$ (°C)", f"3 … systems with different points: {titles[0]!r}")


# ---------------------------------------------------------------------------
# 4 NaN never "met"
# ---------------------------------------------------------------------------
def part_invalid(run, result):
    from gui.widgets import limit_report

    nan = np.full_like(np.asarray(result.outlet_temperature, dtype=float), np.nan)
    invalid = [
        {"system": None, "index": None, "kind": "invalid", "key": "t_out_min", "value": float("nan"), "limit": None},
        {"system": None, "index": None, "kind": "invalid", "key": "t_out_max", "value": float("nan"), "limit": None},
    ]
    judged = variant(result, outlet_temperature=nan, inlet_temperature=nan, peaks=None,
                     meta={"final_readings": {}, "violations": invalid})
    plain = variant(result, outlet_temperature=nan, inlet_temperature=nan, peaks=None,
                    drop=("final_readings", "violations"))
    for what, r in (("with the backend's 'invalid' entries", judged), ("without entries", plain)):
        run_x = with_run(run, r)
        dlg = sim_window(run_x, r)
        rows = kpi_texts(dlg)
        fluid = [row for row in rows if row[0].startswith(("Min. fluid", "Max. fluid"))]
        check(len(fluid) == 2 and all("not" + NBSP + "valid" in v and "✓" not in v for _n, v, _s in fluid),
              f"4 {what}: both fluid figures 'not valid' ({[v[-60:] for _n, v, _s in fluid]})")
        check(all("✓" not in v for _n, v, _s in rows), "4 … no '✓ met' anywhere")
        check(any("not valid (NaN)" in s for _n, _v, s in fluid) or what.startswith("without"),
              f"4 … the text of the 'invalid' entry ({[s for _n, _v, s in fluid]})")
        check(dlg.btn_permit.property("state") == "fail" and "not met" in dlg.btn_permit.text(),
              f"4 … the permit button: {dlg.btn_permit.text()!r} ({dlg.btn_permit.property('state')})")
        close(dlg)
        opt = opt_window(run_x)
        row = find(card_rows(opt), "Fluid temperature at the BHE outlet")
        check(row is not None and row[1].startswith("–") and row[2], f"4 … the summary card: {row}")
        close(opt)
    lines = limit_report.violation_lines(invalid, "BHE system 1")
    check(len(lines) == 2 and all("(no valid result)" in line for line in lines), f"4 limit_report: {lines}")


# ---------------------------------------------------------------------------
# 5 free cooling (and a stored base-load entry, ignored)
# ---------------------------------------------------------------------------
class _Host:
    """What a results window reads of the project window: the project (scenarios, names)
    and the current demand of system 1."""


def make_host(name=None, limit_temperature=None):
    from PySide6.QtWidgets import QWidget

    host = QWidget()
    host.project = {"versions": [], "_version_counter": 0}
    if name:
        host.project["system_names"] = {"1": name}
    demand = {"cooling_mode": "passive"}
    if limit_temperature is not None:
        demand["limit_temperature"] = limit_temperature
    host.array1 = _Host()
    host.array1.array_states = {"demand": demand}
    host.resize(1500, 820)
    return host


def checked_result(result, violated=True):
    """S1 with the metadata of the free-cooling check (U12's keys) and a base-load entry of
    batch P1 (ignored since batch P3)."""
    limits = dict((result.metadata or {}).get("limits") or {})
    return variant(
        result,
        meta={
            "limits": limits,
            "base_load": {
                "reference": "outlet", "t_min": 12.0, "t_max": 18.0, "min": 11.44, "max": 19.0,
                "month_min": 2, "month_max": 8, "violated": violated,
            },
            "free_cooling": {
                "limit_c": 16.0, "share_covered": 0.1597, "hours_above": 1234.0,
                "max_outlet_in_cooling": 21.2, "mode": "passive", "share_entered": None,
            },
        },
    )


def part_checks(run, result):
    from gui.dialogs.results_dialog import ResultsDialog

    r = checked_result(result)
    run_x = with_run(run, r)
    host = make_host(limit_temperature=18.0)
    dlg = ResultsDialog(host, array_name="BHE system 1", run=run_x)
    dlg.set_result(r)
    dlg.resize(1500, 820)
    dlg.show()
    settle(400)
    rows = kpi_texts(dlg)
    base = find(rows, "Min. / max. monthly mean (base load)")
    check(base is None, f"5 a stored base-load entry: no figure ({base!r})")
    free = find(rows, "Free cooling")
    check(free is not None and f"16{NBSP}%" in free[1] and "cooling energy covered" in free[1],
          f"5 the free-cooling figure ({free[1][-120:] if free else None!r})")
    check(free is not None and free[2] == f"Checked with 16.0{NBSP}°C; calculate again to check with 18.0{NBSP}°C.",
          f"5 … the note on the changed temperature ({free[2] if free else None!r})")
    check(dlg.btn_permit.property("state") != "fail",
          f"5 a stored broken base-load entry does not fail the permit button ({dlg.btn_permit.property('state')!r})")
    close(dlg)
    ok = checked_result(result, violated=False)
    host.array1.array_states["demand"]["limit_temperature"] = 16.0
    dlg = ResultsDialog(host, array_name="BHE system 1", run=with_run(run, ok))
    dlg.set_result(ok)
    dlg.show()
    settle(300)
    rows = kpi_texts(dlg)
    free = find(rows, "Free cooling")
    check(free is not None and not free[2], "5 the same free-cooling temperature: no note")
    close(dlg)
    opt = opt_window(run_x, parent=host)
    rows = card_rows(opt)
    base = find(rows, "Min. / max. monthly mean (base load)")
    free = find(rows, "Free cooling")
    check(base is None, f"5 the summary card: no base-load row {base}")
    check(free is not None and free[1] == f"16{NBSP}%", f"5 the summary card: free cooling {free}")
    close(opt)
    plain = with_run(run, result)
    dlg = sim_window(plain, result)
    names = [n for n, _v, _s in kpi_texts(dlg)]
    check(not any(n.startswith(("Min. / max. monthly", "Free cooling")) for n in names), "5 without the metadata: neither figure")
    close(dlg)
    host.deleteLater()


# ---------------------------------------------------------------------------
# 6 load figures
# ---------------------------------------------------------------------------
def part_load(run, result, states):
    from gui.core import load_figures
    from gui.dialogs.results_dialog import plant_load_figures

    year = np.r_[np.full(4380, 1000.0), np.full(4380, -500.0)]
    fig = load_figures.figures(year, 1, drilled_m=200.0)
    check(abs(fig.extraction_mwh - 4.38) < 1e-9 and abs(fig.injection_mwh - 2.19) < 1e-9,
          f"6 energies {fig.extraction_mwh:.3f} / {fig.injection_mwh:.3f} MWh/a (4.380 / 2.190)")
    check(fig.peak_extraction_kw == 1.0 and fig.peak_injection_kw == 0.5, "6 peaks 1.0 / 0.5 kW")
    check(abs(fig.total_mwh - float(np.sum(np.abs(year))) / 1e6) < 1e-12 and fig.peak_kw == 1.0,
          "6 together: the summed figures of before")
    specific = fig.specific()
    check(specific is not None and abs(specific[0] - 5.0) < 1e-9 and abs(specific[1] - 21.9) < 1e-9,
          f"6 specific (extraction): {specific} (5 W/m, 21.9 kWh/(m a))")
    cooling = load_figures.figures(-year, 1, drilled_m=200.0)
    check(cooling.dominant == load_figures.INJECTION and abs(cooling.specific()[1] - 21.9) < 1e-9,
          "6 cooling-dominated: the specific values of the injection")
    check(load_figures.figures(year, 1).specific() is None and load_figures.drilled_length(0, 100) is None,
          "6 no drilled length: no specific values")
    s1 = plant_load_figures(run, None, 1, states, sim=result)
    check(s1 is not None and s1.extraction_mwh > 0 and s1.drilled_m == len(result.positions) * float(result.length),
          f"6 S1: {s1}")
    dlg = sim_window(run, result)
    rows = kpi_texts(dlg)
    names = [n for n, _v, _s in rows]
    for name in ("Extraction / injection", "Peak extraction / injection"):
        check(name in names, f"6 the simulation results show '{name}'")
    # batch P3 (6.1): no values per drilled metre
    check("Specific" not in names, f"6 … no 'Specific' row: {names}")
    row = find(rows, "Extraction / injection")
    want = f"{s1.extraction_mwh:.1f} / {s1.injection_mwh:.1f}{NBSP}MWh/a"
    check(row is not None and want in row[1], f"6 … {want!r}")
    close(dlg)
    opt = opt_window(run)
    rows = card_rows(opt)
    names = [n for n, _v, _e, _s in rows]
    check(all(n in names for n in ("Extraction / injection", "Peak extraction / injection"))
          and "Specific" not in names
          and not any("Ground energy" in n or n == "Peak ground load" for n in names),
          f"6 the summary card: {names}")
    close(opt)


# ---------------------------------------------------------------------------
# 7 the permit button and the temperature rows
# ---------------------------------------------------------------------------
def part_permit(run, result):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QLabel

    none = variant(result, meta={"limits": {}}, drop=("final_readings", "violations"))
    dlg = sim_window(with_run(run, none), none, size=(1920, 1010))
    button = dlg.btn_permit
    check(button.property("state") == "idle" and button.text().replace("\n", " ") == "Permit criteria: no limits",
          f"7 no limits: {button.text()!r} ({button.property('state')})")
    image = button.grab().toImage()
    color = QColor(image.pixel(image.width() // 2, 3))
    red = color.red() > 180 and color.green() < 120 and color.blue() < 120
    check(not red, f"7 … neutral, not red ({color.name()})")
    fc = dlg.fluid_choice
    heights = []
    for key, text in fc._kind_texts.items():  # noqa: SLF001
        row = text.parentWidget()
        heights.append((key, row.height(), text.height()))
    check(all(h <= t + 10 for _k, h, t in heights), f"7 the temperature rows are as tall as their text {heights}")
    gaps = []
    rows = [fc._kind_texts[k].parentWidget() for k in ("mean", "inlet", "outlet")]  # noqa: SLF001
    for a, b in zip(rows, rows[1:]):
        gaps.append(b.mapTo(fc, QPoint(0, 0)).y() - (a.mapTo(fc, QPoint(0, 0)).y() + a.height()))
    check(all(g <= 8 for g in gaps), f"7 … and close together (gaps {gaps} px)")
    font_px = fc._kind_texts["mean"].fontInfo().pixelSize()  # noqa: SLF001
    field_px = [lbl.fontInfo().pixelSize() for lbl in fc.findChildren(QLabel) if lbl.objectName() == "fieldLabel"]
    check(not field_px or abs(font_px - field_px[0]) <= 1, f"7 … at the size of the field labels ({font_px} px vs {field_px})")
    close(dlg)
    met = sim_window(run, result)
    check(met.btn_permit.property("state") == "pass" and met.btn_permit.text().replace("\n", " ") == "Permit criteria: met",
          f"7 S1 within its limits: {met.btn_permit.text()!r}")
    close(met)


# ---------------------------------------------------------------------------
# 8 system names
# ---------------------------------------------------------------------------
def part_names(run, result):
    from PySide6.QtWidgets import QLabel

    from gui.dialogs.results_dialog import ResultsDialog

    host = make_host(name="Haus A")
    dlg = ResultsDialog(host, array_name="BHE system 1", run=run)
    dlg.set_result(result)
    dlg.show()
    settle(300)
    check(dlg.windowTitle().endswith("(Haus A)"), f"8 the window title: {dlg.windowTitle()!r}")
    close(dlg)
    opt = opt_window(run, parent=host)
    check(opt._array_name == "Haus A", f"8 the results window's name: {opt._array_name!r}")  # noqa: SLF001
    names = [s.name for s in opt._export_systems()]  # noqa: SLF001
    check(names == ["Haus A"], f"8 the export names the system: {names}")
    close(opt)
    host.project["system_names"] = {"1": "Haus B"}
    dlg = ResultsDialog(host, array_name="BHE system 1", run=run)
    dlg.set_results([
        {"name": "BHE system 1", "index": 1, "result": result, "limits": None, "pilots": None},
        {"name": "BHE system 2", "index": 2, "result": result, "limits": None, "pilots": None},
    ])
    dlg.show()
    settle(300)
    headings = [w.text() for w in dlg._left_holder.findChildren(QLabel) if w.objectName() == "systemName"]  # noqa: SLF001
    check("Haus B" in headings and "BHE system 2" in headings, f"8 a joint run's headings: {headings}")
    check("Haus B" in dlg.windowTitle(), f"8 … and the title: {dlg.windowTitle()!r}")
    close(dlg)
    host.deleteLater()


# ---------------------------------------------------------------------------
# 9 German
# ---------------------------------------------------------------------------
def part_german(run, result):
    import re

    from gui.core.i18n import apply_language

    apply_language("de")
    settle(200)
    try:
        dlg = sim_window(run, result)
        rows = kpi_texts(dlg)
        check(len(rows) >= 5, f"9 German: {len(rows)} key figures")
        numbers = [v for _n, v, _s in rows if re.search(r"\d", v)]
        bad = [v[-80:] for v in numbers if not re.search(r"\d" + NBSP + r"(°C|K|kW|MWh/a|W/m|%)", v)]
        check(numbers and not bad, f"9 German: every value with a no-break space before its unit {bad[:2]}")
        check(dlg.soil_panel.cmb_quantity.count() == 2, "9 German: the map quantity combo is filled")
        dlg.tabs.setCurrentIndex(1)
        settle(500)
        close(dlg)
        opt = opt_window(run)
        opt.tabs.setCurrentIndex(1)
        settle(500)
        check(bool(opt._fluid_canvas_2.figure.legends), "9 German: the last-year chart has its legend")  # noqa: SLF001
        close(opt)
    finally:
        apply_language("en")
        settle(200)


def main():
    wanted = [p.strip() for p in ARGS.part.split(",") if p.strip()]
    unknown = [p for p in wanted if p not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}; parts: {', '.join(PARTS)}")
        return 2
    run_checks._setup()  # noqa: SLF001
    from gui.core import basemap
    from gui.core.i18n import apply_language

    apply_language("en")
    basemap.TILE_URL = CLOSED_PORT_URL
    basemap.set_background_on(False)
    run, result, states = simulate_s1()
    timings = {}
    for part in wanted:
        t0 = time.perf_counter()
        print(f"--- {part}", flush=True)
        if part == "v09":
            part_v09(run, result)
        elif part == "map":
            part_map(run, result)
        elif part == "reference":
            part_reference(run, result)
        elif part == "invalid":
            part_invalid(run, result)
        elif part == "checks":
            part_checks(run, result)
        elif part == "load":
            part_load(run, result, states)
        elif part == "permit":
            part_permit(run, result)
        elif part == "names":
            part_names(run, result)
        elif part == "german":
            part_german(run, result)
        timings[part] = time.perf_counter() - t0
    check(not CALLBACK_ERRORS, f"no error in a Qt callback {CALLBACK_ERRORS[:3]}")
    print("timings: " + ", ".join(f"{k} {v:.1f} s" for k, v in timings.items()))
    if FAILED:
        print(f"{len(FAILED)} FAILED")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    CODE = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(CODE)
