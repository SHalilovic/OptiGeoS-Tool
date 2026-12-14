# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the optimization page and the results windows of batch T3
(about 1–2 min).

    python -B test/checks/opt_page_check.py [--part live,results]

1. ``live`` -- the live optimization page (``gui/dialogs/optimization_dialog.py``) on the
   project window of a copy of ``S3_multi_systemdesign`` (client 1366 × 698, text size
   100, English), its plants as ``test/stage_checks/run_checks._run_plants`` reads them,
   a fake compute bridge (``submit_optimization`` returns "JOB"; the reports and the
   result are made up and sent through its signals), a made-up extra note of the project
   window (``extra_notes``, batch P1: the d_min notes):

   - the extra note is the first set-up note from the start, after the set-up and at the
     end (once), and "Notes (n)" counts it while the run goes on;

   - before the first report: the calculation page does not scroll, and after the redraw
     timer no chart title runs into its limit label (the empty charts);
   - six iterates (SciPy's iterations 1–6): the charts start at 0 (``_iters``, the first
     x of every optimizer line), a hollow square marks the initial layout, the counter
     reads "Iteration: 5 / <Max. iterations − 1>" and the (i) next to it explains it;
   - three reports of the final check (7–9, the third repeating the result): the counter
     adds "· final check", every chart has one grey band (``finalCheckBand``), its points
     are drawn apart from the optimizer's line, no line of the simulated system's soil, the
     legend has "Final check", the length chart ends on the result;
   - ``runFinished`` with a made-up result (not converged, SciPy status 0, the length
     correction 104 → 110 m, two run notes): the result card shows "Optimization
     finished, not converged", "Iteration limit reached (<Max. iterations>).", "110" and
     "corrected from 104 m"; Cancel and Notes are hidden; "Details and notes (n)" counts the
     set-up and run notes and opens one window (``RunNotesDialog.exec`` replaced) with
     the result text and every note; at 1366 × 698 the card lies inside the column's
     viewport with its scroll bar at 0 and the page does not scroll; a language change
     renders the card again (German when ``app_de.qm`` has the text);
   - closing the page right after a resize raises no ``RuntimeError`` (deleted canvases).
2. ``results`` -- the Simulation results window opened by ``ProjectWindow._start_calculation``
   on a copy of ``S3_multi_simulation`` (a joint simulation, about 10 s), with a scenario of
   a long name saved from it: at 1366 × 698, 1500 × 950 and 1920 × 1010, in English and
   German (also right after the language change, without a resize), the right card is never
   wider than its viewport, every visible text, tick box and button of it ends inside and
   none is cut, the panel ends inside the page, and the period choice shows its whole text.
   A live text size change to 130 % follows (``ResultsDialog.text_size_changed``); a fresh
   process repeats the three sizes at 130 % in both languages (``--child130``).
   The left column ("Key figures", batch P1 B-07a) is measured at the same sizes,
   languages and text sizes: every visible text and button of it ends inside the column's
   viewport, none is cut, and every value has a no-break space between number and unit.
   The two pages of the simulation-only run carry two names (decision 14, WF-06e), in
   English and German, at 100 % and at 130 %: the page opened right after the run is
   "Simulation results" / "Simulationsergebnisse", the page of the Results card "Results
   and borehole layout" / "Ergebnisse und Sondenanordnung" (page title, window title, the
   app window's title, the tool tip of the Results card and of Calculation > Results); at
   1366 × 698 both titles are whole and end before Project details (the German of the
   second only once ``app_de.qm`` has it: a note until then).
   Then (not in the 130 % process) the summary card of the results window (Results
   button) for system 1 of the run alone, without peak loads (batch P1 WF-06a): the row
   "Fluid temperature at the BHE outlet (heat pump inlet): min. / max." with the limits in
   its tooltip, red when a limit is broken, and "ΔT at the property boundary"; the button
   "Adopt into the project" (V-04) with a stub project window: shown for a run with an
   optimization (below "Re-optimize fully"), enabled by ``can_adopt``, its click calls
   ``adopt``, disabled with the reason as tooltip afterwards, absent for a simulation; the
   "Borehole layout" map is OpenStreetMap only (batch P3: no own map layers, no layers
   control).

The stage projects are opened from copies, the runs go to a temporary folder (the
project window's ``ComputeBridge(run_dir=…)``), the questions of ``leave_guard`` and the
message boxes answer themselves.  Exit code 1 on a failure.
"""

from __future__ import annotations

import argparse
import dataclasses
import functools
import html
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# the project map and the results' map are web views: without a GPU offscreen (as the
# other checks with a project window)
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if sys.platform == "win32" and os.path.isdir(_FONTS):
    os.environ.setdefault("QT_QPA_FONTDIR", _FONTS)
for _env in ("OPTIGEOS_DATA_DIR", "OPTIGEOS_LOG_DIR"):
    if not os.environ.get(_env):
        os.environ[_env] = tempfile.mkdtemp(prefix="opt_page_check_")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

PARTS = ("live", "results")
_PARSER = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
_PARSER.add_argument("--part", default=",".join(PARTS), help="comma-separated: live, results")
_PARSER.add_argument("--child130", action="store_true", help=argparse.SUPPRESS)
ARGS = _PARSER.parse_args()
CHILD = ARGS.child130

import numpy as np  # noqa: E402
import shiboken6  # noqa: E402
from matplotlib.colors import to_hex  # noqa: E402
from PySide6 import QtWebEngineWidgets  # noqa: E402,F401  (before the QApplication)
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPoint, QSize, Signal  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QAbstractButton,
    QApplication,
    QFrame,
    QLabel,
    QLineEdit,
    QMessageBox,
    QStyle,
    QStyleOptionComboBox,
    QWidget,
)

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import settings  # noqa: E402

initialize_database()
settings.load()
from gui.core.i18n import apply_language, translator_for  # noqa: E402
from gui.style import load_style, scale_app_font, set_text_size  # noqa: E402

APP.setStyle("Fusion")
set_text_size(130 if CHILD else 100)
scale_app_font(APP)
APP.setStyleSheet(load_style("app.qss", "buttons.qss"))
apply_language("en")

from backend.callbacks.progress import OptimizationProgress  # noqa: E402
from backend.models.results import OptimizationResult  # noqa: E402
from gui.core import compute_bridge  # noqa: E402
from gui.core import project as project_mod  # noqa: E402
from gui.dialogs import results_dialog  # noqa: E402
from gui.dialogs.optimization_dialog import OptimizationDialog  # noqa: E402
from gui.dialogs.results_dialog import ResultsDialog  # noqa: E402
from gui.style import live  # noqa: E402
from gui.widgets import leave_guard, run_notes_ui  # noqa: E402
import gui.windows.project_window as project_window  # noqa: E402

FAILED = []
NOTES = []
TMP = tempfile.mkdtemp(prefix="opt_page_check_runs_")
RUN_DIR = os.path.join(TMP, "runs")
os.makedirs(RUN_DIR, exist_ok=True)
# errors raised in Python code that Qt called (timers, slots): recorded, they fail the check
CALLBACK_ERRORS = []
LONG_NAME = "Variante C – längere Sonden mit freier Kühlung und Warmwasser"
# a note of the project window on the run (batch P1: BHEs closer than d_min, ROB-06)
EXTRA_NOTE = "Made-up extra note: two BHEs of system 3 are closer than d_min."
NBSP = "\u00a0"
# a number and its unit in a key figure (batch P1: kept together by a no-break space)
_UNIT = r"(°C|K\b|kW|MWh/a|W/m|kWh/\(m|%)"
SIZES = ((1366, 698), (1500, 950), (1920, 1010))


def _record_error(kind, value, trace):
    CALLBACK_ERRORS.append(f"{kind.__name__}: {value}"[:240])
    sys.__excepthook__(kind, value, trace)


sys.excepthook = _record_error


def check(ok, what):
    """Print and count one assertion."""
    tag = "[130] " if CHILD else ""
    print(("ok    " if ok else "FAIL  ") + tag + what, flush=True)
    if not ok:
        FAILED.append(tag + what)
    return ok


def note(text):
    """A remark that is not a failure."""
    print("note  " + text, flush=True)
    NOTES.append(text)


def settle(ms=60):
    """Process events for ``ms`` milliseconds (an error raised by a callback is recorded)."""
    end = time.perf_counter() + ms / 1000.0
    while True:
        try:
            APP.processEvents()
        except Exception as exc:  # noqa: BLE001  (PySide passes callback errors on here)
            CALLBACK_ERRORS.append(f"{type(exc).__name__}: {exc}"[:240])
        if time.perf_counter() >= end:
            break
        time.sleep(0.01)


# ------------------------------------------------------------------ the app around it
project_window.ComputeBridge = functools.partial(compute_bridge.ComputeBridge, run_dir=RUN_DIR)
project_mod.add_recent = lambda _path: None
leave_guard.ask_unsaved = lambda *_a, **_k: leave_guard.DISCARD
leave_guard.ask_project_close = lambda *_a, **_k: leave_guard.DISCARD
leave_guard.ask_stop_calculation = lambda *_a, **_k: True
QMessageBox.question = staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes)
QMessageBox.information = staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Ok)
QMessageBox.warning = staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Ok)


def load_copy(name):
    """``(project, path)`` of a copy of the stage project ``name`` in the temporary folder."""
    source = os.path.join(ROOT, "test", "stage_checks", name + ".optigeos")
    target = os.path.join(TMP, name + ".optigeos")
    shutil.copyfile(source, target)
    return project_mod.load_project(target), target


def open_window(name, size):
    """A shown project window of a copy of ``name``."""
    project, path = load_copy(name)
    pw = project_window.ProjectWindow(project, path)
    pw.resize(*size)
    pw.show()
    settle(200)
    return pw


def close_window(pw):
    """Close a project window without its questions (rule 12 of the T3 spec)."""
    pw._closing_confirmed = True
    pw.close()
    settle(100)


# ------------------------------------------------------------------ 1 live page
class _NullLog:
    """The run log of the fake bridge: writes nothing."""

    path = None

    def __getattr__(self, _name):
        return lambda *_a, **_k: None


class FakeBridge(QObject):
    """The signals and calls of ``ComputeBridge`` the live page uses; nothing runs."""

    runProgress = Signal(str, object)
    runFinished = Signal(str, object)
    runFailed = Signal(str, str)

    def __init__(self):
        super().__init__()
        self.submitted = []
        self.cancelled = []

    def new_log(self, _kind, _name):
        return _NullLog()

    def submit_optimization(self, cfg, name=None, log=None, simulate_final=False):
        del name, log, simulate_final
        self.submitted.append(cfg)
        return "JOB"

    def cancel(self, job_id):
        self.cancelled.append(job_id)

    def job(self, _job_id):
        return None


def _hex(color):
    try:
        return to_hex(color)
    except ValueError:
        return str(color)


def _series_lines(ax):
    return [ln for ln in ax.get_lines() if ln.get_gid() in ("optimizer", "start", "check", "last")]


def title_clashes(fig):
    """The charts whose title runs into the limit label on the right (6 px apart, as
    ``OptimizationDialog._fit_titles`` places them)."""
    fig.draw_without_rendering()
    renderer = fig.canvas.get_renderer()
    out = []
    for ax in fig.axes:
        left, right = ax._left_title, ax._right_title  # noqa: SLF001
        if not (left.get_text() and right.get_text()):
            continue
        a, b = left.get_window_extent(renderer), right.get_window_extent(renderer)
        if a.x1 + 6 > b.x0:
            out.append(f"{left.get_text()} | {right.get_text()} ({a.x1:.0f} > {b.x0:.0f})")
    return out


def page_scroll(dlg):
    return dlg.content_scroll.verticalScrollBar().maximum()


def part_live():
    """Item 1 of the module text."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "run_checks", os.path.join(ROOT, "test", "stage_checks", "run_checks.py")
    )
    run_checks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run_checks)

    pw = open_window("S3_multi_systemdesign", (1366, 698))
    plants = run_checks._run_plants(pw.project)  # noqa: SLF001
    check(len(plants) == 2 and any(p["role"] == "sim" for p in plants), "S3_multi_systemdesign: two plants, one simulated")
    first = next(p for p in plants if p["role"] == "opt")
    bridge = FakeBridge()
    names = ", ".join(p["name"] for p in plants)
    dlg = OptimizationDialog(
        bridge, first["index"], first["states"], names, pw, plants=plants, extra_notes=[EXTRA_NOTE]
    )
    check(dlg._notes["setup"] == [EXTRA_NOTE], f"extra notes: the first set-up note from the start {dlg._notes['setup']}")  # noqa: SLF001
    if hasattr(pw, "_open_live_optimization"):
        pw._open_live_optimization(dlg)  # noqa: SLF001
    else:
        pw.open_page(dlg)
    t0 = time.perf_counter()
    while dlg.job_id is None and time.perf_counter() - t0 < 180:
        settle(50)
    if not check(dlg.job_id == "JOB" and bridge.submitted, f"the page queued its run ({time.perf_counter() - t0:.1f} s set-up)"):
        close_window(pw)
        return
    setup = list(dlg._notes["setup"])  # noqa: SLF001
    check(setup[:1] == [EXTRA_NOTE] and setup.count(EXTRA_NOTE) == 1, f"extra notes: first among the {len(setup)} set-up notes after the set-up")
    counted = run_notes_ui.count_notes(dlg._notes)  # noqa: SLF001
    check(dlg.btn_notes.isVisibleTo(dlg) and dlg.btn_notes.text() == f"Notes ({counted})", f"extra notes: counted by the notes button while running ({dlg.btn_notes.text()!r})")
    cfg = dlg.cfg
    cap = dlg._maxiter()  # noqa: SLF001
    check(isinstance(cap, int) and cap > 1, f"Max. iterations of the run: {cap}")
    # the empty charts at their final size (the redraw timer after the canvases' resize)
    settle(600)
    check(page_scroll(dlg) == 0, f"1366 × 698, empty charts: the page does not scroll (max {page_scroll(dlg)})")
    clashes = title_clashes(dlg.fig_charts)
    check(not clashes, f"empty charts after the redraw timer: no title runs into its limit label {clashes}")
    check(dlg.btn_cancel_run.isVisibleTo(dlg) and not dlg.result_card.isVisibleTo(dlg), "while running: Cancel shown, no result card")

    meta_systems = list((cfg.metadata or {}).get("systems") or [])
    roles = [s.get("mode", "opt") for s in meta_systems]
    i_opt = roles.index("opt")
    i_sim = roles.index("sim")
    positions = []
    for s, sys_cfg in zip(meta_systems, cfg.systems):
        pos = s.get("positions")
        if pos is None:
            pos = np.zeros((int(sys_cfg.n_boreholes), 2))
        positions.append(np.asarray(pos, dtype=float).reshape(-1, 2))
    sim_length = float(meta_systems[i_sim].get("length") or 100.0)

    def report(iteration, length, phase=None):
        rows = []
        for i, pos in enumerate(positions):
            if i == i_opt:
                rows.append({"length": length, "positions": pos, "t_out_min": 4.7 - 0.01 * iteration,
                             "t_out_max": 30.0 + 0.1 * iteration, "soil_dt": 2.0 + 0.01 * iteration})
            else:
                # the simulated system: its fluid is a limit of the run, its soil is not
                rows.append({"length": sim_length, "positions": pos, "t_out_min": 5.0,
                             "t_out_max": 29.0, "soil_dt": None})
        top = rows[i_opt]
        progress = OptimizationProgress(
            iteration=iteration, length=length, objective=length, positions=positions[i_opt],
            t_out_min=top["t_out_min"], t_out_max=top["t_out_max"], soil_dt=top["soil_dt"],
            systems=rows, hull_dt=2.05, phase=phase,
        )
        bridge.runProgress.emit("JOB", progress)
        settle(30)

    for k in range(1, 7):
        report(k, 120.0 - 2.0 * (k - 1))
    settle(400)
    check(dlg._iters == [0, 1, 2, 3, 4, 5], f"x of the six iterates: {dlg._iters}")  # noqa: SLF001
    kpi = dlg.lbl_iter.text()
    check(kpi == f"Iteration: 5 / {cap - 1}", f"counter while running: {kpi!r}")
    check("Iteration 0 is the initial layout" in dlg.tip_iter.note(), "the (i) next to the counter explains iteration 0")
    axes = dlg.fig_charts.axes
    opt_lines = [ln for ax in axes for ln in ax.get_lines() if ln.get_gid() == "optimizer"]
    check(opt_lines and all(float(ln.get_xdata()[0]) == 0.0 for ln in opt_lines), f"every optimizer line starts at 0 ({len(opt_lines)} lines)")
    starts = [ln for ax in axes for ln in ax.get_lines() if ln.get_gid() == "start"]
    check(len(starts) >= len(axes) and all(ln.get_marker() == "s" and ln.get_markerfacecolor() == "white" for ln in starts), "hollow squares at the initial layout")
    check(float(axes[-1].get_xlim()[0]) == -0.5, "the x axis starts half an iteration before 0")

    for k, length in ((7, 104.0), (8, 110.0), (9, 110.0)):
        report(k, length, phase="length_correction")
    settle(400)
    kpi = dlg.lbl_iter.text()
    # the parts of the counter are set apart by "  ·  "
    check(" ".join(kpi.split()) == f"Iteration: 5 / {cap - 1} · final check", f"counter during the final check: {kpi!r}")
    check(dlg._correction_x == 6 and dlg._iters[-3:] == [6, 7, 8], f"final check from x = {dlg._correction_x}")  # noqa: SLF001
    axes = dlg.fig_charts.axes
    bands = [sum(1 for p in ax.patches if p.get_gid() == "finalCheckBand") for ax in axes]
    check(bands == [1] * len(axes), f"one grey band per chart: {bands}")
    checks_drawn = [ln for ax in axes for ln in ax.get_lines() if ln.get_gid() == "check"]
    check(checks_drawn and all(min(ln.get_xdata()) >= 6 and ln.get_markerfacecolor() == "white" for ln in checks_drawn), "the final check's points: hollow, apart from the optimizer's line")
    soil_axes = [ax for ax in axes if "property boundary" in ax._left_title.get_text()]  # noqa: SLF001
    # batch P3 (B-07a): short titles in math mode, never cut; the y axis shows every curve
    renderer = dlg.fig_charts.canvas.get_renderer()
    titles = [ax._left_title.get_text() for ax in axes]  # noqa: SLF001
    cut = [ax._left_title.get_text() for ax in axes  # noqa: SLF001
           if ax._left_title.get_window_extent(renderer).x1 > dlg.fig_charts.bbox.x1 + 0.5]  # noqa: SLF001
    check(not cut and any(t.startswith("$T^{fluid}_{min}$") for t in titles),
          f"chart titles {titles}, cut: {cut}")
    hidden = []
    for ax in axes:
        y0, y1 = ax.get_ylim()
        for ln in _series_lines(ax):
            y = np.asarray(ln.get_ydata(), dtype=float)
            y = y[np.isfinite(y)]
            if y.size and (y.min() < y0 or y.max() > y1):
                hidden.append(ax._left_title.get_text())  # noqa: SLF001
    check(not hidden, f"the y axes show the whole curves (cut: {hidden})")
    sim_color = _hex(dlg._systems[i_sim].line)  # noqa: SLF001
    sim_soil = [ln for ax in soil_axes for ln in _series_lines(ax) if _hex(ln.get_color()) == sim_color]
    check(soil_axes and not sim_soil, f"no soil line of the simulated system ({len(soil_axes)} soil chart)")
    legend = [t.get_text() for leg in dlg.fig_charts.legends for t in leg.get_texts()]
    check("Final check" in legend, f"legend: {legend}")
    labels = [t.get_text() for t in axes[0].texts]
    check("Final check" in labels, "'Final check' on the top chart")
    opt_color = _hex(dlg._systems[i_opt].line)  # noqa: SLF001
    last_len = [ln for ln in axes[0].get_lines() if ln.get_gid() == "last" and _hex(ln.get_color()) == opt_color]
    check(last_len and float(last_len[0].get_ydata()[0]) == 110.0, "the length chart ends on the result (110 m)")
    check(page_scroll(dlg) == 0, f"1366 × 698, while running: the page does not scroll (max {page_scroll(dlg)})")
    clashes = title_clashes(dlg.fig_charts)
    check(not clashes, f"charts after the redraw timer: no title runs into its limit label {clashes}")

    # the end of the run: a made-up result
    per = []
    for i, (s, sys_cfg) in enumerate(zip(meta_systems, cfg.systems)):
        per.append({
            "index": s.get("index", i + 1), "name": s.get("name") or sys_cfg.name,
            "mode": s.get("mode", "opt"), "length": 110.0 if i == i_opt else sim_length,
            "positions": positions[i], "n_boreholes": len(positions[i]), "names": [],
        })
    opt_index = per[i_opt]["index"]
    notes = ["Made-up run note A: the final check lengthened the system.",
             "Made-up run note B: a second note of the run."]
    result = OptimizationResult(
        optimal_length=110.0, optimal_positions=positions[i_opt], success=False,
        message="The maximum number of function evaluations is exceeded.", n_iterations=6,
        n_boreholes=len(positions[i_opt]), raw_result=SimpleNamespace(status=0),
        metadata={
            "systems": per, "violations": [], "cancelled": False, "notes": notes,
            "early_stop": None, "length_search": None, "mode": "multi",
            "length_correction": {
                "status": "lengthened", "basis": [], "evaluations": 3,
                "systems": [{"index": opt_index, "status": "lengthened", "from": 104.0, "to": 110.0}],
            },
        },
    )
    bridge.runFinished.emit("JOB", SimpleNamespace(result=result))
    settle(300)
    pw.resize(1366, 698)
    settle(400)
    head = dlg.lbl_result_head.text()
    reason = dlg.lbl_result_reason.text()
    lengths = dlg.lbl_result_lengths.text()
    check(dlg.result_card.isVisibleTo(dlg), "the result card is shown")
    check(head == "Optimization finished, not converged", f"headline: {head!r}")
    check(reason == f"Iteration limit reached ({cap}).", f"reason: {reason!r}")
    check("<b>110</b>" in lengths and "corrected from 104 m" in lengths and "(simulated)" in lengths, f"lengths: {lengths!r}")
    check(not dlg.btn_notes.isVisibleTo(dlg) and not dlg.btn_cancel_run.isVisibleTo(dlg), "at the end: Notes and Cancel hidden")
    shown = run_notes_ui.count_notes(dlg._details_notes())  # noqa: SLF001
    setup_n = len(dlg._notes["setup"])  # noqa: SLF001
    check(shown == setup_n + 2 and dlg.btn_details.text() == f"Details and notes ({shown})", f"button: {dlg.btn_details.text()!r} ({setup_n} set-up notes + 2)")
    captured = {}

    def fake_exec(box):
        captured["title"] = box.windowTitle()
        captured["texts"] = [lab.text() for lab in box.findChildren(QLabel)]
        return 0

    original_exec = run_notes_ui.RunNotesDialog.exec
    run_notes_ui.RunNotesDialog.exec = fake_exec
    try:
        dlg.btn_details.click()
    finally:
        run_notes_ui.RunNotesDialog.exec = original_exec
    texts = captured.get("texts") or []
    details = dlg._details_text()  # noqa: SLF001
    check(captured.get("title") == "Optimization details", f"Details window title: {captured.get('title')!r}")
    check(details in texts and details.startswith("Optimization finished (not converged), 6 iterations.") and "In the charts, iteration 0 is the initial layout" in details, "Details: the full result text and the line on iteration 0")
    wanted = ["• " + n for n in list(dlg._notes["setup"]) + notes]  # noqa: SLF001
    missing = [w for w in wanted if w not in texts]
    check(not missing, f"Details: every note listed ({len(wanted)}; missing {missing[:2]})")
    listed = [t for t in texts if t.startswith("• ")]
    check(dlg._notes["setup"][:1] == [EXTRA_NOTE] and listed[:1] == ["• " + EXTRA_NOTE] and listed.count("• " + EXTRA_NOTE) == 1,  # noqa: SLF001
          f"extra notes: the first note of the Details window at the end ({listed[:1]})")
    # the card at the top of the column at 1366 × 698
    scroll = dlg.left_scroll
    if scroll.widget() is dlg.left_panel:
        port = scroll.viewport()
        top_left = dlg.result_card.mapTo(port, QPoint(0, 0))
        bottom = top_left.y() + dlg.result_card.height()
        right = top_left.x() + dlg.result_card.width()
        check(scroll.verticalScrollBar().value() == 0 and top_left.y() >= 0 and bottom <= port.height() and right <= port.width(),
              f"1366 × 698: the card lies in the column's viewport (y {top_left.y()}–{bottom} of {port.height()}, bar {scroll.verticalScrollBar().value()})")
    else:
        top = dlg.result_card.mapTo(dlg.content_scroll.viewport(), QPoint(0, 0)).y()
        check(top >= 0 and top + dlg.result_card.height() <= dlg.content_scroll.viewport().height(), f"1366 × 698 (one column): the card is in view ({dlg._responsive_mode})")  # noqa: SLF001
    check(page_scroll(dlg) == 0, f"1366 × 698, finished: the page does not scroll (max {page_scroll(dlg)}, mode {dlg._responsive_mode})")  # noqa: SLF001
    # a language change renders the card again
    apply_language("de")
    settle(300)
    source = "Optimization finished, not converged"
    expected = QCoreApplication.translate("OptimizationDialog", source)
    head = dlg.lbl_result_head.text()
    check(head == expected, f"German: the card rendered again ({head!r})")
    german = translator_for("de")("OptimizationDialog", source)
    if german == source:
        note("app_de.qm has no German for the card yet (finish's translations); the German headline is checked in finish's run")
    else:
        check(head == "Optimierung beendet, nicht konvergiert", f"German headline: {head!r}")
    apply_language("en")
    settle(200)
    # closing the page right after a resize
    errors_before = len(CALLBACK_ERRORS)
    stderr, buffer = sys.stderr, io.StringIO()
    sys.stderr = buffer
    try:
        pw.resize(1500, 950)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        dlg.close()
        settle(400)
    finally:
        sys.stderr = stderr
    logged = buffer.getvalue()
    if logged:
        print(logged, file=sys.stderr)
    deleted = [e for e in CALLBACK_ERRORS[errors_before:] if "RuntimeError" in e] + (["stderr"] if "RuntimeError" in logged else [])
    check(not deleted and not shiboken6.isValid(dlg), f"closing the page right after a resize: no RuntimeError, page deleted {deleted}")
    close_window(pw)


# ------------------------------------------------------------------ 2 results window
def _combo_need(combo):
    """The width ``combo`` needs to show its current text whole."""
    option = QStyleOptionComboBox()
    try:
        combo.initStyleOption(option)
    except (AttributeError, TypeError):  # a binding without the protected method
        option.initFrom(combo)
        option.currentText = combo.currentText()
        option.editable = combo.isEditable()
        option.frame = combo.hasFrame()
    metrics = combo.fontMetrics()
    contents = QSize(metrics.horizontalAdvance(combo.currentText()), metrics.height())
    return combo.style().sizeFromContents(QStyle.ContentsType.CT_ComboBox, option, contents, combo).width()


def measure(res, what):
    """The right card and the period choice of the results window ``res`` (item 2)."""
    panel = res.right_panel
    card = panel.widget()
    port = panel.viewport()
    cut = []
    if card.width() > port.width():
        cut.append(f"card {card.width()} > viewport {port.width()}")
    for child in card.findChildren(QLabel) + card.findChildren(QAbstractButton) + card.findChildren(QLineEdit):
        if not child.isVisibleTo(card):
            continue
        right = child.mapTo(card, QPoint(child.width(), 0)).x()
        text = (child.text() if hasattr(child, "text") else "")[:30]
        if right > port.width() + 1:
            cut.append(f"{type(child).__name__} {text!r} ends at {right} > {port.width()}")
        if isinstance(child, (QAbstractButton, QLabel)) and not getattr(child, "wordWrap", lambda: False)():
            need = child.minimumSizeHint().width()
            if child.text() and child.width() < need - 1:
                cut.append(f"{type(child).__name__} {text!r} {child.width()} < {need}")
    page_right = panel.mapTo(res, QPoint(panel.width(), 0)).x()
    if page_right > res.width():
        cut.append(f"panel ends at {page_right} > page {res.width()}")
    check(not cut, f"{what}: right card whole (mode {res._responsive_mode}, panel {panel.width()}, card {card.width()} / min {card.minimumSizeHint().width()}) {cut[:3]}")  # noqa: SLF001
    combo = res.cb_zeitraum
    need = _combo_need(combo)
    check(combo.isVisibleTo(res) and combo.width() >= need - 1, f"{what}: period choice whole ({combo.currentText()!r} {combo.width()} ≥ {need})")


def _plain(text):
    """A label's text without its rich-text tags."""
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def measure_left(res, what):
    """The key figures' column of the results window ``res`` (batch P1, B-07a): every visible
    text and button ends inside the column's viewport and is not cut, and number and unit of
    every value are kept together by a no-break space."""
    panel = res.left_panel
    holder = panel.widget()
    port = panel.viewport()
    cut, spaced, values = [], [], 0
    if holder.width() > port.width() + 1:
        cut.append(f"column {holder.width()} > viewport {port.width()}")
    for child in holder.findChildren(QLabel) + holder.findChildren(QAbstractButton):
        if not child.isVisibleTo(holder):
            continue
        left = child.mapTo(holder, QPoint(0, 0)).x()
        right = child.mapTo(holder, QPoint(child.width(), 0)).x()
        text = (child.text() if hasattr(child, "text") else "")
        short = _plain(text)[:30]
        if left < 0 or right > port.width() + 1:
            cut.append(f"{type(child).__name__} {short!r} {left}–{right} outside 0–{port.width()}")
        if isinstance(child, QLabel) and child.wordWrap():
            need = child.heightForWidth(child.width())
            if text and need > child.height() + 1:
                cut.append(f"QLabel {short!r} {child.height()} px < {need} px")
        elif text and child.width() < child.minimumSizeHint().width() - 1:
            cut.append(f"{type(child).__name__} {short!r} {child.width()} < {child.minimumSizeHint().width()}")
        if isinstance(child, QLabel) and child.objectName() in ("kpiValue", "kpiSub"):
            plain = _plain(text)
            if re.search(r"\d", plain):
                values += 1
                if re.search(r"\d " + _UNIT, plain):
                    spaced.append(plain[:50])
    blocks = [b for b in holder.findChildren(QFrame, "kpiBlock") if b.isVisibleTo(holder)]
    check(not cut and blocks, f"{what}: key figures whole in the column ({len(blocks)} figures, column {port.width()} px) {cut[:3]}")
    check(values > 0 and not spaced, f"{what}: number and unit kept together in {values} values {spaced[:2]}")


# decision 14 (WF-06e): the titles of the two pages of a simulation-only run (the page
# opened right after the run, the page of the Results card)
PAGE_TITLES = {
    "en": ("Simulation results", "Results and borehole layout"),
    "de": ("Simulationsergebnisse", "Ergebnisse und Sondenanordnung"),
}


def _title_cut(label, page, details=None):
    """Why the page title ``label`` is not whole on ``page`` ("" when it is): outside the
    page, over the Project details button ``details``, cut in height, a word wider than the
    label."""
    if not label.isVisibleTo(page):
        return "hidden"
    left = label.mapTo(page, QPoint(0, 0)).x()
    right = label.mapTo(page, QPoint(label.width(), 0)).x()
    if left < 0 or right > page.width() + 1:
        return f"at {left}–{right} outside 0–{page.width()}"
    if details is not None and details.isVisibleTo(page):
        start = details.mapTo(page, QPoint(0, 0)).x()
        if right > start + 1:
            return f"ends at {right} over Project details at {start}"
    if label.wordWrap():
        need = label.heightForWidth(label.width())
        if need > label.height() + 1:
            return f"{label.height()} px < {need} px"
    metrics = label.fontMetrics()
    width = label.contentsRect().width()
    word = max(label.text().split(), key=metrics.horizontalAdvance, default="")
    if metrics.horizontalAdvance(word) > width + 1:
        return f"the word {word!r} is wider than {width} px"
    return ""


def check_titles(pw, res, lang, tag):
    """Decision 14 (WF-06e): the page opened right after the simulation (``res``) and the
    page of the Results card carry two different names (page and window title, the app
    window's title); the Results card and Calculation > Results name the page they open;
    at 1366 × 698 both titles are whole.  The card is clicked while ``res`` is shown (its
    page then returns to ``res``, which the measurements after this use)."""
    from gui.dialogs import opt_results_dialog

    sim_title, card_title = PAGE_TITLES[lang]
    source = PAGE_TITLES["en"][1]
    if lang == "de" and translator_for("de")("OptResultsDialog", source) == source:
        note(f"app_de.qm has no German for {source!r} yet (the gate adds it): "
             f"its German title is checked once it has")
        card_title = None
    pw.resize(1366, 698)
    settle(300)
    shown = res._page_title.text()  # noqa: SLF001
    check(shown == sim_title and sim_title in res.windowTitle() and pw.page_title() == res.windowTitle(),
          f"{tag} {lang}: the page opened after the simulation is {shown!r} (window {res.windowTitle()!r})")
    cut = _title_cut(res._page_title, res, res.btn_details)  # noqa: SLF001
    check(not cut, f"{tag} {lang} 1366 × 698: the title {shown!r} is whole {cut}")
    original = opt_results_dialog.OptResultsDialog._render_positions
    opt_results_dialog.OptResultsDialog._render_positions = lambda self: None  # no web map
    try:
        pw.btn_res.click()
        settle(400)
    finally:
        opt_results_dialog.OptResultsDialog._render_positions = original
    page = pw.pages.currentWidget()
    if not check(isinstance(page, opt_results_dialog.OptResultsDialog),
                 f"{tag} {lang}: the Results card opens the other page ({type(page).__name__})"):
        return
    title = page._title_lbl.text()  # noqa: SLF001
    wanted = card_title if card_title is not None else title
    check(title == wanted and title != shown and title in page.windowTitle() and pw.page_title() == page.windowTitle(),
          f"{tag} {lang}: the page of the Results card is {title!r}, not {shown!r} (window {page.windowTitle()!r})")
    tips = (pw.btn_res.toolTip(), pw._act_results.statusTip(), pw._act_results.toolTip())  # noqa: SLF001
    check(all(tip == title for tip in tips), f"{tag} {lang}: the Results card and Calculation > Results name it {tips}")
    cut = _title_cut(page._title_lbl, page, page.btn_details)  # noqa: SLF001
    check(not cut, f"{tag} {lang} 1366 × 698: the title {title!r} is whole {cut}")
    page.done(0)  # Back
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settle(200)
    check(pw.pages.currentWidget() is res, f"{tag} {lang}: Back returns to {shown!r}")


def part_results():
    """Item 2 of the module text (in the child: the 130 % sizes only)."""
    pw = open_window("S3_multi_simulation", (1500, 950))
    t0 = time.perf_counter()
    pw._start_calculation()  # noqa: SLF001
    res = None
    while time.perf_counter() - t0 < 300:
        settle(50)
        page = pw.pages.currentWidget()
        if isinstance(page, ResultsDialog):
            res = page
            break
    if not check(res is not None, f"joint simulation of S3_multi_simulation: the results opened ({time.perf_counter() - t0:.1f} s)"):
        close_window(pw)
        return
    settle(300)
    # a scenario with a long name, saved from the results (with its curves)

    def fake_exec(box):
        box.inp_name.setText(LONG_NAME)
        box._save()  # noqa: SLF001
        return box.result()

    original_exec = results_dialog.SaveResultsDialog.exec
    results_dialog.SaveResultsDialog.exec = fake_exec
    try:
        res._save_results()  # noqa: SLF001
    finally:
        results_dialog.SaveResultsDialog.exec = original_exec
    settle(300)
    checks = res._version_checks  # noqa: SLF001
    check(len(checks) == 1 and checks[0][1].isEnabled(), f"scenario {LONG_NAME!r} saved and listed with its curves")
    tag = "130 %" if CHILD else "100 %"
    for lang in ("en", "de"):
        if lang == "de":
            apply_language("de")
            settle(400)
            measure(res, f"{tag} de, right after the language change ({pw.width()} × {pw.height()})")
        check_titles(pw, res, lang, tag)
        for w, h in SIZES:
            pw.resize(w, h)
            settle(400)
            measure(res, f"{tag} {lang} {w} × {h}")
            measure_left(res, f"{tag} {lang} {w} × {h}")
    if not CHILD:
        # a live text size change (ResultsDialog.text_size_changed)
        pw.resize(1500, 950)
        settle(200)
        t1 = time.perf_counter()
        changed = live.change_text_size(130)
        settle(500)
        check(changed, f"live text size 100 → 130 % ({time.perf_counter() - t1:.1f} s)")
        measure(res, "live 130 % de 1500 × 950")
        measure_left(res, "live 130 % de 1500 × 950")
        pw.resize(1366, 698)
        settle(400)
        measure(res, "live 130 % de 1366 × 698")
        measure_left(res, "live 130 % de 1366 × 698")
        live.change_text_size(100)
        settle(300)
    apply_language("en")
    settle(100)
    if not CHILD:
        pw.resize(1500, 950)
        settle(200)
        part_card(pw)
    close_window(pw)


# ------------------------------------------------------------------ 3 summary card, adopt
class StubHost(QWidget):
    """What the results window asks of the project window for "Adopt into the project"
    (``can_adopt`` / ``adopt``, built by unit U16) and "Re-optimize fully"."""

    def __init__(self, project):
        super().__init__()
        self.project = project
        self.answer = (True, "")
        self.adopted = []

    def can_adopt(self, run):
        del run
        return self.answer

    def adopt(self, run):
        self.adopted.append(run)
        # as the project window: the inputs have changed now
        self.answer = (False, "The inputs changed since this run.")
        return True

    def can_reoptimize(self, run):
        del run
        return True, ""


def card_rows(opt):
    """``[(name, value, error, tooltip, second line)]`` of the summary card of ``opt``."""
    out = []
    for box in opt._summary_card.findChildren(QFrame, "kpiRow"):  # noqa: SLF001
        name = box.findChild(QLabel, "fieldLabel")
        value = box.findChild(QLabel, "kpiValue")
        sub = box.findChild(QLabel, "hintLabel")
        out.append((name.text() if name else "", value.text() if value else "",
                    value is not None and value.property("state") == "error", box.toolTip(),
                    sub.text() if sub else ""))
    return out


def results_page(host, run):
    """The results window (Results button) of ``run`` over ``host``, its web map left out."""
    from gui.dialogs import opt_results_dialog

    original = opt_results_dialog.OptResultsDialog._render_positions
    opt_results_dialog.OptResultsDialog._render_positions = lambda self: None
    try:
        page = opt_results_dialog.OptResultsDialog(host, run=run)
        page.resize(1500, 900)
        page.show()
        settle(300)
    finally:
        opt_results_dialog.OptResultsDialog._render_positions = original
    return page


def close_page(page):
    from gui.core.chart_toolbar import quiet_canvases

    page.done(0)
    quiet_canvases(page)
    page.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settle(50)


def part_card(pw):
    """Item 3 of the module text: WF-06a rows, the Adopt button, the layer map."""
    from backend.models import fluid_reference
    from gui.core import gui_adapter
    from gui.dialogs.opt_results_dialog import OptResultsDialog
    from gui.dialogs.results_dialog import fluid_range_label

    print("--- card", flush=True)
    joint = getattr(pw, "_last_result", None) or {}
    plants = joint.get("plants") or {}
    index = min(plants) if plants else None
    entry = plants.get(index) or {}
    if not check(entry.get("sim") is not None, f"card: system {index} of the joint run has its simulation"):
        return
    sim = dataclasses.replace(entry["sim"], peaks=None)
    single = {k: v for k, v in joint.items() if k not in ("plants", "record")}
    single.update(run_id="card-check", kind="simulation", sim=sim, opt=None, array_index=index,
                  array_name=entry.get("array_name"), array_states=entry.get("array_states"))
    limits = gui_adapter.run_limits(sim) or {}
    ref = fluid_reference.normalise(limits.get("fluid_reference"))
    page = results_page(pw, single)
    rows = card_rows(page)
    name = fluid_range_label(ref)
    row = next((r for r in rows if r[0] == name), None)
    check(row is not None and NBSP + "°C" in row[1] and not row[2], f"WF-06a: the summary card has {name!r}: {row[1] if row else [r[0] for r in rows]!r}")
    if limits.get("t_min") is not None:
        check(row is not None and "T_min" in row[3] and "Limits:" in row[3], f"WF-06a: … the limits in its tooltip ({row[3] if row else None!r})")
    boundary = next((r for r in rows if r[0] == "ΔT at the property boundary"), None)
    has_dt = (sim.metadata or {}).get("boundary_dt") is not None
    check(boundary is not None if has_dt else True, f"WF-06a: 'ΔT at the property boundary' ({boundary[1] if boundary else None!r}, reading {'known' if has_dt else 'none'})")
    close_page(page)
    meta = dict(sim.metadata or {})
    meta["violations"] = [{"system": None, "index": None, "kind": "T_min", "value": -9.0, "limit": -3.0}]
    broken = dict(single, run_id="card-broken", sim=dataclasses.replace(sim, metadata=meta))
    page = results_page(pw, broken)
    row = next((r for r in card_rows(page) if r[0] == name), None)
    check(row is not None and row[2], f"WF-06a: … red when a limit is broken ({row[1] if row else None!r})")
    close_page(page)

    # the Adopt button (V-04) with a stub project window
    from backend.models.results import OptimizationResult

    positions = np.asarray(sim.positions, dtype=float).reshape(-1, 2)
    length = float(sim.length)
    opt = OptimizationResult(
        optimal_length=length, optimal_positions=positions, success=True, message="", n_iterations=4,
        n_boreholes=len(positions), metadata={
            "violations": [],
            "length_correction": {"status": "lengthened", "from": length - 6.0, "to": length,
                                  "basis": [], "evaluations": []},
        },
    )
    optimized = dict(single, run_id="card-opt", kind="optimization", opt=opt)
    host = StubHost(pw.project)
    host.resize(1500, 900)
    page = results_page(host, optimized)
    button = page.btn_adopt
    check(button is not None and button.isVisibleTo(page) and button.isEnabled(), f"V-04: 'Adopt into the project' shown and enabled ({button.text() if button else None!r})")
    again = page.btn_reoptimize
    if button is not None and again is not None:
        card = page._summary_card  # noqa: SLF001
        y_adopt = button.mapTo(card, QPoint(0, 0)).y()
        y_again = again.mapTo(card, QPoint(0, 0)).y()
        check(y_adopt > y_again, f"V-04: … below 'Re-optimize fully' (y {y_adopt} > {y_again})")
    else:
        check(False, "V-04: … 'Re-optimize fully' shown for the length correction")
    check(button is not None and button.objectName() == "dialogCancel", "V-04: … outlined")
    if button is not None:
        button.click()
        settle(200)
    check(len(host.adopted) == 1 and host.adopted[0] is optimized, f"V-04: the click calls adopt(run) ({len(host.adopted)})")
    button = page.btn_adopt
    check(button is not None and not button.isEnabled() and button.toolTip() == "The inputs changed since this run.",
          f"V-04: afterwards disabled with the reason ({button.toolTip() if button else None!r})")
    close_page(page)
    page = results_page(host, single)
    check(page.btn_adopt is None, "V-04: no Adopt button for a simulation")
    close_page(page)
    host.deleteLater()

    # the layer map (batch P3: own map layers removed): OpenStreetMap only
    built = OptResultsDialog._new_map(np.array([[11.57, 48.15], [11.5702, 48.1501]]))  # noqa: SLF001
    page_html = built.get_root().render()
    check("tile.openstreetmap.org" in page_html and "control.layers" not in page_html,
          "P3: the 'Borehole layout' map is OpenStreetMap without a layers control")


def run_child():
    """The 130 % part of ``results`` in a fresh process (its output is passed on)."""
    cmd = [sys.executable, "-B", os.path.abspath(__file__), "--child130", "--part", "results"]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ), capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    print(proc.stdout, end="")
    summary = [line for line in proc.stdout.splitlines() if line.startswith("CHILD_SUMMARY ")]
    failed = int(summary[-1].split("failed=", 1)[1]) if summary else None
    if failed is None or failed:
        tail = proc.stderr.strip().splitlines()[-15:]
        print("\n".join(tail), file=sys.stderr)
    elif proc.returncode != 0:
        # the web engine of a process ended with os._exit can fail while the process exits
        note(f"the 130 % process passed its checks and then ended with exit code {proc.returncode}")
    check(failed == 0, f"results at 130 % in a fresh process ({time.perf_counter() - t0:.0f} s, {failed} failed)")


def main():
    wanted = [p.strip() for p in ARGS.part.split(",") if p.strip()]
    unknown = [p for p in wanted if p not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}; parts: {', '.join(PARTS)}")
        return 2
    timings = {}
    for part in wanted:
        t0 = time.perf_counter()
        print(f"--- {part}{' (130 %)' if CHILD else ''}", flush=True)
        if part == "live" and not CHILD:
            part_live()
        elif part == "results":
            part_results()
            if not CHILD:
                run_child()
        timings[part] = time.perf_counter() - t0
    errors = [e for e in CALLBACK_ERRORS if e]
    check(not errors, f"no error in a Qt callback {errors[:3]}")
    print("timings: " + ", ".join(f"{k} {v:.1f} s" for k, v in timings.items()))
    if CHILD:
        print(f"CHILD_SUMMARY failed={len(FAILED)}", flush=True)
    if FAILED:
        print(f"{len(FAILED)} FAILED")
        return 1
    print("all passed" + (f" ({len(NOTES)} note(s))" if NOTES else ""))
    return 0


if __name__ == "__main__":
    CODE = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # no clean-up of the Qt objects at exit (web engine, run threads): leave at once
    os._exit(CODE)
