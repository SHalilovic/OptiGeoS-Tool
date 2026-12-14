# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the project shell of batch P1 (units U10 and U16; about 2 min):
reopening shows the saved state, Ctrl+S in the forms, the "Not saved" badge, new projects
ask, damaged files and failed saves get plain messages, Enter moves on in the forms, the
Calculation caption, the overview map after a configuration change and the systems' names;
U16: renaming a system (Duplicate removed in batch P3), the question on BHEs closer than d_min at the start
and the overview map's layers; decision 8: every active system takes part in every
calculation.

    python -B test/checks/project_shell_check.py
    python -B test/checks/project_shell_check.py --part reopen,ctrl_s,badge,new_project,broken_file,save_error,enter_key,caption,v11,names
    python -B test/checks/project_shell_check.py --part duplicate,rename,dmin_confirm,active_mode,overview_map

Parts (the questions of ``gui.widgets.leave_guard`` and the message boxes are patched as
module attributes; every project is a copy in a temporary folder):

- ``reopen`` (PE-14a): the three passes of the analysis' ``repro_pe14.py`` (Subsurface T0
  and the first grout lambda changed with the forms' Save, then Start page and the same
  project from the recent list, the project question answered Save project): the start
  page's row reads "Show", reopening asks nothing, keeps the same ``ProjectWindow`` and
  shows the values of that pass; File > Open of the same file the same; another project
  with Save project writes the first file (the values of the last pass) and shows the
  other; opening the first again shows its saved values.
- ``ctrl_s`` (PE-14b): Ctrl+S in the Subsurface form (its shortcut, enabled only while a
  form is shown) closes the form and writes the file (the new T0 on disk, the project
  unchanged after it); an invalid T0 keeps the form open, writes nothing and says why in
  the status bar; the footer's Save is no default button and names Ctrl+S.
- ``badge`` (PE-14c): the "Not saved" badge and the Save project mark follow a colour
  change, a save, a timeline edit (after 500 ms) and a form's Save (whose status text
  says that the file is not written yet).
- ``new_project`` (PE-13a): a new project counts as changed; closing asks with
  ``never_saved``; Save opens Save As (not in the program folder, the project's name as
  the file name), writes the file and puts it on the recent list; Don't save closes it.
- ``broken_file`` (ROB-20): a truncated file and a file with a damaged part opened with
  ``AppShell.open_path`` keep the open project (same page, its changes) with a plain
  message (no Python error text; the technical text under "Show details"); the start
  page lists an unreadable recent file greyed with its reason; a project of a newer
  version opens with a note; an error while the new page is built keeps the open project
  and leaves no half-built page.
- ``save_error`` (ROB-21): a write-protected file: a plain message that offers "Save as…"
  (Cancel: not written, the file byte for byte as before); "Save as…" writes another
  file, not in the folder that failed; a missing folder offers it too; Save As starts in
  the project's folder with a safe file name.
- ``enter_key`` (V-15): Return in the first line edit of every form page of both systems
  keeps the page open, saves nothing and moves the focus; Return in the changed T0 and
  in a grout field the same (the form keeps its changes); Esc on a clean form closes it.
- ``caption`` (PE-20a, V-19, blocked start): the five captions of the Calculation card
  ("Nothing selected" only without an active system, decision 8), the Summary card's
  title, and a blocked card that stays clickable and says in one sentence (no reasons,
  batch P3) that the Summary shows them, with "Open summary".
- ``v11`` (V-11): the analysis' ``repro_v11.py``: an optimized layout of 5 BHEs is shown
  while the configuration is as the run started with (also after a demand change), the 2
  configured rows after the table changed, and the run's layout again for a run whose
  inputs are not known.
- ``names`` (V-18): ``gui.core.system_names`` round trip (stripped, at most 40
  characters, "" resets, the key written sparsely); the project window shows an own name
  while the calculation's name stays "BHE system n", the inputs key does not change, a
  scenario does not store the names, a saved project keeps them.
- ``duplicate`` (V-14, batch P3): Duplicate is removed: the system's menu holds only
  "Rename…" and the project window has no ``duplicate_system``.
- ``rename`` (V-18, U16): "Rename…" and a double-click on the name rename the system: the
  panel, the timeline, the system page's title and the map follow, the calculation's job
  name stays "BHE system 1"; an empty name gives the default name back; Cancel keeps it.
- ``dmin_confirm`` (ROB-06, U16): two BHEs 3.2 m apart (d_min 5 m): the setting "confirm"
  asks once ("Calculate anyway?"), Cancel starts nothing, Calculate starts with the line
  as a set-up note; "warn" starts without a question with the note; "block" lists the
  blocking inputs and starts nothing.
- ``active_mode`` (decision 8 / B-04b; was ``left_out_note``, still accepted by
  ``--part``): every active system takes part in every calculation.  The Active tool
  tip; the card: Simulation / Optimization are a required choice while Active is ticked
  (the only tick cannot be unticked, unticking Optimization ticks Simulation, ticking
  Active with none ticks Simulation, an inactive card keeps its ticks greyed); a stored
  active system without a choice loads with Simulation ticked and one status message (two
  such systems: one message naming both), the project unchanged; with system 1
  Optimization it is a simulated neighbour of one joint optimization; set directly
  (without the card's rules) the Calculation card, the run, the summary ("Simulation")
  and the stage checks' ``_run_plants`` take it as simulated, with system 1 Simulation
  as one joint simulation, alone as a simulation of its own.
- ``overview_map`` (batch P3, own map layers removed): the project map is OpenStreetMap
  without a layers control, and not drawn again while nothing changed.

Every ``ProjectWindow`` is closed with ``_closing_confirmed = True``; the compute bridge
writes into a temporary run folder.  Exit code 1 on a failed check.
"""

from __future__ import annotations

import copy
import functools
import json
import os
import shutil
import stat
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
TMP = tempfile.mkdtemp(prefix="optigeos_project_shell_check_")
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

PARTS = (
    "reopen",
    "ctrl_s",
    "badge",
    "new_project",
    "broken_file",
    "save_error",
    "enter_key",
    "caption",
    "v11",
    "names",
    "duplicate",
    "rename",
    "dmin_confirm",
    "active_mode",
    "overview_map",
)
# the part's name before decision 8 (B-04a's notes are gone): still accepted by --part
PART_ALIASES = {"left_out_note": "active_mode"}
FAILED = []
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
SYSTEMDESIGN = os.path.join(ROOT, "test", "stage_checks", "S2_systemdesign.optigeos")
# words that only Python's error texts use: never in a message for the user
PYTHON_TEXT = ("Traceback", "Error:", "Exception", "Expecting", "codec", "Errno", "NoneType", "'str'", "<class")
FORM_OPENERS = (
    "open_subsurface_dialog",
    "open_ews_dialog",
    "open_config_dialog",
    "open_demand_dialog",
    "open_wp_dialog",
    "open_simparams_dialog",
    "open_optimization_dialog",
    "open_photo_dialog",
)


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


def copy_of(source, name):
    """A copy of ``source`` in the work folder (a step may save it)."""
    target = os.path.join(WORK, name)
    shutil.copyfile(source, target)
    return target


def plain(text):
    """``text`` holds none of Python's error words."""
    return not any(word in str(text) for word in PYTHON_TEXT)


def as_float(value):
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


class Recorder:
    """Replaces a module attribute (a question, a message box) and records its calls."""

    def __init__(self, module, name, answer):
        self.module, self.name, self.answer = module, name, answer
        self.calls = []
        self._original = getattr(module, name)
        setattr(module, name, self)

    def __call__(self, *args, **kwargs):
        self.calls.append((args[1:], kwargs))
        return self.answer(*args, **kwargs) if callable(self.answer) else self.answer

    def restore(self):
        setattr(self.module, self.name, self._original)


class Env:
    """The app window and the patched questions / boxes shared by the parts."""

    def __init__(self, app, shell):
        from gui.widgets import leave_guard, run_log_ui  # pylint: disable=import-outside-toplevel
        import gui.windows.app_shell as app_shell  # pylint: disable=import-outside-toplevel
        import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel

        self.app, self.shell = app, shell
        self.project_q = Recorder(leave_guard, "ask_project_close", leave_guard.DISCARD)
        self.unsaved_q = Recorder(leave_guard, "ask_unsaved", leave_guard.DISCARD)
        self.stop_q = Recorder(leave_guard, "ask_stop_calculation", True)
        self.elsewhere_q = Recorder(leave_guard, "ask_save_elsewhere", False)
        self.failures = []

        def failure(_parent, title, text, log_path=None, details=None, warning=False, report=None):
            del log_path, warning
            self.failures.append(
                {
                    "title": str(title),
                    "text": str(run_log_ui.failure_text(text, report)),
                    "details": str(run_log_ui.failure_details(report, details)),
                }
            )

        self.failure = Recorder(run_log_ui, "show_failure", None)
        self.failure.answer = lambda *a, **k: failure(*a, **k)
        self.infos, self.warnings = [], []
        box = project_window.QMessageBox  # the class of every module
        self._boxes = (box.information, box.warning)
        box.information = staticmethod(lambda *a, **_k: self.infos.append(str(a[2])))
        box.warning = staticmethod(lambda *a, **_k: self.warnings.append(str(a[2])))
        self.app_shell, self.project_window, self.leave_guard = app_shell, project_window, leave_guard

    @property
    def pw(self):
        return self.shell.project_page

    def open(self, path):
        """Open ``path`` as the user does (``AppShell.open_path``); the open project's
        question answered Don't save."""
        self.project_q.answer = self.leave_guard.DISCARD
        ok = self.shell.open_path(path)
        settle(0.8)
        return ok


# the grout field the passes change (its label, the key of the stored grout values)
GROUT = {"label": None}


def disk_values(path):
    """``(T0, grout value)`` stored in the file ``path`` (the field of :data:`GROUT`)."""
    with open(path, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    site = (data.get("site") or {}).get("subsurface") or {}
    grout = (data["arrays"]["1"].get("ews") or {}).get("grout") or {}
    return as_float(site.get("t0")), as_float(grout.get(GROUT["label"]))


def shown_values(pw):
    """``(T0, grout value)`` of the project shown by ``pw`` (the field of :data:`GROUT`)."""
    site = (pw.project.get("site") or {}).get("subsurface") or {}
    grout = (pw.array1.array_states.get("ews") or {}).get("grout") or {}
    return as_float(site.get("t0")), as_float(grout.get(GROUT["label"]))


def edit_forms(pw, t0, grout):
    """Subsurface T0 and the first grout field of system 1, each with its form's Save."""
    pw.array1.open_dashboard()
    settle(0.3)
    dash = pw._dashboards[1]
    dash.open_subsurface_dialog()
    settle(0.3)
    form = dash.subsurface_dialog
    form.inp_t0.setText(t0)
    form.save_and_close()
    settle(0.3)
    dash.open_ews_dialog()
    settle(0.3)
    bhe = dash.ews_dialog
    label, edit = next(iter(bhe.inputs_grout.items()))
    GROUT["label"] = label
    edit.setText(grout)
    bhe.save_and_close()
    settle(0.3)
    return form, bhe


def row_of(start, path):
    """The start page's row of ``path`` and the text of its button."""
    from gui.windows import start_window  # pylint: disable=import-outside-toplevel

    row = next((r for r in start._rows if os.path.normcase(r["path"]) == os.path.normcase(path)), None)
    button = None
    for index in range(start.table.rowCount()):
        item = start.table.item(index, 1)
        if item is not None and os.path.normcase(item.toolTip().split("\n")[0]) == os.path.normcase(path):
            button = start.table.cellWidget(index, start_window._ACTIONS_COLUMN)
            break
    return row, (button.text() if button is not None else None), start.table


# ---------------------------------------------------------------- reopen
def part_reopen(env):
    print("\nreopen (PE-14a)")
    from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel

    shell = env.shell
    path = copy_of(EXAMPLE, "reopen Projekt.optigeos")
    project_mod.add_recent(path)
    shell.show_start()
    start = shell.start_page
    row, _text, _table = row_of(start, path)
    start._open_row(row)
    settle(1.0)
    pw = env.pw
    check(pw is not None and pw.project_path == path, "opened from the start page's recent list")
    with open(path, "rb") as handle:
        original = handle.read()
    env.project_q.answer = env.leave_guard.SAVE
    for k in (1, 2, 3):
        t0, grout = f"{10 + k}.5", f"{1.0 + k / 10:.1f}"
        edit_forms(pw, t0, grout)
        changed = pw.project_changed()
        pw.show_overview()
        settle(0.2)
        pw._go_home()
        settle(0.3)
        start = shell.start_page
        row, button_text, _table = row_of(start, path)
        count = len(env.project_q.calls)
        start._open_row(row)
        settle(0.5)
        same = shell.project_page is pw and shell.pages.currentWidget() is pw
        check(changed and button_text == "Show", f"pass {k}: the form saves changed the project; its row reads {button_text!r}")
        check(same and len(env.project_q.calls) == count,
              f"pass {k}: reopening the open project asks nothing and shows the same page")
        check(shown_values(pw) == (float(t0), float(grout)),
              f"pass {k}: shown {shown_values(pw)} = entered ({t0}, {grout})")
    with open(path, "rb") as handle:
        unchanged = handle.read() == original
    check(unchanged and pw.project_changed(), "nothing was written without a save, the project still not saved")
    message = pw.statusBar().currentMessage()
    check("already open" in message, f"status: {message!r}")

    # File > Open of the same file: the same
    saved_open = env.project_window.QFileDialog.getOpenFileName
    starts = []

    def fake_open(*args, **_kwargs):
        starts.append(args[2] if len(args) > 2 else None)
        return path, ""

    env.project_window.QFileDialog.getOpenFileName = staticmethod(fake_open)
    try:
        count = len(env.project_q.calls)
        pw._open_from_file()
        settle(0.3)
    finally:
        env.project_window.QFileDialog.getOpenFileName = saved_open
    check(shell.project_page is pw and len(env.project_q.calls) == count,
          "File > Open of the same file: no question, the same page")
    check(bool(starts) and os.path.normcase(str(starts[0])) == os.path.normcase(os.path.dirname(path)),
          f"File > Open starts in the project's folder ({starts[:1]})")

    # another project, Save project: the first file holds the last pass
    other = copy_of(SYSTEMDESIGN, "reopen other.optigeos")
    count = len(env.project_q.calls)
    ok = shell.open_path(other)
    settle(0.8)
    asked = env.project_q.calls[count:]
    check(ok and len(asked) == 1 and asked[0][1].get("action") == "open_project" and asked[0][1].get("changed"),
          f"another project: asked once before it opened ({[c[1] for c in asked]})")
    check(shell.project_page is not pw and shell.project_page.project_path == other,
          "the other project is shown")
    check(disk_values(path) == (13.5, 1.3), f"Save project wrote the first file: {disk_values(path)}")
    # the first again: the saved values (the other project is unchanged: no question)
    count = len(env.project_q.calls)
    ok = shell.open_path(path)
    settle(0.8)
    pw3 = shell.project_page
    check(ok and len(env.project_q.calls) == count and pw3.project_path == path,
          "the first project again: no question (the other one is unchanged)")
    check(shown_values(pw3) == (13.5, 1.3) and not pw3.project_changed(),
          f"it shows the saved values {shown_values(pw3)}, unchanged")
    env.project_q.answer = env.leave_guard.DISCARD


# ---------------------------------------------------------------- ctrl_s
def part_ctrl_s(env):
    print("\nctrl_s (PE-14b)")
    from gui.widgets.dialog_footer import is_footer_save  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QPushButton  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "ctrl_s.optigeos")
    env.open(path)
    pw = env.pw
    check(not pw._form_save.isEnabled(), "Ctrl+S of the forms: off on the overview")
    pw.array1.open_dashboard()
    settle(0.3)
    dash = pw._dashboards[1]
    check(not pw._form_save.isEnabled(), "off on the system page (File > Save works there)")
    dash.open_subsurface_dialog()
    settle(0.4)
    form = dash.subsurface_dialog
    check(pw._form_save.isEnabled() and pw.pages.currentWidget() is form, "on while the Subsurface form is shown")
    saves = [b for b in form.findChildren(QPushButton) if is_footer_save(b)]
    tip = "Store the inputs in the project. Ctrl+S also saves the project file."
    check(len(saves) == 1 and not saves[0].isDefault() and not saves[0].autoDefault() and saves[0].toolTip() == tip,
          f"the form's Save: no default button, its tool tip names Ctrl+S ({[b.toolTip() for b in saves]})")
    form.inp_t0.setText("12.25")
    count = len(env.infos)
    pw._form_save.activated.emit()
    settle(0.4)
    check(form not in pw._open and pw.pages.currentWidget() is dash, "Ctrl+S: the form saved and closed")
    check(disk_values(path)[0] == 12.25 and not pw.project_changed(),
          f"the file holds the new T0 ({disk_values(path)[0]}), the project unchanged after it")
    check(len(env.infos) == count + 1 and "Project saved" in env.infos[-1], "the Project saved box, as for File > Save")

    dash.open_subsurface_dialog()
    settle(0.4)
    form = dash.subsurface_dialog
    form.inp_t0.setText("abc")
    mtime = os.path.getmtime(path)
    time.sleep(0.05)
    pw._form_save.activated.emit()
    settle(0.3)
    message = pw.statusBar().currentMessage()
    check(form in pw._open and pw.pages.currentWidget() is form and os.path.getmtime(path) == mtime,
          "an invalid T0: the form stays open, nothing is written")
    check(message == "Not saved: please correct the marked fields first.", f"the status says why ({message!r})")
    form.leave_without_asking()
    settle(0.3)
    pw.show_overview()
    settle(0.2)
    check(not pw._form_save.isEnabled(), "off again on the overview")


# ---------------------------------------------------------------- badge
def amber_pixels(icon):
    """The amber pixels (the "Not saved" dot, #F59E0B) of the icon ``icon`` at 18 px."""
    image = icon.pixmap(18, 18).toImage()
    found = 0
    for y in range(image.height()):
        for x in range(image.width()):
            colour = image.pixelColor(x, y)
            if colour.alpha() > 100 and colour.red() > 180 and 110 < colour.green() < 200 and colour.blue() < 90:
                found += 1
    return found


def part_badge(env):
    print("\nbadge (PE-14c)")
    from gui.core import system_colors  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "badge.optigeos")
    env.open(path)
    pw = env.pw
    badge = pw._unsaved_badge

    def state():
        return badge.isVisibleTo(pw), pw.btn_save.property("dirty")

    check(state() == (False, "false"), f"a project just opened: no badge, Save project unmarked ({state()})")
    other = next(c.key for c in system_colors.PALETTE if c.key != system_colors.color_of(pw.project, 1).key)
    pw.set_system_color(1, other)
    check(state() == (True, "true") and badge.text() == "Not saved" and "Ctrl+S" in badge.toolTip(),
          f"a colour change: the badge and the mark ({state()}, {badge.toolTip()!r})")
    amber = amber_pixels(pw.btn_save.icon())
    check(amber > 10, f"the amber dot is drawn on the Save project icon ({amber} px)")
    pw._save_project(quiet=True)
    check(state() == (False, "false"), f"after Save project: gone ({state()})")
    amber = amber_pixels(pw.btn_save.icon())
    check(amber == 0, f"saved: the Save project icon has no amber dot ({amber} px)")
    column = pw.rows[0]
    column.inp_end.setText(str(int(column.inp_end.text() or 0) + 1))
    column.inp_end.editingFinished.emit()
    settle(0.7)
    check(state() == (True, "true"), f"a timeline edit: shown within 500 ms ({state()})")
    pw._save_project(quiet=True)
    pw.array1.open_dashboard()
    settle(0.3)
    dash = pw._dashboards[1]
    dash.open_subsurface_dialog()
    settle(0.4)
    form = dash.subsurface_dialog
    form.inp_t0.setText("10.75")
    form.save_and_close()
    settle(0.3)
    message = pw.statusBar().currentMessage()
    check(message == "Stored in the project – Save project (Ctrl+S) writes the file.",
          f"after a form's Save: {message!r}")
    pw.show_overview()
    settle(0.2)
    check(state() == (True, "true"), f"on the overview after the form's Save: shown ({state()})")
    pw.grab().save(os.path.join(WORK, "badge.png"))
    pw._save_project(quiet=True)
    check(state() == (False, "false"), "saved: gone")


# ---------------------------------------------------------------- new_project
def part_new_project(env):
    print("\nnew_project (PE-13a)")
    from gui.core import paths, project as project_mod  # pylint: disable=import-outside-toplevel
    import gui.windows.start_window as start_window  # pylint: disable=import-outside-toplevel

    class FakeNew:
        def __init__(self, *_a, **_k):
            self.meta = {"name": "Neu: PE13/A", "customer": "X", "address": "", "project_number": "",
                         "lat": 48.26, "lon": 11.67}

        def exec(self):
            return 1

        def deleteLater(self):
            pass

    saved_dialog = start_window.NewProjectDialog
    start_window.NewProjectDialog = FakeNew
    try:
        env.project_q.answer = env.leave_guard.DISCARD
        env.shell.start_page._new_project(False)
        settle(0.8)
    finally:
        start_window.NewProjectDialog = saved_dialog
    pw = env.pw
    check(pw is not None and pw.project_path is None and pw.project_changed(),
          "a new project: no file, counts as changed")
    check(pw._unsaved_badge.isVisibleTo(pw) and "not been saved to a file" in pw._unsaved_badge.toolTip(),
          f"its badge: {pw._unsaved_badge.toolTip()!r}")
    env.project_q.answer = env.leave_guard.CANCEL
    ok = pw.confirm_close("close_app")
    kwargs = env.project_q.calls[-1][1] if env.project_q.calls else {}
    check(not ok and kwargs.get("never_saved") is True and kwargs.get("changed") is True,
          f"closing asks with never_saved ({kwargs})")

    target = os.path.join(WORK, "new project.optigeos")
    starts = []

    def fake_save(*args, **_kwargs):
        starts.append(args[2] if len(args) > 2 else "")
        return target, ""

    saved_save = env.project_window.QFileDialog.getSaveFileName
    env.project_window.QFileDialog.getSaveFileName = staticmethod(fake_save)
    try:
        env.project_q.answer = env.leave_guard.SAVE
        ok = pw.confirm_close("close_app")
    finally:
        env.project_window.QFileDialog.getSaveFileName = saved_save
    start = starts[0] if starts else ""
    program = os.path.normcase(os.path.abspath(paths.project_root()))
    folder = os.path.normcase(os.path.dirname(os.path.abspath(start))) if start else ""
    check(ok and os.path.isfile(target) and pw.project_path == target and not pw.project_changed(),
          "Save project: Save As wrote the file, the project is saved")
    check(os.path.basename(start) == "Neu_ PE13_A.optigeos" and folder and not folder.startswith(program),
          f"Save As started outside the program folder with a safe name ({start})")
    recent = [os.path.normcase(p) for p in project_mod.recent_projects()]
    check(os.path.normcase(os.path.abspath(target)) in recent, "the file is on the recent list")
    check(not pw._unsaved_badge.isVisibleTo(pw), "the badge is gone")

    # Don't save closes a new project
    env.project_q.answer = env.leave_guard.DISCARD
    start_window.NewProjectDialog = FakeNew
    try:
        env.shell.start_page._new_project(False)
        settle(0.8)
    finally:
        start_window.NewProjectDialog = saved_dialog
    pw = env.pw
    count = len(env.project_q.calls)
    closed = pw.close()
    settle(0.3)
    asked = env.project_q.calls[count:]
    check(closed and env.shell.project_page is None and len(asked) == 1 and asked[0][1].get("never_saved"),
          "Don't save: the new project closes (asked once, never_saved)")


# ---------------------------------------------------------------- broken_file
def part_broken_file(env):
    print("\nbroken_file (ROB-20)")
    from PySide6.QtCore import QCoreApplication, QEvent  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel
    from gui.core import project as project_mod, settings  # pylint: disable=import-outside-toplevel
    from gui.windows import start_window  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "broken_base.optigeos")
    env.open(path)
    pw = env.pw
    colors = env.project_window.system_colors
    pw.set_system_color(2, next(c.key for c in colors.PALETTE if c.key != colors.color_of(pw.project, 2).key))
    check(pw.project_changed(), "the open project has a change")
    with open(EXAMPLE, encoding="utf-8") as handle:
        good = handle.read()
    cases = {
        "truncated.optigeos": good[: len(good) // 2].encode("utf-8"),
        "damaged part.optigeos": json.dumps({"meta": {"name": "x"}, "arrays": {"1": "abc"}}).encode("utf-8"),
    }
    for name, data in cases.items():
        bad = os.path.join(WORK, name)
        with open(bad, "wb") as handle:
            handle.write(data)
        count = len(env.failures)
        env.project_q.answer = env.leave_guard.DISCARD
        ok = env.shell.open_path(bad)
        settle(0.4)
        shown = env.failures[count:]
        text = shown[0]["text"] if shown else ""
        check(not ok and env.shell.project_page is pw and pw.isVisible() and pw.project_changed(),
              f"{name}: the open project stays, with its change")
        check(len(shown) == 1 and shown[0]["title"] == "Open project" and plain(text) and name in text
              and shown[0]["details"], f"{name}: a plain message ({text[:110]!r}), details behind it")
    # the start page lists an unreadable recent file, greyed, with its reason
    bad = os.path.join(WORK, "truncated.optigeos")
    project_mod.add_recent(bad)
    env.shell.show_start()
    settle(0.2)
    row, button_text, table = row_of(env.shell.start_page, bad)
    item = None
    for index in range(table.rowCount()):
        cell = table.item(index, 1)
        if cell is not None and cell.toolTip().startswith(bad):
            item = cell
    check(row is not None and row.get("error") and plain(row["error"]) and button_text == "Open"
          and item is not None and item.foreground().color().name().lower() == start_window._UNREADABLE.lower(),
          f"the start page lists the unreadable file greyed with its reason ({(row or {}).get('error', '')[:60]!r})")
    env.shell.show_project()
    # a newer version: opens with a note
    newer = os.path.join(WORK, "newer.optigeos")
    with open(newer, "w", encoding="utf-8") as handle:
        json.dump({**json.loads(good), "version": "9.9"}, handle)
    count = len(env.infos)
    ok = env.open(newer)
    check(ok and env.pw.project_path == newer and len(env.infos) == count + 1 and "9.9" in env.infos[-1],
          f"version 9.9: opens with a note ({env.infos[-1][:80] if len(env.infos) > count else ''!r})")
    # an error while the new page is built: the open project stays, no half-built page
    pw = env.pw
    anchor = (settings.get("project_lat"), settings.get("project_lon"))
    target = copy_of(SYSTEMDESIGN, "build_error.optigeos")
    original = env.project_window.ProjectWindow._load_arrays_from_project

    def broken(self, replace=False):
        raise RuntimeError("simulated build error")

    env.project_window.ProjectWindow._load_arrays_from_project = broken
    count = len(env.failures)
    try:
        ok = env.shell.open_path(target)
        settle(0.5)
    finally:
        env.project_window.ProjectWindow._load_arrays_from_project = original
    # the deletion the event loop does (deleteLater) done now
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settle(0.2)
    windows = [w for w in QApplication.topLevelWidgets()
               if isinstance(w, env.project_window.ProjectWindow) and w is not pw]
    shown = env.failures[count:]
    check(not ok and env.shell.project_page is pw and env.shell.pages.currentWidget() is pw,
          "a build error: the open project stays shown")
    check(len(shown) == 1 and plain(shown[0]["text"]) and "RuntimeError" in shown[0]["details"],
          f"a plain message ({shown[0]['text'][:90] if shown else ''!r}), the error under details")
    check(not windows, f"no half-built project page is left ({len(windows)})")
    check((settings.get("project_lat"), settings.get("project_lon")) == anchor,
          "the map anchor is the open project's again")


# ---------------------------------------------------------------- save_error
def part_save_error(env):
    print("\nsave_error (ROB-21)")
    from gui.core import paths  # pylint: disable=import-outside-toplevel
    from gui.core import system_colors  # pylint: disable=import-outside-toplevel

    folder = os.path.join(WORK, "ro")
    os.makedirs(folder, exist_ok=True)
    path = copy_of(EXAMPLE, os.path.join("ro", "read only.optigeos"))
    env.open(path)
    pw = env.pw
    other = next(c.key for c in system_colors.PALETTE if c.key != system_colors.color_of(pw.project, 1).key)
    pw.set_system_color(1, other)
    with open(path, "rb") as handle:
        before = handle.read()
    os.chmod(path, stat.S_IREAD)
    starts = []
    target = os.path.join(WORK, "saved elsewhere.optigeos")

    def fake_save(*args, **_kwargs):
        starts.append(args[2] if len(args) > 2 else "")
        return target, ""

    saved_save = env.project_window.QFileDialog.getSaveFileName
    try:
        env.elsewhere_q.answer = False
        count = len(env.elsewhere_q.calls)
        ok = pw._save_project(quiet=True)
        asked = env.elsewhere_q.calls[count:]
        text = str(asked[0][0][0]) if asked else ""
        with open(path, "rb") as handle:
            after = handle.read()
        check(not ok and len(asked) == 1 and plain(text) and "read only.optigeos" in text and "another folder" in text,
              f"write-protected: a plain message that offers Save as… ({text[:100]!r})")
        check(after == before and not os.path.exists(path + ".saving") and pw.project_changed(),
              f"Cancel: the file is byte for byte as before ({len(after)} bytes), the project still changed")
        env.elsewhere_q.answer = True
        env.project_window.QFileDialog.getSaveFileName = staticmethod(fake_save)
        ok = pw._save_project(quiet=True)
        start_folder = os.path.normcase(os.path.dirname(os.path.abspath(starts[0]))) if starts else ""
        check(ok and pw.project_path == target and os.path.isfile(target) and not pw.project_changed(),
              "Save as…: another file is written, the project saved there")
        check(start_folder and start_folder != os.path.normcase(folder)
              and not start_folder.startswith(os.path.normcase(os.path.abspath(paths.project_root()))),
              f"Save As did not start in the folder that failed nor the program folder ({starts[:1]})")
        with open(path, "rb") as handle:
            check(handle.read() == before, "the write-protected file is unchanged")
    finally:
        env.project_window.QFileDialog.getSaveFileName = saved_save
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        env.elsewhere_q.answer = False

    # a missing folder: offered too
    pw.project_path = os.path.join(WORK, "missing", "x.optigeos")
    count = len(env.elsewhere_q.calls)
    ok = pw._save_project(quiet=True)
    asked = env.elsewhere_q.calls[count:]
    text = str(asked[0][0][0]) if asked else ""
    check(not ok and len(asked) == 1 and plain(text) and "no longer exists" in text,
          f"a missing folder: plain, Save as… offered ({text[:90]!r})")
    pw.project_path = target

    # Save As: the project's folder and a safe file name (never os.getcwd())
    pw.project["meta"]["name"] = "A/B: C"
    starts.clear()
    env.project_window.QFileDialog.getSaveFileName = staticmethod(lambda *a, **_k: (starts.append(a[2]), ("", ""))[1])
    try:
        pw._save_project_as(quiet=True)
    finally:
        env.project_window.QFileDialog.getSaveFileName = saved_save
    start = starts[0] if starts else ""
    check(os.path.normcase(start) == os.path.normcase(os.path.join(os.path.dirname(target), "A_B_ C.optigeos")),
          f"Save As starts in the project's folder with a safe name ({start})")


# ---------------------------------------------------------------- enter_key
def part_enter_key(env):
    print("\nenter_key (V-15)")
    from PySide6.QtCore import Qt  # pylint: disable=import-outside-toplevel
    from PySide6.QtTest import QTest  # pylint: disable=import-outside-toplevel
    from PySide6.QtWidgets import QAbstractButton, QLineEdit, QWidget  # pylint: disable=import-outside-toplevel
    from gui.widgets.leave_guard import GuardedForm  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "enter.optigeos")
    env.open(path)
    pw = env.pw
    env.shell.activateWindow()
    results = []
    for index, panel in pw._active_arrays():
        panel.open_dashboard()
        settle(0.3)
        dash = pw._dashboards[index]
        for name in FORM_OPENERS:
            if name == "open_simparams_dialog" and dash._optimization_only():
                continue
            if name == "open_optimization_dialog" and not (dash.array_states.get("options") or {}).get("optimierung"):
                continue
            before = set(pw._open)
            getattr(dash, name)()
            settle(0.4)
            pages = [p for p in pw._open if p not in before]
            if not pages:
                continue
            page = pages[0]
            edits = [e for e in page.findChildren(QLineEdit)
                     if e.isVisibleTo(page) and e.isEnabled() and not e.isReadOnly()]
            if not isinstance(page, GuardedForm):
                results.append((index, type(page).__name__, "not a form page"))
                page.reject()
                settle(0.2)
                continue
            # a page without a line edit (the demand table, the photos): its first input
            # that takes the focus, else the page itself
            others = [w for w in page.findChildren(QWidget)
                      if w.isVisibleTo(page) and w.isEnabled() and w.focusPolicy() & Qt.FocusPolicy.TabFocus
                      and not isinstance(w, QAbstractButton)]
            edit = edits[0] if edits else (others[0] if others else page)
            edit.setFocus()
            settle(0.05)
            fingerprint = pw._fingerprint()
            QTest.keyClick(edit, Qt.Key.Key_Return)
            settle(0.2)
            kept = page in pw._open and pw.pages.currentWidget() is page
            focus = env.shell.focusWidget()  # the window's focus (also while it is inactive)
            moved = focus is not None and focus is not edit and page.isAncestorOf(focus)
            same = pw._fingerprint() == fingerprint
            # a line edit: the focus moves on; a table / list keeps Enter for itself
            name = f"{type(page).__name__} ({type(edit).__name__})"
            results.append((index, name, kept and same and (moved or not edits)))
            QTest.keyClick(focus if moved else edit, Qt.Key.Key_Escape)
            settle(0.3)
            if page in pw._open:  # a form that counts the focus move as a change asks
                page.leave_without_asking()
                settle(0.2)
        pw.show_overview()
        settle(0.2)
    good = [r for r in results if r[2] is True]
    bad = [r for r in results if r[2] is not True]
    print(f"      pages: {[r[:2] for r in results]}")
    check(len(good) >= 12 and not bad,
          f"Return in the first line edit: page kept, nothing saved, focus moved ({len(good)} pages; {bad})")

    # the V-15 repro: a changed T0, Return
    pw.array1.open_dashboard()
    settle(0.3)
    dash = pw._dashboards[1]
    dash.open_subsurface_dialog()
    settle(0.4)
    form = dash.subsurface_dialog
    t0_before = ((pw.project.get("site") or {}).get("subsurface") or {}).get("t0")
    form.inp_t0.setFocus()
    form.inp_t0.setText("11.75")
    QTest.keyClick(form.inp_t0, Qt.Key.Key_Return)
    settle(0.3)
    t0_after = ((pw.project.get("site") or {}).get("subsurface") or {}).get("t0")
    check(form in pw._open and pw.pages.currentWidget() is form and form.form_dirty() and t0_after == t0_before,
          f"Subsurface, Return in a changed T0: the form stays with its change, T0 not stored ({t0_after})")
    form.leave_without_asking()
    settle(0.3)
    dash.open_ews_dialog()
    settle(0.4)
    bhe = dash.ews_dialog
    _label, edit = next(iter(bhe.inputs_grout.items()))
    edit.setFocus()
    edit.setText("1.7")
    QTest.keyClick(edit, Qt.Key.Key_Return)
    settle(0.3)
    check(bhe in pw._open and pw.pages.currentWidget() is bhe and bhe.form_dirty(),
          "BHE, Return in a grout field: the form stays with its change")
    bhe.leave_without_asking()
    settle(0.3)
    # Esc on a clean form closes it
    dash.open_subsurface_dialog()
    settle(0.4)
    form = dash.subsurface_dialog
    form.inp_t0.setFocus()
    count = len(env.unsaved_q.calls)
    QTest.keyClick(form.inp_t0, Qt.Key.Key_Escape)
    settle(0.3)
    check(form not in pw._open and len(env.unsaved_q.calls) == count, "Esc on a clean form: closed without a question")
    pw.show_overview()
    settle(0.2)


# ---------------------------------------------------------------- caption
def part_caption(env):
    print("\ncaption (PE-20a, V-19, blocked start)")
    from PySide6.QtWidgets import QMessageBox  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "caption.optigeos")
    env.open(path)
    pw = env.pw
    p1, p2, p3 = pw.array1, pw.array2, pw.array3

    def caption():
        return pw.btn_calc.subtitle_label.text()

    seen = {}
    seen["joint opt"] = caption()  # the example: 1 Optimization, 2 Simulation
    p1.chk_sim.setChecked(True)  # unticks Optimization
    seen["joint sim"] = caption()
    p2.chk_aktiv.setChecked(False)
    seen["sim"] = caption()
    p1.chk_opt.setChecked(True)
    seen["opt"] = caption()
    # decision 8: an active system is always calculated; "Nothing selected" without one
    p1.chk_aktiv.setChecked(False)
    seen["none"] = caption()
    tip = pw.btn_calc.toolTip()
    expected = {
        "joint opt": "Start joint optimization",
        "joint sim": "Start joint simulation",
        "sim": "Start simulation",
        "opt": "Start optimization",
        "none": "Nothing selected",
    }
    check(seen == expected, f"the five captions: {seen}")
    check(tip == "Tick Active for at least one BHE system.", f"nothing selected: its tip ({tip!r})")
    check(pw.btn_sum.title_label.text() == "Summary", f"the inputs check is 'Summary' ({pw.btn_sum.title_label.text()!r})")

    # a blocked start: system 3 without inputs
    p1.chk_aktiv.setChecked(True)
    p1.chk_opt.setChecked(True)
    p3.chk_aktiv.setChecked(True)
    p3.chk_sim.setChecked(True)
    settle(0.2)
    blocked = pw.btn_calc.property("blocked")
    check(blocked == "true" and pw.btn_calc.isEnabled(), f"blocked: it looks disabled but stays clickable ({blocked})")
    boxes = []
    saved_exec = QMessageBox.exec
    opened = []
    pw._open_summary = lambda: opened.append(True)

    def fake_exec(box):
        boxes.append((box.text(), box.informativeText(), [b.text() for b in box.buttons()]))
        if len(boxes) == 2:
            next(b for b in box.buttons() if b.text() == "Open summary").click()
        return 0

    QMessageBox.exec = fake_exec
    try:
        pw.btn_calc.click()
        settle(0.1)
        pw.btn_calc.click()
        settle(0.1)
    finally:
        QMessageBox.exec = saved_exec
        del pw._open_summary
    text, info = (boxes[0][0], boxes[0][1]) if boxes else ("", "")
    check(len(boxes) == 2 and text == "The calculation cannot start yet: the Summary shows which "
          "inputs to correct." and not info and "Open summary" in boxes[0][2],
          f"batch P3: a click lists no reasons, one sentence points to the Summary ({text!r})")
    check(opened == [True], "Open summary opens the summary")
    p3.chk_aktiv.setChecked(False)
    settle(0.2)
    check(pw.btn_calc.property("blocked") == "false", "unblocked again without system 3")
    # batch P3: another set of active systems makes the results outdated
    from gui.core import run_cache  # pylint: disable=import-outside-toplevel

    p2.chk_aktiv.setChecked(True)
    run = run_cache.new_run("simulation", inputs=pw.run_inputs())
    p2.chk_opt.setChecked(not p2.chk_opt.isChecked())  # another tick of an active system: not outdated
    same = not pw.inputs_changed(run)
    p3.chk_aktiv.setChecked(True)
    outdated = pw.inputs_changed(run)
    p3.chk_aktiv.setChecked(False)
    check(same and outdated and not pw.inputs_changed(run),
          "results outdated while the set of active systems differs from the run's")

    # batch P3, S056 / S058: the summary names BHEs of two systems that overlap (and blocks);
    # no yellow note on the flow per borehole next to the red flow limit
    from gui.core.project_summary import build_plant_summary  # pylint: disable=import-outside-toplevel

    p1.chk_sim.setChecked(True)  # a simulation keeps every table position
    p2.chk_sim.setChecked(True)
    saved = copy.deepcopy(p2.array_states)
    first = p1.array_states["config"]["table_data"][0]
    p2.array_states["config"]["table_data"][0] = ["BHE-1", first[1], first[2]]
    thermo = p2.array_states["ews"].setdefault("thermo", {})
    thermo.update({"flow_option": "pro_sonde", "volumenstrom": "25"})
    pw._sync_action_buttons()
    plant2 = next(p for p in pw._summary_plants() if p["index"] == 2)
    sections = {s.number: s for s in build_plant_summary(plant2).sections}
    overlap = next((r for r in sections[3].rows if r.label == "Overlapping BHEs"), None)
    check(overlap is not None and "overlap" in overlap.issue and "BHE system 1: BHE-1" in overlap.issue
          and pw.btn_calc.property("blocked") == "true",
          f"S056: the summary names the overlap with system 1 and blocks ({overlap and overlap.issue[:90]!r})")
    flow = next((r for r in sections[2].rows if r.label == "Flow rate"), None)
    noted = [r.label for r in sections[2].rows if r.label == "Volume flow per borehole"]
    check(flow is not None and flow.issue and not noted,
          f"S058: the red flow limit only ({flow and flow.issue!r}, notes {noted})")
    p2.array_states.clear()
    p2.array_states.update(saved)
    pw._sync_action_buttons()


# ---------------------------------------------------------------- v11
def part_v11(env):
    print("\nv11 (V-11)")
    import numpy as np  # pylint: disable=import-outside-toplevel
    from gui.core import gui_adapter, run_cache  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "v11.optigeos")
    env.open(path)
    pw = env.pw

    def count(index=1):
        _location, plants, _legend, _pin = pw._map_content()
        return {p[0]: len(p[5]) for p in plants}.get(index)

    configured = count()
    inputs = pw.run_inputs()
    key = run_cache.inputs_key(inputs)
    run = run_cache.new_run("optimization", "JOB-V11", inputs, key=key)
    opt = SimpleNamespace(optimal_positions=np.array([[0.0, 0.0], [6, 0], [12, 0], [18, 0], [24, 0]]),
                          metadata={"georef": None}, success=True)
    saved_lonlat = gui_adapter.result_lonlat
    gui_adapter.result_lonlat = lambda result, xy=None: np.asarray(xy, float) / 1e5 + np.array([11.668, 48.262])
    try:
        run.update(opt=opt, array_index=1, array_name="BHE system 1",
                   array_states=copy.deepcopy(pw.array1.array_states))
        pw._last_result = run
        after_run = count()
        demand = pw.array1.array_states.get("demand") or {}
        pw.array1.array_states["demand"] = {**demand, "v11_check": 1}
        after_demand = count()
        cfg = pw.array1.array_states.get("config") or {}
        rows = list(cfg.get("table_data") or [])
        cfg["table_data"] = rows[:2]
        pw.show_overview()
        settle(0.2)
        after_config = count()
        run["inputs"] = None  # an older run: its inputs are not known
        old_run = count()
    finally:
        gui_adapter.result_lonlat = saved_lonlat
    print(f"      configured {configured}, run {after_run}, demand changed {after_demand}, "
          f"table changed {after_config}, inputs unknown {old_run}")
    check(after_run == 5 and after_demand == 5, "the run's layout (5) while the configuration is unchanged")
    check(after_config == 2, f"after the table changed: the 2 configured rows ({after_config})")
    check(old_run == 5, "a run whose inputs are not known: its layout as before")
    cfg["table_data"] = rows
    pw.array1.array_states["demand"] = demand
    pw._last_result = run_cache.empty()


# ---------------------------------------------------------------- names
def part_names(env):
    print("\nnames (V-18)")
    from backend.i18n import in_english  # pylint: disable=import-outside-toplevel
    from gui.core import project as project_mod, run_cache, system_names  # pylint: disable=import-outside-toplevel

    data = {}
    check(system_names.display_name(data, 1) == system_names.default_name(1) == "BHE system 1"
          and system_names.PROJECT_KEY not in data, "no key: the default name")
    changed = system_names.set_name(data, 2, "  Haus A \n")
    check(changed and data == {"system_names": {"2": "Haus A"}} and system_names.display_name(data, 2) == "Haus A",
          f"set_name: stripped and stored sparsely ({data})")
    system_names.set_name(data, 3, "x" * 50)
    check(len(system_names.display_name(data, 3)) == system_names.MAX_LENGTH == 40, "at most 40 characters")
    check(system_names.names(data) == {1: "BHE system 1", 2: "Haus A", 3: "x" * 40}, "names()")
    system_names.set_name(data, 2, "")
    system_names.set_name(data, 3, "   ")
    check(system_names.PROJECT_KEY not in data and system_names.display_name(data, 2) == "BHE system 2",
          "an empty name resets it (the key goes with the last name)")

    path = copy_of(EXAMPLE, "names.optigeos")
    env.open(path)
    pw = env.pw
    key_before = run_cache.inputs_key(pw.run_inputs())
    system_names.set_name(pw.project, 1, "Haus A")
    pw.refresh_system_names()
    check(pw.array1.name_lbl.text() == "Haus A" and pw._plant_label(1) == "Haus A"
          and pw.rows[0].lbl.text() == "Haus A", "the panel and the timeline show the own name")
    check(in_english(pw._system_name(1)) == "BHE system 1", "the calculation's name stays 'BHE system 1'")
    check(run_cache.inputs_key(pw.run_inputs()) == key_before, "no calculation input: the inputs key is unchanged")
    names_in_summary = [p["name"] for p in pw._summary_plants()]
    check("Haus A" in names_in_summary, f"the summary names it ({names_in_summary})")
    version = project_mod.save_version(pw.project, name="names check")
    check(system_names.PROJECT_KEY not in (version.get("snapshot") or {}), "a scenario does not store the names")
    pw.project["versions"].remove(version)
    check(pw.project_changed(), "a new name: the project changed")
    pw._save_project(quiet=True)
    with open(path, encoding="utf-8") as handle:
        stored = json.load(handle)
    check(stored.get("system_names") == {"1": "Haus A"}, f"the file keeps it ({stored.get('system_names')})")
    reopened = project_mod.load_project(path)
    check(system_names.display_name(reopened, 1) == "Haus A", "loaded again: the own name")


# ---------------------------------------------------------------- U16 helpers
class BoxAnswer:
    """Patches ``QMessageBox.exec`` while active: records every box and clicks the button
    with the text ``button`` (None: none, as Esc)."""

    def __init__(self, button):
        from PySide6.QtWidgets import QMessageBox  # pylint: disable=import-outside-toplevel

        self.cls, self.button = QMessageBox, button
        self.boxes = []
        self._saved = None

    def __enter__(self):
        self._saved = self.cls.exec

        def fake(box):
            self.boxes.append(
                {
                    "title": box.windowTitle(),
                    "text": box.text(),
                    "info": box.informativeText(),
                    "buttons": [b.text() for b in box.buttons()],
                }
            )
            for button in box.buttons():
                if button.text() == self.button:
                    button.click()
                    break
            return 0

        self.cls.exec = fake
        return self

    def __exit__(self, *_exc):
        self.cls.exec = self._saved


class FakeStart:
    """While active, the calculations the project window starts are recorded, not run: a
    simulation's ``submit_simulation`` (its configuration and job name) and a live
    optimization page (its arguments, ``extra_notes`` among them)."""

    def __init__(self, env):
        self.env, self.pw = env, env.pw
        self.sims, self.opts = [], []
        self._dialog = None

    def __enter__(self):
        pw, module = self.pw, self.env.project_window

        def submit(cfg, name=None, log=None, **_kwargs):
            del log
            self.sims.append({"cfg": cfg, "name": name})
            return f"JOB-FAKE-{len(self.sims)}"

        def dialog(*args, extra_notes=None, **kwargs):
            self.opts.append({"args": args, "kwargs": kwargs, "extra_notes": extra_notes})
            return None

        pw.bridge.submit_simulation = submit
        self._dialog = module.OptimizationDialog
        module.OptimizationDialog = dialog
        pw._open_live_optimization = lambda _page: None
        return self

    def __exit__(self, *_exc):
        pw = self.pw
        del pw.bridge.submit_simulation
        self.env.project_window.OptimizationDialog = self._dialog
        del pw._open_live_optimization
        pw._close_progress()
        pw._active_job_id = None
        settle(0.1)

    @staticmethod
    def notes(cfg):
        return [str(n) for n in ((getattr(cfg, "metadata", None) or {}).get("notes") or [])]


def states_without_options(states):
    return json.dumps({k: v for k, v in states.items() if k != "options"}, sort_keys=True, default=str)


# ---------------------------------------------------------------- duplicate
def part_duplicate(env):
    print("\nduplicate (V-14: removed in batch P3)")
    path = copy_of(EXAMPLE, "duplicate.optigeos")
    env.open(path)
    pw = env.pw
    texts = [action.text() for action in pw.array1._more_menu.actions()]
    check(texts == ["Rename…"] and not hasattr(pw, "duplicate_system"),
          f"the system's menu holds only Rename… ({texts}), no Duplicate")


# ---------------------------------------------------------------- rename
def part_rename(env):
    print("\nrename (V-18)")
    from PySide6.QtCore import Qt  # pylint: disable=import-outside-toplevel
    from PySide6.QtTest import QTest  # pylint: disable=import-outside-toplevel
    from backend.i18n import in_english  # pylint: disable=import-outside-toplevel
    from gui.core import system_names  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "rename.optigeos")
    env.open(path)
    pw = env.pw
    p1, p2 = pw.array1, pw.array2
    dialog = env.project_window.QInputDialog
    saved = dialog.getText
    answers, asked = [], []

    def fake(*args, **kwargs):
        asked.append((args[1:], kwargs))
        return answers.pop(0)

    dialog.getText = staticmethod(fake)
    try:
        answers.append(("Haus Nord", True))
        p1.act_rename.trigger()
        settle(0.2)
        check(asked and asked[0][1].get("text") == "BHE system 1" and "BHE system 1" in asked[0][0][1],
              f"Rename… asks with the current name ({asked[0][0][1] if asked else None!r})")
        check(p1.name_lbl.text() == "Haus Nord" and pw.rows[0].lbl.text() == "Haus Nord"
              and system_names.stored_name(pw.project, 1) == "Haus Nord",
              "the panel and the timeline show 'Haus Nord'")
        p1.open_dashboard()
        settle(0.3)
        dash = pw._dashboards[1]
        check(dash._title_lbl.text() == "Haus Nord", f"the system page's title ({dash._title_lbl.text()!r})")
        answers.append(("Haus Nord 2", True))
        pw.rename_system(1)
        settle(0.1)
        check(dash._title_lbl.text() == "Haus Nord 2" and dash.array_name == "Haus Nord 2",
              "an open system page follows a new name")
        pw.show_overview()
        settle(0.2)
        answers.append(("Haus Süd", True))
        QTest.mouseDClick(p2.name_lbl, Qt.MouseButton.LeftButton)
        settle(0.2)
        check(p2.name_lbl.text() == "Haus Süd", f"a double-click on the name renames it ({p2.name_lbl.text()!r})")
        _location, plants, _legend, _pin = pw._map_content()
        check({p[0]: p[1] for p in plants} == {1: "Haus Nord 2", 2: "Haus Süd"}, "the map names them")
        check(pw.project_changed(), "the project changed")
        # the calculation's job keeps "BHE system 1"
        p1.chk_sim.setChecked(True)
        p2.chk_aktiv.setChecked(False)
        settle(0.2)
        with FakeStart(env) as started, BoxAnswer("Calculate"):
            pw._start_calculation()
            settle(0.2)
        name = started.sims[0]["name"] if started.sims else None
        check(name is not None and in_english(name) == "BHE system 1",
              f"the simulation's job name stays 'BHE system 1' ({name!r})")
        # Cancel keeps it, an empty name gives the default back
        answers.append(("ignored", False))
        check(pw.rename_system(1) is False and p1.name_lbl.text() == "Haus Nord 2", "Cancel keeps the name")
        answers.append(("  ", True))
        pw.rename_system(1)
        check(p1.name_lbl.text() == "BHE system 1" and system_names.stored_name(pw.project, 1) is None,
              "an empty name gives the default name back")
        answers.append(("BHE system 1", True))
        pw.rename_system(1)
        check(system_names.stored_name(pw.project, 1) is None,
              "the default name typed: stays the default (no own name stored)")
    finally:
        dialog.getText = saved


# ---------------------------------------------------------------- dmin_confirm
def part_dmin_confirm(env):
    print("\ndmin_confirm (ROB-06)")
    from gui.core import gui_adapter, input_rules, settings  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "dmin.optigeos")
    env.open(path)
    pw = env.pw
    p1, p2 = pw.array1, pw.array2
    p1.chk_sim.setChecked(True)
    p2.chk_aktiv.setChecked(False)
    rows = pw.array1.array_states["config"]["table_data"]
    original = copy.deepcopy(rows)
    lat = float(rows[0][1])
    rows[1][1] = f"{lat + 3.2 / 111_195.0:.9f}"
    rows[1][2] = rows[0][2]
    d_min, pairs = input_rules.close_pairs(pw.array1.array_states, "sim")
    print(f"      d_min {d_min} m, pairs {pairs[:3]}")
    check(d_min == 5.0 and len(pairs) == 1 and abs(pairs[0][2] - 3.2) < 0.02,
          "BHE-1 and BHE-2 3.2 m apart, d_min 5 m")
    apart = f"{pairs[0][2]:.2f}" if pairs else "?"
    expected = f"BHE system 1: 1 pair of boreholes is closer than the BHE distance d_min (5 m), {apart} m apart."
    try:
        settings.save({"close_bhe_policy": "confirm"})
        pw._sync_action_buttons()
        with FakeStart(env) as started, BoxAnswer("Cancel") as answer:
            pw._start_calculation()
        box = answer.boxes[0] if answer.boxes else {}
        print(f"      question: {box.get('text')!r}")
        check(len(answer.boxes) == 1 and box.get("title") == "BHE distance" and expected in box.get("text", "")
              and box.get("text", "").endswith("Calculate anyway?") and box.get("buttons") == ["Calculate", "Cancel"],
              "'confirm': one question naming the pair, Calculate / Cancel")
        check(not started.sims, "Cancel: nothing starts")
        with FakeStart(env) as started, BoxAnswer("Calculate") as answer:
            pw._start_calculation()
        notes = FakeStart.notes(started.sims[0]["cfg"]) if started.sims else []
        check(len(answer.boxes) == 1 and len(started.sims) == 1 and expected in notes,
              "Calculate: the simulation starts with the line as a set-up note")
        # batch P3: no user setting; stored "warn" / "block" are ignored ("confirm" always)
        for stored in ("warn", "block"):
            settings.save({"close_bhe_policy": stored})
            pw._sync_action_buttons()
            with FakeStart(env) as started, BoxAnswer("Cancel") as answer:
                pw._start_calculation()
            check(len(answer.boxes) == 1 and not started.sims
                  and answer.boxes[0].get("text", "").endswith("Calculate anyway?"),
                  f"stored {stored!r} ignored: the 'confirm' question")
        # an optimization (system design: only the pilot BHEs keep their positions) asks
        # about pilot pairs only: none here
        settings.save({"close_bhe_policy": "confirm"})
        p1.chk_opt.setChecked(True)
        pw._sync_action_buttons()
        design = not gui_adapter.is_length_goal(pw.array1.array_states.get("optimization"))
        with FakeStart(env) as started, BoxAnswer("Cancel") as answer:
            pw._start_calculation()
        check(design and not answer.boxes and len(started.opts) == 1,
              "a system design without pilot BHEs: no question (the optimizer places the BHEs)")
    finally:
        settings.save({"close_bhe_policy": "confirm"})
        rows[:] = original


# ---------------------------------------------------------------- active_mode
def ticks(panel):
    """``(Active, Simulation, Optimization)`` of a system card."""
    return (panel.chk_aktiv.isChecked(), panel.chk_sim.isChecked(), panel.chk_opt.isChecked())


def stored_ticks(panel):
    """``(aktiv, simulation, optimierung)`` of the system's stored options."""
    options = panel.array_states.get("options") or {}
    return (options.get("aktiv"), options.get("simulation"), options.get("optimierung"))


def quiet_ticks(panel, active, sim, opt):
    """Ticks set without the card's own rules (an active system without a choice, as a
    stored project or code without the card can have it), then stored."""
    for box, value in ((panel.chk_aktiv, active), (panel.chk_sim, sim), (panel.chk_opt, opt)):
        box.blockSignals(True)
        box.setChecked(value)
        box.blockSignals(False)
    panel._persist_options()


def stored_example(name, without_choice):
    """A copy of the example whose systems ``without_choice`` are stored active with
    neither Simulation nor Optimization ticked."""
    with open(EXAMPLE, encoding="utf-8-sig") as handle:
        data = json.load(handle)
    for key in without_choice:
        data["arrays"][key]["options"] = {"aktiv": True, "simulation": False, "optimierung": False}
    path = os.path.join(WORK, name)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    return path


def opt_roles(started):
    """``{system: role}`` of the joint optimization the fake start recorded."""
    plants = (started.opts[0]["kwargs"].get("plants") if started.opts else None) or []
    return {p["index"]: p["role"] for p in plants}


def part_active_mode(env):
    print("\nactive_mode (decision 8, B-04b)")
    import importlib  # pylint: disable=import-outside-toplevel
    import inspect  # pylint: disable=import-outside-toplevel
    from backend.i18n import in_english  # pylint: disable=import-outside-toplevel
    from gui.core.project_summary import build_plant_summary  # pylint: disable=import-outside-toplevel

    path = copy_of(EXAMPLE, "active_mode.optigeos")
    env.open(path)
    pw = env.pw
    p1, p2, p3 = pw.array1, pw.array2, pw.array3
    tip = p1.chk_aktiv.toolTip()
    check(tip == "The system belongs to the project and is part of every calculation: simulated with its "
          "inputs, or optimized when Optimization is ticked. Untick Active to leave it out.",
          f"the Active tool tip ({tip!r})")

    # the card: while Active is ticked, Simulation / Optimization are a required choice
    p2.chk_sim.click()  # the example: system 2 active with Simulation; a click to untick it
    check(ticks(p2) == stored_ticks(p2) == (True, True, False),
          f"the only choice cannot be unticked: Simulation stays ({ticks(p2)})")
    p2.chk_opt.click()
    check(ticks(p2) == stored_ticks(p2) == (True, False, True), f"Optimization unticks Simulation ({ticks(p2)})")
    p2.chk_opt.click()
    check(ticks(p2) == stored_ticks(p2) == (True, True, False),
          f"unticking Optimization ticks Simulation ({ticks(p2)})")
    p2.chk_opt.click()
    p2.chk_aktiv.click()
    check(ticks(p2) == stored_ticks(p2) == (False, False, True) and not p2.chk_opt.isEnabled(),
          f"Active unticked: the choice is kept, greyed ({ticks(p2)})")
    p2.chk_aktiv.click()
    check(ticks(p2) == (True, False, True), f"Active again: Optimization as before ({ticks(p2)})")
    check(ticks(p3) == (False, False, False), f"system 3 of the example: nothing ticked ({ticks(p3)})")
    p3.chk_aktiv.click()
    check(ticks(p3) == stored_ticks(p3) == (True, True, False), f"ticking Active ticks Simulation ({ticks(p3)})")
    p3.chk_aktiv.click()
    check(ticks(p3) == stored_ticks(p3) == (False, True, False),
          f"Active unticked: Simulation kept, greyed ({ticks(p3)})")
    settle(0.2)

    # a stored project: system 1 Optimization, system 2 active without a choice
    env.open(stored_example("without_choice.optigeos", ["2"]))
    pw = env.pw
    p1, p2, p3 = pw.array1, pw.array2, pw.array3
    status = pw.statusBar().currentMessage()
    check(ticks(p2) == stored_ticks(p2) == (True, True, False), f"loaded with Simulation ticked ({ticks(p2)})")
    check(status == "BHE system 2 is active and is now simulated in every calculation of the project "
          "(Simulation ticked).", f"one status message names it ({status!r})")
    check(not pw.project_changed(), "the project counts as unchanged (the same meaning)")
    with FakeStart(env) as started, BoxAnswer("Calculate"):
        pw._start_calculation()
    roles = opt_roles(started)
    extra = [str(n) for n in (started.opts[0]["extra_notes"] or [])] if started.opts else []
    check(len(started.opts) == 1 and not started.sims and roles == {1: "opt", 2: "sim"}
          and not any("neither" in n for n in extra),
          f"one joint optimization: system 2 is a simulated neighbour ({roles})")
    # "Re-optimize fully" runs the systems of a run again: only while they are the active ones
    joint = pw._run_systems_refusal({"plants": {1: {}, 2: {}}})
    alone = pw._run_systems_refusal({"array_index": 1, "plants": {1: {}}})
    check(joint == "" and alone == "BHE system 2 is active but not part of this run: start a new calculation.",
          f"Re-optimize fully: refused for a run without system 2 ({alone!r})")

    # an active system without a choice in code without the card (ticks set directly)
    quiet_ticks(p2, True, False, False)
    kinds = pw._runnable_kinds()
    caption = pw.btn_calc.subtitle_label.text()
    check(p2.run_mode() == "sim" and kinds == [(1, "optimization"), (2, "simulation")]
          and caption == "Start joint optimization",
          f"the Calculation card counts it as simulated ({kinds}, {caption!r})")
    with FakeStart(env) as started, BoxAnswer("Calculate"):
        pw._start_calculation()
    roles = opt_roles(started)
    check(roles == {1: "opt", 2: "sim"}, f"the run takes it as a simulated neighbour ({roles})")
    plant_2 = next(p for p in pw._summary_plants() if p["index"] == 2)
    mode = build_plant_summary(plant_2).mode
    check(mode == "Simulation", f"the summary shows it as 'Simulation' ({mode!r})")
    sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
    run_checks = importlib.import_module("run_checks")
    project = copy.deepcopy(pw._collect_project())
    rc_roles = {p["index"]: p["role"] for p in run_checks._run_plants(project)}
    check(rc_roles == {1: "opt", 2: "sim"}, f"the stage checks' _run_plants agrees ({rc_roles})")
    # system 1 simulated: a joint simulation of both
    p1.chk_sim.click()
    quiet_ticks(p2, True, False, False)
    with FakeStart(env) as started, BoxAnswer("Calculate"):
        pw._start_calculation()
    cfg = started.sims[0]["cfg"] if started.sims else None
    systems = [(s.index, s.role) for s in getattr(cfg, "systems", [])]
    check(len(started.sims) == 1 and systems == [(1, "sim"), (2, "sim")],
          f"system 1 Simulation: one joint simulation of both ({systems})")
    # alone: system 2 is simulated (no "Neither Simulation nor Optimization" box any more)
    p1.chk_aktiv.click()
    quiet_ticks(p2, True, False, False)
    infos = len(env.infos)
    with FakeStart(env) as started, BoxAnswer("Calculate"):
        pw._start_calculation()
    name = started.sims[0]["name"] if started.sims else None
    check(len(started.sims) == 1 and name is not None and in_english(name) == "BHE system 2"
          and len(env.infos) == infos,
          f"alone: a simulation of system 2 starts ({name!r})")

    # two systems stored without a choice: one message names both
    env.open(stored_example("without_choice_2.optigeos", ["2", "3"]))
    status = env.pw.statusBar().currentMessage()
    check(status == "BHE system 2, BHE system 3 are active and are now simulated in every calculation of "
          "the project (Simulation ticked).", f"two systems: one message ({status!r})")
    accepted = "extra_notes" in inspect.signature(env.project_window.OptimizationDialog).parameters
    check(accepted, "the live optimization page takes extra_notes (U13: the d_min notes)")


# ---------------------------------------------------------------- overview_map
def part_overview_map(env):
    print("\noverview_map (batch P3: OpenStreetMap only, no own map layers)")
    path = copy_of(EXAMPLE, "map.optigeos")
    env.open(path)
    pw = env.pw
    settle(0.5)
    pw.load_map()

    def html():
        with open(pw.current_map_path, encoding="utf-8") as handle:
            return handle.read()

    first = pw.current_map_path
    page = html() if first else ""
    check("tile.openstreetmap.org" in page and "L.control.layers" not in page,
          "the project map: OpenStreetMap, no layers control")
    pw.load_map()
    check(pw.current_map_path == first, "unchanged: not drawn again")


# ---------------------------------------------------------------- main
def patch_bridge():
    """The compute bridge of every project window writes into a temporary run folder."""
    import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel
    from gui.core.compute_bridge import ComputeBridge  # pylint: disable=import-outside-toplevel

    project_window.ComputeBridge = functools.partial(ComputeBridge, run_dir=os.path.join(TMP, "runs"))


def start_app():
    """The app as ``main`` builds it (English, 100 %), the app window shown."""
    from PySide6 import QtWebEngineWidgets  # noqa: F401  pylint: disable=import-outside-toplevel,unused-import
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance() or QApplication(sys.argv[:1])
    from database import initialize  # pylint: disable=import-outside-toplevel
    from gui.core import settings  # pylint: disable=import-outside-toplevel
    from gui.core.i18n import apply_language  # pylint: disable=import-outside-toplevel
    from gui.style import force_light_palette, load_style  # pylint: disable=import-outside-toplevel

    initialize()
    settings.load()
    settings.save({"language": "en"})
    apply_language("en")
    app.setStyle("Fusion")
    force_light_palette(app)
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))
    patch_bridge()
    from gui.windows.app_shell import AppShell  # pylint: disable=import-outside-toplevel

    shell = AppShell()
    shell.resize(1366, 800)
    shell.show()
    settle(0.5)
    shell.wait_for_prewarm()
    return app, shell


def chosen_parts():
    if "--part" not in sys.argv:
        return list(PARTS)
    names = [PART_ALIASES.get(n, n) for n in sys.argv[sys.argv.index("--part") + 1].split(",")]
    unknown = [n for n in names if n not in PARTS]
    if unknown:
        raise SystemExit(f"unknown part(s): {unknown}; choose from {PARTS}")
    return [n for n in PARTS if n in names]


def main():
    parts = chosen_parts()
    timings = {}
    shell = None
    try:
        app, shell = start_app()
        env = Env(app, shell)
        runs = {
            "reopen": part_reopen,
            "ctrl_s": part_ctrl_s,
            "badge": part_badge,
            "new_project": part_new_project,
            "broken_file": part_broken_file,
            "save_error": part_save_error,
            "enter_key": part_enter_key,
            "caption": part_caption,
            "v11": part_v11,
            "names": part_names,
            "duplicate": part_duplicate,
            "rename": part_rename,
            "dmin_confirm": part_dmin_confirm,
            "active_mode": part_active_mode,
            "overview_map": part_overview_map,
        }
        for name in parts:
            started = time.perf_counter()
            try:
                runs[name](env)
            except Exception as exc:  # pylint: disable=broad-exception-caught  # the next part runs
                import traceback  # pylint: disable=import-outside-toplevel

                traceback.print_exc()
                check(False, f"{name}: raised {type(exc).__name__}: {exc}")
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
