# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""A scroll area that fits its widget to the visible part (batch T3, shared in batch P1).

:class:`FitScrollArea` was ``project_window._FitScroll`` (the overview's middle part); the
demand window uses it for its page body since batch P1 (PE-16), so the footer with Save
stays below it and always visible.

A resizable ``QScrollArea`` sizes its widget by the widget's height for the viewport's
width.  Word-wrapped labels make that much taller than needed, so a page scrolled on short
windows although everything fitted at its minimum height.  :class:`FitScrollArea` gives the
widget the viewport's width and the larger of the viewport's height and the widget's own
minimum height, and fits it again when the viewport is resized and when the widget's layout
changes.  With ``keep_min_width`` the width is also at least the widget's minimum width (a
horizontal scroll bar then appears as needed instead of squeezing the page).
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QSize, QTimer
from PySide6.QtWidgets import QScrollArea


class FitScrollArea(QScrollArea):
    """The widget gets the viewport's width and the larger of the viewport's height and its
    own minimum height (see the module text).  ``keep_min_width``: the width is at least the
    widget's minimum width too (default: the viewport's width, as the project window's
    overview has it)."""

    def __init__(self, parent=None, *, keep_min_width: bool = False):
        super().__init__(parent)
        self.setWidgetResizable(False)
        self._fitting = False
        self._keep_min_width = bool(keep_min_width)

    def setWidget(self, widget):  # pylint: disable=invalid-name  # the Qt method it extends
        """Show ``widget`` and fit it (QScrollArea filters the widget's events: a layout
        change fits it again, :meth:`eventFilter`)."""
        super().setWidget(widget)
        self.fit()

    def fit(self):
        """Give the widget the viewport's width and at least its own minimum height."""
        widget = self.widget()
        if widget is None or self._fitting:
            return
        self._fitting = True
        try:
            viewport = self.viewport()
            minimum = widget.minimumSizeHint()
            width = viewport.width()
            if self._keep_min_width:
                width = max(width, minimum.width())
            height = max(viewport.height(), minimum.height())
            if widget.size() != QSize(width, height):
                widget.resize(width, height)
        finally:
            self._fitting = False

    def viewportEvent(self, event):  # pylint: disable=invalid-name  # Qt override
        """A resized viewport (the window, a scroll bar coming or going) fits the widget."""
        handled = super().viewportEvent(event)
        if event.type() == QEvent.Type.Resize:
            self.fit()
        return handled

    def eventFilter(self, obj, event):
        """A layout change of the widget (its minimum may differ now) fits it again."""
        if obj is self.widget() and event.type() == QEvent.Type.LayoutRequest:
            QTimer.singleShot(0, self, self.fit)
        return super().eventFilter(obj, event)


__all__ = ["FitScrollArea"]
