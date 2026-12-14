# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The chart toolbar of the results, demand and live optimization windows: every chart
behaves the same.

Buttons: Reset view, Pan, Zoom (to a rectangle), Zoom in, Zoom out, Crop and Save (PNG,
SVG or PDF).
Crop is one rectangle: the chart then shows only that part and stays so (nothing is
saved; Save writes the chart as it is shown, so a cropped chart is saved cropped).
On the chart itself the mouse wheel zooms around the pointer and a double-click shows
the whole chart again.  Over a part of the canvas without a chart the wheel scrolls
the page, as before.

Reset view goes back to the chart as its window last drew it: when the window draws
the chart again (another period, other curves, other values), that drawing becomes
the view to go back to.

:func:`quiet_canvases` drops the drawing a closing page still has queued (batch T3).
"""

from __future__ import annotations

import weakref

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.widgets import RectangleSelector
from PySide6.QtCore import QEvent, QSize, Qt, QT_TRANSLATE_NOOP
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QSizePolicy

from gui.core.i18n import bind


class ChartToolbar(NavigationToolbar2QT):
    """Toolbar with Reset view, Pan, Zoom, Zoom in, Zoom out, Crop (without saving) and Save,
    plus mouse-wheel zoom around the pointer and double-click reset on the chart (see the
    module text)."""

    _ZOOM_IN_FACTOR = 0.8
    # one wheel notch shows 85 % of the view; a touchpad's large steps count at most 3 notches
    _WHEEL_FACTOR = 0.85
    _MAX_WHEEL_STEPS = 3.0

    # (text, tooltip, Matplotlib icon, method); the tooltips are shown translated
    toolitems = (
        (
            QT_TRANSLATE_NOOP("ChartToolbar", "Reset view"),
            QT_TRANSLATE_NOOP(
                "ChartToolbar", "Show the whole chart again (or double-click the chart)"
            ),
            "home",
            "home",
        ),
        (
            QT_TRANSLATE_NOOP("ChartToolbar", "Pan"),
            QT_TRANSLATE_NOOP("ChartToolbar", "Move the chart: drag it with the mouse"),
            "move",
            "pan",
        ),
        (
            QT_TRANSLATE_NOOP("ChartToolbar", "Zoom"),
            QT_TRANSLATE_NOOP(
                "ChartToolbar",
                "Zoom to a rectangle: drag over the part to show. "
                "The mouse wheel zooms around the pointer.",
            ),
            "zoom_to_rect",
            "zoom",
        ),
        (
            QT_TRANSLATE_NOOP("ChartToolbar", "Zoom in"),
            QT_TRANSLATE_NOOP("ChartToolbar", "Zoom in"),
            "zoom_to_rect",
            "zoom_in",
        ),
        (
            QT_TRANSLATE_NOOP("ChartToolbar", "Zoom out"),
            QT_TRANSLATE_NOOP("ChartToolbar", "Zoom out"),
            "zoom_to_rect",
            "zoom_out",
        ),
        (
            QT_TRANSLATE_NOOP("ChartToolbar", "Crop"),
            QT_TRANSLATE_NOOP(
                "ChartToolbar",
                "Crop: drag a rectangle; the chart then shows only that part "
                "(Save writes it as shown)",
            ),
            "zoom_to_rect",
            "crop",
        ),
        (
            QT_TRANSLATE_NOOP("ChartToolbar", "Save"),
            QT_TRANSLATE_NOOP("ChartToolbar", "Save the chart (PNG, SVG or PDF)"),
            "filesave",
            "save_figure",
        ),
    )

    def __init__(self, canvas, parent, coordinates=True, message_label=None):
        # message_label: a QLabel outside the toolbar that shows the cursor text instead of
        # the toolbar's own (it cannot fall into the toolbar's "››" overflow; batch P3, S077)
        super().__init__(canvas, parent, coordinates=coordinates and message_label is None)
        self._message_label = message_label
        self.setContentsMargins(0, 0, 0, 0)
        self.setStyleSheet(
            "QToolBar { border: none; padding: 0; margin: 0; spacing: 2px; "
            "background: transparent; }"
            "QToolButton { padding: 0; margin: 0; }"
        )
        bar_layout = self.layout()
        if bar_layout is not None:
            bar_layout.setContentsMargins(0, 0, 0, 0)
            bar_layout.setSpacing(2)

        self._cropper: RectangleSelector | None = None
        self._cropping = False
        # the axes (weakly) and their callback registries when the view history was
        # last written: another axes or a new registry (the axes was cleared) means the
        # window drew the chart again
        self._seen = []

        icon_size = self.iconSize().width() or 20
        drawn = {
            "zoom_in": _zoom_icon(icon_size, zoom_in=True),
            "zoom_out": _zoom_icon(icon_size, zoom_in=False),
            "crop": _crop_icon(icon_size),
            "save_figure": _save_icon(icon_size),
        }
        for _text, tooltip, _image, method in self.toolitems:
            action = self._actions.get(method)
            if action is None:
                continue
            if method in drawn:
                action.setIcon(drawn[method])
            bind(self, action, tooltip, how="tooltip")

        canvas.mpl_connect("scroll_event", self._on_scroll)
        canvas.mpl_connect("button_press_event", self._on_press)
        canvas.installEventFilter(self)

    def set_message(self, s):
        """The cursor text: in ``message_label`` when the toolbar has one, else Matplotlib's."""
        label = getattr(self, "_message_label", None)
        if label is not None:
            label.setText(s)
            return
        super().set_message(s)

    # ------------------------------------------------------------ view history
    def push_current(self):
        """Record the current view (Matplotlib's history) and the axes it belongs to."""
        super().push_current()
        self._seen = [(weakref.ref(ax), ax.callbacks) for ax in self.canvas.figure.axes]

    def _history_stale(self) -> bool:
        """True when there is no view history or the window drew the chart again since."""
        if self._nav_stack() is None:
            return True
        axes = self.canvas.figure.axes
        if len(axes) != len(self._seen):
            return True
        return any(
            ref() is not ax or ax.callbacks is not callbacks
            for (ref, callbacks), ax in zip(self._seen, axes)
        )

    def _sync_history(self) -> None:
        """Start a new history at the chart as drawn when the window drew it again."""
        if self._history_stale():
            self._nav_stack.clear()
            self.push_current()

    def home(self, *args):
        """Show the chart as its window last drew it."""
        if self._history_stale():
            # the chart was drawn again and not moved since: it is the whole chart
            self._sync_history()
            return
        super().home(*args)

    def back(self, *args):
        """The previous view (none after the window drew the chart again)."""
        if self._history_stale():
            self._sync_history()
            return
        super().back(*args)

    def forward(self, *args):
        """The next view (none after the window drew the chart again)."""
        if self._history_stale():
            self._sync_history()
            return
        super().forward(*args)

    def press_pan(self, event):
        """Start moving the chart; the view before it is kept for Reset view."""
        self._sync_history()
        super().press_pan(event)

    def press_zoom(self, event):
        """Start a rectangle zoom; the view before it is kept for Reset view."""
        self._sync_history()
        super().press_zoom(event)

    def pan(self, *args):
        """Toggle Pan (an armed crop ends)."""
        if self._cropping:
            self._stop_crop()
        super().pan(*args)

    def zoom(self, *args):
        """Toggle the rectangle zoom (an armed crop ends)."""
        if self._cropping:
            self._stop_crop()
        super().zoom(*args)

    # ------------------------------------------------------------- zooming
    def _chart_axes(self):
        """The axes of the figure that can be zoomed (no colour bar, no empty hint axes)."""
        return [
            ax
            for ax in self.canvas.figure.axes
            if ax.get_navigate()
            and ax.get_visible()
            and ax.axison
            and getattr(ax, "_colorbar", None) is None
        ]

    def _chart_axes_at(self, x, y):
        """The zoomable axes under the display point (``x``, ``y``)."""
        if x is None or y is None:
            return []
        return [ax for ax in self._chart_axes() if ax.bbox.contains(x, y)]

    def _scale(self, axes, factor, center=None):
        """Scale the view of ``axes`` by ``factor`` (below 1 zooms in) around the display
        point ``center`` (None: around the middle of each view).  Shared axes are scaled
        once."""
        done_x, done_y = [], []
        for ax in axes:
            point = None if center is None else ax.transData.inverted().transform(center)
            if not any(ax.get_shared_x_axes().joined(ax, other) for other in done_x):
                ax.set_xlim(
                    *_zoomed(
                        ax.get_xlim(),
                        factor,
                        ax.xaxis.get_transform(),
                        None if point is None else point[0],
                    )
                )
                done_x.append(ax)
            if not any(ax.get_shared_y_axes().joined(ax, other) for other in done_y):
                ax.set_ylim(
                    *_zoomed(
                        ax.get_ylim(),
                        factor,
                        ax.yaxis.get_transform(),
                        None if point is None else point[1],
                    )
                )
                done_y.append(ax)

    def zoom_in(self, *args) -> None:
        """Zoom the chart in around its center."""
        del args
        self._zoom_by(self._ZOOM_IN_FACTOR)

    def zoom_out(self, *args) -> None:
        """Zoom the chart out around its center."""
        del args
        self._zoom_by(1 / self._ZOOM_IN_FACTOR)

    def _zoom_by(self, factor: float) -> None:
        """Scale every chart of the figure around its center. A factor below 1 zooms in."""
        axes = self._chart_axes()
        if not axes:
            return
        self._sync_history()
        self._scale(axes, factor)
        self.push_current()
        self.canvas.draw_idle()

    def _on_scroll(self, event) -> None:
        """Mouse wheel on a chart: zoom around the pointer (wheel up zooms in)."""
        if self._cropping:
            return
        axes = self._chart_axes_at(event.x, event.y)
        if not axes:
            return
        step = max(-self._MAX_WHEEL_STEPS, min(self._MAX_WHEEL_STEPS, float(event.step or 0)))
        if not step:
            return
        self._sync_history()
        self._scale(axes, self._WHEEL_FACTOR**step, (event.x, event.y))
        self.push_current()
        self.canvas.draw_idle()

    def _on_press(self, event) -> None:
        """Double-click on a chart: show the whole chart again."""
        if (
            getattr(event, "dblclick", False)
            and event.button == 1
            and not self._cropping
            and self._chart_axes_at(event.x, event.y)
        ):
            self.home()

    def eventFilter(self, watched, event):
        """A wheel over the canvas but not over a chart scrolls the page behind it."""
        if watched is self.canvas and event.type() == QEvent.Type.Wheel:
            x, y = self.canvas.mouseEventCoords(event)
            if self._cropping or not self._chart_axes_at(x, y):
                event.ignore()  # the canvas does not take it; its parents may
                return True
        return super().eventFilter(watched, event)

    # ------------------------------------------------------------- cropping
    def crop(self, *args) -> None:
        """Start or stop one-shot chart cropping."""
        del args
        if self._cropping:
            self._stop_crop()
            return

        if self.mode.name == "ZOOM":
            self.zoom()
        elif self.mode.name == "PAN":
            self.pan()

        axes = self._chart_axes() or self.canvas.figure.axes
        if not axes:
            return
        # the largest chart of the figure (a colour bar or a side panel is not cropped)
        self._start_crop(max(axes, key=lambda ax: ax.bbox.width * ax.bbox.height))

    def _start_crop(self, axes) -> None:
        """Create and activate the one-shot crop selector."""
        self._sync_history()
        self._cropper = RectangleSelector(
            axes,
            self._apply_crop,
            useblit=True,
            button=[1],
            minspanx=0,
            minspany=0,
            spancoords="data",
            interactive=False,
        )

        self._cropping = True
        self.set_message("crop")

    def _apply_crop(self, start, end) -> None:
        """Show only the selected data region; it stays on screen (nothing is saved)."""
        if (
            start.inaxes is None
            or end.inaxes is None
            or start.inaxes is not end.inaxes
            or start.xdata is None
            or end.xdata is None
            or start.ydata is None
            or end.ydata is None
        ):
            return

        x_limits = sorted((start.xdata, end.xdata))
        y_limits = sorted((start.ydata, end.ydata))

        if x_limits[0] == x_limits[1] or y_limits[0] == y_limits[1]:
            return

        axes = start.inaxes
        axes.set_xlim(*x_limits)
        axes.set_ylim(*y_limits)

        self._stop_crop()
        self.push_current()  # Reset view goes back from the crop as well
        # drawn once Matplotlib's release handler has returned: the selector blits its own
        # picture right after this call (batch P1, B-03)
        self.canvas.draw_idle()

    def _stop_crop(self) -> None:
        """Deactivate and clean up the current crop selector."""
        selector = self._cropper
        self._cropper = None
        self._cropping = False

        if selector is not None:
            selector.set_active(False)
            selector.disconnect_events()
            # the picture saved before the crop: the selector's last update after the
            # release would paint it back over the cropped chart (B-03: the axes showed the
            # new ticks over the old curves)
            selector.background = None

        self.set_message("")


def _zoomed(limits, factor: float, scale, center=None):
    """``limits`` scaled by ``factor`` around ``center`` (a data value; None: their middle),
    measured on the axis scale ``scale`` (linear, log, …).  Unchanged when the scale
    cannot place them (for example a value at or below 0 on a log axis)."""
    values = [limits[0], limits[1]] + ([] if center is None else [center])
    low, high, *rest = np.ravel(scale.transform(np.reshape(values, (-1, 1))))
    middle = rest[0] if rest else (low + high) / 2
    if not np.all(np.isfinite([low, high, middle])):
        return tuple(limits)
    scaled = [middle + (low - middle) * factor, middle + (high - middle) * factor]
    new = np.ravel(scale.inverted().transform(np.reshape(scaled, (-1, 1))))
    if not np.all(np.isfinite(new)) or new[0] == new[1]:
        return tuple(limits)
    return float(new[0]), float(new[1])


def _zoom_icon(size: int, zoom_in: bool) -> QIcon:
    """Magnifying glass with a plus or a minus."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#000000"), 2))
    radius = max(4, size // 3)
    center = radius + 2
    painter.drawEllipse(2, 2, radius * 2, radius * 2)
    painter.drawLine(center + radius - 1, center + radius - 1, size - 2, size - 2)
    painter.drawLine(center - radius // 2, center, center + radius // 2, center)
    if zoom_in:
        painter.drawLine(center, center - radius // 2, center, center + radius // 2)
    painter.end()
    return QIcon(pixmap)


def _crop_icon(size: int) -> QIcon:
    """Create a simple crop icon for the toolbar."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setPen(QPen(QColor("#000000"), 2))

    margin = max(2, size // 6)
    arm = max(4, size // 3)

    corners = (
        (margin, margin, arm, arm),
        (size - margin, margin, -arm, arm),
        (margin, size - margin, arm, -arm),
        (size - margin, size - margin, -arm, -arm),
    )

    for x_pos, y_pos, x_arm, y_arm in corners:
        painter.drawLine(x_pos, y_pos, x_pos + x_arm, y_pos)
        painter.drawLine(x_pos, y_pos, x_pos, y_pos + y_arm)

    painter.end()
    return QIcon(pixmap)


def _save_icon(size: int) -> QIcon:
    """Black floppy drawn to the same size and stroke as the other chart icons."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor("#000000"), 2))
    margin = 2
    side = size - margin * 2
    painter.drawRoundedRect(margin, margin, side, side, 2, 2)
    shutter_w = max(4, side // 2)
    shutter_h = max(3, side // 4)
    shutter_x = margin + (side - shutter_w) // 2
    painter.drawRect(shutter_x, margin, shutter_w, shutter_h)
    label_w = max(4, (side * 3) // 5)
    label_h = max(3, side // 5)
    label_x = margin + (side - label_w) // 2
    label_y = margin + side - label_h - max(2, size // 12)
    painter.drawRect(label_x, label_y, label_w, label_h)
    painter.end()
    return QIcon(pixmap)


def chart_toolbar(canvas, parent, coordinates=True, message_label=None) -> ChartToolbar:
    """The chart toolbar for ``canvas`` (see the module text); wheel zoom and the
    double-click reset come with it.  Every chart of the results, demand and live
    optimization windows uses this, so they all behave the same.  ``message_label``: a
    QLabel outside the toolbar for the cursor text (None: the toolbar's own)."""
    toolbar = ChartToolbar(canvas, parent, coordinates=coordinates, message_label=message_label)
    toolbar.setIconSize(QSize(20, 20))
    toolbar.setMovable(False)
    toolbar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    loc = getattr(toolbar, "locLabel", None)
    if loc is not None:
        loc.show()
        loc.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    return toolbar


def quiet_canvases(widget) -> int:
    """Drop the queued drawing of every chart canvas of ``widget`` (the widget itself and
    all canvases below it); returns how many canvases there are.

    Matplotlib draws a canvas on the next event-loop turn after a change or a resize
    (``draw_idle``: a pending flag and a single-shot timer).  A page closed in between is
    deleted before that turn, and the timer then calls into the deleted canvas
    (``RuntimeError: Internal C++ object (FigureCanvasQTAgg) already deleted``).  With the
    flag cleared the queued call returns at once.  Call it when a page with charts closes."""
    try:
        canvases = list(widget.findChildren(FigureCanvasQTAgg))
    except RuntimeError:  # the widget itself is gone already
        return 0
    if isinstance(widget, FigureCanvasQTAgg):
        canvases.insert(0, widget)
    for canvas in canvases:
        # matplotlib's own flag of FigureCanvasQT.draw_idle (no public way to drop the draw)
        canvas._draw_pending = False  # pylint: disable=protected-access
    return len(canvases)
