# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plausibility warnings (batch 10, to-do ID 178): values the calculation accepts, but that
are unusual for a borehole heat exchanger field (a soil λ of 8 W/(m·K), 10 m³/h per
borehole, 2 m between the boreholes).

The typical ranges are in ``data/plausibility_ranges.json``: one entry per check, each with
its unit, ``min`` / ``max`` (null: no bound) and its source, so they can be reviewed in one
file.  A value outside its range

* gets a yellow mark with a short note in its form (:func:`mark_field`, the ``warn`` state
  of :func:`gui.widgets.controls.mark_input`), and
* is listed in the project summary as a note (:func:`plant_findings`).

A warning never blocks saving a form or starting a calculation, and no value is changed.
The hard limits that refuse a value (``db_manager.GROUT_LIMITS``, the temperature limits,
...) are separate and stay as they are.  A missing or unreadable ranges file gives no
warnings (logged once).

The checks (keys of the ranges file): soil λ and cᵥ per layer, grout λ / c / ρ, fluid λ /
c / ρ / viscosity, the flow per borehole, the borehole depth (also the min. and max. depth
of an optimization), d_min, the distance to the property boundary (only when entered), the
peak and annual ground loads per metre of borehole (simulated systems: boreholes × depth)
and the temperature spread of the fluid at the peak ground load.  The peak ground load
includes the peak loads of a monthly table (batch 13).  Batch P1: the undisturbed ground
temperature T0, the heat flux qGEO (0 is exempt: no gradient) or the gradient, k_f and the
hydraulic gradient i (information fields of the groundwater) and the borehole diameter; the
key ``r_b`` (the borehole thermal resistance) is there for the checks of the results.  The
hard limits that block a calculation are in :mod:`gui.core.input_rules`, which uses these
ranges for its warnings.  Numbers are read by :func:`gui.core.numbers.parse_number`.

The soil and flow batch: a fixed spread has a heating and a cooling value (a blank cooling
one is the heating one); the flow is sized at the larger of heating load / (c · heating
spread) and cooling load / (c · cooling spread) (:func:`peak_ground_loads`); the minimum
flow of the variable flow is checked in % of the design flow; :func:`pipe_reynolds` gives
the Reynolds number per pipe for the laminar note of the BHE window.
"""

from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional

import numpy as np
from PySide6.QtCore import QCoreApplication, QT_TRANSLATE_NOOP

from backend.adapters import params_builder
from backend.models import timestep
from backend.models.peaks import design_loads_w
from gui.core import gui_adapter
from gui.core.numbers import parse_number
from gui.widgets.controls import mark_input

_log = logging.getLogger(__name__)
_CONTEXT = "Plausibility"

#: the typical ranges (see the module doc)
RANGES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
    "data",
    "plausibility_ranges.json",
)

#: what each check is called in the notes and the summary (English; translated on use)
LABELS = {
    "soil_lambda": QT_TRANSLATE_NOOP("Plausibility", "Thermal conductivity λ"),
    "soil_cv": QT_TRANSLATE_NOOP("Plausibility", "Volumetric heat capacity cᵥ"),
    "grout_lambda": QT_TRANSLATE_NOOP("Plausibility", "Grout thermal conductivity"),
    "grout_cp": QT_TRANSLATE_NOOP("Plausibility", "Grout heat capacity"),
    "grout_density": QT_TRANSLATE_NOOP("Plausibility", "Grout density"),
    "fluid_lambda": QT_TRANSLATE_NOOP("Plausibility", "Fluid thermal conductivity"),
    "fluid_cp": QT_TRANSLATE_NOOP("Plausibility", "Fluid heat capacity"),
    "fluid_density": QT_TRANSLATE_NOOP("Plausibility", "Fluid density"),
    "fluid_viscosity": QT_TRANSLATE_NOOP("Plausibility", "Fluid viscosity"),
    "flow_per_borehole": QT_TRANSLATE_NOOP("Plausibility", "Volume flow per borehole"),
    "borehole_depth": QT_TRANSLATE_NOOP("Plausibility", "Borehole depth"),
    # the names of the System configuration (batch T2), as the project summary's rows
    "d_min": QT_TRANSLATE_NOOP("Plausibility", "BHE distance"),
    "boundary_distance": QT_TRANSLATE_NOOP("Plausibility", "Property distance"),
    "peak_load_per_metre": QT_TRANSLATE_NOOP("Plausibility", "Peak ground load per metre"),
    "annual_extraction_per_metre": QT_TRANSLATE_NOOP("Plausibility", "Annual heat extraction per metre"),
    "annual_injection_per_metre": QT_TRANSLATE_NOOP("Plausibility", "Annual heat injection per metre"),
    "spread_at_peak": QT_TRANSLATE_NOOP("Plausibility", "Temperature spread at the peak load"),
    # the cooling spread of a fixed spread when one is entered (the soil and flow batch);
    # checked with the range of spread_at_peak
    "spread_cool_at_peak": QT_TRANSLATE_NOOP("Plausibility", "Temperature spread at the peak load (cooling)"),
    "min_flow_percent": QT_TRANSLATE_NOOP("Plausibility", "Minimum flow"),
    # batch P1: the site values and the borehole (the hard limits: gui.core.input_rules)
    "qgeo": QT_TRANSLATE_NOOP("Plausibility", "Geothermal heat flux qGEO"),
    "t0": QT_TRANSLATE_NOOP("Plausibility", "Undisturbed ground temperature T0"),
    "kf": QT_TRANSLATE_NOOP("Plausibility", "Hydraulic conductivity k_f"),
    "hydraulic_gradient": QT_TRANSLATE_NOOP("Plausibility", "Hydraulic gradient i"),
    "bore_diameter": QT_TRANSLATE_NOOP("Plausibility", "Borehole diameter"),
    "r_b": QT_TRANSLATE_NOOP("Plausibility", "Borehole thermal resistance R_b"),
}

#: the grout / fluid fields of the BHE window (keys of ``ews["grout"]`` / ``ews["fluid"]``)
GROUT_FIELDS = {
    "Wärmeleitfähigkeit": "grout_lambda",
    "Wärmekapazität": "grout_cp",
    "Dichte": "grout_density",
}
FLUID_FIELDS = {
    "Wärmeleitfähigkeit": "fluid_lambda",
    "Wärmekapazität": "fluid_cp",
    "Dichte": "fluid_density",
    "Viskosität": "fluid_viscosity",
}


def _tr(text: str) -> str:
    return QCoreApplication.translate("Plausibility", text)


@dataclass(frozen=True)
class Range:
    """One typical range of the ranges file; ``low`` / ``high`` None: no bound."""

    key: str
    unit: str
    low: Optional[float]
    high: Optional[float]
    source: str = ""

    def contains(self, value: float) -> bool:
        """True when ``value`` lies in the range (the bounds included)."""
        if self.low is not None and value < self.low:
            return False
        return self.high is None or value <= self.high


@dataclass(frozen=True)
class Finding:
    """A value outside its typical range, for the project summary.

    ``section``: the summary section (1 subsurface, 2 BHE, 3 system configuration,
    4 demand, 6 optimization); ``key``: the check (a key of the ranges file); ``field``:
    the summary row it belongs to ("" for its own row, see :mod:`gui.core.project_summary`);
    ``label`` / ``value`` / ``note``: the translated row texts.
    """

    section: int
    key: str
    label: str
    value: str
    note: str
    field: str = ""


def _bound(value) -> Optional[float]:
    if value is None:
        return None
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(value)
    return number


@lru_cache(maxsize=1)
def ranges() -> dict:
    """``{key: Range}`` of the ranges file (read once); {} when it cannot be read."""
    try:
        with open(RANGES_PATH, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        _log.warning("plausibility ranges not read (%s): no plausibility warnings", exc)
        return {}
    out = {}
    entries = data.get("ranges") if isinstance(data, dict) else None
    for key, entry in (entries or {}).items():
        try:
            out[key] = Range(
                key,
                str(entry.get("unit") or ""),
                _bound(entry.get("min")),
                _bound(entry.get("max")),
                str(entry.get("source") or ""),
            )
        except (AttributeError, TypeError, ValueError):
            _log.warning("plausibility range %r skipped: min / max are not numbers", key)
    return out


def label(key: str) -> str:
    """The translated name of the check ``key``."""
    return _tr(LABELS.get(key, key))


def _number(value) -> Optional[float]:
    """A finite number from ``value`` (GUI text with a decimal comma too), else None
    (:func:`gui.core.numbers.parse_number`)."""
    return parse_number(value)[0]


def fmt(value: float) -> str:
    """A value as the notes show it: up to 4 significant digits, no exponent."""
    text = f"{value:.4g}"
    return f"{value:.0f}" if "e" in text else text


def check(key: str, value) -> str:
    """The note for ``value`` of the check ``key``: "" when it lies in the typical range
    (or is not a number, or the check has no range), else "Unusual value: typical …"."""
    number = _number(value)
    found = ranges().get(key)
    if number is None or found is None or found.contains(number):
        return ""
    unit = f" {found.unit}" if found.unit else ""
    if found.low is not None and found.high is not None:
        shown = f"{found.low:g}–{found.high:g}{unit}"
        return _tr("Unusual value: typical %1").replace("%1", shown)
    if found.high is not None:
        shown = f"{found.high:g}{unit}"
        return _tr("Unusual value: typically at most %1").replace("%1", shown)
    return _tr("Unusual value: typically at least %1").replace("%1", f"{found.low:g}{unit}")


def mark_field(edit, key: str, value=None, *, note: str = "") -> str:
    """Mark the form field ``edit`` yellow with the note of :func:`check` (``value``: the
    number checked, else the field's text), or clear its mark; ``note``: a note of the
    caller's instead.  Returns the note ("" when the value is typical).

    Call it only when the field has no hard error: it replaces the field's mark.  The mark
    is the ``warn`` state of :func:`mark_input` (the yellow of a blank field); it never
    blocks saving.
    """
    return mark_note(edit, note or check(key, edit.text() if value is None else value))


def mark_note(edit, note: str) -> str:
    """Mark the form field ``edit`` yellow with ``note`` ("" clears its mark); see
    :func:`mark_field`.  Returns ``note``."""
    mark_input(edit, "empty" if note else "", note)
    return note


def viscosity_mpas(value) -> Optional[float]:
    """A viscosity of the BHE window in mPa·s: a library value in Pa·s (below 0.1, as in
    :func:`gui_adapter.parameters_from_state`) is converted."""
    number = _number(value)
    if number is not None and 0 < number < 0.1:
        return number * 1000.0
    return number


# ----------------------------------------------------------------------
# Subsurface
# ----------------------------------------------------------------------
def layer_findings(layers) -> list:
    """``[(layer, key, value, note)]``: the subsurface layers (``[depth, material, λ, cᵥ]``
    rows; a blank value from the library, as the calculation reads it) whose λ or cᵥ lies
    outside its typical range; ``layer`` is the :class:`gui_adapter.SoilLayer`."""
    out = []
    for layer in gui_adapter.resolve_layers(layers):
        for key, value in (("soil_lambda", layer.lam), ("soil_cv", layer.cv)):
            note = check(key, value)
            if note:
                out.append((layer, key, value, note))
    return out


def layer_label(layer) -> str:
    """``"Layer 2 (Granit, 30–70 m)"``."""
    return (
        _tr("Layer %1 (%2, %3–%4 m)")
        .replace("%1", str(layer.number))
        .replace("%2", layer.material or "–")
        .replace("%3", f"{layer.top:g}")
        .replace("%4", f"{layer.bottom:g}")
    )


def layer_value(key, value) -> str:
    """``"λ = 8 W/(m·K)"``: the value of a layer finding."""
    symbol = "λ" if key == "soil_lambda" else "cᵥ"
    return f"{symbol} = {fmt(value)} {ranges()[key].unit}"


# ----------------------------------------------------------------------
# Boreholes, fluid, flow and loads of a plant (``array_states``)
# ----------------------------------------------------------------------
def borehole_count(states, *, optimization=None) -> int:
    """The number of boreholes the plant's run takes: the BHE table, else (a system design)
    the start layout's; 0 when neither is known.  ``optimization``: the plant is optimized
    (None: its Optimization tick)."""
    states = states or {}
    count = gui_adapter.configured_borehole_count(states, 0)
    if count:
        return count
    if optimization is None:
        optimization = bool((states.get("options") or {}).get("optimierung"))
    if optimization and not gui_adapter.is_length_goal(states.get("optimization")):
        status = gui_adapter.start_layout_status(states)
        if status.get("state") != "missing":
            return int(status.get("count") or 0)
    return 0


@lru_cache(maxsize=1)
def _template_fluid() -> tuple:
    """``(ρ, c, flow per borehole [kg/s])`` of the template (read once: the forms check on
    every key press)."""
    flat = params_builder.flatten_parameters(gui_adapter.default_parameters())
    per_kg_s, _note = gui_adapter.flow_rate_from_state({}, 1)
    return float(flat["density_fluid"]), float(flat["specific_heat_capacity_fluid"]), per_kg_s


def fluid_properties(ews) -> tuple:
    """``(ρ [kg/m³], c [J/(kg·K)])`` of the fluid of the BHE window state ``ews`` (a blank
    field: the template's), as the calculation takes them."""
    rho_t, cp_t, _flow = _template_fluid()
    fluid = (ews or {}).get("fluid") or {}
    rho = _number(fluid.get("Dichte"))
    cp = _number(fluid.get("Wärmekapazität"))
    return (rho if rho and rho > 0 else rho_t, cp if cp and cp > 0 else cp_t)


def template_flow_per_borehole(rho: float) -> float:
    """The template's volume flow per borehole [m³/h] (the run's flow of a BHE window never
    saved)."""
    return _template_fluid()[2] / rho * 3600.0


def _peak_loads(peak_w) -> Optional[tuple]:
    """``(heat_w, cool_w)`` of a peak argument: the pair of :func:`peak_ground_loads`, or one
    number (the largest load in magnitude, taken for both kinds); None when unknown or 0."""
    if peak_w is None:
        return None
    if isinstance(peak_w, (tuple, list)):
        heat, cool = (_number(v) or 0.0 for v in peak_w)
    else:
        heat = cool = _number(peak_w) or 0.0
    heat, cool = max(heat, 0.0), max(cool, 0.0)
    return (heat, cool) if heat > 0 or cool > 0 else None


def fixed_spreads(ews) -> Optional[tuple]:
    """``(heating, cooling)`` [K] of a fixed temperature spread of the BHE window state
    ``ews`` as the calculation takes them: None without a positive heating spread; a blank
    or non-positive cooling spread is the heating one.  The flow option is not looked at."""
    thermo = (ews or {}).get("thermo") or {}
    heat = _number(thermo.get("spreizung"))
    if not heat or heat <= 0:
        return None
    cool = _number(thermo.get("spreizung_kuehlen"))
    return heat, cool if cool and cool > 0 else heat


def flow_per_borehole(ews, count: int, peak_w=None) -> Optional[float]:
    """The volume flow per borehole [m³/h] of the BHE window state ``ews`` with ``count``
    boreholes, as :func:`gui_adapter.flow_rate_from_state` sets it: entered per borehole,
    per borehole field (÷ count), or from a fixed spread at the peak ground loads
    ``peak_w`` (the ``(heat_w, cool_w)`` of :func:`peak_ground_loads`, or one number for
    both): the larger of heat / (c · heating spread) and cool / (c · cooling spread); a
    BHE window never saved (``ews`` empty): the template's.  None when it cannot be told (no
    count for a field flow, no peak for a fixed spread) and when a saved window has no
    usable flow entry (decision 17a: the run takes no template flow for it)."""
    thermo = (ews or {}).get("thermo") or {}
    option = str(thermo.get("flow_option") or "pro_sonde")
    volume = _number(thermo.get("volumenstrom"))
    rho, cp = fluid_properties(ews)
    if option == "fest_spreizung":
        spreads = fixed_spreads(ews)
        loads = _peak_loads(peak_w)
        if spreads and loads and count > 0:
            flow = max(loads[0] / (cp * spreads[0]), loads[1] / (cp * spreads[1]))
            return flow / rho * 3600.0 / count
        if spreads:
            return None
    elif volume and volume > 0:
        if option == "pro_anlage":
            return volume / count if count > 0 else None
        return volume
    return None if ews else template_flow_per_borehole(rho)


def spread_at_peak(ews, count: int, peak_w) -> Optional[float]:
    """The temperature spread [K] of the fluid at the peak ground load ``peak_w`` [W] (one
    number, or the pair of :func:`peak_ground_loads`: the larger load counts) with ``count``
    boreholes; for 'Fixed temperature spread' the entered heating spread (both spreads:
    :func:`fixed_spreads`).  None when it cannot be told."""
    thermo = (ews or {}).get("thermo") or {}
    if str(thermo.get("flow_option") or "") == "fest_spreizung":
        spreads = fixed_spreads(ews)
        return spreads[0] if spreads else None
    loads = _peak_loads(peak_w)
    per = flow_per_borehole(ews, count, peak_w)
    if not per or not loads or count <= 0:
        return None
    rho, cp = fluid_properties(ews)
    return max(loads) / (per / 3600.0 * rho * count * cp)


def min_flow_percent(ews) -> Optional[float]:
    """The minimum flow of the variable flow [% of the design flow] as entered in the BHE
    window state ``ews``; None when blank or not a number (the calculation takes 10 %)."""
    return _number(((ews or {}).get("thermo") or {}).get("min_volumenstrom"))


def is_ticked(value) -> bool:
    """A stored tick: True, or a text such as "true" / "1" (a hand-edited project)."""
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "ja")
    return value is True or (isinstance(value, (int, float)) and value == 1)


def variable_flow_on(ews) -> bool:
    """The BHE window state ``ews`` asks for the variable flow: a fixed spread with
    "Variable flow" ticked."""
    thermo = (ews or {}).get("thermo") or {}
    return str(thermo.get("flow_option") or "") == "fest_spreizung" and is_ticked(
        thermo.get("variabler_volumenstrom")
    )


@lru_cache(maxsize=1)
def _template_pipe() -> dict:
    """The template's pipe and fluid values the Reynolds number needs (SI; read once)."""
    flat = params_builder.flatten_parameters(gui_adapter.default_parameters())
    keys = (
        "viscosity_fluid",
        "outer_diameter_pipe_in",
        "pipe_wall_thickness_in",
        "outer_diameter_pipe_out",
        "pipe_wall_thickness_out",
    )
    return {key: float(flat[key]) for key in keys}


def pipe_reynolds(ews, per_m3h, bhe_type=None) -> Optional[float]:
    """The Reynolds number per pipe of the BHE window state ``ews`` at ``per_m3h`` [m³/h
    per borehole]: a minimal flat parameter set from the form (pipe outside diameter and
    wall thickness, the fluid's viscosity and density; a blank field: the template's) for
    ``backend.services.flow_control.pipe_reynolds`` (the smallest over the channels).
    ``bhe_type``: "1U" / "2U" (None: from the BHE type name).  None when it cannot be
    told."""
    per = _number(per_m3h)
    if per is None or per <= 0:
        return None
    ews = ews or {}
    flat = dict(_template_pipe())
    geom = ews.get("ews") or {}
    outside = _number(geom.get("Außendurchmesser"))
    wall = _number(geom.get("Wandstärke"))
    if outside and outside > 0:
        flat["outer_diameter_pipe_in"] = flat["outer_diameter_pipe_out"] = outside / 1000.0
    if wall and wall > 0:
        flat["pipe_wall_thickness_in"] = flat["pipe_wall_thickness_out"] = wall / 1000.0
    viscosity = viscosity_mpas((ews.get("fluid") or {}).get("Viskosität"))
    if viscosity and viscosity > 0:
        flat["viscosity_fluid"] = viscosity / 1000.0
    if flat["outer_diameter_pipe_in"] - 2.0 * flat["pipe_wall_thickness_in"] <= 0:
        return None
    rho, _cp = fluid_properties(ews)
    # imported here: the services package loads the run services, which a form does not need
    from backend.services import flow_control

    kind = bhe_type or gui_adapter.bhe_type_from_name(ews.get("ews_type_name"))
    try:
        return float(flow_control.pipe_reynolds(flat, kind, per / 3600.0 * rho))
    except (KeyError, ValueError, ZeroDivisionError):
        return None


def laminar_reynolds(ews, per_m3h, bhe_type=None) -> Optional[float]:
    """:func:`pipe_reynolds` when the flow is laminar (Re per pipe under
    ``flow_control.LAMINAR_RE``, 2300), else None (turbulent or unknown)."""
    re = pipe_reynolds(ews, per_m3h, bhe_type)
    if re is None:
        return None
    from backend.services import flow_control

    return re if re < flow_control.LAMINAR_RE else None


@dataclass(frozen=True)
class LoadStats:
    """The ground load of a plant (W; extraction positive): its peak (largest magnitude)
    and the mean energy per year extracted and injected [kWh/a]; ``peak_heat_w`` /
    ``peak_cool_w``: the largest extraction and injection (>= 0, peaks included, as
    ``backend.models.peaks.design_loads_w`` gives them)."""

    peak_w: float
    extraction_kwh: float
    injection_kwh: float
    peak_heat_w: Optional[float] = None
    peak_cool_w: Optional[float] = None

    @property
    def peak_loads(self) -> Optional[tuple]:
        """``(heat_w, cool_w)``; None when they are not known."""
        if self.peak_heat_w is None or self.peak_cool_w is None:
            return None
        return self.peak_heat_w, self.peak_cool_w


def _plant_peaks(states, load):
    """The peak loads of the plant's monthly table on the ground side
    (``gui_adapter.plant_peaks``) for its run load ``load``; None without peaks, for a
    profile that is not monthly, or for peaks that break a rule of the monthly table (the
    project summary blocks the run then; a plausibility note never does)."""
    try:
        peaks, _notes = gui_adapter.plant_peaks(states, load, "")
    except ValueError:
        return None
    return peaks


def ground_load_stats(states, years=None) -> Optional[LoadStats]:
    """:class:`LoadStats` of the plant's load profile as the run reads it (a building load
    converted with COP / EER; ``years``: the plant's operating years); None without a
    readable profile or when its resolution cannot be told.  The peak includes the peak
    loads of a monthly table (``backend.models.peaks.design_loads_w``); the energies are
    those of the profile (a peak keeps the month's energy)."""
    try:
        load, _note = gui_adapter.demand_from_state(states, years)
    except ValueError:
        return None
    stats = load_stats(load, years)
    peaks = _plant_peaks(states, load) if stats is not None else None
    if peaks is None:
        return stats
    heat, cool = design_loads_w(load, peaks)
    return LoadStats(max(heat, cool), stats.extraction_kwh, stats.injection_kwh, heat, cool)


def peak_ground_loads(states, years=None) -> Optional[tuple]:
    """``(heat_w, cool_w)``: the largest heating (extraction) and cooling (injection) ground
    load [W, both >= 0] of the plant's load profile as the run reads it, with the peak loads
    of a monthly table (``backend.models.peaks.design_loads_w``); None without a readable
    profile.  A fixed spread sizes the flow with them."""
    try:
        load, _note = gui_adapter.demand_from_state(states, years)
    except ValueError:
        return None
    values = np.asarray(load, dtype=float).ravel()
    if not values.size or not np.all(np.isfinite(values)):
        return None
    return design_loads_w(values, _plant_peaks(states, load))


def peak_ground_load(states, years=None) -> Optional[float]:
    """The peak ground load [W] (largest magnitude) of the plant's load profile as the run
    reads it, with the peak loads of a monthly table: the larger of
    :func:`peak_ground_loads`; None without a readable profile."""
    loads = peak_ground_loads(states, years)
    return None if loads is None else max(loads)


def profile_hours(states, years=None) -> Optional[int]:
    """The hours per value of the plant's load profile (1 hourly, 24 daily, 730 monthly),
    from its stored values (else the profile as the run reads it); None without a profile
    or when its length cannot be told (``timestep.guess_resolution``)."""
    demand = (states or {}).get("demand") or {}
    values = demand.get("profile_values")
    if values:
        count = len(values)
    else:
        try:
            load, _note = gui_adapter.demand_from_state(states, years)
        except ValueError:
            return None
        count = int(np.size(load))
    found = timestep.guess_resolution(count, years) if count else None
    return None if found is None else int(found[0])


def load_stats(load, years=None) -> Optional[LoadStats]:
    """:class:`LoadStats` of the ground load ``load`` [W per value]; None when its
    resolution cannot be told (``timestep.guess_resolution``)."""
    values = np.asarray(load if load is not None else [], dtype=float).ravel()
    if not values.size or not np.all(np.isfinite(values)):
        return None
    found = timestep.guess_resolution(values.size, years)
    if found is None:
        return None
    hours, count_years = found
    count_years = max(int(count_years or 1), 1)
    extraction = float(values[values > 0].sum()) * hours / 1000.0 / count_years
    injection = float(-values[values < 0].sum()) * hours / 1000.0 / count_years
    heat, cool = design_loads_w(values, None)
    return LoadStats(float(np.max(np.abs(values))), extraction, injection, heat, cool)


def load_findings(stats: LoadStats, metres: float) -> list:
    """``[(key, value, note)]`` of the ground loads per metre of borehole (``metres``:
    boreholes × depth) outside their typical ranges."""
    if stats is None or not metres or metres <= 0:
        return []
    out = []
    for key, value in (
        ("peak_load_per_metre", stats.peak_w / metres),
        ("annual_extraction_per_metre", stats.extraction_kwh / metres),
        ("annual_injection_per_metre", stats.injection_kwh / metres),
    ):
        note = check(key, value)
        if note:
            out.append((key, value, note))
    return out


def load_note(stats: LoadStats, count: int, depth: float, found) -> str:
    """One line for a form: the borehole metres and the loads per metre outside their
    ranges (``found`` of :func:`load_findings`)."""
    head = (
        _tr("Ground load per metre (%1 BHEs × %2 m):")
        .replace("%1", str(count))
        .replace("%2", f"{depth:g}")
    )
    parts = [
        f"{label(key)} {fmt(value)} {ranges()[key].unit} – {note}" for key, value, note in found
    ]
    return head + " " + "; ".join(parts)


# ----------------------------------------------------------------------
# The project summary
# ----------------------------------------------------------------------
def _value_text(key, value) -> str:
    unit = ranges()[key].unit if key in ranges() else ""
    return f"{fmt(value)} {unit}".strip()


def _finding(section, key, value, *, field="", name=None):
    """``name``: the label key when it is not ``key`` (the cooling spread)."""
    note = check(key, value)
    if not note:
        return None
    return Finding(section, key, label(name or key), _value_text(key, value), note, field)


def plant_findings(states, *, simulation=False, optimization=False, years=None) -> list:
    """The :class:`Finding` list of a plant (``states``: its ``array_states``) for the
    project summary; ``simulation`` / ``optimization``: what the plant is ticked for,
    ``years``: its operating years (the load profile is read for them, as in the run).

    The loads per metre need a fixed length: only for a simulated plant (boreholes ×
    depth of the plant configuration); the spread at the peak load for every plant whose
    number of boreholes is known.
    """
    states = states or {}
    out = []

    def add(found):
        if found is not None:
            out.append(found)

    sub = states.get("subsurface") or {}
    if sub:
        for layer, key, value, note in layer_findings(sub.get("layers")):
            out.append(Finding(1, key, layer_label(layer), layer_value(key, value), note))
        # batch P1 (PE-03): the site values (a heat flux of 0, "no gradient", is exempt)
        add(_finding(1, "t0", _number(sub.get("t0")), field="t0"))
        heat_flux = _number(sub.get("qgeo"))
        add(_finding(1, "qgeo", heat_flux if heat_flux != 0 else None, field="qgeo"))
        if sub.get("gw_enabled"):
            add(_finding(1, "kf", _number(sub.get("adv_kf"))))
            add(_finding(1, "hydraulic_gradient", _number(sub.get("adv_hydraulic_gradient"))))

    ews = states.get("ews") or {}
    if ews:
        geometry = ews.get("ews") or {}
        add(_finding(2, "bore_diameter", _number(geometry.get("Bohrlochdurchmesser")),
                     field="bore_diameter"))
        grout = ews.get("grout") or {}
        for field, key in GROUT_FIELDS.items():
            add(_finding(2, key, _number(grout.get(field)), field=key))
        fluid = ews.get("fluid") or {}
        for field, key in FLUID_FIELDS.items():
            value = _number(fluid.get(field))
            if key == "fluid_viscosity":
                value = viscosity_mpas(value)
            add(_finding(2, key, value))

    config = states.get("config") or {}
    count = borehole_count(states, optimization=optimization)
    # a profile stored in the project only (an older project's profile file is not read
    # each time the summary is built)
    profile = bool((states.get("demand") or {}).get("profile_values"))
    stats = ground_load_stats(states, years) if profile else None
    peak = None  # (heat_w, cool_w), else the largest load in magnitude
    if stats is not None:
        peak = stats.peak_loads or stats.peak_w
    elif profile:
        peak = peak_ground_loads(states, years)
    if ews or count:
        add(_finding(2, "flow_per_borehole", flow_per_borehole(ews, count, peak)))
        if peak and count:
            add(_finding(2, "spread_at_peak", spread_at_peak(ews, count, peak)))
        thermo = ews.get("thermo") or {}
        fixed = str(thermo.get("flow_option") or "") == "fest_spreizung"
        cool = _number(thermo.get("spreizung_kuehlen"))
        if fixed and fixed_spreads(ews) and cool is not None:
            # an entered cooling spread (a blank one is the heating spread, checked above)
            add(_finding(2, "spread_at_peak", cool, name="spread_cool_at_peak"))
        if variable_flow_on(ews):
            add(_finding(2, "min_flow_percent", min_flow_percent(ews)))

    depth = _number(config.get("depth")) if config else None
    if config:
        add(_finding(3, "borehole_depth", depth, field="borehole_depth"))
        limits = gui_adapter.plant_limits(states, "opt")
        add(_finding(3, "d_min", limits["d_min"], field="d_min"))
        if limits["source"].get("d_neigh") == "config":
            # only an entered distance: a blank one is d_min / 2 (d_min is checked)
            add(
                _finding(
                    3, "boundary_distance", limits["boundary_distance"], field="boundary_distance"
                )
            )

    if (simulation or not optimization) and stats is not None and count and depth:
        metres = count * depth
        for key, value, note in load_findings(stats, metres):
            out.append(
                Finding(
                    4,
                    key,
                    label(key),
                    _value_text(key, value)
                    + " "
                    + _tr("(%1 BHEs × %2 m)").replace("%1", str(count)).replace("%2", f"{depth:g}"),
                    note,
                )
            )

    opt = states.get("optimization") or {}
    if optimization and opt:
        for key in ("l_min", "l_max"):
            add(_finding(6, "borehole_depth", _number(opt.get(key)), field=key))
    return out
