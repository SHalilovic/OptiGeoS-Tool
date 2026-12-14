# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Colours, QSS files and the text size of the app (:mod:`gui.style.loader`); the live text
size change is :func:`gui.style.live.change_text_size`; the light palette whatever the
system's colour scheme (:func:`force_light_palette`, batch P1 B-10)."""

from PySide6.QtCore import Qt

from gui.style.colors import C, colors
from gui.style.loader import (
    TEXT_SIZES,
    apply_style,
    chart_pt,
    fit_height,
    fit_px,
    fit_size,
    fit_width,
    load_style,
    scale_app_font,
    scale_fonts,
    scale_px,
    set_scaled_style,
    set_text_size,
    text_scale,
    text_size,
)


def force_light_palette(app) -> None:
    """Keep the app light in a dark Windows colour scheme: the light scheme (Qt 6.8 and
    later) and the style's own light palette for ``app``.  The app's style sheets paint
    most surfaces light, but Fusion takes the rest (links, check boxes, table rows) from
    the system palette: light-cyan links on white in the manual were the result."""
    hints = app.styleHints()
    if hasattr(hints, "setColorScheme"):
        hints.setColorScheme(Qt.ColorScheme.Light)
    app.setPalette(app.style().standardPalette())


__all__ = [
    "C",
    "colors",
    "TEXT_SIZES",
    "apply_style",
    "chart_pt",
    "fit_height",
    "fit_px",
    "fit_size",
    "fit_width",
    "force_light_palette",
    "load_style",
    "scale_app_font",
    "scale_fonts",
    "scale_px",
    "set_scaled_style",
    "set_text_size",
    "text_scale",
    "text_size",
]
