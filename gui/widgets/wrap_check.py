# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check boxes whose text wraps (batch T3).

A ``QCheckBox`` draws its text on one line and cannot wrap it, so a long text sets the
minimum width of its window (the parameter forms scrolled sideways, the right panel of the
Simulation results window was cut).  Here the box keeps only its square and the text is a
word-wrapped label next to it, :class:`CheckText`, which acts as the box's own text: a
click on it toggles the box (when the box is enabled), it is greyed with the box, and the
box's accessible name is its text.

- :func:`wrap_check` makes a new row ``(row, box, label)``.  With ``owner`` and ``source``
  the label shows ``source`` translated in the owner's context (``bind``, so it follows a
  language change; a literal ``source`` is a translation source like ``bind``'s); with
  ``text`` it shows that text as it is (a name typed by the user).
- :func:`wrap_check_row` wraps an existing box: its object name, signals and state stay, its
  text (and its ``bind`` source) moves to the label, and a box that already sits in a layout
  is replaced there by the row.  An optional (i) ends the row, right after the text.

The rows draw the text in the box's own font and colours (read from the box whenever its
style changes, so the forms' QSS rules for the box keep working, also after a live text
size change), keep their background transparent, and hide with the box
(``box.setVisible(False)`` hides the whole row).
"""

from __future__ import annotations

from PySide6.QtCore import QChildEvent, QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from gui.core.i18n import bind

# dynamic properties the rows' style rules select
_ROW_PROPERTY = "checkRow"
_TEXT_PROPERTY = "checkText"
# the properties bind() leaves on a widget (gui.core.i18n)
_BIND_PROPERTIES = ("i18n", "i18nCtx", "i18nHow")
_SPACING = 6


def _explicitly_hidden(widget) -> bool:
    """``widget`` was hidden with ``hide()`` / ``setVisible(False)`` (not only by a hidden
    parent or because it was never shown)."""
    return widget.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide) and (
        widget.testAttribute(Qt.WidgetAttribute.WA_WState_Hidden)
    )


class CheckText(QLabel):
    """The wrapped text of a check box (see the module text): word wrap, plain text, a
    pointing hand; a left click toggles the box when it is enabled; the label is enabled
    with the box; its size hint is the text on one line (a wrapped label would ask for
    about half of it), so a layout wraps it only when the space is narrower."""

    def __init__(self, box, text=""):
        super().__init__()
        self._box = box
        self.setProperty(_TEXT_PROPERTY, True)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setEnabled(box.isEnabled())
        box.installEventFilter(self)
        if text:
            self.setText(text)

    def box(self) -> QCheckBox:
        """The check box this text belongs to."""
        return self._box

    def setText(self, text):  # noqa: N802 (Qt API)
        """Show ``text`` and give it to the box as its accessible name."""
        super().setText(text)
        self._box.setAccessibleName(self.text())

    def sizeHint(self):  # noqa: N802 (Qt API)
        """As wide as the text on one line, as high as that line."""
        hint = super().sizeHint()
        metrics = self.fontMetrics()
        lines = self.text().split("\n")
        margins = self.contentsMargins()
        width = (
            max(metrics.horizontalAdvance(line) for line in lines)
            + 2 * self.margin()
            + margins.left()
            + margins.right()
            + 4
        )
        height = super().heightForWidth(width)
        return QSize(max(hint.width(), width), height if height > 0 else hint.height())

    def mousePressEvent(self, event):  # noqa: N802 (Qt API)
        """A left click toggles the box (as a click on its own text would)."""
        if event.button() == Qt.MouseButton.LeftButton and self._box.isEnabled():
            self._box.click()
            event.accept()
            return
        super().mousePressEvent(event)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt API)
        """Enabled and disabled with the box."""
        if watched is self._box and event.type() == QEvent.Type.EnabledChange:
            self.setEnabled(self._box.isEnabled())
        return False


class _CheckRow(QWidget):
    """A row: the box (top), its :class:`CheckText`, an optional (i) (module text)."""

    def __init__(self, box, label, tip=None):
        super().__init__()
        self._box = box
        self._label = label
        self._tip = tip
        # _mirror sets this row's style, which styles the box again: changes of the box
        # meanwhile are followed one event-loop turn later (no recursion)
        self._mirroring = False
        self._mirror_pending = False
        self.setProperty(_ROW_PROPERTY, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(_SPACING)
        # the box (and the tip) in a column of its own: a top margin centres it on the first
        # line of the text (_mirror)
        self._columns = []
        layout.addLayout(self._column(box))
        label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        if tip is None:
            layout.addWidget(label, 1)
        else:
            # the text only as wide as it needs, the tip right after it
            label.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
            layout.addWidget(label)
            layout.addLayout(self._column(tip))
            layout.addStretch(1)
        box.installEventFilter(self)
        self._mirror()

    def _column(self, widget) -> QVBoxLayout:
        column = QVBoxLayout()
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(widget)
        column.addStretch(1)
        self._columns.append((widget, column))
        return column

    def _mirror_later(self) -> None:
        """:meth:`_mirror` on the next event-loop turn (once, however often it is asked)."""
        if not self._mirror_pending:
            self._mirror_pending = True
            QTimer.singleShot(0, self, self._mirror_now)

    def _mirror_now(self) -> None:
        self._mirror_pending = False
        self._mirror()

    def _mirror(self) -> None:
        """Draw the text in the box's font and colours; centre the box and the tip on the
        first line of the text."""
        if self._mirroring:
            self._mirror_later()
            return
        self._mirroring = True
        try:
            self._apply_mirror()
        finally:
            self._mirroring = False

    def _apply_mirror(self) -> None:
        box = self._box
        font = box.font()
        palette = box.palette()
        families = [name for name in font.families() if name] or [font.family()]
        family = ", ".join('"' + name.replace('"', "") + '"' for name in families)
        if font.pixelSize() > 0:
            size = f"{font.pixelSize()}px"
        else:
            size = f"{font.pointSizeF():g}pt"
        weight = int(getattr(font.weight(), "value", font.weight()))
        style = "italic" if font.italic() else "normal"
        role = QPalette.ColorRole.WindowText
        normal = palette.color(QPalette.ColorGroup.Active, role).name()
        disabled = palette.color(QPalette.ColorGroup.Disabled, role).name()
        text_rule = f'QLabel[{_TEXT_PROPERTY}="true"]'
        sheet = (
            f'QWidget[{_ROW_PROPERTY}="true"] {{ background: transparent; }}'
            f"{text_rule} {{ background: transparent; font-family: {family}; "
            f"font-size: {size}; font-weight: {weight}; font-style: {style}; color: {normal}; }}"
            f"{text_rule}:disabled {{ color: {disabled}; }}"
        )
        if sheet != self.styleSheet():
            self.setStyleSheet(sheet)
        line = QFontMetrics(font).height()
        for widget, column in self._columns:
            pad = max(0, (line - widget.sizeHint().height()) // 2)
            column.setContentsMargins(0, pad, 0, 0)

    def event(self, event):
        """Follow the box's style once it is polished."""
        if (
            event.type() == QEvent.Type.ChildPolished
            and isinstance(event, QChildEvent)
            and event.child() is self._box
        ):
            self._mirror()
        return super().event(event)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt API)
        """Hidden and shown with the box; the box's font and colours follow its style."""
        if watched is self._box:
            kind = event.type()
            if kind == QEvent.Type.HideToParent:
                self.setVisible(False)
            elif kind == QEvent.Type.ShowToParent:
                self.setVisible(True)
            elif kind in (QEvent.Type.FontChange, QEvent.Type.PaletteChange):
                # sent while Qt styles the box again (also half-way, with the default
                # palette): read the box once that is done
                self._mirror_later()
        return False


def wrap_check(owner=None, source=None, text="") -> tuple[QWidget, QCheckBox, CheckText]:
    """A new row ``(row, box, label)``: a ``QCheckBox`` without text, aligned to the top, and
    its :class:`CheckText` (stretch 1), 6 px apart.  With ``owner`` and ``source`` the label
    is ``bind``-ed (the owner's class is the translation context); else it shows ``text``.
    The box's accessible name is the label's text."""
    box = QCheckBox()
    label = CheckText(box)
    label.setObjectName("checkText")
    if owner is not None and source:
        bind(owner, label, source)
    elif text:
        label.setText(text)
    return _CheckRow(box, label), box, label


def _holding_layout(widget):
    """The layout of ``widget``'s parent that holds ``widget`` (None when none does)."""
    parent = widget.parentWidget()
    layout = parent.layout() if parent is not None else None
    if layout is None:
        return None
    stack = [layout]
    while stack:
        current = stack.pop()
        if current.indexOf(widget) >= 0:
            return current
        for index in range(current.count()):
            child = current.itemAt(index).layout()
            if child is not None:
                stack.append(child)
    return None


def wrap_check_row(box, *, tip=None) -> QWidget:
    """Wrap the existing ``box`` in a row (see the module text) and return the row.

    The box keeps its object name, signals and state; its text moves to a
    :class:`CheckText` (object name ``<box name>Text``) and the box's text is cleared; ``bind``
    properties of the box's text (``i18n``, ``i18nCtx``, ``i18nHow``) move with it, so the
    label follows a language change; the box's tooltip is the label's too.  A box already
    in a layout is replaced there by the row.  ``tip`` (an :class:`InfoTip`) ends the row.
    """
    hidden = _explicitly_hidden(box)
    label = CheckText(box)
    label.setObjectName(f"{box.objectName()}Text" if box.objectName() else "checkText")
    if box.property("i18n") and (box.property("i18nHow") or "text") == "text":
        for name in _BIND_PROPERTIES:
            label.setProperty(name, box.property(name))
            box.setProperty(name, None)
    label.setText(box.text())
    box.setText("")
    if box.toolTip():
        label.setToolTip(box.toolTip())
    holder = _holding_layout(box)
    if holder is None:
        row = _CheckRow(box, label, tip)
    else:
        row = _replace(holder, box, label, tip)
    if hidden:
        row.setVisible(False)
    return row


def _replace(holder, box, label, tip) -> QWidget:
    """A row for ``box`` in the place ``box`` has in the layout ``holder`` (a placeholder
    keeps the place while the row takes the box, so Qt never sees the box in two layouts)."""
    placeholder = QWidget()
    holder.replaceWidget(box, placeholder)
    row = _CheckRow(box, label, tip)
    holder.replaceWidget(placeholder, row)
    placeholder.hide()
    placeholder.deleteLater()
    return row


__all__ = ["CheckText", "wrap_check", "wrap_check_row"]
