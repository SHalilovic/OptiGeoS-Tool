# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Cards of a form in 1, 2 or 3 columns by the width the form gets (batch T2).

:class:`ResponsiveColumns` holds keyed cards (the framed boxes of
:func:`gui.widgets.form_card.make_form_card`) and places them in vertical columns:

* each column is a :class:`QVBoxLayout` with a closing stretch, so a card keeps its natural
  height and nothing lines rows up across the columns;
* the column count follows the widget's own width (:func:`gui.core.layout.columns_for_width`):
  a column needs ``max(fit_px(min_column_width), widest card minimumSizeHint)``, so the
  thresholds move with the language and the text size of the settings;
* a dialog gives a *plan* per column count (which keys go into which column, in reading
  order); without one the cards are split into contiguous groups (:func:`default_plan`);
* the widget reports one column's width as its minimum width, so a scroll area around it can
  always shrink back to one column.

Placing never reparents, hides or shows a card: it only moves the cards between the columns,
and only when the count changes (``columns_changed`` is emitted then).

A drop-down in such a column can get narrower than its text: :func:`elide_combo` shows the
text from its start with "…" at the right and the whole text as the tooltip.
"""

from __future__ import annotations

from typing import Iterable, Mapping, Sequence

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QSizePolicy,
    QStyle,
    QStyleOptionComboBox,
    QStyleOptionFrame,
    QStylePainter,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from gui.core.layout import columns_for_width
from gui.style import fit_px


def default_plan(keys: Sequence[str], columns: int) -> list[list[str]]:
    """``keys`` in ``columns`` contiguous groups, in reading order; the first columns get the
    extra key (``default_plan(list("abcd"), 3) == [["a", "b"], ["c"], ["d"]]``)."""
    keys = list(keys)
    columns = max(1, int(columns))
    size, extra = divmod(len(keys), columns)
    plan, start = [], 0
    for i in range(columns):
        count = size + (1 if i < extra else 0)
        plan.append(keys[start:start + count])
        start += count
    return plan


def _plan_problem(plan: Sequence[Sequence[str]], keys: Iterable[str]) -> str:
    """Why ``plan`` does not place every key of ``keys`` exactly once ("" when it does)."""
    placed = [key for column in plan for key in column]
    wanted = list(keys)
    doubled = sorted({key for key in placed if placed.count(key) > 1})
    missing = [key for key in wanted if key not in placed]
    unknown = [key for key in placed if key not in wanted]
    parts = []
    if doubled:
        parts.append("placed twice: " + ", ".join(doubled))
    if missing:
        parts.append("missing: " + ", ".join(missing))
    if unknown:
        parts.append("unknown: " + ", ".join(unknown))
    return "; ".join(parts)


class ResponsiveColumns(QWidget):
    """Keyed cards in 1 to ``max_columns`` vertical columns (see the module text)."""

    #: the new column count, after the cards were placed
    columns_changed = Signal(int)

    def __init__(self, parent=None, *, min_column_width=420, max_columns=3, spacing=16):
        super().__init__(parent)
        self.setObjectName("responsiveColumns")
        self.setStyleSheet("QWidget#responsiveColumns { background: transparent; }")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._min_column_width = int(min_column_width)
        self._max_columns = max(1, int(max_columns))
        self._spacing = int(spacing)
        self._items: dict[str, QWidget] = {}  # key -> card, in reading order
        self._plans: dict[int, list[list[str]]] = {}
        self._columns = 0  # 0: not placed yet
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(0, 0, 0, 0)
        self._row.setSpacing(self._spacing)
        self._cols: list[QVBoxLayout] = []
        for _ in range(self._max_columns):
            column = QVBoxLayout()
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(self._spacing)
            column.addStretch(1)  # an empty column is empty: it takes no spacing
            self._row.addLayout(column, 0)
            self._cols.append(column)

    # --- cards and plans ---
    def add_item(self, widget: QWidget, key: str) -> QWidget:
        """Add the card ``widget`` under ``key`` (after the cards added before, in reading
        order) and return it."""
        key = str(key)
        if key in self._items:
            raise ValueError(f"ResponsiveColumns: the key {key!r} is used already")
        if widget.parent() is not self:
            widget.setParent(self)
        self._items[key] = widget
        self.relayout()
        return widget

    def set_plans(self, plans: Mapping[int, Sequence[Sequence[str]]]) -> None:
        """The cards of each column per column count, ``{n: [[key, …], …]}``.

        A plan must place every card exactly once in at most ``n`` columns (ValueError
        otherwise); a count without a plan uses :func:`default_plan`.
        """
        checked = {}
        for count, plan in dict(plans).items():
            count = int(count)
            columns = [[str(key) for key in column] for column in plan]
            if not 1 <= count <= self._max_columns or len(columns) > count:
                raise ValueError(
                    f"ResponsiveColumns: a plan for {count} column(s) has {len(columns)} "
                    f"(at most {self._max_columns} columns)"
                )
            problem = _plan_problem(columns, self._items)
            if problem:
                raise ValueError(f"ResponsiveColumns: the plan for {count} column(s): {problem}")
            checked[count] = columns
        self._plans = checked
        self.relayout()

    def keys(self) -> list[str]:
        """The keys of the cards, in reading order."""
        return list(self._items)

    def item(self, key: str) -> QWidget | None:
        """The card of ``key`` (None when there is none)."""
        return self._items.get(str(key))

    # --- state ---
    def columns(self) -> int:
        """The current column count (0 before the first placing)."""
        return self._columns

    def column_of(self, key_or_widget) -> int:
        """The column (0-based) a card is in, by key or widget; -1 when it is not placed."""
        widget = key_or_widget
        if isinstance(key_or_widget, str):
            widget = self._items.get(key_or_widget)
        if widget is None:
            return -1
        for i, column in enumerate(self._cols):
            if column.indexOf(widget) >= 0:
                return i
        return -1

    def column_width_needed(self) -> int:
        """The width one column needs: the floor (``min_column_width`` at the text size of
        the settings) or the widest card's minimum (its minimum size hint, or a minimum width
        set on it), whichever is larger."""
        need = fit_px(self._min_column_width)
        for widget in self._items.values():
            need = max(need, widget.minimumSizeHint().width(), widget.minimumWidth())
        return need

    def columns_for(self, width: int) -> int:
        """The column count at ``width`` px."""
        return columns_for_width(
            width, self.column_width_needed(), self._max_columns, self._spacing
        )

    # --- placing ---
    def relayout(self) -> None:
        """Place the cards again at the current width (after a card was added, a plan was
        set or the language changed); the first resize places them for the real width."""
        self._columns = 0
        self._place(self.columns_for(self.width()))

    def _plan(self, count: int) -> list[list[str]]:
        plan = self._plans.get(count)
        if plan is None or _plan_problem(plan, self._items):
            plan = default_plan(list(self._items), count)
        return plan

    def _place(self, count: int) -> None:
        """Put the cards into ``count`` columns (nothing to do when they are there)."""
        if count == self._columns or not self._items:
            return
        self._columns = count
        plan = self._plan(count)
        for column in self._cols:
            for widget in self._items.values():
                column.removeWidget(widget)
        for i, column in enumerate(self._cols):
            self._row.setStretch(i, 1 if i < count else 0)
            keys = plan[i] if i < len(plan) else []
            for pos, key in enumerate(keys):
                column.insertWidget(pos, self._items[key])
        self.updateGeometry()
        self.columns_changed.emit(count)

    # --- Qt ---
    def resizeEvent(self, event):
        """Place the cards for the new width."""
        super().resizeEvent(event)
        self._place(self.columns_for(event.size().width()))

    def changeEvent(self, event):
        """A new language changes the widths of the texts: place again once they are set."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange:
            QTimer.singleShot(0, self, self.relayout)

    def minimumSizeHint(self) -> QSize:
        """One column wide (a scroll area around the form can shrink back to one column),
        as high as the current placing needs."""
        hint = super().minimumSizeHint()
        return QSize(self.column_width_needed(), hint.height())


# --- drop-downs in a narrow column ----------------------------------------------------------
def _edit_text_rect(edit: QLineEdit, option: QStyleOptionFrame):
    """Where ``edit`` draws its text, as QLineEdit does: the contents less the text margins
    and 2 px on each side."""
    rect = edit.style().subElementRect(QStyle.SubElement.SE_LineEditContents, option, edit)
    return rect.marginsRemoved(edit.textMargins()).adjusted(2, 0, -2, 0)


def _combo_text_width(combo: QComboBox, option: QStyleOptionComboBox) -> int:
    """The width a non-editable ``combo`` has for its current text (the label keeps 1 px on
    each side of the edit field)."""
    field = combo.style().subControlRect(
        QStyle.ComplexControl.CC_ComboBox, option, QStyle.SubControl.SC_ComboBoxEditField, combo
    )
    return field.width() - 2


def combo_contents_width(combo: QComboBox) -> int:
    """The width ``combo`` needs to show its longest entry whole, without "…" (with the font
    and the padding of its style; for an editable drop-down those of its line edit)."""
    combo.ensurePolished()
    probe = 1000  # any width: the frame, the padding and the arrow do not depend on it
    option = QStyleOptionComboBox()
    combo.initStyleOption(option)
    option.rect = QRect(0, 0, probe, max(1, combo.height()))
    edit = combo.lineEdit() if combo.isEditable() else None
    if edit is None:
        room, metrics = _combo_text_width(combo, option), combo.fontMetrics()
    else:
        edit.ensurePolished()
        field = combo.style().subControlRect(
            QStyle.ComplexControl.CC_ComboBox,
            option,
            QStyle.SubControl.SC_ComboBoxEditField,
            combo,
        )
        frame = QStyleOptionFrame()
        edit.initStyleOption(frame)
        frame.rect = QRect(0, 0, field.width(), field.height())
        room, metrics = _edit_text_rect(edit, frame).width(), edit.fontMetrics()
    widest = max(
        (metrics.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0
    )
    return probe - room + widest


class _ElideFilter(QObject):
    """The event filter :func:`elide_combo` puts on a drop-down (on the line edit of an
    editable one): it paints the current text elided when it does not fit and shows the
    whole text as the tooltip then; a text that fits is left to Qt."""

    def __init__(self, combo: QComboBox, target: QWidget):
        super().__init__(target)
        self._combo = combo
        self._target = target

    def _texts(self):
        """``(whole text, text as shown, style option)`` of the target."""
        target = self._target
        if isinstance(target, QLineEdit):
            option = QStyleOptionFrame()
            target.initStyleOption(option)
            text = target.text()
            width = _edit_text_rect(target, option).width()
        else:
            option = QStyleOptionComboBox()
            target.initStyleOption(option)
            text = option.currentText
            width = _combo_text_width(target, option)
        shown = target.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, max(0, width))
        return text, shown, option

    def eventFilter(self, watched, event):
        """Paint the elided text, or show the whole text as the tooltip."""
        kind = event.type()
        if kind not in (QEvent.Type.Paint, QEvent.Type.ToolTip):
            return False
        text, shown, option = self._texts()
        if not text or shown == text:
            return False
        if kind == QEvent.Type.ToolTip:
            own = self._combo.toolTip()
            tip = text if not own or own == text else f"{text}\n\n{own}"
            QToolTip.showText(event.globalPos(), tip, self._target)
            return True
        if isinstance(self._target, QLineEdit):
            if self._target.hasFocus():
                return False  # while typing the line edit scrolls as usual
            self._paint_edit(self._target, option, shown)
        else:
            self._paint_combo(self._target, option, shown)
        return True

    @staticmethod
    def _paint_combo(combo: QComboBox, option: QStyleOptionComboBox, shown: str) -> None:
        """QComboBox.paintEvent with ``shown`` as the current text."""
        painter = QStylePainter(combo)
        painter.setPen(combo.palette().color(QPalette.ColorRole.Text))
        painter.drawComplexControl(QStyle.ComplexControl.CC_ComboBox, option)
        option.currentText = shown
        painter.drawControl(QStyle.ControlElement.CE_ComboBoxLabel, option)
        painter.end()

    @staticmethod
    def _paint_edit(edit: QLineEdit, option: QStyleOptionFrame, shown: str) -> None:
        """The panel of ``edit`` and ``shown`` where QLineEdit puts its text (no cursor)."""
        painter = QPainter(edit)
        edit.style().drawPrimitive(QStyle.PrimitiveElement.PE_PanelLineEdit, option, painter, edit)
        rect = _edit_text_rect(edit, option)
        metrics = edit.fontMetrics()
        group = QPalette.ColorGroup.Normal if edit.isEnabled() else QPalette.ColorGroup.Disabled
        painter.setPen(edit.palette().color(group, QPalette.ColorRole.Text))
        top = rect.y() + (rect.height() - metrics.height() + 1) // 2
        painter.drawText(QPoint(rect.x(), top + metrics.ascent()), shown)
        painter.end()


def elide_combo(combo: QComboBox) -> QComboBox:
    """Let ``combo`` show its current text from the start with "…" at the right when it is
    narrower than the text, and the whole text as its tooltip then (with its own tooltip, if
    it has one, below).  An editable drop-down does so while it has no focus (while typing it
    scrolls as usual); a choice from its list puts the cursor at the start of the name.  Call
    it once, after the drop-down was made editable or not; returns ``combo``."""
    target = combo.lineEdit() if combo.isEditable() else combo
    if target is None:
        return combo
    target.installEventFilter(_ElideFilter(combo, target))
    if target is not combo:
        combo.currentIndexChanged.connect(lambda _index: target.setCursorPosition(0))
    return combo


__all__ = ["ResponsiveColumns", "combo_contents_width", "default_plan", "elide_combo"]
