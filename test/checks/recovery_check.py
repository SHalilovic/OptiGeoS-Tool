# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the recovery copy (batch P2, decision 15; about 20 s).

    python -B test/checks/recovery_check.py

Steps (the questions of ``gui.widgets.leave_guard`` patched as module attributes; the
project is a copy of ``test/stage_checks/S1_simulation.optigeos`` in a temporary folder,
the data folder a temporary one of its own):

1. The project opened with ``AppShell.open_path`` is unchanged: ``update_recovery_copy``
   writes nothing; the window's recovery timer runs every 300000 ms (5 minutes).
2. A colour change: one copy ``<data>/recovery/<id>.optigeos`` with its lock file; read
   back (``RecoveryCopy.load``) it is the project as it would be saved, without the
   ``recovery`` key; the key names the project file; the recent projects and the project
   file's bytes are unchanged.
3. Before a calculation: the copy exists when the simulation is submitted
   (``_run_simulation_for``, the submit and the set-up patched) and when the live
   optimization page opens (``_open_live_optimization``, a stub page).
4. Save project deletes the copy and its lock; a change and a close with Don't save
   delete it too.
5. A subprocess writes three copies (one with the project file, renamed; two never saved)
   and ends without a normal close; an unreadable copy lies next to them; this process
   holds a live copy of its own window.  ``recovery.left_over`` returns exactly the three
   of the subprocess, newest first, with their names and files; the unreadable one and the
   live one are not offered, the unreadable one stays on disk.
6. ``AppShell.offer_recovery``, answers Later then Restore: the newest copy stays on disk
   unlocked, the second (never saved) opens as a project without a file, changed, with
   the "Not saved" badge, and keeps its copy; the oldest is not asked (it waits for the
   next start).  Closed with Don't save: its copy is gone.  A second offer, answers Delete
   copy then Restore: the first copy is deleted, the oldest opens on its project file with
   its name and changes, no ``recovery`` key, changed; Save project writes that file and
   deletes the copy.  The texts of ``ask_restore`` (default Restore, Esc Later) and the
   start in ``main.main`` that schedules the offer.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import functools
import glob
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
TMP = tempfile.mkdtemp(prefix="optigeos_recovery_check_")
# a data folder of its own: the recovery folder must hold only the copies of this check
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"), ("NUMBA_CACHE_DIR", "numba")):
    os.environ[_key] = os.path.join(TMP, _sub)
    os.makedirs(os.environ[_key], exist_ok=True)
WORK = os.path.join(TMP, "work")
os.makedirs(WORK, exist_ok=True)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

FAILED = []
SOURCE = os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos")

# the subprocess of step 5: three copies, then an end without a normal close
WRITER = r"""
import os, sys, time
sys.path.insert(0, sys.argv[1])
from gui.core import project as project_mod, recovery
path = sys.argv[2]
now = time.time()
written = []
for name, original, age in (("Recovered A", path, 180), ("Never saved B", None, 120), ("Never saved C", None, 60)):
    project = project_mod.load_project(path, recent=False)
    project["meta"]["name"] = name
    copy = recovery.RecoveryCopy()
    ok = copy.write(project, original)
    os.utime(copy.path, (now - age, now - age))
    written.append(copy)  # the locks stay held until the process ends
    print(("WROTE " if ok else "FAILED ") + copy.path, flush=True)
os._exit(0)
"""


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


class Recorder:
    """Replaces a module attribute (a question) and records its calls; ``answers``: one
    answer, or a list answered in turn."""

    def __init__(self, module, name, answers):
        self.module, self.name, self.answers = module, name, answers
        self.calls = []
        self._original = getattr(module, name)
        setattr(module, name, self)

    def __call__(self, *args, **kwargs):
        self.calls.append((args[1:], kwargs))
        if isinstance(self.answers, list):
            return self.answers.pop(0)
        return self.answers

    def restore(self):
        setattr(self.module, self.name, self._original)


def copies():
    """The copies in the recovery folder (``*.optigeos``), sorted."""
    from gui.core import recovery  # pylint: disable=import-outside-toplevel

    return sorted(glob.glob(os.path.join(recovery.folder(), "*.optigeos")))


def locks():
    from gui.core import recovery  # pylint: disable=import-outside-toplevel

    return sorted(glob.glob(os.path.join(recovery.folder(), "*.lock")))


def name_of(path):
    """The project name stored in the copy ``path``."""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)["meta"]["name"]


def same_json(first, second):
    return json.dumps(first, sort_keys=True, default=str) == json.dumps(second, sort_keys=True, default=str)


def start_app():
    """The app window as ``main`` builds it (English), without ``main.main``'s offer."""
    from PySide6 import QtWebEngineWidgets  # noqa: F401  pylint: disable=import-outside-toplevel,unused-import
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance() or QApplication(sys.argv[:1])
    from database import initialize  # pylint: disable=import-outside-toplevel
    from gui.core import settings  # pylint: disable=import-outside-toplevel
    from gui.core.compute_bridge import ComputeBridge  # pylint: disable=import-outside-toplevel
    from gui.core.i18n import apply_language  # pylint: disable=import-outside-toplevel
    from gui.style import force_light_palette, load_style  # pylint: disable=import-outside-toplevel
    import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel

    initialize()
    settings.load()
    settings.save({"language": "en"})
    apply_language("en")
    app.setStyle("Fusion")
    force_light_palette(app)
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))
    project_window.ComputeBridge = functools.partial(ComputeBridge, run_dir=os.path.join(TMP, "runs"))
    from gui.windows.app_shell import AppShell  # pylint: disable=import-outside-toplevel

    shell = AppShell()
    shell.resize(1366, 800)
    shell.show()
    settle(0.5)
    shell.wait_for_prewarm()
    return app, shell


def other_colour(pw, index):
    from gui.core import system_colors  # pylint: disable=import-outside-toplevel

    current = system_colors.color_of(pw.project, index).key
    return next(c.key for c in system_colors.PALETTE if c.key != current)


def steps(shell):
    # pylint: disable=import-outside-toplevel,too-many-locals,too-many-statements
    from PySide6.QtCore import QLockFile, Signal
    from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout
    from gui.core import gui_adapter, recovery, settings
    from gui.widgets import leave_guard, run_log_ui

    path = os.path.join(WORK, "recovery project.optigeos")
    shutil.copyfile(SOURCE, path)
    close_q = Recorder(leave_guard, "ask_project_close", leave_guard.DISCARD)
    # an error message is recorded, never a modal box (the check would wait for a click)
    failures = Recorder(run_log_ui, "show_failure", None)
    from PySide6.QtWidgets import QMessageBox

    boxes = []
    QMessageBox.information = staticmethod(lambda *a, **_k: boxes.append(str(a[2:3])))
    QMessageBox.warning = staticmethod(lambda *a, **_k: boxes.append(str(a[2:3])))

    # 1. unchanged: nothing written; the timer
    print("\n1. an unchanged project")
    check(shell.open_path(path) is True, "AppShell.open_path opens the project copy")
    settle(0.5)
    pw = shell.project_page
    timer = pw._recovery_timer
    check(timer.isActive() and timer.interval() == 300000 and not timer.isSingleShot(),
          f"the recovery timer runs every 300000 ms ({timer.isActive()}, {timer.interval()})")
    check(not pw.project_changed(), "the project just opened is unchanged")
    pw.update_recovery_copy()
    check(copies() == [] and locks() == [], f"unchanged: no copy written ({copies()})")

    # 2. a change: one copy
    print("\n2. a change")
    recent_before = list(settings.get("recent_projects", []) or [])
    with open(path, "rb") as handle:
        file_before = handle.read()
    pw.set_system_color(1, other_colour(pw, 1))
    check(pw.project_changed(), "a colour change: the project changed")
    pw.update_recovery_copy()
    written = copies()
    check(len(written) == 1 and locks() == [written[0] + ".lock"] if written else False,
          f"one copy with its lock file ({[os.path.basename(p) for p in written + locks()]})")
    if written:
        check(os.path.normcase(written[0]) == os.path.normcase(pw._recovery.path),
              "the copy is the window's recovery copy")
        with open(written[0], encoding="utf-8") as handle:
            raw = json.load(handle)
        check(raw.get("recovery") == {"original_path": path},
              f"the copy names its project file ({raw.get('recovery')})")
        loaded = recovery.RecoveryCopy(written[0]).load()
        expected = json.loads(json.dumps(pw._collect_project(), default=str))
        check("recovery" not in loaded and same_json(loaded, expected),
              "read back, the copy is the project as it would be saved (no recovery key)")
    check(list(settings.get("recent_projects", []) or []) == recent_before,
          "the recent projects are unchanged")
    with open(path, "rb") as handle:
        check(handle.read() == file_before, "the project file is unchanged")

    # 3. before a calculation
    print("\n3. before a calculation")
    seen = []

    def submit(_cfg, name="", log=None):
        del name, log
        seen.append(os.path.isfile(pw._recovery.path))
        return "JOB-RECOVERY"

    pw._recovery.discard()
    check(copies() == [] and locks() == [], "the copy discarded for the test")
    saved = (run_log_ui.start_log, gui_adapter.build_simulation_config_for_array)
    run_log_ui.start_log = lambda *_a, **_k: None
    gui_adapter.build_simulation_config_for_array = lambda *_a, **_k: (SimpleNamespace(n_boreholes=3), [])
    pw.bridge.submit_simulation = submit
    try:
        pw._run_simulation_for(1, pw.array1, pw._plant_label(1))
    finally:
        run_log_ui.start_log, gui_adapter.build_simulation_config_for_array = saved
        del pw.bridge.submit_simulation
        pw._close_progress()
        pw._active_job_id = None
        pw._job_context.clear()
        pw._latest_calc = None
    check(seen == [True], f"a simulation: the copy is written before it is submitted ({seen})")

    class StubLive(QDialog):
        back_requested = Signal()
        run_state_changed = Signal()

        def __init__(self):
            super().__init__()
            QVBoxLayout(self).addWidget(QLabel("live optimization"))

        def is_running(self):
            return False

    pw._recovery.discard()
    opened = []
    pw.open_page = lambda page: opened.append(os.path.isfile(pw._recovery.path))
    live = StubLive()
    try:
        pw._open_live_optimization(live)
    finally:
        del pw.open_page
        pw._live_page = None
        pw._latest_calc = None
        live.deleteLater()
    check(opened == [True], f"an optimization: the copy is written before its page opens ({opened})")

    # 4. save and close delete it
    print("\n4. save and close")
    check(pw._save_project(quiet=True) is True, "Save project writes the file")
    check(copies() == [] and locks() == [] and not pw.project_changed(),
          f"after Save project: no copy, no lock, unchanged ({copies() + locks()})")
    pw.set_system_color(1, other_colour(pw, 1))
    pw.update_recovery_copy()
    check(len(copies()) == 1, "changed again: a copy")
    close_q.answers = leave_guard.DISCARD
    pw.close()
    settle(0.5)
    check(shell.project_page is None and copies() == [] and locks() == [],
          f"closed with Don't save: the copy and its lock are gone ({copies() + locks()})")

    # 5. copies left over
    print("\n5. copies left over")
    result = subprocess.run(
        [sys.executable, "-B", "-c", WRITER, ROOT, path],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
        env=dict(os.environ), check=False,
    )
    wrote = [line[6:] for line in result.stdout.splitlines() if line.startswith("WROTE ")]
    check(result.returncode == 0 and len(wrote) == 3,
          f"the subprocess wrote three copies and ended without closing (exit {result.returncode}; "
          f"{result.stderr.strip()[-300:]})")
    bad = os.path.join(recovery.folder(), "unreadable.optigeos")
    with open(bad, "w", encoding="utf-8") as handle:
        handle.write("{ not json")
    check(shell.open_path(path) is True, "the project opened again")
    settle(0.5)
    pw = shell.project_page
    pw.set_system_color(2, other_colour(pw, 2))
    pw.update_recovery_copy()
    own = pw._recovery.path
    check(os.path.isfile(own), "this process holds a live copy of its own")
    found = recovery.left_over()
    names = [c.name for c in found]
    check(names == ["Never saved C", "Never saved B", "Recovered A"],
          f"left_over: the three copies of the subprocess, newest first ({names})")
    check([c.original_path for c in found] == [None, None, path],
          f"their project files ({[c.original_path for c in found]})")
    check(all(os.path.normcase(c.path) != os.path.normcase(own) for c in found),
          "the live copy of this process is not offered")
    check(os.path.isfile(bad) and not os.path.exists(bad + ".lock"),
          "the unreadable copy is not offered, stays on disk and keeps no lock")
    check(all(len(c.written_text()) == 16 for c in found),
          f"each copy says when it was written ({[c.written_text() for c in found]})")
    for item in found:
        item.release()

    # 6. the offer at the start
    print("\n6. the offer")
    ask = Recorder(leave_guard, "ask_restore", [leave_guard.LATER, leave_guard.RESTORE])
    try:
        close_q.answers = leave_guard.DISCARD
        shell.offer_recovery()
        settle(0.5)
        check(len(ask.calls) == 2, f"two questions: the third copy waits for the next start ({len(ask.calls)})")
        if ask.calls:
            first = ask.calls[0][0]
            check(first[0] == "Never saved C" and first[2] is None and len(first[1]) == 16,
                  f"the newest copy is asked first, with its name and time ({first})")
        later = next((p for p in wrote if name_of(p) == "Never saved C"), None)
        if later:
            probe = QLockFile(later + ".lock")
            free = probe.tryLock(0)
            if free:
                probe.unlock()
            check(os.path.isfile(later) and free, "Later: the copy stays on disk, unlocked")
        page = shell.project_page
        check(page is not None and page is not pw, "Restore: a new project page")
        check(not os.path.exists(own) and not os.path.exists(own + ".lock"),
              "the project open before closed (Don't save): its live copy is gone")
        if page is not None:
            meta = page.project.get("meta", {})
            check(page.project_path is None and meta.get("name") == "Never saved B" and page.project_changed(),
                  f"the never saved copy opens without a file, changed ({page.project_path}, {meta.get('name')})")
            badge = page._unsaved_badge
            check(badge.isVisibleTo(page) and "not been saved to a file" in badge.toolTip(),
                  f"the badge says the project was never saved ({badge.toolTip()!r})")
            kept = page._recovery.path
            check(os.path.isfile(kept) and "recovery" not in page.project,
                  "the page keeps writing to that copy; the project has no recovery key")
            message = page.statusBar().currentMessage()
            check("recovery copy" in message, f"the status bar says so ({message!r})")
            page.close()
            settle(0.5)
            check(not os.path.exists(kept) and not os.path.exists(kept + ".lock"),
                  "closed with Don't save: that copy is gone")

        ask.answers = [leave_guard.DISCARD, leave_guard.RESTORE]
        ask.calls.clear()
        shell.offer_recovery()
        settle(0.5)
        check(len(ask.calls) == 2, f"the second offer: two copies asked ({len(ask.calls)})")
        check(later is not None and not os.path.exists(later) and not os.path.exists(later + ".lock"),
              "Delete copy: the copy and its lock are gone")
        page = shell.project_page
        if page is not None:
            meta = page.project.get("meta", {})
            check(page.project_path == path and meta.get("name") == "Recovered A"
                  and "recovery" not in page.project and page.project_changed(),
                  f"the copy opens on its project file with its changes ({page.project_path}, {meta.get('name')})")
            badge = page._unsaved_badge
            check(badge.isVisibleTo(page) and page.btn_save.property("dirty") == "true",
                  "the Not saved badge and the Save project mark show")
            with open(path, encoding="utf-8-sig") as handle:
                on_disk = json.load(handle)
            check(on_disk["meta"]["name"] != "Recovered A", "the project file is not written by the restore")
            kept = page._recovery.path
            check(page._save_project(quiet=True) is True, "Save project")
            with open(path, encoding="utf-8-sig") as handle:
                on_disk = json.load(handle)
            check(on_disk["meta"]["name"] == "Recovered A" and "recovery" not in on_disk,
                  "Save project writes the project file (the restored changes, no recovery key)")
            check(not os.path.exists(kept) and not os.path.exists(kept + ".lock") and not page.project_changed(),
                  "Save project deletes the copy; the project is unchanged")
        else:
            check(False, "the second offer opened no project")
        left = [p for p in copies() if os.path.normcase(p) != os.path.normcase(bad)]
        check(left == [], f"no copy is left but the unreadable one ({left})")
    finally:
        ask.restore()

    # the question's texts and the start
    print("\n7. the question and the start")
    captured = {}

    def fake_ask(_parent, title, text, info, buttons, *, default, escape):
        captured.update(title=title, text=text, info=info, buttons=[b[:2] for b in buttons],
                        default=default, escape=escape)
        return escape

    original = leave_guard._ask
    leave_guard._ask = fake_ask
    try:
        answer = leave_guard.ask_restore(None, "Muster %1 %2", "2026-12-06 10:15", r"D:\Projekte\muster.optigeos")
        with_file = dict(captured)
        leave_guard.ask_restore(None, "Neu", "2026-12-06 10:16", None)
        never = dict(captured)
    finally:
        leave_guard._ask = original
    check(answer == leave_guard.LATER and with_file["default"] == leave_guard.RESTORE
          and with_file["escape"] == leave_guard.LATER,
          "Restore is the default, Esc and the window's close answer Later")
    check([b[1] for b in with_file["buttons"]] == ["Restore", "Delete copy", "Later"]
          and [b[0] for b in with_file["buttons"]] == [leave_guard.RESTORE, leave_guard.DISCARD, leave_guard.LATER],
          f"the buttons ({with_file['buttons']})")
    check(with_file["title"] == "Restore unsaved changes?"
          and "“Muster %1 %2” (2026-12-06 10:15)" in with_file["text"]
          and with_file["text"].endswith(r"Project file: D:\Projekte\muster.optigeos"),
          f"the text names the project, the time and its file ({with_file['text']!r})")
    check("never saved to a file" in never["text"] and "Project file" not in never["text"],
          f"a copy never saved says so ({never['text']!r})")
    with open(os.path.join(ROOT, "main.py"), encoding="utf-8") as handle:
        source = handle.read()
    check("QTimer.singleShot(0, window, window.offer_recovery)" in source,
          "main.main schedules the offer after the start")
    check(failures.calls == [] and boxes == [],
          f"no error message and no message box on the way ({len(failures.calls)}, {boxes})")
    close_q.restore()
    failures.restore()


def main():
    shell = None
    started = time.perf_counter()
    try:
        _app, shell = start_app()
        try:
            steps(shell)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # reported as a failure
            import traceback  # pylint: disable=import-outside-toplevel

            traceback.print_exc()
            check(False, f"raised {type(exc).__name__}: {exc}")
    finally:
        if shell is not None:
            page = shell.project_page
            if page is not None:
                page._closing_confirmed = True
            shell.close()
            settle(0.3)
        print(f"\ntime: {time.perf_counter() - started:.1f} s")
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
