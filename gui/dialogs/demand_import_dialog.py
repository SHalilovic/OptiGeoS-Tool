# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The dialogs of the demand window's load data (batch T2).

* :class:`ImportAssistant` - "Import from file": the file (and the sheet of a workbook),
  then once what the data is (load type, time resolution, years, unit) and which column
  is what (a preview with a use per column, the sign of a net column, the monthly
  distribution of annual values), and the result of year 1.  The guesses come from
  :func:`gui.core.demand_import.guess_spec`; the import itself is
  :func:`gui.core.demand_import.apply_spec`, run on every change, so Import is enabled
  only when the data can be imported and the reasons are shown in red otherwise.
  Importing the same file again starts from the choices of the last import (the demand's
  ``import`` record), so a wrong choice is corrected by importing again.
* :class:`TemplateDialog` - "From template": the load type of the totals (building or
  ground load), a load curve, the annual totals and optional peaks
  (:func:`gui.core.demand_import.template_result`); batch P1: the monthly distribution
  of the curve in %, editable, with "Scale to 100 %" and "Save as load template…" (V-01a).
* :class:`MonthlyCopDialog` - twelve COP and EER values (a blank month uses the single
  value; 730-h months).

None of them changes the demand: the demand window applies what they return.
"""

from __future__ import annotations

import math
import os
from typing import Optional

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtGui import QBrush, QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from backend.models.peaks import DEFAULT_PEAK_HOURS, MAX_PEAK_HOURS, month_name
from database.connection import STORE_ERRORS
from database.load_templates import is_shipped, load_templates, save_template
from gui.core import demand_import, demand_model, paths, table_import, ui_utils
from gui.core.i18n import bind
from gui.core.template_names import template_title
from gui.style import apply_style
from gui.widgets import run_log_ui
from gui.widgets.controls import mark_input
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.monthly_table_widget import parse_number

#: the uses of a column per load type, in the order of the combo boxes
_BUILDING_ROLES = demand_import.BUILDING_ROLES
_GROUND_ROLES = demand_import.GROUND_ROLES
#: the load types of the template's monthly distribution (batch P1, V-01a)
_DIST_KINDS = ("heat", "cool")
#: the sum of a type's monthly shares may differ from 100 % by this much [%]
_SUM_TOLERANCE = 0.1
#: a share or sum that cannot be used
_BAD_FILL = "#FFCDD2"


def _label(name: str = "fieldLabel", wrap: bool = False) -> QLabel:
    label = QLabel()
    label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _set_state(label: QLabel, state: str) -> None:
    """The ``state`` property of a note ("", "warn", "error") with its style."""
    label.setProperty("state", state)
    label.style().unpolish(label)
    label.style().polish(label)


# ---------------------------------------------------------------------------
# import assistant
# ---------------------------------------------------------------------------
class ImportAssistant(QDialog):
    """The import assistant of the demand window (see the module text).

    ``path``: the file to read first (None: the user chooses one); ``years``: the BHE
    system's operating years (None: not known; data for several years then cannot be
    used); ``previous``: the demand's ``import`` record (its choices are used again for
    the same file).  After ``exec()`` returns Accepted, :meth:`result` is the
    :class:`gui.core.demand_import.ImportResult` to apply.
    """

    def __init__(self, parent=None, *, path=None, years=None, previous=None):
        super().__init__(parent)
        bind(self, self, "OptiGeoS - Import load data", how="window")
        self.setObjectName("demandDialog")
        apply_style(self, "demand.qss")
        self._years = int(years) if years else None
        self._previous = previous if isinstance(previous, dict) else None
        self._path: Optional[str] = None
        self.raw: Optional[demand_import.RawTable] = None
        self.notes: dict = {}
        self._result: Optional[demand_import.ImportResult] = None
        self._problems: list = []
        self._read_problem = ""
        self._filling = False
        self._repeat_shown = False
        self.role_boxes: list = []

        column = QVBoxLayout(self)
        column.setContentsMargins(24, 18, 24, 18)
        column.setSpacing(10)

        title = _label("cardTitle")
        bind(self, title, "Import load data")
        column.addWidget(title)

        # the file and the sheet
        file_row = QHBoxLayout()
        file_row.setSpacing(8)
        file_label = _label()
        bind(self, file_label, "File")
        file_row.addWidget(file_label)
        self.inp_file = QLineEdit()
        self.inp_file.setObjectName("formInput")
        self.inp_file.setReadOnly(True)
        file_row.addWidget(self.inp_file, 1)
        self.btn_choose = QPushButton()
        bind(self, self.btn_choose, "Choose file…")
        self.btn_choose.setObjectName("outlineButton")
        self.btn_choose.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_choose.clicked.connect(self.choose_file)
        file_row.addWidget(self.btn_choose)
        file_row.addSpacing(12)
        self.lbl_sheet = _label()
        bind(self, self.lbl_sheet, "Sheet")
        file_row.addWidget(self.lbl_sheet)
        self.cmb_sheet = QComboBox()
        self.cmb_sheet.setObjectName("formSelect")
        self.cmb_sheet.setMinimumWidth(130)
        self.cmb_sheet.currentIndexChanged.connect(self._on_sheet_changed)
        file_row.addWidget(self.cmb_sheet)
        column.addLayout(file_row)

        # 1 what the data is
        what = _label("sectionTitle")
        bind(self, what, "1  What the data is")
        column.addWidget(what)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        kind_label = _label()
        bind(self, kind_label, "Load type")
        grid.addWidget(kind_label, 0, 0, Qt.AlignmentFlag.AlignTop)
        self.rad_building = QRadioButton()
        bind(self, self.rad_building, "Building load: heating / cooling demand of the building")
        self.rad_ground = QRadioButton()
        bind(self, self.rad_ground, "Ground load: heat taken from / put into the ground by the BHE field")
        self.grp_kind = QButtonGroup(self)
        kinds = QVBoxLayout()
        kinds.setSpacing(4)
        for button in (self.rad_building, self.rad_ground):
            button.setObjectName("hpRadio")
            self.grp_kind.addButton(button)
            kinds.addWidget(button)
        self.rad_building.setChecked(True)
        self.grp_kind.buttonToggled.connect(self._on_kind_toggled)
        grid.addLayout(kinds, 0, 1, 1, 2)

        res_label = _label()
        bind(self, res_label, "Time resolution")
        grid.addWidget(res_label, 1, 0)
        self.cmb_resolution = QComboBox()
        self.cmb_resolution.setObjectName("formSelect")
        self.cmb_resolution.setMinimumWidth(220)
        self.cmb_resolution.currentIndexChanged.connect(self._on_resolution_changed)
        grid.addWidget(self.cmb_resolution, 1, 1)
        self.lbl_resolution_note = _label("fieldNote", wrap=True)
        grid.addWidget(self.lbl_resolution_note, 1, 2)

        years_label = _label()
        bind(self, years_label, "Years in the data")
        grid.addWidget(years_label, 2, 0)
        self.cmb_years = QComboBox()
        self.cmb_years.setObjectName("formSelect")
        self.cmb_years.setMinimumWidth(220)
        self.cmb_years.currentIndexChanged.connect(self._on_years_changed)
        grid.addWidget(self.cmb_years, 2, 1)
        self.chk_repeat = QCheckBox()
        self.chk_repeat.setObjectName("hpCheck")
        self.chk_repeat.toggled.connect(self._update)
        grid.addWidget(self.chk_repeat, 2, 2)

        unit_label = _label()
        bind(self, unit_label, "Unit")
        grid.addWidget(unit_label, 3, 0)
        self.cmb_unit = QComboBox()
        self.cmb_unit.setObjectName("formSelect")
        self.cmb_unit.setMinimumWidth(220)
        self.cmb_unit.currentIndexChanged.connect(self._update)
        grid.addWidget(self.cmb_unit, 3, 1)
        self.lbl_unit_note = _label("fieldNote", wrap=True)
        grid.addWidget(self.lbl_unit_note, 3, 2)
        grid.setColumnStretch(2, 1)
        column.addLayout(grid)

        # 2 which column is what
        which = _label("sectionTitle")
        bind(self, which, "2  Which column is what")
        column.addWidget(which)
        self.preview = QTableWidget(0, 0)
        self.preview.setObjectName("demandTable")
        self.preview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.preview.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.preview.setWordWrap(False)
        self.preview.setMinimumHeight(120)
        column.addWidget(self.preview)
        self.lbl_preview_note = _label("hintLabel", wrap=True)
        column.addWidget(self.lbl_preview_note)

        extra = QGridLayout()
        extra.setHorizontalSpacing(12)
        extra.setVerticalSpacing(8)
        self.lbl_sign = _label()
        bind(self, self.lbl_sign, "Sign of the net column")
        extra.addWidget(self.lbl_sign, 0, 0)
        self.cmb_sign = QComboBox()
        self.cmb_sign.setObjectName("formSelect")
        self.cmb_sign.setMinimumWidth(220)
        self.cmb_sign.currentIndexChanged.connect(self._update)
        extra.addWidget(self.cmb_sign, 0, 1)
        self.lbl_curve = _label()
        bind(self, self.lbl_curve, "Monthly distribution")
        self.tip_curve = InfoTip(lambda: QCoreApplication.translate("ImportAssistant", "Annual values only: each year's energy is spread over the months with the curve of this load template, hot water evenly."))
        self.row_curve = with_info(self.lbl_curve, self.tip_curve)
        extra.addWidget(self.row_curve, 1, 0)
        self.cmb_curve = QComboBox()
        self.cmb_curve.setObjectName("formSelect")
        self.cmb_curve.setMinimumWidth(220)
        self.cmb_curve.currentIndexChanged.connect(self._update)
        extra.addWidget(self.cmb_curve, 1, 1)
        extra.setColumnStretch(2, 1)
        column.addLayout(extra)

        self.lbl_result = _label("resultLine", wrap=True)
        column.addWidget(self.lbl_result)
        self.lbl_messages = _label("hintLabel", wrap=True)
        column.addWidget(self.lbl_messages)
        self.lbl_problems = _label("fieldNote", wrap=True)
        _set_state(self.lbl_problems, "error")
        self.lbl_problems.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        column.addWidget(self.lbl_problems)
        column.addStretch(1)

        self.btn_cancel, self.btn_import = add_dialog_footer(
            column, self.reject, self._on_import, save_text="Import"
        )
        bind(self, self.btn_import, "Import")

        self._fill_static()
        self.resize(980, 800)
        ui_utils.fit_to_screen(self, frac=0.92, min_w=760, min_h=600, over=parent)
        if path:
            self.load_file(path)
        else:
            self._update()

    # ------------------------------------------------------------------ texts
    def _fill_static(self) -> None:
        """The items of the resolution, unit and curve boxes."""
        filling, self._filling = self._filling, True
        try:
            self.cmb_resolution.clear()
            for name in demand_import.RESOLUTIONS:
                self.cmb_resolution.addItem(demand_import.resolution_name(name), name)
            self.cmb_unit.clear()
            for unit in demand_import.UNITS:
                if unit in demand_import.POWER_UNITS:
                    text = self.tr("%1 (mean power)").replace("%1", unit)
                else:
                    text = self.tr("%1 per value").replace("%1", unit)
                self.cmb_unit.addItem(text, unit)
            self.cmb_curve.clear()
            for item in load_templates():
                self.cmb_curve.addItem(template_title(item["name"]), item["name"])
        finally:
            self._filling = filling
        self._fill_sign()

    def _kind(self) -> str:
        if self.rad_ground.isChecked():
            return demand_model.KIND_GROUND
        return demand_model.KIND_BUILDING

    def _role_items(self, kind: str) -> list:
        """``[(role, text)]`` of the column uses of ``kind``."""
        if kind == demand_model.KIND_GROUND:
            return [
                ("none", self.tr("Not used")),
                ("heat", self.tr("Extraction")),
                ("cool", self.tr("Injection")),
                ("net", self.tr("Net load (extraction +, injection −)")),
            ]
        return [
            ("none", self.tr("Not used")),
            ("heat", self.tr("Heating")),
            ("cool", self.tr("Cooling")),
            ("dhw", self.tr("Hot water")),
            ("net", self.tr("Net load (heating +, cooling −)")),
        ]

    def _fill_sign(self) -> None:
        current = self.cmb_sign.currentData() or 1
        filling, self._filling = self._filling, True
        try:
            self.cmb_sign.clear()
            if self._kind() == demand_model.KIND_GROUND:
                self.cmb_sign.addItem(self.tr("Extraction +, injection −"), 1)
                self.cmb_sign.addItem(self.tr("Injection +, extraction −"), -1)
            else:
                self.cmb_sign.addItem(self.tr("Heating +, cooling −"), 1)
                self.cmb_sign.addItem(self.tr("Cooling +, heating −"), -1)
            self.cmb_sign.setCurrentIndex(0 if current >= 0 else 1)
        finally:
            self._filling = filling

    # ------------------------------------------------------------------ file
    def choose_file(self) -> None:
        """Ask for a file and read it."""
        start = os.path.dirname(self._path) if self._path else paths.data_dir()
        path, _ = QFileDialog.getOpenFileName(self, self.tr("Import load data"), start, self.tr("Load data (*.csv *.txt *.xlsx *.xlsm *.xls);;All files (*)"))
        if path:
            self.load_file(path)

    def load_file(self, path, sheet=None) -> bool:
        """Read ``path`` (a sheet of a workbook: ``sheet``, default the one with the most rows
        of numbers) and guess what the data is; False when it cannot be read (the reason
        is shown in red)."""
        self._path = str(path)
        self.inp_file.setText(self._path)
        self.inp_file.setToolTip(self._path)
        try:
            raw = demand_import.read_table(self._path, sheet)
        except demand_import.ImportProblem as exc:
            self.raw = None
            self.notes = {}
            self._read_problem = str(exc)
            self._show_sheets(None)
            self._fill_preview()
            self._update()
            return False
        self._read_problem = ""
        self.raw = raw
        spec, self.notes = demand_import.guess_spec(raw, self._years)
        spec = self._previous_choices(spec)
        self._show_sheets(raw)
        self._apply_spec_to_widgets(spec)
        self._update()
        return True

    def _show_sheets(self, raw) -> None:
        filling, self._filling = self._filling, True
        try:
            self.cmb_sheet.clear()
            sheets = tuple(raw.sheets) if raw is not None else ()
            for name in sheets:
                self.cmb_sheet.addItem(name, name)
            if raw is not None and raw.sheet is not None:
                self.cmb_sheet.setCurrentIndex(max(0, self.cmb_sheet.findData(raw.sheet)))
        finally:
            self._filling = filling
        shown = raw is not None and raw.file_type == "xlsx"
        self.lbl_sheet.setVisible(shown)
        self.cmb_sheet.setVisible(shown)

    def _on_sheet_changed(self, _index) -> None:
        if self._filling or self.raw is None or not self._path:
            return
        sheet = self.cmb_sheet.currentData()
        if sheet and sheet != self.raw.sheet:
            self.load_file(self._path, sheet)

    def _previous_choices(self, spec):
        """``spec`` with the choices of the last import of the same file (and sheet)."""
        record = self._previous
        raw = self.raw
        if not record or raw is None or record.get("origin") != "file":
            return spec
        if record.get("file") != os.path.basename(self._path or ""):
            return spec
        if record.get("sheet") not in (None, raw.sheet):
            return spec
        names = {raw.column_name(c): c for c in range(raw.width)}
        roles = ["none"] * raw.width
        columns = record.get("columns") if isinstance(record.get("columns"), dict) else {}
        found_all = bool(columns)
        for role, label in columns.items():
            if role not in demand_import.ROLES:
                continue
            for name in str(label).split(" + "):
                if name in names:
                    roles[names[name]] = role
                else:
                    found_all = False
        kind = record.get("kind")
        if kind not in (demand_model.KIND_BUILDING, demand_model.KIND_GROUND):
            kind = spec.kind
        resolution = record.get("resolution")
        if resolution not in demand_import.RESOLUTIONS:
            resolution = spec.resolution
        unit = record.get("unit") if record.get("unit") in demand_import.UNITS else spec.unit
        years = spec.years
        if isinstance(record.get("years"), int):
            years = max(2, spec.years) if record["years"] > 1 else 1
        return demand_import.ImportSpec(
            kind=kind,
            resolution=resolution,
            years=years,
            repeat=spec.repeat,
            unit=unit,
            roles=tuple(roles) if found_all else spec.roles,
            sign=-1 if record.get("sign") == -1 else 1,
            curve=record.get("curve") or spec.curve,
        )

    # ------------------------------------------------------------------ widgets
    def _apply_spec_to_widgets(self, spec) -> None:
        """Show ``spec`` in the widgets (no import is run until :meth:`_update`)."""
        filling, self._filling = self._filling, True
        try:
            ground = spec.kind == demand_model.KIND_GROUND
            (self.rad_ground if ground else self.rad_building).setChecked(True)
            resolution = self.cmb_resolution.findData(spec.resolution)
            self.cmb_resolution.setCurrentIndex(max(0, resolution))
            self.cmb_unit.setCurrentIndex(max(0, self.cmb_unit.findData(spec.unit)))
            if spec.curve:
                self.cmb_curve.setCurrentIndex(max(0, self.cmb_curve.findData(spec.curve)))
            self._fill_sign()
            self.cmb_sign.setCurrentIndex(0 if spec.sign >= 0 else 1)
            self._fill_years(prefer_multi=spec.years > 1)
            self.chk_repeat.setChecked(bool(spec.repeat))
            self._fill_preview(spec.roles)
        finally:
            self._filling = filling
        self.lbl_resolution_note.setText(self.notes.get("resolution", ""))
        self.lbl_unit_note.setText(self.notes.get("unit", ""))

    def _resolution(self) -> str:
        return self.cmb_resolution.currentData() or "hourly"

    def _data_years(self) -> int:
        """The whole years the rows hold at the chosen resolution (1 at least)."""
        if self.raw is None:
            return 1
        n = self.raw.n_rows
        resolution = self._resolution()
        leap = demand_import.LEAP_VALUES.get(resolution)
        if leap and n % leap == 0 and n // leap >= 1:
            return n // leap
        return max(1, n // demand_import.VALUES_PER_YEAR[resolution])

    def _fill_years(self, prefer_multi=None) -> None:
        """The items of "Years in the data": one year, and the years the data holds."""
        if prefer_multi is None:
            multi = self.cmb_years.currentData() not in (None, 1)
        else:
            multi = bool(prefer_multi)
        k = self._data_years()
        filling, self._filling = self._filling, True
        try:
            self.cmb_years.clear()
            self.cmb_years.addItem(self.tr("1 year (used for every operating year)"), 1)
            if k >= 2:
                self.cmb_years.addItem(self.tr("%1 years").replace("%1", str(k)), k)
            self.cmb_years.setCurrentIndex(1 if multi and k >= 2 else 0)
        finally:
            self._filling = filling
        self._sync_repeat()

    def _sync_repeat(self) -> None:
        """"Repeat the last year" for data of 2 to N - 1 of the N operating years."""
        k = int(self.cmb_years.currentData() or 1)
        n = self._years or 0
        shown = k >= 2 and n > k
        if shown:
            if n - k == 1:
                text = self.tr("Repeat the last year for year %1").replace("%1", str(n))
            else:
                text = table_import.fill(self.tr("Repeat the last year for years %1 to %2"), k + 1, n)
            self.chk_repeat.setText(text)
        self._repeat_shown = shown
        self.chk_repeat.setVisible(shown)

    def _fill_preview(self, roles=None) -> None:
        """The preview: a use per column above the first data rows."""
        raw = self.raw
        table = self.preview
        table.clear()
        self.role_boxes = []
        if raw is None:
            table.setRowCount(0)
            table.setColumnCount(0)
            self.lbl_preview_note.setText("")
            return
        width = raw.width
        rows = list(raw.preview)
        table.setColumnCount(width)
        table.setRowCount(1 + len(rows))
        table.setHorizontalHeaderLabels([raw.column_name(c) for c in range(width)])
        labels = [self.tr("Use as")] + [str(int(n)) for n in raw.row_numbers[: len(rows)]]
        table.setVerticalHeaderLabels(labels)
        roles = list(roles or ()) + ["none"] * max(0, width - len(roles or ()))
        items = self._role_items(self._kind())
        for c in range(width):
            box = QComboBox()
            box.setObjectName("formSelect")
            for role, text in items:
                box.addItem(text, role)
            box.setCurrentIndex(max(0, box.findData(roles[c])))
            box.currentIndexChanged.connect(self._update)
            table.setCellWidget(0, c, box)
            self.role_boxes.append(box)
        for r, cells in enumerate(rows, start=1):
            for c in range(width):
                item = QTableWidgetItem(str(cells[c]) if c < len(cells) else "")
                item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
                table.setItem(r, c, item)
        table.setRowHeight(0, 38)
        full = table.horizontalHeader().sizeHint().height() + 2 * table.frameWidth() + 2
        full += sum(table.rowHeight(r) for r in range(table.rowCount()))
        if width > 6:
            full += table.horizontalScrollBar().sizeHint().height()
        table.setMaximumHeight(max(full, 120))
        header = table.horizontalHeader()
        header.setMinimumSectionSize(110)
        header.setSectionResizeMode(
            QHeaderView.ResizeMode.Stretch if width <= 6 else QHeaderView.ResizeMode.Interactive
        )
        if raw.header is not None:
            text = table_import.fill(self.tr("Header in row %1; %2 data rows; columns with the same use are added."), raw.header_row, raw.n_rows)
        else:
            text = self.tr("No header row; %1 data rows; columns with the same use are added.").replace("%1", str(raw.n_rows))
        note = self.notes.get("columns", "")
        self.lbl_preview_note.setText(text + (" " + note if note else ""))

    def _roles(self) -> tuple:
        return tuple(box.currentData() or "none" for box in self.role_boxes)

    def _on_kind_toggled(self, _button, checked) -> None:
        if not checked or self._filling:
            return
        roles = self._roles()
        allowed = _GROUND_ROLES if self._kind() == demand_model.KIND_GROUND else _BUILDING_ROLES
        roles = tuple(role if role in allowed else "none" for role in roles)
        self._fill_sign()
        self._fill_preview(roles)
        self._update()

    def _on_resolution_changed(self, _index) -> None:
        if self._filling:
            return
        self._fill_years()
        self._update()

    def _on_years_changed(self, _index) -> None:
        if self._filling:
            return
        self._sync_repeat()
        self._update()

    # ------------------------------------------------------------------ result
    def spec(self) -> demand_import.ImportSpec:
        """The choices as an :class:`gui.core.demand_import.ImportSpec`."""
        k = int(self.cmb_years.currentData() or 1)
        return demand_import.ImportSpec(
            kind=self._kind(),
            resolution=self._resolution(),
            years=k,
            repeat=bool(self._repeat_shown and self.chk_repeat.isChecked()),
            unit=self.cmb_unit.currentData() or "kW",
            roles=self._roles(),
            sign=int(self.cmb_sign.currentData() or 1),
            curve=self.cmb_curve.currentData(),
        )

    def result(self) -> Optional[demand_import.ImportResult]:
        """The import of the current choices, None while it is blocked (:meth:`problems`)."""
        return self._result

    def problems(self) -> list:
        """What blocks the import (texts in the app language)."""
        return list(self._problems)

    def _update(self, *_args) -> None:
        """Import the data with the current choices again: the result line, the reasons
        that block it (red) and the Import button."""
        if self._filling:
            return
        raw = self.raw
        spec = None
        if raw is not None:
            spec = self.spec()
            uses_net = "net" in spec.roles
            self.lbl_sign.setVisible(uses_net)
            self.cmb_sign.setVisible(uses_net)
            annual = spec.resolution == "annual"
            self.row_curve.setVisible(annual)
            self.cmb_curve.setVisible(annual)
        else:
            self.lbl_sign.setVisible(False)
            self.cmb_sign.setVisible(False)
            self.row_curve.setVisible(False)
            self.cmb_curve.setVisible(False)
        self._result = None
        if raw is None:
            if self._read_problem:
                self._problems = [self._read_problem]
            elif self._path:
                self._problems = []
            else:
                self._problems = [self.tr("Choose a CSV, TXT or XLSX file with the load data.")]
        else:
            try:
                self._result = demand_import.apply_spec(raw, spec, self._years, path=self._path)
                self._problems = []
            except demand_import.ImportProblem as exc:
                self._problems = list(exc.problems)
        if self._result is not None:
            result = self._result
            kind_text = self.tr("Building load") if spec.kind == demand_model.KIND_BUILDING else self.tr("Ground load")
            one_year = int(spec.years) <= 1
            summary = " · ".join(
                (
                    demand_import.option_name(spec.resolution, one_year),
                    kind_text,
                    demand_import.totals_text(result.totals, spec.kind),
                )
            )
            self.lbl_result.setText(self.tr("Result: %1").replace("%1", summary))
            self.lbl_messages.setText("\n".join(result.messages))
        else:
            self.lbl_result.setText("")
            self.lbl_messages.setText("")
        self.lbl_result.setVisible(bool(self.lbl_result.text()))
        self.lbl_messages.setVisible(bool(self.lbl_messages.text()))
        self.lbl_problems.setText("\n".join(self._problems))
        self.lbl_problems.setVisible(bool(self._problems))
        self.btn_import.setEnabled(self._result is not None)

    def _on_import(self) -> None:
        if self._result is not None:
            self.accept()

    def retranslateUi(self):  # noqa: N802 (Qt naming)
        """Update the texts made in code for the current language."""
        roles = self._roles()
        sign = self.cmb_sign.currentData()
        self._fill_static()
        self.cmb_sign.setCurrentIndex(0 if (sign or 1) >= 0 else 1)
        self._fill_years()
        self._fill_preview(roles)
        self._update()


# ---------------------------------------------------------------------------
# template dialog
# ---------------------------------------------------------------------------
class TemplateDialog(QDialog):
    """"From template": the load type of the totals, a load curve, the annual totals and
    optional peaks.  After Accepted: :attr:`result`
    (:class:`gui.core.demand_import.ImportResult`), :attr:`powers` ``{kind: W}`` (the peak
    fields that were filled) and :attr:`hours` (their duration).

    Batch P1: a template replaces the load data and the peak loads (PE-11a: an empty peak
    field sets no peak of that type).  The right column "Monthly distribution [%]" (V-01a)
    shows the curve's shares of the year per month (one decimal shown, full precision
    kept) and can be edited: Apply then spreads the totals with the edited shares (their
    sum must be 100 % for each type with a total, ±0.1 %; "Scale to 100 %" normalises), the
    ``import`` record keeps them (:attr:`edited`), and "Save as load template…" stores them
    in the library.  An untouched grid gives exactly the curve's profile.  ``peak_dhw``:
    the demand's heating peaks include the hot water (V-05b; the caption follows)."""

    def __init__(self, parent=None, *, kind=demand_model.KIND_BUILDING, peak_dhw=False):
        super().__init__(parent)
        bind(self, self, "OptiGeoS - From template", how="window")
        self.setObjectName("demandDialog")
        apply_style(self, "demand.qss")
        self.result: Optional[demand_import.ImportResult] = None
        self.powers: dict = {}
        self.hours = DEFAULT_PEAK_HOURS
        self._templates = load_templates()
        self._peak_dhw = bool(peak_dhw)
        # the monthly distribution [%] (full precision), its cells with text that is no
        # number {(kind, month index): text} and whether the user edited it (V-01a)
        self._dist = {kind: [0.0] * 12 for kind in _DIST_KINDS}
        self._bad = {}
        self.edited = False
        self._curve_index = 0
        self._filling = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 20)
        outer.setSpacing(8)
        title = _label("cardTitle")
        bind(self, title, "From template")
        outer.addWidget(title)
        columns = QHBoxLayout()
        columns.setSpacing(28)
        column = QVBoxLayout()
        column.setSpacing(8)

        kind_label = _label()
        bind(self, kind_label, "The totals are")
        column.addWidget(kind_label)
        self.rad_building = QRadioButton()
        bind(self, self.rad_building, "Building load (heating / cooling demand)")
        self.rad_ground = QRadioButton()
        bind(self, self.rad_ground, "Ground load (extraction / injection)")
        self.grp_kind = QButtonGroup(self)
        for button in (self.rad_building, self.rad_ground):
            button.setObjectName("hpRadio")
            self.grp_kind.addButton(button)
            column.addWidget(button)
        ground = kind == demand_model.KIND_GROUND
        (self.rad_ground if ground else self.rad_building).setChecked(True)

        curve_label = _label()
        bind(self, curve_label, "Load curve")
        column.addWidget(curve_label)
        self.cmb_curve = QComboBox()
        self.cmb_curve.setObjectName("formSelect")
        self.cmb_curve.setMinimumHeight(36)
        for item in self._templates:
            self.cmb_curve.addItem(template_title(item["name"]), item["name"])
        column.addWidget(self.cmb_curve)

        def amount(text="0"):
            label = _label(wrap=True)
            column.addWidget(label)
            edit = QLineEdit(text)
            edit.setObjectName("formInput")
            edit.setMinimumHeight(36)
            column.addWidget(edit)
            return label, edit

        self.lbl_heat, self.inp_heat = amount()
        self.lbl_cool, self.inp_cool = amount()
        self.lbl_kind_note = _label("hintLabel", wrap=True)
        column.addWidget(self.lbl_kind_note)
        self.lbl_heat_peak, self.inp_heat_peak = amount("")
        self.lbl_cool_peak, self.inp_cool_peak = amount("")
        bind(self, self.lbl_cool_peak, "Cooling peak [kW]")
        self.lbl_hours, self.inp_hours = amount(str(DEFAULT_PEAK_HOURS))
        bind(self, self.lbl_hours, "Duration [h]")
        note = _label("hintLabel", wrap=True)
        bind(self, note, "A template replaces the load data and the peak loads. A peak power entered here is set in every month with energy of that type (6 h at the end of the month, editable in the monthly table); an empty field sets no peak of that type.")
        column.addWidget(note)
        column.addStretch(1)
        columns.addLayout(column, 1)
        columns.addLayout(self._build_distribution(), 1)
        outer.addLayout(columns, 1)
        self.btn_cancel, self.btn_apply = add_dialog_footer(
            outer, self.reject, self._accept, save_text="Apply"
        )
        bind(self, self.btn_apply, "Apply")

        self.grp_kind.buttonToggled.connect(lambda *_: self._sync_texts())
        self.cmb_curve.currentIndexChanged.connect(self._on_curve_changed)
        self.inp_heat.textChanged.connect(self._show_distribution)
        self.inp_cool.textChanged.connect(self._show_distribution)
        self._sync_texts()
        self._fill_from_curve()
        self.resize(820, 740)
        ui_utils.fit_to_screen(self, frac=0.92, min_w=760, min_h=660, over=parent)

    # ------------------------------------------------------------------ distribution
    def _build_distribution(self) -> QVBoxLayout:
        """The right column: the monthly shares [%] of heating and cooling, their sums,
        "Scale to 100 %" and "Save as load template…" (V-01a)."""
        right = QVBoxLayout()
        right.setSpacing(6)
        caption = _label()
        bind(self, caption, "Monthly distribution [%]")
        right.addWidget(caption)
        self.lbl_dist_source = _label("hintLabel", wrap=True)
        right.addWidget(self.lbl_dist_source)
        self.tbl_dist = QTableWidget(13, 3)
        self.tbl_dist.setObjectName("distributionTable")
        self.tbl_dist.verticalHeader().setVisible(False)
        self.tbl_dist.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tbl_dist.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.AnyKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.tbl_dist.verticalHeader().setDefaultSectionSize(24)
        header = self.tbl_dist.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for row in range(13):
            for col in range(3):
                item = QTableWidgetItem("")
                align = Qt.AlignmentFlag.AlignLeft if col == 0 else Qt.AlignmentFlag.AlignRight
                item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | align)
                self.tbl_dist.setItem(row, col, item)
        self._fit_dist_height()
        self.tbl_dist.itemChanged.connect(self._on_dist_edited)
        right.addWidget(self.tbl_dist)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.btn_scale = QPushButton()
        bind(self, self.btn_scale, "Scale to 100 %")
        self.btn_save_curve = QPushButton()
        bind(self, self.btn_save_curve, "Save as load template…")
        for button in (self.btn_scale, self.btn_save_curve):
            button.setObjectName("outlineButton")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            buttons.addWidget(button)
        buttons.addStretch(1)
        self.btn_scale.clicked.connect(self.scale_to_100)
        self.btn_save_curve.clicked.connect(self._ask_save_curve)
        right.addLayout(buttons)
        self.lbl_dist_problem = _label("fieldNote", wrap=True)
        _set_state(self.lbl_dist_problem, "error")
        self.lbl_dist_problem.hide()
        right.addWidget(self.lbl_dist_problem)
        right.addStretch(1)
        return right

    def _fit_dist_height(self) -> None:
        """The distribution table as high as its header and all 13 rows as they are drawn
        (batch P3, S063: a fixed 24 px per row and the header's height before the style and
        the app font applied cut the sum row)."""
        table = self.tbl_dist
        height = (
            table.horizontalHeader().sizeHint().height()
            + table.verticalHeader().length()
            + 2 * table.frameWidth()
        )
        if table.horizontalScrollBar().maximum() > 0:
            height += table.horizontalScrollBar().sizeHint().height()
        table.setMinimumHeight(height)

    def showEvent(self, event):  # noqa: N802 (Qt API)
        """Shown (style and font applied): the distribution table fits its rows (S063)."""
        super().showEvent(event)
        self._fit_dist_height()

    def _curve(self) -> Optional[dict]:
        """The chosen load curve (``{"name", "heat", "cool", "shipped"}``)."""
        name = self.cmb_curve.currentData()
        return next((item for item in self._templates if item["name"] == name), None)

    def distribution(self) -> dict:
        """The monthly shares [%] as shown: ``{"heat": [12], "cool": [12]}``."""
        return {kind: list(self._dist[kind]) for kind in _DIST_KINDS}

    def _fill_from_curve(self) -> None:
        """The grid from the chosen curve, normalised to 100 % (not edited)."""
        curve = self._curve()
        for kind in _DIST_KINDS:
            shares = [float(v) for v in (curve or {}).get(kind) or [0.0] * 12]
            total = math.fsum(shares)
            self._dist[kind] = [v / total * 100.0 for v in shares] if total > 0 else [0.0] * 12
        self._bad = {}
        self.edited = False
        self._curve_index = max(0, self.cmb_curve.currentIndex())
        self._show_distribution()

    def _confirm_replace(self, name: str) -> bool:
        """Ask before an edited distribution is replaced by the curve ``name``."""
        answer = QMessageBox.question(
            self,
            self.tr("From template"),
            self.tr("Replace your monthly distribution with the curve „%1“?").replace("%1", name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _on_curve_changed(self, index) -> None:
        """Another curve: the grid is filled again (after a question when it was edited)."""
        if index < 0 or self._filling:
            return
        if (self.edited or self._bad) and not self._confirm_replace(self.cmb_curve.currentText()):
            self.cmb_curve.blockSignals(True)
            self.cmb_curve.setCurrentIndex(self._curve_index)
            self.cmb_curve.blockSignals(False)
            return
        self._fill_from_curve()

    def _sum(self, kind) -> float:
        return math.fsum(self._dist[kind])

    def _totals(self) -> dict:
        """``{kind: annual total}`` of the fields (0 when blank or not a number)."""
        out = {}
        for kind, edit in (("heat", self.inp_heat), ("cool", self.inp_cool)):
            value = parse_number(edit.text())
            out[kind] = value if value is not None else 0.0
        return out

    def _sum_wrong(self, kind, totals) -> bool:
        """The shares of ``kind`` do not add up to 100 % (±0.1 %) while it has a total."""
        return totals.get(kind, 0.0) > 0 and abs(self._sum(kind) - 100.0) > _SUM_TOLERANCE

    def distribution_problem(self) -> str:
        """What keeps Apply from using the edited shares ("" when they can be used or are
        not edited)."""
        if self._bad:
            return self.tr("A share is not a number or below 0: type a share of 0 % or more.")
        if not self.edited:
            return ""
        totals = self._totals()
        for kind in _DIST_KINDS:
            if self._sum_wrong(kind, totals):
                if kind == "heat":
                    text = self.tr("The heating shares add up to %1 %: they must add up to 100 %.")
                else:
                    text = self.tr("The cooling shares add up to %1 %: they must add up to 100 %.")
                return text.replace("%1", f"{self._sum(kind):.1f}")
        return ""

    def _show_distribution(self, *_args) -> None:
        """Write the grid, the sums (red when they are not 100 % for a type with a total)
        and the caption."""
        totals = self._totals()
        self._filling = True
        self.tbl_dist.blockSignals(True)
        try:
            for row in range(12):
                cell = self.tbl_dist.item(row, 0)
                cell.setText(month_name(row + 1))
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
                for col, kind in ((1, "heat"), (2, "cool")):
                    cell = self.tbl_dist.item(row, col)
                    bad = self._bad.get((kind, row))
                    cell.setText(bad if bad is not None else f"{self._dist[kind][row]:.1f}")
                    cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
                                  | Qt.ItemFlag.ItemIsEditable)
                    cell.setBackground(QBrush(QColor(_BAD_FILL)) if bad is not None else QBrush())
                    cell.setToolTip(self.tr("Not a number: type a share of 0 % or more.") if bad is not None else "")
            sum_cell = self.tbl_dist.item(12, 0)
            sum_cell.setText(self.tr("Sum"))
            sum_cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
            bold = QFont(self.tbl_dist.font())
            bold.setBold(True)
            for col, kind in ((1, "heat"), (2, "cool")):
                cell = self.tbl_dist.item(12, col)
                cell.setText(f"{self._sum(kind):.1f}")
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled)
                cell.setFont(bold)
                wrong = self._sum_wrong(kind, totals)
                cell.setBackground(QBrush(QColor(_BAD_FILL)) if wrong else QBrush())
            sum_cell.setFont(bold)
        finally:
            self.tbl_dist.blockSignals(False)
            self._filling = False
        self.tbl_dist.setHorizontalHeaderLabels(
            [self.tr("Month"), self.tr("Heating [%]"), self.tr("Cooling [%]")]
        )
        self._fit_dist_height()
        curve = self._curve()
        name = template_title(curve["name"]) if curve else ""
        if self.edited or self._bad:
            source = self.tr("Own distribution (from: %1)").replace("%1", name)
        else:
            source = self.tr("Shares of the annual total per month, from the curve. Edit them for an own distribution.")
        self.lbl_dist_source.setText(source)
        problem = self.distribution_problem()
        self.lbl_dist_problem.setText(problem)
        self.lbl_dist_problem.setVisible(bool(problem))

    def _on_dist_edited(self, item) -> None:
        """A share typed: a number of 0 or more is taken (the grid is edited from now on),
        text that is no number stays red and is not taken."""
        if self._filling:
            return
        row, col = item.row(), item.column()
        if row >= 12 or col not in (1, 2):
            self._show_distribution()
            return
        kind = "heat" if col == 1 else "cool"
        text = item.text().strip()
        value = parse_number(text)
        if value is None or value < 0:
            self._bad[(kind, row)] = text
        else:
            self._bad.pop((kind, row), None)
            if f"{value:.1f}" != f"{self._dist[kind][row]:.1f}":
                self._dist[kind][row] = float(value)
                self.edited = True
        self._show_distribution()

    def set_share(self, kind: str, month: int, text) -> None:
        """Type ``text`` as the share of ``month`` (1..12) of ``kind``, as an edit would (for
        checks and scripts)."""
        self.tbl_dist.item(int(month) - 1, 1 if kind == "heat" else 2).setText(str(text))

    def scale_to_100(self) -> None:
        """Scale the shares of each type to a sum of 100 % (a type without shares stays)."""
        changed = False
        for kind in _DIST_KINDS:
            total = self._sum(kind)
            if total > 0 and abs(total - 100.0) > 1e-9:
                self._dist[kind] = [v / total * 100.0 for v in self._dist[kind]]
                changed = True
        if changed:
            self.edited = True
        self._show_distribution()

    def _ask_save_curve(self) -> None:
        """Ask for a name and store the shares as one of the user's load templates."""
        if self._bad:
            self._warn(self.distribution_problem())
            return
        curve = self._curve()
        default = template_title(curve["name"]) if curve else ""
        if self.edited and default:
            default = self.tr("%1 (own)").replace("%1", default)
        name, ok = QInputDialog.getText(
            self, self.tr("Save as load template"), self.tr("Name of the load template:"), text=default
        )
        if ok:
            self.save_curve(name)

    def save_curve(self, name) -> bool:
        """Store the shares as the user's load template ``name`` (library: Load templates)
        and choose it; True when it was saved."""
        name = str(name or "").strip()
        if not name:
            return False
        if is_shipped(name):
            self._warn(self.tr("„%1“ is a load template supplied with the program: choose another name.").replace("%1", name))
            return False
        exists = any(item["name"].casefold() == name.casefold() for item in self._templates)
        if exists and not self._confirm_overwrite(name):
            return False
        heat, cool = self._dist["heat"], self._dist["cool"]
        try:
            save_template(name, heat, cool)
        except ValueError:
            self._warn(self.tr("Enter at least one heating or cooling share above 0 %."))
            return False
        except STORE_ERRORS as exc:
            # plain text; the technical reason only under "Show details"
            run_log_ui.show_failure(
                self,
                self.tr("Save as load template"),
                self.tr("The load template „%1“ could not be saved in the library. Please check that the data folder can be written and that no other program has the library open, then try again.").replace("%1", name),
                details=str(exc),
                warning=True,
            )
            return False
        self._templates = load_templates()
        self._filling = True
        try:
            self.cmb_curve.clear()
            for item in self._templates:
                self.cmb_curve.addItem(template_title(item["name"]), item["name"])
            index = next((i for i, item in enumerate(self._templates)
                          if item["name"].casefold() == name.casefold()), 0)
            self.cmb_curve.setCurrentIndex(index)
        finally:
            self._filling = False
        self._curve_index = self.cmb_curve.currentIndex()
        # the grid is the stored curve now: Apply uses that curve (the same shares)
        self.edited = False
        self._show_distribution()
        return True

    def _confirm_overwrite(self, name: str) -> bool:
        """Ask before the user's load template ``name`` is replaced."""
        answer = QMessageBox.question(
            self,
            self.tr("Save as load template"),
            self.tr("A load template „%1“ exists. Replace it?").replace("%1", name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    # ------------------------------------------------------------------ texts and apply
    def kind(self) -> str:
        """The load type of the totals: "building" or "ground"."""
        if self.rad_ground.isChecked():
            return demand_model.KIND_GROUND
        return demand_model.KIND_BUILDING

    def _sync_texts(self) -> None:
        """The captions and the note follow the load type (and what a heating peak is,
        V-05)."""
        ground = self.kind() == demand_model.KIND_GROUND
        if ground:
            self.lbl_heat.setText(self.tr("Heat extracted from the ground [MWh/a]"))
            self.lbl_cool.setText(self.tr("Heat injected into the ground [MWh/a]"))
            text = self.tr("Ground load: the heat taken from and put into the ground, used as it is.")
        else:
            self.lbl_heat.setText(self.tr("Building heating demand [MWh/a]"))
            self.lbl_cool.setText(self.tr("Building cooling demand [MWh/a]"))
            text = self.tr("Building load: the demand window converts it to ground load as set under Conversion to ground load.")
        if self._peak_dhw and ground:
            peak = self.tr("Extraction peak incl. hot water [kW]")
        elif self._peak_dhw:
            peak = self.tr("Heating peak incl. hot water (heat-pump capacity) [kW]")
        elif ground:
            peak = self.tr("Extraction peak, without hot water [kW]")
        else:
            peak = self.tr("Heating peak of the building, without hot water [kW]")
        self.lbl_heat_peak.setText(peak)
        dhw = self.tr("Domestic hot water is not part of these totals: it is entered in the demand window.")
        self.lbl_kind_note.setText(text + " " + dhw)
        if hasattr(self, "tbl_dist"):
            self._show_distribution()

    def _warn(self, text: str) -> None:
        QMessageBox.warning(self, self.tr("From template"), text)

    def _accept(self) -> None:
        """Check the fields and build the result; a problem is shown and the dialog stays."""
        powers = {}
        for kind, edit in (("heat", self.inp_heat_peak), ("cool", self.inp_cool_peak)):
            if not edit.text().strip():
                continue  # no peaks of that type (the template replaces the peaks)
            value = parse_number(edit.text())
            if value is None or value <= 0:
                self._warn(self.tr("Enter a peak power greater than 0 kW, or leave the field empty."))
                return
            powers[kind] = value * 1e3
        hours = parse_number(self.inp_hours.text())
        if powers and (
            hours is None or hours != round(hours) or not 1 <= hours <= MAX_PEAK_HOURS
        ):
            self._warn(self.tr("The duration must be a whole number of hours from 1 to 729."))
            return
        curve = self._curve()
        if curve is None:
            return
        problem = self.distribution_problem()
        if problem:
            self._warn(problem)
            return
        if self.edited:
            # the edited shares [%] (template_split normalises them); untouched: the curve
            # itself, so the profile is exactly the curve's
            curve = {"name": curve["name"], "heat": list(self._dist["heat"]),
                     "cool": list(self._dist["cool"])}
        try:
            result = demand_import.template_result(
                curve, self.inp_heat.text(), self.inp_cool.text(), self.kind(),
                edited=self.edited,
            )
        except demand_import.ImportProblem as exc:
            self._warn(str(exc))
            return
        self.result = result
        self.powers = powers
        valid = hours is not None and math.isfinite(hours)
        self.hours = int(hours) if valid else DEFAULT_PEAK_HOURS
        self.accept()

    def retranslateUi(self):  # noqa: N802 (Qt naming)
        """Update the texts made in code for the current language."""
        self._sync_texts()


# ---------------------------------------------------------------------------
# monthly COP / EER
# ---------------------------------------------------------------------------
class MonthlyCopDialog(QDialog):
    """Twelve COP (heating) and EER (cooling) values, January to December; a blank month uses
    the single value (``cop`` / ``eer``, shown as the placeholder).  After Accepted:
    :attr:`monthly` (the values are used), :attr:`cop_values` and :attr:`eer_values` (12
    texts each)."""

    def __init__(self, parent=None, *, monthly=False, cop_values=None, eer_values=None,
                 cop="", eer=""):
        super().__init__(parent)
        bind(self, self, "OptiGeoS - Monthly COP and EER", how="window")
        self.setObjectName("demandDialog")
        apply_style(self, "demand.qss")
        self.monthly = bool(monthly)
        self.cop_values = self._twelve(cop_values)
        self.eer_values = self._twelve(eer_values)

        column = QVBoxLayout(self)
        column.setContentsMargins(24, 20, 24, 20)
        column.setSpacing(8)
        title = _label("cardTitle")
        bind(self, title, "Monthly COP and EER")
        column.addWidget(title)
        self.chk_monthly = QCheckBox()
        self.chk_monthly.setObjectName("hpCheck")
        bind(self, self.chk_monthly, "Use monthly values")
        self.chk_monthly.setChecked(self.monthly)
        self.chk_monthly.toggled.connect(self._sync)
        column.addWidget(self.chk_monthly)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        head_month, head_cop, head_eer = _label(), _label(), _label()
        bind(self, head_month, "Month")
        bind(self, head_cop, "COP heating")
        bind(self, head_eer, "EER cooling")
        for c, label in enumerate((head_month, head_cop, head_eer)):
            grid.addWidget(label, 0, c)
        self.cop_edits, self.eer_edits = [], []
        for m in range(12):
            month = _label()
            month.setText(month_name(m + 1))
            grid.addWidget(month, m + 1, 0)
            for values, edits, single, c in (
                (self.cop_values, self.cop_edits, cop, 1),
                (self.eer_values, self.eer_edits, eer, 2),
            ):
                edit = QLineEdit(values[m])
                edit.setObjectName("formInput")
                edit.setFixedWidth(80)
                edit.setPlaceholderText(str(single or ""))
                edit.textChanged.connect(self._check)
                edits.append(edit)
                grid.addWidget(edit, m + 1, c)
        grid.setColumnStretch(3, 1)
        column.addLayout(grid)
        note = _label("hintLabel", wrap=True)
        bind(self, note, "A blank month uses the single value; months of 730 h.")
        column.addWidget(note)
        self.lbl_problem = _label("fieldNote", wrap=True)
        _set_state(self.lbl_problem, "error")
        column.addWidget(self.lbl_problem)
        column.addStretch(1)
        self.btn_cancel, self.btn_apply = add_dialog_footer(
            column, self.reject, self._accept, save_text="Apply"
        )
        bind(self, self.btn_apply, "Apply")
        self._sync()
        self.resize(380, 620)
        ui_utils.fit_to_screen(self, frac=0.92, min_w=340, min_h=520, over=parent)

    @staticmethod
    def _twelve(values) -> list:
        items = list(values) if isinstance(values, (list, tuple)) else []
        return [str(items[m]) if m < len(items) and items[m] is not None else "" for m in range(12)]

    def _sync(self, *_args) -> None:
        on = self.chk_monthly.isChecked()
        for edit in self.cop_edits + self.eer_edits:
            edit.setEnabled(on)
        self._check()

    def problem(self) -> str:
        """What is wrong with the typed values ("" when they are valid or not used)."""
        if not self.chk_monthly.isChecked():
            return ""
        demand = {
            "source": demand_model.KIND_BUILDING,
            demand_model.COOLING_MODE_KEY: "active",
            demand_model.COP_MODE_KEY: "monthly",
            demand_model.COP_MONTHLY_KEY: [e.text() for e in self.cop_edits],
            demand_model.EER_MONTHLY_KEY: [e.text() for e in self.eer_edits],
        }
        code = demand_model.conversion_problem(demand)
        if code == "cop":
            return self.tr("The COP must be 1 or more.")
        if code == "eer":
            return self.tr("The EER must be greater than 0.")
        return ""

    def _check(self, *_args) -> bool:
        """Mark the values that are not valid; True when all are."""
        on = self.chk_monthly.isChecked()
        for edits, ok in ((self.cop_edits, lambda v: v >= 1), (self.eer_edits, lambda v: v > 0)):
            for edit in edits:
                text = edit.text().strip()
                bad = False
                if on and text:
                    value = parse_number(text)
                    bad = value is None or not ok(value)
                mark_input(edit, "invalid" if bad else "")
        text = self.problem()
        self.lbl_problem.setText(text)
        self.lbl_problem.setVisible(bool(text))
        return not text

    def _accept(self) -> None:
        if not self._check():
            return
        self.monthly = self.chk_monthly.isChecked()
        self.cop_values = [edit.text().strip() for edit in self.cop_edits]
        self.eer_values = [edit.text().strip() for edit in self.eer_edits]
        self.accept()


__all__ = ["ImportAssistant", "TemplateDialog", "MonthlyCopDialog"]
