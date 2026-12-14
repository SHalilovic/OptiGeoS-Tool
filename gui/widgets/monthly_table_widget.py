# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The monthly table of the demand window (batch 13): energies and peak loads per month.

Thirteen rows (January … December and the year) and eleven columns: the month, then for
heating and for cooling the energy [MWh], the peak [kW], its duration [h], its position
in the month and the base load [kW] (calculated, read-only).  The heating columns sit
under a red caption and the cooling columns under a blue one, the colours of the chart;
the captions end in "– building load" or "– ground load", as the load source of the
window says.

The widget shows what the demand window gives it (:meth:`MonthlyTableWidget.set_view`):
the monthly means of one stored year, or for hourly / daily data the energy and the
highest power of each 730-h block (read-only).  It keeps the peaks itself
(:meth:`set_peaks` / :meth:`peaks`, the form of :func:`gui.core.monthly_table.read_peaks`)
and reports edits: :attr:`energy_edited` ``(kind, month, mean [W])``, :attr:`total_edited`
``(kind, annual energy [MWh])`` (batch T2: the Year row's energy is editable where the
months are; the window scales the twelve months of that type), :attr:`peaks_edited`,
:attr:`year_changed`.  Cells of a problem (:func:`gui.core.monthly_table.problems`) are red,
with the problem as their tooltip; a note line below the table shows the window's notes.
The demand window drives the shown year from its Period choice and hides the table's own
year selector (:meth:`MonthlyTableWidget.set_year_selector_visible`).

Numbers are shown with up to three decimals and read back only when a cell is edited, so
the stored values of an untouched month stay as they are.

Batch P1: cells are read with :func:`gui.core.numbers.parse_number` (ROB-16).  A cell with
text that is no number (or a negative energy) keeps the text, turns red with a tooltip and
is not taken; an energy cell that is emptied stays empty (it is not taken as 0: only a
typed 0 is 0, ROB-14) and is marked yellow while its load type has other months.  Those
cells are :meth:`MonthlyTableWidget.entry_problems` (the demand window does not save
then) and reported by :attr:`MonthlyTableWidget.entry_changed`.  "MWh | %" above the
table switches the energies to their shares of the year (read-only; the Year row keeps
the annual MWh; not saved, V-01b).  :meth:`MonthlyTableWidget.set_view` also takes the
hot water the heating peaks include (``dhw_w``, V-05b: the base load uses P - D, the header
says "Peak + hot water", the full name in its tooltip) and ``cool_enabled`` (False: "No
cooling", the cooling columns grey and read-only, V-10a).
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QButtonGroup,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.models.peaks import (
    DEFAULT_PEAK_HOURS,
    DEFAULT_PEAK_POSITION,
    MAX_PEAK_HOURS,
    PEAK_POSITIONS,
    base_load_w,
    month_name,
)
from gui.core import monthly_table, numbers
from gui.core.monthly_table import MonthPeak
from gui.widgets.info_tip import InfoTip, with_info

#: the colours of the chart: heating (extraction) and cooling (injection)
HEAT_COLOR = "#D32F2F"
COOL_COLOR = "#1565C0"
_GREY_TEXT = "#64748B"
_GREY_FILL = "#F1F5F9"
_YEAR_FILL = "#F8FAFC"
_ERROR_FILL = "#FFCDD2"
#: an emptied energy cell while its load type has other months (ROB-14)
_EMPTY_FILL = "#FEF3C7"

#: the load types of the table and the first column of each
KINDS = monthly_table.KINDS
_FIRST_COL = {"heat": 1, "cool": 6}
# the fields of a load type, as offsets from its first column
ENERGY, PEAK, HOURS, POSITION, BASE = range(5)
N_COLS = 11
YEAR_ROW = 12
N_ROWS = 13
#: the rows the table keeps at least (it scrolls below; batch P3, PE-16: the layout of
#: before batch P1 again, which had 7)
MIN_ROWS = 7
#: the lowest row height [px] (24 px as before batch P1; a larger font makes them higher)
ROW_MIN_H = 24


def column(kind: str, field: int) -> int:
    """The table column of ``field`` (:data:`ENERGY` … :data:`BASE`) of load type ``kind``."""
    return _FIRST_COL[kind] + field


def cell_of(col: int) -> Optional[tuple]:
    """``(kind, field)`` of a table column, None for the month column."""
    if col < 1 or col >= N_COLS:
        return None
    kind = "heat" if col < _FIRST_COL["cool"] else "cool"
    return kind, col - _FIRST_COL[kind]


def number_text(value, decimals: int = 3) -> str:
    """``value`` with up to ``decimals`` decimals and no trailing zeros ("" for None/NaN)."""
    if value is None:
        return ""
    value = float(value)
    if not math.isfinite(value):
        return ""
    text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def parse_number(text) -> Optional[float]:
    """A typed number (a decimal comma is accepted); None when it is blank or not a finite
    number (the one parser of the GUI, :func:`gui.core.numbers.parse_number`)."""
    return numbers.parse_number(text)[0]


def _valid_hours(hours) -> Optional[int]:
    """``hours`` as an int when it is a whole number from 1 to 729, else None."""
    if isinstance(hours, bool):
        return None
    value = parse_number(hours) if isinstance(hours, str) else hours
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value != round(value) or not 1 <= value <= MAX_PEAK_HOURS:
        return None
    return int(round(value))


class _HoursDelegate(QStyledItemDelegate):
    """A whole-number editor (1 to 729 h) for the duration cells."""

    def createEditor(self, parent, option, index):  # noqa: N802 (Qt API)
        editor = QSpinBox(parent)
        editor.setRange(1, MAX_PEAK_HOURS)
        editor.setSuffix(" h")
        return editor

    def setEditorData(self, editor, index):  # noqa: N802 (Qt API)
        hours = _valid_hours(index.data(Qt.ItemDataRole.EditRole))
        editor.setValue(hours if hours is not None else DEFAULT_PEAK_HOURS)

    def setModelData(self, editor, model, index):  # noqa: N802 (Qt API)
        editor.interpretText()
        model.setData(index, str(editor.value()), Qt.ItemDataRole.EditRole)


class _PositionDelegate(QStyledItemDelegate):
    """A drop-down (end / middle / start of the month) for the position cells; it writes
    the position's key (``Qt.UserRole``), the table writes the text."""

    def __init__(self, labels, parent=None):
        super().__init__(parent)
        self._labels = labels  # callable: {key: text in the app language}

    def createEditor(self, parent, option, index):  # noqa: N802 (Qt API)
        editor = QComboBox(parent)
        for key, text in self._labels().items():
            editor.addItem(text, key)
        return editor

    def setEditorData(self, editor, index):  # noqa: N802 (Qt API)
        key = index.data(Qt.ItemDataRole.UserRole)
        found = editor.findData(key if key in PEAK_POSITIONS else DEFAULT_PEAK_POSITION)
        editor.setCurrentIndex(max(found, 0))

    def setModelData(self, editor, model, index):  # noqa: N802 (Qt API)
        model.setData(index, editor.currentData(), Qt.ItemDataRole.UserRole)


class _Table(QTableWidget):
    """The table: it would like to show all its rows (:meth:`MonthlyTableWidget._fit_height`
    sets the maximum height to them)."""

    def sizeHint(self):  # noqa: N802 (Qt API)
        hint = super().sizeHint()
        full = self.maximumHeight()
        return QSize(hint.width(), full if full < 10000 else hint.height())


class _CaptionBar(QWidget):
    """The red heating and the blue cooling caption, each over its five columns."""

    def __init__(self, table: QTableWidget, parent=None):
        super().__init__(parent)
        self._table = table
        self.labels = {}
        for kind, color in (("heat", HEAT_COLOR), ("cool", COOL_COLOR)):
            label = QLabel(self)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet(
                f"QLabel {{ color: {color}; font-weight: 700; background: transparent; "
                f"border-bottom: 2px solid {color}; padding: 0 2px 2px 2px; }}"
            )
            self.labels[kind] = label
        header = table.horizontalHeader()
        header.sectionResized.connect(self.sync)
        header.geometriesChanged.connect(self.sync)
        table.horizontalScrollBar().valueChanged.connect(self.sync)

    def set_texts(self, heat: str, cool: str) -> None:
        """The captions' texts."""
        self.labels["heat"].setText(heat)
        self.labels["cool"].setText(cool)
        self.labels["heat"].setToolTip(heat)
        self.labels["cool"].setToolTip(cool)
        self.updateGeometry()
        self.sync()

    def sizeHint(self):  # noqa: N802 (Qt API)
        height = max(label.sizeHint().height() for label in self.labels.values())
        return QSize(200, height + 2)

    def minimumSizeHint(self):  # noqa: N802 (Qt API)
        return self.sizeHint()

    def resizeEvent(self, event):  # noqa: N802 (Qt API)
        super().resizeEvent(event)
        self.sync()

    def showEvent(self, event):  # noqa: N802 (Qt API)
        super().showEvent(event)
        self.sync()

    def sync(self, *_):
        """Place each caption over its columns (they follow resizing and scrolling)."""
        header = self._table.horizontalHeader()
        window = self.window()
        origin = (
            self._table.viewport().mapTo(window, QPoint(0, 0)).x()
            - self.mapTo(window, QPoint(0, 0)).x()
        )
        for kind in KINDS:
            first, last = column(kind, ENERGY), column(kind, BASE)
            x0 = header.sectionViewportPosition(first)
            x1 = header.sectionViewportPosition(last) + header.sectionSize(last)
            self.labels[kind].setGeometry(origin + x0, 0, max(0, x1 - x0), self.height())


class MonthlyTableWidget(QWidget):
    """The monthly table: energies, peak loads and base loads per month (see the module)."""

    #: an energy cell was edited: ``(kind "heat" / "cool", month 1..12, mean power [W])``
    energy_edited = Signal(str, int, float)
    #: the Year row's energy was edited: ``(kind "heat" / "cool", annual energy [MWh])``
    total_edited = Signal(str, float)
    #: a peak, its duration or its position was edited (:meth:`peaks`)
    peaks_edited = Signal()
    #: another stored year was chosen (0 = the first)
    year_changed = Signal(int)
    #: the cells that are not taken changed (:meth:`entry_problems`; batch P1)
    entry_changed = Signal()
    #: the height the table would like changed (its header lines, rows; batch P1)
    height_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("monthlyTable")
        self._filling = False
        self._peaks = {kind: {} for kind in KINDS}
        self._source = "building"
        self._mode = "none"  # "none" (no profile), "monthly", "blocks" (hourly / daily)
        self._means = None  # {"heat": (12,), "cool": (12,)} [W] of the shown year
        self._blocks = None  # {"heat": (energy [MWh], max [W]), "cool": ...} per block
        self._energies_editable = False
        self._peaks_editable = False
        self._relative = False
        self._problems = []
        self._problem_source = "building"
        self._year_selector = True
        # batch P1: the hot water the heating peaks include (12 values [W]; None: not
        # included), the cooling columns in use ("No cooling": False), the cells with text
        # that is no number {(row, col): text} and the emptied energy months {kind: {month}}
        self._dhw = None
        self._cool_enabled = True
        self._invalid = {}
        self._blank = {kind: set() for kind in KINDS}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.lbl_title = QLabel()
        self.lbl_title.setObjectName("fieldLabel")
        bold = QFont(self.lbl_title.font())
        bold.setBold(True)
        self.lbl_title.setFont(bold)
        top.addWidget(self.lbl_title)
        # "MWh | %": the energies or their shares of the year (V-01b; a view, not saved)
        self.grp_unit = QButtonGroup(self)
        self.btn_mwh = QPushButton("MWh")
        self.btn_pct = QPushButton("%")
        unit_box = QWidget()
        unit_row = QHBoxLayout(unit_box)
        unit_row.setContentsMargins(0, 0, 0, 0)
        unit_row.setSpacing(0)
        for button in (self.btn_mwh, self.btn_pct):
            button.setObjectName("segButton")
            button.setCheckable(True)
            button.setFixedHeight(24)  # compact: the table's rows need the height
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            self.grp_unit.addButton(button)
            unit_row.addWidget(button)
        self.btn_mwh.setChecked(True)
        self.grp_unit.buttonToggled.connect(self._on_unit_toggled)
        top.addWidget(unit_box)
        top.addStretch(1)
        self.lbl_year = QLabel()
        self.lbl_year.setObjectName("fieldLabel")
        top.addWidget(self.lbl_year)
        self.cmb_year = QComboBox()
        self.cmb_year.setObjectName("formSelect")
        self.cmb_year.setMinimumWidth(70)
        self.cmb_year.currentIndexChanged.connect(self._on_year_changed)
        top.addWidget(self.cmb_year)
        layout.addLayout(top)

        self.table = _Table(N_ROWS, N_COLS)
        self.table.setObjectName("demandTable")
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.table.setSizeAdjustPolicy(QAbstractScrollArea.SizeAdjustPolicy.AdjustIgnored)
        self.table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.table.setWordWrap(False)
        header = self.table.horizontalHeader()
        header.setMinimumSectionSize(52)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        # 24 px rows as before batch P1 (higher with a larger font; batch P3, PE-16)
        self.table.verticalHeader().setMinimumSectionSize(ROW_MIN_H)
        self.table.verticalHeader().setDefaultSectionSize(self._row_height())
        self._hours_delegate = _HoursDelegate(self.table)
        self._position_delegate = _PositionDelegate(self._position_labels, self.table)
        for kind in KINDS:
            self.table.setItemDelegateForColumn(column(kind, HOURS), self._hours_delegate)
            self.table.setItemDelegateForColumn(column(kind, POSITION), self._position_delegate)
        for row in range(N_ROWS):
            for col in range(N_COLS):
                item = QTableWidgetItem("")
                item.setTextAlignment(
                    Qt.AlignmentFlag.AlignVCenter
                    | (Qt.AlignmentFlag.AlignLeft if col == 0 else Qt.AlignmentFlag.AlignRight)
                )
                self.table.setItem(row, col, item)
        self.table.itemChanged.connect(self._on_item_changed)
        # the scroll bar's height counts only while it is shown (batch P1)
        self.table.horizontalScrollBar().rangeChanged.connect(lambda *_: self._fit_height())

        self.captions = _CaptionBar(self.table)
        layout.addWidget(self.captions)
        layout.addWidget(self.table, 1)

        # the names of the columns with their (i) (hidden in batch P1, shown again in batch
        # P3, PE-16)
        self.info_row = QWidget()
        info = QHBoxLayout(self.info_row)
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(14)
        self.tip_energy = InfoTip(lambda: self._energy_note())
        self.tip_peak = InfoTip(lambda: self._peak_note())
        self.tip_hours = InfoTip(lambda: self._hours_note())
        self.tip_position = InfoTip(lambda: self._position_note())
        self.tip_base = InfoTip(lambda: self._base_note())
        self._tip_labels = []
        for tip in (self.tip_energy, self.tip_peak, self.tip_hours, self.tip_position,
                    self.tip_base):
            label = QLabel()
            label.setObjectName("hintLabel")
            self._tip_labels.append(label)
            info.addWidget(with_info(label, tip, stretch=False))
        info.addStretch(1)
        layout.addWidget(self.info_row)

        self.lbl_note = QLabel()
        self.lbl_note.setObjectName("fieldNote")
        self.lbl_note.setWordWrap(True)
        self.lbl_note.hide()
        layout.addWidget(self.lbl_note)
        # the cells that are not taken (batch P1)
        self.lbl_entry = QLabel()
        self.lbl_entry.setObjectName("fieldNote")
        self.lbl_entry.setWordWrap(True)
        self.lbl_entry.setProperty("state", "error")
        self.lbl_entry.hide()
        layout.addWidget(self.lbl_entry)

        self._retranslate()
        self._fill()

    # ------------------------------------------------------------------ texts
    def _energy_note(self) -> str:
        return self.tr("Energy of the month, peak included. The calculation keeps it: the base load is lowered so that the month's energy stays the same.")

    def _peak_note(self) -> str:
        return self.tr("The highest power of the month, held for the duration. Empty: no peak. One heating and one cooling peak per month; they are calculated separately, as in EED. During a heating peak the month's cooling pauses (its energy moves to the other hours), and the other way round.")

    def _hours_note(self) -> str:
        return self.tr("How long the peak lasts: 1 to 729 h (default 6 h).")

    def _position_note(self) -> str:
        return self.tr("When in the month the peak ends: at the end of the month (default, as in EED; usually the most demanding), in the middle or at the start.")

    def _total_note(self) -> str:
        return self.tr("Type a new annual energy to scale the twelve months of this type; their distribution is kept.")

    def _base_note(self) -> str:
        return self.tr("Power in the other hours of the month: (energy − peak × duration) / (730 h − duration). Calculated, not entered.")

    def _heat_peak_note(self) -> str:
        """What the heating peak is (V-05a / V-05b)."""
        if self._dhw is not None:
            return self.tr("Heating peak including hot water (heat-pump capacity) [kW]: the hot water is not added again.")
        if self._source == "ground":
            return self.tr("Extraction peak, without hot water [kW].")
        return self.tr("Heating peak of the building, without hot water [kW].")

    def _invalid_note(self) -> str:
        return self.tr("Not a number: type the value (decimal comma or point). The cell is not taken until then.")

    def _negative_note(self) -> str:
        return self.tr("Enter 0 or more. The cell is not taken until then.")

    def _blank_note(self) -> str:
        return self.tr("Empty: type the energy in MWh, or 0 for none in this month. An empty cell is not taken as 0.")

    def _entry_text(self, count: int) -> str:
        """The note on the cells that are not taken."""
        if count == 1:
            return self.tr("1 cell of the table is not taken (red: not a number, yellow: empty). Type a number, 0 for none; the window is saved only then.")
        return self.tr("%1 cells of the table are not taken (red: not a number, yellow: empty). Type a number, 0 for none; the window is saved only then.").replace("%1", str(count))

    def _position_labels(self) -> dict:
        """``{position key: text}`` in the app language."""
        return {
            "end": self.tr("End of month"),
            "middle": self.tr("Middle of month"),
            "start": self.tr("Start of month"),
        }

    def _caption_texts(self) -> tuple:
        """The heating and the cooling caption for the load source."""
        if self._source == "ground":
            return (
                self.tr("Heating (extraction) – ground load"),
                self.tr("Cooling (injection) – ground load"),
            )
        return (
            self.tr("Heating (extraction) – building load"),
            self.tr("Cooling (injection) – building load"),
        )

    def _headers(self) -> list:
        """The column headers (each with its note as tooltip)."""
        energy = (
            self.tr("Share") + "\n[%]" if self._relative else self.tr("Energy") + "\n[MWh]"
        )
        fields = [
            (energy, self._energy_note()),
            (self.tr("Peak") + "\n[kW]", self._peak_note()),
            (self.tr("Duration") + "\n[h]", self._hours_note()),
            (self.tr("Position"), self._position_note()),
            (self.tr("Base load") + "\n[kW]", self._base_note()),
        ]
        heat = list(fields)
        if self._dhw is not None:
            # short header, the full name opens its tooltip (owner, 6 Dec 2026)
            peak = self.tr("Peak + hot\nwater [kW]")
            full = self.tr("Peak incl.\nhot water [kW]").replace("\n", " ")
            tip = full + "\n" + self._heat_peak_note() + " " + self._peak_note()
        else:
            peak = self.tr("Peak") + "\n[kW]"
            tip = self._heat_peak_note() + " " + self._peak_note()
        heat[PEAK] = (peak, tip)
        return [(self.tr("Month"), "")] + heat + fields

    def _retranslate(self) -> None:
        """Every fixed text in the app language."""
        self.lbl_title.setText(self.tr("Monthly table"))
        self.lbl_year.setText(self.tr("Year:"))
        self.btn_mwh.setToolTip(self.tr("The monthly energies in MWh"))
        self.btn_pct.setToolTip(self.tr("The monthly shares of the year in % (read-only; the Year row keeps the annual MWh)"))
        for label, text in zip(
            self._tip_labels,
            (
                self.tr("Energy"),
                self.tr("Peak load"),
                self.tr("Duration"),
                self.tr("Position"),
                self.tr("Base load"),
            ),
        ):
            label.setText(text)
        for col, (text, tip) in enumerate(self._headers()):
            item = self.table.horizontalHeaderItem(col)
            if item is None:
                item = QTableWidgetItem()
                self.table.setHorizontalHeaderItem(col, item)
            item.setText(text)
            item.setToolTip(tip)
        self.captions.set_texts(*self._caption_texts())
        for tip in (self.tip_energy, self.tip_peak, self.tip_hours, self.tip_position,
                    self.tip_base):
            tip.refresh()
        self._update_entry_note()
        self._fit_height()

    def _row_height(self) -> int:
        """The rows' height: the font's line height and a little air (at least
        :data:`ROW_MIN_H`)."""
        return max(ROW_MIN_H, QFontMetrics(self.table.font()).height() + 3)

    def _fit_height(self) -> None:
        """The table is at most as high as its thirteen rows (no empty space below them)
        and can be made smaller down to :data:`MIN_ROWS` rows (it scrolls then); its width
        follows the window.  Fitted again when the horizontal scroll bar comes or goes."""
        table = self.table
        row = self._row_height()
        if table.verticalHeader().defaultSectionSize() != row:
            table.verticalHeader().setDefaultSectionSize(row)
            for index in range(table.rowCount()):
                table.setRowHeight(index, row)
        rows = table.verticalHeader().length()
        header = table.horizontalHeader().sizeHint().height()
        full = header + rows + 2 * table.frameWidth()
        if table.horizontalScrollBar().maximum() > 0:  # shown (also before the table is)
            full += table.horizontalScrollBar().sizeHint().height()
        changed = table.maximumHeight() != full
        table.setMaximumHeight(full)
        rows = MIN_ROWS * table.verticalHeader().defaultSectionSize()
        table.setMinimumHeight(min(full, header + rows + 2 * table.frameWidth()))
        if changed:
            self.height_changed.emit()

    def showEvent(self, event):  # noqa: N802 (Qt API)
        super().showEvent(event)
        self._fit_height()

    def changeEvent(self, event):  # noqa: N802 (Qt API)
        """Follow a change of language."""
        if event.type() == QEvent.Type.LanguageChange:
            self._retranslate()
            self._fill()
        super().changeEvent(event)

    # ------------------------------------------------------------------ state
    def set_peaks(self, peaks) -> None:
        """Use ``peaks`` (the form of :func:`gui.core.monthly_table.read_peaks`)."""
        self._peaks = {
            kind: {int(m): p for m, p in ((peaks or {}).get(kind) or {}).items()}
            for kind in KINDS
        }
        self._fill()

    def peaks(self) -> dict:
        """The peaks as entered: ``{"heat": {month: MonthPeak}, "cool": {...}}``."""
        return {kind: dict(sorted(self._peaks[kind].items())) for kind in KINDS}

    def set_view(
        self,
        *,
        source: str,
        mode: str,
        heat_w=None,
        cool_w=None,
        blocks=None,
        years: int = 1,
        year: int = 0,
        energies_editable: bool = False,
        peaks_editable: bool = False,
        relative: Optional[bool] = None,
        dhw_w=None,
        cool_enabled: bool = True,
    ) -> None:
        """What the table shows.

        ``source`` "building" / "ground" (the captions); ``mode`` "none" (no profile: an
        empty table), "monthly" (``heat_w`` / ``cool_w``: the twelve monthly means [W] of
        stored year ``year`` of ``years``; a year selector for more than one) or
        "blocks" (hourly or daily data, read-only: ``blocks`` = ``{kind: (energy [MWh],
        highest power [W])}`` of each 730-h block of the first year); ``relative``: the
        energies as shares of the year [%] (None: as the "MWh | %" switch is; batch P1).
        Batch P1: ``dhw_w`` the hot water D [W] the heating peaks include, 12 values of
        the shown year (V-05b; None: not included, the hot water is added): the base load
        uses P - D and the header says so; ``cool_enabled`` False: "No cooling" (V-10a),
        the cooling columns are grey and read-only."""
        before = self._entries_key()
        self._source = "ground" if source == "ground" else "building"
        self._mode = mode if mode in ("none", "monthly", "blocks") else "none"
        if self._mode == "monthly" and heat_w is not None and cool_w is not None:
            self._means = {
                "heat": np.asarray(heat_w, dtype=float).ravel(),
                "cool": np.asarray(cool_w, dtype=float).ravel(),
            }
        else:
            self._means = None
        self._blocks = blocks if self._mode == "blocks" else None
        self._energies_editable = bool(energies_editable) and self._mode in ("none", "monthly")
        self._peaks_editable = bool(peaks_editable) and self._mode in ("none", "monthly")
        dhw = None
        if dhw_w is not None:
            dhw = np.asarray(dhw_w, dtype=float).ravel()
            dhw = dhw if dhw.size == 12 and np.all(np.isfinite(dhw)) else None
        changed = (dhw is None) != (self._dhw is None)
        self._dhw = dhw
        self._cool_enabled = bool(cool_enabled)
        if relative is None:
            relative = self._relative
        relative = bool(relative) and self._mode != "none"
        changed = changed or relative != self._relative
        self._relative = relative
        self._sync_unit_buttons()
        shown_before = self.shown_year()
        self._set_years(int(years) if self._mode == "monthly" else 1, int(year))
        if self.shown_year() != shown_before:
            # the cells not taken belong to the year shown before (review of batch P1)
            self._invalid = {}
            self._blank = {kind: set() for kind in KINDS}
        if changed:
            self._retranslate()
        else:
            self.captions.set_texts(*self._caption_texts())
        self._fill()
        self._report_entries(before)

    def relative(self) -> bool:
        """The energies are shown as shares of the year [%] ("MWh | %"; batch P1)."""
        return self._relative

    def _sync_unit_buttons(self) -> None:
        """"MWh | %" shows the view; "%" only with energies to share."""
        self.grp_unit.blockSignals(True)
        (self.btn_pct if self._relative else self.btn_mwh).setChecked(True)
        self.grp_unit.blockSignals(False)
        self.btn_pct.setEnabled(self._mode != "none")

    def _on_unit_toggled(self, button, checked) -> None:
        """"MWh | %" clicked: the energies or their shares of the year (a view only, not
        saved; V-01b)."""
        if not checked:
            return
        relative = button is self.btn_pct and self._mode != "none"
        if relative == self._relative:
            return
        before = self._entries_key()
        self._relative = relative
        self._retranslate()
        self._fill()
        self._report_entries(before)

    def set_problems(self, problems, source) -> None:
        """Mark the cells of ``problems`` (:class:`gui.core.monthly_table.Problem`) of the
        shown year: red, with the problem's text as tooltip (``source``: the load source)."""
        self._problems = list(problems or [])
        self._problem_source = source
        self._fill()

    # ------------------------------------------------------------------ entries (batch P1)
    def entry_problems(self) -> list:
        """The cells that are not taken (ROB-14 / ROB-16): ``[(kind, row, field, status)]``,
        row 0..11 or :data:`YEAR_ROW`, status "invalid" (text that is no number, or a
        negative value) or "empty" (an emptied energy cell)."""
        out = []
        for (row, col), _text in sorted(self._invalid.items()):
            where = cell_of(col)
            if where is not None:
                out.append((where[0], row, where[1], "invalid"))
        for kind in KINDS:
            for month in sorted(self._blank[kind]):
                out.append((kind, month - 1, ENERGY, "empty"))
        return out

    def clear_entries(self) -> None:
        """Forget the cells that are not taken (new load data in the window)."""
        if not self._invalid and not any(self._blank.values()):
            return
        self._invalid = {}
        self._blank = {kind: set() for kind in KINDS}
        self._fill()
        self.entry_changed.emit()

    def _entry_count(self) -> int:
        return len(self._invalid) + sum(len(months) for months in self._blank.values())

    def _update_entry_note(self) -> None:
        """The red note on the cells that are not taken (hidden without one)."""
        if not hasattr(self, "lbl_entry"):
            return
        count = self._entry_count()
        self.lbl_entry.setText(self._entry_text(count) if count else "")
        self.lbl_entry.setVisible(bool(count))

    def _entries_key(self) -> tuple:
        """What :meth:`entry_problems` holds, comparable (to report a change)."""
        return (
            tuple(sorted(self._invalid.items())),
            tuple(tuple(sorted(self._blank[kind])) for kind in KINDS),
        )

    def _set_entry(self, row, col, text=None, *, blank=False) -> None:
        """Record the cell ``(row, col)`` as not taken: ``text`` (text that is no number) or
        ``blank`` (an emptied energy cell); with neither, forget it."""
        self._invalid.pop((row, col), None)
        where = cell_of(col)
        if where is not None and 0 <= row < 12:
            self._blank[where[0]].discard(row + 1)
        if text is not None:
            self._invalid[(row, col)] = str(text)
        elif blank and where is not None and 0 <= row < 12:
            self._blank[where[0]].add(row + 1)

    def _report_entries(self, before: tuple) -> None:
        """Emit :attr:`entry_changed` when the cells not taken differ from ``before``."""
        if self._entries_key() != before:
            self.entry_changed.emit()

    def set_note(self, text: str, state: str = "") -> None:
        """The note line under the table ("" hides it; ``state`` "", "warn" or "error")."""
        self.lbl_note.setText(text)
        self.lbl_note.setVisible(bool(text))
        self.lbl_note.setProperty("state", state)
        self.lbl_note.style().unpolish(self.lbl_note)
        self.lbl_note.style().polish(self.lbl_note)

    def set_year_selector_visible(self, visible: bool) -> None:
        """Show the table's own year selector (for more than one stored year) or hide it
        (the demand window chooses the year with its Period)."""
        self._year_selector = bool(visible)
        years = self.cmb_year.count()
        self.lbl_year.setVisible(self._year_selector and years > 1)
        self.cmb_year.setVisible(self._year_selector and years > 1)

    def shown_year(self) -> int:
        """The stored year the table shows (0 = the first)."""
        return max(0, self.cmb_year.currentIndex())

    def _set_years(self, years: int, year: int) -> None:
        """The year selector: shown for more than one stored year."""
        years = max(1, years)
        self.cmb_year.blockSignals(True)
        if self.cmb_year.count() != years:
            self.cmb_year.clear()
            for y in range(years):
                self.cmb_year.addItem(str(y + 1), y)
        self.cmb_year.setCurrentIndex(min(max(year, 0), years - 1))
        self.cmb_year.blockSignals(False)
        self.lbl_year.setVisible(self._year_selector and years > 1)
        self.cmb_year.setVisible(self._year_selector and years > 1)

    def _on_year_changed(self, index: int) -> None:
        if index >= 0:
            self.year_changed.emit(int(index))

    # ------------------------------------------------------------------ filling
    def _problem_map(self) -> dict:
        """``{(row, col): text}`` of the problems of the shown year."""
        out = {}
        year = self.shown_year() + 1
        for problem in self._problems:
            if problem.year is not None and int(problem.year) != year:
                continue
            if problem.code == "hours":
                field = HOURS
            elif problem.code == "position":
                field = POSITION
            else:
                field = PEAK
            key = (int(problem.month) - 1, column(problem.kind, field))
            text = monthly_table.problem_text(problem, self._problem_source)
            out[key] = text if key not in out else out[key] + "\n" + text
        return out

    def _set_cell(self, row, col, text, *, editable=False, grey=False, tooltip="",
                  error=False, bold=False, key=None, empty=False):
        item = self.table.item(row, col)
        item.setText(text)
        item.setData(Qt.ItemDataRole.UserRole, key)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if editable:
            flags |= Qt.ItemFlag.ItemIsEditable
        item.setFlags(flags)
        if error:
            item.setBackground(QBrush(QColor(_ERROR_FILL)))
        elif empty:
            item.setBackground(QBrush(QColor(_EMPTY_FILL)))
        elif row == YEAR_ROW:
            item.setBackground(QBrush(QColor(_YEAR_FILL)))
        elif grey:
            item.setBackground(QBrush(QColor(_GREY_FILL)))
        else:
            item.setBackground(QBrush())
        item.setForeground(QBrush(QColor(_GREY_TEXT)) if grey else QBrush())
        font = QFont(self.table.font())
        font.setBold(bold)
        item.setFont(font)
        item.setToolTip(tooltip)

    def _fill(self) -> None:
        """Write every cell from the state (no signals)."""
        if not hasattr(self, "table"):
            return
        self._filling = True
        self.table.blockSignals(True)
        try:
            problems = self._problem_map()
            positions = self._position_labels()
            for row in range(12):
                self._set_cell(row, 0, month_name(row + 1))
            self._set_cell(YEAR_ROW, 0, self.tr("Year"), bold=True)
            for kind in KINDS:
                self._fill_kind(kind, problems, positions)
        finally:
            self.table.blockSignals(False)
            self._filling = False
        self._update_entry_note()
        self.table.updateGeometry()
        self.captions.sync()

    def _entry_cell(self, row, col, editable):
        """``(text, tooltip)`` of a cell that is not taken while it is ``editable`` (its
        typed text and why), else None; a cell that cannot be edited now forgets it."""
        if (row, col) not in self._invalid:
            return None
        if not editable:
            self._invalid.pop((row, col), None)
            return None
        text = self._invalid[(row, col)]
        value = parse_number(text)
        return text, self._negative_note() if value is not None else self._invalid_note()

    def _fill_kind(self, kind, problems, positions) -> None:
        cols = {field: column(kind, field) for field in range(5)}
        if self._mode == "blocks":
            energy, highest = self._blocks.get(kind) if self._blocks else (None, None)
            total = float(np.sum(energy)) if energy is not None else 0.0
            for row in range(12):
                e = None if energy is None else float(energy[row])
                if self._relative:
                    text = "" if e is None or total <= 0 else f"{e / total * 100.0:.1f} %"
                else:
                    text = number_text(e)
                self._set_cell(row, cols[ENERGY], text, grey=True)
                p = None if highest is None else float(highest[row]) / 1e3
                self._set_cell(row, cols[PEAK], number_text(p), grey=True)
                for field in (HOURS, POSITION, BASE):
                    self._set_cell(row, cols[field], "", grey=True)
            # the Year row keeps the annual MWh (also in the % view)
            year_energy = "" if energy is None else number_text(total)
            largest = None if highest is None else float(np.max(highest)) / 1e3
            self._set_cell(YEAR_ROW, cols[ENERGY], year_energy, bold=True)
            self._set_cell(YEAR_ROW, cols[PEAK], number_text(largest), bold=True)
            for field in (HOURS, POSITION, BASE):
                self._set_cell(YEAR_ROW, cols[field], "")
            return
        means = None if self._means is None else self._means[kind]
        energies = None if means is None else monthly_table.energy_mwh(means)
        total = float(np.sum(energies)) if energies is not None else 0.0
        peaks = self._peaks[kind]
        largest = None
        # "No cooling" (batch P1, V-10a): the cooling columns are grey and read-only
        enabled = kind == "heat" or self._cool_enabled
        energies_editable = self._energies_editable and enabled
        peaks_editable = self._peaks_editable and enabled
        if not energies_editable or self._relative:
            self._blank[kind] = set()  # the cell shows the stored value again
        # the hot water the heating peaks include (V-05b): the base load uses P - D
        included = self._dhw if kind == "heat" else None
        for row in range(12):
            month = row + 1
            # energy (or share)
            if energies is None:
                text = ""
            elif self._relative:
                text = "" if total <= 0 else f"{energies[row] / total * 100.0:.1f} %"
            else:
                text = number_text(energies[row])
            editable = energies_editable and not self._relative
            entry = self._entry_cell(row, cols[ENERGY], editable)
            blank = editable and month in self._blank[kind]
            if entry is not None:
                # (a cell not taken is shown only while it is editable: editable is True)
                self._set_cell(row, cols[ENERGY], entry[0], editable=editable, error=True,
                               tooltip=entry[1])
            elif blank:
                self._set_cell(row, cols[ENERGY], "", editable=editable, empty=True,
                               tooltip=self._blank_note())
            else:
                self._set_cell(row, cols[ENERGY], text, editable=editable, grey=not editable)
            peak = peaks.get(month)
            # peak, duration, position
            power = None if peak is None else parse_number(peak.power_w)
            if power is not None and power > 0:
                largest = power if largest is None else max(largest, power)
            entry = self._entry_cell(row, cols[PEAK], peaks_editable)
            if entry is not None:
                self._set_cell(row, cols[PEAK], entry[0], editable=peaks_editable, error=True,
                               tooltip=entry[1])
            else:
                self._set_cell(
                    row,
                    cols[PEAK],
                    "" if power is None else number_text(power / 1e3),
                    editable=peaks_editable,
                    grey=not peaks_editable,
                    error=(row, cols[PEAK]) in problems,
                    tooltip=problems.get((row, cols[PEAK]), ""),
                )
            on = peak is not None
            hours_text = "" if not on else str(peak.hours)
            hours = _valid_hours(peak.hours) if on else None
            if hours is not None:
                hours_text = str(hours)
            self._set_cell(
                row,
                cols[HOURS],
                hours_text,
                editable=on and peaks_editable,
                grey=not (on and peaks_editable),
                error=(row, cols[HOURS]) in problems,
                tooltip=problems.get((row, cols[HOURS]), ""),
            )
            position = peak.position if on else None
            self._set_cell(
                row,
                cols[POSITION],
                "" if not on else positions.get(position, str(position)),
                editable=on and peaks_editable,
                grey=not (on and peaks_editable),
                error=(row, cols[POSITION]) in problems,
                tooltip=problems.get((row, cols[POSITION]), ""),
                key=position,
            )
            # base load: the mean, lowered in a month with a peak (calculated)
            base = None
            if means is not None:
                base = float(means[row])
                if on and hours is not None and power is not None:
                    part = power - float(included[row]) if included is not None else power
                    base = float(base_load_w(base, part, hours))
            self._set_cell(
                row, cols[BASE], "" if base is None else number_text(base / 1e3, 2), grey=True
            )
        # the Year row keeps the annual MWh (also in the % view: type a total to scale)
        year_energy = "" if energies is None else number_text(total)
        total_editable = energies_editable and energies is not None
        entry = self._entry_cell(YEAR_ROW, cols[ENERGY], total_editable)
        if entry is not None:
            self._set_cell(YEAR_ROW, cols[ENERGY], entry[0], editable=total_editable,
                           error=True, bold=True, tooltip=entry[1])
        else:
            self._set_cell(
                YEAR_ROW,
                cols[ENERGY],
                year_energy,
                editable=total_editable,
                bold=True,
                tooltip=self._total_note() if total_editable else "",
            )
        self._set_cell(
            YEAR_ROW, cols[PEAK], "" if largest is None else number_text(largest / 1e3), bold=True
        )
        for field in (HOURS, POSITION, BASE):
            self._set_cell(YEAR_ROW, cols[field], "")

    # ------------------------------------------------------------------ editing
    def _on_item_changed(self, item) -> None:
        """An edited cell: an energy is reported, a peak is kept (and reported)."""
        if self._filling:
            return
        row, col = item.row(), item.column()
        where = cell_of(col)
        if where is None:
            return
        kind, field = where
        if row == YEAR_ROW:
            if field == ENERGY:
                self._total_changed(kind, item.text())
            else:
                self._fill()
            return
        if row >= 12:
            return
        month = row + 1
        if field == ENERGY:
            self._energy_changed(kind, month, item.text())
        elif field == PEAK:
            self._peak_changed(kind, month, item.text())
        elif field == HOURS:
            self._hours_changed(kind, month, item.text())
        elif field == POSITION:
            self._position_changed(kind, month, item.data(Qt.ItemDataRole.UserRole))
        else:
            self._fill()

    def shown_energy_text(self, kind: str, month: int) -> str:
        """The energy of ``month`` as the table shows it in the values view."""
        if self._means is None:
            return ""
        return number_text(monthly_table.energy_mwh(float(self._means[kind][month - 1])))

    def _kind_enabled(self, kind) -> bool:
        """The load type's columns can be used ("No cooling": not the cooling ones)."""
        return kind == "heat" or self._cool_enabled

    def _energy_changed(self, kind, month, text) -> None:
        """An energy typed: a number of 0 or more is taken (reported); text that is no
        number or a negative value stays red and is not taken (ROB-16); an emptied cell
        stays empty, marked while the table has values, and is not taken as 0 (ROB-14)."""
        text = str(text).strip()
        row, col = month - 1, column(kind, ENERGY)
        before = self._entries_key()
        if not self._energies_editable or self._relative or not self._kind_enabled(kind):
            self._set_entry(row, col)
            self._fill()
            self._report_entries(before)
            return
        if text == "":
            # a profile to keep the month of: the cell stays empty (only a typed 0 is 0)
            self._set_entry(row, col, blank=self._means is not None)
            self._fill()
            self._report_entries(before)
            return
        if text == self.shown_energy_text(kind, month):
            self._set_entry(row, col)
            self._fill()  # the same number: the stored value stays as it is
            self._report_entries(before)
            return
        value = parse_number(text)
        if value is None or value < 0:
            self._set_entry(row, col, text)
            self._fill()
            self._report_entries(before)
            return
        self._set_entry(row, col)
        self.energy_edited.emit(kind, int(month), float(monthly_table.mean_w(value)))
        self._fill()
        self._report_entries(before)

    def shown_total_text(self, kind: str) -> str:
        """The annual energy of ``kind`` as the Year row shows it in the values view."""
        if self._means is None:
            return ""
        return number_text(float(np.sum(monthly_table.energy_mwh(self._means[kind]))))

    def _total_changed(self, kind, text) -> None:
        """A new annual energy in the Year row (reported, the window scales the months);
        text that is no number stays red and is not taken; an emptied cell changes
        nothing."""
        text = str(text).strip()
        col = column(kind, ENERGY)
        before = self._entries_key()
        if not self._energies_editable or self._means is None or not self._kind_enabled(kind):
            self._set_entry(YEAR_ROW, col)
            self._fill()
            self._report_entries(before)
            return
        if text in ("", self.shown_total_text(kind)):
            self._set_entry(YEAR_ROW, col)
            self._fill()  # the same number: the stored values stay as they are
            self._report_entries(before)
            return
        value = parse_number(text)
        if value is None or value < 0:
            self._set_entry(YEAR_ROW, col, text)
            self._fill()
            self._report_entries(before)
            return
        self._set_entry(YEAR_ROW, col)
        self._fill()
        self._report_entries(before)
        self.total_edited.emit(kind, float(value))

    def _peak_changed(self, kind, month, text) -> None:
        """A peak typed [kW]: a number above 0 sets it, 0 or an emptied cell removes it;
        text that is no number or a negative value stays red and is not taken."""
        text = str(text).strip()
        row, col = month - 1, column(kind, PEAK)
        before = self._entries_key()
        old = self._peaks[kind].get(month)
        if not self._peaks_editable or not self._kind_enabled(kind):
            self._set_entry(row, col)
            self._fill()
            self._report_entries(before)
            return
        if old is not None and text == number_text(parse_number(old.power_w) / 1e3):
            self._set_entry(row, col)
            self._fill()  # the same number: the stored power stays as it is
            self._report_entries(before)
            return
        if text == "":
            changed = self._peaks[kind].pop(month, None) is not None
        else:
            value = parse_number(text)
            if value is None or value < 0:
                self._set_entry(row, col, text)
                self._fill()
                self._report_entries(before)
                return
            if value == 0:
                changed = self._peaks[kind].pop(month, None) is not None
            else:
                hours = old.hours if old is not None else DEFAULT_PEAK_HOURS
                position = old.position if old is not None else DEFAULT_PEAK_POSITION
                self._peaks[kind][month] = MonthPeak(float(value) * 1e3, hours, position)
                changed = True
        self._set_entry(row, col)
        self._fill()
        self._report_entries(before)
        if changed:
            self.peaks_edited.emit()

    def _hours_changed(self, kind, month, text) -> None:
        old = self._peaks[kind].get(month)
        hours = _valid_hours(str(text).strip())
        if (old is None or hours is None or not self._peaks_editable or hours == old.hours
                or not self._kind_enabled(kind)):
            self._fill()
            return
        self._peaks[kind][month] = MonthPeak(old.power_w, hours, old.position)
        self._fill()
        self.peaks_edited.emit()

    def _position_changed(self, kind, month, key) -> None:
        old = self._peaks[kind].get(month)
        if (old is None or key not in PEAK_POSITIONS or not self._peaks_editable
                or not self._kind_enabled(kind)):
            self._fill()
            return
        if key == old.position:
            self._fill()
            return
        self._peaks[kind][month] = MonthPeak(old.power_w, old.hours, key)
        self._fill()
        self.peaks_edited.emit()

    # ------------------------------------------------------------------ for checks
    def edit_cell(self, row: int, col: int, value) -> None:
        """Set a cell as an edit would (a text, or the position key for a position cell);
        for checks and scripts."""
        item = self.table.item(row, col)
        where = cell_of(col)
        if where is not None and where[1] == POSITION:
            item.setData(Qt.ItemDataRole.UserRole, value)
        else:
            item.setText(str(value))


__all__ = [
    "MonthlyTableWidget",
    "KINDS",
    "ENERGY",
    "PEAK",
    "HOURS",
    "POSITION",
    "BASE",
    "YEAR_ROW",
    "column",
    "cell_of",
    "number_text",
    "parse_number",
]
