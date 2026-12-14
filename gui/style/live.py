# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Change the text size of the open windows at once (batch T3).

:func:`change_text_size` sets the size (:func:`gui.style.loader.set_text_size`), scales the
application font from its unscaled size (:func:`gui.style.loader.scale_app_font`), styles
the application again and then every widget from what the style helpers recorded on it:

- ``qssFiles`` (:func:`gui.style.apply_style`): its QSS files are loaded again;
- ``qssInline`` (:func:`gui.style.set_scaled_style`): its inline style is scaled again;
- ``fitHeight`` / ``fitWidth`` / ``fitSize`` (:func:`gui.style.fit_height` and the
  others): its fixed size is fitted again.

Then every widget with a ``text_size_changed()`` method gets that call, windows before
their children: a window rebuilds or re-arranges what the recorded properties do not
cover (the start page and the system pages are built again, the overview is arranged
again, the (i) icons take their new size).  Pending layout requests are processed before
the function returns; meanwhile the cursor is the wait cursor.  The web maps keep their own
CSS sizes, and a widget with a literal size of its own keeps it until it is built again.
The report does not depend on the setting.
"""

from __future__ import annotations

import logging

import shiboken6
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QApplication

from gui.style import loader

#: the files of the application's style sheet (``main.py``), used when the application has
#: a style sheet but no recorded file list
APP_STYLE_FILES = ("app.qss", "buttons.qss")
#: the method a widget implements to follow a change
HOOK = "text_size_changed"

_log = logging.getLogger(__name__)


def restyle(widget) -> None:
    """Style ``widget`` again at the text size in use, from the properties the style helpers
    recorded on it (module text); a widget without them is left as it is."""
    files = widget.property(loader.QSS_FILES)
    inline = widget.property(loader.QSS_INLINE)
    if files:
        widget.setStyleSheet(loader.load_style(*files))
    elif inline:
        widget.setStyleSheet(loader.scale_fonts(inline))
    height = widget.property(loader.FIT_HEIGHT)
    if height is not None:
        widget.setFixedHeight(loader.fit_px(height))
    width = widget.property(loader.FIT_WIDTH)
    if width is not None:
        widget.setFixedWidth(loader.fit_px(width))
    size = widget.property(loader.FIT_SIZE)
    if size:
        widget.setFixedSize(loader.fit_px(size[0]), loader.fit_px(size[1]))


def _restyle_app(app) -> None:
    """The application's own style sheet at the text size in use."""
    files = app.property(loader.QSS_FILES)
    if files:
        app.setStyleSheet(loader.load_style(*files))
    elif app.styleSheet():
        app.setStyleSheet(loader.load_style(*APP_STYLE_FILES))


def _depth(widget) -> int:
    """How many parents ``widget`` has (0 for a window without a parent)."""
    depth = 0
    parent = widget.parentWidget()
    while parent is not None:
        depth += 1
        parent = parent.parentWidget()
    return depth


def _hooked(widgets) -> list:
    """The widgets with a ``text_size_changed()`` method, windows before their children."""
    found = [widget for widget in widgets if callable(getattr(widget, HOOK, None))]
    return sorted(found, key=_depth)


def change_text_size(percent) -> bool:
    """Use ``percent`` (of the default text; the nearest of
    :data:`gui.style.loader.TEXT_SIZES`) for the open windows now and for every window built
    later (module text).  False when it is the size in use (nothing changes), else True."""
    size = loader.normalize_text_size(percent)
    if size == loader.text_size():
        return False
    loader.set_text_size(size)
    app = QApplication.instance()
    if app is None:
        return True
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        loader.scale_app_font(app)
        _restyle_app(app)
        widgets = list(app.allWidgets())
        for widget in widgets:
            restyle(widget)
        for widget in _hooked(widgets):
            # a window's hook may have deleted pages built before the change
            if not shiboken6.isValid(widget):
                continue
            try:
                getattr(widget, HOOK)()
            except Exception:  # pylint: disable=broad-exception-caught  # the others still follow
                _log.exception("text size: %s.%s failed", type(widget).__name__, HOOK)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
    finally:
        QApplication.restoreOverrideCursor()
    return True


__all__ = ["APP_STYLE_FILES", "HOOK", "change_text_size", "restyle"]
