# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the UI foundations of batch T3 (about 10 s).

    python -B test/checks/ui_base_check.py [--part guard,boxes,wrap,textsize,popup,canvas]

1. ``guard``: :class:`gui.widgets.leave_guard.GuardedForm` on a toy form (the question
   ``leave_guard.ask_unsaved`` replaced): a form without changes closes on Esc,
   ``reject()``, ``close()`` and its Back button without a question; with a change each of
   them asks (once) and Cancel keeps it open; Discard closes it with ``discarded``; Save
   calls ``save_and_close`` and closes when it accepts, stays open when the input is
   invalid; ``accept()`` and ``leave_without_asking()`` never ask; a second close while
   the question is open is ignored; the same for a form shown as a page (``Qt.Widget``)
   and for a form class with its own ``done``; NaN in a state counts as unchanged; the
   question names the page title.
2. ``boxes``: the three real questions (a timer answers them): titles, texts, buttons,
   default and Esc buttons and the answers; no box when nothing is lost; every
   ``translate`` call of ``leave_guard.py`` is one line in the context "LeaveGuard" and the
   sources are exactly the texts of the design table.
3. ``wrap``: ``wrap_check`` / ``wrap_check_row``: a click on the text toggles the box (and
   its signal), not when disabled; the text is greyed and hidden with the box; ``bind``
   properties move to the text and follow a language change; the box keeps its name,
   state and signals, its text is cleared and its accessible name is the text; a box in a
   layout is replaced there by the row; the (i) follows the text; the text has the box's
   font and colour; the row's minimum width is below the one-line width and the text wraps
   in a narrow window.
4. ``textsize``: :func:`gui.style.live.change_text_size` 100 -> 130 on toy widgets (QSS
   files, inline styles, fitted sizes, the Back and Project details buttons, an (i), a
   card dialog, the project header, ``title_label``, the status tile, a wrapped check box):
   every one equals a fresh build at 130 %, the application font equals a fresh start at
   130 %, hooks run windows first and skip deleted widgets, a second call changes nothing
   (False), and back at 100 % everything is as before.
5. ``popup``: ``setup_popup`` centres a 300 × 200 dialog over a 700 × 700 host at (50, 50)
   within 2 px (also after the shown size changed, and a dialog without a size of its own);
   ``popup_scroll`` ends height-for-width; the table pop-out, the library and its form, the
   manual and a card dialog open centred over their host.
6. ``canvas``: ``chart_toolbar.quiet_canvases`` clears the pending draw of every canvas
   below a widget, so deleting the page before the next event-loop turn raises no
   ``RuntimeError`` (without it, it does).

Exit code 1 on a failure.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
if sys.platform == "win32" and os.path.isdir(_FONTS):
    os.environ.setdefault("QT_QPA_FONTDIR", _FONTS)
for _env in ("OPTIGEOS_DATA_DIR", "OPTIGEOS_LOG_DIR"):
    if not os.environ.get(_env):
        os.environ[_env] = tempfile.mkdtemp(prefix="ui_base_check_")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import shiboken6  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer, QTranslator  # noqa: E402
from PySide6.QtGui import QPalette  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QCheckBox,
    QDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import settings  # noqa: E402
from gui.core.i18n import apply_language, bind, retranslate_tree  # noqa: E402
from gui.style import loader  # noqa: E402
from gui.style import (  # noqa: E402
    apply_style,
    fit_height,
    fit_px,
    fit_size,
    fit_width,
    load_style,
    scale_app_font,
    scale_fonts,
    set_scaled_style,
    set_text_size,
)

initialize_database()
settings.load()
APP.setStyle("Fusion")
set_text_size(100)
scale_app_font(APP)
APP.setStyleSheet(load_style("app.qss", "buttons.qss"))
apply_language("en")

from gui.core import chart_toolbar, ui_utils  # noqa: E402
from gui.style import live  # noqa: E402
from gui.widgets import leave_guard  # noqa: E402
from gui.widgets.dialog_card import CardDialog  # noqa: E402
from gui.widgets.info_tip import InfoTip  # noqa: E402
from gui.widgets.leave_guard import CANCEL, DISCARD, SAVE, GuardedForm  # noqa: E402
from gui.widgets.wrap_check import CheckText, wrap_check, wrap_check_row  # noqa: E402

FAILED = []
KEEP = []  # windows stay alive until the end (no garbage collection of a shown window)
PARTS = ("guard", "boxes", "wrap", "textsize", "popup", "canvas")
# errors raised in Python code that Qt called (event filters, timers): printed by PySide
# through sys.excepthook or passed on to processEvents; any of them fails the check
CALLBACK_ERRORS = []


def _record_error(kind, value, trace):
    CALLBACK_ERRORS.append(f"{kind.__name__}: {value}"[:200])
    sys.__excepthook__(kind, value, trace)


sys.excepthook = _record_error


def check(ok, what):
    """Print and count one assertion."""
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return ok


def settle(turns=3):
    """Let posted events and zero timers run (an error of a callback is recorded)."""
    for _ in range(turns):
        try:
            APP.processEvents()
            QCoreApplication.sendPostedEvents(None, 0)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # recorded
            CALLBACK_ERRORS.append(f"{type(exc).__name__}: {exc}"[:200])


# ------------------------------------------------------------------------- 1 guard
class ToyForm(GuardedForm, QDialog):
    """A form page as the forms are built: page title, one field, Back."""

    def __init__(self, parent=None, *, valid=True, title=True):
        super().__init__(parent)
        self.setWindowTitle("OptiGeoS - Toy window")
        layout = QVBoxLayout(self)
        if title:
            heading = QLabel("Toy page")
            heading.setObjectName("pageTitle")
            layout.addWidget(heading)
        self.edit = QLineEdit("1.0")
        layout.addWidget(self.edit)
        self.back = QPushButton("Back")
        self.back.clicked.connect(self.reject)
        layout.addWidget(self.back)
        self.valid = valid
        self.saved = 0
        self.resize(300, 200)

    def collect_state(self):
        """A state with a new NaN object each time (equal by the guard's rule)."""
        return {"value": self.edit.text(), "missing": float("nan"), "list": [1, (2, 3)]}

    def save_and_close(self):
        """Save; accept only valid input."""
        self.saved += 1
        if self.valid:
            self.accept()


class ToyFormOwnDone(ToyForm):
    """A form with a ``done`` of its own (as the configuration page has)."""

    done_calls = 0

    def done(self, result):
        """Count, then the guarded close."""
        self.done_calls += 1
        super().done(result)


class FakeAsk:
    """Stands for ``leave_guard.ask_unsaved``: answers from a list, records the titles."""

    def __init__(self, *answers, during=None):
        self.answers = list(answers)
        self.titles = []
        self.during = during

    def __call__(self, parent, page_title):
        self.titles.append(page_title)
        if self.during is not None:
            self.during(parent)
        return self.answers.pop(0) if self.answers else CANCEL


def _show_form(cls=ToyForm, *, embedded=False, snapshot=True, **kwargs):
    host = None
    if embedded:
        host = QWidget()
        QVBoxLayout(host)
        host.resize(500, 400)
        form = cls(host, **kwargs)
        form.setWindowFlags(Qt.WindowType.Widget)
        host.layout().addWidget(form)
        host.show()
        KEEP.append(host)
    else:
        form = cls(**kwargs)
        KEEP.append(form)
    form.show()
    settle()
    if snapshot:
        form.take_snapshot()
    return form


def _esc(form):
    QTest.keyClick(form.edit, Qt.Key.Key_Escape)
    settle()


def _ways():
    return {
        "Esc": _esc,
        "reject()": lambda form: form.reject(),
        "close()": lambda form: form.close(),
        "Back": lambda form: form.back.click(),
    }


def part_guard():
    """Item 1 of the module text."""
    original = leave_guard.ask_unsaved
    try:
        for embedded in (False, True):
            where = "page" if embedded else "window"
            # not changed: every way closes without a question
            for name, way in _ways().items():
                ask = FakeAsk()
                leave_guard.ask_unsaved = ask
                form = _show_form(embedded=embedded)
                check(not form.form_dirty(), f"guard {where}: a new form is not dirty (NaN equal)")
                way(form)
                settle()
                check(not form.isVisible() and not ask.titles,
                      f"guard {where}: {name} closes an unchanged form without asking")
            # changed + Cancel: every way asks once and the form stays
            for name, way in _ways().items():
                ask = FakeAsk(CANCEL)
                leave_guard.ask_unsaved = ask
                form = _show_form(embedded=embedded)
                form.edit.setText("2.0")
                check(form.form_dirty(), f"guard {where}: an edited form is dirty")
                way(form)
                settle()
                check(form.isVisible() and len(ask.titles) == 1 and not form.discarded,
                      f"guard {where}: {name} asks once, Cancel keeps the form ({ask.titles})")
                check(ask.titles == ["Toy page"], f"guard {where}: the question names the page title")
            # Discard
            ask = FakeAsk(DISCARD)
            leave_guard.ask_unsaved = ask
            form = _show_form(embedded=embedded)
            form.edit.setText("2.0")
            closed = form.close()
            settle()
            check(closed and not form.isVisible() and form.discarded and form.saved == 0
                  and form.result() == QDialog.DialogCode.Rejected.value,
                  f"guard {where}: Discard closes without saving, discarded is set")
            # Save, valid input
            ask = FakeAsk(SAVE)
            leave_guard.ask_unsaved = ask
            form = _show_form(embedded=embedded)
            form.edit.setText("2.0")
            _esc(form)
            check(not form.isVisible() and form.saved == 1 and not form.discarded
                  and form.result() == QDialog.DialogCode.Accepted.value,
                  f"guard {where}: Save calls save_and_close and closes (accepted)")
            # Save, invalid input: stays, confirm_leave says False
            ask = FakeAsk(SAVE)
            leave_guard.ask_unsaved = ask
            form = _show_form(embedded=embedded, valid=False)
            form.edit.setText("2.0")
            left = form.confirm_leave()
            settle()
            check(not left and form.isVisible() and form.saved == 1,
                  f"guard {where}: Save with invalid input keeps the page (confirm_leave False)")
        # accept and leave_without_asking never ask
        ask = FakeAsk(CANCEL)
        leave_guard.ask_unsaved = ask
        form = _show_form()
        form.edit.setText("3.0")
        form.accept()
        settle()
        check(not form.isVisible() and not ask.titles, "guard: accept() closes a changed form without asking")
        form = _show_form()
        form.edit.setText("3.0")
        form.leave_without_asking()
        settle()
        check(not form.isVisible() and not ask.titles, "guard: leave_without_asking() never asks")
        # no snapshot: never dirty
        form = _show_form(snapshot=False)
        form.edit.setText("3.0")
        form.reject()
        settle()
        check(not form.isVisible() and not ask.titles, "guard: without a snapshot a form closes without asking")
        # a second close while the question is open is ignored
        ask = FakeAsk(CANCEL, during=lambda parent: parent.reject())
        leave_guard.ask_unsaved = ask
        form = _show_form()
        form.edit.setText("4.0")
        form.reject()
        settle()
        check(form.isVisible() and len(ask.titles) == 1,
              "guard: a close while the question is open is ignored (no second question)")
        # a class with its own done
        ask = FakeAsk(CANCEL, DISCARD)
        leave_guard.ask_unsaved = ask
        form = _show_form(ToyFormOwnDone)
        form.edit.setText("5.0")
        _esc(form)
        stayed = form.isVisible()
        form.reject()
        settle()
        check(stayed and not form.isVisible() and form.discarded and form.done_calls == 3,
              f"guard: a form with its own done asks too (done calls {form.done_calls})")
        # page title without a pageTitle label: the window title without the app name
        ask = FakeAsk(CANCEL)
        leave_guard.ask_unsaved = ask
        form = _show_form(title=False)
        form.edit.setText("6.0")
        form.reject()
        settle()
        check(ask.titles == ["Toy window"], f"guard: without a page title the window title is named ({ask.titles})")
        form.leave_without_asking()
        # a form that cannot report its state counts as changed
        form = _show_form()
        form.collect_state = lambda: (_ for _ in ()).throw(ValueError("bad input"))
        check(form.form_dirty(), "guard: a form whose state cannot be read counts as changed")
        form.leave_without_asking()
    finally:
        leave_guard.ask_unsaved = original


# ------------------------------------------------------------------------- 2 boxes
# the texts of app_shell §3.1 (one-line translate calls, context LeaveGuard)
LEAVE_TEXTS = {
    "Unsaved changes",
    "“%1” has changes that are not saved.",
    "Save them before the page closes?",
    "Save",
    "Discard",
    "Cancel",
    "Project not saved",
    "The project “%1” has changes that are not saved in its file.",
    "The results of the last calculation are not kept in a scenario: they are lost when the project closes.",
    "Save it before OptiGeoS closes?",
    "Save it before the project closes?",
    "Save it before the other project opens?",
    "Save project",
    "Don't save",
    "Continue without them",
    "Calculation running",
    "An optimization is still running.",
    "A simulation is still running.",
    "The simulation of the optimized layout is still running.",
    "Closing OptiGeoS cancels it and its result is lost.",
    "Closing the project cancels it and its result is lost.",
    "Opening another project cancels it and its result is lost.",
    "Starting the simulation cancels it.",
    "Starting the new optimization cancels it.",
    "Stop calculation",
    "Keep running",
    # batch P1 (a project never saved; ROB-21: the save failed)
    "The project “%1” has not been saved to a file yet.",
    "Save as…",
    # batch P2 (decision 15: the recovery copy offered after a crash; the source as written,
    # with its \n escapes)
    "Restore unsaved changes?",
    "OptiGeoS was not closed normally. A recovery copy of the project “%1” (%2) holds changes "
    "that were not saved.\\n\\nProject file: %3",
    "OptiGeoS was not closed normally. A recovery copy of the project “%1” (%2) holds a "
    "project that was never saved to a file.",
    "Restore opens the copy; save the project to keep the changes. Delete copy removes it. "
    "Later keeps it for the next start.",
    "Restore",
    "Delete copy",
    "Later",
}


def _boxes():
    return [w for w in APP.topLevelWidgets() if isinstance(w, QMessageBox) and w.isVisible()]


def _describe(box):
    return {
        "title": box.windowTitle(),
        "text": box.text(),
        "info": box.informativeText(),
        "buttons": sorted(b.text() for b in box.buttons()),
        "default": box.defaultButton().text() if box.defaultButton() else None,
        "escape": box.escapeButton().text() if box.escapeButton() else None,
    }


def answer_with(act, timeout=4.0):
    """Answer the next message box with ``act(box)``; returns the dict the box is
    described in (``timeout`` set when none appeared: then every box is closed)."""
    seen = {}
    deadline = time.perf_counter() + timeout

    def poll():
        boxes = _boxes()
        if boxes:
            seen.update(_describe(boxes[0]))
            act(boxes[0])
            return
        if time.perf_counter() < deadline:
            QTimer.singleShot(20, poll)
        else:
            seen["timeout"] = True

    QTimer.singleShot(0, poll)
    return seen


def click(text):
    """An answer: click the button with ``text``."""
    def act(box):
        for button in box.buttons():
            if button.text() == text:
                button.click()
                return
        box.done(0)
    return act


def press_esc(box):
    """An answer: Esc."""
    QTest.keyClick(box, Qt.Key.Key_Escape)


def part_boxes():
    """Item 2 of the module text."""
    parent = QWidget()
    parent.resize(400, 300)
    parent.show()
    KEEP.append(parent)
    seen = answer_with(click("Discard"))
    answer = leave_guard.ask_unsaved(parent, "BHE")
    check(answer == DISCARD and seen.get("title") == "Unsaved changes"
          and seen.get("text") == "“BHE” has changes that are not saved."
          and seen.get("info") == "Save them before the page closes?"
          and seen.get("buttons") == ["Cancel", "Discard", "Save"]
          and seen.get("default") == "Save" and seen.get("escape") == "Cancel",
          f"boxes: ask_unsaved texts, buttons, default Save, Esc Cancel, Discard -> discard ({seen})")
    seen = answer_with(press_esc)
    check(leave_guard.ask_unsaved(parent, "BHE") == CANCEL and not seen.get("timeout"),
          "boxes: ask_unsaved Esc -> cancel")
    seen = answer_with(click("Save"))
    check(leave_guard.ask_unsaved(parent, "BHE") == SAVE, "boxes: ask_unsaved Save -> save")

    seen = answer_with(click("Don't save"))
    answer = leave_guard.ask_project_close(parent, "Test 1", changed=True, results_unsaved=True, action="close_app")
    check(answer == DISCARD and seen.get("title") == "Project not saved"
          and "The project “Test 1” has changes that are not saved in its file." in seen.get("text", "")
          and "The results of the last calculation are not kept in a scenario" in seen.get("text", "")
          and seen.get("info") == "Save it before OptiGeoS closes?"
          and seen.get("buttons") == ["Cancel", "Don't save", "Save project"]
          and seen.get("default") == "Save project" and seen.get("escape") == "Cancel",
          f"boxes: ask_project_close (changed + results, close_app) ({seen})")
    for action, line in (("close_project", "Save it before the project closes?"),
                         ("open_project", "Save it before the other project opens?")):
        seen = answer_with(click("Save project"))
        answer = leave_guard.ask_project_close(parent, "P", changed=True, results_unsaved=False, action=action)
        check(answer == SAVE and seen.get("info") == line and "results" not in seen.get("text", ""),
              f"boxes: ask_project_close {action}: question line, Save project -> save")
    seen = answer_with(press_esc)
    answer = leave_guard.ask_project_close(parent, "P", changed=False, results_unsaved=True, action="open_project")
    check(answer == CANCEL and seen.get("buttons") == ["Cancel", "Continue without them"]
          and seen.get("default") == "Cancel" and not seen.get("info"),
          f"boxes: ask_project_close results only: Continue without them / Cancel (default), Esc -> cancel ({seen})")
    seen = answer_with(click("Continue without them"))
    answer = leave_guard.ask_project_close(parent, "P", changed=False, results_unsaved=True, action="close_app")
    check(answer == DISCARD, "boxes: Continue without them -> discard")
    answer = leave_guard.ask_project_close(parent, "P", changed=False, results_unsaved=False, action="close_app")
    check(answer == DISCARD and not _boxes(), "boxes: nothing to lose -> discard without a box")

    expected = {
        ("optimization", "start_simulation"): ("An optimization is still running.", "Starting the simulation cancels it."),
        ("optimization", "start_optimization"): ("An optimization is still running.", "Starting the new optimization cancels it."),
        ("simulation", "close_app"): ("A simulation is still running.", "Closing OptiGeoS cancels it and its result is lost."),
        ("final_simulation", "close_project"): ("The simulation of the optimized layout is still running.", "Closing the project cancels it and its result is lost."),
        ("simulation", "open_project"): ("A simulation is still running.", "Opening another project cancels it and its result is lost."),
    }
    for (kind, action), (text, info) in expected.items():
        seen = answer_with(click("Stop calculation"))
        stopped = leave_guard.ask_stop_calculation(parent, kind, action)
        check(stopped is True and seen.get("title") == "Calculation running" and seen.get("text") == text
              and seen.get("info") == info and seen.get("buttons") == ["Keep running", "Stop calculation"]
              and seen.get("default") == "Keep running" and seen.get("escape") == "Keep running",
              f"boxes: ask_stop_calculation({kind}, {action}): texts, Stop -> True")
    seen = answer_with(press_esc)
    check(leave_guard.ask_stop_calculation(parent, "optimization", "close_app") is False,
          "boxes: ask_stop_calculation Esc -> False")
    seen = answer_with(click("Keep running"))
    check(leave_guard.ask_stop_calculation(parent, "simulation", "close_app") is False,
          "boxes: ask_stop_calculation Keep running -> False")

    # the real question from a guarded form (Esc, then Discard)
    form = _show_form()
    form.edit.setText("9")
    seen = answer_with(click("Discard"))
    _esc(form)
    settle()
    check(not form.isVisible() and form.discarded and seen.get("text") == "“Toy page” has changes that are not saved.",
          "boxes: a guarded form asks the real question; Discard closes it")

    # one-line translate calls in the context LeaveGuard; the sources are the design's
    path = os.path.join(ROOT, "gui", "widgets", "leave_guard.py")
    with open(path, encoding="utf-8") as handle:
        lines = handle.read().splitlines()
    call = re.compile(r'translate\("LeaveGuard", "((?:[^"\\]|\\.)*)"\)')
    sources, bad = set(), []
    for number, line in enumerate(lines, 1):
        if "translate(" in line:
            found = call.findall(line)
            if not found:
                bad.append(number)
            sources.update(found)
    check(not bad, f"boxes: every translate call of leave_guard.py is one line in LeaveGuard (bad lines {bad})")
    check(sources == LEAVE_TEXTS,
          f"boxes: LeaveGuard sources = design table (missing {sorted(LEAVE_TEXTS - sources)}, extra {sorted(sources - LEAVE_TEXTS)})")


# -------------------------------------------------------------------------- 3 wrap
class ToyOwner(QDialog):
    """The owner whose class names the translation context."""


class _Upper(QTranslator):
    """A translator that shows ToyOwner's texts as "DE: …"."""

    def translate(self, context, source, disambiguation=None, n=-1):  # noqa: N802 (Qt API)
        """Every ToyOwner text prefixed."""
        if context == "ToyOwner":
            return "DE: " + source
        return None


_SHEET = (
    "QCheckBox#formCheck { background: transparent; color: #123456; font-size: 13px;"
    " font-weight: 600; spacing: 8px; }"
    "QCheckBox#formCheck:disabled { color: #9AA0A6; }"
)
LONG = "Check the soil temperature change at the property boundary"


def part_wrap():
    """Item 3 of the module text."""
    owner = ToyOwner()
    owner.setStyleSheet(scale_fonts(_SHEET))
    layout = QVBoxLayout(owner)
    row, box, label = wrap_check(owner, LONG)
    box.setObjectName("formCheck")
    layout.addWidget(row)
    toggles = []
    box.toggled.connect(toggles.append)

    # an existing box with bind, a name, state and a signal, already in the layout
    old = QCheckBox()
    old.setObjectName("formCheck")
    bind(owner, old, "Calculate the ground temperature field")
    old.setChecked(True)
    old.setToolTip("tooltip of the box")
    old_toggles = []
    old.toggled.connect(old_toggles.append)
    layout.addWidget(QLabel("before"))
    layout.addWidget(old)
    layout.addWidget(QLabel("after"))
    index = layout.indexOf(old)
    row2 = wrap_check_row(old)
    label2 = row2.findChild(CheckText)

    # with a tip
    third = QCheckBox("Round the optimized length up to whole metres")
    third.setObjectName("formCheck")
    tip = InfoTip("note")
    row3 = wrap_check_row(third, tip=tip)
    layout.addWidget(row3)
    label3 = row3.findChild(CheckText)

    # hidden before it is wrapped
    fourth = QCheckBox("Show the cost fields (for review, not used yet)")
    fourth.setVisible(False)
    row4 = wrap_check_row(fourth)
    layout.addWidget(row4)

    owner.resize(700, 400)
    owner.show()
    KEEP.append(owner)
    settle()

    check(label.text() == LONG and label.property("i18n") == LONG
          and label.property("i18nCtx") == "ToyOwner" and box.text() == ""
          and box.accessibleName() == LONG, "wrap: wrap_check binds the text in the owner's context")
    QTest.mouseClick(label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))
    settle(1)
    check(box.isChecked() and toggles == [True], "wrap: a click on the text toggles the box (and its signal)")
    box.setEnabled(False)
    settle(1)
    QTest.mouseClick(label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))
    settle(1)
    check(not label.isEnabled() and box.isChecked() and toggles == [True],
          "wrap: a disabled box greys its text and a click does not toggle it")
    disabled_colour = label.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText).name()
    check(disabled_colour == "#9aa0a6", f"wrap: the disabled text has the box's disabled colour ({disabled_colour})")
    box.setEnabled(True)
    settle(1)
    check(label.isEnabled(), "wrap: the text is enabled with the box")

    check(layout.indexOf(row2) == index and old.parentWidget() is not owner
          and old.objectName() == "formCheck" and old.isChecked() and old.text() == "",
          "wrap: wrap_check_row replaces the box in its layout; name and state stay, its text is cleared")
    check(label2 is not None and label2.objectName() == "formCheckText"
          and label2.text() == "Calculate the ground temperature field"
          and label2.property("i18n") == "Calculate the ground temperature field"
          and old.property("i18n") is None and old.property("i18nCtx") is None
          and old.accessibleName() == label2.text() and label2.toolTip() == "tooltip of the box",
          "wrap: the bind properties, text and tooltip move to the label; accessible name")
    QTest.mouseClick(label2, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(5, 5))
    settle(1)
    check(not old.isChecked() and old_toggles == [False], "wrap: the old box's signal still fires on a text click")

    translator = _Upper()
    APP.installTranslator(translator)
    retranslate_tree(owner)
    check(label2.text() == "DE: Calculate the ground temperature field" and old.text() == ""
          and old.accessibleName() == label2.text() and label.text() == "DE: " + LONG,
          "wrap: the texts follow a language change (the box stays without text)")
    APP.removeTranslator(translator)
    retranslate_tree(owner)

    font, box_font = label.font(), box.font()
    colour = label.palette().color(QPalette.ColorRole.WindowText).name()
    check(font.pixelSize() == box_font.pixelSize() == loader.scale_px(13)
          and font.weight() == box_font.weight() and colour == "#123456",
          f"wrap: the text has the box's font and colour ({font.pixelSize()} px, {colour})")
    check(label3.parentWidget() is row3 and tip.parentWidget() is row3 and tip.x() >= label3.geometry().right(),
          "wrap: the (i) sits right after the text")
    check(row4.isHidden(), "wrap: a box hidden before wrapping hides its row")
    fourth.setVisible(True)
    settle(1)
    check(not row4.isHidden() and row4.isVisible(), "wrap: showing the box shows its row")
    fourth.setVisible(False)
    settle(1)
    check(row4.isHidden(), "wrap: hiding the box hides its row")

    one_line = box.sizeHint().width() + 6 + label.fontMetrics().horizontalAdvance(LONG)
    minimum = row.minimumSizeHint().width()
    check(minimum < one_line, f"wrap: row minimum width {minimum} < one-line width {one_line}")
    check(label.sizeHint().width() >= label.fontMetrics().horizontalAdvance(LONG),
          "wrap: the text's size hint is one line wide")
    narrow = QWidget()
    narrow_layout = QVBoxLayout(narrow)
    row5, _box5, label5 = wrap_check(text=LONG)
    narrow_layout.addWidget(row5)
    narrow.resize(200, 200)
    narrow.show()
    KEEP.append(narrow)
    settle()
    line = label5.fontMetrics().height()
    check(row5.width() <= 200 and label5.height() >= 2 * line,
          f"wrap: in a 200 px window the text wraps ({label5.height()} px for lines of {line} px)")
    check(label5.property("i18n") is None and label5.text() == LONG, "wrap: wrap_check(text=...) shows the text as it is")


# ---------------------------------------------------------------------- 4 textsize
class Hooked(QWidget):
    """Records the order of the ``text_size_changed`` calls."""

    calls = []

    def __init__(self, name, parent=None, victim=None):
        super().__init__(parent)
        self.name = name
        self.victim = victim

    def text_size_changed(self):
        """Record; delete the victim (a hook that rebuilds a page)."""
        Hooked.calls.append(self.name)
        if self.victim is not None and shiboken6.isValid(self.victim):
            shiboken6.delete(self.victim)


def _toys():
    """The toy widgets of item 4; returns ``(window, parts)``."""
    from gui.widgets.controls import title_label
    from gui.widgets.page_chrome import make_back_pill, make_details_button
    from gui.widgets.project_header import fill_project_header
    from gui.widgets.status_button import StatusButton

    window = QWidget()
    window.project = {"meta": {"name": "Toy project"}}
    apply_style(window, "param_form.qss")
    column = QVBoxLayout(window)
    title = QLabel("Toy page")
    title.setObjectName("pageTitle")
    column.addWidget(title)
    inline = QLabel("inline")
    set_scaled_style(inline, "font-size: 20px; min-height: 30px;")
    column.addWidget(inline)
    fitted = QPushButton("fitted")
    fit_height(fitted, 36)
    fit_width(fitted, 100)
    column.addWidget(fitted)
    sized = QWidget()
    fit_size(sized, 18, 24)
    column.addWidget(sized)
    back = make_back_pill(lambda: None)
    column.addWidget(back)
    details = make_details_button(lambda: None)
    column.addWidget(details)
    tip = InfoTip("note")
    column.addWidget(tip)
    header_host = QWidget()
    grid = QGridLayout(header_host)
    fill_project_header(grid, window)
    column.addWidget(header_host)
    heading = title_label("Runs")
    column.addWidget(heading)
    tile = StatusButton("Tile", "#FFFFFF", "warning")
    column.addWidget(tile)
    row, box, label = wrap_check(text=LONG)
    box.setObjectName("formCheck")
    column.addWidget(row)
    window.resize(900, 900)
    window.show()
    KEEP.append(window)
    card = CardDialog(None, title="Card")
    card.set_footer(card.build_footer("Cancel", "OK", lambda: None))
    card.show()
    KEEP.append(card)
    settle()
    parts = {
        "window": window, "title": title, "inline": inline, "fitted": fitted, "sized": sized,
        "back": back, "details": details, "tip": tip, "header": header_host.findChild(QLabel, "headerText"),
        "heading": heading, "tile": tile.btn, "warning": tile.warning_lbl, "box": box, "label": label,
        "card_bar": card.findChild(QWidget, "dialogTitleBar"), "card_footer": card.findChild(QWidget, "dialogFooter"),
        "card": card,
    }
    return window, parts


def _signature(parts):
    """What a text size changes, per toy widget."""
    out = {}
    for name, widget in parts.items():
        if name in ("window", "card"):
            out[name] = widget.styleSheet()
            continue
        font = widget.font()
        out[name] = (
            widget.styleSheet(),
            widget.minimumWidth(), widget.maximumWidth(), widget.minimumHeight(), widget.maximumHeight(),
            font.pixelSize(), round(font.pointSizeF(), 3), int(getattr(font.weight(), "value", font.weight())),
            widget.iconSize().width() if hasattr(widget, "iconSize") else None,
        )
    return out


def part_textsize():
    """Item 4 of the module text."""
    base_pt = APP.property("baseFontPt")
    font_100 = APP.font().pointSizeF()
    scale_app_font(APP)
    check(math.isclose(APP.font().pointSizeF(), font_100), "textsize: scale_app_font twice gives the same font")
    _window, parts = _toys()
    before = _signature(parts)
    check(parts["back"].property("fitHeight") == 36 and parts["back"].height() == 36
          and parts["details"].property("fitHeight") == 36
          and parts["card_bar"].property("fitHeight") == 52 and parts["card_footer"].property("fitHeight") == 64
          and parts["header"].property("qssInline") and parts["heading"].property("qssInline")
          and parts["tile"].property("qssInline") and parts["warning"].property("qssInline")
          and parts["window"].property("qssFiles") == ["chrome.qss", "param_form.qss"],
          "textsize: the call sites record fitHeight / qssInline / qssFiles")
    check(parts["heading"].styleSheet() == scale_fonts("font-size: 20px;"),
          "textsize: title_label scales its font size")

    Hooked.calls = []
    top = Hooked("top")
    victim = Hooked("victim", top)
    child = Hooked("child", top, victim=None)
    top.victim = victim
    top.show()
    KEEP.append(top)
    settle()
    started = time.perf_counter()
    changed = live.change_text_size(130)
    seconds = time.perf_counter() - started
    settle()
    live_130 = _signature(parts)
    check(changed and loader.text_size() == 130, f"textsize: change_text_size(130) -> True ({seconds:.2f} s)")
    check(math.isclose(APP.font().pointSizeF(), base_pt * loader.BASE_TEXT_SCALE * 1.3),
          f"textsize: the app font equals a fresh start at 130 % ({APP.font().pointSizeF():.3f} pt)")
    check(Hooked.calls[:1] == ["top"] and "child" in Hooked.calls and "victim" not in Hooked.calls,
          f"textsize: hooks run windows first and skip a deleted widget ({Hooked.calls})")
    check(APP.styleSheet() == load_style("app.qss", "buttons.qss"), "textsize: the app style is loaded again at 130 %")

    _fresh_window, fresh_parts = _toys()
    fresh = _signature(fresh_parts)
    differ = [name for name in live_130 if live_130[name] != fresh[name]]
    check(not differ, f"textsize: every toy widget equals a fresh build at 130 % (differ: {differ})")
    for name in differ:
        print(f"      {name}: live {live_130[name]}\n      {' ' * len(name)}  fresh {fresh[name]}")
    check(parts["back"].height() == fit_px(36) == 47 and parts["back"].font().pixelSize() == fresh_parts["back"].font().pixelSize(),
          f"textsize: the Back button is 47 px high, font {parts['back'].font().pixelSize()} px as fresh")
    check(parts["tip"].width() == fit_px(18) and parts["tip"].iconSize().width() == fit_px(14),
          "textsize: the (i) takes its new size (hook)")
    check(parts["label"].font().pixelSize() == parts["box"].font().pixelSize() == loader.scale_px(13),
          "textsize: a wrapped check box's text follows its box")

    Hooked.calls = []
    again = live.change_text_size(130)
    check(again is False and not Hooked.calls and _signature(parts) == live_130,
          "textsize: a second change_text_size(130) changes nothing (False)")
    back = live.change_text_size(100)
    settle()
    after = _signature(parts)
    differ = [name for name in before if before[name] != after[name]]
    check(back and loader.text_size() == 100 and math.isclose(APP.font().pointSizeF(), font_100) and not differ,
          f"textsize: back at 100 % everything is as before (differ: {differ})")


# ------------------------------------------------------------------------- 5 popup
def _centre_offset(dialog, host):
    a = dialog.frameGeometry().center()
    b = host.frameGeometry().center()
    return abs(a.x() - b.x()), abs(a.y() - b.y())


def _host(x=50, y=50, side=700):
    host = QWidget()
    host.setGeometry(x, y, side, side)
    host.show()
    KEEP.append(host)
    settle()
    return host


def part_popup():
    """Item 5 of the module text."""
    host = _host()
    dialog = QDialog(host)
    dialog.resize(300, 200)
    ui_utils.setup_popup(dialog)
    ui_utils.place_on_show(dialog)  # a second call re-arms the same filter
    placers = dialog.findChildren(ui_utils._PlaceOnShow)  # pylint: disable=protected-access
    check(len(placers) == 1 and dialog.isSizeGripEnabled()
          and bool(dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint),
          "popup: setup_popup: one placement filter, size grip, maximize button")
    dialog.resize(620, 330)  # as if the platform made it larger when it shows
    dialog.show()
    settle(2)
    dx, dy = _centre_offset(dialog, host)
    check(dx <= 2 and dy <= 2 and dialog.width() >= 480 and dialog.height() >= 360,
          f"popup: 300 x 200 dialog over a 700 x 700 host at (50, 50): centre off by ({dx}, {dy}), "
          f"size {dialog.width()} x {dialog.height()}")
    dialog.hide()

    natural = QDialog(host)
    QVBoxLayout(natural).addWidget(QLabel("A form without a size of its own"))
    ui_utils.setup_popup(natural, min_w=420, min_h=0)
    natural.show()
    settle(2)
    dx, dy = _centre_offset(natural, host)
    check(dx <= 2 and dy <= 2 and natural.width() >= 420,
          f"popup: a dialog without a size of its own: centred ({dx}, {dy}), width {natural.width()} >= 420")
    natural.hide()

    text = "A long note that wraps over several lines. " * 12
    plain = QDialog()
    wrapped = QLabel(text)
    wrapped.setWordWrap(True)
    QVBoxLayout(plain).addWidget(wrapped)
    scrolled = QDialog()
    page = QWidget()
    inner = QLabel(text)
    inner.setWordWrap(True)
    QVBoxLayout(page).addWidget(inner)
    area = ui_utils.popup_scroll(page)
    QVBoxLayout(scrolled).addWidget(area)
    check(plain.layout().hasHeightForWidth() and not scrolled.layout().hasHeightForWidth()
          and area.widgetResizable() and area.frameShape() == area.Shape.NoFrame
          and area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff,
          "popup: popup_scroll ends height-for-width (frameless, resizable, no horizontal bar)")

    from gui.dialogs.library_dialog import LibraryDialog
    from gui.dialogs.manual_dialog import ManualDialog
    from gui.dialogs.table_popup import _TablePopup

    # a host whose centre is not the screen's (the 800 x 800 offscreen screen), so a pop-up
    # centred on the screen instead would fail
    host = _host(0, 0, 760)
    library = LibraryDialog(host)
    form, _column, _name = library._form(None)  # pylint: disable=protected-access
    card = CardDialog(host, title="Card", size=(560, 420), min_size=(400, 300))
    card.fit()
    sites = [
        ("table pop-out", _TablePopup(host, "Table", ["a", "b", "c"], [[1, 2, 3]]), host),
        ("library", library, host),
        ("library form", form, library),
        ("manual", ManualDialog(host), host),
        ("card dialog", card, host),
    ]
    library.show()
    settle(3)
    for name, popup, over in sites:
        placer = popup.findChild(ui_utils._PlaceOnShow, "placeOnShow")  # pylint: disable=protected-access
        popup.show()
        settle(3)
        dx, dy = _centre_offset(popup, over)
        check(placer is not None and dx <= 2 and dy <= 2,
              f"popup: {name} opens centred over its host ({dx}, {dy})")
        if popup is not library:
            popup.hide()
        KEEP.append(popup)
    library.hide()
    path = os.path.join(ROOT, "gui", "dialogs", "manual_dialog.py")
    with open(path, encoding="utf-8") as handle:
        check("English by default" in handle.read(), "popup: manual_dialog docstring says English by default")


# ------------------------------------------------------------------------ 6 canvas
def part_canvas():
    """Item 6 of the module text."""
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure

    errors = []
    previous, previous_unraisable = sys.excepthook, sys.unraisablehook
    sys.excepthook = lambda kind, value, trace: errors.append(kind.__name__)
    sys.unraisablehook = lambda info: errors.append(type(info.exc_value).__name__)
    try:
        for quiet in (False, True):
            page = QWidget()
            layout = QVBoxLayout(page)
            canvases = [FigureCanvasQTAgg(Figure()) for _ in range(2)]
            for canvas in canvases:
                layout.addWidget(canvas)
            page.resize(400, 400)
            page.show()
            settle()
            for canvas in canvases:
                canvas.draw_idle()
            pending = all(canvas._draw_pending for canvas in canvases)  # pylint: disable=protected-access
            if quiet:
                count = chart_toolbar.quiet_canvases(page)
                cleared = not any(canvas._draw_pending for canvas in canvases)  # pylint: disable=protected-access
                check(pending and count == 2 and cleared, f"canvas: quiet_canvases clears 2 pending draws ({count})")
            before = len(errors)
            shiboken6.delete(page)
            for _ in range(3):
                try:
                    APP.processEvents()
                except RuntimeError as exc:  # PySide passes a callback's error on
                    errors.append(type(exc).__name__)
            raised = errors[before:]
            if quiet:
                check(not raised, f"canvas: deleting the quieted page raises nothing ({raised})")
            else:
                check("RuntimeError" in raised, f"canvas: without it the deleted canvas raises ({raised})")
        canvas = FigureCanvasQTAgg(Figure())
        canvas.draw_idle()
        check(chart_toolbar.quiet_canvases(canvas) == 1, "canvas: a canvas itself counts")
        shiboken6.delete(canvas)
        APP.processEvents()
        page = QWidget()
        shiboken6.delete(page)
        check(chart_toolbar.quiet_canvases(page) == 0, "canvas: a deleted widget gives 0")
    finally:
        sys.excepthook, sys.unraisablehook = previous, previous_unraisable


def main():
    """Run the parts asked for (all by default)."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--part", default=",".join(PARTS))
    args = parser.parse_args()
    wanted = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in wanted if p not in PARTS]
    if unknown:
        parser.error(f"unknown part(s) {unknown}; choose from {PARTS}")
    started = time.perf_counter()
    for name in wanted:
        t0 = time.perf_counter()
        print(f"--- {name}")
        globals()["part_" + name]()
        print(f"    ({time.perf_counter() - t0:.1f} s)")
    settle()
    check(not CALLBACK_ERRORS, f"no error in Python code called by Qt ({CALLBACK_ERRORS[:3]})")
    print(f"\n{len(FAILED)} failed, {time.perf_counter() - started:.1f} s")
    for what in FAILED:
        print("  FAIL", what)
    return 1 if FAILED else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
