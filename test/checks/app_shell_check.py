# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the app shell of batch T3 (about 2 min): start-up, the questions before
something is lost, the simulation cancel texts, the live text size and the small-screen
layouts of the start page, the project overview and the Scenarios page.

    python -B test/checks/app_shell_check.py
    python -B test/checks/app_shell_check.py --part startup,project,cancel,textsize,screens,footer,canvas

Parts (``startup`` always runs first: it starts the app as ``main.main`` does):

- ``startup``: ``main.main`` with a recording ``QSplashScreen`` and ``AppShell``: the splash
  (logo card, no text) is made before the app window and finished with it; the pre-warm
  imports the 16 modules of ``app_shell._MAIN_MODULES`` on the main thread one per call,
  each from the event loop (not nested), after the background thread, and only then makes
  the hidden web view, which uses the maps' profile; ``wait_for_prewarm`` is public, the
  old name an alias; ``AppShell.offer_recovery`` runs once after the start (batch P2; its
  question ``ask_restore`` patched to Later).
- ``project`` (``Beispielprojekt`` copy, the questions of ``gui.widgets.leave_guard``
  patched as module attributes): a project just opened is unchanged and its fingerprint
  stays so after opening and closing every form of every system; a saved form makes it
  changed; ``ask_project_close`` Cancel keeps the app window and the project open
  (``AppShell.close`` / ``ProjectWindow.close`` return False), Save writes the file;
  a run kept in no scenario is unsaved until ``save_run_as_version``; step (1) of
  ``confirm_close`` asks a dirty form page first (stub page), step (3) asks for a running
  optimization / simulation / final simulation; ``_closing_confirmed`` and the re-entrancy
  flag skip the questions; Save / Save As return whether the file was written (cancelled
  dialog, write error: a plain question offers "Save as…", batch P1); File > Open (through
  ``AppShell.open_path``: a new project page) and ``AppShell.open_project`` ask before
  replacing;
  ``_reset_project_state`` closes a form page with ``leave_without_asking``; the system
  names of a calculation are ``UiText`` (English "BHE system n"); the project map uses the
  maps' profile and the bundled Leaflet.
- ``cancel``: the progress window's Cancel shows "Cancelling the simulation…", a
  cancelled simulation shows "Simulation cancelled: no result." and no results page,
  also when a result arrives; ``_cache_result`` does not make it the shown run.
- ``textsize``: the Settings window's hints; Save with 130 % changes the open windows at
  once: the app font from its base, the start page and the system pages are new objects,
  a yellow card stays yellow, the Back pill and Save project heights as a fresh build at
  130 %, no text clipped beyond a fresh build at 130 % (start page, overview, system page);
  back to 100 %.
- ``screens``: at 1366 x 698 (100 %, English) the overview does not scroll and its
  Calculation button is in view; the start page at 1280 x 730 does not scroll; a narrow
  start page (480 px) veils the photo; the Scenarios page has no sideways scroll at 1366
  and 1100 px; in a subprocess (German, 130 %): Scenarios at 1100 px no sideways scroll
  (the overview and start page there are printed for information).
- ``footer`` (batch P1, PE-20b): the overview's action cards are as wide as their texts:
  in subprocesses at 100 % and 130 %, English and German, 1000 and 1366 px, with each of
  the five captions of the Calculation card, no card text is cut and every card is in the
  window; the inputs check is "Summary" / "Zusammenfassung".
- ``canvas``: closing a page whose chart canvas has a drawing queued (a resize) logs no
  ``RuntimeError`` (``ProjectWindow._close_page`` quiets the canvases); a control without
  that shows whether the error would occur.

Every ``ProjectWindow`` is closed with ``_closing_confirmed = True``; the compute bridge
writes into a temporary run folder.  Exit code 1 on a failed check.
"""

from __future__ import annotations

import copy
import functools
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="optigeos_app_shell_check_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))

PARTS = ("startup", "project", "cancel", "textsize", "screens", "footer", "canvas")
FAILED = []
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
SYSTEMDESIGN = os.path.join(ROOT, "test", "stage_checks", "S2_systemdesign.optigeos")


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return ok


def settle(seconds=0.0, rounds=4):
    """Process events for at least ``seconds``."""
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance()
    end = time.perf_counter() + seconds
    while True:
        for _ in range(rounds):
            app.processEvents()
        if time.perf_counter() >= end:
            return
        time.sleep(0.02)


def wait_until(predicate, timeout):
    """Process events until ``predicate()`` or ``timeout`` seconds; returns the result."""
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        if predicate():
            return True
        settle(0.05)
    return bool(predicate())


def project_copy(source, name=None):
    """A copy of ``source`` in the temporary folder (a step may save it)."""
    target = os.path.join(TMP, name or os.path.basename(source))
    shutil.copyfile(source, target)
    return target


def close_project_window(pw):
    """Close ``pw`` without its questions (rule 12 of the T3 spec)."""
    pw._closing_confirmed = True
    pw.close()


def clipped(root):
    """``(objectName, text)`` of the visible labels and buttons below ``root`` whose text
    does not fit them (the clip test of the app_shell design probes)."""
    from PySide6.QtCore import Qt  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget  # pylint: disable=import-outside-toplevel

    out = set()
    for widget in [root] + root.findChildren(QWidget):
        if not widget.isVisibleTo(root) or not isinstance(widget, (QLabel, QAbstractButton)):
            continue
        text = widget.text()
        if not text:
            continue
        name = widget.objectName() or type(widget).__name__
        rich = isinstance(widget, QLabel) and (
            widget.textFormat() == Qt.TextFormat.RichText
            or (widget.textFormat() == Qt.TextFormat.AutoText and text.lstrip().startswith("<"))
        )
        if isinstance(widget, QLabel) and (widget.wordWrap() or rich):
            # wrapped text: its height for the width; rich text: the size it asks for
            if widget.wordWrap():
                need_h, need_w = widget.heightForWidth(widget.width()), 0
            else:
                need_h, need_w = widget.sizeHint().height(), widget.sizeHint().width()
            if need_h > widget.height() + 1 or need_w > widget.width() + 1:
                out.add((name, text[:40]))
            continue
        metrics = widget.fontMetrics()
        need_w = max(metrics.horizontalAdvance(line) for line in text.split("\n"))
        need_h = metrics.height() * (text.count("\n") + 1)
        if need_w > widget.contentsRect().width() + 1 and not isinstance(widget, QAbstractButton):
            out.add((name, text[:40]))
        if need_h > widget.height() + 1:
            out.add((name, text[:40]))
    return out


def scroll_max(root):
    """``(vertical, horizontal)``: the largest scroll bar maximum of the visible scroll
    areas of ``root`` (``root`` itself included)."""
    from PySide6.QtWidgets import QScrollArea  # pylint: disable=import-outside-toplevel

    areas = [root] if isinstance(root, QScrollArea) else []
    areas += [a for a in root.findChildren(QScrollArea) if a.isVisibleTo(root)]
    vertical = max((a.verticalScrollBar().maximum() for a in areas), default=0)
    horizontal = max((a.horizontalScrollBar().maximum() for a in areas), default=0)
    return vertical, horizontal


class Recorder:
    """Replaces a question of ``gui.widgets.leave_guard`` (a module attribute)."""

    def __init__(self, module, name, answer):
        self.module, self.name, self.answer = module, name, answer
        self.calls = []
        self._original = getattr(module, name)
        setattr(module, name, self)

    def __call__(self, *args, **kwargs):
        self.calls.append((args[1:], kwargs))
        return self.answer

    def restore(self):
        setattr(self.module, self.name, self._original)


# ---------------------------------------------------------------- startup
def part_startup():
    """Start the app as ``main.main`` does (module text); returns ``(app, shell)``."""
    print("\nstartup")
    import main as app_main  # pylint: disable=import-outside-toplevel
    from PySide6.QtCore import QTimer  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QApplication, QSplashScreen  # pylint: disable=import-outside-toplevel
    import gui.windows.app_shell as shell_mod  # pylint: disable=import-outside-toplevel

    order = []
    made = {}

    class App(QApplication):
        def exec(self):  # the check runs its own event loop
            return 0

    class Splash(QSplashScreen):
        def __init__(self, pixmap):
            super().__init__(pixmap)
            order.append("splash")
            made["splash"] = self
            made["pixmap"] = pixmap
            made["finished_with"] = None

        def finish(self, window):
            made["finished_with"] = window
            super().finish(window)

    class Shell(shell_mod.AppShell):
        def __init__(self):
            order.append("shell")
            super().__init__()
            made["shell"] = self

        def offer_recovery(self):
            made["offers"] = made.get("offers", 0) + 1
            return super().offer_recovery()

    # the offer of left-over recovery copies (batch P2): answered Later, never a modal box
    # (a data folder shared with other checks may hold copies)
    from gui.widgets import leave_guard  # pylint: disable=import-outside-toplevel

    restore_q = Recorder(leave_guard, "ask_restore", leave_guard.LATER)
    imports = []
    original_import = shell_mod._import_quietly

    def recording_import(names, done=None):
        names = list(names)
        thread = made["shell"]._prewarm_thread if "shell" in made else None
        imports.append(
            {
                "names": names,
                "depth": len(inspect.stack(0)),
                "thread_alive": bool(thread is not None and thread.is_alive()),
                "warm_view": getattr(made.get("shell"), "_warm_view", None) is not None,
                "tick": made.get("ticks", [0])[0],
            }
        )
        return original_import(names, done)

    saved = (app_main.QApplication, app_main.QSplashScreen, shell_mod.AppShell)
    app_main.QApplication, app_main.QSplashScreen, shell_mod.AppShell = App, Splash, Shell
    shell_mod._import_quietly = recording_import
    try:
        try:
            app_main.main()
        except SystemExit:
            pass
    finally:
        app_main.QApplication, app_main.QSplashScreen, shell_mod.AppShell = saved
    app = QApplication.instance()
    shell = made.get("shell")
    check(order == ["splash", "shell"], f"the splash is made before the app window ({order})")
    pixmap = made.get("pixmap")
    check(
        pixmap is not None and not pixmap.isNull()
        and round(pixmap.width() / pixmap.devicePixelRatio()) == app_main.SPLASH_WIDTH + 2 * app_main.SPLASH_MARGIN,
        "the splash shows the logo card (420 px logo and its margin)",
    )
    check(made.get("finished_with") is shell and shell is not None, "splash.finish(window) with the app window")
    settle(0.3)
    check(made.get("splash") is not None and not made["splash"].isVisible(), "the splash is gone once the window shows")
    restore_q.restore()
    check(made.get("offers") == 1,
          f"main.main offers the left-over recovery copies once after the start "
          f"({made.get('offers')} offer, {len(restore_q.calls)} copies asked)")

    # the pre-warm: the background thread first, then the main modules one per turn
    ticks = [0]
    made["ticks"] = ticks
    timer = QTimer()
    timer.setInterval(0)
    timer.timeout.connect(lambda: ticks.__setitem__(0, ticks[0] + 1))
    timer.start()
    done = wait_until(lambda: shell._warm_view is not None, 120)
    timer.stop()
    shell_mod._import_quietly = original_import
    check(done, "the pre-warm ends with the hidden web view")
    main_calls = [c for c in imports if c["names"] != list(shell_mod._THREAD_MODULES)]
    names = [n for c in main_calls for n in c["names"]]
    check(len(shell_mod._MAIN_MODULES) == 16 and names == list(shell_mod._MAIN_MODULES),
          f"the 16 main-thread modules in order ({len(names)} imported)")
    check(all(len(c["names"]) == 1 for c in main_calls), "one module per call")
    depths = {c["depth"] for c in main_calls}
    check(len(depths) == 1, f"each import called from the event loop, not nested ({sorted(depths)})")
    check(not any(c["thread_alive"] for c in main_calls), "the main-thread imports wait for the background thread")
    check(not any(c["warm_view"] for c in main_calls), "the web view is made after the last import")
    tick_values = [c["tick"] for c in main_calls]
    print(f"      event-loop ticks at the imports: {tick_values}")
    check(all(b >= a for a, b in zip(tick_values, tick_values[1:])), "the imports run in event-loop order")
    from gui.core import web_profile  # pylint: disable=import-outside-toplevel

    profile = shell._warm_view.page().profile() if shell._warm_view is not None else None
    check(profile is not None and profile.storageName() == web_profile.PROFILE_NAME,
          f"the hidden web view uses the maps' profile ({profile.storageName() if profile else None})")
    check(shell_mod.AppShell.__dict__.get("_wait_for_prewarm") is shell_mod.AppShell.__dict__.get("wait_for_prewarm"),
          "wait_for_prewarm is public, _wait_for_prewarm its alias")
    # Choose on map… waits only for the map's packages, which the thread imports first
    thread_modules = list(shell_mod._THREAD_MODULES)
    check(thread_modules[: len(shell_mod._MAP_MODULES)] == list(shell_mod._MAP_MODULES)
          and shell._prewarmed == set(thread_modules),
          f"the map's packages are imported first ({thread_modules[:3]}), each recorded when done")
    import threading  # pylint: disable=import-outside-toplevel

    real = (shell._prewarm_thread, shell._prewarmed)
    release = threading.Event()
    shell._prewarm_thread = threading.Thread(target=release.wait, args=(30,), daemon=True)
    shell._prewarm_thread.start()
    try:
        shell._prewarmed = set(shell_mod._MAP_MODULES)
        start = time.perf_counter()
        shell.wait_for_prewarm(map_only=True)
        quick = time.perf_counter() - start
        threading.Timer(0.3, release.set).start()
        start = time.perf_counter()
        shell.wait_for_prewarm()
        full = time.perf_counter() - start
    finally:
        release.set()
        shell._prewarm_thread, shell._prewarmed = real
    check(quick < 0.1 and full >= 0.25,
          f"wait_for_prewarm(map_only=True) returns once the map's packages are in ({quick:.2f} s), "
          f"wait_for_prewarm() waits for the thread ({full:.2f} s)")
    return app, shell


# ---------------------------------------------------------------- project
def part_project(app, shell):
    """The questions of the project (module text); leaves the example project open."""
    print("\nproject")
    from PySide6.QtWidgets import QDialog, QInputDialog, QLabel, QVBoxLayout  # pylint: disable=import-outside-toplevel
    from PySide6.QtCore import Signal  # pylint: disable=import-outside-toplevel
    from backend.i18n import UiText, in_english  # pylint: disable=import-outside-toplevel
    from gui.core import project as project_mod, run_cache  # pylint: disable=import-outside-toplevel
    import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel
    from gui.widgets import leave_guard  # pylint: disable=import-outside-toplevel

    path = project_copy(EXAMPLE, "example.optigeos")
    shell.resize(1366, 768)
    check(shell.open_project(project_mod.load_project(path), path) is True, "AppShell.open_project opens the example")
    pw = shell.project_page
    settle(1.0)
    check(not pw.project_changed() and not pw.results_unsaved(), "a project just opened: unchanged, no unsaved results")

    # every form of every active system, opened and closed
    unsaved = Recorder(leave_guard, "ask_unsaved", leave_guard.DISCARD)
    openers = ("open_subsurface_dialog", "open_ews_dialog", "open_config_dialog", "open_demand_dialog",
               "open_simparams_dialog", "open_optimization_dialog", "open_photo_dialog")
    opened = 0
    try:
        for index, panel in pw._active_arrays():
            panel.open_dashboard()
            dash = pw._dashboards[index]
            for name in openers:
                if name == "open_simparams_dialog" and dash._optimization_only():
                    continue
                if name == "open_optimization_dialog" and not (dash.array_states.get("options") or {}).get("optimierung"):
                    continue
                before = set(pw._open)
                getattr(dash, name)()
                settle(0.4)
                pages = [p for p in pw._open if p not in before]
                opened += len(pages)
                for page in pages:
                    page.reject()
                settle(0.2)
            pw.show_overview()
    finally:
        unsaved.restore()
    settle(0.3)
    check(opened >= 10 and not pw.project_changed(),
          f"fingerprint unchanged after opening and closing {opened} forms ({len(unsaved.calls)} form questions)")

    # a form saved into the project: changed
    dash = pw._dashboards[1]
    demand = copy.deepcopy(dash.array_states.get("demand") or {})
    dash.mark_saved("demand", {**demand, "t3_check": 1})
    check(pw.project_changed(), "a form saved into the project: project_changed()")

    project_q = Recorder(leave_guard, "ask_project_close", leave_guard.CANCEL)
    stop_q = Recorder(leave_guard, "ask_stop_calculation", False)
    try:
        check(shell.close() is False and shell.isVisible() and shell.project_page is pw,
              "the app window's X, Cancel: the app and the project stay open")
        check(project_q.calls and project_q.calls[-1][1] == {"changed": True, "results_unsaved": False, "action": "close_app"},
              f"asked for close_app with the project changed ({project_q.calls[-1:]})")
        check(pw.close() is False and shell.project_page is pw and pw.isVisible(),
              "the project's own close (Quit), Cancel: it stays open")
        check(project_q.calls[-1][1]["action"] == "close_project", "asked for close_project")
        project_q.answer = leave_guard.SAVE
        mtime = os.path.getmtime(path)
        time.sleep(0.05)
        ok = pw.confirm_close("open_project")
        with open(path, encoding="utf-8") as handle:
            stored = json.load(handle)
        check(ok and os.path.getmtime(path) > mtime and stored["arrays"]["1"]["demand"].get("t3_check") == 1
              and not pw.project_changed(), "Save project: the file is written, the project unchanged after it")

        # a run kept in no scenario
        run = run_cache.new_run("simulation", "JOB-T3", None)
        run["sim"] = SimpleNamespace(n_boreholes=3, length=100.0, min_mean_fluid_temperature=1.0,
                                     max_mean_fluid_temperature=2.0, peaks=None)
        run["record"] = {"run_id": run["run_id"], "kind": "simulation"}
        pw._show_run(run)
        check(pw.results_unsaved(), "a run kept in no scenario: results_unsaved()")
        project_q.answer = leave_guard.CANCEL
        check(not pw.confirm_close("close_project")
              and project_q.calls[-1][1] == {"changed": False, "results_unsaved": True, "action": "close_project"},
              f"asked with results_unsaved only ({project_q.calls[-1:]})")
        saved_dialogs = (QInputDialog.getText, project_window.QMessageBox.information)
        QInputDialog.getText = staticmethod(lambda *_a, **_k: ("T3 scenario", True))
        project_window.QMessageBox.information = staticmethod(lambda *_a, **_k: None)
        try:
            version = pw.save_run_as_version(pw, run)
        finally:
            QInputDialog.getText, project_window.QMessageBox.information = saved_dialogs
        check(version is not None and not pw.results_unsaved() and pw.project_changed(),
              "after save_run_as_version: the results are kept, the project changed")

        # step (1): a form page with changes asks first
        class StubForm(QDialog):
            def __init__(self, answer):
                super().__init__()
                QVBoxLayout(self).addWidget(QLabel("a form with changes"))
                self.answer, self.asked, self.left = answer, 0, False

            def form_dirty(self):
                return True

            def confirm_leave(self):
                self.asked += 1
                return self.answer

            def leave_without_asking(self):
                self.left = True
                self.reject()

        stub = StubForm(False)
        pw.open_page(stub)
        count = len(project_q.calls)
        check(not pw.confirm_close("close_app") and stub.asked == 1 and len(project_q.calls) == count,
              "a dirty form page asks first; its Cancel stops before the project question")
        stub.answer = True
        project_q.answer = leave_guard.DISCARD
        check(pw.confirm_close("close_app") and stub.asked == 2 and len(project_q.calls) == count + 1,
              "the form question answered: then the project question (Don't save: True)")

        # step (3): a running calculation
        pw.mark_project_saved()
        pw._last_result = run_cache.empty()

        class FakeLive(QDialog):
            back_requested = Signal()
            run_state_changed = Signal()

            def __init__(self):
                super().__init__()
                QVBoxLayout(self).addWidget(QLabel("live optimization"))
                self.running = True

            def is_running(self):
                return self.running

        live = FakeLive()
        pw._open_live_optimization(live)
        pw.leave_page(live)
        stub.answer = True
        pw.pages.setCurrentWidget(pw.overview_page)
        check(not pw.confirm_close("close_app") and stop_q.calls[-1][0] == ("optimization", "close_app"),
              f"a running optimization: Keep running keeps the project ({stop_q.calls[-1:]})")
        stop_q.answer = True
        check(pw.confirm_close("open_project") and stop_q.calls[-1][0] == ("optimization", "open_project"),
              "Stop calculation: True")
        live.running = False
        pw.calculation_running = lambda: True
        pw.confirm_close("close_project")
        check(stop_q.calls[-1][0] == ("simulation", "close_project"), "a simulation running: asked as a simulation")
        del pw.calculation_running
        pw._final_sim = {"job_id": "JOB-BG", "opt": None, "cfg": None, "run": None}
        pw.confirm_close("close_project")
        check(stop_q.calls[-1][0] == ("final_simulation", "close_project"), "the final layout simulated: asked as such")
        pw._final_sim = None
        live.reject()
        settle(0.1)
        count = len(stop_q.calls) + len(project_q.calls)
        pw._closing_confirmed = True
        first = pw.confirm_close("close_app")
        pw._closing_confirmed = False
        pw._confirming = True
        second = pw.confirm_close("close_app")
        pw._confirming = False
        check(first is True and second is False and len(stop_q.calls) + len(project_q.calls) == count,
              "_closing_confirmed: True without asking; a question open: False without asking")

        # Save / Save As report whether the file was written
        saved_file = (project_window.QFileDialog.getSaveFileName, project_window.QMessageBox.warning)
        warnings = []
        project_window.QMessageBox.warning = staticmethod(lambda *a, **_k: warnings.append(a[2]))
        # a failed save offers "Save as…" in plain words (batch P1, ROB-21): Cancel here
        elsewhere_q = Recorder(leave_guard, "ask_save_elsewhere", False)
        try:
            keep = pw.project_path
            pw.project_path = None
            project_window.QFileDialog.getSaveFileName = staticmethod(lambda *_a, **_k: ("", ""))
            check(pw._save_project(quiet=True) is False and pw.project_path is None, "Save As cancelled: False")
            target = os.path.join(TMP, "saved_as.optigeos")
            project_window.QFileDialog.getSaveFileName = staticmethod(lambda *_a, **_k: (target, ""))
            check(pw._save_project_as(quiet=True) is True and pw.project_path == target and os.path.isfile(target),
                  "Save As: True, the new path")
            pw.project_path = os.path.join(TMP, "missing", "x.optigeos")
            written = pw._save_project(quiet=True)
            said = str(elsewhere_q.calls[-1][0][0]) if elsewhere_q.calls else ""
            check(written is False and "no longer exists" in said and "Errno" not in said,
                  f"a write error: False and a plain question says why, Save as… offered ({said[:60]!r})")
            pw.project_path = keep
        finally:
            project_window.QFileDialog.getSaveFileName, project_window.QMessageBox.warning = saved_file
            elsewhere_q.restore()

        # File > Open asks before replacing
        other = project_copy(SYSTEMDESIGN, "systemdesign.optigeos")
        saved_open = project_window.QFileDialog.getOpenFileName
        project_window.QFileDialog.getOpenFileName = staticmethod(lambda *_a, **_k: (other, ""))
        try:
            dash = pw._dashboards[1]
            dash.mark_saved("demand", {**demand, "t3_check": 2})
            project_q.answer = leave_guard.CANCEL
            old_project = pw.project
            pw._open_from_file()
            check(pw.project is old_project and pw.project_path == path and shell.project_page is pw,
                  "File > Open, Cancel: the project stays")
            project_q.answer = leave_guard.DISCARD
            pw._open_from_file()
            settle(0.5)
            # the app window opens it (AppShell.open_path, batch P1): a new project page
            new = shell.project_page
            check(new is not pw and new.project_path == other and not new.project_changed(),
                  "File > Open, Don't save: the other project, unchanged")
            pw = new
        finally:
            project_window.QFileDialog.getOpenFileName = saved_open

        # AppShell.open_project asks before replacing
        pw.set_system_color(1, next(c.key for c in project_window.system_colors.PALETTE
                                    if c.key != project_window.system_colors.color_of(pw.project, 1).key))
        check(pw.project_changed(), "a colour change: project_changed()")
        project_q.answer = leave_guard.CANCEL
        check(shell.open_project(project_mod.load_project(path), path) is False and shell.project_page is pw,
              "another project from the start page, Cancel: the open project stays")
        project_q.answer = leave_guard.DISCARD
        check(shell.open_project(project_mod.load_project(path), path) is True and shell.project_page is not pw,
              "Don't save: the other project replaces it")
        settle(0.5)
        pw = shell.project_page
    finally:
        project_q.restore()
        stop_q.restore()

    # _reset_project_state closes a form page without its question
    stub = StubForm(False)
    pw.open_page(stub)
    pw._reset_project_state()
    check(stub.left and stub not in pw._open, "_reset_project_state: the form page closes with leave_without_asking")

    # the names of a calculation keep how they were made
    name = pw._system_name(2)
    check(isinstance(name, UiText) and name.node is not None and in_english(name) == "BHE system 2",
          f"_system_name: UiText, English {in_english(name)!r}")
    pw._choose_sim_or_opt = lambda _name: "sim"
    plants = pw._multi_plants([(1, pw.array1), (2, pw.array2)])
    del pw._choose_sim_or_opt
    check(all(isinstance(p["name"], UiText) and p["name"].node for p in plants), "the joint run's system names are UiText")

    # the project map: the maps' profile and the bundled Leaflet
    ok = wait_until(lambda: pw.map_view is not None and pw.current_map_path and os.path.isfile(pw.current_map_path), 20)
    from gui.core import web_profile  # pylint: disable=import-outside-toplevel

    profile = pw.map_view.page().profile().storageName() if pw.map_view is not None else None
    html = ""
    if ok:
        with open(pw.current_map_path, encoding="utf-8") as handle:
            html = handle.read()
    check(profile == web_profile.PROFILE_NAME, f"the project map uses the maps' profile ({profile})")
    check("leaflet-1.9.3/leaflet.js" in html and "cdn.jsdelivr.net/npm/leaflet@" not in html,
          "the project map loads Leaflet from the app (offline)")
    return pw


# ---------------------------------------------------------------- cancel
def part_cancel(pw):
    print("\ncancel")
    from gui.core import run_cache  # pylint: disable=import-outside-toplevel

    cancelled = []
    pw.bridge.cancel = lambda job_id: cancelled.append(job_id) or True
    try:
        pw._active_job_id = "JOB-C"
        pw._cancel_active_job()
        message = pw.statusBar().currentMessage()
        check(cancelled == ["JOB-C"] and message == "Cancelling the simulation…", f"Cancel: the job is cancelled, {message!r}")
        pages = pw.pages.count()
        job = SimpleNamespace(result=SimpleNamespace(), cancelled=True, log_path=None, config=None, kind="simulation")
        pw._on_run_finished("JOB-C", job)
        message = pw.statusBar().currentMessage()
        check(pw.pages.count() == pages and message == "Simulation cancelled: no result." and pw._active_job_id is None,
              f"a cancelled simulation with a late result: no results page, {message!r}")
        pw._active_job_id = "JOB-E"
        pw._on_run_finished("JOB-E", SimpleNamespace(result=None, cancelled=True, log_path=None, config=None))
        check(pw.pages.count() == pages and pw.statusBar().currentMessage() == "Simulation cancelled: no result.",
              "a cancelled simulation without result: the same note")
        shown = pw._last_result = run_cache.empty()
        pw._cache_result("JOB-D", SimpleNamespace(result=SimpleNamespace(), cancelled=True, kind="simulation",
                                                  config=None, log_path=None, name="BHE system 1"))
        check(pw._last_result is shown, "_cache_result: a cancelled simulation is not the shown run")
        # a finished or failed run closes the progress window: that close is no Cancel
        # (QProgressDialog.close() emits canceled), only the window's Cancel is
        import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel
        from PySide6.QtWidgets import QProgressDialog, QPushButton  # pylint: disable=import-outside-toplevel

        def progress(job_id):
            pw._active_job_id = job_id
            dlg = QProgressDialog("", "Cancel", 0, 100, pw)
            dlg.canceled.connect(pw._cancel_active_job)
            dlg.show()
            pw._progress_dialog = dlg
            return dlg

        saved_failure = project_window.run_log_ui.show_failure
        project_window.run_log_ui.show_failure = lambda *_a, **_k: None
        pw.bridge.job = lambda _job_id: None
        try:
            cancelled.clear()
            pw.statusBar().clearMessage()
            progress("JOB-F")
            pw._on_run_finished("JOB-F", SimpleNamespace(result=None, cancelled=False, log_path=None, config=None))
            progress("JOB-X")
            pw._on_run_failed("JOB-X", "boom")
            message = pw.statusBar().currentMessage()
            check(cancelled == [] and message != "Cancelling the simulation…" and pw._progress_dialog is None,
                  f"a finished or failed run closes its progress window without a cancel ({cancelled}, {message!r})")
            progress("JOB-B").findChild(QPushButton).click()  # the window's Cancel button
            check(cancelled == ["JOB-B"], f"the progress window's Cancel still cancels ({cancelled})")
            pw._close_progress()
        finally:
            project_window.run_log_ui.show_failure = saved_failure
            del pw.bridge.job
    finally:
        del pw.bridge.cancel
        pw._active_job_id = None


# ---------------------------------------------------------------- text size
def part_textsize(app, shell):
    print("\ntext size")
    from PySide6.QtWidgets import QPushButton  # pylint: disable=import-outside-toplevel
    from gui.core import settings  # pylint: disable=import-outside-toplevel
    from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel
    from gui.dialogs.settings_dialog import SettingsDialog  # pylint: disable=import-outside-toplevel
    from gui.style import TEXT_SIZES, loader, text_size  # pylint: disable=import-outside-toplevel
    from gui.style.live import change_text_size  # pylint: disable=import-outside-toplevel
    from gui.windows.project_window import ProjectWindow  # pylint: disable=import-outside-toplevel
    from gui.windows.start_window import StartWindow  # pylint: disable=import-outside-toplevel

    pw = shell.project_page
    dialog = SettingsDialog(pw)
    check(dialog.text_size_section.hint_label.text() == "Size of the text in all windows.", "text size hint")
    check(dialog.language_section.hint_label.text() == "Language of the interface. A report starts in this language; "
          "each project's report can choose its own in the report window.", "language hint")
    check(text_size() == 100, "the check starts at 100 %")

    pw.show_array_dashboard(pw._plant_label(1), pw.array1.array_states, 1)
    dash_old = pw._dashboards[1]
    dash_old.mark_unsaved("demand")
    start_old = shell.start_page
    settle(0.5)
    base_pt = float(app.property("baseFontPt"))
    started = time.perf_counter()
    dialog.cb_text_size.setCurrentIndex(TEXT_SIZES.index(130))
    dialog.save_and_close()
    ok = wait_until(lambda: text_size() == 130, 10)
    settle(0.5)
    seconds = time.perf_counter() - started
    check(ok and settings.text_size() == 130, f"Settings, Save with 130 %: the size is in use ({seconds:.1f} s)")
    check(abs(app.font().pointSizeF() - base_pt * loader.BASE_TEXT_SCALE * 1.3) < 0.051,
          f"the app font from its base: {app.font().pointSizeF():.2f} pt")
    dash_new = pw._dashboards.get(1)
    check(shell.start_page is not start_old and dash_new is not None and dash_new is not dash_old,
          "the start page and the system page are new objects")
    check(pw.pages.currentWidget() is dash_new, "the rebuilt system page is shown")
    check("demand" in dash_new._unsaved_forms and dash_new._form_status("demand", {}, "")[0] == dash_new.C_YELLOW,
          "a yellow card stays yellow")

    # a fresh build at 130 % for comparison
    fresh_start = StartWindow()
    fresh_start.resize(shell.start_page.size())
    fresh_start.show()
    path = project_copy(EXAMPLE, "example_fresh.optigeos")
    fresh = ProjectWindow(project_mod.load_project(path), path=path)
    fresh.resize(pw.size())
    fresh.show()
    fresh.show_array_dashboard(fresh._plant_label(1), fresh.array1.array_states, 1)
    settle(1.0)
    live_pill = next(b for b in dash_new.findChildren(QPushButton, "backPill"))
    fresh_pill = next(b for b in fresh._dashboards[1].findChildren(QPushButton, "backPill"))
    check(live_pill.height() == fresh_pill.height() == loader.fit_px(36) == 47
          and live_pill.font().pixelSize() == fresh_pill.font().pixelSize(),
          f"Back pill as a fresh build: {live_pill.height()} px high, font {live_pill.font().pixelSize()} px "
          f"(fresh {fresh_pill.height()} / {fresh_pill.font().pixelSize()})")
    check(pw.btn_save.height() == fresh.btn_save.height() == 47, f"Save project {pw.btn_save.height()} px as fresh")

    shell.pages.setCurrentWidget(shell.start_page)
    settle(0.3)
    extra = clipped(shell.start_page) - clipped(fresh_start)
    check(not extra, f"start page: no text clipped beyond a fresh build ({sorted(extra)[:6]})")
    shell.show_project()
    pw.show_overview()
    fresh.show_overview()
    settle(0.5)
    extra = clipped(pw.overview_page) - clipped(fresh.overview_page)
    check(not extra, f"overview: no text clipped beyond a fresh build ({sorted(extra)[:6]})")
    pw.show_array_dashboard(pw._plant_label(1), pw.array1.array_states, 1)
    fresh.show_array_dashboard(fresh._plant_label(1), fresh.array1.array_states, 1)
    settle(0.5)
    extra = clipped(pw._dashboards[1]) - clipped(fresh._dashboards[1])
    check(not extra, f"system page: no text clipped beyond a fresh build ({sorted(extra)[:6]})")
    close_project_window(fresh)
    fresh_start.close()
    fresh_start.deleteLater()

    check(change_text_size(100) and text_size() == 100, "back to 100 %")
    check(abs(app.font().pointSizeF() - base_pt * loader.BASE_TEXT_SCALE) < 0.051, "the app font as at the start")
    check(change_text_size(100) is False, "the size in use: nothing changes")
    settings.save({"text_size": 100})
    pw.show_overview()
    settle(0.3)


# ---------------------------------------------------------------- screens
def _screens_values(language, size):
    """Overview, start page and Scenarios at small sizes (in this process' language and
    text size); returns a dict of the measured values."""
    from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel
    from gui.windows.project_window import ProjectWindow  # pylint: disable=import-outside-toplevel
    from gui.windows.start_window import StartWindow  # pylint: disable=import-outside-toplevel
    from PySide6.QtCore import QPoint  # pylint: disable=import-outside-toplevel

    values = {"language": language, "size": size}
    start = StartWindow()
    start.resize(1280, 730)
    start.show()
    settle(0.4)
    values["start_1280x730"] = scroll_max(start._scroll)[0]
    values["start_clipped"] = sorted(clipped(start.hero))
    start.close()
    start.deleteLater()

    path = project_copy(SYSTEMDESIGN, f"screens_{language}_{size}.optigeos")
    pw = ProjectWindow(project_mod.load_project(path), path=path)
    pw.resize(1366, 698)
    pw.show()
    settle(1.0)
    values["overview_scroll"] = pw._body_scroll.verticalScrollBar().maximum()
    bottom = pw.btn_calc.mapTo(pw, QPoint(0, pw.btn_calc.height())).y()
    values["calc_in_view"] = bool(pw.btn_calc.isVisible() and bottom <= pw.height())
    pw._open_scenarios()
    page = pw.pages.currentWidget()
    for width in (1366, 1100):
        pw.resize(width, 698)
        settle(0.5)
        values[f"scenarios_{width}"] = scroll_max(page)[1]
        values[f"scenarios_{width}_rows"] = 1 if page._actions_one_row else 2
    page.reject()
    settle(0.2)
    close_project_window(pw)
    settle(0.2)
    return values


def part_screens():
    print("\nscreens")
    from PySide6.QtGui import QColor  # pylint: disable=import-outside-toplevel
    from gui.windows import start_window  # pylint: disable=import-outside-toplevel

    values = _screens_values("en", 100)
    print(f"      {values}")
    check(values["overview_scroll"] == 0 and values["calc_in_view"],
          f"overview 1366 x 698: no scrolling ({values['overview_scroll']}), Calculation in view")
    check(values["start_1280x730"] == 0, f"start page 1280 x 730: no scrolling ({values['start_1280x730']})")
    check(not values["start_clipped"], f"start page 1280 x 730: hero texts not clipped ({values['start_clipped']})")
    check(values["scenarios_1366"] == 0 and values["scenarios_1100"] == 0,
          f"Scenarios: no sideways scroll at 1366 / 1100 px ({values['scenarios_1366']} / {values['scenarios_1100']})")

    # a narrow start page veils the photo
    start = start_window.StartWindow()
    start.show()
    veil = start_window._VEIL
    shares = {}
    for width in (480, 1000):
        start.resize(width, 760)
        settle(0.3)
        image = start.hero.grab().toImage()
        points = [(image.width() - 10, image.height() // 2), (image.width() - 40, 30), (image.width() // 2, image.height() - 10)]
        near = 0
        for x, y in points:
            color = QColor(image.pixel(x, y))
            gap = max(abs(color.red() - veil.red()), abs(color.green() - veil.green()), abs(color.blue() - veil.blue()))
            near += gap <= 52
        shares[width] = near / len(points)
    start.close()
    start.deleteLater()
    check(shares[480] == 1.0 and shares[1000] < 1.0, f"the photo is veiled below 700 px only ({shares})")

    # German, 130 %: in a subprocess (the text size and language of a fresh start)
    env = dict(os.environ)
    command = [sys.executable, "-B", os.path.abspath(__file__), "--sub", "de130"]
    done = subprocess.run(command, env=env, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=600, check=False)
    lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
    sub = json.loads(lines[-1][7:]) if lines else {}
    if not lines:
        print(done.stdout[-2000:])
        print(done.stderr[-2000:])
    print(f"      German 130 %: {sub}")
    check(bool(sub) and sub.get("scenarios_1100") == 0,
          f"Scenarios at 1100 px, German 130 %: no sideways scroll ({sub.get('scenarios_1100')})")


def _footer_values(size):
    """The project overview's action cards at 1000 and 1366 px, in English and German, for
    each of the five captions of the Calculation card (batch P1, PE-20): the texts that
    do not fit and the cards that reach past the window (this process' text size)."""
    from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel
    from gui.core.i18n import apply_language  # pylint: disable=import-outside-toplevel
    from gui.windows.project_window import ProjectWindow  # pylint: disable=import-outside-toplevel
    from PySide6.QtCore import QPoint  # pylint: disable=import-outside-toplevel

    from PySide6.QtCore import QCoreApplication, QTranslator  # pylint: disable=import-outside-toplevel

    class Proposed(QTranslator):
        """The German proposals of the new captions (until translations/app_de.ts has them)."""

        TEXTS = {
            "Start optimization": "Optimierung starten",
            "Start joint simulation": "Gemeinsame Simulation starten",
            "Start joint optimization": "Gemeinsame Optimierung starten",
            "Nothing selected": "Nichts ausgewählt",
        }

        def translate(self, context, source, disambiguation=None, n=-1):  # pylint: disable=unused-argument
            # None (a null text): the app's translator answers for every other text
            return self.TEXTS.get(source) if context == "ProjectWindow" else None

    values = {"size": size, "clipped": [], "outside": [], "captions": {}, "summary_title": {}}
    proposed = Proposed()
    for language in ("en", "de"):
        apply_language(language)
        if language == "de":
            QCoreApplication.installTranslator(proposed)
        path = project_copy(EXAMPLE, f"footer_{language}_{size}.optigeos")
        pw = ProjectWindow(project_mod.load_project(path), path=path)
        pw.resize(1366, 768)
        pw.show()
        settle(0.8)
        p1, p2 = pw.array1, pw.array2
        # the example: system 1 Optimization, system 2 Simulation (a joint optimization)
        steps = (
            ("joint optimization", lambda: None),
            ("joint simulation", lambda: p1.chk_sim.setChecked(True)),
            ("simulation", lambda: p2.chk_aktiv.setChecked(False)),
            ("optimization", lambda: p1.chk_opt.setChecked(True)),
            # decision 8: an active system is always calculated; nothing only without one
            ("nothing", lambda: p1.chk_aktiv.setChecked(False)),
        )
        captions = []
        for name, step in steps:
            step()
            for width in (1000, 1366):
                pw.resize(width, 768)
                settle(0.3)
                where = f"{language} {size} % {width} px {name}"
                for found in sorted(clipped(pw._footer_bar)):
                    values["clipped"].append(f"{where}: {found}")
                for card in (pw.btn_sum, pw.btn_calc, pw.btn_res, pw.btn_rep):
                    right = card.mapTo(pw, QPoint(card.width(), 0)).x()
                    if not card.isVisible() or right > pw.width():
                        values["outside"].append(f"{where}: {card.title_label.text()} ({right} > {pw.width()})")
            captions.append(pw.btn_calc.subtitle_label.text())
        values["captions"][language] = captions
        values["summary_title"][language] = pw.btn_sum.title_label.text()
        pw.resize(1366, 768)
        settle(0.2)
        pw._footer_bar.grab().save(os.path.join(TMP, f"footer_{language}_{size}.png"))
        close_project_window(pw)
        settle(0.3)
    QCoreApplication.removeTranslator(proposed)
    apply_language("en")
    return values


def part_footer():
    """The action cards of the overview are as wide as their texts (batch P1, PE-20b):
    English and German at 100 % and 130 %, 1000 and 1366 px, each caption of the
    Calculation card; in subprocesses (the text size of a fresh start)."""
    print("\nfooter")
    for size in (100, 130):
        env = dict(os.environ)
        command = [sys.executable, "-B", os.path.abspath(__file__), "--sub", f"footer{size}"]
        lines = []
        for attempt in (1, 2):  # a second start when the first one ends without a result
            done = subprocess.run(command, env=env, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=600, check=False)
            lines = [line for line in done.stdout.splitlines() if line.startswith("RESULT ")]
            if lines:
                break
            print(f"      {size} %, start {attempt}: no result (exit code {done.returncode})")
            print(done.stdout[-2000:])
            print(done.stderr[-2000:])
        sub = json.loads(lines[-1][7:]) if lines else {}
        shown = json.dumps({"captions": sub.get("captions"), "summary": sub.get("summary_title")})
        print(f"      {size} %: {shown}")  # ASCII (\u escapes): any console code page
        check(bool(sub) and not sub["clipped"], f"{size} %: no card text cut ({(sub or {}).get('clipped', [])[:4]})")
        check(bool(sub) and not sub["outside"], f"{size} %: every card in the window ({(sub or {}).get('outside', [])[:4]})")
        check(bool(sub) and sub["summary_title"] == {"en": "Summary", "de": "Zusammenfassung"}
              and sub["captions"].get("en") == ["Start joint optimization", "Start joint simulation",
                                                 "Start simulation", "Start optimization", "Nothing selected"],
              f"{size} %: 'Summary' / 'Zusammenfassung' and the five captions")


def sub_footer(size):
    """The subprocess of ``footer``: the text size ``size`` (English and German)."""
    from PySide6 import QtWebEngineWidgets  # noqa: F401  pylint: disable=import-outside-toplevel,unused-import
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance() or QApplication(sys.argv[:1])
    from database import initialize  # pylint: disable=import-outside-toplevel
    from gui.style import load_style, scale_app_font, set_text_size  # pylint: disable=import-outside-toplevel

    initialize()
    app.setStyle("Fusion")
    set_text_size(size)
    scale_app_font(app)
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))
    patch_bridge()
    values = _footer_values(size)
    print("RESULT " + json.dumps(values), flush=True)  # ASCII: any console code page


def sub_de130():
    """The subprocess of ``screens``: German, 130 %."""
    from PySide6 import QtWebEngineWidgets  # noqa: F401  pylint: disable=import-outside-toplevel,unused-import
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance() or QApplication(sys.argv[:1])
    from database import initialize  # pylint: disable=import-outside-toplevel
    from gui.core.i18n import apply_language  # pylint: disable=import-outside-toplevel
    from gui.style import load_style, scale_app_font, set_text_size  # pylint: disable=import-outside-toplevel

    initialize()
    apply_language("de")
    app.setStyle("Fusion")
    set_text_size(130)
    scale_app_font(app)
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))
    patch_bridge()
    values = _screens_values("de", 130)
    print("RESULT " + json.dumps(values), flush=True)


# ---------------------------------------------------------------- canvas
def part_canvas(pw):
    print("\ncanvas")
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg  # pylint: disable=import-outside-toplevel
    from matplotlib.figure import Figure  # pylint: disable=import-outside-toplevel
    from PySide6.QtCore import QCoreApplication, QEvent  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QDialog, QVBoxLayout  # pylint: disable=import-outside-toplevel

    def page_with_canvas():
        page = QDialog()
        canvas = FigureCanvasQTAgg(Figure())
        canvas.figure.add_subplot().plot([0, 1], [0, 1])
        QVBoxLayout(page).addWidget(canvas)
        return page, canvas

    def errors_after(close):
        found = []
        hooks = (sys.excepthook, sys.unraisablehook)
        sys.excepthook = lambda kind, value, tb: found.append(f"{kind.__name__}: {value}")
        sys.unraisablehook = lambda info: found.append(f"{type(info.exc_value).__name__}: {info.exc_value}")
        try:
            page, canvas = page_with_canvas()
            pw.open_page(page)
            settle(0.3)
            pw.resize(pw.width() - 40, pw.height())
            canvas.draw_idle()  # a drawing queued, as after the resize
            close(page)
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            for _ in range(10):
                try:
                    QCoreApplication.processEvents()
                except RuntimeError as exc:
                    found.append(f"RuntimeError: {exc}")
            pw.resize(pw.width() + 40, pw.height())
        finally:
            sys.excepthook, sys.unraisablehook = hooks
        return [e for e in found if "RuntimeError" in e]

    errors = errors_after(lambda page: page.reject())
    check(not errors, f"closing a page with a queued chart drawing: no RuntimeError ({errors[:1]})")

    def without_quiet(page):  # what _close_page did before batch T3
        pw._open.pop(page, None)
        pw.leave_page(page)
        pw.pages.removeWidget(page)
        page.deleteLater()

    control = errors_after(without_quiet)
    print(f"      control without quiet_canvases: {control[:1] or 'no error (the check could not provoke it)'}")


# ---------------------------------------------------------------- main
def patch_bridge():
    """The compute bridge of every project window writes into a temporary run folder."""
    import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel
    from gui.core.compute_bridge import ComputeBridge  # pylint: disable=import-outside-toplevel

    project_window.ComputeBridge = functools.partial(ComputeBridge, run_dir=os.path.join(TMP, "runs"))


def chosen_parts():
    if "--part" not in sys.argv:
        return list(PARTS)
    names = sys.argv[sys.argv.index("--part") + 1].split(",")
    unknown = [n for n in names if n not in PARTS]
    if unknown:
        raise SystemExit(f"unknown part(s): {unknown}; choose from {PARTS}")
    return [n for n in PARTS if n in names or n == "startup"]


def main():
    if "--sub" in sys.argv:
        try:
            which = sys.argv[sys.argv.index("--sub") + 1]
            if which.startswith("footer"):
                sub_footer(int(which[len("footer"):]))
            else:
                sub_de130()
        finally:
            shutil.rmtree(TMP, ignore_errors=True)
            sys.stdout.flush()
            os._exit(0)
    parts = chosen_parts()
    timings = {}
    pw = None
    shell = None
    try:
        started = time.perf_counter()
        app, shell = part_startup()
        patch_bridge()  # before the first project window
        timings["startup"] = time.perf_counter() - started
        if "project" in parts or "cancel" in parts or "canvas" in parts or "textsize" in parts:
            started = time.perf_counter()
            if "project" in parts:
                pw = part_project(app, shell)
            else:
                from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel

                path = project_copy(EXAMPLE, "example.optigeos")
                shell.resize(1366, 768)
                shell.open_project(project_mod.load_project(path), path)
                pw = shell.project_page
                settle(1.0)
            timings["project"] = time.perf_counter() - started
        for name, run in (("cancel", lambda: part_cancel(pw)), ("textsize", lambda: part_textsize(app, shell)),
                          ("screens", part_screens), ("footer", part_footer), ("canvas", lambda: part_canvas(pw))):
            if name in parts:
                started = time.perf_counter()
                run()
                timings[name] = time.perf_counter() - started
    finally:
        if shell is not None:
            page = shell.project_page
            if page is not None:
                page._closing_confirmed = True
            shell.close()
            settle(0.3)
        print("\ntimings: " + ", ".join(f"{k} {v:.1f} s" for k, v in timings.items()))
        shutil.rmtree(TMP, ignore_errors=True)
    print()
    if FAILED:
        print(f"{len(FAILED)} check(s) failed:")
        for what in FAILED:
            print(f"  - {what}")
        sys.stdout.flush()
        os._exit(1)
    print("all checks passed")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
