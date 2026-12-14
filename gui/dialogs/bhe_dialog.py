# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import copy

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QComboBox,
    QRadioButton,
    QWidget,
    QSizePolicy,
    QMessageBox,
    QButtonGroup,
    QCheckBox,
    QFileDialog,
    QScrollArea,
)
from PySide6.QtCore import QCoreApplication, Qt, QSize, Signal
from PySide6.QtGui import QPainter, QColor, QPen, QBrush

from backend.models import timestep
from backend.models.flow import DEFAULT_MIN_FLOW_PERCENT
from gui.core import gui_adapter, input_rules, pipe_spacing, plausibility
from gui.core import paths
from gui.core.numbers import EMPTY, INVALID, parse_number
from gui.core.i18n import bind
from gui.core.layout import QT_MAX, layout_mode
import gui.core.db_manager as dbm
from gui.core import table_import
from gui.core.table_import import RowError, fill
from gui.style import C, apply_style, fit_px, scale_fonts
from gui.widgets.bhe_section import BHECrossSectionWidget
from gui.widgets.controls import field_note, mark_input, number_edit
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.leave_guard import GuardedForm
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.wrap_check import CheckText
from gui.widgets.form_card import make_field_label, make_form_card
from gui.widgets.responsive_columns import (
    ResponsiveColumns,
    combo_contents_width,
    elide_combo,
)
from gui.core import ui_utils


class BHECrossSectionWidget1(QWidget):
    """Custom widget to draw the borehole and U-tube cross section."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(250, 250)
        # --- ADD THIS LINE to lock the diagram's size ---
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        # ------------------------------------------------

    def paintEvent(self, event):
        """Paint this widget."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()
        center_x = width / 2
        center_y = height / 2

        # Dimensions for drawing
        borehole_radius = 90
        pipe_radius = 25
        pipe_offset = 35

        # 1. Draw Borehole (Grout) - Brown/Yellow color from mockup
        painter.setPen(QPen(Qt.GlobalColor.black, 2))
        painter.setBrush(QBrush(QColor("#C89E19")))  # Earthy yellow/brown
        painter.drawEllipse(
            int(center_x - borehole_radius),
            int(center_y - borehole_radius),
            borehole_radius * 2,
            borehole_radius * 2,
        )

        # 2. Draw Pipes (Cold/Blue and Hot/Red)
        # Blue Pipe (Left)
        painter.setBrush(QBrush(QColor("#4285F4")))
        painter.drawEllipse(
            int(center_x - pipe_offset - pipe_radius),
            int(center_y - pipe_radius + 20),
            pipe_radius * 2,
            pipe_radius * 2,
        )

        # Red Pipe (Right)
        painter.setBrush(QBrush(QColor("#FF5252")))
        painter.drawEllipse(
            int(center_x + pipe_offset - pipe_radius),
            int(center_y - pipe_radius + 20),
            pipe_radius * 2,
            pipe_radius * 2,
        )

        # 3. Draw Dimension Lines and Text
        painter.setPen(QPen(Qt.GlobalColor.black, 1))

        # Outer diameter dimension line
        painter.drawLine(
            int(center_x - borehole_radius - 20),
            int(center_y),
            int(center_x - borehole_radius),
            int(center_y),
        )
        painter.drawLine(
            int(center_x + borehole_radius),
            int(center_y),
            int(center_x + borehole_radius + 20),
            int(center_y),
        )
        painter.drawText(int(center_x - 20), int(center_y - borehole_radius + 25), "152 mm")

        # Inner pipe distance line
        line_y = int(center_y + pipe_radius + 35)
        painter.drawLine(int(center_x - pipe_offset), line_y, int(center_x + pipe_offset), line_y)
        painter.drawLine(
            int(center_x - pipe_offset), line_y - 5, int(center_x - pipe_offset), line_y + 5
        )
        painter.drawLine(
            int(center_x + pipe_offset), line_y - 5, int(center_x + pipe_offset), line_y + 5
        )
        painter.drawText(int(center_x - 20), line_y + 15, "70 mm")


def _check_style() -> str:
    """The style of the variable-flow check box and its text (bhe.qss has no check box):
    like the radio buttons of the card, greyed out when disabled."""
    check = paths.resource_image("check.png").replace("\\", "/")
    return scale_fonts(
        f"""
QCheckBox#flowCheck {{ background: transparent; spacing: 0px; }}
QCheckBox#flowCheck::indicator {{
    width: 16px; height: 16px; border: 1px solid {C['brand']}; border-radius: 4px;
    background: {C['surface']};
}}
QCheckBox#flowCheck::indicator:checked {{ image: url("{check}"); }}
QCheckBox#flowCheck::indicator:disabled {{
    border: 1px solid {C['line']}; background: {C['mute-fill']};
}}
QLabel#flowCheckText {{ background: transparent; color: {C['ink']}; font-size: 13px; }}
QLabel#flowCheckText:disabled {{ color: {C['muted-2']}; }}
"""
    )


#: the variable-flow keys of ``thermo`` (the soil and flow batch); each is written only when
#: it differs from its default, so the inputs of older projects stay the same
_FLOW_KEYS = ("spreizung_kuehlen", "variabler_volumenstrom", "min_volumenstrom")

#: the field of the pipe distance (the value as typed; its definition is stored next to the
#: field as ``pipe_spacing.KEY``, batch T2)
_PIPE_FIELD = "Mittenabstand U-Rohr"


def _number(text):
    """Parse a number (a comma is accepted: "2,0" is 2.0), or return None when the text is
    empty or not one finite number (batch P1: :func:`gui.core.numbers.parse_number`, the one
    parser of the forms and the runs)."""
    return parse_number(text)[0]


#: how a field is marked (batch P1, PE-05 / ROB-14 / ROB-16): the level of the window's
#: check -> the state of :func:`gui.widgets.controls.mark_input` ("missing": a blank required
#: field, yellow; "invalid": red, also a blank grout c / ρ, fluid or volume flow field whose
#: message gives the template value (decision 17a); "warn": an unusual value, yellow)
_MARK_STATE = {"missing": "empty", "invalid": "invalid", "warn": "empty"}
#: the levels that stop a calculation (the footer counts the fields marked so)
_ATTENTION = ("missing", "invalid")


def _entry_definition(entry):
    """The definition of the pipe distance of a library BHE type (an entry without one,
    saved before batch T2: the legacy meaning of its name's type)."""
    entry = entry or {}
    bhe_type = gui_adapter.bhe_type_from_name(entry.get("name"))
    return pipe_spacing.normalize(entry.get(pipe_spacing.KEY), bhe_type)


class BHEDialog(GuardedForm, QDialog):
    """The BHE window of a system: type and geometry, grout, fluid and flow.  Back, Cancel
    and Esc ask before unsaved changes are lost
    (:class:`~gui.widgets.leave_guard.GuardedForm`; batch T3).

    Batch P1 (PE-05, PE-06, ROB-14, ROB-16, B-09): every number field (geometry, grout,
    fluid, flow) is checked while it is edited and when it is left, with the rules of the run
    set-up (:func:`gui.core.input_rules.check_field`): red with the message below the field
    and as its tooltip for text that is not a number, a value outside the limits or a blank
    grout c / ρ, fluid or volume flow field (decision 17a: "… is empty. Please enter a value
    (template value: …)."), yellow for a blank required field ("Value is missing", it stays
    marked) or an unusual value.  Save always stores the inputs (the summary and the run
    set-up block a calculation with such fields); while fields need attention the page stays
    open and the footer says how many (:meth:`attention_count`).
    """

    # Emits the captured BHE/grout/fluid inputs back to the dashboard.
    data_saved = Signal(dict)

    def __init__(self, parent=None, initial_data=None):
        super().__init__(parent)
        bind(self, self, "OptiGeoS - Borehole heat exchanger", how="window")

        self.db = dbm.load_database()
        self.setObjectName("bheDialog")
        apply_style(self, "bhe.qss")

        self._geometry_valid = True
        self._geometry_reasons = []
        # the level of every checked field ({edit: "missing" | "invalid" | "warn" | ""},
        # batch P1): the footer counts the fields that stop a calculation
        self._attention = {}
        self.lbl_attention = None
        # the template's volume flow per borehole [m³/h] (named in the message of a blank
        # flow, decision 17a; read once)
        self._template_m3h = None
        # The state the form was opened with; collect_state keeps its other keys.
        self._loaded_state = {}
        # the plant's states (the dashboard's): its boreholes and load profile, for the
        # plausibility notes of the flow (gui.core.plausibility); the peak heating and
        # cooling loads and the profile's resolution are read once
        self._plant_states = getattr(parent, "array_states", None) or {}
        self._peak_w = None
        self._profile_h = None
        self._peak_read = False

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 16, 20, 16)
        main_layout.setSpacing(12)

        self.setup_header(main_layout)

        # the library rows of the BHE type, the grout and the fluid (in this order)
        self._lib_rows = []
        # the four cards, in reading order: the borehole (type and geometry, grout), then
        # the heat carrier (fluid, flow); ResponsiveColumns puts them in 1, 2 or 3 columns
        # by the width the window gets (batch T2)
        self.setup_col_left()
        self._grout_card = self._build_grout_card()
        self._build_fluid_section()
        self._flow_card = self._build_flow_card()
        self.card_columns = ResponsiveColumns(min_column_width=440, spacing=16)
        for key, card in (
            ("geometry", self._left_card),
            ("grout", self._grout_card),
            ("fluid", self._fluid_card),
            ("flow", self._flow_card),
        ):
            self.card_columns.add_item(card, key)
        self.card_columns.set_plans(
            {
                2: [["geometry", "grout"], ["fluid", "flow"]],
                3: [["geometry"], ["grout", "fluid"], ["flow"]],
            }
        )
        self.card_columns.columns_changed.connect(self._apply_columns)
        main_layout.addWidget(self.card_columns, 1)

        self.setup_footer(main_layout)

        # Wire mutually-exclusive flow/spreizung logic, then set initial state.
        self._update_flow_mode()

        # Restore previously entered values, if any.
        if initial_data:
            self.load_state(initial_data)

        self.live_update_diagram()
        # values outside their typical range: yellow with a note, never blocking
        for edit in (
            *self.inputs_grout.values(),
            *self.inputs_fluid.values(),
            self.inputs_ews["Außendurchmesser"],
            self.inputs_ews["Wandstärke"],
            self.inp_vol,
            self.inp_spr,
            self.inp_spr_cool,
            self.inp_min,
        ):
            edit.textChanged.connect(self._mark_plausibility)
        self.cb_ews.currentTextChanged.connect(self._mark_plausibility)
        self.grp_flow.buttonToggled.connect(self._mark_plausibility)
        self.chk_var.toggled.connect(self._mark_plausibility)
        # batch P1: every number field is checked again when it is left (a blank required
        # field stays marked); the geometry fields while they are edited as well
        # (live_update_diagram), the others through _mark_plausibility
        for edit in self._checked_edits():
            edit.editingFinished.connect(self.mark_fields)
        self._mark_plausibility()

        # wide enough for two columns of cards; a narrower window shows one column
        self._diagram_px = None
        self.resize(1200, 720)

        ui_utils.setup_dialog(self, scrollable=True, min_w=360, min_h=480)
        scroll = self.findChild(QScrollArea)
        if scroll is not None:
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            inner = scroll.widget()
            if inner is not None:
                inner.setMinimumWidth(0)
        # the library rows for the column count the cards were placed in so far
        self._apply_columns(self.card_columns.columns() or 1)
        # measured again with the window's style (the drop-down had none when it was built)
        self._fit_definition_width()
        self._fit_diagram()

    def resizeEvent(self, event):
        """Fit the drawing to the new width (the cards follow by themselves)."""
        super().resizeEvent(event)
        self._fit_diagram()

    def _fit_diagram(self):
        """The cross section: 180 px in a narrow (mobile) window, else 250 px."""
        px = 180 if layout_mode(self.width()) == "mobile" else 250
        if px != self._diagram_px:
            self._diagram_px = px
            self.diagram.setMinimumSize(px, px)

    def _apply_columns(self, columns):
        """The library rows for ``columns`` columns of cards (``card_columns``): in one
        column the drop-down fills the row; in two or three it is 221 px wide beside its
        buttons and, where the card has room, as wide as its longest entry needs (a name
        that still does not fit shows its start with "…", the whole name as the tooltip)."""
        compact = columns <= 1
        for combo, row in zip((self.cb_ews, self.cb_grout, self.cb_fluid), self._lib_rows):
            combo.setFixedHeight(fit_px(36))
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            if compact:
                combo.setMinimumWidth(0)
                combo.setMaximumWidth(QT_MAX)
                row.setMaximumWidth(QT_MAX)
            else:
                width = max(221, combo_contents_width(combo))
                combo.setMinimumWidth(221)
                combo.setMaximumWidth(width)
                # the row ends with its buttons: left in the cell, the buttons beside the
                # drop-down (the layout of the row has no alignment, which would bound it by
                # the buttons' maximum width, 1 px less than the style draws them)
                layout = row.layout()
                buttons = sum(
                    layout.itemAt(i).sizeHint().width()
                    for i in range(layout.count())
                    if layout.itemAt(i).widget() is not combo
                )
                row.setMaximumWidth(width + buttons + layout.spacing() * (layout.count() - 1))

    def setup_header(self, parent_layout):
        """Build the page header."""
        self.btn_back = add_back_row(parent_layout, self.reject)
        _, _, self.lbl_subtitle, self.btn_details = add_title_details_row(
            parent_layout, "", subtitle="", on_details=self.open_project_details
        )
        self.lbl_subtitle.setWordWrap(True)
        bind(
            self,
            self.lbl_subtitle,
            "Geometry, materials, and thermal parameters of the borehole heat exchanger",
        )
        # The title label is the second returned widget's sibling; bind the page title.
        title_lbl = self.findChild(QLabel, "pageTitle")
        if title_lbl is not None:
            bind(self, title_lbl, "Borehole heat exchanger")

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _card(self, title, glyph):
        return make_form_card(self, title, glyph, body_spacing=8, expanding=True)

    def _field_label(self, text):
        return make_field_label(self, text, wrap=True, min_width=0)

    def _unit_label(self, text):
        label = QLabel(text)
        label.setObjectName("unitLabel")
        return label

    def _value_edit(self):
        inp = number_edit()
        inp.setObjectName("formInput")
        return inp

    def _radio(self, text):
        rad = QRadioButton()
        bind(self, rad, text)
        rad.setObjectName("hpRadio")
        return rad

    def create_library_input(self, items_list):
        """Editable combo + "Save to the database" button, side by side at the same height."""
        row = QWidget()
        row.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        combo = QComboBox()
        combo.setStyleSheet("background-color: #FFFFFF;")
        combo.setObjectName("formSelect")
        combo.setEditable(True)
        combo.addItems([""] + items_list)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(6)
        combo.setFixedSize(221, fit_px(36))
        if combo.lineEdit() is not None:
            bind(self, combo.lineEdit(), "Please select …", how="placeholder")
            combo.lineEdit().setStyleSheet(
                "border: none; background: #FFFFFF; background-color: #FFFFFF;"
            )
        # a long name: its start with "…" and the whole name as the tooltip (not its end)
        elide_combo(combo)

        btn_save = QPushButton()
        btn_save.setObjectName("saveAttach")
        btn_save.setIcon(icon("save", "#3E6313", 16))
        btn_save.setIconSize(QSize(16, 16))
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.setFixedSize(fit_px(36), fit_px(36))
        bind(self, btn_save, "Save to the database", how="tooltip")

        layout.addWidget(combo)
        layout.addWidget(btn_save)
        return row, combo, btn_save

    @staticmethod
    def _section_title(text):
        lbl = QLabel(text)
        lbl.setStyleSheet(scale_fonts("font-weight: bold; font-size: 15px;"))
        return lbl

    # ------------------------------------------------------------------
    # Card "BHE type and geometry": fields, cross-section diagram, validity warning
    # ------------------------------------------------------------------
    def setup_col_left(self):
        """Build the card of the borehole type and geometry (``_left_card``)."""
        card, col_layout = self._card("BHE type and geometry", "borehole")

        form_layout = QGridLayout()
        form_layout.setVerticalSpacing(8)
        form_layout.setHorizontalSpacing(8)
        form_layout.setColumnStretch(1, 1)

        self.inputs_ews = {}
        ews_names = [item["name"] for item in self.db.get("ews_types", [])]

        lib_row, self.cb_ews, self.btn_ews = self.create_library_input(ews_names)
        self._lib_rows.append(lib_row)
        self.cb_ews.currentIndexChanged.connect(self.autofill_ews)
        self.btn_ews.clicked.connect(self.save_custom_ews)

        self.tip_ews_type = InfoTip(
            lambda: self.tr(
                "Choose a type from the library or type a name; a library type fills in the "
                "pipe and borehole values. The name sets the model: a name with “1U”, "
                "“Einfach” or “Single-U” is a Single-U, every other name a Double-U. The save "
                "icon adds the type to your own library."
            )
        )
        form_layout.addWidget(
            with_info(self._field_label("BHE type"), self.tip_ews_type),
            0,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        form_layout.addWidget(lib_row, 0, 1, 1, 2, Qt.AlignmentFlag.AlignVCenter)

        labels = [
            ("Außendurchmesser", "Outside diameter", "mm"),
            ("Wandstärke", "Wall thickness", "mm"),
            ("Mittenabstand U-Rohr", "Pipe distance", "mm"),
            ("Wärmeleitfähigkeit", "Thermal conductivity", "W/(m.K)"),
            ("Bohrlochdurchmesser", "Borehole diameter", "mm"),
        ]
        # the note of each geometry field (an "i" next to its caption)
        notes = {
            "Außendurchmesser": lambda: self.tr(
                "Outside diameter of each pipe of the U-tube, in mm. All pipes of the borehole "
                "have the same diameter, wall thickness and material."
            ),
            "Wandstärke": lambda: self.tr(
                "Wall thickness of each pipe, in mm. With the outside diameter and the "
                "thermal conductivity of the pipe it gives the thermal resistance of the pipe "
                "wall."
            ),
            # static text, then the same geometry in every definition (batch T2)
            "Mittenabstand U-Rohr": self._pipe_distance_note,
            "Wärmeleitfähigkeit": lambda: self.tr(
                "Thermal conductivity of the pipe material, in W/(m·K); PE pipes have about "
                "0.4 W/(m·K)."
            ),
            "Bohrlochdurchmesser": lambda: self.tr(
                "Diameter of the drilled borehole, in mm. The space between the pipes and the "
                "borehole wall is filled with the grout."
            ),
        }
        self.tips_ews = {}
        for i, (lbl, caption, unit) in enumerate(labels, start=1):
            self.tips_ews[lbl] = InfoTip(notes[lbl])
            form_layout.addWidget(with_info(self._field_label(caption), self.tips_ews[lbl]), i, 0)
            inp = self._value_edit()
            inp.setFixedWidth(96)
            self.inputs_ews[lbl] = inp
            note = field_note(inp)
            value_row = QWidget()
            row = QHBoxLayout(value_row)
            row.setContentsMargins(0, 0, 0, 0)
            row.setSpacing(6)
            row.addWidget(inp)
            row.addWidget(self._unit_label(unit))
            row.addStretch()
            box = QWidget()
            column = QVBoxLayout(box)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            column.addWidget(value_row)
            if lbl == _PIPE_FIELD:
                # how the value is measured, left-aligned under it (batch T2)
                column.addLayout(self._pipe_definition_row())
            column.addWidget(note)
            inp.textChanged.connect(self.live_update_diagram)
            form_layout.addWidget(box, i, 1, 1, 2)

        col_layout.addLayout(form_layout)

        self._u2_host = QWidget()
        u2_row = QHBoxLayout(self._u2_host)
        u2_row.setContentsMargins(0, 4, 0, 0)
        u2_row.setSpacing(12)
        # Double-U only: which two of the four pipes carry the flow down. It
        # changes the calculation (flow_configuration_2U, multipole resistances).
        self.tip_u2 = InfoTip(
            lambda: self.tr(
                "Which two of the four pipes carry the flow down (blue in the drawing). "
                "Adjacent: two neighbouring pipes, the usual assumption. Diagonal: two "
                "opposite pipes; more heat passes between the downward and the upward "
                "flow, so the fluid temperatures are a little less favourable."
            )
        )
        u2_row.addWidget(
            with_info(self._field_label("Double-U inlets"), self.tip_u2, stretch=False)
        )
        self.rad_u2_adjacent = self._radio("Adjacent")
        self.rad_u2_diagonal = self._radio("Diagonal")
        self.rad_u2_adjacent.setChecked(True)
        self._u2_group = QButtonGroup(self)
        self._u2_group.addButton(self.rad_u2_adjacent)
        self._u2_group.addButton(self.rad_u2_diagonal)
        self._u2_group.idToggled.connect(lambda _id, _on: self.live_update_diagram())
        u2_row.addWidget(self.rad_u2_adjacent)
        u2_row.addWidget(self.rad_u2_diagonal)
        u2_row.addStretch()
        bind(
            self,
            self._u2_host,
            "Which two of the four pipes carry the flow down (blue in the drawing). "
            "Adjacent: two neighbouring pipes, the usual assumption. Diagonal: two "
            "opposite pipes; more heat passes between the downward and the upward "
            "flow, so the fluid temperatures are a little less favourable.",
            how="tooltip",
        )
        col_layout.addWidget(self._u2_host)

        # Cross-section diagram (kept: it animates live from the geometry above).
        col_layout.addSpacing(2)
        self.diagram = BHECrossSectionWidget()
        bind(self, self.diagram, "Blue: flow down (inlets). Red: flow up (outlets).", how="tooltip")
        diag_row = QHBoxLayout()
        diag_row.setContentsMargins(0, 0, 0, 0)
        diag_row.addStretch()
        diag_row.addWidget(self.diagram)
        diag_row.addStretch()
        col_layout.addLayout(diag_row)

        # Dynamic validity warning: hidden unless the geometry is invalid.
        self.warning_lbl = QLabel("")
        self.warning_lbl.setObjectName("hpWarningText")
        self.warning_lbl.setWordWrap(True)
        self.warning_lbl.setVisible(False)
        col_layout.addWidget(self.warning_lbl)
        # A typed type name can switch Single-U / Double-U: drawing, row and check follow.
        self.cb_ews.editTextChanged.connect(self.live_update_diagram)

        self._left_card = card

    # ------------------------------------------------------------------
    # Pipe distance definition (batch T2): how the entered value is measured
    # ------------------------------------------------------------------
    def _pipe_definition_row(self):
        """The row of the definition combo ``cb_pipe_def`` under the pipe distance: as wide
        as its longest item and never wider than the cell (in a narrow cell it shows the
        start of the text with "…" and the whole text as the tooltip), left-aligned."""
        self.cb_pipe_def = QComboBox()
        self.cb_pipe_def.setObjectName("formSelect")
        self.cb_pipe_def.setFixedHeight(fit_px(36))
        self.cb_pipe_def.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.cb_pipe_def.setMinimumContentsLength(12)
        self.cb_pipe_def.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        bind(self, self.cb_pipe_def, "How the pipe distance is measured", how="tooltip")
        self.cb_pipe_def.setAccessibleName(self.tr("How the pipe distance is measured"))
        elide_combo(self.cb_pipe_def)
        self._pipe_def_type = None
        self._sync_definition_items(pipe_spacing.DEFAULT_NEW)
        # a switch keeps the number and reads it with the new definition
        self.cb_pipe_def.currentIndexChanged.connect(self.live_update_diagram)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(self.cb_pipe_def, 1)
        row.addStretch(0)
        return row

    def _bhe_type(self):
        """The BHE type, "1U" or "2U", by the calculation's name rule."""
        return gui_adapter.bhe_type_from_name(self.cb_ews.currentText())

    def _pipe_definition(self):
        """The chosen definition of the pipe distance, normalized for the current type."""
        return pipe_spacing.normalize(self.cb_pipe_def.currentData(), self._bhe_type())

    def _sync_definition_items(self, code=None):
        """List the definitions of the current type (a Single-U the two "opposite" ones)
        and select ``code`` (None: the current choice), normalized for the type; signals
        are blocked.  The number is never changed."""
        bhe_type = self._bhe_type()
        if code is None:
            code = self.cb_pipe_def.currentData() or pipe_spacing.DEFAULT_NEW
        code = pipe_spacing.normalize(code, bhe_type)
        combo = self.cb_pipe_def
        combo.blockSignals(True)
        try:
            if self._pipe_def_type != bhe_type:
                combo.clear()
                for item in pipe_spacing.definitions_for(bhe_type):
                    combo.addItem(pipe_spacing.label(item), item)
                self._pipe_def_type = bhe_type
                self._fit_definition_width()
            combo.setCurrentIndex(max(0, combo.findData(code)))
        finally:
            combo.blockSignals(False)

    def _fit_definition_width(self):
        """At most as wide as the longest item needs (with the padding and the arrow)."""
        self.cb_pipe_def.setMaximumWidth(combo_contents_width(self.cb_pipe_def))

    def _retranslate_definitions(self):
        """The items and the accessible name of the definition combo in the current
        language."""
        combo = self.cb_pipe_def
        for i in range(combo.count()):
            combo.setItemText(i, pipe_spacing.label(combo.itemData(i)))
        combo.setAccessibleName(self.tr("How the pipe distance is measured"))
        self._fit_definition_width()

    def _pipe_distance_note(self):
        """The (i) note of the pipe distance: how it can be measured and, when the outside
        diameter and the value are numbers, the same geometry in every definition."""
        note = self.tr("Distance between the pipes, in mm, measured as chosen under the value: between the pipe centres or between the outer pipe walls (clear distance), of two opposite or two adjacent pipes. EED gives the Double-U value as the centre distance of opposite pipes. Single-U: the two pipes lie opposite each other. Double-U: the four pipes sit on the corners of a square. The pipes must not overlap and must stay inside the borehole.")
        inputs = getattr(self, "inputs_ews", {})
        if getattr(self, "cb_pipe_def", None) is None or _PIPE_FIELD not in inputs:
            return note  # the window is being built
        d_p = _number(inputs["Außendurchmesser"].text())
        value = _number(inputs[_PIPE_FIELD].text())
        if d_p is None or value is None or d_p <= 0:
            return note
        bhe_type = self._bhe_type()
        same = pipe_spacing.equivalents(value, self._pipe_definition(), d_p, bhe_type)
        if bhe_type == "1U":
            line = fill(
                self.tr("With these values: centres of the two pipes %1 mm apart, clear distance %2 mm; pipe centres %3 mm from the borehole axis."),
                f"{same[pipe_spacing.CENTRE_OPPOSITE]:.1f}",
                f"{same[pipe_spacing.CLEAR_OPPOSITE]:.1f}",
                f"{same['axis']:.1f}",
            )
        else:
            line = fill(
                self.tr("With these values: centres of opposite pipes %1 mm apart, of adjacent pipes %2 mm; clear distance of opposite pipes %3 mm, of adjacent pipes %4 mm; pipe centres %5 mm from the borehole axis."),
                f"{same[pipe_spacing.CENTRE_OPPOSITE]:.1f}",
                f"{same[pipe_spacing.CENTRE_ADJACENT]:.1f}",
                f"{same[pipe_spacing.CLEAR_OPPOSITE]:.1f}",
                f"{same[pipe_spacing.CLEAR_ADJACENT]:.1f}",
                f"{same['axis']:.1f}",
            )
        return note + "\n\n" + line

    def _build_fluid_section(self):
        """Build the card of the heat carrier fluid (``_fluid_card``): one column wide, its
        fields directly in the card as in the grout card (batch T2)."""
        card, body = self._card("Heat carrier fluid", "drop")

        form_fluid = QGridLayout()
        form_fluid.setVerticalSpacing(8)
        form_fluid.setHorizontalSpacing(8)
        form_fluid.setColumnStretch(1, 1)
        form_fluid.setContentsMargins(0, 0, 0, 0)
        self.inputs_fluid = {}
        fluid_names = [item["name"] for item in self.db.get("fluids", [])]
        lib_row, self.cb_fluid, self.btn_fluid = self.create_library_input(fluid_names)
        self._lib_rows.append(lib_row)
        self.cb_fluid.currentIndexChanged.connect(self.autofill_fluid)
        self.btn_fluid.clicked.connect(self.save_custom_fluid)
        self.tip_fluid = InfoTip(
            lambda: self.tr(
                "The heat carrier: water or a water–glycol mixture; a library fluid fills in "
                "the values. The calculation uses its thermal conductivity, heat capacity, "
                "density and viscosity (in mPa·s) for the heat transfer in the pipes and to "
                "turn the volume flow into a mass flow. Each of these values is needed: an "
                "empty field is marked and stops the calculation."
            )
        )
        form_fluid.addWidget(
            with_info(self._field_label("Fluid"), self.tip_fluid),
            0,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        form_fluid.addWidget(lib_row, 0, 1, 1, 2, Qt.AlignmentFlag.AlignVCenter)

        for i, (lbl, caption, unit) in enumerate(
            [
                ("Wärmeleitfähigkeit", "Thermal conductivity", "W/(m.K)"),
                ("Wärmekapazität", "Heat capacity", "J/(kg.K)"),
                ("Dichte", "Density", "kg/m³"),
                ("Viskosität", "Viscosity", "mPa.s"),
            ]
        ):
            row = 1 + 2 * i  # the plausibility note below each value
            form_fluid.addWidget(self._field_label(caption), row, 0)
            inp = self._value_edit()
            self.inputs_fluid[lbl] = inp
            form_fluid.addWidget(inp, row, 1)
            form_fluid.addWidget(self._unit_label(unit), row, 2)
            form_fluid.addWidget(field_note(inp), row + 1, 1, 1, 2)
        # the freezing point: stored with the fluid, for the warnings only (the calculation
        # does not use it); blank = unknown
        row = form_fluid.rowCount()
        # the inputs check is the "Summary" (batch P1, V-19: not the project overview)
        self.tip_freezing = InfoTip(
            lambda: self.tr(
                "The results, the summary and the report warn when the lowest fluid "
                "temperature (borehole inlet or outlet) falls below this value or comes within "
                "1 K of it. It is not used by the calculation; blank: unknown."
            )
        )
        form_fluid.addWidget(
            with_info(self._field_label("Freezing point"), self.tip_freezing), row, 0
        )
        inp = self._value_edit()
        bind(self, inp, "unknown", how="placeholder")
        bind(
            self,
            inp,
            "The results, the summary and the report warn when the lowest fluid temperature "
            "falls below this value or comes within 1 K of it. Not used by the calculation. "
            "Blank: unknown.",
            "tooltip",
        )
        self.inputs_fluid[gui_adapter.FREEZING_POINT_FIELD] = inp
        form_fluid.addWidget(inp, row, 1)
        form_fluid.addWidget(self._unit_label("°C"), row, 2)
        # its check note below it (batch P1: a value outside -60 … 0 °C or text is red)
        form_fluid.addWidget(field_note(inp), row + 1, 1, 1, 2)

        body.addLayout(form_fluid)
        self._fluid_card = card

    def _build_grout_card(self):
        """Build and return the card of the grout."""
        grout_card, grout_body = self._card("Grout", "layers")
        form_grout = QGridLayout()
        form_grout.setVerticalSpacing(8)
        form_grout.setHorizontalSpacing(8)
        form_grout.setColumnStretch(1, 1)

        self.inputs_grout = {}
        grout_names = [item["name"] for item in self.db.get("grouts", [])]
        lib_row, self.cb_grout, self.btn_grout = self.create_library_input(grout_names)
        self._lib_rows.append(lib_row)
        self.cb_grout.currentIndexChanged.connect(self.autofill_grout)
        self.btn_grout.clicked.connect(self.save_custom_grout)
        self.btn_grout_import = QPushButton()
        self.btn_grout_import.setObjectName("groutImportButton")
        self.btn_grout_import.setIcon(icon("document", "#3E6313", 16))
        self.btn_grout_import.setIconSize(QSize(16, 16))
        self.btn_grout_import.setFixedSize(fit_px(36), fit_px(36))
        self.btn_grout_import.setCursor(Qt.CursorShape.PointingHandCursor)
        bind(
            self,
            self.btn_grout_import,
            "Import grouts from a CSV or text file. One grout per line: name, "
            "λ [W/(m·K)], c [J/(kg·K)], ρ [kg/m³], e.g. Bentonit;0,8;1200;1500. "
            "A header line is allowed. Separators: semicolon, tab, comma or spaces. "
            "A line with only the three numbers fills in the fields.",
            how="tooltip",
        )
        self.btn_grout_import.clicked.connect(self._import_grout)
        gap = QWidget()
        gap.setFixedWidth(5)
        lib_row.layout().addWidget(gap)
        lib_row.layout().addWidget(self.btn_grout_import)
        self.tip_grout = InfoTip(
            lambda: self.tr(
                "The grout fills the borehole around the pipes; a library grout fills in the "
                "values. The calculation uses its thermal conductivity and its volumetric heat "
                "capacity (heat capacity × density). Each of these values is needed: an empty "
                "field is marked and stops the calculation."
            )
        )
        form_grout.addWidget(
            with_info(self._field_label("Material"), self.tip_grout),
            0,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        form_grout.addWidget(lib_row, 0, 1, 1, 2, Qt.AlignmentFlag.AlignVCenter)

        for i, (lbl, caption, unit) in enumerate(
            [
                ("Wärmeleitfähigkeit", "Thermal conductivity", "W/(m.K)"),
                ("Wärmekapazität", "Heat capacity", "J/(kg.K)"),
                ("Dichte", "Density", "kg/m³"),
            ]
        ):
            row = 1 + 2 * i  # the plausibility note below each value
            form_grout.addWidget(self._field_label(caption), row, 0)
            inp = self._value_edit()
            self.inputs_grout[lbl] = inp
            form_grout.addWidget(inp, row, 1)
            form_grout.addWidget(self._unit_label(unit), row, 2)
            form_grout.addWidget(field_note(inp), row + 1, 1, 1, 2)
        grout_body.addLayout(form_grout)
        return grout_card

    def _build_flow_card(self):
        """Build and return the card of the flow ("Heat carrier fluid – thermodynamics")."""
        thermo_card, thermo_body = self._card("Heat carrier fluid – thermodynamics", "gear")
        # Modulating vs on/off is unused by the solver. Parked for the
        # building-side coupling follow-up.

        thermo_form = QGridLayout()
        thermo_form.setContentsMargins(16, 4, 0, 0)
        thermo_form.setVerticalSpacing(8)
        thermo_form.setHorizontalSpacing(8)
        thermo_form.setColumnStretch(1, 1)

        self.tip_flow = InfoTip(
            lambda: self.tr(
                "Volume flow of the heat carrier in m³/h, per borehole (times the number of "
                "boreholes) or for the whole borehole field, as chosen below. The calculation "
                "turns it into a mass flow with the fluid density and keeps it constant for "
                "the whole run. It is needed: an empty field is marked and stops the "
                "calculation."
            )
        )
        thermo_form.addWidget(with_info(self._field_label("Volume flow"), self.tip_flow), 0, 0)
        self.inp_vol = self._value_edit()
        thermo_form.addWidget(self.inp_vol, 0, 1)
        thermo_form.addWidget(self._unit_label("m³/h"), 0, 2)
        thermo_form.addWidget(field_note(self.inp_vol), 1, 0, 1, 3)

        self.rad_pro_sonde = self._radio("Per borehole")
        self.rad_pro_anlage = self._radio("Per borehole field")
        self.rad_fest_spreiz = self._radio("Fixed temperature spread")
        self.rad_pro_sonde.setChecked(True)
        self.grp_flow = QButtonGroup(self)
        for r, rad in enumerate(
            [self.rad_pro_sonde, self.rad_pro_anlage, self.rad_fest_spreiz], start=1
        ):
            self.grp_flow.addButton(rad)
            rad.toggled.connect(self._update_flow_mode)  # normal black text
            thermo_form.addWidget(rad, r + 1, 0, 1, 3)

        # fixed spread (the soil and flow batch): a heating and a cooling spread, and the
        # variable flow with its minimum flow; enabled with the fixed-spread option only
        # the captions say "Spread"; the (i) names the temperature spread (batch T3)
        self.tip_spread = InfoTip(
            lambda: self.tr("The temperature spread in heating: the difference between the borehole outlet and inlet temperature, in K. Without “Variable flow” the tool sizes one constant flow at the largest ground load: flow = load / (c · spread), the larger of the heating and the cooling value; at smaller loads the spread is smaller. With “Variable flow” the pump holds this spread at every hour.")
        )
        thermo_form.addWidget(
            with_info(self._field_label("Spread – heating"), self.tip_spread), 5, 0
        )
        self.inp_spr = self._value_edit()
        thermo_form.addWidget(self.inp_spr, 5, 1)
        thermo_form.addWidget(self._unit_label("K"), 5, 2)
        thermo_form.addWidget(field_note(self.inp_spr), 6, 0, 1, 3)

        self.tip_spread_cool = InfoTip(
            lambda: self.tr("The temperature spread in cooling (heat injection), in K. Blank: the same as in heating.")
        )
        thermo_form.addWidget(
            with_info(self._field_label("Spread – cooling"), self.tip_spread_cool),
            7,
            0,
        )
        self.inp_spr_cool = self._value_edit()
        thermo_form.addWidget(self.inp_spr_cool, 7, 1)
        thermo_form.addWidget(self._unit_label("K"), 7, 2)
        thermo_form.addWidget(field_note(self.inp_spr_cool), 8, 0, 1, 3)
        # blank: the heating spread (shown as the placeholder)
        self.inp_spr.textChanged.connect(self._sync_cool_placeholder)

        self.chk_var = QCheckBox()
        self.chk_var.setObjectName("flowCheck")
        self.lbl_var = CheckText(self.chk_var)
        self.lbl_var.setObjectName("flowCheckText")
        self.lbl_var.setWordWrap(True)
        bind(self, self.lbl_var, "Variable flow (the pump holds the spread every hour)")
        self.tip_var = InfoTip(
            lambda: self.tr(
                "The pump runs at the flow that gives the set spread in every hour, between "
                "the minimum flow and the design flow. Hours without a ground load count as "
                "pump off: their temperatures are shown but not checked against the limits. "
                "Only for hourly load profiles. Simulations and the final check of an "
                "optimization use it; the optimizer keeps the constant design flow. Runs take "
                "about 5 times longer."
            )
        )
        var_row = QWidget()
        var_row.setStyleSheet(_check_style())
        var_layout = QHBoxLayout(var_row)
        var_layout.setContentsMargins(0, 0, 0, 0)
        var_layout.setSpacing(8)
        var_layout.addWidget(self.chk_var, 0, Qt.AlignmentFlag.AlignTop)
        # the text as wide as it needs (wrapped when the card is narrow), the tip right after
        # (no stretch on the text: with one, a short card would give half of it to the spacer)
        self.lbl_var.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        var_layout.addWidget(self.lbl_var)
        var_layout.addWidget(self.tip_var, 0, Qt.AlignmentFlag.AlignTop)
        var_layout.addStretch(1)
        thermo_form.addWidget(var_row, 9, 0, 1, 3)
        self.chk_var.toggled.connect(self._update_flow_mode)
        # a load profile that is not hourly: the runs keep the constant design flow
        self.lbl_var_note = QLabel()
        self.lbl_var_note.setObjectName("fieldNote")
        self.lbl_var_note.setProperty("state", "warn")
        self.lbl_var_note.setWordWrap(True)
        self.lbl_var_note.hide()
        thermo_form.addWidget(self.lbl_var_note, 10, 0, 1, 3)

        self.tip_min = InfoTip(
            lambda: self.tr(
                "The lowest pump flow in % of the design flow (default 10 %). Below it the "
                "spread is smaller than set."
            )
        )
        thermo_form.addWidget(with_info(self._field_label("Minimum flow"), self.tip_min), 11, 0)
        self.inp_min = self._value_edit()
        self.inp_min.setPlaceholderText(f"{DEFAULT_MIN_FLOW_PERCENT:g}")
        min_row = QWidget()
        min_layout = QHBoxLayout(min_row)
        min_layout.setContentsMargins(0, 0, 0, 0)
        min_layout.setSpacing(8)
        min_layout.addWidget(self.inp_min, 1)
        min_unit = QLabel()
        min_unit.setObjectName("unitLabel")
        bind(self, min_unit, "% of the design flow")
        min_layout.addWidget(min_unit)
        thermo_form.addWidget(min_row, 11, 1, 1, 2)
        thermo_form.addWidget(field_note(self.inp_min), 12, 0, 1, 3)
        thermo_body.addLayout(thermo_form)
        return thermo_card

    # ------------------------------------------------------------------
    # Interaction logic
    # ------------------------------------------------------------------
    def _update_flow_mode(self, *_):
        """Volumenstrom XOR Spreizung, depending on the selected flow option: the two
        spreads and "Variable flow" with the fixed spread only, the minimum flow only with
        "Variable flow" ticked."""
        if not hasattr(self, "inp_min"):
            return
        fixed = self.rad_fest_spreiz.isChecked()
        variable = fixed and self.chk_var.isChecked()
        self.inp_spr.setEnabled(fixed)
        self.inp_spr_cool.setEnabled(fixed)
        self.chk_var.setEnabled(fixed)
        self.lbl_var.setEnabled(fixed)
        self.inp_min.setEnabled(variable)
        self.inp_vol.setEnabled(not fixed)
        # subtle visual cue for the disabled field
        off = (
            "background-color: #F1F5F9; color: #94A3B8; border: 1px solid #E2E8F0;"
            " border-radius: 8px; padding: 6px 10px;"
        )
        self.inp_vol.setStyleSheet("" if not fixed else off)
        self.inp_spr.setStyleSheet("" if fixed else off)
        self.inp_spr_cool.setStyleSheet("" if fixed else off)
        self.inp_min.setStyleSheet("" if variable else off)
        self._update_var_note()

    def _sync_cool_placeholder(self, *_):
        """The cooling spread shows the heating spread as its placeholder (blank: the same)."""
        self.inp_spr_cool.setPlaceholderText(self.inp_spr.text().strip())

    def _read_plant_profile(self):
        """Read the plant's peak heating and cooling loads and its profile's resolution once."""
        if self._peak_read:
            return
        self._peak_read = True
        if self._plant_states.get("demand"):
            self._peak_w = plausibility.peak_ground_loads(self._plant_states)
            self._profile_h = plausibility.profile_hours(self._plant_states)

    def _plant_loads(self):
        """``(heat_w, cool_w)``: the plant's peak heating and cooling ground loads (its saved
        load profile, peaks included), None when unknown."""
        self._read_plant_profile()
        return self._peak_w

    def _plant_peak(self):
        """The plant's peak ground load [W] (the larger of heating and cooling), None when
        unknown."""
        loads = self._plant_loads()
        return max(loads) if loads else None

    def _update_var_note(self):
        """With "Variable flow" ticked: note a saved load profile that is not hourly (the
        runs then keep the constant design flow)."""
        if not hasattr(self, "lbl_var_note"):
            return
        kind = None
        if self.rad_fest_spreiz.isChecked() and self.chk_var.isChecked():
            self._read_plant_profile()
            kind = {24: self.tr("daily"), timestep.MONTH_HOURS: self.tr("monthly")}.get(
                self._profile_h
            )
        text = ""
        if kind:
            text = fill(
                self.tr(
                    "This BHE system has a %1 load profile: variable flow needs hourly values, "
                    "so runs keep the constant design flow."
                ),
                kind,
            )
        self.lbl_var_note.setText(text)
        self.lbl_var_note.setVisible(bool(text))

    def _laminar_note(self, ews, per):
        """The note on a laminar flow at ``per`` [m³/h per borehole] ("" when turbulent or
        unknown)."""
        re = plausibility.laminar_reynolds(ews, per) if per else None
        if re is None:
            return ""
        return fill(
            self.tr("Laminar flow at this flow: Re %1 per pipe (turbulent from about 2300)."),
            f"{re:.0f}",
        )

    def _cool_spread_note(self):
        """The note of an entered cooling spread ("" when blank or typical)."""
        text = self.inp_spr_cool.text().strip()
        if not text:
            return ""
        value = gui_adapter.safe_float(text)
        if value is not None and value <= 0:
            return self.tr("Not used: the spread must be above 0; runs take the heating spread.")
        return plausibility.check("spread_at_peak", text)

    def _min_flow_note(self):
        """The note of an entered minimum flow ("" when blank or typical)."""
        text = self.inp_min.text().strip()
        if not text:
            return ""
        value = gui_adapter.safe_float(text)
        if value is None or not 0 < value <= 100:
            return fill(
                self.tr(
                    "Not used: the minimum flow must be above 0 and at most 100 %; runs take "
                    "%1 %."
                ),
                f"{DEFAULT_MIN_FLOW_PERCENT:g}",
            )
        return plausibility.check("min_flow_percent", value)

    def _mark_plausibility(self, *_):
        """Mark the grout, fluid and flow values outside their typical range yellow with a
        note (:mod:`gui.core.plausibility`); this never blocks saving.  The flow is checked
        per borehole and by the temperature spreads at the plant's peak heating and cooling
        loads (with its boreholes and load profile, when they are known); a laminar flow in
        the pipes (Re per pipe under 2300) is noted, and so is an unusual minimum flow.

        Batch P1: the grout and fluid fields are marked by the rules of the run set-up
        (:meth:`_mark_values`), and a flow field the run refuses is red on top of these notes
        (:meth:`_mark_flow_rules`)."""
        if not hasattr(self, "inp_min"):
            return
        self._mark_values()
        ews = self.collect_state()
        count = plausibility.borehole_count(self._plant_states)
        self._mark_flow_notes(ews, count)
        self._mark_flow_rules(count)
        self._sync_attention()

    def _mark_flow_notes(self, ews, count):
        """The yellow notes of the flow fields (typical ranges, laminar flow, the spreads at
        the peak loads; :meth:`_mark_plausibility`)."""
        loads = self._plant_loads()
        peak = max(loads) if loads else None
        per = plausibility.flow_per_borehole(ews, count, loads)
        flow_note = plausibility.check("flow_per_borehole", per)
        laminar = self._laminar_note(ews, per)
        if self.rad_fest_spreiz.isChecked():
            notes = [plausibility.check("spread_at_peak", self.inp_spr.text())]
            about_flow = " ".join(n for n in (flow_note, laminar) if n)
            if about_flow:
                notes.append(
                    fill(
                        self.tr("The flow is then %1 m³/h per borehole (%2 BHEs). %3"),
                        plausibility.fmt(per),
                        count,
                        about_flow,
                    )
                )
            plausibility.mark_note(self.inp_spr, " ".join(n for n in notes if n))
            plausibility.mark_note(self.inp_spr_cool, self._cool_spread_note())
            min_note = self._min_flow_note() if self.chk_var.isChecked() else ""
            plausibility.mark_note(self.inp_min, min_note)
            plausibility.mark_note(self.inp_vol, "")
            return
        for edit in (self.inp_spr, self.inp_spr_cool, self.inp_min):
            plausibility.mark_note(edit, "")
        about_flow = " ".join(n for n in (flow_note, laminar) if n)
        if about_flow and self.rad_pro_anlage.isChecked():
            about_flow = fill(
                self.tr("%1 m³/h per borehole (%2 BHEs). %3"),
                plausibility.fmt(per),
                count,
                about_flow,
            )
        notes = [about_flow]
        spread = plausibility.spread_at_peak(ews, count, loads) if peak and count else None
        note = plausibility.check("spread_at_peak", spread)
        if note:
            notes.append(
                fill(
                    self.tr("At the peak ground load (%1 kW) the spread is %2 K. %3"),
                    plausibility.fmt(peak / 1000.0),
                    plausibility.fmt(spread),
                    note,
                )
            )
        plausibility.mark_note(self.inp_vol, " ".join(n for n in notes if n))

    # ------------------------------------------------------------------
    # The checks of the run set-up in the form (batch P1: PE-05, PE-06, ROB-14, ROB-16)
    # ------------------------------------------------------------------
    def _checked_edits(self):
        """Every number field the window checks: geometry, grout, fluid (with the freezing
        point) and flow."""
        return [
            *self.inputs_ews.values(),
            *self.inputs_grout.values(),
            *self.inputs_fluid.values(),
            self.inp_vol,
            self.inp_spr,
            self.inp_spr_cool,
            self.inp_min,
        ]

    @staticmethod
    def _field_check(key, text, *, required=None):
        """``(level, message)`` of ``text`` in the field of the rule ``key``
        (:func:`gui.core.input_rules.check_field`): "invalid" (not a number, outside the
        limits, a blank field whose message gives the template value), "missing" (a blank
        required field), "warn" (an unusual value) or ""."""
        found = input_rules.check_field(key, text, required=required)
        if found is None:
            return "", ""
        if found.is_error:
            return ("missing" if found.kind == "missing" else "invalid"), str(found.text)
        return "warn", str(found.text)

    def _apply_mark(self, edit, level, message):
        """Mark ``edit`` by ``level`` (:data:`_MARK_STATE`) with ``message`` below it."""
        mark_input(edit, _MARK_STATE.get(level, ""), message if level else "")
        self._attention[edit] = level

    def _mark_values(self):
        """Mark the grout and fluid fields by the rules of the run set-up: red for text that
        is not a number, a value outside the limits of the library (the message names them)
        or a blank grout c / ρ or fluid field ("… is empty. Please enter a value (template
        value: …).", decision 17a; the freezing point may stay blank), yellow for a blank
        grout λ ("Value is missing") or an unusual value."""
        for section, inputs in (("grout", self.inputs_grout), ("fluid", self.inputs_fluid)):
            for field, edit in inputs.items():
                self._apply_mark(edit, *self._field_check(f"ews.{section}.{field}", edit.text()))

    def _template_flow_m3h(self):
        """The template's volume flow per borehole [m³/h], read once (None when it cannot
        be read)."""
        if self._template_m3h is None:
            try:
                self._template_m3h = float(input_rules.flow_template_m3h())
            except (ValueError, TypeError, KeyError, ZeroDivisionError):
                return None
        return self._template_m3h

    def _flow_problem(self, count):
        """``(level, message)`` of the volume flow under "per borehole" / "per borehole
        field" (the rules of the run set-up, ``input_rules``): a blank field is "invalid"
        with the message that gives the template value (decision 17a), text, 0 or a negative
        value is "invalid" with the request to enter the flow, more than 20 m³/h per borehole
        is "invalid" too."""
        field = self.rad_pro_anlage.isChecked()
        text = self.inp_vol.text()
        number, status = parse_number(text)
        if status == EMPTY:
            per = self._template_flow_m3h()
            if per is None:  # no template value to name: the plain request
                return "invalid", QCoreApplication.translate("InputRules", "Value is missing")
            return "invalid", input_rules.flow_empty_message(per)
        if status == INVALID or number <= 0.0:
            if field:
                return "invalid", self.tr(
                    "Enter the volume flow of the borehole field in m³/h (greater than 0)"
                )
            return "invalid", self.tr("Enter the volume flow per borehole in m³/h (greater than 0)")
        if not field:
            level, message = self._field_check("ews.thermo.volumenstrom", text)
            return (level, message) if level == "invalid" else ("", "")
        if count and number / count > 20.0:
            return "invalid", (
                QCoreApplication.translate(
                    "InputRules", "Must be at most 20 m³/h per borehole (%1 m³/h for %2 boreholes)"
                )
                .replace("%1", f"{number:g}")
                .replace("%2", str(count))
            )
        return "", ""

    def _mark_flow_rules(self, count):
        """Mark the flow fields the chosen flow option uses by the rules of the run set-up,
        on top of the notes of :meth:`_mark_flow_notes`: red for a value the run refuses; a
        blank required spread (fixed spread) yellow "Value is missing"; a blank volume flow
        red with the message that gives the template value (decision 17a).  The fields the
        option does not use are not counted."""
        problems = {edit: ("", "") for edit in (self.inp_vol, self.inp_spr, self.inp_spr_cool,
                                                 self.inp_min)}
        if self.rad_fest_spreiz.isChecked():
            problems[self.inp_spr] = self._field_check(
                "ews.thermo.spreizung", self.inp_spr.text(), required=True
            )
            # the cooling spread and the minimum flow: blank, or a value the run does not
            # use, keep their notes (the run takes the heating spread / 10 %)
            level, message = self._field_check("ews.thermo.spreizung_kuehlen",
                                               self.inp_spr_cool.text())
            if level == "invalid":
                problems[self.inp_spr_cool] = (level, message)
            if self.chk_var.isChecked():
                level, message = self._field_check("ews.thermo.min_volumenstrom",
                                                   self.inp_min.text())
                if level == "invalid":
                    problems[self.inp_min] = (level, message)
        else:
            problems[self.inp_vol] = self._flow_problem(count)
        for edit, (level, message) in problems.items():
            if level in _ATTENTION:
                self._apply_mark(edit, level, message)
                continue
            self._attention[edit] = ""
            if level == "warn":
                # the rule's note first, then the notes on the flow it gives
                note = getattr(edit, "_field_note", None)
                shown = note.text() if note is not None and not note.isHidden() else ""
                plausibility.mark_note(edit, " ".join(t for t in (message, shown) if t))

    def attention_count(self) -> int:
        """The number of fields that stop a calculation (red, or a blank required field)."""
        return sum(1 for level in self._attention.values() if level in _ATTENTION)

    @staticmethod
    def _base_tooltip(edit) -> str:
        """The tooltip ``edit`` has without a mark (a bound one in the current language)."""
        source = edit.property("i18n")
        if edit.property("i18nHow") == "tooltip" and source:
            return QCoreApplication.translate(edit.property("i18nCtx"), source)
        return ""

    def _sync_attention(self):
        """Every marked field shows its message as its tooltip too; the footer says how many
        fields need attention (hidden when none)."""
        if not hasattr(self, "inp_min"):
            return
        for edit in self._checked_edits():
            note = getattr(edit, "_field_note", None)
            message = note.text() if note is not None and not note.isHidden() else ""
            edit.setToolTip(message or self._base_tooltip(edit))
        label = self.lbl_attention
        if label is None:
            return
        count = self.attention_count()
        if count == 1:
            text = self.tr("1 field needs attention")
        elif count:
            text = self.tr("%1 fields need attention").replace("%1", str(count))
        else:
            text = ""
        label.setText(text)
        label.setToolTip(
            self.tr(
                "Fields marked red are empty, hold no valid number or a value outside the "
                "limits; a blank field marked yellow is required. The inputs are saved, but "
                "the calculation does not start until they are corrected."
            )
            if count
            else ""
        )
        label.setVisible(bool(count))

    def mark_fields(self, *_):
        """Check every number field again (when a field is left, and before Save);
        returns :meth:`attention_count`."""
        self.live_update_diagram()
        self._mark_plausibility()
        return self.attention_count()

    def autofill_ews(self):
        """Fill the geometry fields from the selected borehole type, with the definition
        of its pipe distance (an entry without one: the legacy meaning of its type)."""
        selected = self.cb_ews.currentText()
        for item in self.db.get("ews_types", []):
            if item["name"] == selected:
                self.inputs_ews["Außendurchmesser"].setText(str(item.get("aussen_durchmesser", "")))
                self.inputs_ews["Wandstärke"].setText(str(item.get("wandstaerke", "")))
                self.inputs_ews["Mittenabstand U-Rohr"].setText(str(item.get("mittenabstand", "")))
                self.inputs_ews["Wärmeleitfähigkeit"].setText(
                    str(item.get("waermeleitfaehigkeit", ""))
                )
                self.inputs_ews["Bohrlochdurchmesser"].setText(
                    str(item.get("bohrloch_durchmesser", ""))
                )
                self._sync_definition_items(_entry_definition(item))
                break
        self.live_update_diagram()

    def _ews_fields(self):
        """``(field, library key, caption)`` of the five BHE type values."""
        return (
            ("Außendurchmesser", "aussen_durchmesser", self.tr("Outside diameter")),
            ("Wandstärke", "wandstaerke", self.tr("Wall thickness")),
            ("Mittenabstand U-Rohr", "mittenabstand", self.tr("Pipe distance")),
            ("Wärmeleitfähigkeit", "waermeleitfaehigkeit", self.tr("Thermal conductivity")),
            ("Bohrlochdurchmesser", "bohrloch_durchmesser", self.tr("Borehole diameter")),
        )

    def _ews_from_fields(self, name):
        """``(entry, problems)``: the BHE type in the five fields and why it cannot be
        saved (the rules of the Library window: positive numbers, a wall thinner than
        half the pipe, and pipes that neither overlap nor stick out of the borehole).
        The entry always carries the definition of the pipe distance."""
        entry = {"name": name}
        problems = []
        for field, key, caption in self._ews_fields():
            value = self._positive_number(self.inputs_ews[field].text())
            if value is None:
                problems.append(fill(self.tr("%1 must be a number greater than 0."), caption))
            else:
                entry[key] = value
        entry[pipe_spacing.KEY] = pipe_spacing.normalize(
            self._pipe_definition(), gui_adapter.bhe_type_from_name(name)
        )
        if problems:
            return entry, problems
        if entry["wandstaerke"] >= entry["aussen_durchmesser"] / 2.0:
            problems.append(
                fill(
                    self.tr("%1 must be less than half the outside diameter."),
                    self.tr("Wall thickness"),
                )
            )
        self.live_update_diagram()
        if self._geometry_reasons:
            problems.append(
                fill(self.tr("Invalid geometry: %1."), "; ".join(self._geometry_reasons))
            )
        return entry, problems

    def save_custom_ews(self):
        """Save the five geometry values under the typed name in the user's BHE types.

        They go to the per-user library (this computer only), never into the file
        supplied with the program.
        """
        title = self.tr("BHE type")
        name = self.cb_ews.currentText().strip()
        if not name:
            QMessageBox.warning(self, title, self.tr("Enter a name for the BHE type."))
            return
        if dbm.is_shipped("ews_types", name):
            QMessageBox.warning(
                self,
                title,
                fill(
                    self.tr(
                        "“%1” is a BHE type supplied with the program. "
                        "Save your values under another name."
                    ),
                    name,
                ),
            )
            return
        entry, problems = self._ews_from_fields(name)
        if problems:
            QMessageBox.warning(self, title, "\n".join(problems))
            return
        stored = dbm.user_entry("ews_types", name)
        keys = [key for _field, key, _caption in self._ews_fields()]
        # the definition of the pipe distance counts too (a stored entry without one has
        # the legacy meaning of its type)
        same = (
            stored is not None
            and self._same_values(stored, entry, keys)
            and _entry_definition(stored) == entry[pipe_spacing.KEY]
        )
        if stored is not None and not same:
            answer = QMessageBox.question(
                self,
                title,
                fill(
                    self.tr(
                        "Your library already has a BHE type named “%1”. Replace its values?"
                    ),
                    stored["name"],
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            dbm.add_entries("ews_types", [entry])
        except dbm.STORE_ERRORS + (ValueError,) as exc:
            QMessageBox.warning(
                self, title, fill(self.tr("The BHE type could not be saved:\n%1"), exc)
            )
            return
        self._refresh_list(self.cb_ews, "ews_types")
        QMessageBox.information(self, title, self.tr("The BHE type was saved."))

    def retranslateUi(self):
        """Redraw the borehole diagram and the notes after a language change."""
        if hasattr(self, "cb_pipe_def"):
            self._retranslate_definitions()
        if hasattr(self, "inputs_ews"):
            self.live_update_diagram()
        if hasattr(self, "inp_min"):
            self._update_flow_mode()
            self._mark_plausibility()

    def live_update_diagram(self):
        """Update the cross-section drawing and re-check geometric validity (the pipe
        distance read with its chosen definition); the (i) note of the pipe distance
        follows."""
        d_p = _number(self.inputs_ews["Außendurchmesser"].text())
        dist = _number(self.inputs_ews[_PIPE_FIELD].text())
        d_b = _number(self.inputs_ews["Bohrlochdurchmesser"].text())

        # Draw a sensible default cross-section until real values are entered.
        self._apply_u2_choice()
        # a typed name can switch Single-U / Double-U: the definitions follow the type
        self._sync_definition_items()
        definition = self._pipe_definition()
        layout = self._pipe_layout()
        self.diagram.update_dimensions(
            d_p or 32.0, 70.0 if dist is None else dist, d_b or 152.0, layout, definition
        )
        self._validate_geometry(d_p, dist, d_b, layout, definition)
        tip = getattr(self, "tips_ews", {}).get(_PIPE_FIELD)
        if tip is not None:
            tip.refresh()

    def _pipe_layout(self):
        """Return "1U", "2U-adjacent" or "2U-diagonal": the type by the calculation's
        name rule (gui_adapter.bhe_type_from_name) and, for Double-U, the chosen inlets."""
        if gui_adapter.bhe_type_from_name(self.cb_ews.currentText()) == "1U":
            return "1U"
        diagonal = getattr(self, "rad_u2_diagonal", None)
        if diagonal is not None and diagonal.isChecked():
            return "2U-diagonal"
        return "2U-adjacent"

    def _apply_u2_choice(self):
        """Show the Double-U inlets only for a Double-U type (the only one that uses them)."""
        if getattr(self, "_u2_host", None) is None:
            return
        self._u2_host.setVisible(gui_adapter.bhe_type_from_name(self.cb_ews.currentText()) == "2U")

    def _validate_geometry(self, d_p, dist, d_b, layout="2U-adjacent", definition=None):
        """Flag invalid U-tube geometry (pipe overlap / pipe outside borehole).

        ``dist`` is the pipe distance as entered, measured as ``definition``
        (:mod:`gui.core.pipe_spacing`; None: the legacy meaning of the type, the
        calculation's own: Single-U centres of the two pipes, Double-U centres of
        adjacent pipes).  The reasons name the pipe distance that fits with this
        definition (smallest rounded up, largest rounded down to 0.1 mm) and the
        borehole diameter needed.  The inlet choice does not move the pipes.
        """
        reasons = []
        have_all = None not in (d_p, dist, d_b)
        if have_all:
            if d_p <= 0 or d_b <= 0:
                reasons.append(self.tr("Diameters must be greater than 0"))
            else:
                bhe_type = "1U" if layout == "1U" else "2U"
                code = pipe_spacing.normalize(definition, bhe_type)
                problems = pipe_spacing.geometry_problems(dist, code, d_p, d_b, bhe_type)
                low = pipe_spacing.min_value(code, d_p, bhe_type)
                if "overlap" in problems:
                    reasons.append(
                        fill(
                            self.tr("Pipes overlap (pipe distance at least %1 mm with this definition)"),
                            f"{pipe_spacing.round_up(low):g}",
                        )
                    )
                if "outside" in problems:
                    high = pipe_spacing.max_value(code, d_p, d_b, bhe_type)
                    if high >= max(low, 0.0):
                        needed = pipe_spacing.min_borehole_diameter(dist, code, d_p, bhe_type)
                        reasons.append(
                            fill(
                                self.tr("Pipes extend outside the borehole (pipe distance at most %1 mm or borehole diameter at least %2 mm)"),
                                f"{pipe_spacing.round_down(high):g}",
                                f"{pipe_spacing.round_up(needed):g}",
                            )
                        )
                    else:
                        # no pipe distance fits this borehole: the borehole for this value
                        # (or for the smallest one without overlap)
                        needed = pipe_spacing.min_borehole_diameter(
                            max(dist, low), code, d_p, bhe_type
                        )
                        reasons.append(
                            fill(
                                self.tr("Pipes extend outside the borehole (borehole diameter at least %1 mm)"),
                                f"{pipe_spacing.round_up(needed):g}",
                            )
                        )

        self._geometry_valid = not reasons
        self._geometry_reasons = reasons
        if reasons:
            self.warning_lbl.setText(
                self.tr("Invalid geometry: %1.").replace("%1", "; ".join(reasons))
            )
            self.warning_lbl.setVisible(True)
        else:
            self.warning_lbl.setText("")
            self.warning_lbl.setVisible(False)
        if hasattr(self, "inputs_ews"):
            self._mark_ews_fields()

    def _wall_problem(self) -> str:
        """The message when the wall thickness is half the outside diameter or more ("" when
        not, or when one of them is not a positive number)."""
        outside = _number(self.inputs_ews["Außendurchmesser"].text())
        wall = _number(self.inputs_ews["Wandstärke"].text())
        if outside and wall and outside > 0 and wall > 0 and 2.0 * wall >= outside:
            return fill(
                self.tr("%1 must be less than half the outside diameter."),
                self.tr("Wall thickness"),
            )
        return ""

    def _mark_ews_fields(self):
        """Mark the geometry fields by the rules of the run set-up (batch P1,
        :func:`gui.core.input_rules.check_field`): yellow "Value is missing" for a blank
        field (it stays marked), red for text that is not a number or a value outside its
        limits, for a wall thickness of half the outside diameter or more, and for pipes that
        overlap or stick out of the borehole (the three fields of that check); yellow for an
        unusual borehole diameter.  ``geometry_valid`` (stored) is False while any of these
        is red or blank.  Returns ``{field: level}`` ("missing", "invalid", "warn" or "")."""
        geometry = {"Außendurchmesser", "Mittenabstand U-Rohr", "Bohrlochdurchmesser"}
        reasons = getattr(self, "_geometry_reasons", [])
        wall = self._wall_problem()
        levels = {}
        for lbl, inp in self.inputs_ews.items():
            level, message = self._field_check("ews.ews." + lbl, inp.text())
            if level not in _ATTENTION and reasons and lbl in geometry:
                level, message = "invalid", "; ".join(reasons)
            if level not in _ATTENTION and wall and lbl == "Wandstärke":
                level, message = "invalid", wall
            levels[lbl] = level
            self._apply_mark(inp, level, message)
            frame = getattr(inp, "_unit_frame", None)
            if frame is not None:
                frame.setProperty("state", inp.property("state"))
                frame.style().unpolish(frame)
                frame.style().polish(frame)
        self._geometry_valid = not any(level in _ATTENTION for level in levels.values())
        self._sync_attention()
        return levels

    def autofill_grout(self):
        """Fill the grout fields from the selected grout."""
        selected = self.cb_grout.currentText()
        for item in self.db.get("grouts", []):
            if item["name"] == selected:
                self._show_grout(item)
                break

    @staticmethod
    def _positive_number(text):
        """Return a number greater than zero, or None (:func:`_number`)."""
        value = _number(text)
        if value is None or value <= 0:
            return None
        if value.is_integer():
            return int(value)
        return value

    def _grout_fields(self):
        """``(field, library key, caption, unit, symbol)`` of the three grout values."""
        return (
            (
                "Wärmeleitfähigkeit",
                "waermeleitfaehigkeit",
                self.tr("Thermal conductivity"),
                "W/(m·K)",
                "λ",
            ),
            ("Wärmekapazität", "waermekapazitaet", self.tr("Heat capacity"), "J/(kg·K)", "c"),
            ("Dichte", "dichte", self.tr("Density"), "kg/m³", "ρ"),
        )

    def _grout_from_fields(self, name):
        """``(entry, problems)``: the grout in the three fields and why it cannot be saved."""
        entry = {"name": name}
        problems = []
        for field, key, caption, unit, _symbol in self._grout_fields():
            low, high = dbm.GROUT_LIMITS[key]
            value = self._positive_number(self.inputs_grout[field].text())
            if value is None or not low <= value <= high:
                problems.append(
                    fill(
                        self.tr("%1 must be between %2 and %3 %4."),
                        caption,
                        f"{low:g}",
                        f"{high:g}",
                        unit,
                    )
                )
            else:
                entry[key] = value
        return entry, problems

    @staticmethod
    def _same_grout(stored, entry):
        """True when the library entry ``stored`` holds the grout values of ``entry``."""
        return BHEDialog._same_values(stored, entry, dbm.GROUT_LIMITS)

    @staticmethod
    def _same_values(stored, entry, keys):
        """True when the library entry ``stored`` holds the values ``keys`` of ``entry``."""
        for key in keys:
            try:
                a, b = float(stored.get(key)), float(entry.get(key))
            except (TypeError, ValueError):
                return False
            if abs(a - b) > 1e-9 * max(1.0, abs(b)):
                return False
        return True

    def _show_grout(self, entry):
        self.inputs_grout["Wärmeleitfähigkeit"].setText(str(entry.get("waermeleitfaehigkeit", "")))
        self.inputs_grout["Wärmekapazität"].setText(str(entry.get("waermekapazitaet", "")))
        self.inputs_grout["Dichte"].setText(str(entry.get("dichte", "")))

    def _refresh_grout_list(self):
        """Reload the library and list its grouts again (see :meth:`_refresh_list`)."""
        self._refresh_list(self.cb_grout, "grouts")

    def _refresh_list(self, combo, category):
        """Reload the library and list the entries of ``category`` in ``combo`` again.

        An entry saved under a name that differs only in case replaces the stored one,
        so the old name leaves the list.  The typed name and the fields stay as they
        are (the library does not fill them).
        """
        self.db = dbm.load_database()
        text = combo.currentText()
        combo.blockSignals(True)
        try:
            combo.clear()
            combo.addItems([""] + [item["name"] for item in self.db.get(category, [])])
            index = combo.findText(text)
            if index >= 0:
                combo.setCurrentIndex(index)
            else:
                combo.setEditText(text)
        finally:
            combo.blockSignals(False)
        self._apply_columns(self.card_columns.columns() or 1)  # the longest name may be new

    def save_custom_grout(self):
        """Save the three edited values under the typed name in the user's grout library."""
        title = self.tr("Grout")
        name = self.cb_grout.currentText().strip()
        if not name:
            QMessageBox.warning(self, title, self.tr("Enter a name for the grout."))
            return
        if dbm.is_shipped("grouts", name):
            QMessageBox.warning(
                self,
                title,
                fill(
                    self.tr(
                        "“%1” is a grout supplied with the program. "
                        "Save your values under another name."
                    ),
                    name,
                ),
            )
            return
        entry, problems = self._grout_from_fields(name)
        if problems:
            QMessageBox.warning(self, title, "\n".join(problems))
            return
        stored = dbm.user_entry("grouts", name)
        if stored is not None and not self._same_grout(stored, entry):
            answer = QMessageBox.question(
                self,
                title,
                fill(
                    self.tr("Your library already has a grout named “%1”. Replace its values?"),
                    stored["name"],
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            dbm.add_entries("grouts", [entry])
        except dbm.STORE_ERRORS + (ValueError,) as exc:
            QMessageBox.warning(
                self, title, fill(self.tr("The grout could not be saved:\n%1"), exc)
            )
            return
        self._refresh_grout_list()
        index = self.cb_grout.findText(name)
        if index >= 0:
            self.cb_grout.blockSignals(True)
            self.cb_grout.setCurrentIndex(index)
            self.cb_grout.blockSignals(False)
        QMessageBox.information(self, title, self.tr("The grout was saved."))

    def _grout_row(self, cells):
        """The grout of one line of a grout file; RowError with the reason otherwise.

        A name and three numbers, or the three numbers alone (no name). In a file
        separated by spaces the name is everything before the last three numbers.
        """
        number = table_import.number
        if len(cells) < 3:
            raise RowError(self.tr("fewer than 3 values"))
        if all(number(cell) is not None for cell in cells[:3]):
            name, values = "", cells[:3]
        elif (
            len(cells) > 4
            and number(cells[1]) is None
            and all(number(cell) is not None for cell in cells[-3:])
        ):
            name, values = " ".join(cells[:-3]), cells[-3:]
        elif len(cells) < 4:
            raise RowError(self.tr("fewer than 3 values"))
        else:
            name, values = cells[0], cells[1:4]
        entry = {"name": name.strip().strip('"').strip()}
        numbers = [number(cell) for cell in values]
        if None in numbers:
            raise RowError(self.tr("not a number"))
        for (_field, key, _caption, unit, symbol), text, value in zip(
            self._grout_fields(), values, numbers
        ):
            low, high = dbm.GROUT_LIMITS[key]
            if not low <= value <= high:
                raise RowError(
                    fill(
                        self.tr("%1 = %2 is not between %3 and %4 %5"),
                        symbol,
                        text,
                        f"{low:g}",
                        f"{high:g}",
                        unit,
                    )
                )
            entry[key] = table_import.plain(value)
        return entry

    def _skipped_text(self, skipped):
        """The skipped lines for a message ("" when none)."""
        return table_import.skipped_report(
            sorted(skipped),
            self.tr("Skipped lines (%1):"),
            self.tr("Line %1: %2"),
            self.tr("… and %1 more."),
        )

    def _import_grout_file(self, path):
        """Import the grouts in ``path`` into the user's library and report.

        A file with one line of three numbers and no name only fills in the
        fields. Returns the number of grouts saved (1 for filled-in fields).
        """
        title = self.tr("Grout")
        try:
            table = table_import.read_rows(path, self._grout_row)
        except table_import.READ_ERRORS as exc:
            QMessageBox.warning(self, title, fill(self.tr("Could not read the file:\n%1"), exc))
            return 0
        skipped = list(table.skipped)

        def message(kind, text):
            """Show ``text`` and the skipped lines."""
            report = self._skipped_text(skipped)
            kind(self, title, text + ("\n\n" + report if report else ""))

        if len(table.rows) == 1 and not table.rows[0][1]["name"]:
            self._show_grout(table.rows[0][1])
            message(QMessageBox.information, self.tr("The grout values were filled in."))
            return 1
        if not table.rows:
            message(QMessageBox.warning, self.tr("No grout values found in the file."))
            return 0

        shipped = dbm.shipped_names("grouts")
        chosen = {}  # name (any case) -> (line, entry); a name listed again: the later line wins
        for line, entry in table.rows:
            name = entry["name"]
            if not name:
                skipped.append((line, self.tr("no name")))
                continue
            if name.casefold() in shipped:
                skipped.append((line, fill(self.tr("“%1” is supplied with the program"), name)))
                continue
            if name.casefold() in chosen:
                skipped.append(
                    (chosen[name.casefold()][0], fill(self.tr("listed again in line %1"), line))
                )
            chosen[name.casefold()] = (line, entry)

        stored = {e["name"].strip().casefold(): e for e in dbm.user_entries("grouts")}
        changed = [
            key
            for key, (_line, entry) in chosen.items()
            if key in stored and not self._same_grout(stored[key], entry)
        ]
        if changed:
            names = ", ".join(chosen[key][1]["name"] for key in changed[:3])
            if len(changed) == 1:
                question = fill(
                    self.tr(
                        "One of these grouts is already in your library with other values "
                        "(%1). Replace it?"
                    ),
                    names,
                )
            else:
                question = fill(
                    self.tr(
                        "%1 of these grouts are already in your library with other values "
                        "(%2). Replace them?"
                    ),
                    len(changed),
                    names + (", …" if len(changed) > 3 else ""),
                )
            answer = QMessageBox.question(
                self,
                title,
                question,
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.No:
                for key in changed:
                    skipped.append((chosen.pop(key)[0], self.tr("kept the library values")))
            elif answer != QMessageBox.StandardButton.Yes:
                return 0

        entries = [entry for _line, entry in chosen.values()]
        if entries:
            try:
                dbm.add_entries("grouts", entries)
            except dbm.STORE_ERRORS + (ValueError,) as exc:
                QMessageBox.warning(
                    self, title, fill(self.tr("The grouts could not be saved:\n%1"), exc)
                )
                return 0
            self._refresh_grout_list()
        if len(entries) == 1:
            message(QMessageBox.information, self.tr("Imported 1 grout."))
        else:
            message(QMessageBox.information, fill(self.tr("Imported %1 grouts."), len(entries)))
        return len(entries)

    def _import_grout(self):
        """Load grouts from a file into the library, or one row of values into the fields."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import grout"),
            paths.data_dir(),
            self.tr("CSV/Text (*.csv *.txt);;All files (*)"),
        )
        if not path:
            return
        self._import_grout_file(path)

    def autofill_fluid(self):
        """Fill the fluid fields from the selected fluid."""
        selected = self.cb_fluid.currentText()
        for item in self.db.get("fluids", []):
            if item["name"] == selected:
                self.inputs_fluid["Wärmeleitfähigkeit"].setText(
                    str(item.get("waermeleitfaehigkeit", ""))
                )
                self.inputs_fluid["Wärmekapazität"].setText(str(item.get("waermekapazitaet", "")))
                self.inputs_fluid["Dichte"].setText(str(item.get("dichte", "")))
                # the library holds Pa.s, the field shows mPa.s
                visc = item.get("viskositaet", "")
                try:
                    visc = f"{float(visc) * 1000.0:g}"
                except (TypeError, ValueError):
                    pass
                self.inputs_fluid["Viskosität"].setText(str(visc))
                # blank when the library entry has none (unknown)
                freezing = gui_adapter.safe_float(item.get(dbm.FREEZING_POINT_KEY))
                self.inputs_fluid[gui_adapter.FREEZING_POINT_FIELD].setText(
                    "" if freezing is None else f"{freezing:g}"
                )
                break

    def _fluid_fields(self):
        """``(field, library key, caption, unit shown, shown per stored unit)`` of the four
        fluid values. The viscosity is entered in mPa·s and stored in Pa·s, as in the
        library (``db_manager.FLUID_LIMITS``)."""
        return (
            (
                "Wärmeleitfähigkeit",
                "waermeleitfaehigkeit",
                self.tr("Thermal conductivity"),
                "W/(m·K)",
                1.0,
            ),
            ("Wärmekapazität", "waermekapazitaet", self.tr("Heat capacity"), "J/(kg·K)", 1.0),
            ("Dichte", "dichte", self.tr("Density"), "kg/m³", 1.0),
            ("Viskosität", "viskositaet", self.tr("Viscosity"), "mPa·s", 1000.0),
        )

    def _fluid_from_fields(self, name):
        """``(entry, problems)``: the fluid in the four fields (and its freezing point when
        one is entered), in the library's units, and why it cannot be saved (a value outside
        ``db_manager.FLUID_LIMITS`` / ``FREEZING_POINT_LIMITS``)."""
        entry = {"name": name}
        problems = []
        for field, key, caption, unit, shown in self._fluid_fields():
            low, high = dbm.FLUID_LIMITS[key]
            value = self._positive_number(self.inputs_fluid[field].text())
            stored = None if value is None else table_import.plain(float(f"{value / shown:.12g}"))
            if stored is None or not low <= stored <= high:
                problems.append(
                    fill(
                        self.tr("%1 must be between %2 and %3 %4."),
                        caption,
                        f"{low * shown:g}",
                        f"{high * shown:g}",
                        unit,
                    )
                )
            else:
                entry[key] = stored
        # the freezing point: optional (blank: unknown), within db_manager.FREEZING_POINT_LIMITS
        raw = self.inputs_fluid[gui_adapter.FREEZING_POINT_FIELD].text().strip()
        if raw:
            low, high = dbm.FREEZING_POINT_LIMITS
            value = gui_adapter.safe_float(raw)
            if value is None or not low <= value <= high:
                problems.append(
                    fill(
                        self.tr("%1 must be between %2 and %3 %4."),
                        self.tr("Freezing point"),
                        f"{low:g}",
                        f"{high:g}",
                        "°C",
                    )
                )
            else:
                entry[dbm.FREEZING_POINT_KEY] = table_import.plain(float(f"{value:.12g}"))
        return entry, problems

    @staticmethod
    def _same_fluid(stored, entry):
        """True when the library fluid ``stored`` holds the values of ``entry`` (the freezing
        point too: both blank, or the same number)."""
        if not BHEDialog._same_values(stored, entry, dbm.FLUID_LIMITS):
            return False
        a = gui_adapter.safe_float(stored.get(dbm.FREEZING_POINT_KEY))
        b = gui_adapter.safe_float(entry.get(dbm.FREEZING_POINT_KEY))
        if a is None or b is None:
            return a is None and b is None
        return abs(a - b) <= 1e-9 * max(1.0, abs(b))

    def save_custom_fluid(self):
        """Save the four fluid values (and the freezing point, when entered) under the typed
        name in the user's fluid library.

        They go to the per-user library (this computer only), never into the file
        supplied with the program; the viscosity is stored in Pa·s.
        """
        title = self.tr("Fluid")
        name = self.cb_fluid.currentText().strip()
        if not name:
            QMessageBox.warning(self, title, self.tr("Enter a name for the fluid."))
            return
        if dbm.is_shipped("fluids", name):
            QMessageBox.warning(
                self,
                title,
                fill(
                    self.tr(
                        "“%1” is a fluid supplied with the program. "
                        "Save your values under another name."
                    ),
                    name,
                ),
            )
            return
        entry, problems = self._fluid_from_fields(name)
        if problems:
            QMessageBox.warning(self, title, "\n".join(problems))
            return
        stored = dbm.user_entry("fluids", name)
        if stored is not None and not self._same_fluid(stored, entry):
            answer = QMessageBox.question(
                self,
                title,
                fill(
                    self.tr("Your library already has a fluid named “%1”. Replace its values?"),
                    stored["name"],
                ),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            dbm.add_entries("fluids", [entry])
        except dbm.STORE_ERRORS + (ValueError,) as exc:
            QMessageBox.warning(
                self, title, fill(self.tr("The fluid could not be saved:\n%1"), exc)
            )
            return
        self._refresh_list(self.cb_fluid, "fluids")
        index = self.cb_fluid.findText(name)
        if index >= 0:
            self.cb_fluid.blockSignals(True)
            self.cb_fluid.setCurrentIndex(index)
            self.cb_fluid.blockSignals(False)
        QMessageBox.information(self, title, self.tr("The fluid was saved."))

    def setup_footer(self, parent_layout):
        """Add the cancel and save buttons, with the count of the fields that need attention
        on the left (batch P1; hidden while there is none)."""
        self.lbl_attention = QLabel()
        self.lbl_attention.setObjectName("fieldNote")
        self.lbl_attention.setProperty("state", "error")
        self.lbl_attention.setWordWrap(True)
        self.lbl_attention.hide()
        add_dialog_footer(
            parent_layout,
            self.reject,
            self.save_and_close,
            extra_leading=[(self.lbl_attention, Qt.AlignmentFlag.AlignVCenter)],
        )

    # ==========================================
    # STATE (persist captured inputs to the array)
    # ==========================================
    def collect_state(self) -> dict:
        """Gather the raw text of every captured field, grouped by section.

        Keys match the German field labels used to build the inputs, so the
        adapter can map them to the parameters.yaml schema.
        """
        if self.rad_fest_spreiz.isChecked():
            flow_option = "fest_spreizung"
        elif self.rad_pro_anlage.isChecked():
            flow_option = "pro_anlage"
        else:
            flow_option = "pro_sonde"
        managed = {
            "ews": {lbl: inp.text() for lbl, inp in self.inputs_ews.items()},
            "grout": {lbl: inp.text() for lbl, inp in self.inputs_grout.items()},
            "fluid": {lbl: inp.text() for lbl, inp in self.inputs_fluid.items()},
            "ews_type_name": self.cb_ews.currentText(),
            "grout_name": self.cb_grout.currentText(),
            "fluid_name": self.cb_fluid.currentText(),
            "thermo": {
                "flow_option": flow_option,
                "volumenstrom": self.inp_vol.text(),
                "spreizung": self.inp_spr.text(),
            },
            "geometry_valid": bool(self._geometry_valid),
        }
        # Start from the loaded state, so keys this form does not show are kept
        # as they were (fluid_source, fluid_table and thermo.pump_mode of older
        # projects); only the fields of the form are overwritten.
        state = copy.deepcopy(self._loaded_state)
        for key, value in managed.items():
            if isinstance(value, dict) and isinstance(state.get(key), dict):
                state[key].update(value)
            else:
                state[key] = value
        # the cooling spread, the variable flow and its minimum flow: written only when they
        # differ from their defaults (blank, not ticked, blank), so the inputs of a project
        # saved before them stay the same (gui_adapter.flow_control_from_state reads them)
        thermo = state["thermo"]
        flow = dict(
            zip(
                _FLOW_KEYS,
                (
                    self.inp_spr_cool.text() if self.inp_spr_cool.text().strip() else None,
                    True if self.chk_var.isChecked() else None,
                    self.inp_min.text() if self.inp_min.text().strip() else None,
                ),
            )
        )
        for key, value in flow.items():
            if value is None:
                thermo.pop(key, None)
            else:
                thermo[key] = value
        # "u2_arrangement" of PR builds never reached the calculation.
        state.pop("u2_arrangement", None)
        # Double-U inlets: stored only when "diagonal" is chosen; no key means
        # adjacent (older projects keep their state and compute the same).
        if self._pipe_layout() == "2U-diagonal":
            state["flow_configuration_2U"] = "diagonal"
        else:
            state.pop("flow_configuration_2U", None)
        # the definition of the pipe distance (batch T2): stored only when it differs from
        # the legacy meaning of the type and a value is entered, so a project saved before
        # it keeps its keys (no key: Single-U centres of the two pipes, Double-U centres of
        # adjacent pipes; a blank value uses the template's value with that meaning)
        definition = self._pipe_definition()
        blank = not self.inputs_ews[_PIPE_FIELD].text().strip()
        if blank or definition == pipe_spacing.LEGACY[self._bhe_type()]:
            state.pop(pipe_spacing.KEY, None)
        else:
            state[pipe_spacing.KEY] = definition
        return state

    @staticmethod
    def _show_name(combo, name):
        """Show the saved library ``name`` in ``combo`` without filling the fields from
        the library, so the project's own values stay: the list entry of exactly that
        name when there is one, otherwise the name as typed text (an entry that is not,
        or no longer, in the library)."""
        if not name:
            return
        combo.blockSignals(True)
        try:
            index = combo.findText(str(name))
            if index >= 0:
                combo.setCurrentIndex(index)
            else:
                combo.setEditText(str(name))
        finally:
            combo.blockSignals(False)

    # field label -> (library key, factor to the field's unit; the library holds Pa.s)
    _LIBRARY_KEYS = {
        "Wärmeleitfähigkeit": ("waermeleitfaehigkeit", 1.0),
        "Wärmekapazität": ("waermekapazitaet", 1.0),
        "Dichte": ("dichte", 1.0),
        "Viskosität": ("viskositaet", 1000.0),
        gui_adapter.FREEZING_POINT_FIELD: (dbm.FREEZING_POINT_KEY, 1.0),
    }

    def _library_match(self, kind, values) -> str | None:
        """The name of the library entry of ``kind`` ("grouts" / "fluids") with exactly the
        stored ``values`` (every stored, non-blank value equal), else None."""
        stored = {}
        for label, text in (values or {}).items():
            if label in self._LIBRARY_KEYS and str(text).strip():
                number = gui_adapter.safe_float(text)
                if number is None:
                    return None
                stored[label] = number
        if not stored:
            return None
        for item in self.db.get(kind, []):
            if all(
                (lib := gui_adapter.safe_float(item.get(self._LIBRARY_KEYS[label][0]))) is not None
                and abs(lib * self._LIBRARY_KEYS[label][1] - number) <= 1e-9 * max(1.0, abs(number))
                for label, number in stored.items()
            ):
                return item.get("name")
        return None

    def _show_library_match(self, combo, kind, values, name) -> None:
        """A saved state with values but no name (a project written before the names were
        stored, or by a script): the library entry with exactly these values is shown (and
        saved with the page), otherwise the empty name says the values are the project's own
        (release batch)."""
        if str(name or "").strip():
            return
        match = self._library_match(kind, values)
        if match:
            self._show_name(combo, match)
        elif combo.lineEdit() is not None and any(str(v).strip() for v in (values or {}).values()):
            combo.lineEdit().setPlaceholderText(self.tr("Own values (not from the library)"))

    def load_state(self, data: dict) -> None:
        """Fill the form from a previously saved state.

        The stored values are shown as saved; the BHE type, grout and fluid names
        are shown with them and do not fill the fields from the library.
        """
        data = data or {}
        self._loaded_state = copy.deepcopy(data)
        for lbl, val in (data.get("ews") or {}).items():
            if lbl in self.inputs_ews:
                self.inputs_ews[lbl].setText(str(val))
        for lbl, val in (data.get("grout") or {}).items():
            if lbl in self.inputs_grout:
                self.inputs_grout[lbl].setText(str(val))
        for lbl, val in (data.get("fluid") or {}).items():
            if lbl in self.inputs_fluid:
                self.inputs_fluid[lbl].setText(str(val))
        self._show_name(self.cb_ews, data.get("ews_type_name"))
        # the definition of the pipe distance: as stored; without one a value saved before
        # batch T2 keeps the legacy meaning of its type, and a window without a value starts
        # with the definition of a new BHE (EED's)
        stored = str(data.get(pipe_spacing.KEY) or "").strip()
        if stored:
            definition = pipe_spacing.normalize(stored, self._bhe_type())
        elif str((data.get("ews") or {}).get(_PIPE_FIELD) or "").strip():
            definition = pipe_spacing.LEGACY[self._bhe_type()]
        else:
            definition = pipe_spacing.DEFAULT_NEW
        self._sync_definition_items(definition)
        # The PR builds' "u2_arrangement" is not read: those projects computed adjacent.
        if gui_adapter.flow_configuration_2U(data) == "diagonal":
            self.rad_u2_diagonal.setChecked(True)
        else:
            self.rad_u2_adjacent.setChecked(True)
        self._show_name(self.cb_grout, data.get("grout_name"))
        self._show_name(self.cb_fluid, data.get("fluid_name"))
        self._show_library_match(self.cb_grout, "grouts", data.get("grout"), data.get("grout_name"))
        self._show_library_match(self.cb_fluid, "fluids", data.get("fluid"), data.get("fluid_name"))

        thermo = data.get("thermo") or {}
        fo = thermo.get("flow_option", "pro_sonde")
        {
            "fest_spreizung": self.rad_fest_spreiz,
            "pro_anlage": self.rad_pro_anlage,
            "pro_sonde": self.rad_pro_sonde,
        }.get(fo, self.rad_pro_sonde).setChecked(True)
        self.inp_vol.setText(str(thermo.get("volumenstrom", "")))
        self.inp_spr.setText(str(thermo.get("spreizung", "")))
        cool = thermo.get("spreizung_kuehlen")
        self.inp_spr_cool.setText("" if cool is None else str(cool))
        self.chk_var.setChecked(plausibility.is_ticked(thermo.get("variabler_volumenstrom")))
        minimum = thermo.get("min_volumenstrom")
        self.inp_min.setText("" if minimum is None else str(minimum))

        self._update_flow_mode()
        self.live_update_diagram()

    def save_and_close(self) -> None:
        """Save the borehole; close the page when no field needs attention.

        Batch P1 (ROB-14): the inputs are always stored, also with a blank required field or
        a value the run refuses (the summary and the run set-up block the calculation then
        and name the field); while such fields are marked the page stays open and the footer
        says how many (before, a blank geometry field refused Save and the other fields were
        not checked).
        """
        attention = self.mark_fields()
        state = self.collect_state()
        self.data_saved.emit(state)
        self._form_snapshot = state
        # saved, also when an invalid value keeps the page open: Back does not ask then
        self.take_snapshot()
        if attention:
            return
        self.accept()
