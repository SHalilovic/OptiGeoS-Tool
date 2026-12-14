# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""One place to view the library and to change the user's own entries.

Ground materials, grouts, fluids, BHE types and load templates. Entries supplied
with the program are shown and left as they are. The user's own entries are kept
in the per-user SQLite file, on this computer only. The borehole, subsurface and
demand windows keep reading these same lists.
"""

from __future__ import annotations

from PySide6.QtCore import QT_TRANSLATE_NOOP, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from database.connection import STORE_ERRORS
from database.load_templates import (
    delete_template,
    is_shipped as template_is_shipped,
    load_templates,
    save_template,
)
from database.materials_store import MATERIAL_LIMITS, delete_material
from database.materials_store import is_shipped as material_is_shipped
from gui.core import db_manager as dbm
from gui.core import gui_adapter, pipe_spacing
from gui.core.i18n import bind
from gui.core.table_import import fill
from gui.core.template_names import template_title
from gui.core.ui_utils import setup_popup
from gui.style import apply_style
from gui.widgets.controls import field_note, mark_input
from gui.widgets.dialog_footer import add_dialog_footer

# (store key, title, ((field, caption), ...)). QT_TRANSLATE_NOOP marks the texts for
# lupdate and returns them unchanged, so self.tr() and bind() translate them.
_CATEGORIES = (
    (
        "materials",
        QT_TRANSLATE_NOOP("LibraryDialog", "Ground materials"),
        (
            (
                "conductivity",
                QT_TRANSLATE_NOOP("LibraryDialog", "Thermal conductivity [W/(m·K)]"),
            ),
            (
                "volumetric_heat_capacity",
                QT_TRANSLATE_NOOP("LibraryDialog", "Volumetric heat capacity [MJ/(m³·K)]"),
            ),
        ),
    ),
    (
        "grouts",
        QT_TRANSLATE_NOOP("LibraryDialog", "Grouts"),
        (
            (
                "waermeleitfaehigkeit",
                QT_TRANSLATE_NOOP("LibraryDialog", "Thermal conductivity [W/(m·K)]"),
            ),
            (
                "waermekapazitaet",
                QT_TRANSLATE_NOOP("LibraryDialog", "Specific heat capacity [J/(kg·K)]"),
            ),
            ("dichte", QT_TRANSLATE_NOOP("LibraryDialog", "Density [kg/m³]")),
        ),
    ),
    (
        "fluids",
        QT_TRANSLATE_NOOP("LibraryDialog", "Fluids"),
        (
            (
                "waermeleitfaehigkeit",
                QT_TRANSLATE_NOOP("LibraryDialog", "Thermal conductivity [W/(m·K)]"),
            ),
            (
                "waermekapazitaet",
                QT_TRANSLATE_NOOP("LibraryDialog", "Specific heat capacity [J/(kg·K)]"),
            ),
            ("dichte", QT_TRANSLATE_NOOP("LibraryDialog", "Density [kg/m³]")),
            ("viskositaet", QT_TRANSLATE_NOOP("LibraryDialog", "Viscosity [mPa·s]")),
            # optional (blank: unknown); the warnings use it, the calculation does not
            (dbm.FREEZING_POINT_KEY, QT_TRANSLATE_NOOP("LibraryDialog", "Freezing point [°C]")),
        ),
    ),
    (
        "ews_types",
        QT_TRANSLATE_NOOP("LibraryDialog", "BHE types"),
        (
            ("aussen_durchmesser", QT_TRANSLATE_NOOP("LibraryDialog", "Outside diameter [mm]")),
            ("wandstaerke", QT_TRANSLATE_NOOP("LibraryDialog", "Wall thickness [mm]")),
            # the value as on the data sheet; how it is measured is the next column
            ("mittenabstand", QT_TRANSLATE_NOOP("LibraryDialog", "Pipe distance [mm]")),
            (
                "waermeleitfaehigkeit",
                QT_TRANSLATE_NOOP("LibraryDialog", "Thermal conductivity [W/(m·K)]"),
            ),
            (
                "bohrloch_durchmesser",
                QT_TRANSLATE_NOOP("LibraryDialog", "Borehole diameter [mm]"),
            ),
        ),
    ),
    ("load_templates", QT_TRANSLATE_NOOP("LibraryDialog", "Load templates"), ()),
)

# the short column header (symbol and unit) of each long caption; the long name is in the
# header's tooltip and in the legend above the table
_SHORT_HEADERS = {
    "Thermal conductivity [W/(m·K)]": "λ [W/(m·K)]",
    "Volumetric heat capacity [MJ/(m³·K)]": "ρc [MJ/(m³·K)]",
    "Specific heat capacity [J/(kg·K)]": "c [J/(kg·K)]",
    "Density [kg/m³]": "ρ [kg/m³]",
    "Viscosity [mPa·s]": "μ [mPa·s]",
    "Freezing point [°C]": "T_F [°C]",
    "Outside diameter [mm]": "d_o [mm]",
    "Wall thickness [mm]": "t [mm]",
    "Pipe distance [mm]": "s [mm]",
    "Borehole diameter [mm]": "d_b [mm]",
}

_MONTHS = (
    QT_TRANSLATE_NOOP("LibraryDialog", "January"),
    QT_TRANSLATE_NOOP("LibraryDialog", "February"),
    QT_TRANSLATE_NOOP("LibraryDialog", "March"),
    QT_TRANSLATE_NOOP("LibraryDialog", "April"),
    QT_TRANSLATE_NOOP("LibraryDialog", "May"),
    QT_TRANSLATE_NOOP("LibraryDialog", "June"),
    QT_TRANSLATE_NOOP("LibraryDialog", "July"),
    QT_TRANSLATE_NOOP("LibraryDialog", "August"),
    QT_TRANSLATE_NOOP("LibraryDialog", "September"),
    QT_TRANSLATE_NOOP("LibraryDialog", "October"),
    QT_TRANSLATE_NOOP("LibraryDialog", "November"),
    QT_TRANSLATE_NOOP("LibraryDialog", "December"),
)

# accepted values of the lists with plain ranges, in the units of the stored entries
_LIMITS = {
    "materials": MATERIAL_LIMITS,
    "grouts": dbm.GROUT_LIMITS,
    "fluids": {**dbm.FLUID_LIMITS, dbm.FREEZING_POINT_KEY: dbm.FREEZING_POINT_LIMITS},
}

# fields that may stay blank (not stored then): the freezing point of a fluid (unknown)
_OPTIONAL = {("fluids", dbm.FREEZING_POINT_KEY)}

# The fluid viscosity is shown and entered in mPa·s, as in the borehole window, and
# stored in Pa·s, as in data/bhe_database.json: shown value = stored value · factor.
_SHOWN_FACTOR = {("fluids", "viskositaet"): 1000.0}

# BHE types (batch T2): how the pipe distance is measured, a column after the pipe
# distance and a choice under its field in the form (pipe_spacing.KEY of the entry)
_DEFINITION_AFTER = ("ews_types", "mittenabstand")
_DEFINITION_CAPTION = QT_TRANSLATE_NOOP("LibraryDialog", "Pipe distance measured as")


def _entry_definition(row):
    """The definition of the pipe distance of a BHE type (an entry without one, saved
    before batch T2: the legacy meaning of its name's type)."""
    row = row or {}
    bhe_type = gui_adapter.bhe_type_from_name(row.get("name"))
    return pipe_spacing.normalize(row.get(pipe_spacing.KEY), bhe_type)


def _number(text):
    raw = str(text).strip().replace(",", ".")
    if raw == "":
        raise ValueError("empty")
    value = float(raw)
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError("empty")
    return value


def _factor(category, field):
    return _SHOWN_FACTOR.get((category, field), 1.0)


def _shown_value(category, field, value):
    """A stored library value in the unit this window shows."""
    factor = _factor(category, field)
    if factor == 1.0 or value is None or value == "":
        return value
    try:
        return float(value) * factor
    except (TypeError, ValueError):
        return value


def _stored_values(category, values):
    """The entered values in the units of the stored entries (12 significant digits)."""
    stored = {}
    for field, value in values.items():
        factor = _factor(category, field)
        stored[field] = value if factor == 1.0 else float(f"{value / factor:.12g}")
    return stored


def _rows(category):
    """``[{name, shipped, ...fields}]`` for one library list."""
    if category == "load_templates":
        return load_templates()
    if category == "materials":
        rows = []
        for name, row in gui_adapter.load_materials().items():
            rows.append(
                {
                    "name": name,
                    "shipped": bool(row.get("shipped")),
                    "conductivity": row.get("conductivity"),
                    "volumetric_heat_capacity": row.get("volumetric_heat_capacity"),
                }
            )
        return rows
    shipped = dbm.shipped_names(category)
    rows = []
    for item in dbm.load_database().get(category) or []:
        key = str(item.get("name") or "").strip().casefold()
        rows.append({**item, "shipped": key in shipped})
    return rows


class LibraryDialog(QDialog):
    """The library: view every list, and add or change the user's own entries."""

    def __init__(self, parent=None):
        super().__init__(parent)
        bind(self, self, "OptiGeoS - Library", how="window")
        self.setObjectName("libraryDialog")
        apply_style(self, "library.qss")
        self.resize(860, 560)
        self._rows = []

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(12)

        title = QLabel()
        bind(self, title, "Library")
        title.setObjectName("pageTitle")
        root.addWidget(title)

        hint = QLabel()
        bind(
            self,
            hint,
            "Entries supplied with the program can be viewed. "
            "Your own entries can be added and changed; they are kept on this computer only.",
        )
        hint.setObjectName("sectionHint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.category = QComboBox()
        self.category.setObjectName("formSelect")
        self.category.setMinimumHeight(36)
        for key, caption, _fields in _CATEGORIES:
            self.category.addItem(self.tr(caption), key)
        self.category.currentIndexChanged.connect(self._fill)
        root.addWidget(self.category)

        # symbols of the short column headers and their long names
        self.legend = QLabel()
        self.legend.setObjectName("sectionHint")
        self.legend.setWordWrap(True)
        root.addWidget(self.legend)

        self.table = QTableWidget(0, 1)
        self.table.setObjectName("libraryTable")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._sync_buttons)
        self.table.itemDoubleClicked.connect(lambda *_: self._edit())
        root.addWidget(self.table, 1)

        buttons = QHBoxLayout()
        self.btn_add = QPushButton()
        bind(self, self.btn_add, "Add")
        self.btn_add.setObjectName("outlineButton")
        self.btn_edit = QPushButton()
        bind(self, self.btn_edit, "Edit")
        self.btn_edit.setObjectName("outlineButton")
        self.btn_delete = QPushButton()
        bind(self, self.btn_delete, "Delete")
        self.btn_delete.setObjectName("outlineButton")
        self.btn_close = QPushButton()
        bind(self, self.btn_close, "Close")
        self.btn_close.setObjectName("dialogCancel")
        self.btn_add.clicked.connect(self._add)
        self.btn_edit.clicked.connect(self._edit)
        self.btn_delete.clicked.connect(self._delete)
        self.btn_close.clicked.connect(self.accept)
        for button in (self.btn_add, self.btn_edit, self.btn_delete):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.btn_close)
        root.addLayout(buttons)

        self._fill()
        # centred over the app window and inside the screen, also once it is shown
        setup_popup(self, min_w=640, min_h=420)

    def _category(self):
        key = self.category.currentData()
        for spec in _CATEGORIES:
            if spec[0] == key:
                return spec
        return _CATEGORIES[0]

    def _fill(self):
        key, _caption, fields = self._category()
        try:
            self._rows = _rows(key)
        except STORE_ERRORS + (ValueError,) as exc:
            self._rows = []
            QMessageBox.warning(
                self,
                self.tr("Library"),
                fill(self.tr("The library could not be read:\n%1"), exc),
            )
        if key == "load_templates":
            self.legend.hide()
            self._fill_templates()
            return
        headers, tips, legend = [self.tr("Name")], [""], []
        for field, caption in fields:
            long_name = self.tr(caption)
            short = _SHORT_HEADERS.get(caption)
            headers.append(short or long_name)
            tips.append(long_name if short else "")
            if short:
                symbol = short.split(" [")[0]
                legend.append(f"{symbol}: {long_name.split(' [')[0]}")
            if (key, field) == _DEFINITION_AFTER:
                headers.append(self.tr(_DEFINITION_CAPTION))
                tips.append("")
        headers.append(self.tr("Source"))
        tips.append("")
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        for column, tip in enumerate(tips):
            if tip:
                self.table.horizontalHeaderItem(column).setToolTip(tip)
        self.legend.setText("  ·  ".join(legend))
        self.legend.setVisible(bool(legend))
        self.table.setRowCount(len(self._rows))
        for row_index, row in enumerate(self._rows):
            values = [row.get("name") or ""]
            for field, _c in fields:
                values.append(_shown(_shown_value(key, field, row.get(field))))
                if (key, field) == _DEFINITION_AFTER:
                    values.append(pipe_spacing.label(_entry_definition(row)))
            values.append(
                self.tr("Supplied with the program")
                if row.get("shipped")
                else self.tr("Your entry")
            )
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row_index, column, item)
        self._sync_buttons()

    def _fill_templates(self):
        headers = [
            self.tr("Name"),
            self.tr("Heating share"),
            self.tr("Cooling share"),
            self.tr("Source"),
        ]
        self.table.setColumnCount(len(headers))
        self.table.setHorizontalHeaderLabels(headers)
        self.table.setRowCount(len(self._rows))
        for row_index, row in enumerate(self._rows):
            source = (
                self.tr("Supplied with the program")
                if row.get("shipped")
                else self.tr("Your entry")
            )
            values = [
                template_title(row.get("name")),
                _share_text(row.get("heat")),
                _share_text(row.get("cool")),
                source,
            ]
            for column, text in enumerate(values):
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.table.setItem(row_index, column, item)
        self.table.resizeColumnsToContents()
        self._sync_buttons()

    def _selected(self):
        indexes = self.table.selectionModel().selectedRows()
        if not indexes:
            return None
        index = indexes[0].row()
        if index < 0 or index >= len(self._rows):
            return None
        return self._rows[index]

    def _sync_buttons(self):
        row = self._selected()
        own = row is not None and not row.get("shipped")
        self.btn_edit.setEnabled(own)
        self.btn_delete.setEnabled(own)

    def _add(self):
        self._edit_row(None)

    def _edit(self):
        row = self._selected()
        if row is None or row.get("shipped"):
            return
        self._edit_row(row)

    def _form(self, row, height=None):
        """``(dialog, column, name_edit)``: the Add / Edit form with its name field."""
        dlg = QDialog(self)
        bind(self, dlg, "Library", how="window")
        dlg.setObjectName("libraryDialog")
        apply_style(dlg, "library.qss")
        if height is not None:
            dlg.resize(520, height)
        # without a height it opens at its natural size, placed once it is shown
        setup_popup(dlg, min_w=420, min_h=0)
        column = QVBoxLayout(dlg)
        column.setContentsMargins(24, 20, 24, 20)
        column.setSpacing(8)
        heading = QLabel()
        bind(self, heading, "Add" if row is None else "Edit")
        heading.setObjectName("pageTitle")
        column.addWidget(heading)
        kind = QLabel(self.tr(self._category()[1]))
        kind.setObjectName("sectionHint")
        column.addWidget(kind)

        name_label = QLabel()
        bind(self, name_label, "Name")
        name_label.setObjectName("fieldLabel")
        column.addWidget(name_label)
        name_edit = QLineEdit("" if row is None else str(row.get("name") or ""))
        name_edit.setObjectName("formInput")
        name_edit.setMinimumHeight(36)
        column.addWidget(name_edit)
        return dlg, column, name_edit

    def _edit_row(self, row):
        key, _caption, fields = self._category()
        if key == "load_templates":
            self._edit_template(row)
            return
        dlg, column, name_edit = self._form(row)
        if key == "ews_types":
            self._add_type_hint(column, name_edit)

        editors = {}
        definition = None
        for field, field_caption in fields:
            label = QLabel()
            bind(self, label, field_caption)
            label.setObjectName("fieldLabel")
            column.addWidget(label)
            value = None if row is None else _shown_value(key, field, row.get(field))
            edit = QLineEdit(_shown(value))
            edit.setObjectName("formInput")
            edit.setMinimumHeight(36)
            if (key, field) in _OPTIONAL:
                bind(self, edit, "blank = unknown", how="placeholder")
            column.addWidget(edit)
            column.addWidget(field_note(edit))
            editors[field] = edit
            if (key, field) == _DEFINITION_AFTER:
                definition = self._definition_choice(column, name_edit, row)

        def apply_row():
            extra = {}
            if definition is not None:
                extra[pipe_spacing.KEY] = definition.currentData()
            if self._apply_entry(dlg, key, row, name_edit.text().strip(), editors, extra):
                dlg.accept()
                self._fill()

        add_dialog_footer(column, dlg.reject, apply_row)
        dlg.exec()

    def _add_type_hint(self, column, name_edit):
        """Single-U or Double-U: the rule of the calculation and what the typed name gives."""
        rule = QLabel()
        bind(
            self,
            rule,
            "Single-U or Double-U follows from the name: a name that contains “1U”, "
            "“Einfach” or “Single-U” (any case, spaces ignored) is calculated as Single-U, "
            "every other name as Double-U.",
        )
        rule.setObjectName("sectionHint")
        rule.setWordWrap(True)
        column.addWidget(rule)
        result = QLabel()
        result.setObjectName("sectionHint")
        column.addWidget(result)

        def show_type(text):
            if gui_adapter.bhe_type_from_name(text) == "1U":
                result.setText(self.tr("This name is calculated as Single-U."))
            else:
                result.setText(self.tr("This name is calculated as Double-U."))

        name_edit.textChanged.connect(show_type)
        show_type(name_edit.text())

    def _definition_choice(self, column, name_edit, row):
        """The choice of how the pipe distance of a BHE type is measured (batch T2): the
        definitions of the type the typed name gives, preset from the entry (an entry
        without one: the legacy meaning of its type), for a new entry the definition of a
        new BHE (EED's).  Returns the combo (``currentData()`` = the code)."""
        label = QLabel()
        bind(self, label, "Pipe distance measured as")
        label.setObjectName("fieldLabel")
        column.addWidget(label)
        combo = QComboBox()
        combo.setObjectName("formSelect")
        combo.setMinimumHeight(36)
        column.addWidget(combo)

        def show_items(name, code=None):
            """List the definitions of the type ``name`` gives; keep ``code`` (None: the
            current choice), normalized for that type."""
            bhe_type = gui_adapter.bhe_type_from_name(name)
            if code is None:
                code = combo.currentData() or pipe_spacing.DEFAULT_NEW
            code = pipe_spacing.normalize(code, bhe_type)
            wanted = pipe_spacing.definitions_for(bhe_type)
            combo.blockSignals(True)
            try:
                if tuple(combo.itemData(i) for i in range(combo.count())) != wanted:
                    combo.clear()
                    for item in wanted:
                        combo.addItem(pipe_spacing.label(item), item)
                combo.setCurrentIndex(max(0, combo.findData(code)))
            finally:
                combo.blockSignals(False)

        start = pipe_spacing.DEFAULT_NEW if row is None else _entry_definition(row)
        show_items(name_edit.text(), start)
        name_edit.textChanged.connect(show_items)
        return combo

    def _apply_entry(self, dlg, key, row, name, editors, extra=None):
        """Check the form of one entry, mark the wrong fields and save; True when saved.

        ``extra``: values of the entry that are not typed numbers (the definition of the
        pipe distance of a BHE type), checked and saved with the numbers."""
        title = self.tr("Library")
        if not name:
            QMessageBox.warning(dlg, title, self.tr("Enter a name."))
            return False
        if _name_taken(key, name):
            QMessageBox.warning(dlg, title, self.tr("This name is supplied with the program."))
            return False
        values, problems = self._read_fields(editors, key)
        values.update(extra or {})
        if key == "ews_types" and pipe_spacing.KEY in values:
            # the code of the type the saved name gives (an "*_adjacent" Single-U is opposite)
            values[pipe_spacing.KEY] = pipe_spacing.normalize(
                values[pipe_spacing.KEY], gui_adapter.bhe_type_from_name(name)
            )
        if not problems:
            problems = self._limit_problems(key, name, values)
        wrong = {}
        for field, message in problems:
            wrong.setdefault(field, message)
        for field, edit in editors.items():
            mark_input(edit, "invalid" if field in wrong else "", wrong.get(field, ""))
        if problems:
            QMessageBox.warning(dlg, title, "\n".join(message for _field, message in problems))
            return False
        return self._save(dlg, key, name, _stored_values(key, values), row)

    def _caption(self, field):
        """The translated caption of ``field`` in the list shown."""
        return self.tr(dict(self._category()[2]).get(field, field))

    def _read_fields(self, editors, key=None):
        """``(values, problems)``: the numbers of the form; ``(field, message)`` for the
        fields that do not hold a number.  A blank optional field of list ``key``
        (:data:`_OPTIONAL`) is left out of ``values``."""
        values, problems = {}, []
        for field, edit in editors.items():
            if (key, field) in _OPTIONAL and not edit.text().strip():
                continue
            try:
                values[field] = _number(edit.text())
            except ValueError:
                problems.append(
                    (field, fill(self.tr("%1: enter a number."), self._caption(field)))
                )
        return values, problems

    def _limit_problems(self, key, name, values):
        """``[(field, message)]`` for the values the library does not accept."""
        if key == "ews_types":
            return self._pipe_problems(name, values)
        problems = []
        for field, (low, high) in (_LIMITS.get(key) or {}).items():
            if field not in values:  # a blank optional field
                continue
            factor = _factor(key, field)
            low, high = low * factor, high * factor
            # the bounds are part of the range (a relative 1e-9 for the unit factor)
            if not low * (1.0 - 1e-9) <= values[field] <= high * (1.0 + 1e-9):
                problems.append(
                    (
                        field,
                        fill(
                            self.tr("%1 must be between %2 and %3."),
                            self._caption(field),
                            f"{low:g}",
                            f"{high:g}",
                        ),
                    )
                )
        return problems

    def _pipe_problems(self, name, values):
        """``[(field, message)]`` of a BHE type, by the geometry rules of the borehole
        window: the pipes do not overlap and stay inside the borehole, with the pipe
        distance read as its definition (``values[pipe_spacing.KEY]``; without one the
        legacy meaning of the type, :mod:`gui.core.pipe_spacing`)."""
        outer = values["aussen_durchmesser"]
        distance = values["mittenabstand"]
        borehole = values["bohrloch_durchmesser"]
        bhe_type = gui_adapter.bhe_type_from_name(name)
        code = pipe_spacing.normalize(values.get(pipe_spacing.KEY), bhe_type)
        problems = []
        for field in ("aussen_durchmesser", "waermeleitfaehigkeit", "bohrloch_durchmesser"):
            if values[field] <= 0:
                problems.append(
                    (field, fill(self.tr("%1 must be greater than 0."), self._caption(field)))
                )
        if outer <= 0:
            return problems
        if not 0 < values["wandstaerke"] < outer / 2.0:
            problems.append(
                (
                    "wandstaerke",
                    fill(
                        self.tr(
                            "%1 must be greater than 0 and less than half the outside "
                            "diameter (%2 mm)."
                        ),
                        self._caption("wandstaerke"),
                        f"{outer / 2.0:g}",
                    ),
                )
            )
        geometry = pipe_spacing.geometry_problems(
            distance, code, outer, max(borehole, 0.0), bhe_type
        )
        if "overlap" in geometry:
            problems.append(
                (
                    "mittenabstand",
                    fill(
                        self.tr("%1 must be at least %2 mm with this definition, or the pipes overlap."),
                        self._caption("mittenabstand"),
                        f"{pipe_spacing.round_up(pipe_spacing.min_value(code, outer, bhe_type)):g}",
                    ),
                )
            )
        elif borehole > 0:
            # the pipe centres from the axis by the definition (BHEDialog._validate_geometry)
            single = bhe_type == "1U"
            if "outside" in geometry:
                needed = pipe_spacing.round_up(
                    pipe_spacing.min_borehole_diameter(distance, code, outer, bhe_type)
                )
                text = (
                    self.tr(
                        "The pipes extend outside the borehole: for a Single-U type "
                        "%1 must be at least %2 mm."
                    )
                    if single
                    else self.tr(
                        "The pipes extend outside the borehole: for a Double-U type "
                        "%1 must be at least %2 mm."
                    )
                )
                problems.append(
                    (
                        "bohrloch_durchmesser",
                        fill(text, self._caption("bohrloch_durchmesser"), f"{needed:g}"),
                    )
                )
        return problems

    def _other_own_entry(self, name, row):
        """The stored name of another own entry called ``name`` (any case), or None.

        ``row`` is the entry being edited (None when adding)."""
        key = name.casefold()
        for other in self._rows:
            if other is row or other.get("shipped"):
                continue
            if str(other.get("name") or "").strip().casefold() == key:
                return str(other.get("name"))
        return None

    def _save(self, dlg, key, name, values, row):
        """Save one own entry; ask before it replaces another own entry of that name.

        No to "Replace?" returns to the form.  True when saved."""
        title = self.tr("Library")
        other = self._other_own_entry(name, row)
        if other is not None:
            answer = QMessageBox.question(
                dlg,
                title,
                fill(self.tr("Your library already has an entry named “%1”. Replace it?"), other),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return False
        old_name = None if row is None else str(row.get("name") or "")
        try:
            _store(key, name, values, old_name, other)
        except STORE_ERRORS + (ValueError,) as exc:
            QMessageBox.warning(dlg, title, fill(self.tr("Could not save:\n%1"), exc))
            return False
        return True

    def _edit_template(self, row):
        """Twelve monthly shares. A supplied curve is not opened for editing."""
        dlg, column, name_edit = self._form(row, height=640)
        hint = QLabel()
        bind(
            self,
            hint,
            "Share of the annual total for each month. Zero is allowed. "
            "The demand window scales this curve to the annual totals.",
        )
        hint.setObjectName("sectionHint")
        hint.setWordWrap(True)
        column.insertWidget(2, hint)

        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        heat_head = QLabel()
        bind(self, heat_head, "Heating share")
        heat_head.setObjectName("fieldLabel")
        cool_head = QLabel()
        bind(self, cool_head, "Cooling share")
        cool_head.setObjectName("fieldLabel")
        grid.addWidget(heat_head, 0, 1)
        grid.addWidget(cool_head, 0, 2)
        heat_edits = []
        cool_edits = []
        heat = [] if row is None else list(row.get("heat") or [])
        cool = [] if row is None else list(row.get("cool") or [])
        for index, month in enumerate(_MONTHS):
            label = QLabel()
            bind(self, label, month)
            label.setObjectName("fieldLabel")
            grid.addWidget(label, index + 1, 0)
            heat_edit = QLineEdit(_shown(heat[index] if index < len(heat) else 0))
            cool_edit = QLineEdit(_shown(cool[index] if index < len(cool) else 0))
            for edit in (heat_edit, cool_edit):
                edit.setObjectName("formInput")
                edit.setMinimumHeight(32)
            grid.addWidget(heat_edit, index + 1, 1)
            grid.addWidget(cool_edit, index + 1, 2)
            heat_edits.append(heat_edit)
            cool_edits.append(cool_edit)
        column.addLayout(grid)

        def apply_row():
            name = name_edit.text().strip()
            if self._apply_template(dlg, row, name, heat_edits, cool_edits):
                dlg.accept()
                self._fill()

        add_dialog_footer(column, dlg.reject, apply_row)
        dlg.exec()

    def _apply_template(self, dlg, row, name, heat_edits, cool_edits):
        """Check and save the monthly shares of one own curve; True when saved."""
        title = self.tr("Library")
        if not name:
            QMessageBox.warning(dlg, title, self.tr("Enter a name."))
            return False
        if _name_taken("load_templates", name):
            QMessageBox.warning(dlg, title, self.tr("This name is supplied with the program."))
            return False
        try:
            values = {
                "heat": [_share(edit) for edit in heat_edits],
                "cool": [_share(edit) for edit in cool_edits],
            }
        except ValueError as exc:
            message = (
                self.tr("A share cannot be negative.")
                if str(exc) == "negative"
                else self.tr("Enter a number.")
            )
            QMessageBox.warning(dlg, title, message)
            return False
        if sum(values["heat"]) <= 0 and sum(values["cool"]) <= 0:
            QMessageBox.warning(dlg, title, self.tr("Enter a heating or a cooling share."))
            return False
        return self._save(dlg, "load_templates", name, values, row)

    def _delete(self):
        row = self._selected()
        if row is None or row.get("shipped"):
            return
        answer = QMessageBox.question(
            self,
            self.tr("Library"),
            self.tr("Delete this entry?"),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        key, _caption, _fields = self._category()
        try:
            _remove(key, row.get("name"))
        except STORE_ERRORS + (ValueError,) as exc:
            QMessageBox.warning(
                self,
                self.tr("Library"),
                fill(self.tr("Could not delete:\n%1"), exc),
            )
            return
        self._fill()


def _shown(value):
    if value is None or value == "":
        return ""
    if isinstance(value, float):
        text = f"{value:.6g}"
        return text
    return str(value)


def _share(edit):
    raw = edit.text().strip()
    if raw == "":
        return 0.0
    try:
        value = _number(raw)
    except ValueError as exc:
        raise ValueError("number") from exc
    if value < 0:
        raise ValueError("negative")
    return value


def _share_text(values):
    if not values:
        return ""
    return " ".join(f"{float(value):.4g}" for value in values)


def _name_taken(category, name):
    """True when ``name`` is an entry supplied with the program."""
    if category == "load_templates":
        return template_is_shipped(name)
    if category == "materials":
        return material_is_shipped(name)
    return dbm.is_shipped(category, name)


def _store(category, name, values, old_name=None, replaced=None):
    """Save one own entry.

    ``old_name``: the edited entry's name before (removed when it was renamed);
    ``replaced``: the name of another own entry the user agreed to replace.
    """
    if category == "materials":
        gui_adapter.save_material(name, values["conductivity"], values["volumetric_heat_capacity"])
        # the materials table compares names exactly: remove the old row of a rename
        # (a change of case too) and a replaced material stored in another case
        for other in {old_name, replaced} - {None, "", name}:
            delete_material(other)
        return
    if category == "load_templates":
        save_template(name, values["heat"], values["cool"])
    else:
        dbm.add_entries(category, [{"name": name, **values}])
    # the per-user library replaces a stored name of another case itself; a removal
    # by that name (any case) would take the new entry too
    for other in (old_name, replaced):
        if other and other.casefold() != name.casefold():
            _remove(category, other)


def _remove(category, name):
    if category == "materials":
        delete_material(name)
    elif category == "load_templates":
        delete_template(name)
    else:
        dbm.delete_entry(category, name)
