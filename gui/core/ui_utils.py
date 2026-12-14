# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Window-sizing helpers so windows adapt to whatever screen they open on.

Problem: dialogs used hardcoded sizes (e.g. 1400x850) that exceed small/laptop
screens, so parts ended up off-screen; one dialog forced ``showMaximized()``,
which stretches on large monitors.

Fix: :func:`fit_to_screen` chooses an *initial* size that fits the current
screen and centres the window. It never sets a maximum size, so the user can
still maximize. :func:`make_scrollable` wraps a dialog's content in a scroll
area so nothing is unreachable if the window is smaller than its content.

The app has one window (``gui.windows.app_shell``): the forms, results and report
are pages of the project window (``ProjectWindow.open_page``), so
:func:`setup_dialog` only makes them scroll; pop-ups are centred over the window.

Pop-ups (batch T3): :func:`setup_popup` gives a pop-up its size grip and maximize button,
fits and centres it over the app window, and :func:`place_on_show` does that again once it
is on screen, because the shown size can differ from the built one (a window whose layout
has height-for-width, e.g. word-wrapped labels, is made taller by the platform when it
shows).  :func:`popup_scroll` puts a page into a scroll area, which ends that
height-for-width (the Report details tabs).

High-DPI: call :func:`configure_high_dpi` before creating ``QApplication`` so
Windows scaling (100/125/150/200%) and mixed-DPI monitors stay sharp.
See https://doc.qt.io/qt-6/highdpi.html
"""

from __future__ import annotations

import shiboken6
from PySide6.QtWidgets import QDialog, QFrame, QScrollArea, QWidget, QVBoxLayout, QSizePolicy
from PySide6.QtGui import QGuiApplication, QCursor
from PySide6.QtCore import QEvent, QObject, QTimer, Qt


def configure_high_dpi() -> None:
    """Keep Qt from rounding the display scale."""
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )


def _current_screen():
    """The screen under the cursor (where a new window is likely to appear)."""
    screen = None
    try:
        screen = QGuiApplication.screenAt(QCursor.pos())
    except Exception:
        screen = None
    return screen or QGuiApplication.primaryScreen()


def fit_to_screen(win, frac: float = 0.9, min_w: int = 800, min_h: int = 560, over=None) -> None:
    """Set an initial size that fits the current screen, then centre the window.
    Does not set a maximum size. The designed size is kept when it fits;
    otherwise each dimension is capped to ``frac`` of the available area.
    Minimum sizes are themselves capped to the screen so small/high-DPI
    displays are not forced larger than the desktop.

    ``over``: a widget of the shown main window; the pop-up ``win`` is then centred
    over that window (on its screen, kept on the screen) instead of on the screen
    under the cursor.
    """
    host = over.window() if over is not None else None
    if host is not None and not host.isVisible():
        host = None
    screen = host.screen() if host is not None else _current_screen()
    if screen is None:
        return
    avail = screen.availableGeometry()
    max_w, max_h = avail.width(), avail.height()

    win.setMinimumSize(min(min_w, max_w), min(min_h, max_h))

    w, h = win.width(), win.height()
    w = min(w, int(max_w * frac))
    h = min(h, int(max_h * frac))
    w = max(w, min(min_w, max_w))
    h = max(h, min(min_h, max_h))
    w, h = min(w, max_w), min(h, max_h)

    win.resize(w, h)
    frame = win.frameGeometry()
    if host is None:
        frame.moveCenter(avail.center())
    else:
        frame.moveCenter(host.frameGeometry().center())
        frame.moveLeft(max(avail.left(), min(frame.left(), avail.right() + 1 - frame.width())))
        frame.moveTop(max(avail.top(), min(frame.top(), avail.bottom() + 1 - frame.height())))
    win.move(frame.topLeft())


def make_scrollable(dialog) -> None:
    """Wrap a dialog's existing content in a vertical scroll area.

    Lets tall content stay reachable when the window is smaller than the content.
    Safe no-op if the dialog has no layout or is already wrapped.
    """
    old_layout = dialog.layout()
    if old_layout is None:
        return
    if getattr(dialog, "_ui_scrollable", False):
        return

    # Move the existing layout (and its widgets) onto a container widget.
    container = QWidget()
    container.setLayout(old_layout)

    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(container)
    scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    outer = QVBoxLayout()
    outer.setContentsMargins(0, 0, 0, 0)
    outer.addWidget(scroll)
    dialog.setLayout(outer)
    dialog._ui_scrollable = True


def is_embedded(widget) -> bool:
    """``widget`` is shown as a page of the project window: an ancestor opens pages
    (``ProjectWindow.open_page``)."""
    parent = widget.parent()
    while parent is not None:
        if hasattr(parent, "open_page"):
            return True
        parent = parent.parent()
    return False


def setup_dialog(
    dialog,
    scrollable: bool = False,
    frac: float = 0.9,
    min_w: int = 800,
    min_h: int = 560,
    embedded: bool | None = None,
) -> None:
    """Scroll when needed, allow maximize, then fit the initial size to the screen.

    A form shown as a page of the project window (``embedded``; by default when an
    ancestor opens pages, see :func:`is_embedded`) becomes a plain widget that only
    scrolls: the window gives it its size and position, so it gets no size grip,
    window buttons, size, position or minimum size of its own.
    """
    if scrollable:
        make_scrollable(dialog)
    if embedded is None:
        embedded = is_embedded(dialog)
    if embedded:
        dialog.setWindowFlags(Qt.WindowType.Widget)
        return
    if isinstance(dialog, QDialog):
        dialog.setSizeGripEnabled(True)
        dialog.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
    fit_to_screen(dialog, frac=frac, min_w=min_w, min_h=min_h)


# ---------------------------------------------------------------------------
# Pop-ups: placed over the app window once they are on screen (batch T3)
# ---------------------------------------------------------------------------
def popup_scroll(widget) -> QScrollArea:
    """``widget`` in a frameless, resizable scroll area without a horizontal scroll bar.

    A scroll area has no height-for-width, so a pop-up holding it keeps the size it is
    given (a page of word-wrapped labels would else make the window taller when shown)."""
    area = QScrollArea()
    area.setObjectName("popupScroll")
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setWidget(widget)
    return area


class _PlaceOnShow(QObject):
    """The one-shot event filter of :func:`place_on_show` (a child of the dialog)."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self.setObjectName("placeOnShow")
        self._over = None
        self._size = (480, 360, 0.9)
        self._armed = False

    def arm(self, over, min_w, min_h, frac) -> None:
        """Place the dialog at its next show (with these arguments of :func:`fit_to_screen`)."""
        self._over = over
        self._size = (min_w, min_h, frac)
        self._armed = True
        self.parent().installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt API)
        """At the first show: place the dialog after Qt has shown it (next event-loop turn)."""
        if self._armed and event.type() == QEvent.Type.Show and watched is self.parent():
            self._armed = False
            watched.removeEventFilter(self)
            QTimer.singleShot(0, self, self._place)
        return False

    def _place(self) -> None:
        dialog = self.parent()
        if dialog is None or not dialog.isVisible():
            return
        over = self._over
        if over is not None and not shiboken6.isValid(over):
            over = None
        if over is None:
            over = dialog.parentWidget()
        min_w, min_h, frac = self._size
        fit_to_screen(dialog, frac=frac, min_w=min_w, min_h=min_h, over=over)


def place_on_show(dialog, *, over=None, min_w=480, min_h=360, frac=0.9) -> None:
    """Once ``dialog`` is shown (its next show, then not again), fit it to the screen and
    centre it over ``over``'s window (default: the dialog's parent) with
    :func:`fit_to_screen`, one event-loop turn after the show, when Qt and the platform have
    given it its shown size.  A second call before the show replaces the arguments."""
    direct = Qt.FindChildOption.FindDirectChildrenOnly
    placer = dialog.findChild(_PlaceOnShow, "placeOnShow", direct)
    if placer is None:
        placer = _PlaceOnShow(dialog)
    placer.arm(over, min_w, min_h, frac)


def setup_popup(dialog, *, over=None, min_w=480, min_h=360, frac=0.9) -> None:
    """Make ``dialog`` a pop-up of the app window: size grip and maximize button (a
    ``QDialog``), fitted to the screen and centred over ``over``'s window (default: its
    parent) now when it has a size of its own (``resize``), and again once it is shown
    (:func:`place_on_show`).  Unlike :func:`setup_dialog` it never asks
    :func:`is_embedded`: a pop-up's parent can be a page of the project window."""
    if isinstance(dialog, QDialog):
        dialog.setSizeGripEnabled(True)
        dialog.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
    if dialog.testAttribute(Qt.WidgetAttribute.WA_Resized):
        host = over if over is not None else dialog.parentWidget()
        fit_to_screen(dialog, frac=frac, min_w=min_w, min_h=min_h, over=host)
    place_on_show(dialog, over=over, min_w=min_w, min_h=min_h, frac=frac)


# ---------------------------------------------------------------------------
# Project metadata -> consistent window headers
# ---------------------------------------------------------------------------
def project_meta(widget) -> dict:
    """Find the active project's metadata by walking up the parent chain.

    Any ancestor (or the widget itself) that carries a ``project`` dict with a
    ``meta`` section supplies the values, so every dialog shows the real project
    name/customer/etc. instead of a placeholder.
    """
    w = widget
    seen = 0
    while w is not None and seen < 20:
        proj = getattr(w, "project", None)
        if isinstance(proj, dict) and isinstance(proj.get("meta"), dict):
            return proj["meta"]
        parent = w.parent() if hasattr(w, "parent") else None
        w = parent
        seen += 1
    return {}


def fill_project_header(grid_layout, widget) -> None:
    """Back-compat wrapper — implementation lives in ``gui.widgets.project_header``."""
    from gui.widgets.project_header import fill_project_header as _fill

    _fill(grid_layout, widget)
