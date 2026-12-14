# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The heating / cooling demand window of a system: load data, conversion and view (batch T2).

Left, two cards.  **Load data**: "Import from file" (the import assistant,
:class:`gui.dialogs.demand_import_dialog.ImportAssistant`) or "From template"
(:class:`gui.dialogs.demand_import_dialog.TemplateDialog`); what the data is (file and
sheet or template, resolution, years, load type, columns, unit, date: the ``import``
record) is fixed there and shown read-only.  It changes only through a new import or
template, or through edits in the monthly table (then the radios "The values in the table
are: Building load / Ground load" choose the load type).  "Repeat the last year"
(``repeat_last_year``) is for data that covers 2 to N - 1 of the N operating years.
**Conversion to ground load** (:mod:`gui.core.demand_model`): heating with one COP or
twelve monthly values, cooling as free cooling (passive), with a chiller (active) or both
(mixed, a free-cooling share), the free-cooling temperature (a planning note), domestic hot
water from the file or as an annual total with its own COP, and the ground load of year 1.

Right, the **view**: Show (building load, ground load or both), Resolution (hourly, daily,
monthly, annual: at or above the data's own resolution) and Period (a year or the whole
simulation).  The view is not saved and never changes the data (``collect_state`` stays
the same).  The chart draws heating and hot water red, cooling blue; the building load
solid (with Both: a light area), the ground load dashed (hourly and daily: the net value per
step; monthly and annual: extraction and injection, the sums of the positive and negative
steps); the legend sits between the title and the plot.  The table
follows the view: the monthly table (:mod:`gui.widgets.monthly_table_widget`) for the
months of one year, else the read-only load table (:mod:`gui.widgets.profile_table_widget`)
with the rows Export writes (:mod:`gui.core.demand_export`: CSV, XLSX, the chart as PNG, SVG
or PDF).

The monthly table (batch 13) shows the energy, the peak load, its duration and position and
the base load of each month.  With no profile it is the direct entry: the first energy
typed creates a monthly profile for one year (``profile_values`` / ``profile_heat`` /
``profile_cool`` [W], MWh × 10⁶ / 730 h); the Year row's energy scales the twelve months of
a type.  The peaks (``monthly_peaks``, :mod:`gui.core.monthly_table`) apply to every year of
a monthly profile and are written only when at least one peak is set, never with hourly or
daily data.

Keys (C22 of batch T2): a loaded demand is written back as it was until it is edited: the
stored values, the totals, the old table (``table_data``) and the peaks pass through
unchanged; the T2 keys are written sparsely: ``cooling_mode`` when it was loaded, chosen
in this window or the demand is new (a new demand starts with free cooling; one saved
before T2 shows the chiller and a note), ``free_cooling_share`` only for "Both",
``cop_mode`` / ``cop_monthly`` / ``eer_monthly`` only while monthly values are used,
``dhw_source`` / ``profile_dhw`` only for hot water from the file, ``import`` after an
import, a template or a table edit, or as loaded.  The old ``cooling`` key is no longer
written.

Back, Cancel and Esc ask before unsaved changes are lost (Save · Discard · Cancel,
:class:`~gui.widgets.leave_guard.GuardedForm`; batch T3): ``collect_state`` is compared with
the state the page opened with.

Batch P1 (the partners' feedback):

- New load data replaces the peak loads (PE-11): a template sets exactly the peaks of its
  fields (an empty field: none of that type); an import removes them and says so.
- Cancel and Save always visible (PE-16; batch P3: otherwise the layout of before P1):
  header and content in a body that scrolls below its minimum height
  (:class:`~gui.widgets.fit_scroll.FitScrollArea`), the footer below it.
- "No cooling" (V-10a, the first cooling radio, ``cooling_mode`` "none"): the data keeps
  its cooling but it is not used; chosen after a template or import of building data
  without cooling, free cooling again after data with cooling (never on loading).
- "Heating peaks include hot water" (V-05b, ``peak_dhw_included``, written only when ticked
  or loaded; :data:`gui.core.demand_model.PEAK_DHW_INCLUDED_DEFAULT` for a new demand).
- A load of zeros gets a warning note (ROB-08); cells of the monthly table that are not
  taken (text that is no number, an emptied energy) keep the window from saving (ROB-14,
  ROB-16).
"""

import copy
import datetime as _dt
import os
from typing import NamedTuple, Optional

import numpy as np
from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

# Matplotlib integration for the load chart
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.colors import to_rgb
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

from backend.models import timestep
from backend.models.peaks import DEFAULT_PEAK_POSITION, month_name, window_end_h
from gui.core import (
    demand_export,
    demand_import,
    demand_model,
    gui_adapter,
    i18n,
    monthly_table,
    paths,
    plausibility,
    settings,
    table_import,
    ui_utils,
)
from gui.core.chart_toolbar import chart_toolbar
from gui.core.i18n import bind
from gui.core.monthly_table import MonthPeak
from gui.core.template_names import template_title
from gui.dialogs.demand_import_dialog import ImportAssistant, MonthlyCopDialog, TemplateDialog
from gui.style import apply_style, chart_pt
from gui.widgets import time_step_select
from gui.widgets.controls import classify_number, field_note, mark_input
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.fit_scroll import FitScrollArea
from gui.widgets.icons import icon
from gui.widgets.import_button import create_import_button
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.leave_guard import GuardedForm
from gui.widgets.monthly_table_widget import MonthlyTableWidget, parse_number
from gui.widgets.page_chrome import add_back_row, add_title_details_row, open_project_details
from gui.widgets.profile_table_widget import ProfileTableWidget
from gui.widgets.wrap_check import wrap_check_row


#: chart colours: positive values (heating / extraction) and negative ones (cooling /
#: injection), the legend's line-style entries, the repeated years and the zero line
_HEAT_COLOR = "#D32F2F"
_COOL_COLOR = "#1565C0"
_STYLE_COLOR = "#475569"
_REPEAT_COLOR = "#94A3B8"
_ZERO_COLOR = "#94A3B8"
#: line style of the ground load (the building load is solid)
_GROUND_DASH = (0, (4, 2))
#: opacity of the building load's area under the ground load's lines (Show "Both")
_AREA_ALPHA = 0.28


def _tint(color, alpha=_AREA_ALPHA):
    """``color`` at ``alpha`` on white, opaque: light lines that look like the area."""
    return tuple(1.0 - alpha + alpha * part for part in to_rgb(color))
#: the demand keys of the annual totals (heating / cooling of year 1, MWh/a, as text)
_TOTAL_KEYS = ("total_heating", "total_cooling")
#: the view's resolutions, finest first
_VIEW_ORDER = ("hourly", "daily", "monthly", "annual")
#: the view's period "whole simulation" (else a year from 1)
PERIOD_ALL = demand_export.PERIOD_ALL
#: the T2 demand keys (C22): written sparsely (batch P1 adds "peak_dhw_included", V-05b)
T2_KEYS = (
    demand_model.COOLING_MODE_KEY,
    demand_model.FREE_SHARE_KEY,
    demand_model.COP_MODE_KEY,
    demand_model.COP_MONTHLY_KEY,
    demand_model.EER_MONTHLY_KEY,
    demand_model.DHW_SOURCE_KEY,
    demand_model.DHW_PROFILE_KEY,
    demand_model.IMPORT_KEY,
    demand_model.PEAK_DHW_KEY,
)
#: the chart's smallest height [px] (240 as before batch P1; batch P3, PE-16)
_CHART_MIN_H = 240
#: the width of the left column (its cards) [px]
_LEFT_W = 340


def _sign_parts(values):
    """``(x, positive, negative)`` of a load line at x = 0, 1, …: a point is added at each
    zero crossing, and the positive and the negative part are NaN elsewhere, so each sign
    gets its own colour without gaps (a value of 0 belongs to both)."""
    v = np.asarray(values, dtype=float).ravel()
    x = np.arange(v.size, dtype=float)
    if v.size > 1:
        cross = np.nonzero(v[:-1] * v[1:] < 0)[0]
        if cross.size:
            at = cross + v[cross] / (v[cross] - v[cross + 1])
            x = np.insert(x, cross + 1, at)
            v = np.insert(v, cross + 1, 0.0)
    return x, np.where(v >= 0, v, np.nan), np.where(v <= 0, v, np.nan)


def _quiet_zeros(values):
    """``values`` with NaN in runs of zeros (a zero next to a value that is not zero is kept,
    so a line comes down to the axis): a part of the load is drawn only where it is."""
    v = np.asarray(values, dtype=float).ravel().copy()
    if not v.size:
        return v
    nonzero = v != 0
    near = nonzero.copy()
    near[1:] |= nonzero[:-1]
    near[:-1] |= nonzero[1:]
    v[~near] = np.nan
    return v


def _steps(values):
    """``(x, y)`` of a step line: each value held over its bucket (x from -0.5 to n - 0.5)."""
    v = np.asarray(values, dtype=float).ravel()
    edges = np.arange(v.size + 1, dtype=float) - 0.5
    return np.repeat(edges, 2)[1:-1], np.repeat(v, 2)


class _Series(NamedTuple):
    """The run's series of the stored profile (29 February dropped) [W per value]."""

    kind: str
    hours: int
    per_year: int
    stored_years: int
    heat: np.ndarray
    cool: np.ndarray
    dhw: Optional[np.ndarray]
    ground: np.ndarray


class _View(NamedTuple):
    """What the view shows: per bucket of ``resolution`` (kW mean power for hourly, daily
    and monthly; MWh for annual), for ``years`` years from ``first_year``."""

    resolution: str
    first_year: int
    years: int
    per_year: int
    heat: np.ndarray  # building heating (and extraction for a ground load), >= 0
    cool: np.ndarray  # building cooling (injection), >= 0
    dhw: Optional[np.ndarray]  # building hot water, None while it is off
    ground_pos: np.ndarray  # ground: extraction (hourly / daily: the net's positive part)
    ground_neg: np.ndarray  # ground: injection as an amount
    ground_net: Optional[np.ndarray]  # hourly / daily: the net per step
    repeated_from: Optional[int]  # the first bucket of the repeated years


class _RadioText(QLabel):
    """The wrapped text of a radio button: a click on it checks the button."""

    def __init__(self, button):
        super().__init__()
        self._button = button

    def mousePressEvent(self, event):  # noqa: N802 (Qt API)
        """Check the radio button, as a click on its own text would."""
        if event.button() == Qt.MouseButton.LeftButton and self._button.isEnabled():
            self._button.click()
            event.accept()
            return
        super().mousePressEvent(event)


class _LeftColumn(QWidget):
    """The fixed-width left column: its minimum height is the height its content needs at
    that width (word-wrapped texts included), so the page scrolls instead of squeezing the
    cards on top of each other."""

    def minimumSizeHint(self):  # noqa: N802 (Qt naming)
        hint = super().minimumSizeHint()
        layout = self.layout()
        if layout is not None and layout.hasHeightForWidth():
            hint.setHeight(max(hint.height(), layout.heightForWidth(_LEFT_W)))
        return hint


def _text_label(name: str, wrap: bool = True) -> QLabel:
    """A label with the style ``name`` (word wrap unless ``wrap`` is False)."""
    label = QLabel()
    label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _span(values) -> str:
    """"4" for equal values, else "3.9–5.2" (the smallest and the largest)."""
    low, high = min(values), max(values)
    return f"{low:g}" if low == high else f"{low:g}–{high:g}"


def _polish(widget, state: str) -> None:
    widget.setProperty("state", state)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _bar_group():
    """A group of the view bar: ``(widget, its row)``."""
    box = QWidget()
    row = QHBoxLayout(box)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(8)
    return box, row


class _ViewBar(QWidget):
    """The bar above the chart: Show, then Resolution and Period, and Table and Export on
    the right.  When that row is wider than the bar, Resolution and Period move to a second
    row, so the bar never makes the window wider (as the system switch of the results window
    wraps its buttons); the switch follows the width, the language and the lists' texts."""

    _GAP = 18  # between the groups of a row

    def __init__(self, show, view, actions):
        super().__init__()
        self._show, self._view, self._actions = show, view, actions
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._first = QHBoxLayout()
        self._first.setSpacing(self._GAP)
        self._second = QHBoxLayout()
        self._second.setSpacing(self._GAP)
        layout.addLayout(self._first)
        layout.addLayout(self._second)
        self._first.addWidget(show)
        self._first.addWidget(view)
        self._first.addStretch(1)
        self._first.addWidget(actions)
        self._second.addStretch(1)
        self._wrapped = False

    def is_wrapped(self) -> bool:
        """Resolution and Period are in the second row."""
        return self._wrapped

    def _one_row(self) -> int:
        groups = (self._show, self._view, self._actions)
        return sum(group.sizeHint().width() for group in groups) + 2 * self._GAP

    def _two_rows(self) -> int:
        first = self._show.sizeHint().width() + self._GAP + self._actions.sizeHint().width()
        return max(first, self._view.sizeHint().width())

    def _arrange(self, width):
        """One row when it fits ``width``, else two."""
        wrap = self._one_row() > width
        if wrap == self._wrapped:
            return
        self._wrapped = wrap
        if wrap:
            self._first.removeWidget(self._view)
            self._second.insertWidget(0, self._view)
        else:
            self._second.removeWidget(self._view)
            self._first.insertWidget(1, self._view)
        self.updateGeometry()

    def sizeHint(self):  # noqa: N802 (Qt API)
        """All groups in one row."""
        hint = super().sizeHint()
        hint.setWidth(self._one_row())
        return hint

    def minimumSizeHint(self):  # noqa: N802 (Qt API)
        """Two rows: the bar never makes the window wider."""
        hint = super().minimumSizeHint()
        hint.setWidth(self._two_rows())
        return hint

    def resizeEvent(self, event):  # noqa: N802 (Qt API)
        """Place the groups for the new width."""
        super().resizeEvent(event)
        self._arrange(event.size().width())

    def event(self, event):
        """A group's width changed (the language, the lists' texts): place them again."""
        if event.type() == QEvent.Type.LayoutRequest and hasattr(self, "_wrapped"):
            self._arrange(self.width())
        return super().event(event)


class ThermalDemandDialog(GuardedForm, QDialog):
    data_saved = Signal(dict)

    def __init__(self, parent=None, initial_data=None):
        super().__init__(parent)
        self._host = parent  # the system dashboard (parent() changes once this is a page)
        bind(self, self, "OptiGeoS - Heating / cooling demand", how="window")
        self.setObjectName("demandDialog")
        apply_style(self, "demand.qss")

        # The stored load profile [W per value] (None until there is one) and what it is.
        self.imported_values = None
        self.imported_path = None
        self._template_name = None
        # heating and cooling kept apart (None: the sign parts of the profile)
        self._profile_heat = None
        self._profile_cool = None
        # hot water per value from the imported file [W] (None: none)
        self._profile_dhw = None
        # the load type of the data: "building" or "ground"
        self._kind = demand_model.KIND_BUILDING
        # the record of the last import, template or table edit (``import``) and whether it
        # is written (loaded with it, or set in this session)
        self._record = None
        self._record_key = False
        # the loaded "resolution" (display key; kept for a length no resolution describes)
        self._resolution_saved = None
        # the old monthly table of earlier projects: written back exactly as loaded
        self._table_data = []
        self._table_key = False
        self._table_raw = None
        # the peaks of the monthly table as loaded: written back until a peak is edited
        self._peaks_key = False
        self._peaks_raw = None
        self._peaks_dirty = False
        # the annual totals as text (written when loaded or recomputed)
        self._totals = {}
        self._totals_keys = set()
        # the cooling type: written when loaded, chosen here, or for a new demand (C22)
        self._new_demand = True
        self._cooling_key = True
        self._cooling_initial = demand_model.DEFAULT_COOLING_MODE
        self._legacy_cooling = False
        # monthly COP / EER values (12 texts each) and whether they are used
        self._cop_monthly_on = False
        self._cop_monthly = [""] * 12
        self._eer_monthly = [""] * 12
        # the stored year the monthly table shows and whether the table is shown by default
        self._table_year = 0
        self._table_default = None
        # the Show buttons were last set for building-load data (None: not yet)
        self._show_building_data = None
        # batch P1: "Heating peaks include hot water" written (loaded with the key; V-05b)
        self._peak_dhw_key = False
        # batch P1: what the last import or template changed for the user to know (V-10a)
        self.import_note = ""
        # widgets are being filled by code: no reactions
        self._updating = True

        # PE-16 (batch P1, layout of before P1 again in batch P3): the header and the
        # content in a body that scrolls below its minimum height (FitScrollArea), the footer
        # below it, so Cancel and Save are always visible
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(8)
        self.body = QWidget()
        self.body.setObjectName("demandBody")
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(8)
        self.setup_header(body_layout)
        content_layout = QHBoxLayout()
        content_layout.setSpacing(20)
        self.setup_col_settings(content_layout)  # left: load data and conversion
        self.setup_col_chart(content_layout)  # right: view, chart and table
        body_layout.addLayout(content_layout, 1)
        self.body_scroll = FitScrollArea(keep_min_width=True)
        self.body_scroll.setObjectName("demandBodyScroll")
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.body_scroll.setWidget(self.body)
        main_layout.addWidget(self.body_scroll, 1)
        self.setup_footer(main_layout)
        self._connect()
        self._updating = False

        if initial_data:
            self.load_state(initial_data)
        else:
            self.chk_peak_dhw.setChecked(bool(demand_model.PEAK_DHW_INCLUDED_DEFAULT))
            self._sync_cooling_widgets()
            self._sync_dhw_widgets()
            self._profile_changed(reset_view=True, fill_totals=False)

        self.resize(1300, 880)
        ui_utils.setup_dialog(self, scrollable=False, min_w=980, min_h=560)

    # ------------------------------------------------------------------ header
    def setup_header(self, parent_layout):
        """Build the page header."""
        self.btn_back = add_back_row(parent_layout, self.reject)
        _, title_lbl, subtitle_lbl, self.btn_details = add_title_details_row(
            parent_layout, "", subtitle="", on_details=self.open_project_details
        )
        bind(self, title_lbl, "Heating / cooling demand")
        bind(self, subtitle_lbl, "Manage load profiles.")

    def open_project_details(self):
        """Show the project details (read-only)."""
        open_project_details(self)

    # ------------------------------------------------------------------ left
    def _card(self, tip):
        """A card of the left column: ``(frame, layout, title label)``."""
        frame = QFrame()
        frame.setObjectName("demandCard")
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(6)
        title = QLabel()
        title.setObjectName("cardTitle")
        layout.addWidget(with_info(title, tip))
        return frame, layout, title

    def setup_col_settings(self, parent_layout):
        """Left column: the load data and the conversion to ground load (it sets the page's
        height, as before batch P1; batch P3, PE-16)."""
        col = QVBoxLayout()
        col.setAlignment(Qt.AlignmentFlag.AlignTop)
        col.setSpacing(10)
        col.addWidget(self._build_data_card())
        col.addWidget(self._build_conversion_card())
        col.addStretch()
        holder = _LeftColumn()
        holder.setObjectName("demandLeft")
        holder.setLayout(col)
        holder.setFixedWidth(_LEFT_W)
        parent_layout.addWidget(holder)

    def _build_data_card(self):
        self.tip_data = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "Say once what the imported data is. That stays until you import again or edit the monthly table; the view on the right never changes the data."))
        frame, lay, title = self._card(self.tip_data)
        bind(self, title, "Load data")
        self.btn_import_file = create_import_button(self, "Import from file", self.import_from_file)
        self.btn_import_template = create_import_button(self, "From template", self.import_from_template)
        lay.addWidget(self.btn_import_file)
        lay.addWidget(self.btn_import_template)
        lay.addSpacing(4)
        self.lbl_data_source = _text_label("dataLine")
        lay.addWidget(self.lbl_data_source)
        self.lbl_data_res = _text_label("fieldLabel")
        lay.addWidget(self.lbl_data_res)
        self.lbl_data_kind = _text_label("fieldLabel")
        lay.addWidget(self.lbl_data_kind)
        self.lbl_data_muted = _text_label("dataMuted")
        lay.addWidget(self.lbl_data_muted)
        # the run's reading of the stored values: steps, leap years, the repeated years
        self.lbl_resolution = _text_label("fieldNote")
        self.lbl_resolution.hide()
        lay.addWidget(self.lbl_resolution)
        self.lbl_profile_note = _text_label("fieldNote")
        self.lbl_profile_note.hide()
        lay.addWidget(self.lbl_profile_note)
        # typed values (or none yet): their load type
        self.box_table_kind = QWidget()
        kind_col = QVBoxLayout(self.box_table_kind)
        kind_col.setContentsMargins(0, 4, 0, 0)
        kind_col.setSpacing(4)
        kind_label = _text_label("fieldLabel", wrap=False)
        bind(self, kind_label, "The values in the table are:")
        kind_col.addWidget(kind_label)
        kind_row = QHBoxLayout()
        kind_row.setSpacing(14)
        self.grp_source = QButtonGroup(self)
        self.rad_building = QRadioButton()
        bind(self, self.rad_building, "Building load")
        self.rad_ground = QRadioButton()
        bind(self, self.rad_ground, "Ground load")
        for button in (self.rad_building, self.rad_ground):
            button.setObjectName("hpRadio")
            self.grp_source.addButton(button)
            kind_row.addWidget(button)
        kind_row.addStretch(1)
        kind_col.addLayout(kind_row)
        self.rad_building.setChecked(True)
        lay.addWidget(self.box_table_kind)
        # data over 2 to N - 1 of the N operating years: its last year repeated
        self.chk_repeat = QCheckBox()
        self.chk_repeat.setObjectName("hpCheck")
        bind(self, self.chk_repeat, "Repeat the last year")
        self.tip_repeat = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "For hourly or monthly values over the complete simulation that cover 2 or more, but not all, operating years of the system: the last year of the data is repeated for the remaining years (shaded in the chart). Without it, the calculation refuses such data. A leap day in the data is dropped first."))
        lay.addWidget(with_info(self.chk_repeat, self.tip_repeat))
        return frame

    def _build_conversion_card(self):
        self.tip_conversion = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "The BHE field sees the ground load. Heating × (1 − 1/COP); free cooling × 1; chiller × (1 + 1/EER); hot water × (1 − 1/COP hot water). Use the seasonal COP (SCOP). The data stays as imported."))
        frame, lay, title = self._card(self.tip_conversion)
        bind(self, title, "Conversion to ground load")
        self.lbl_ground_data = _text_label("hintLabel")
        bind(self, self.lbl_ground_data, "The data is the ground load: it is used as it is.")
        lay.addWidget(self.lbl_ground_data)

        # building load: COP, cooling type, EER, free-cooling temperature
        self.box_building = QWidget()
        bl = QVBoxLayout(self.box_building)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(6)
        # the caption on its own row (as "Cooling" below): caption, field and "Monthly…" in
        # one row are wider than the column in German, and a card wider than its column
        # gets too little height (its wrapped captions are cut)
        cop_lbl = _text_label("fieldLabel")
        bind(self, cop_lbl, "Heating: COP (SCOP)")
        bl.addWidget(cop_lbl)
        cop_row = QHBoxLayout()
        cop_row.setSpacing(8)
        self.inp_cop = QLineEdit("4.5")
        self.inp_cop.setObjectName("formInput")
        self.inp_cop.setFixedWidth(56)
        cop_row.addWidget(self.inp_cop)
        self.btn_cop_monthly = QPushButton()
        bind(self, self.btn_cop_monthly, "Monthly…")
        self.btn_cop_monthly.setObjectName("outlineButton")
        self.btn_cop_monthly.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cop_monthly.clicked.connect(self.edit_monthly_cop)
        cop_row.addWidget(self.btn_cop_monthly)
        cop_row.addStretch(1)
        bl.addLayout(cop_row)
        bl.addWidget(field_note(self.inp_cop))
        self.lbl_cop_monthly = _text_label("fieldNote")
        self.lbl_cop_monthly.hide()
        bl.addWidget(self.lbl_cop_monthly)

        cool_lbl = _text_label("fieldLabel", wrap=False)
        bind(self, cool_lbl, "Cooling")
        self.tip_cooling = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "No cooling: the cooling of the load data is not passed to the ground (the data keeps it). Free cooling: only a pump runs. Chiller: the ground also takes the compressor heat. Both: the share of the cooling energy covered by free cooling. The same factor applies to the peaks."))
        bl.addWidget(with_info(cool_lbl, self.tip_cooling))
        self.grp_cooling = QButtonGroup(self)
        # batch P1 (V-10a): "No cooling" first
        self.rad_cool_none = QRadioButton()
        self.rad_cool_passive = QRadioButton()
        self.rad_cool_active = QRadioButton()
        self.rad_cool_mixed = QRadioButton()
        self._cool_buttons = {
            demand_model.NO_COOLING: self.rad_cool_none,
            "passive": self.rad_cool_passive,
            "active": self.rad_cool_active,
            "mixed": self.rad_cool_mixed,
        }
        texts = []
        for mode, button in self._cool_buttons.items():
            button.setObjectName("hpRadio")
            self.grp_cooling.addButton(button)
            label = _RadioText(button)
            label.setObjectName("hpRadioText")
            label.setWordWrap(True)
            texts.append(label)
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(8)
            row.addWidget(button, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(label, 1)
            if mode == "mixed":
                self.inp_free_share = QLineEdit(demand_model.DEFAULT_FREE_SHARE)
                self.inp_free_share.setObjectName("formInput")
                self.inp_free_share.setFixedWidth(48)
                row.addWidget(self.inp_free_share, 0, Qt.AlignmentFlag.AlignTop)
                pct = _text_label("unitLabel", wrap=False)
                pct.setText("%")
                row.addWidget(pct, 0, Qt.AlignmentFlag.AlignTop)
            bl.addLayout(row)
        bind(self, texts[0], "No cooling")
        bind(self, texts[1], "Free cooling (passive)")
        bind(self, texts[2], "Chiller / reversible heat pump")
        bind(self, texts[3], "Both, free-cooling share")
        bl.addWidget(field_note(self.inp_free_share))
        self.rad_cool_passive.setChecked(True)
        # "No cooling" with cooling in the data: it is kept, but not used (V-10a)
        self.lbl_no_cooling = _text_label("fieldNote")
        _polish(self.lbl_no_cooling, "warn")
        self.lbl_no_cooling.hide()
        bl.addWidget(self.lbl_no_cooling)

        sub = QGridLayout()
        sub.setContentsMargins(24, 2, 0, 0)
        sub.setHorizontalSpacing(8)
        sub.setVerticalSpacing(4)
        eer_lbl = _text_label("fieldLabel", wrap=False)
        eer_lbl.setText("EER")
        sub.addWidget(eer_lbl, 0, 0)
        self.inp_eer = QLineEdit("5.2")
        self.inp_eer.setObjectName("formInput")
        self.inp_eer.setFixedWidth(56)
        sub.addWidget(self.inp_eer, 0, 1)
        sub.addWidget(field_note(self.inp_eer), 1, 0, 1, 3)
        self.lbl_grenz = _text_label("fieldLabel")
        bind(self, self.lbl_grenz, "Max. temperature for free cooling [°C]")
        self.tip_grenz = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "Planning assumption at the plate heat exchanger; for the report, it does not change the ground load."))
        sub.addWidget(with_info(self.lbl_grenz, self.tip_grenz), 2, 0)
        self.inp_grenz = QLineEdit()
        self.inp_grenz.setObjectName("formInput")
        self.inp_grenz.setFixedWidth(56)
        sub.addWidget(self.inp_grenz, 2, 1, Qt.AlignmentFlag.AlignTop)
        sub.setColumnStretch(0, 1)
        bl.addLayout(sub)
        self.lbl_legacy = _text_label("fieldNote")
        _polish(self.lbl_legacy, "warn")
        bind(self, self.lbl_legacy, "Saved before the cooling type was calculated: cooling is converted with the EER (chiller), as before. Choose Free cooling for passive cooling.")
        self.lbl_legacy.hide()
        bl.addWidget(self.lbl_legacy)
        lay.addWidget(self.box_building)

        # domestic hot water
        self.chk_dhw = QCheckBox()
        self.chk_dhw.setObjectName("hpCheck")
        bind(self, self.chk_dhw, "Add domestic hot water")
        self.tip_dhw = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "From the file: per time step; annual total: constant over the year. Ground = hot water × (1 − 1/COP)."))
        lay.addWidget(with_info(self.chk_dhw, self.tip_dhw))
        self.box_dhw = QWidget()
        dhw = QGridLayout(self.box_dhw)
        dhw.setContentsMargins(24, 0, 0, 0)
        dhw.setHorizontalSpacing(8)
        dhw.setVerticalSpacing(4)
        self.grp_dhw = QButtonGroup(self)
        self.rad_dhw_profile = QRadioButton()
        self.rad_dhw_total = QRadioButton()
        bind(self, self.rad_dhw_total, "Annual total")
        for button in (self.rad_dhw_profile, self.rad_dhw_total):
            button.setObjectName("hpRadio")
            self.grp_dhw.addButton(button)
        self.rad_dhw_total.setChecked(True)
        dhw.addWidget(self.rad_dhw_profile, 0, 0, 1, 3)
        dhw.addWidget(self.rad_dhw_total, 1, 0)
        self.inp_dhw_tot = QLineEdit("15")
        self.inp_dhw_tot.setObjectName("formInput")
        self.inp_dhw_tot.setFixedWidth(60)
        dhw.addWidget(self.inp_dhw_tot, 1, 1)
        tot_unit = _text_label("unitLabel", wrap=False)
        tot_unit.setText("MWh/a")
        dhw.addWidget(tot_unit, 1, 2)
        dhw_cop_lbl = _text_label("fieldLabel", wrap=False)
        bind(self, dhw_cop_lbl, "COP hot water")
        dhw.addWidget(dhw_cop_lbl, 2, 0)
        self.inp_dhw_cop = QLineEdit("3.2")
        self.inp_dhw_cop.setObjectName("formInput")
        self.inp_dhw_cop.setFixedWidth(60)
        dhw.addWidget(self.inp_dhw_cop, 2, 1)
        for edit in (self.inp_dhw_tot, self.inp_dhw_cop):
            edit.setProperty("dhwField", True)
        # batch P1 (V-05b): what a heating peak of the monthly table is (per demand)
        self.chk_peak_dhw = QCheckBox()
        self.chk_peak_dhw.setObjectName("hpCheck")
        bind(self, self.chk_peak_dhw, "Heating peaks include hot water (heat-pump capacity)")
        self.tip_peak_dhw = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "Ticked: a heating peak of the monthly table is the heat pump's heating capacity including the hot water, as in EED. The hot water is not added to it again: the heating part of the peak is the peak minus the hot water of that month. Not ticked: the peak is the building's heating load without hot water, and the hot water is added during the peak."))
        dhw.addWidget(wrap_check_row(self.chk_peak_dhw, tip=self.tip_peak_dhw), 3, 0, 1, 4)
        dhw.setColumnStretch(3, 1)
        lay.addWidget(self.box_dhw)
        # the hot water's power and ground load, or what is wrong with its inputs
        self.lbl_dhw_note = _text_label("fieldNote")
        self.lbl_dhw_note.hide()
        lay.addWidget(self.lbl_dhw_note)

        # the ground load of year 1
        self.rule_result = QFrame()
        self.rule_result.setObjectName("cardRule")
        self.rule_result.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(self.rule_result)
        self.lbl_result = _text_label("resultLine")
        self.tip_result = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "Net value per time step, as calculated; a step with heating and cooling counts only the difference."))
        result_row = QHBoxLayout()
        result_row.setContentsMargins(0, 0, 0, 0)
        result_row.setSpacing(4)
        result_row.addWidget(self.lbl_result, 1)
        result_row.addWidget(self.tip_result, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(result_row)
        return frame

    # ------------------------------------------------------------------ right
    def setup_col_chart(self, parent_layout):
        """Right column: the view (show, resolution, period), the table and export buttons,
        the totals with the chart tools, then the chart above the table (a splitter)."""
        col = QVBoxLayout()
        col.setSpacing(6)

        # the bar in three groups (Show; Resolution and Period; Table and Export) that
        # _ViewBar puts in one row or, when that is too wide, in two
        show_box, bar = _bar_group()
        show_lbl = _text_label("fieldLabel", wrap=False)
        bind(self, show_lbl, "Show")
        bar.addWidget(show_lbl)
        seg = QWidget()
        seg_row = QHBoxLayout(seg)
        seg_row.setContentsMargins(0, 0, 0, 0)
        seg_row.setSpacing(0)
        self.grp_show = QButtonGroup(self)
        self.btn_show_building = QPushButton()
        bind(self, self.btn_show_building, "Building load")
        self.btn_show_ground = QPushButton()
        bind(self, self.btn_show_ground, "Ground load")
        self.btn_show_both = QPushButton()
        bind(self, self.btn_show_both, "Both")
        for button in (self.btn_show_building, self.btn_show_ground, self.btn_show_both):
            button.setObjectName("segButton")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.grp_show.addButton(button)
            seg_row.addWidget(button)
        self.btn_show_both.setChecked(True)
        bar.addWidget(seg)
        view_box, bar = _bar_group()
        res_lbl = _text_label("fieldLabel", wrap=False)
        bind(self, res_lbl, "Resolution")
        self.tip_view_res = InfoTip(lambda: QCoreApplication.translate("ThermalDemandDialog", "Values are averaged (power) or added up (energy) for display only; the calculation uses the data's own resolution. Hourly and daily views of the whole simulation show the stored years."))
        bar.addWidget(with_info(res_lbl, self.tip_view_res, stretch=False))
        self.cmb_view_res = QComboBox()
        self.cmb_view_res.setObjectName("formSelect")
        self.cmb_view_res.setMinimumWidth(110)
        bar.addWidget(self.cmb_view_res)
        bar.addSpacing(10)
        period_lbl = _text_label("fieldLabel", wrap=False)
        bind(self, period_lbl, "Period")
        bar.addWidget(period_lbl)
        self.cmb_period = QComboBox()
        self.cmb_period.setObjectName("formSelect")
        self.cmb_period.setMinimumWidth(150)
        bar.addWidget(self.cmb_period)
        actions_box, bar = _bar_group()
        self.btn_table = QPushButton()
        bind(self, self.btn_table, "Table")
        self.btn_table.setObjectName("outlineButton")
        self.btn_table.setIcon(icon("table", "#3E6313", 16))
        self.btn_table.setIconSize(QSize(16, 16))
        self.btn_table.setCheckable(True)
        self.btn_table.setChecked(False)
        self.btn_table.setStyleSheet(
            "QPushButton#outlineButton:checked { background: #E8F0DD; border: 1px solid #3E6313; }"
        )
        self.btn_table.setToolTip(self.tr("Show the table instead of the chart"))
        self.btn_table.setCursor(Qt.CursorShape.PointingHandCursor)
        bar.addWidget(self.btn_table)
        self.btn_export = QPushButton()
        bind(self, self.btn_export, "Export")
        self.btn_export.setObjectName("outlineButton")
        self.btn_export.setIcon(icon("save", "#3E6313", 16))
        self.btn_export.setIconSize(QSize(16, 16))
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_menu = QMenu(self.btn_export)
        self.act_export_csv = self.export_menu.addAction("")
        self.act_export_xlsx = self.export_menu.addAction("")
        self.act_export_chart = self.export_menu.addAction("")
        self.act_export_csv.triggered.connect(self._export_csv)
        self.act_export_xlsx.triggered.connect(self._export_xlsx)
        self.act_export_chart.triggered.connect(self._export_chart)
        self._retranslate_menu()
        self.btn_export.setMenu(self.export_menu)
        bar.addWidget(self.btn_export)
        self.view_bar = _ViewBar(show_box, view_box, actions_box)
        col.addWidget(self.view_bar)

        totals = QHBoxLayout()
        self.lbl_totals = _text_label("totalsLine")
        totals.addWidget(self.lbl_totals, 1)
        # constrained: the layout follows every size of the chart (title, legend, labels)
        self.figure = Figure(figsize=(6, 4.4), dpi=100, layout="constrained")
        self.figure.patch.set_facecolor("#FFFFFF")
        self.canvas = FigureCanvas(self.figure)
        self.canvas.setMinimumHeight(_CHART_MIN_H)
        # the legend's columns follow the chart's width
        self._legend_handles = []
        self.canvas.mpl_connect("resize_event", self._on_chart_resized)
        # the chart tools of the results windows: pan, zoom, reset, wheel zoom, crop, save
        self.chart_bar = chart_toolbar(self.canvas, self, coordinates=False)
        totals.addWidget(self.chart_bar, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(totals)
        # ground loads per metre of borehole outside their typical range: a note (not blocking)
        self.lbl_load_note = _text_label("fieldNote")
        _polish(self.lbl_load_note, "warn")
        self.lbl_load_note.hide()
        col.addWidget(self.lbl_load_note)

        chart_frame = QFrame()
        self.chart_frame = chart_frame  # the Table button shows either this or the table
        chart_frame.setObjectName("chartFrame")
        chart_layout = QVBoxLayout(chart_frame)
        chart_layout.setContentsMargins(6, 6, 6, 6)
        chart_layout.addWidget(self.canvas)
        self.month_table = MonthlyTableWidget()
        self.month_table.set_year_selector_visible(False)
        self.profile_table = ProfileTableWidget()
        self.table_box = QWidget()
        table_layout = QVBoxLayout(self.table_box)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(0)
        table_layout.addWidget(self.month_table)
        table_layout.addWidget(self.profile_table)
        self.splitter = QSplitter(Qt.Orientation.Vertical)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(chart_frame)
        self.splitter.addWidget(self.table_box)
        self.splitter.setStretchFactor(0, 3)
        self.splitter.setStretchFactor(1, 2)
        col.addWidget(self.splitter, 1)
        parent_layout.addLayout(col, 1)

    def _retranslate_menu(self):
        """The texts of the Export menu."""
        self.act_export_csv.setText(self.tr("Table as CSV…"))
        self.act_export_xlsx.setText(self.tr("Table as Excel (XLSX)…"))
        self.act_export_chart.setText(self.tr("Chart as image (PNG, SVG, PDF)…"))

    def setup_footer(self, parent_layout):
        """Add the cancel and save buttons."""
        add_dialog_footer(parent_layout, self.reject, self.save_and_close)

    def _connect(self):
        """The reactions of the form (made after every widget exists)."""
        for edit in (self.inp_cop, self.inp_eer, self.inp_free_share):
            edit.textChanged.connect(self._on_conversion_changed)
        self.grp_cooling.buttonClicked.connect(self._on_cooling_clicked)
        self.grp_cooling.buttonToggled.connect(self._on_cooling_toggled)
        self.chk_dhw.toggled.connect(self._sync_dhw)
        self.grp_dhw.buttonToggled.connect(self._on_dhw_source_toggled)
        self.inp_dhw_tot.textChanged.connect(self._on_conversion_changed)
        self.inp_dhw_cop.textChanged.connect(self._on_conversion_changed)
        self.chk_peak_dhw.toggled.connect(self._on_conversion_changed)
        self.chk_repeat.toggled.connect(self._on_repeat_toggled)
        self.grp_source.buttonToggled.connect(self._on_kind_toggled)
        self.grp_show.buttonToggled.connect(self._on_show_toggled)
        self.cmb_view_res.currentIndexChanged.connect(self._on_view_changed)
        self.cmb_period.currentIndexChanged.connect(self._on_view_changed)
        self.btn_table.toggled.connect(self._toggle_table)
        self.month_table.energy_edited.connect(self._on_energy_edited)
        self.month_table.total_edited.connect(self._on_total_edited)
        self.month_table.peaks_edited.connect(self._on_peaks_edited)
        self.month_table.year_changed.connect(self._on_table_year)

    # ------------------------------------------------------------------ host
    def _plant_years(self):
        """The BHE system's operating years on the project timeline, or None when this
        window does not know them (opened outside a project window): the profile is read
        for them, as in the run (``timestep.guess_resolution``)."""
        page = self._host
        index = getattr(page, "array_index", None)
        host = page
        while host is not None and not hasattr(host, "plant_years"):
            host = host.parent()
        if host is None or index is None:
            return None
        try:
            return host.plant_years(index)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError):
            return None

    def _names(self):
        """``(project name, system name)`` for file names."""
        meta = ui_utils.project_meta(self) or {}
        return str(meta.get("name") or ""), str(getattr(self._host, "array_name", "") or "")

    # ------------------------------------------------------------------ data
    def _has_profile(self) -> bool:
        return self.imported_values is not None and len(self.imported_values) > 0

    def _has_table_values(self):
        """The old monthly table of an earlier project (``table_data``) holds a number."""
        return gui_adapter.demand_table_has_values({"table_data": self._table_data})

    def _source(self) -> str:
        """The load type of the data as the demand state has it."""
        return self._kind

    def _resolution(self):
        """``(hours per value, years)`` of the stored profile, or None."""
        if not self._has_profile():
            return None
        return timestep.guess_resolution(len(self.imported_values), self._plant_years())

    def _stored_years(self) -> int:
        found = self._resolution()
        return int(found[1]) if found is not None else 1

    def _split(self):
        """``(heating, cooling)`` [W] kept apart, else None."""
        if not self._has_profile() or self._profile_heat is None or self._profile_cool is None:
            return None
        size = len(self.imported_values)
        if len(self._profile_heat) != size or len(self._profile_cool) != size:
            return None
        return self._profile_heat, self._profile_cool

    def _values_per_year(self):
        """How many stored values make one year, or None when the length is not a profile."""
        found = self._resolution()
        if found is None or int(found[1]) < 1:
            return None
        count = len(self.imported_values)
        covered = int(found[1])
        if count % covered:
            return None
        return count // covered

    def _partial_years(self):
        """The years the stored profile covers when they are 2 to N - 1 of the system's N
        operating years (``timestep.partial_years``), else None."""
        if not self._has_profile():
            return None
        found = timestep.partial_years(len(self.imported_values), self._plant_years())
        return None if found is None else int(found[1])

    def _repeat_on(self) -> bool:
        """The option "Repeat the last year" counts: ticked, with data that is not one year."""
        if not self.chk_repeat.isChecked():
            return False
        found = self._resolution()
        return found is None or int(found[1]) != 1

    def _cooling_mode(self) -> str:
        for mode, button in self._cool_buttons.items():
            if button.isChecked():
                return mode
        return demand_model.LEGACY_COOLING_MODE

    def _cooling_off(self) -> bool:
        """A building load with "No cooling" (batch P1, V-10a): its cooling is not used."""
        return (
            self._kind == demand_model.KIND_BUILDING
            and self._cooling_mode() == demand_model.NO_COOLING
        )

    def _peaks_include_dhw(self) -> bool:
        """The heating peaks include the hot water (batch P1, V-05b): ticked while hot
        water is on."""
        return self.chk_peak_dhw.isChecked() and self.chk_dhw.isChecked()

    def _dhw_source(self) -> str:
        return "profile" if self.rad_dhw_profile.isChecked() else "total"

    def _origin(self) -> str:
        """Where the data comes from: "file", "template", "table", "saved" or "none"."""
        record = self._record or {}
        if record.get("origin") in ("file", "template", "table") and self._has_profile():
            return record["origin"]
        if self._template_name:
            return "template"
        if not self._has_profile():
            return "none"
        if self.imported_path:
            return "file"
        if len(self.imported_values) == 12:
            return "table"
        return "saved"

    def _model_demand(self, *, peaks=True) -> dict:
        """The demand as the form has it, with arrays (for :mod:`gui.core.demand_model` and
        :mod:`gui.core.demand_export`; not saved)."""
        demand = {
            "source": self._kind,
            "cop": self.inp_cop.text(),
            "eer": self.inp_eer.text(),
            demand_model.COOLING_MODE_KEY: self._cooling_mode(),
            "limit_temperature": self.inp_grenz.text(),
            "dhw": self.chk_dhw.isChecked(),
            "dhw_total": self.inp_dhw_tot.text(),
            "dhw_cop": self.inp_dhw_cop.text(),
            demand_model.DHW_SOURCE_KEY: self._dhw_source(),
            gui_adapter.REPEAT_LAST_YEAR_KEY: self._repeat_on(),
            "template_name": self._template_name,
            "profile_path": self.imported_path,
        }
        if self._cooling_mode() == "mixed":
            demand[demand_model.FREE_SHARE_KEY] = self.inp_free_share.text()
        if self._cop_monthly_on:
            demand[demand_model.COP_MODE_KEY] = "monthly"
            demand[demand_model.COP_MONTHLY_KEY] = list(self._cop_monthly)
            demand[demand_model.EER_MONTHLY_KEY] = list(self._eer_monthly)
        if self.chk_peak_dhw.isChecked():
            demand[demand_model.PEAK_DHW_KEY] = True
        if self._profile_dhw is not None:
            demand[demand_model.DHW_PROFILE_KEY] = self._profile_dhw
        if self._record is not None:
            demand[demand_model.IMPORT_KEY] = self._record
        if self._has_profile():
            demand["profile_values"] = np.asarray(self.imported_values, dtype=float)
            split = self._split()
            if split is not None:
                demand["profile_heat"], demand["profile_cool"] = split
        if peaks and self._table_kind() in ("none", "monthly"):
            value = monthly_table.peaks_value(self.month_table.peaks())
            if value is not None:
                demand[monthly_table.PEAKS_KEY] = value
        return demand

    # ------------------------------------------------------------------ series and view
    def _series(self) -> Optional[_Series]:
        """The run's series of the stored profile (29 February dropped), None without a
        profile of a known length."""
        found = self._resolution()
        if found is None:
            return None
        years = self._plant_years()
        demand = self._model_demand(peaks=False)
        values = np.asarray(self.imported_values, dtype=float).ravel()
        if not np.all(np.isfinite(values)):
            return None
        split = self._split()
        parts = demand_model.building_parts(demand, values, split)
        ground = demand_model.ground_load(demand, values, split, years=years)

        def drop(series):
            return timestep.guess_drop_leap_day(series, years)[0]

        hours = int(found[0])
        per_year = timestep.HOURS_PER_YEAR // hours
        heat = drop(parts.heat_w)
        dhw = None
        if demand_model.dhw_building_w(demand, values.size) is not None:
            dhw = drop(parts.dhw_w)
        return _Series(
            kind=self._kind,
            hours=hours,
            per_year=per_year,
            stored_years=max(1, heat.size // per_year),
            heat=heat,
            cool=drop(parts.cool_w),
            dhw=dhw,
            ground=drop(ground),
        )

    def _operating_years(self, series: _Series) -> int:
        years = self._plant_years()
        return int(years) if years else series.stored_years

    def _extended(self, series: _Series, values):
        """``(values over the operating years, years)``: one stored year repeated, the last
        year repeated with "Repeat the last year" (2 to N - 1 stored years), else as stored
        (:mod:`gui.core.demand_export` reads it the same way)."""
        operating = self._operating_years(series)
        stored = series.stored_years
        if stored == 1 and operating > 1:
            return np.tile(values, operating), operating
        if self._repeat_on() and 2 <= stored < operating:
            last = values[-series.per_year:]
            return np.concatenate([values, np.tile(last, operating - stored)]), operating
        return values, stored

    def _selection(self, series: _Series, resolution: str, period):
        """``(first year, years, {name: values})`` of ``period`` as the export selects it:
        a year of the series over the operating years, or the whole simulation (hourly /
        daily: the stored years; monthly / annual: every operating year)."""
        whole = period == PERIOD_ALL
        arrays = {
            "heat": series.heat,
            "cool": series.cool,
            "dhw": series.dhw,
            "ground": series.ground,
        }
        count = series.stored_years
        if not whole or resolution in ("monthly", "annual"):
            extended = {}
            for name, values in arrays.items():
                if values is None:
                    extended[name] = None
                else:
                    extended[name], count = self._extended(series, values)
            arrays = extended
        if whole:
            return 1, count, arrays
        year = min(max(int(period), 1), count)
        part = slice((year - 1) * series.per_year, year * series.per_year)
        return year, 1, {name: None if v is None else v[part] for name, v in arrays.items()}

    def _view(self) -> Optional[_View]:
        """The numbers of the view (resolution and period), None without a series."""
        series = self._series()
        if series is None:
            return None
        resolution = self._view_resolution()
        period = self._view_period()
        first, count, arrays = self._selection(series, resolution, period)
        target = demand_model.VIEW_RESOLUTIONS[resolution]
        hours = series.hours
        per_year = timestep.HOURS_PER_YEAR // target
        repeated = None
        operating = self._operating_years(series)
        if (
            period == PERIOD_ALL
            and resolution in ("monthly", "annual")
            and self._repeat_on()
            and 2 <= series.stored_years < operating
        ):
            repeated = series.stored_years * per_year
        net = None
        if resolution in ("hourly", "daily"):

            def mean(values):
                if values is None:
                    return None
                return demand_model.aggregate(values, hours, target) / 1e3

            heat, cool, dhw = mean(arrays["heat"]), mean(arrays["cool"]), mean(arrays["dhw"])
            net = mean(arrays["ground"])
            pos = np.where(net > 0, net, 0.0)
            neg = np.where(net < 0, -net, 0.0)
        else:
            scale = 1e3 / target if resolution == "monthly" else 1.0  # MWh -> kW mean

            def energy(values):
                if values is None:
                    return None
                return demand_model.energies(values, hours, resolution)[0] * scale

            heat, cool, dhw = energy(arrays["heat"]), energy(arrays["cool"]), energy(arrays["dhw"])
            pos, neg = demand_model.energies(arrays["ground"], hours, resolution)
            pos, neg = pos * scale, neg * scale
        return _View(resolution, first, count, per_year, heat, cool, dhw, pos, neg, net, repeated)

    def _view_resolution(self) -> str:
        return self.cmb_view_res.currentData() or "monthly"

    def _view_period(self):
        data = self.cmb_period.currentData()
        return PERIOD_ALL if data in (None, PERIOD_ALL) else int(data)

    def _show(self) -> str:
        """What the chart shows: "building", "ground" or "both" (a ground load: "ground")."""
        if self._kind != demand_model.KIND_BUILDING:
            return "ground"
        if self.btn_show_building.isChecked():
            return "building"
        if self.btn_show_ground.isChecked():
            return "ground"
        return "both"

    def _fill_view_combos(self, reset=False):
        """The resolutions at or above the data's own and the periods of the data; the
        choice is kept unless ``reset`` (then: the data's own resolution, year 1)."""
        found = self._resolution()
        old_res = self.cmb_view_res.currentData()
        old_period = self.cmb_period.currentData()
        names = {
            "hourly": self.tr("Hourly"),
            "daily": self.tr("Daily"),
            "monthly": self.tr("Monthly"),
            "annual": self.tr("Annual"),
        }
        if found is None:
            options, own = ["monthly"], "monthly"
        else:
            own = demand_model.RESOLUTION_OF_HOURS[int(found[0])]
            options = [r for r in _VIEW_ORDER if demand_model.VIEW_RESOLUTIONS[r] >= int(found[0])]
        periods = []
        if found is None:
            periods.append((1, self.tr("One year")))
        else:
            stored = int(found[1])
            years = int(self._plant_years() or stored)
            if stored == 1:
                periods.append((1, self.tr("One year")))
                count = years
            elif self._repeat_on() and 2 <= stored < years:
                count = years
            else:
                count = stored
            if stored > 1:
                periods += [(y, self.tr("Year %1").replace("%1", str(y))) for y in range(1, count + 1)]
            if count > 1:
                periods.append((PERIOD_ALL, self.tr("Whole simulation")))
        self.cmb_view_res.blockSignals(True)
        self.cmb_period.blockSignals(True)
        try:
            self.cmb_view_res.clear()
            for name in options:
                self.cmb_view_res.addItem(names[name], name)
            keep = old_res if (not reset and old_res in options) else own
            self.cmb_view_res.setCurrentIndex(max(0, self.cmb_view_res.findData(keep)))
            self.cmb_period.clear()
            for data, text in periods:
                self.cmb_period.addItem(text, data)
            index = self.cmb_period.findData(old_period) if not reset else -1
            self.cmb_period.setCurrentIndex(index if index >= 0 else 0)
        finally:
            self.cmb_view_res.blockSignals(False)
            self.cmb_period.blockSignals(False)
        usable = found is not None
        self.cmb_view_res.setEnabled(usable and len(options) > 1)
        self.cmb_period.setEnabled(usable and len(periods) > 1)
        self._sync_table_year()

    def _sync_show_buttons(self, reset=False):
        """Show: building and ground load for a building load, only the ground load for a
        ground load; the default is "Both" (a building load) after a new profile."""
        building = self._kind == demand_model.KIND_BUILDING
        self.btn_show_building.setVisible(building)
        self.btn_show_both.setVisible(building)
        for button in (self.btn_show_building, self.btn_show_ground, self.btn_show_both):
            button.setEnabled(self._has_profile())
        changed = building != self._show_building_data
        self._show_building_data = building
        self.grp_show.blockSignals(True)
        if not building:
            self.btn_show_ground.setChecked(True)
        elif reset or changed:
            self.btn_show_both.setChecked(True)
        self.grp_show.blockSignals(False)

    def _sync_table_year(self):
        """The stored year the monthly table shows: the Period's year (a repeated year shows
        the year it repeats)."""
        period = self._view_period()
        stored = self._stored_years()
        year = 1 if period == PERIOD_ALL else int(period)
        self._table_year = max(0, min(year, stored) - 1)

    def _on_view_changed(self, *_):
        """Another resolution or period: the chart and the table (the data is not touched)."""
        if self._updating:
            return
        self._sync_table_year()
        self._refresh_table()
        self._refresh_view()

    def _on_show_toggled(self, _button, checked):
        if checked and not self._updating:
            self._refresh_view()

    # ------------------------------------------------------------------ load data card
    def _date_text(self, iso) -> str:
        """An import date (ISO) as the app language writes it."""
        try:
            day = _dt.date.fromisoformat(str(iso))
        except (TypeError, ValueError):
            return str(iso or "")
        if i18n.normalize(settings.get("language")) == "de":
            return day.strftime("%d.%m.%Y")
        return day.isoformat()

    def _update_data_card(self):
        """The data lines of the Load data card (read-only) and the resolution note."""
        origin = self._origin()
        record = self._record or {}
        found = self._resolution()
        source, res, kind, muted = "", "", "", ""
        if origin == "file":
            name = record.get("file") or os.path.basename(str(self.imported_path or ""))
            if record.get("sheet"):
                source = table_import.fill(self.tr("%1 · sheet „%2“"), name, record["sheet"])
            else:
                source = name
        elif origin == "template":
            source = self._template_text(record)
        elif origin == "table":
            source = self.tr("Monthly table (entered values)")
        elif origin == "saved":
            source = self.tr("Saved profile: %1 values").replace("%1", str(len(self.imported_values)))
        else:
            source = self.tr("No load data yet: import a file, use a template or type the monthly energies in the table.")
        if found is not None:
            hours, years = int(found[0]), int(found[1])
            if origin == "file" and record.get("resolution") == "annual" and record.get("curve"):
                res = self.tr("Annual values (spread with „%1“)").replace("%1", template_title(record["curve"]))
            else:
                res = {
                    1: self.tr("Hourly values"),
                    24: self.tr("Daily values"),
                    timestep.MONTH_HOURS: self.tr("Monthly values"),
                }[hours]
            if years == 1:
                span = self.tr("1 year (used for every operating year)")
            else:
                span = self.tr("%1 years").replace("%1", str(years))
            res = f"{res} · {span}"
        if self._has_profile():
            if self._kind == demand_model.KIND_BUILDING:
                kind = self.tr("Building load: %1").replace("%1", ", ".join(self._building_parts_names()))
            else:
                kind = self.tr("Ground load: extraction and injection")
        if origin == "file" and isinstance(record.get("columns"), dict) and record.get("columns"):
            columns = ", ".join(
                f"{demand_import.role_name(role, self._kind) or role} = „{header}“"
                for role, header in record["columns"].items()
            )
            muted = table_import.fill(self.tr("Columns: %1 · unit %2 · imported %3"), columns, record.get("unit") or "", self._date_text(record.get("date")))
        elif self._has_profile() and self._record is None and origin in ("file", "saved"):
            muted = self.tr("Saved before the import assistant: the resolution follows from the number of values.")
        for label, text in (
            (self.lbl_data_source, source),
            (self.lbl_data_res, res),
            (self.lbl_data_kind, kind),
            (self.lbl_data_muted, muted),
        ):
            label.setText(text)
            label.setVisible(bool(text))
        self.lbl_data_source.setToolTip(str(self.imported_path or "") if origin == "file" else "")
        self.box_table_kind.setVisible(origin in ("none", "table"))
        self.chk_repeat.setEnabled(self._partial_years() is not None)
        self._show_resolution()

    def _template_text(self, record) -> str:
        """"Template: Residential building", with "(own distribution)" when its monthly
        distribution was edited (batch P1, V-01a)."""
        name = template_title(self._template_name or record.get("template"))
        if record.get("edited") is True:
            return self.tr("Template: %1 (own distribution)").replace("%1", name)
        return self.tr("Template: %1").replace("%1", name)

    def _building_parts_names(self) -> list:
        """The parts of a building load: heating, cooling, hot water (from the import's
        columns, else from the data)."""
        record = self._record or {}
        columns = record.get("columns") if isinstance(record.get("columns"), dict) else None
        if record.get("origin") == "file" and columns:
            roles = set(columns)
            heat = bool(roles & {"heat", "net"})
            cool = bool(roles & {"cool", "net"})
            dhw = "dhw" in roles
        else:
            values = np.asarray(self.imported_values, dtype=float)
            split = self._split()
            heat = bool(np.any(split[0] > 0)) if split is not None else bool(np.any(values > 0))
            cool = bool(np.any(split[1] > 0)) if split is not None else bool(np.any(values < 0))
            dhw = self._profile_dhw is not None
        names = []
        if heat:
            names.append(self.tr("heating"))
        if cool:
            names.append(self.tr("cooling"))
        if dhw:
            names.append(self.tr("hot water"))
        return names

    def _show_resolution(self):
        """The note on the stored profile: the calculation steps, leap years, the repeated
        years, or why the length is no profile."""
        if not self._has_profile():
            self.lbl_resolution.hide()
            return
        found = self._resolution()
        plant = self._plant_years()
        count = len(self.imported_values)
        if found is None:
            # calendar years with 29 February in some of them: the run's message (how to fix it)
            text = timestep.mixed_leap_message(count, plant) or self.tr("%1 values: a load profile needs 8760 hourly, 365 daily or 12 monthly values per year (8784 or 366 in a leap year).").replace("%1", str(count))
            state = "warn"
        else:
            hours, years = found
            parts = []
            if hours != 1:
                parts.append(self.tr("The calculation runs in steps of at least %1.").replace("%1", time_step_select.step_label(hours)))
            leap = timestep.guess_leap_resolution(count, years)
            if leap is not None:
                # the run drops 29 February (with a set-up note); the profile is kept as imported
                used = len(timestep.guess_drop_leap_day(self.imported_values, years)[0])
                if leap[1] == 1:
                    extra = self.tr("Leap year: 29 February is dropped, the calculation uses %1 values.")
                else:
                    extra = self.tr("Leap years: 29 February is dropped in each year, the calculation uses %1 values.")
                parts.append(extra.replace("%1", str(used)))
            text = " ".join(parts) + self._repeat_sentence(plant, years)
            text = text.strip()
            # 2 to N - 1 of the N operating years: the run needs the last year repeated
            short = self._partial_years() is not None and not self._repeat_on()
            state = "warn" if short else ""
        self.lbl_resolution.setText(text)
        _polish(self.lbl_resolution, state)
        self.lbl_resolution.setVisible(bool(text))

    def _repeat_sentence(self, plant, covered):
        """How the stored years are copied across the system's operating years: one year
        every year; 2 to N - 1 years with their last year repeated when that option is on
        (else: the calculation needs all years)."""
        if not plant or int(plant) <= 1:
            return ""
        plant = int(plant)
        if covered == 1:
            sentence = self.tr("The first year's load is repeated %1 times over the simulation.")
            return " " + sentence.replace("%1", str(plant))
        if self._partial_years() is None:
            return ""
        covered = int(covered)
        if not self._repeat_on():
            sentence = self.tr("The system runs %1 years: tick 'Repeat the last year' or import data for all years.")
            return " " + sentence.replace("%1", str(plant))
        if plant - covered == 1:
            sentence = self.tr("The last year is repeated for year %1.")
            return " " + sentence.replace("%1", str(plant))
        sentence = self.tr("The last year is repeated for years %1 to %2.")
        return " " + sentence.replace("%1", str(covered + 1)).replace("%2", str(plant))

    def _on_repeat_toggled(self, *_):
        """"Repeat the last year" ticked or not: the notes, the view and the load check."""
        if self._updating:
            return
        self._profile_changed(fill_totals=False)

    # ------------------------------------------------------------------ conversion card
    def _on_kind_toggled(self, _button, checked):
        """The load type of typed values (or none yet) changed."""
        if not checked or self._updating:
            return
        building = not self.rad_ground.isChecked()
        self._kind = demand_model.KIND_BUILDING if building else demand_model.KIND_GROUND
        if self._record is not None and self._record.get("origin") == "table":
            self._record = {**self._record, "kind": self._kind}
        self._profile_changed(fill_totals=False)

    def _set_kind(self, kind):
        """Show the load type ``kind`` in the radios (no reactions)."""
        ground = kind == demand_model.KIND_GROUND
        self._kind = demand_model.KIND_GROUND if ground else demand_model.KIND_BUILDING
        self.grp_source.blockSignals(True)
        (self.rad_ground if ground else self.rad_building).setChecked(True)
        self.grp_source.blockSignals(False)

    def _on_cooling_clicked(self, _button):
        """The user chose a cooling type: it is written from now on (C22)."""
        if self._cooling_mode() != self._cooling_initial:
            self._cooling_key = True
            self._legacy_cooling = False
            self._sync_cooling_widgets()

    def _on_cooling_toggled(self, _button, checked):
        if checked and not self._updating:
            self._sync_cooling_widgets()
            self._on_conversion_changed()

    def _sync_cooling_widgets(self):
        """EER for the chiller (and both), the share for both, the free-cooling temperature
        for free cooling (and both); the conversion fields only for a building load."""
        building = self._kind == demand_model.KIND_BUILDING
        self.box_building.setVisible(building)
        self.lbl_ground_data.setVisible(not building)
        mode = self._cooling_mode()
        self.inp_eer.setEnabled(mode in ("active", "mixed"))
        self.inp_free_share.setEnabled(mode == "mixed")
        self.inp_grenz.setEnabled(mode in ("passive", "mixed"))
        self.lbl_legacy.setVisible(building and self._legacy_cooling)
        self._show_no_cooling_note()

    def _data_cooling_mwh(self) -> float:
        """The cooling energy of year 1 in the load data [MWh] (whatever the cooling type;
        0 without a profile)."""
        if not self._has_profile():
            return 0.0
        found = demand_model.data_cooling_mwh(self._model_demand(peaks=False), self._plant_years())
        return float(found) if found is not None else 0.0

    def _show_no_cooling_note(self):
        """"No cooling" with cooling in the load data: a note that it is not used (V-10a)."""
        text = ""
        if self._cooling_off():
            cooling = self._data_cooling_mwh()
            if cooling > 0.0:
                text = self.tr("The load data contains %1 MWh/a of cooling. With No cooling it is not passed to the ground; choose a cooling type to use it.").replace("%1", f"{cooling:.1f}")
        self.lbl_no_cooling.setText(text)
        self.lbl_no_cooling.setVisible(bool(text))

    def _cooling_for_new_data(self) -> str:
        """After new load data (an import or a template; batch P1, V-10a): building data
        without cooling selects "No cooling" (written); data with cooling while "No
        cooling" is selected switches to free cooling and returns the sentence that says
        so ("" otherwise).  A stored demand is never relabelled on loading."""
        if self._kind != demand_model.KIND_BUILDING or not self._has_profile():
            return ""
        has_cooling = self._data_cooling_mwh() > 0.0
        mode = self._cooling_mode()
        if not has_cooling and mode != demand_model.NO_COOLING:
            new, text = demand_model.NO_COOLING, ""
        elif has_cooling and mode == demand_model.NO_COOLING:
            new = demand_model.DEFAULT_COOLING_MODE
            text = self.tr("The new load data contains cooling: the cooling type is set to Free cooling (passive). Choose another type under Conversion to ground load if needed.")
        else:
            return ""
        self.grp_cooling.blockSignals(True)
        self._cool_buttons[new].setChecked(True)
        self.grp_cooling.blockSignals(False)
        self._cooling_key = True
        self._legacy_cooling = False
        self._sync_cooling_widgets()
        return text

    def _sync_dhw(self, *_):
        """Hot water switched or its source chosen: its fields, then the conversion."""
        self._sync_dhw_widgets()
        self._on_conversion_changed()

    def _sync_dhw_widgets(self):
        """Hot water is optional: its fields follow the switch and the source ("From the
        file" only with a hot-water column)."""
        on = self.chk_dhw.isChecked()
        has_file = self._profile_dhw is not None or self.rad_dhw_profile.isChecked()
        self.rad_dhw_profile.setVisible(has_file)
        columns = (self._record or {}).get("columns")
        header = columns.get("dhw") if isinstance(columns, dict) else None
        if header:
            self.rad_dhw_profile.setText(self.tr("From the file („%1“)").replace("%1", str(header)))
        else:
            self.rad_dhw_profile.setText(self.tr("From the file"))
        self.box_dhw.setEnabled(on)
        self.inp_dhw_tot.setEnabled(on and self._dhw_source() == "total")
        self.inp_dhw_cop.setEnabled(on)
        # "Heating peaks include hot water" only while hot water is on (V-05b)
        self.chk_peak_dhw.setVisible(on)

    def _on_dhw_source_toggled(self, _button, checked):
        if checked:
            self._sync_dhw()

    def _on_conversion_changed(self, *_):
        """A conversion input changed: the marks, notes, the result, the view and the
        load check follow (the data is not touched)."""
        if self._updating:
            return
        self._mark_demand_fields()
        self._update_cop_monthly_label()
        self._update_result_line()
        self._refresh_table()
        self._refresh_view()
        self._check_loads()

    def edit_monthly_cop(self):
        """Twelve COP / EER values (:class:`MonthlyCopDialog`)."""
        dlg = MonthlyCopDialog(
            self,
            monthly=self._cop_monthly_on,
            cop_values=self._cop_monthly,
            eer_values=self._eer_monthly,
            cop=self.inp_cop.text(),
            eer=self.inp_eer.text(),
        )
        if dlg.exec() != int(QDialog.DialogCode.Accepted):
            return
        self.set_monthly_cop(dlg.monthly, dlg.cop_values, dlg.eer_values)

    def set_monthly_cop(self, on, cop_values=None, eer_values=None):
        """Use twelve COP / EER values (``on``) or the single ones; the texts are kept."""
        self._cop_monthly_on = bool(on)
        if cop_values is not None:
            self._cop_monthly = MonthlyCopDialog._twelve(cop_values)
        if eer_values is not None:
            self._eer_monthly = MonthlyCopDialog._twelve(eer_values)
        self._on_conversion_changed()

    def _update_cop_monthly_label(self):
        """"Monthly COP 3.9–5.2" (and the EER) while monthly values are used, or what is
        wrong with them."""
        if not self._cop_monthly_on or self._kind != demand_model.KIND_BUILDING:
            self.lbl_cop_monthly.hide()
            return
        problem = self._monthly_problem()
        if problem:
            self.lbl_cop_monthly.setText(problem)
            _polish(self.lbl_cop_monthly, "error")
        else:
            conv = demand_model.conversion(self._model_demand(peaks=False))
            text = self.tr("Monthly COP %1").replace("%1", _span(conv.cop_monthly))
            if conv.cooling_mode in ("active", "mixed"):
                text += " · " + self.tr("Monthly EER %1").replace("%1", _span(conv.eer_monthly))
            self.lbl_cop_monthly.setText(text)
            _polish(self.lbl_cop_monthly, "")
        self.lbl_cop_monthly.show()

    def _monthly_problem(self) -> str:
        """What is wrong with the monthly COP / EER values ("" when valid or not used)."""
        if not self._cop_monthly_on:
            return ""
        code = demand_model.conversion_problem({
            "source": demand_model.KIND_BUILDING,
            demand_model.COOLING_MODE_KEY: self._cooling_mode(),
            demand_model.COP_MODE_KEY: "monthly",
            demand_model.COP_MONTHLY_KEY: list(self._cop_monthly),
            demand_model.EER_MONTHLY_KEY: list(self._eer_monthly),
        })
        if code == "cop":
            return self.tr("The COP must be 1 or more.")
        if code == "eer":
            return self.tr("The EER must be greater than 0.")
        return ""

    def _update_result_line(self):
        """The ground load of year 1 as the run uses it (net per time step)."""
        text = ""
        if self._series() is not None:
            info = demand_model.summary(self._model_demand(), self._plant_years())
            ext, inj = info.annual.get("extraction"), info.annual.get("injection")
            if ext is not None and inj is not None:
                text = self.tr("Ground, year 1: extraction %1 · injection %2 MWh/a").replace("%1", f"{ext:.1f}").replace("%2", f"{inj:.1f}")
        self.lbl_result.setText(text)
        self.lbl_result.setVisible(bool(text))
        self.tip_result.setVisible(bool(text))
        self.rule_result.setVisible(bool(text))

    # ------------------------------------------------------------------ hot water
    def _dhw_demand(self) -> dict:
        """The hot-water inputs of the form as the demand state has them."""
        demand = {
            "dhw": self.chk_dhw.isChecked(),
            "dhw_total": self.inp_dhw_tot.text(),
            "dhw_cop": self.inp_dhw_cop.text(),
            demand_model.DHW_SOURCE_KEY: self._dhw_source(),
        }
        if self._profile_dhw is not None:
            demand[demand_model.DHW_PROFILE_KEY] = self._profile_dhw
        if self._has_profile():
            demand["profile_values"] = self.imported_values
        return demand

    def _dhw_levels(self):
        """``(total, COP)`` levels of the hot-water fields for :func:`mark_input`: "" when
        valid or hot water is off, "empty" or "invalid" (a total below 0, a COP below 1,
        hot water from the file that does not fit the profile)."""
        if not self.chk_dhw.isChecked():
            return "", ""
        total = ""
        if self._dhw_source() == "total":
            total = classify_number(self.inp_dhw_tot.text(), positive=False)
            if not total and gui_adapter.safe_float(self.inp_dhw_tot.text()) < 0:
                total = "invalid"
        cop = classify_number(self.inp_dhw_cop.text())
        if not cop and gui_adapter.safe_float(self.inp_dhw_cop.text()) < 1:
            cop = "invalid"
        return total, cop

    def _dhw_profile_problem(self) -> bool:
        """Hot water from the file is on but its values do not fit the profile."""
        if not self.chk_dhw.isChecked() or self._dhw_source() != "profile":
            return False
        demand = self._dhw_demand()
        demand["dhw_cop"] = "1"  # the COP is checked on its own
        return demand_model.conversion_problem(demand) == "dhw_profile"

    def _mark_dhw_fields(self):
        """Mark the hot-water fields and show the note; returns their levels."""
        levels = list(self._dhw_levels())
        mark_input(self.inp_dhw_tot, levels[0])
        mark_input(self.inp_dhw_cop, levels[1])
        if self._dhw_profile_problem():
            levels.append("invalid")
        self._show_dhw_note()
        return levels

    def _show_dhw_note(self, *_):
        """Under the hot-water fields: what is wrong with them, else the hot water's power
        or energy and the part from the ground, and how it joins the ground load."""
        label = self.lbl_dhw_note
        total_level, cop_level = self._dhw_levels()
        state = ""
        demand = self._dhw_demand()
        if self._dhw_profile_problem():
            text, state = self.tr("The hot-water values from the file do not fit the load profile: import the file again or use the annual total."), "error"
        elif total_level == "empty":
            text, state = self.tr("Enter the annual hot-water total."), "warn"
        elif total_level:
            text, state = self.tr("The hot-water total must be a number of 0 or more."), "error"
        elif cop_level == "empty":
            text, state = self.tr("Enter the hot-water COP."), "warn"
        elif cop_level:
            text, state = self.tr("The hot-water COP must be a number of 1 or more."), "error"
        elif not self.chk_dhw.isChecked():
            text = ""
        elif self._dhw_source() == "profile":
            text = self._dhw_profile_text()
        else:
            building = demand_model.dhw_building_w(demand)
            ground = demand_model.dhw_ground_w(demand)
            if building is None or ground is None:
                text = ""
            else:
                text = self.tr("Spread evenly over the year: %1 kW, of which %2 kW (%3 MWh/a) from the ground.").replace("%1", f"{building / 1e3:.2f}").replace("%2", f"{ground / 1e3:.2f}").replace("%3", f"{ground * timestep.HOURS_PER_YEAR / 1e6:.1f}")
        if text and not state:
            if self._kind == demand_model.KIND_GROUND:
                extra = self.tr("It is added to the imported ground load (net value per time step).")
            else:
                extra = self.tr("Ground load per time step: the profile converted with COP / EER plus this hot water (net value).")
            text += " " + extra
        label.setText(text)
        label.setVisible(bool(text))
        _polish(label, state)

    def _dhw_profile_text(self) -> str:
        """Hot water from the file: its energy in year 1 and the part from the ground."""
        series = self._series()
        if series is None or series.dhw is None:
            return ""
        demand = self._dhw_demand()
        ground = demand_model.dhw_ground_w(demand, len(self.imported_values))
        if ground is None:
            return ""
        years = self._plant_years()
        ground = timestep.guess_drop_leap_day(np.asarray(ground, dtype=float), years)[0]
        first = slice(0, series.per_year)
        building_mwh = float(np.sum(series.dhw[first])) * series.hours / 1e6
        ground_mwh = float(np.sum(ground[first])) * series.hours / 1e6
        return self.tr("From the file: %1 MWh/a in year 1, of which %2 MWh/a from the ground.").replace("%1", f"{building_mwh:.1f}").replace("%2", f"{ground_mwh:.1f}")

    # ------------------------------------------------------------------ chart
    def _chart_title(self) -> str:
        origin = self._origin()
        record = self._record or {}
        if origin == "template":
            source = self._template_text(record)
        elif origin == "file":
            source = record.get("file") or os.path.basename(str(self.imported_path or ""))
        elif origin == "table":
            source = self.tr("Monthly table (entered values)")
        else:
            source = self.tr("Saved profile")
        return f"{source} · {self.cmb_view_res.currentText()} · {self.cmb_period.currentText()}"

    def _refresh_view(self):
        """The totals line, the chart and the load table of the view."""
        self._update_totals_line()
        self._draw_profile()
        self._refresh_profile_table()

    def _draw_profile(self):
        """Draw the view of the stored profile; a hint without one."""
        self.figure.clear()
        self.figure.patch.set_facecolor("#FFFFFF")
        ax = self.figure.add_subplot(111)
        ax.set_facecolor("#FFFFFF")
        handles = []
        if not self._has_profile():
            ax.text(0.5, 0.5, self.tr("No load profile loaded.\nImport data or enter the monthly energies in the table."), ha="center", va="center", color="#64748B", fontsize=chart_pt(12))
            ax.axis("off")
        else:
            view = self._view()
            if view is None:
                handles = self._draw_raw(ax)
            elif view.resolution == "annual":
                handles = self._draw_annual(ax, view)
            else:
                handles = self._draw_values(ax, view)
        self._legend_handles = list(handles)
        self._place_legend(ax, handles)
        self.canvas.draw()

    def _place_legend(self, ax, handles):
        """The legend between the title and the plot: the window shows the top of the chart
        first (below the plot, a tall chart hid it).  As many columns (at most 4) as fit the
        chart's width; the title moves up by the legend's height."""
        if not handles:
            return
        size = chart_pt(8)
        renderer = self.canvas.get_renderer()
        room = 0.96 * self.figure.get_figwidth() * self.figure.dpi
        for ncols in range(min(len(handles), 4), 0, -1):
            legend = ax.legend(
                handles=handles, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncols=ncols,
                frameon=False, fontsize=size, borderaxespad=0.3, columnspacing=1.6,
            )
            box = legend.get_window_extent(renderer)
            if box.width <= room:
                break
        pad = box.height * 72.0 / self.figure.dpi + 0.3 * size + 2
        ax.set_title(ax.get_title(), fontsize=chart_pt(11), pad=pad)

    def _on_chart_resized(self, _event):
        """Another chart width: the legend's columns (and the title above it) again."""
        if self._legend_handles and self.figure.axes:
            self._place_legend(self.figure.axes[0], self._legend_handles)

    def _style_axes(self, ax):
        ax.grid(True, axis="y", linestyle="-", color="#EEEEEE")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)

    def _year_ticks(self, ax, view, buckets):
        """The operating years under the middle of each year (every few years for many) on
        the x axis of a view over more than one year."""
        years = max(1, buckets // view.per_year)
        step = max(1, int(np.ceil(years / 10)))
        ticks = list(range(0, years, step))
        ax.set_xticks([(tick + 0.5) * view.per_year - 0.5 for tick in ticks])
        ax.set_xticklabels([str(view.first_year + tick) for tick in ticks])
        for edge in range(1, years):
            ax.axvline(edge * view.per_year - 0.5, color="#E2E8F0", linewidth=0.6, zorder=0)
        ax.set_xlabel(self.tr("Operating year"), fontsize=chart_pt(10))

    def _draw_values(self, ax, view):
        """Hourly lines or daily / monthly steps: building heating (+ hot water) red and
        cooling blue (solid; with "Both" a light area under the ground load's lines), the
        ground load dashed (hourly / daily: the net per step; monthly: extraction and
        injection).  Returns the legend handles."""
        show = self._show()
        building = show in ("building", "both")
        ground = show in ("ground", "both")
        both = building and ground
        resolution = view.resolution
        steps = resolution != "hourly"
        buckets = view.ground_pos.size
        dense = buckets > 400
        width = 0.5 if dense else 1.4
        ax.axhline(0, color=_ZERO_COLOR, linewidth=0.6, zorder=1)
        dhw_on = view.dhw is not None
        # one year of hours or days: numbered from 1 (several years: the years are labelled)
        x0 = 1.0 if resolution in ("hourly", "daily") and view.years == 1 else 0.0

        def points(values):
            if steps:
                return _steps(_quiet_zeros(values))
            y = _quiet_zeros(values)
            return np.arange(y.size, dtype=float), y

        def plot(values, color, style="-", zorder=2):
            x, y = points(values)
            ax.plot(x + x0, y, color=color, linewidth=width, linestyle=style, zorder=zorder)

        def light(values, color):
            """The building load under the ground load's lines (Both): a light area; with
            many values light lines (an area of steps narrower than a pixel is too faint)."""
            if dense:
                plot(values, _tint(color), zorder=1.5)
                return
            x, y = points(values)
            ax.fill_between(x + x0, 0.0, y, color=color, alpha=_AREA_ALPHA, linewidth=0, zorder=0.8)

        if building:
            heat = view.heat + (view.dhw if dhw_on else 0.0)
            draw = light if both else plot
            draw(heat, _HEAT_COLOR)
            draw(-view.cool, _COOL_COLOR)
        if ground:
            if view.ground_net is not None and not steps:
                x, positive, negative = _sign_parts(view.ground_net)
                dashed = dict(linewidth=width, linestyle=_GROUND_DASH, zorder=2)
                ax.plot(x + x0, negative, color=_COOL_COLOR, **dashed)
                ax.plot(x + x0, positive, color=_HEAT_COLOR, **dashed)
            elif view.ground_net is not None:
                dashed = dict(linewidth=width, linestyle=_GROUND_DASH, zorder=2)
                net = view.ground_net
                parts = (
                    (np.where(net >= 0, net, np.nan), _HEAT_COLOR),
                    (np.where(net <= 0, net, np.nan), _COOL_COLOR),
                )
                for part, color in parts:
                    x, y = _steps(part)
                    ax.plot(x + x0, y, color=color, **dashed)
            else:
                plot(view.ground_pos, _HEAT_COLOR, _GROUND_DASH)
                plot(-view.ground_neg, _COOL_COLOR, _GROUND_DASH)
        if view.repeated_from is not None:
            ax.axvspan(
                view.repeated_from - 0.5 + x0,
                buckets - 0.5 + x0,
                color=_REPEAT_COLOR,
                alpha=0.18,
                linewidth=0,
                zorder=0,
            )
        if both:
            # one entry per drawn part, as the bars of the annual view
            heat_text = self.tr("Building: heating + hot water") if dhw_on else self.tr("Building: heating")
            filled = dict(alpha=_AREA_ALPHA, linewidth=0)
            dashed = dict(linewidth=1.6, linestyle=_GROUND_DASH)
            handles = [
                Patch(facecolor=_HEAT_COLOR, label=heat_text, **filled),
                Patch(facecolor=_COOL_COLOR, label=self.tr("Building: cooling"), **filled),
                Line2D([], [], color=_HEAT_COLOR, label=self.tr("Ground: extraction"), **dashed),
                Line2D([], [], color=_COOL_COLOR, label=self.tr("Ground: injection"), **dashed),
            ]
        else:
            if show == "ground":
                labels = (self.tr("Extraction"), self.tr("Injection"))
            else:
                labels = (self.tr("Heating"), self.tr("Cooling"))
            handles = [
                Line2D([], [], color=_HEAT_COLOR, linewidth=1.6, label=labels[0]),
                Line2D([], [], color=_COOL_COLOR, linewidth=1.6, label=labels[1]),
            ]
            if building:
                text = self.tr("Building load incl. hot water") if dhw_on else self.tr("Building load")
                handles.append(Line2D([], [], color=_STYLE_COLOR, linewidth=1.2, label=text))
            else:
                text = self.tr("Ground load incl. hot water") if dhw_on else self.tr("Ground load")
                style = dict(color=_STYLE_COLOR, linewidth=1.2, linestyle=_GROUND_DASH)
                handles.append(Line2D([], [], label=text, **style))
        peak_handles, x_first = self._draw_peaks(ax, view, show)
        handles += peak_handles
        if view.repeated_from is not None:
            handles.append(Patch(facecolor=_REPEAT_COLOR, alpha=0.35, label=self.tr("Last year repeated")))
        ylabel = {
            "hourly": self.tr("mean power (kW)"),
            "daily": self.tr("mean power per day (kW)"),
            "monthly": self.tr("mean power per month (kW)"),
        }[resolution]
        ax.set_ylabel(ylabel, fontsize=chart_pt(11))
        ax.set_title(self._chart_title(), fontsize=chart_pt(11))
        if view.years > 1:
            self._year_ticks(ax, view, buckets)
        elif resolution == "monthly":
            ax.set_xticks(range(12))
            ax.set_xticklabels([month_name(m)[:3] for m in range(1, 13)])
        elif resolution == "daily":
            ax.set_xlabel(self.tr("Day of the year"), fontsize=chart_pt(10))
        else:
            ax.set_xlabel(self.tr("Hour of the year"), fontsize=chart_pt(10))
        ax.set_xlim(min(-0.5, x_first - 0.2) + x0, buckets - 0.5 + x0)
        self._style_axes(ax)
        return handles

    def _draw_annual(self, ax, view):
        """Bars per operating year [MWh]: the building's heating (+ hot water) and cooling,
        the ground's extraction and injection (hatched); the repeated years shaded."""
        show = self._show()
        building = show in ("building", "both")
        ground = show in ("ground", "both")
        x = view.first_year + np.arange(view.ground_pos.size)
        width = 0.38 if (building and ground) else 0.6
        shift = width / 2 if (building and ground) else 0.0
        handles = []
        ax.axhline(0, color=_ZERO_COLOR, linewidth=0.6, zorder=1)
        dhw_on = view.dhw is not None
        if building:
            heat = view.heat + (view.dhw if dhw_on else 0.0)
            text = self.tr("Building: heating + hot water") if dhw_on else self.tr("Building: heating")
            handles.append(
                ax.bar(x - shift, heat, width, color=_HEAT_COLOR, alpha=0.85, label=text)
            )
            handles.append(ax.bar(x - shift, -view.cool, width, color=_COOL_COLOR, alpha=0.85, label=self.tr("Building: cooling")))
        if ground:
            handles.append(ax.bar(x + shift, view.ground_pos, width, color=_HEAT_COLOR, alpha=0.35, hatch="///", edgecolor=_HEAT_COLOR, label=self.tr("Ground: extraction")))
            handles.append(ax.bar(x + shift, -view.ground_neg, width, color=_COOL_COLOR, alpha=0.35, hatch="///", edgecolor=_COOL_COLOR, label=self.tr("Ground: injection")))
        if view.repeated_from is not None:
            ax.axvspan(
                view.first_year + view.repeated_from - 0.5,
                x[-1] + 0.5,
                color=_REPEAT_COLOR,
                alpha=0.18,
                linewidth=0,
                zorder=0,
            )
            handles.append(Patch(facecolor=_REPEAT_COLOR, alpha=0.35, label=self.tr("Last year repeated")))
        ax.set_ylabel(self.tr("energy per year (MWh)"), fontsize=chart_pt(11))
        ax.set_xlabel(self.tr("Operating year"), fontsize=chart_pt(10))
        ax.set_title(self._chart_title(), fontsize=chart_pt(11))
        if x.size <= 12:
            ax.set_xticks(x)
        self._style_axes(ax)
        return handles

    def _draw_raw(self, ax):
        """A stored profile of a length no resolution describes: its values as they are
        (the note in the Load data card says why it cannot be used)."""
        values = np.asarray(self.imported_values, dtype=float).ravel()
        x, positive, negative = _sign_parts(values)
        width = 0.5 if values.size > 400 else 1.4
        ax.axhline(0, color=_ZERO_COLOR, linewidth=0.6, zorder=1)
        ax.plot(x, negative / 1e3, color=_COOL_COLOR, linewidth=width, zorder=2)
        ax.plot(x, positive / 1e3, color=_HEAT_COLOR, linewidth=width, zorder=2)
        ax.set_ylabel(self.tr("mean power (kW)"), fontsize=chart_pt(11))
        ax.set_title(self.tr("Saved profile: %1 values").replace("%1", str(values.size)), fontsize=chart_pt(11))
        self._style_axes(ax)
        return []

    def _draw_peaks(self, ax, view, show):
        """The peaks of the monthly table on a monthly view of monthly data: ▲ red for
        heating, ▼ blue for cooling, at their month (shifted by their position) and at the
        height of the peak [kW]; the building load's peaks filled, the ground load's (P*:
        the conversion and the hot water included, :func:`demand_model.peak_factors`)
        hollow next to the building load, filled when the ground load is shown alone.
        Returns ``(legend handles, smallest x)``."""
        if view.resolution != "monthly" or self._table_kind() != "monthly":
            return [], 0.0
        peaks = self.month_table.peaks()
        if not any(peaks[kind] for kind in monthly_table.KINDS):
            return [], 0.0
        months = view.ground_pos.size
        first_month = 12 * (view.first_year - 1)
        try:
            g_heat, g_cool, dhw_ground = demand_model.peak_factors(
                self._model_demand(), first_month + months
            )
        except ValueError:
            return [], 0.0
        dhw_ground = np.asarray(dhw_ground, dtype=float).ravel()
        dhw_building = view.dhw if view.dhw is not None else np.zeros(months)
        # batch P1 (V-05b): a heating peak that includes the hot water is drawn as entered
        # (no hot water added), its heating part P - D is converted on the ground side
        included = self._peaks_include_dhw()
        dhw_in_peak = np.zeros(12)
        if included:
            included_w = demand_model.peak_dhw_source_w(self._model_demand(), first_month + months)
            dhw_in_peak = np.asarray(included_w, dtype=float).ravel()

        def month_value(values, absolute):
            if values.size == 12:
                return float(values[absolute % 12])
            return float(values[min(absolute, values.size - 1)])

        building = show in ("building", "both")
        ground = show in ("ground", "both")
        handles, x_first = [], 0.0
        for kind, color, marker, sign, factors in (
            ("heat", _HEAT_COLOR, "^", 1.0, g_heat),
            ("cool", _COOL_COLOR, "v", -1.0, g_cool),
        ):
            if kind == "cool" and self._cooling_off():
                continue  # "No cooling": the cooling peaks are not used (V-10a)
            xs, building_kw, ground_kw = [], [], []
            for month, peak in peaks[kind].items():
                power = parse_number(peak.power_w)
                if power is None or power <= 0:
                    continue
                try:
                    end = window_end_h(peak.position, peak.hours)
                except ValueError:
                    end = timestep.MONTH_HOURS
                offset = end / timestep.MONTH_HOURS - 0.5
                for i in range(int(month) - 1, months, 12):
                    absolute = first_month + i
                    add = month_value(dhw_ground, absolute)
                    xs.append(i + offset)
                    part = power
                    own = sign * power
                    if kind == "heat" and included:
                        part = power - month_value(dhw_in_peak, absolute)
                    elif kind == "heat":
                        own += dhw_building[i] * 1e3
                    building_kw.append(own / 1e3)
                    ground_kw.append((sign * float(factors[absolute % 12]) * part + add) / 1e3)
            if not xs:
                continue
            x_first = min(x_first, min(xs))
            style = dict(linestyle="None", marker=marker, markersize=7, zorder=4)
            if building:
                ax.plot(xs, building_kw, color=color, **style)
            if ground:
                face = "none" if building else color
                ax.plot(xs, ground_kw, markeredgecolor=color, markerfacecolor=face, **style)
            if kind == "cool":
                label = self.tr("Peak load (cooling)")
            elif view.dhw is not None:
                # V-05a: the marker includes the hot water, as the bars "heating + hot water"
                label = self.tr("Peak load (heating + hot water)")
            else:
                label = self.tr("Peak load (heating)")
            handles.append(Line2D([], [], color=color, label=label, **style))
        return handles, x_first

    def _year_energies(self):
        """``(year, {heat, cool, dhw, extraction, injection})`` [MWh] of the Period's year
        (year 1 for the whole simulation), None without a series."""
        series = self._series()
        if series is None:
            return None
        period = self._view_period()
        year = 1 if period == PERIOD_ALL else int(period)
        year, _count, arrays = self._selection(series, "annual", year)
        out = {}
        for name in ("heat", "cool", "dhw"):
            values = arrays[name]
            if values is None:
                out[name] = None
            else:
                out[name] = float(demand_model.energies(values, series.hours, "annual")[0][0])
        ext, inj = demand_model.energies(arrays["ground"], series.hours, "annual")
        out["extraction"], out["injection"] = float(ext[0]), float(inj[0])
        return year, out

    def _update_totals_line(self):
        """"Year k — building: heating … | ground: extraction …" above the chart."""
        found = self._year_energies()
        if found is None:
            self.lbl_totals.setText("")
            return
        year, e = found

        def mwh(key):
            return "–" if e.get(key) is None else f"{e[key]:.1f}"

        if self._kind == demand_model.KIND_BUILDING:
            text = table_import.fill(self.tr("Year %1 — building: heating %2 · cooling %3 · hot water %4 MWh | ground: extraction %5 · injection %6 MWh"), year, mwh("heat"), mwh("cool"), mwh("dhw"), mwh("extraction"), mwh("injection"))
        else:
            text = table_import.fill(self.tr("Year %1 — ground: extraction %2 · injection %3 MWh"), year, mwh("extraction"), mwh("injection"))
        self.lbl_totals.setText(text)

    # ------------------------------------------------------------------ tables
    def _use_month_table(self) -> bool:
        """The monthly table for the months of one year (and with no or no usable profile),
        else the load table."""
        if self._table_kind() in ("none", "other"):
            return True
        return self._view_resolution() == "monthly" and self._view_period() != PERIOD_ALL

    def _refresh_profile_table(self):
        """The load table of the view (the rows Export writes), when it is shown."""
        month = self._use_month_table()
        shown = self.btn_table.isChecked()
        self.month_table.setVisible(shown and month)
        self.profile_table.setVisible(shown and not month)
        if month or not shown:
            return
        try:
            headers, rows = demand_export.table_rows(
                self._model_demand(),
                resolution=self._view_resolution(),
                period=self._view_period(),
                years=self._plant_years(),
            )
        except ValueError:
            self.profile_table.clear()
            return
        title = f"{self.cmb_view_res.currentText()} · {self.cmb_period.currentText()}"
        self.profile_table.set_table(headers, rows, title, self.tr("%1 rows").replace("%1", str(len(rows))))

    def _table_kind(self) -> str:
        """What the monthly table shows: "none" (no profile: direct entry), "monthly",
        "blocks" (hourly or daily data, read-only) or "other" (a length that is no
        profile)."""
        if not self._has_profile():
            return "none"
        found = self._resolution()
        if found is None:
            return "other"
        return "monthly" if int(found[0]) == timestep.MONTH_HOURS else "blocks"

    def _energies_editable(self) -> bool:
        """The table's energies can be typed: with no profile (direct entry) or for monthly
        values of one year."""
        kind = self._table_kind()
        return kind == "none" or (kind == "monthly" and len(self.imported_values) == 12)

    def _table_demand(self) -> dict:
        """The stored profile and the table's peaks as a demand dict
        (:mod:`gui.core.monthly_table`): no profile keys without a profile."""
        demand = {
            "source": self._source(),
            monthly_table.PEAKS_KEY: monthly_table.peaks_value(self.month_table.peaks()),
            # batch P1: "No cooling" skips the cooling peaks (V-10a); the hot water a heating
            # peak includes is subtracted in the rules and the base load (V-05b)
            demand_model.COOLING_MODE_KEY: self._cooling_mode(),
            **self._dhw_demand(),
        }
        if self.chk_peak_dhw.isChecked():
            demand[demand_model.PEAK_DHW_KEY] = True
        if self._has_profile():
            demand["profile_values"] = self.imported_values
            split = self._split()
            if split is not None:
                demand["profile_heat"], demand["profile_cool"] = split
        return demand

    def _table_dhw_w(self, years: int):
        """The hot water D [W] the heating peaks include in the 12 months of the shown year
        (V-05b; None when the peaks do not include it: the table's header and base load
        follow)."""
        if not self._peaks_include_dhw():
            return None
        n = 12 * max(1, int(years))
        values = demand_model.peak_dhw_source_w(self._table_demand(), n)
        values = np.asarray(values, dtype=float).ravel()
        if values.size == 12:
            return values
        first = 12 * max(0, int(self._table_year))
        part = values[first:first + 12]
        return part if part.size == 12 else values[:12]

    def _table_blocks(self, year=0):
        """``{kind: (energy [MWh], highest power [W])}`` of each 730-h block of stored year
        ``year`` (0 = the first) of hourly or daily data (as calculated: a leap year
        without 29 February), source side; None when the values do not make a year."""
        found = self._resolution()
        if found is None or int(found[0]) not in (1, 24):
            return None
        hours = int(found[0])
        values = timestep.guess_drop_leap_day(self.imported_values, self._plant_years())[0]
        per_year = timestep.HOURS_PER_YEAR // hours
        year = max(0, min(int(year), max(1, values.size // per_year) - 1))
        part = np.asarray(values[year * per_year:(year + 1) * per_year], dtype=float)
        hourly = np.repeat(part, hours)
        if hourly.size != timestep.HOURS_PER_YEAR:
            return None
        blocks = hourly.reshape(12, timestep.MONTH_HOURS)
        heat, cool = np.clip(blocks, 0.0, None), np.clip(-blocks, 0.0, None)
        return {
            "heat": (heat.sum(axis=1) / 1e6, heat.max(axis=1)),
            "cool": (cool.sum(axis=1) / 1e6, cool.max(axis=1)),
        }

    def _refresh_table(self, *_):
        """Show the stored profile, the peaks, their problems and the notes in the monthly
        table."""
        table = self.month_table
        kind = self._table_kind()
        source = self._source()
        heat = cool = blocks = None
        years, mode = 1, "none"
        if kind == "monthly":
            mode = "monthly"
            years = max(1, len(self.imported_values) // 12)
            self._table_year = min(max(self._table_year, 0), years - 1)
            heat, cool = monthly_table.year_means(self._table_demand(), self._table_year)
        elif kind in ("blocks", "other"):
            mode, blocks = "blocks", self._table_blocks(self._table_year)
        editable = kind in ("none", "monthly")
        # the "MWh | %" switch is the table's own (a view, not saved; V-01b)
        table.set_view(
            source=source,
            mode=mode,
            heat_w=heat,
            cool_w=cool,
            blocks=blocks,
            years=years,
            year=self._table_year,
            energies_editable=self._energies_editable(),
            peaks_editable=editable,
            dhw_w=self._table_dhw_w(years) if mode == "monthly" or kind == "none" else None,
            cool_enabled=not self._cooling_off(),
        )
        demand = self._table_demand()
        years_run = self._plant_years()
        problems = monthly_table.problems(demand, years_run) if editable else []
        table.set_problems(problems, source)
        notes, state = [], ""
        if problems:
            notes.append(monthly_table.peak_problem(demand, years_run))
            state = "error"
        if kind in ("blocks", "other"):
            notes.append(self.tr("Hourly data contains its peaks: the table only shows the energy and the highest power of each month (730 h)."))
            if monthly_table.has_peaks(demand):
                notes.append(self.tr("The peak loads entered are kept while this window is open, but they are not saved or used with hourly or daily data."))
                state = state or "warn"
        if kind == "none" and self._has_table_values():
            notes.append(self.tr("This project has values in the old monthly table (without units). They are not used; enter the monthly energies in the monthly table."))
            state = state or "warn"
        # the hot-water sentence (dropped in batch P1, back in batch P3, PE-16)
        if self.chk_dhw.isChecked() and not self._dhw_problem_any():
            if self._dhw_source() == "profile":
                notes.append(self.tr("Domestic hot water from the file is added to the ground load per time step; it is not part of this table."))
            else:
                ground = demand_model.dhw_ground_w(self._dhw_demand())
                if ground is not None:
                    notes.append(self.tr("Domestic hot water (%1 kW, constant) is added to every hour of the ground load, base and peak alike; it is not part of this table.").replace("%1", f"{ground / 1e3:.2f}"))
        table.set_note("\n".join(notes), state)

    def _dhw_problem_any(self) -> bool:
        return any(self._dhw_levels()) or self._dhw_profile_problem()

    def _sync_table_visibility(self):
        """Show the chart by default (the Table button switches to the table); reset only
        when the kind of data changed."""
        default = False
        if default != self._table_default:
            self._table_default = default
            self.btn_table.blockSignals(True)
            self.btn_table.setChecked(default)
            self.btn_table.blockSignals(False)

    def _toggle_table(self, checked):
        """The table button switches between the table and the chart."""
        self.table_box.setVisible(bool(checked))
        self.chart_frame.setVisible(not checked)
        self._refresh_profile_table()

    def _on_table_year(self, year):
        """Another stored year in the table's own year selector (hidden): the Period follows."""
        index = self.cmb_period.findData(int(year) + 1)
        if index >= 0:
            self.cmb_period.setCurrentIndex(index)

    def _on_peaks_edited(self):
        """A peak, its duration or position was edited: written on save, checked, drawn."""
        self._peaks_dirty = True
        self._refresh_table()
        self._update_profile_note()
        self._refresh_view()
        self._check_loads()

    def _ensure_split(self):
        """The stored profile with heating and cooling kept apart (from the sign parts when
        it has no split); a one-year monthly profile of zeros when there is none (direct
        entry)."""
        if not self._has_profile():
            self.imported_values = np.zeros(12, dtype=float)
            self._profile_heat = np.zeros(12, dtype=float)
            self._profile_cool = np.zeros(12, dtype=float)
            return
        self.imported_values = np.array(self.imported_values, dtype=float).ravel()
        split = self._split()
        if split is None:
            values = self.imported_values
            self._profile_heat = np.where(values > 0.0, values, 0.0)
            self._profile_cool = np.where(values < 0.0, -values, 0.0)
        else:
            self._profile_heat = np.array(split[0], dtype=float)
            self._profile_cool = np.array(split[1], dtype=float)

    def _entered_values(self):
        """The profile now holds values typed in the table: no template, no file; the
        record says so (``{"origin": "table", "kind": …}``)."""
        self._template_name = None
        self.imported_path = None
        self._record = {"origin": "table", "kind": self._kind}
        self._record_key = True

    def _on_energy_edited(self, kind, month, mean):
        """An energy typed in the table (``mean`` [W] of ``month`` 1..12): the month's
        heating or cooling, and its net value; the other months keep their stored values.
        A 0 typed while there is no profile creates nothing (batch P1, ROB-08: a table of
        zeros is no load profile)."""
        if not self._energies_editable():
            self._refresh_table()
            return
        if not self._has_profile() and not float(mean) > 0.0:
            self._refresh_table()
            return
        self._ensure_split()
        i = int(month) - 1
        part = self._profile_heat if kind == "heat" else self._profile_cool
        part[i] = float(mean)
        self.imported_values[i] = self._profile_heat[i] - self._profile_cool[i]
        self._entered_values()
        self._profile_changed()

    def _on_total_edited(self, kind, value):
        """A new annual energy [MWh] in the Year row: the twelve months of that type are
        scaled (their distribution is kept)."""
        if not self._energies_editable():
            self._refresh_table()
            return
        heat, cool = monthly_table.year_means(self._table_demand(), 0)
        part = heat if kind == "heat" else cool
        old = float(np.sum(monthly_table.energy_mwh(part)))
        if value is None or value < 0 or not old > 0:
            self._refresh_table()
            if value is not None and value >= 0 and not old > 0:
                QMessageBox.information(self, self.tr("Monthly table"), self.tr("This load type has no energy to distribute yet: enter the monthly energies first."))
            return
        self._ensure_split()
        target = self._profile_heat if kind == "heat" else self._profile_cool
        target *= float(value) / old
        self.imported_values = self._profile_heat - self._profile_cool
        self._entered_values()
        self._profile_changed()

    def _template_peaks(self, powers, hours, heat_w, cool_w) -> list:
        """Set a template's peaks: ``powers`` ``{kind: W}`` (the filled fields), each in
        every month with energy of that type where the rules hold.  The template replaces
        all peaks (batch P1, PE-11a): a type without a field gets none, also when it had
        peaks before.  The rules are checked with the form's hot water and cooling type
        (V-05b, V-10a).  Returns the texts of the months skipped (month and reason)."""
        trial = {kind: {} for kind in monthly_table.KINDS}
        for kind, power in (powers or {}).items():
            means = heat_w if kind == "heat" else cool_w
            trial[kind] = {
                month: MonthPeak(float(power), int(hours), DEFAULT_PEAK_POSITION)
                for month in range(1, 13)
                if means[month - 1] > 0
            }
        source = self._source()
        demand = {
            **self._dhw_demand(),
            demand_model.COOLING_MODE_KEY: self._cooling_mode(),
            "source": source,
            "profile_values": np.asarray(heat_w, dtype=float) - np.asarray(cool_w, dtype=float),
            "profile_heat": heat_w,
            "profile_cool": cool_w,
            monthly_table.PEAKS_KEY: monthly_table.peaks_value(trial),
        }
        if self.chk_peak_dhw.isChecked():
            demand[demand_model.PEAK_DHW_KEY] = True
        found = monthly_table.problems(demand) if any(trial.values()) else []
        skipped = {(p.kind, p.month) for p in found}
        peaks = {
            kind: {m: p for m, p in trial[kind].items() if (kind, m) not in skipped}
            for kind in monthly_table.KINDS
        }
        self.month_table.set_peaks(peaks)
        self._peaks_dirty = True
        texts, seen = [], set()
        for problem in found:
            if (problem.kind, problem.month) not in seen:
                seen.add((problem.kind, problem.month))
                texts.append(monthly_table.problem_text(problem, source))
        return texts

    # ------------------------------------------------------------------ import
    def import_from_file(self):
        """Choose a file and say once what it holds (:class:`ImportAssistant`)."""
        start = paths.data_dir()
        if self.imported_path and os.path.isdir(os.path.dirname(str(self.imported_path))):
            start = os.path.dirname(str(self.imported_path))
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import load profile"), start, self.tr("Load data (*.csv *.txt *.xlsx *.xlsm *.xls);;All files (*)"))
        if not path:
            return
        assistant = ImportAssistant(
            self, path=path, years=self._plant_years(), previous=self._record
        )
        if assistant.exec() != int(QDialog.DialogCode.Accepted):
            return
        result = assistant.result()
        if result is None:
            return
        removed = self.apply_import(result)
        messages = list(result.messages)
        if removed:
            messages.append(self.tr("The peak loads of the previous load data were removed. Enter them again in the monthly table if they still apply."))
        if self.import_note:
            messages.append(self.import_note)
        if messages:
            QMessageBox.information(self, self.tr("Import"), "\n\n".join(messages))

    def import_from_template(self):
        """Build one year of monthly loads from a load curve and the annual totals
        (:class:`TemplateDialog`), with optional peaks.  The template replaces the load data
        and the peak loads (batch P1, PE-11a)."""
        dlg = TemplateDialog(self, kind=self._kind, peak_dhw=self._peaks_include_dhw())
        if dlg.exec() != int(QDialog.DialogCode.Accepted) or dlg.result is None:
            return
        self.apply_import(dlg.result)
        split = self._split()
        if split is not None:
            heat_w, cool_w = split
        else:
            values = np.asarray(self.imported_values, dtype=float)
            heat_w, cool_w = np.where(values > 0, values, 0.0), np.where(values < 0, -values, 0.0)
        skipped = self._template_peaks(dlg.powers, dlg.hours, heat_w, cool_w)
        self._profile_changed(fill_totals=False)
        messages = []
        if skipped:
            messages.append(self.tr("No peak was set in these months:") + "\n" + "\n".join(skipped))
        if self.import_note:
            messages.append(self.import_note)
        if messages:
            QMessageBox.information(self, self.tr("Template"), "\n\n".join(messages))

    def apply_import(self, result, keep_peaks=False) -> bool:
        """Use the demand keys of an import or a template
        (:class:`gui.core.demand_import.ImportResult`; a None value removes a key): the
        profile, its load type and where it came from replace the old ones; a hot-water
        column switches hot water on from the file; the view starts again at the data's own
        resolution.

        Batch P1: new load data replaces the peak loads of the monthly table (PE-11b): they
        are removed unless ``keep_peaks``; returns True when there were peaks.  The cooling
        type follows the new building data (V-10a, :meth:`_cooling_for_new_data`); the
        sentence for the user, if any, is :attr:`import_note`."""
        removed = False
        if not keep_peaks:
            had = monthly_table.peaks_value(self.month_table.peaks()) is not None
            raw = self._peaks_key and not self._peaks_dirty and bool(self._peaks_raw)
            removed = had or raw
            self.month_table.set_peaks({kind: {} for kind in monthly_table.KINDS})
            self._peaks_dirty = True
        self.month_table.clear_entries()
        keys = result.keys
        self._updating = True
        try:
            self._set_kind(keys.get("source"))
            self.imported_values = np.asarray(keys.get("profile_values") or [], dtype=float).ravel()
            heat, cool = keys.get("profile_heat"), keys.get("profile_cool")
            if heat is not None and cool is not None:
                self._profile_heat = np.asarray(heat, dtype=float).ravel()
                self._profile_cool = np.asarray(cool, dtype=float).ravel()
            else:
                self._profile_heat = self._profile_cool = None
            self.imported_path = keys.get("profile_path")
            self._template_name = keys.get("template_name") or None
            self._resolution_saved = keys.get("resolution")
            self.chk_repeat.setChecked(bool(keys.get(gui_adapter.REPEAT_LAST_YEAR_KEY)))
            dhw = keys.get(demand_model.DHW_PROFILE_KEY)
            self._profile_dhw = None if dhw is None else np.asarray(dhw, dtype=float).ravel()
            if keys.get(demand_model.DHW_SOURCE_KEY) == "profile" and self._profile_dhw is not None:
                self.rad_dhw_profile.setVisible(True)
                self.rad_dhw_profile.setChecked(True)
            else:
                self.rad_dhw_total.setChecked(True)
            if keys.get("dhw") is True:
                self.chk_dhw.setChecked(True)
            record = keys.get(demand_model.IMPORT_KEY)
            self._record = copy.deepcopy(record) if isinstance(record, dict) else None
            self._record_key = self._record is not None
        finally:
            self._updating = False
        self.import_note = self._cooling_for_new_data()
        self._sync_cooling_widgets()
        self._sync_dhw_widgets()
        self._profile_changed(reset_view=True)
        return removed

    def _profile_changed(self, *, reset_view=False, fill_totals=True):
        """A new profile (or a new reading of it): the data card, the totals, the view, the
        monthly table, the notes and the load check."""
        if fill_totals:
            self._fill_totals()
        self._update_data_card()
        self._fill_view_combos(reset=reset_view)
        self._sync_show_buttons(reset=reset_view)
        self._sync_cooling_widgets()
        self._sync_table_visibility()
        self.table_box.setVisible(self.btn_table.isChecked())
        self.chart_frame.setVisible(not self.btn_table.isChecked())
        self._refresh_table()
        self._mark_demand_fields()
        self._update_cop_monthly_label()
        self._update_result_line()
        self._refresh_view()
        self._check_loads()
        has = self._resolution() is not None
        self.act_export_csv.setEnabled(has)
        self.act_export_xlsx.setEnabled(has)
        self.act_export_chart.setEnabled(self._has_profile())
        self.btn_export.setEnabled(self._has_profile())

    def _fill_totals(self):
        """Heating (positive) and cooling (negative) energy of the first year [MWh/a], as
        text for ``total_heating`` / ``total_cooling``.  A template keeps heating and
        cooling apart, so its totals are the ones entered, also in a month that has both."""
        found = self._resolution()
        if found is None:  # unsupported length: no totals (the note says why)
            self._totals = {key: "" for key in _TOTAL_KEYS}
            return
        split = self._split()
        if split is not None:
            heat_wh = timestep.year_energy_wh(split[0], found[0])[0]
            cool_wh = timestep.year_energy_wh(-np.asarray(split[1]), found[0])[1]
        else:
            # the first year as calculated: a leap year without 29 February
            values = timestep.guess_drop_leap_day(self.imported_values, self._plant_years())[0]
            heat_wh, cool_wh = timestep.year_energy_wh(values, found[0])
        self._totals = {
            "total_heating": f"{heat_wh / 1e6:.1f}",
            "total_cooling": f"{abs(cool_wh) / 1e6:.1f}",
        }

    def _check_loads(self, *_):
        """The ground loads per metre of borehole (the system's boreholes × its depth)
        outside their typical range: a yellow note below the totals, the totals line
        marked (:mod:`gui.core.plausibility`); never blocking.  Only for a system with a
        fixed length: not for one that is only optimized."""
        states = getattr(self._host, "array_states", None) or {}
        options = states.get("options") or {}
        depth = gui_adapter.safe_float((states.get("config") or {}).get("depth"))
        count = plausibility.borehole_count(states, optimization=False)
        found, text = [], ""
        optimized_only = options.get("optimierung") and not options.get("simulation")
        if self._has_profile() and depth and depth > 0 and count and not optimized_only:
            trial = dict(states)
            trial["demand"] = self.collect_state()
            try:
                stats = plausibility.ground_load_stats(trial, self._plant_years())
            except ValueError:  # peaks that break a rule (the monthly table shows them)
                stats = None
            found = plausibility.load_findings(stats, count * depth)
            if found:
                text = plausibility.load_note(stats, count, depth, found)
        self.lbl_load_note.setText(text)
        self.lbl_load_note.setVisible(bool(text))
        _polish(self.lbl_totals, "warn" if text else "")
        self.lbl_totals.setToolTip(text)

    # ------------------------------------------------------------------ export
    def _csv_style(self) -> str:
        """The CSV style of the app language: "de" (";" and a decimal comma) or "en"."""
        return "de" if i18n.normalize(settings.get("language")) == "de" else "en"

    def export_table(self, path, *, style=None):
        """Write the table of the view (resolution and period, both sides) to ``path``: an
        Excel workbook for ``.xlsx`` (sheets "Load profile", "Monthly values", "Settings"),
        else CSV in ``style`` ("de" or "en"; default: the app language).  Returns ``path``;
        raises ValueError without a profile and OSError when the file cannot be written."""
        demand = self._model_demand()
        view = {
            "resolution": self._view_resolution(),
            "period": self._view_period(),
            "years": self._plant_years(),
        }
        if os.path.splitext(str(path))[1].lower() == ".xlsx":
            return demand_export.write_xlsx(path, demand_export.workbook(demand, **view))
        headers, rows = demand_export.table_rows(demand, **view)
        delimiter, decimal = demand_export.CSV_STYLES[style or self._csv_style()]
        return demand_export.write_csv(path, headers, rows, delimiter=delimiter, decimal=decimal)

    def export_chart(self, path):
        """Save the chart as shown to ``path`` (PNG at 200 dpi, SVG or PDF by the
        extension).  Returns ``path``."""
        return demand_export.save_chart(self.figure, path)

    def _export_csv(self):
        project, system = self._names()
        german = self.tr("CSV, German (; and decimal comma) (*.csv)")
        english = self.tr("CSV, English (, and decimal point) (*.csv)")
        start = demand_export.default_path(project, system, self._view_resolution(), "csv")
        chosen = german if self._csv_style() == "de" else english
        path, selected = QFileDialog.getSaveFileName(self, self.tr("Export the table"), start, ";;".join((german, english)), chosen)
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        style = "de" if selected == german else "en"
        self._write_export(lambda: self.export_table(path, style=style), path, chart=False)

    def _export_xlsx(self):
        project, system = self._names()
        start = demand_export.default_path(project, system, self._view_resolution(), "xlsx")
        path, _ = QFileDialog.getSaveFileName(self, self.tr("Export the table"), start, demand_export.file_filter("xlsx"))
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        self._write_export(lambda: self.export_table(path), path, chart=False)

    def _export_chart(self):
        project, system = self._names()
        start = demand_export.default_path(project, system, self._view_resolution(), "png")
        path, selected = QFileDialog.getSaveFileName(self, self.tr("Export the chart"), start, demand_export.file_filter("chart"))
        if not path:
            return
        if os.path.splitext(path)[1].lower().lstrip(".") not in demand_export.CHART_FORMATS:
            ext = next((e for e in demand_export.CHART_FORMATS if f"*.{e}" in str(selected)), "png")
            path += f".{ext}"
        self._write_export(lambda: self.export_chart(path), path, chart=True)

    def _write_export(self, write, path, *, chart):
        """Write with a wait cursor; say where the file is, or why it could not be written."""
        title = self.tr("Export the chart") if chart else self.tr("Export the table")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            write()
        # the writers (files, csv, openpyxl, Matplotlib) raise many kinds: all are shown
        except Exception as exc:  # pylint: disable=broad-exception-caught
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, title, demand_export.failed_text(exc))
            return
        QApplication.restoreOverrideCursor()
        QMessageBox.information(self, title, demand_export.saved_text(path, chart=chart))

    # ------------------------------------------------------------------ state
    @staticmethod
    def _is_new(data) -> bool:
        """A demand without load data (C22): no profile, no file, no template, no number in
        the old table, no total."""
        if data.get("profile_values") or data.get("profile_path") or data.get("template_name"):
            return False
        if gui_adapter.demand_table_has_values(data):
            return False
        return not any(str(data.get(key) or "").strip() for key in _TOTAL_KEYS)

    def load_state(self, data):
        """Populate the UI from a previously saved dictionary.

        What is not edited is written back as it was loaded (:meth:`collect_state`): the
        old monthly table, the peaks of the monthly table, the totals and the T2 keys."""
        data = data or {}
        self._updating = True
        try:
            self._table_key = "table_data" in data
            self._table_raw = copy.deepcopy(data.get("table_data"))
            self._table_data = data.get("table_data", []) or []
            self._peaks_key = monthly_table.PEAKS_KEY in data
            self._peaks_raw = copy.deepcopy(data.get(monthly_table.PEAKS_KEY))
            self._peaks_dirty = False
            self.month_table.set_peaks(monthly_table.read_peaks(data))
            self._totals_keys = {key for key in _TOTAL_KEYS if key in data}
            # as the old total fields showed them: a value that is not "true" shows as ""
            self._totals = {key: str(data[key]) if data.get(key) else "" for key in self._totals_keys}
            self._resolution_saved = data.get("resolution")
            self._new_demand = self._is_new(data)
            if data.get("profile_values"):
                self._load_profile_state(data)
            self.chk_repeat.setChecked(gui_adapter.repeat_last_year_on(data))
            if data.get("source") == "ground":
                self._set_kind(demand_model.KIND_GROUND)
            elif data.get("source") == "building":
                self._set_kind(demand_model.KIND_BUILDING)
            if data.get("cop"):
                self.inp_cop.setText(str(data["cop"]))
            if data.get("eer"):
                self.inp_eer.setText(str(data["eer"]))
            # "hp_technology" and "cooling" of older projects (never used by the
            # calculation) are not read; the next save leaves them out.
            mode = data.get(demand_model.COOLING_MODE_KEY)
            if mode in demand_model.COOLING_MODES:
                self._cooling_key, self._legacy_cooling = True, False
            elif self._new_demand:
                mode = demand_model.DEFAULT_COOLING_MODE
                self._cooling_key, self._legacy_cooling = True, False
            else:
                mode = demand_model.LEGACY_COOLING_MODE
                self._cooling_key, self._legacy_cooling = False, True
            self._cooling_initial = mode
            self._cool_buttons[mode].setChecked(True)
            if data.get(demand_model.FREE_SHARE_KEY) not in (None, ""):
                self.inp_free_share.setText(str(data[demand_model.FREE_SHARE_KEY]))
            self._cop_monthly_on = demand_model.cop_mode_of(data) == "monthly"
            self._cop_monthly = MonthlyCopDialog._twelve(data.get(demand_model.COP_MONTHLY_KEY))
            self._eer_monthly = MonthlyCopDialog._twelve(data.get(demand_model.EER_MONTHLY_KEY))
            if data.get("limit_temperature"):
                self.inp_grenz.setText(str(data["limit_temperature"]))
            if "dhw" in data:
                self.chk_dhw.setChecked(bool(data.get("dhw")))
            if data.get("dhw_total"):
                self.inp_dhw_tot.setText(str(data["dhw_total"]))
            if data.get("dhw_cop"):
                self.inp_dhw_cop.setText(str(data["dhw_cop"]))
            profile = data.get(demand_model.DHW_PROFILE_KEY)
            self._profile_dhw = None
            if profile is not None:
                try:
                    self._profile_dhw = np.asarray(profile, dtype=float).ravel()
                except (TypeError, ValueError):
                    self._profile_dhw = None
            if demand_model.dhw_source_of(data) == "profile":
                self.rad_dhw_profile.setVisible(True)
                self.rad_dhw_profile.setChecked(True)
            else:
                self.rad_dhw_total.setChecked(True)
            record = data.get(demand_model.IMPORT_KEY)
            self._record_key = demand_model.IMPORT_KEY in data
            self._record = copy.deepcopy(record) if isinstance(record, dict) else None
            # batch P1 (V-05b): what the heating peaks are; a stored demand without the key
            # keeps "the hot water is added", a new one starts with the default
            self._peak_dhw_key = demand_model.PEAK_DHW_KEY in data
            if self._peak_dhw_key:
                included = data.get(demand_model.PEAK_DHW_KEY) is True
            elif self._new_demand:
                included = bool(demand_model.PEAK_DHW_INCLUDED_DEFAULT)
            else:
                included = False
            self.chk_peak_dhw.setChecked(included)
        finally:
            self._updating = False
        self.month_table.clear_entries()
        self._sync_cooling_widgets()
        self._sync_dhw_widgets()
        self._profile_changed(reset_view=True, fill_totals=False)

    def _load_profile_state(self, data):
        """The saved profile of ``data``, exactly as stored, and where it came from."""
        self.imported_values = np.asarray(data["profile_values"], dtype=float).ravel()
        self.imported_path = data.get("profile_path")
        self._template_name = data.get("template_name") or None
        split = gui_adapter.profile_split(data, self.imported_values.size)
        if split is not None:
            self._profile_heat, self._profile_cool = split

    def _resolution_key(self):
        """The display key ``resolution`` of the stored profile ("hourly_1", "daily_sim",
        …); the loaded one for a length no resolution describes."""
        found = self._resolution()
        if found is None:
            return self._resolution_saved if self._has_profile() or self._resolution_saved else None
        name = demand_model.RESOLUTION_OF_HOURS[int(found[0])]
        return f"{name}_{'1' if int(found[1]) == 1 else 'sim'}"

    def collect_state(self):
        """Return the values currently entered in the form.

        A loaded demand comes back as it was until it is edited: the old monthly table
        (``table_data``) only when it was loaded, exactly as loaded; a total only when it
        was loaded or has a value; the peaks of the monthly table (``monthly_peaks``) as
        loaded until a peak is edited, else only when a peak is set, and never with hourly
        or daily data; heating and cooling (``profile_heat`` / ``profile_cool``) only when
        kept apart.  The T2 keys are written sparsely (see the module text); the view is
        never part of it."""
        state = {}
        if self._table_key:
            state["table_data"] = copy.deepcopy(self._table_raw)
        state.update(
            {"source": self._source(), "cop": self.inp_cop.text(), "eer": self.inp_eer.text()}
        )
        for key in _TOTAL_KEYS:
            text = self._totals.get(key, "")
            if key in self._totals_keys or text:
                state[key] = text
        mode = self._cooling_mode()
        if self._cooling_key:
            state[demand_model.COOLING_MODE_KEY] = mode
        if mode == "mixed":
            state[demand_model.FREE_SHARE_KEY] = self.inp_free_share.text()
        if self._cop_monthly_on:
            state[demand_model.COP_MODE_KEY] = "monthly"
            state[demand_model.COP_MONTHLY_KEY] = list(self._cop_monthly)
            state[demand_model.EER_MONTHLY_KEY] = list(self._eer_monthly)
        state.update({
            "limit_temperature": self.inp_grenz.text(),
            "dhw": self.chk_dhw.isChecked(),
            "dhw_total": self.inp_dhw_tot.text(),
            "dhw_cop": self.inp_dhw_cop.text(),
        })
        if self._dhw_source() == "profile":
            state[demand_model.DHW_SOURCE_KEY] = "profile"
            if self._profile_dhw is not None:
                state[demand_model.DHW_PROFILE_KEY] = self._profile_dhw.tolist()
        # batch P1 (V-05b): only when ticked or loaded with the key (absent = not included)
        if self.chk_peak_dhw.isChecked() or self._peak_dhw_key:
            state[demand_model.PEAK_DHW_KEY] = self.chk_peak_dhw.isChecked()
        resolution = self._resolution_key()
        if resolution:
            state["resolution"] = resolution
        # only while on (data for one year leaves it out): it is a run input then
        if self._repeat_on():
            state[gui_adapter.REPEAT_LAST_YEAR_KEY] = True
        if self._has_profile():
            state["profile_values"] = np.asarray(self.imported_values, dtype=float).tolist()
            state["profile_path"] = self.imported_path
            if self._template_name:
                state["template_name"] = self._template_name
            split = self._split()
            if split is not None:  # heating and cooling kept apart
                state["profile_heat"] = np.asarray(split[0], dtype=float).tolist()
                state["profile_cool"] = np.asarray(split[1], dtype=float).tolist()
        # the peaks of the monthly table: with no profile or a monthly one only
        if self._table_kind() in ("none", "monthly"):
            if self._peaks_key and not self._peaks_dirty:
                state[monthly_table.PEAKS_KEY] = copy.deepcopy(self._peaks_raw)
            else:
                peaks = monthly_table.peaks_value(self.month_table.peaks())
                if peaks is not None:
                    state[monthly_table.PEAKS_KEY] = peaks
        if self._record_key and self._record is not None:
            state[demand_model.IMPORT_KEY] = copy.deepcopy(self._record)
        return state

    # ------------------------------------------------------------------ validation
    def _mark_demand_fields(self, *_):
        """Mark the conversion fields (D5: a COP of 1 or more, an EER above 0 while the
        chiller is used, a share of 0 to 100 %) and the hot-water fields; returns the
        levels ("" when valid), a missing profile counts as "empty"."""
        levels = []
        building = self._kind == demand_model.KIND_BUILDING
        mode = self._cooling_mode()
        cop_level, cop_message = "", ""
        if building:
            cop_level = classify_number(self.inp_cop.text())
            if cop_level == "empty":
                cop_message = self.tr("Value is missing")
            elif cop_level or gui_adapter.safe_float(self.inp_cop.text()) < 1:
                cop_level, cop_message = "invalid", self.tr("The COP must be 1 or more.")
        mark_input(self.inp_cop, cop_level, cop_message)
        levels.append(cop_level)
        eer_level, eer_message = "", ""
        if building and mode in ("active", "mixed"):
            eer_level = classify_number(self.inp_eer.text())
            if eer_level == "empty":
                eer_message = self.tr("Value is missing")
            elif eer_level:
                eer_message = self.tr("Value must be greater than 0")
        mark_input(self.inp_eer, eer_level, eer_message)
        levels.append(eer_level)
        share_level, share_message = "", ""
        if building and mode == "mixed":
            share_level = classify_number(self.inp_free_share.text(), positive=False)
            value = gui_adapter.safe_float(self.inp_free_share.text())
            if share_level == "empty":
                share_message = self.tr("Value is missing")
            elif share_level or value is None or not 0 <= value <= 100:
                share_level, share_message = "invalid", self.tr("Enter a share from 0 to 100 %.")
        mark_input(self.inp_free_share, share_level, share_message)
        levels.append(share_level)
        if building and self._monthly_problem():
            levels.append("invalid")
        # the hot-water total and COP while hot water is on
        levels += self._mark_dhw_fields()
        if self._update_profile_note():
            levels.append("empty")
        return levels

    def _update_profile_note(self):
        """The note under the load data; True when nothing is entered (no profile, no peak
        and no value in the old monthly table): the window is not saved then.

        Peaks without energies, or only an old table, can be saved; the calculation needs
        a profile (the monthly energies of the table or an imported one), so the note says
        it is missing.
        """
        imported = self._has_profile()
        entered = self._has_table_values()
        entered = entered or monthly_table.peaks_value(self.month_table.peaks()) is not None
        missing = not imported and not entered
        text = "" if imported else self.tr("Load profile is missing")
        if imported and demand_model.load_is_zero(self._model_demand()):
            # batch P1 (ROB-08): saved, but the calculation refuses a load of zeros
            text = self.tr("The load profile has only zeros: enter the monthly energies or import a load profile.")
        self.lbl_profile_note.setVisible(bool(text))
        self.lbl_profile_note.setText(text)
        _polish(self.lbl_profile_note, "warn" if text else "")
        return missing

    def save_and_close(self):
        """Save the demand when the profile and the conversion values are valid and every
        cell of the monthly table is taken (batch P1: a cell with text that is no number or
        an emptied energy cell keeps the window open, the table shows why)."""
        levels = self._mark_demand_fields()
        if any(levels):
            return
        if self.month_table.entry_problems():
            self.btn_table.setChecked(True)
            return
        state = self.collect_state()
        self.data_saved.emit(state)
        self._form_snapshot = state
        self.take_snapshot()  # what is shown is saved now
        self.accept()

    def retranslateUi(self):  # noqa: N802 (Qt naming)
        """Update the texts made in code for the current language."""
        if not hasattr(self, "canvas"):
            return
        self.btn_table.setToolTip(self.tr("Show the table instead of the chart"))
        self._retranslate_menu()
        tips = (
            self.tip_data,
            self.tip_repeat,
            self.tip_conversion,
            self.tip_cooling,
            self.tip_grenz,
            self.tip_dhw,
            self.tip_peak_dhw,
            self.tip_result,
            self.tip_view_res,
        )
        for tip in tips:
            tip.refresh()
        self._sync_cooling_widgets()
        self._update_data_card()
        self._fill_view_combos()
        self._sync_dhw_widgets()
        self._refresh_table()
        self._mark_demand_fields()
        self._update_cop_monthly_label()
        self._update_result_line()
        self._refresh_view()
        self._check_loads()


__all__ = ["ThermalDemandDialog", "T2_KEYS", "PERIOD_ALL"]
