# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QWidget,
    QSizePolicy,
    QComboBox,
    QScrollArea,
)
from PySide6.QtCore import Qt, QSize, Signal

from gui.core.i18n import bind

from gui.core.layout import layout_mode
from gui.style import apply_style, fit_px
from gui.widgets.controls import number_edit
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.responsive_columns import elide_combo
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.form_card import make_field_label, make_form_card
from gui.widgets.leave_guard import GuardedForm
from gui.core import ui_utils

#: the magnifier next to the heat pump list ("Open the editable library") is shown once a
#: heat pump library exists; until then it is hidden and the list has round corners on
#: both sides (heatpump.qss, ``libraryButton``) (batch T3)
_LIBRARY_BUTTON = False


class HeatPumpDialog(GuardedForm, QDialog):
    """The heat pump form (not used by the calculation yet); Back, Cancel and Esc ask
    before unsaved changes are lost (:class:`~gui.widgets.leave_guard.GuardedForm`)."""

    data_saved = Signal(dict)

    def __init__(self, parent=None, initial_data=None):
        super().__init__(parent)
        self.setObjectName("heatPumpDialog")
        bind(self, self, "OptiGeoS - Heat pump", how="window")
        self.resize(1100, 600)
        apply_style(self, "heatpump.qss")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)

        self.setup_header(main_layout)
        self.setup_content(main_layout)
        self.setup_footer(main_layout)

        if initial_data:
            self.load_state(initial_data)

        self._layout_mode = None

        ui_utils.setup_dialog(self, scrollable=True, min_w=360, min_h=480)
        scroll = self.findChild(QScrollArea)
        if scroll is not None:
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            inner = scroll.widget()
            if inner is not None:
                inner.setMinimumWidth(0)
        self._apply_layout(layout_mode(self.width()))

    def resizeEvent(self, event):
        """Apply the layout that fits the new width."""
        super().resizeEvent(event)
        self._apply_layout(layout_mode(self.width()))

    def _apply_layout(self, mode):
        if self._layout_mode == mode:
            return
        self._layout_mode = mode
        compact = mode in ("tablet", "mobile")
        self.lbl_subtitle.setWordWrap(True)
        self.cb_hp.setFixedHeight(fit_px(36))
        self.cb_hp.setMinimumWidth(0)
        if compact:
            self._lib_row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.cb_hp.setMaximumWidth(16777215)
            self.cb_hp.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        else:
            self._lib_row.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            self.cb_hp.setFixedSize(221, fit_px(36))
        for card in (self._card_tech, self._card_hyd, self._card_econ):
            card.setMinimumWidth(0)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._card_mode.setMinimumWidth(0)
        self._card_mode.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self._content_grid.setColumnMinimumWidth(0, 0)
        self._content_grid.setColumnMinimumWidth(1, 0)
        self._content_grid.setColumnMinimumWidth(2, 0)
        for i in range(4):
            self._content_grid.setRowStretch(i, 0)
        top = Qt.AlignmentFlag.AlignTop
        if mode == "desktop":
            self._content_grid.addWidget(self._card_tech, 0, 0)
            self._content_grid.addWidget(self._card_hyd, 0, 1)
            self._content_grid.addWidget(self._card_econ, 0, 2)
            self._content_grid.addWidget(self._card_mode, 1, 0, 1, 3, top)
            self._content_grid.setColumnStretch(0, 1)
            self._content_grid.setColumnStretch(1, 1)
            self._content_grid.setColumnStretch(2, 1)
            self._content_grid.setRowStretch(0, 1)
            self._content_grid.setRowStretch(1, 0)
        elif mode == "tablet":
            self._content_grid.addWidget(self._card_tech, 0, 0)
            self._content_grid.addWidget(self._card_hyd, 0, 1)
            self._content_grid.addWidget(self._card_econ, 1, 0, 1, 2)
            self._content_grid.addWidget(self._card_mode, 2, 0, 1, 2, top)
            self._content_grid.setColumnStretch(0, 1)
            self._content_grid.setColumnStretch(1, 1)
            self._content_grid.setColumnStretch(2, 0)
            self._content_grid.setRowStretch(0, 1)
            self._content_grid.setRowStretch(1, 1)
            self._content_grid.setRowStretch(2, 0)
        else:
            self._content_grid.addWidget(self._card_tech, 0, 0)
            self._content_grid.addWidget(self._card_hyd, 1, 0)
            self._content_grid.addWidget(self._card_econ, 2, 0)
            self._content_grid.addWidget(self._card_mode, 3, 0, top)
            self._content_grid.setColumnStretch(0, 1)
            self._content_grid.setColumnStretch(1, 0)
            self._content_grid.setColumnStretch(2, 0)
            self._content_grid.setRowStretch(0, 0)
            self._content_grid.setRowStretch(1, 0)
            self._content_grid.setRowStretch(2, 0)
            self._content_grid.setRowStretch(3, 0)

    def setup_header(self, parent_layout):
        """Build the page header."""
        self.btn_back = add_back_row(parent_layout, self.reject)
        _, _, self.lbl_subtitle, self.btn_details = add_title_details_row(
            parent_layout, "", subtitle="", on_details=self.open_project_details
        )
        title_lbl = self.findChild(QLabel, "pageTitle")
        if title_lbl is not None:
            bind(self, title_lbl, "Heat pump")
        bind(self, self.lbl_subtitle, "Heat pump selection and parameters")

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def create_library_input(self, items_list=None):
        """Same attached combo + search as Erdwärmesonde. No option list yet; the search
        button is hidden while there is no library (:data:`_LIBRARY_BUTTON`)."""
        row = QWidget()
        row.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        combo = QComboBox()
        combo.setObjectName("formSelect")
        combo.setEditable(True)
        combo.addItems([""] + list(items_list or []))
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(6)
        combo.setFixedSize(221, fit_px(36))
        # without the button the list has its own right corners (heatpump.qss)
        combo.setProperty("libraryButton", _LIBRARY_BUTTON)
        elide_combo(combo)
        if combo.lineEdit() is not None:
            bind(self, combo.lineEdit(), "Please select …", how="placeholder")
            combo.lineEdit().setStyleSheet(
                "border: none; background: #FFFFFF; background-color: #FFFFFF;"
            )

        btn_search = QPushButton()
        btn_search.setObjectName("searchAttach")
        btn_search.setIcon(icon("search", "#3E6313", 16))
        btn_search.setIconSize(QSize(16, 16))
        btn_search.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_search.setFixedSize(fit_px(36), fit_px(34))
        bind(self, btn_search, "Open the editable library", how="tooltip")
        btn_search.setVisible(_LIBRARY_BUTTON)

        layout.addWidget(combo)
        layout.addWidget(btn_search)
        return row, combo, btn_search

    def _card(self, title, glyph):
        return make_form_card(self, title, glyph, body_spacing=10, expanding=True)

    def _field_label(self, text):
        return make_field_label(self, text, wrap=False)

    def _unit_label(self, text):
        label = QLabel(text)
        label.setObjectName("unitLabel")
        return label

    def _value_edit(self):
        inp = number_edit()
        inp.setObjectName("formInput")
        return inp

    def setup_content(self, parent_layout):
        """Builds the 3-column layout for the Heat Pump parameters."""

        self._content_grid = QGridLayout()
        self._content_grid.setHorizontalSpacing(16)
        self._content_grid.setVerticalSpacing(16)

        # --- Column 1: Technical Specifications ---
        card1, col1_layout = self._card("Heat pump configuration", "gear")

        form_tech = QGridLayout()
        form_tech.setVerticalSpacing(10)
        form_tech.setHorizontalSpacing(8)

        lib_row, self.cb_hp, self.btn_hp = self.create_library_input()
        self._lib_row = lib_row
        self.tip_hp = InfoTip(
            lambda: self.tr(
                "The heat pump window is not used by the calculation yet: its values are only "
                "saved with the project. The calculation takes the load from the heating / "
                "cooling demand window, where the COP and EER convert a building load into the "
                "ground load."
            )
        )
        form_tech.addWidget(
            with_info(self._field_label("Heat pump type"), self.tip_hp),
            0,
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        form_tech.addWidget(lib_row, 0, 1, 1, 2, Qt.AlignmentFlag.AlignVCenter)

        tech_labels = [
            ("Kälteleistung", "Cooling capacity", "kW"),
            ("Sole-Durchfluss max.", "Max. brine flow", "m³/h"),
            ("Sole-Durchfluss opt.", "Opt. brine flow", "m³/h"),
            ("SCOP", "SCOP", ""),
            ("SEER", "SEER", ""),
        ]

        self.inputs_tech = {}
        for i, (lbl, caption, unit) in enumerate(tech_labels, start=1):
            form_tech.addWidget(self._field_label(caption), i, 0)
            inp = self._value_edit()
            self.inputs_tech[lbl] = inp
            form_tech.addWidget(inp, i, 1)
            if unit:
                form_tech.addWidget(self._unit_label(unit), i, 2)

        form_tech.setColumnStretch(1, 1)
        col1_layout.addLayout(form_tech)
        col1_layout.addStretch()
        self._card_tech = card1
        self._content_grid.addWidget(card1, 0, 0)

        # --- Column 2: Hydraulics & Validation ---
        card2, col2_layout = self._card("Brine circulation pump", "waves")

        form_hyd = QGridLayout()
        form_hyd.setVerticalSpacing(8)
        form_hyd.setHorizontalSpacing(8)

        lbl_head = self._field_label("Residual head of the\nbrine circulation pump")
        form_hyd.addWidget(lbl_head, 0, 0)

        self.inputs_hyd = {}
        inp_head = self._value_edit()
        self.inputs_hyd["Restförderhöhe der Sole-Umwälzpumpe"] = inp_head
        form_hyd.addWidget(inp_head, 0, 1)
        form_hyd.addWidget(self._unit_label("kPa"), 0, 2)
        form_hyd.setColumnStretch(1, 1)
        col2_layout.addLayout(form_hyd)
        # (No pressure-loss check: the calculation has none, so no warning is shown.)
        col2_layout.addStretch()
        self._card_hyd = card2
        self._content_grid.addWidget(card2, 0, 1)

        # --- Column 3: Economics & Operations ---
        card3, col3_layout = self._card("Operating figures", "bars")

        form_econ = QGridLayout()
        form_econ.setVerticalSpacing(10)
        form_econ.setHorizontalSpacing(8)

        econ_labels = [
            ("Investitionskosten Wärmepumpe", "Heat pump investment cost", "€"),
            ("Leistungsaufnahme Verdichter", "Compressor power", "kW"),
            ("Vollbenutzungsstunden", "Full-load hours", "h/a"),
        ]

        self.inputs_econ = {}
        for i, (lbl, caption, unit) in enumerate(econ_labels):
            form_econ.addWidget(self._field_label(caption), i, 0)
            inp = self._value_edit()
            self.inputs_econ[lbl] = inp
            form_econ.addWidget(inp, i, 1)
            form_econ.addWidget(self._unit_label(unit), i, 2)

        form_econ.setColumnStretch(1, 1)
        col3_layout.addLayout(form_econ)
        col3_layout.addStretch()
        self._card_econ = card3
        self._content_grid.addWidget(card3, 0, 2)

        parent_layout.addLayout(self._content_grid, 1)

        # Compressor Type Toggles
        mode_card, mode_body = self._card("Operating mode", "list")
        mode_row = QHBoxLayout()
        mode_row.setContentsMargins(0, 0, 0, 0)
        mode_row.setSpacing(24)
        self.rad_modulating = QRadioButton()
        bind(self, self.rad_modulating, "Modulating")
        self.rad_modulating.setObjectName("hpRadio")
        self.rad_modulating.setChecked(True)
        self.rad_fixed = QRadioButton()
        bind(self, self.rad_fixed, "Fixed speed")
        self.rad_fixed.setObjectName("hpRadio")
        mode_row.addWidget(self.rad_modulating)
        mode_row.addWidget(self.rad_fixed)
        mode_row.addStretch()
        mode_body.addLayout(mode_row)
        self._card_mode = mode_card
        self._card_mode.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self._content_grid.addWidget(mode_card, 1, 0, 1, 3, Qt.AlignmentFlag.AlignTop)

    def collect_state(self) -> dict:
        """Gather field text, keyed by the German labels used to build the form."""
        return {
            "tech": {lbl: inp.text() for lbl, inp in self.inputs_tech.items()},
            "hyd": {lbl: inp.text() for lbl, inp in self.inputs_hyd.items()},
            "econ": {lbl: inp.text() for lbl, inp in self.inputs_econ.items()},
            "hp_type_name": self.cb_hp.currentText(),
            "pump_mode": ("modulating" if self.rad_modulating.isChecked() else "fixed"),
            "saved": True,
        }

    def load_state(self, data):
        """Repopulate the fields from a previously saved state dict."""
        if not data:
            return
        for lbl, val in (data.get("tech") or {}).items():
            if lbl in self.inputs_tech:
                self.inputs_tech[lbl].setText(str(val))
        for lbl, val in (data.get("hyd") or {}).items():
            if lbl in self.inputs_hyd:
                self.inputs_hyd[lbl].setText(str(val))
        for lbl, val in (data.get("econ") or {}).items():
            if lbl in self.inputs_econ:
                self.inputs_econ[lbl].setText(str(val))
        if data.get("hp_type_name"):
            self.cb_hp.setCurrentText(data["hp_type_name"])
        if data.get("pump_mode") == "fixed":
            self.rad_fixed.setChecked(True)
        else:
            self.rad_modulating.setChecked(True)

    def save_and_close(self):
        """Emit the heat-pump values and close the dialog."""
        self.data_saved.emit(self.collect_state())
        self.accept()

    def setup_footer(self, parent_layout):
        """Add the cancel and save buttons."""
        add_dialog_footer(parent_layout, self.reject, self.save_and_close)
