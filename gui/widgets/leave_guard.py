# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Questions before something unsaved or running is lost (batch T3).

Three questions, each a message box with its own translated buttons (context
``LeaveGuard``; with ``qtbase_de.qm`` loaded the other boxes of the app say "Ja/Nein" too):

- :func:`ask_unsaved`: a form page with changes closes (Back, Cancel, Esc, the window's
  close): Save · Discard · Cancel;
- :func:`ask_project_close`: the project closes (the app closes, another project opens)
  while its file is not saved, or while the results of the last calculation are kept in no
  scenario: Save project · Don't save · Cancel, or Continue without them · Cancel;
- :func:`ask_stop_calculation`: an optimization or a simulation is running and would be
  cancelled: Stop calculation · Keep running.

At the start (batch P2, decision 15) :func:`ask_restore` offers the recovery copy a
session that did not end normally left (:mod:`gui.core.recovery`): Restore · Delete copy ·
Later.

:class:`GuardedForm` is the first base class of a form page (``class X(GuardedForm,
QDialog)``).  Back, the footer's Cancel, Esc, ``close()`` and ``reject()`` all end in
``QDialog.done``; its ``done`` asks first when the page is not accepted and
:meth:`GuardedForm.form_dirty` says the form differs from the snapshot taken when the page
opened (:meth:`GuardedForm.take_snapshot`).

The project window, the app shell and :class:`GuardedForm` call the questions as attributes
of this module (``leave_guard.ask_unsaved(...)``), so a script can replace them: a modal
box would wait for a click.
"""

from __future__ import annotations

import copy
import logging
import re

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QToolButton,
)

#: answers of :func:`ask_unsaved` and :func:`ask_project_close`
SAVE = "save"
DISCARD = "discard"
CANCEL = "cancel"
#: answers of :func:`ask_restore` (with :data:`DISCARD` for Delete copy)
RESTORE = "restore"
LATER = "later"

#: what a project or calculation question is asked for
ACTIONS = ("close_app", "close_project", "open_project", "start_simulation", "start_optimization")
#: the calculations :func:`ask_stop_calculation` knows
KINDS = ("optimization", "simulation", "final_simulation")

_STOP = "stop"
_KEEP = "keep"
_ACCEPTED = QDialog.DialogCode.Accepted.value
_REJECTED = QDialog.DialogCode.Rejected.value
# the window title of a pop-up starts with this; the question names the page without it
_APP_PREFIX = "OptiGeoS - "
# no snapshot taken yet (None is a valid form state)
_NO_SNAPSHOT = object()

_log = logging.getLogger(__name__)


def _ask(parent, title, text, info, buttons, *, default, escape) -> str:
    """Show a warning box; ``buttons`` = ``[(answer, caption, role), ...]``.  Returns the
    answer of the button clicked (``escape``'s for Esc and the window's close button)."""
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Warning)
    box.setWindowTitle(title)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    if info:
        box.setInformativeText(info)
    made = {}
    for answer, caption, role in buttons:
        made[answer] = box.addButton(caption, role)
    box.setDefaultButton(made[default])
    box.setEscapeButton(made[escape])
    try:
        box.exec()
        clicked = box.clickedButton()
        for answer, button in made.items():
            if clicked is button:
                return answer
        return escape
    finally:
        box.deleteLater()


def ask_unsaved(parent, page_title) -> str:
    """Ask whether the changes of the form page ``page_title`` are saved before it closes:
    :data:`SAVE` (default), :data:`DISCARD` or :data:`CANCEL` (also Esc)."""
    title = QCoreApplication.translate("LeaveGuard", "Unsaved changes")
    text = QCoreApplication.translate("LeaveGuard", "“%1” has changes that are not saved.")
    info = QCoreApplication.translate("LeaveGuard", "Save them before the page closes?")
    buttons = [
        (SAVE, QCoreApplication.translate("LeaveGuard", "Save"), QMessageBox.ButtonRole.AcceptRole),
        (DISCARD, QCoreApplication.translate("LeaveGuard", "Discard"), QMessageBox.ButtonRole.DestructiveRole),
        (CANCEL, QCoreApplication.translate("LeaveGuard", "Cancel"), QMessageBox.ButtonRole.RejectRole),
    ]
    return _ask(
        parent,
        title,
        text.replace("%1", str(page_title or "")),
        info,
        buttons,
        default=SAVE,
        escape=CANCEL,
    )


def _project_question(action) -> str:
    """The question line of :func:`ask_project_close` for ``action`` ("" for another one)."""
    if action == "close_app":
        return QCoreApplication.translate("LeaveGuard", "Save it before OptiGeoS closes?")
    if action == "close_project":
        return QCoreApplication.translate("LeaveGuard", "Save it before the project closes?")
    if action == "open_project":
        return QCoreApplication.translate("LeaveGuard", "Save it before the other project opens?")
    return ""


def ask_project_close(parent, name, *, changed, results_unsaved, action, never_saved=False) -> str:
    """Ask before the project ``name`` closes for ``action`` (``"close_app"``,
    ``"close_project"``, ``"open_project"``).

    ``changed``: the project has changes its file does not hold; the buttons are Save
    project (:data:`SAVE`, default), Don't save (:data:`DISCARD`) and Cancel
    (:data:`CANCEL`, also Esc).  ``never_saved`` (batch P1, PE-13): the project was never
    saved to a file (a new project); its first line says so, Save project opens Save As.
    ``results_unsaved``: the results of the last calculation are kept in no scenario (a
    line of its own); alone it asks Continue without them (:data:`DISCARD`) or Cancel
    (:data:`CANCEL`, default).  Neither: :data:`DISCARD` without asking (nothing is lost).
    """
    lines = []
    if changed and never_saved:
        text = QCoreApplication.translate("LeaveGuard", "The project “%1” has not been saved to a file yet.")
        lines.append(text.replace("%1", str(name or "")))
    elif changed:
        text = QCoreApplication.translate("LeaveGuard", "The project “%1” has changes that are not saved in its file.")
        lines.append(text.replace("%1", str(name or "")))
    if results_unsaved:
        lines.append(QCoreApplication.translate("LeaveGuard", "The results of the last calculation are not kept in a scenario: they are lost when the project closes."))
    if not lines:
        return DISCARD
    title = QCoreApplication.translate("LeaveGuard", "Project not saved")
    cancel = QCoreApplication.translate("LeaveGuard", "Cancel")
    if changed:
        buttons = [
            (SAVE, QCoreApplication.translate("LeaveGuard", "Save project"), QMessageBox.ButtonRole.AcceptRole),
            (DISCARD, QCoreApplication.translate("LeaveGuard", "Don't save"), QMessageBox.ButtonRole.DestructiveRole),
            (CANCEL, cancel, QMessageBox.ButtonRole.RejectRole),
        ]
        info, default = _project_question(action), SAVE
    else:
        buttons = [
            (DISCARD, QCoreApplication.translate("LeaveGuard", "Continue without them"), QMessageBox.ButtonRole.DestructiveRole),
            (CANCEL, cancel, QMessageBox.ButtonRole.RejectRole),
        ]
        info, default = "", CANCEL
    return _ask(parent, title, "\n\n".join(lines), info, buttons, default=default, escape=CANCEL)


def ask_save_elsewhere(parent, text) -> bool:
    """The project could not be saved (batch P1, ROB-21): show the plain ``text``
    (:func:`gui.core.project.describe_save_error`) and offer Save as…; True for Save as…
    (default), False for Cancel (also Esc).  The file on disk was not changed."""
    title = QCoreApplication.translate("LeaveGuard", "Save project")
    buttons = [
        (SAVE, QCoreApplication.translate("LeaveGuard", "Save as…"), QMessageBox.ButtonRole.AcceptRole),
        (CANCEL, QCoreApplication.translate("LeaveGuard", "Cancel"), QMessageBox.ButtonRole.RejectRole),
    ]
    return _ask(parent, title, str(text or ""), "", buttons, default=SAVE, escape=CANCEL) == SAVE


def ask_restore(parent, name, when, original_path) -> str:
    """Offer the recovery copy of the project ``name`` written at ``when`` (batch P2,
    decision 15): :data:`RESTORE` (default), :data:`DISCARD` (Delete copy) or
    :data:`LATER` (also Esc and the window's close: nothing is opened or deleted).
    ``original_path``: the project file the copy belongs to (None: never saved)."""
    title = QCoreApplication.translate("LeaveGuard", "Restore unsaved changes?")
    if original_path:
        text = QCoreApplication.translate("LeaveGuard", "OptiGeoS was not closed normally. A recovery copy of the project “%1” (%2) holds changes that were not saved.\n\nProject file: %3")
    else:
        text = QCoreApplication.translate("LeaveGuard", "OptiGeoS was not closed normally. A recovery copy of the project “%1” (%2) holds a project that was never saved to a file.")
    # one pass: a name, time or file containing "%1" / "%2" / "%3" is not replaced again
    values = {"%1": str(name or ""), "%2": str(when or ""), "%3": str(original_path or "")}
    text = re.sub("%[123]", lambda match: values[match.group(0)], text)
    info = QCoreApplication.translate("LeaveGuard", "Restore opens the copy; save the project to keep the changes. Delete copy removes it. Later keeps it for the next start.")
    buttons = [
        (RESTORE, QCoreApplication.translate("LeaveGuard", "Restore"), QMessageBox.ButtonRole.AcceptRole),
        (DISCARD, QCoreApplication.translate("LeaveGuard", "Delete copy"), QMessageBox.ButtonRole.DestructiveRole),
        (LATER, QCoreApplication.translate("LeaveGuard", "Later"), QMessageBox.ButtonRole.RejectRole),
    ]
    return _ask(parent, title, text, info, buttons, default=RESTORE, escape=LATER)


def _calculation_text(kind) -> str:
    """What runs, for ``kind`` (another kind counts as a simulation)."""
    if kind == "optimization":
        return QCoreApplication.translate("LeaveGuard", "An optimization is still running.")
    if kind == "final_simulation":
        return QCoreApplication.translate("LeaveGuard", "The simulation of the optimized layout is still running.")
    return QCoreApplication.translate("LeaveGuard", "A simulation is still running.")


def _calculation_effect(action) -> str:
    """What ``action`` does to the running calculation ("" for another action)."""
    if action == "close_app":
        return QCoreApplication.translate("LeaveGuard", "Closing OptiGeoS cancels it and its result is lost.")
    if action == "close_project":
        return QCoreApplication.translate("LeaveGuard", "Closing the project cancels it and its result is lost.")
    if action == "open_project":
        return QCoreApplication.translate("LeaveGuard", "Opening another project cancels it and its result is lost.")
    if action == "start_simulation":
        return QCoreApplication.translate("LeaveGuard", "Starting the simulation cancels it.")
    if action == "start_optimization":
        return QCoreApplication.translate("LeaveGuard", "Starting the new optimization cancels it.")
    return ""


def ask_stop_calculation(parent, kind, action) -> bool:
    """Ask whether the running calculation ``kind`` (``"optimization"``, ``"simulation"``,
    ``"final_simulation"``) is stopped for ``action`` (one of :data:`ACTIONS`): True only
    for Stop calculation; Keep running is the default and Esc."""
    title = QCoreApplication.translate("LeaveGuard", "Calculation running")
    buttons = [
        (_STOP, QCoreApplication.translate("LeaveGuard", "Stop calculation"), QMessageBox.ButtonRole.DestructiveRole),
        (_KEEP, QCoreApplication.translate("LeaveGuard", "Keep running"), QMessageBox.ButtonRole.RejectRole),
    ]
    answer = _ask(
        parent,
        title,
        _calculation_text(kind),
        _calculation_effect(action),
        buttons,
        default=_KEEP,
        escape=_KEEP,
    )
    return answer == _STOP


def _frozen(state):
    """A copy of ``state`` that later edits of the form cannot change."""
    try:
        return copy.deepcopy(state)
    except (TypeError, ValueError, copy.Error):
        return state


def _same(first, second) -> bool:
    """``first == second`` for form states: dicts, lists and tuples item by item, NaN equal
    to NaN, arrays equal when every element is."""
    if first is second:
        return True
    if isinstance(first, dict) and isinstance(second, dict):
        return first.keys() == second.keys() and all(_same(first[k], second[k]) for k in first)
    if isinstance(first, (list, tuple)) and isinstance(second, (list, tuple)):
        return len(first) == len(second) and all(_same(a, b) for a, b in zip(first, second))
    if isinstance(first, float) and isinstance(second, float):
        if first != first and second != second:  # both NaN
            return True
    try:
        equal = first == second
        if isinstance(equal, bool):
            return equal
        every = getattr(equal, "all", None)
        return bool(every()) if callable(every) else bool(equal)
    except (TypeError, ValueError):
        return False


def _dialog_of(widget):
    """The dialog ``widget`` is in (a form page, or a pop-up opened from it)."""
    while widget is not None and not isinstance(widget, QDialog):
        widget = widget.parentWidget()
    return widget


class GuardedForm:
    """First base class of a form page: asks before unsaved changes are lost (module text).

    The form provides ``collect_state()`` (or overrides :meth:`form_state`) and
    ``save_and_close()`` (saves, then ``accept()``; keeps the page open when its input is
    not valid).  The dashboard calls :meth:`take_snapshot` when it opens the page; without a
    snapshot the form never counts as changed.
    """

    #: True once the user chose Discard: the page closed without saving
    discarded = False
    _guard_snapshot = _NO_SNAPSHOT
    _guard_passed = False
    _guard_asking = False

    def form_state(self):
        """The state the question compares: ``collect_state()`` (None without it)."""
        collect = getattr(self, "collect_state", None)
        return collect() if callable(collect) else None

    def take_snapshot(self) -> None:
        """Remember the form as it is now (the state a close compares with)."""
        try:
            self._guard_snapshot = _frozen(self.form_state())
        except Exception:  # pylint: disable=broad-exception-caught  # then never asked
            _log.exception("%s: the form state could not be read", type(self).__name__)
            self._guard_snapshot = _NO_SNAPSHOT

    def form_dirty(self) -> bool:
        """The form differs from its snapshot (False without one)."""
        if self._guard_snapshot is _NO_SNAPSHOT:
            return False
        try:
            return not _same(self.form_state(), self._guard_snapshot)
        except Exception:  # pylint: disable=broad-exception-caught  # asking is safer
            _log.exception("%s: the form state could not be read", type(self).__name__)
            return True

    def _guard_title(self) -> str:
        """The page title the question names (its ``pageTitle`` label, else the window
        title without the app name)."""
        label = self.findChild(QLabel, "pageTitle")
        text = label.text().strip() if label is not None else ""
        if not text:
            text = self.windowTitle().strip()
            if text.startswith(_APP_PREFIX):
                text = text[len(_APP_PREFIX) :]
        return text

    def confirm_leave(self) -> bool:
        """Ask :func:`ask_unsaved`.  Save: ``save_and_close()``; True when the page was
        accepted (invalid input keeps it open: False).  Discard: :attr:`discarded`, the page
        closes without saving, True.  Cancel: False, the page stays."""
        if self._guard_asking:
            return False
        self._guard_asking = True
        try:
            answer = ask_unsaved(self, self._guard_title())
        finally:
            self._guard_asking = False
        if answer == SAVE:
            self.setResult(_REJECTED)
            save = getattr(self, "save_and_close", None)
            if callable(save):
                save()
            else:
                self.accept()
            return self.result() == _ACCEPTED
        if answer == DISCARD:
            self.discarded = True
            self._guard_passed = True
            self.done(_REJECTED)
            return True
        return False

    def leave_without_asking(self) -> None:
        """Close the page without the question (the project closes anyway)."""
        self._guard_passed = True
        self.reject()

    # --- the Enter key (batch P1, V-15) ----------------------------------------------
    def showEvent(self, event):  # pylint: disable=invalid-name  # Qt override
        """The footer's Save is no default button of a form page (:meth:`keyPressEvent`)."""
        super().showEvent(event)
        # pylint: disable-next=import-outside-toplevel  # dialog_footer imports this module
        from gui.widgets.dialog_footer import form_page_save, is_footer_save

        for button in self.findChildren(QPushButton):
            if is_footer_save(button) and _dialog_of(button) is self:
                form_page_save(button)  # not a pop-up of the form (Enter = OK there)

    def keyPressEvent(self, event):  # pylint: disable=invalid-name  # Qt override
        """Return / Enter without a modifier: a focused button (not the footer's Save) is
        clicked as before; anywhere else the focus moves on to the next field, as with Tab
        (a form page is no pop-up: Enter in a field must not save and close it).  Save is
        the button or Ctrl+S.  Esc and the other keys as for any dialog (Esc: Back, with
        the question when the form has changes)."""
        key = event.key()
        modifiers = event.modifiers() & ~Qt.KeyboardModifier.KeypadModifier
        if (key not in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                or modifiers != Qt.KeyboardModifier.NoModifier):
            super().keyPressEvent(event)
            return
        event.accept()
        focus = self.focusWidget()
        if isinstance(focus, (QPushButton, QToolButton)) and focus.isVisible():
            # pylint: disable-next=import-outside-toplevel  # dialog_footer imports this module
            from gui.widgets.dialog_footer import is_footer_save

            if not is_footer_save(focus):
                if focus.isEnabled():
                    focus.click()
                return
        elif isinstance(focus, QAbstractItemView):
            return  # a table / list: Enter belongs to it (its editor commits there)
        self.focusNextChild()

    def done(self, result):
        """Close the page.  Not accepted, with changes and not yet confirmed: ask first
        (:meth:`confirm_leave`); while a question is open a second close is ignored."""
        code = int(getattr(result, "value", result))
        if code != _ACCEPTED and not self._guard_passed:
            if self._guard_asking:
                return
            if self.form_dirty():
                self.confirm_leave()
                return
        super().done(result)


__all__ = [
    "ACTIONS",
    "CANCEL",
    "DISCARD",
    "GuardedForm",
    "KINDS",
    "LATER",
    "RESTORE",
    "SAVE",
    "ask_project_close",
    "ask_restore",
    "ask_save_elsewhere",
    "ask_stop_calculation",
    "ask_unsaved",
]
