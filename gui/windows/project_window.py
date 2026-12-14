# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The project page of the app window: the overview, the system pages and the pages opened
over them (forms, results, report, scenarios, the live optimization).

Questions before something is lost (batch T3): closing the project or the app, opening
another project and starting a calculation while another one runs ask first
(:meth:`ProjectWindow.confirm_close`, :mod:`gui.widgets.leave_guard`).  The project counts
as changed when its fingerprint differs from the one taken when it was loaded or saved
(:meth:`ProjectWindow.project_changed`); the results of the last calculation count as
unsaved while no scenario keeps them (:meth:`ProjectWindow.results_unsaved`).
"""

import copy
import hashlib
import inspect
import json
import logging
import os
import tempfile
import textwrap
from datetime import datetime
from PySide6.QtWidgets import (
    QMainWindow,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QCheckBox,
    QFrame,
    QGridLayout,
    QScrollArea,
    QLineEdit,
    QSizePolicy,
    QProgressDialog,
    QMessageBox,
    QFileDialog,
    QDialog,
    QInputDialog,
    QStackedWidget,
    QToolButton,
    QToolTip,
    QMenu,
)
from PySide6.QtCore import QEvent, QPointF, QStandardPaths, Qt, QSize, QTimer, QUrl, QRect, Signal
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QColor,
    QPen,
    QBrush,
    QShortcut,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings
import folium
import numpy as np
from gui.dialogs.array_dashboard_dialog import ArrayDashboardDialog
from gui.dialogs.library_dialog import LibraryDialog
from gui.dialogs.results_dialog import ResultsDialog
from gui.dialogs.opt_results_dialog import OptResultsDialog, results_page_name
from gui.dialogs.optimization_dialog import OptimizationDialog
from gui.dialogs.report_dialog import ReportDialog
from gui.dialogs.summary_dialog import SECTION_FORMS, ProjectSummaryDialog, summary_status
from gui.dialogs.settings_dialog import SettingsDialog

# from gui.dialogs.runs_dialog import RunsDialog
from gui.dialogs.scenarios_dialog import ScenariosDialog
from gui.core.compute_bridge import ComputeBridge
from gui.core import chart_toolbar
from gui.core import gui_adapter, settings
from gui.core import web_assets, web_profile
from gui.core.i18n import retranslate_tree
from gui.core.timeline_validation import TimelineValidator
from gui.core import project as project_mod
from gui.core import recovery
from gui.core import run_cache
from gui.core import system_colors
from gui.core import system_names
from gui.core import input_rules
from gui.core.layout import QT_MAX, clear_grid, header_mode, layout_mode
from gui.style import apply_style, fit_height
from gui.style.colors import C
from gui.widgets.fit_scroll import FitScrollArea
from gui.widgets.icons import icon, icon_pixmap
from gui.widgets.layout_button import LayoutButton
from gui.widgets.status_button import set_style_state
from gui.widgets import leave_guard, run_log_ui, run_notes_ui
from gui.widgets.leave_guard import GuardedForm
from gui.widgets.window_chrome import (
    install_project_chrome,
    refresh_project_status,
    retranslate_chrome,
    set_chrome_locked,
)
from gui.widgets.page_chrome import (
    make_back_pill,
    make_details_button,
    open_project_details,
    retranslate_details_button,
    tr_page,
)
from gui.core import ui_utils
from gui.widgets.project_header import arrange_project_header, make_unsaved_badge, show_unsaved
from gui.core import geo
from gui.core.compute_bridge import job_error_report
from backend.errors import INTERNAL, ErrorReport, explain, title_of
from backend.services.optimization_service import (
    SIM_CANCELLED,
    SIM_FAILED,
    SIM_PENDING,
    attach_final_simulation,
    final_simulation_note,
)
from backend.services.run_manager import RunStatus
from backend.i18n import as_ui_text, ui_join

_log = logging.getLogger(__name__)

# the simulation period of a new plant [years] (19 Nov 2026); a saved project keeps the
# timeline it stores (project.timeline)
_NEW_PLANT_YEARS = 50

# how the project map fits all plants or one plant (Leaflet fitBounds): a margin in
# pixels, and no closer than zoom 18 (one borehole or a small field stays readable)
_MAP_FIT_OPTIONS = {"padding": [24, 24], "maxZoom": 18}


def _empty_last_result():
    """The results cache of a project window with no run to show (``_last_result``;
    its keys: :mod:`gui.core.run_cache`)."""
    return run_cache.empty()


def panel_card(title, *, right=None):
    """White rounded panel with a small title row. Returns (frame, body layout)."""
    frame = QFrame()
    frame.setObjectName("panelCard")
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(14, 12, 14, 12)
    outer.setSpacing(10)

    header = QWidget()
    header.setObjectName("panelHeader")
    row = QHBoxLayout(header)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    label = QLabel(title)
    label.setObjectName("panelTitle")
    frame.title_label = label
    row.addWidget(label)
    row.addStretch()
    if right is not None:
        row.addWidget(right)
    outer.addWidget(header)

    body = QVBoxLayout()
    body.setContentsMargins(0, 0, 0, 0)
    body.setSpacing(8)
    outer.addLayout(body, 1)
    return frame, body


def action_card(title, subtitle, glyph, *, primary=False):
    """Footer action: icon, bold title, caption. Behaves as one QPushButton.

    It is as wide as its texts need, at least 180 px (:class:`LayoutButton`; batch P1,
    PE-20b: a fixed minimum cut the German "Zusammenfassung")."""
    button = LayoutButton()
    button.setObjectName("primaryAction" if primary else "secondaryAction")
    button.setProperty("glyph", glyph)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    row = QHBoxLayout(button)
    row.setContentsMargins(16, 10, 18, 10)
    row.setSpacing(12)

    tone = "onGreen" if primary else "normal"
    glyph_lbl = QLabel()
    glyph_lbl.setPixmap(icon_pixmap(glyph, "#FFFFFF" if primary else "#3E6313", 22))

    text = QWidget()
    text.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    column = QVBoxLayout(text)
    column.setContentsMargins(0, 0, 0, 0)
    column.setSpacing(1)
    title_lbl = QLabel(title)
    title_lbl.setObjectName("actionTitle")
    title_lbl.setProperty("tone", tone)
    title_lbl.setProperty("baseTone", tone)  # "muted" while the card is off (_set_card_tone)
    subtitle_lbl = QLabel(subtitle)
    subtitle_lbl.setObjectName("actionSubtitle")
    subtitle_lbl.setProperty("tone", tone)
    subtitle_lbl.setProperty("baseTone", tone)
    column.addWidget(title_lbl)
    column.addWidget(subtitle_lbl)

    for widget in (glyph_lbl, text, title_lbl, subtitle_lbl):
        widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    row.addWidget(glyph_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
    row.addWidget(text, 1)
    button.glyph_label = glyph_lbl
    button.title_label = title_lbl
    button.subtitle_label = subtitle_lbl
    return button


# Project overview breakpoints come from gui.core.layout.


def _progress_lines(lines, bullet="• ", width=90):
    """Lines for the progress pop-up, wrapped so a long note does not make the pop-up
    wider than the window (the pop-up grows with its longest line)."""
    indent = " " * len(bullet)
    return "\n".join(
        textwrap.fill(str(line), width=width, initial_indent=bullet, subsequent_indent=indent)
        for line in lines
    )


def color_swatch(color, size=16):
    """An icon of the system colour ``color`` (:class:`system_colors.SystemColor`): a
    rounded square in its bar colour with a darker edge."""
    scale = 4
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    painter.setPen(QPen(QColor(color.line), 1.2))
    painter.setBrush(QColor(color.bar))
    painter.drawRoundedRect(1.5, 1.5, size - 3, size - 3, 4, 4)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return QIcon(pixmap)


def dots_icon(color="#3E6313", size=16):
    """The icon of a system's menu (batch P1, V-14 / V-18): three dots in a row.  An icon,
    not the text "⋯": a text button is two spaces wider, and that room is the name's."""
    scale = 4
    pixmap = QPixmap(size * scale, size * scale)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(scale, scale)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    radius = size / 10.0
    for x in (size * 0.2, size * 0.5, size * 0.8):
        painter.drawEllipse(QPointF(x, size / 2.0), radius, radius)
    painter.end()
    pixmap.setDevicePixelRatio(scale)
    return QIcon(pixmap)


# The scroll area of the overview's middle part (batch T3): its widget gets the viewport's
# width and at least its own minimum height.  Shared since batch P1 (PE-16) as
# gui.widgets.fit_scroll.FitScrollArea (the demand window uses it too); the name stays.
_FitScroll = FitScrollArea


class _NameLabel(QLabel):
    """The system's name on its card (batch P1, V-18): a name wider than the card is
    shortened with "…" and shown whole in its tool tip; ``text()`` stays the whole name.
    An own name of up to 40 characters therefore neither widens the card nor is cut off
    without a sign."""

    def _elided(self):
        """The name as it fits the label ("" when it fits whole)."""
        width = self.contentsRect().width()
        metrics = self.fontMetrics()
        if metrics.horizontalAdvance(self.text()) <= width:
            return ""
        return metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, width)

    def minimumSizeHint(self):  # pylint: disable=invalid-name  # Qt override
        """At least the first letters and "…" (a long name does not widen the card)."""
        hint = super().minimumSizeHint()
        short = self.fontMetrics().horizontalAdvance(self.text()[:3] + "…")
        return QSize(min(hint.width(), short), hint.height())

    def paintEvent(self, event):  # pylint: disable=invalid-name  # Qt override
        """The name, shortened with "…" when it does not fit."""
        elided = self._elided()
        if not elided:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        self.style().drawItemText(
            painter,
            self.contentsRect(),
            int(self.alignment()),
            self.palette(),
            self.isEnabled(),
            elided,
            self.foregroundRole(),
        )
        painter.end()

    def event(self, event):
        """A shortened name: the tool tip shows it whole (above the label's own tip)."""
        if event.type() == QEvent.Type.ToolTip and self._elided():
            tip = self.toolTip()
            QToolTip.showText(event.globalPos(), self.text() + ("\n" + tip if tip else ""), self)
            return True
        return super().event(event)


class TimelineAxis(QWidget):
    """Draws the numbered axis (0, 10, 20...) vertically."""

    def __init__(self):
        super().__init__()
        self.setFixedWidth(30)
        self.global_max = 70

    def update_max(self, max_val):
        """Set the highest year drawn on the axis."""
        self.global_max = max_val
        self.update()

    def paintEvent(self, event):
        """Paint this widget."""
        if self.global_max <= 0:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        h = self.height()
        padding_top = 5
        padding_bottom = 20  # Keeps the last number completely visible at the bottom!
        draw_h = h - padding_top - padding_bottom

        painter.setPen(QPen(QColor("#94A3B8"), 1))
        num_ticks = int(self.global_max // 10) + 1

        for i in range(num_ticks):
            val = i * 10
            if val > self.global_max:
                break

            y = padding_top + draw_h - int((val / self.global_max) * draw_h)

            painter.setPen(QPen(QColor("#CBD5E1"), 1))
            painter.drawLine(25, y, 30, y)
            text_rect = QRect(0, y - 10, 22, 20)
            painter.setPen(QColor("#475569"))
            painter.drawText(
                text_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(val)
            )

        painter.end()


class TimelineColumn(QWidget):
    """Wraps the TimelineAxis with invisible spacers.

    The spacers keep it aligned with the simulation columns.
    """

    def __init__(self):
        super().__init__()
        self.setMinimumWidth(36)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)

        # Invisible placeholders to match the layout height of SimulationColumn exactly
        lbl = QLabel("\n")
        layout.addWidget(lbl)
        self.caption = lbl  # as high as the columns' captions (_align_timeline_captions)

        inp1 = QLineEdit()
        inp1.setFixedWidth(36)
        inp1.setStyleSheet("background: transparent; border: none;")
        inp1.setEnabled(False)
        layout.addWidget(inp1, 0, Qt.AlignmentFlag.AlignHCenter)

        inp2 = QLineEdit()
        inp2.setFixedWidth(36)
        inp2.setStyleSheet("background: transparent; border: none;")
        inp2.setEnabled(False)
        layout.addWidget(inp2, 0, Qt.AlignmentFlag.AlignHCenter)

        self.axis = TimelineAxis()
        self.axis.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        layout.addWidget(self.axis)

    def update_max(self, new_max):
        """Pass a new maximum year through to the axis."""
        self.axis.update_max(new_max)


class SimulationBar(QWidget):
    """Draws the actual colored bar vertically for a single Anlage."""

    def __init__(self, color):
        super().__init__()
        self.setMinimumWidth(28)
        # short windows: the overview fits 1366 x 698 without scrolling (batch T3)
        self.setMinimumHeight(160)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.color = color
        self.start_val = 0
        self.end_val = 50
        self.global_max = 50

    def update_values(self, start, end, global_max):
        """Set the start year, end year, and scale of this bar."""
        self.start_val = start
        self.end_val = end
        self.global_max = global_max
        self.update()

    def set_color(self, color):
        """Set the fill colour of this bar."""
        self.color = color
        self.update()

    def paintEvent(self, event):
        """Paint this widget."""
        if self.global_max <= 0:
            return
        painter = QPainter(self)
        w = self.width()
        h = self.height()

        padding_top = 5
        padding_bottom = 20  # Matches the TimelineAxis perfectly
        draw_h = h - padding_top - padding_bottom

        # Background grey track
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QBrush(QColor("#F1F5F9")))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(int(w / 4), padding_top, int(w / 2), draw_h, 6, 6)

        scale = draw_h / self.global_max
        # Fill start→end; 0 stays at the bottom of the 0–70 track.
        y = padding_top + draw_h - max(0, self.end_val * scale)
        bh = max(0, (self.end_val - self.start_val) * scale)
        if y < padding_top:
            bh -= padding_top - y
            y = padding_top
        if y + bh > padding_top + draw_h:
            bh = (padding_top + draw_h) - y

        if bh > 0:
            painter.setBrush(QBrush(QColor(self.color)))
            painter.setPen(QPen(QColor(self.color), 1))
            painter.drawRoundedRect(int(w / 4), int(y), int(w / 2), int(bh), 6, 6)

        painter.end()


class SimulationColumn(QWidget):
    """A single vertical column containing the Label, Inputs, and the Bar."""

    request_global_update = Signal()
    resized = Signal()  # the captions are aligned again (ProjectWindow._align_timeline_captions)

    def __init__(self, name, color, start_val="0", end_val=str(_NEW_PLANT_YEARS)):
        super().__init__()
        self.global_max = 70
        # Flexible width so several columns still fit a narrow (mobile) panel; at least
        # 56 px and as wide as the caption's widest word (minimumSizeHint).
        self.setMaximumWidth(110)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(4)

        self.lbl = QLabel(name)
        self.lbl.setObjectName("columnCaption")
        # at the bottom of a caption as high as the highest (batch P3, S013)
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
        self.lbl.setWordWrap(True)
        layout.addWidget(self.lbl)

        self.inp_start = QLineEdit(start_val)
        self.inp_start.setFixedWidth(36)
        self.inp_start.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.inp_start.textChanged.connect(self.on_inputs_changed)
        layout.addWidget(self.inp_start, 0, Qt.AlignmentFlag.AlignHCenter)

        self.inp_end = QLineEdit(end_val)
        self.inp_end.setFixedWidth(36)
        self.inp_end.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.inp_end.textChanged.connect(self.on_inputs_changed)
        layout.addWidget(self.inp_end, 0, Qt.AlignmentFlag.AlignHCenter)

        self.bar = SimulationBar(color)
        try:
            start_year = int(start_val)
            end_year = int(end_val)
        except (ValueError, TypeError):
            start_year, end_year = 0, 0

        self.bar.update_values(start_year, end_year, self.global_max)
        layout.addWidget(self.bar, 1)
        self._saved_start = start_val
        self._saved_end = end_val

    def minimumSizeHint(self):
        """At least 56 px wide, and wide enough for the caption's widest word (the wrapped
        label's own minimum), e.g. German "Anlage" at text size 130."""
        hint = super().minimumSizeHint()
        return QSize(max(56, hint.width()), hint.height())

    def resizeEvent(self, event):  # pylint: disable=invalid-name  # Qt override
        super().resizeEvent(event)
        self.resized.emit()

    def years_state(self):
        """Start and end year as typed (kept while the plant is inactive)."""
        if self.inp_start.isEnabled():
            return {"start": self.inp_start.text(), "end": self.inp_end.text()}
        return {"start": self._saved_start, "end": self._saved_end}

    def set_years_state(self, start, end):
        """Put start and end year back (from a project); an inactive plant keeps them."""
        self._saved_start, self._saved_end = str(start), str(end)
        if not self.inp_start.isEnabled():
            return
        for edit, text in ((self.inp_start, self._saved_start), (self.inp_end, self._saved_end)):
            edit.blockSignals(True)
            edit.setText(text)
            edit.blockSignals(False)
        self.request_global_update.emit()

    def on_inputs_changed(self):
        # Notify the parent window so it can dynamically scale the Y-Axis
        """Ask the timeline to rescale after a year box changes."""
        self.request_global_update.emit()

    def update_global_max(self, new_max):
        """Rescale this plant's bar to the shared maximum year."""
        self.global_max = new_max
        try:
            start = int(self.inp_start.text() or 0)
            end = int(self.inp_end.text() or 0)
            if start > end:
                start = end
            self.bar.update_values(start, end, self.global_max)
        except ValueError:
            pass

    def set_array_active(self, active):
        """Inactive Anlage: inputs locked at 0 / 0, bar shows the empty track."""
        if not active:
            if self.inp_start.isEnabled():
                self._saved_start = self.inp_start.text()
                self._saved_end = self.inp_end.text()
            self.inp_start.blockSignals(True)
            self.inp_end.blockSignals(True)
            self.inp_start.setText("0")
            self.inp_end.setText("0")
            self.inp_start.blockSignals(False)
            self.inp_end.blockSignals(False)
            self.inp_start.setEnabled(False)
            self.inp_end.setEnabled(False)
            self.bar.set_color("#F1F5F9")
            self.bar.update_values(0, 0, self.global_max)
            return
        if self.inp_start.isEnabled():
            # already active: keep the years as typed
            self.update_global_max(self.global_max)
            return
        self.inp_start.setEnabled(True)
        self.inp_end.setEnabled(True)
        self.inp_start.blockSignals(True)
        self.inp_end.blockSignals(True)
        self.inp_start.setText(self._saved_start)
        self.inp_end.setText(self._saved_end)
        self.inp_start.blockSignals(False)
        self.inp_end.blockSignals(False)
        self.update_global_max(self.global_max)


class ArrayPanel(QFrame):
    """The panel of one BHE system on the overview: its name, colour, Edit and the
    Active / Simulation / Optimization ticks.  While the system is active, the panel has
    the system's colour (:mod:`gui.core.system_colors`, chosen with its colour button)."""

    def __init__(self, name, index=1, is_active=True, parent_window=None):
        super().__init__()
        self.array_name = name
        self.index = index
        self.parent_window = parent_window

        # Persistent per-array state (config/demand/... + selected options).
        self.array_states = {
            "config": {},
            "demand": {},
            "wp": {},
            "subsurface": {},
            "ews": {},
        }

        self.setObjectName("arrayPanel")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.setMinimumWidth(200)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)

        # Header: Name and Edit Button
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(8)
        # the system's name in the project (gui.core.system_names; "BHE system 1" unless
        # it has one of its own)
        self.name_lbl = _NameLabel(self.display_name())
        self.name_lbl.setObjectName("arrayName")
        self.name_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        # a click on the card shows the plant on the project map (mousePressEvent)
        self.name_lbl.setToolTip(self.tr("Click to show this BHE system on the map"))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.btn_edit = QToolButton()
        self.btn_edit.setObjectName("arrayEdit")
        self.btn_edit.setIcon(icon("pencil", "#3E6313", 18))
        self.btn_edit.setIconSize(QSize(18, 18))
        self.btn_edit.setToolTip(self.tr("Edit"))
        self.btn_edit.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit.clicked.connect(self.open_dashboard)

        # the system's colour: a menu of the palette colours (stored in the project)
        self.btn_color = QToolButton()
        self.btn_color.setObjectName("arrayColor")
        self.btn_color.setIconSize(QSize(16, 16))
        self.btn_color.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_color.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_color.setToolTip(self.tr("Colour of this system"))
        self._color_menu = QMenu(self.btn_color)
        self._color_menu.setObjectName("arrayColorMenu")
        self._color_group = QActionGroup(self._color_menu)
        self._color_group.setExclusive(True)
        self._color_actions = {}
        for color in system_colors.PALETTE:
            action = QAction(color_swatch(color), color.label(), self._color_menu)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked=False, key=color.key: self._choose_color(key))
            self._color_group.addAction(action)
            self._color_menu.addAction(action)
            self._color_actions[color.key] = action
        self._color_menu.aboutToShow.connect(self._sync_color_menu)
        self.btn_color.setMenu(self._color_menu)

        # the system's menu (batch P1, V-14 / V-18): Rename… (also a double-click on the
        # name); Duplicate removed in batch P3 (V-14)
        self.btn_more = QToolButton()
        self.btn_more.setObjectName("arrayMore")
        self.btn_more.setIcon(dots_icon())
        self.btn_more.setIconSize(QSize(16, 16))
        self.btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_more.setToolTip(self.tr("Rename this system"))
        self._more_menu = QMenu(self.btn_more)
        self._more_menu.setObjectName("arrayMoreMenu")
        self.act_rename = QAction(self.tr("Rename…"), self._more_menu)
        self.act_rename.triggered.connect(self._rename)
        self._more_menu.addAction(self.act_rename)
        self.btn_more.setMenu(self._more_menu)
        self.name_lbl.installEventFilter(self)

        header_layout.addWidget(self.name_lbl, 1)
        # 8 px after the name, 2 px between the buttons (they have 3 px padding each):
        # the name keeps its room next to the third button (batch P1, V-14 / V-18)
        header_layout.setSpacing(2)
        header_layout.addSpacing(6)
        for button in (self.btn_more, self.btn_color, self.btn_edit):
            header_layout.addWidget(
                button, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
        layout.addLayout(header_layout)

        # Option checkboxes
        self.chk_aktiv = QCheckBox(self.tr("Active"))
        self.chk_sim = QCheckBox(self.tr("Simulation"))
        self.chk_opt = QCheckBox(self.tr("Optimization"))
        self.chk_sens = QCheckBox(self.tr("Sensitivity analysis"))
        self.chk_sens.setEnabled(False)
        # what Active means for a calculation (batch P1, decision 8)
        self.chk_aktiv.setToolTip(self._active_tip())

        for c in (self.chk_aktiv, self.chk_sim, self.chk_opt, self.chk_sens):
            c.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

        # Defaults: only Anlage 1 is Aktiv (+ Simulation) by default.
        self._default_active = bool(is_active)
        self.chk_aktiv.setChecked(bool(is_active))
        self.chk_sim.setChecked(bool(is_active))
        self.chk_opt.setChecked(False)
        self.chk_sens.setChecked(False)

        for c in (self.chk_aktiv, self.chk_sim, self.chk_opt, self.chk_sens):
            layout.addWidget(c)

        self.chk_aktiv.stateChanged.connect(self._on_aktiv_changed)
        self.chk_sim.toggled.connect(self._on_simulation_toggled)
        self.chk_opt.toggled.connect(self._on_optimization_toggled)
        self._apply_aktiv_gating()
        self._persist_options()

    def _apply_aktiv_gating(self):
        """If not Aktiv, Simulation / Optimization and 'Bearbeiten' are disabled; the two
        keep their ticks (batch P1, decision 8: ticked Active again, the system is
        calculated as before)."""
        active = self.chk_aktiv.isChecked()
        for c in (self.chk_sim, self.chk_opt):
            c.setEnabled(active)
        self.btn_edit.setEnabled(active)
        self.btn_edit.setIcon(icon("pencil", "#3E6313" if active else "#CBD5E1", 18))
        set_style_state(self, "tone", "active" if active else "idle")
        set_style_state(self.name_lbl, "tone", "active" if active else "idle")
        self.apply_color()
        host = self.parent_window
        if host is not None and getattr(host, "rows", None):
            host._sync_duration_bars()

    # --- the system's name -----------------------------------------------------
    def display_name(self):
        """This system's name in the project (:func:`system_names.display_name`): its own
        name, else "BHE system n" in the language of the program."""
        host = self.parent_window
        return system_names.display_name(getattr(host, "project", None), self.index)

    def refresh_name(self):
        """Show this system's name again (another project, a new name)."""
        self.name_lbl.setText(self.display_name())

    def _active_tip(self):
        """The tool tip of Active: what it means for a calculation (batch P1, decision 8)."""
        return self.tr(
            "The system belongs to the project and is part of every calculation: simulated "
            "with its inputs, or optimized when Optimization is ticked. Untick Active to "
            "leave it out."
        )

    def run_mode(self):
        """What every calculation of the project does with this system (batch P1, decision
        8): "opt" when Optimization is ticked, else "sim" (an active system without a
        choice is simulated with its inputs); None when it is not active (left out)."""
        if not self.chk_aktiv.isChecked():
            return None
        return "opt" if self.chk_opt.isChecked() else "sim"

    # --- the system's menu: Rename… (batch P1, V-18) ----------------------------
    def _rename(self):
        host = self.parent_window
        if host is not None and hasattr(host, "rename_system"):
            host.rename_system(self.index)

    def eventFilter(self, obj, event):
        """A double-click on the system's name renames it (V-18)."""
        if (
            obj is self.name_lbl
            and event.type() == QEvent.Type.MouseButtonDblClick
            and event.button() == Qt.MouseButton.LeftButton
        ):
            self._rename()
            return True
        return super().eventFilter(obj, event)

    # --- the system's colour ------------------------------------------------
    def color(self):
        """This system's colour (:class:`system_colors.SystemColor`) in the project."""
        host = self.parent_window
        return system_colors.color_of(getattr(host, "project", None), self.index)

    def apply_color(self):
        """Show this system's colour: on the colour button, and as the panel's fill and
        border while the system is active (an inactive panel stays neutral)."""
        color = self.color()
        self.btn_color.setIcon(color_swatch(color))
        if self.chk_aktiv.isChecked():
            self.setStyleSheet(
                f"QFrame#arrayPanel {{ background: {color.fill};"
                f" border: 1px solid {color.border}; border-radius: 10px; }}"
            )
        else:
            self.setStyleSheet("")

    def _sync_color_menu(self):
        """Tick this system's colour in the colour menu."""
        action = self._color_actions.get(self.color().key)
        if action is not None:
            action.setChecked(True)

    def _choose_color(self, key):
        host = self.parent_window
        if host is not None and hasattr(host, "set_system_color"):
            host.set_system_color(self.index, key)

    # While Active is ticked, Simulation / Optimization are a required choice (batch P1,
    # decision 8: every active system is calculated): they act like two radio buttons.
    @staticmethod
    def _tick_quietly(box, checked=True):
        box.blockSignals(True)
        box.setChecked(checked)
        box.blockSignals(False)

    def _on_aktiv_changed(self, *_):
        # ticking Active with neither box ticked ticks Simulation (decision 8)
        chosen = self.chk_sim.isChecked() or self.chk_opt.isChecked()
        if self.chk_aktiv.isChecked() and not chosen:
            self._tick_quietly(self.chk_sim)
        self._apply_aktiv_gating()
        self._persist_options()
        host = self.parent_window
        if host is not None and host.map_view is not None:
            host.load_map()

    def _on_simulation_toggled(self, checked: bool):
        if checked:
            self.chk_opt.setChecked(False)
        elif self.chk_aktiv.isChecked() and not self.chk_opt.isChecked():
            # the only choice of an active system cannot be unticked (decision 8)
            self._tick_quietly(self.chk_sim)
        self._persist_options()

    def _on_optimization_toggled(self, checked: bool):
        if checked:
            self.chk_sim.setChecked(False)
        elif self.chk_aktiv.isChecked() and not self.chk_sim.isChecked():
            # unticking Optimization of an active system ticks Simulation (decision 8)
            self._tick_quietly(self.chk_sim)
        self._persist_options()

    def _persist_options(self, *_):
        self.array_states["options"] = {
            "aktiv": self.chk_aktiv.isChecked(),
            "simulation": self.chk_sim.isChecked(),
            "optimierung": self.chk_opt.isChecked(),
            # 'sensitivitaet': self.chk_sens.isChecked(),
        }
        # the calculation mode decides what the summary needs (Calculation button)
        host = self.parent_window
        if host is not None and hasattr(host, "_sync_action_buttons"):
            host._sync_action_buttons()
        # print("Persisting options:")
        # print("self.array_states['options']: ",self.array_states['options'])

    def load_options(self):
        """Sync the checkboxes from array_states['options'] (after a project load).

        An active system stored with neither Simulation nor Optimization ticked is loaded
        with Simulation ticked (batch P1, decision 8: every active system is calculated;
        until then it was left out); True when that happened (the project window says so
        in its status bar)."""
        opts = self.array_states.get("options")
        defaults = not opts
        if defaults:
            # nothing saved for this plant (e.g. an empty plant of a project opened
            # in this window): the defaults, not the previous project's choice
            opts = {
                "aktiv": self._default_active,
                "simulation": self._default_active,
                "optimierung": False,
            }
        for key, chk in (
            ("aktiv", self.chk_aktiv),
            ("simulation", self.chk_sim),
            ("optimierung", self.chk_opt),
        ):
            chk.blockSignals(True)
            chk.setChecked(bool(opts.get(key, chk.isChecked())))
            chk.blockSignals(False)
        simulated_now = self.chk_aktiv.isChecked() and not (
            self.chk_sim.isChecked() or self.chk_opt.isChecked()
        )
        if simulated_now:
            self._tick_quietly(self.chk_sim)

        self._apply_aktiv_gating()
        if defaults or simulated_now:
            self._persist_options()
        return simulated_now

    def mousePressEvent(self, event):
        """A click on the card (not on its check boxes or Edit) zooms the project map to
        this plant, when it is active."""
        host = self.parent_window
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.chk_aktiv.isChecked()
            and host is not None
            and hasattr(host, "zoom_to_plant")
        ):
            host.zoom_to_plant(self.index)
        super().mousePressEvent(event)

    def retranslateUi(self):
        """Update this plant panel's name and button tips."""
        self.refresh_name()
        self.name_lbl.setToolTip(self.tr("Click to show this BHE system on the map"))
        self.btn_edit.setToolTip(self.tr("Edit"))
        self.chk_aktiv.setText(self.tr("Active"))
        self.chk_aktiv.setToolTip(self._active_tip())
        self.chk_sim.setText(self.tr("Simulation"))
        self.chk_opt.setText(self.tr("Optimization"))
        self.chk_sens.setText(self.tr("Sensitivity analysis"))
        self.btn_color.setToolTip(self.tr("Colour of this system"))
        self.btn_more.setToolTip(self.tr("Rename this system"))
        self.act_rename.setText(self.tr("Rename…"))
        for color in system_colors.PALETTE:
            self._color_actions[color.key].setText(color.label())

    def changeEvent(self, event):
        """Refresh translated text when the language changes."""
        if event.type() == QEvent.Type.LanguageChange:
            self.retranslateUi()
        super().changeEvent(event)

    def open_dashboard(self):
        """Open this plant's configuration page when the plant is active."""
        if not self.chk_aktiv.isChecked():
            return
        if self.parent_window is not None:
            self.parent_window.show_array_dashboard(
                self.display_name(),
                self.array_states,
                self.index,
            )


class ProjectWindow(QMainWindow):
    """Project workspace: a page of the app window (``gui.windows.app_shell.AppShell``).

    Its own pages: the overview, one dashboard per plant, and the pages opened with
    :meth:`open_page` (the forms, results, report, scenarios, live optimization).
    """

    # the page shown or its title changed (the app window shows the title: page_title)
    page_changed = Signal()
    # the project closed (Quit, another project, the app window): the app window removes it
    closed = Signal()

    def __init__(self, project=None, path=None, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Active project (metadata + per-array state). New empty project if none.
        self.project = project or project_mod.new_project()
        self.project_path = path
        # Set before the first map save. The save replaces this path and deletes the old file.
        self.current_map_path = None
        # Anchor the map/geometry at the project's location.
        meta = self.project.get("meta", {})
        if meta.get("lat") is not None and meta.get("lon") is not None:
            settings.save({"project_lat": meta["lat"], "project_lon": meta["lon"]})

        # --- Backend compute bridge (runs jobs off the UI thread) ---
        self.bridge = ComputeBridge()
        self.bridge.runProgress.connect(self._on_run_progress)
        # The run the results windows, the report and the map show (gui.core.run_cache):
        # the most recent finished run, or the run of a loaded scenario.
        self._last_result = _empty_last_result()
        # job_id -> (the inputs a run started with (run_inputs), their key), until it ends
        self._run_inputs = {}
        # the cache first: the simulation results window opened by _on_run_finished
        # gets the run it shows (and saves it as a scenario)
        self.bridge.runFinished.connect(self._cache_result)
        self.bridge.runFinished.connect(self._on_run_finished)
        self.bridge.runFailed.connect(self._on_run_failed)
        self._active_job_id = None
        self._job_context = {}  # job_id -> {array_name, limits}
        self._progress_dialog = None
        # runs of a project that was replaced (_reset_project_state): their results are not cached
        self._stale_jobs = set()
        # the simulation of the cached optimization's final layout, run in the background
        # (_start_final_simulation): {"job_id", "opt", "cfg"} while it runs
        self._final_sim = None
        self._final_sim_label = None  # status bar text while it runs
        self.bridge.backgroundFinished.connect(self._on_final_simulation_finished)
        self.bridge.runStatusChanged.connect(self._on_run_status)
        self.bridge.runStatusChanged.connect(self._note_run_inputs)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        # pages opened with open_page -> the page Back returns to (an overview / dashboard)
        self._open = {}
        self._live_page = None  # the live optimization page while it is open
        # the calculation started last (the status bar button shows it, _sync_calc_button):
        # {"kind": "optimization" | "simulation", "job_id", "run": the run it produced}
        self._latest_calc = None
        # the jobs queued before it started: runs of earlier calculations (never its run)
        self._earlier_jobs = set()
        self._map_shown = None  # what the map view shows (_map_content)
        # questions before something is lost (confirm_close): set once the close was
        # confirmed (the app window's own close, scripts), so closeEvent asks no more
        self._closing_confirmed = False
        self._confirming = False  # a question of confirm_close is open
        self._saved_fingerprint = None  # the project as loaded or saved (mark_project_saved)
        # restored from a recovery copy (take_recovery): changed until it is saved
        self._restored = False
        # the recovery copy of this project (batch P2, decision 15: update_recovery_copy)
        self._recovery = recovery.RecoveryCopy()
        self._shell_ready = False  # set at the end of __init__ (the "Not saved" badge)
        # a failed save whose question chose "Save as…" (_write_project)
        self._save_elsewhere = False

        # the overview: the header and the action buttons stay in view, the middle part
        # (timeline, map, systems) scrolls when the window is too short for it
        self.overview_page = QWidget()
        page_layout = QVBoxLayout(self.overview_page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)

        top = QWidget()
        top.setObjectName("projectTop")
        top_layout = QVBoxLayout(top)
        top_layout.setContentsMargins(16, 14, 16, 0)
        top_layout.setSpacing(0)

        self._body_scroll = _FitScroll()
        self._body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._body_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._body = QWidget()
        self._body.setObjectName("projectBody")
        apply_style(self, "project_window.qss")
        main_layout = QVBoxLayout(self._body)
        main_layout.setContentsMargins(16, 10, 16, 10)
        main_layout.setSpacing(10)

        bottom = QWidget()
        bottom.setObjectName("projectBottom")
        bottom_layout = QVBoxLayout(bottom)
        bottom_layout.setContentsMargins(16, 0, 16, 12)
        bottom_layout.setSpacing(0)

        self.setup_header(top_layout)
        self.setup_main_content(main_layout)
        self.setup_footer(bottom_layout)
        self._body_scroll.setWidget(self._body)
        page_layout.addWidget(top)
        page_layout.addWidget(self._body_scroll, 1)
        page_layout.addWidget(bottom)

        self.pages.addWidget(self.overview_page)
        self._dashboards = {}
        self._apply_timeline()
        self._load_arrays_from_project()

        name = (self.project.get("meta", {}) or {}).get("name")
        self.setWindowTitle(f"OptiGeoS - {name or self.tr('Project')}")

        install_project_chrome(self)
        # the most recent calculation: its live optimization page after its Back, or its
        # results (_sync_calc_button)
        self._calc_button = QPushButton()
        self._calc_button.setObjectName("liveRunButton")
        self._calc_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._calc_button.clicked.connect(self._on_calc_button)
        self._calc_button.hide()
        self.statusBar().addPermanentWidget(self._calc_button)
        # Ctrl+S in a form page (batch P1, PE-14b): the form's Save, then Save project.
        # File > Save (the same keys) is locked while a page is shown, so the two never
        # compete; enabled only while a form page is shown (_on_page_changed).
        self._form_save = QShortcut(QKeySequence(QKeySequence.StandardKey.Save), self)
        self._form_save.setEnabled(False)
        self._form_save.activated.connect(self._save_from_form)
        # the "Not saved" badge a moment after a timeline edit (batch P1, PE-14c)
        self._unsaved_timer = QTimer(self)
        self._unsaved_timer.setSingleShot(True)
        self._unsaved_timer.setInterval(500)
        self._unsaved_timer.timeout.connect(self._sync_unsaved)
        for column in self.rows:
            for edit in (column.inp_start, column.inp_end):
                edit.textChanged.connect(self._queue_unsaved_sync)
                edit.editingFinished.connect(self._queue_unsaved_sync)
        # the recovery copy every 5 minutes while the project has unsaved changes
        # (batch P2, decision 15)
        self._recovery_timer = QTimer(self)
        self._recovery_timer.setInterval(recovery.INTERVAL_MS)
        self._recovery_timer.timeout.connect(self.update_recovery_copy)
        self._recovery_timer.start()
        self.pages.currentChanged.connect(self._on_page_changed)
        self.retranslateUi()
        self._apply_responsive_layout()
        # from now on the "Not saved" badge follows the project (_sync_unsaved)
        self._shell_ready = True
        # the project as it is now is the one in its file (a project file just loaded); a
        # new project has no file yet and counts as not saved (project_changed)
        self.mark_project_saved()
        # active systems stored without a calculation choice (batch P1, decision 8)
        self._note_simulated_now()

    def changeEvent(self, event):
        """Refresh translated text when the language changes."""
        if event.type() == QEvent.Type.LanguageChange:
            self.retranslateUi()
        super().changeEvent(event)

    def _plant_label(self, number):
        """The name BHE system ``number`` is shown with (:mod:`gui.core.system_names`: its
        own name in the project, else "BHE system n")."""
        return system_names.display_name(self.project, number)

    def _system_name(self, number):
        """The name of BHE system ``number`` for a calculation: shown in the language of the
        program, and it keeps how it was made, so the notes of the run that carry it show in
        another language too (``backend.i18n.UiText``).  It stays "BHE system n" whatever
        name the system is shown with: the job's name gives the system's number
        (:meth:`_cache_result`)."""
        text = as_ui_text(self.tr("BHE system %1"), "BHE system %1", "ProjectWindow")
        return text.replace("%1", str(number))

    def _plant_caption(self, number):
        """Timeline caption: the number on its own line ("BHE system" may wrap too); a
        system's own name as it is (the label wraps it)."""
        label = self._plant_label(number)
        if system_names.stored_name(self.project, number):
            return label
        name, _space, last = label.rpartition(" ")
        return f"{name}\n{last}" if name else last

    def refresh_system_names(self):
        """Show the systems' names again (a new name, another project): the panels, the
        timeline captions, the summary state and the map."""
        for panel in (self.array1, self.array2, self.array3):
            panel.refresh_name()
        for number, column in enumerate(self.rows, start=1):
            column.lbl.setText(self._plant_caption(number))
        self._fit_duration_panel()
        # the system pages' titles (batch P1, V-18)
        for page in getattr(self, "_dashboards", {}).values():
            refresh = getattr(page, "refresh_system_name", None)
            if callable(refresh):
                refresh()
        # open results pages: title, switch, key figures and charts (U13, V-18)
        for page in self._open_pages(ResultsDialog) + self._open_pages(OptResultsDialog):
            page.refresh_system_names()
        self._sync_action_buttons()
        if self.map_view is not None:
            self.load_map()

    # ------------------------------------------------ rename (V-18)
    def _panel(self, index):
        """The panel of system ``index`` (None for another number)."""
        return {1: self.array1, 2: self.array2, 3: self.array3}.get(int(index))

    def rename_system(self, index):
        """Ask for a new name of system ``index`` (batch P1, V-18): its own name in the
        project (:func:`system_names.set_name`; empty: the default name).  The name is shown
        everywhere in this window; a calculation's job keeps the name "BHE system n".  True
        when the name changed."""
        own = system_names.stored_name(self.project, index) or ""
        default = system_names.default_name(index)
        name, ok = QInputDialog.getText(
            self,
            self.tr("Rename BHE system"),
            self.tr("Name of %1 (empty: “%2”, at most %3 characters):")
            .replace("%1", self._plant_label(index))
            .replace("%2", default)
            .replace("%3", str(system_names.MAX_LENGTH)),
            text=own or self._plant_label(index),
        )
        if not ok:
            return False
        if " ".join(str(name).split()) == default:
            name = ""  # the default name stays a default (it follows the language)
        changed = system_names.set_name(self.project, index, name)
        if changed:
            self.refresh_system_names()
        return changed

    def retranslateUi(self):
        """Update the project title, cards, and timeline labels."""
        meta = self.project.get("meta", {}) or {}
        shown = meta.get("name") or self.tr("Project")
        self.setWindowTitle(f"OptiGeoS - {shown}")
        if hasattr(self, "_name_lbl"):
            self._name_lbl.setText(shown)
        if hasattr(self, "_project_badge"):
            self._project_badge.setText(self.tr("Active"))
        self.btn_save.setText(self.tr("Save project"))
        self.btn_scenarios.setText(self.tr("Scenarios"))
        self._sim_title.setText(self.tr("Simulation overview"))
        self._arrays_card.title_label.setText(self.tr("BHE systems"))
        self._map_card.title_label.setText(self.tr("Map"))
        self._map_fit_all.setToolTip(self.tr("Show all BHE systems"))
        self._duration_panel.title_label.setText(self.tr("Simulation period"))
        if getattr(self, "_map_placeholder", None) is not None:
            self._map_placeholder.setText(self.tr("Loading map…"))
        for number, column in enumerate(self.rows, start=1):
            column.lbl.setText(self._plant_caption(number))
        self._fit_duration_panel()
        for panel in (self.array1, self.array2, self.array3):
            panel.retranslateUi()
        self.btn_sum.title_label.setText(self.tr("Summary"))
        self.btn_calc.title_label.setText(self.tr("Calculation"))
        # the captions and tool tips of Summary and Calculation (_sync_calc_caption)
        self._show_summary_state()
        self.btn_res.title_label.setText(self.tr("Results"))
        self.btn_res.subtitle_label.setText(self.tr("Show results"))
        self.btn_rep.title_label.setText(self.tr("Report"))
        self.btn_rep.subtitle_label.setText(self.tr("Create PDF"))

        self.btn_home.setText(self.tr("Start page"))
        self.btn_home.setToolTip(self.tr("Show the start page; the project stays open"))
        for button in self.findChildren(QPushButton, "backPill"):
            if button is not self.btn_home:
                button.setText(tr_page("Back"))
        # the Project details buttons (this window's and the pages'); Save and Scenarios
        # share the object name but have no "detailsEditable" property
        for button in self.findChildren(QPushButton, "detailsButton"):
            if button.property("detailsEditable") is not None:
                retranslate_details_button(button)
        retranslate_chrome(self)
        self._sync_results_tip()  # the name of the results page in the new language
        refresh_project_status(self)
        self._sync_unsaved()  # the badge's text and tool tip
        self._fit_footer()  # the cards' texts changed their widths
        if getattr(self, "_final_sim_label", None) is not None:
            self._final_sim_label.setText(self.tr("Simulating the final layout…"))
        if getattr(self, "_calc_button", None) is not None:
            self._calc_button.setToolTip(self.tr("Show the most recent calculation"))
            self._sync_calc_button()
        retranslate_tree(self)
        for page in getattr(self, "_dashboards", {}).values():
            if hasattr(page, "retranslateUi"):
                page.retranslateUi()
        if self.map_view is not None:
            self.load_map()

    def _go_home(self):
        """Show the start page; the project stays open (the start page's Back to project
        shows it again)."""
        shell = self.window()
        if hasattr(shell, "show_start"):
            shell.show_start()

    # ------------------------------------------------ pages of this window
    def open_page(self, page):
        """Show ``page`` (a form, the results, the report, the scenarios, the live
        optimization: a QDialog) in this window instead of the page shown now.

        Its ``finished`` (Back, Close, Save) shows that page again and deletes it.
        While it is shown, the menus and toolbar are locked (:meth:`_on_page_changed`),
        as the modal windows did before.
        """
        if page.isWindow():
            page.setWindowFlags(Qt.WindowType.Widget)
        page.setMinimumSize(1, 1)  # a page never makes the window larger
        page.setGeometry(self.pages.rect())  # laid out at its final size before it shows
        self._open[page] = None
        self.pages.addWidget(page)
        page.finished.connect(lambda _result, p=page: self._close_page(p))
        page.windowTitleChanged.connect(lambda _title: self.page_changed.emit())
        self.show_page(page)

    def show_page(self, page):
        """Show the open ``page`` (again); its Back returns to the page shown now."""
        current = self.pages.currentWidget()
        if current is not page:
            self._open[page] = current
        self.pages.setCurrentWidget(page)

    def leave_page(self, page):
        """Back from a page that stays open (the live optimization while its run goes on)."""
        if self.pages.currentWidget() is not page:
            return
        target = self._open.get(page)
        if target is None or self.pages.indexOf(target) < 0:
            target = self.overview_page
        self.pages.setCurrentWidget(target)

    def _close_page(self, page):
        if page not in self._open:
            return
        if isinstance(page, GuardedForm) and page.result() == QDialog.DialogCode.Accepted:
            # a form's Save stores its inputs in the project, not in the file (PE-14c)
            refresh_project_status(
                self,
                self.tr("Stored in the project – Save project (Ctrl+S) writes the file."),
                msecs=8000,
            )
        self.leave_page(page)
        back = self._open.pop(page)
        # a page opened from this one (the live page of "Re-optimize fully", opened from
        # the results) returns where this one returned
        for other, target in list(self._open.items()):
            if target is page:
                self._open[other] = back
        if page is self._live_page:
            self._live_page = None
        self.pages.removeWidget(page)
        # a chart drawing queued by a resize must not reach the deleted canvases
        chart_toolbar.quiet_canvases(page)
        page.deleteLater()
        self._sync_calc_button()

    def _open_pages(self, kind):
        """The pages of type ``kind`` open in this window (:meth:`open_page`)."""
        return [page for page in self._open if isinstance(page, kind)]

    def _main_page_shown(self):
        """The overview or a plant dashboard is shown (no page of :meth:`open_page`)."""
        return self.pages.currentWidget() not in self._open

    def _on_page_changed(self, _index):
        set_chrome_locked(self, not self._main_page_shown())
        # Ctrl+S saves the form shown and then the project (_save_from_form)
        self._form_save.setEnabled(isinstance(self.pages.currentWidget(), GuardedForm))
        self._sync_calc_button()
        self._sync_unsaved()
        self.page_changed.emit()

    def _save_from_form(self):
        """Ctrl+S in a form page (batch P1, PE-14b): the form's Save (its inputs into the
        project; the page closes), then Save project (Save As for a project without a
        file).  A form that keeps its page open (invalid input) saves nothing."""
        page = self.pages.currentWidget()
        if not isinstance(page, GuardedForm):
            return False
        save = getattr(page, "save_and_close", None)
        if not callable(save):
            return False
        page.setResult(QDialog.DialogCode.Rejected)
        save()
        if page.result() != QDialog.DialogCode.Accepted and page in self._open:
            refresh_project_status(
                self, self.tr("Not saved: please correct the marked fields first."), msecs=8000
            )
            return False
        return self._save_project()

    def page_title(self):
        """The window title of the page shown (a form's own, else the project's)."""
        page = self.pages.currentWidget()
        return page.windowTitle() if page in self._open else self.windowTitle()

    # ------------------------------------------------ the live optimization page
    def _open_live_optimization(self, dialog):
        """Show the live optimization ``dialog`` as a page: its Back returns to the project
        while the run goes on (the status bar button shows it again), its Cancel stops
        the run, Close closes the page (and stops a run still going)."""
        # the recovery copy before the calculation (its run starts a moment later)
        self.update_recovery_copy()
        self._live_page = dialog
        dialog.back_requested.connect(lambda d=dialog: self.leave_page(d))
        dialog.run_state_changed.connect(self._sync_calc_button)
        self.open_page(dialog)
        # one place for a single, a joint and a "Re-optimize fully" optimization
        self._note_calc_started("optimization")

    def _close_live_optimization(self, kind="optimization"):
        """Close the live optimization page before a calculation of ``kind``
        ("optimization" / "simulation") starts; False when the user keeps its run going
        (:func:`leave_guard.ask_stop_calculation`)."""
        page = self._live_page
        if page is None:
            return True
        if page.is_running():
            if not leave_guard.ask_stop_calculation(self, "optimization", "start_" + kind):
                return False
        page.reject()  # closes the page and stops its run
        return True

    # ------------------------------------------------ the most recent calculation
    def _note_calc_started(self, kind, job_id=None):
        """A calculation of ``kind`` ("optimization" / "simulation") started (``job_id``:
        the job of a simulation): from now on the status bar button shows this one.

        The jobs queued before it belong to earlier calculations: an optimization
        cancelled for this one still delivers its partial result, which is not this
        calculation's run (:meth:`_bind_latest_calc`)."""
        self._earlier_jobs = {job.id for job in self.bridge.jobs()} - {job_id}
        self._latest_calc = {"kind": kind, "job_id": job_id, "run": None}
        self._sync_calc_button()
        # a message of an earlier run ("Simulation cancelled: no result.") would stay on
        # for seconds next to this run's results
        refresh_project_status(self)

    def _bind_latest_calc(self, run):
        """``run`` became the shown run: it is the result of the most recent calculation
        when it is that simulation's job, or the run of the optimization started last:
        the job of its live page while that page knows it, else a job queued after it
        started (the page queues its job only after it opened; a job queued before, such
        as the optimization it cancelled, never binds).  Bound once; a later run of
        another kind does not bind."""
        latest = self._latest_calc
        if latest is None or latest.get("run") is not None or not run:
            return
        job_id = run.get("job_id")
        if latest["kind"] == "simulation":
            if latest.get("job_id") is not None and job_id == latest["job_id"]:
                latest["run"] = run
        elif str(run.get("kind") or "").endswith("optimization"):
            # _cache_result runs before the page's own runFinished slot clears its job_id
            page_job = getattr(self._live_page, "job_id", None)
            if job_id not in self._earlier_jobs and page_job in (None, job_id):
                latest["run"] = run

    def _latest_run_shown(self):
        """The run of the most recent calculation is the shown run (``_last_result``)."""
        latest = self._latest_calc or {}
        return latest.get("run") is not None and latest["run"] is self._last_result

    def _sync_calc_button(self):
        """The status bar button of the most recent calculation (:meth:`_note_calc_started`).

        An optimization: while its live page is open but not shown, "Optimization running
        – show" / "Optimization finished – show" shows that page again.  Once its run is
        the shown run (the live page closed), and for a simulation, "… finished – show"
        opens the results, except while a results page is shown.  Hidden otherwise (no
        calculation yet, a failed or cancelled simulation, another run shown, results
        cleared).  Usable on the overview / a system page only.
        """
        button = getattr(self, "_calc_button", None)
        if button is None:  # install_project_chrome syncs the action buttons before it exists
            return
        latest = self._latest_calc or {}
        page, current = self._live_page, self.pages.currentWidget()
        text, enabled = None, self._main_page_shown()
        if latest.get("kind") == "optimization" and page is not None:
            if current is not page:
                if page.is_running():
                    text = self.tr("Optimization running – show")
                else:
                    text = self.tr("Optimization finished – show")
        elif self._latest_run_shown():
            if not isinstance(current, (ResultsDialog, OptResultsDialog)):
                if latest["kind"] == "optimization":
                    text = self.tr("Optimization finished – show")
                else:
                    text = self.tr("Simulation finished – show")
                enabled = enabled and self.btn_res.isEnabled()
        button.setVisible(text is not None)
        if text is not None:
            button.setText(text)
            button.setEnabled(enabled)

    def _on_calc_button(self):
        """Show the most recent calculation: its live page, else its results."""
        latest = self._latest_calc or {}
        if latest.get("kind") == "optimization" and self._live_page is not None:
            self.show_page(self._live_page)
        elif self._latest_run_shown():
            self._open_results()

    def setup_header(self, parent_layout):
        """Project name + status. The metadata itself lives in the details popup."""
        self._header_frame = None  # no re-flowing meta grid on this page
        self._header_mode = None
        bar = QWidget()
        bar.setObjectName("projectHeaderBar")
        self._header_bar = bar
        self._header_grid = QGridLayout(bar)
        self._header_grid.setContentsMargins(18, 12, 18, 12)
        self._header_grid.setHorizontalSpacing(10)
        self._header_grid.setVerticalSpacing(10)

        meta = self.project.get("meta", {}) or {}
        self._name_lbl = QLabel(meta.get("name") or self.tr("Project"))
        self._name_lbl.setObjectName("projectName")
        self._name_lbl.setWordWrap(True)
        badge = QLabel(self.tr("Active"))
        badge.setObjectName("projectBadge")
        self._project_badge = badge
        # amber "Not saved" while the file does not hold the project (_sync_unsaved)
        self._unsaved_badge = make_unsaved_badge()

        self._title_box = QWidget()
        self._title_box.setObjectName("projectTitleBox")
        title_row = QHBoxLayout(self._title_box)
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(10)
        # the way back to the start page (there is no Home menu): the project stays open
        self.btn_home = make_back_pill(self._go_home)
        self.btn_home.setText(self.tr("Start page"))
        self.btn_home.setToolTip(self.tr("Show the start page; the project stays open"))
        title_row.addWidget(self.btn_home, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self._name_lbl)
        title_row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self._unsaved_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addStretch()

        # the one place that changes the project details (the pages only show them)
        self.btn_details = make_details_button(self.open_project_details, editable=True)

        self.btn_save = QPushButton(self.tr("Save project"))
        self.btn_save.setObjectName("detailsButton")
        self.btn_save.setIcon(icon("save", "#3E6313", 18))
        self.btn_save.setIconSize(QSize(18, 18))
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        fit_height(self.btn_save, 36)  # follows a live text size change
        self.btn_save.clicked.connect(self._save_project)  # checked (False) = not quiet

        self.btn_scenarios = QPushButton(self.tr("Scenarios"))
        self.btn_scenarios.setObjectName("detailsButton")
        self.btn_scenarios.setIcon(icon("copy", "#3E6313", 18))
        self.btn_scenarios.setIconSize(QSize(18, 18))
        self.btn_scenarios.setCursor(Qt.CursorShape.PointingHandCursor)
        fit_height(self.btn_scenarios, 36)
        self.btn_scenarios.clicked.connect(self._open_scenarios)

        self._actions_box = QWidget()
        self._actions_box.setObjectName("projectActionsBox")
        self._actions_grid = QGridLayout(self._actions_box)
        self._actions_grid.setContentsMargins(0, 0, 0, 0)
        self._actions_grid.setHorizontalSpacing(10)
        self._actions_grid.setVerticalSpacing(8)

        parent_layout.addWidget(bar)
        self._arrange_header_bar("desktop")

    def _arrange_header_bar(self, mode):
        """One row on desktop; title then wrapping buttons on tablet/mobile."""
        if self._header_mode == mode:
            return
        self._header_mode = mode
        clear_grid(self._header_grid)
        clear_grid(self._actions_grid)
        buttons = (self.btn_details, self.btn_save, self.btn_scenarios)
        for widget in (self._title_box, self._actions_box, *buttons):
            widget.show()

        expand = mode != "desktop"
        policy = QSizePolicy.Policy.Expanding if expand else QSizePolicy.Policy.Minimum
        for button in buttons:
            button.setSizePolicy(policy, QSizePolicy.Policy.Fixed)

        if mode == "desktop":
            self._actions_grid.addWidget(self.btn_details, 0, 0)
            self._actions_grid.addWidget(self.btn_save, 0, 1)
            self._actions_grid.addWidget(self.btn_scenarios, 0, 2)
            self._header_grid.addWidget(self._title_box, 0, 0)
            self._header_grid.addWidget(self._actions_box, 0, 1, Qt.AlignmentFlag.AlignRight)
            self._header_grid.setColumnStretch(0, 1)
            self._header_grid.setColumnStretch(1, 0)
            return

        self._header_grid.addWidget(self._title_box, 0, 0)
        self._header_grid.addWidget(self._actions_box, 1, 0)
        self._header_grid.setColumnStretch(0, 1)
        if mode == "tablet":
            self._actions_grid.addWidget(self.btn_details, 0, 0)
            self._actions_grid.addWidget(self.btn_save, 0, 1)
            self._actions_grid.addWidget(self.btn_scenarios, 0, 2)
            for column in range(3):
                self._actions_grid.setColumnStretch(column, 1)
            return

        self._actions_grid.addWidget(self.btn_details, 0, 0)
        self._actions_grid.addWidget(self.btn_save, 0, 1)
        self._actions_grid.addWidget(self.btn_scenarios, 1, 0, 1, 2)
        self._actions_grid.setColumnStretch(0, 1)
        self._actions_grid.setColumnStretch(1, 1)

    def open_project_details(self):
        """Edit the project in the same form used to create it (the other windows show
        the details read-only)."""
        open_project_details(self, editable=True)

    def _apply_project_meta(self, meta):
        self.project.setdefault("meta", {}).update(meta)
        name = meta.get("name") or self.tr("Project")
        if hasattr(self, "_name_lbl"):
            self._name_lbl.setText(name)
        self.setWindowTitle(f"OptiGeoS - {name}")
        if meta.get("lat") is not None and meta.get("lon") is not None:
            settings.save({"project_lat": meta["lat"], "project_lon": meta["lon"]})
            if hasattr(self, "load_map"):
                self.load_map()
        refresh_project_status(self)
        self._sync_unsaved()

    def show_array_dashboard(self, array_name, array_states, array_index):
        """Show the array configuration page without destroying the overview."""
        page = self._dashboards.get(array_index)
        if page is None:
            page = self._new_dashboard(array_name, array_states, array_index)
        else:
            page.refresh()
        self.pages.setCurrentWidget(page)

    def _new_dashboard(self, array_name, array_states, array_index):
        """Build the system page of system ``array_index`` and add it to the pages."""
        page = ArrayDashboardDialog(array_name, array_states, self, array_index=array_index)
        page.back_requested.connect(self.show_overview)
        self._dashboards[array_index] = page
        self.pages.addWidget(page)
        return page

    def show_overview(self):
        """Return to the map / array overview and keep dashboard pages alive."""
        self.pages.setCurrentWidget(self.overview_page)
        self.load_map()
        self._sync_action_buttons()

    def setup_main_content(self, parent_layout):
        # "Übersicht Simulationen" Header area — wraps on narrow windows.
        """Build the map, the plant timeline, and the action cards."""
        self._sim_header_compact = None
        self._sim_header = QGridLayout()
        self._sim_header.setContentsMargins(0, 0, 0, 0)
        self._sim_header.setHorizontalSpacing(12)
        self._sim_header.setVerticalSpacing(8)

        self._sim_left = QWidget()
        left = QHBoxLayout(self._sim_left)
        left.setContentsMargins(0, 0, 0, 0)
        left.setSpacing(8)
        sim_title = QLabel(self.tr("Simulation overview"))
        sim_title.setObjectName("sectionHeading")
        self._sim_title = sim_title
        sim_title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)

        left.addWidget(sim_title)
        left.addStretch()

        self._sim_header.addWidget(self._sim_left, 0, 0)
        self._sim_header.setColumnStretch(0, 1)
        parent_layout.addLayout(self._sim_header)
        self.setup_main_content_columns(parent_layout)

    def resizeEvent(self, event):
        """Apply the layout that fits the new width."""
        super().resizeEvent(event)
        self._apply_responsive_layout()

    def _layout_mode(self):
        return layout_mode(self.width())

    def text_size_changed(self):
        """The text size changed while the project is open (``gui.style.live``).

        The system pages are built again at the new size (their cards keep the marks of
        forms closed without saving); a system page that an open page returns to (the
        live optimization's Back) stays as it is.  The overview arranges its header,
        columns and footer again and fits its middle part to the new minimum."""
        targets = {id(target) for target in self._open.values() if target is not None}
        shown = self.pages.currentWidget()
        for index, old in list(self._dashboards.items()):
            if id(old) in targets:
                continue
            # pylint: disable-next=protected-access  # the dashboard keeps its marks there
            unsaved = set(old._unsaved_forms)
            del self._dashboards[index]
            page = self._new_dashboard(old.array_name, old.array_states, index)
            for kind in sorted(unsaved):
                page.mark_unsaved(kind)
            if old is shown:
                self.pages.setCurrentWidget(page)
            self.pages.removeWidget(old)
            old.deleteLater()
        self._apply_responsive_layout(force=True)
        self._body_scroll.fit()

    def _apply_responsive_layout(self, force=False):
        if not hasattr(self, "_content_grid"):
            return
        if force:  # arrange everything again, also in the mode in use
            self._content_mode = None
            self._header_mode = None
            self._footer_compact = None
        mode = self._layout_mode()
        self._arrange_content_columns(mode)
        self._fit_duration_panel()
        self._sync_calc_caption()  # the joint caption or the short one (PE-20a)
        self._fit_footer()
        self._arrange_header_bar(mode)
        header = getattr(self, "_header_frame", None)
        if header is not None:

            arrange_project_header(header, mode=header_mode(mode))

    def _align_timeline_captions(self):
        """The timeline columns' captions (and the axis' placeholder) as high as the highest,
        so the year fields and bars of all columns line up (batch P3, S013: a one-line own
        name put its fields higher than the others')."""
        columns = getattr(self, "rows", None) or []
        if not columns:
            return
        labels = [column.lbl for column in columns]
        need = max(
            label.heightForWidth(label.width()) if label.width() > 0 else label.sizeHint().height()
            for label in labels
        )
        axis = getattr(getattr(self, "timeline", None), "caption", None)
        for label in labels + ([axis] if axis is not None else []):
            if label.minimumHeight() != need:
                label.setMinimumHeight(need)

    def _fit_duration_panel(self):
        """Desktop: the timeline panel is 260-360 px wide, and wide enough for its column
        captions (German "EWS-Anlage", large text sizes)."""
        self._align_timeline_captions()
        panel = getattr(self, "_duration_panel", None)
        mode = getattr(self, "_content_mode", None)
        if panel is None or mode != "desktop" or panel.layout() is None:
            return
        need = panel.layout().minimumSize().width()
        panel.setMinimumWidth(min(360, max(260, need)))

    def setup_main_content_columns(self, parent_layout):
        """Place the map and the timeline side by side."""
        self._content_host = QWidget()
        self._content_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._content_grid = QGridLayout(self._content_host)
        self._content_grid.setContentsMargins(0, 0, 0, 0)
        self._content_grid.setHorizontalSpacing(12)
        self._content_grid.setVerticalSpacing(12)
        self._content_mode = None

        # --- COLUMN 1: BHE Arrays (Sondenanlagen) ---
        self._arrays_panel = QScrollArea()
        self._arrays_panel.setObjectName("arraysScroll")
        self._arrays_panel.setWidgetResizable(True)
        self._arrays_panel.setFrameShape(QFrame.Shape.NoFrame)
        self._arrays_panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._arrays_panel.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._arrays_card, arrays_body = panel_card(self.tr("BHE systems"))
        arrays_body.addWidget(self._arrays_panel, 1)

        col1_widget = QWidget()
        col1_layout = QVBoxLayout(col1_widget)
        col1_layout.setContentsMargins(0, 0, 0, 0)
        col1_layout.setSpacing(10)
        col1_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        # Only Anlage 1 is Aktiv by default; the others start inactive.
        # each system's colour: gui.core.system_colors (stored in the project)
        self.array1 = ArrayPanel("EWS Anlage 1", index=1, is_active=True, parent_window=self)
        self.array2 = ArrayPanel("EWS Anlage 2", index=2, is_active=False, parent_window=self)
        self.array3 = ArrayPanel("EWS Anlage 3", index=3, is_active=False, parent_window=self)

        col1_layout.addWidget(self.array1)
        col1_layout.addWidget(self.array2)
        col1_layout.addWidget(self.array3)
        self._arrays_panel.setWidget(col1_widget)

        # --- COLUMN 2: GIS Map ---
        self.map_holder = QFrame()
        self.map_holder.setObjectName("mapHolder")
        self.map_holder.setStyleSheet(
            "QFrame#mapHolder { border: 1px solid #E2E8F0; border-radius: 8px;"
            " background-color: #FFFFFF; }"
        )
        self.map_holder.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        map_layout = QVBoxLayout(self.map_holder)
        map_layout.setContentsMargins(0, 0, 0, 0)
        placeholder = QLabel(self.tr("Loading map…"))
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._map_placeholder = placeholder
        map_layout.addWidget(placeholder)
        self.map_view = None

        # shows all active plants again after a plant card zoomed the map to one
        map_pin = QToolButton()
        map_pin.setObjectName("mapFitAll")
        map_pin.setIcon(icon("pin", "#3E6313", 18))
        map_pin.setIconSize(QSize(18, 18))
        map_pin.setAutoRaise(True)
        map_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        map_pin.setToolTip(self.tr("Show all BHE systems"))
        map_pin.clicked.connect(self.zoom_to_all_plants)
        self._map_fit_all = map_pin
        self._map_card, map_body = panel_card(self.tr("Map"), right=map_pin)
        map_body.addWidget(self.map_holder, 1)

        # --- COLUMN 3: Vertical Simulation Duration ---
        self._duration_panel, col3_layout = panel_card(self.tr("Simulation period"))

        chart_layout = QHBoxLayout()
        chart_layout.setContentsMargins(0, 0, 0, 0)
        chart_layout.setSpacing(4)

        # Stretch on both sides keeps axis + bars centred at any panel width.
        chart_layout.addStretch(1)
        self.timeline = TimelineColumn()
        chart_layout.addWidget(self.timeline, 0)

        self.rows = []
        years = project_mod.TIMELINE_DEFAULTS
        for number in (1, 2, 3):
            color = self._system_color(number).bar
            self.rows.append(
                SimulationColumn(self._plant_caption(number), color, *years[str(number)])
            )
        for number, col in enumerate(self.rows, start=1):
            col.request_global_update.connect(self.force_global_max_update)
            col.resized.connect(self._align_timeline_captions)
            # typed years become the duration of the plant's forms once the edit is
            # finished (not per keystroke: "12" passes through "1")
            for edit in (col.inp_start, col.inp_end):
                edit.editingFinished.connect(lambda n=number: self._sync_settings_years(n))
            chart_layout.addWidget(col, 0)
        chart_layout.addStretch(1)
        self._sync_duration_bars()

        col3_layout.addLayout(chart_layout, 1)

        # bound to this window: a page whose building failed (deleted) makes no map
        QTimer.singleShot(0, self, self._ensure_map_view)
        parent_layout.addWidget(self._content_host, 1)
        self._arrange_content_columns("desktop")

    def _reset_content_grid(self):
        grid = self._content_grid
        for widget in (self._arrays_card, self._map_card, self._duration_panel):
            grid.removeWidget(widget)
        for row in range(3):
            grid.setRowStretch(row, 0)
            grid.setRowMinimumHeight(row, 0)
        for col in range(3):
            grid.setColumnStretch(col, 0)
            grid.setColumnMinimumWidth(col, 0)

    def _arrange_content_columns(self, mode):
        if self._content_mode == mode:
            return
        self._content_mode = mode
        self._reset_content_grid()
        grid = self._content_grid

        self._map_card.setMinimumHeight(320)
        self._duration_panel.setMinimumHeight(240)

        if mode == "desktop":
            self._arrays_card.setMinimumWidth(260)
            self._arrays_card.setMaximumWidth(360)
            self._arrays_card.setMinimumHeight(0)
            self._arrays_card.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
            )
            self._map_card.setMinimumWidth(400)
            self._duration_panel.setMinimumWidth(260)
            self._duration_panel.setMaximumWidth(360)
            self._duration_panel.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
            )
            grid.addWidget(self._arrays_card, 0, 0)
            grid.addWidget(self._map_card, 0, 1)
            grid.addWidget(self._duration_panel, 0, 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 4)
            grid.setColumnStretch(2, 1)
            grid.setRowStretch(0, 1)
        elif mode == "tablet":
            self._arrays_card.setMinimumWidth(260)
            self._arrays_card.setMaximumWidth(360)
            self._arrays_card.setMinimumHeight(0)
            self._arrays_card.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
            )
            self._map_card.setMinimumWidth(360)
            self._duration_panel.setMinimumWidth(0)
            self._duration_panel.setMaximumWidth(QT_MAX)
            self._duration_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            grid.addWidget(self._arrays_card, 0, 0)
            grid.addWidget(self._map_card, 0, 1)
            grid.addWidget(self._duration_panel, 1, 0, 1, 2)
            grid.setColumnStretch(0, 1)
            grid.setColumnStretch(1, 4)
            grid.setRowStretch(0, 3)
            grid.setRowStretch(1, 1)
        else:
            inner = self._arrays_panel.widget()
            cards_h = inner.sizeHint().height() + 60 if inner is not None else 240
            self._arrays_card.setMinimumWidth(0)
            self._arrays_card.setMaximumWidth(QT_MAX)
            self._arrays_card.setMinimumHeight(cards_h)
            self._arrays_card.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            self._map_card.setMinimumWidth(0)
            self._duration_panel.setMinimumWidth(0)
            self._duration_panel.setMaximumWidth(QT_MAX)
            self._duration_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            grid.addWidget(self._arrays_card, 0, 0)
            grid.addWidget(self._map_card, 1, 0)
            grid.addWidget(self._duration_panel, 2, 0)
            grid.setColumnStretch(0, 1)
            grid.setRowStretch(0, 0)
            grid.setRowStretch(1, 2)
            grid.setRowStretch(2, 1)

    def force_global_max_update(self):
        """Automatically recalculates the max chart value whenever ANY input changes."""
        max_val = 70  # Axis stays 0–70 unless a value goes above it

        for col in self.rows:
            try:
                end_val = int(col.inp_end.text() or 0)
                if end_val > max_val:
                    max_val = end_val
            except ValueError:
                continue

        # Snap the max to the nearest 10 above it for a clean axis (e.g. 63 -> 70, 75 -> 80)
        rounded_max = ((max_val + 9) // 10) * 10

        self.timeline.update_max(rounded_max)
        for col in self.rows:
            col.update_global_max(rounded_max)
        self._sync_action_buttons()

    def _sync_duration_bars(self):
        """Bar colour follows Active: the system's colour, otherwise the empty track."""
        if not getattr(self, "rows", None):
            return
        panels = (self.array1, self.array2, self.array3)
        for index, column in enumerate(self.rows):
            active = panels[index].chk_aktiv.isChecked()
            column.set_array_active(active)
            if active:
                column.bar.set_color(self._system_color(index + 1).bar)
        self.force_global_max_update()

    # ------------------------------------------------ system colours
    def _system_color(self, index):
        """System ``index``'s colour (:class:`system_colors.SystemColor`) in this project."""
        return system_colors.color_of(self.project, index)

    def set_system_color(self, index, key):
        """Give system ``index`` the palette colour ``key``: stored in the project (no
        calculation input, :mod:`gui.core.system_colors`) and shown at once.  False when
        it had that colour already."""
        if not system_colors.set_color(self.project, index, key):
            return False
        self.refresh_system_colors()
        self._sync_unsaved()
        return True

    def refresh_system_colors(self):
        """Show the project's system colours: the panels, the timeline bars, the map and
        the open pages that show them (their ``refresh_system_colors``)."""
        for panel in (self.array1, self.array2, self.array3):
            panel.apply_color()
        self._sync_duration_bars()
        if self.map_view is not None:
            self.load_map()
        for page in [*self._open, *self._dashboards.values()]:
            refresh = getattr(page, "refresh_system_colors", None)
            if callable(refresh):
                refresh()

    # the parts of a system's configuration that place its BHEs: the shown run's layout is
    # drawn only while they are as the run started with them (_layout_still_valid)
    _LAYOUT_KEYS = ("table_data", "freiflaeche_coords", "area_polygons", "start_layout", "depth")

    @classmethod
    def _layout_inputs(cls, config):
        """The parts of ``config`` (a system's configuration) that place its BHEs, as text."""
        config = config if isinstance(config, dict) else {}
        values = {key: config.get(key) for key in cls._LAYOUT_KEYS}
        return json.dumps(values, sort_keys=True, default=str)

    def _layout_still_valid(self, run, index, array_panel):
        """The configuration of system ``index`` is the one ``run`` started with (batch P1,
        V-11): table, area, start layout and depth unchanged.  True when the run's inputs
        are not known (an older run: as before)."""
        states = run_cache.plant_states(run, index)
        if not isinstance(states, dict):
            return True
        try:
            then = self._layout_inputs(states.get("config"))
            now = self._layout_inputs((array_panel.array_states or {}).get("config"))
        except (TypeError, ValueError, RecursionError):
            return True
        return then == now

    def _array_bhe_lonlat(self, index, array_panel):
        """BHE positions for an array as ``([[lat, lon], ...], optimization, pilot_flags)``.

        Prefers the layout of the last optimization run (``optimization`` is its
        result) over the positions the user configured/loaded in the
        Anlagenkonfiguration (``optimization`` is then None), while the system's
        configuration is the one the run started with (:meth:`_layout_still_valid`;
        after a change the configured positions show).
        """
        # 1) optimized layout for this array, if the last run produced one
        last = getattr(self, "_last_result", {}) or {}
        entry = (last.get("plants") or {}).get(index)
        if entry is not None:
            opt = entry.get("opt")
        else:
            opt = last.get("opt") if last.get("array_index") == index else None
        if opt is not None and not self._layout_still_valid(last, index, array_panel):
            opt = None  # the configuration changed since the run: its positions show
        if opt is not None:
            try:

                pos = np.asarray(opt.optimal_positions, dtype=float)
                if pos.size:
                    ll = gui_adapter.result_lonlat(opt, pos)  # (N,2) lon,lat
                    pilots = gui_adapter.pilot_flags(
                        len(ll), opt=opt, array_states=array_panel.array_states
                    )
                    return [[float(lat), float(lon)] for lon, lat in ll], opt, pilots
            except Exception:
                pass

        # 2) positions configured / loaded in the config table (stored as lat/lon)
        config = (array_panel.array_states or {}).get("config", {}) or {}
        out, pilots = [], []
        for row in config.get("table_data", []) or []:
            try:
                out.append(
                    [float(str(row[1]).replace(",", ".")), float(str(row[2]).replace(",", "."))]
                )
            except (ValueError, IndexError, TypeError):
                continue
            pilots.append(gui_adapter.is_pilot_row(row))
        return out, None, pilots

    def _layout_suffix(self, opt):
        """How a plant's optimized layout is labelled on the map ("" for configured positions)."""
        if opt is None:
            return ""
        meta = getattr(opt, "metadata", None) or {}
        if meta.get("cancelled"):
            return self.tr(" (last layout, cancelled)")
        if meta.get("violations"):
            return self.tr(" (last layout, limits exceeded)")
        if getattr(opt, "success", False):
            return self.tr(" (optimized)")
        return self.tr(" (last layout, not converged)")

    def _ensure_map_view(self):
        """Create the WebEngine view after this page is visible in the stack."""
        if self.map_view is not None:
            return
        layout = self.map_holder.layout()
        if layout is None:
            return
        while layout.count():
            item = layout.takeAt(0)
            if item is not None:
                widget = item.widget()
                if widget is not None:
                    widget.deleteLater()
        self._map_placeholder = None
        self._map_shown = None
        self.map_view = QWebEngineView(self.map_holder)
        # the maps' own profile (disk tile cache, app User-Agent): before settings()
        web_profile.use_map_profile(self.map_view)
        self.map_view.setStyleSheet("border: none;")
        self.map_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.map_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
        )
        self.map_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )
        layout.addWidget(self.map_view)
        self.load_map()

    def _project_pin(self):
        """The project location ``[lat, lon]`` of ``meta`` (None when it has none or it is
        not a valid latitude / longitude)."""
        meta = self.project.get("meta", {}) or {}
        try:
            lat, lon = float(meta.get("lat")), float(meta.get("lon"))
        except (TypeError, ValueError):
            return None
        if not (np.isfinite(lat) and np.isfinite(lon)) or abs(lat) > 90 or abs(lon) > 180:
            return None
        return [lat, lon]

    def map_context(self, exclude=None):
        """The project location and the active BHE systems for the maps of the BHE systems
        and the location window: ``{"pin": [lat, lon] | None, "systems": [{"number",
        "name", "line", "fill", "parts", "points"}]}`` (``line`` / ``fill``: the system's
        colours; ``parts``: its area parts; ``points``: its area vertices and BHE table
        rows, ``geo.config_points``).  Only systems with an area or BHEs; ``exclude``: the
        number of a system to leave out (the one whose map is opened)."""
        systems = []
        for number, panel in self._active_arrays():
            if exclude is not None and str(number) == str(exclude):
                continue
            config = (panel.array_states or {}).get("config") or {}
            parts = copy.deepcopy(geo.area_parts(config))
            points = geo.config_points(config)
            if not parts and not points:
                continue
            color = self._system_color(number)
            systems.append(
                {
                    "number": number,
                    "name": self._plant_label(number),
                    "line": color.line,
                    "fill": color.area,
                    "parts": parts,
                    "points": points,
                }
            )
        return {"pin": self._project_pin(), "systems": systems}

    def _map_content(self):
        """What the project map shows, as plain data in the current language: the
        location, and per active plant its number, name, colour, area parts, label
        position and borehole markers ``(lat, lon, pilot, fill, tooltip)``; the pilot
        legend text; the project pin ``(lat, lon, tooltip)`` (None without a location)."""
        meta = self.project.get("meta", {}) or {}
        lat = meta.get("lat")
        lon = meta.get("lon")
        if lat is None or lon is None:
            lat, lon = settings.project_ref_latlon()

        arrays_to_plot = [
            (number, panel, self._system_color(number).area, self._plant_label(number))
            for number, panel in self._plant_panels()
        ]
        plants = []
        any_pilot = False
        for index, array_panel, color, name in arrays_to_plot:
            if not array_panel.chk_aktiv.isChecked():
                continue
            # Safely get the saved config state
            config = array_panel.array_states.get("config", {})
            # every part of the area, with its holes
            parts = geo.area_parts(config)
            centre = None
            if parts:
                largest = (
                    parts[0][0] if config.get("area_polygons") else config.get("freiflaeche_coords")
                )
                centre = (
                    sum(p[0] for p in largest) / len(largest),
                    sum(p[1] for p in largest) / len(largest),
                )

            # --- BHE positions: optimized layout if available, else configured ---
            bhe_ll, opt, pilots = self._array_bhe_lonlat(index, array_panel)
            suffix = self._layout_suffix(opt)
            markers = []
            for j, (b_lat, b_lon) in enumerate(bhe_ll):
                pilot = bool(pilots[j])
                any_pilot = any_pilot or pilot
                if pilot:
                    fill = gui_adapter.PILOT_COLOR
                else:
                    fill = "#FF0000" if opt is not None else "#1565C0"
                tooltip = (
                    self.tr("%1 · Borehole %2").replace("%1", name).replace("%2", str(j + 1))
                    + suffix
                    + (f" · {self.tr('Pilot borehole')}" if pilot else "")
                )
                markers.append((b_lat, b_lon, pilot, fill, tooltip))
            plants.append((index, name, color, parts, centre, markers))
        legend = self.tr("Pilot boreholes") if any_pilot else None
        pin = self._project_pin()
        if pin is not None:
            pin = (pin[0], pin[1], self.tr("Project location"))
        return [lat, lon], plants, legend, pin

    @staticmethod
    def _plant_bounds(plants):
        """``{plant number: [[south, west], [north, east]]}``: the box around each plant's
        area (its outer rings) and boreholes, for the plants of :meth:`_map_content` that
        have any."""
        bounds = {}
        for index, _name, _color, parts, _centre, markers in plants:
            points = [point for part in parts for point in part[0]]
            points += [(marker[0], marker[1]) for marker in markers]
            if not points:
                continue
            lats = [float(point[0]) for point in points]
            lons = [float(point[1]) for point in points]
            bounds[index] = [[min(lats), min(lons)], [max(lats), max(lons)]]
        return bounds

    @staticmethod
    def _union_bounds(boxes):
        """The box around all ``boxes`` (None for none)."""
        boxes = list(boxes)
        if not boxes:
            return None
        return [
            [min(box[0][0] for box in boxes), min(box[0][1] for box in boxes)],
            [max(box[1][0] for box in boxes), max(box[1][1] for box in boxes)],
        ]

    def _fit_map(self, bounds):
        """Zoom the loaded project map to ``bounds`` (Leaflet ``fitBounds``); False when
        there is no map or nothing to show.  A map still loading is left as it is (it
        fits all plants once loaded)."""
        name = getattr(self, "_map_js_name", None)
        if self.map_view is None or not name or bounds is None:
            return False
        options = json.dumps(_MAP_FIT_OPTIONS)
        script = (
            f"if (typeof {name} !== 'undefined') "
            f"{{ {name}.fitBounds({json.dumps(bounds)}, {options}); }}"
        )
        self.map_view.page().runJavaScript(script)
        return True

    def zoom_to_plant(self, index):
        """Zoom the project map to plant ``index`` (a click on its card)."""
        return self._fit_map((getattr(self, "_map_bounds", None) or {}).get(index))

    def zoom_to_all_plants(self):
        """Zoom the project map to all active plants, as when it was loaded."""
        boxes = (getattr(self, "_map_bounds", None) or {}).values()
        return self._fit_map(self._union_bounds(boxes))

    def load_map(self):
        """Draw the active plants' areas and boreholes on the project map (Folium).

        The map opens fitted to all active plants (their areas and boreholes); a click
        on a plant's card zooms to that plant (:meth:`zoom_to_plant`).  The map is built
        and loaded again only when what it shows changed (:meth:`_map_content`), so
        coming back to the overview does not reload it.
        """
        if self.map_view is None:
            self._ensure_map_view()
            return
        content = self._map_content()
        if content == self._map_shown:
            return
        # a copy: the area parts are the plant states' own lists
        self._map_shown = copy.deepcopy(content)
        location, plants, legend, pin = content
        web_assets.use_local_folium_assets()  # Leaflet & co. from disk: the map works offline
        m = folium.Map(location=location, zoom_start=18, control_scale=True, tiles="OpenStreetMap")
        # the page's Leaflet map, for zooming to a plant later (runJavaScript)
        self._map_js_name = m.get_name()
        self._map_bounds = self._plant_bounds(plants)

        all_lats, all_lons = [], []
        for _index, name, color, parts, centre, markers in plants:
            for part in parts:
                folium.Polygon(
                    locations=part,
                    color="black",
                    weight=1,
                    fill=True,
                    fill_color=color,
                    fill_opacity=0.7,
                    tooltip=name,
                ).add_to(m)
            if centre is not None:
                # a static text label in the centre of the (largest) area
                folium.map.Marker(
                    list(centre),
                    icon=folium.DivIcon(
                        icon_size=(100, 20),
                        icon_anchor=(50, 10),
                        html=(
                            f'<div style="font-size: 10pt; font-family: Arial, sans-serif; '
                            f"color: black; font-weight: bold; text-align: center; "
                            f'text-shadow: 1px 1px 2px white;">{name}</div>'
                        ),
                    ),
                ).add_to(m)
                all_lats.extend(p[0] for part in parts for p in part[0])
                all_lons.extend(p[1] for part in parts for p in part[0])

            for b_lat, b_lon, pilot, fill, tooltip in markers:
                folium.CircleMarker(
                    [b_lat, b_lon],
                    radius=5 if pilot else 4,
                    weight=1,
                    color="black",
                    fill=True,
                    fill_opacity=1.0,
                    fill_color=fill,
                    tooltip=tooltip,
                ).add_to(m)
                all_lats.append(b_lat)
                all_lons.append(b_lon)

        if legend:
            m.get_root().html.add_child(folium.Element(gui_adapter.pilot_legend_html(legend)))

        if pin is not None:
            # the project location (Project details), a default Leaflet pin; not fitted
            folium.Marker([pin[0], pin[1]], tooltip=pin[2]).add_to(m)

        # Centre the map on what was drawn, and fit it to all active plants
        if all_lats and all_lons:
            m.location = [sum(all_lats) / len(all_lats), sum(all_lons) / len(all_lons)]
        everything = self._union_bounds(self._map_bounds.values())
        if everything is not None:
            m.fit_bounds(
                everything,
                padding=tuple(_MAP_FIT_OPTIONS["padding"]),
                max_zoom=_MAP_FIT_OPTIONS["maxZoom"],
            )

        # --- BULLETPROOF CACHE BYPASS ---

        if self.current_map_path and os.path.exists(self.current_map_path):
            try:
                os.remove(self.current_map_path)
            except Exception:
                pass

        temp_file = tempfile.NamedTemporaryFile(delete=False, suffix="_project.html")
        self.current_map_path = temp_file.name
        temp_file.close()

        m.save(self.current_map_path)

        # FIX: Use .load() instead of .setHtml(). This allows the visual map tiles to download!
        self.map_view.load(QUrl.fromLocalFile(self.current_map_path))

    def setup_footer(self, parent_layout):
        """Build the calculate, results, and report buttons."""
        self._footer_bar = QWidget()
        self._footer_bar.setObjectName("footerBar")
        self._footer_grid = QGridLayout(self._footer_bar)
        self._footer_grid.setContentsMargins(0, 4, 0, 0)
        self._footer_grid.setHorizontalSpacing(12)
        self._footer_grid.setVerticalSpacing(8)
        self._footer_compact = None

        # its caption follows the ticks of the systems (_sync_calc_caption)
        self.btn_calc = action_card(
            self.tr("Calculation"), self.tr("Start simulation"), "play", primary=True
        )
        self.btn_calc.clicked.connect(self._on_calc_clicked)

        self.btn_res = action_card(
            self.tr("Results"), self.tr("Show results"), "bars", primary=True
        )
        self.btn_res.clicked.connect(self._open_results)

        self.btn_rep = action_card(
            self.tr("Report"), self.tr("Create PDF"), "document", primary=True
        )
        self.btn_rep.clicked.connect(self._open_report)

        # the inputs check: "Summary" as its page (batch P1, V-19)
        self.btn_sum = action_card(self.tr("Summary"), self.tr("Check inputs"), "list")
        self.btn_sum.clicked.connect(self._open_summary)

        # each card is as wide as its texts, at least 180 px (action_card, LayoutButton)
        for button in (self.btn_calc, self.btn_res, self.btn_rep, self.btn_sum):
            set_style_state(button, "done", "false")
        self._set_action_enabled(self.btn_res, False)
        self._set_action_enabled(self.btn_rep, False)
        self._results_ready = False
        self._report_ready = False
        self._sync_action_buttons()

        self._arrange_footer(compact=False)
        parent_layout.addWidget(self._footer_bar)

    def _footer_fits(self):
        """The four action cards fit side by side at their texts' width (each card is as
        wide as its texts: a long caption or a large text size needs more room)."""
        buttons = (self.btn_sum, self.btn_calc, self.btn_res, self.btn_rep)
        grid = self._footer_grid
        need = sum(button.minimumSizeHint().width() for button in buttons)
        need += 3 * grid.horizontalSpacing() + 32  # the gaps and the page's side margins
        return need <= self.width()

    def _fit_footer(self):
        """Arrange the action cards in one row (desktop, when they fit) or in two."""
        if not hasattr(self, "_footer_grid"):
            return
        compact = self._layout_mode() != "desktop" or not self._footer_fits()
        self._arrange_footer(compact=compact)

    def _arrange_footer(self, compact):
        if not hasattr(self, "_footer_grid"):
            return
        if self._footer_compact == compact:
            return
        self._footer_compact = compact
        buttons = (self.btn_sum, self.btn_calc, self.btn_res, self.btn_rep)
        for button in buttons:
            self._footer_grid.removeWidget(button)
        for col in range(5):
            self._footer_grid.setColumnStretch(col, 0)
        if compact:
            self._footer_grid.addWidget(self.btn_sum, 0, 0)
            self._footer_grid.addWidget(self.btn_calc, 0, 1)
            self._footer_grid.addWidget(self.btn_res, 1, 0)
            self._footer_grid.addWidget(self.btn_rep, 1, 1)
            self._footer_grid.setColumnStretch(2, 1)
        else:
            self._footer_grid.addWidget(self.btn_sum, 0, 0)
            self._footer_grid.addWidget(self.btn_calc, 0, 1)
            self._footer_grid.addWidget(self.btn_res, 0, 2)
            self._footer_grid.addWidget(self.btn_rep, 0, 3)
            self._footer_grid.setColumnStretch(4, 1)

    def _mark_done(self, button):
        set_style_state(button, "done", "true")

    def _input_issues(self, run_only: bool = True) -> bool:
        """An issue in the project summary blocks the actions
        (``summary_dialog.blocks_calculation``).

        Sections 1-5 block everything; after section 5 only the rows marked
        blocking (the min. / max. depth: the run would stop at its set-up), and
        only a new calculation (``run_only``), not the results of a stored run.
        """
        run, results, _notes = summary_status(self._summary_plants())
        return run if run_only else results

    def _show_summary_state(self):
        """The Summary card shows the project summary's state (``_summary_state``, set by
        :meth:`_sync_action_buttons`): red ("error") while an input blocks the
        calculation, which is then disabled and says why; amber ("warn") while the
        summary only has notes that do not block; plain ("ok") otherwise."""
        if not hasattr(self, "btn_sum"):
            return
        state = getattr(self, "_summary_state", "ok")
        if self.btn_sum.property("check") != state:
            set_style_state(self.btn_sum, "check", state)
            colour = {"error": C["danger-dark"], "warn": C["warn-brown"]}.get(state, C["brand"])
            self.btn_sum.glyph_label.setPixmap(icon_pixmap("list", colour, 22))
        captions = {"error": self.tr("Inputs to fix"), "warn": self.tr("Notes to check")}
        self.btn_sum.subtitle_label.setText(captions.get(state, self.tr("Check inputs")))
        tips = {
            "error": self.tr(
                "Some inputs are missing or invalid. They block the calculation; "
                "the summary shows which."
            ),
            "warn": self.tr("The summary has notes. They do not block the calculation."),
        }
        self.btn_sum.setToolTip(tips.get(state, ""))
        self._sync_calc_caption()

    def _runnable_kinds(self):
        """``[(number, "simulation" | "optimization")]`` of the active systems (the systems
        a calculation runs, as :meth:`_start_calculation`; batch P1, decision 8: an active
        system without a choice is simulated); a system with both ticked counts as
        optimized."""
        return [
            (index, "optimization" if panel.run_mode() == "opt" else "simulation")
            for index, panel in self._active_arrays()
        ]

    def _sync_calc_caption(self):
        """The Calculation card says what starts (batch P1, PE-20): "Nothing selected",
        "Start simulation", "Start optimization", "Start joint simulation" or "Start joint
        optimization" (several systems: joint, an optimization among them: joint
        optimization); its tool tip says why it is blocked or what to tick."""
        if not hasattr(self, "btn_calc") or not hasattr(self, "array3"):
            return
        kinds = [kind for _index, kind in self._runnable_kinds()]
        tip = ""
        short = None  # batch P3, PE-20a: the caption when the joint one does not fit
        if not kinds:
            text = self.tr("Nothing selected")
            tip = self.tr("Tick Active for at least one BHE system.")
        elif len(kinds) == 1:
            if kinds[0] == "optimization":
                text = self.tr("Start optimization")
            else:
                text = self.tr("Start simulation")
        elif "optimization" in kinds:
            text = self.tr("Start joint optimization")
            short = self.tr("Start optimization")
        else:
            text = self.tr("Start joint simulation")
            short = self.tr("Start simulation")
        if getattr(self, "_summary_state", "ok") == "error":
            tip = self.tr(
                "Some inputs are missing or invalid: the Summary shows which. The calculation can "
                "start once they are fixed."
            )
        label = self.btn_calc.subtitle_label
        before = label.text()
        if before != text:
            label.setText(text)
        if short is not None and not self._calc_caption_fits():
            label.setText(short)
        if label.text() != before:
            self._fit_footer()  # a longer caption makes the card wider
        self.btn_calc.setToolTip(tip)

    def _calc_caption_fits(self):
        """The Calculation card with its caption fits the window: the four cards in one row
        or in two rows of two (:meth:`_fit_footer`); batch P3, PE-20a."""
        if not hasattr(self, "btn_rep") or not hasattr(self, "btn_sum") or self._footer_fits():
            return True
        def width(button):
            return button.minimumSizeHint().width()

        first = max(width(self.btn_sum), width(self.btn_res))
        second = max(width(self.btn_calc), width(self.btn_rep))
        return first + second + self._footer_grid.horizontalSpacing() + 32 <= self.width()

    def _set_calc_blocked(self, blocked):
        """The Calculation card while inputs block the calculation: it looks disabled (QSS
        ``blocked``, a grey icon) but stays clickable; a click points to the Summary
        (:meth:`_show_blocking_problems`)."""
        button = self.btn_calc
        button.setEnabled(True)
        value = "true" if blocked else "false"
        if button.property("blocked") != value:
            set_style_state(button, "blocked", value)
        self._set_card_tone(button, blocked)
        button.glyph_label.setPixmap(icon_pixmap("play", "#94A3B8" if blocked else "#FFFFFF", 22))

    @staticmethod
    def _set_card_tone(button, muted):
        """The title and caption of the action card ``button`` grey (``muted``: the card
        is disabled or blocked) or in the card's own colours."""
        for label in (button.title_label, button.subtitle_label):
            tone = "muted" if muted else (label.property("baseTone") or "normal")
            if label.property("tone") != tone:
                set_style_state(label, "tone", tone)

    def _on_calc_clicked(self):
        """The Calculation card: the blocking inputs while there are any, else Start."""
        if self.btn_calc.property("blocked") == "true":
            self._show_blocking_problems()
            return
        self._start_calculation()

    def _show_blocking_problems(self):
        """One short sentence that inputs block the calculation, with "Open summary" (the
        summary lists them; batch P3: the reasons are not listed here)."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self.tr("Calculation"))
        box.setText(
            self.tr("The calculation cannot start yet: the Summary shows which inputs to correct.")
        )
        btn_summary = box.addButton(self.tr("Open summary"), QMessageBox.ButtonRole.AcceptRole)
        btn_close = box.addButton(self.tr("Close"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_summary)
        box.setEscapeButton(btn_close)
        box.exec()
        chosen = box.clickedButton() is btn_summary
        box.deleteLater()
        if chosen:
            self._open_summary()

    def _queue_unsaved_sync(self, *_args):
        """A timeline edit: :meth:`_sync_unsaved` 500 ms after the last one."""
        self._unsaved_timer.start()

    def _sync_unsaved(self):
        """Show the "Not saved" badge and mark Save project while the project has changes
        its file does not hold, or has no file yet (batch P1, PE-14c)."""
        if not getattr(self, "_shell_ready", False) or not hasattr(self, "_unsaved_badge"):
            return
        show_unsaved(
            self._unsaved_badge,
            self.btn_save,
            self.project_changed(),
            never_saved=not self.project_path,
        )

    def _sync_action_buttons(self):
        if not hasattr(self, "btn_calc"):
            return
        run_blocked, blocked, notes = summary_status(self._summary_plants())
        self._set_calc_blocked(run_blocked)
        self._summary_state = "error" if run_blocked else ("warn" if notes else "ok")
        self._show_summary_state()
        self._sync_unsaved()
        self._set_action_enabled(
            self.btn_res, (not blocked) and bool(getattr(self, "_results_ready", False))
        )
        self._set_action_enabled(
            self.btn_rep, (not blocked) and bool(getattr(self, "_report_ready", False))
        )
        # the menu entries Calculation > Results / Report follow the buttons
        for name, button in (("_act_results", self.btn_res), ("_act_report", self.btn_rep)):
            act = getattr(self, name, None)
            if act is not None:
                act.setEnabled(button.isEnabled())
        self._sync_results_tip()
        # the status of the most recent calculation follows the Results button and the
        # shown run (results unlocked, cleared, a scenario loaded)
        self._sync_calc_button()

    def _sync_results_tip(self):
        """The tool tip of the Results card and of Calculation > Results: the title of the
        page they open for the shown run (decision 14, WF-06e: "Results and borehole
        layout", after an optimization "Optimization results")."""
        name = results_page_name(getattr(self, "_last_result", None))
        self.btn_res.setToolTip(name)
        act = getattr(self, "_act_results", None)
        if act is not None:
            act.setToolTip(name)
            act.setStatusTip(name)

    def _set_action_enabled(self, button, enabled):
        button.setEnabled(enabled)
        self._set_card_tone(button, not enabled)
        glyph = button.property("glyph")
        if not glyph:
            return
        color = "#FFFFFF" if enabled else "#94A3B8"
        for child in button.findChildren(QLabel):
            pix = child.pixmap()
            if pix is not None and not pix.isNull():
                child.setPixmap(icon_pixmap(glyph, color, 22))
                break

    def _unlock_results(self):
        self._mark_done(self.btn_calc)
        self._results_ready = True
        self._sync_action_buttons()

    def _unlock_report(self):
        self._mark_done(self.btn_res)
        self._report_ready = True
        self._sync_action_buttons()

    def _cache_result(self, job_id, job):
        """Make a finished run the shown run (``_last_result``, :mod:`gui.core.run_cache`).

        A run with a result replaces the whole cache, whatever it held, and unlocks
        the Results button (a run without one, a failed or cancelled simulation,
        leaves the shown run as it is).  A run of a project that was replaced since
        (:meth:`_reset_project_state`) is not cached.  An optimization whose final
        layout is still to be simulated starts that simulation.  A cancelled simulation
        never becomes the shown run, even when a result arrives (the cancel came during its
        last step); a cancelled optimization keeps its last layout as before.
        """
        inputs, key = self._run_inputs.pop(job_id, (None, None))
        if job_id in self._stale_jobs:
            self._stale_jobs.discard(job_id)
            return
        if getattr(job, "result", None) is None:
            return
        kind = getattr(job, "kind", "")
        if getattr(job, "cancelled", False) and kind in ("simulation", "multi_simulation"):
            return
        if kind.startswith("multi_"):
            self._cache_multi_result(job_id, job, inputs, key)
            return
        if kind not in ("optimization", "simulation"):
            return
        run = run_cache.new_run(kind, job_id, inputs, key=key)
        notes = run_notes_ui.notes_of(getattr(job, "config", None), job.result)
        log_path = getattr(job, "log_path", None)
        if kind == "optimization":
            # the fluid data that goes with it: the simulation of the layout the run
            # ended on (None while it is simulated, or when it was not simulated)
            sim = (getattr(job.result, "metadata", None) or {}).get("simulation")
            run.update(
                opt=job.result,
                opt_log_path=log_path,
                opt_notes=notes,
                sim=sim,
                sim_log_path=log_path,
                sim_notes=notes,
            )
        else:
            run.update(sim=job.result, sim_log_path=log_path, sim_notes=notes)
        try:
            idx = int(str(job.name).split()[-1])
            run["array_index"] = idx
            run["array_name"] = job.name
            states = run_cache.plant_states(run, idx)
            if states is None:  # inputs not known: the plant's as they are now
                panel = {1: self.array1, 2: self.array2, 3: self.array3}.get(idx)
                states = panel.array_states if panel is not None else None
            run["array_states"] = states
        except (ValueError, AttributeError, IndexError):
            pass
        self._show_run(run)
        meta = getattr(job.result, "metadata", None) or {}
        if kind == "optimization" and meta.get("simulation_status") == SIM_PENDING:
            self._start_final_simulation(job, run)

    def _show_run(self, run):
        """Show ``run`` instead of the cached run: the map when an optimized layout comes
        or goes, and the Results button."""
        old, self._last_result = self._last_result, run
        self._bind_latest_calc(run)  # the status bar button (_sync_calc_button)
        if (run_cache.has_opt(old) or run_cache.has_opt(run)) and hasattr(self, "load_map"):
            self.load_map()
        self._unlock_results()

    def _clear_results(self):
        """Show no run: the results cache is empty, Results and Report are not ready."""
        self._last_result = _empty_last_result()
        self._results_ready = False
        self._report_ready = False
        for button in (self.btn_calc, self.btn_res, self.btn_rep):
            set_style_state(button, "done", "false")
        self._sync_action_buttons()

    # ------------------------------------------------ the inputs of a run
    def run_inputs(self):
        """The inputs a calculation starts with now: plants, shared site, timeline (a copy)."""
        return run_cache.copy_inputs(self._collect_project())

    def _note_run_inputs(self, job_id, status):
        """A calculation was queued: keep the inputs it starts with (for :meth:`_cache_result`).

        The run manager reports a new job as pending from ``submit`` itself, before
        anything can change the inputs (simulation, joint simulation and the live
        optimization window alike).  The background simulation of a final layout
        belongs to its optimization and is left out.  The key is made now as well:
        it holds the library λ / cᵥ of layers without stored values as the run
        reads them, not as they are when it ends.
        """
        if status != RunStatus.PENDING.value or job_id in self._run_inputs:
            return
        job = self.bridge.job(job_id)
        if job is None or job.background:
            return
        try:
            inputs = self.run_inputs()
        except Exception:
            _log.exception("the inputs of run %s could not be copied", job_id)
            return
        try:
            key = run_cache.inputs_key(inputs)
        except Exception:  # the inputs stay with the run; changes are then not known
            _log.exception("the inputs key of run %s could not be made", job_id)
            key = None
        self._run_inputs[job_id] = (inputs, key)

    def inputs_changed(self, run):
        """The inputs were changed after ``run`` was calculated (False when not known); also
        when the set of active systems changed (batch P3)."""
        if not (run or {}).get("inputs_key"):
            return False
        try:
            # the key reads the live states without changing them: no copy needed
            project = self._collect_project()
            return not run_cache.same_inputs(run, run_cache.inputs_key(project), project)
        except Exception:
            _log.exception("the inputs could not be compared with those of the run shown")
            return False

    def calculation_running(self):
        """A calculation (not the background simulation of a final layout) is queued or running."""
        return any(
            not job.background and job.status in (RunStatus.PENDING, RunStatus.RUNNING)
            for job in self.bridge.jobs()
        )

    # ------------------------------------------------ final layout, in the background
    def _start_final_simulation(self, job, run):
        """Simulate the final layout of the optimization ``job`` (cached as ``run``) in the
        background.

        The run ended without it (``simulate_final=False``), so its result shows at
        once; no window opens.  The results window and the report say that it is
        running; :meth:`_on_final_simulation_finished` gives it to ``run``, shown or
        not.  A new calculation cancels it (``ComputeBridge.submit_*``), as does
        closing the window.
        """
        old = self._final_sim
        self._final_sim = None
        if old is not None:
            self.bridge.cancel(old["job_id"])
            # its late report is dropped: the run it belongs to says what happened
            self._apply_final_simulation(
                old["run"], old["cfg"], None, SIM_CANCELLED, final_simulation_note(SIM_CANCELLED)
            )
        cfg = getattr(job, "config", None)
        try:
            job_id = self.bridge.submit_final_simulation(job)
        except Exception as exc:
            # no popup: the result says why it has no simulation (in plain words; the
            # technical text is in the log)
            _log.exception("the final layout could not be simulated")
            report = explain(exc)
            note = final_simulation_note(SIM_FAILED, report.message if report else str(exc))
            self._apply_final_simulation(run, cfg, None, SIM_FAILED, note)
            return
        self._final_sim = {"job_id": job_id, "opt": job.result, "cfg": cfg, "run": run}
        self._show_final_sim_status(True)

    def _on_final_simulation_finished(self, job_id, job):
        """The background simulation ended (done, cancelled or failed): apply it."""
        bg = self._final_sim
        if bg is None or job_id != bg["job_id"]:
            return
        self._final_sim = None
        self._show_final_sim_status(False)
        res = getattr(job, "result", None)
        record_error = None
        if res is not None:
            sim, status, note = res.simulation, res.status, res.note
            record_error = getattr(res, "record_error", None)  # its record in the run folder failed
        elif getattr(job, "cancelled", False):  # cancelled before it started
            sim, status, note = None, SIM_CANCELLED, final_simulation_note(SIM_CANCELLED)
        else:
            sim, status = None, SIM_FAILED
            note = final_simulation_note(SIM_FAILED, getattr(job, "error", None))
        self._apply_final_simulation(bg["run"], bg["cfg"], sim, status, note, record_error)

    def _apply_final_simulation(self, run, cfg, sim, status, note, record_error=None):
        """Give the optimization of ``run`` the simulation of its final layout.

        It always belongs to that run (``attach_final_simulation``), shown or not:
        the run's ``sim`` and notes follow, and the scenarios that keep
        the run are stored again.  ``record_error``: the simulation's record in the
        run folder failed (``metadata["record_error"]`` of the optimization unless
        it has one).  An open results or live page of that run shows it; the
        map and the report follow only while ``run`` is the shown run.
        """
        opt = (run or {}).get("opt")
        if opt is None:
            return
        label = self._layout_suffix(opt)
        attach_final_simulation(opt, sim, status, note, record_error=record_error)
        notes = run_notes_ui.notes_of(cfg, opt)
        run["sim"] = opt.metadata.get("simulation")
        run["sim_notes"] = run["opt_notes"] = notes
        run["record"] = None  # its stored form is out of date
        self._update_versions_of_run(run)
        for dlg in self._open_pages(OptResultsDialog):
            dlg.show_final_simulation(opt, notes)  # only a page of this run
        for dlg in self._open_pages(OptimizationDialog):
            dlg.refresh_result(opt)
        if self._last_result is not run:
            return
        if self._layout_suffix(opt) != label and self.map_view is not None:
            self.load_map()  # a limit the simulation found changes the map label
        for dlg in self._open_pages(ReportDialog):
            dlg.refresh_preview()

    def _update_versions_of_run(self, run):
        """Store ``run`` again in every scenario that keeps it."""
        run_id = (run or {}).get("run_id")
        if not run_id:
            return
        changed = False
        for version in self.project.get("versions") or []:
            if (version.get("run") or {}).get("run_id") != run_id:
                continue
            try:
                version["run"] = run_cache.encode_run(run)
                version["summary"] = run_cache.summary(run)
            except Exception:
                _log.exception("scenario %s could not be updated", version.get("id"))
                continue
            changed = True
        if changed:
            self._refresh_scenario_views()

    def _on_run_status(self, job_id, status):
        """A new calculation cancels the final layout's simulation: its status bar text goes.

        The cancelled job may still finish its current step; its late report is
        dropped or applied by :meth:`_on_final_simulation_finished` as before.
        """
        bg = self._final_sim
        if bg is None or job_id == bg["job_id"] or status != RunStatus.PENDING.value:
            return
        job = self.bridge.job(bg["job_id"])
        if job is None or job.cancelled:
            self._show_final_sim_status(False)

    def _show_final_sim_status(self, running):
        """A quiet status bar text while the final layout is simulated."""
        label = self._final_sim_label
        if label is None:
            if not running:
                return
            label = QLabel()
            label.setObjectName("hintLabel")
            self.statusBar().addPermanentWidget(label)
            self._final_sim_label = label
        label.setText(self.tr("Simulating the final layout…"))
        label.setVisible(bool(running))

    def _cache_multi_result(self, job_id, job, inputs=None, key=None):
        """A joint run becomes the shown run: one entry per plant, the flat keys hold its
        first optimized plant (else its first plant)."""
        run = run_cache.new_run(job.kind, job_id, inputs, key=key)
        try:
            plants = gui_adapter.split_multi_result(job.result)
        except Exception:
            # no run to show rather than an older one next to this run's inputs
            _log.exception("the result of the joint run could not be split by plant")
            had_opt = run_cache.has_opt(self._last_result)
            self._clear_results()
            if had_opt and hasattr(self, "load_map"):
                self.load_map()
            return
        if not plants:  # no plant result: like a run without a result
            _log.warning("the joint run %s has no plant results", job_id)
            return
        panels = {1: self.array1, 2: self.array2, 3: self.array3}
        for idx, entry in plants.items():
            states = run_cache.plant_states(run, idx)
            if states is None:  # inputs not known: the plant's as they are now
                panel = panels.get(idx)
                states = panel.array_states if panel is not None else None
            entry["array_states"] = states
            entry["array_name"] = entry.get("name")
        run["plants"] = plants
        # both cached results come from this joint run
        log_path = getattr(job, "log_path", None)
        notes = run_notes_ui.notes_of(getattr(job, "config", None), job.result)
        run.update(sim_log_path=log_path, opt_log_path=log_path, sim_notes=notes, opt_notes=notes)
        first = next((i for i, e in plants.items() if e.get("opt") is not None), None)
        if first is None and plants:
            first = next(iter(plants))
        if first is not None:
            e = plants[first]
            run.update(
                sim=e.get("sim"),
                opt=e.get("opt"),
                array_index=first,
                array_name=e.get("array_name"),
                array_states=e.get("array_states"),
            )
        self._show_run(run)

    def _open_results(self):
        self.open_page(OptResultsDialog(self))
        self._unlock_report()

    def _summary_plants(self):
        panels = (self.array1, self.array2, self.array3)
        names = (self._plant_label(1), self._plant_label(2), self._plant_label(3))
        plants = []
        for index, (panel, column, name) in enumerate(zip(panels, self.rows, names), start=1):
            if not panel.chk_aktiv.isChecked():
                continue
            plants.append(
                {
                    "name": name,
                    "states": panel.array_states,
                    "start": column.inp_start.text(),
                    "end": column.inp_end.text(),
                    "simulation": panel.chk_sim.isChecked(),
                    "optimization": panel.chk_opt.isChecked(),
                    # the other plants' fixed BHEs, for the start layout's status
                    "start_layout_neighbours": self.start_layout_neighbours(index),
                    # the system's number: the summary's section buttons open its windows
                    "index": index,
                }
            )
        # batch P3, S056: BHEs of two systems that overlap block the joint run (the set-up
        # checks them too, gui_adapter): the summary of both systems names them
        for first, plant_a in enumerate(plants):
            for plant_b in plants[first + 1:]:
                pair = [
                    {"states": p["states"], "role": "opt" if p["optimization"] else "sim"}
                    for p in (plant_a, plant_b)
                ]
                names = [plant_a["name"], plant_b["name"]]
                try:
                    found = input_rules.joint_findings(pair, names=names)
                # the summary still shows every system's own inputs
                except Exception:  # pylint: disable=broad-exception-caught
                    _log.exception("the BHEs of two systems could not be compared")
                    continue
                overlaps = [f for f in found if f.kind == "overlap"]
                for plant in (plant_a, plant_b):
                    plant.setdefault("joint_findings", []).extend(overlaps)
        return plants

    def _open_summary(self):
        dialog = ProjectSummaryDialog(self._summary_plants(), self, project=self.project)
        dialog.setModal(True)
        dialog.exec()
        self._sync_action_buttons()
        target = dialog.requested_section()
        if target is not None:
            self.open_plant_section(*target)

    def open_plant_section(self, index, section):
        """Open the window of summary ``section`` (1-6, ``summary_dialog.SECTION_FORMS``) of
        system ``index``: its dashboard first, so the window's Back returns there."""
        panel = {1: self.array1, 2: self.array2, 3: self.array3}.get(index)
        method = SECTION_FORMS.get(section)
        if panel is None or method is None or not panel.chk_aktiv.isChecked():
            return
        panel.open_dashboard()
        page = self._dashboards.get(index)
        opener = getattr(page, method, None)
        if callable(opener):
            opener()

    def _open_report(self):
        self.open_page(ReportDialog(self))
        self._mark_done(self.btn_rep)

    def _active_arrays(self):
        """Return [(index, panel)] for arrays marked 'Aktiv'."""
        panels = [(1, self.array1), (2, self.array2), (3, self.array3)]
        return [(i, p) for i, p in panels if p.chk_aktiv.isChecked()]

    def plant_years(self, array_index):
        """The plant's years on the timeline (end - start), or None when they are not valid.

        An inactive plant's boxes show 0 / 0; its own years are the ones it keeps.
        """
        try:
            years = self.rows[array_index - 1].years_state()
            start = int(years["start"] or 0)
            end = int(years["end"] or 0)
        except (AttributeError, ValueError, IndexError, TypeError):
            return None
        return end - start if 0 <= start < end else None

    def joint_soil_depth(self, array_index):
        """The deepest soil depth [m] of the other plants calculated together with plant
        ``array_index``, or None when that plant is calculated alone.  The subsurface form
        only asks whether it is None (its note on the joint calculation): in a joint run each
        BHE system keeps the soil averaged down to its own depth, as in a calculation of that
        system alone, and between two BHE systems the layers down to the shallower of the two
        depths are used (``gui_adapter.plant_soil_depth``)."""
        # every active system is calculated (batch P1, decision 8)
        runnable = self._active_arrays()
        if len(runnable) < 2 or array_index not in [i for i, _p in runnable]:
            return None
        return max(
            gui_adapter.plant_soil_depth(p.array_states) for i, p in runnable if i != array_index
        )

    def set_plant_years(self, array_index, years):
        """Make the plant's timeline ``years`` long (the start stays); the forms follow."""
        col = self.rows[array_index - 1]
        try:
            start = max(0, int(col.years_state()["start"] or 0))
        except (ValueError, TypeError):
            start = 0
        if not col.inp_start.isEnabled():
            col.set_years_state(start, start + int(years))  # inactive plant: kept for later
            self._sync_settings_years(array_index)
            return
        if col.inp_start.text() != str(start):
            col.inp_start.setText(str(start))
        col.inp_end.setText(str(start + int(years)))
        self._sync_settings_years(array_index)

    def _sync_settings_years(self, array_index=None):
        """Timeline -> the duration saved in the plant's simulation and optimization forms."""
        panels = {
            1: getattr(self, "array1", None),
            2: getattr(self, "array2", None),
            3: getattr(self, "array3", None),
        }
        for index in (array_index,) if array_index else (1, 2, 3):
            panel = panels.get(index)
            years = self.plant_years(index)
            if panel is None or years is None:
                continue
            for key in ("simparams", "optimization"):
                state = panel.array_states.get(key)
                if state:
                    state["years"] = years

    def _array_years(self, array_index):
        """Start year and operating years of a plant from the timeline; years that are not
        whole numbers give the default period of a new plant (50 years from year 0)."""
        try:
            col = self.rows[array_index - 1]
            start = int(col.inp_start.text() or 0)
            end = int(col.inp_end.text() or 0)
            years = max(1, end - start)
        except (ValueError, IndexError):
            start, years = 0, _NEW_PLANT_YEARS
        return start, years

    def _plant_end_years(self):
        """Start and end year of every active plant. Start is not changed."""
        plants = []
        for index, panel in self._active_arrays():
            start, years = self._array_years(index)
            plants.append(
                {
                    "index": index,
                    "start": start,
                    "end": start + years,
                    "operate": years,
                    "panel": panel,
                }
            )
        return plants

    def _timeline_period(self, array_index, plants=None):
        plants = plants if plants is not None else self._plant_end_years()
        mine = next((p for p in plants if p["index"] == array_index), None)
        if mine is None:
            start, operate = self._array_years(array_index)
            return start, operate, operate
        latest_end = max(p["end"] for p in plants)
        total = max(mine["operate"], latest_end - mine["start"])
        return mine["start"], total, mine["operate"]

    def _choose_sim_or_opt(self, array_name):
        """Small chooser used when both Simulation and Optimierung are selected."""
        dlg = QDialog(self)
        dlg.setWindowTitle(self.tr("Calculation"))
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel(self.tr("%1: What would you like to run?").replace("%1", array_name)))
        row = QHBoxLayout()
        choice = {"v": None}
        b_sim = QPushButton(self.tr("Simulation"))
        b_opt = QPushButton(self.tr("Optimization"))
        b_sim.clicked.connect(lambda: (choice.update(v="sim"), dlg.accept()))
        b_opt.clicked.connect(lambda: (choice.update(v="opt"), dlg.accept()))
        row.addWidget(b_sim)
        row.addWidget(b_opt)
        lay.addLayout(row)
        dlg.exec()
        return choice["v"]

    def _timeline_plants(self):
        """Enabled timeline boxes as (name, start text, end text)."""
        names = (self._plant_label(1), self._plant_label(2), self._plant_label(3))
        plants = []
        for col, name in zip(self.rows, names):
            if col.inp_start.isEnabled():
                plants.append((name, col.inp_start.text(), col.inp_end.text()))
        return plants

    def _start_calculation(self):
        # the menu entry Calculation > Start calculation is never disabled: the same
        # rule as the Start button (it points to the Summary, nothing starts)
        if self._input_issues():
            self._show_blocking_problems()
            return
        message = TimelineValidator().message(self._timeline_plants())
        if message:
            QMessageBox.warning(
                self,
                self.tr("Simulation period"),
                self.tr("Please correct the years:\n\n%1").replace("%1", message),
            )
            return

        actives = self._active_arrays()
        if not actives:
            QMessageBox.information(
                self,
                self.tr("No active BHE system"),
                self.tr("Please mark at least one BHE system as Active."),
            )
            return

        plants = self._plant_end_years()
        # every active system takes part (batch P1, decision 8): optimized when Optimization
        # is ticked, else simulated with its inputs; several are calculated in one joint run
        if len(actives) > 1:
            self._run_multi(actives)
            return
        index, panel = actives[0]
        array_name = self._system_name(index)
        sim = panel.chk_sim.isChecked()
        opt = panel.chk_opt.isChecked()

        if sim and opt:
            choice = self._choose_sim_or_opt(self._plant_label(index))
            if choice is None:
                return
        else:
            choice = "opt" if opt else "sim"  # without a choice: simulated (decision 8)

        # BHEs closer than d_min (batch P1, ROB-06): asked once under "confirm", a set-up
        # note under "warn" and "confirm"
        ok, notes = self._confirm_close_bhes([(index, panel.array_states, choice)])
        if not ok:
            return
        if choice == "sim":
            self._run_simulation_for(index, panel, array_name, plants, extra_notes=notes)
        else:
            self._run_optimization_for(index, panel, array_name, extra_notes=notes)

    # ------------------------------------------------ notes and questions at the start
    def _note_name(self, index):
        """System ``index``'s name in a run note: its own name, else "BHE system n" (a
        ``UiText``: the note follows the language)."""
        return system_names.stored_name(self.project, index) or self._system_name(index)

    def _close_pair_lines(self, plants):
        """The lines on BHEs closer than the BHE distance d_min of the systems ``plants``
        (``[(index, states, role)]``, role "sim" / "opt": the positions the run keeps,
        ``input_rules.close_pairs``); for several systems also the BHEs of different
        systems (``input_rules.joint_findings``).  Overlapping BHEs are left out (the input
        check refuses them)."""
        one = (
            "%1: 1 pair of boreholes is closer than the BHE distance d_min (%2 m), %3 m apart."
        )
        many = (
            "%1: %4 pairs of boreholes are closer than the BHE distance d_min (%2 m), the "
            "closest %3 m apart."
        )
        lines = []
        for index, states, role in plants:
            d_min, pairs = input_rules.close_pairs(states, role)
            if not pairs:
                continue
            if len(pairs) == 1:
                text = as_ui_text(
                    self.tr(
                        "%1: 1 pair of boreholes is closer than the BHE distance d_min (%2 m), "
                        "%3 m apart."
                    ),
                    one,
                    "ProjectWindow",
                )
            else:
                text = as_ui_text(
                    self.tr(
                        "%1: %4 pairs of boreholes are closer than the BHE distance d_min "
                        "(%2 m), the closest %3 m apart."
                    ),
                    many,
                    "ProjectWindow",
                )
            lines.append(
                text.replace("%1", self._note_name(index))
                .replace("%2", f"{d_min:g}")
                .replace("%3", f"{min(p[2] for p in pairs):.2f}")
                .replace("%4", str(len(pairs)))
            )
        if len(plants) > 1:
            joint = [
                {"index": index, "states": states, "role": role}
                for index, states, role in plants
            ]
            names = [self._plant_label(index) for index, _states, _role in plants]
            for found in input_rules.joint_findings(joint, names=names):
                if found.kind == "close":
                    lines.append(found.text)
        return lines

    def _confirm_close_bhes(self, plants):
        """``(start, notes)`` for BHEs closer than the BHE distance d_min (batch P1,
        ROB-06; ``plants`` as for :meth:`_close_pair_lines`).  Policy
        :func:`input_rules.close_bhe_policy` (always "confirm" since batch P3): "confirm"
        asks once whether to calculate anyway (Cancel: ``start`` False); "warn" asks
        nothing; both give the lines as set-up notes of the run.  "block" is refused by
        the input check (summary, run set-up): nothing here.  Without such BHEs ``(True, [])``."""
        policy = input_rules.close_bhe_policy()
        if policy == "block":
            return True, []
        lines = self._close_pair_lines(plants)
        if not lines or policy != "confirm":
            return True, lines
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle(self.tr("BHE distance"))
        box.setText("\n".join(str(line) for line in lines) + "\n\n" + self.tr("Calculate anyway?"))
        box.setInformativeText(
            self.tr(
                "Boreholes closer than d_min influence each other more than planned. "
                "Settings: “BHEs closer than the BHE distance (d_min)” decides whether the "
                "calculation asks."
            )
        )
        btn_go = box.addButton(self.tr("Calculate"), QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = box.addButton(self.tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_cancel)
        box.setEscapeButton(btn_cancel)
        box.exec()
        start = box.clickedButton() is btn_go
        box.deleteLater()
        return start, (lines if start else [])

    @staticmethod
    def _add_setup_notes(cfg, notes, extra_notes):
        """Add ``extra_notes`` to the set-up notes ``notes`` of a simulation and to its
        ``cfg.metadata["notes"]`` (the builders return that list itself: the results'
        notes window lists them)."""
        extra = [note for note in extra_notes or [] if note]
        if not extra:
            return
        notes.extend(extra)
        meta = getattr(cfg, "metadata", None)
        if isinstance(meta, dict):
            stored = meta.get("notes")
            if stored is None:
                meta["notes"] = list(notes)
            elif stored is not notes:
                stored.extend(extra)

    def _optimization_page(self, *args, extra_notes=None, **kwargs):
        """The live optimization page (``OptimizationDialog``) with the set-up notes
        ``extra_notes`` shown at the start of its notes (batch P1: BHEs closer than
        d_min)."""
        if extra_notes:
            try:
                accepted = "extra_notes" in inspect.signature(OptimizationDialog).parameters
            except (TypeError, ValueError):
                accepted = False
            if accepted:
                kwargs["extra_notes"] = list(extra_notes)
            else:  # an OptimizationDialog without the keyword: the notes are left out
                _log.warning("the live optimization page takes no extra notes: %d left out",
                             len(extra_notes))
        return OptimizationDialog(*args, **kwargs)

    def _simulation_setup_failed(self, exc, kind, name, plants):
        """The set-up of a simulation failed (called in its ``except``): a run log records
        the failure (``kind``, ``name``, ``plants`` as for :func:`run_log_ui.start_log`)
        and a box says why; nothing else changes (a live optimization goes on)."""
        details = run_log_ui.current_traceback()
        log = run_log_ui.start_log(self, self.bridge, kind, name, plants=plants)
        run_log_ui.setup_failed(log, exc)
        # the plain message and "Please check" (batch P1, PE-01); the technical text under
        # "Show details"
        report = explain(exc, {"setup": True, "log": log.path if log else None})
        run_log_ui.show_failure(
            self,
            self.tr("Configuration error"),
            self.tr("The simulation could not be prepared."),
            log_path=log.path if log else None,
            details=details,
            report=report,
        )

    def _run_simulation_for(self, index, panel, array_name, plants=None, extra_notes=None):
        """Simulate system ``index`` alone; ``extra_notes``: set-up notes of the project
        window (batch P1: BHEs closer than d_min), after the builder's."""
        plants = plants if plants is not None else self._plant_end_years()
        start, years, operate = self._timeline_period(index, plants)
        plant_years = [
            {"index": p["index"], "start": p["start"], "end": p["end"], "operate": p["operate"]}
            for p in plants
        ]
        log_plants = [
            {
                "index": index,
                "name": array_name,
                "role": "sim",
                "start": start,
                "years": years,
                "operate": operate,
                "timeline": plant_years,
            }
        ]
        try:
            cfg, notes = gui_adapter.build_simulation_config_for_array(
                index,
                panel.array_states,
                years=years,
                start=start,
                operate_years=operate,
                plant_years=plant_years,
                name=array_name,
            )
        except Exception as exc:
            self._simulation_setup_failed(exc, "simulation", array_name, log_plants)
            return
        # one calculation at a time, as for a new optimization: a finished live page
        # closes, a running optimization is cancelled only after a question, and only
        # once the set-up is built (a set-up that fails leaves the optimization running)
        if not self._close_live_optimization(kind="simulation"):
            return
        self._add_setup_notes(cfg, notes, extra_notes)
        log = run_log_ui.start_log(self, self.bridge, "simulation", array_name, plants=log_plants)
        if log is not None:
            log.notes("Set-up notes", notes)

        try:  # the progress window; on an error the log still gets its end
            # the set-up notes are behind the results' Notes button, not listed here
            self._progress_dialog = QProgressDialog(
                self.tr("Simulation %1 (%2 years, %3 boreholes)…")
                .replace("%1", self._plant_label(index))  # the name it is shown with
                .replace("%2", str(years))
                .replace("%3", str(cfg.n_boreholes)),
                self.tr("Cancel"),
                0,
                100,
                self,
            )
            self._progress_dialog.setWindowTitle(self.tr("Calculation running"))
            self._progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
            self._progress_dialog.setMinimumWidth(480)
            self._progress_dialog.setAutoClose(False)
            self._progress_dialog.setAutoReset(False)
            self._progress_dialog.setValue(0)
            self._progress_dialog.canceled.connect(self._cancel_active_job)
            self._progress_dialog.show()
            self._centre_progress(self._progress_dialog)
        except Exception as exc:
            run_log_ui.setup_failed(log, exc, where="set-up (preparing the progress window)")
            raise

        self.update_recovery_copy()  # the recovery copy before the calculation
        job_id = self.bridge.submit_simulation(cfg, name=array_name, log=log)
        self._active_job_id = job_id
        self._job_context[job_id] = {
            "array_name": array_name,
            "cfg": cfg,
            "pilots": gui_adapter.pilot_mask(panel.array_states),
        }
        self._note_calc_started("simulation", job_id)

    def _multi_plants(self, runnable):
        """Plants of a joint run: role, timeline years and states of each (None: cancelled)."""
        plants = []
        for index, panel in runnable:
            name = self._system_name(index)  # the notes of the run carry it (UiText)
            sim, opt = panel.chk_sim.isChecked(), panel.chk_opt.isChecked()
            if sim and opt:
                choice = self._choose_sim_or_opt(self._plant_label(index))
                if choice is None:
                    return None
            else:
                choice = "opt" if opt else "sim"  # without a choice: simulated (decision 8)
            start, years = self._array_years(index)
            plants.append(
                {
                    "index": index,
                    "name": name,
                    "states": panel.array_states,
                    "start": start,
                    "operate": years,
                    "role": choice,
                }
            )
        return plants

    def _run_multi(self, runnable):
        """Several plants share the ground: one coupled simulation or optimization."""
        plants = self._multi_plants(runnable)
        if plants is None:
            return
        # BHEs closer than d_min: one question for the run (batch P1, ROB-06)
        ok, extra_notes = self._confirm_close_bhes(
            [(p["index"], p["states"], p["role"]) for p in plants]
        )
        if not ok:
            return
        names = ui_join(", ", [p["name"] for p in plants])
        if any(p["role"] == "opt" for p in plants):
            if not self._close_live_optimization():
                return
            first = next(p for p in plants if p["role"] == "opt")
            panel = {1: self.array1, 2: self.array2, 3: self.array3}[first["index"]]
            # the Results button opens when the run has a result (_cache_multi_result)
            self._open_live_optimization(
                self._optimization_page(
                    self.bridge,
                    first["index"],
                    panel.array_states,
                    names,
                    self,
                    plants=plants,
                    extra_notes=extra_notes,
                )
            )
            return
        # a joint simulation: as _run_simulation_for (one calculation at a time, asked
        # once the set-up is built)
        log_plants = [
            {k: p[k] for k in ("index", "name", "role", "start", "operate")} for p in plants
        ]
        try:
            cfg, notes = gui_adapter.build_multi_system_config(plants, name=names)
        except Exception as exc:
            self._simulation_setup_failed(exc, "multi_simulation", names, log_plants)
            return
        if not self._close_live_optimization(kind="simulation"):
            return
        self._add_setup_notes(cfg, notes, extra_notes)
        log = run_log_ui.start_log(self, self.bridge, "multi_simulation", names, plants=log_plants)
        if log is not None:
            log.notes("Set-up notes", notes)
        try:  # the progress window; on an error the log still gets its end
            # the set-up notes are behind the results' Notes button, not listed here
            self._progress_dialog = QProgressDialog(
                self.tr("Joint simulation of %1 (%2 years, %3 boreholes)…")
                .replace("%1", ", ".join(self._plant_label(p["index"]) for p in plants))
                .replace("%2", str(cfg.years))
                .replace("%3", str(cfg.n_boreholes)),
                self.tr("Cancel"),
                0,
                100,
                self,
            )
            self._progress_dialog.setWindowTitle(self.tr("Calculation running"))
            self._progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
            self._progress_dialog.setMinimumWidth(480)
            self._progress_dialog.setAutoClose(False)
            self._progress_dialog.setAutoReset(False)
            self._progress_dialog.setValue(0)
            self._progress_dialog.canceled.connect(self._cancel_active_job)
            self._progress_dialog.show()
            self._centre_progress(self._progress_dialog)
        except Exception as exc:
            run_log_ui.setup_failed(log, exc, where="set-up (preparing the progress window)")
            raise
        self.update_recovery_copy()  # the recovery copy before the calculation
        job_id = self.bridge.submit_simulation(cfg, name=names, log=log)
        self._active_job_id = job_id
        self._job_context[job_id] = {
            "multi": True,
            "array_name": names,
            "plants": [
                {
                    "index": s.index,
                    "name": s.name,
                    "pilots": gui_adapter.pilot_mask(p["states"]),
                }
                for s, p in zip(cfg.systems, plants)
            ],
        }
        self._note_calc_started("simulation", job_id)

    def _run_optimization_for(self, index, panel, array_name, extra_notes=None):
        """The live optimization of system ``index``; ``extra_notes``: set-up notes of the
        project window (batch P1: BHEs closer than d_min)."""
        if not self._close_live_optimization():
            return
        # the Results button opens when the run has a result (_cache_result)
        self._open_live_optimization(
            self._optimization_page(
                self.bridge, index, panel.array_states, array_name, self, extra_notes=extra_notes
            )
        )

    # ------------------------------------------------ "Re-optimize fully"
    def can_reoptimize(self, run):
        """``(ok, reason)``: whether "Re-optimize fully" (the results window) can optimize
        ``run`` again; ``reason`` says why not (the button's tooltip; "" when it can).

        Not for the stored run of a scenario shown without loading it, a run whose inputs
        are not known or changed since, while a calculation runs (the live optimization page
        included), not for a cancelled run, and not when the active systems are not the
        systems of the run (batch P1, decision 8: :meth:`_run_systems_refusal`).
        """
        run = run or {}
        if run is not self._last_result and run.get("source"):
            return False, self.tr(
                "Shown from a scenario: load it into the project to optimize it again."
            )
        reason = self._optimized_run_refusal(run) or self._run_systems_refusal(run)
        return (not reason), reason

    def _run_systems_refusal(self, run):
        """Why the systems of ``run`` cannot be calculated again as they are (batch P1,
        decision 8: every active system takes part in every calculation, an inactive one
        in none): a system of the run that is not active now, or an active system that is
        not part of the run; "" when they agree (or the run's systems are not known)."""
        entries = (run or {}).get("plants") or {}
        try:
            in_run = {int(i) for i in entries} if len(entries) > 1 else {int(run["array_index"])}
        except (KeyError, TypeError, ValueError):
            return ""
        active = {index for index, _panel in self._active_arrays()}
        gone = sorted(in_run - active)
        if gone:
            return self.tr("%1 is not active.").replace("%1", self._plant_label(gone[0]))
        added = sorted(active - in_run)
        if added:
            return self.tr(
                "%1 is active but not part of this run: start a new calculation."
            ).replace("%1", self._plant_label(added[0]))
        return ""

    def _optimized_run_refusal(self, run):
        """Why the optimization result of ``run`` cannot be used again ("Re-optimize
        fully", "Adopt into the project"); "" when it can: no optimization result, inputs
        not known or changed since the run, a calculation running (the live optimization
        page included), a cancelled run.  (A scenario shown without loading it: the
        callers' own text.)"""
        if not run_cache.has_opt(run):
            return self.tr("This run has no optimization result.")
        if not run.get("inputs_key"):
            return self.tr("The inputs of this run are not known.")
        if self.inputs_changed(run):
            return self.tr("The inputs changed since this run.")
        live = self._live_page
        if self.calculation_running() or (live is not None and live.is_running()):
            return self.tr("A calculation is running.")
        if self._run_cancelled(run):
            return self.tr("The run was cancelled.")
        return ""

    @staticmethod
    def _run_cancelled(run):
        """The optimization of ``run`` (a joint run: any of its plants) was cancelled."""
        opts = [run.get("opt")] + [e.get("opt") for e in (run.get("plants") or {}).values()]
        return any(
            bool((getattr(opt, "metadata", None) or {}).get("cancelled"))
            for opt in opts
            if opt is not None
        )

    def reoptimize(self, run):
        """"Re-optimize fully" (the results window): optimize ``run`` again, starting from
        its result.

        Each optimized BHE system starts from the positions of its result, with its length
        (after the length correction) as the start length and as the reference depth of the
        soil values, for this run only (:func:`gui_adapter.rerun_spec`); the subsurface form
        is not changed.  One BHE system opens its live optimization page with ``rerun``; a
        joint run opens the live page of the joint run with the plants of the run in their
        roles (optimized or simulated), each optimized one with its ``"rerun"``.  The new
        result replaces the results shown, as every run does.  False when it does not start
        (:meth:`can_reoptimize`, a system of the run is gone, its result cannot be read).
        """
        run = run or {}
        if not self.can_reoptimize(run)[0]:
            return False
        panels = {1: self.array1, 2: self.array2, 3: self.array3}
        source = run.get("finished_utc")
        entries = run.get("plants") or {}
        try:
            if len(entries) > 1:
                plants = []
                for index in sorted(entries):
                    opt = entries[index].get("opt")
                    start, years = self._array_years(index)
                    plant = {
                        "index": index,
                        "name": self._system_name(index),
                        "states": panels[index].array_states,
                        "start": start,
                        "operate": years,
                        "role": "opt" if opt is not None else "sim",
                    }
                    if opt is not None:
                        plant["rerun"] = gui_adapter.rerun_spec(opt, source=source)
                    plants.append(plant)
                first = next(p for p in plants if p["role"] == "opt")
                names = ui_join(", ", [p["name"] for p in plants])
                args = (first["index"], first["states"], names)
                options = {"plants": plants}
            else:
                index = int(run.get("array_index"))
                rerun = gui_adapter.rerun_spec(run["opt"], source=source)
                args = (index, panels[index].array_states, self._system_name(index))
                options = {"rerun": rerun}
        except Exception as exc:
            _log.exception("the run could not be prepared for a new optimization")
            run_log_ui.show_failure(
                self,
                self.tr("Configuration error"),
                self.tr("The optimization could not be prepared."),
                details=run_log_ui.current_traceback(),
                warning=True,
                report=explain(exc, {"setup": True}),
            )
            return False
        if not self._close_live_optimization():
            return False
        # the Results button opens when the run has a result (_cache_result); the run's
        # systems are the active ones (can_reoptimize, batch P1 decision 8)
        self._open_live_optimization(self._optimization_page(self.bridge, *args, self, **options))
        return True

    # ------------------------------------------------ "Adopt into the project" (V-04)
    def can_adopt(self, run):
        """``(ok, reason)``: whether "Adopt into the project" (the results window) can give
        the systems of ``run`` the lengths and positions of its optimization result
        (batch P1, V-04); ``reason`` says why not (the button's tooltip; "" when it can).
        The refusals of "Re-optimize fully": a scenario shown without loading it, no
        optimization result, inputs not known or changed since the run, a calculation
        running, a cancelled run; also while the System configuration of such a system
        is open."""
        run = run or {}
        if run is not self._last_result and run.get("source"):
            return False, self.tr(
                "Shown from a scenario: load it into the project to adopt its design."
            )
        reason = self._optimized_run_refusal(run)
        if reason:
            return False, reason
        for index, _opt in self._adopted_plants(run):
            panel = self._panel(index)
            if panel is None or not panel.chk_aktiv.isChecked():
                return False, self.tr("%1 is not active.").replace(
                    "%1", self._plant_label(index)
                )
            page = self._dashboards.get(index)
            form = getattr(page, "config_dialog", None)
            if form is not None and form in self._open:
                return False, self.tr(
                    "The System configuration of %1 is open: close it first."
                ).replace("%1", self._plant_label(index))
        return True, ""

    @staticmethod
    def _adopted_plants(run):
        """``[(index, optimization result)]`` of the optimized systems of ``run`` (a joint
        run: each optimized plant; else its one system)."""
        run = run or {}
        entries = run.get("plants") or {}
        if len(entries) > 1:
            return [
                (int(index), entries[index]["opt"])
                for index in sorted(entries)
                if entries[index].get("opt") is not None
            ]
        if run.get("opt") is None or run.get("array_index") is None:
            return []
        return [(int(run["array_index"]), run["opt"])]

    @staticmethod
    def _length_text(value):
        """A length as the results show it: "71", "70.7", "61.12" (2 decimals at most)."""
        return f"{round(float(value), 2):g}"

    def _adopted_design(self, index, opt, run=None):
        """What adopting ``opt`` gives system ``index``: ``{"depth", "table_data" (None for
        a length optimization: the table stays), "count", "old_depth", "design"}``.

        ``depth``: the result's length after the length correction, rounded as the results
        show it.  A system design: the BHE table of the result, the pilot BHEs first with
        their names, coordinates and the pilot mark as in the table, then "BHE-k" for the
        others (names the pilots use are skipped), latitude / longitude with 9 decimals
        (:func:`gui_adapter.result_lonlat`, :func:`gui_adapter.pilot_flags`)."""
        panel = self._panel(index)
        states = panel.array_states
        config = states.get("config") or {}
        depth = self._length_text(opt.optimal_length)
        old = gui_adapter.configured_depth(states)
        # the goal the run had (its inputs; not known: the system's as it is now)
        role_states = run_cache.plant_states(run, index) or states
        design = not gui_adapter.is_length_goal(role_states.get("optimization"))
        out = {
            "depth": depth,
            "old_depth": None if old is None else self._length_text(old),
            "table_data": None,
            "count": None,
            "design": design,
        }
        lonlat = np.asarray(gui_adapter.result_lonlat(opt), dtype=float).reshape(-1, 2)
        out["count"] = len(lonlat)
        if not design:
            return out
        flags = gui_adapter.pilot_flags(len(lonlat), opt=opt, array_states=states)
        pilot_rows = [
            list(row) for row in config.get("table_data") or [] if gui_adapter.is_pilot_row(row)
        ]
        n_pilots = sum(1 for flag in flags if flag)
        used = {str(row[0]) for row in pilot_rows[:n_pilots]}
        rows, number = [], 0
        for position, ((lon, lat), pilot) in enumerate(zip(lonlat, flags)):
            if pilot and position < len(pilot_rows):
                rows.append(pilot_rows[position])  # its name, position and mark as stored
                continue
            if pilot:  # not expected (the inputs are the run's): the result's position
                rows.append([f"Pilot-{position + 1}", f"{lat:.9f}", f"{lon:.9f}",
                             gui_adapter.PILOT_FLAG])
                continue
            number += 1
            while f"BHE-{number}" in used:
                number += 1
            used.add(f"BHE-{number}")
            rows.append([f"BHE-{number}", f"{lat:.9f}", f"{lon:.9f}"])
        out["table_data"] = rows
        return out

    def _ask_adopt(self, lines):
        """The question of :meth:`adopt`: ``(adopt, scenario_first)``."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.tr("Adopt into the project"))
        box.setText(self.tr("Adopt the optimized design into the project?"))
        box.setInformativeText(
            "\n".join(lines)
            + "\n\n"
            + self.tr("Nothing is written to the project file until you save the project.")
        )
        check = QCheckBox(
            self.tr(
                "Save the current inputs and these results as a scenario first (to undo: "
                "load this scenario)"
            )
        )
        check.setChecked(True)
        box.setCheckBox(check)
        btn_adopt = box.addButton(self.tr("Adopt"), QMessageBox.ButtonRole.AcceptRole)
        btn_cancel = box.addButton(self.tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_adopt)
        box.setEscapeButton(btn_cancel)
        box.exec()
        adopt = box.clickedButton() is btn_adopt
        scenario = check.isChecked()
        box.deleteLater()
        return adopt, scenario

    def adopt(self, run):
        """"Adopt into the project" (the results window; batch P1, V-04): each optimized
        system of ``run`` gets its result as its inputs.

        A question lists per system what changes ("BHE system 1: 25 borehole positions of
        the result, borehole length 100 m → 120 m; the calculation choice becomes
        Simulation.") with the check box "Save the current inputs and these results as a
        scenario first" (ticked): the scenario "Before adopting <date>" keeps the inputs
        and the run (as "Save results as scenario" does), so loading it undoes the
        adoption.  Then each system: the borehole depth = the result's length (after the
        length correction, rounded as the results show it); a system design also gets the
        result's BHE table (:meth:`_adopted_design`; a stored initial layout is outdated
        then); Simulation ticked, Optimization not.  The map, the action buttons, an open
        system page follow.  Nothing is written to the file until the project is saved.
        False when nothing was adopted (:meth:`can_adopt`, Cancel, a result that cannot be
        read)."""
        run = run or {}
        if not self.can_adopt(run)[0]:
            return False
        try:
            designs = [
                (index, self._adopted_design(index, opt, run))
                for index, opt in self._adopted_plants(run)
            ]
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a damaged result
            _log.exception("the optimized design could not be read")
            run_log_ui.show_failure(
                self,
                self.tr("Adopt into the project"),
                self.tr("The optimized design could not be read."),
                details=run_log_ui.current_traceback(),
                warning=True,
                report=explain(exc),
            )
            return False
        if not designs:
            return False
        lines = []
        for index, design in designs:
            old = design["old_depth"] or "–"
            if design["design"]:
                line = (
                    self.tr(
                        "%1: %2 borehole positions of the result, borehole length %3 m → %4 m; "
                        "the calculation choice becomes Simulation."
                    )
                    .replace("%2", str(design["count"]))
                )
                config = self._panel(index).array_states.get("config") or {}
                if config.get("start_layout"):
                    line += " " + self.tr("The stored initial layout becomes outdated.")
            else:
                line = self.tr(
                    "%1: borehole length %3 m → %4 m; the calculation choice becomes Simulation."
                )
            lines.append(
                "• "
                + line.replace("%1", self._plant_label(index))
                .replace("%3", old)
                .replace("%4", design["depth"])
            )
        adopt, scenario_first = self._ask_adopt(lines)
        if not adopt:
            return False
        if scenario_first and not self._save_before_adopting(run):
            return False
        for index, design in designs:
            panel = self._panel(index)
            config = dict(panel.array_states.get("config") or {})
            config["depth"] = design["depth"]
            if design["table_data"] is not None:
                config["table_data"] = design["table_data"]
            panel.array_states["config"] = config
            # Simulation ticked (it unticks Optimization), the choice stored
            panel.chk_opt.setChecked(False)
            panel.chk_sim.setChecked(True)
            panel._persist_options()  # pylint: disable=protected-access
            page = self._dashboards.get(index)
            if page is not None:
                page.refresh()
        self.load_map()
        self._sync_action_buttons()
        names = ", ".join(self._plant_label(index) for index, _design in designs)
        refresh_project_status(
            self,
            self.tr("Adopted into %1 – Save project (Ctrl+S) writes the file.").replace(
                "%1", names
            ),
            msecs=8000,
        )
        return True

    def _save_before_adopting(self, run):
        """The scenario "Before adopting <date>" with the current inputs and ``run`` (as
        ``SaveResultsDialog._store``); False after a message when it could not be stored."""
        project = self._collect_project()
        try:
            record = run_cache.encode_run(run)
            summary = run_cache.summary(run)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # the encoders raise many kinds
            _log.exception("the results of the run could not be stored")
            run_log_ui.show_failure(
                self,
                self.tr("Scenarios"),
                self.tr("The results could not be saved."),
                details=run_log_ui.current_traceback(),
                warning=True,
                report=explain(exc),
            )
            return False
        inputs = run.get("inputs")
        # the inputs the run was calculated with (the current ones: can_adopt)
        snapshot = {"meta": project.get("meta", {}), **inputs} if inputs else None
        name = self.tr("Before adopting %1").replace(
            "%1", datetime.now().strftime("%Y-%m-%d %H:%M")
        )
        project_mod.save_version(project, name=name, summary=summary, run=record, snapshot=snapshot)
        self._refresh_scenario_views()
        return True

    def _cancel_active_job(self):
        """Cancel the running simulation (the progress window's Cancel): it stops at its
        next check, within about a second, and shows no result."""
        if self._active_job_id:
            self.bridge.cancel(self._active_job_id)
            refresh_project_status(self, self.tr("Cancelling the simulation…"), msecs=30000)

    def _optimization_arrays(self):
        """Arrays with Aktiv + Optimierung checked."""
        panels = [(1, self.array1), (2, self.array2), (3, self.array3)]
        return [(i, p) for i, p in panels if p.chk_aktiv.isChecked() and p.chk_opt.isChecked()]

    def _open_optimization(self):
        candidates = self._optimization_arrays()
        if not candidates:
            # Fall back to any active array so the button is always usable.
            candidates = [
                (i, p)
                for i, p in [(1, self.array1), (2, self.array2), (3, self.array3)]
                if p.chk_aktiv.isChecked()
            ]
        if not candidates:
            QMessageBox.information(
                self,
                self.tr("No active BHE system"),
                self.tr(
                    "Please select at least one active BHE system "
                    "(ideally with Optimization enabled)."
                ),
            )
            return

        index, panel = candidates[0]
        array_name = self._system_name(index)
        self._run_optimization_for(index, panel, array_name)

    def open_library(self):
        """Open the shared library of materials, grouts, fluids and pipe types."""
        LibraryDialog(self).exec()

    def _open_settings(self):
        self.settings_dialog = SettingsDialog(self)
        self.settings_dialog.settings_saved.connect(self._on_settings_saved)
        self.settings_dialog.setModal(True)
        self.settings_dialog.show()

    def _on_settings_saved(self, _values):
        # Project location may have changed -> re-render the map at the new anchor.
        if hasattr(self, "load_map"):
            self.load_map()

    # def _open_runs(self):
    #     self.runs_dialog = RunsDialog(self.bridge, self)
    #     self.runs_dialog.show()

    def _load_arrays_from_project(self, replace=False):
        arrays = self.project.get("arrays", {}) or {}
        # the active systems stored without Simulation / Optimization, simulated from now
        # on (batch P1, decision 8): named in the status bar (_note_simulated_now)
        self._simulated_now = []
        for key, panel in (("1", self.array1), ("2", self.array2), ("3", self.array3)):
            data = arrays.get(key)
            if replace:
                panel.array_states.clear()  # drop stale keys when loading a version
            if data:
                panel.array_states.update(data)
            if panel.load_options():  # sync Aktiv/Simulation/... checkboxes
                self._simulated_now.append(int(key))
            panel.refresh_name()  # the project's name of the system
        for number, column in enumerate(self.rows, start=1):
            column.lbl.setText(self._plant_caption(number))
        self._sync_settings_years()
        self._sync_shared_subsurface()
        for page in self._dashboards.values():
            page.refresh()
        if self.map_view is not None:
            self.load_map()
        # all plants restored: the button state of a half-loaded project is stale
        self._sync_action_buttons()

    def _note_simulated_now(self):
        """One status message on the active systems that the project just loaded stored
        with neither Simulation nor Optimization ticked: Active means "part of every
        calculation" now, so they are simulated (batch P1, decision 8; ``load_options``
        ticked Simulation).  False when there were none (nothing shown)."""
        indices = list(getattr(self, "_simulated_now", None) or [])
        self._simulated_now = []
        if not indices:
            return False
        names = ", ".join(self._plant_label(index) for index in indices)
        if len(indices) == 1:
            text = self.tr(
                "%1 is active and is now simulated in every calculation of the project "
                "(Simulation ticked)."
            )
        else:
            text = self.tr(
                "%1 are active and are now simulated in every calculation of the project "
                "(Simulation ticked)."
            )
        refresh_project_status(self, text.replace("%1", names), msecs=12000)
        return True

    # --- shared subsurface ------------------------------------------------------
    def _plant_panels(self):
        return [(1, self.array1), (2, self.array2), (3, self.array3)]

    def _sync_shared_subsurface(self):
        """Give every plant the project's shared subsurface (after loading a project).

        Projects saved before the subsurface was shared keep it per plant: if the
        plants differ, the user chooses once which plant's subsurface applies.
        """
        if not project_mod.shared_subsurface(self.project):
            # active plants first: their data is the one in use
            active = [str(i) for i, p in self._plant_panels() if p.chk_aktiv.isChecked()]
            order = active + [str(i) for i, _p in self._plant_panels() if str(i) not in active]
            arrays = {str(i): p.array_states for i, p in self._plant_panels()}
            # compared with the λ / cᵥ the library gives blank layer values: a plant saved
            # through the form (values stored) and the same plant without them agree
            compared = {}
            for k, states in arrays.items():
                sub = (states or {}).get("subsurface")
                if isinstance(sub, dict) and sub.get("layers"):
                    sub = {**sub, "layers": gui_adapter.fill_layer_values(sub["layers"])[0]}
                compared[k] = {**(states or {}), "subsurface": sub}
            candidates = project_mod.subsurface_candidates(compared, order)
            if not candidates:
                return
            key = candidates[0][0]
            if len(candidates) > 1:
                key = self._ask_subsurface_source(candidates, set(active))
            # the chosen plant's own data (blank values are filled at the next save)
            shared, _own = project_mod.split_subsurface(arrays[key].get("subsurface"))
            with_data = sum(1 for k in arrays if project_mod.subsurface_candidates({k: arrays[k]}))
            # identical data in several plants: no single plant it was edited in
            source = int(key) if len(candidates) > 1 or with_data == 1 else None
            project_mod.set_shared_subsurface(self.project, shared, source)
        self._apply_shared_subsurface()

    def _subsurface_summary(self, shared):
        layers = shared.get("layers") or []
        depth = str(layers[-1][0]) if layers and layers[-1] else "–"
        gw = self.tr("groundwater on") if shared.get("gw_enabled") else self.tr("groundwater off")
        return (
            self.tr("%1 layers to %2 m, T0 %3 °C, qGEO %4 W/m², %5")
            .replace("%1", str(len(layers)))
            .replace("%2", depth)
            .replace("%3", str(shared.get("t0") or "–"))
            .replace("%4", str(shared.get("qgeo") or "–"))
            .replace("%5", gw)
        )

    def _ask_subsurface_source(self, candidates, active):
        """Ask which plant's subsurface becomes the shared one; returns its key.

        There is no cancel: Esc and the window's close button do not answer, as
        the choice replaces the other plants' data.  The default is the first
        active plant.
        """
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle(self.tr("Shared subsurface"))
        box.setText(
            self.tr(
                "The BHE systems of this project have different subsurface data. The "
                "subsurface now applies to all BHE systems; each BHE system keeps its own "
                "reference depth.\n\nWhich BHE system's subsurface should be used?"
            )
        )
        lines = []
        buttons = {}
        for key, shared in candidates:
            name = self._plant_label(key)
            if key not in active:
                name = self.tr("%1 (inactive)").replace("%1", name)
            lines.append(f"{name}: {self._subsurface_summary(shared)}")
            buttons[box.addButton(name, QMessageBox.ButtonRole.AcceptRole)] = key
        box.setInformativeText(
            "\n".join(lines)
            + "\n\n"
            + self.tr("The subsurface data of the other BHE systems will be replaced.")
        )
        box.setDefaultButton(next(iter(buttons)))
        for _attempt in range(20):  # only a plant button closes the question
            box.exec()
            if box.clickedButton() in buttons:
                return buttons[box.clickedButton()]
        return candidates[0][0]

    def _apply_shared_subsurface(self, own_states=None):
        """Set each plant's subsurface to the shared one plus its own reference depth."""
        shared = project_mod.shared_subsurface(self.project)
        if not shared:
            return
        for index, panel in self._plant_panels():
            own = (own_states or {}).get(index, panel.array_states.get("subsurface"))
            panel.array_states["subsurface"] = project_mod.plant_subsurface(shared, own)

    def share_subsurface(self, state, plant):
        """Save the subsurface entered in plant ``plant`` for all plants."""
        was_empty = {i: not p.array_states.get("subsurface") for i, p in self._plant_panels()}
        project_mod.set_shared_subsurface(self.project, state, plant)
        self._apply_shared_subsurface({plant: state})
        for page in self._dashboards.values():
            # another plant's unsaved form (e.g. its own reference depth) stays marked,
            # unless that plant had no subsurface at all before
            if page.array_index == plant or was_empty.get(page.array_index):
                page.clear_unsaved("subsurface")
            page.refresh()

    def share_groundwater(self, changes, plant):
        """Save the groundwater switch / flow direction / flow velocity changed in plant
        ``plant``'s configuration (``gw_enabled``, ``adv_direction_deg``, ``adv_velocity``:
        sensor locations, start layout) for all plants.

        The other subsurface values and every unsaved mark stay as they are; without a
        saved subsurface nothing is written (it would be a subsurface without layers).
        """
        shared = project_mod.shared_subsurface(self.project)
        if not shared:
            return
        project_mod.set_shared_subsurface(self.project, {**shared, **changes}, plant)
        self._apply_shared_subsurface()
        for page in self._dashboards.values():
            page.refresh()

    def share_hull(self, data, plant):
        """Copy the hull switch and limit saved in plant ``plant``'s optimization parameters
        (``gui_adapter.HULL_KEYS``) into every other plant's that has optimization parameters
        (batch P4: one setting for all BHE systems)."""
        values = {k: data[k] for k in gui_adapter.HULL_KEYS if k in data}
        for index, panel in ((1, self.array1), (2, self.array2), (3, self.array3)):
            opt = panel.array_states.get("optimization")
            if index == plant or not isinstance(opt, dict):
                continue
            new = {k: v for k, v in opt.items() if k not in gui_adapter.HULL_KEYS}
            new.update(values)
            if new != opt:
                panel.array_states["optimization"] = new

    def subsurface_source(self):
        """Number of the plant the shared subsurface was last saved in (None if unknown)."""
        return project_mod.subsurface_source(self.project)

    def start_layout_neighbours(self, plant):
        """The fixed BHEs a start layout of plant ``plant`` keeps off, as
        ``[{"lat", "lon", "d_min"}]`` (``gui_adapter.start_layout_neighbours``): the table
        rows of the other active plants, which all join a joint run (batch P1, decision 8),
        with fixed positions (simulated, or Optimization with the length goal), each with
        its plant's min. distance."""
        plants = [
            {
                "index": index,
                "states": panel.array_states,
                # both ticked (an older plant): the run asks; its BHEs count as fixed here
                "role": "sim" if panel.chk_sim.isChecked() else panel.run_mode(),
            }
            for index, panel in self._active_arrays()
        ]
        return gui_adapter.start_layout_neighbours(plants, plant)

    def _open_scenarios(self):
        self.open_page(ScenariosDialog(self, self))

    def _apply_loaded_version(self, version=None):
        """Show the scenario that was just loaded into this project
        (``project_mod.apply_version``): its inputs and timeline, and the run it keeps
        as the shown run (map, Results, report).

        A version without a stored run leaves no run shown.  Returns False when its
        stored run could not be read (then only its inputs were loaded).
        """
        meta = self.project.get("meta") or {}
        if meta.get("lat") is not None and meta.get("lon") is not None:
            settings.save({"project_lat": meta["lat"], "project_lon": meta["lon"]})
        if ((version or {}).get("snapshot") or {}).get("timeline"):
            self._apply_timeline()
        run, readable = self._version_run(version)
        # before the plants are loaded: they draw the map with the shown run's layout
        if run is not None:
            self._last_result = run
        else:
            self._clear_results()
        self._load_arrays_from_project(replace=True)
        if run is not None:
            # the version's inputs are the run's (as the plants hold them now)
            run_cache.set_inputs(run, self.run_inputs())
            run["source"] = {
                "version_id": version.get("id"),
                "name": version.get("name"),
                "created_utc": version.get("created_utc"),
            }
            self._unlock_results()
        name = meta.get("name") or self.tr("Project")
        if hasattr(self, "_name_lbl"):
            self._name_lbl.setText(name)
        self.setWindowTitle(f"OptiGeoS - {name}")
        if not self._note_simulated_now():  # batch P1, decision 8
            refresh_project_status(self)
        return readable

    def _version_run(self, version):
        """``(run, readable)``: the run ``version`` keeps as a results cache (None: none, or
        it could not be read).  A run of this session is used as it is, so the
        simulation of its final layout still lands in it."""
        record = (version or {}).get("run")
        if not record:
            return None, True
        run_id = record.get("run_id")
        for candidate in ((self._final_sim or {}).get("run"), self._last_result):
            if run_id and candidate is not None and candidate.get("run_id") == run_id:
                return candidate, True
        try:
            return run_cache.decode_run(record), True
        except Exception:
            _log.exception(
                "the results of scenario %s could not be read", version.get("id")
            )
            return None, False

    def _refresh_scenario_views(self, source=None):
        """Reload every open scenario list from this project."""
        for dialog in self._open_pages(ScenariosDialog):
            if dialog is not source:
                dialog.project = self.project
                dialog.refresh()
        for results in self._open_pages(ResultsDialog):
            if results is not source:
                results._populate_versions()
                if getattr(results, "ax", None) is not None:
                    results.redraw()

    def save_run_as_version(self, widget, run):
        """Save ``run`` with the inputs it was calculated with as a new scenario.

        Asks for the name (``widget``: the window that asks).  Returns the new
        version, or None when nothing was saved.
        """
        from PySide6.QtWidgets import QInputDialog

        if not run_cache.has_results(run):
            return None
        self._collect_project()
        number = int(self.project.get("_version_counter", 0)) + 1
        default = self.tr("Scenario %1").replace("%1", str(number))
        name, ok = QInputDialog.getText(
            widget, self.tr("New scenario"), self.tr("Name:"), text=default
        )
        if not ok:
            return None
        chosen = name.strip() or default
        try:
            record = run_cache.encode_run(run)
        except Exception as exc:
            _log.exception("the results of the run could not be stored")
            run_log_ui.show_failure(
                widget,
                self.tr("Scenarios"),
                self.tr("The results could not be saved."),
                details=run_log_ui.current_traceback(),
                warning=True,
                report=explain(exc),
            )
            return None
        inputs = run.get("inputs")
        # the inputs the run was calculated with (not known: the current ones)
        snapshot = {"meta": self.project.get("meta", {}), **inputs} if inputs else None
        version = project_mod.save_version(
            self.project,
            name=chosen,
            summary=run_cache.summary(run),
            run=record,
            snapshot=snapshot,
        )
        text = self.tr(
            "%1 was saved with the inputs and results of the calculation shown."
        ).replace("%1", chosen)
        pending = self.final_layout_pending_note(run, chosen)
        if pending:
            text += "\n\n" + pending
        self._refresh_scenario_views(widget)
        QMessageBox.information(widget, self.tr("Scenario saved"), text)
        return version

    def final_layout_pending_note(self, run, name):
        """The note for a version ``name`` saved with ``run`` while the final layout
        of that run is still being simulated (None otherwise)."""
        if run is None or (self._final_sim or {}).get("run") is not run:
            return None
        return self.tr(
            "The final layout is still being simulated. “%1” gets its fluid temperatures "
            "when that is done; save the project after that."
        ).replace("%1", name)

    def save_current_state_as_version(self, name):
        """Save the current inputs as a new scenario (``name``).

        The shown run goes with them only when it was calculated with exactly
        these inputs.  Returns ``(version, with_run, had_run)``; ``had_run``: a run
        is shown.
        """
        project = self._collect_project()
        run = self._last_result
        had_run = run_cache.has_results(run)
        try:
            key = run_cache.inputs_key(project)
            with_run = had_run and run_cache.same_inputs(run, key, project)
        except Exception:  # not known: the version is saved without the run
            _log.exception("the inputs could not be compared with those of the run shown")
            with_run = False
        record = None
        if with_run:
            try:
                record = run_cache.encode_run(run)
            except Exception:
                _log.exception("the results of the run shown could not be stored")
                with_run = False
        version = project_mod.save_version(
            self.project,
            name=name,
            summary=run_cache.summary(run) if with_run else None,
            run=record,
        )
        return version, with_run, had_run

    def _collect_project(self):
        self._sync_settings_years()  # a timeline edit may not be finished yet
        self.project["arrays"] = {
            "1": self.array1.array_states,
            "2": self.array2.array_states,
            "3": self.array3.array_states,
        }
        self.project["timeline"] = {
            str(number): column.years_state() for number, column in enumerate(self.rows, start=1)
        }
        return self.project

    def _apply_timeline(self):
        """Show the project's timeline years (defaults for older projects)."""
        years = project_mod.timeline(self.project)
        for number, column in enumerate(self.rows, start=1):
            column.set_years_state(*years[str(number)])

    def _reset_project_state(self):
        """Forget what belongs to the project shown so far (another one replaces it, or
        the window closes).

        Runs still queued or running are cancelled and their results not cached;
        the simulation of the cached optimization's final layout stops (the result
        says so at once, the job's late report is dropped) and its status bar text
        goes; the pages of the previous project close (forms, live optimization,
        results, report, scenarios: shown or not); the results cache is
        empty again and Results / Report are not ready.  The caller loads the new
        project (the map is drawn again then).
        """
        for job in self.bridge.jobs():
            if not job.background:
                # also a finished run whose result is still on its way to _cache_result
                self._stale_jobs.add(job.id)
            if job.status in (RunStatus.PENDING, RunStatus.RUNNING):
                self.bridge.cancel(job.id)
        bg, self._final_sim = self._final_sim, None
        if bg is not None:
            try:  # the dropped result is shown nowhere any more; it says what happened
                attach_final_simulation(
                    bg["opt"], None, SIM_CANCELLED, final_simulation_note(SIM_CANCELLED)
                )
            except Exception:
                _log.exception("the cancelled final simulation could not be noted")
        self._show_final_sim_status(False)
        self._active_job_id = None
        self._job_context.clear()
        self._close_progress()
        for page in list(self._open):
            # closes the page (a form without its question: the user confirmed already);
            # a live optimization cancels its run as well
            leave = getattr(page, "leave_without_asking", None)
            if callable(leave):
                leave()
            else:
                page.reject()
        self._run_inputs.clear()
        self._latest_calc = None  # no calculation of the new project yet
        self._clear_results()

    # ------------------------------------------------ questions before a loss
    def _fingerprint(self):
        """A short digest of the project as it would be saved now (None when it cannot be
        read: then it never counts as changed)."""
        try:
            text = json.dumps(self._collect_project(), sort_keys=True, default=str)
        except (TypeError, ValueError, RecursionError):
            _log.exception("the project could not be read for its fingerprint")
            return None
        return hashlib.sha1(text.encode("utf-8"), usedforsecurity=False).hexdigest()

    def mark_project_saved(self):
        """The project as it is now is the one in its file (loaded or saved; a new project
        counts as changed until it has a file): :meth:`project_changed` compares with it.
        Its recovery copy is deleted (nothing to recover, batch P2)."""
        self._restored = False
        self._saved_fingerprint = self._fingerprint()
        self._recovery.discard()
        self._sync_unsaved()

    def project_changed(self):
        """The project has changes its file does not hold (forms saved into the project,
        scenarios, photos, report details, colours, the timeline, ...), or it was never
        saved to a file (a new project, batch P1, PE-13), or it was restored from a
        recovery copy and not saved since (batch P2)."""
        if not self.project_path or self._restored:
            return True
        current = self._fingerprint()
        return None not in (current, self._saved_fingerprint) and current != self._saved_fingerprint

    def update_recovery_copy(self):
        """Write the recovery copy while the project has changes its file does not hold
        (:meth:`project_changed`; a project never saved always), else delete it (batch P2,
        decision 15).  Every 5 minutes and before each calculation; a failure is logged
        and never interrupts the user (:mod:`gui.core.recovery`)."""
        try:
            if self.project_changed():
                self._recovery.write(self._collect_project(), self.project_path)
            else:
                self._recovery.discard()
        except Exception:  # pylint: disable=broad-exception-caught  # never interrupts the user
            _log.warning("the recovery copy could not be updated", exc_info=True)

    def take_recovery(self, recovered):
        """This project was restored from the recovery copy ``recovered``
        (``AppShell.restore_copy``): it counts as changed until it is saved, and keeps
        writing to that copy (its lock stays held), so a second crash loses nothing."""
        self._recovery.discard()  # its own copy, not written yet
        self._recovery = recovered
        self._restored = True
        self._sync_unsaved()
        refresh_project_status(
            self,
            self.tr("Unsaved changes restored from the recovery copy. Save the project to keep them."),
            msecs=10000,
        )

    def results_unsaved(self):
        """The shown run (the results of the last calculation) is kept in no scenario: it
        is lost when the project closes (the project file keeps no run of its own)."""
        run = self._last_result
        if not run_cache.has_results(run):
            return False
        run_id = run.get("run_id")
        versions = project_mod.list_versions(self.project)
        return not any((v.get("run") or {}).get("run_id") == run_id for v in versions)

    def _running_calculation(self):
        """The calculation closing the project would cancel: ``"optimization"`` while the
        live optimization runs, ``"simulation"`` while a simulation is queued or running,
        ``"final_simulation"`` while an optimized layout is simulated; None otherwise."""
        live = self._live_page
        if live is not None and live.is_running():
            return "optimization"
        if self.calculation_running():
            return "simulation"
        if self._final_sim is not None:
            return "final_simulation"
        return None

    def _project_name(self):
        meta = self.project.get("meta", {}) or {}
        return meta.get("name") or self.tr("Project")

    def confirm_close(self, action):
        """Ask before the project closes for ``action`` ("close_app", "close_project",
        "open_project"); True when it may close.

        In this order: (1) the page shown is a form with changes: its own question
        (Save / Discard / Cancel); (2) the project has changes its file does not hold, or
        the results of the last calculation are kept in no scenario: Save project / Don't
        save / Cancel (Save writes the file, Save As for a project without one); (3) a
        calculation is running: Stop calculation / Keep running.  Each answer only allows
        the close; what closing does (cancelling the runs, closing the pages) happens
        after all of them said yes.  True at once once the close was confirmed
        (``_closing_confirmed``: the app window's own close, scripts); False while a
        question of this window is open (a second click on the window's X)."""
        if self._closing_confirmed:
            return True
        if self._confirming:
            return False
        self._confirming = True
        try:
            page = self.pages.currentWidget()
            confirm_leave = getattr(page, "confirm_leave", None)
            form_dirty = getattr(page, "form_dirty", None)
            if callable(confirm_leave) and callable(form_dirty) and form_dirty():
                if not confirm_leave():
                    return False
            changed, unsaved = self.project_changed(), self.results_unsaved()
            if changed or unsaved:
                options = {"changed": changed, "results_unsaved": unsaved, "action": action}
                if not self.project_path:
                    # a new project: "not saved to a file yet"; Save opens Save As
                    options["never_saved"] = True
                answer = leave_guard.ask_project_close(self, self._project_name(), **options)
                if answer == leave_guard.CANCEL:
                    return False
                if answer == leave_guard.SAVE and not self._save_project(quiet=True):
                    return False  # not written (the file dialog cancelled, an error)
            kind = self._running_calculation()
            if kind is not None and not leave_guard.ask_stop_calculation(self, kind, action):
                return False
            return True
        finally:
            self._confirming = False

    def _open_from_file(self):
        """File > Open: the file chosen is opened by the app window
        (``AppShell.open_path``, batch P1, PE-14): this project's questions of
        :meth:`confirm_close` first (its Save writes its file), then the file is read and
        its page built; the file of this project only shows it again.  Without the app
        window (a script) this window loads it itself, in the same order."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Open project"),
            # this project's folder, else the newest recent project's, else Documents
            project_mod.default_project_folder(self.project_path),
            self.tr("OptiGeoS project (*%1);;All files (*)").replace("%1", project_mod.PROJECT_EXT),
        )
        if not path:
            return False
        opener = getattr(self.window(), "open_path", None)
        if callable(opener):
            return opener(path)
        # the unsaved changes, unsaved results and a running calculation of this project:
        # asked before the file is read (its Save may write that very file)
        if not self.confirm_close("open_project"):
            return False
        try:
            proj = project_mod.load_project(path)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a plain message
            # pylint: disable-next=import-outside-toplevel,cyclic-import  # app_shell imports us
            from gui.windows.app_shell import show_open_error

            show_open_error(self, exc, path)
            return False
        # another project: nothing of this one's runs and results stays
        self._reset_project_state()
        self.project = proj
        self.project_path = path
        meta = self.project.get("meta", {}) or {}
        if meta.get("lat") is not None and meta.get("lon") is not None:
            settings.save({"project_lat": meta["lat"], "project_lon": meta["lon"]})
        self._apply_timeline()
        self._load_arrays_from_project(replace=True)
        self.setWindowTitle(f"OptiGeoS - {meta.get('name') or self.tr('Project')}")
        if hasattr(self, "_name_lbl"):
            self._name_lbl.setText(meta.get("name") or self.tr("Project"))
        self.mark_project_saved()
        if not self._note_simulated_now():  # batch P1, decision 8
            refresh_project_status(self, self.tr("Project loaded"))
        note = project_mod.version_note(proj, path)
        if note:
            QMessageBox.information(self, self.tr("Open project"), note)
        return True

    def _write_project(self, path):
        """Write the project to ``path``; returns ``(path written, library values filled
        in)``, or None after a message saying why it could not be written (plain words,
        ``project.describe_save_error``; the file on disk is never changed by a failed
        save).  When another folder may help, the message offers "Save as…":
        :attr:`_save_elsewhere` is True when the user took it (the caller opens Save As)."""
        self._save_elsewhere = False
        project = self._collect_project()
        # λ / cᵥ the layers take from the material library are stored with the project
        # (live plants, shared subsurface and versions), so it computes the same anywhere
        filled = gui_adapter.fill_project_layer_values(project)
        try:
            written = project_mod.save_project(path, project)
        except (OSError, TypeError, ValueError) as exc:  # no access, disk full, bad data
            _log.exception("the project could not be saved to %s", path)
            _kind, text, offer = project_mod.describe_save_error(exc, path)
            if offer:
                self._save_elsewhere = leave_guard.ask_save_elsewhere(self, text)
            else:
                QMessageBox.warning(self, self.tr("Save project"), text)
            return None
        self.mark_project_saved()
        return written, filled

    def _saved_box(self, filled):
        """The "Project saved" box (with the λ / cᵥ taken from the library)."""
        text = self.tr("Project saved:\n%1").replace("%1", self.project_path)
        if filled:
            note = self.tr(
                "The λ / cᵥ of %1 were taken from the material library and are now stored "
                "in the project."
            )
            text += "\n\n" + note.replace("%1", ", ".join(filled))
        QMessageBox.information(self, self.tr("Saved"), text)

    def _save_project(self, quiet=False):
        """Save the project to its file (Save As when it has none); True when it was
        written.  ``quiet``: no "Project saved" box (a question before a close asked)."""
        if not self.project_path:
            return self._save_project_as(quiet=quiet)
        saved = self._write_project(self.project_path)
        if saved is None:
            # "Save as…" of the message: another file (the file on disk is unchanged)
            if self._save_elsewhere:
                return self._save_project_as(quiet=quiet, failed=self.project_path)
            return False
        refresh_project_status(self, self.tr("Saved: %1").replace("%1", self.project_path))
        if not quiet:
            self._saved_box(saved[1])
        return True

    @staticmethod
    def _save_as_folder(current, failed):
        """The folder Save As starts in: ``project.default_project_folder`` (the folder of
        ``current``, else the newest recent project's, else Documents; never the program
        folder); after the save to ``failed`` failed, not that file's folder."""
        folder = project_mod.default_project_folder(None if failed else current)
        if failed and os.path.normcase(os.path.abspath(folder)) == os.path.normcase(
            os.path.dirname(os.path.abspath(str(failed)))
        ):
            documents = QStandardPaths.writableLocation(
                QStandardPaths.StandardLocation.DocumentsLocation
            )
            folder = (documents if documents and os.path.isdir(documents)
                      else os.path.expanduser("~"))
        return folder

    def _save_project_as(self, quiet=False, failed=None):
        """Save the project to a file the user chooses; True when it was written (False
        when the file dialog was cancelled).  ``quiet`` as for :meth:`_save_project`.

        The file dialog starts in the project's folder (else the newest recent project's,
        else Documents; never the program folder: :meth:`_save_as_folder`) with the
        project's name as the file name; after a failed save (``failed``: the file that
        could not be written, the message's "Save as…") not in that folder.  A save that
        fails again offers "Save as…" again."""
        meta = self.project.get("meta", {}) or {}
        name = project_mod.safe_file_name(meta.get("name") or self.tr("Project"))
        while True:
            folder = self._save_as_folder(self.project_path, failed)
            start = os.path.join(folder, f"{name}{project_mod.PROJECT_EXT}")
            path, _ = QFileDialog.getSaveFileName(
                self,
                self.tr("Save project"),
                start,
                self.tr("OptiGeoS project (*%1)").replace("%1", project_mod.PROJECT_EXT),
            )
            if not path:
                return False
            saved = self._write_project(path)
            if saved is not None:
                break
            if not self._save_elsewhere:
                return False
            failed = path  # "Save as…" again: not the folder that failed
        self.project_path = saved[0]
        self._sync_unsaved()  # the project has its file now
        refresh_project_status(self)
        if not quiet:
            self._saved_box(saved[1])
        return True

    def _on_run_progress(self, job_id, progress):
        # Use a local reference: setValue() on a modal QProgressDialog pumps the
        # event loop, which can re-entrantly run _on_run_finished and null out
        # self._progress_dialog before this method returns.
        dlg = self._progress_dialog
        if dlg is None or job_id != self._active_job_id:
            return
        msg = getattr(progress, "message", "")
        frac = getattr(progress, "fraction", None)
        if msg:
            size = dlg.size()
            dlg.setLabelText(_progress_lines([msg], bullet=""))
            if dlg.size() != size:  # it grew with its text
                self._centre_progress(dlg)
        if frac is not None:
            dlg.setValue(int(frac * 100))

    def _on_run_finished(self, job_id, job):
        if job_id != self._active_job_id:
            return
        self._close_progress()
        ctx = self._job_context.pop(job_id, {})
        self._active_job_id = None
        log_path = getattr(job, "log_path", None)

        result = job.result
        if getattr(job, "cancelled", False):
            # cancelled by the user: no result is shown, also one that came in its last step
            note = self.tr("Simulation cancelled: no result.")
            refresh_project_status(self, note, msecs=10000)
            return
        if result is None:
            # the job's plain message when it has one (batch P1, PE-01)
            report = self.bridge.error_report(job_id)
            run_log_ui.show_failure(
                self,
                self.tr("No result"),
                self.tr("The simulation did not return a result."),
                log_path=log_path,
                details=getattr(job, "traceback", None),
                warning=True,
                report=report,
            )
            return

        self._unlock_results()
        if not (self.isVisible() and self._main_page_shown()):
            # another page is shown: the results wait for the Results button
            note = self.tr("The simulation is finished: Results shows its results.")
            refresh_project_status(self, note, msecs=10000)
            return
        # the run _cache_result made the shown run (None: it was not cached)
        run = self._last_result if self._last_result.get("job_id") == job_id else None
        dialog = ResultsDialog(self, array_name=ctx.get("array_name"), run=run)
        dialog.set_log_path(log_path)
        dialog.set_notes(run_notes_ui.notes_of(getattr(job, "config", None), result))
        # the limits each result was checked with travel in its metadata ("limits")
        if ctx.get("multi"):
            per_plant = (run or {}).get("plants") or gui_adapter.split_multi_result(result)
            dialog.set_results(
                [
                    {
                        "name": p["name"],
                        "index": p["index"],
                        "result": per_plant[p["index"]]["sim"],
                        "limits": None,
                        "pilots": None,
                    }
                    for p in ctx["plants"]
                    if p["index"] in per_plant
                ]
            )
        else:
            dialog.set_result(
                result,
                limits=None,
                sim_config=ctx.get("cfg"),
                pilots=ctx.get("pilots"),
            )
        self.open_page(dialog)
        self._unlock_report()

    def _on_run_failed(self, job_id, message):
        self._run_inputs.pop(job_id, None)  # a failed run is not cached
        if job_id != self._active_job_id:
            return
        self._close_progress()
        self._active_job_id = None
        self._job_context.pop(job_id, None)
        job = self.bridge.job(job_id)
        # the job's plain message, code and technical text (batch P1, PE-01): the main
        # text says what happened and what to check, "Show details" the rest
        report = job_error_report(job)
        if report is None:
            report = ErrorReport(
                code=INTERNAL,
                title=title_of(INTERNAL),
                message=str(message or ""),
                check=None,
                technical="",
            )
        run_log_ui.show_failure(
            self,
            self.tr("Simulation failed"),
            "",
            log_path=getattr(job, "log_path", None),
            details=getattr(job, "traceback", None),
            report=report,
        )

    def _centre_progress(self, dlg):
        """Centre the progress pop-up over the app window. Qt places it before it takes
        its full size (and it grows with its text later), so it is moved after that; it
        is made smaller only when it does not fit on the screen."""
        ui_utils.fit_to_screen(dlg, frac=1.0, min_w=480, min_h=0, over=self)

    def _close_progress(self):
        """Close the progress window from the code (finished, failed or reset run).
        QProgressDialog.close() emits ``canceled``; its signals are blocked first, so
        this close is never taken for the user's Cancel (no cancel, no status text)."""
        dlg, self._progress_dialog = self._progress_dialog, None
        if dlg is not None:
            dlg.blockSignals(True)
            dlg.close()

    def closeEvent(self, event):
        """Ask first (:meth:`confirm_close`; not when the close was confirmed already),
        then stop the compute bridge; the app window then shows the start page.  A normal
        close deletes the recovery copy (also after "Don't save"; a crash keeps it)."""
        if not self._closing_confirmed and not self.confirm_close("close_project"):
            event.ignore()  # the user keeps the project open
            return
        self._closing_confirmed = True
        self._recovery_timer.stop()
        self._recovery.discard()
        try:
            # the project's runs stop (a background simulation after its current step) and
            # its pages close: the start page may open another project
            self._reset_project_state()
        except Exception:
            _log.exception("closing the project's runs and pages failed")
        try:
            self.bridge.cancel_background()
            self.bridge.shutdown(wait=False)
        except Exception:
            pass
        super().closeEvent(event)
        self.closed.emit()
