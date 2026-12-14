# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared window breakpoints and grid helpers (SRP / OCP).

Dialogs keep their own column recipes. Width thresholds live here so a new
size class is added in one place; :func:`columns_for_width` gives the column count of
the forms that reflow their cards (batch T2).
"""

from __future__ import annotations

BP_DESKTOP = 1100
BP_LAPTOP = 780
BP_STACK = 980

QT_MAX = 16777215

_HEADER_MODE = {
    "desktop": "wide",
    "tablet": "medium",
    "mobile": "small",
}


def layout_mode(width: int, *, desktop: int = BP_DESKTOP, laptop: int = BP_LAPTOP) -> str:
    """Return ``desktop``, ``tablet`` (laptop width), or ``mobile`` (narrow)."""
    if width >= desktop:
        return "desktop"
    if width >= laptop:
        return "tablet"
    return "mobile"


def columns_for_width(width: int, need: int, max_columns: int = 3, spacing: int = 16) -> int:
    """How many columns of at least ``need`` px fit side by side into ``width`` px, with
    ``spacing`` px between them: 1 to ``max_columns`` (``need`` 0 or less: ``max_columns``).

    Used by :class:`gui.widgets.responsive_columns.ResponsiveColumns` (batch T2): the
    forms reflow by the width they get, not by fixed breakpoints, so a longer language or a
    larger text size moves the thresholds with the texts.
    """
    max_columns = max(1, int(max_columns))
    if need <= 0:
        return max_columns
    fit = (int(width) + int(spacing)) // (int(need) + int(spacing))
    return max(1, min(max_columns, fit))


def is_stacked(width: int, breakpoint: int = BP_STACK) -> bool:
    """Two-mode dialogs: wide until ``breakpoint``, then stacked."""
    return width < breakpoint


def header_mode(mode: str) -> str:
    """Return how the page header should wrap for this layout mode."""
    return _HEADER_MODE.get(mode, "wide")


def available_width(window, scroll=None, margin: int = 32) -> int:
    """Return the width the page content may use."""
    if scroll is not None:
        viewport = scroll.viewport()
        if viewport is not None and viewport.width() > 0:
            return viewport.width()
    return max(0, window.width() - margin)


def clear_grid(layout, span: int = 4) -> None:
    """Remove cells without destroying widgets so they can be re-parented."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(layout.parentWidget())
    for i in range(span):
        layout.setColumnStretch(i, 0)
        layout.setColumnMinimumWidth(i, 0)
        layout.setRowStretch(i, 0)
        layout.setRowMinimumHeight(i, 0)
