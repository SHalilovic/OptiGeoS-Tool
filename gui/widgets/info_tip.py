# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A small "i" next to an input: its note shows on hover and on a click (batch 17).

``InfoTip(text)``: ``text`` is the note in the current language.  Pass a callable written
in the dialog, ``InfoTip(lambda: self.tr("..."))``: lupdate then reads the literal in the
dialog's own context, and the note follows a change of language (the icon receives Qt's
``LanguageChange`` and asks the callable again).  A plain string is shown as it is.

Hover shows the note as the tooltip.  A click (or Space while the icon has the focus)
shows the same note in a small box below the icon; it closes on the next click, Esc, or a
second click on the icon.  :func:`with_info` puts a caption and its icon in one row.
"""

from __future__ import annotations

import html
from typing import Callable, Optional, Union

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSize, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QToolButton, QVBoxLayout, QWidget

from gui.style import C, fit_px
from gui.widgets.icons import icon

#: a note, or a callable that returns it in the current language
NoteText = Union[str, Callable[[], str]]

# sizes at the default text size; fit_px follows the size chosen in the settings
_ICON_PX = 14
_BUTTON_PX = 18
_NOTE_MAX_PX = 360


def _rich(text: str) -> str:
    """``text`` as rich text (escaped, line breaks kept): a rich-text tooltip wraps."""
    return "<p>" + html.escape(text).replace("\n", "<br>") + "</p>"


class _NoteBox(QFrame):
    """The note of a click: a framed box that closes on the next click outside it."""

    def __init__(self, parent):
        super().__init__(parent, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("infoNote")
        # a click on the icon closes the box and is not passed on (no reopening)
        self.setAttribute(Qt.WidgetAttribute.WA_NoMouseReplay)
        self.setStyleSheet(
            f"QFrame#infoNote {{ background: {C['surface']}; border: 1px solid "
            f"{C['line-hover']}; border-radius: 6px; }}"
            f"QLabel#infoNoteText {{ color: {C['ink-2']}; background: transparent; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        self.label = QLabel()
        self.label.setObjectName("infoNoteText")
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setWordWrap(True)
        self.label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.label)

    def set_note(self, text: str) -> None:
        """Show ``text``, at most :data:`_NOTE_MAX_PX` wide (narrower for a short note)."""
        self.label.setText(_rich(text))
        natural = QFontMetrics(self.label.font()).horizontalAdvance(text) + 8
        self.label.setFixedWidth(max(1, min(fit_px(_NOTE_MAX_PX), natural)))
        self.adjustSize()

    def show_below(self, anchor: QWidget) -> None:
        """Show the box below ``anchor`` (above it when there is no room), on its screen."""
        self.adjustSize()
        below = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        x, y = below.x(), below.y()
        screen = anchor.screen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() - self.width()))
            if y + self.height() > area.bottom():
                y = anchor.mapToGlobal(QPoint(0, -self.height() - 4)).y()
        self.move(x, y)
        self.show()


class InfoTip(QToolButton):
    """The "i" icon of a field: tooltip and click show its note (see the module text)."""

    def __init__(self, text: NoteText = "", parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.setObjectName("infoTip")
        self.setIcon(icon("info", C["brand"], _ICON_PX))
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._fit()
        self._source: NoteText = text
        self._box: Optional[_NoteBox] = None
        self.clicked.connect(self.show_note)
        self.refresh()

    def _fit(self) -> None:
        """Icon, button and hover circle at the text size in use (:func:`fit_px`)."""
        side = fit_px(_BUTTON_PX)
        self.setIconSize(QSize(fit_px(_ICON_PX), fit_px(_ICON_PX)))
        self.setFixedSize(side, side)
        self.setStyleSheet(
            "QToolButton#infoTip { border: none; background: transparent; padding: 0; }"
            f"QToolButton#infoTip:hover, QToolButton#infoTip:focus {{ background: "
            f"{C['brand-soft']}; border-radius: {side // 2}px; }}"
        )

    def text_size_changed(self) -> None:
        """Follow a live text size change (:func:`gui.style.live.change_text_size`): the
        icon's size and an open note box."""
        self._fit()
        if self._box is not None and self._box.isVisible():
            self._box.set_note(self.note())

    def set_text(self, text: NoteText) -> None:
        """Use ``text`` (a string or a callable, see the module text) as the note."""
        self._source = text
        self.refresh()

    def note(self) -> str:
        """The note in the current language."""
        source = self._source
        return str(source() if callable(source) else source or "")

    def note_box(self) -> Optional[QFrame]:
        """The box a click shows (None before the first click)."""
        return self._box

    def refresh(self) -> None:
        """Show the note (again) in the current language: tooltip, open box, accessibility."""
        text = self.note()
        self.setToolTip(_rich(text) if text else "")
        self.setAccessibleName(QCoreApplication.translate("InfoTip", "Information"))
        self.setAccessibleDescription(text)
        if self._box is not None and self._box.isVisible():
            self._box.set_note(text)

    def show_note(self) -> None:
        """Show the note in a box below the icon (the same text as the tooltip)."""
        text = self.note()
        if not text:
            return
        if self._box is None:
            self._box = _NoteBox(self)
        self._box.set_note(text)
        self._box.show_below(self)

    def changeEvent(self, event):
        """Follow a change of language."""
        if event.type() == QEvent.Type.LanguageChange:
            self.refresh()
        super().changeEvent(event)


def with_info(caption: QWidget, tip: InfoTip, *, stretch: bool = True) -> QWidget:
    """``caption`` (a label or a check box) with its ``tip`` right after it, in one widget.

    The row (objectName ``infoRow``) is transparent: the application style paints a plain
    ``QWidget`` in the window colour, which showed as a grey strip on a white card.
    """
    row = QWidget()
    row.setObjectName("infoRow")
    row.setStyleSheet("QWidget#infoRow { background: transparent; }")
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addWidget(caption)
    layout.addWidget(tip, 0, Qt.AlignmentFlag.AlignVCenter)
    if stretch:
        layout.addStretch(1)
    return row


__all__ = ["InfoTip", "NoteText", "with_info"]
