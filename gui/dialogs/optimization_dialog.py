# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Optimierung – Durchführung (perform / live run).

Opened by the project window's 'Berechnung' (Optimierung path). It does NOT
configure anything — it reads the optimization parameters previously saved in the
'Bearbeiten' -> Optimierung settings dialog (``array_states['optimization']``),
runs the optimization and shows live telemetry, then the final layout and an
export.

It is a page of the project window (``ProjectWindow.open_page``): Back (and Esc)
returns to the project while the run goes on, Cancel stops the run, Close closes
the page (and stops a run still going).

Live view (one system or several coupled systems, switched automatically):

* borehole layout of every system: optimized systems with a solid outline and
  filled markers, simulated systems dashed and hollow; areas in the system colours
  of the project (``gui.core.system_colors``: ``area`` fill, ``line`` outline);
* charts over the iterations: borehole length, the coldest and the warmest
  outlet fluid temperature the optimizer checks (against T_min / T_max) and the
  soil temperature change at the boundary (only when that constraint is part of
  the run; with several systems also on the hull of all of them).  Iteration 0 is the
  initial layout with its start length (a hollow square): the GUI shows SciPy's
  ``progress.iteration`` minus one, so the cap shown is Max. iterations minus one (an
  (i) next to the counter says so); a length search starts with L_min and L_max as
  iterations 0 and 1.  The counts of the run (``n_iterations``, the run log) stay;
* after the optimizer, the final check (``progress.phase`` "length_correction": the
  final layout checked with the soil averaged down to its length and, if set, the
  variable flow; the length correction changes the length there): a grey band after a
  dotted line on every chart, "Final check" on the top one, its points hollow on a
  dashed line of their own and the last (the result) filled.  The backend reports
  only the readings the optimizer checks, so a simulated system's soil never shows;
* at the end, a short result card at the top of the column (outcome, why the run
  ended, each system's length) and "Details and notes (n)": the full result text and
  the notes of the run in one window (:class:`run_notes_ui.RunNotesDialog`);
* the positions table of the selected system, as in the plant configuration.

"Re-optimize fully" (the results window, ``ProjectWindow.reoptimize``) opens the page
with ``rerun`` (one BHE system, :func:`gui_adapter.rerun_spec`) or with a ``"rerun"``
in each optimized plant of ``plants`` (a joint run): the run starts from the previous
result, the subsurface form is not changed.

Positions are shown in the plant configuration's X/Y frame, so the numbers match
its table.  Several systems come from ``cfg.metadata["systems"]`` (name, index,
mode "opt"/"sim", polygon, and for simulated systems positions and length), their
live values from ``progress.systems`` and the final ones from
``result.metadata["systems"]``.
"""

from __future__ import annotations

import html
import os
import re

import numpy as np
from PySide6.QtWidgets import (
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QFrame,
    QGroupBox,
    QTableWidget,
    QTableWidgetItem,
    QMessageBox,
    QScrollArea,
    QSizePolicy,
    QWidget,
)
from PySide6.QtCore import Qt, QEvent, QRectF, QTimer, QSize, Signal
from PySide6.QtGui import QColor, QConicalGradient, QIcon, QPainter, QPen, QPixmap

from backend.errors import ErrorReport, INTERNAL, explain, title_of
from backend.models import fluid_reference
from gui.core.chart_toolbar import chart_toolbar, quiet_canvases
from gui.core.i18n import bind, note_text
from gui.core.layout import BP_DESKTOP, BP_LAPTOP, QT_MAX, available_width, clear_grid, layout_mode
from gui.style import apply_style, chart_pt, fit_height, fit_px, scale_px
from gui.style.colors import C
from gui.widgets.controls import make_vscroll
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.dialogs.table_popup import _TablePopup
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.colors import to_rgba
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.legend_handler import HandlerTuple
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, PathPatch
from matplotlib.patches import Polygon as MplPolygon
from matplotlib.path import Path
from matplotlib.ticker import MaxNLocator
from shapely.geometry.polygon import orient
from shapely.ops import transform as shp_transform
from shapely.ops import unary_union

from gui.core import geo, gui_adapter, position_export
from gui.core import system_colors
from gui.core import ui_utils
from gui.widgets import limit_report, run_log_ui, run_notes_ui

# Size of the turning circle while a run goes on (at the default text; fit_px)
_SPINNER = 46

# Width of the settings column at the font sizes of the style files; shown wider with the
# text (scale_px), and wider still when its content needs it (_left_width).
_LEFT_W = 270
# the settings column is at most this much wider than its design width (a very long word)
_LEFT_GROW = 1.5
# the settings column shows at least this much before it scrolls (stacked with the table)
_LEFT_MIN_H = 160
_TABLE_MIN = 240
_TABLE_MAX = 340
# Centre width from which the layout plot and the charts sit side by side.
_SIDE_BY_SIDE_MIN = 640
# Height of the centre (plots) side by side: the height the page shows, at most _CENTRE_MIN
# and at least _CENTRE_MIN_FLOOR (a short window: the page does not scroll for the charts)
_CENTRE_MIN = 500
_CENTRE_MIN_FLOOR = 340
# The charts' x-axis shows at least 10 iterations (0, the initial layout, to 9), then
# grows with the run.
_MIN_X_SPAN = 9.0

# Per-system colours: gui.core.system_colors (the project's choice), its area fill and
# its darker line colour of the same hue for outlines, chart lines and labels.
_BHE_COLOR = "#FF0000"
_START_COLOR = "#94A3B8"
# the start layout's regions (as in the plant configuration's map)
_CELL_COLOR = "#0F766E"
_T_MIN_COLOR = "#1565C0"
_T_MAX_COLOR = "#F44336"
_LIMIT_COLOR = "#B91C1C"
_HULL_COLOR = "#0F172A"
# the final check (the checks of the length correction): the dotted line where it starts,
# its label and its legend entry; its grey band (every chart, tagged _BAND_GID)
_CORRECTION_COLOR = "#475569"
_BAND_COLOR = "#F1F5F9"
_BAND_GID = "finalCheckBand"
# the parts of a series on the charts (Line2D gids): the optimizer's iterates, the initial
# layout (hollow square), the final check (hollow points, dashed) and the last value
_GID_OPT, _GID_START, _GID_CHECK, _GID_LAST = "optimizer", "start", "check", "last"
_TEXT = "#334155"
_GRID = "#E2E8F0"

# Goals the backend can actually run (mirrors the settings dialog).
# Both position+length ("Systemdesign") and length-only ("Länge") are runnable.
# "Reservoir (Lage, Tiefe)" is the legacy label for Systemdesign.
_SUPPORTED_GOALS = {
    "Länge (nur Tiefe)",
    "Systemdesign (Lage + Tiefe)",
    "Reservoir (Lage, Tiefe)",
}

_READINGS = ("t_out_min", "t_out_max", "soil_dt")
# status kinds of a run that ended (_render_status)
_END_STATES = ("finished", "finished_multi", "no_result", "failed")
# status kinds while a run goes on (the turning circle)
_RUN_STATES = ("running", "correcting", "cancelling")
# status kinds the result card shows (a goal without a calculation ends before a run)
_CARD_STATES = (*_END_STATES, "unsupported")
# the result card's look (QSS property "state") by its headline (_card_key)
_CARD_LOOK = {
    "ok": "ok",
    "partial": "partial",
    "limits": "limits",
    "cancelled": "cancelled",
    "failed": "error",
    "no_result": "error",
    "unsupported": "partial",
}
_UNITS = {"degC": "°C", "degc": "°C", "°C": "°C", "K": "K", "m": "m"}
_PLACEHOLDER = re.compile(r"%(\d)")


def _num(value):
    """Float of ``value`` (also of a ``"38 degC"`` text), None if not a finite number."""
    if value is None:
        return None
    if isinstance(value, str):
        value = value.split()[0] if value.split() else ""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if np.isfinite(v) else None


def _quantity(text):
    """``"-3.0 degC"`` -> ``"-3.0 °C"`` (unit names as shown to the user)."""
    parts = str(text).split()
    if not parts:
        return "–"
    unit = " ".join(parts[1:])
    return f"{parts[0]} {_UNITS.get(unit, unit)}".strip()


def _coord(v):
    return f"{v:.2f}".replace("-0.00", "0.00")


def _fill(template, values):
    """``template`` with each ``%n`` replaced by ``values["n"]`` in one pass (a value that
    holds "%2" itself, such as a system name, stays as it is)."""
    return _PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)


def _card_length(length):
    """A length of the result card: whole metres when rounded, else two decimals."""
    value = float(length or 0.0)
    return f"{value:.0f}" if abs(value - round(value)) < 1e-6 else f"{value:.2f}"


def _corrected_from(info, index=None):
    """The optimizer's length of system ``index`` (None: a single run) when the length
    correction (``info``: ``metadata["length_correction"]``) changed it, else None."""
    # pylint: disable-next=protected-access
    entry = gui_adapter._plant_correction(info, index)
    if not entry or entry.get("status") == "cancelled":
        return None
    old, new = _num(entry.get("from")), _num(entry.get("to"))
    if old is None or new is None or abs(new - old) <= 1e-6:
        return None
    return old


def _polygon_path(geom):
    """Matplotlib path of a (Multi)Polygon, holes included (shell CCW, holes CW)."""
    verts, codes = [], []
    for poly in getattr(geom, "geoms", [geom]):
        if poly.is_empty or poly.geom_type != "Polygon":
            continue
        poly = orient(poly, 1.0)
        for ring in (poly.exterior, *poly.interiors):
            xy = np.asarray(ring.coords, dtype=float)[:, :2]
            if len(xy) < 3:
                continue
            verts.append(xy)
            codes += [Path.MOVETO] + [Path.LINETO] * (len(xy) - 2) + [Path.CLOSEPOLY]
    return Path(np.vstack(verts), codes) if verts else None


def _y_range(series, limit=None, skip=0):
    """Y range of a chart: every series and the limit, with some padding.

    ``skip`` leaves the first values of each series out of the range when the
    series has more (the length-only search starts with both length bounds,
    whose temperatures are far from the rest).
    """
    vals = []
    for y in series:
        y = np.asarray(y, dtype=float)
        y = y[np.isfinite(y)]
        if skip and y.size > skip + 1:
            y = y[skip:]
        vals.append(y)
    v = np.concatenate(vals) if vals else np.zeros(0)
    ref = [limit] if limit is not None else []
    if v.size == 0:
        return (ref[0] - 1.0, ref[0] + 1.0) if ref else None
    lo, hi = min([v.min(), *ref]), max([v.max(), *ref])
    pad = max(0.08 * (hi - lo), 0.02 * max(abs(lo), abs(hi)), 0.05)
    return lo - pad, hi + pad


def _points_under(ax, ext, pad=2.0):
    """The number of marker points of the chart's series (start, final check, last value)
    inside the display box ``ext`` (``pad`` pixels around it)."""
    n = 0
    for line in ax.get_lines():
        if line.get_gid() not in (_GID_START, _GID_CHECK, _GID_LAST):
            continue
        xy = np.asarray(line.get_xydata(), dtype=float).reshape(-1, 2)
        xy = line.get_transform().transform(xy[np.isfinite(xy).all(axis=1)])
        if xy.size:
            n += int(
                np.count_nonzero(
                    (xy[:, 0] >= ext.x0 - pad)
                    & (xy[:, 0] <= ext.x1 + pad)
                    & (xy[:, 1] >= ext.y0 - pad)
                    & (xy[:, 1] <= ext.y1 + pad)
                )
            )
    return n


class _System:
    """One BHE system of the run and its history over the iterations."""

    def __init__(
        self, name, index, optimized, polygon, positions=None, length=None, pilots=None, names=()
    ):
        self.name = str(name)
        self.index = index
        self.optimized = bool(optimized)
        # the default colour until the page gives the project's (_apply_system_colors)
        self.set_color(system_colors.default_color(index))
        self.polygon = polygon
        self.positions = positions
        self.start = None
        # the regions of the start layout (one (k, 2) X/Y ring per BHE), drawn from the start
        self.cells = None
        self.length = length
        self.pilots = pilots
        self.names = [str(n) for n in names or ()]
        self.hist = {key: [] for key in ("length", *_READINGS)}

    def set_color(self, color):
        """Draw this system in ``color`` (:class:`system_colors.SystemColor`)."""
        self.fill, self.line = color.area, color.line

    def bhe_names(self, n):
        """Names of ``n`` positions: the known ones first, then BHE-k (skipping used names)."""
        names = self.names[:n]
        used, k = set(names), 0
        while len(names) < n:
            k += 1
            if f"BHE-{k}" not in used:
                names.append(f"BHE-{k}")
        return names


class _SideScroll(QScrollArea):
    """The settings column: as tall as its content where there is room, else it scrolls.

    Its size hint is the content's height at the column's width (wrapped labels), so
    the column stacked over the table takes what it needs; its minimum is low, so a
    long status or list of notes never makes the page taller than the window.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("optSideScroll")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def _content_height(self):
        content = self.widget()
        if content is None:
            return 0
        width = max(1, self.width() - 2 * self.frameWidth())
        height = content.heightForWidth(width) if content.hasHeightForWidth() else -1
        return height if height >= 0 else content.sizeHint().height()

    def sizeHint(self):
        """The content's height at this width."""
        return QSize(super().sizeHint().width(), self._content_height() + 2 * self.frameWidth())

    def minimumSizeHint(self):
        """A few lines of the content; the rest scrolls."""
        height = min(self.sizeHint().height(), fit_px(_LEFT_MIN_H))
        return QSize(super().minimumSizeHint().width(), height)

    def viewportEvent(self, event):
        """The content's layout changed (a longer status, notes): ask for a new size."""
        if event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return super().viewportEvent(event)


class _PlotsHost(QWidget):
    """The plots column.  Its wrapped key-figure line would make it a height-for-width
    item of the page grid; the page's scroll area then sizes the page by the preferred
    heights of all columns (the settings' full height, the charts' last size) instead of
    their minimum heights, and the page grows and scrolls.  The line still wraps inside."""

    def hasHeightForWidth(self):
        return False


class BusySpinner(QWidget):
    """A turning arc in the tool's greens while a run goes on (drawn with QPainter).

    :meth:`start` and :meth:`stop` switch it on and off.  Its timer only runs while it
    is switched on and visible: it stops when the page is hidden (Back to the
    project) and goes on when the page shows again.  One frame every 40 ms keeps it
    light; a turn takes about a second.
    """

    _FRAME_MS = 40
    _TURN_MS = 1100

    def __init__(self, size=_SPINNER, parent=None):
        super().__init__(parent)
        self.setObjectName("busySpinner")
        self.setFixedSize(size, size)
        self._angle = 90.0  # the head of the arc, degrees counter-clockwise from 3 o'clock
        self._on = False
        self._timer = QTimer(self)
        self._timer.setInterval(self._FRAME_MS)
        self._timer.timeout.connect(self._step)

    def start(self):
        self._on = True
        if self.isVisible():
            self._timer.start()
        self.update()

    def stop(self):
        self._on = False
        self._timer.stop()

    def is_spinning(self):
        return self._timer.isActive()

    def showEvent(self, event):
        super().showEvent(event)
        if self._on:
            self._timer.start()

    def hideEvent(self, event):
        super().hideEvent(event)
        self._timer.stop()

    def _step(self):
        # clockwise: the head's angle falls
        self._angle = (self._angle - 360.0 * self._FRAME_MS / self._TURN_MS) % 360.0
        self.update()

    def paintEvent(self, _event):
        side = float(min(self.width(), self.height()))
        pen_w = max(3.0, side / 8.5)
        x0 = (self.width() - side) / 2 + pen_w / 2
        y0 = (self.height() - side) / 2 + pen_w / 2
        rect = QRectF(x0, y0, side - pen_w, side - pen_w)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # the track: a full pale green ring
        painter.setPen(QPen(QColor(C["kpi-hot"]), pen_w))
        painter.drawEllipse(rect)
        # the arc: dark green at its head, fading out along its tail
        brand, tail = QColor(C["brand"]), QColor(C["brand-alt"])
        clear = QColor(C["brand-mid"])
        clear.setAlpha(0)
        grad = QConicalGradient(rect.center(), self._angle)
        grad.setColorAt(0.0, brand)
        grad.setColorAt(0.30, tail)
        grad.setColorAt(0.72, clear)
        grad.setColorAt(0.97, clear)
        grad.setColorAt(1.0, brand)  # the round cap just ahead of the head
        pen = QPen(grad, pen_w)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(rect, round(self._angle * 16), round(250 * 16))
        painter.end()


class OptimizationDialog(QDialog):
    # Back / Esc: the project window shows the project again; the run goes on
    back_requested = Signal()
    # a run was queued or ended (is_running)
    run_state_changed = Signal()

    def __init__(
        self,
        bridge,
        array_index,
        array_states,
        array_name,
        parent=None,
        plants=None,
        rerun=None,
        extra_notes=None,
    ):
        super().__init__(parent)
        self._host = parent  # the project window (parent() changes once this is a page)
        self.bridge = bridge
        self.array_index = array_index
        self.array_states = array_states or {}
        self.array_name = array_name
        # notes of the project window on this calculation (batch P1: BHEs closer than d_min,
        # ROB-06), plain texts: the first set-up notes of every run here
        self._extra_notes = [str(n) for n in (extra_notes or []) if n]
        # several plants in one run (shared ground): gui_adapter.build_multi_system_config;
        # array_index / array_states are then the first optimized plant (limits, settings)
        self._plants = list(plants or [])
        # "Re-optimize fully" of one BHE system (gui_adapter.rerun_spec): the next run starts
        # from the previous result; start_run passes it to the builder once (a joint run:
        # the "rerun" of each optimized plant)
        self._rerun = dict(rerun) if rerun else None

        self.job_id = None
        self.cfg = None
        self._log_path = None  # log file of the current / last run
        self._georef = None
        # the x of every report shown: SciPy's iteration minus one (0: the initial layout)
        self._iters = []
        self._hull = []
        # the x of the first check of the length correction, the final check (None: none yet)
        self._correction_x = None
        self._result = None
        self._final = False
        self._final_ok = False
        # limits the final design breaks (result.metadata["violations"])
        self._violations = []
        # notes of the current / last run: set-up (gui_adapter), run (backend); the extra
        # notes first
        self._notes = self._with_extra_notes({"setup": [], "run": []})
        # the run note that repeats the broken limits (the result text lists them)
        self._repeated_note = None
        self._status = ("ready",)
        # the page is closing (done): nothing is drawn any more
        self._closing = False
        self._systems = [_System(array_name, array_index, True, None)]
        self._apply_system_colors()
        self._limits = {}
        self._soil_on = True
        self._table_w = 0

        self.setObjectName("optRunDialog")
        apply_style(self, "opt_run.qss")
        self.resize(1300, 780)
        self._responsive_mode = None
        self._side_by_side = None
        self._layout_ready = False
        # Legends and area labels depend on the plot size: redraw after resizing.
        self._redraw_timer = QTimer(self)
        self._redraw_timer.setSingleShot(True)
        self._redraw_timer.setInterval(150)
        self._redraw_timer.timeout.connect(self._redraw)

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(8)
        self._setup_header(main)

        self.content_scroll = make_vscroll()
        self.content_container = QWidget()
        self.content_container.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.content_grid = QGridLayout(self.content_container)
        self.content_grid.setContentsMargins(0, 0, 0, 0)
        self.content_grid.setHorizontalSpacing(16)
        self.content_grid.setVerticalSpacing(14)

        self._read_limits()
        self._setup_col_info()
        self._setup_col_plots()
        self._setup_col_table()

        self.content_scroll.setWidget(self.content_container)
        main.addWidget(self.content_scroll, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 8, 0, 0)
        footer.addStretch()
        btn_close = QPushButton()
        bind(self, btn_close, "Close")
        btn_close.setObjectName("dialogCancel")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setIcon(icon("close", "#0F172A", 16))
        btn_close.setIconSize(QSize(16, 16))
        btn_close.clicked.connect(self.close)
        footer.addWidget(btn_close)
        main.addLayout(footer)

        self.bridge.runProgress.connect(self._on_progress)
        self.bridge.runFinished.connect(self._on_finished)
        self.bridge.runFailed.connect(self._on_failed)

        ui_utils.setup_dialog(self, scrollable=False, min_w=480, min_h=560)

        self._update_responsive_layout()
        self.retranslateUi()
        # Perform the optimization automatically using the saved settings.
        self._start_timer = QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.timeout.connect(self.start_run)
        self._start_timer.timeout.connect(self.run_state_changed.emit)  # queued or not
        self._start_timer.start(300)
        self._sync_run_buttons()

    # ------------------------------------------------------------------ UI
    def _setup_header(self, parent_layout):
        self.btn_back = add_back_row(parent_layout, self.back_requested.emit)
        # (btn_details is the result card's "Details and notes" button)
        _, self._page_title, _, self.btn_project_details = add_title_details_row(
            parent_layout,
            "",
            subtitle=self.array_name,
            on_details=self.open_project_details,
            heading_name="pageHeading",
            translucent=True,
            wrap=True,
        )

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _setup_col_info(self):
        col = QVBoxLayout()
        col.setContentsMargins(12, 12, 12, 12)
        col.setAlignment(Qt.AlignmentFlag.AlignTop)
        col.setSpacing(10)

        # while the run goes on: a turning circle and one line ("Optimization is
        # running…") at the top of the column, where it shows without scrolling; the
        # notes of the set-up stay behind the Notes button
        self.run_indicator = QFrame()
        self.run_indicator.setObjectName("runIndicator")
        busy = QVBoxLayout(self.run_indicator)
        self._busy_layout = busy
        busy.setContentsMargins(12, fit_px(16), 12, fit_px(14))
        busy.setSpacing(fit_px(10))
        self.spinner = BusySpinner(fit_px(_SPINNER))
        busy.addWidget(self.spinner, 0, Qt.AlignmentFlag.AlignHCenter)
        self.lbl_running = QLabel()
        self.lbl_running.setObjectName("runningLabel")
        self.lbl_running.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_running.setWordWrap(True)
        busy.addWidget(self.lbl_running)
        self.run_indicator.hide()
        col.addWidget(self.run_indicator)

        # when the run has ended: the short result at the top of the column (the full text
        # and the notes behind "Details and notes"); its texts are kept as data
        # (self._status) and rendered in the current language
        self.result_card = QFrame()
        self.result_card.setObjectName("resultCard")
        card = QVBoxLayout(self.result_card)
        self._card_layout = card
        card.setContentsMargins(12, 12, 12, 12)
        card.setSpacing(fit_px(6))
        self.lbl_result_head = QLabel()
        self.lbl_result_head.setObjectName("resultHeadline")
        self.lbl_result_head.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_result_head.setWordWrap(True)
        card.addWidget(self.lbl_result_head)
        self.lbl_result_reason = QLabel()
        self.lbl_result_reason.setObjectName("resultReason")
        self.lbl_result_reason.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_result_reason.setWordWrap(True)
        card.addWidget(self.lbl_result_reason)
        self.lbl_result_lengths = QLabel()
        self.lbl_result_lengths.setObjectName("resultLengths")
        self.lbl_result_lengths.setTextFormat(Qt.TextFormat.RichText)  # names escaped
        self.lbl_result_lengths.setWordWrap(True)
        card.addWidget(self.lbl_result_lengths)
        self.btn_details = QPushButton()
        self.btn_details.setObjectName("outlineButton")
        self.btn_details.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_details.clicked.connect(self._open_details)
        card.addWidget(self.btn_details)
        self.result_card.hide()
        col.addWidget(self.result_card)

        box = QGroupBox()
        self._info_box = box
        box.setObjectName("infoGroup")
        self._info_layout = QVBoxLayout(box)
        col.addWidget(box)
        self._render_info()

        # Cancel: only while a run is queued or running (_sync_run_buttons)
        self.btn_cancel_run = QPushButton()
        bind(self, self.btn_cancel_run, "Cancel")
        self.btn_cancel_run.setObjectName("outlineButton")
        self.btn_cancel_run.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel_run.setEnabled(False)
        self.btn_cancel_run.clicked.connect(self._cancel_run)
        col.addWidget(self.btn_cancel_run)

        # set-up notes, then run notes in a small window; at the end of a run "Details and
        # notes" of the result card has them
        self.btn_notes = run_notes_ui.make_notes_button(lambda: self._notes)
        col.addWidget(self.btn_notes)
        col.addStretch()

        holder = QWidget()
        holder.setObjectName("sideCard")
        holder.setLayout(col)
        self.left_panel = holder
        # the card scrolls in its own column (side by side with the plots); stacked on a
        # narrow page it sits in the page directly (_place_left_panel)
        self.left_scroll = _SideScroll()
        self._place_left_panel(scrolled=True)

    def _joint_depth(self, key):
        """Min./max. depth (``key`` "L_min" / "L_max") of the joint run's optimized plants:
        one value when they agree, else ``"name: value / ..."`` (names escaped for RichText)."""
        vals = [
            (s.name, _num((s.parameters or {}).get("constraints", {}).get(key)))
            for s in self.cfg.systems
            if s.role == "opt"
        ]
        if len({v for _n, v in vals}) <= 1:
            v = vals[0][1] if vals else None
            return f"{v:g}" if isinstance(v, float) else "—"
        return " / ".join(
            f"{html.escape(str(n))}: {v:g}" if isinstance(v, float) else f"{html.escape(str(n))}: —"
            for n, v in vals
        )

    def _render_info(self):
        while self._info_layout.count():
            it = self._info_layout.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()  # out of the layout: never drawn over the new rows
                w.deleteLater()
        opt = self.array_states.get("optimization", {}) or {}
        c = self._merged_constraints()
        joint = self.cfg is not None and getattr(self.cfg, "mode", "") == "multi"
        if joint:
            # each optimized plant of the joint run has its own bounds (its optimization settings)
            l_min, l_max = self._joint_depth("L_min"), self._joint_depth("L_max")
        else:
            l_min = opt.get("l_min") or _num(c.get("L_min"))
            l_max = opt.get("l_max") or _num(c.get("L_max"))
        if joint:
            # every plant of the joint run, in order
            n_bhe = " + ".join(str(s.n_boreholes) for s in self.cfg.systems)
        elif self.cfg is not None:
            n_bhe = self.cfg.n_boreholes  # what the run uses (pilots, fixed positions)
        elif self._length_goal():
            n_bhe = gui_adapter.configured_borehole_count(self.array_states, self.array_index)
        else:
            n_bhe = opt.get("n_boreholes") or gui_adapter.configured_borehole_count(
                self.array_states, self.array_index
            )
        # the duration the run uses: the plant's timeline
        years = getattr(self.cfg, "years", None)
        if years is None:
            host = self._host
            years = host.plant_years(self.array_index) if hasattr(host, "plant_years") else None
        years = years or opt.get("years", 10)
        rows = [
            (self.tr("Goal"), self._goal_text(opt.get("goal", "Reservoir (Lage, Tiefe)"))),
            (self.tr("Number of boreholes"), n_bhe or "—"),
            (self.tr("Duration [a]"), years),
            (self.tr("Own operating year"), f"1 – {years}"),
            (self.tr("Max. iterations"), gui_adapter.solver_maxiter(opt)),
            *self._threshold_rows(opt),
            (
                self.tr("Min. depth [m]"),
                f"{l_min:g}" if isinstance(l_min, float) else l_min or "—",
            ),
            (self.tr("Max. depth [m]"), f"{l_max:g}" if isinstance(l_max, float) else l_max or "—"),
            (
                "<i>T</i><sub>min</sub> / <i>T</i><sub>max</sub>",
                f"{_quantity(c.get('T_min', '–'))} / {_quantity(c.get('T_max', '–'))}",
            ),
            ("<i>d</i><sub>min</sub>", _quantity(c.get("d_min", "–"))),
        ]
        if not joint:
            # the min. distance to the property boundary (plant configuration; blank: d_min/2)
            edge = gui_adapter.plant_limits(self.array_states, "opt")["boundary_distance"]
            if edge is not None:
                rows.append((self.tr("Property distance [m]"), f"{edge:g}"))
        if self._soil_on and c.get("Delta_T_max_border") is not None:
            rows.append(
                (
                    self.tr("%1 at the property boundary").replace("%1", "Δ<i>T</i><sub>max</sub>"),
                    _quantity(c.get("Delta_T_max_border")),
                )
            )
        if len(self._systems) > 1:
            rows.append(
                (
                    self.tr("Systems"),
                    ", ".join(
                        f"{html.escape(str(s.name))} ({self._mode_text(s)})" for s in self._systems
                    ),
                )
            )
        for name, val in rows:
            lab = QLabel(f"{name}: <b>{val}</b>")
            lab.setObjectName("fieldLabel")
            lab.setTextFormat(Qt.TextFormat.RichText)
            lab.setWordWrap(True)
            self._info_layout.addWidget(lab)
        # a fixed soil depth the optimized length can fall below (checked when the run is set up)
        risk = (self.cfg.metadata or {}).get("soil_depth_risk") if self.cfg is not None else None
        for r in risk or []:
            text = (
                self.tr(
                    "Soil limit at a fixed depth z* = %1 m, but the length can fall to %2 m "
                    "(start %3 m). Below z* the soil value lies under the borehole bottom and "
                    "hardly limits the length. Choose a depth that follows the length in the "
                    "optimization parameters."
                )
                .replace("%1", f"{r['z']:g}")
                .replace("%2", f"{r['l_min']:g}")
                .replace("%3", f"{r['l_start']:.0f}")
            )
            note = QLabel((f"{r['name']}: " if r.get("name") else "") + text)
            note.setObjectName("warnLabel")
            note.setTextFormat(Qt.TextFormat.PlainText)  # plant names are user text
            note.setWordWrap(True)
            self._info_layout.addWidget(note)
        if not self.array_states.get("optimization"):
            note = QLabel(
                self.tr(
                    "<i>No parameters saved – defaults are used. "
                    "Configure them under Edit → Optimization parameters.</i>"
                )
            )
            note.setObjectName("warnLabel")
            note.setWordWrap(True)
            self._info_layout.addWidget(note)
        self._refit_left()

    def _threshold_rows(self, opt):
        """Info rows of the convergence thresholds: the run's (``cfg.solver_options``), else
        the saved settings'; "off" when one of them is 0 (no early stop)."""
        opts = getattr(self.cfg, "solver_options", None)
        if opts is not None:
            values = (opts.stop_length, opts.stop_position)
            on = opts.stops_early()
        else:
            values = gui_adapter.stop_thresholds(opt)
            on = all(v > 0 for v in values)
        labels = (
            self.tr("Convergence threshold: length change [m]"),
            self.tr("Convergence threshold: position change [m]"),
        )
        return [
            (label, f"{float(v):g}" if on and v is not None else self.tr("off"))
            for label, v in zip(labels, values)
        ]

    def _length_goal(self):
        goal = str((self.array_states.get("optimization", {}) or {}).get("goal") or "")
        return goal.lower().startswith("länge")

    def _goal_text(self, key):
        if key == "Länge (nur Tiefe)":
            return self.tr("Length (depth only)")
        if key in ("Systemdesign (Lage + Tiefe)", "Reservoir (Lage, Tiefe)"):
            return self.tr("System design (position + depth)")
        if key == "max. Deckungsgrad":
            return self.tr("Max. coverage")
        if key == "Sondentyp":
            return self.tr("Borehole type")
        if key == "Kosten":
            return self.tr("Cost")
        return str(key)

    def _mode_text(self, system):
        return self.tr("optimized") if system.optimized else self.tr("simulated")

    def _set_status(self, *status):
        ended = status[0] in _CARD_STATES and self._status[0] not in _CARD_STATES
        self._status = status
        self._render_status()
        if ended:
            # the result card is at the top of the column: show it (once, not again when
            # the final simulation updates it)
            QTimer.singleShot(0, self._scroll_to_status)

    def _scroll_to_status(self):
        """Scroll the settings column to its top, where the result card is (when the
        column scrolls on its own)."""
        if self._closing or self.left_scroll.widget() is not self.left_panel:
            return
        self.left_scroll.verticalScrollBar().setValue(0)

    def _render_status(self):
        """Show the status: while a run goes on the turning circle and one line, at its end
        the result card; the buttons of the column follow (:meth:`_sync_run_buttons`)."""
        kind = self._status[0]
        if kind in _RUN_STATES:
            # the turning circle and one line; the set-up notes are behind the Notes button
            if kind == "running":
                text = self.tr("Optimization is running…")
            elif kind == "correcting":
                # the optimizer is done: the length correction checks the final layout
                text = self.tr("Correcting the length for the final check…")
            else:
                text = self.tr("Cancel requested… (stops at the next iteration)")
            self.lbl_running.setText(text)
            self.result_card.hide()
            self.run_indicator.show()
            self.spinner.start()
        else:
            self.spinner.stop()
            self.run_indicator.hide()
            self._render_card()
        self._sync_run_buttons()
        self._refit_left()

    def _status_text(self):
        """The full text of the status: for a finished run the outcome and its iterations,
        each system's length, why a length search or the convergence thresholds ended it
        and the broken limits with advice (the run notes are not repeated); else the line
        of the state."""
        kind, *args = self._status
        if kind == "unsupported":
            return self._unsupported_text(args[0])
        if kind == "no_result":
            return self.tr("No result received.")
        if kind == "failed":
            return self.tr("Failed.")
        if kind == "finished_multi":
            outcome, per, n_iter, extras = args
            lines = [
                self.tr("Optimization %1, %2 iterations.")
                .replace("%1", self._outcome_text(outcome))
                .replace("%2", str(n_iter))
            ]
            for d in per:
                line = _fill(
                    self.tr("%1: %2 m, %3 boreholes"),
                    {
                        "1": note_text(d.get("name")),
                        "2": f"{float(d.get('length') or 0):.2f}",
                        "3": str(d.get("n_boreholes")),
                    },
                )
                if d.get("mode") == "sim":
                    line += f" ({self.tr('simulated')})"
                lines.append(line)
            return "\n".join(lines) + self._finished_text(outcome, extras)
        if kind == "finished":
            outcome, length, n_bhe, n_iter, extras = args
            if outcome == "ok":
                text = self.tr(
                    "Optimization %1.\nOptimal length: %2 m, %3 boreholes, %4 iterations."
                )
            else:
                text = self.tr("Optimization %1.\nLength: %2 m, %3 boreholes, %4 iterations.")
            return (
                text.replace("%1", self._outcome_text(outcome))
                .replace("%2", f"{length:.2f}")
                .replace("%3", str(n_bhe))
                .replace("%4", str(n_iter))
            ) + self._finished_text(outcome, extras)
        return self.tr("Ready.")

    def _unsupported_text(self, goal):
        """Why a goal without a calculation was not run."""
        return self.tr(
            "Goal “%1” is not available yet.\n"
            "Choose “System design (position + depth)” or "
            "“Length (depth only)” in the optimization parameters."
        ).replace("%1", self._goal_text(goal))

    # ------------------------------------------------------------- result card
    def _card_key(self):
        """The result card's headline of the status: ok / partial / limits / cancelled (a
        finished run's outcome), failed, no_result or unsupported."""
        kind, *args = self._status
        if kind in ("finished", "finished_multi"):
            return args[0]
        return kind

    def _card_headline(self, key):
        if key == "ok":
            return self.tr("Optimization converged")
        if key == "partial":
            return self.tr("Optimization finished, not converged")
        if key == "limits":
            return self.tr("Optimization finished, limits exceeded")
        if key == "cancelled":
            return self.tr("Optimization cancelled")
        if key == "no_result":
            return self.tr("No result received")
        if key == "unsupported":
            return self.tr("Goal not available yet")
        return self.tr("Optimization failed")

    def _card_reason(self):
        """Why the run ended as it did (the first that applies; "" when nothing to add)."""
        kind, *args = self._status
        if kind == "unsupported":
            return self._unsupported_text(args[0])
        if kind not in ("finished", "finished_multi"):
            return ""
        outcome, extras = args[0], args[-1]
        if outcome == "cancelled":
            return self.tr("The last iterate is shown.")
        status = (extras.get("length_search") or {}).get("status")
        if status == "infeasible":
            return self.tr("No length up to L_max keeps every limit.")
        if status == "maxiter":
            return self.tr("The length search reached its step limit.")
        if status == "at_min":
            return self.tr("The min. depth already keeps every limit.")
        stop = (extras.get("early_stop") or {}).get("kind")
        if stop == "length_search":
            return self.tr("Stopped by the length threshold.")
        if stop == "iterations":
            return self.tr("Stopped early by the convergence thresholds.")
        if extras.get("iteration_limit"):
            return self.tr("Iteration limit reached (%1).").replace(
                "%1", str(extras["iteration_limit"])
            )
        return ""

    def _card_line(self, name, length, n_bhe, *, simulated=False, corrected=None, broken=False):
        """One system of the result card (rich text): "name: <b>84</b> m, 12 boreholes",
        " (simulated)", " (corrected from 78 m)"; red when its final design breaks a limit."""
        line = _fill(
            html.escape(self.tr("%1: %2 m, %3 boreholes")),
            {
                "1": html.escape(note_text(name)),
                "2": f"<b>{_card_length(length)}</b>",
                "3": html.escape(str(n_bhe)),
            },
        )
        if simulated:
            line += html.escape(self.tr(" (simulated)"))
        if corrected is not None:
            line += html.escape(
                self.tr(" (corrected from %1 m)").replace("%1", _card_length(corrected))
            )
        if broken:
            line = f'<span style="color:{_LIMIT_COLOR}">{line}</span>'
        return line

    def _card_lengths(self):
        """The systems' lengths of a finished run (rich text, one line each; "" else)."""
        kind, *args = self._status
        if kind == "finished":
            _outcome, length, n_bhe, _n_iter, extras = args
            return self._card_line(
                self.array_name,
                length,
                n_bhe,
                corrected=_corrected_from(extras.get("correction")),
                broken=bool(extras.get("violations")),
            )
        if kind != "finished_multi":
            return ""
        _outcome, per, _n_iter, extras = args
        broken = {v.get("index") for v in extras.get("violations") or []}
        lines = []
        for d in per:
            simulated = d.get("mode") == "sim"
            lines.append(
                self._card_line(
                    d.get("name"),
                    d.get("length"),
                    d.get("n_boreholes"),
                    simulated=simulated,
                    corrected=(
                        None
                        if simulated
                        else _corrected_from(extras.get("correction"), d.get("index"))
                    ),
                    broken=d.get("index") in broken,
                )
            )
        return "<br>".join(lines)

    @staticmethod
    def _set_look(widget, state):
        """Set the QSS property ``state`` of ``widget`` and style it again when it changed."""
        if widget.property("state") != state:
            widget.setProperty("state", state)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def _render_card(self):
        """The result card of an ended run (hidden before and while a run goes on)."""
        if self._status[0] not in _CARD_STATES:
            self.result_card.hide()
            return
        key = self._card_key()
        look = _CARD_LOOK.get(key, "error")
        self._set_look(self.result_card, look)
        self._set_look(self.lbl_result_head, look)
        self.lbl_result_head.setText(self._card_headline(key))
        reason = self._card_reason()
        self.lbl_result_reason.setText(reason)
        self.lbl_result_reason.setVisible(bool(reason))
        lengths = self._card_lengths()
        self.lbl_result_lengths.setText(lengths)
        self.lbl_result_lengths.setVisible(bool(lengths))
        count = run_notes_ui.count_notes(self._details_notes())
        self.btn_details.setText(self.tr("Details and notes (%1)").replace("%1", str(count)))
        self.btn_details.setToolTip(self.tr("The full result of the optimization and the notes on its inputs and its course"))
        self.result_card.show()

    def _with_extra_notes(self, notes):
        """``notes`` (``{"setup": [...], "run": [...]}``) with the project window's extra
        notes first among the set-up notes (each once; batch P1: the d_min notes, ROB-06)."""
        notes = dict(notes or {})
        extra = list(getattr(self, "_extra_notes", None) or [])
        setup = [n for n in notes.get("setup") or [] if str(n) not in extra]
        notes["setup"] = extra + setup
        notes["run"] = [n for n in notes.get("run") or [] if str(n) not in extra]
        return notes

    def _details_notes(self):
        """The notes the Details window lists: the set-up's and the run's, without the run
        note that repeats the broken limits (the result text lists them)."""
        notes = self._notes or {}
        repeated = self._repeated_note
        return {
            "setup": list(notes.get("setup") or []),
            "run": [n for n in notes.get("run") or [] if not repeated or n != repeated],
        }

    def _details_text(self):
        """The full result of an ended run for the Details window ("" before the end): the
        status text, then what iteration 0 of the charts is."""
        if self._status[0] not in _CARD_STATES:
            return ""
        text = self._status_text()
        if self._status[0] in ("finished", "finished_multi") and self._iters:
            if self._bracket_search():
                line = self.tr("In the charts, iterations 0 and 1 are the min. and the max. depth of the length search.")
            else:
                line = self.tr("In the charts, iteration 0 is the initial layout with its start length.")
            text += "\n\n" + line
        return text

    def _open_details(self):
        """The full result and the notes of the run in one window, centred over the app."""
        run_notes_ui.RunNotesDialog(
            self.window(),
            self._details_notes(),
            title=self.tr("Optimization details"),
            result=self._details_text(),
        ).exec()

    def _sync_run_buttons(self):
        """Cancel while a run is queued or running; Notes (n) before and while a run goes
        on (at its end the result card's Details has the notes)."""
        if getattr(self, "btn_notes", None) is None:
            return
        timer = getattr(self, "_start_timer", None)
        running = self.job_id is not None or (timer is not None and timer.isActive())
        self.btn_cancel_run.setVisible(running)
        run_notes_ui.update_notes_button(self.btn_notes, self._notes)
        if self._status[0] in _CARD_STATES:
            self.btn_notes.hide()

    def _outcome_text(self, outcome):
        """How a finished run ended, completing "Optimization %1"."""
        if outcome == "ok":
            return self.tr("successful")
        if outcome == "cancelled":
            return self.tr("cancelled")
        if outcome == "limits":
            return self.tr("finished, limits exceeded")
        return self.tr("finished (not converged)")

    def _finished_text(self, outcome, extras):
        """What follows the result lines: why a length search stopped, an early stop by the
        convergence thresholds, the broken limits."""
        text = self._length_search_text(outcome, extras.get("length_search"))
        text += self._early_stop_text(outcome, extras.get("early_stop"))
        lines = limit_report.violation_lines(extras.get("violations"), self.array_name)
        text += "".join("\n• " + line for line in lines)
        if lines and outcome == "limits":
            stop = extras.get("early_stop") or {}
            if stop.get("kind") == "iterations":
                # more iterations would follow the same path to the same stop
                text += "\n" + self.tr(
                    "This layout does not meet the limits. The convergence thresholds ended "
                    "the run on it: lower them (or enter 0 to switch them off) in the "
                    "optimization parameters, or check the limits."
                )
            else:
                text += "\n" + self.tr(
                    "This layout does not meet the limits. Allow more iterations or a larger "
                    "L_max in the optimization parameters, or check the limits."
                )
        return text

    def _length_search_text(self, outcome, search):
        """Why a length search did not end on the optimal length ("" otherwise)."""
        if outcome not in ("partial", "limits") or not search:
            return ""
        limit = {"Tmax": "T_max", "Tmin": "T_min", "soil": "ΔT_max"}.get(search.get("active"), "?")
        if search.get("status") == "infeasible":
            return "\n" + (
                self.tr(
                    "No feasible length up to L_max = %1 m: at L_max the limit %2 is still "
                    "violated by %3 K."
                )
                .replace("%2", limit)
                .replace("%3", f"{float(search['residual']):.2f}")
                .replace("%1", f"{float(search['length']):g}")
            )
        if search.get("status") == "maxiter":
            lo, hi = search["bracket"]
            return "\n" + (
                self.tr(
                    "The length search stopped after %1 steps without converging: the length "
                    "lies between %2 and %3 m; the feasible %3 m are shown."
                )
                .replace("%2", f"{float(lo):.2f}")
                .replace("%3", f"{float(hi):.2f}")
                .replace("%1", str(search.get("steps")))
            )
        return ""

    def _early_stop_text(self, outcome, stop):
        """The line of a run the convergence thresholds ended ("" otherwise)."""
        if not stop or outcome == "cancelled":
            return ""
        tl = float(stop.get("length_threshold") or 0.0)
        if stop.get("kind") == "length_search":
            return "\n" + (
                self.tr(
                    "The length search stopped when the length was known to within %1 m "
                    "(convergence threshold); the feasible end of that interval is shown."
                ).replace("%1", f"{tl:g}")
            )
        dl = float(stop.get("length") or 0.0)
        if stop.get("position") is None:
            return "\n" + (
                self.tr(
                    "Stopped before the iteration limit by the convergence threshold: in the "
                    "last %1 iterations no length changed by more than %2 m (threshold %3 m)."
                )
                .replace("%1", str(stop.get("streak") or 2))
                .replace("%2", f"{dl:.3f}")
                .replace("%3", f"{tl:g}")
            )
        return "\n" + (
            self.tr(
                "Stopped before the iteration limit by the convergence thresholds: in the last "
                "%1 iterations no length changed by more than %2 m (threshold %3 m) and no "
                "borehole moved more than %4 m (threshold %5 m)."
            )
            .replace("%1", str(stop.get("streak") or 2))
            .replace("%2", f"{dl:.3f}")
            .replace("%3", f"{tl:g}")
            .replace("%4", f"{float(stop.get('position') or 0.0):.3f}")
            .replace("%5", f"{float(stop.get('position_threshold') or 0.0):g}")
        )

    def _setup_col_plots(self):
        host = _PlotsHost()
        col = QVBoxLayout(host)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self._kpi_row = QHBoxLayout()
        self._kpi_row.setContentsMargins(0, 0, 0, 0)
        self._kpi_row.setSpacing(16)
        self.lbl_iter = QLabel()
        self.lbl_iter.setObjectName("kpiLabel")
        self.lbl_best = QLabel()
        self.lbl_best.setObjectName("kpiValue")
        self.lbl_best.setTextFormat(Qt.TextFormat.RichText)
        # wraps instead of being cut when several long plant names do not fit
        self.lbl_best.setWordWrap(True)
        self.lbl_best.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        # what iteration 0 and the cap shown are, and what the grey band is
        self.tip_iter = InfoTip(lambda: self.tr("Iteration 0 is the initial layout with its start length. Max. iterations in the optimization parameters counts it as the first iteration, so with 20 the last iteration is 19. A length search (positions fixed) starts with the min. and the max. depth as iterations 0 and 1. The points in the grey band after the dotted line are the final check: the final layout with the soil averaged down to its length and, if set, the variable flow, at every time step. Where a limit breaks or binds there, the length correction changes the length (positions kept)."))
        self._kpi_row.addWidget(
            with_info(self.lbl_iter, self.tip_iter, stretch=False), 0, Qt.AlignmentFlag.AlignTop
        )
        self._kpi_row.addWidget(self.lbl_best, 1)
        col.addLayout(self._kpi_row)

        # Layout plot and charts: side by side, or stacked in narrow windows.
        self._plots_box = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._plots_box.setContentsMargins(0, 0, 0, 0)
        self._plots_box.setSpacing(12)

        (
            self.layout_card,
            self._lbl_layout,
            self.fig_layout,
            self.canvas_layout,
            self.layout_bar,
        ) = self._plot_card()
        bind(self, self._lbl_layout, "Borehole layout (live)")
        # the start layout's regions on the layout plot (shown while the run has them)
        self.chk_regions = QCheckBox()
        bind(self, self.chk_regions, "Regions")
        self.chk_regions.setObjectName("regionsCheck")
        self.chk_regions.setChecked(True)
        self.chk_regions.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_regions.toggled.connect(self._on_regions_toggled)
        self.chk_regions.hide()
        card = self.layout_card.layout()
        card.removeWidget(self._lbl_layout)
        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(8)
        title_row.addWidget(self._lbl_layout, 1)
        title_row.addWidget(self.chk_regions, 0, Qt.AlignmentFlag.AlignVCenter)
        card.insertLayout(0, title_row)
        (
            self.charts_card,
            self._lbl_charts,
            self.fig_charts,
            self.canvas_charts,
            self.charts_bar,
        ) = self._plot_card()
        bind(self, self._lbl_charts, "Optimization progress")
        self._plots_box.addWidget(self.layout_card, 1)
        self._plots_box.addWidget(self.charts_card, 1)
        col.addLayout(self._plots_box, 1)
        # a canvas that got a new size draws again (once the size settles): the titles and
        # limit labels are fitted at the size shown (_fit_titles), legends and area labels
        self.canvas_charts.installEventFilter(self)
        self.canvas_layout.installEventFilter(self)

        host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.center_panel = host

    def _plot_card(self):
        """``(frame, title label, figure, canvas, chart toolbar)`` of one chart card.  The
        chart has the chart tools of the results and demand windows (pan, zoom, wheel zoom,
        reset, crop, save); a redraw of the live chart shows it whole again."""
        frame = QFrame()
        frame.setObjectName("plotCard")
        frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        fl = QVBoxLayout(frame)
        fl.setContentsMargins(12, 10, 12, 8)
        fl.setSpacing(4)
        label = QLabel()
        label.setObjectName("cardTitle")
        fl.addWidget(label)
        fig = Figure(figsize=(5, 4), dpi=100, layout="constrained")
        fig.set_facecolor("white")
        canvas = FigureCanvas(fig)
        canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        canvas.setMinimumSize(240, 200)
        bar = chart_toolbar(canvas, frame, coordinates=False)
        fl.addWidget(bar)
        fl.addWidget(canvas, 1)
        return frame, label, fig, canvas, bar

    def _setup_col_table(self):
        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.btn_table = QPushButton()
        bind(self, self.btn_table, "Table")
        self.btn_table.setObjectName("outlineButton")
        self.btn_table.setIcon(icon("table", "#3E6313", 16))
        self.btn_table.setIconSize(QSize(16, 16))
        fit_height(self.btn_table, 32)
        self.btn_table.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_table.clicked.connect(self._open_table_popup)
        toolbar.addWidget(self.btn_table, 0, Qt.AlignmentFlag.AlignLeft)
        self._toolbar_gap = toolbar.addStretch()
        # System whose positions the table shows and the export writes (several systems).
        self.cmb_system = QComboBox()
        self.cmb_system.setObjectName("systemSelect")
        fit_height(self.cmb_system, 32)
        self.cmb_system.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cmb_system.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.cmb_system.setMinimumContentsLength(10)
        self.cmb_system.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cmb_system.currentIndexChanged.connect(self._on_system_selected)
        self.cmb_system.hide()
        toolbar.addWidget(self.cmb_system, 1)
        col.addLayout(toolbar)

        self.table = QTableWidget(0, 3)
        self.table.setObjectName("layoutTable")
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        header = self.table.horizontalHeader()
        # Columns are sized once per fill (ResizeToContents would re-measure all
        # rows on every cell change: quadratic in the number of BHEs).
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setMinimumSectionSize(72)
        header.setStretchLastSection(False)
        self.table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.table.setMinimumHeight(180)
        self._apply_table_headers()
        col.addWidget(self.table, 1)

        self.btn_export = QPushButton()
        bind(self, self.btn_export, "Export layout (GeoJSON)")
        self.btn_export.setObjectName("exportButton")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.setEnabled(False)
        self.btn_export.clicked.connect(self._export_layout)
        col.addWidget(self.btn_export)

        holder = QWidget()
        holder.setLayout(col)
        holder.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.right_panel = holder

    def _apply_table_headers(self):
        self.table.setHorizontalHeaderLabels([self.tr("Name"), self.tr("X [m]"), self.tr("Y [m]")])

    def retranslateUi(self):
        """Update the optimization window title and labels."""
        self.setWindowTitle(self.tr("OptiGeoS - Optimization (%1)").replace("%1", self.array_name))
        if getattr(self, "_page_title", None) is not None:
            self._page_title.setText(self.tr("Run optimization"))
        if getattr(self, "_info_box", None) is not None:
            self._info_box.setTitle(self.tr("Optimization configuration"))
        if getattr(self, "chk_regions", None) is not None:
            self.chk_regions.setToolTip(
                self.tr("The regions of the initial layout (system configuration): the optimization moves each BHE inside its own region.")
            )
        self._render_info()
        self._render_status()
        self._apply_table_headers()
        self._update_kpis()
        self._redraw()

    def _on_regions_toggled(self, *_):
        if getattr(self, "fig_layout", None) is not None:
            self._draw_layout()

    # ------------------------------------------------------------- responsive
    def _available_width(self):
        return available_width(self, self.content_scroll, margin=40)

    def _table_fit_width(self):
        """Width that shows every table column and the toolbar above it in full."""
        t = self.table
        t.resizeColumnsToContents()
        width = (
            t.verticalHeader().sizeHint().width()
            + t.horizontalHeader().length()
            + t.verticalScrollBar().sizeHint().width()
            + 2 * t.frameWidth()
            + 2
        )
        if self._multi():
            toolbar = self.btn_table.sizeHint().width() + 8 + self.cmb_system.sizeHint().width()
            width = max(width, min(toolbar, _TABLE_MAX))
        return max(_TABLE_MIN, width)

    def _left_width(self):
        """Width of the settings column: its design width at the text size, or what its
        content needs when that is more (the box title, a long word; at most
        ``_LEFT_GROW`` times the design width), and room for its scroll bar."""
        base = scale_px(_LEFT_W)
        # the rows just rebuilt (_render_info) count in the card's minimum width
        self._info_layout.activate()
        need = self.left_panel.minimumSizeHint().width()
        bar = self.left_scroll.verticalScrollBar().sizeHint().width()
        return min(max(base, need), round(base * _LEFT_GROW)) + bar

    def _side_width(self):
        """Width of the side column(s): the settings box, or the table when that needs more."""
        return max(self._left_width(), self._table_w)

    def _place_left_panel(self, scrolled):
        """The settings card in its own scroll area (``scrolled``), or taken out of it for
        the stacked page, which scrolls as a whole."""
        card = self.left_panel
        if scrolled:
            if self.left_scroll.widget() is not card:
                self.left_scroll.setWidget(card)
                # the scroll area fills its widget's background; the card draws its own
                card.setAutoFillBackground(False)
        elif self.left_scroll.widget() is card:
            self.left_scroll.takeWidget()

    def _left_item(self):
        """What the page grid holds for the settings: the scroll area, or the card alone."""
        return self.left_panel if self._responsive_mode == "mobile" else self.left_scroll

    def _refit_left(self):
        """The settings changed (rows, status, notes, language): the column's width and
        the layout that width allows."""
        if getattr(self, "left_scroll", None) is None or self._responsive_mode is None:
            return
        self._refit_table()
        if self._layout_ready:
            self._update_responsive_layout()

    def _set_desktop_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self._left_item(), 0, 0)
        self.content_grid.addWidget(self.center_panel, 0, 1)
        self.content_grid.addWidget(self.right_panel, 0, 2)
        self.content_grid.setColumnStretch(1, 1)
        self.content_grid.setRowStretch(0, 1)

    def _set_tablet_layout(self):
        # Settings and table share the left column; the plots get the rest.
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self._left_item(), 0, 0)
        self.content_grid.addWidget(self.right_panel, 1, 0)
        self.content_grid.addWidget(self.center_panel, 0, 1, 2, 1)
        self.content_grid.setColumnStretch(1, 1)
        self.content_grid.setRowStretch(1, 1)

    def _set_mobile_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self._left_item(), 0, 0)
        self.content_grid.addWidget(self.center_panel, 1, 0)
        self.content_grid.addWidget(self.right_panel, 2, 0)
        self.content_grid.setColumnStretch(0, 1)
        self.content_grid.setRowStretch(1, 1)

    def _apply_panel_policies(self, mode):
        header = self.table.horizontalHeader()
        if mode == "mobile":
            self.left_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            self.right_panel.setMinimumWidth(0)
            self.right_panel.setMaximumWidth(QT_MAX)
            self.right_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            self.right_panel.setMinimumHeight(320)
            header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)  # full width
        else:
            header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
            self.left_panel.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
            )
            self.right_panel.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
            self.right_panel.setMinimumHeight(260)
        side = 0 if mode == "desktop" else 4
        self._kpi_row.setContentsMargins(side, 0, side, 0)

    def _refit_table(self):
        """Size the table column(s) and the settings column; the table only grows, so it
        does not jump per iterate."""
        if self._responsive_mode == "mobile":
            return
        self._table_w = max(self._table_w, self._table_fit_width())
        if self._responsive_mode == "tablet":
            # settings and table are stacked in one column of the same width
            w = self._side_width()
            self.left_scroll.setFixedWidth(w)
            self.right_panel.setFixedWidth(w)
        else:
            self.left_scroll.setFixedWidth(self._left_width())
            self.right_panel.setFixedWidth(self._table_w)

    def _mode_for(self, vw):
        """Layout mode; the desktop grid only where its centre fits plots side by side."""
        mode = layout_mode(vw, desktop=BP_DESKTOP, laptop=BP_LAPTOP)
        spacing = self.content_grid.horizontalSpacing() or 16
        table_w = max(self._table_w, _TABLE_MIN)
        side = self._left_width() + table_w + 2 * spacing
        if mode == "desktop" and vw - side < _SIDE_BY_SIDE_MIN:
            mode = "tablet"
        return mode

    def _centre_width(self, vw):
        spacing = self.content_grid.horizontalSpacing() or 16
        if self._responsive_mode == "desktop":
            return vw - self._left_width() - max(self._table_w, _TABLE_MIN) - 2 * spacing
        if self._responsive_mode == "tablet":
            return vw - self._side_width() - spacing
        return vw

    def _centre_minimum(self):
        """The centre's minimum height with the plots side by side: the height the page
        shows (the page then does not scroll for the charts), at most :data:`_CENTRE_MIN`
        and at least :data:`_CENTRE_MIN_FLOOR`.  The side columns share the centre's rows,
        so they add nothing to it."""
        view = self.content_scroll.viewport().height()
        if view <= 0:
            return _CENTRE_MIN
        margins = self.content_grid.contentsMargins()
        room = view - margins.top() - margins.bottom()
        return max(_CENTRE_MIN_FLOOR, min(_CENTRE_MIN, room))

    def _set_plot_direction(self, side_by_side):
        if side_by_side == self._side_by_side:
            return
        self._side_by_side = side_by_side
        if side_by_side:
            self._plots_box.setDirection(QBoxLayout.Direction.LeftToRight)
            self._plots_box.setStretch(0, 1)
            self._plots_box.setStretch(1, 1)
            self.layout_card.setMinimumHeight(0)
            self.charts_card.setMinimumHeight(0)
            self.center_panel.setMinimumHeight(self._centre_minimum())
        else:
            self._plots_box.setDirection(QBoxLayout.Direction.TopToBottom)
            self.layout_card.setMinimumHeight(360)
            self.charts_card.setMinimumHeight(520)
            self.center_panel.setMinimumHeight(360 + 520 + 60)

    def _update_responsive_layout(self):
        vw = self._available_width()
        mode = self._mode_for(vw)
        if mode != self._responsive_mode:
            self._responsive_mode = mode
            self._place_left_panel(scrolled=mode != "mobile")
            self._apply_panel_policies(mode)
            if mode == "desktop":
                self._set_desktop_layout()
            elif mode == "tablet":
                self._set_tablet_layout()
            else:
                self._set_mobile_layout()
            self._refit_table()
            self._left_item().show()
            self.left_panel.show()
            self.center_panel.show()
            self.right_panel.show()
        if vw > 0:
            wide = mode != "mobile" and self._centre_width(vw) >= _SIDE_BY_SIDE_MIN
            self._set_plot_direction(wide)
        if self._side_by_side:
            # the visible height changes with the window (app_shell T3: adaptive minimum)
            minimum = self._centre_minimum()
            if self.center_panel.minimumHeight() != minimum:
                self.center_panel.setMinimumHeight(minimum)

    def showEvent(self, event):
        """Apply the responsive layout after the window is shown."""
        super().showEvent(event)
        if not getattr(self, "_layout_ready", False):
            self._layout_ready = True
            QTimer.singleShot(0, self._update_responsive_layout)

    def resizeEvent(self, event):
        """Apply the layout that fits the new size."""
        super().resizeEvent(event)
        if getattr(self, "_layout_ready", False) and not self._closing:
            self._update_responsive_layout()
            self._redraw_timer.start()

    def eventFilter(self, watched, event):  # noqa: N802 (Qt API)
        """A chart canvas that got a new size is drawn again once the size settles (the
        page's own resize does not cover a canvas that its layout resizes later)."""
        canvases = (getattr(self, "canvas_charts", None), getattr(self, "canvas_layout", None))
        if (
            event.type() == QEvent.Type.Resize
            and getattr(self, "_layout_ready", False)
            and not self._closing
            and watched in canvases
        ):
            self._redraw_timer.start()
        return super().eventFilter(watched, event)

    def text_size_changed(self):
        """Follow a live text size change (``gui.style.live``): the run indicator's spacing
        and its turning circle, the result card's spacing, the widths of the settings
        column and the table, and the charts (their fonts follow the text size).  The
        fixed heights of the table button and the system choice follow by themselves
        (``fit_height``)."""
        self._busy_layout.setContentsMargins(12, fit_px(16), 12, fit_px(14))
        self._busy_layout.setSpacing(fit_px(10))
        self.spinner.setFixedSize(fit_px(_SPINNER), fit_px(_SPINNER))
        self._card_layout.setSpacing(fit_px(6))
        # the table column only grows during a run; measured again at the new size
        self._table_w = 0
        self._refit_left()
        self._redraw()

    # --- constraints (read-only display) ---
    def _merged_constraints(self):
        params, _ = gui_adapter.parameters_from_state(self.array_states)
        return params.get("constraints", {})

    def _read_limits(self):
        c = self._merged_constraints()
        self._limits = {
            "t_out_min": _num(c.get("T_min")),
            "t_out_max": _num(c.get("T_max")),
            "soil_dt": _num(c.get("Delta_T_max_border")),
        }
        # The soil constraint at the boundary is part of the system design only.
        self._soil_on = not self._length_goal() and self._limits["soil_dt"] is not None

    # --- systems of the run ---
    def _to_frame(self, xy, georef=None):
        """Run-frame metres -> the plant configuration's X/Y (the numbers of its table)."""
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        if not len(xy):
            return xy
        lonlat = gui_adapter.metric_to_lonlat(xy, georef)
        return np.array([geo.latlon_to_metres(lat, lon) for lon, lat in lonlat], dtype=float)

    def _geom_to_frame(self, geom, georef=None):
        if geom is None or geom.is_empty:
            return None

        def fn(x, y, z=None):
            xy = self._to_frame(np.column_stack([np.ravel(x), np.ravel(y)]), georef)
            return xy[:, 0], xy[:, 1]

        return shp_transform(fn, geom)

    def _cells_to_frame(self, rings, georef=None):
        """The regions of a start layout (run-frame rings ``[[x, y], ...]``) as (k, 2)
        rings in the plant configuration's X/Y; None without any."""
        clean = []
        for ring in rings or []:
            try:
                xy = np.asarray(ring, dtype=float).reshape(-1, 2)
            except (TypeError, ValueError):
                continue
            if len(xy) >= 3 and np.isfinite(xy).all():
                clean.append(xy)
        if not clean:
            return None
        flat = self._to_frame(np.vstack(clean), georef)  # one transformation for all
        out, k = [], 0
        for xy in clean:
            out.append(flat[k : k + len(xy)])
            k += len(xy)
        return out

    def _systems_from_cfg(self, cfg):
        """The systems of the run: several from ``cfg.metadata["systems"]``, else this plant.

        An optimized system shows its start layout from the start: the start positions
        (``"positions"`` of a joint run's system, ``cfg.start_positions`` of a single
        plant, a length optimization's fixed positions) and their regions (``"start_cells"``
        / ``cfg.metadata["start_cells"]``: rings in the run's frame)."""
        meta = cfg.metadata or {}
        spec = meta.get("systems") or []
        systems = []
        for i, s in enumerate(spec):
            pos = s.get("positions")
            system = _System(
                s.get("name") or f"{i + 1}",
                s.get("index", i + 1),
                s.get("mode", "opt") != "sim",
                self._geom_to_frame(s.get("polygon"), self._georef),
                self._to_frame(pos, self._georef) if pos is not None else None,
                _num(s.get("length")),
                s.get("pilots"),
                s.get("names") or (),
            )
            if system.optimized and system.positions is not None and len(system.positions):
                system.start = system.positions.copy()
            system.cells = self._cells_to_frame(s.get("start_cells"), self._georef)
            systems.append(system)
        if not systems:
            # The area keeps its own frame (in length mode the results use the BHE frame).
            area_georef = meta["area_georef"] if "area_georef" in meta else self._georef
            start = getattr(cfg, "start_positions", None)
            if start is None:
                start = getattr(cfg, "fixed_positions", None)
            pos = None
            if start is not None and len(start):
                pos = self._to_frame(start, self._georef)
            system = _System(
                self.array_name,
                self.array_index,
                True,
                self._geom_to_frame(cfg.polygon, area_georef),
                pos,
                names=meta.get("bhe_names") or (),
            )
            if pos is not None:
                system.start = pos.copy()
            system.cells = self._cells_to_frame(meta.get("start_cells"), self._georef)
            systems = [system]
        return systems

    def _has_cells(self):
        return any(s.cells for s in self._systems)

    def _multi(self):
        return len(self._systems) > 1

    def _pilot_mask(self, system, n):
        if self._multi():
            mask = np.asarray(system.pilots if system.pilots is not None else [], dtype=bool)
            return mask if mask.shape == (n,) else np.zeros(n, dtype=bool)
        return np.asarray(self._pilots(n), dtype=bool)

    # --- plotting ---
    def _redraw(self):
        if getattr(self, "fig_charts", None) is None or getattr(self, "_closing", False):
            return
        self._draw_layout()
        self._draw_charts()

    def _draw_layout(self):
        fig = self.fig_layout
        fig.clear()
        ax = fig.add_subplot(111)
        xs, ys = [], []
        for s in self._systems:
            if s.polygon is not None:
                x0, y0, x1, y1 = s.polygon.bounds
                xs += [x0, x1]
                ys += [y0, y1]
            if s.positions is not None and len(s.positions):
                xs += list(s.positions[:, 0])
                ys += list(s.positions[:, 1])
        span = max(max(xs) - min(xs), max(ys) - min(ys), 1.0) if xs else 1.0
        handles, labels = [], []
        any_opt = any_pilot = any_start = False
        show_cells = self._has_cells() and getattr(self, "chk_regions", None) is not None
        show_cells = show_cells and self.chk_regions.isChecked()
        for s in self._systems:
            if show_cells and s.cells:
                # the start layout's regions: each BHE moves inside its own one
                for ring in s.cells:
                    ax.add_patch(
                        MplPolygon(
                            ring,
                            closed=True,
                            facecolor=to_rgba(_CELL_COLOR, 0.05),
                            edgecolor=_CELL_COLOR,
                            linewidth=0.9,
                            linestyle=(0, (4, 3)),
                            zorder=2,
                        )
                    )
            path = _polygon_path(s.polygon) if s.polygon is not None else None
            style = "-" if s.optimized else (0, (5, 3))
            if path is not None:
                ax.add_patch(
                    PathPatch(
                        path,
                        facecolor=to_rgba(s.fill, 0.6),
                        edgecolor=s.line,
                        linewidth=1.6,
                        linestyle=style,
                        zorder=1,
                    )
                )
                x0, _y0, x1, y1 = s.polygon.bounds
                label = s.name if s.length is None else f"{s.name}   L = {s.length:.1f} m"
                ann = ax.annotate(
                    label,
                    (x0, y1),
                    xytext=(0, 5),
                    textcoords="offset points",
                    fontsize=chart_pt(8.5),
                    color=s.line,
                    fontweight="bold",
                    va="bottom",
                    ha="left",
                    zorder=8,
                    bbox=dict(boxstyle="round,pad=0.2", fc="white", ec="none", alpha=0.85),
                )
                # not part of the layout: a long name must not shrink the map
                ann.set_in_layout(False)
                labels.append((ann, s.name, (x1, y1)))
            if self._multi():
                # area style with the marker style of its BHEs on top
                area = Patch(
                    facecolor=to_rgba(s.fill, 0.6), edgecolor=s.line, linewidth=1.4, linestyle=style
                )
                bhe = Line2D(
                    [],
                    [],
                    linestyle="none",
                    marker="o",
                    markersize=5,
                    markerfacecolor=_BHE_COLOR if s.optimized else "white",
                    markeredgecolor="black" if s.optimized else _BHE_COLOR,
                    markeredgewidth=0.8 if s.optimized else 1.3,
                )
                handles.append(((area, bhe), f"{s.name} ({self._mode_text(s)})"))
            pos = s.positions
            if pos is None or not len(pos):
                continue
            if s.optimized and s.start is not None and s.start.shape == pos.shape:
                # start positions of the BHEs that moved visibly (2 % of the plot span)
                moved = np.hypot(*(pos - s.start).T) > 0.02 * span
                if moved.any():
                    any_start = True
                    ax.scatter(
                        s.start[moved, 0],
                        s.start[moved, 1],
                        marker="+",
                        s=34,
                        c=_START_COLOR,
                        linewidths=1.0,
                        zorder=3,
                    )
            pilots = self._pilot_mask(s, len(pos))
            normal = pos[~pilots]
            if s.optimized:
                any_opt = True
                ax.scatter(
                    normal[:, 0],
                    normal[:, 1],
                    s=42,
                    c=_BHE_COLOR,
                    edgecolors="black",
                    linewidths=0.8,
                    zorder=5,
                )
            else:
                ax.scatter(
                    normal[:, 0],
                    normal[:, 1],
                    s=42,
                    facecolors="white",
                    edgecolors=_BHE_COLOR,
                    linewidths=1.5,
                    zorder=5,
                )
            if pilots.any():
                any_pilot = True
                ax.scatter(
                    pos[pilots, 0],
                    pos[pilots, 1],
                    s=50,
                    c=gui_adapter.PILOT_COLOR,
                    edgecolors="black",
                    linewidths=0.8,
                    zorder=6,
                )

        # the convex hull of all areas while its soil limit is checked (batch P4), in the
        # style of its curve in the progress chart
        areas = [s.polygon for s in self._systems if s.polygon is not None]
        if (self._multi() and len(areas) > 1 and self._soil_on
                and any(v is not None for v in self._hull)):
            hull = unary_union(areas).convex_hull
            if hull.geom_type == "Polygon":
                hx, hy = hull.exterior.xy
                ax.plot(hx, hy, color=_HULL_COLOR, linewidth=1.4, linestyle="-.", zorder=4)
                handles.append(
                    (
                        Line2D([], [], color=_HULL_COLOR, linewidth=1.4, linestyle="-."),
                        self.tr("Hull (all systems)"),
                    )
                )

        def marker(face, edge, label, mk="o", size=7, width=0.8):
            return (
                Line2D(
                    [],
                    [],
                    linestyle="none",
                    marker=mk,
                    markersize=size,
                    markerfacecolor=face,
                    markeredgecolor=edge,
                    markeredgewidth=width,
                ),
                label,
            )

        if any_opt and not self._multi():
            handles.append(marker(_BHE_COLOR, "black", self.tr("BHE (optimized)")))
        if any_pilot:
            handles.append(marker(gui_adapter.PILOT_COLOR, "black", self.tr("Pilot boreholes")))
        if any_start:
            handles.append(marker(_START_COLOR, _START_COLOR, self.tr("Initial layout"), "+", 8, 1.2))
        if show_cells:
            handles.append(
                (
                    Line2D([], [], color=_CELL_COLOR, linewidth=1.0, linestyle=(0, (4, 3))),
                    self.tr("Regions"),
                )
            )

        ax.set_xlabel(self.tr("x [m]"), fontsize=chart_pt(9), color=_TEXT)
        ax.set_ylabel(self.tr("y [m]"), fontsize=chart_pt(9), color=_TEXT)
        self._style_axes(ax)
        if handles:
            self._add_legend(fig, handles, "outside lower center")
        if xs and ys:
            pad = max(2.0, 0.06 * span)
            # room above the areas for their name labels
            self._fit_equal(
                fig,
                ax,
                (min(xs) - pad, max(xs) + pad),
                (min(ys) - pad, max(ys) + pad + 0.07 * span),
            )
        self._declutter_labels(fig, ax, labels)
        self.canvas_layout.draw_idle()

    @staticmethod
    def _fit_equal(fig, ax, xlim, ylim):
        """Equal scale in x and y, filling the plot area the layout gives the axes.

        The shorter side of the data box is widened to the shape of that area (a
        matplotlib "datalim" aspect with fixed limits may cut the data instead).
        """
        ax.set_xlim(*xlim)
        ax.set_ylim(*ylim)
        ax.set_aspect("equal", adjustable="box")
        try:
            fig.draw_without_rendering()
        except Exception:
            return
        box = ax.get_position(original=True)
        w = box.width * fig.get_figwidth()
        h = box.height * fig.get_figheight()
        dx, dy = xlim[1] - xlim[0], ylim[1] - ylim[0]
        if w <= 0 or h <= 0 or dx <= 0 or dy <= 0:
            return
        if dx / dy < w / h:
            grow = (dy * w / h - dx) / 2
            ax.set_xlim(xlim[0] - grow, xlim[1] + grow)
        else:
            grow = (dx * h / w - dy) / 2
            ax.set_ylim(ylim[0] - grow, ylim[1] + grow)

    @staticmethod
    def _add_legend(fig, handles, loc):
        """Figure legend of ``(handle, label)`` pairs, as many columns as fit the width."""
        size = chart_pt(8)
        prop = FontProperties(size=size)
        em = size * fig.dpi / 72
        try:
            renderer = fig.canvas.get_renderer()
            widths = [
                renderer.get_text_width_height_descent(label, prop, ismath=False)[0]
                for _h, label in handles
            ]
        except Exception:
            widths = [0.6 * em * len(label) for _h, label in handles]
        items = [w + (2.0 + 0.4) * em for w in widths]
        gap = 1.2 * em
        avail = fig.get_figwidth() * fig.dpi - 2 * em
        ncols = 1
        for n in range(len(items), 1, -1):
            # matplotlib splits the entries into columns like np.array_split
            cols = [max(c) for c in np.array_split(np.asarray(items), n) if len(c)]
            if sum(cols) + gap * (len(cols) - 1) <= avail:
                ncols = n
                break
        fig.legend(
            [h for h, _label in handles],
            [label for _h, label in handles],
            loc=loc,
            ncols=ncols,
            fontsize=size,
            frameon=False,
            handletextpad=0.4,
            columnspacing=1.2,
            handler_map={tuple: HandlerTuple(ndivide=None, pad=0)},
        )

    @staticmethod
    def _declutter_labels(fig, ax, labels):
        """Each area label: full text, else only the name (right-aligned if needed), else hidden.

        A label is kept only if it stays inside the plot and does not overlap a
        label placed before it.
        """
        if not labels:
            return
        try:
            fig.draw_without_rendering()
            renderer = fig.canvas.get_renderer()
        except Exception:
            return
        frame = ax.get_window_extent(renderer)
        placed = []

        def fits(ann):
            b = ann.get_window_extent(renderer)
            inside = b.x0 >= frame.x0 - 2 and b.x1 <= frame.x1 + 2 and b.y1 <= frame.y1 + 2
            return inside and not any(b.overlaps(p) for p in placed), b

        for ann, name, top_right in labels:
            ok, box = fits(ann)
            if not ok:
                ann.set_text(name)
                ok, box = fits(ann)
            if not ok:
                # anchor at the area's top right corner instead of its top left
                ann.xy = top_right
                ann.set_horizontalalignment("right")
                ok, box = fits(ann)
            if ok:
                placed.append(box)
            else:
                ann.set_visible(False)

    def _fluid_reference(self):
        """Where the fluid limits of the run apply ("outlet", "inlet" or "mean"; None when
        the systems of a joint run differ): the run's configuration, before it is built the
        systems' inputs (batch P1, OW-01)."""
        cfg = self.cfg
        if cfg is not None and getattr(cfg, "systems", None):
            refs = {
                fluid_reference.normalise(getattr(s, "fluid_reference", None)) for s in cfg.systems
            }
        elif cfg is not None:
            refs = {fluid_reference.normalise(getattr(cfg, "fluid_reference", None))}
        else:
            plants = self._plants or [{"states": self.array_states}]
            refs = {
                gui_adapter.fluid_limits_entry(p.get("states"))["reference"] for p in plants
            }
        if len(refs) > 1:
            return None
        return refs.pop() if refs else fluid_reference.DEFAULT

    def _fluid_titles(self):
        """The short titles of the min. / max. fluid temperature charts (batch P3, B-07a):
        the symbol in math mode and the point the limits apply to, e.g.
        "$T^{fluid}_{min}$ at the BHE outlet (°C)"; systems with different points: the symbol
        alone."""
        ref = self._fluid_reference()
        if ref is None:
            return self.tr("$T^{fluid}_{min}$ (°C)"), self.tr("$T^{fluid}_{max}$ (°C)")
        if ref == "inlet":
            return (
                self.tr("$T^{fluid}_{min}$ at the BHE inlet (°C)"),
                self.tr("$T^{fluid}_{max}$ at the BHE inlet (°C)"),
            )
        if ref == "mean":
            return (
                self.tr("Mean $T^{fluid}_{min}$ (°C)"),
                self.tr("Mean $T^{fluid}_{max}$ (°C)"),
            )
        return (
            self.tr("$T^{fluid}_{min}$ at the BHE outlet (°C)"),
            self.tr("$T^{fluid}_{max}$ at the BHE outlet (°C)"),
        )

    def _chart_rows(self):
        """``(key, title, limit, limit colour, limit label)`` of the charts to show."""
        lim = self._limits
        title_min, title_max = self._fluid_titles()
        rows = [
            ("length", self.tr("Borehole length $L$ (m)"), None, None, ""),
            (
                "t_out_min",
                title_min,
                lim.get("t_out_min"),
                _T_MIN_COLOR,
                r"$T_\mathrm{min}$",
            ),
            (
                "t_out_max",
                title_max,
                lim.get("t_out_max"),
                _T_MAX_COLOR,
                r"$T_\mathrm{max}$",
            ),
        ]
        if self._soil_on:
            rows.append(
                (
                    "soil_dt",
                    self.tr("$\\Delta T^{soil}$ at the property boundary (K)"),
                    lim.get("soil_dt"),
                    _LIMIT_COLOR,
                    r"$\Delta T_\mathrm{max}$",
                )
            )
        return rows

    @staticmethod
    def _plot_series(ax, x, y, cx, color, width, style):
        """One series on a chart: the optimizer's iterates as a line (``style``, ``width``)
        from a hollow square at the initial layout (the first report, x = 0), the points of
        the final check (x ≥ ``cx``) hollow on a dashed line of their own, the last value
        filled.  Returns ``(first, last)``: the indices of the start value (None when the
        series has none at the first report) and of the last finite value."""
        finite = np.isfinite(y)
        opt = np.ones(x.size, dtype=bool) if cx is None else x < cx
        chk = ~opt
        last = int(np.flatnonzero(finite)[-1])
        first = 0 if finite[0] and opt[0] else None
        if opt.any():
            ax.plot(
                x[opt], y[opt], color=color, linewidth=width, linestyle=style, zorder=4,
                gid=_GID_OPT,
            )
        if (chk & finite).any():
            ax.plot(
                x[chk],
                y[chk],
                color=color,
                linestyle=(0, (4, 2)),
                linewidth=1.2,
                marker="o",
                markersize=3.5,
                markerfacecolor="white",
                markeredgecolor=color,
                zorder=4,
                gid=_GID_CHECK,
            )
        if first is not None:
            ax.plot(
                x[first],
                y[first],
                linestyle="none",
                marker="s",
                markersize=4.5,
                markerfacecolor="white",
                markeredgecolor=color,
                markeredgewidth=1.3,
                zorder=5,
                gid=_GID_START,
            )
        if last != first:
            ax.plot(x[last], y[last], "o", color=color, markersize=4.5, zorder=5, gid=_GID_LAST)
        return first, last

    def _draw_charts(self):
        fig = self.fig_charts
        fig.clear()
        rows = self._chart_rows()
        axes = fig.subplots(len(rows), 1, sharex=True)
        axes = np.atleast_1d(axes)
        x = np.asarray(self._iters, dtype=float)
        multi = self._multi()
        # the first x of the final check (None: not reached); its grey band starts half an
        # iteration before it
        cx = self._correction_x
        units = {"length": "m", "t_out_min": "°C", "t_out_max": "°C", "soil_dt": "K"}
        titles, lefts = [], []
        # the axis from 0 (the initial layout); it grows with the run (at least 10
        # iterations wide), with room on the right for the value label of the latest iterate
        span = max(float(x.max()) if x.size else 0.0, _MIN_X_SPAN)
        x_right = span + 0.15 * span + 0.8
        for ax, (key, title, limit, lcolor, lname) in zip(axes, rows):
            left = ax.set_title(title, loc="left", fontsize=chart_pt(9), color=_TEXT, pad=3)
            lefts.append(left)
            series, marks = [], []
            for s in self._systems:
                y = np.array([np.nan if v is None else v for v in s.hist[key]], dtype=float)
                if not x.size or y.size != x.size or not np.isfinite(y).any():
                    continue
                series.append(y)
                first, last = self._plot_series(ax, x, y, cx, s.line, 1.6, "-")
                if not multi:
                    # the start value and the latest one, labelled
                    for i in dict.fromkeys(j for j in (first, last) if j is not None):
                        text = f"{y[i]:.2f} K" if key == "soil_dt" else f"{y[i]:.1f} {units[key]}"
                        marks.append((x[i], y[i], text, s.line))
            if key == "soil_dt" and multi:
                h = np.array([np.nan if v is None else v for v in self._hull], dtype=float)
                if x.size and h.size == x.size and np.isfinite(h).any():
                    series.append(h)
                    self._plot_series(ax, x, h, cx, _HULL_COLOR, 1.4, "-.")
            # the whole curves and the limit line always show (batch P3, B-07a)
            yr = _y_range(series, limit)
            if yr is not None:
                ax.set_ylim(*yr)
            y0, y1 = ax.get_ylim()
            if cx is not None:
                # the final check: a grey band from half an iteration before its first point
                # (wide enough for a moved view), a dotted line at its left edge
                ax.axvspan(
                    cx - 0.5, x_right + 10.0 * span, color=_BAND_COLOR, linewidth=0, zorder=0,
                    gid=_BAND_GID,
                )
                ax.axvline(
                    cx - 0.5, color=_CORRECTION_COLOR, linestyle=":", linewidth=1.4, zorder=3
                )

            def offset(y):
                # value labels go below a point in the top part, clear of the title row
                high = (y - y0) > 0.7 * (y1 - y0)
                return ((0, -3), "top") if high else ((0, 2), "bottom")

            if limit is not None:
                # the dashed line in the chart, its value in the title row (right)
                ax.axhline(limit, color=lcolor, linestyle="--", linewidth=1.0, zorder=3)
                right = ax.set_title(
                    f"{lname} = {limit:g} {units[key]}",
                    loc="right",
                    fontsize=chart_pt(8),
                    color=lcolor,
                    pad=3,
                )
                titles.append((ax, left, right, limit))
            for xi, yi, text, color in marks:
                (dx, dy), va = offset(yi)
                ax.annotate(
                    text,
                    (xi, yi),
                    xytext=(5 + dx, dy),
                    textcoords="offset points",
                    fontsize=chart_pt(8),
                    color=color,
                    va=va,
                    zorder=6,
                    annotation_clip=False,
                ).set_in_layout(False)
            self._style_axes(ax)
        last = axes[-1]
        last.set_xlabel(self.tr("Iteration"), fontsize=chart_pt(9), color=_TEXT)
        last.xaxis.set_major_locator(MaxNLocator(integer=True))
        # half an iteration of room left of the initial layout (its square stays whole)
        last.set_xlim(-0.5, x_right)
        if cx is not None:
            self._mark_final_check(axes[0], cx - 0.5)
        if multi:
            handles = [
                (Line2D([], [], color=s.line, linewidth=1.8), note_text(s.name))
                for s in self._systems
            ]
            if self._soil_on and any(v is not None for v in self._hull):
                handles.append(
                    (
                        Line2D([], [], color=_HULL_COLOR, linewidth=1.4, linestyle="-."),
                        self.tr("Hull (all systems)"),
                    )
                )
            if cx is not None:
                handles.append(
                    (
                        Line2D(
                            [],
                            [],
                            color=_CORRECTION_COLOR,
                            linestyle=(0, (4, 2)),
                            marker="o",
                            markersize=4,
                            markerfacecolor="white",
                        ),
                        self.tr("Final check"),
                    )
                )
            self._add_legend(fig, handles, "outside upper center")
        self._fit_titles(fig, titles, lefts)
        self.canvas_charts.draw_idle()

    def _mark_final_check(self, ax, x0):
        """"Final check" at the top of the dotted line ``x0`` where the grey band of the
        final check starts (the top chart): right of the line, left of it when the label
        would leave the chart."""
        label = ax.annotate(
            self.tr("Final check"),
            (x0, 1),
            xycoords=ax.get_xaxis_transform(),
            xytext=(4, -3),
            textcoords="offset points",
            ha="left",
            va="top",
            fontsize=chart_pt(8),
            color=_CORRECTION_COLOR,
            zorder=4.5,
            annotation_clip=False,
            bbox=dict(boxstyle="square,pad=0.1", fc="white", ec="none", alpha=0.85),
        )
        label.set_in_layout(False)
        try:
            fig = ax.figure
            fig.draw_without_rendering()
            renderer = fig.canvas.get_renderer()
            if label.get_window_extent(renderer).x1 > ax.get_window_extent(renderer).x1:
                label.set_horizontalalignment("right")
                label.xyann = (-4, -3)
        except Exception:
            pass

    @staticmethod
    def _fit_titles(fig, titles, lefts=()):
        """A chart title wider than the room right of it gets a smaller font (never cut,
        batch P3); where a limit label clashes with the chart title, put it at its dashed
        line."""
        if not titles and not lefts:
            return
        try:
            fig.draw_without_rendering()
            renderer = fig.canvas.get_renderer()
        except Exception:
            return
        for left in lefts:
            ext = left.get_window_extent(renderer)
            room = fig.bbox.x1 - ext.x0 - 2.0
            if ext.width > room > 0:
                left.set_fontsize(max(left.get_fontsize() * room / ext.width, 5.0))
        for ax, left, right, limit in titles:
            if left.get_window_extent(renderer).x1 + 6 <= right.get_window_extent(renderer).x0:
                continue
            text, color = right.get_text(), right.get_color()
            right.set_text("")
            y0, y1 = ax.get_ylim()
            above = (limit - y0) < 0.85 * (y1 - y0)
            box = ax.get_window_extent(renderer)

            def place(side):
                return ax.annotate(
                    text,
                    (1, limit),
                    xycoords=ax.get_yaxis_transform(),
                    xytext=(-3, 3 if side else -3),
                    textcoords="offset points",
                    ha="right",
                    va="bottom" if side else "top",
                    fontsize=chart_pt(8),
                    color=color,
                    zorder=4.5,
                    bbox=dict(boxstyle="square,pad=0.1", fc="white", ec="none", alpha=0.85),
                )

            label = place(above)
            if _points_under(ax, label.get_window_extent(renderer)):
                # points at the right end (often the final check) under the label: the other
                # side of the dashed line when it is free and inside the chart, else the
                # label over the points (readable)
                other = place(not above)
                ext = other.get_window_extent(renderer)
                fits = ext.y0 >= box.y0 - 1 and ext.y1 <= box.y1 + 1
                if fits and not _points_under(ax, ext):
                    label.remove()
                else:
                    other.remove()
                    label.set_zorder(5.5)

    @staticmethod
    def _style_axes(ax):
        ax.grid(True, color=_GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        ax.tick_params(labelsize=chart_pt(8), colors=_TEXT, length=3)
        for side in ("top", "right"):
            ax.spines[side].set_visible(False)
        for side in ("left", "bottom"):
            ax.spines[side].set_color("#CBD5E1")

    def _length_search(self):
        """Only the length is optimized: goal "length", or every borehole is a pilot."""
        cfg = self.cfg
        if cfg is None:
            return False
        if getattr(cfg, "mode", "") == "length":
            return True
        pilots = getattr(cfg, "pilot_positions", None)
        n = int(getattr(cfg, "n_boreholes", 0) or 0)
        return pilots is not None and n > 0 and len(pilots) >= n

    def _bracket_search(self):
        """The run is the length search that starts with the min. and the max. depth
        (iterations 0 and 1 of the charts); coupled 2D searches the length with SciPy."""
        return self._length_search() and getattr(self.cfg, "model", "") != "coupled2d"

    def _maxiter(self):
        """The iteration limit of the run (None: the length search has no such limit)."""
        if self._bracket_search():
            return None
        opts = getattr(self.cfg, "solver_options", None)
        if opts is not None and opts.maxiter:
            return int(opts.maxiter)
        return gui_adapter.solver_maxiter(self.array_states.get("optimization"))

    def _update_kpis(self):
        if getattr(self, "lbl_iter", None) is None:
            return
        if not self._iters:
            self.lbl_iter.setText(self.tr("Iteration: –"))
            self.lbl_best.setText(self.tr("Current length: –"))
            return
        # 0 is the initial layout (the x of the charts)
        it = self._iters[-1]
        correcting = self._correction_x is not None
        if correcting:
            # the points of the final check continue the x axis; the iteration shown is the
            # optimizer's last
            it = max(0, self._correction_x - 1)
        cap = self._maxiter()
        # Max. iterations counts the initial layout: with 20 the last iteration is 19 (the
        # (i) next to the counter says so); a further round (exchange of critical hours)
        # may go past it
        last = cap - 1 if cap else None
        text = f"{it} / {last}" if last is not None and not self._final and it <= last else str(it)
        text = self.tr("Iteration: %1").replace("%1", text)
        if correcting and not self._final:
            text += "  ·  " + self.tr("final check")
        # while running: the change of the last accepted step (convergence thresholds)
        change = getattr(self, "_change", None)
        if change and not self._final and not correcting:
            if change.get("position") is None:
                part = self.tr("ΔL %1 m").replace("%1", f"{float(change['length']):.3f}")
            else:
                part = (
                    self.tr("ΔL %1 m, Δp %2 m")
                    .replace("%1", f"{float(change['length']):.3f}")
                    .replace("%2", f"{float(change['position']):.3f}")
                )
            text += "  ·  " + part
        self.lbl_iter.setText(text)
        # plants whose final design breaks a limit: their length in red
        broken = {v.get("index") for v in self._violations} if self._final else set()
        if self._multi():
            parts = []
            for s in self._systems:
                if s.length is None:
                    continue
                value = f"{s.length:.1f}&nbsp;m"
                if s.index in broken:
                    value = f'<span style="color:{_LIMIT_COLOR}">{value}</span>'
                name = html.escape(note_text(s.name))
                parts.append(f'<span style="color:{s.line}">{name}</span>:&nbsp;{value}')
            self.lbl_best.setText(" &nbsp;· ".join(parts))
            return
        length = self._systems[0].length
        if length is None:
            return
        if not self._final:
            text = self.tr("Current length: %1 m")
        elif self._final_ok:
            text = self.tr("Optimal length: %1 m")
        else:
            text = self.tr("Last length: %1 m")
        text = text.replace("%1", f"{length:.2f}")
        if self._final and self._violations:
            text = f'<span style="color:{_LIMIT_COLOR}">{text}</span>'
        self.lbl_best.setText(text)

    # ------------------------------------------------------------------ run
    def is_running(self):
        """A run of this page is queued or running, or about to be queued."""
        return self.job_id is not None or self._start_timer.isActive()

    def start_run(self):
        """Queue the optimization for this plant."""
        if self.job_id is not None:
            return
        opt = self.array_states.get("optimization", {}) or {}
        goal = opt.get("goal", "Systemdesign (Lage + Tiefe)")
        # every optimized plant of a joint run needs a goal with a calculation (Cost and Max.
        # coverage have none yet: shown, but not run)
        for plant in self._plants or []:
            other = (plant.get("states") or {}).get("optimization") or {}
            if goal in _SUPPORTED_GOALS and plant.get("role") == "opt":
                goal = gui_adapter.unavailable_goal(other) or goal
        if goal not in _SUPPORTED_GOALS:
            self._set_status("unsupported", goal)
            QMessageBox.information(
                self,
                self.tr("Not available yet"),
                self.tr(
                    "The optimization goal “%1” is not available yet. Choose “System design "
                    "(position + depth)” or “Length (depth only)” in the optimization "
                    "parameters."
                ).replace("%1", self._goal_text(goal)),
            )
            return
        host = self._host
        multi = len(self._plants) > 1
        timeline_years = None
        if not multi and host is not None and hasattr(host, "_array_years"):
            _start, timeline_years = host._array_years(self.array_index)
        if multi:
            log_plants = [
                {k: p.get(k) for k in ("index", "name", "role", "start", "operate")}
                for p in self._plants
            ]
        else:
            log_plants = [
                {
                    "index": self.array_index,
                    "name": self.array_name,
                    "role": "opt",
                    "years": timeline_years,
                    "goal": goal,
                }
            ]
        log = run_log_ui.start_log(
            host if host is not None else self,
            self.bridge,
            "multi_optimization" if multi else "optimization",
            self.array_name,
            plants=log_plants,
        )
        # the log file is written for support; the window does not show it
        self._log_path = log.path if log is not None else None
        # no notes until the set-up is built (a failed set-up hides the button), but the
        # project window's
        self._notes = self._with_extra_notes({"setup": [], "run": []})
        self._repeated_note = None
        self._sync_run_buttons()
        # "Re-optimize fully" applies to this run only: the builder gets it once
        rerun, self._rerun = self._rerun, None
        try:
            if multi:
                plants = self._plants
                self._plants = [{k: v for k, v in p.items() if k != "rerun"} for p in plants]
                self.cfg, notes = gui_adapter.build_multi_system_config(
                    plants, name=self.array_name
                )
            else:
                self.cfg, notes = gui_adapter.build_optimization_config_for_array(
                    self.array_index,
                    self.array_states,
                    years=timeline_years,
                    name=self.array_name,
                    rerun=rerun,
                )
        except Exception as exc:
            details = run_log_ui.current_traceback()
            run_log_ui.setup_failed(log, exc)
            # the plain message and "Please check" (batch P1, PE-01); the technical text
            # under "Show details"
            report = explain(exc, {"setup": True, "log": self._log_path})
            run_log_ui.show_failure(
                self,
                self.tr("Configuration error"),
                self.tr("The optimization could not be prepared."),
                log_path=self._log_path,
                details=details,
                report=report,
            )
            # the card says that nothing ran
            self._set_status("failed")
            return
        if log is not None:
            log.notes("Set-up notes", notes)

        try:  # the window's preparation; on an error the log still gets its end
            self._georef = (self.cfg.metadata or {}).get("georef")
            self._result = None
            self._final = self._final_ok = False
            self._violations = []
            self._notes = self._with_extra_notes(run_notes_ui.notes_of(self.cfg))
            self._sync_run_buttons()
            self._iters, self._hull = [], []
            self._correction_x = None
            self._table_w = 0
            self._systems = self._systems_from_cfg(self.cfg)
            self._apply_system_colors()
            self.chk_regions.setVisible(self._has_cells())
            bind(self, self._lbl_layout, "Borehole layout (live)")
            # The soil constraint at the boundary is part of the system design only.
            soil = (self.cfg.metadata or {}).get("soil_constraint")
            if soil is None:
                soil = getattr(self.cfg, "mode", "systemdesign") != "length"
            self._soil_on = bool(soil) and self._limits.get("soil_dt") is not None
            self._setup_system_select()
            self._render_info()
            self._update_kpis()
            self._redraw()
            self._fill_table()
            self.btn_export.setEnabled(False)
            self.btn_cancel_run.setEnabled(True)
            self._set_status("running")
        except Exception as exc:
            run_log_ui.setup_failed(log, exc, where="set-up (preparing the live window)")
            raise

        # the run ends without simulating its final layout: the project window simulates it
        # in the background (ProjectWindow._start_final_simulation); a joint run ignores it
        self.job_id = self.bridge.submit_optimization(
            self.cfg, name=self.array_name, log=log, simulate_final=False
        )
        self._sync_run_buttons()

    def _apply_system_colors(self):
        """Give every system its colour in the project (the default outside one)."""
        project = system_colors.project_of(self._host)
        for system in self._systems:
            system.set_color(system_colors.color_of(project, system.index))

    def refresh_system_colors(self):
        """A system colour changed in the project window: draw the systems in it."""
        self._apply_system_colors()
        current = self.cmb_system.currentIndex()
        self._setup_system_select()
        if 0 <= current < self.cmb_system.count():
            self.cmb_system.setCurrentIndex(current)
        self._redraw()

    def _setup_system_select(self):
        self.cmb_system.blockSignals(True)
        self.cmb_system.clear()
        for i, s in enumerate(self._systems):
            pix = QPixmap(14, 14)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setPen(QColor(s.line))
            painter.setBrush(QColor(s.fill))
            painter.drawRoundedRect(1, 1, 12, 12, 3, 3)
            painter.end()
            self.cmb_system.addItem(QIcon(pix), s.name)
            self.cmb_system.setItemData(
                i, f"{s.name} ({self._mode_text(s)})", Qt.ItemDataRole.ToolTipRole
            )
        # start on the (first) optimized system: that is what the user is after
        first = next((i for i, s in enumerate(self._systems) if s.optimized), 0)
        self.cmb_system.setCurrentIndex(first)
        self.cmb_system.blockSignals(False)
        self.cmb_system.setVisible(self._multi())
        self._on_system_selected()

    def _on_system_selected(self, *_args):
        self.cmb_system.setToolTip(self.cmb_system.currentData(Qt.ItemDataRole.ToolTipRole) or "")
        self._fill_table()

    def _cancel_run(self):
        if self.job_id is not None:
            self.bridge.cancel(self.job_id)
            self._set_status("cancelling")

    def _states_of(self, progress):
        """Per-system values of one progress report, in the order of ``self._systems``."""
        per = getattr(progress, "systems", None)
        if per and len(per) == len(self._systems):
            return [dict(p or {}) for p in per]
        top = {
            "length": getattr(progress, "length", None),
            "positions": getattr(progress, "positions", None),
            **{k: getattr(progress, k, None) for k in _READINGS},
        }
        # A single-system report belongs to the (first) optimized system.
        target = next((i for i, s in enumerate(self._systems) if s.optimized), 0)
        return [top if i == target else {} for i in range(len(self._systems))]

    def _on_progress(self, job_id, progress):
        if job_id != self.job_id or self._closing:
            return
        it = getattr(progress, "iteration", None)
        if it is None:
            # not an iteration (the run is submitted with simulate_final=False: its final
            # layout is simulated by the project window, after the run)
            return
        # SciPy's iteration 1 is the start design: the charts show it as iteration 0 (the
        # counts of the run, n_iterations and the run log, keep SciPy's numbering)
        x = int(it) - 1
        # the design's change since the previous accepted iterate (convergence thresholds);
        # a report without one (first iterate of a solve, rejected step) keeps the last
        change = getattr(progress, "change", None)
        if change or not self._iters:
            self._change = change
        if getattr(progress, "phase", None) == "length_correction" and self._correction_x is None:
            # the optimizer is done: the final check (the length correction's checks of the
            # final layout) continues the charts in a grey band; a requested cancel stays
            # shown
            self._correction_x = x
            if self._status[0] == "running":
                self._set_status("correcting")
        self._iters.append(x)
        self._hull.append(_num(getattr(progress, "hull_dt", None)))
        for s, st in zip(self._systems, self._states_of(progress)):
            length = _num(st.get("length"))
            if length is not None:
                s.length = length
            pos = st.get("positions")
            if pos is not None and len(pos):
                s.positions = self._to_frame(pos, self._georef)
                if s.start is None:
                    s.start = s.positions.copy()
            s.hist["length"].append(s.length)
            for key in _READINGS:
                s.hist[key].append(_num(st.get(key)))
        self._update_kpis()
        self._redraw()
        self._fill_table()

    def _on_finished(self, job_id, job):
        if job_id != self.job_id:
            return
        self.job_id = None
        self.btn_cancel_run.setEnabled(False)
        self.run_state_changed.emit()
        result = job.result
        self._result = result
        if result is None:
            self._set_status("no_result")
            return
        self._show_result(result)
        self._sync_run_buttons()

    def refresh_result(self, result):
        """Show ``result`` again when it is still the window's result (no run started since).

        The project window calls it after the background simulation of the final
        layout changed the result's limits check (``attach_final_simulation``).
        """
        if result is None or result is not self._result or self.job_id is not None:
            return False
        self._show_result(result)
        return True

    def _show_result(self, result):
        """The finished run: result card (Details: the full text and the notes), final
        layout, key figures."""
        meta = result.metadata or {}
        self._notes = self._with_extra_notes(run_notes_ui.notes_of(self.cfg, result))
        # the final design checked against the limits by the backend (0.02 K tolerance)
        self._violations = list(meta.get("violations") or [])
        if meta.get("cancelled"):
            outcome = "cancelled"
        elif self._violations:
            outcome = "limits"
        else:
            outcome = "ok" if result.success else "partial"
        # the run note that repeats the broken limits is left out of the Details' notes (the
        # result text lists the limits as lines of their own)
        from backend.services.optimization_service import violations_note

        self._repeated_note = violations_note(self._violations)
        # SciPy stopped on the iteration limit (status 0): the card says so
        cap = self._maxiter()
        limit_hit = cap and getattr(result.raw_result, "status", None) == 0
        extras = {
            "violations": self._violations,
            "length_search": meta.get("length_search"),
            "early_stop": meta.get("early_stop"),
            "correction": meta.get("length_correction"),
            "iteration_limit": cap if limit_hit else None,
        }
        per = meta.get("systems")
        if per and len(per) > 1:
            self._set_status("finished_multi", outcome, per, result.n_iterations, extras)
        else:
            self._set_status(
                "finished",
                outcome,
                result.optimal_length,
                result.n_boreholes,
                result.n_iterations,
                extras,
            )
        if per and len(per) == len(self._systems):
            finals = per
        else:
            finals = [{} for _ in self._systems]
            target = next((i for i, s in enumerate(self._systems) if s.optimized), 0)
            finals[target] = {
                "length": result.optimal_length,
                "positions": result.optimal_positions,
            }
        for s, st in zip(self._systems, finals):
            length = _num(st.get("length"))
            if length is not None:
                s.length = length
            if st.get("positions") is not None:
                s.positions = self._to_frame(st["positions"], self._georef)
        self._final = True
        self._final_ok = outcome == "ok"
        # a run that stopped early, did not converge or breaks a limit has no optimal layout
        bind(
            self,
            self._lbl_layout,
            (
                "Optimal layout"
                if self._final_ok
                else ("Last layout (limits exceeded)" if outcome == "limits" else "Last layout")
            ),
        )
        self._update_kpis()
        self._redraw()
        self._fill_table()
        self.btn_export.setEnabled(True)

    def _on_failed(self, job_id, message):
        if job_id != self.job_id:
            return
        self.job_id = None
        self.btn_cancel_run.setEnabled(False)
        self.run_state_changed.emit()
        self._set_status("failed")
        job = self.bridge.job(job_id)
        # the job's plain message, code and technical text (batch P1, PE-01)
        # pylint: disable-next=import-outside-toplevel  # compute_bridge loads every service
        from gui.core.compute_bridge import job_error_report

        report = job_error_report(job)
        if report is None:
            report = ErrorReport(code=INTERNAL, title=title_of(INTERNAL), message=str(message),
                                 check=None, technical="")
        run_log_ui.show_failure(
            self,
            self.tr("Optimization failed"),
            "",
            log_path=getattr(job, "log_path", None) or self._log_path,
            details=getattr(job, "traceback", None),
            report=report,
        )

    def _pilots(self, n):
        """Pilot flags of ``n`` positions: the optimizer puts the pilot boreholes first."""
        return gui_adapter.pilot_flags(
            n, opt=self._result, cfg=self.cfg, array_states=self.array_states
        )

    # ------------------------------------------------------------- table
    def _selected_system(self):
        i = self.cmb_system.currentIndex() if self._multi() else 0
        return self._systems[i] if 0 <= i < len(self._systems) else self._systems[0]

    def _table_rows(self):
        s = self._selected_system()
        pos = s.positions if s.positions is not None else np.zeros((0, 2))
        pilots = self._pilot_mask(s, len(pos))
        names = s.bhe_names(len(pos))
        return [(n, x, y, bool(p)) for n, (x, y), p in zip(names, pos, pilots)]

    def _fill_table(self):
        rows = self._table_rows()
        self.table.setRowCount(len(rows))
        for i, (name, x, y, pilot) in enumerate(rows):
            item = QTableWidgetItem(name)
            if pilot:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
                item.setForeground(QColor(gui_adapter.PILOT_COLOR))
                item.setToolTip(self.tr("Pilot borehole"))
            self.table.setItem(i, 0, item)
            for c, v in ((1, x), (2, y)):
                cell = QTableWidgetItem(_coord(v))
                cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(i, c, cell)
        if self._responsive_mode != "mobile":
            self.table.resizeColumnsToContents()
        self._refit_table()

    def _open_table_popup(self):
        s = self._selected_system()
        rows = [[name, _coord(x), _coord(y)] for name, x, y, _p in self._table_rows()]
        _TablePopup(
            self,
            self.tr("BHE positions – %1").replace("%1", s.name),
            [self.tr("Name"), self.tr("X [m]"), self.tr("Y [m]")],
            rows,
            on_save=None,
            read_only=True,
        ).exec()

    def _export_layout(self):
        """Export the positions the table shows (the selected system) in a chosen CRS
        (:func:`gui.core.position_export.export_positions`: CRS, file, message)."""
        if self._result is None:
            return
        s = self._selected_system()
        if s.positions is None or not len(s.positions):
            QMessageBox.warning(self, self.tr("Export"), self.tr("No positions to export."))
            return
        stem = "bhe_layout"
        if self._multi():
            stem = "bhe_layout_" + "".join(ch if ch.isalnum() else "_" for ch in s.name)
        pos = np.asarray(s.positions, dtype=float).reshape(-1, 2)
        n = len(pos)
        # the inverse of _to_frame: plant configuration X/Y -> lon/lat
        system = position_export.SystemPositions(
            s.name,
            geo.metres_to_lonlat(pos),
            length=s.length,
            names=s.bhe_names(n),
            pilots=[bool(p) for p in self._pilot_mask(s, n)],
        )
        position_export.export_positions(self, [system], base_name=stem, directory=os.getcwd())

    def keyPressEvent(self, event):
        """Esc goes back like Back: the run goes on."""
        if event.key() == Qt.Key.Key_Escape:
            self.back_requested.emit()
            return
        super().keyPressEvent(event)

    def done(self, result):
        """Close (and closing the project) end here: stop a queued or running optimization,
        and draw nothing more (the page is deleted on the next event-loop turn: a chart
        drawing queued by a resize would call into deleted canvases)."""
        self._closing = True
        self._start_timer.stop()
        self._redraw_timer.stop()
        self.spinner.stop()
        if self.job_id is not None:
            self.bridge.cancel(self.job_id)
        quiet_canvases(self)
        super().done(result)
