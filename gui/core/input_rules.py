# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The input rules of the GUI (batch P1): one table of what each input may hold, used by the
forms, the project summary, the cards of a system page and the strict check at the start of
every run set-up (``gui_adapter``).

Before batch P1 every consumer had its own rules: the run set-up replaced a text such as
"sgsdf" in a BHE field by the template value without a word (PE-05, PE-06, PE-07, ROB-14,
ROB-16), the summary showed such a BHE section as OK, and a load profile of zeros, two layers
ending at the same depth or two boreholes at the same place were calculated (ROB-08, ROB-12,
ROB-06).  Now:

* :data:`RULES` holds one :class:`FieldRule` per input field (key = where the value is stored
  in a system's ``array_states``, e.g. ``"ews.grout.Wärmekapazität"``): label, unit, required,
  hard limits (outside: an error that blocks the calculation), a typical range of
  ``data/plausibility_ranges.json`` (outside: a warning) and a unit hint (mW/m² typed as
  W/m², Kelvin typed as °C, kJ typed as MJ).  The hard limits of grout and fluid are those of
  the library (``db_manager.GROUT_LIMITS`` / ``FLUID_LIMITS`` / ``FREEZING_POINT_LIMITS``).
* :func:`check_field` checks one typed text (a form marks the field with it).
* :func:`check_plant` checks the stored inputs of a BHE system: every field rule plus the
  rules that combine fields (wall thickness, pipes in the borehole, overlapping BHEs, BHEs
  closer than d_min by :func:`close_bhe_policy`, a load of zeros, layer depths, the
  flow by its flow option, the groundwater).  The window functions
  (:func:`subsurface_findings`, :func:`ews_findings`, :func:`config_findings`,
  :func:`demand_findings`, :func:`optimization_findings`) give the part of one window.
* A :class:`Finding` is an ``"error"`` (blocks the calculation) or a ``"warning"``.  A blank
  field that the template once filled (grout c / ρ, the fluid properties, the volume flow)
  is an error of kind ``"empty"`` that gives the template value as a hint ("Grout density
  is empty. Please enter a value (template value: …)."; owner's decision 17a, 5 Dec 2026:
  before, a warning and the run took the template value); a value outside its typical range
  a warning of kind ``"soft"`` (the project summary takes those from
  :mod:`gui.core.plausibility`, so it asks with ``soft=False``).

Stored states: the window functions do not check a window that was never saved (its dict is
missing or empty; the summary says "not recorded"); a missing key of a saved window counts as
blank.  Batch P2 (decision 17a extended): :func:`check_plant`, and so the run set-up, refuses
a Subsurface or BHE window that was never saved and, for an optimization, Optimization
parameters that were never saved (:func:`unsaved_findings`; before, the run took the template
for the whole window), and fluid limits T_min / T_max without a value
(:func:`limit_findings`; before, the template's 0 / 38 °C).  A negative groundwater velocity
stored by an older project is no error here (the Subsurface form converts it, unit U15; the
run reverses the direction); typed into a form it is (:func:`check_field`).

Qt-free apart from the translations (context "InputRules"); the texts are
``backend.i18n.UiText`` so a run note made from them can be shown in another language.  The
groundwater classes come from ``backend.validation`` (unit U2).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable, Optional

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from backend import validation
from backend.adapters import params_builder
from backend.i18n import as_ui_text, ui_join
from backend.models import fluid_reference
from gui.core import db_manager, demand_model, geo, gui_adapter
from gui.core.numbers import EMPTY, INVALID, parse_number

_CONTEXT = "InputRules"

#: policies (no user setting since batch P3; always the default): BHEs closer than the BHE distance
#: d_min (but not overlapping) are a warning ("warn"), a warning the start asks about
#: ("confirm", the default) or an error ("block").  Overlapping BHEs are always an error.
CLOSE_BHE_POLICIES = ("warn", "confirm", "block")
DEFAULT_CLOSE_BHE_POLICY = "confirm"

#: the overlapping pairs named one by one (the rest: "… and %1 more")
OVERLAP_PAIRS_SHOWN = 5
#: the pairs below d_min named in the text (the rest: " …")
CLOSE_PAIRS_SHOWN = 10
#: the borehole diameter [m] when neither the BHE window nor the template gives one
DEFAULT_BOREHOLE_DIAMETER_M = 0.152


def _tr(text: str) -> str:
    """``text`` in the app language as a ``UiText`` (context "InputRules")."""
    return as_ui_text(QCoreApplication.translate("InputRules", text), text, _CONTEXT)


#: the windows of the findings (the strict check names them in front of the field)
WINDOWS = {
    "ews": QT_TRANSLATE_NOOP("InputRules", "BHE window"),
    "subsurface": QT_TRANSLATE_NOOP("InputRules", "Subsurface window"),
    "config": QT_TRANSLATE_NOOP("InputRules", "System configuration"),
    "demand": QT_TRANSLATE_NOOP("InputRules", "Heating / cooling demand window"),
    "optimization": QT_TRANSLATE_NOOP("InputRules", "Optimization parameters"),
    "simparams": QT_TRANSLATE_NOOP("InputRules", "Simulation parameters"),
}

# the field messages (QT_TRANSLATE_NOOP: translated where they are used)
MSG_NOT_NUMBER = QT_TRANSLATE_NOOP("InputRules", "Not a number")
MSG_MISSING = QT_TRANSLATE_NOOP("InputRules", "Value is missing")
MSG_POSITIVE = QT_TRANSLATE_NOOP("InputRules", "Must be greater than 0")
MSG_BETWEEN = QT_TRANSLATE_NOOP("InputRules", "Must be between %1 and %2 %3")
MSG_POSITIVE_AT_MOST = QT_TRANSLATE_NOOP("InputRules", "Must be greater than 0 and at most %1 %2")
MSG_AT_LEAST = QT_TRANSLATE_NOOP("InputRules", "Must be at least %1 %2")
MSG_AT_MOST = QT_TRANSLATE_NOOP("InputRules", "Must be at most %1 %2")
MSG_NEGATIVE_VELOCITY = QT_TRANSLATE_NOOP("InputRules", "The velocity must be 0 or positive. For flow in the opposite direction, add 180° to the direction.")

# the windows that were never saved (batch P2, :func:`unsaved_findings`): the project
# summary's own texts (context "ProjectSummary"), so the set-up box and the summary read the
# same
_SUMMARY_CONTEXT = "ProjectSummary"
MSG_SUBSURFACE_UNSAVED = QT_TRANSLATE_NOOP("ProjectSummary", "Subsurface is not recorded")
MSG_EWS_UNSAVED = QT_TRANSLATE_NOOP("ProjectSummary", "BHE is not recorded")
MSG_OPTIMIZATION_UNSAVED = QT_TRANSLATE_NOOP("ProjectSummary", "Optimization is selected, but not saved")


# ----------------------------------------------------------------------
# Findings and rules
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class Finding:
    """One problem of an input.

    ``level`` "error" (blocks the calculation) or "warning"; ``window`` a key of
    :data:`WINDOWS`; ``field`` the rule key (:data:`RULES`) or the name of a combined rule
    ("ews.geometry", "config.overlap", "config.d_min_pairs", "demand.zero",
    "subsurface.layer_depths", "subsurface.layer_values", "subsurface.unsaved",
    "limits.T_min", ...); ``text`` the message
    (translated); ``plant`` the BHE system's name when known.  ``label`` the field's
    translated name ("" for a message that is a whole sentence), ``value`` the text as typed
    or stored ("" when not shown), ``kind``: "missing", "empty" (a blank field the template
    once filled; the text names the field and the template value), "unsaved" (a window that
    was never saved, batch P2), "invalid", "range",
    "negative", "soft", "groundwater", "info" or the combined rule's ("geometry",
    "overlap", "close", "zero", "layers", "layer_values"); ``pairs``: the BHE pairs of
    "overlap" / "close" (``(name_a, name_b, metres)``).
    """

    level: str
    window: str
    field: str
    text: str
    plant: Optional[str] = None
    label: str = ""
    value: str = ""
    kind: str = ""
    pairs: tuple = ()

    @property
    def is_error(self) -> bool:
        """The finding blocks the calculation."""
        return self.level == "error"

    def short(self) -> str:
        """``"Grout heat capacity: Not a number"`` (a card line); the message alone when it is
        a whole sentence."""
        if not self.label:
            return self.text
        return ui_join(": ", [self.label, self.text])

    def line(self) -> str:
        """The line of the strict check: ``"BHE window – Grout heat capacity: Not a number
        (“sgsdf”)"``; the message alone when it is a whole sentence, after its window for a
        blank field (``"BHE window – Grout density is empty. Please enter a value …"``)."""
        if not self.label:
            if self.kind == "empty" and self.window in WINDOWS:
                return ui_join(" – ", [_tr(WINDOWS[self.window]), self.text])
            return self.text
        window = _tr(WINDOWS.get(self.window, self.window)) if self.window else ""
        quoted = bool(self.value) and self.kind == "invalid"
        text = _tr("%1 – %2: %3 (“%4”)") if quoted else _tr("%1 – %2: %3")
        text = text.replace("%1", window).replace("%2", self.label).replace("%3", self.text)
        # the typed text last: a "%1" in it stays as typed
        return text.replace("%4", self.value) if quoted else text


@dataclass(frozen=True)
class FieldRule:
    """What one input field may hold.

    ``key`` where the value is stored (``"ews.grout.Wärmekapazität"``: ``array_states["ews"]
    ["grout"]["Wärmekapazität"]``; layer values ``"layer.depth"`` / ``"layer.lambda"`` /
    ``"layer.cv"``); ``label`` / ``unit`` as the windows name them (English source texts);
    ``required``: blank is an error "Value is missing" (else, when the template has a
    value, ``template``, an error that names it: :func:`empty_message`); ``hard``
    ``(min, max)`` (None: no bound; outside: an error) with ``hard_open`` ``(exclusive min,
    exclusive max)``; ``soft_key`` the key of ``data/plausibility_ranges.json`` (outside: a
    warning; ``soft_zero`` 0 is exempt); ``hint(value)`` a unit hint ("" when none) used as
    the message of a value outside the hard limits; ``window`` a key of :data:`WINDOWS`;
    ``convert`` turns the number into the unit of the limits (the viscosity of the library
    in Pa·s); ``template`` ``(flat key of the template, factor to the shown unit)``;
    ``special`` "velocity", "darcy" or "direction".
    """

    key: str
    label: str
    unit: str
    required: bool
    hard: tuple = (None, None)
    hard_open: tuple = (False, False)
    soft_key: Optional[str] = None
    hint: Optional[Callable[[float], str]] = None
    window: str = ""
    convert: Optional[Callable[[float], float]] = None
    template: Optional[tuple] = None
    soft_zero: bool = False
    special: str = ""
    path: tuple = field(default=(), compare=False)

    def stored(self, states):
        """The raw value of this field in ``states`` (None when the path is missing)."""
        node = states or {}
        for part in self.path:
            if not isinstance(node, dict):
                return None
            node = node.get(part)
        return node


def _qgeo_hint(value: float) -> str:
    """qGEO typed in mW/m²."""
    if value < 1.0:
        return ""
    return (
        _tr("The heat flow is entered in W/m². %1 W/m² is far above any natural value – did you mean %2 W/m² (= %1 mW/m²)?")
        .replace("%1", f"{value:g}")
        .replace("%2", f"{value / 1000.0:g}")
    )


def _kelvin_hint(value: float) -> str:
    """T0 typed in Kelvin."""
    if value <= 200.0:
        return ""
    return (
        _tr("The ground temperature is entered in °C. %1 looks like Kelvin (= %2 °C).")
        .replace("%1", f"{value:g}")
        .replace("%2", f"{value - 273.15:.4g}")
    )


def _cv_hint(value: float) -> str:
    """A layer cᵥ typed in kJ or J per m³ and K."""
    if value < 100.0:
        return ""
    unit, factor = ("J/(m³·K)", 1e-6) if value >= 1e5 else ("kJ/(m³·K)", 1e-3)
    return (
        _tr("The heat capacity is entered in MJ/(m³·K). %1 looks like a value in %2 (= %3 MJ/(m³·K)).")
        .replace("%1", f"{value:g}")
        .replace("%2", unit)
        .replace("%3", f"{value * factor:.4g}")
    )


def _pa_s_to_mpa_s(value: float) -> float:
    """A viscosity below 0.1 is a library value in Pa·s (as the run reads it)."""
    return value * 1000.0 if 0.0 < value < 0.1 else value


def _rule(key, label, unit, required, window, **kwargs) -> FieldRule:
    path = tuple(key.split(".")) if not key.startswith("layer.") else ()
    return FieldRule(key, label, unit, required, window=window, path=path, **kwargs)


_GL = db_manager.GROUT_LIMITS
_FL = db_manager.FLUID_LIMITS
_POS = {"hard": (0.0, None), "hard_open": (True, False)}

#: the field rules (see the module doc), by key
RULES = {
    rule.key: rule
    for rule in (
        # BHE window: geometry (every field required, as the window refuses a blank one)
        _rule("ews.ews.Außendurchmesser", QT_TRANSLATE_NOOP("InputRules", "Outside diameter"), "mm", True, "ews", **_POS),
        _rule("ews.ews.Wandstärke", QT_TRANSLATE_NOOP("InputRules", "Pipe wall thickness"), "mm", True, "ews", **_POS),
        _rule("ews.ews.Mittenabstand U-Rohr", QT_TRANSLATE_NOOP("InputRules", "Pipe distance"), "mm", True, "ews", **_POS),
        _rule("ews.ews.Wärmeleitfähigkeit", QT_TRANSLATE_NOOP("InputRules", "Pipe thermal conductivity"), "W/(m·K)", True, "ews", **_POS),
        _rule("ews.ews.Bohrlochdurchmesser", QT_TRANSLATE_NOOP("InputRules", "Borehole diameter"), "mm", True, "ews",
              hard=(50.0, 400.0), soft_key="bore_diameter"),
        # grout: λ required; c and ρ blank: an error that names the template's volumetric
        # heat capacity c · ρ [MJ/(m³·K)] (decision 17a; GROUT_PAIR)
        _rule("ews.grout.Wärmeleitfähigkeit", QT_TRANSLATE_NOOP("InputRules", "Grout thermal conductivity"), "W/(m·K)", True, "ews",
              hard=_GL["waermeleitfaehigkeit"], soft_key="grout_lambda"),
        _rule("ews.grout.Wärmekapazität", QT_TRANSLATE_NOOP("InputRules", "Grout heat capacity"), "J/(kg·K)", False, "ews",
              hard=_GL["waermekapazitaet"], soft_key="grout_cp",
              template=("volumetric_heat_capacity_grout", 1e-6)),
        _rule("ews.grout.Dichte", QT_TRANSLATE_NOOP("InputRules", "Grout density"), "kg/m³", False, "ews",
              hard=_GL["dichte"], soft_key="grout_density",
              template=("volumetric_heat_capacity_grout", 1e-6)),
        # fluid: blank -> an error that names the template's value (decision 17a)
        _rule("ews.fluid.Wärmeleitfähigkeit", QT_TRANSLATE_NOOP("InputRules", "Fluid thermal conductivity"), "W/(m·K)", False, "ews",
              hard=_FL["waermeleitfaehigkeit"], soft_key="fluid_lambda",
              template=("thermal_conductivity_fluid", 1.0)),
        _rule("ews.fluid.Wärmekapazität", QT_TRANSLATE_NOOP("InputRules", "Fluid heat capacity"), "J/(kg·K)", False, "ews",
              hard=_FL["waermekapazitaet"], soft_key="fluid_cp",
              template=("specific_heat_capacity_fluid", 1.0)),
        _rule("ews.fluid.Dichte", QT_TRANSLATE_NOOP("InputRules", "Fluid density"), "kg/m³", False, "ews",
              hard=_FL["dichte"], soft_key="fluid_density", template=("density_fluid", 1.0)),
        _rule("ews.fluid.Viskosität", QT_TRANSLATE_NOOP("InputRules", "Fluid viscosity"), "mPa·s", False, "ews",
              hard=(_FL["viskositaet"][0] * 1000.0, _FL["viskositaet"][1] * 1000.0),
              soft_key="fluid_viscosity",
              convert=_pa_s_to_mpa_s, template=("viscosity_fluid", 1000.0)),
        _rule("ews.fluid.Gefrierpunkt", QT_TRANSLATE_NOOP("InputRules", "Freezing point"), "°C", False, "ews",
              hard=db_manager.FREEZING_POINT_LIMITS),
        # flow (heat carrier – thermodynamics), by the flow option (ews_findings)
        _rule("ews.thermo.volumenstrom", QT_TRANSLATE_NOOP("InputRules", "Volume flow"), "m³/h", False, "ews",
              hard=(0.0, 20.0), hard_open=(True, False)),
        # the same field under the flow option "for the borehole field" (pro_anlage): the total
        # of the field, > 0 (the 20 m³/h per borehole: _flow_findings with the borehole count)
        FieldRule("ews.thermo.volumenstrom_anlage", QT_TRANSLATE_NOOP("InputRules", "Volume flow"), "m³/h",
                  False, window="ews", path=("ews", "thermo", "volumenstrom"), **_POS),
        _rule("ews.thermo.spreizung", QT_TRANSLATE_NOOP("InputRules", "Temperature spread (heating)"), "K", True, "ews",
              hard=(0.0, 30.0), hard_open=(True, False)),
        _rule("ews.thermo.spreizung_kuehlen", QT_TRANSLATE_NOOP("InputRules", "Temperature spread (cooling)"), "K", False, "ews",
              hard=(None, 30.0)),
        _rule("ews.thermo.min_volumenstrom", QT_TRANSLATE_NOOP("InputRules", "Minimum flow"), "%", False, "ews",
              hard=(0.0, 100.0), hard_open=(True, False)),
        # Subsurface window: the ground temperature
        _rule("subsurface.t0", QT_TRANSLATE_NOOP("InputRules", "Undisturbed ground temperature T0"), "°C", True, "subsurface",
              hard=(0.0, 40.0), soft_key="t0", hint=_kelvin_hint),
        _rule("subsurface.qgeo", QT_TRANSLATE_NOOP("InputRules", "Geothermal heat flux qGEO"), "W/m²", True, "subsurface",
              hard=(0.0, 0.5), soft_key="qgeo", soft_zero=True, hint=_qgeo_hint),
        # groundwater (required while it is ticked)
        _rule("subsurface.adv_velocity", QT_TRANSLATE_NOOP("InputRules", "Groundwater velocity v"), "m/s", True, "subsurface",
              special="velocity"),
        _rule("subsurface.adv_darcy_velocity", QT_TRANSLATE_NOOP("InputRules", "Darcy velocity q"), "m/s", False, "subsurface",
              special="darcy"),
        _rule("subsurface.adv_direction_deg", QT_TRANSLATE_NOOP("InputRules", "Flow direction"), "°", True, "subsurface",
              special="direction"),
        _rule("subsurface.adv_kf", QT_TRANSLATE_NOOP("InputRules", "Hydraulic conductivity k_f"), "m/s", False, "subsurface",
              hard=(0.0, 1.0), soft_key="kf"),
        _rule("subsurface.adv_hydraulic_gradient", QT_TRANSLATE_NOOP("InputRules", "Hydraulic gradient i"), "", False, "subsurface",
              hard=(0.0, 1.0), soft_key="hydraulic_gradient"),
        # the layer table (rows [bottom depth, material, λ, cᵥ]; blank λ / cᵥ: the library's)
        _rule("layer.depth", QT_TRANSLATE_NOOP("InputRules", "Bottom depth"), "m", True, "subsurface", **_POS),
        _rule("layer.lambda", QT_TRANSLATE_NOOP("InputRules", "Thermal conductivity λ"), "W/(m·K)", False, "subsurface",
              hard=(0.1, 10.0), soft_key="soil_lambda"),
        _rule("layer.cv", QT_TRANSLATE_NOOP("InputRules", "Volumetric heat capacity cᵥ"), "MJ/(m³·K)", False, "subsurface",
              hard=(0.3, 5.0), soft_key="soil_cv", hint=_cv_hint),
        # System configuration and optimization parameters
        _rule("config.depth", QT_TRANSLATE_NOOP("InputRules", "Borehole depth"), "m", True, "config",
              soft_key="borehole_depth", **_POS),
        _rule("boundary.d_min", QT_TRANSLATE_NOOP("InputRules", "BHE distance d_min"), "m", False, "config",
              soft_key="d_min", **_POS),
        _rule("optimization.l_min", QT_TRANSLATE_NOOP("InputRules", "Min. depth"), "m", False, "optimization",
              soft_key="borehole_depth", **_POS),
        _rule("optimization.l_max", QT_TRANSLATE_NOOP("InputRules", "Max. depth"), "m", False, "optimization",
              soft_key="borehole_depth", **_POS),
    )
}

#: the geometry fields of the BHE window (keys of ``ews["ews"]``)
GEOMETRY_FIELDS = (
    "Außendurchmesser",
    "Wandstärke",
    "Mittenabstand U-Rohr",
    "Wärmeleitfähigkeit",
    "Bohrlochdurchmesser",
)
#: the grout and fluid fields (keys of ``ews["grout"]`` / ``ews["fluid"]``)
GROUT_FIELDS = ("Wärmeleitfähigkeit", "Wärmekapazität", "Dichte")
#: the grout heat capacity and density: the template has one value for both, the volumetric
#: heat capacity c · ρ, so a blank pair gives one message (:func:`ews_findings`)
GROUT_PAIR = ("ews.grout.Wärmekapazität", "ews.grout.Dichte")
#: the volume flow per borehole and per borehole field (blank: :func:`flow_empty_message`)
FLOW_RULES = ("ews.thermo.volumenstrom", "ews.thermo.volumenstrom_anlage")
FLUID_FIELDS = ("Wärmeleitfähigkeit", "Wärmekapazität", "Dichte", "Viskosität", "Gefrierpunkt")
#: the groundwater keys that are information only (no run reads them)
GROUNDWATER_INFO_RULES = (
    "subsurface.adv_darcy_velocity",
    "subsurface.adv_kf",
    "subsurface.adv_hydraulic_gradient",
)


def rule_label(key: str) -> str:
    """The translated label of the rule ``key`` (the key itself when there is none)."""
    rule = RULES.get(key)
    return _tr(rule.label) if rule is not None else key


# ----------------------------------------------------------------------
# Helpers: backend.validation (U2), the typical ranges (lazily), the template
# ----------------------------------------------------------------------
def velocity_limit() -> float:
    """The highest groundwater velocity [m/s] the model accepts (``backend.validation.V_BLOCK``)."""
    return float(validation.V_BLOCK)


def _soft_note(key, value) -> str:
    """The note of :func:`gui.core.plausibility.check` ("" when typical or no range)."""
    if not key:
        return ""
    # pylint: disable-next=import-outside-toplevel  # plausibility imports Qt widgets
    from gui.core import plausibility

    return plausibility.check(key, value)


@lru_cache(maxsize=1)
def _template_flat() -> dict:
    """The default template, flat and in SI units (read once)."""
    return params_builder.flatten_parameters(gui_adapter.default_parameters())


def template_value(rule: FieldRule) -> Optional[float]:
    """The template's value of ``rule`` in its shown unit; None when it has none."""
    if rule.template is None:
        return None
    try:
        return float(_template_flat()[rule.template[0]]) * float(rule.template[1])
    except (KeyError, TypeError, ValueError):
        return None


def empty_message(rule: FieldRule) -> str:
    """The error of a blank field that the template once filled (owner's decision 17a: the
    calculation no longer takes the template value; the message gives it as a hint):
    "Fluid density is empty. Please enter a value (template value: 1026 kg/m³)."; for the
    grout heat capacity or density the template's c · ρ; for the volume flow
    :func:`flow_empty_message`.  "" when the template has no value for ``rule`` (such a
    blank field is allowed)."""
    if rule.key in FLOW_RULES:
        return flow_empty_message()
    value = template_value(rule)
    if value is None:
        return ""
    if rule.key in GROUT_PAIR:
        text = _tr("%1 is empty. Please enter a value (template value: c · ρ = %2 MJ/(m³·K)).")
        return text.replace("%1", _tr(rule.label)).replace("%2", f"{value:.4g}")
    return (
        _tr("%1 is empty. Please enter a value (template value: %2 %3).")
        .replace("%1", _tr(rule.label))
        .replace("%2", f"{value:.4g}")
        .replace("%3", rule.unit)
    )


def _grout_empty_message(blank_rules) -> str:
    """The one error of a blank grout heat capacity and / or density (:data:`GROUT_PAIR`):
    the template has one volumetric heat capacity c · ρ for both."""
    if len(blank_rules) == 1:
        return empty_message(blank_rules[0])
    value = template_value(blank_rules[0])
    if value is None:
        return ""
    return (
        _tr("Grout heat capacity and density are empty. Please enter both values (template value: c · ρ = %1 MJ/(m³·K)).")
        .replace("%1", f"{value:.4g}")
    )


def flow_template_m3h() -> float:
    """The template's volume flow per borehole [m³/h] (``gui_adapter.flow_rate_from_state``
    of a BHE window that was never saved, at the template's density; a run refuses such a
    window since batch P2, :func:`unsaved_findings`): the hint of :func:`flow_empty_message`."""
    per_kg_s = float(gui_adapter.flow_rate_from_state({}, 1)[0])
    return per_kg_s / float(_template_flat()["density_fluid"]) * 3600.0


def flow_empty_message(per_m3h=None) -> str:
    """The error of a blank volume flow (decision 17a): "Volume flow is empty. Please enter a
    value (template value: 1.45 m³/h per borehole)."; the form, the summary, the card and the
    run set-up show this text.  ``per_m3h``: :func:`flow_template_m3h` when already known
    (the BHE window reads it once)."""
    per = flow_template_m3h() if per_m3h is None else float(per_m3h)
    return (
        _tr("Volume flow is empty. Please enter a value (template value: %1 m³/h per borehole).")
        .replace("%1", f"{per:.2f}")
    )


#: the fluid limits a run needs (batch P2, decision 17a extended): (stored key in
#: ``simparams`` / ``boundary``, label kind of ``backend.models.fluid_reference.label``)
LIMIT_FIELDS = (("T_min", "min"), ("T_max", "max"))
_LIMIT_RESULT_KEYS = {"T_min": "t_min", "T_max": "t_max"}


def limit_template(key) -> Optional[float]:
    """The template's value of the fluid limit ``key`` ("T_min" / "T_max") [°C], 0 / 38
    (``gui_adapter.plant_limits`` without inputs); None when the template has none.  Only
    the hint of :func:`limit_empty_message`: a run no longer takes it."""
    return gui_adapter.plant_limits({}, "opt").get(_LIMIT_RESULT_KEYS[key])


def limit_empty_message(key, reference=None) -> str:
    """The error of a fluid limit ``key`` ("T_min" / "T_max") without a value: "Min. fluid
    temperature at the BHE outlet (heat pump inlet) is empty. Please enter a value (template
    value: 0 °C)."  The caption names the point the limits apply to (``reference``: "outlet",
    "inlet" or "mean"; None: the BHE outlet), as the limit forms do.  The forms, the
    summary, the cards and the run set-up show this text."""
    kind = dict(LIMIT_FIELDS)[key]
    value = limit_template(key)
    return (
        _tr("%1 is empty. Please enter a value (template value: %2 %3).")
        .replace("%1", str(fluid_reference.label(reference, kind)))
        .replace("%2", "—" if value is None else f"{value:g}")
        .replace("%3", "°C")
    )


# ----------------------------------------------------------------------
# One value
# ----------------------------------------------------------------------
def _fmt(value) -> str:
    return f"{value:g}"


def range_problem(rule: FieldRule, value: float) -> str:
    """The message when ``value`` (in the rule's unit) lies outside the hard limits, else ""."""
    low, high = rule.hard
    open_low, open_high = rule.hard_open
    too_low = low is not None and (value <= low if open_low else value < low)
    too_high = high is not None and (value >= high if open_high else value > high)
    if not (too_low or too_high):
        return ""
    hint = rule.hint(value) if rule.hint is not None else ""
    if hint:
        return hint
    unit = rule.unit
    if low is not None and open_low and low == 0.0:
        if high is None:
            return _tr(MSG_POSITIVE)
        return _tr(MSG_POSITIVE_AT_MOST).replace("%1", _fmt(high)).replace("%2", unit).strip()
    if low is not None and high is not None:
        return (
            _tr(MSG_BETWEEN).replace("%1", _fmt(low)).replace("%2", _fmt(high)).replace("%3", unit)
        ).strip()
    if low is not None:
        return _tr(MSG_AT_LEAST).replace("%1", _fmt(low)).replace("%2", unit).strip()
    return _tr(MSG_AT_MOST).replace("%1", _fmt(high)).replace("%2", unit).strip()


def _finding(rule, level, text, *, value="", kind="", label=None, field_key=None) -> Finding:
    return Finding(
        level=level,
        window=rule.window,
        field=field_key or rule.key,
        text=text,
        label=_tr(rule.label) if label is None else label,
        value=str(value) if value is not None else "",
        kind=kind,
    )


def _velocity_findings(rule, number, raw, *, typed, soil=None) -> list:
    """The groundwater velocity (``special`` "velocity") or the Darcy velocity ("darcy")."""
    if number < 0 and typed:
        return [_finding(rule, "error", _tr(MSG_NEGATIVE_VELOCITY), value=raw, kind="negative")]
    if number < 0 and rule.special == "darcy":
        return []  # information only, as stored by an older project
    magnitude = abs(number)
    limit = velocity_limit()
    if rule.special == "darcy":
        if magnitude > limit:
            text = _tr(MSG_BETWEEN).replace("%1", "0").replace("%2", _fmt(limit)).replace("%3", rule.unit)
            return [_finding(rule, "error", text, value=raw, kind="range")]
        return []
    soil = soil or {}
    try:
        found = validation.groundwater_plausibility(
            magnitude,
            cv_ground=soil.get("cv_ground"),
            alpha=soil.get("alpha"),
            rb=soil.get("rb"),
        )
        level, text = int(found.level), found.text or ""
    except (AttributeError, TypeError, ValueError):
        level, text = None, ""
    if level is not None and level >= 3 and text:
        return [_finding(rule, "error", text, value=raw, kind="range")]
    if level is not None and level >= 1 and text:
        return [_finding(rule, "warning", text, value=raw, kind="groundwater")]
    if magnitude > limit:
        text = _tr(MSG_BETWEEN).replace("%1", "0").replace("%2", _fmt(limit)).replace("%3", rule.unit)
        return [_finding(rule, "error", text, value=raw, kind="range")]
    return []


def value_findings(rule: FieldRule, raw, *, typed=False, soft=True, template=True, soil=None,
                   required=None) -> list:
    """The findings of one value ``raw`` of the field ``rule``.

    ``typed``: as typed into a form (a negative velocity is an error); ``soft``: include the
    typical range; ``template``: a blank optional field with a template value is an error
    that names it (:func:`empty_message`, kind "empty"; decision 17a), False: allowed;
    ``soil``: ``{"cv_ground", "alpha", "rb"}`` for the groundwater classes; ``required``:
    overrides the rule's (a field required only under a flow option)."""
    required = rule.required if required is None else required
    number, status = parse_number(raw)
    if status == EMPTY:
        if required:
            return [_finding(rule, "error", _tr(MSG_MISSING), kind="missing")]
        text = empty_message(rule) if template else ""
        return [_finding(rule, "error", text, kind="empty", label="")] if text else []
    if status == INVALID:
        return [_finding(rule, "error", _tr(MSG_NOT_NUMBER), value=raw, kind="invalid")]
    if rule.special in ("velocity", "darcy"):
        return _velocity_findings(rule, number, raw, typed=typed, soil=soil)
    if rule.special == "direction":
        return []
    if rule.convert is not None:
        number = rule.convert(number)
    problem = range_problem(rule, number)
    if problem:
        return [_finding(rule, "error", problem, value=raw, kind="range")]
    if soft and not (rule.soft_zero and number == 0.0):
        note = _soft_note(rule.soft_key, number)
        if note:
            return [_finding(rule, "warning", note, value=raw, kind="soft")]
    return []


def check_field(rule_key: str, text, *, soil=None, required=None) -> Optional[Finding]:
    """The finding of the text ``text`` typed into the field ``rule_key`` (a key of
    :data:`RULES`): an error ('Not a number', 'Value is missing', '… is empty. Please enter
    a value (template value: …).', 'Must be greater than 0', 'Must be between %1 and %2 %3',
    a unit hint, the negative velocity), else a warning ('Unusual value: typical …', the
    groundwater classes), else None.  ``soil`` / ``required``: see :func:`value_findings`.
    KeyError for an unknown key."""
    rule = RULES[rule_key]
    found = value_findings(rule, text, typed=True, soil=soil, required=required)
    errors = [f for f in found if f.is_error]
    return (errors or found or [None])[0]


# ----------------------------------------------------------------------
# Helpers of a system
# ----------------------------------------------------------------------
def _template_length_m(text) -> Optional[float]:
    parts = str(text or "").split()
    number = parse_number(parts[0])[0] if parts else None
    factor = {"mm": 1e-3, "cm": 1e-2, "m": 1.0}.get(parts[1] if len(parts) > 1 else "mm")
    if number is None or factor is None or number <= 0:
        return None
    return number * factor


def borehole_diameter_m(states) -> float:
    """The borehole diameter [m] of a system: the BHE window's (``Bohrlochdurchmesser`` in
    mm), else the template's ``borehole_diameter``, else 0.152 m."""
    geom = (((states or {}).get("ews") or {}).get("ews")) or {}
    value = parse_number(geom.get("Bohrlochdurchmesser") if isinstance(geom, dict) else None)[0]
    if value is not None and value > 0:
        return value / 1000.0
    bhe = gui_adapter.default_parameters().get("bhe") or {}
    template = _template_length_m(bhe.get("borehole_diameter"))
    return template if template is not None else DEFAULT_BOREHOLE_DIAMETER_M


def close_bhe_policy(policy=None) -> str:
    """``policy`` when it is one of :data:`CLOSE_BHE_POLICIES`, else the default "confirm".
    Batch P3: no user setting any more; a stored ``close_bhe_policy`` is ignored."""
    if policy in CLOSE_BHE_POLICIES:
        return policy
    return DEFAULT_CLOSE_BHE_POLICY


def run_role(states, role=None) -> str:
    """"opt" or "sim": ``role``, else the system's ticks (Optimization wins, as in a run)."""
    if role in ("sim", "opt"):
        return role
    options = (states or {}).get("options") or {}
    return "opt" if options.get("optimierung") else "sim"


def is_system_design(states, role=None) -> bool:
    """The system's run places its BHEs itself (an optimization that is not a length
    optimization)."""
    return run_role(states, role) == "opt" and not gui_adapter.is_length_goal(
        (states or {}).get("optimization")
    )


def given_points(config, states=None, role=None) -> list:
    """``[(name, lat, lon)]``: the BHEs whose position the run keeps: every row of the BHE
    table with numeric coordinates; for a system design (``states`` / ``role``) only the
    pilot BHEs (the optimizer places the others)."""
    pilots_only = states is not None and is_system_design(states, role)
    points = []
    for row in (config or {}).get("table_data") or []:
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            continue
        lat, lat_status = parse_number(row[1])
        lon, lon_status = parse_number(row[2])
        if lat_status or lon_status:
            continue
        if pilots_only and not gui_adapter.is_pilot_row(row):
            continue
        points.append((str(row[0]), lat, lon))
    return points


def pairs_below(config, distance, states=None, role=None) -> list:
    """``[(name_a, name_b, metres)]``: the pairs of :func:`given_points` closer than
    ``distance`` [m] (``geo.close_pairs``: closest first, with the tolerance of the System
    configuration); [] for a distance that is not > 0."""
    return geo.close_pairs(given_points(config, states, role), distance)


def overlap_pairs(states, role=None) -> list:
    """The pairs of given BHEs closer than the borehole diameter (:func:`borehole_diameter_m`)."""
    states = states or {}
    return pairs_below(states.get("config") or {}, borehole_diameter_m(states), states, role)


def close_pairs(states, role=None) -> tuple:
    """``(d_min [m], pairs)``: the pairs of given BHEs closer than the BHE distance d_min
    (``gui_adapter.plant_limits``) that do not overlap; ``(None, [])`` without a d_min."""
    states = states or {}
    d_min = gui_adapter.plant_limits(states, "opt").get("d_min")
    if d_min is None:
        return None, []
    overlapping = {(a, b) for a, b, _d in overlap_pairs(states, role)}
    pairs = [
        p for p in pairs_below(states.get("config") or {}, d_min, states, role)
        if (p[0], p[1]) not in overlapping
    ]
    return d_min, pairs


def pairs_text(pairs, shown=CLOSE_PAIRS_SHOWN) -> str:
    """``"BHE-1–BHE-2 (3.00 m), …"``: the first ``shown`` pairs."""
    text = ", ".join(f"{a}–{b} ({metres:.2f} m)" for a, b, metres in list(pairs)[:shown])
    return text + (" …" if len(pairs) > shown else "")


def load_is_zero(demand, values=None) -> bool:
    """True when the demand's load profile (``values``, default ``profile_values``) is there
    and finite, but heating, cooling and hot water are all zero (|x| < 1e-9 W, the parts of
    ``demand_model.building_parts``) and the monthly table has no peak.  Hot water alone is a
    load; a missing profile is not "zero" (``gui_adapter.missing_profile_text``).  One rule
    with the demand window: :func:`gui.core.demand_model.load_is_zero` decides."""
    return demand_model.load_is_zero(demand, values)


def layer_depth_problems(layers) -> list:
    """The messages of a layer table (rows ``[bottom depth, material, λ, cᵥ]``, in table
    order) whose bottom depths are missing, not numbers, not above 0 or not increasing:
    "Layers 1 and 2 both end at 31 m. Each layer must end deeper than the layer above."
    A row without depth and material is an empty row and is left out."""
    problems = []
    previous = None  # (layer number, depth) of the last readable depth
    for index, entry in enumerate(layers or [], start=1):
        if not isinstance(entry, (list, tuple)) or not entry:
            continue
        raw = entry[0]
        material = str(entry[1]).strip() if len(entry) > 1 and entry[1] is not None else ""
        depth, status = parse_number(raw)
        if status == EMPTY:
            if material:
                problems.append(
                    _tr("Layer %1 (%2): the bottom depth is missing.")
                    .replace("%1", str(index))
                    .replace("%2", material)
                )
            continue
        if status == INVALID:
            problems.append(
                _tr("Layer %1: the bottom depth “%2” is not a number.")
                .replace("%1", str(index))
                .replace("%2", str(raw))
            )
            continue
        if depth <= 0.0:
            problems.append(
                _tr("Layer %1: the bottom depth must be greater than 0 m.").replace("%1", str(index))
            )
            continue
        if previous is not None:
            above, above_depth = previous
            if depth == above_depth:
                problems.append(
                    _tr("Layers %1 and %2 both end at %3 m. Each layer must end deeper than the layer above.")
                    .replace("%1", str(above))
                    .replace("%2", str(index))
                    .replace("%3", _fmt(depth))
                )
            elif depth < above_depth:
                problems.append(
                    _tr("Layer %2 ends at %4 m, above the end of layer %1 (%3 m). Each layer must end deeper than the layer above.")
                    .replace("%1", str(above))
                    .replace("%2", str(index))
                    .replace("%3", _fmt(above_depth))
                    .replace("%4", _fmt(depth))
                )
        if previous is None or depth > previous[1]:
            previous = (index, depth)
    return problems


# ----------------------------------------------------------------------
# The windows of a system
# ----------------------------------------------------------------------
def _soil_context(states, sub) -> dict:
    """``{"cv_ground" [J/(m³·K)], "alpha" [m²/s], "rb" [m]}`` for the groundwater classes:
    the layers averaged as the run does (None where unknown)."""
    plant = dict(states or {})
    plant["subsurface"] = sub
    try:
        eff = gui_adapter.effective_soil_properties(
            sub.get("layers"), max_depth=gui_adapter.soil_averaging_depth(plant)
        )
    except (TypeError, ValueError):
        eff = None
    return {
        "cv_ground": eff[2] if eff else None,
        "alpha": eff[1] if eff else None,
        "rb": borehole_diameter_m(states) / 2.0,
    }


def _library_value(entry, position) -> bool:
    """The λ (``position`` 2) or cᵥ (3) stored in the layer row ``entry`` is the material
    library's value of its material (the Subsurface window stores it when the material is
    chosen): such a value is not refused by the hard limits, as before batch P1 (the library
    has materials that are no ground, e.g. air and steel); only a typed one is."""
    number = parse_number(entry[position])[0]
    material = entry[1] if len(entry) > 1 else None
    if number is None or not str(material or "").strip():
        return False
    library = gui_adapter.material_defaults(material)[position - 2]
    try:
        return library is not None and math.isclose(number, float(library), rel_tol=1e-9)
    except (TypeError, ValueError):
        return False


def _layer_findings(layers, *, soft) -> list:
    """The layer table: depths (:func:`layer_depth_problems`), typed λ / cᵥ and the layers
    without λ / cᵥ (``gui_adapter.layer_value_problems``)."""
    out = [
        Finding("error", "subsurface", "subsurface.layer_depths", text, kind="layers")
        for text in layer_depth_problems(layers)
    ]
    for index, entry in enumerate(layers or [], start=1):
        if not isinstance(entry, (list, tuple)):
            continue
        for position, key in ((2, "layer.lambda"), (3, "layer.cv")):
            if len(entry) <= position:
                continue
            rule = RULES[key]
            label = _tr("Layer %1 – %2").replace("%1", str(index)).replace("%2", _tr(rule.label))
            for found in value_findings(rule, entry[position], soft=soft, template=False):
                if found.kind == "range" and _library_value(entry, position):
                    continue
                out.append(Finding(found.level, found.window, found.field, found.text,
                                   label=label, value=found.value, kind=found.kind))
    out += [
        Finding("error", "subsurface", "subsurface.layer_values", text, kind="layer_values")
        for text in gui_adapter.layer_value_problems(layers)
    ]
    return out


def subsurface_findings(sub, *, states=None, role=None, soft=True) -> list:
    """The findings of a subsurface state ``sub`` (the Subsurface window): T0, the heat flux
    qGEO, the layer table and,
    while groundwater is ticked, the velocity (required; the classes of
    ``backend.validation.groundwater_plausibility``: a warning above 1e-5 m/s, an error above
    0.01 m/s), the flow direction (required, any finite number) and the information fields
    (Darcy q, k_f, i: warnings only), and (batch P2) no layer marked as aquifer while
    groundwater acts (:func:`aquifer_finding`, an error).  [] for a subsurface that was never
    saved."""
    del role  # the same rules for every run
    if not isinstance(sub, dict) or not sub:
        return []
    out = value_findings(RULES["subsurface.t0"], sub.get("t0"), soft=soft)
    out += value_findings(RULES["subsurface.qgeo"], sub.get("qgeo"), soft=soft)
    out += _layer_findings(sub.get("layers"), soft=soft)
    if sub.get("gw_enabled"):
        soil = _soil_context(states, sub)
        out += value_findings(RULES["subsurface.adv_velocity"], sub.get("adv_velocity"), soil=soil)
        out += value_findings(RULES["subsurface.adv_direction_deg"], sub.get("adv_direction_deg"))
        for key in GROUNDWATER_INFO_RULES:
            rule = RULES[key]
            for found in value_findings(rule, sub.get(rule.path[-1]), soft=soft):
                # information only (no run reads it): never blocks
                out.append(Finding("warning", found.window, found.field, found.text,
                                   label=found.label, value=found.value,
                                   kind="info" if found.is_error else found.kind))
        out += aquifer_finding(sub)
    return out


def aquifer_text() -> str:
    """The message of groundwater with no layer marked as aquifer (batch P2, decision 6)."""
    return _tr(
        "No layer is marked as aquifer. Groundwater acts only in the aquifer layers: mark them "
        "in the column Aquifer of the Subsurface window, or untick Groundwater."
    )


def aquifer_finding(sub) -> list:
    """``[Finding]`` (an error, field "subsurface.aquifer", kind "aquifer") while groundwater is
    on, the velocity is a number other than 0, the layers resolve and none of them is marked
    as aquifer (batch P2, decision 6: groundwater acts only in the aquifer layers, so the
    calculation is blocked; stored and new projects alike); [] otherwise.  Layers marked only
    below the averaging depth are not blocked (the calculation uses v_eff = 0)."""
    if not gui_adapter.aquifer_blocked(sub):
        return []
    return [Finding("error", "subsurface", "subsurface.aquifer", aquifer_text(), kind="aquifer")]


def _flow_findings(states, ews, *, role, soft) -> list:
    """The flow of the BHE window by its flow option: a fixed spread needs the heating spread
    (> 0, at most 30 K), a volume flow per borehole or per field is needed too (> 0, at most
    20 m³/h per borehole; blank: an error naming the template value, decision 17a)."""
    thermo = ews.get("thermo")
    thermo = thermo if isinstance(thermo, dict) else {}
    option = str(thermo.get("flow_option") or "pro_sonde")
    out = []
    if option == "fest_spreizung":
        out += value_findings(RULES["ews.thermo.spreizung"], thermo.get("spreizung"), soft=soft)
        cool_rule = RULES["ews.thermo.spreizung_kuehlen"]
        cool, status = parse_number(thermo.get("spreizung_kuehlen"))
        if status == INVALID or (cool is not None and cool > 30.0):
            out += value_findings(cool_rule, thermo.get("spreizung_kuehlen"), soft=False)
        if gui_adapter.flag_on(thermo.get(gui_adapter.VARIABLE_FLOW_KEY)):
            out += value_findings(
                RULES["ews.thermo.min_volumenstrom"],
                thermo.get("min_volumenstrom"),
                soft=False,
                template=False,
            )
        return out
    rule = RULES["ews.thermo.volumenstrom"]
    raw = thermo.get("volumenstrom")
    volume, status = parse_number(raw)
    if status == EMPTY:
        return [_finding(rule, "error", flow_empty_message(), kind="empty", label="")]
    if status == INVALID or volume <= 0.0:
        if option == "pro_anlage":  # a field total: "greater than 0" (no per-borehole limit)
            return value_findings(RULES["ews.thermo.volumenstrom_anlage"], raw, soft=False)
        return value_findings(rule, raw, soft=False)
    if option == "pro_anlage":
        # pylint: disable-next=import-outside-toplevel  # plausibility imports Qt widgets
        from gui.core import plausibility

        count = plausibility.borehole_count(states, optimization=run_role(states, role) == "opt")
        per = volume / count if count else None
        if per is not None and per > 20.0:
            text = (
                _tr("Must be at most 20 m³/h per borehole (%1 m³/h for %2 boreholes)")
                .replace("%1", _fmt(volume))
                .replace("%2", str(count))
            )
            return [_finding(rule, "error", text, value=raw, kind="range")]
        return []
    return value_findings(rule, raw, soft=False)


def ews_findings(states, *, role=None, soft=True) -> list:
    """The findings of the BHE window of a system: the geometry (every field required; the
    wall thickness below half the outside diameter; the pipes inside the borehole,
    ``gui_adapter.pipe_geometry_message``), the grout (λ required; a blank c and / or ρ: one
    error naming the template's volumetric heat capacity), the fluid (blank: an error naming
    the template's value), the freezing point (blank: unknown) and the flow
    (:func:`_flow_findings`).  [] when the window was never saved (the run takes the
    template for the whole window)."""
    states = states or {}
    ews = states.get("ews")
    if not isinstance(ews, dict) or not ews:
        return []
    out = []
    geom = ews.get("ews")
    geometry_errors = False
    if isinstance(geom, dict):
        for name in GEOMETRY_FIELDS:
            found = value_findings(RULES["ews.ews." + name], geom.get(name), soft=soft)
            geometry_errors = geometry_errors or any(f.is_error for f in found)
            out += found
        outside = parse_number(geom.get("Außendurchmesser"))[0]
        wall = parse_number(geom.get("Wandstärke"))[0]
        if outside and wall and outside > 0 and wall > 0 and 2.0 * wall >= outside:
            geometry_errors = True
            out.append(Finding(
                "error", "ews", "ews.geometry",
                _tr("The pipe wall thickness (%1 mm) must be less than half the outside diameter (%2 mm).")
                .replace("%1", _fmt(wall)).replace("%2", _fmt(outside)),
                kind="geometry",
            ))
    if not geometry_errors:
        message = gui_adapter.pipe_geometry_message(states)
        if message:
            out.append(Finding("error", "ews", "ews.geometry", message, kind="geometry"))
    grout = ews.get("grout")
    if isinstance(grout, dict):
        blank = []
        for name in GROUT_FIELDS:
            rule = RULES["ews.grout." + name]
            # c and ρ: a blank one is not reported per field, but once for the pair below
            out += value_findings(rule, grout.get(name), soft=soft,
                                  template=rule.key not in GROUT_PAIR)
            if rule.key in GROUT_PAIR and parse_number(grout.get(name))[1] == EMPTY:
                blank.append(rule)
        text = _grout_empty_message(blank) if blank else ""
        if text:
            out.append(Finding("error", "ews", "ews.grout.empty", text, kind="empty"))
    fluid = ews.get("fluid")
    if isinstance(fluid, dict):
        for name in FLUID_FIELDS:
            out += value_findings(RULES["ews.fluid." + name], fluid.get(name), soft=soft)
    out += _flow_findings(states, ews, role=role, soft=soft)
    return out


def config_findings(states, *, role=None, policy=None, soft=True) -> list:
    """The findings of the System configuration of a system: the borehole depth (required for
    a simulation), d_min (blank: the template's), overlapping BHEs (closer than the borehole
    diameter: always an error, at most :data:`OVERLAP_PAIRS_SHOWN` named) and BHEs closer than
    d_min (a warning, or an error under the policy "block").  The positions are those the run
    keeps (:func:`given_points`)."""
    states = states or {}
    role = run_role(states, role)
    config = states.get("config")
    out = []
    if isinstance(config, dict) and config:
        out += value_findings(RULES["config.depth"], config.get("depth"), soft=soft,
                              required=role == "sim")
    boundary = states.get("boundary")
    if isinstance(boundary, dict):
        out += value_findings(
            RULES["boundary.d_min"], boundary.get("d_min"), soft=soft, template=False
        )
    if not isinstance(config, dict) or not config.get("table_data"):
        return out
    diameter = borehole_diameter_m(states)
    overlaps = overlap_pairs(states, role)
    for a, b, metres in overlaps[:OVERLAP_PAIRS_SHOWN]:
        text = (
            _tr("%1 and %2 overlap (centre distance %3 m, borehole diameter %4 m). Move or delete one of them.")
            .replace("%1", a).replace("%2", b)
            .replace("%3", f"{metres:.2f}").replace("%4", f"{diameter:.3f}")
        )
        out.append(Finding("error", "config", "config.overlap", text, kind="overlap",
                           pairs=((a, b, metres),)))
    if len(overlaps) > OVERLAP_PAIRS_SHOWN:
        rest = overlaps[OVERLAP_PAIRS_SHOWN:]
        out.append(Finding(
            "error", "config", "config.overlap",
            _tr("… and %1 more overlapping pairs.").replace("%1", str(len(rest))),
            kind="overlap", pairs=tuple(rest),
        ))
    d_min, pairs = close_pairs(states, role)
    if pairs:
        block = close_bhe_policy(policy) == "block"
        if block:
            template = _tr("BHE pairs closer than the BHE distance d_min (%1 m): %2. Settings: BHEs closer than d_min are not calculated.")
        else:
            template = _tr("BHE pairs closer than the BHE distance d_min (%1 m): %2")
        text = template.replace("%1", _fmt(d_min)).replace("%2", pairs_text(pairs))
        out.append(Finding("error" if block else "warning", "config", "config.d_min_pairs", text,
                           kind="close", pairs=tuple(pairs)))
    return out


def demand_findings(states) -> list:
    """The heating / cooling demand of a system: a load profile of zeros only
    (:func:`load_is_zero`) is an error.  A missing profile stays the run set-up's message."""
    demand = (states or {}).get("demand")
    if not isinstance(demand, dict) or not demand or not load_is_zero(demand):
        return []
    text = _tr("The load profile has only zeros (no heating, cooling or hot water). Enter the monthly energies in the monthly table of the heating / cooling demand window, or import a load profile there.")
    return [Finding("error", "demand", "demand.zero", text, kind="zero")]


def optimization_findings(states, *, soft=True) -> list:
    """The min. and max. depth of the optimization parameters (blank: the template's)."""
    opt = (states or {}).get("optimization")
    if not isinstance(opt, dict) or not opt:
        return []
    out = []
    for key in ("optimization.l_min", "optimization.l_max"):
        rule = RULES[key]
        out += value_findings(rule, opt.get(rule.path[-1]), soft=soft, template=False)
    return out


def _summary_tr(text: str) -> str:
    """``text`` of the project summary (context "ProjectSummary") as a ``UiText``."""
    return as_ui_text(QCoreApplication.translate(_SUMMARY_CONTEXT, text), text, _SUMMARY_CONTEXT)


def _saved(state) -> bool:
    """A window was saved: its state is a dict that is not empty (as the project summary)."""
    return isinstance(state, dict) and bool(state)


def unsaved_findings(states, *, sub=None, role=None) -> list:
    """The windows a run of ``role`` ("sim" / "opt"; None: the system's ticks) needs that
    were never saved (batch P2, owner's decision 17a extended; before, the run took the
    template for the whole window): the Subsurface (``sub``: the subsurface the run reads,
    the shared one merged in; None: ``states["subsurface"]``), the BHE window and, for an
    optimization, the Optimization parameters.  Errors of kind "unsaved" with the project
    summary's texts ("Subsurface is not recorded", "BHE is not recorded", "Optimization is
    selected, but not saved"); saved = a dict that is not empty, as in the summary."""
    states = states or {}
    if sub is None:
        sub = states.get("subsurface")
    out = []
    if not _saved(sub):
        out.append(Finding("error", "subsurface", "subsurface.unsaved",
                           _summary_tr(MSG_SUBSURFACE_UNSAVED), kind="unsaved"))
    if not _saved(states.get("ews")):
        out.append(Finding("error", "ews", "ews.unsaved", _summary_tr(MSG_EWS_UNSAVED),
                           kind="unsaved"))
    if run_role(states, role) == "opt" and not _saved(states.get("optimization")):
        out.append(Finding("error", "optimization", "optimization.unsaved",
                           _summary_tr(MSG_OPTIMIZATION_UNSAVED), kind="unsaved"))
    return out


def limit_findings(states, role=None) -> list:
    """The fluid limits T_min / T_max of a run of ``role`` ("sim" / "opt"; None: the
    system's ticks), read as ``gui_adapter.plant_limits`` reads them: a simulation takes the
    value of the Simulation parameters, else that of the Optimization parameters
    (``boundary``); an optimization the latter.  The first source that is not blank decides:
    a text that is not a number is an error "Not a number" (before batch P2 the next source
    was taken without a word).  No value at all is an error of kind "empty" in the window of
    the run ("simparams" / "optimization") whose text names the template value
    (:func:`limit_empty_message`; batch P2, decision 17a extended: before, the run took the
    template's 0 / 38 °C).  The captions name the point the limits apply to."""
    states = states or {}
    role = run_role(states, role)
    reference = gui_adapter.fluid_limits_entry(states)["reference"]
    sources = (("simparams", "simparams"), ("boundary", "optimization"))
    if role != "sim":
        sources = sources[1:]
    out = []
    for key, kind in LIMIT_FIELDS:
        for state_key, window in sources:
            node = states.get(state_key)
            raw = node.get(key) if isinstance(node, dict) else None
            status = parse_number(raw)[1]
            if status == EMPTY:
                continue
            if status == INVALID:
                out.append(Finding("error", window, "limits." + key, _tr(MSG_NOT_NUMBER),
                                   label=fluid_reference.label(reference, kind),
                                   value=str(raw), kind="invalid"))
            break
        else:
            out.append(Finding("error", sources[0][1], "limits." + key,
                               limit_empty_message(key, reference), kind="empty"))
    return out


def check_plant(states, *, role="sim", site=None, policy=None, plant=None, soft=True) -> list:
    """Every :class:`Finding` of the stored inputs of a BHE system (``states``: its
    ``array_states``) for a run of ``role`` ("sim" or "opt"; None: its ticks): the windows
    that were never saved (:func:`unsaved_findings`, first; batch P2), the field
    rules of the subsurface (``site``: the shared subsurface dict, or a project's ``site``,
    instead of ``states["subsurface"]``), the BHE window, the System configuration
    (``policy``: "warn" / "confirm" / "block", None: the setting ``close_bhe_policy``), the
    demand, for an optimization its min. / max. depth, and the fluid limits T_min / T_max
    (:func:`limit_findings`, batch P2).  ``plant``: the system's name,
    set on every finding; ``soft``: include the warnings of the typical ranges."""
    states = states or {}
    role = run_role(states, role)
    sub = states.get("subsurface")
    if isinstance(site, dict):
        sub = site.get("subsurface") if isinstance(site.get("subsurface"), dict) else site
    out = unsaved_findings(states, sub=sub, role=role)
    out += subsurface_findings(sub, states=states, role=role, soft=soft)
    out += ews_findings(states, role=role, soft=soft)
    out += config_findings(states, role=role, policy=policy, soft=soft)
    out += demand_findings(states)
    if role == "opt":
        out += optimization_findings(states, soft=soft)
    out += limit_findings(states, role=role)
    if plant is not None:
        out = [_with_plant(found, plant) for found in out]
    return out


def _with_plant(found: Finding, plant) -> Finding:
    return Finding(found.level, found.window, found.field, found.text, str(plant), found.label,
                   found.value, found.kind, found.pairs)


def joint_findings(plants, *, policy=None, names=None) -> list:
    """The BHEs of different systems of a joint run (``plants`` as
    ``gui_adapter.build_multi_system_config`` takes them; ``names``: their shown names, else
    "name" / the index) that overlap (an error) or are closer than the larger d_min of the two
    (by the policy, as within one system).  The positions are those each run keeps
    (:func:`given_points`)."""
    entries = []
    for number, p in enumerate(plants or []):
        states = p.get("states") or {}
        name = str(names[number]) if names else str(p.get("name") or p.get("index", number + 1))
        points = given_points(states.get("config") or {}, states, p.get("role"))
        entries.append((name, states, points))
    out = []
    block = close_bhe_policy(policy) == "block"
    for i, (name_a, states_a, points_a) in enumerate(entries):
        for name_b, states_b, points_b in entries[i + 1:]:
            if not points_a or not points_b:
                continue
            tagged = [(f"{name_a}: {n}", lat, lon) for n, lat, lon in points_a]
            tagged += [(f"{name_b}: {n}", lat, lon) for n, lat, lon in points_b]
            first = {f"{name_a}: {n}" for n, _lat, _lon in points_a}

            def across(pairs, first=first):
                return [p for p in pairs if (p[0] in first) != (p[1] in first)]

            diameter = max(borehole_diameter_m(states_a), borehole_diameter_m(states_b))
            overlaps = across(geo.close_pairs(tagged, diameter))
            for a, b, metres in overlaps[:OVERLAP_PAIRS_SHOWN]:
                text = (
                    _tr("%1 and %2 overlap (centre distance %3 m, borehole diameter %4 m). Move or delete one of them.")
                    .replace("%1", a).replace("%2", b)
                    .replace("%3", f"{metres:.2f}").replace("%4", f"{diameter:.3f}")
                )
                out.append(Finding("error", "config", "config.overlap", text, kind="overlap",
                                   pairs=((a, b, metres),)))
            d_values = [
                gui_adapter.plant_limits(s, "opt").get("d_min") for s in (states_a, states_b)
            ]
            d_values = [d for d in d_values if d is not None]
            if not d_values:
                continue
            d_min = max(d_values)
            seen = {(a, b) for a, b, _m in overlaps}
            pairs = [p for p in across(geo.close_pairs(tagged, d_min)) if (p[0], p[1]) not in seen]
            if pairs:
                text = (
                    _tr("BHEs of different BHE systems closer than the BHE distance d_min (%1 m): %2")
                    .replace("%1", _fmt(d_min))
                    .replace("%2", pairs_text(pairs))
                )
                out.append(Finding("error" if block else "warning", "config", "config.d_min_pairs",
                                   text, kind="close", pairs=tuple(pairs)))
    return out


def errors_of(findings) -> list:
    """The findings that block the calculation."""
    return [found for found in findings or [] if found.is_error]


def findings_for(findings, prefix: str) -> list:
    """The findings whose ``field`` is ``prefix`` or starts with ``prefix + "."``."""
    return [f for f in findings or [] if f.field == prefix or f.field.startswith(prefix + ".")]


__all__ = [
    "CLOSE_BHE_POLICIES",
    "DEFAULT_CLOSE_BHE_POLICY",
    "FieldRule",
    "Finding",
    "LIMIT_FIELDS",
    "RULES",
    "WINDOWS",
    "aquifer_finding",
    "aquifer_text",
    "borehole_diameter_m",
    "check_field",
    "check_plant",
    "close_bhe_policy",
    "close_pairs",
    "config_findings",
    "demand_findings",
    "empty_message",
    "errors_of",
    "ews_findings",
    "findings_for",
    "flow_empty_message",
    "given_points",
    "joint_findings",
    "layer_depth_problems",
    "limit_empty_message",
    "limit_findings",
    "limit_template",
    "load_is_zero",
    "optimization_findings",
    "overlap_pairs",
    "pairs_below",
    "pairs_text",
    "range_problem",
    "subsurface_findings",
    "unsaved_findings",
    "value_findings",
    "velocity_limit",
]
