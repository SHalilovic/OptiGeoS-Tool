# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QPushButton,
    QLabel,
    QFrame,
    QWidget,
    QSizePolicy,
)
from PySide6.QtCore import QEvent, Qt, Signal, QTimer

# Import the dialogs
from gui.dialogs.bhe_dialog import BHEDialog
from gui.dialogs.heatpump_dialog import HeatPumpDialog
from gui.dialogs.demand_dialog import ThermalDemandDialog
from gui.dialogs.subsurface_dialog import SubsurfaceDialog
from gui.dialogs.config_dialog import ConfigDialog
from gui.core.geo import bhes_near_boundary, bhes_outside_area, has_area
from gui.dialogs.simparams_dialog import SimulationParametersDialog
from gui.widgets.status_button import StatusButton, set_style_state
from gui.widgets.controls import make_vscroll
from gui.widgets.icons import icon_pixmap
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.core.layout import available_width, clear_grid, header_mode, layout_mode
from gui.core.i18n import bind, retranslate_tree
from gui.core.groundwater import GROUNDWATER_INFO_KEYS
from gui.style import apply_style, fit_px
from gui.widgets.project_header import arrange_project_header
from gui.dialogs.optimization_settings_dialog import OptimizationSettingsDialog
from gui.dialogs.photo_dialog import PhotoDialog
from gui.core import gui_adapter, input_rules, monthly_table, photos, system_colors, system_names
from gui.widgets.controls import classify_number

#: Ink color per card state. Only green, black, and neutral greys are used.
_INK = {
    "ok": "#3E6313",
    "idle": "#3E6313",
    "warn": "#0F172A",
    "error": "#0F172A",
    "locked": "#94A3B8",
}


class ArrayCard(QWidget):
    """Dashboard tile: icon, title, description, chevron, warning line (heights made for
    the default text, at the text size of the settings: ``fit_px``; the system page is built
    again after a live text size change)."""

    def __init__(self, title, subtitle, glyph):
        super().__init__()
        self._glyph = glyph
        layout = QVBoxLayout(self)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(2)

        self.btn = QPushButton()
        self.btn.setObjectName("arrayCard")
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.btn.setMinimumHeight(fit_px(84))
        layout.addWidget(self.btn)

        row = QHBoxLayout(self.btn)
        row.setContentsMargins(16, 14, 16, 14)
        row.setSpacing(14)

        self.tile = QLabel()
        self.tile.setObjectName("cardIconTile")
        self.tile.setFixedSize(fit_px(52), fit_px(52))
        self.tile.setAlignment(Qt.AlignmentFlag.AlignCenter)

        text = QWidget()
        text.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        column = QVBoxLayout(text)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(3)
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("cardTitle")
        self.subtitle_lbl = QLabel(subtitle)
        self.subtitle_lbl.setObjectName("cardSubtitle")
        self.subtitle_lbl.setWordWrap(True)
        column.addStretch()
        column.addWidget(self.title_lbl)
        column.addWidget(self.subtitle_lbl)
        column.addStretch()

        self.chevron = QLabel()
        self.chevron.setObjectName("cardChevron")
        self.chevron.setPixmap(icon_pixmap("chevron-right", "#3E6313", 22))

        for widget in (self.tile, text, self.title_lbl, self.subtitle_lbl, self.chevron):
            widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        row.addWidget(self.tile, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(text, 1)
        row.addWidget(self.chevron, 0, Qt.AlignmentFlag.AlignVCenter)

        self.warning_lbl = QLabel("")
        self.warning_lbl.setObjectName("cardWarning")
        self.warning_lbl.setWordWrap(True)
        self.warning_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.warning_lbl.setMinimumHeight(fit_px(20))
        self.warning_lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        layout.addWidget(self.warning_lbl)

        self._apply_state("idle")

    def _apply_state(self, state):
        ink = _INK.get(state, "#3E6313")
        self.tile.setPixmap(icon_pixmap(self._glyph, ink, 28))
        self.chevron.setPixmap(
            icon_pixmap("chevron-right", "#CBD5E1" if state == "locked" else "#3E6313", 22)
        )
        for widget in (self.btn, self.tile, self.title_lbl):
            set_style_state(widget, "state", state)

    def set_status(self, state, warning_text="", warning_color=None):
        """``state`` is one of idle / ok / warn / error / locked."""
        self._apply_state(state)
        self.warning_lbl.setText(warning_text)
        self.warning_lbl.setStyleSheet(f"color: {warning_color or '#DC2626'};")
        self.warning_lbl.setVisible(bool(warning_text))


class ArrayDashboardDialog(QWidget):
    """Array configuration hub shown as a page inside the project window."""

    C_GREEN = "#A2E4B8"
    C_YELLOW = "#FFF9C4"
    C_RED = "#FFCDD2"
    C_GREY = "#E0E0E0"
    C_PURPLE = "#B39DDB"

    back_requested = Signal()

    def __init__(self, array_name="EWS Anlage 1", array_states=None, parent=None, array_index=1):
        super().__init__(parent)
        self.array_name = array_name
        self.array_index = array_index
        # Compute backend (from the ProjectWindow) — needed to run optimization.
        self._bridge = getattr(parent, "bridge", None)
        self.setObjectName("arrayPage")
        apply_style(self, "array_dashboard.qss")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.array_states = array_states if array_states is not None else {}
        self._unsaved_forms = set()

        self.config_state = self.array_states.get("config", {})
        self.demand_state = self.array_states.get("demand", {})
        self.wp_state = self.array_states.get("wp", {})
        self.ews_state = self.array_states.get("ews", {})
        self.subsurface_state = self.array_states.get("subsurface", {})
        self.simparams_state = self.array_states.get("simparams", {})

        self._responsive_mode = None
        self._layout_ready = False

        self._scroll = make_vscroll()

        content = QWidget()
        content.setObjectName("arrayContent")
        content.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._content = content
        main_layout = QVBoxLayout(content)
        main_layout.setContentsMargins(24, 20, 24, 20)
        main_layout.setSpacing(12)

        self.setup_header(main_layout)
        self.setup_title(main_layout, array_name)
        self.setup_button_grid(main_layout)

        self._scroll.setWidget(content)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._scroll)
        self._update_responsive_layout()

    def setup_header(self, parent_layout):
        """Back button only. Project metadata moved into the details popup."""
        self._header_frame = None
        self.btn_back = add_back_row(parent_layout, self.back_requested.emit)

    def setup_title(self, parent_layout, array_name):
        """Build the plant title and the project-details button."""
        heading, self._title_lbl, self._subtitle_lbl, self.btn_details = add_title_details_row(
            parent_layout,
            array_name,
            subtitle="",
            on_details=self.open_project_details,
            translucent=True,
            title_name="arrayTitle",
            subtitle_name="arraySubtitle",
        )
        bind(self, self._subtitle_lbl, "Choose a section to edit the configuration.")
        self._title_lbl.setWordWrap(False)
        # the system's colour (gui.core.system_colors) before its name
        self._color_chip = QLabel()
        self._color_chip.setObjectName("systemColorChip")
        self._color_chip.setFixedSize(16, 16)
        bind(
            self,
            self._color_chip,
            "The colour of this system (chosen on the project overview)",
            how="tooltip",
        )
        column = heading.layout()
        column.removeWidget(self._title_lbl)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(10)
        line.addWidget(self._color_chip, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(self._title_lbl, 1)
        column.insertLayout(0, line)
        self.refresh_system_colors()
        self.refresh_system_name()

    def refresh_system_name(self):
        """Show the system's name (batch P1, V-18: its own name in the project,
        :mod:`gui.core.system_names`, else "BHE system n" in the language of the program);
        outside a project window the name it was opened with."""
        if system_colors.project_of(self) is None:
            return
        name = system_names.name_for(self, self.array_index)
        self.array_name = name
        if self._title_lbl.text() != name:
            self._title_lbl.setText(name)

    def refresh_system_colors(self):
        """Show the system's colour (also after it changed in the project window)."""
        color = system_colors.color_for(self, self.array_index)
        self._color_chip.setStyleSheet(
            f"background: {color.bar}; border: 1px solid {color.line}; border-radius: 4px;"
        )

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def setup_button_grid(self, parent_layout):
        """Build the plant cards for subsurface, borehole, demand, and simulation."""
        self._btn_grid = QGridLayout()
        self._btn_grid.setSpacing(15)

        self.btn_untergrund = self._card(
            "Subsurface", "Manage geological layers and subsurface parameters.", "layers"
        )
        self.btn_untergrund.btn.clicked.connect(self.open_subsurface_dialog)
        self.btn_ews = self._card(
            "BHE", "Configure borehole heat exchangers (type, heat carrier fluid).", "borehole"
        )
        self.btn_ews.btn.clicked.connect(self.open_ews_dialog)
        # the same subtitle as the page itself (ConfigDialog)
        self.btn_config = self._card(
            "System configuration", "Define the available area and the BHE layout.", "gear"
        )
        self.btn_config.btn.clicked.connect(self.open_config_dialog)
        self.btn_last = self._card(
            "Heating / cooling demand", "Manage load profiles.", "thermometer"
        )
        self.btn_last.btn.clicked.connect(self.open_demand_dialog)
        self.btn_wp = self._card(
            "Heat pump", "Select a heat pump and configure its parameters.", "heatpump"
        )
        self.btn_wp.btn.clicked.connect(self.open_wp_dialog)
        self.btn_sim_params = self._card(
            "Simulation parameters",
            "Set the calculation parameters and limits of the simulation.",
            "sliders",
        )
        self.btn_sim_params.btn.clicked.connect(self.open_simparams_dialog)
        self.btn_bilder = self._card(
            "Image documentation", "Photos and plans for the report.", "image"
        )
        self.btn_bilder.btn.clicked.connect(self.open_photo_dialog)

        self.btn_opt = self._card(
            "Optimization parameters",
            "Set the goal, constraints and numerical settings.",
            "bars",
        )
        self.btn_opt.btn.clicked.connect(self.open_optimization_dialog)

        self.btn_sens = self._card(
            "Sensitivity analysis", "Analyse parameter influence and review the results.", "trend"
        )

        self._grid_buttons = [
            self.btn_untergrund,
            self.btn_ews,
            self.btn_config,
            self.btn_last,
            self.btn_wp,
            self.btn_sim_params,
            self.btn_bilder,
            self.btn_opt,
            self.btn_sens,
        ]
        parent_layout.addLayout(self._btn_grid, 1)

        # Apply initial colours from any already-saved data.
        self._button_kinds = {
            "subsurface": self.btn_untergrund,
            "ews": self.btn_ews,
            "config": self.btn_config,
            "demand": self.btn_last,
            "wp": self.btn_wp,
            "simparams": self.btn_sim_params,
            "bilder": self.btn_bilder,
            "optimierung": self.btn_opt,
            "sensitivitaet": self.btn_sens,
        }
        self.refresh()

    def _card(self, title, subtitle, glyph):
        card = ArrayCard(title, subtitle, glyph)
        bind(self, card.title_lbl, title)
        bind(self, card.subtitle_lbl, subtitle)
        return card

    def changeEvent(self, event):
        """Refresh translated text when the language changes."""
        if event.type() == QEvent.Type.LanguageChange:
            self.retranslateUi()
        super().changeEvent(event)

    def retranslateUi(self):
        """Update the visible labels for the current language."""
        retranslate_tree(self)
        self.refresh_system_name()  # "BHE system n" in the new language
        if hasattr(self, "btn_untergrund"):
            self.refresh()

    # ------------------------------------------------------------- responsive
    def _available_width(self):
        return available_width(self, self._scroll, margin=0)

    def _layout_mode(self, width):
        return layout_mode(width)

    def _arrange_buttons(self, mode):
        cols = 3 if mode == "desktop" else 2 if mode == "tablet" else 1
        tight = mode != "desktop"
        self._btn_grid.setSpacing(6 if tight else 15)
        clear_grid(self._btn_grid, span=6)
        for i, btn in enumerate(self._grid_buttons):
            self._btn_grid.addWidget(btn, i // cols, i % cols)
            btn.show()
            if tight:
                btn.layout().setContentsMargins(2, 2, 2, 2)
                btn.layout().setSpacing(1)
                btn.warning_lbl.setMinimumHeight(0)
                btn.setMinimumHeight(0)
                btn.btn.setMinimumHeight(fit_px(56))
            else:
                btn.layout().setContentsMargins(5, 5, 5, 5)
                btn.layout().setSpacing(2)
                btn.warning_lbl.setMinimumHeight(fit_px(20))
                btn.setMinimumHeight(fit_px(96))
                btn.btn.setMinimumHeight(fit_px(72))
        for c in range(3):
            self._btn_grid.setColumnStretch(c, 1 if c < cols else 0)
        rows = (len(self._grid_buttons) + cols - 1) // cols
        fill = mode == "desktop"
        for r in range(6):
            self._btn_grid.setRowStretch(r, 1 if fill and r < rows else 0)

    def _arrange_header(self, mode):

        header = getattr(self, "_header_frame", None)
        if header is None:
            return
        arrange_project_header(header, mode=header_mode(mode))

    def _constrain_to_viewport(self):
        vw = self._available_width()
        if vw <= 0:
            return
        self._content.setMinimumWidth(0)
        self._content.setMaximumWidth(16777215)

    def _update_responsive_layout(self):
        width = max(self.width(), self._available_width())
        mode = self._layout_mode(width)
        if mode != self._responsive_mode:
            self._responsive_mode = mode
            self._arrange_header(mode)
            self._arrange_buttons(mode)
        self._constrain_to_viewport()

    def showEvent(self, event):
        """Apply the responsive layout after the window is shown."""
        super().showEvent(event)
        if not getattr(self, "_layout_ready", False):
            self._layout_ready = True
            QTimer.singleShot(0, self._update_responsive_layout)

    def resizeEvent(self, event):
        """Apply the layout that fits the new width."""
        super().resizeEvent(event)
        if getattr(self, "_layout_ready", False):
            self._update_responsive_layout()

    def refresh(self):
        """Re-read shared array_states so returning to this page stays current."""
        self.config_state = self.array_states.get("config", {})
        self.demand_state = self.array_states.get("demand", {})
        self.wp_state = self.array_states.get("wp", {})
        self.ews_state = self.array_states.get("ews", {})
        self.subsurface_state = self.array_states.get("subsurface", {})
        self.simparams_state = self.array_states.get("simparams", {})
        opts = self.array_states.get("options") or {}
        self.btn_sim_params.btn.setEnabled(not self._optimization_only())
        self.btn_opt.btn.setEnabled(bool(opts.get("optimierung")))
        self.btn_sens.btn.setEnabled(bool(opts.get("sensitivitaet")))
        # the photos are kept in the project (gui.core.photos): only inside a project window
        self.btn_bilder.btn.setEnabled(self._project() is not None)
        self.btn_wp.btn.setEnabled(False)
        for kind, btn in self._button_kinds.items():
            self._apply_button_status(btn, kind)

    # ------------------------------------------------------------------
    # Button status: gray empty / yellow not saved / red invalid / green ok
    # ------------------------------------------------------------------
    def _form_status(self, kind, data, invalid_message):
        """Gray = never saved, yellow = closed without Save, red = invalid."""
        if kind in self._unsaved_forms:
            return (self.C_YELLOW, self.tr("form is not saved"))
        if not data:
            return (self.C_GREY, "")
        if invalid_message:
            return (self.C_RED, invalid_message)
        return (self.C_GREEN, "")

    def mark_unsaved(self, kind):
        """Turn a card yellow because its form was closed without saving."""
        self._unsaved_forms.add(kind)
        button = self._button_kinds.get(kind)
        if button is not None:
            self._apply_button_status(button, kind)

    def clear_unsaved(self, kind):
        """Drop the unsaved flag of a card (its data was saved from elsewhere)."""
        self._unsaved_forms.discard(kind)

    def mark_saved(self, kind, data):
        """Store a form on its card and clear the unsaved flag."""
        self._unsaved_forms.discard(kind)
        self.array_states[kind] = data
        button = self._button_kinds.get(kind)
        if button is not None:
            self._apply_button_status(button, kind)

    def _watch_form(self, dialog, kind):
        """Watch the form of the card ``kind``: its state now is what a close compares with
        (``GuardedForm.take_snapshot``: Back, Cancel and Esc ask while it differs), and the
        card turns yellow when the form closes without its edits saved."""
        dialog.take_snapshot()
        # the state as opened, as before (the question compares the guard's own snapshot)
        dialog._form_snapshot = dialog.collect_state()
        dialog.finished.connect(
            lambda result, dlg=dialog, key=kind: self._on_form_finished(key, result, dlg)
        )

    def _form_saved(self, kind) -> bool:
        """The card ``kind`` has a saved state (the photo list counts as saved also when it
        is empty: it is the project's)."""
        if kind == "bilder":
            return True
        key = "optimization" if kind == "optimierung" else kind
        return bool(self.array_states.get(key))

    def _on_form_finished(self, kind, result, dialog):
        """After a form page closed: nothing after Save, nor after Discard in the form's
        question, nor when nothing was changed in a form that was saved before; otherwise
        (a form that was never saved, or edits dropped without the question because the
        project closed) the card is marked "not saved"."""
        if result == int(QDialog.DialogCode.Accepted) or dialog.discarded:
            return
        if self._form_saved(kind) and not dialog.form_dirty():
            return
        self.mark_unsaved(kind)

    def _run_role(self):
        """"opt" when the system is ticked for Optimization (its run), else "sim"."""
        opts = self.array_states.get("options") or {}
        return "opt" if opts.get("optimierung") else "sim"

    def _rule_status(self, kind, data, invalid, found):
        """The card's colour and line from the input rules (batch P1,
        ``gui.core.input_rules``; the same findings as the project summary and the input
        check of a run): ``invalid`` (a message of the card's own) or the first error
        (red, "+ n more" when there are more; decision 17a: a blank grout / fluid / flow
        field too), else the first warning that is not a typical range (yellow: the
        groundwater classes), else green."""
        errors = [f for f in found if f.is_error]
        if not invalid and errors:
            invalid = str(errors[0].short())
            if len(errors) > 1:
                invalid += " " + self.tr("(+ %1 more)").replace("%1", str(len(errors) - 1))
        status = self._form_status(kind, data, invalid)
        warnings = [f for f in found if not f.is_error and f.kind != "soft"]
        if status[0] == self.C_GREEN and warnings:
            return (self.C_YELLOW, str(warnings[0].short()))
        return status

    def _limit_problem(self, role) -> str:
        """The card line of the fluid limits T_min / T_max a run of ``role`` checks (batch P2,
        ``input_rules.limit_findings``: blank in every form or not a number): the first
        error ("+ n more" when there are more), "" when both have a value."""
        errors = [f for f in input_rules.limit_findings(self.array_states, role) if f.is_error]
        if not errors:
            return ""
        text = str(errors[0].short())
        if len(errors) > 1:
            text += " " + self.tr("(+ %1 more)").replace("%1", str(len(errors) - 1))
        return text

    def _button_status(self, kind):
        opts = self.array_states.get("options") or {}
        if kind == "subsurface":
            d = self.array_states.get("subsurface") or {}

            invalid = ""
            # a layer without λ / cᵥ (none stored, none in the library) stops a run
            layers = gui_adapter.resolve_layers(d.get("layers"))
            missing = [layer for layer in layers if layer.missing]
            if d and missing:
                invalid = self.tr("Layer %1 has no λ / cᵥ").replace("%1", str(missing[0].number))
            elif d and not gui_adapter.effective_soil_properties(d.get("layers")):
                invalid = self.tr("Subsurface data is invalid")
            found = input_rules.subsurface_findings(d, states=self.array_states, soft=False)
            return self._rule_status(kind, d, invalid, found)
        if kind == "ews":
            d = self.array_states.get("ews") or {}
            invalid = ""
            if d.get("geometry_valid") is False:
                invalid = self.tr("Invalid borehole geometry")
            found = input_rules.ews_findings(
                {**self.array_states, "ews": d}, role=self._run_role(), soft=False
            )
            return self._rule_status(kind, d, invalid, found)
        if kind == "config":
            d = self.array_states.get("config") or {}

            depth_ok = classify_number(d.get("depth")) == ""
            # what the run needs (the same rules as the project summary and the set-up):
            # positions for a simulation or a length optimization, an area for a system design
            has_points = gui_adapter.configured_borehole_count({"config": d}, 0) > 0
            area_ok = has_area(d)
            length = gui_adapter.is_length_goal(self.array_states.get("optimization"))
            invalid = ""
            if d and not depth_ok:
                invalid = self.tr("Configuration is invalid")
            # no choice ticked: simulated (batch P1, decision 8)
            elif d and not has_points and (opts.get("simulation") or not opts.get("optimierung")):
                invalid = self.tr("The simulation needs borehole positions")
            elif d and opts.get("optimierung") and length and not has_points:
                invalid = self.tr("The length optimization needs borehole positions")
            elif d and opts.get("optimierung") and not length and not area_ok:
                invalid = self.tr("The system design needs an open area")
            elif d and not (has_points or area_ok):
                invalid = self.tr("Configuration is invalid")
            outside = bhes_outside_area(d) if not invalid else []
            if outside:
                names = ", ".join(outside[:5]) + (" …" if len(outside) > 5 else "")
                invalid = self.tr("BHEs outside the available area: %1").replace("%1", names)
            # the input rules (batch P1, ROB-06): overlapping BHEs, BHEs closer than d_min
            # under "do not calculate", a depth or d_min that is not a number: red
            found = input_rules.config_findings(
                {**self.array_states, "config": d}, role=self._run_role(), soft=False
            )
            overlaps = sum(len(f.pairs) for f in found if f.kind == "overlap")
            if d and not invalid and overlaps:
                invalid = self.tr("Overlapping BHEs: %1 pair(s)").replace("%1", str(overlaps))
            elif d and not invalid:
                errors = [f for f in found if f.is_error and f.kind != "close"]
                if errors:
                    invalid = str(errors[0].short())
                elif any(f.is_error for f in found if f.kind == "close"):
                    invalid = self._close_pairs_hint(found)
            status = self._form_status(kind, d, invalid)
            if status[0] == self.C_GREEN:
                hints = []
                if opts.get("optimierung") and not length:
                    # a system design starts from the start layout of the configuration
                    hints.append(self._start_layout_hint())
                # BHEs closer than the distances: a warning, never blocking
                hints += self._distance_hints(d)
                hints = [hint for hint in hints if hint]
                if hints:
                    return (self.C_YELLOW, "\n".join(hints))
            return status
        if kind == "demand":
            d = self.array_states.get("demand") or {}
            invalid = ""
            # the calculation needs a load: the monthly energies of the monthly table or an
            # imported profile, not zeros only (batch P1, ROB-08); the set-up message of the
            # run, capitalised
            text = gui_adapter.missing_profile_text(d) if d else ""
            if text:
                invalid = text[:1].upper() + text[1:]
            elif d:
                # hot-water inputs that do not fit, or a peak of the monthly table that
                # breaks a rule, block the start
                invalid = gui_adapter.dhw_problem(d) or monthly_table.peak_problem(
                    d, self._timeline_years_confirmed()
                )
            return self._form_status(kind, d, invalid)
        if kind == "wp":
            return (self.C_PURPLE, self.tr("Heat pump not available yet"))
        if kind == "simparams":
            if self._optimization_only():
                return (
                    self.C_PURPLE,
                    self.tr("Not used by the optimization – see Optimization parameters"),
                )
            d = self.array_states.get("simparams") or {}
            invalid = ""
            if d and self._timeline_years_confirmed() is None:
                invalid = self.tr("Simulation duration is not confirmed")
            elif d and self._run_role() == "sim":
                # batch P2: a T_min / T_max without a value here and in the optimization
                # parameters (or not a number) stops the simulation
                invalid = self._limit_problem("sim")
            return self._form_status(kind, d, invalid)
        if kind == "bilder":
            if self._project() is None:
                return (self.C_PURPLE, self.tr("Images are stored with a project"))
            if kind in self._unsaved_forms:
                return (self.C_YELLOW, self.tr("form is not saved"))
            stored = photos.photos_of(self._project(), self.array_index)
            return (self.C_GREEN, "") if stored else (self.C_GREY, "")
        if kind == "optimierung":
            if not opts.get("optimierung"):
                return (self.C_PURPLE, self.tr("Select Optimization in the project window"))
            # never saved: grey; saved with a blank or unreadable T_min / T_max: red (batch P2)
            d = self.array_states.get("optimization") or {}
            return self._form_status(kind, d, self._limit_problem("opt") if d else "")
        if kind == "sensitivitaet":
            if not opts.get("sensitivitaet"):
                return (self.C_PURPLE, self.tr("Select Sensitivity analysis in the project window"))
            return (
                (self.C_GREEN, "")
                if (self.array_states.get("sensitivity") or {})
                else (self.C_GREY, "")
            )
        return (self.C_GREY, "")

    def _card_state(self, color):
        """Map the status color returned by ``_button_status`` to a card state."""
        return {
            self.C_GREEN: "ok",
            self.C_YELLOW: "warn",
            self.C_RED: "error",
            self.C_PURPLE: "locked",
        }.get(color, "idle")

    def _apply_button_status(self, status_button, kind):
        color, warning = self._button_status(kind)
        note = ""
        if color == self.C_GREEN and kind == "subsurface":
            note = self._shared_note()
        elif color == self.C_GREEN and kind == "bilder":
            note = self._photo_note()
        if note:
            status_button.set_status(self._card_state(color), note, _INK["ok"])
        else:
            status_button.set_status(self._card_state(color), warning)

    def _shared_note(self):
        """Note under the subsurface card: it applies to every plant of the project."""
        project = self._project_window()
        if project is None or not hasattr(project, "subsurface_source"):
            return ""
        source = project.subsurface_source()
        if source is None:
            return self.tr("Shared by all BHE systems")
        # the name the system is shown with (batch P1, V-18)
        plant = system_names.name_for(self, source)
        return self.tr("Shared by all BHE systems (last edited in %1)").replace("%1", plant)

    def _close_pairs_hint(self, found):
        """"BHE distance not kept: n pair(s)" of the findings ``found``; "" without pairs."""
        count = sum(len(f.pairs) for f in found if f.kind == "close")
        if not count:
            return ""
        return self.tr("BHE distance not kept: %1 pair(s)").replace("%1", str(count))

    def _distance_hints(self, config):
        """The card's lines while BHEs of the saved System configuration are closer than
        the BHE distance to each other or than the property distance to the boundary (as
        the run and the project summary have them: ``gui.core.input_rules.config_findings``,
        the positions the run keeps, ``gui_adapter.plant_limits``); [] when both are kept.
        A warning: the runs are not blocked (BHEs closer than d_min under the setting "do
        not calculate" and overlapping BHEs turn the card red, :meth:`_button_status`)."""
        config = config or {}
        if not config.get("table_data"):
            return []
        limits = gui_adapter.plant_limits(self.array_states, "opt")
        found = input_rules.config_findings(
            {**self.array_states, "config": config}, role=self._run_role(), soft=False
        )
        hints = []
        close = self._close_pairs_hint([f for f in found if not f.is_error])
        if close:
            hints.append(close)
        if has_area(config):
            near = bhes_near_boundary(config, limits.get("boundary_distance"))
            if near:
                text = self.tr("Property distance not kept: %1 BHE(s)")
                hints.append(text.replace("%1", str(len(near))))
        return hints

    # ==========================================
    # IMAGE DOCUMENTATION (photos and plans, stored in the project: gui.core.photos)
    # ==========================================
    def _project(self):
        """The project dict of the project window this page is in (None outside one)."""
        return system_colors.project_of(self)

    def _photo_note(self):
        """Note under the image documentation card: how many images, what they add to the file."""
        stored = photos.photos_of(self._project(), self.array_index)
        return (
            self.tr("%1 images, %2 in the project file")
            .replace("%2", photos.size_text(photos.stored_bytes(stored)))
            .replace("%1", str(len(stored)))
        )

    def open_photo_dialog(self):
        """Open the photo and plan manager of this system."""
        project = self._project()
        if project is None:
            return
        self.photo_dialog = PhotoDialog(
            self,
            entries=photos.photos_of(project, self.array_index),
            system_name=self.array_name,
            project_bytes=photos.project_bytes(project),
        )
        self.photo_dialog.data_saved.connect(self.on_photos_saved)
        self._watch_form(self.photo_dialog, "bilder")
        self._open_form(self.photo_dialog)

    def on_photos_saved(self, entries):
        """Store the system's photos in the project (saved with the project file)."""
        project = self._project()
        if project is None:
            return
        photos.set_photos(project, self.array_index, entries)
        self._unsaved_forms.discard("bilder")
        self._apply_button_status(self.btn_bilder, "bilder")

    def setup_button_grid_1(self, parent_layout):
        """Build the earlier card grid that opens each form on click."""
        grid_frame = QFrame()
        grid = QGridLayout(grid_frame)
        grid.setSpacing(20)

        # --- Row 0 ---
        btn_untergrund = StatusButton(
            "Untergrund", self.C_YELLOW, "Heat conductivity value out of typical range", "#E65100"
        )
        grid.addWidget(btn_untergrund, 0, 0)
        btn_untergrund.btn.clicked.connect(lambda: SubsurfaceDialog(self).exec())

        btn_ews = StatusButton("EWS", self.C_RED, "Borehole diameter not defined")
        grid.addWidget(btn_ews, 0, 1)
        btn_ews.btn.clicked.connect(lambda: BHEDialog(self).exec())

        # --- NEW: Check if config state has data. If it does, color it GREEN on load! ---
        config_color = self.C_GREEN if self.config_state else self.C_GREY
        self.btn_config = StatusButton("Anlagenkonfiguration", config_color)
        grid.addWidget(self.btn_config, 0, 2)
        self.btn_config.btn.clicked.connect(self.open_config_dialog)

        # --- Row 1 ---
        # --- NEW: Check if demand state has data ---
        demand_color = self.C_GREEN if self.demand_state else self.C_GREY
        demand_warning = "" if self.demand_state else "Lastprofil?!"
        self.btn_last = StatusButton("Wärme-/ Kältebedarf", demand_color, demand_warning, "#D32F2F")
        if not self.demand_state:
            self.btn_last.warning_lbl.setText("<i><b>Lastprofil?!</b></i>")
        grid.addWidget(self.btn_last, 1, 0)
        self.btn_last.btn.clicked.connect(self.open_demand_dialog)

        # --- NEW: Check if heat pump state has data ---
        wp_color = self.C_GREEN if self.wp_state else self.C_GREY
        self.btn_wp = StatusButton("Wärmepumpe", wp_color)
        grid.addWidget(self.btn_wp, 1, 1)
        self.btn_wp.btn.clicked.connect(self.open_wp_dialog)

        btn_sim_params = StatusButton("Simulationsparameter", self.C_GREEN)
        grid.addWidget(btn_sim_params, 1, 2)

        # --- Row 2 ---
        btn_bilder = StatusButton("Bilddokumentation", self.C_GREEN)
        grid.addWidget(btn_bilder, 2, 0)
        btn_opt = StatusButton("Optimierung", self.C_PURPLE)
        grid.addWidget(btn_opt, 2, 1)
        btn_sens = StatusButton("Sensitivitätsanalyse", self.C_PURPLE)
        grid.addWidget(btn_sens, 2, 2)

        parent_layout.addWidget(grid_frame)
        parent_layout.addStretch()

    def open_config_dialog(self):
        # Pass the stored dictionary to the dialog so it can populate itself
        """Open the plant configuration form (with the groundwater of the subsurface, the
        min. distance of the optimization parameters and the other plants' fixed BHEs for
        the start layout of the optimization).  The Darcy velocity (batch P1: and k_f and
        i, ``GROUNDWATER_INFO_KEYS``) goes with the groundwater:
        a velocity changed there clears it (``ConfigDialog.groundwater_changes``).  Batch P1
        (ROB-06): ``limits["overlap"]`` is the borehole diameter [m] of the BHE window
        (``input_rules.borehole_diameter_m``): the layout editor places no BHE closer than
        it to another one."""
        sub = self.array_states.get("subsurface") or {}
        # the information keys too (Darcy q, k_f, i: a velocity changed there clears them)
        keys = ("gw_enabled", "adv_direction_deg", "adv_velocity") + GROUNDWATER_INFO_KEYS
        groundwater = {k: sub.get(k) for k in keys} if sub else None
        limits = gui_adapter.plant_limits(self.array_states, "opt")
        opts = self.array_states.get("options") or {}
        self.config_dialog = ConfigDialog(
            self,
            initial_data=self.config_state,
            groundwater=groundwater,
            limits={
                "d_min": limits["d_min"],
                "source": limits["source"]["d_min"],
                "overlap": input_rules.borehole_diameter_m(self.array_states),
            },
            neighbours=self._start_layout_neighbours(),
            start_needed=bool(opts.get("optimierung"))
            and not gui_adapter.is_length_goal(self.array_states.get("optimization")),
            saved_count=(self.array_states.get("optimization") or {}).get("n_boreholes"),
            map_context=self._map_context(),
        )

        # Listen for the specific "data_saved" signal when it closes
        self.config_dialog.data_saved.connect(self.on_config_data_saved)
        self._watch_form(self.config_dialog, "config")
        self._open_form(self.config_dialog)

    def _map_context(self):
        """The project location and the other BHE systems for the map of the System
        configuration (``ProjectWindow.map_context`` without this system); None outside a
        project window."""
        project = self._project_window()
        if project is None or not hasattr(project, "map_context"):
            return None
        return project.map_context(exclude=self.array_index)

    def _start_layout_neighbours(self):
        """The fixed BHEs of the other active plants (``[{"lat", "lon", "d_min"}]``) a start
        layout of this plant keeps off (``ProjectWindow.start_layout_neighbours``)."""
        project = self._project_window()
        if project is None or not hasattr(project, "start_layout_neighbours"):
            return []
        return project.start_layout_neighbours(self.array_index)

    def _start_layout_hint(self):
        """The card's hint while the system design's start layout is missing or outdated
        ("" when it is fresh, or every BHE is a pilot borehole)."""
        rows = (self.array_states.get("config") or {}).get("table_data") or []
        if rows and all(gui_adapter.is_pilot_row(row) for row in rows):
            return ""
        try:
            status = gui_adapter.start_layout_status(
                self.array_states,
                d_min=gui_adapter.plant_limits(self.array_states, "opt")["d_min"],
                neighbours=self._start_layout_neighbours(),
            )
        except Exception:  # judged again by the project summary and the run
            return ""
        state = (status or {}).get("state")
        if state == "missing":
            return self.tr("Initial layout for optimization is missing")
        if state == "outdated":
            return self.tr("Initial layout is outdated: compute it again")
        return ""

    def on_config_data_saved(self, data):
        """Store the plant configuration and refresh its card.  A min. distance changed
        there (start layout) goes to the optimization parameters; a groundwater switch, flow
        direction or velocity changed there (sensor locations, start layout) goes to the
        subsurface of every plant; the subsurface card keeps its unsaved mark."""
        self.config_state = data
        limits = self.config_dialog.limit_changes()
        if limits:
            boundary = dict(
                self.array_states.get("boundary")
                or {"d_min": "", "T_min": "", "T_max": "", "dt_max": ""}
            )
            boundary.update(limits)
            self.array_states["boundary"] = boundary
            self._apply_button_status(self.btn_opt, "optimierung")
        self.mark_saved("config", data)
        changes = self.config_dialog.groundwater_changes()
        if not changes:
            return
        if self._shares_subsurface():
            self._project_window().share_groundwater(changes, self.array_index)
        else:
            self.array_states["subsurface"] = {**self.subsurface_state, **changes}
            self.refresh()

    # ==========================================
    # DEMAND DIALOG (Wärme-/ Kältebedarf)
    # ==========================================
    def open_demand_dialog(self):
        """Open the heating and cooling demand form."""
        self.demand_dialog = ThermalDemandDialog(self, initial_data=self.demand_state)
        self.demand_dialog.data_saved.connect(self.on_demand_data_saved)
        self._watch_form(self.demand_dialog, "demand")
        self._open_form(self.demand_dialog)

    def on_demand_data_saved(self, data):
        """Store the demand form and refresh its card."""
        self.demand_state = data
        self.mark_saved("demand", data)

    # ==========================================
    # HEAT PUMP DIALOG (Wärmepumpe)
    # ==========================================
    def open_wp_dialog(self):
        """Open the heat-pump form."""
        self.wp_dialog = HeatPumpDialog(self, initial_data=self.wp_state)
        self.wp_dialog.data_saved.connect(self.on_wp_data_saved)
        self._watch_form(self.wp_dialog, "wp")
        self._open_form(self.wp_dialog)

    def on_wp_data_saved(self, data):
        """Store the heat-pump form."""
        self.wp_state = data
        self.array_states["wp"] = data  # <--- Saves back to the parent dictionary!
        self._unsaved_forms.discard("wp")
        self._apply_button_status(self.btn_wp, "wp")

    # ==========================================
    # EWS / BHE DIALOG (Erdwärmesonde)
    # ==========================================
    def open_ews_dialog(self):
        """Open the borehole heat-exchanger form."""
        self.ews_dialog = BHEDialog(self, initial_data=self.ews_state)
        self.ews_dialog.data_saved.connect(self.on_ews_data_saved)
        self._watch_form(self.ews_dialog, "ews")
        self._open_form(self.ews_dialog)

    def on_ews_data_saved(self, data):
        """Store the borehole form and refresh its card."""
        self.ews_state = data
        self.mark_saved("ews", data)

    # ==========================================
    # SUBSURFACE DIALOG (Untergrund)
    # ==========================================
    def _shares_subsurface(self):
        project = self._project_window()
        return project is not None and hasattr(project, "share_subsurface")

    def open_subsurface_dialog(self):
        """Open the subsurface form (its values apply to all plants of the project)."""
        project = self._project_window()
        joint_depth = None
        if project is not None and hasattr(project, "joint_soil_depth"):
            joint_depth = project.joint_soil_depth(self.array_index)
        self.subsurface_dialog = SubsurfaceDialog(
            self,
            initial_data=self.subsurface_state,
            shared=self._shares_subsurface(),
            joint_depth=joint_depth,
        )
        self.subsurface_dialog.data_saved.connect(self.on_subsurface_data_saved)
        self._watch_form(self.subsurface_dialog, "subsurface")
        self._open_form(self.subsurface_dialog)

    def on_subsurface_data_saved(self, data):
        """Store the subsurface for every plant (own reference depth) and refresh the cards."""
        self.subsurface_state = data
        if self._shares_subsurface():
            self._project_window().share_subsurface(data, self.array_index)
        else:
            self.mark_saved("subsurface", data)

    # ==========================================
    # SIMULATION PARAMETERS DIALOG
    # ==========================================
    def _timeline_years_confirmed(self):
        """End minus start from the project timeline, or None when it is doubtful."""
        project = self._project_window()
        if project is None or not hasattr(project, "plant_years"):
            return None
        return project.plant_years(self.array_index)

    def _duration_to_timeline(self, dialog, data):
        """A duration the user changed in a form becomes the plant's timeline (and so
        the duration of the other form); an unchanged one follows the timeline."""
        project = self._project_window()
        if project is None or not hasattr(project, "set_plant_years"):
            return
        try:
            years = int(float(data.get("years")))
        except (TypeError, ValueError):
            return
        if years >= 1 and years != getattr(dialog, "duration_shown", None):
            project.set_plant_years(self.array_index, years)
        else:
            project._sync_settings_years(self.array_index)
        button = self._button_kinds.get("simparams")
        if button is not None:
            self._apply_button_status(button, "simparams")

    def _project_window(self):
        widget = self
        while widget is not None:
            if hasattr(widget, "_array_years"):
                return widget
            widget = widget.parent()
        return None

    def _open_form(self, dialog):
        """Show a form of this plant as a page of the project window; its Back / Save
        returns to this dashboard (``ProjectWindow.open_page``)."""
        self._project_window().open_page(dialog)

    def _time_step_to_forms(self, data):
        """The time step saved in one form is the plant's step: the other form follows."""
        dt = (data or {}).get("dt")
        if dt:
            gui_adapter.set_time_step(self.array_states, dt)

    def _optimization_only(self):
        """The plant is optimized, not simulated: the simulation parameters are not used
        (the Optimization settings hold the final layout's map).  An older plant with
        both ticks keeps them (the run asks which one)."""
        opts = self.array_states.get("options") or {}
        return bool(opts.get("optimierung")) and not opts.get("simulation")

    def open_simparams_dialog(self):
        """Open the simulation-parameter form (not for an optimization-only plant)."""
        if self._optimization_only():
            return
        self.simparams_dialog = SimulationParametersDialog(
            self,
            initial_data=self.simparams_state,
            timeline_years=self._timeline_years_confirmed(),
            time_step=gui_adapter.time_step_setting(self.array_states),
            limit_context=gui_adapter.simulation_limit_context(self.array_states),
            fluid_limits=self.array_states.get(gui_adapter.FLUID_LIMITS_KEY),
        )
        self.simparams_dialog.data_saved.connect(self.on_simparams_data_saved)
        self._watch_form(self.simparams_dialog, "simparams")
        self._open_form(self.simparams_dialog)

    def on_simparams_data_saved(self, data):
        """Store the simulation parameters and refresh their card; where the fluid limits
        apply goes to the system's one entry (batch P1)."""
        self.simparams_state = data
        self.mark_saved("simparams", data)
        self._store_fluid_limits(self.simparams_dialog)
        self._time_step_to_forms(data)
        self._duration_to_timeline(self.simparams_dialog, data)

    def _store_fluid_limits(self, dialog):
        """Write the fluid-limit entry of ``dialog`` (the simulation or the optimization
        parameters; ``fluid_limit_changes``) to ``array_states["fluid_limits"]``
        (``gui_adapter.FLUID_LIMITS_KEY``), as the System configuration's ``limit_changes``
        go to ``array_states["boundary"]``: both forms show and edit this one entry, so they
        never disagree (batch P1: OW-01, V-03, V-06a).  Nothing is written while the entry is
        the default of a system without it (sparse keys, the inputs key stays the same)."""
        changes = getattr(dialog, "fluid_limit_changes", None)
        entry = changes() if callable(changes) else None
        if entry is not None:
            self.array_states[gui_adapter.FLUID_LIMITS_KEY] = dict(entry)

    # ==========================================
    # OPTIMIERUNG (only enabled if the option was selected in the project window)
    # ==========================================
    def open_optimization_dialog(self):
        # 'Bearbeiten' provides optimization *parameters* only; the run happens
        # later via 'Berechnung' in the project window.

        """Open the optimization settings form."""
        self._opt_dialog = OptimizationSettingsDialog(
            self.array_index,
            self.array_states,
            self.array_name,
            self,
            timeline_years=self._timeline_years_confirmed(),
            time_step=gui_adapter.time_step_setting(self.array_states),
            neighbours=self._start_layout_neighbours(),
        )
        self._opt_dialog.data_saved.connect(self.on_optimization_data_saved)
        self._watch_form(self._opt_dialog, "optimierung")
        self._open_form(self._opt_dialog)

    def on_optimization_data_saved(self, data):
        """Store the optimization settings and refresh that card (the form saved its
        constraints to ``array_states["boundary"]``; where the fluid limits apply goes to the
        system's one entry, batch P1)."""
        self.array_states["optimization"] = data
        project = self._project_window()
        if project is not None and hasattr(project, "share_hull"):
            # the hull switch and limit are one setting for all BHE systems (batch P4)
            project.share_hull(data, self.array_index)
        self._store_fluid_limits(self._opt_dialog)
        self._unsaved_forms.discard("optimierung")
        self._time_step_to_forms(data)
        self._duration_to_timeline(self._opt_dialog, data)
        self._apply_button_status(self.btn_opt, "optimierung")
        # the goal decides whether the configuration needs positions or an area
        config_button = self._button_kinds.get("config")
        if config_button is not None:
            self._apply_button_status(config_button, "config")
