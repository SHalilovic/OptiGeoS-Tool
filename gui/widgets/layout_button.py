# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A push button that holds a layout of labels (batch P1, PE-20b).

A ``QPushButton`` asks for the size of its own text and icon; a button whose text sits in
labels of a layout (an icon, a bold title, a caption: the action cards of the project
overview, the start page's cards) then asks for too little, and a fixed minimum width cut
the German "Zusammenfassung" to "Zusammenfassu".  :class:`LayoutButton` asks for the size
of its layout instead: its size hint is the layout's, its minimum the layout's minimum
(both at least ``min_width``), so a grid gives it the room its texts need and never
less.
"""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QPushButton

#: the narrowest a footer action card of the project overview is [px]
CARD_MIN_WIDTH = 180


class LayoutButton(QPushButton):
    """A QPushButton whose ``sizeHint`` / ``minimumSizeHint`` come from its layout (module
    text); ``min_width``: the width it asks for at least."""

    def __init__(self, parent=None, *, min_width: int = CARD_MIN_WIDTH):
        super().__init__(parent)
        self._min_width = max(0, int(min_width))

    def min_width(self) -> int:
        """The width the button asks for at least [px]."""
        return self._min_width

    def sizeHint(self):  # pylint: disable=invalid-name  # Qt override
        """The size of its layout (at least ``min_width`` wide); without a layout the
        button's own."""
        own = super().sizeHint()
        layout = self.layout()
        if layout is None:
            return QSize(max(own.width(), self._min_width), own.height())
        size = layout.totalSizeHint()
        return QSize(max(size.width(), self._min_width), max(size.height(), self.minimumHeight()))

    def minimumSizeHint(self):  # pylint: disable=invalid-name  # Qt override
        """The minimum of its layout (at least ``min_width`` wide): a layout never makes
        the button narrower than its labels need."""
        layout = self.layout()
        if layout is None:
            own = super().minimumSizeHint()
            return QSize(max(own.width(), self._min_width), own.height())
        size = layout.totalMinimumSize()
        return QSize(max(size.width(), self._min_width), size.height())


__all__ = ["CARD_MIN_WIDTH", "LayoutButton"]
