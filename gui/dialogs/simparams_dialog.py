# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulationsparameter — per-array numerical simulation settings.

Duration, time step and computation model (Numerical settings), the limits the
simulation is checked against, and the soil-temperature-field mesh settings.
Persisted to ``array_states['simparams']`` and applied by
``gui_adapter.build_simulation_config_for_array``.
The borehole type is set in the BHE window, not here.  The time step is the
BHE system's one step (a drop-down of the allowed steps, stored in seconds as
``"dt"``); the optimization parameters show the same value.  The form look
(``param_form.qss``) is shared with the optimization parameters.  The four cards reflow
into 1, 2 or 3 columns by the width of the window (``card_columns``), and the
explanations are (i) notes next to the captions (batch T2).  The two check boxes and the
long caption of the soil limit wrap their text (``wrap_check_row``), the Project details
button moves below the page title when the form is narrow (:func:`follow_title_width`), and
Back, Cancel and Esc ask before unsaved changes are lost
(:class:`~gui.widgets.leave_guard.GuardedForm`; batch T3).

Limits (optional keys, written only when set): ``"T_min"`` / ``"T_max"`` [°C] of
the fluid at the borehole outlet (always checked; a blank field uses the optimization
constraints (Optimization parameters); batch P2: when those are blank too, the field is red
with the template value as a hint, ``input_rules.limit_empty_message``, Save is refused and
the run set-up refuses the stored blank), ``"soil_limit"`` (True:
check the soil temperature change at the property boundary; since batch 9 it does not
need the ground temperature map, projects saved before keep their behaviour, see
``gui.core.project``) and ``"dt_max"`` [K] (a blank field: as the fluid limits).  A
simulation only checks them; the optimization keeps its constraints (Optimization
parameters).

Batch P1 (OW-01, V-03): the limits card also holds "Limits apply to" (BHE outlet = heat
pump inlet, the default; BHE inlet = heat pump outlet; mean fluid temperature),
:class:`FluidLimitsBlock`.  It is the system's one entry ``array_states["fluid_limits"]``
(``gui_adapter.FLUID_LIMITS_KEY``), which the Optimization parameters edit as well; the
system page saves it after Save (:meth:`SimulationParametersDialog.fluid_limit_changes`),
not this form's state.  The captions of T_min / T_max name the chosen point
(``backend.models.fluid_reference.label``).
"""

from __future__ import annotations

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QCheckBox,
    QScrollArea,
    QSpinBox,
)
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, Signal

from gui.core.i18n import bind
from gui.core import gui_adapter, input_rules
from gui.core.numbers import parse_number
from gui.widgets.controls import classify_number, field_note, mark_input
from gui.widgets import time_step_select

from gui.style import apply_style
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets.form_card import make_field_label, make_form_card
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.leave_guard import GuardedForm
from gui.widgets.model_select import model_combo, model_tip
from gui.widgets.responsive_columns import ResponsiveColumns, elide_combo
from gui.widgets.wrap_check import wrap_check_row
from gui.core import ui_utils


# Accepted limit values: fluid temperature [°C], soil temperature change [K] (0 < ΔT)
T_LIMIT_RANGE = (-50.0, 100.0)
DT_LIMIT_MAX = 50.0


def _limit_number(text):
    """The number in a limit field (a decimal comma too); None when blank or not one finite
    number (batch P1: :func:`gui.core.numbers.parse_number`, the one parser of the forms)."""
    return parse_number(text)[0]


# ----------------------------------------------------------------------
# Where the fluid limits apply (batch P1: OW-01, V-03)
# ----------------------------------------------------------------------
#: the choices of "Limits apply to" (``gui_adapter.FLUID_REFERENCES``; the first is the default)
FLUID_REFERENCES = gui_adapter.FLUID_REFERENCES
#: the texts of the choices while ``backend.models.fluid_reference`` is missing
_POINT_FALLBACK = {
    "outlet": "BHE outlet (heat pump inlet)",
    "inlet": "BHE inlet (heat pump outlet)",
    "mean": "Mean fluid temperature",
}
#: the captions of T_min / T_max before batch P1 (the fallback while that module is missing)
_LABEL_FALLBACK = {
    "min": "Min. borehole outlet temperature",
    "max": "Max. borehole outlet temperature",
}


def _fluid_reference():
    """``backend.models.fluid_reference`` (batch P1), None while it is missing."""
    try:
        # pylint: disable-next=import-outside-toplevel  # read lazily (another unit's module)
        from backend.models import fluid_reference
    except ImportError:
        return None
    return fluid_reference


def fluid_point_text(reference) -> str:
    """The choice ``reference`` of "Limits apply to" in the current language ("BHE outlet
    (heat pump inlet)", "BHE inlet (heat pump outlet)", "Mean fluid temperature";
    ``backend.models.fluid_reference.point``)."""
    module = _fluid_reference()
    if module is not None and hasattr(module, "point"):
        return str(module.point(reference))
    return _POINT_FALLBACK.get(reference, _POINT_FALLBACK["outlet"])


def fluid_limit_label(reference, kind) -> str:
    """The caption of the limit ``kind`` ("min" / "max") at the point ``reference``
    (``backend.models.fluid_reference.label``, e.g. "Min. fluid temperature at the BHE
    inlet (heat pump outlet)"); the caption of before while that module is missing."""
    module = _fluid_reference()
    if module is not None:
        return str(module.label(reference, kind))
    return QCoreApplication.translate("SimulationParametersDialog", _LABEL_FALLBACK[kind])


class FluidLimitsBlock(QObject):
    """"Limits apply to" of a BHE system, in the limits card of the Simulation parameters
    and of the Optimization parameters (batch P1: OW-01, V-03).

    Both forms edit the system's one entry ``array_states["fluid_limits"]``
    (``gui_adapter.FLUID_LIMITS_KEY``: ``{"reference"}``; the base-load keys of batch P1
    projects are ignored); the system page saves :meth:`changes` after Save, as it saves the
    System configuration's ``limit_changes``.  ``entry``: the system's stored entry (None: it
    has none, which is the BHE outlet).

    ``reference_changed`` (the new point): the form's T_min / T_max captions and notes
    follow; ``edited``: the point changed.
    """

    reference_changed = Signal(str)
    edited = Signal()

    def __init__(self, owner, entry=None):
        super().__init__(owner)
        # the system had the entry: it is written again also at its default (sparse keys)
        self._loaded = isinstance(entry, dict)
        self._entry = gui_adapter.fluid_limits_entry({gui_adapter.FLUID_LIMITS_KEY: entry})
        self.cmb_reference = None
        self.tip_reference = None

    # --- widgets ----------------------------------------------------------------
    def add_reference_row(self, body):
        """The caption "Limits apply to" with its (i) and the drop-down of the three points."""
        caption = make_field_label(self, "Limits apply to")
        self.tip_reference = InfoTip(
            lambda: self.tr("The fluid temperature limits T_min and T_max are checked at this point. The BHE inlet and the mean are computed from the outlet and the flow: inlet = outlet − load / (flow × heat capacity). The same T_min gives longer boreholes at the inlet than at the outlet. New projects start with the BHE inlet; projects saved before keep the BHE outlet.")
        )
        body.addWidget(with_info(caption, self.tip_reference))
        combo = QComboBox()
        combo.setObjectName("formSelect")
        combo.setMinimumHeight(36)
        # a long choice must not set the width of the column: shortened with "…" instead
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(12)
        for reference in FLUID_REFERENCES:
            combo.addItem(fluid_point_text(reference), reference)
        combo.setCurrentIndex(max(0, combo.findData(self._entry["reference"])))
        elide_combo(combo)
        combo.currentIndexChanged.connect(self._on_reference)
        body.addWidget(combo)
        self.cmb_reference = combo
        return combo

    # --- state ------------------------------------------------------------------
    def reference(self) -> str:
        """The chosen point: "outlet", "inlet" or "mean"."""
        if self.cmb_reference is None:
            return self._entry["reference"]
        return self.cmb_reference.currentData() or gui_adapter.DEFAULT_FLUID_REFERENCE

    def label(self, kind) -> str:
        """The caption of the limit ``kind`` ("min" / "max") at the chosen point."""
        return fluid_limit_label(self.reference(), kind)

    def state(self) -> dict:
        """``{"reference"}`` as shown."""
        return {"reference": self.reference()}

    def changes(self):
        """The entry the system page writes to ``array_states["fluid_limits"]`` after Save:
        :meth:`state` when the point is not the BHE outlet, or when the system had the entry;
        None otherwise (nothing is written: an absent entry stays absent, the behaviour of
        before batch P1)."""
        state = self.state()
        if self._loaded or not gui_adapter.fluid_limits_default(state):
            return state
        return None

    # --- events -----------------------------------------------------------------
    def _on_reference(self, *_):
        self.reference_changed.emit(self.reference())
        self.edited.emit()

    def retranslate(self):
        """The choices in the current language (the captions and the (i) notes follow by
        themselves)."""
        if self.cmb_reference is not None:
            for i in range(self.cmb_reference.count()):
                self.cmb_reference.setItemText(i, fluid_point_text(self.cmb_reference.itemData(i)))


class _DetailsPlacer(QObject):
    """Keeps a form's Project details button beside its page title while the form is wide
    enough for both, and puts it below the title (in the title's column) when it is not
    (see :func:`follow_title_width`)."""

    def __init__(self, dialog, row, heading, details):
        super().__init__(dialog)
        self._row = row
        self._heading = heading
        self._details = details
        outer = dialog.layout().itemAt(0).widget() if dialog.layout() is not None else None
        self._viewport = outer.viewport() if isinstance(outer, QScrollArea) else dialog
        self._viewport.installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt API)
        """Place the button again when the visible width changes."""
        if watched is self._viewport and event.type() == QEvent.Type.Resize:
            self.place()
        return False

    def place(self) -> None:
        """Beside the title when the visible width holds the title's longest word and the
        button side by side, else below the title."""
        column = self._heading.layout()
        title = column.itemAt(0).widget()
        page = self._heading.parentWidget()
        page_margins = page.layout().contentsMargins() if page.layout() is not None else None
        row_margins = self._row.contentsMargins()
        width = self._viewport.width() - row_margins.left() - row_margins.right()
        if page_margins is not None:
            width -= page_margins.left() + page_margins.right()
        need = (
            title.minimumSizeHint().width() + self._row.spacing() + self._details.sizeHint().width()
        )
        beside = width >= need
        if beside and column.indexOf(self._details) >= 0:
            column.removeWidget(self._details)
            self._row.addWidget(
                self._details, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop
            )
        elif not beside and self._row.indexOf(self._details) >= 0:
            self._row.removeWidget(self._details)
            column.addWidget(self._details, 0, Qt.AlignmentFlag.AlignLeft)


def follow_title_width(dialog, row, heading, details):
    """The Project details button ``details`` of ``row`` (``add_title_details_row``) goes
    below the page title (into ``heading``'s column) while the form is narrower than the
    title's longest word and the button side by side, and back beside it when the form is
    wide again: a long German title word ("Optimierungsparameter") and the button would set
    the form's minimum width (batch T3).  Call it after ``ui_utils.setup_dialog`` (the
    form's scroll area); returns the placer (its ``place()`` again after a language change)
    or None without a button."""
    if details is None:
        return None
    placer = _DetailsPlacer(dialog, row, heading, details)
    placer.place()
    return placer


class SimulationParametersDialog(GuardedForm, QDialog):
    data_saved = Signal(dict)

    def __init__(
        self,
        parent=None,
        initial_data=None,
        timeline_years=None,
        time_step=None,
        limit_context=None,
        fluid_limits=None,
    ):
        super().__init__(parent)
        # the plant dashboard that opened the form (parent() changes when the form is
        # shown as a page of the project window); its plant name goes in the title
        self._host = parent
        self.array_name = str(getattr(parent, "array_name", "") or "")
        # where the fluid limits apply (batch P1): the system's
        # entry ``fluid_limits`` (None: the one of the page's states, if any)
        if fluid_limits is None:
            states = getattr(parent, "array_states", None)
            fluid_limits = (
                states.get(gui_adapter.FLUID_LIMITS_KEY) if isinstance(states, dict) else None
            )
        self._fluid_limits_in = fluid_limits
        # the step a saved value that is not in the list was mapped to: (stored h, shown h)
        self._dt_mapped = None
        # what a blank limit field uses and whether the area allows the soil check
        # (gui_adapter.simulation_limit_context); None: the template, area unknown
        self._limit_context = limit_context or {
            "fallback": gui_adapter.plant_limits({}, "opt"),
            "area": None,
        }
        self.setObjectName("simParamsDialog")
        self.resize(560, 720)
        apply_style(self, "param_form.qss", "simparams.qss")

        main = QVBoxLayout(self)
        main.setContentsMargins(24, 20, 24, 20)
        main.setSpacing(14)

        self._setup_header(main)
        # the cards in 1, 2 or 3 columns by the width of the window; the two limit cards
        # stay together (batch T2)
        self.card_columns = ResponsiveColumns(min_column_width=420, spacing=14)
        self.card_columns.add_item(self._numeric_card(), "numeric")
        self.card_columns.add_item(self._temp_card(), "fluid_limits")
        self.card_columns.add_item(self._soil_limit_card(), "soil_limit")
        self.card_columns.add_item(self._soil_card(), "map")
        self.card_columns.set_plans(
            {
                2: [["numeric", "fluid_limits"], ["soil_limit", "map"]],
                3: [["numeric"], ["fluid_limits", "soil_limit"], ["map"]],
            }
        )
        main.addWidget(self.card_columns)

        main.addStretch()
        self._setup_footer(main)

        if initial_data:
            self.load_state(initial_data)
        # The plant's one time step (``gui_adapter.time_step_setting``) wins over the
        # value saved in this form, as the timeline wins over the saved years.
        if time_step is not None:
            self._show_time_step(time_step)
        self._sync_dt_notes()
        self.cmb_dt.currentIndexChanged.connect(self._on_dt_changed)
        # The duration is the plant's timeline (None when it is not valid): it
        # replaces the default 50 and any saved years.  ``duration_shown`` is what
        # the form opened with; a changed value goes back to the timeline.
        if timeline_years is not None:
            if int(timeline_years) > self.spin_years.maximum():
                self.spin_years.setMaximum(int(timeline_years))
            self.spin_years.setValue(int(timeline_years))
        self.duration_shown = self.spin_years.value()
        self.spin_years.valueChanged.connect(self._mark_years)
        self._mark_years()
        # the limit fields as saved (a blank field stays blank, a value is never rewritten)
        self._sync_soil_limit()
        self._mark_limits()

        ui_utils.setup_dialog(self, scrollable=True, min_w=520, min_h=400)
        self._details_placer = follow_title_width(
            self, self._title_row, self._heading, self.btn_details
        )

    def _setup_header(self, parent_layout):
        self.btn_back = add_back_row(parent_layout, self.reject)
        self._heading, self._page_title, subtitle, self.btn_details = add_title_details_row(
            parent_layout,
            "",
            subtitle="",
            on_details=self.open_project_details,
            margins=(0, 4, 0, 4),
            wrap=True,
        )
        self._title_row = parent_layout.itemAt(parent_layout.count() - 1).layout()
        self._details_placer = None
        bind(self, subtitle, "Numerical settings, limits and ground temperature field for this BHE system.")
        self._set_titles()

    def _set_titles(self):
        """Window and page title with the plant's name."""
        self.setWindowTitle(
            self.tr("OptiGeoS - Simulation parameters (%1)").replace("%1", self.array_name)
        )
        self._page_title.setText(
            self.tr("Simulation parameters (%1)").replace("%1", self.array_name)
        )
        if self._details_placer is not None:
            self._details_placer.place()

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _card(self, heading, tip=None):
        return make_form_card(
            self, heading, tip=tip, margins=(18, 16, 18, 16), body_spacing=10
        )

    def _field_label(self, text):
        return make_field_label(self, text)

    def _numeric_card(self):
        card, body = self._card("Numerical settings")

        self.tip_years = InfoTip(
            lambda: self.tr(
                "The years come from the system's bar on the timeline in the project window, "
                "and a change here also changes the timeline. When another active system ends "
                "later, the calculation goes on until then and this system has no load in "
                "those years."
            )
        )
        body.addWidget(with_info(self._field_label("Simulation duration [years]"), self.tip_years))
        self.spin_years = QSpinBox()
        self.spin_years.setObjectName("formSpin")
        self.spin_years.setRange(1, 100)
        self.spin_years.setValue(50)  # a new plant (the timeline gives the plant's own)
        self.spin_years.setMinimumHeight(36)
        body.addWidget(self.spin_years)
        body.addWidget(field_note(self.spin_years))

        self.tip_dt = time_step_select.time_step_tip()
        body.addWidget(with_info(self._field_label("Time step [h]"), self.tip_dt))
        self.cmb_dt = time_step_select.time_step_combo()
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

        self.tip_model = model_tip()
        body.addWidget(with_info(self._field_label("Computation model"), self.tip_model))
        self.cmb_model = model_combo()
        body.addWidget(self.cmb_model)
        return card

    def _show_time_step(self, setting):
        """Select ``setting`` (``gui_adapter.time_step_setting``); note a mapped saved value."""
        time_step_select.select_hours(self.cmb_dt, setting["hours"])
        stored = setting.get("stored")
        self._dt_mapped = None if stored is None else (stored, setting["hours"])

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

    def retranslateUi(self):
        """Texts built in code (the bound labels follow by themselves)."""
        if hasattr(self, "_page_title"):
            self._set_titles()
        if hasattr(self, "cmb_dt"):
            time_step_select.retranslate_combo(self.cmb_dt)
            self._sync_dt_notes()
        if hasattr(self, "inp_dtmax"):
            self._set_placeholders()
            self._sync_soil_limit()
            self._mark_limits()
        if getattr(self, "fluid_block", None) is not None:
            self.fluid_block.retranslate()
            self._sync_reference()

    def _temp_card(self):
        card, body = self._card(
            "Fluid temperature limits",
            tip=self._temp_card_note,
        )
        self.tip_temp_card = card.info_tip
        # where T_min / T_max apply (batch P1): the captions and notes below follow it
        self.fluid_block = FluidLimitsBlock(self, self._fluid_limits_in)
        self.fluid_block.add_reference_row(body)
        self.lbl_tmin = self._reference_caption()
        self.inp_tmin, self.tip_tmin = self._limit_row(
            body, "", "°C", self._tmin_note, caption=self.lbl_tmin
        )
        self.lbl_tmax = self._reference_caption()
        self.inp_tmax, self.tip_tmax = self._limit_row(
            body, "", "°C", self._tmax_note, caption=self.lbl_tmax
        )
        self.fluid_block.reference_changed.connect(self._sync_reference)
        self._sync_reference()
        return card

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
        """The captions of T_min / T_max and the notes of the card name the chosen point; so
        does the message of a blank T_min / T_max (batch P2)."""
        self.lbl_tmin.setText(self.fluid_block.label("min"))
        self.lbl_tmax.setText(self.fluid_block.label("max"))
        for tip in (self.tip_temp_card, self.tip_tmin, self.tip_tmax):
            if tip is not None:
                tip.refresh()
        if hasattr(self, "inp_dtmax"):  # not while the cards are built
            self._mark_limits()

    def _at_outlet(self) -> bool:
        """The fluid limits apply to the BHE outlet (the default, the notes of before)."""
        block = getattr(self, "fluid_block", None)
        return block is None or block.reference() == gui_adapter.DEFAULT_FLUID_REFERENCE

    def _temp_card_note(self):
        if self._at_outlet():
            return self.tr("The results compare the fluid temperature at the borehole outlet with these limits: lines in the chart and met / not met.")
        return self.tr("The results compare the fluid temperature at the point chosen under “Limits apply to” with these limits: lines in the chart and met / not met.")

    def _tmin_note(self):
        if self._at_outlet():
            return self.tr(
                "The lowest fluid temperature at the borehole outlet (the fluid that flows back "
                "to the heat pump) over the whole run is compared with this value. While heat is "
                "extracted, the borehole inlet is colder than the outlet by load / (mass flow · "
                "c). Blank: the value of the optimization parameters; if that is empty too, the "
                "field is marked and the calculation does not start."
            )
        return self.tr("The lowest fluid temperature at the point chosen under “Limits apply to” over the whole run is compared with this value. Blank: the value of the optimization parameters; if that is empty too, the field is marked and the calculation does not start.")

    def _tmax_note(self):
        if self._at_outlet():
            return self.tr("The highest fluid temperature at the borehole outlet over the whole run is compared with this value. While heat is injected (cooling), the borehole inlet is warmer than the outlet. 15 to 20 K above the undisturbed ground temperature is usual. Blank: the value of the optimization parameters; if that is empty too, the field is marked and the calculation does not start.")
        return self.tr("The highest fluid temperature at the point chosen under “Limits apply to” over the whole run is compared with this value. 15 to 20 K above the undisturbed ground temperature is usual. Blank: the value of the optimization parameters; if that is empty too, the field is marked and the calculation does not start.")

    def _limit_row(self, body, label, unit, note=None, caption=None):
        """A limit field: blank uses the value of the optimization parameters (the
        placeholder shows it; batch P2: without one, a blank T_min / T_max is red and blocks
        Save, :meth:`_mark_limits`);
        ``note``: the text of an info icon next to the caption (:class:`InfoTip`);
        ``caption``: a caption label of the caller's instead of one for ``label``.

        ``(edit, tip)`` (``tip`` None without a ``note``).
        """
        if caption is None:
            caption = self._field_label(label)
        tip = None if note is None else InfoTip(note)
        body.addWidget(caption if tip is None else with_info(caption, tip))
        row = QHBoxLayout()
        row.setSpacing(8)
        edit = QLineEdit()
        edit.setObjectName("formInput")
        edit.setMinimumHeight(36)
        edit.textChanged.connect(self._mark_sim_fields)
        row.addWidget(edit, 1)
        unit_label = QLabel(unit)
        unit_label.setObjectName("unitLabel")
        row.addWidget(unit_label)
        body.addLayout(row)
        body.addWidget(field_note(edit))
        return edit, tip

    def _soil_limit_card(self):
        """The soil limit at the property boundary: its own check, read at the sensor
        locations without the ground temperature map."""
        card, body = self._card("Soil temperature limit")
        self.chk_soil_limit = QCheckBox()
        bind(
            self, self.chk_soil_limit, "Check the soil temperature change at the property boundary"
        )
        self.chk_soil_limit.setObjectName("formCheck")
        # the long text wraps (it set the form's minimum width)
        body.addWidget(wrap_check_row(self.chk_soil_limit))
        self.lbl_dtmax = self._field_label("Max. temperature change at the property boundary [K]")
        self.lbl_dtmax.setWordWrap(True)
        self.tip_dtmax = InfoTip(
            lambda: self.tr("The largest change of the soil temperature, warming or cooling, at the sensor locations on the property boundary (System configuration) is compared with this value: the soil may change by at most this value in either direction (±). A simulation reads it at half the borehole length at the end of the system's operation; the ground temperature map is not needed. Blank: the value of the optimization parameters, else the default.")
        )
        body.addWidget(with_info(self.lbl_dtmax, self.tip_dtmax))
        self.inp_dtmax = QLineEdit()
        self.inp_dtmax.setObjectName("formInput")
        self.inp_dtmax.setMinimumHeight(36)
        self.inp_dtmax.textChanged.connect(self._mark_sim_fields)
        body.addWidget(self.inp_dtmax)
        body.addWidget(field_note(self.inp_dtmax))
        self.lbl_area = QLabel()
        self.lbl_area.setObjectName("fieldNote")
        self.lbl_area.setProperty("state", "warn")
        self.lbl_area.setWordWrap(True)
        area = self._limit_context.get("area")
        if area == "no_area":
            bind(self, self.lbl_area, "The System configuration has no open area: the soil limit cannot be checked.")
        elif area == "outside":
            bind(
                self,
                self.lbl_area,
                "Not all boreholes lie in the open area: the soil limit cannot be checked.",
            )
        self.lbl_area.hide()
        body.addWidget(self.lbl_area)
        self._set_placeholders()
        self.chk_soil_limit.toggled.connect(self._on_soil_switch)
        return card

    def _soil_card(self):
        """The ground temperature map (display only: the limits are checked without it)."""
        card, body = self._card("Ground temperature field")

        self.chk_soil = QCheckBox()
        bind(self, self.chk_soil, "Calculate the ground temperature field")
        self.chk_soil.setObjectName("formCheck")
        self.chk_soil.setChecked(True)
        body.addWidget(wrap_check_row(self.chk_soil))

        self.tip_mesh = InfoTip(
            lambda: self.tr("Grid spacing of the ground temperature map between the boreholes, in m. Around each borehole the map adds rings of points down to the borehole wall. A finer mesh is more accurate, but slower.")
        )
        body.addWidget(with_info(self._field_label("Mesh size [m]"), self.tip_mesh))
        self.inp_coarsity = QLineEdit("2.0")
        self.inp_coarsity.setObjectName("formInput")
        self.inp_coarsity.setMinimumHeight(36)
        self.inp_coarsity.textChanged.connect(self._mark_sim_fields)
        body.addWidget(self.inp_coarsity)
        body.addWidget(field_note(self.inp_coarsity))

        self.tip_pad = InfoTip(
            lambda: self.tr("Margin of the map around the property (System configuration) and the boreholes. For display only: the limits are checked on the property boundary.")
        )
        body.addWidget(with_info(self._field_label("Visualization buffer [m]"), self.tip_pad))
        self.inp_pad = QLineEdit("30")
        self.inp_pad.setObjectName("formInput")
        self.inp_pad.setMinimumHeight(36)
        self.inp_pad.textChanged.connect(self._mark_sim_fields)
        body.addWidget(self.inp_pad)
        body.addWidget(field_note(self.inp_pad))
        return card

    def _setup_footer(self, parent_layout):
        add_dialog_footer(parent_layout, self.reject, self.save_and_close)

    def collect_state(self) -> dict:
        """Return the values currently entered in the form.

        The limit keys are written only when set (an old project saved without
        changes keeps its keys): ``T_min`` / ``T_max`` as typed when not blank (Save
        is blocked while one is not valid), ``soil_limit`` when ticked, ``dt_max``
        when it is a valid number (also while its check is off, so ticking it again
        restores it).
        """
        state = {
            "years": self.spin_years.value(),
            # seconds, as saved projects have it ("3600")
            "dt": gui_adapter.time_step_seconds_text(self.cmb_dt.currentData()),
            "model": self.cmb_model.currentData(),
            "compute_soil_field": self.chk_soil.isChecked(),
            "plot_coarsity": self.inp_coarsity.text(),
            "plot_pad": self.inp_pad.text(),
        }
        for key, edit in (("T_min", self.inp_tmin), ("T_max", self.inp_tmax)):
            if edit.text().strip():
                state[key] = edit.text().strip()
        if self.chk_soil_limit.isChecked():
            state["soil_limit"] = True
        dt_max = _limit_number(self.inp_dtmax.text())
        if dt_max is not None and 0.0 < dt_max <= DT_LIMIT_MAX:
            state["dt_max"] = self.inp_dtmax.text().strip()
        return state

    def _mark_sim_fields(self, *_):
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
        self._mark_years()
        return levels + self._mark_limits()

    # --- limits -----------------------------------------------------------
    def _fallback(self, key):
        """``(value, source)`` a blank limit field uses (optimization constraints or template)."""
        fallback = self._limit_context.get("fallback") or {}
        return fallback.get(key), (fallback.get("source") or {}).get(key)

    def _fallback_text(self, key):
        value, source = self._fallback(key)
        if value is None:
            return ""
        if source == "boundary":
            return self.tr("%1 (optimization constraints)").replace("%1", f"{value:g}")
        if key in ("t_min", "t_max"):
            # batch P2: the template's T_min / T_max is no longer used (the field is red)
            return ""
        return self.tr("%1 (default)").replace("%1", f"{value:g}")

    def _limit_needed(self, key) -> bool:
        """A blank T_min / T_max (``key`` "t_min" / "t_max") has no value to use: the
        optimization parameters have none either (batch P2, decision 17a extended: the run
        no longer takes the template's)."""
        return self._fallback(key)[1] != "boundary"

    def _fallback_used(self, key):
        """The value [°C] a blank T_min / T_max uses: the optimization parameters', else None."""
        value, source = self._fallback(key)
        return value if source == "boundary" else None

    def _set_placeholders(self):
        for edit, key in (
            (self.inp_tmin, "t_min"),
            (self.inp_tmax, "t_max"),
            (self.inp_dtmax, "dt_max"),
        ):
            edit.setPlaceholderText(self._fallback_text(key))

    def _on_soil_switch(self, *_):
        self._sync_soil_limit()
        self._mark_limits()

    def _soil_limit_on(self) -> bool:
        """The soil limit is checked (since batch 9 with or without the ground temperature map)."""
        return self.chk_soil_limit.isChecked()

    def _sync_soil_limit(self):
        """Enable the soil limit's value and the area note with its check."""
        on = self._soil_limit_on()
        self.lbl_dtmax.setEnabled(on)
        self.inp_dtmax.setEnabled(on)
        self.lbl_area.setVisible(on and self._limit_context.get("area") in ("no_area", "outside"))

    def _mark_limits(self):
        """Mark the limit fields; the levels returned block Save ("invalid").

        A blank field is fine while the optimization parameters give its value; a blank
        T_min / T_max without one is red with the template value as a hint (batch P2,
        :meth:`_limit_needed`).  The text is never rewritten.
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
            elif not raw and self._limit_needed(key):
                mark_input(edit, "invalid", str(input_rules.limit_empty_message(name, reference)))
                levels.append("invalid")
                entered[key] = None
            else:
                mark_input(edit, "", "")
                entered[key] = number
        if entered["t_min"] is not False and entered["t_max"] is not False:
            # the values used (entered, else the optimization parameters'; batch P2: never
            # the template's): T_min below T_max
            used = {
                key: value if value is not None else self._fallback_used(key)
                for key, value in entered.items()
            }
            t_min, t_max = used["t_min"], used["t_max"]
            if t_min is not None and t_max is not None and t_min >= t_max:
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
        if self._soil_limit_on() and raw and (number is None or not 0.0 < number <= DT_LIMIT_MAX):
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
        return levels

    def _mark_years(self, *_):
        """Ask for a duration while the timeline has none (an entered one is fine)."""
        confirmed = getattr(self._host, "_timeline_years_confirmed", None)
        unchanged = self.spin_years.value() == getattr(self, "duration_shown", None)
        if callable(confirmed) and confirmed() is None and unchanged:
            mark_input(self.spin_years, "invalid", self.tr("Simulation duration is not confirmed"))
        else:
            mark_input(self.spin_years, "", "")

    def load_state(self, data: dict) -> None:
        """Fill the form from a previously saved state."""
        if data.get("years"):
            try:
                years = int(float(data["years"]))
                self.spin_years.setMaximum(max(self.spin_years.maximum(), years))
                self.spin_years.setValue(years)
            except (ValueError, TypeError):
                pass
        if data.get("dt"):
            # a saved value that is not an allowed step shows the nearest one
            self._show_time_step(gui_adapter.time_step_setting({"simparams": data}))
        index = self.cmb_model.findData(data.get("model"))
        if index >= 0:
            self.cmb_model.setCurrentIndex(index)
        self.chk_soil.setChecked(bool(data.get("compute_soil_field", True)))
        if data.get("plot_coarsity"):
            self.inp_coarsity.setText(str(data["plot_coarsity"]))
        if data.get("plot_pad"):
            self.inp_pad.setText(str(data["plot_pad"]))
        # limits: shown as saved; missing or "" stays blank (the fallback is used)
        for edit, key in (
            (self.inp_tmin, "T_min"),
            (self.inp_tmax, "T_max"),
            (self.inp_dtmax, "dt_max"),
        ):
            raw = data.get(key)
            edit.setText("" if raw is None else str(raw).strip())
        self.chk_soil_limit.setChecked(bool(data.get("soil_limit", False)))
        self._sync_soil_limit()

    def form_state(self):
        """What a close compares (``GuardedForm``): the form's state and the system's fluid
        limits entry (:class:`FluidLimitsBlock`, saved by the system page)."""
        return self.collect_state(), self.fluid_block.state()

    def fluid_limit_changes(self):
        """The entry ``array_states["fluid_limits"]`` the system page saves after Save, None
        when nothing is to be written (:meth:`FluidLimitsBlock.changes`)."""
        return self.fluid_block.changes()

    def save_and_close(self) -> None:
        """Save the simulation parameters when every number is valid."""
        levels = self._mark_sim_fields()
        if any(levels):
            return
        state = self.collect_state()
        self.data_saved.emit(state)
        self._form_snapshot = state
        self.take_snapshot()  # what is shown is saved now
        self.accept()
