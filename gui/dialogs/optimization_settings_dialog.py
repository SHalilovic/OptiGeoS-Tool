# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Optimierungsparameter (configuration only).

Opened from the array's 'Bearbeiten' dashboard ("Optimization parameters"), in
the look of the simulation parameters (``param_form.qss``).  Here the user
*provides the optimization parameters*: the goal, the constraints (min. and max.
depth, the fluid temperature limits at the borehole outlet, the soil limit at the
property boundary and the depth it is read at; the min. distance between boreholes
(d_min) and to the property boundary are entered in the plant configuration only and
are not shown here), the numerical settings (duration, iterations, time step,
computation model) and the ground temperature map of the final layout.  Nothing is
run here — the actual optimization is performed later from the project window's
'Berechnung' button, using these saved settings (persisted to
``array_states['optimization']``).  The
time step is the plant's one step, the same as in the simulation parameters
(``"dt"`` [s]).  ``"l_min"`` / ``"l_max"`` [m] bound the optimized length
(0 < min < max, checked on Save).  ``"stop_length"`` / ``"stop_position"`` [m]
are the convergence thresholds, written only when entered (missing: the default
of ``gui_adapter.stop_thresholds``; 0 switches the early stop off; checked >= 0
on Save).  The map of the final layout's simulation:
``"compute_soil_field"``, ``"plot_coarsity"`` and ``"plot_pad"`` [m] (shown from
the simulation parameters until saved here).  A saved goal that is not offered
(the earlier "Sondentyp") opens as the system design.  The goals without a
calculation yet (Max. coverage, Cost: ``gui_adapter.UNAVAILABLE_GOALS``) are greyed;
a plant saved with one shows it, and its run does not start (project summary,
``gui_adapter``).  The cost fields stay for review.

The limits (fluid T_min / T_max, ΔT_max at the property boundary) are saved on Save
to ``array_states['boundary']``, as typed (the keys of the former Boundary conditions
window); a blank ΔT_max uses the template; a blank T_min / T_max is red with the template
value as a hint and refuses Save (batch P2, decision 17a extended:
``input_rules.limit_empty_message``).  ``d_min`` there is kept as it is (the plant
configuration sets it, as the distance to the property boundary in its own state, which
this window does not touch).  A ``"fluid_type"`` of an earlier version is not read and is
dropped on Save.  The soil limit at the property boundary can be switched off
(``"soil_limit": False`` in the optimization settings, written only when off), and so
can the rounding of the final length up to whole metres (``"round_lengths": False``,
written only when off; batch 11).

The four cards reflow into 1, 2 or 3 columns by the width of the window
(``card_columns``); the explanations are (i) notes next to the captions and the card
titles, while the notes on the current state (start positions, a saved goal that cannot
run, the legacy and the fixed soil depth, the simulation's use of ΔT_max) stay visible
(batch T2).  The four check boxes and the soil-limit caption wrap their text
(``wrap_check_row``), the Project details button moves below the page title on a narrow
form (``simparams_dialog.follow_title_width``), and Back, Cancel and Esc ask before unsaved
changes of the settings or the constraints are lost
(:class:`~gui.widgets.leave_guard.GuardedForm`, :meth:`OptimizationSettingsDialog.form_state`;
batch T3).

Batch P1 (OW-01, V-03): the Constraints card also holds "Limits apply to"
(``simparams_dialog.FluidLimitsBlock``): the system's one entry
``array_states["fluid_limits"]``, which the simulation parameters edit as well.  The system
page saves it after Save (:meth:`OptimizationSettingsDialog.fluid_limit_changes`); the
captions of T_min / T_max name the chosen point.
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QFrame,
    QCheckBox,
    QSpinBox,
    QRadioButton,
    QButtonGroup,
)
from PySide6.QtCore import Signal

from gui.core import gui_adapter, input_rules, plausibility
from gui.widgets.model_select import (
    model_combo,
    model_tip,
    restrict_soil_depth,
    retranslate_soil_depth,
    soil_depth_combo,
)
from gui.core.i18n import bind
from gui.dialogs.simparams_dialog import (
    DT_LIMIT_MAX,
    T_LIMIT_RANGE,
    FluidLimitsBlock,
    _limit_number,
    follow_title_width,
)
from gui.style import apply_style
from gui.widgets.controls import classify_number, field_note, mark_input
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.form_card import make_field_label, make_form_card
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.leave_guard import GuardedForm
from gui.widgets import time_step_select
from gui.widgets.responsive_columns import ResponsiveColumns, elide_combo
from gui.widgets.wrap_check import wrap_check_row
from gui.core import ui_utils

# (label, backend-supported?): the unsupported ones are gui_adapter.UNAVAILABLE_GOALS
GOALS = [
    ("Länge (nur Tiefe)", True),
    ("Systemdesign (Lage + Tiefe)", True),
    ("max. Deckungsgrad", "max. Deckungsgrad" not in gui_adapter.UNAVAILABLE_GOALS),
    ("Kosten", "Kosten" not in gui_adapter.UNAVAILABLE_GOALS),
]
COST_FIELDS = [
    ("Bohrung", "€/m"),
    ("Erdwärmesonde", "€/m"),
    ("Wärmeträgerflüssigkeit", "€/m³"),
    ("Anbindeleitung", "€/m"),
    ("Rohrleitungsbau", "€/m"),
    ("Verteilerschacht", "€/Stk"),
    ("Hausanschluss", "€/Stk"),
]


class OptimizationSettingsDialog(GuardedForm, QDialog):
    data_saved = Signal(dict)

    def __init__(
        self,
        array_index,
        array_states,
        array_name,
        parent=None,
        timeline_years=None,
        time_step=None,
        neighbours=None,
    ):
        super().__init__(parent)
        # the plant dashboard that opened the form (parent() changes when the form is
        # shown as a page of the project window)
        self._host = parent
        # the other plants' fixed BHEs a start layout keeps off (the dashboard's
        # ``_start_layout_neighbours``), for the start layout's status
        self._neighbours = list(neighbours) if neighbours is not None else None
        # the plant's one time step (gui_adapter.time_step_setting), shared with the
        # simulation parameters; None: read from the plant's forms
        self._time_step_in = time_step
        # the duration is the plant's timeline (None when it is not valid);
        # ``duration_shown`` is what the form opened with, a changed value goes
        # back to the timeline
        self._timeline_in = timeline_years
        self.array_index = array_index
        self.array_states = array_states or {}
        self.array_name = array_name
        self._saved = self.array_states.get("optimization", {}) or {}

        self.setObjectName("optSettingsDialog")
        self.resize(560, 720)
        apply_style(self, "param_form.qss", "optimization.qss")

        main = QVBoxLayout(self)
        main.setContentsMargins(24, 20, 24, 20)
        main.setSpacing(14)

        self._setup_header(main)
        # the cards in 1, 2 or 3 columns by the width of the window, in reading order
        # (batch T2)
        self.card_columns = ResponsiveColumns(min_column_width=420, spacing=14)
        self.card_columns.add_item(self._goal_card(), "goal")
        self.card_columns.add_item(self._constraints_card(), "constraints")
        self.card_columns.add_item(self._numeric_card(), "numeric")
        self.card_columns.add_item(self._map_card(), "map")
        self.card_columns.set_plans(
            {
                2: [["goal", "constraints"], ["numeric", "map"]],
                3: [["goal"], ["constraints"], ["numeric", "map"]],
            }
        )
        main.addWidget(self.card_columns)
        # the depth of the soil constraint (Constraints) follows the model (Numerical
        # settings), so it is wired once both are built
        self.cmb_model.currentIndexChanged.connect(self._sync_soil_depth)
        self.cmb_soil_depth.currentIndexChanged.connect(self._sync_soil_depth)
        self._sync_soil_depth()
        # the note on the positions the run starts from follows the goal
        self.grp_goal.idToggled.connect(self._sync_start_note)
        self.grp_goal.idToggled.connect(self._sync_goal_note)

        main.addStretch()
        self._setup_footer(main)

        ui_utils.setup_dialog(self, scrollable=True, min_w=520, min_h=460)
        # the Project details button below the title on a narrow form (simparams_dialog)
        self._details_placer = follow_title_width(
            self, self._title_row, self._heading, self.btn_details
        )
        self.retranslateUi()

    # --- the fields, as in the simulation parameters ---
    def _card(self, heading, tip=None):
        return make_form_card(
            self, heading, tip=tip, margins=(18, 16, 18, 16), body_spacing=10
        )

    def _field_label(self, text):
        return make_field_label(self, text)

    def _hint(self, body, text):
        """A wrapped note below the fields (a note on the current state; explanations are
        (i) notes)."""
        label = QLabel()
        bind(self, label, text)
        label.setObjectName("sectionHint")
        label.setWordWrap(True)
        body.addWidget(label)
        return label

    def _unit_line(self, body, unit, text=""):
        """The input over the full width with its unit on the right, its note below.

        ``(edit, unit_label)``.
        """
        line = QHBoxLayout()
        line.setSpacing(8)
        edit = QLineEdit(text)
        edit.setObjectName("formInput")
        edit.setMinimumHeight(36)
        line.addWidget(edit, 1)
        unit_label = QLabel(unit)
        unit_label.setObjectName("unitLabel")
        line.addWidget(unit_label)
        body.addLayout(line)
        body.addWidget(field_note(edit))
        return edit, unit_label

    def _unit_field(self, body, label, unit, text="", tip=None, caption=None):
        """A captioned field: the caption above :meth:`_unit_line`; ``tip``: the info icon
        (:class:`InfoTip`) next to the caption; ``caption``: a caption label of the caller's
        instead of one for ``label``.

        ``(caption, edit, unit_label)``.
        """
        if caption is None:
            caption = self._field_label(label)
        body.addWidget(caption if tip is None else with_info(caption, tip))
        return (caption, *self._unit_line(body, unit, text))

    @staticmethod
    def _spin(low, high):
        spin = QSpinBox()
        spin.setObjectName("formSpin")
        spin.setMinimumHeight(36)
        spin.setRange(low, high)
        return spin

    # --- goal ---
    def _goal_card(self):
        """The goal radios, the selected goal's options below them."""
        card, body = self._card("Optimization goal")
        self.grp_goal = QButtonGroup(self)
        saved_goal = self._saved.get("goal", GOALS[1][0])
        # Backward-compat: the old single "Reservoir" goal -> Systemdesign.
        if saved_goal == "Reservoir (Lage, Tiefe)":
            saved_goal = "Systemdesign (Lage + Tiefe)"
        goal_labels = [g[0] for g in GOALS]
        default_idx = 1  # Systemdesign, also for a goal no longer offered ("Sondentyp")
        for i, (label, supported) in enumerate(GOALS):
            rb = QRadioButton(self._goal_caption(label, supported))
            rb.setObjectName("hpRadio")
            rb.setChecked(
                label == saved_goal or (saved_goal not in goal_labels and i == default_idx)
            )
            # a goal without a calculation is greyed (a saved one stays shown, checked)
            rb.setEnabled(bool(supported))
            self.grp_goal.addButton(rb, i)
            body.addWidget(rb)
        # a saved goal that cannot run yet: said here, the run does not start
        self._goal_note = QLabel()
        self._goal_note.setObjectName("fieldNote")
        self._goal_note.setProperty("state", "error")
        self._goal_note.setWordWrap(True)
        body.addWidget(self._goal_note)
        # the cost fields stay for review while the goal is not available
        self.chk_show_cost = QCheckBox()
        bind(self, self.chk_show_cost, "Show the cost fields (for review, not used yet)")
        self.chk_show_cost.setObjectName("formCheck")
        # the row hides with the box (_show_goal_page)
        body.addWidget(wrap_check_row(self.chk_show_cost))
        pages = {
            "Länge (nur Tiefe)": self._page_laenge,
            "Systemdesign (Lage + Tiefe)": self._page_systemdesign,
            "max. Deckungsgrad": self._page_deckungsgrad,
            "Kosten": self._page_kosten,
        }
        # one options page per goal (GOALS order); only the selected one is shown
        self._goal_pages = [pages[label]() for label, _supported in GOALS]
        for page in self._goal_pages:
            body.addWidget(page)
        # where the run's boreholes come from (warnings only: positions or start layout missing)
        self._start_note = QLabel()
        self._start_note.setObjectName("nbNoteWarn")
        self._start_note.setWordWrap(True)
        self._start_note.hide()
        body.addWidget(self._start_note)
        self._show_goal_page()
        self.grp_goal.idToggled.connect(self._show_goal_page)
        self.chk_show_cost.toggled.connect(self._show_goal_page)
        self._sync_goal_note()
        return card

    def _show_goal_page(self, *_):
        """Show the selected goal's options only (the cost fields also while "Show the cost
        fields" is ticked).  A hidden page takes no space, so the card follows the page
        while the window keeps its size."""
        idx = self.grp_goal.checkedId()
        cost = [label for label, _s in GOALS].index("Kosten")
        for i, page in enumerate(self._goal_pages):
            page.setVisible(i == idx or (i == cost and self.chk_show_cost.isChecked()))
        self.chk_show_cost.setVisible(idx != cost)

    def _sync_goal_note(self, *_):
        """A goal without a calculation is checked (a saved one): the run does not start."""
        idx = self.grp_goal.checkedId()
        label, supported = GOALS[idx] if 0 <= idx < len(GOALS) else ("", True)
        if supported:
            self._goal_note.hide()
            return
        self._goal_note.setText(
            self.tr(
                "“%1” is not available yet: the optimization does not start with this goal. "
                "Choose another goal."
            ).replace("%1", self._goal_caption(label, True))
        )
        self._goal_note.show()

    # --- constraints (min. / max. depth, array_states["boundary"], soil depth) ---
    def _constraints_card(self):
        """The bounds of the optimized length and the limits the optimization keeps; a
        blank ΔT_max uses the template, a blank T_min / T_max is red (batch P2)."""
        # d_min and the distance to the property boundary are not shown here: they are
        # entered in the System configuration (Borehole field) only; the run reads them there
        card, body = self._card(
            "Constraints",
            tip=lambda: self.tr("The optimization keeps these limits. T_min and T_max are needed: an empty field is marked and stops the calculation; a blank ΔT_max uses the default. Blank limits in the simulation parameters use these values."),
        )
        self.tip_constraints = card.info_tip
        # Min. and max. depth: the bounds of the optimized length (every goal)
        self.tip_lmin = InfoTip(
            lambda: self.tr("The optimized length never falls below this depth (every optimization goal).")
        )
        self.inp_lmin = self._depth_field(body, "Min. depth", "l_min", "L_min", 50.0, self.tip_lmin)
        self.tip_lmax = InfoTip(
            lambda: self.tr("The optimized length never exceeds this depth (every optimization goal).")
        )
        self.inp_lmax = self._depth_field(body, "Max. depth", "l_max", "L_max", 150.0, self.tip_lmax)
        self._clear_depth_marks()
        # the final length rounded up to whole metres (on unless saved off)
        self.chk_round_lengths = QCheckBox()
        bind(self, self.chk_round_lengths, "Round the optimized length up to whole metres")
        self.chk_round_lengths.setObjectName("formCheck")
        self.chk_round_lengths.setChecked(gui_adapter.round_lengths_on(self._saved))
        self.tip_round = InfoTip(
            lambda: self.tr("Before the simulation of the final layout and the report (never above the maximum depth). The results say by how much the length was rounded.")
        )
        body.addWidget(wrap_check_row(self.chk_round_lengths, tip=self.tip_round))

        # the template (gui_adapter.plant_limits without inputs): what a blank ΔT_max uses;
        # a blank T_min / T_max is red with the template value as a hint (batch P2)
        self._limit_defaults = gui_adapter.plant_limits({}, "opt")
        # where T_min / T_max apply (batch P1): the system's one entry, shared with the
        # simulation parameters; the captions and notes below follow it
        self.fluid_block = FluidLimitsBlock(
            self, self.array_states.get(gui_adapter.FLUID_LIMITS_KEY)
        )
        self.fluid_block.add_reference_row(body)
        self.tip_tmin = InfoTip(self._tmin_note)
        self.lbl_tmin = self._reference_caption()
        self.inp_tmin = self._limit_row(body, "", "°C", self.tip_tmin, caption=self.lbl_tmin)[1]
        self.tip_tmax = InfoTip(self._tmax_note)
        self.lbl_tmax = self._reference_caption()
        self.inp_tmax = self._limit_row(body, "", "°C", self.tip_tmax, caption=self.lbl_tmax)[1]
        self.fluid_block.reference_changed.connect(self._sync_reference)
        self._sync_reference()
        self.chk_soil_limit = QCheckBox()
        bind(
            self,
            self.chk_soil_limit,
            "Limit the soil temperature change at the property boundary",
        )
        self.chk_soil_limit.setObjectName("formCheck")
        self.chk_soil_limit.setChecked(self._saved.get("soil_limit", True) is not False)
        body.addWidget(wrap_check_row(self.chk_soil_limit))
        self.tip_dtmax = InfoTip(
            lambda: self.tr("The largest change of the soil temperature, warming or cooling, allowed at the sensor locations on the property boundary (System configuration), read at the depth chosen below: the soil may change by at most this value in either direction (±). Blank: the default.")
        )
        self._dtmax_row = self._limit_row(
            body, "Max. temperature change at the property boundary", "K", self.tip_dtmax
        )
        self.inp_dtmax = self._dtmax_row[1]
        self._dtmax_row[0].setWordWrap(True)  # the long caption wraps in a narrow column
        # a BHE system that is also simulated (both modes ticked): its simulation falls back
        # to this ΔT_max while its own field is blank, also with the soil limit off here (a
        # note on the state, shown only then)
        self._dtmax_sim_note = self._hint(body, "The simulation of this BHE system uses this value when its own field is blank; this optimization does not use it while the soil limit is off.")
        # the convex hull of all areas in a joint calculation (batch P4): one setting for
        # all BHE systems (saving it here writes it into every system's parameters)
        self.chk_hull = QCheckBox()
        bind(self, self.chk_hull, "Also limit it on the convex hull of all BHE systems")
        self.chk_hull.setObjectName("formCheck")
        self.chk_hull.setChecked(self._saved.get("hull_limit", True) is not False)
        self.tip_hull = InfoTip(
            lambda: self.tr("When several BHE systems are calculated together, the total soil temperature change of all of them is also limited at points along the convex hull of all their areas. The setting is the same for all BHE systems. Blank limit: the smallest max. temperature change of the optimized BHE systems.")
        )
        body.addWidget(wrap_check_row(self.chk_hull, tip=self.tip_hull))
        self._hull_row = self._limit_row(
            body, "Max. temperature change on the hull", "K", self.tip_hull
        )
        self.inp_hull_dt = self._hull_row[1]
        self._hull_row[0].setWordWrap(True)
        saved_hull = self._saved.get("hull_dt_max")
        self.inp_hull_dt.setText("" if saved_hull is None else str(saved_hull).strip())
        self.inp_hull_dt.setPlaceholderText(self.tr("smallest ΔT_max"))
        self.inp_hull_dt.textChanged.connect(self._mark_limits)
        self.chk_hull.toggled.connect(self._sync_soil_limit)
        self._soil_depth_part(body)

        # the fields as saved (a blank one stays blank, a value is never rewritten)
        boundary = self.array_states.get("boundary") or {}
        for edit, key in (
            (self.inp_tmin, "T_min"),
            (self.inp_tmax, "T_max"),
            (self.inp_dtmax, "dt_max"),
        ):
            raw = boundary.get(key)
            edit.setText("" if raw is None else str(raw).strip())
        self._set_limit_placeholders()
        self._sync_soil_limit()
        self._mark_limits()
        self.chk_soil_limit.toggled.connect(self._on_soil_limit_toggled)
        return card

    def _depth_field(self, body, label, key, con_key, default, tip=None):
        """A depth field: the saved value, else the template's; ``tip``: the (i) of its
        caption."""
        # the saved value as the run reads it (50.0 shows as 50; .12g keeps the digits a
        # re-save would store), else the template's
        saved = self._parse_num(self._saved.get(key))
        text = (
            f"{saved:.12g}"
            if saved is not None
            else f"{self._constraint_num(con_key, default):g}"
        )
        edit = self._unit_field(body, label, "m", text, tip)[1]
        edit.textChanged.connect(self._clear_depth_marks)
        return edit

    def _clear_depth_marks(self, *_):
        """Clear the marks of the depth fields; a depth outside its typical range stays
        yellow with a note (:mod:`gui.core.plausibility`, never blocking)."""
        for edit in (self.inp_lmin, self.inp_lmax):
            plausibility.mark_field(edit, "borehole_depth")

    def _check_depths(self) -> bool:
        """Both depths are numbers above 0, the minimum below the maximum (marks the
        fields otherwise)."""
        numbers = []
        for edit in (self.inp_lmin, self.inp_lmax):
            level = classify_number(edit.text())
            if level:
                message = (
                    self.tr("Value is missing")
                    if level == "empty"
                    else self.tr("Value must be greater than 0")
                )
                mark_input(edit, level, message)
            numbers.append(None if level else self._parse_num(edit.text()))
        if None in numbers:
            return False
        l_min, l_max = numbers
        if l_min >= l_max:
            mark_input(
                self.inp_lmin,
                "invalid",
                self.tr("Must be smaller than the max. depth (%1 m)").replace("%1", f"{l_max:g}"),
            )
            return False
        return True

    def _limit_row(self, body, label, unit, tip=None, caption=None):
        """A limit field: a blank ΔT_max uses the default (the placeholder shows it), a blank
        T_min / T_max is red and blocks Save (batch P2, :meth:`_mark_limits`);
        ``tip``: the info icon next to the caption; ``caption``: a caption label of the
        caller's instead of one for ``label``.

        ``(caption, edit, unit_label)``.
        """
        row = self._unit_field(body, label, unit, tip=tip, caption=caption)
        row[1].textChanged.connect(self._mark_limits)
        return row

    # --- where the fluid limits apply (batch P1) ---
    @staticmethod
    def _reference_caption():
        """A caption of T_min / T_max: its text names the point the limits apply to
        (:meth:`_sync_reference`), so it is not bound to one source text; it wraps (the
        names are long)."""
        caption = QLabel()
        caption.setObjectName("fieldLabel")
        caption.setWordWrap(True)
        return caption

    def _sync_reference(self, *_):
        """The captions and notes of T_min / T_max name the chosen point; so does the
        message of a blank T_min / T_max (batch P2)."""
        self.lbl_tmin.setText(self.fluid_block.label("min"))
        self.lbl_tmax.setText(self.fluid_block.label("max"))
        for tip in (self.tip_tmin, self.tip_tmax):
            tip.refresh()
        if hasattr(self, "inp_dtmax"):  # not while the card is built
            self._mark_limits()

    def _at_outlet(self) -> bool:
        """The fluid limits apply to the BHE outlet (the default, the notes of before)."""
        block = getattr(self, "fluid_block", None)
        return block is None or block.reference() == gui_adapter.DEFAULT_FLUID_REFERENCE

    def _tmin_note(self):
        if self._at_outlet():
            return self.tr(
                "The optimization keeps the lowest fluid temperature at the borehole outlet (the "
                "fluid that flows back to the heat pump) at or above this value. While heat is "
                "extracted, the borehole inlet is colder than the outlet by load / (mass flow · "
                "c). Needed: an empty field is marked and stops the calculation."
            )
        return self.tr("The optimization keeps the lowest fluid temperature at the point chosen under “Limits apply to” at or above this value. Needed: an empty field is marked and stops the calculation.")

    def _tmax_note(self):
        if self._at_outlet():
            return self.tr("The optimization keeps the highest fluid temperature at the borehole outlet at or below this value. While heat is injected (cooling), the borehole inlet is warmer than the outlet. 15 to 20 K above the undisturbed ground temperature is usual. Needed: an empty field is marked and stops the calculation.")
        return self.tr("The optimization keeps the highest fluid temperature at the point chosen under “Limits apply to” at or below this value. 15 to 20 K above the undisturbed ground temperature is usual. Needed: an empty field is marked and stops the calculation.")

    def fluid_limit_changes(self):
        """The entry ``array_states["fluid_limits"]`` the system page saves after Save, None
        when nothing is to be written (``FluidLimitsBlock.changes``)."""
        return self.fluid_block.changes()

    def _soil_depth_part(self, body):
        """The depth the soil constraint is read at; the rules the model allows are set by
        :meth:`_sync_soil_depth`."""
        self.tip_soil_depth = InfoTip(
            lambda: self.tr(
                "Where along the boreholes the soil limit is read. Worst depth (recommended): at "
                "each sensor, the depth with the largest temperature change. The other rules "
                "read one depth only and suit early design phases; the uniform model supports "
                "L/2 only. A joint run of several systems uses the rule of the first optimized "
                "system."
            )
        )
        body.addWidget(
            with_info(self._field_label("Depth of the soil constraint"), self.tip_soil_depth)
        )
        # saved, else the rule a plant of an earlier version computed with, else the worst
        # depth (gui_adapter.soil_depth_rule)
        rule, self._depth_source = gui_adapter.soil_depth_rule(self.array_states)
        # a long rule in a narrow column: its start with "…", the whole text as the tooltip
        self.cmb_soil_depth = elide_combo(soil_depth_combo(rule))
        body.addWidget(self.cmb_soil_depth)
        self._depth_legacy_note = self._hint(
            body,
            "Kept from a project saved by an earlier version (the default then), so its "
            "results stay the same.",
        )
        self._depth_legacy_note.setVisible(self._depth_source == "legacy")
        saved_depth = self._parse_num(self._saved.get("soil_depth"), 50.0)
        self.inp_soil_depth = self._unit_line(body, "m", f"{saved_depth:g}")[0]
        self.inp_soil_depth.textChanged.connect(self._clear_soil_depth_mark)
        self._soil_depth_hint = self._hint(
            body,
            "The soil limit acts only while the borehole reaches below this depth. "
            "An optimized length can become shorter, and the soil then hardly limits it.",
        )

    def _set_limit_placeholders(self):
        """"x (default)": the template's value a blank ΔT_max uses; none for T_min / T_max
        (batch P2: a blank one is red, the template's value is no longer used)."""
        for edit, key in (
            (self.inp_tmin, "t_min"),
            (self.inp_tmax, "t_max"),
            (self.inp_dtmax, "dt_max"),
        ):
            value = self._limit_defaults.get(key)
            if key in ("t_min", "t_max"):
                value = None
            edit.setPlaceholderText(
                "" if value is None else self.tr("%1 (default)").replace("%1", f"{value:g}")
            )

    def _simulated(self) -> bool:
        """The plant is simulated as well (an older plant with both modes ticked)."""
        return bool((self.array_states.get("options") or {}).get("simulation"))

    def _dtmax_in_use(self) -> bool:
        """ΔT_max at the property boundary is used: by this optimization's soil limit, or
        by the plant's simulation (a blank ΔT there falls back to it)."""
        return self.chk_soil_limit.isChecked() or self._simulated()

    def _sync_soil_limit(self):
        """ΔT_max at the property boundary while it is used (:meth:`_dtmax_in_use`); a note
        when only the simulation uses it."""
        in_use = self._dtmax_in_use()
        for widget in self._dtmax_row:
            widget.setEnabled(in_use)
        self._dtmax_sim_note.setVisible(
            self._simulated() and not self.chk_soil_limit.isChecked()
        )
        if getattr(self, "chk_hull", None) is not None:
            # the hull limit needs this soil limit (batch P4)
            self.chk_hull.setEnabled(self.chk_soil_limit.isChecked())
            for widget in self._hull_row:
                widget.setEnabled(self._hull_in_use())
            self._mark_limits()

    def _hull_in_use(self) -> bool:
        """The hull limit is used: the soil limit and the hull switch are on (batch P4)."""
        return self.chk_soil_limit.isChecked() and self.chk_hull.isChecked()

    def _mark_limits(self, *_):
        """Mark the constraint fields; the levels returned block Save ("invalid").

        A blank ΔT_max is fine (the default); a blank T_min / T_max is red with the template
        value as a hint (batch P2, decision 17a extended).  The text is never rewritten.
        """
        levels = []
        lo, hi = T_LIMIT_RANGE
        entered = {}
        block = getattr(self, "fluid_block", None)
        reference = block.reference() if block is not None else None
        for edit, key, name in (
            (self.inp_tmin, "t_min", "T_min"),
            (self.inp_tmax, "t_max", "T_max"),
        ):
            raw = edit.text().strip()
            number = _limit_number(raw)
            if raw and (number is None or not lo <= number <= hi):
                mark_input(
                    edit,
                    "invalid",
                    self.tr("Enter a number between %1 and %2")
                    .replace("%1", f"{lo:g}")
                    .replace("%2", f"{hi:g}"),
                )
                levels.append("invalid")
                entered[key] = False
            elif not raw:
                mark_input(edit, "invalid", str(input_rules.limit_empty_message(name, reference)))
                levels.append("invalid")
                entered[key] = None
            else:
                mark_input(edit, "", "")
                entered[key] = number
        if entered["t_min"] is not None and entered["t_max"] is not None:
            # both entered (batch P2: never the template's): T_min below T_max
            t_min, t_max = entered["t_min"], entered["t_max"]
            if t_min is not False and t_max is not False and t_min >= t_max:
                if entered["t_min"] is not None:
                    mark_input(
                        self.inp_tmin,
                        "invalid",
                        self.tr("Must be lower than the max. temperature (%1 °C)").replace(
                            "%1", f"{t_max:g}"
                        ),
                    )
                    levels.append("invalid")
                if entered["t_max"] is not None:
                    mark_input(
                        self.inp_tmax,
                        "invalid",
                        self.tr("Must be higher than the min. temperature (%1 °C)").replace(
                            "%1", f"{t_min:g}"
                        ),
                    )
                    levels.append("invalid")
        raw = self.inp_dtmax.text().strip()
        number = _limit_number(raw)
        on = self._dtmax_in_use()
        if on and raw and (number is None or not 0.0 < number <= DT_LIMIT_MAX):
            mark_input(
                self.inp_dtmax,
                "invalid",
                self.tr("Enter a number greater than 0 and at most %1").replace(
                    "%1", f"{DT_LIMIT_MAX:g}"
                ),
            )
            levels.append("invalid")
        else:
            mark_input(self.inp_dtmax, "", "")
        hull = getattr(self, "inp_hull_dt", None)
        if hull is not None:
            raw = hull.text().strip()
            number = _limit_number(raw)
            if self._hull_in_use() and raw and (number is None or not 0.0 < number <= DT_LIMIT_MAX):
                mark_input(
                    hull,
                    "invalid",
                    self.tr("Enter a number greater than 0 and at most %1").replace(
                        "%1", f"{DT_LIMIT_MAX:g}"
                    ),
                )
                levels.append("invalid")
            else:
                mark_input(hull, "", "")
        return levels

    def collect_constraints(self):
        """``array_states["boundary"]`` from the Constraints card, or None.

        The keys and the text format of the former Boundary conditions window (the
        fields as typed; a ΔT_max that is not valid while nothing uses it (soil limit
        off, plant not simulated) is left out; while it is used, :meth:`_mark_limits`
        blocks Save instead).  None when the plant has no constraints yet and nothing
        is entered (an empty entry would change the report and the run inputs).
        """
        dt_max = self.inp_dtmax.text().strip()
        number = _limit_number(dt_max)
        invalid = number is None or not 0.0 < number <= DT_LIMIT_MAX
        if dt_max and invalid and not self._dtmax_in_use():
            dt_max = ""
        # d_min as saved (the plant configuration sets it)
        d_min = (self.array_states.get("boundary") or {}).get("d_min")
        state = {
            "d_min": "" if d_min is None else str(d_min).strip(),
            "T_min": self.inp_tmin.text().strip(),
            "T_max": self.inp_tmax.text().strip(),
            "dt_max": dt_max,
        }
        if self.array_states.get("boundary") or any(state.values()):
            return state
        return None

    # --- numerical settings ---
    def _numeric_card(self):
        """Duration, iterations, time step and computation model (the borehole count comes
        from the plant configuration: a system design's start layout, a length
        optimization's table)."""
        card, body = self._card("Numerical settings")
        self._cfg_n = gui_adapter.configured_borehole_count(self.array_states, self.array_index)

        self.tip_years = InfoTip(
            lambda: self.tr(
                "The years come from the system's bar on the timeline in the project window, "
                "and a change here also changes the timeline. The optimization keeps the limits "
                "over these operating years."
            )
        )
        body.addWidget(with_info(self._field_label("Simulation duration [years]"), self.tip_years))
        # saved, else 50 years for a new plant (the timeline gives the plant's own)
        saved_years = max(1, int(self._parse_num(self._saved.get("years"), 50) or 50))
        self.spin_years = self._spin(1, max(100, int(self._timeline_in or 0), saved_years))
        if self._timeline_in is not None:
            self.spin_years.setValue(int(self._timeline_in))
        else:
            self.spin_years.setValue(saved_years)
        self.duration_shown = self.spin_years.value()
        self.spin_years.valueChanged.connect(self._mark_years)
        body.addWidget(self.spin_years)
        body.addWidget(field_note(self.spin_years))
        self._mark_years()

        self.tip_maxiter = InfoTip(
            lambda: self.tr("The length search of a single BHE system (Coupled 1D, Uniform) does not use this limit.")
        )
        body.addWidget(with_info(self._field_label("Max. iterations"), self.tip_maxiter))
        self.spin_maxiter = self._spin(5, 200)
        self.spin_maxiter.setValue(gui_adapter.solver_maxiter(self._saved))
        body.addWidget(self.spin_maxiter)
        self._iter_note = QLabel()
        self._iter_note.setObjectName("sectionHint")
        self._iter_note.setWordWrap(True)
        body.addWidget(self._iter_note)

        # convergence thresholds: the saved value, a blank field uses the default
        # (the placeholder shows it); both captions have the same note
        self.tip_stop_length = InfoTip(self._stop_note)
        self.inp_stop_length = self._stop_field(
            body, "Convergence threshold: length change", "stop_length", self.tip_stop_length
        )
        self.tip_stop_position = InfoTip(self._stop_note)
        self.inp_stop_position = self._stop_field(
            body,
            "Convergence threshold: position change",
            "stop_position",
            self.tip_stop_position,
        )

        self.tip_dt = time_step_select.time_step_tip()
        body.addWidget(with_info(self._field_label("Time step [h]"), self.tip_dt))
        setting = self._time_step_in or gui_adapter.time_step_setting(self.array_states)
        self.cmb_dt = elide_combo(time_step_select.time_step_combo(setting["hours"]))
        stored = setting.get("stored")
        self._dt_mapped = None if stored is None else (stored, setting["hours"])
        body.addWidget(self.cmb_dt)
        self.lbl_dt_mapped = QLabel()
        self.lbl_dt_mapped.setObjectName("fieldNote")
        self.lbl_dt_mapped.setProperty("state", "warn")
        self.lbl_dt_mapped.setWordWrap(True)
        self.lbl_dt_mapped.hide()
        body.addWidget(self.lbl_dt_mapped)
        # a state note: shown for a step longer than 1 h only
        self.lbl_dt_coarse = time_step_select.coarse_step_note("sectionHint")
        body.addWidget(self.lbl_dt_coarse)
        self.cmb_dt.currentIndexChanged.connect(self._on_dt_changed)
        self._sync_dt_notes()

        self.tip_model = model_tip()
        body.addWidget(with_info(self._field_label("Computation model"), self.tip_model))
        self.cmb_model = elide_combo(model_combo(self._saved.get("model")))
        body.addWidget(self.cmb_model)
        return card

    def _stop_note(self):
        """The note of both convergence thresholds (one text)."""
        return self.tr("The optimization stops before the max. iterations when, in two successive iterations, no length changes by the length threshold or more and no borehole moves by the position threshold or more, and the design keeps every limit (0.02 K tolerance). The length search of a single BHE system stops once the length is known to within the length threshold. A blank field uses the default; 0 switches the early stop off. A joint optimization uses the values of its first optimized BHE system.")

    # --- the boreholes of the run (plant configuration) ---
    def _all_pilots(self) -> bool:
        """Every BHE of the plant configuration is a pilot borehole (no start layout needed:
        only the length is optimized)."""
        rows = (self.array_states.get("config") or {}).get("table_data") or []
        return bool(rows) and all(gui_adapter.is_pilot_row(row) for row in rows)

    def _start_status(self):
        """The start layout of the plant configuration (``gui_adapter.start_layout_status``
        with the plant's d_min and distance to the property boundary); None when it cannot
        be judged."""
        try:
            return gui_adapter.start_layout_status(self.array_states, neighbours=self._neighbours)
        except Exception:  # pylint: disable=broad-exception-caught
            # a note only: the project summary and the run judge it again
            return None

    def _sync_start_note(self, *_):
        """A warning while the positions the run starts from are missing: the BHE table of a
        length optimization, the start layout of a system design (or outdated)."""
        if getattr(self, "_start_note", None) is None or getattr(self, "_cfg_n", None) is None:
            return
        cfg_n = self._cfg_n
        text = ""
        if self.grp_goal.checkedId() == 0:  # length: the table's positions
            if cfg_n < 1:
                text = self.tr("No BHE positions in the System configuration – the length optimization needs them")
        elif self.grp_goal.checkedId() == 1 and not self._all_pilots():
            status = self._start_status() or {}
            state = status.get("state")
            if state == "outdated":
                reasons = "; ".join(str(r) for r in status.get("reasons") or [] if r)
                text = (
                    self.tr("The initial layout is outdated (%1): the optimization starts from the %2 table positions with new regions. Compute it again in the System configuration (Borehole field, “Initial layout for optimization”).")
                    .replace("%2", str(cfg_n))
                    .replace(" (%1)" if not reasons else "%1", reasons)
                )
            elif state != "fresh":
                text = self.tr("No initial layout yet – compute it in the System configuration (Borehole field, “Initial layout for optimization”); the system design needs it.")
        self._start_note.setText(text)
        self._start_note.setVisible(bool(text))

    def _stop_field(self, body, label, key, tip=None):
        """A convergence threshold [m]: the saved value, blank when none is saved (the
        default is used then; the placeholder shows it); ``tip``: the (i) of its caption."""
        raw = self._saved.get(key)
        number = self._parse_num(raw)
        if raw is None or not str(raw).strip():
            text = ""
        else:
            text = f"{number:.12g}" if number is not None else str(raw).strip()
        edit = self._unit_field(body, label, "m", text, tip)[1]
        edit.textChanged.connect(self._mark_stop_fields)
        return edit

    def _set_stop_placeholders(self):
        """"x (default)": the threshold a blank field uses."""
        defaults = gui_adapter.stop_thresholds(None)
        for edit, value in zip((self.inp_stop_length, self.inp_stop_position), defaults):
            edit.setPlaceholderText(self.tr("%1 (default)").replace("%1", f"{value:g}"))

    def _mark_stop_fields(self, *_):
        """The convergence thresholds: blank or a number of 0 or more; a level returned
        blocks Save."""
        levels = []
        for edit in (self.inp_stop_length, self.inp_stop_position):
            raw = edit.text().strip()
            level = classify_number(raw, positive=False) if raw else ""
            if not level and raw and self._parse_num(raw) < 0:
                level = "invalid"
            mark_input(edit, level, self.tr("Enter a number of 0 or more") if level else "")
            levels.append(level)
        return levels

    # --- ground temperature map of the final layout ---
    def _map_card(self):
        """The map of the final layout's simulation: saved here, else the simulation
        parameters' values, else the defaults (``gui_adapter.soil_map_setting``)."""
        card, body = self._card("Ground temperature map (final layout)")
        compute, coarsity, pad = gui_adapter.soil_map_setting(self.array_states, "opt")
        self.chk_soil_map = QCheckBox()
        bind(self, self.chk_soil_map, "Calculate the ground temperature map")
        self.chk_soil_map.setObjectName("formCheck")
        self.chk_soil_map.setChecked(compute)
        self.tip_map = InfoTip(
            lambda: self.tr("The simulation of the final layout draws this map (results and report); the optimization does not use it.")
        )
        body.addWidget(wrap_check_row(self.chk_soil_map, tip=self.tip_map))
        self.tip_mesh = InfoTip(
            lambda: self.tr("Grid spacing of the map between the boreholes, in m. Around each borehole the map adds rings of points down to the borehole wall. A finer mesh is more accurate, but slower.")
        )
        self.inp_coarsity = self._map_field(body, "Mesh size [m]", coarsity, self.tip_mesh)
        # display only here: the final layout's simulation does not check the limits
        # (final_simulation_config), the optimizer reads its own sensors
        self.tip_pad = InfoTip(
            lambda: self.tr("Margin of the map around the available area and the boreholes; for display only (the optimization checks the limits without this map).")
        )
        self.inp_pad = self._map_field(body, "Visualization buffer [m]", pad, self.tip_pad)
        return card

    def _map_field(self, body, label, value, tip=None):
        caption = self._field_label(label)
        body.addWidget(caption if tip is None else with_info(caption, tip))
        edit = QLineEdit(f"{value:g}")
        edit.setObjectName("formInput")
        edit.setMinimumHeight(36)
        edit.textChanged.connect(self._mark_map_fields)
        body.addWidget(edit)
        body.addWidget(field_note(edit))
        return edit

    def _mark_map_fields(self, *_):
        """Mesh size and buffer: numbers above 0; a level returned blocks Save."""
        levels = []
        for edit in (self.inp_coarsity, self.inp_pad):
            level = classify_number(edit.text())
            message = ""
            if level == "empty":
                message = self.tr("Value is missing")
            elif level == "invalid":
                message = self.tr("Value must be greater than 0")
            mark_input(edit, level, message)
            levels.append(level)
        return levels

    def _sync_soil_depth(self, *_):
        restrict_soil_depth(self.cmb_soil_depth, self.cmb_model.currentData())
        # the depth matters only while the soil limit is on
        soil = self.chk_soil_limit.isChecked()
        fixed = soil and self.cmb_soil_depth.currentData() == "fixed"
        self.cmb_soil_depth.setEnabled(soil)
        self.inp_soil_depth.setEnabled(fixed)
        self._soil_depth_hint.setVisible(fixed)
        # the rule of a plant saved by an earlier version, while it is still chosen
        self._depth_legacy_note.setVisible(
            self._depth_source == "legacy"
            and self.cmb_soil_depth.currentData() == gui_adapter.LEGACY_SOIL_DEPTH_MODE
        )
        self._clear_soil_depth_mark()

    def _on_soil_limit_toggled(self, *_):
        self._sync_soil_limit()
        self._mark_limits()
        self._sync_soil_depth()

    def _on_dt_changed(self, *_):
        self._dt_mapped = None  # the user chose a step
        self._sync_dt_notes()

    def _sync_dt_notes(self):
        self.lbl_dt_coarse.setVisible(int(self.cmb_dt.currentData() or 1) > 1)
        if self._dt_mapped is None:
            self.lbl_dt_mapped.hide()
            return
        self.lbl_dt_mapped.setText(time_step_select.not_allowed_text(*self._dt_mapped))
        self.lbl_dt_mapped.show()

    def _mark_years(self, *_):
        """Ask for a duration while the timeline has none (an entered one is fine)."""
        confirmed = getattr(self._host, "_timeline_years_confirmed", None)
        unchanged = self.spin_years.value() == getattr(self, "duration_shown", None)
        if callable(confirmed) and confirmed() is None and unchanged:
            mark_input(self.spin_years, "invalid", self.tr("Simulation duration is not confirmed"))
        else:
            mark_input(self.spin_years, "", "")

    def _clear_soil_depth_mark(self, *_):
        mark_input(self.inp_soil_depth, "", "")

    def _check_soil_depth(self) -> bool:
        """A fixed depth must be a number above 0 (marks the field otherwise).

        Not checked while the soil limit is off (the field is disabled then).
        """
        if not self.chk_soil_limit.isChecked() or self.cmb_soil_depth.currentData() != "fixed":
            return True
        level = classify_number(self.inp_soil_depth.text())
        if not level:
            return True
        message = (
            self.tr("Value is missing")
            if level == "empty"
            else self.tr("Value must be greater than 0")
        )
        mark_input(self.inp_soil_depth, level, message)
        return False

    def _goal_caption(self, key, supported):
        """The radio text of a goal (``key``: the German label that is saved)."""
        if key == "Länge (nur Tiefe)":
            text = self.tr("Length (depth only)")
        elif key == "Systemdesign (Lage + Tiefe)":
            text = self.tr("System design (position + depth)")
        elif key == "max. Deckungsgrad":
            text = self.tr("Max. coverage")
        elif key == "Kosten":
            text = self.tr("Cost")
        else:
            text = key
        if supported:
            return text
        return self.tr("%1  (not available yet)").replace("%1", text)

    def _cost_caption(self, key):
        if key == "Bohrung":
            return self.tr("Drilling")
        if key == "Erdwärmesonde":
            return self.tr("Borehole heat exchanger")
        if key == "Wärmeträgerflüssigkeit":
            return self.tr("Heat carrier fluid")
        if key == "Anbindeleitung":
            return self.tr("Connection pipe")
        if key == "Rohrleitungsbau":
            return self.tr("Pipework")
        if key == "Verteilerschacht":
            return self.tr("Manifold chamber")
        if key == "Hausanschluss":
            return self.tr("Building connection")
        return key

    def retranslateUi(self):
        """Update the optimization-parameter labels."""
        self.setWindowTitle(
            self.tr("OptiGeoS - Optimization parameters (%1)").replace("%1", self.array_name)
        )
        if getattr(self, "_page_title", None) is not None:
            self._page_title.setText(
                self.tr("Optimization parameters (%1)").replace("%1", self.array_name)
            )
        if getattr(self, "_details_placer", None) is not None:
            self._details_placer.place()
        if getattr(self, "_page_subtitle", None) is not None:
            self._page_subtitle.setText(
                self.tr("Goal, constraints and numerical settings for this BHE system.")
            )
        if getattr(self, "grp_goal", None) is not None:
            for i, (label, supported) in enumerate(GOALS):
                button = self.grp_goal.button(i)
                if button is not None:
                    button.setText(self._goal_caption(label, supported))
            self._sync_goal_note()
        self._sync_start_note()
        if getattr(self, "cmb_soil_depth", None) is not None:
            retranslate_soil_depth(self.cmb_soil_depth)
        if getattr(self, "_iter_note", None) is not None:
            self._iter_note.setText(
                self.tr("Default: %1").replace("%1", str(gui_adapter.solver_maxiter(None)))
            )
        if getattr(self, "inp_stop_position", None) is not None:
            self._set_stop_placeholders()
            self._mark_stop_fields()
        if getattr(self, "cmb_dt", None) is not None:
            time_step_select.retranslate_combo(self.cmb_dt)
            self._sync_dt_notes()
        self._refresh_cost_labels()
        if getattr(self, "fluid_block", None) is not None:
            self.fluid_block.retranslate()
            self._sync_reference()
        if getattr(self, "inp_dtmax", None) is not None:
            self._set_limit_placeholders()
            self._mark_limits()

    def _refresh_cost_labels(self):
        for label, key in getattr(self, "_cost_labels", []):
            label.setText(self._cost_caption(key))

    def _setup_header(self, parent_layout):
        self.btn_back = add_back_row(parent_layout, self.reject)
        self._heading, self._page_title, self._page_subtitle, self.btn_details = (
            add_title_details_row(
                parent_layout,
                "",
                subtitle="",
                on_details=self.open_project_details,
                margins=(0, 4, 0, 4),
                wrap=True,
            )
        )
        self._title_row = parent_layout.itemAt(parent_layout.count() - 1).layout()

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _setup_footer(self, parent_layout):
        add_dialog_footer(parent_layout, self.reject, self.save_and_close)

    # --- goal option pages ---
    def _goal_page(self):
        """``(page, layout)``: the framed options of a goal."""
        w = QFrame()
        w.setObjectName("goalExtra")
        layout = QVBoxLayout(w)
        layout.setContentsMargins(12, 12, 12, 12)
        return w, layout

    def _page_laenge(self):
        w, layout = self._goal_page()
        self._hint(
            layout,
            "Only the borehole length (depth) is optimized. The configured "
            "borehole positions stay unchanged.",
        )
        return w

    def _page_systemdesign(self):
        w, layout = self._goal_page()
        self._hint(
            layout,
            "Borehole position and depth are optimized together "
            "(length is minimized, positions are placed freely).",
        )
        return w

    def _page_deckungsgrad(self):
        w, layout = self._goal_page()
        self.grp_metric = QButtonGroup(self)
        self.rad_leistung = QRadioButton()
        bind(self, self.rad_leistung, "Power")
        self.rad_energie = QRadioButton()
        bind(self, self.rad_energie, "Energy")
        self.rad_leistung.setChecked(self._saved.get("metric", "Leistung") != "Energie")
        self.rad_energie.setChecked(self._saved.get("metric") == "Energie")
        for rb in (self.rad_leistung, self.rad_energie):
            rb.setObjectName("hpRadio")
            self.grp_metric.addButton(rb)
            layout.addWidget(rb)
        layout.addSpacing(6)
        self.grp_side = QButtonGroup(self)
        self.rad_erd = QRadioButton()
        bind(self, self.rad_erd, "Ground side")
        self.rad_geb = QRadioButton()
        bind(self, self.rad_geb, "Building side")
        self.rad_erd.setChecked(self._saved.get("side", "erdseitig") != "gebäudeseitig")
        self.rad_geb.setChecked(self._saved.get("side") == "gebäudeseitig")
        for rb in (self.rad_erd, self.rad_geb):
            rb.setObjectName("hpRadio")
            self.grp_side.addButton(rb)
            layout.addWidget(rb)
        layout.addSpacing(6)
        self.grp_mode = QButtonGroup(self)
        self.rad_heiz = QRadioButton()
        bind(self, self.rad_heiz, "Heating")
        self.rad_kuehl = QRadioButton()
        bind(self, self.rad_kuehl, "Cooling")
        self.rad_heiz.setChecked(self._saved.get("mode", "Heizen") != "Kühlen")
        self.rad_kuehl.setChecked(self._saved.get("mode") == "Kühlen")
        for rb in (self.rad_heiz, self.rad_kuehl):
            rb.setObjectName("hpRadio")
            self.grp_mode.addButton(rb)
            layout.addWidget(rb)
        return w

    def _page_kosten(self):
        w, layout = self._goal_page()
        layout.setSpacing(10)
        layout.addWidget(self._field_label("Investment cost up to the building connection"))
        self._hint(layout, "Not used by the calculation yet: kept for review.")
        saved = self._saved.get("cost", {}) or {}
        self.cost_inputs = {}
        self._cost_labels = []
        for nm, unit in COST_FIELDS:
            name_lbl = QLabel(self._cost_caption(nm))
            name_lbl.setObjectName("fieldLabel")
            self._cost_labels.append((name_lbl, nm))
            layout.addWidget(name_lbl)
            self.cost_inputs[nm] = self._unit_line(layout, unit, str(saved.get(nm, "")))[0]
        return w

    # --- numbers, the template's constraints ---
    @staticmethod
    def _parse_num(text, default=None):
        try:
            return float(str(text).split()[0].replace(",", "."))
        except (ValueError, IndexError, AttributeError):
            return default

    def _merged_constraints(self):
        params, _ = gui_adapter.parameters_from_state(self.array_states)
        return params.get("constraints", {})

    def _constraint_num(self, key, default=None):
        return self._parse_num(self._merged_constraints().get(key), default)

    # --- save ---
    def form_state(self):
        """What a close compares (``GuardedForm``): the settings, the constraints (saved
        to ``array_states["boundary"]``) and the fluid limits entry (batch P1, saved by the
        system page)."""
        return self.collect_state(), self.collect_constraints(), self.fluid_block.state()

    def collect_state(self) -> dict:
        """Return the values currently entered in the form."""
        idx = self.grp_goal.checkedId()
        state = {
            "goal": GOALS[idx][0],
            "l_min": self._parse_num(self.inp_lmin.text()),
            "l_max": self._parse_num(self.inp_lmax.text()),
            "years": self.spin_years.value(),
            "maxiter": self.spin_maxiter.value(),
            # the plant's time step [s], the same as in the simulation parameters
            "dt": gui_adapter.time_step_seconds_text(self.cmb_dt.currentData()),
            "metric": "Leistung" if self.rad_leistung.isChecked() else "Energie",
            "side": "erdseitig" if self.rad_erd.isChecked() else "gebäudeseitig",
            "mode": "Heizen" if self.rad_heiz.isChecked() else "Kühlen",
            "cost": {k: v.text() for k, v in self.cost_inputs.items()},
            "model": self.cmb_model.currentData(),
            "soil_depth_mode": self.cmb_soil_depth.currentData(),
            "soil_depth": self._parse_num(self.inp_soil_depth.text()),
            # the ground temperature map of the final layout
            "compute_soil_field": self.chk_soil_map.isChecked(),
            "plot_coarsity": self.inp_coarsity.text().strip(),
            "plot_pad": self.inp_pad.text().strip(),
        }
        # the borehole count is display only since batch 7 (a run takes it from the start
        # layout or the BHE table): a saved value is kept as it was, so saving unchanged
        # settings keeps the results current
        if self._saved.get("n_boreholes") is not None:
            state["n_boreholes"] = self._saved.get("n_boreholes")
        if not self.chk_soil_limit.isChecked():
            state["soil_limit"] = False  # written only when off (missing: on)
        # the hull of all areas (batch P4), written only when off / entered (missing: on,
        # the smallest ΔT_max), so saving unchanged settings keeps the results current
        if not self.chk_hull.isChecked():
            state["hull_limit"] = False
        hull_dt = self.inp_hull_dt.text().strip()
        if hull_dt and _limit_number(hull_dt) is not None:
            state["hull_dt_max"] = hull_dt
        if not self.chk_round_lengths.isChecked():
            state["round_lengths"] = False  # written only when off (missing: on)
        # convergence thresholds [m], written only when entered (missing: the default;
        # 0: no early stop), so saving unchanged settings keeps the results current
        for key, edit in (
            ("stop_length", self.inp_stop_length),
            ("stop_position", self.inp_stop_position),
        ):
            value = self._parse_num(edit.text())
            if value is not None:
                state[key] = value
        return state

    def save_and_close(self):
        """Store the form and the constraints, and close the dialog, when every field is
        valid (the fields that are not are marked)."""
        checks = (
            self._check_depths(),
            self._check_soil_depth(),
            not self._mark_limits(),
            not any(self._mark_map_fields()),
            not any(self._mark_stop_fields()),
        )
        if not all(checks):
            return
        constraints = self.collect_constraints()
        if constraints is not None:
            self.array_states["boundary"] = constraints
        self.array_states["optimization"] = self.collect_state()
        self.data_saved.emit(self.array_states["optimization"])
        self.accept()
