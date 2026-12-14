# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The mouse wheel scrolls the page, not the value of a field the user has not selected.

Qt lets the wheel change a spin box, a combo box or a slider as soon as the mouse is over
it, so scrolling a long form changed values by accident.  :class:`WheelGuard`, installed on
the application once (``main.py``), passes the wheel of such a widget without keyboard
focus on to its parent (the page scrolls); after a click into the field (it has the focus)
the wheel changes its value as before.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import (
    QAbstractScrollArea,
    QAbstractSlider,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QScrollBar,
)


class WheelGuard(QObject):
    """Application event filter: the wheel over an unfocused value widget scrolls its
    parent instead (see the module text)."""

    def eventFilter(self, obj, event):  # noqa: N802 (Qt naming)
        if event.type() != QEvent.Type.Wheel:
            return False
        if isinstance(obj, QScrollBar) or not isinstance(
            obj, (QAbstractSpinBox, QComboBox, QAbstractSlider)
        ):
            return False
        if obj.hasFocus():
            return False
        # the nearest scroll area around the field scrolls instead (none: nothing happens)
        parent = obj.parentWidget()
        while parent is not None and not isinstance(parent, QAbstractScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            QApplication.sendEvent(parent.viewport(), event)
        return True


def install(app) -> WheelGuard:
    """Install the guard on ``app`` (kept as a child of the app)."""
    guard = WheelGuard(app)
    app.installEventFilter(guard)
    return guard


__all__ = ["WheelGuard", "install"]
