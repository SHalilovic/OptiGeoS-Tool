# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Validation of every run input in the backend (batch P1, PE-04 / PE-03b / PE-03c).

The windows check what the user types; the backend checks again what reaches a run, so a
script, a headless run or a project saved by an older version cannot pass NaN, negative
or absurd values to the core (where they gave NaN results "met", ±800 °C, or a
ZeroDivisionError deep inside).

* :func:`validate_simulation`, :func:`validate_optimization`, :func:`validate_multi`:
  called at the top of the run services.  Each collects **all** problems and raises one
  :class:`~backend.errors.InputError` that lists them, one line each named like the field
  in the windows ("Volume flow: must be greater than 0 (is -1 kg/s)").  Otherwise it
  returns the warnings (UiText) the service appends to ``result.metadata["notes"]``.
* :func:`groundwater_plausibility`: the classes of the groundwater velocity, shared by the
  backend and the Subsurface window: none up to :data:`V_WARN`, a warning on the model's
  limits (W1) above it, a strong warning with the Darcy velocity and a unit hint (W2) above
  :data:`V_STRONG`, an error above :data:`V_BLOCK` (decision PE-03c: block above 0.01 m/s).

The velocity is the heat-transport velocity u = q·(ρc)_w / (ρc)_ground [m/s] the core uses
(``soil.advection.velocity``), not the Darcy velocity q.  A negative value stored by an old
project is accepted: its magnitude is checked.

Every stage-check project passes without an error and without a warning (checked by
``test/checks/backend_validation_check.py``).
"""
from __future__ import annotations

import math
import numbers
from dataclasses import dataclass
from typing import Optional

from .errors import InputError
from .i18n import ui_join, ui_text

#: volumetric heat capacity of water [J/(m³·K)] (the Darcy velocity q = u·(ρc)_ground / this)
WATER_HEAT_CAPACITY = 4.18e6
#: heat-transport velocity [m/s] above which the model's assumptions are stretched (W1)
V_WARN = 1e-5
#: ... above which the warning is strong and names the Darcy velocity and the unit (W2)
V_STRONG = 1e-4
#: ... above which the run is refused (decision PE-03c; almost always a unit error)
V_BLOCK = 1e-2
#: two boreholes closer than this [m] get a warning (closer than the borehole diameter: error)
CLOSE_BOREHOLES_M = 2.0
#: the undisturbed ground temperature outside this range [°C] gets a warning
T0_RANGE_C = (-5.0, 30.0)
_KELVIN = 273.15
_SECONDS_PER_DAY = 86400.0
_HOURS_PER_YEAR = 8760
_PAIRS_SHOWN = 3


@dataclass(frozen=True)
class GwPlausibility:
    """The class of a groundwater velocity (:func:`groundwater_plausibility`).

    ``level``: 0 normal (no text), 1 W1 (model limits), 2 W2 (strong, with the Darcy
    velocity and the unit hint), 3 refused (error).  ``text``: the warning / error in the
    app language (None at level 0).  ``pe_rb``: the Péclet number at the borehole wall
    |v|·r_b / (2α) (None without ``alpha`` and ``rb``).  ``darcy_m_per_day``: the Darcy
    velocity |v|·(ρc)_ground / (ρc)_water [m/day] (None without ``cv_ground``).
    """

    level: int
    text: Optional[str]
    pe_rb: Optional[float]
    darcy_m_per_day: Optional[float]


def _finite(value) -> Optional[float]:
    """``value`` as a finite float, else None (None, text, NaN, inf, a bool)."""
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(getattr(value, "magnitude", value))
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _w1(pe: Optional[float]) -> str:
    if pe is not None:
        return ui_text("The groundwater velocity is high (Peclet number at the borehole about "
                       "{pe:.2f}). Results become less reliable; for such sites a numerical "
                       "model (e.g. FEFLOW) is recommended.").format(pe=pe)
    return ui_text("The groundwater velocity is high. Results become less reliable; for such "
                   "sites a numerical model (e.g. FEFLOW) is recommended.")


def groundwater_plausibility(v, *, cv_ground=None, alpha=None, rb=None) -> GwPlausibility:
    """The class of the groundwater (heat-transport) velocity ``v`` [m/s] (its magnitude).

    ``cv_ground``: volumetric heat capacity of the ground [J/(m³·K)] (the Darcy velocity);
    ``alpha``: thermal diffusivity [m²/s] and ``rb``: borehole radius [m] (the Péclet number
    at the borehole).  Level 0 for |v| <= :data:`V_WARN`, 1 above it, 2 above
    :data:`V_STRONG`, 3 above :data:`V_BLOCK`; a value that is not a number is level 3.
    """
    number = _finite(v)
    if number is None:
        return GwPlausibility(3, ui_text("The groundwater velocity is not a valid number."),
                              None, None)
    speed = abs(number)
    cv, a, r = _finite(cv_ground), _finite(alpha), _finite(rb)
    darcy = speed * cv / WATER_HEAT_CAPACITY * _SECONDS_PER_DAY if cv is not None and cv > 0 else None
    pe = speed * r / (2.0 * a) if a is not None and a > 0 and r is not None and r > 0 else None
    if speed <= V_WARN:
        return GwPlausibility(0, None, pe, darcy)
    if speed > V_BLOCK:
        if darcy is not None:
            text = ui_text("The groundwater velocity of {v:g} m/s (about {q:.3g} m/day Darcy "
                           "velocity) is outside the range the model can represent (at most "
                           "0.01 m/s). Please check the unit.").format(v=speed, q=darcy)
        else:
            text = ui_text("The groundwater velocity of {v:g} m/s is outside the range the model "
                           "can represent (at most 0.01 m/s). Please check the unit.").format(
                v=speed)
        return GwPlausibility(3, text, pe, darcy)
    text = _w1(pe)
    if speed <= V_STRONG:
        return GwPlausibility(1, text, pe, darcy)
    if darcy is not None:
        text = text + ui_text(" This corresponds to a Darcy velocity of about {q:.2g} m/day. "
                              "Please check the unit: the field expects the heat-transport "
                              "velocity in m/s, not the hydraulic conductivity k_f or a value in "
                              "m/day.").format(q=darcy)
    else:
        text = text + ui_text(" Please check the unit: the field expects the heat-transport "
                              "velocity in m/s, not the hydraulic conductivity k_f or a value in "
                              "m/day.")
    return GwPlausibility(2, text, pe, darcy)


# ---------------------------------------------------------------------------
# the collector of problems
# ---------------------------------------------------------------------------
class _Problems:
    """Errors and warnings of one validation; ``prefix``: the BHE system's name (joint runs)."""

    def __init__(self):
        self.errors: list = []
        self.warnings: list = []
        self.prefix: Optional[str] = None

    def _named(self, text):
        return ui_join(": ", [str(self.prefix), text]) if self.prefix else text

    def error(self, field, problem) -> None:
        line = self._named(ui_join(": ", [field, problem]))
        if line not in self.errors:
            self.errors.append(line)

    def warn(self, text) -> None:
        line = self._named(text)
        if line not in self.warnings:
            self.warnings.append(line)

    def raise_errors(self) -> list:
        """Raise one InputError listing every error; else return the warnings."""
        if self.errors:
            message = (ui_text("The calculation cannot start because of these inputs:") + "\n"
                       + ui_join("\n", ["- " + line for line in self.errors]))
            raise InputError(message, None, details="\n".join(str(e) for e in self.errors))
        return list(self.warnings)


def _whole(value) -> Optional[int]:
    """``value`` as an int when it is a whole number (an int, or a float without a
    fraction), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, numbers.Integral):
        return int(value)
    number = _finite(value)
    if number is not None and float(number).is_integer():
        return int(number)
    return None


def _check_time(p: _Problems, years, operate_years=None, start_year=None, *,
                has_years: bool = True) -> None:
    """years an integer >= 1; operate_years an integer 1 <= operate_years <= years (None:
    the whole period); start_year an integer >= 0."""
    y = _whole(years) if has_years else None
    if has_years and (y is None or y < 1):
        p.error(ui_text("Years"), ui_text("must be a whole number of at least 1 (is {value})")
                .format(value=str(years)))
    if operate_years is not None:
        op = _whole(operate_years)
        if op is None or op < 1:
            p.error(ui_text("Operating years"),
                    ui_text("must be a whole number of at least 1 (is {value})").format(
                        value=str(operate_years)))
        elif y is not None and y >= 1 and op > y:
            p.error(ui_text("Operating years"),
                    ui_text("must not be more than the {years} years of the period (is {value})")
                    .format(years=y, value=op))
    if start_year is not None:
        s = _whole(start_year)
        if s is None or s < 0:
            p.error(ui_text("Start year"),
                    ui_text("must be a whole number of 0 or more (is {value})").format(
                        value=str(start_year)))


def _check_demand(p: _Problems, demand, hours_per_value: Optional[int]) -> None:
    """Every load value finite (the first bad one named by its time), all zero: a warning."""
    import numpy as np

    q = np.asarray(demand, dtype=float).ravel()
    if not q.size:
        p.error(ui_text("Load profile"), ui_text("has no values"))
        return
    bad = np.flatnonzero(~np.isfinite(q))
    if bad.size:
        i = int(bad[0])
        h = int(hours_per_value or 1)
        hour0 = i * h
        year = hour0 // _HOURS_PER_YEAR + 1
        if h >= 730:
            where = ui_text("year {year}, month {month}").format(year=year, month=i % 12 + 1)
        elif h >= 24:
            where = ui_text("year {year}, day {day}").format(
                year=year, day=(hour0 % _HOURS_PER_YEAR) // 24 + 1)
        else:
            where = ui_text("year {year}, day {day}, hour {hour}").format(
                year=year, day=(hour0 % _HOURS_PER_YEAR) // 24 + 1, hour=hour0 % 24)
        p.error(ui_text("Load profile"),
                ui_text("{count} value(s) are not valid numbers, the first is value {n} "
                        "({where})").format(count=int(bad.size), n=i + 1, where=where))
        return
    if not np.any(q != 0.0):
        p.warn(ui_text("Load profile: every value is 0, so the ground gets no load."))


def _positive(p: _Problems, flat: dict, key: str, field, unit: str) -> None:
    """``flat[key]`` (when given) must be a number > 0."""
    if key not in flat or flat[key] is None:
        return
    number = _finite(flat[key])
    if number is None:
        p.error(field, ui_text("is not a valid number"))
    elif number <= 0.0:
        p.error(field, ui_text("must be greater than 0 (is {value:g} {unit})").format(
            value=number, unit=unit))


def _check_site(p: _Problems, flat: dict) -> None:
    """The ground: λ, cᵥ (and α) > 0, T0 finite (unusual: a warning), the groundwater."""
    _positive(p, flat, "thermal_conductivity_soil", ui_text("Ground thermal conductivity (λ)"),
              "W/(m·K)")
    _positive(p, flat, "volumetric_heat_capacity_soil", ui_text("Ground heat capacity (cᵥ)"),
              "J/(m³·K)")
    _positive(p, flat, "thermal_diffusivity_soil", ui_text("Ground thermal diffusivity"), "m²/s")
    if flat.get("soil_temperature_boundary") is not None:
        t0 = _finite(flat["soil_temperature_boundary"])
        if t0 is None:
            p.error(ui_text("Undisturbed ground temperature"), ui_text("is not a valid number"))
        else:
            t0_c = t0 - _KELVIN
            if not T0_RANGE_C[0] <= t0_c <= T0_RANGE_C[1]:
                p.warn(ui_text("Undisturbed ground temperature {t:g} °C is unusual (expected "
                               "{lo:g} to {hi:g} °C).").format(t=t0_c, lo=T0_RANGE_C[0],
                                                               hi=T0_RANGE_C[1]))
    if flat.get("advection_velocity") is not None:
        v = _finite(flat["advection_velocity"])
        if v is None:
            p.error(ui_text("Groundwater velocity"), ui_text("is not a valid number"))
            return
        d_b = _finite(flat.get("borehole_diameter"))
        gw = groundwater_plausibility(v, cv_ground=flat.get("volumetric_heat_capacity_soil"),
                                      alpha=flat.get("thermal_diffusivity_soil"),
                                      rb=None if d_b is None else d_b / 2.0)
        if gw.level >= 3:
            p.error(ui_text("Groundwater velocity"), gw.text)
        elif gw.level >= 1:
            p.warn(gw.text)


def _check_system(p: _Problems, flat: dict, *, length: bool = True) -> None:
    """The BHE and the fluid: values > 0 and the pipe geometry 0 < r_i < r_o < r_b."""
    if length:
        _positive(p, flat, "length", ui_text("Borehole depth"), "m")
    _positive(p, flat, "flow_rate_fluid", ui_text("Volume flow"), "kg/s")
    _positive(p, flat, "density_fluid", ui_text("Fluid density"), "kg/m³")
    _positive(p, flat, "specific_heat_capacity_fluid", ui_text("Fluid heat capacity"), "J/(kg·K)")
    _positive(p, flat, "viscosity_fluid", ui_text("Fluid viscosity"), "Pa·s")
    _positive(p, flat, "thermal_conductivity_fluid", ui_text("Fluid thermal conductivity"),
              "W/(m·K)")
    _positive(p, flat, "conductivity_grout", ui_text("Grout λ"), "W/(m·K)")
    _positive(p, flat, "volumetric_heat_capacity_grout", ui_text("Grout heat capacity"),
              "J/(m³·K)")
    d_b = _finite(flat.get("borehole_diameter"))
    d_o = _finite(flat.get("outer_diameter_pipe_in"))
    wall = _finite(flat.get("pipe_wall_thickness_in"))
    if "borehole_diameter" in flat and (d_b is None or d_b <= 0.0):
        p.error(ui_text("Borehole diameter"), ui_text("must be greater than 0"))
        d_b = None
    if "outer_diameter_pipe_in" in flat and (d_o is None or d_o <= 0.0):
        p.error(ui_text("Pipe outside diameter"), ui_text("must be greater than 0"))
        d_o = None
    if "pipe_wall_thickness_in" in flat and (wall is None or wall <= 0.0):
        p.error(ui_text("Pipe wall thickness"), ui_text("must be greater than 0"))
        wall = None
    if d_o is not None and wall is not None and d_o - 2.0 * wall <= 0.0:
        p.error(ui_text("Pipe wall thickness"),
                ui_text("must be less than half the pipe outside diameter ({wall:g} mm, outside "
                        "diameter {d:g} mm)").format(wall=wall * 1000.0, d=d_o * 1000.0))
    if d_o is not None and d_b is not None and d_o >= d_b:
        p.error(ui_text("Pipe outside diameter"),
                ui_text("must be smaller than the borehole diameter ({d:g} mm, borehole "
                        "{b:g} mm)").format(d=d_o * 1000.0, b=d_b * 1000.0))


def _check_limits(p: _Problems, flat: dict, *, optimize: bool) -> None:
    """The limits: finite numbers; an optimization also 0 < L_min < L_max, T_min < T_max,
    d_min > 0 and ΔT_max > 0 (a simulation with T_min >= T_max only skips the fluid check)."""
    names = {"T_min": ui_text("T_min"), "T_max": ui_text("T_max"),
             "Delta_T_max_border": ui_text("Max. ground ΔT at the property boundary"),
             "L_min": ui_text("Min. depth"), "L_max": ui_text("Max. depth"),
             "d_min": ui_text("BHE distance")}
    values = {}
    for key, field in names.items():
        if key not in flat or flat[key] is None:
            continue
        number = _finite(flat[key])
        if number is None:
            p.error(field, ui_text("is not a valid number"))
        values[key] = number
    if not optimize:
        return
    if values.get("L_min") is not None and values["L_min"] <= 0.0:
        p.error(names["L_min"], ui_text("must be greater than 0 (is {value:g} m)").format(
            value=values["L_min"]))
    if (values.get("L_min") is not None and values.get("L_max") is not None
            and not values["L_min"] < values["L_max"]):
        p.error(names["L_max"], ui_text("must be greater than the min. depth ({lo:g} m; is "
                                        "{hi:g} m)").format(lo=values["L_min"],
                                                            hi=values["L_max"]))
    if (values.get("T_min") is not None and values.get("T_max") is not None
            and not values["T_min"] < values["T_max"]):
        p.error(names["T_max"], ui_text("must be greater than T_min ({lo:g} °C; is {hi:g} °C)")
                .format(lo=values["T_min"] - _KELVIN, hi=values["T_max"] - _KELVIN))
    for key, unit in (("d_min", "m"), ("Delta_T_max_border", "K")):
        if values.get(key) is not None and values[key] <= 0.0:
            p.error(names[key], ui_text("must be greater than 0 (is {value:g} {unit})").format(
                value=values[key], unit=unit))


def _check_params(flat: dict, *, optimize: bool = False, limits: bool = False,
                  site: bool = True, system: bool = True, length: bool = True,
                  problems: Optional[_Problems] = None) -> _Problems:
    """The checks of the flat SI parameters (``params_builder.flatten_parameters``) shared by
    every run: ``site`` the ground (λ, cᵥ, T0, groundwater), ``system`` the BHE and the
    fluid (``length``: the borehole depth too), ``limits`` the constraints (``optimize``:
    with the rules of an optimization).  Returns the collector (errors, warnings)."""
    p = problems if problems is not None else _Problems()
    if site:
        _check_site(p, flat)
    if system:
        _check_system(p, flat, length=length)
    if limits or optimize:
        _check_limits(p, flat, optimize=optimize)
    return p


def _flat(p: _Problems, nested: dict) -> Optional[dict]:
    """The flat SI parameters of ``nested`` (None, with an error, when they cannot be read)."""
    from .adapters import params_builder

    try:
        return params_builder.flatten_parameters(nested)
    except Exception as exc:  # pylint: disable=broad-exception-caught  # named as an input error
        if "direction" in str(exc):
            p.error(ui_text("Groundwater"), ui_text("the flow direction is missing (it is needed "
                                                    "when the velocity is not 0)"))
        else:
            p.error(ui_text("Parameters"), ui_text("a value cannot be read ({error})").format(
                error=str(exc)))
        return None


def _labels(name, n: int, names=None) -> list:
    """The labels of ``n`` boreholes (their names, else 1, 2, ...; the system's name first
    in a joint run)."""
    out = []
    for i in range(n):
        label = str(names[i]) if names is not None and i < len(names) and names[i] else str(i + 1)
        out.append(f"{name} {label}" if name else label)
    return out


def _check_positions(p: _Problems, groups: list, d_b: Optional[float]) -> None:
    """Finite positions; two boreholes closer than the borehole diameter ``d_b``: an error,
    closer than :data:`CLOSE_BOREHOLES_M`: a warning.  ``groups``: ``[(name, (n, 2)
    positions, names)]`` (name None in a single-plant run; one check over all groups)."""
    import numpy as np
    from scipy.spatial import cKDTree

    points, labels = [], []
    for name, xy, names in groups:
        if xy is None:
            continue
        xy = np.asarray(xy, dtype=float).reshape(-1, 2)
        own = _labels(name, len(xy), names)
        bad = np.flatnonzero(~np.isfinite(xy).all(axis=1))
        if bad.size:
            p.error(ui_text("Borehole positions"),
                    ui_text("{count} position(s) are not valid numbers (first: borehole {first})")
                    .format(count=int(bad.size), first=own[int(bad[0])]))
        keep = np.isfinite(xy).all(axis=1)
        points.append(xy[keep])
        labels += [own[i] for i in np.flatnonzero(keep)]
    if not points:
        return
    pts = np.vstack(points)
    if len(pts) < 2:
        return
    reach = max(CLOSE_BOREHOLES_M, d_b or 0.0)
    pairs = cKDTree(pts).query_pairs(r=reach, output_type="ndarray")
    if not len(pairs):
        return
    dist = np.linalg.norm(pts[pairs[:, 0]] - pts[pairs[:, 1]], axis=1)
    order = np.argsort(dist, kind="stable")
    pairs, dist = pairs[order], dist[order]

    def shown(mask):
        rows = [f"{labels[i]}–{labels[j]} ({d:.2f} m)"
                for (i, j), d in zip(pairs[mask][:_PAIRS_SHOWN], dist[mask][:_PAIRS_SHOWN])]
        return ", ".join(rows) + (" …" if int(mask.sum()) > _PAIRS_SHOWN else "")

    overlap = dist < d_b if d_b else np.zeros(len(dist), dtype=bool)
    close = (dist < CLOSE_BOREHOLES_M) & ~overlap
    if overlap.any():
        p.error(ui_text("Borehole positions"),
                ui_text("{n} pair(s) of boreholes are closer than the borehole diameter ({d:g} mm): "
                        "{pairs}").format(n=int(overlap.sum()), d=d_b * 1000.0,
                                          pairs=shown(overlap)))
    if close.any():
        p.warn(ui_text("Borehole positions: {n} pair(s) of boreholes are closer than {m:g} m: "
                       "{pairs}. Boreholes this close influence each other strongly; check the "
                       "positions.").format(n=int(close.sum()), m=CLOSE_BOREHOLES_M,
                                            pairs=shown(close)))


def _hours_per_value(cfg) -> Optional[int]:
    try:
        return int(cfg.profile_resolution()[0])
    except Exception:  # pylint: disable=broad-exception-caught  # the profile is checked elsewhere
        return None


def _check_start_length(p: _Problems, value, flat: dict) -> None:
    """A start length: finite; outside [L_min, L_max] it is clipped (a warning)."""
    number = _finite(value)
    if number is None:
        p.error(ui_text("Start length"), ui_text("is not a valid number"))
        return
    lo, hi = _finite(flat.get("L_min")), _finite(flat.get("L_max"))
    if lo is None or hi is None or not lo < hi:
        return
    if not lo <= number <= hi:
        p.warn(ui_text("Start length {value:g} m lies outside the min. / max. depth ({lo:g} to "
                       "{hi:g} m): {used:g} m is used.").format(
            value=number, lo=lo, hi=hi, used=min(max(number, lo), hi)))


# ---------------------------------------------------------------------------
# the run services' checks
# ---------------------------------------------------------------------------
def validate_simulation(cfg) -> list:
    """Check a :class:`~backend.models.config.SimulationConfig`: raises one InputError with
    every problem, else returns the warnings (UiText) for ``result.metadata["notes"]``."""
    p = _Problems()
    _check_time(p, cfg.years, cfg.operate_years, cfg.start_year)
    _check_demand(p, cfg.demand_w, _hours_per_value(cfg))
    flat = _flat(p, cfg.parameters)
    if flat is not None:
        _check_params(flat, limits=bool(cfg.check_limits), problems=p)
    _check_positions(p, [(None, cfg.positions, None)],
                     None if flat is None else _finite(flat.get("borehole_diameter")))
    return p.raise_errors()


def validate_optimization(cfg) -> list:
    """Check an :class:`~backend.models.config.OptimizationConfig` (as
    :func:`validate_simulation`, with the limits and the design inputs)."""
    p = _Problems()
    _check_time(p, cfg.years, None, cfg.start_year)
    _check_demand(p, cfg.demand_w, _hours_per_value(cfg))
    n = _whole(cfg.n_boreholes)
    if n is None or n < 1:
        p.error(ui_text("Number of boreholes"),
                ui_text("must be a whole number of at least 1 (is {value})").format(
                    value=str(cfg.n_boreholes)))
    flat = _flat(p, cfg.parameters)
    if flat is not None:
        _check_params(flat, optimize=True, length=False, problems=p)
        _check_start_length(p, cfg.initial_length, flat)
    if cfg.mode == "length":
        given = cfg.fixed_positions if cfg.fixed_positions is not None else cfg.start_positions
        if given is None and cfg.polygon is None:
            p.error(ui_text("Borehole positions"),
                    ui_text("the length optimization needs borehole positions or an available "
                            "area"))
    else:
        given = cfg.pilot_positions
        if cfg.polygon is None:
            p.error(ui_text("Available area"), ui_text("the system design needs an available "
                                                       "area"))
    _check_positions(p, [(None, given, None)],
                     None if flat is None else _finite(flat.get("borehole_diameter")))
    return p.raise_errors()


def validate_multi(cfg) -> list:
    """Check a :class:`~backend.models.multi.MultiSystemConfig`: every system (its name in
    front of its lines) and the site once (as :func:`validate_simulation`)."""
    from .services.multi_system_service import _flat_of

    p = _Problems()
    groups, d_b = [], None
    for X, s in enumerate(cfg.systems):
        p.prefix = str(s.name)
        _check_time(p, None, s.operate_years, s.start_year, has_years=False)
        hours = None
        try:
            hours = int(s.profile_resolution()[0])
        except Exception:  # pylint: disable=broad-exception-caught  # checked by SystemSpec
            pass
        _check_demand(p, s.demand_w, hours)
        try:
            flat = _flat_of(s, cfg)
        except Exception as exc:  # pylint: disable=broad-exception-caught  # an input error
            if "direction" in str(exc):
                p.error(ui_text("Groundwater"), ui_text("the flow direction is missing (it is "
                                                        "needed when the velocity is not 0)"))
            else:
                p.error(ui_text("Parameters"), ui_text("a value cannot be read ({error})").format(
                    error=str(exc)))
            flat = None
        opt = s.role == "opt"
        if flat is not None:
            _check_params(flat, site=False, length=False, limits=True, optimize=opt, problems=p)
            if X == 0:
                p.prefix = None             # the site is shared: checked once, without a name
                _check_site(p, flat)
                p.prefix = str(s.name)
            if d_b is None or (_finite(flat.get("borehole_diameter")) or 0.0) > d_b:
                d_b = _finite(flat.get("borehole_diameter"))
        if opt:
            if flat is not None:
                _check_start_length(p, s.length, flat)
            n = _whole(s.n_boreholes)
            if n is None or n < 1:
                p.error(ui_text("Number of boreholes"),
                        ui_text("must be a whole number of at least 1 (is {value})").format(
                            value=str(s.n_boreholes)))
        else:
            length = _finite(s.length)
            if length is None or length <= 0.0:
                p.error(ui_text("Borehole depth"), ui_text("must be greater than 0 (is {value} m)")
                        .format(value=str(s.length)))
        given = s.pilot_positions if s.designs_positions else s.positions
        groups.append((str(s.name), given, getattr(s, "names", None)
                       if not s.designs_positions else None))
    p.prefix = None
    _check_positions(p, groups, d_b)
    return p.raise_errors()


def add_notes(metadata: dict, warnings) -> None:
    """Append the validation ``warnings`` to ``metadata["notes"]`` (once each)."""
    if not warnings:
        return
    notes = metadata.get("notes")
    if notes is None:
        metadata["notes"] = notes = []
    elif not isinstance(notes, list):
        metadata["notes"] = notes = list(notes)
    for text in warnings:
        if text not in notes:
            notes.append(text)


__all__ = ["WATER_HEAT_CAPACITY", "V_WARN", "V_STRONG", "V_BLOCK", "CLOSE_BOREHOLES_M",
           "T0_RANGE_C", "GwPlausibility", "groundwater_plausibility", "validate_simulation",
           "validate_optimization", "validate_multi", "add_notes"]
