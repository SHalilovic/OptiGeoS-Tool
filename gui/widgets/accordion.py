# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTransform
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget
from gui.widgets.icons import icon_pixmap


class Accordion(QWidget):
    def __init__(self, parent=None, *, exclusive: bool = True):
        super().__init__(parent)
        self.setObjectName("accordion")
        self._exclusive = exclusive
        self._items: list[AccordionItem] = []
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)

    def add_item(
        self,
        title: str,
        content: QWidget,
        *,
        expanded: bool = False,
        trailing: QWidget | None = None,
    ) -> "AccordionItem":
        """Append one collapsible section and return it."""
        item = AccordionItem(title, content, trailing=trailing)
        self._items.append(item)
        self._layout.addWidget(item)
        item.expanded_changed.connect(lambda open, source=item: self._on_expanded(source, open))
        if expanded:
            item.set_expanded(True)
        return item

    def items(self) -> list["AccordionItem"]:
        """Return the sections in this accordion."""
        return list(self._items)

    def _on_expanded(self, source: "AccordionItem", open: bool) -> None:
        if not open or not self._exclusive:
            return
        for item in self._items:
            if item is not source and item.is_expanded():
                item.set_expanded(False)


class _Header(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("accordionHeader")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        """Emit a click when the header is released."""
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class AccordionItem(QFrame):
    """One collapsible panel. The body is whatever widget the caller passes."""

    expanded_changed = Signal(bool)

    def __init__(self, title: str, content: QWidget, trailing: QWidget | None = None):
        super().__init__()
        self.setObjectName("accordionItem")
        self._open = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self._header = _Header()
        self._header.clicked.connect(self.toggle)
        row = QHBoxLayout(self._header)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(10)

        self._chevron = QLabel()
        self._chevron.setObjectName("accordionChevron")
        self._title = QLabel(title)
        self._title.setObjectName("accordionTitle")
        self._title.setWordWrap(True)  # a long system name wraps instead of widening the card
        row.addWidget(self._chevron, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self._title, 1)
        if trailing is not None:
            row.addWidget(trailing, 0, Qt.AlignmentFlag.AlignVCenter)

        self._content = content
        self._content.setObjectName("accordionBody")
        self._content.setVisible(False)

        layout.addWidget(self._header)
        layout.addWidget(self._content)
        self._paint_chevron()

    def is_expanded(self) -> bool:
        """Return whether this section is open."""
        return self._open

    def set_expanded(self, open: bool) -> None:
        """Open or close this section."""
        open = bool(open)
        if open == self._open:
            return
        self._open = open
        self._content.setVisible(open)
        self.setProperty("open", "true" if open else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        self._paint_chevron()
        self.expanded_changed.emit(open)

    def toggle(self) -> None:
        """Open this section if it is closed, and close it if it is open."""
        self.set_expanded(not self._open)

    def _paint_chevron(self) -> None:
        pixmap = icon_pixmap("chevron-right", "#475569", 14)
        if self._open:
            pixmap = pixmap.transformed(
                QTransform().rotate(90), Qt.TransformationMode.SmoothTransformation
            )
        self._chevron.setPixmap(pixmap)
