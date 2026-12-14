# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Notes of a run in the GUI: what the set-up decided and what happened during the run.

The set-up notes come from ``gui_adapter`` (``cfg.metadata["notes"]``), the run
notes from the backend (``result.metadata["notes"]``).  They are shown in the language
of the program (:func:`gui.core.i18n.note_text`), also after a language change and for
results saved since batch T3 (the notes are language-neutral ``backend.i18n.UiText``);
runs saved before T3 keep the language they were calculated in, and the run log keeps
the notes in English.
The windows show them behind a "Notes (n)" button: the live optimization window (under
the Cancel button while the run goes on; at its end in "Details and notes", after the
full result of the run), the simulation results (under the key figures) and the
results window (summary card).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from gui.core import ui_utils
from gui.core.i18n import note_text
from gui.style import apply_style, fit_px
from gui.widgets.controls import make_vscroll


def notes_of(cfg=None, result=None) -> dict:
    """``{"setup": [...], "run": [...]}`` of a run.

    A run note equal to a set-up note is left out.
    """
    setup = [str(n) for n in ((getattr(cfg, "metadata", None) or {}).get("notes") or []) if n]
    run = [
        str(n)
        for n in ((getattr(result, "metadata", None) or {}).get("notes") or [])
        if n and str(n) not in setup
    ]
    return {"setup": setup, "run": list(dict.fromkeys(run))}


def count_notes(notes) -> int:
    """The number of notes in ``notes`` (``{"setup": [...], "run": [...]}``; None: 0)."""
    notes = notes or {}
    return len(notes.get("setup") or []) + len(notes.get("run") or [])


# the name of before batch T3
_count = count_notes


def _set_texts(btn: QPushButton, n: int) -> None:
    btn.setText(QCoreApplication.translate("RunNotes", "Notes (%1)").replace("%1", str(n)))
    btn.setToolTip(
        QCoreApplication.translate(
            "RunNotes", "Notes on the inputs and on the course of this calculation"
        )
    )


def update_notes_button(btn: QPushButton, notes) -> None:
    """ "Notes (n)" in the current language; hidden while there are none."""
    n = count_notes(notes)
    _set_texts(btn, n)
    if btn.parent() is None:  # not in its window yet: showing it would open it on its own
        if not n:
            btn.hide()
        return
    btn.setVisible(n > 0)


def make_notes_button(get_notes, object_name: str = "outlineButton") -> QPushButton:
    """A button that lists ``get_notes()`` in a small read-only window."""
    btn = QPushButton()
    btn.setObjectName(object_name)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    btn.clicked.connect(lambda: RunNotesDialog(btn.window(), get_notes()).exec())
    update_notes_button(btn, get_notes())
    return btn


class RunNotesDialog(QDialog):
    """Read-only list: the notes of the set-up, then the notes of the run.

    ``result`` (a text): shown first, under "Result", as selectable plain text (the full
    result of the live optimization, its "Details and notes" window).  ``title``: the
    window title (default "Notes on the calculation").  The window opens centred over
    the app window and inside the screen (:func:`gui.core.ui_utils.setup_popup`); its
    size follows the text size.
    """

    def __init__(self, parent, notes, *, title=None, result=None):
        super().__init__(parent)
        notes = notes or {}
        self.setObjectName("runNotesDialog")
        apply_style(self, "opt_run.qss")
        self.setWindowTitle(
            title or QCoreApplication.translate("RunNotes", "Notes on the calculation")
        )
        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        scroll = make_vscroll()
        body = QWidget()
        col = QVBoxLayout(body)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        if result:
            head = QLabel(QCoreApplication.translate("RunNotes", "Result"))
            head.setObjectName("cardTitle")
            col.addWidget(head)
            text = QLabel(str(result))
            text.setObjectName("resultText")
            text.setTextFormat(Qt.TextFormat.PlainText)  # system names are user text
            text.setWordWrap(True)
            text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            col.addWidget(text)
            col.addSpacing(8)
        for heading, items in (
            (
                QCoreApplication.translate("RunNotes", "Inputs (before the calculation)"),
                notes.get("setup"),
            ),
            (QCoreApplication.translate("RunNotes", "During the calculation"), notes.get("run")),
        ):
            head = QLabel(heading)
            head.setObjectName("cardTitle")
            col.addWidget(head)
            for note in items or []:
                # in the language shown now (a note of a run saved before T3: as stored)
                lab = QLabel("• " + note_text(note))
                lab.setObjectName("fieldLabel")
                lab.setTextFormat(Qt.TextFormat.PlainText)  # plant names are user text
                lab.setWordWrap(True)
                lab.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                col.addWidget(lab)
            if not items:
                none = QLabel(QCoreApplication.translate("RunNotes", "None."))
                none.setObjectName("hintLabel")
                col.addWidget(none)
            col.addSpacing(8)
        col.addStretch()
        scroll.setWidget(body)
        main.addWidget(scroll, 1)
        footer = QHBoxLayout()
        footer.addStretch()
        btn_close = QPushButton(QCoreApplication.translate("RunNotes", "Close"))
        btn_close.setObjectName("dialogCancel")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(self.accept)
        footer.addWidget(btn_close)
        main.addLayout(footer)
        # the result needs a little more room than the notes alone
        if result:
            self.resize(fit_px(620), fit_px(480))
        else:
            self.resize(fit_px(560), fit_px(440))
        ui_utils.setup_popup(
            self,
            over=parent.window() if parent is not None else None,
            min_w=fit_px(420),
            min_h=fit_px(320 if result else 300),
        )
