# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Several coupled BHE systems on neighbouring plots: simulation and optimization.

The plants share one ground, so their fields interact; v2's multi-population
model (``optigeos_v2.multipop``) computes them together, one population per
system (the coupled-1D ansatz: every system has one depth profile).  Per system:
BHE type and borehole radius, fluid and its total flow, load, operating years on
the common timeline, and -- when optimized -- the goal (length only, or length
and positions), its area and its limits.  The site is shared (layers, T0, qGEO,
groundwater); each BHE system averages the layers down to its own depth, cross terms
down to the shallower one.

Soil (the soil and flow batch).  With a layer table (``cfg.soil_profile``) each system
X uses the layers averaged down to its own depth d_X (:func:`run_soil_depths`: a
simulated system its borehole length, an optimized one ``SystemSpec.soil_depth``, its
reference depth or start length), as in a calculation of that system alone: λ_X, α_X,
the gradient and its multipole resistances.  The terms between two systems use the
layers averaged down to min(d_X, d_Y) (:func:`_cross_soils`); the soil sensors and the
map read each source system's heat with that system's soil.  The final state of an
optimization averages each system again down to its own final length
(:meth:`_Setup.at_lengths`, :func:`final_soil_depths`).  The undisturbed ground
temperature follows the layers in every run (``geothermal_profile`` of the soil
section).  Without a table, or with one of a single soil, every system uses
``cfg.soil`` as before.

Length correction (the soil and flow batch).  When the final state's soil differs from
the one of the optimization, or a variable flow applies to a constrained system, the
final lengths are corrected with the final check's physics, the positions kept
(:func:`_correct_joint_lengths`): each optimized system for its own limits, then every
optimized system by the same percentage for the joint limits (the hull, the fluid
limits of the simulated systems).

Flow (the soil and flow batch).  A system with a fixed-spread variable flow
(``SystemSpec.flow_control``, hourly profile, 1-h common step) gets the quasi-steady
flow correction of ``backend.services.flow_control`` on its own outlet
(:func:`_apply_flow_control`); the terms between systems keep the design flow.
Every system's result has ``metadata["flow"]``, and a laminar flow gets a note.

All plants run on one time axis with the smallest calculation step of the
plants (``MultiSystemConfig.step_hours``, see :mod:`backend.models.timestep`):
a load is averaged onto that step, or held over each of its values when the
profile is coarser; operating windows, critical times and the soil readings
count steps of that axis.

Optimization (v2's ``solve_multi_systems``):

    min  sum over optimized plants X of N_X L_X^2
    s.t. T_min^X <= T_out^X(t*) <= T_max^X   every plant (simulated ones included,
                                              "do no harm"), t* its critical hours
                                              within its own operating years
         |dT| of plant X's own field <= dT_max^X on X's boundary (optimized plants)
         |dT| of the total field <= dT_hull on the convex hull of all areas
         every borehole in its buffered cell: d_min to its neighbours, to the
         pilots, to the boreholes of the other plants, d_neigh to the boundary
         L_min^X <= L_X <= L_max^X

The soil limits are read at z* (default: the mean over the plants of L/2,
following the design) at the end of the common horizon.

Peak loads (batch 13): a plant with a monthly profile can carry the peaks of the
monthly table (``SystemSpec.peaks``).  Its load on the common axis stays the monthly
mean; the outlet at the end of every peak window is added afterwards (``_Setup.events``,
``optigeos_v2.peak_pulse``), goes to the plant's ``result.peaks`` and is a candidate of
its critical times in an optimization.  On a common step shorter than a month (batch T3)
the pulses are taken at the true window ends and the monthly values are read at a step
next to each peak, inside its month; a peak whose window begins at its month start stays
approximate there.  The system then gets one run note and its result
``metadata["peak_step"]`` (:mod:`backend.services.peak_notes`).

The convergence thresholds (``cfg.solver_options``, the first optimized plant's
settings) stop a solve after two successive accepted iterations in which no
optimized length changed by ``stop_length`` or more and no free borehole moved by
``stop_position`` or more, when the design keeps the limits of the final check
at the checked times (``optimization_service.apply_early_stop``).

With a run store a joint run writes a run folder like a single run: the joint
configuration (``joint_config.json``) and each plant's inputs and outputs in
``plant_<index>_<name>/`` (the file names of a single run), the common time
axis, the shared soil map, the convergence history of an optimization and the
manifest (see ``backend/README.md``).  The positional files are in the run's CRS
(``cfg.georef``, :mod:`backend.io.loaders`); the notes of ``joint_config.json`` and of the
manifest are English (batch T3).

Where the fluid limits apply (batch P1, OW-01): each system has its own
``SystemSpec.fluid_reference`` ("outlet" = the BHE outlet, the default and the behaviour
before; "inlet" = the BHE inlet; "mean").  The checked temperature of system X is its
outlet minus the shift ``w loads[X] / C_f,X`` (:mod:`backend.models.fluid_reference`,
:func:`_fluid_shifts`; E-space with peaks): the plant results carry the reference
(``min/max_checked_temperature``), the joint simulation's check,
the optimizer (``fluid_shift`` of ``solve_multi_systems``), its live readings, the
exchange of critical hours and the length correction all use it.  The readings keep
their keys ``t_out_min`` / ``t_out_max``; a system's ``limits`` get ``"fluid_reference"``
only when it is not the outlet.  With every system at the outlet every path is the one
of before.

Cancel (batch T3): a joint simulation runs inside ``optigeos_v2.cancel.scope(should_cancel)``,
so the core's cancel points in the model build, the march and the soil readings stop it
too; it is also checked after the soil map.  A cancelled joint simulation returns None
(its manifest says "cancelled").  The joint optimization keeps its cooperative stop at
the next iteration (no scope).
"""
from __future__ import annotations

import copy
import dataclasses
import functools
import math
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import numpy as np
from shapely.geometry import MultiPolygon
from shapely.ops import unary_union

from optigeos_v2 import cancel

from ..adapters import params_builder
from ..callbacks.progress import OptimizationCallback, SimulationProgress
from ..errors import InputError, ModelNumericsError
from ..i18n import in_english, ui_join, ui_text
from ..io import loaders
from ..io.run_store import RunRecord, RunStore, log_exception, safe_name
from ..layout.convex_parts import (boundary_sensors, keep_off_points, make_geometry,
                                   polygon_parts, separate_close_cells)
from ..layout.start_layout import geometry_from_layout
from ..models import fluid_reference, timestep
from ..models.multi import MultiSimulationResult, MultiSystemConfig, PlantSimulationResult, nan_outside
from ..models.results import OptimizationResult, SoilField
from ..models.soil_profile import (average_layers, average_summary, groundwater_at, is_homogeneous,
                                   joint_velocity, soil_flat_at, soil_section_at)
from .final_check import (BIND_TOL_K, CORRECTION_MAX_EVALS, JOINT_MAX_STATES, LIMIT_TOL_K,
                          CorrectionCancelled, correction_basis, correction_grid,
                          final_check_warning, grid_length_search, joint_correction_notes,
                          limit_margin)
from .optimization_service import (CELL_TOL_M, _constraints, _options, _to_array,
                                   apply_early_stop, cell_excess, cells_error, event_describer,
                                   exchange_notes, flag_violations,
                                   given_start, length_rounding_note, limit_violations,
                                   manifest_status, readings_feasible, rounded_length,
                                   shallow_depth_notes, shallow_depth_risk, soil_averaging_info,
                                   soil_averaging_notes, solve_with_exchange, start_cells,
                                   violations_note,
                                   write_convergence_npz)
from .peak_notes import peak_step_info, peak_step_note
from .simulation_service import (check_finite, free_cooling_entry, free_cooling_length_note,
                                 free_cooling_notes, grid_step, map_grid, map_inner_radius,
                                 map_points, map_region, numerics_context, peak_events,
                                 peak_note, peak_result, save_simulation_outputs,
                                 soil_field_of, write_peak_loads_csv,
                                 write_series_csv, write_soil_field_npz)

_KELVIN = 273.15
_HOURS = 8760          # hours of a year (time_years); the axis counts steps, see _Setup
KNOBS = dict(n_seg=6, n_times=20, n_fine=220, n_quad_f=160)   # v2's multipop defaults
_SYSTEM_KEYS = tuple(k for k in params_builder.FLUID_KEYS + params_builder.BHE_KEYS
                     if k not in ("length", "flow_rate_fluid"))
DEPTH_MODES = ("moving", "start", "fixed", "argmax")
# a system's own soil (ModelBuilder's sys_defs[X]["soil"]): λ, α and the gradient, SI floats
OWN_SOIL_KEYS = ("thermal_conductivity_soil", "thermal_diffusivity_soil", "geothermal_gradient")


def _system_params(flat: dict) -> dict:
    """A plant's own fluid and BHE values for the model builder (over plant 1's base).

    The Double-U inlet wiring is always set: a plant without the key would
    otherwise take plant 1's wiring from the base (the core's default is adjacent).
    """
    params = {k: flat[k] for k in _SYSTEM_KEYS if k in flat}
    params["flow_configuration_2U"] = flat.get("flow_configuration_2U", "adjacent")
    return params


def _plant_flow_configuration_2U(system) -> Optional[str]:
    """A plant's Double-U inlet wiring for the run record: "adjacent" or "diagonal"
    (the value its model builder gets, see :func:`_system_params`), None for 1U."""
    if system.bhe_type != "2U":
        return None
    if system.flat is not None:
        return system.flat.get("flow_configuration_2U", "adjacent")
    bhe = (system.parameters or {}).get("bhe") or {}
    return bhe.get("flow_configuration_2U", "adjacent")


class _Cancelled(Exception):
    pass


def _named(name, note) -> str:
    """``"{name}: {note}"``: a note of one BHE system with its name in front, both kept as
    they were made (``backend.i18n.ui_join``: a language-neutral note stays one)."""
    return ui_join(": ", [str(name), str(note)])


def _reference(system) -> str:
    """Where the fluid limits of ``system`` (a SystemSpec) apply (batch P1, OW-01): "outlet",
    "inlet" or "mean" ("outlet" without the field)."""
    return fluid_reference.normalise(getattr(system, "fluid_reference", None))


def _fluid_shift_of(setup: "_Setup", X: int, c_f: float) -> Optional[np.ndarray]:
    """The shift of system ``X``'s checked temperature (batch P1): ``w loads[X] / C_f`` of
    every step, with peak loads followed by ``w load / C_f`` of every peak event of X
    (E-space, as the optimizer counts the ids); None for the outlet.  ``c_f``: the model's
    ``C_f`` of X (total flow times c_p, the inlet's ``T_out - load / C_f``)."""
    ref = _reference(setup.systems[X])
    shift = fluid_reference.shift_series(setup.loads[X], float(c_f), ref)
    if shift is None:
        return None
    events = setup.events.get(X)
    if events is not None:
        at_events = fluid_reference.shift_series(np.asarray(events.load_w, dtype=float),
                                                 float(c_f), ref)
        shift = np.concatenate((shift, at_events))
    return shift


def _fluid_shifts(setup: "_Setup", c_f) -> Optional[dict]:
    """``{X: E-space shift}`` of the systems whose limits do not apply to the outlet
    (:func:`_fluid_shift_of`; ``c_f[X]``: the builder's ``C_f``); None when every system
    uses the outlet (every path as before)."""
    out = {}
    for X in range(len(setup.systems)):
        shift = _fluid_shift_of(setup, X, c_f[X])
        if shift is not None:
            out[X] = shift
    return out or None


def _limits_entry(system, limits: dict) -> dict:
    """``limits`` with ``"fluid_reference"`` when ``system``'s limits do not apply to the
    outlet (batch P1; absent: the outlet)."""
    ref = _reference(system)
    if not fluid_reference.is_default(ref):
        limits["fluid_reference"] = ref
    return limits


def _layered(cfg: MultiSystemConfig) -> bool:
    """The systems average a layer table each: ``cfg.soil_profile`` with more than one soil
    (a table of one soil gives every depth the same values, so ``cfg.soil`` is used)."""
    return bool(cfg.soil_profile) and cfg.soil is not None and not is_homogeneous(cfg.soil_profile)


def _run_depth(cfg: MultiSystemConfig, system) -> Optional[float]:
    """The depth [m] ``system`` is averaged down to during the run (its ``soil_depth``, else
    the legacy common ``cfg.soil_average_depth``), whatever the table."""
    depth = system.soil_depth if system.soil_depth is not None else cfg.soil_average_depth
    return None if depth is None else float(depth)


def _final_depths(cfg: MultiSystemConfig, lengths) -> list:
    """The depths [m] of the final state, whatever the table: each system's own length, or
    the deepest length for every system when no system has its own ``soil_depth`` (the
    legacy common soil of a configuration made before the soil and flow batch)."""
    if all(s.soil_depth is None for s in cfg.systems):
        return [float(max(lengths))] * len(cfg.systems)
    return [float(v) for v in lengths]


def run_soil_depths(cfg: MultiSystemConfig) -> list:
    """The depth [m] each system's soil is averaged down to during the run: its
    ``SystemSpec.soil_depth`` (a simulated system its borehole length, an optimized one its
    reference depth, else its start length), else ``cfg.soil_average_depth``.  ``[None] * S``
    without a layer table or with a table of one soil (every system uses ``cfg.soil``)."""
    if not _layered(cfg):
        return [None] * len(cfg.systems)
    return [_run_depth(cfg, s) for s in cfg.systems]


def final_soil_depths(cfg: MultiSystemConfig, lengths) -> list:
    """The depths [m] of the final state of an optimization at the final ``lengths``: each
    system its own length (a simulated system its borehole length), or, when no system has
    its own ``soil_depth`` (legacy), the deepest length for all.  ``[None] * S`` without a
    layer table or with a table of one soil."""
    if not _layered(cfg):
        return [None] * len(cfg.systems)
    return _final_depths(cfg, lengths)


def joint_groundwater_velocity(cfg: MultiSystemConfig, depths) -> Optional[float]:
    """The one groundwater velocity [m/s] of a joint run whose systems' soil is averaged down
    to ``depths`` [m] (a None entry: the system's :func:`_run_depth`): v times the smallest
    aquifer share over the systems (batch P2, decision 6, :func:`~backend.models.soil_profile.
    joint_velocity`), so no system gets more flow than in a calculation of its own.  None
    without the profile keys (groundwater off, v 0, or every layer marked: ``cfg.soil``'s
    velocity as it is)."""
    if not cfg.soil_profile or cfg.soil is None:
        return None
    full = [d if d is not None else _run_depth(cfg, s) for s, d in zip(cfg.systems, depths)]
    return joint_velocity(cfg.soil_profile, full)


def system_soil_section(cfg: MultiSystemConfig, system, depth=None, velocity=None) -> dict:
    """The nested soil section of ``system``: ``cfg.soil`` (a copy) for ``depth`` None, else
    the layers of ``cfg.soil_profile`` averaged down to ``depth`` [m]
    (:func:`~backend.models.soil_profile.soil_section_at`).  Batch P2: the advection gets the
    joint run's one velocity, ``velocity`` [m/s], else that of the run's depths
    (:func:`joint_groundwater_velocity`; nothing without the profile keys)."""
    if depth is None or not cfg.soil_profile:
        return dict(cfg.soil or {})
    if velocity is None:
        velocity = joint_groundwater_velocity(cfg, [None] * len(cfg.systems))
    return soil_section_at(cfg.soil, cfg.soil_profile, depth, velocity=velocity)[0]


def _cross_soils(cfg: MultiSystemConfig, depths) -> Optional[dict]:
    """``{(X, Y): {"thermal_conductivity_soil", "thermal_diffusivity_soil"}}`` (X < Y): the
    layers averaged down to the shallower depth min(d_X, d_Y) of the two systems (SI floats,
    the values of :func:`system_soil_section`).  None without a layer table (or one of a
    single soil); a pair with a depth None has no entry (ModelBuilder's rule then)."""
    if not _layered(cfg):
        return None
    out = {}
    S = len(cfg.systems)
    for X in range(S):
        for Y in range(X + 1, S):
            if depths[X] is None or depths[Y] is None:
                continue
            flat = soil_flat_at(cfg.soil_profile, min(float(depths[X]), float(depths[Y])))
            if not flat or "thermal_diffusivity_soil" not in flat:
                continue
            out[(X, Y)] = {"thermal_conductivity_soil": float(flat["thermal_conductivity_soil"]),
                           "thermal_diffusivity_soil": float(flat["thermal_diffusivity_soil"])}
    return out


def _depth_key(depths) -> tuple:
    return tuple(None if d is None else round(float(d), 6) for d in depths)


def _flat_of(system, cfg, depth=None, velocity=None) -> dict:
    """Flat SI parameters of one plant: its own soil section (:func:`system_soil_section`,
    the site's soil averaged down to ``depth``; None: ``cfg.soil`` as it is; ``velocity``:
    the joint run's one groundwater velocity, batch P2).  A plant with ready flat parameters
    (``SystemSpec.flat``) keeps them."""
    if system.flat is not None:
        return dict(system.flat)
    nested = dict(system.parameters)
    if cfg.soil is not None:
        nested["soil"] = system_soil_section(cfg, system, depth, velocity=velocity)
    return params_builder.flatten_parameters(nested)


class _ShiftedGeometry:
    """A plant's geometry manager in a frame centred on its own area.

    The flow-biased CVT weights exp(-beta x.v) are badly conditioned far from
    the origin (two boreholes can start on the same point), so the layout is
    made around the area's centroid; positions and cells come back in the run's
    common frame.  Fixed boreholes of the neighbours (``exclude``) closer than
    ``d_exclude`` to the area are cut out of it first, so no start position and
    no cell lies next to them.

    Since batch 7 the app's runs start from the layout made in the plant
    configuration (``SystemSpec.positions``, made by
    ``backend.layout.start_layout.compute_start_layout`` with the same rules); this
    run-time layout is kept for scripts, checks and the backend API (a system
    design given without positions).
    """

    def __init__(self, polygon, nb, pilots=None, exclude=None, d_exclude=0.0):
        from shapely.affinity import translate
        from shapely.geometry import Point

        c = polygon.centroid
        self.shift = np.array([c.x, c.y], float)
        local = translate(polygon, -c.x, -c.y)
        self.notes = []
        if exclude is not None and len(exclude) and d_exclude > 0:
            near = [p for p in np.asarray(exclude, float).reshape(-1, 2)
                    if polygon.distance(Point(p)) < d_exclude]
            if near:
                holes = unary_union([Point(p - self.shift).buffer(d_exclude, quad_segs=4) for p in near])
                cut = local.difference(holes)
                if not cut.is_empty and cut.area > 0.05 * local.area:
                    local = cut
                    self.notes.append(ui_text("{n} borehole(s) of the neighbouring BHE systems lie "
                                              "closer than {d:g} m to the area: this part stays "
                                              "free.")
                                      .format(n=len(near), d=d_exclude))
        self.fixed_points = None if pilots is None else np.asarray(pilots, float).reshape(-1, 2)
        local_pilots = None if self.fixed_points is None else self.fixed_points - self.shift
        self.geo = make_geometry(local, nb, fixed_points=local_pilots)
        self.n_fixed = self.geo.n_fixed
        self.notes += list(getattr(self.geo, "notes", []))

    def initialize_layout(self, advection_vector, beta="auto", delta=0.0, seed=None):
        pos = np.asarray(self.geo.initialize_layout(advection_vector, beta=beta, delta=delta, seed=seed),
                         float).reshape(-1, 2)
        self.notes = self.notes + [n for n in getattr(self.geo, "notes", []) if n not in self.notes]
        return pos + self.shift

    def get_spatial_constraints(self, d_bhe, d_neigh=None, has_length_var=True):
        from shapely.affinity import translate

        _lin, cells = self.geo.get_spatial_constraints(d_bhe, d_neigh, has_length_var=has_length_var)
        return None, [translate(cell, self.shift[0], self.shift[1]) for cell in cells]


# ---------------------------------------------------------------------------
# set-up shared by simulation and optimization
# ---------------------------------------------------------------------------
class _Setup:
    """Flat parameters, common time axis, loads, windows and the model builder.

    The axis has the smallest calculation step of the plants; ``windows`` and
    every index into a series count steps of it.  ``events`` {X: PeakEvents}: the peak
    events of the plants with peak loads on the axis (:meth:`_peak_events`);
    ``peak_steps`` {X: dict}: :func:`~backend.services.peak_notes.peak_step_info` of a
    plant whose peaks are not read exactly on the axis (its results'
    ``metadata["peak_step"]``).

    The soil (the soil and flow batch): ``soil_depths`` [m] (None: :func:`run_soil_depths`)
    are the depths each system's soil is averaged down to; ``flats[X]`` carries system X's
    own soil section, ``own_soil[X]`` its :data:`OWN_SOIL_KEYS`, ``cross_soil`` the soil
    between two systems (:func:`_cross_soils`, None without a layer table);
    ``soil_info`` / ``cross_info`` describe them for the result (``metadata["soil_systems"]``,
    ``metadata["soil_cross"]``).  The base parameters are ``flats[0]`` (the site: T0, the
    groundwater, ``geothermal_profile``).  :meth:`at_lengths` gives the set-up of the final
    state of an optimization.
    """

    def __init__(self, cfg: MultiSystemConfig, positions: list, soil_depths=None):
        self.cfg = cfg
        self.systems = list(cfg.systems)
        self.notes: list[str] = []
        self.soil_depths = (run_soil_depths(cfg) if soil_depths is None
                            else [None if d is None else float(d) for d in soil_depths])
        self._set_soil()

        t0 = cfg.start_year
        self.years = cfg.years
        self.step_hours = int(cfg.step_hours)
        per_year = timestep.steps_per_year(self.step_hours)
        nt = self.years * per_year
        self.time_sec = np.arange(1, nt + 1) * (self.step_hours * 3600.0)
        self.loads, self.windows, self.plant_steps = [], {}, []
        self.events = {}
        self.peak_steps = {}    # X -> peak_step_info (shared with the at_lengths copies)
        for X, s in enumerate(self.systems):
            hours, covered = s.profile_resolution()
            # averaged onto the common step (held over each value of a coarser profile)
            q = timestep.to_step(s.demand_w, hours, self.step_hours)
            first = int(s.start_year - t0) * per_year
            n_op = int(s.operate_years) * per_year
            if covered > 1:             # a full series over the operating years
                series = q
            else:                       # one year, repeated
                series = np.tile(q, int(s.operate_years))[:n_op]
            load = np.zeros(nt)
            load[first:first + n_op] = series
            self.loads.append(load)
            self.windows[X] = (first, first + n_op)
            self.plant_steps.append({"name": s.name, "setting_h": s.setting_hours,
                                     "profile_h": hours, "profile_years": covered,
                                     "step_h": s.step_hours})
            events = self._peak_events(X, s, int(s.start_year - t0), covered)
            if events is not None:
                self.events[X] = events

        self.positions = [np.asarray(p, float).reshape(-1, 2) for p in positions]
        self.members, k = [], 0
        for p in self.positions:
            self.members.append(np.arange(k, k + len(p)))
            k += len(p)
        self.nb = k
        base = dict(self.flats[0])
        base["number_of_boreholes"] = self.nb
        self.base = base
        self._builders = {}     # tuple(l_ref) -> ModelBuilder, see builder()
        # the set-ups of the final states (at_lengths), by their depths; shared by them all
        self._at = {_depth_key(self.soil_depths): self}

    def _set_soil(self) -> None:
        """``flats``, ``con``, ``own_soil``, ``cross_soil``, ``soil_info`` and ``cross_info``
        of ``soil_depths``; batch P2: ``velocity``, the joint run's one groundwater velocity
        (:func:`joint_groundwater_velocity`, None without the profile keys; every flat and so
        the base carry it), and ``groundwater[X]``, system X's record (its own aquifer
        thickness and depth, the joint velocity, ``gw_joint``) or None."""
        cfg = self.cfg
        self.velocity = joint_groundwater_velocity(cfg, self.soil_depths)
        self.flats = [_flat_of(s, cfg, d, velocity=self.velocity)
                      for s, d in zip(self.systems, self.soil_depths)]
        self.con = [_constraints(f) for f in self.flats]
        self.own_soil = [{k: float(f[k]) for k in OWN_SOIL_KEYS if k in f} for f in self.flats]
        self.cross_soil = _cross_soils(cfg, self.soil_depths)
        layers = (cfg.soil_profile or {}).get("layers")
        self._averages = []
        self.groundwater = []
        self.soil_info = []
        for X, (s, f) in enumerate(zip(self.systems, self.flats)):
            depth = self.soil_depths[X]
            if depth is None and cfg.soil_profile and s.flat is None:
                depth = _run_depth(cfg, s)      # a table of one soil: the nominal depth
            avg = average_layers(layers, depth) if (layers and depth is not None) else None
            self._averages.append(avg)
            record = None
            if self.velocity is not None and depth is not None:
                record = groundwater_at(cfg.soil_profile, depth, velocity=self.velocity)
                if record is not None:
                    record["gw_joint"] = True
            self.groundwater.append(record)
            lam = f.get("thermal_conductivity_soil")
            alpha = f.get("thermal_diffusivity_soil")
            lam = None if lam is None else float(lam)
            alpha = None if alpha is None else float(alpha)
            self.soil_info.append({
                "index": int(s.index), "name": s.name,
                "depth": None if depth is None else float(depth),
                "conductivity": lam, "diffusivity": alpha,
                "heat_capacity": (lam / alpha if lam is not None and alpha else None),
                "extended_by": float(avg.extended_by) if avg is not None else 0.0})
        self.cross_info = None
        if self.cross_soil:
            self.cross_info = [
                {"indices": [int(self.systems[X].index), int(self.systems[Y].index)],
                 "depth": float(min(self.soil_depths[X], self.soil_depths[Y])),
                 "conductivity": float(c["thermal_conductivity_soil"]),
                 "diffusivity": float(c["thermal_diffusivity_soil"])}
                for (X, Y), c in sorted(self.cross_soil.items())]

    def soil_systems(self) -> Optional[list]:
        """``metadata["soil_systems"]``: each system's soil (None when no system averages a
        layer table)."""
        if not any(d["depth"] is not None for d in self.soil_info):
            return None
        return [dict(d) for d in self.soil_info]

    def soil_average(self, X: int) -> Optional[dict]:
        """System ``X``'s ``average_summary`` in this set-up (None without a layer table), with
        its groundwater record (batch P2, ``groundwater[X]``) when it has one."""
        return average_summary(self._averages[X], self.groundwater[X])

    def at_lengths(self, lengths) -> "_Setup":
        """The set-up of the final state at the final ``lengths``: the same positions, loads,
        events and notes (the same list), the soil at :func:`final_soil_depths` (each system
        down to its own final length, the cross terms down to the shallower one).  ``self``
        when no own soil, no cross soil, no ground profile and (batch P2) no groundwater
        velocity changes; one set-up per tuple of depths (cached)."""
        depths = final_soil_depths(self.cfg, lengths)
        if all(d is None for d in depths):
            return self
        key = _depth_key(depths)
        hit = self._at.get(key)
        if hit is not None:
            return hit
        new = copy.copy(self)
        new.soil_depths = list(depths)
        new._set_soil()
        new.base = dict(new.flats[0], number_of_boreholes=self.nb)
        new._builders = {}
        if (new.own_soil == self.own_soil and new.cross_soil == self.cross_soil
                and new.base.get("geothermal_profile") == self.base.get("geothermal_profile")
                and new.base.get("advection_velocity") == self.base.get("advection_velocity")):
            new = self
        self._at[key] = new
        return new

    def _peak_events(self, X: int, s, first_year: int, covered: int):
        """The peak events of plant ``X`` (``s``, a SystemSpec) on the common axis, None
        without peak loads.

        The months are tiled like the load (a one-year table over the operating years);
        the plant's first month starts ``first_year`` years after the axis.  On a common
        step shorter than a month the pulses are taken at the true window ends and the
        run's monthly value is read at a step next to each peak, inside its month (the
        core's ``PeakEvents``); a window that begins at its month start can stay
        approximate there.  When the reading is not exact the plant gets
        ``peak_steps[X]`` (:func:`peak_step_info`) and one run note
        (:func:`peak_step_note`: the warning, or where the monthly values are read).
        """
        if s.peaks is None:
            return None
        reps = int(s.operate_years) if covered == 1 else 1
        peaks = s.peaks.tiled(reps) if reps > 1 else s.peaks
        months = np.tile(s.demand_w, reps) if reps > 1 else s.demand_w
        events = peak_events(peaks, self.loads[X], self.step_hours,
                             offset_h=int(first_year) * _HOURS, month_load_w=months)
        info = peak_step_info(events)
        if info is not None:
            self.peak_steps[X] = info
            self.notes.append(_named(s.name, peak_step_note(info)))
        return events

    def builder(self, l_ref: list, zero_systems=()):
        """The model builder for the resistance reference lengths ``l_ref``.

        Its set-up -- each population's analytical BHE solution and borehole
        resistances (the 2U multipole: 1–2 s per population) -- depends on
        ``l_ref`` but on neither the design nor the loads, so a run keeps one
        builder per ``l_ref``: the pre-check, the optimizer and the final
        state of a joint optimization share it.  The systems in
        ``zero_systems`` get a zero load (the simulated plants on their own);
        that builder is a shallow copy of the cached one with its own system
        definitions, because only ``build`` reads the loads (``C_f`` is the
        flow times the heat capacity).  Same models, bit for bit.

        Each system gets its own soil (``sys_defs[X]["soil"]``, :attr:`own_soil`) and the
        pairs of systems the cross soil (:attr:`cross_soil`); the depths of a set-up are
        fixed, so ``l_ref`` stays the key.
        """
        from optigeos_v2.multipop.multipop_setup import ModelBuilder

        key = tuple(float(v) for v in l_ref)
        mb = self._builders.get(key)
        if mb is None:
            pop_defs = [dict(members=self.members[X], kind=s.bhe_type, system=X, name=s.name,
                             L_ref=float(l_ref[X]))
                        for X, s in enumerate(self.systems)]
            sys_defs = [dict(load=self.loads[X],
                             flow_total=float(self.flats[X]["flow_rate_fluid"]),
                             params=_system_params(self.flats[X]),
                             soil=dict(self.own_soil[X]))
                        for X in range(len(self.systems))]
            knobs = dict(KNOBS)
            knobs.update(self.cfg.knobs or {})
            mb = ModelBuilder(self.base, pop_defs, sys_defs, self.time_sec, L_ref=100.0,
                              knobs=knobs, flow_convention=self.cfg.flow_convention,
                              cross_soil=self.cross_soil)
            self._builders[key] = mb
        if not zero_systems:
            return mb
        zeroed = copy.copy(mb)
        zeroed.sys_defs = [dict(d, load=np.zeros_like(d["load"])) if X in zero_systems else d
                           for X, d in enumerate(mb.sys_defs)]
        return zeroed

    def all_positions(self):
        return np.vstack(self.positions)

    def time_years(self):
        return self.cfg.start_year + self.time_sec / (3600.0 * _HOURS)

    def time_step(self) -> dict:
        """The common step and each plant's own step (result metadata, run log)."""
        return {"step_h": self.step_hours, "steps": int(self.time_sec.size),
                "plants": [dict(p) for p in self.plant_steps]}


def _depth(cfg: MultiSystemConfig, lengths, notes) -> tuple[str, float]:
    """(z_mode, z_soil) of the soil limits for multipop."""
    mode = cfg.soil_depth_mode if cfg.soil_depth_mode in DEPTH_MODES else "moving"
    mean_half = float(np.mean(lengths)) / 2.0
    if mode == "moving":
        return "moving", mean_half
    if mode == "start":
        return "fixed", mean_half
    if mode == "fixed":
        z = float(cfg.soil_depth)
        if not np.isfinite(z) or z <= 0.0:
            raise ValueError(ui_text("The depth of the soil constraint must be positive (got {depth!r} m).")
                             .format(depth=z))
        return "fixed", z
    return "argmax", mean_half


def _start_lengths(systems, con) -> list:
    """Start length of every plant: an optimized one just inside its bounds, a simulated one as given."""
    out = []
    for X, s in enumerate(systems):
        if s.role == "opt":
            lo, hi = con[X]["L_min"], con[X]["L_max"]
            out.append(float(np.clip(s.length, lo + 1e-3 * (hi - lo), hi - 1e-3 * (hi - lo))))
        else:
            out.append(float(s.length))
    return out


def _z_weights(model):
    from optigeos_v2.multipop.multipop_optimization import moving_z_weights

    return moving_z_weights([[X] for X in range(len(model.pops))], len(model.pops))


def _soil_values(model, time_sec, xy, z_mode, z_soil, groups=None):
    from optigeos_v2.multipop.multipop_optimization import soil_by_time
    from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint

    con = MultiPopSoilConstraint(model, xy, z_soil=z_soil, z_mode=z_mode,
                                 z_weights=_z_weights(model) if z_mode == "moving" else None)
    values, _ = soil_by_time(con, time_sec, groups)
    return values, con.z_soil


def _joint_grid(region, coarsity: float, budget: int):
    """``(xv, yv, inside, coarsity)``: the background grid of a joint map, :func:`map_grid`
    of ``region`` widened by 1.25 from ``coarsity`` [m] until at most ``budget`` points lie
    inside (the joint maps' rule, without the cell cap of ``budget_map_grid``)."""
    coarsity = float(coarsity)
    while True:
        xv, yv, inside = map_grid(region, coarsity)
        if int(inside.sum()) <= budget:
            return xv, yv, inside, coarsity
        coarsity *= 1.25


def _soil_map(setup: _Setup, model, z: float, progress=None, should_cancel=None) -> SoilField:
    """Shared ground map at depth z (end of the horizon), every plant's boreholes on it.

    It covers every plant's area and the hull of all boreholes (:func:`map_region`), at
    the points of ``simulation_service.map_points`` (batch P2: rings around every borehole
    from its own system's borehole wall outwards and a grid between them, coarsened by
    :func:`_joint_grid` until at most ``max_map_points`` points in all).
    The base temperature at z follows the layers (``geothermal_profile`` of the site);
    each system's heat is read with its own soil (``MultiPopSoilConstraint``).
    """
    from optigeos_v2.ground_profile import ground_temperature
    from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint

    cfg = setup.cfg
    pos = setup.all_positions()
    region = map_region(pos, [s.polygon for s in setup.systems], cfg.plot_pad)
    # the innermost ring of every borehole at its own system's borehole wall
    inner = np.concatenate([np.full(len(members), map_inner_radius(setup.flats[X]))
                            for X, members in enumerate(setup.members)])
    points = map_points(region, pos, inner, float(cfg.plot_coarsity), cfg.max_map_points,
                        grid=_joint_grid)
    if points.coarsity > cfg.plot_coarsity * 1.01:
        xv, yv, _inside = points.grid
        setup.notes.append(ui_text("Soil map with a {grid:.1f} m grid (joint model, at most {n} "
                                   "points).").format(grid=grid_step(xv, yv, points.coarsity),
                                                      n=cfg.max_map_points))
    if points.no_rings:
        setup.notes.append(ui_text("Soil map without the rings around the boreholes (too many "
                                   "boreholes for at most {n} points).")
                           .format(n=int(cfg.max_map_points)))
    mesh = points.xy
    flat = setup.base
    t_surface = float(flat["soil_temperature_boundary"]) - _KELVIN
    gradient = float(flat["geothermal_gradient"])
    u = np.empty(len(mesh))
    chunk = 400
    for i in range(0, len(mesh), chunk):
        con = MultiPopSoilConstraint(model, mesh[i:i + chunk], z_soil=z, z_mode="fixed")
        u[i:i + chunk] = con.values(setup.time_sec)
        if progress is not None:
            progress(min(1.0, (i + chunk) / len(mesh)))
        if should_cancel is not None and should_cancel():
            raise _Cancelled()
    rows = flat.get("geothermal_profile")
    if rows:
        base = float(ground_temperature(float(flat["soil_temperature_boundary"]), gradient, rows,
                                        float(z))) - _KELVIN
    else:
        base = t_surface + gradient * z
    depth_model = {"length": 2.0 * z, "alpha": float(flat["thermal_diffusivity_soil"]),
                   "geo_gradient": gradient, "t_surface": t_surface,
                   "t_eval_seconds": float(setup.time_sec[-1]), "z": z}
    if rows:
        # the ground temperature of the layers (rows [bottom m, gradient K/m]), as the
        # single run's map (simulation_service)
        depth_model["geothermal_profile"] = [[float(b), float(g)] for b, g in rows]
    return soil_field_of(points, base + u, positions=pos, t_soil_base=base,
                         depth_model=depth_model)


def _plant_results(setup: _Setup, model, lengths, georef) -> list:
    """One SimulationResult per plant (NaN outside its operating years); a plant with peak
    loads gets the fluid temperatures at its peaks (``peaks``, in the frame of
    ``setup.time_years()``) and, when they are not read exactly on the common step,
    ``metadata["peak_step"]`` (``setup.peak_steps``)."""
    T_k = _to_array(model.outlet(setup.time_sec))
    T_out = T_k - _KELVIN
    years = setup.time_years()
    out = []
    for X, s in enumerate(setup.systems):
        C_f = float(model.systems[X].C_f)
        inlet = T_out[X] - setup.loads[X] / C_f
        w = setup.windows[X]
        peaks = None
        events = setup.events.get(X)
        if events is not None:
            from optigeos_v2.peak_pulse import PulseResponse

            peaks = peak_result(events, T_k[X], PulseResponse.of_multipop(model, X), C_f,
                                setup.cfg.start_year)
        out.append(PlantSimulationResult(
            time_years=years,
            inlet_temperature=nan_outside(inlet, w),
            outlet_temperature=nan_outside(T_out[X], w),
            positions=setup.positions[X],
            length=float(lengths[X]),
            years=setup.years,
            n_boreholes=len(setup.positions[X]),
            step_hours=float(setup.step_hours),
            metadata={"georef": georef, "core": "optigeos_v2 multipop (coupled 1D)",
                      "plant": s.index, "start_year": int(s.start_year),
                      "operate_years": int(s.operate_years), "window": list(w),
                      # the system's own soil in this set-up (None without a layer table)
                      "soil_average": setup.soil_average(X)},
            peaks=peaks,
            # where the system's limits apply (batch P1): its checked temperature
            fluid_reference=_reference(s),
        ))
        if X in setup.peak_steps:
            # the peaks read on the common step (batch T3): the results windows' warning
            out[-1].metadata["peak_step"] = copy.deepcopy(setup.peak_steps[X])
    return out


def _design_rb(model, X: int) -> Optional[float]:
    """The borehole resistance Rb [m·K/W] of system ``X`` at its design flow (the model's
    population: RD1 / 2, as ``optigeos_v2.pipeline.rb_ra``); None without a model."""
    for pop in getattr(model, "pops", None) or []:
        if int(pop.system) == int(X):
            return float(pop.RD1) / 2.0
    return None


def _apply_flow_control(setup: _Setup, plants: list, lengths, *, should_cancel=None, progress=None,
                        cache: Optional[dict] = None, model=None, variable: bool = True) -> tuple:
    """The flow of each system's result: ``(notes, systems with a variable flow)``.

    Every system gets ``metadata["flow"]`` (:func:`backend.services.flow_control.flow_info`,
    over its operating years) and the laminar note.  A system with a fixed-spread variable
    flow (``SystemSpec.flow_control.variable``) that applies (an hourly profile, a 1-h common
    step, the flow convention "per_borehole") gets the quasi-steady correction of its own
    outlet: Δ of the system alone with its own flat (its own soil), the outlet plus Δ, the
    inlet at the hour's flow, NaN outside its years and ``flow_rate`` (0 = pump off, also
    outside its years).  The terms between systems keep the design flow.  Otherwise the
    note says why it keeps the constant design flow.  The notes start with the system's name.

    ``cache``: one dict per run (Δ by (system, round(L, 6), its depth), the resistance sets);
    ``model``: the joint model (the borehole resistance of the notes); ``progress(name, k,
    n)`` after each flow class; ``should_cancel``: :class:`flow_control.FlowCancelled`;
    ``variable`` False: every flow is constant (a cancelled run).
    """
    from .flow_control import (applicability, flow_info, flow_notes, flow_series, inlet_of,
                               laminar_note, variable_flow_delta)

    cfg = setup.cfg
    cache = cache if cache is not None else {}
    deltas = cache.setdefault("delta", {})
    res_cache = cache.setdefault("resistances", {})
    notes, applied = [], set()
    for X, s in enumerate(setup.systems):
        flat = setup.flats[X]
        res = plants[X]
        fc = s.flow_control
        if fc is not None and fc.variable and not variable:
            fc = dataclasses.replace(fc, variable=False)
        a, e = setup.windows[X]
        L = float(lengths[X])
        nb = len(setup.positions[X])
        m_d = float(flat["flow_rate_fluid"])
        cp = float(flat["specific_heat_capacity_fluid"])
        step_h, profile_h = setup.step_hours, setup.plant_steps[X]["profile_h"]
        reason = (applicability(fc, step_h, profile_h, cfg.flow_convention)
                  if fc is not None and fc.variable else None)
        load = setup.loads[X]
        common = dict(length=L, fc=fc, rb=_design_rb(model, X), peaks=s.peaks, step_h=step_h,
                      profile_h=profile_h)
        if fc is not None and fc.variable and reason is None:
            flow = flow_series(load, m_d, cp, fc)
            key = (X, round(L, 6), _depth_key([setup.soil_depths[X]])[0])
            hit = deltas.get(key)
            if hit is None:
                report = None
                if progress is not None:
                    def report(k, n, _name=s.name):
                        progress(_name, k, n)
                delta, stats = variable_flow_delta(
                    flat, setup.positions[X], load, setup.time_sec, s.bhe_type, flow, L,
                    should_cancel=should_cancel, progress=report, res_cache=res_cache)
                deltas[key] = (delta, stats)
            else:
                delta, stats = hit
            constant = np.asarray(res.outlet_temperature, dtype=float)   # NaN outside its years
            outlet = constant + delta
            inlet = inlet_of(outlet, load, flow, m_d, cp)
            res.outlet_temperature = nan_outside(outlet, (a, e))
            res.inlet_temperature = nan_outside(inlet, (a, e))
            res.flow_rate = flow
            info = flow_info(flat, s.bhe_type, nb, load[a:e], flow=flow[a:e], stats=stats,
                             outlet_constant=constant[a:e], outlet=outlet[a:e], **common)
            applied.add(X)
        else:
            info = flow_info(flat, s.bhe_type, nb, load[a:e], reason=reason, **common)
        res.metadata["flow"] = info
        texts = flow_notes(info) + [n for n in [laminar_note(info)] if n]
        notes += [_named(s.name, n) for n in texts]
    return notes, applied


def _check_plants(setup: _Setup, plants: list, lengths) -> None:
    """Every system's fluid series finite in its operating years on the steps its pump runs
    (batch P1, V-26 / PL-06b): else :class:`~backend.errors.ModelNumericsError` with the
    system's name in front and the cause of its context (its groundwater, load, length)."""
    for X, (s, res) in enumerate(zip(setup.systems, plants)):
        a, e = setup.windows[X]
        n = int(np.size(res.outlet_temperature))
        on = np.zeros(n, dtype=bool)
        on[a:e] = True
        if res.flow_rate is not None and np.size(res.flow_rate) == n:
            on &= np.asarray(res.flow_rate, dtype=float) > 0.0
        context = numerics_context(setup.flats[X], setup.loads[X][a:e], [float(lengths[X])])
        try:
            check_finite(res.outlet_temperature, context, "the outlet temperature", on)
            check_finite(res.inlet_temperature, context, "the inlet temperature", on)
            if res.peaks is not None:
                check_finite(res.peaks.outlet, context, "the outlet at the peak loads")
            ref = _reference(s)
            if not fluid_reference.is_default(ref):
                # where the limits apply (batch P1): the checked temperature
                check_finite(res.checked_temperature, context,
                             "the fluid temperature the limits apply to", on)
                if res.peaks is not None:
                    check_finite(res.peaks.checked(ref), context,
                                 "the fluid temperature the limits apply to at the peak loads")
        except ModelNumericsError as exc:
            raise ModelNumericsError(_named(s.name, exc.message), exc.check,
                                     details=exc.details) from None


def _peak_notes(systems, plants) -> list:
    """The run notes of the plants with peak loads (:func:`peak_note`, the plant's name first)."""
    notes = []
    for s, res in zip(systems, plants):
        note = peak_note(res)
        if note:
            notes.append(_named(s.name, note))
    return notes


def _system_cooling(setup: _Setup, X: int, system) -> Optional[np.ndarray]:
    """The building's cooling power of system ``X``'s free-cooling input
    (``SystemSpec.free_cooling["cooling_w"]``, one value per value of its ``demand_w``) on
    the common axis, as :class:`_Setup` places its load (averaged onto the common step, a
    one-year profile tiled over its operating years, 0 outside its years).  None when the
    series does not fit the load (a series with 29 February loses it first, like the load)."""
    settings = getattr(system, "free_cooling", None) or {}
    if settings.get("cooling_w") is None:
        return None
    values = np.asarray(settings["cooling_w"], dtype=float).ravel()
    values = np.where(np.isfinite(values) & (values > 0.0), values, 0.0)
    n = int(np.asarray(system.demand_w).size)
    if values.size != n:
        try:
            values, _note = timestep.drop_leap_day(values, int(system.operate_years))
        except ValueError:
            return None
        if values.size != n:
            return None
    hours, covered = system.profile_resolution()
    q = timestep.to_step(values, hours, setup.step_hours)
    first, end = setup.windows[X]
    n_op = end - first
    series = q if covered > 1 else np.tile(q, int(system.operate_years))
    out = np.zeros(setup.time_sec.size)
    out[first:end] = np.asarray(series, dtype=float)[:n_op]
    return out


def _system_checks(setup: _Setup, plants: list, systems) -> list:
    """Batch P1: each system's free-cooling check (V-23) on its result ``plants[X]`` in its
    own operating years (``setup.windows``): ``metadata["free_cooling"]`` of the system's
    result (only for a system with the input; :func:`free_cooling_entry`).

    Returns the free-cooling notes (the system's name first)."""
    notes = []
    for X, s in enumerate(systems):
        res = plants[X]
        window = setup.windows[X]
        settings = getattr(s, "free_cooling", None)
        if settings is None:
            continue
        cooling = _system_cooling(setup, X, s)
        if cooling is None:
            notes.append(_named(s.name, free_cooling_length_note(
                settings.get("cooling_w"), int(np.asarray(s.demand_w).size))))
            continue
        entry = free_cooling_entry(res, settings, cooling, setup.loads[X], window=window)
        res.metadata["free_cooling"] = entry
        notes += [_named(s.name, text) for text in free_cooling_notes(entry)]
    return notes


def _attach(plants, systems, boundary, soil_field):
    """Each plant's result: its own boundary reading, the hull reading, the shared map."""
    for res, s in zip(plants, systems):
        res.metadata["boundary_dt"] = boundary.get(str(s.index))
        res.metadata["hull_dt"] = boundary.get("hull")
        res.metadata["z_soil"] = boundary.get("z")
        res.soil_field = soil_field


def _report(cb, stage, fraction, message):
    if cb is not None:
        try:
            cb(SimulationProgress(stage=stage, fraction=float(fraction), message=message))
        except Exception:
            pass


# ---------------------------------------------------------------------------
# simulation
# ---------------------------------------------------------------------------
def run_multi_simulation(cfg: MultiSystemConfig, *, run_store: Optional[RunStore] = None,
                         progress_cb=None,
                         should_cancel: Optional[Callable[[], bool]] = None) -> MultiSimulationResult:
    """Forward run of all plants at their configured lengths and positions.

    ``run_store``: a run folder (:func:`record_joint_run`); a folder that cannot be
    created or a file that cannot be written does not stop the run
    (``metadata["record_error"]`` and a run note), a run that raises leaves a
    manifest "failed" (the exception goes on unchanged), a cancelled one
    ("return None") "cancelled".  ``should_cancel`` is asked between the steps, at the
    core's cancel points inside them (``optigeos_v2.cancel.scope``) and after the soil
    map: a cancelled run never returns a result.
    """
    t_start = time.perf_counter()
    if any(s.role != "sim" for s in cfg.systems):
        raise InputError(ui_text("A joint simulation needs every BHE system to be simulated."))
    # the inputs (batch P1): one InputError listing every problem, else warnings for the notes
    from ..validation import add_notes, validate_multi

    warnings = validate_multi(cfg)
    record = _joint_record(run_store, cfg, "multi_simulation")
    try:
        if record is not None:
            _joint_inputs(record, cfg)
        result = _simulate_joint(cfg, progress_cb, should_cancel, t_start)
        if result is None:
            if record is not None:
                record.cancelled()
            return None          # the run manager marks the job cancelled
        add_notes(result.metadata, warnings)
        if record is not None:
            record_joint_run(record, cfg, result, result)
    except BaseException as exc:
        if record is not None:
            record.failed(exc)
        raise
    _report(progress_cb, "done", 1.0, ui_text("simulation complete"))
    return result


def _simulate_joint(cfg: MultiSystemConfig, progress_cb, should_cancel,
                    t_start: float) -> Optional[MultiSimulationResult]:
    """The joint simulation itself (None when it was cancelled): :func:`_joint_steps` inside
    ``optigeos_v2.cancel.scope(should_cancel)``, whose ``Cancelled`` gives None."""
    try:
        with cancel.scope(should_cancel):
            return _joint_steps(cfg, progress_cb, should_cancel, t_start)
    except cancel.Cancelled:
        return None


def _joint_steps(cfg: MultiSystemConfig, progress_cb, should_cancel,
                 t_start: float) -> Optional[MultiSimulationResult]:
    """The steps of a joint simulation (None when ``should_cancel`` stops it between them,
    also right after the soil map)."""
    _report(progress_cb, "load", 0.05, ui_text("preparing the inputs"))
    setup = _Setup(cfg, [s.positions for s in cfg.systems])
    lengths = [float(s.length) for s in cfg.systems]
    _report(progress_cb, "fluid", 0.2, ui_text("building the joint model"))
    model = setup.builder(lengths).build(setup.all_positions(), lengths, want_grad=False)
    if should_cancel is not None and should_cancel():
        return None
    _report(progress_cb, "fluid", 0.4, ui_text("fluid temperatures"))
    plants = _plant_results(setup, model, lengths, cfg.georef)
    _check_plants(setup, plants, lengths)
    setup.notes += _peak_notes(cfg.systems, plants)
    # the flow of every system (a fixed-spread variable flow: its own outlet corrected)
    from .flow_control import FlowCancelled

    def flow_progress(name, k, n):
        _report(progress_cb, "fluid", 0.4 + 0.2 * k / max(n, 1),
                _named(name, ui_text("variable flow: flow class {k} of {n}").format(k=k, n=n)))

    try:
        flow_notes, _applied = _apply_flow_control(setup, plants, lengths, model=model,
                                                   should_cancel=should_cancel,
                                                   progress=flow_progress)
    except FlowCancelled:
        return None
    _check_plants(setup, plants, lengths)          # the series with the variable flow
    setup.notes += flow_notes
    z_mode, z = _depth(cfg, lengths, setup.notes)
    if z_mode == "argmax":
        z_mode, z = "fixed", float(np.mean(lengths)) / 2.0  # a map needs one depth
    soil = None
    readings = _boundary_readings(setup, model, z_mode, z)
    if cfg.compute_soil_field:
        stage = ui_text("soil temperature map")
        _report(progress_cb, "soil", 0.6, stage)
        try:
            soil = _soil_map(setup, model, z,
                             progress=lambda f: _report(progress_cb, "soil", 0.6 + 0.35 * f, stage),
                             should_cancel=should_cancel)
        except _Cancelled:
            return None
    if should_cancel is not None and should_cancel():
        return None            # cancelled during the last step: no result (batch T3)
    _attach(plants, cfg.systems, readings, soil)
    # batch P1: each system's free-cooling check (V-23)
    check_notes = _system_checks(setup, plants, cfg.systems)
    setup.notes += check_notes
    # each plant against its limits (a simulation only checks): the fluid always, the
    # soil at its own boundary when its soil limit is on (SystemSpec.soil_constraint);
    # the hull is not judged
    from .optimization_service import violations_text

    violations = []
    for X, s in enumerate(cfg.systems):
        flat = setup.flats[X]         # the limits only (no L_min/L_max check: nothing is sized)
        con = {"T_min": float(flat["T_min"]), "T_max": float(flat["T_max"]),
               "Delta_T_max_border": float(flat.get("Delta_T_max_border", 3.0))}
        soil_dt = readings.get(str(s.index))
        soil_on = bool(s.soil_constraint and s.polygon is not None and soil_dt is not None)
        fluid = con["T_min"] < con["T_max"]
        if not fluid:  # as a simulation of the plant alone
            setup.notes.append(_named(s.name, ui_text(
                "Fluid limits not checked: T_min ({t_min:g} °C) is not below "
                "T_max ({t_max:g} °C).").format(t_min=con["T_min"] - _KELVIN,
                                                 t_max=con["T_max"] - _KELVIN)))
        # the fluid temperature the system's limits apply to (batch P1; the outlet's
        # min/max_mean_fluid_temperature for the outlet)
        r = {"t_out_min": plants[X].min_checked_temperature,
             "t_out_max": plants[X].max_checked_temperature}
        if soil_on:
            r["soil_dt"] = float(soil_dt)
        v = limit_violations(r, con, system=s.name, index=s.index, fluid=fluid, soil=soil_on,
                             reference=_reference(s))
        plants[X].metadata.update(
            limits=_limits_entry(s, {"t_min": con["T_min"] - _KELVIN if fluid else None,
                                     "t_max": con["T_max"] - _KELVIN if fluid else None,
                                     "dt_max": con["Delta_T_max_border"] if soil_on else None}),
            final_readings={k: float(x) for k, x in r.items() if np.isfinite(float(x))},
            violations=v)
        violations += v
    if violations:
        setup.notes.append(ui_text("Limits exceeded: {limits}").format(
            limits=violations_text(violations)))
    runtime = time.perf_counter() - t_start
    return MultiSimulationResult(
        systems=plants, indices=[s.index for s in cfg.systems], names=[s.name for s in cfg.systems],
        time_years=setup.time_years(), years=setup.years, start_year=cfg.start_year,
        soil_field=soil, runtime_seconds=runtime,
        metadata={"georef": cfg.georef, "core": "optigeos_v2 multipop (coupled 1D)",
                  "z_soil": z, "soil_depth_mode": cfg.soil_depth_mode,
                  "boundary": readings, "notes": list(setup.notes),
                  "time_step": setup.time_step(),
                  "flow_convention": cfg.flow_convention,
                  # the limits the plants break (limit_violations), [] when they keep them
                  "violations": violations,
                  # each system's soil and the soil between two systems (None: no layers)
                  "soil_systems": setup.soil_systems(), "soil_cross": setup.cross_info},
    )


def _boundary_readings(setup: _Setup, model, z_mode, z) -> dict:
    """Max |dT| of each plant's own field on its boundary, and of the total field on the hull."""
    groups, xy, labels = [], [], []
    rows = 0
    for X, s in enumerate(setup.systems):
        if s.polygon is None:
            continue
        pts = _plant_sensors(s, setup.cfg.boundary_sensor_spacing)
        if not len(pts):
            continue
        mask = np.zeros(setup.nb)
        mask[setup.members[X]] = 1.0
        # a plant's own field at the end of its own operation
        groups.append({"rows": np.arange(rows, rows + len(pts)), "mask": mask,
                       "t_eval_idx": int(setup.windows[X][1] - 1)})
        xy.append(pts)
        labels.append(s.index)
        rows += len(pts)
    hull = _hull(setup.systems)
    if hull is not None:
        pts = boundary_sensors(hull, setup.cfg.boundary_sensor_spacing)
        groups.append({"rows": np.arange(rows, rows + len(pts)), "mask": None})
        xy.append(pts)
        labels.append("hull")
    if not xy:
        return {}
    u, z_used = _soil_values(model, setup.time_sec, np.vstack(xy), z_mode, z, groups=groups)
    out, start = {}, 0
    for g, label in zip(groups, labels):
        n = len(g["rows"])
        out[str(label)] = float(np.abs(u[start:start + n]).max())
        start += n
    out["z"] = float(z_used)
    return out


def _plant_sensors(system, spacing: float) -> np.ndarray:
    """A plant's soil sensors (a :class:`SystemSpec` with an area): its saved locations, else
    every ``spacing`` m on the exterior of its area (the hull's sensors are always placed so)."""
    if system.sensor_xy is not None:
        return system.sensor_xy
    return boundary_sensors(system.polygon, spacing)


def _hull(systems):
    """Convex hull of every plant's area (None with fewer than two areas)."""
    with_area = [s for s in systems if s.polygon is not None]
    if len(with_area) < 2:
        return None
    polys = [p for s in with_area for p in polygon_parts(s.polygon)]
    return MultiPolygon(polys).convex_hull


def soil_depth_risk(cfg: MultiSystemConfig) -> list:
    """:func:`shallow_depth_risk` of a joint optimization, from its configuration (no solve)."""
    if cfg.kind != "optimization" or cfg.soil_depth_mode != "fixed":
        return []
    try:
        soil = (any(s.role == "opt" and s.polygon is not None and s.soil_constraint for s in cfg.systems)
                or (cfg.hull_constraint and _hull(cfg.systems) is not None))
        if not soil:
            return []
        con = [_constraints(_flat_of(s, cfg)) for s in cfg.systems]
        l_start = _start_lengths(cfg.systems, con)
        _mode, z = _depth(cfg, l_start, [])
    except Exception:                                # the run reports it; a warning never blocks
        return []
    return shallow_depth_risk([(s.name, con[X]["L_min"], l_start[X])
                               for X, s in enumerate(cfg.systems) if s.role == "opt"], z)


# ---------------------------------------------------------------------------
# optimization
# ---------------------------------------------------------------------------
def run_multi_optimization(cfg: MultiSystemConfig, *, run_store: Optional[RunStore] = None,
                           progress_cb=None,
                           should_cancel: Optional[Callable[[], bool]] = None) -> OptimizationResult:
    """The joint optimization (see the module notes).

    ``run_store``: a run folder (:func:`record_joint_run`); a folder that cannot be
    created or a file that cannot be written does not stop the run
    (``metadata["record_error"]`` and a run note), a run that raises leaves a
    manifest "failed" (the exception goes on unchanged); a cancelled run returns
    its last design with the manifest "cancelled".
    """
    t_start = time.perf_counter()
    if not any(s.role == "opt" for s in cfg.systems):
        raise InputError(ui_text("A joint optimization needs at least one optimized BHE system."))
    # the inputs (batch P1): one InputError listing every problem, else warnings for the notes
    from ..validation import add_notes, validate_multi

    warnings = validate_multi(cfg)
    record = _joint_record(run_store, cfg, "multi_optimization", seed=cfg.seed)
    try:
        if record is not None:
            _joint_inputs(record, cfg)
        result = _optimize_joint(cfg, progress_cb, should_cancel, t_start)
        add_notes(result.metadata, warnings)
        if record is not None:
            record_joint_run(record, cfg, result, result.metadata["simulation"])
    except BaseException as exc:
        if record is not None:
            record.failed(exc)
        raise
    return result


def _optimize_joint(cfg: MultiSystemConfig, progress_cb, should_cancel,
                    t_start: float) -> OptimizationResult:
    """The joint optimization itself, up to its result."""
    from optigeos_v2.multipop.multipop_optimization import MultiSystemSpec, solve_multi_systems
    from optigeos_v2.src.voronoi_creator import assemble_global_system, get_linear_constraints
    from scipy.optimize import LinearConstraint

    systems = list(cfg.systems)
    S = len(systems)
    active = [X for X, s in enumerate(systems) if s.role == "opt"]
    notes = []

    # --- start layouts in the common frame ---------------------------------
    flats0 = [_flat_of(s, cfg) for s in systems]
    cons0 = [_constraints(f) for f in flats0]
    advection = np.asarray(flats0[0]["advection_vector"], float)
    positions, geos, all_pilots = [], {}, {}
    # fixed boreholes of every plant: simulated plants, length goals, pilots
    fixed_of = {X: (np.asarray(s.positions, float).reshape(-1, 2) if not s.designs_positions
                    else (np.asarray(s.pilot_positions, float).reshape(-1, 2)
                          if s.pilot_positions is not None else np.zeros((0, 2))))
                for X, s in enumerate(systems)}
    d_any = max(c["d_min"] for c in cons0)
    np.random.seed(cfg.seed)
    for X, s in enumerate(systems):
        if s.designs_positions:
            pilots = s.pilot_positions if s.pilot_positions is not None and len(s.pilot_positions) else None
            nb = max(int(s.n_boreholes), 0 if pilots is None else len(pilots))
            if pilots is not None and len(pilots) >= nb:
                positions.append(np.asarray(pilots, float))       # every borehole is a pilot
                all_pilots[X] = len(pilots)
                notes.append(_named(s.name, ui_text("all boreholes are pilot boreholes, only the "
                                                    "length is optimized.")))
                continue
            info = s.start_info or {}
            try:
                if s.positions is not None:
                    # the start layout of the plant configuration (the app) and its cells
                    # (None: their Voronoi cells); the pilots go first, set exactly
                    geo = geometry_from_layout(
                        s.polygon, s.positions, s.start_regions, fixed_points=pilots,
                        notes=list(info.get("notes") or []) + ([info["note"]] if info.get("note") else []),
                        beta=info.get("beta"), names=s.names)
                    pos = np.array(geo.positions, float)
                else:
                    # scripts / the backend API without a start layout: the random CVT
                    others = [fixed_of[Y] for Y in range(len(systems)) if Y != X and len(fixed_of[Y])]
                    geo = _ShiftedGeometry(s.polygon, nb, pilots,
                                           exclude=np.vstack(others) if others else None,
                                           d_exclude=d_any)
                    pos = geo.initialize_layout(advection, beta="auto",
                                                delta=cons0[X]["d_min"] / 2.0, seed=cfg.seed)
            except ValueError as exc:
                given = s.positions is not None and given_start(info)
                err = cells_error(exc, cons0[X]['d_min'], given, name=s.name)
                if err is None:
                    raise
                raise err from exc
            if geo.n_fixed:
                pos[: geo.n_fixed] = geo.fixed_points
            notes += [_named(s.name, n) for n in getattr(geo, "notes", [])]
            geos[X] = geo
            positions.append(pos)
        else:
            positions.append(np.asarray(s.positions, float).reshape(-1, 2))

    setup = _Setup(cfg, positions)
    setup.notes = notes + setup.notes
    con = setup.con
    l_start = _start_lengths(systems, con)

    # --- design vector: lengths of the optimized plants, then their free boreholes
    free = {}   # X -> local indices of the free boreholes (pilots and length-goal plants fixed)
    for X in active:
        geo = geos.get(X)
        free[X] = (np.arange(geo.n_fixed, len(setup.positions[X])) if geo is not None
                   else np.zeros(0, int))
    active_bhe = np.concatenate([setup.members[X][free[X]] for X in active]).astype(int) \
        if active else np.zeros(0, int)
    n_a = len(active)

    # --- cells: d_min within a plant, to the pilots, to every other plant's boreholes
    cells, starts, d_cell, owner = [], [], [], []
    for X in active:
        geo = geos.get(X)
        if geo is None or not len(free[X]):
            continue
        pts = setup.positions[X][free[X]]
        try:
            _lin, buffered = geo.get_spatial_constraints(con[X]["d_min"], con[X]["d_neigh"],
                                                         has_length_var=False)
            # boreholes of the other plants are fixed obstacles (simulated plants, pilots, length goals)
            for Y in range(S):
                if Y == X:
                    continue
                fixed_y = setup.positions[Y] if Y not in free or not len(free[Y]) else \
                    setup.positions[Y][np.setdiff1d(np.arange(len(setup.positions[Y])), free[Y])]
                if len(fixed_y):
                    d = max(con[X]["d_min"], con[Y]["d_min"])
                    buffered, _cut = keep_off_points(buffered, pts, fixed_y, d)
        except ValueError as exc:
            given = systems[X].positions is not None and given_start(systems[X].start_info)
            err = cells_error(exc, con[X]['d_min'], given, name=systems[X].name)
            if err is None:
                raise
            raise err from exc
        # notes the cells added (pairs separated across the plant's area parts)
        for note in getattr(geo, "notes", []):
            named = _named(systems[X].name, note)
            if named not in setup.notes:
                setup.notes.append(named)
        cells += list(buffered)
        starts += list(pts)
        d_cell += [con[X]["d_min"]] * len(pts)
        owner += [X] * len(pts)
    if cells:
        try:
            cells, n_sep = separate_close_cells(cells, np.asarray(starts), np.asarray(d_cell))
        except ValueError as exc:
            given = any(systems[X].positions is not None and given_start(systems[X].start_info)
                        for X in geos)
            err = cells_error(exc, max(d_cell), given)
            if err is None:
                raise
            raise err from exc
        if n_sep:
            setup.notes.append(ui_text("Minimum distance between BHE systems/area parts: {n} "
                                       "borehole pair(s) separated.").format(n=n_sep))
        A_blocks, b_blocks = get_linear_constraints(cells)
        A_cells, b = assemble_global_system(A_blocks, b_blocks)
        A = np.hstack([np.zeros((A_cells.shape[0], n_a)), A_cells])
        lin_con = LinearConstraint(A, lb=-np.inf, ub=b)
    else:
        lin_con = None

    # --- simulated (fixed) plants (batch P4): their fluid limits and the soil limit at their
    # own property line are not constraints of a joint optimization (a fixed system is not
    # designed, and the new systems are not lengthened for it); they count through the
    # joint model and in the hull limit, and their readings are reported as notes
    passive = [X for X in range(S) if X not in active]
    fluid_bounds = {X: (con[X]["T_min"], con[X]["T_max"]) for X in active}
    m0 = None
    if passive:
        m0 = setup.builder(l_start, zero_systems=active).build(setup.all_positions(), l_start,
                                                                  want_grad=False)

    # --- soil: each optimized plant's own boundary, the total field on the hull
    soil1, labels_sys = {}, {}
    for X in active:
        s = systems[X]
        if s.polygon is None or not s.soil_constraint:
            continue
        pts = _plant_sensors(s, cfg.boundary_sensor_spacing)
        if len(pts):
            # read at the end of the plant's own operation (as for a single plant)
            soil1[X] = {"xy": pts, "bound": float(con[X]["Delta_T_max_border"]),
                        "t_eval_idx": int(setup.windows[X][1] - 1)}
    hull = _hull(systems) if cfg.hull_constraint else None
    soil2 = None
    if hull is not None:
        bound = cfg.hull_dt_max if cfg.hull_dt_max is not None else \
            min(c["Delta_T_max_border"] for c in con)
        soil2 = {"xy": boundary_sensors(hull, cfg.boundary_sensor_spacing), "bound": float(bound)}
        setup.notes.append(ui_text("Total field on the convex hull of all areas: |ΔT| ≤ {bound:g} K "
                                   "(the hull can also contain land between the properties).")
                           .format(bound=bound))

    if soil2 is not None and passive:
        from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint

        z_mode0, z0 = _depth(cfg, l_start, [])
        con0 = MultiPopSoilConstraint(m0, soil2["xy"], z_soil=z0,
                                      z_mode="fixed" if z_mode0 == "argmax" else z_mode0,
                                      z_weights=_z_weights(m0) if z_mode0 == "moving" else None)
        u0 = float(np.abs(con0.values(setup.time_sec)).max())
        if u0 > soil2["bound"] - 1e-6:
            setup.notes.append(
                ui_text("The simulated BHE systems alone already reach {u:.2f} K on the hull "
                        "(limit {bound:g} K); the hull limit is dropped.").format(
                    u=u0, bound=soil2["bound"]))
            soil2 = None

    pos_lb, pos_ub = [], []
    for X in active:
        if not len(free[X]):
            continue
        minx, miny, maxx, maxy = systems[X].polygon.bounds
        pos_lb.append(np.tile([minx, miny], (len(free[X]), 1)))
        pos_ub.append(np.tile([maxx, maxy], (len(free[X]), 1)))
    spec = MultiSystemSpec(
        members=setup.members, pops_of_system=[[X] for X in range(S)], active=active,
        active_bhe=list(active_bhe),
        L_bounds={X: (con[X]["L_min"], con[X]["L_max"]) for X in active},
        fluid_bounds=fluid_bounds,
        pos_lb=np.vstack(pos_lb) if pos_lb else np.zeros((0, 2)),
        pos_ub=np.vstack(pos_ub) if pos_ub else np.zeros((0, 2)),
        soil1=soil1, soil2=soil2, names=[s.name for s in systems])

    pos0 = setup.all_positions()
    mb = setup.builder(l_start)
    # where the limits apply (batch P1): {X: E-space shift} of the systems whose limits do
    # not apply to the outlet (C_f of the builder), None when all do (every path as before)
    shifts = _fluid_shifts(setup, mb.C_f)

    def lengths_of(x):
        L = list(l_start)
        for a, X in enumerate(active):
            L[X] = float(x[a])
        return L

    def positions_of(x):
        pos = pos0.copy()
        if len(active_bhe):
            pos[active_bhe] = np.asarray(x[n_a:], float).reshape(-1, 2)
        return pos

    def build_fn(x):
        return mb.build(positions_of(x), lengths_of(x))

    z_mode, z_soil = _depth(cfg, l_start, setup.notes)
    x0 = np.concatenate([[l_start[X] for X in active], pos0[active_bhe].ravel()])

    # --- live readings: fluid rows per constrained plant, soil rows per family
    fluid_rows = {X: (2 * i, 2 * i + 1) for i, X in enumerate(sorted(fluid_bounds))}
    eval_xy, _groups, _lb, _ub, soil_labels, _z = spec.soil_setup()
    soil_rows = {}
    for r, lab in enumerate(soil_labels or []):
        soil_rows.setdefault(lab, []).append(r)
    has_soil = eval_xy is not None

    def rows_of_fluid(state):
        """Fluid rows per plant: len(crit[X]) each, plant by plant (more after an exchange)."""
        crit = getattr(state, "crit", None) if state is not None else None
        if crit is None:
            return {X: list(r) for X, r in fluid_rows.items()}
        rows, off = {}, 0
        for X, idxs in enumerate(crit):
            if len(idxs):
                rows[X] = list(range(off, off + len(idxs)))
            off += len(idxs)
        return rows

    def per_system(xk, state):
        pos = positions_of(xk)
        L = lengths_of(xk)
        fluid = _to_array(state.constr[0]) if state is not None else np.zeros(0)
        soil = _to_array(state.constr[1]) if (state is not None and has_soil) else np.zeros(0)
        f_rows = rows_of_fluid(state)
        crit = getattr(state, "crit", None) if state is not None else None
        out = []
        for X, s in enumerate(systems):
            d = {"length": L[X], "positions": pos[setup.members[X]]}
            if X in f_rows and fluid.size >= f_rows[X][-1] + 1:
                vals = fluid[f_rows[X]]
                if shifts is not None and X in shifts and crit is not None:
                    # the rows are the outlet at crit[X] (E ids): the checked temperature
                    vals = vals - shifts[X][np.asarray(crit[X], dtype=int)]
                d["t_out_min"] = float(vals.min() - _KELVIN)
                d["t_out_max"] = float(vals.max() - _KELVIN)
            rows = soil_rows.get(f"soil1[{s.name}]")
            if rows and soil.size:
                d["soil_dt"] = float(np.abs(soil[rows]).max())
            out.append(d)
        hull_rows = soil_rows.get("soil2[hull]")
        hull_dt = float(np.abs(soil[hull_rows]).max()) if (hull_rows and soil.size) else None
        return out, hull_dt

    first = active[0]

    def readings(state):
        xk = getattr(state, "x", None)
        if xk is None:
            return {}
        rows, hull_dt = per_system(xk, state)
        top = rows[first]
        return {"t_out_min": top.get("t_out_min"), "t_out_max": top.get("t_out_max"),
                "soil_dt": top.get("soil_dt"), "systems": rows, "hull_dt": hull_dt}

    def feasible(values, xk):
        """The convergence thresholds' check: the limits the final check tests (each
        constrained plant's fluid and soil, the hull) within LIMIT_TOL_K at the
        checked times, the cells within CELL_TOL_M."""
        rows = values.get("systems") or []
        for X in range(S):
            r = rows[X] if X < len(rows) else {}
            if not readings_feasible(r, con[X], fluid=X in fluid_bounds, soil=X in soil1):
                return False
        if soil2 is not None:
            h = values.get("hull_dt")
            if h is None or not np.isfinite(h) or h - soil2["bound"] > LIMIT_TOL_K:
                return False
        return cell_excess(lin_con, xk) <= CELL_TOL_M

    opts = cfg.solver_options
    callback = OptimizationCallback(
        sink=progress_cb, should_cancel=should_cancel, readings=readings,
        design=lambda xk: (lengths_of(xk)[first], positions_of(xk)),
        stop_length=opts.stop_length, stop_position=opts.stop_position, n_lengths=n_a,
        feasible=feasible)

    # the adjoint bases of the fluid rows (speed-up D), one dict for the run: every
    # round of solve_with_exchange reuses the rows it shares with the earlier ones.
    # Here, not on the builder (its zero-load copies are shallow) nor module-level;
    # outlet_and_jacobian_at clears it when the time axis, the loads or the lag grids
    # differ from those it was built for
    fluid_bases = {}

    def solve(x, extra):
        it_before = callback.iteration
        res = solve_multi_systems(build_fn, spec, setup.time_sec, x0 if x is None else x,
                                  z_soil=z_soil, z_mode=z_mode, options=_options(cfg),
                                  lin_con=lin_con, verbose=False, callback=callback,
                                  windows=setup.windows, crit_extra=extra,
                                  fluid_bases=fluid_bases, peaks=setup.events or None,
                                  fluid_shift=shifts)
        return apply_early_stop(res, callback, it_before)

    def outlet(x):
        # batch P1: the fluid temperature each system's limits apply to (the outlet minus its
        # shift; the outlet itself for the outlet), against the plain limits
        model_x = mb.build(positions_of(x), lengths_of(x), want_grad=False)
        T_out = _to_array(model_x.outlet(setup.time_sec))
        T = T_out
        if shifts is not None:
            T = np.array(T_out, dtype=float)
            for X, shift in shifts.items():
                T[X] = T[X] - shift[:T.shape[1]]
        if not setup.events:
            return T
        from optigeos_v2.peak_pulse import PulseResponse

        # with peak loads also the outlet at every plant's peak events (E ids >= the steps)
        at_events = {X: events.values(T_out[X], PulseResponse.of_multipop(model_x, X))
                     for X, events in setup.events.items()}
        if shifts is not None:
            nt = T.shape[1]
            at_events = {X: (v - shifts[X][nt:] if X in shifts else v)
                         for X, v in at_events.items()}
        return T, at_events

    names = [s.name for s in systems]
    describe = event_describer(setup.events)
    references = {X: _reference(s) for X, s in enumerate(systems)}
    res = solve_with_exchange(
        solve, outlet, dict(fluid_bounds), lambda r: dict(enumerate(r.crit)),
        windows=setup.windows, cancelled=lambda: callback.cancelled,
        note=lambda found, nxt: setup.notes.extend(
            exchange_notes(found, nxt, names, step_h=setup.step_hours, describe=describe,
                           reference=references)))

    # --- final state: forward run at the result, the length correction -------------
    L_final = lengths_of(res.x)
    pos_final = positions_of(res.x)
    for X in geos:   # pilots exactly where they were given
        k = geos[X].n_fixed
        if k:
            pos_final[setup.members[X][:k]] = geos[X].fixed_points
    setup.positions = [pos_final[setup.members[X]] for X in range(S)]
    # the final lengths rounded up (SystemSpec.round_length).  The final state has each
    # system's soil averaged down to its own final length (cfg.soil_profile) and the
    # variable flows; when they differ from the optimization's, the length correction
    # checks the final state and corrects the lengths (positions kept)
    rounding = None
    if not callback.cancelled:
        L_final, rounding = _rounded_lengths(systems, active, L_final, con)
        if rounding:
            setup.notes.append(length_rounding_note(rounding))
    ctx = _JointContext(
        cfg=cfg, setup=setup, systems=systems, active=active, first=first, l_start=l_start,
        pos_final=pos_final, con=con, fluid_bounds=fluid_bounds, soil1=soil1, soil2=soil2,
        z_mode=z_mode, z_soil=z_soil, callback=callback, should_cancel=should_cancel,
        final=not callback.cancelled, converged=bool(res.success),
        final_outlet=getattr(res, "final_outlet", None),
        final_events=getattr(res, "final_events", None))
    L_final, state, correction = _correct_joint_lengths(ctx, L_final)
    setup.notes += joint_correction_notes(correction)
    averaging = None
    if ctx.final:
        _fsetup, averaging = _final_setup(cfg, setup, L_final)
        for entry in (averaging or {}).get("systems") or []:
            setup.notes += [_named(entry["name"], n) for n in soil_averaging_notes(entry)]
    if z_mode == "fixed" and (soil1 or soil2):
        setup.notes += shallow_depth_notes([(systems[X].name, L_final[X]) for X in active], z_soil)
    fsetup, model, plants = state.setup, state.model, state.plants
    setup.notes += _peak_notes(systems, plants)
    setup.notes += state.flow_notes
    z_final = state.z
    boundary, check = state.boundary, state.check
    soil_field = None
    if cfg.compute_soil_field and not callback.cancelled:
        soil_field = _soil_map(fsetup, model, z_final)
    _attach(plants, systems, boundary, soil_field)
    simulation = MultiSimulationResult(
        systems=plants, indices=[s.index for s in systems], names=[s.name for s in systems],
        time_years=setup.time_years(), years=setup.years, start_year=cfg.start_year,
        soil_field=soil_field,
        metadata={"georef": cfg.georef, "z_soil": z_final, "boundary": boundary,
                  "time_step": setup.time_step(), "flow_convention": cfg.flow_convention,
                  "soil_systems": fsetup.soil_systems(), "soil_cross": fsetup.cross_info})

    sys_meta = []
    for X, s in enumerate(systems):
        p = plants[X]
        n_fixed = geos[X].n_fixed if X in geos else all_pilots.get(X, 0)
        sys_meta.append({
            "index": s.index, "name": s.name, "mode": s.role, "goal": s.goal,
            "length": float(L_final[X]), "positions": setup.positions[X],
            "n_boreholes": len(setup.positions[X]), "n_pilots": int(n_fixed),
            # the borehole names (pilots first for an optimized layout; [] when not known)
            "names": list(s.names or []),
            # the fluid temperature the system's limits apply to (batch P1; the outlet's
            # min/max_mean_fluid_temperature for the outlet)
            "t_out_min": p.min_checked_temperature, "t_out_max": p.max_checked_temperature,
            "soil_dt": boundary.get(str(s.index)),
            # the limits the run kept for this plant [°C, K] (None: not a constraint;
            # "fluid_reference" only when they do not apply to the outlet)
            "limits": _limits_entry(s, {
                "t_min": con[X]["T_min"] - _KELVIN if (X in fluid_bounds or X in passive) else None,
                "t_max": con[X]["T_max"] - _KELVIN if (X in fluid_bounds or X in passive) else None,
                "dt_max": float(con[X]["Delta_T_max_border"]) if X in soil1 else None}),
        })
        p.metadata["limits"] = dict(sys_meta[-1]["limits"])
    # batch P1: each system's free-cooling check (V-23) on the final state
    check_notes = _system_checks(setup, plants, systems)
    for X, p in enumerate(plants):
        if "free_cooling" in p.metadata:
            sys_meta[X]["free_cooling"] = copy.deepcopy(p.metadata["free_cooling"])
    setup.notes += check_notes
    # the final design against the limits the run used: the fluid limits of every
    # constrained plant in its own years, the soil limit of each optimized plant with
    # an area, and the hull (plants and the hull dropped by the pre-check are not checked).
    # The soil is checked at the depth the constraint used: with "argmax" each sensor's
    # worst depth (the readings shown stay at mean L/2).
    violations = []
    for X, s in enumerate(systems):
        readings = dict(sys_meta[X], soil_dt=check.get(str(s.index)))
        violations += limit_violations(readings, con[X], system=s.name, index=s.index,
                                       fluid=X in fluid_bounds, soil=X in soil1,
                                       reference=_reference(s))
    hull_dt = check.get("hull")
    if soil2 is not None and hull_dt is not None and hull_dt - soil2["bound"] > LIMIT_TOL_K:
        violations.append({"system": None, "index": None, "kind": "hull",
                           "value": float(hull_dt), "limit": float(soil2["bound"])})
    success, message = flag_violations(
        bool(getattr(res, "success", False)) and not callback.cancelled,
        ui_text("cancelled") if callback.cancelled else str(getattr(res, "message", "")),
        violations)
    if violations:
        setup.notes.append(violations_note(violations))
    # the fixed systems' own limits, evaluated only (batch P4): a note when one is broken
    for X in passive:
        s = systems[X]
        readings = dict(sys_meta[X], soil_dt=check.get(str(s.index)))
        broken = limit_violations(readings, con[X], system=s.name, index=s.index, fluid=True,
                                  soil=s.polygon is not None, reference=_reference(s))
        if broken:
            setup.notes.append(ui_text("{name} (simulated, not designed in this run): {text}").format(
                name=s.name, text=violations_note(broken)))
    # a limit that only the final check breaks, per optimized system ("{name}: " first; the
    # hull is a limit of every optimized system): the soil averaged down to the final
    # length when no length correction ran, the variable flow of the final check
    warnings = []
    hull_broken = [v for v in violations if v.get("kind") == "hull"]
    for X in active:
        s = systems[X]
        mine = [v for v in violations if v.get("index") == s.index] + hull_broken
        text = final_check_warning(_system_averaging(averaging, s.index), mine,
                                   checked=correction is not None,
                                   flow=(plants[X].metadata or {}).get("flow"))
        if text:
            warnings.append(_named(s.name, text))
    setup.notes += warnings
    runtime = time.perf_counter() - t_start
    total_drilled = float(sum(L * len(p) for L, p in zip(L_final, setup.positions)))
    return OptimizationResult(
        optimal_length=float(L_final[first]),
        optimal_positions=pos_final,
        success=bool(success),
        message=message,
        n_iterations=callback.iteration,
        n_boreholes=int(len(pos_final)),
        length_history=np.asarray(callback.length_history, float),
        objective_history=np.asarray(callback.objective_history, float),
        runtime_seconds=runtime,
        raw_result=res,
        metadata={
            "cancelled": callback.cancelled, "georef": cfg.georef, "mode": "multi",
            "core": "optigeos_v2 multipop (coupled 1D)", "model": "coupled1d",
            "soil_constraint": bool(soil1 or soil2), "soil_depth_mode": cfg.soil_depth_mode,
            "z_soil": z_final, "systems": sys_meta, "hull_dt": boundary.get("hull"),
            "total_drilled_m": total_drilled, "simulation": simulation,
            # limits the final design breaks (limit_violations), [] when they keep them
            "violations": violations,
            "time_step": setup.time_step(),
            "notes": setup.notes, "flow_convention": cfg.flow_convention,
            "n_pilots": None,
            # the convergence thresholds [m] and how they ended the last solve (None: not)
            "convergence_thresholds": cfg.solver_options.stop_dict(),
            "early_stop": (None if callback.cancelled
                           else getattr(res, "early_stop", None)),
            # the final lengths rounded up, the length correction with the final check's
            # physics (None: not needed), each optimized system's soil of the optimization
            # and of the final state ({"systems": [...]}), and the warnings of a limit only
            # the final check breaks (["{name}: ...", ...] or None)
            "length_rounding": rounding,
            "length_correction": correction,
            "soil_averaging": averaging,
            "final_check_warning": warnings or None,
            # each system's soil and the soil between two systems in the final state
            "soil_systems": fsetup.soil_systems(), "soil_cross": fsetup.cross_info,
        },
    )


def _rounded_lengths(systems, active, lengths, con):
    """``(lengths, metadata["length_rounding"] or None)``: the optimized plants' final lengths
    rounded up (``SystemSpec.round_length``; never above their L_max)."""
    out, plants = list(lengths), []
    for X in active:
        step = systems[X].round_length
        if not step:
            continue
        out[X] = rounded_length(lengths[X], step, con[X]["L_max"])
        plants.append({"index": systems[X].index, "name": systems[X].name, "step": float(step),
                       "raw": float(lengths[X]), "rounded": out[X]})
    if not plants:
        return out, None
    up = max(max(0.0, p["rounded"] - p["raw"]) for p in plants)
    return out, {"step": max(p["step"] for p in plants), "max_up": up, "plants": plants}


def _system_averaging(averaging: Optional[dict], index) -> Optional[dict]:
    """System ``index``'s ``{"optimization", "final"}`` of ``metadata["soil_averaging"]``."""
    for row in (averaging or {}).get("systems") or []:
        if row.get("index") == index:
            return {"optimization": row.get("optimization"), "final": row.get("final")}
    return None


def _final_setup(cfg: MultiSystemConfig, setup: _Setup, lengths) -> tuple:
    """``(set-up, metadata["soil_averaging"] or None)`` of the final state at ``lengths``:
    :meth:`_Setup.at_lengths` (each system's soil averaged down to its own final length) and,
    with a layer table, ``{"systems": [{"index", "name", "optimization", "final"}]}`` of the
    optimized systems (:func:`soil_averaging_info` from the system's depth of the run to its
    final depth; a configuration without ``soil_depth``: the deepest final length)."""
    final = setup.at_lengths(lengths)
    if not cfg.soil_profile or cfg.soil is None:
        return final, None
    depths = _final_depths(cfg, lengths)
    # batch P2: the joint run's one groundwater velocity during the run and at the final state
    v_run = joint_groundwater_velocity(cfg, [None] * len(cfg.systems))
    v_final = joint_groundwater_velocity(cfg, depths)
    rows = []
    for X, s in enumerate(cfg.systems):
        if s.role != "opt":
            continue
        groundwater = None
        if v_run is not None and v_final is not None:
            groundwater = tuple(
                None if rec is None else dict(rec, gw_joint=True)
                for rec in (groundwater_at(cfg.soil_profile, _run_depth(cfg, s), velocity=v_run),
                            groundwater_at(cfg.soil_profile, depths[X], velocity=v_final)))
        info = soil_averaging_info(cfg.soil_profile, _run_depth(cfg, s), depths[X],
                                   groundwater=groundwater)
        if info is not None:
            rows.append({"index": int(s.index), "name": s.name, **info})
    return final, ({"systems": rows} if rows else None)


# ---------------------------------------------------------------------------
# the final state of a joint optimization and its length correction
# ---------------------------------------------------------------------------
class _JointContext:
    """What the final states of a joint optimization share (:func:`_joint_state`).

    ``final`` False (a cancelled run): the states keep the run's soil and the constant
    flow, as before the soil and flow batch.
    """

    def __init__(self, **kw):
        self.__dict__.update(kw)
        self.states = {}          # tuple(round(L, 6)) -> _JointState
        self.flow_cache = {}      # _apply_flow_control's cache (Δ, resistance sets)
        self.new_states = 0       # states the length correction evaluated (the first not counted)
        self.report = False       # report every new state (callback.correction_step)
        self.last_reported = None  # the lengths of the last state reported (_report_state)


@dataclass
class _JointState:
    """The final state of a joint optimization at ``lengths`` (the positions fixed)."""

    lengths: list
    setup: object                # its _Setup (each system's soil at its final depth)
    model: object
    plants: list                 # PlantSimulationResult per system (variable flows applied)
    boundary: dict               # _boundary_readings at the fixed depth z
    check: dict                  # the readings checked ("argmax": each sensor's worst depth)
    own: dict                    # {X: R_X^own} of the optimized systems [K]
    joint: float                 # R^joint [K], -inf without joint limits
    joint_parts: dict            # {"hull": v or None, "systems": [simulated systems that break]}
    flow_notes: list
    flow_applied: set
    z: float = 0.0
    values: dict = field(default_factory=dict)   # the live view's readings


def _plain_readings(row: dict) -> dict:
    out = {}
    for key in ("t_out_min", "t_out_max", "soil_dt"):
        value = row.get(key)
        if value is not None and np.isfinite(float(value)):
            out[key] = float(value)
    return out


def _live_values(ctx: _JointContext, values: dict) -> dict:
    """The readings of a final state as the optimizer reports them (batch T3): ``t_out_*``
    only of the systems in ``ctx.fluid_bounds``, ``soil_dt`` only of ``ctx.soil1``,
    ``hull_dt`` only with ``ctx.soil2``; None for the others (the run does not check them).
    A new dict; ``values`` (the state's, also in the metadata) stays as it is."""
    rows = []
    for X, row in enumerate(values.get("systems") or []):
        r = dict(row)
        if X not in ctx.fluid_bounds:
            r["t_out_min"] = r["t_out_max"] = None
        if X not in ctx.soil1:
            r["soil_dt"] = None
        rows.append(r)
    top = rows[ctx.first] if ctx.first < len(rows) else {}
    return {"t_out_min": top.get("t_out_min"), "t_out_max": top.get("t_out_max"),
            "soil_dt": top.get("soil_dt"), "systems": rows,
            "hull_dt": values.get("hull_dt") if ctx.soil2 is not None else None}


def _report_state(ctx: _JointContext, state: _JointState) -> None:
    """One step of the length correction in the live view (the readings of
    :func:`_live_values`); a cancel raises :class:`CorrectionCancelled`
    (``callback.cancelled`` is then True).  ``ctx.last_reported``: its lengths."""
    ctx.last_reported = list(state.lengths)
    if ctx.callback.correction_step(state.lengths[ctx.first], ctx.pos_final,
                                    _live_values(ctx, state.values)):
        raise CorrectionCancelled()


def _joint_state(ctx: _JointContext, lengths) -> _JointState:
    """The final state at ``lengths`` (positions ``ctx.pos_final``), cached by the lengths.

    Each system's soil averaged down to its own final length and the cross terms down to the
    shallower one (:meth:`_Setup.at_lengths`), the model with ``l_ref`` = the start lengths,
    each system's result with its variable flow (:func:`_apply_flow_control`) and the soil
    readings.  ``own[X]`` = :func:`limit_margin` of optimized system X (its fluid limits, its
    soil limit at its boundary); ``joint`` = the largest margin of the hull and of the fluid
    limits of the simulated systems that are constraints.  With ``ctx.report`` every new
    state is a step of the length correction (a cancel raises :class:`CorrectionCancelled`).
    """
    from .flow_control import FlowCancelled

    lengths = [float(v) for v in lengths]
    key = tuple(round(v, 6) for v in lengths)
    state = ctx.states.get(key)
    if state is not None:
        return state
    fsetup = ctx.setup.at_lengths(lengths) if ctx.final else ctx.setup
    model = fsetup.builder(ctx.l_start).build(ctx.pos_final, lengths, want_grad=False)
    plants = _plant_results(fsetup, model, lengths, ctx.cfg.georef)
    try:
        flow_notes, applied = _apply_flow_control(fsetup, plants, lengths, model=model,
                                                  should_cancel=ctx.should_cancel,
                                                  cache=ctx.flow_cache, variable=ctx.final)
    except FlowCancelled as exc:
        raise CorrectionCancelled() from exc
    _check_plants(fsetup, plants, lengths)
    z = float(np.mean(lengths)) / 2.0 if ctx.z_mode in ("moving", "argmax") else float(ctx.z_soil)
    boundary = _boundary_readings(fsetup, model, "fixed", z)
    check = boundary
    if ctx.z_mode == "argmax" and (ctx.soil1 or ctx.soil2 is not None):
        check = _boundary_readings(fsetup, model, "argmax", z)
    own, rows, terms, names = {}, [], [], []
    for X, s in enumerate(ctx.systems):
        # the fluid temperature the system's limits apply to (batch P1)
        r = {"t_out_min": plants[X].min_checked_temperature,
             "t_out_max": plants[X].max_checked_temperature,
             "soil_dt": check.get(str(s.index))}
        rows.append({"length": lengths[X], "positions": fsetup.positions[X], **r})
        if X in ctx.active:
            own[X] = limit_margin(r, ctx.con[X], fluid=X in ctx.fluid_bounds, soil=X in ctx.soil1)
        elif X in ctx.fluid_bounds:
            margin = limit_margin(r, ctx.con[X], fluid=True, soil=False)
            terms.append(margin)
            if margin > LIMIT_TOL_K:
                names.append(s.name)
    hull = check.get("hull")
    if ctx.soil2 is not None and hull is not None:
        terms.append(float(hull) - float(ctx.soil2["bound"]))
    top = rows[ctx.first]
    state = _JointState(
        lengths=lengths, setup=fsetup, model=model, plants=plants, boundary=boundary,
        check=check, own=own, joint=max(terms) if terms else float("-inf"),
        joint_parts={"hull": float(hull) if (ctx.soil2 is not None and hull is not None) else None,
                     "systems": names},
        flow_notes=flow_notes, flow_applied=set(applied), z=z,
        values={"t_out_min": top["t_out_min"], "t_out_max": top["t_out_max"],
                "soil_dt": top["soil_dt"], "systems": rows,
                # the hull only while its limit is checked (batch P4: it can be switched off)
                "hull_dt": hull if ctx.soil2 is not None else None})
    ctx.states[key] = state
    if ctx.report:
        ctx.new_states += 1
        _report_state(ctx, state)
    return state


def _budget(ctx: _JointContext) -> int:
    """``max_evals`` of the next 1-D search: r0 and the new states still allowed
    (:data:`JOINT_MAX_STATES` in total), at most :data:`CORRECTION_MAX_EVALS`."""
    return min(CORRECTION_MAX_EVALS, 1 + max(0, JOINT_MAX_STATES - ctx.new_states))


def _own_search(ctx: _JointContext, lengths, X: int, grid: tuple, shorten: bool):
    """The 1-D search of optimized system ``X`` for its own limits, the others fixed (None:
    nothing to do).  Lengthening uses R_X^own; shortening (``shorten``: its limit binds)
    uses max(R_X^own, R^joint), so it never breaks a joint limit."""
    step, lo, hi = grid
    state = _joint_state(ctx, lengths)

    def at(value):
        out = list(lengths)
        out[X] = float(value)
        return out

    r_own = state.own[X]
    if r_own > LIMIT_TOL_K:
        return grid_length_search(lambda v: _joint_state(ctx, at(v)).own[X], lengths[X], lo, hi,
                                  step, r0=r_own, max_evals=_budget(ctx))
    if shorten:
        r0 = max(r_own, state.joint)
        if r0 < 0.0 and math.isfinite(r0):
            def both(v):
                st = _joint_state(ctx, at(v))
                return max(st.own[X], st.joint)

            return grid_length_search(both, lengths[X], lo, hi, step, r0=r0, shorten=True,
                                      max_evals=_budget(ctx))
    return None


def _joint_search(ctx: _JointContext, lengths, grids: dict, start: _JointState) -> tuple:
    """``(lengths, metadata of the joint limits, search)``: every optimized system lengthened
    by the same percentage until the joint limits hold.  r is the longest optimized system
    (grid D_r): ``L_X(k) = min(L_max^X, up_X(L_X (1 + k D_r / L_r)))``, a 1-D search on k."""
    active = ctx.active
    r = max(active, key=lambda X: lengths[X])
    step_r, _lo_r, hi_r = grids[r]
    length_r = float(lengths[r])
    base = list(lengths)

    def at(k):
        k = int(round(float(k)))
        if k <= 0:
            return list(base)
        out = list(base)
        for X in active:
            step, lo, hi = grids[X]
            x = base[X] * (1.0 + k * step_r / length_r)
            out[X] = min(hi, max(lo, float(round(step * math.ceil(x / step - 1e-9), 9))))
        return out

    k_hi = max(0, int(math.ceil((hi_r - length_r) / step_r - 1e-9)))
    g = grid_length_search(lambda k: _joint_state(ctx, at(k)).joint, 0, 0, k_hi, 1,
                           r0=start.joint, max_evals=_budget(ctx))
    if g.status == "cancelled":
        raise CorrectionCancelled()
    k = int(round(g.length))
    if k <= 0 and g.status != "at_max":
        return list(base), None, g
    info = {"status": "at_max" if g.status == "at_max" else "lengthened",
            "percent": 100.0 * k * step_r / length_r,
            "hull_dt": start.joint_parts.get("hull"),
            "limit": float(ctx.soil2["bound"]) if ctx.soil2 is not None else None,
            "systems": list(start.joint_parts.get("systems") or [])}
    return at(k), info, g


def _optimizer_seen(ctx: "_JointContext", last, X) -> Optional[dict]:
    """System ``X``'s readings of the optimizer's own result: its last iterate (the
    constrained hours, ``callback.last_systems``) widened by the full outlet series in its
    window and its peak events (``res.final_outlet`` / ``res.final_events``), as the single
    run's ``readings_opt``.  None when nothing is known.  Batch P1: all of them are the
    fluid temperature X's limits apply to (the exchange's ``outlet(x)`` returns it)."""
    seen = dict(last[X]) if X < len(last) and isinstance(last[X], dict) else {}
    values = []
    T = getattr(ctx, "final_outlet", None)
    if T is not None and X < np.shape(T)[0]:
        a, e = ctx.setup.windows.get(X, (0, np.shape(T)[1]))
        values.append(np.asarray(T[X][a:e], dtype=float).ravel())
    events = (getattr(ctx, "final_events", None) or {}).get(X)
    if events is not None:
        values.append(np.asarray(events, dtype=float).ravel())
    v = np.concatenate(values) - _KELVIN if values else np.zeros(0)
    v = v[np.isfinite(v)]
    if v.size:
        lo, hi = float(np.min(v)), float(np.max(v))
        old_lo, old_hi = _finite_or_none(seen.get("t_out_min")), _finite_or_none(seen.get("t_out_max"))
        seen["t_out_min"] = lo if old_lo is None else min(lo, old_lo)
        seen["t_out_max"] = hi if old_hi is None else max(hi, old_hi)
    return seen or None


def _finite_or_none(value) -> Optional[float]:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) else None


def _correct_joint_lengths(ctx: _JointContext, lengths) -> tuple:
    """``(lengths, state, metadata["length_correction"] or None)`` of a joint optimization.

    The state at the (rounded) optimizer's ``lengths`` is today's final state.  No
    correction (None, the lengths kept) for a cancelled run, or when the final state has the
    soil of the optimization and no variable flow applies to a constrained system.
    Otherwise, with the final check's physics and the positions kept:

    1. each optimized system for its own limits, the others fixed: lengthening when one
       breaks, shortening when its limit binds (the optimizer's readings within
       :data:`BIND_TOL_K`) and no joint limit breaks on the way;
    2. a system whose own limit broke again because of a neighbour: lengthening only;
    3. a broken joint limit (the hull, the fluid limits of the simulated systems): every
       optimized system lengthened by the same percentage (:func:`_joint_search`).

    At most :data:`JOINT_MAX_STATES` new states; every one is a step of the live view, and
    the result state is reported once more at the end when it was not the last one (the
    live view ends on the result, as in a single run).  A cancel keeps the optimizer's
    lengths ("cancelled", ``callback.cancelled`` True) and sends no further report.
    """
    t0 = time.perf_counter()
    L0 = [float(v) for v in lengths]
    try:
        first = _joint_state(ctx, L0)
    except CorrectionCancelled:
        # cancelled while the variable flow of the final state was computed: a cancelled
        # run (the run's soil, the constant flow)
        ctx.callback.cancelled = True
        ctx.final = False
        return L0, _joint_state(ctx, L0), None
    if not ctx.final:
        return L0, first, None
    soil = first.setup is not ctx.setup
    if not soil and not (first.flow_applied & set(ctx.fluid_bounds)):
        return L0, first, None
    systems, active, con = ctx.systems, ctx.active, ctx.con
    converged = bool(getattr(ctx, "converged", True))   # the optimizer's (solver success)
    grids = {X: correction_grid(systems[X].round_length, con[X]["L_min"], con[X]["L_max"])
             for X in active}
    last = ctx.callback.last_systems or []
    last_hull = ctx.callback.last_hull      # (the correction's live steps replace them)
    binds = {}
    for X in active:
        seen = last[X] if X < len(last) and isinstance(last[X], dict) else None
        binds[X] = bool(seen is not None and limit_margin(
            seen, con[X], fluid=X in ctx.fluid_bounds, soil=X in ctx.soil1) >= -BIND_TOL_K)
    L = list(L0)
    evaluated = {X: [] for X in active}
    own_status, changed_own, changed_joint, flags = {}, set(), set(), set()
    joint = None
    cancelled = False

    def take(X, g):
        if g is None:
            return
        if g.status == "cancelled":
            raise CorrectionCancelled()
        evaluated[X] += list(g.evaluations)
        if g.status in ("max_evals", "at_max"):
            flags.add(g.status)
        if g.status != "kept":
            own_status[X] = g.status
        if abs(g.length - L[X]) > 1e-9:
            changed_own.add(X)
        L[X] = float(g.length)

    ctx.report = True
    try:
        _report_state(ctx, first)
        for X in active:                        # 1. own limits, in order
            take(X, _own_search(ctx, L, X, grids[X], binds[X]))
        for X in active:                        # 2. repair: own limit broken by a neighbour
            if _joint_state(ctx, L).own[X] > LIMIT_TOL_K:
                take(X, _own_search(ctx, L, X, grids[X], False))
        start = _joint_state(ctx, L)
        if start.joint > LIMIT_TOL_K:           # 3. joint limits: the same percentage
            before = list(L)
            L, joint, g = _joint_search(ctx, L, grids, start)
            if g.status in ("max_evals", "at_max"):
                flags.add(g.status)
            changed_joint = {X for X in active if abs(L[X] - before[X]) > 1e-9}
        # the live view ends on the result (a cancel here is a cancel, as in a single run)
        final = _joint_state(ctx, L)
        if ctx.last_reported != final.lengths:
            _report_state(ctx, final)
    except CorrectionCancelled:
        # a cancel during the correction (also inside the variable flow of a new state):
        # a cancelled run, as in the single run
        ctx.callback.cancelled = True
        cancelled = True
        L = list(L0)
        joint = None
    ctx.report = False
    state = _joint_state(ctx, L)
    if cancelled:
        status = "cancelled"
    elif "max_evals" in flags:
        status = "max_evals"
    elif "at_max" in flags:
        status = "at_max"
    elif any(abs(L[X] - L0[X]) > 1e-9 for X in active):
        status = "changed"
    else:
        status = "kept"
    rows = []
    for X in active:
        s = systems[X]
        step, _lo, hi = grids[X]
        to = float(L[X])
        if not cancelled and (own_status.get(X) == "at_max" or (
                joint is not None and joint["status"] == "at_max" and to >= hi - 1e-9)):
            sys_status = "at_max"
        elif to > L0[X] + 1e-9:
            sys_status = "lengthened"
        elif to < L0[X] - 1e-9:
            sys_status = "shortened"
        else:
            sys_status = "kept"
        below = None
        if not cancelled:
            for length, r in evaluated[X]:
                if r > 0.0 and abs((to - step) - length) <= 1e-6:
                    below = float(length)
        reason = None
        if not cancelled:
            reason = "own" if X in changed_own else ("joint" if X in changed_joint else None)
        # the limits the optimizer's own result breaks for this system (its soil, the
        # constant flow): the note says so when the correction lengthens it
        seen = _optimizer_seen(ctx, last, X)
        broken = (limit_violations(seen, con[X], fluid=X in ctx.fluid_bounds,
                                   soil=X in ctx.soil1, reference=_reference(s))
                  if seen is not None else [])
        rows.append({"index": int(s.index), "name": s.name, "from": float(L0[X]), "to": to,
                     "step": float(step), "binds": bool(binds[X]), "status": sys_status,
                     "reason": reason, "below": below,
                     "readings": _plain_readings(state.values["systems"][X]),
                     "optimizer_broken": broken, "optimizer_converged": converged})
    if joint is not None:
        # the joint limits of the optimizer's own result: the hull, the fluid limits of the
        # simulated systems
        hull = last_hull if ctx.soil2 is not None else None
        joint["optimizer_hull_dt"] = (float(hull) if hull is not None and np.isfinite(float(hull))
                                      else None)
        passive = []
        for X in sorted(set(ctx.fluid_bounds) - set(active)):
            seen = _optimizer_seen(ctx, last, X)
            if seen is not None:
                passive += limit_violations(seen, con[X], system=systems[X].name,
                                            index=systems[X].index, soil=False,
                                            reference=_reference(systems[X]))
        joint["optimizer_broken"] = passive
    info = {"status": status,
            "basis": correction_basis(soil, bool(first.flow_applied)),
            "systems": rows, "joint": joint,
            "optimizer_converged": converged,
            "evaluations": 1 + int(ctx.new_states),
            "runtime_seconds": float(time.perf_counter() - t0)}
    return L, state, info


def joint_soil_map(cfg: MultiSystemConfig, positions, lengths, depth, *, optimized: bool) -> SoilField:
    """The shared soil map of a stored joint run at ``depth`` [m] (the results window's
    recompute), as the run made it: a simulation with its set-up at ``lengths``; an
    optimization with its final state (each system's soil at its own final length, the
    model with the start lengths as resistance reference)."""
    setup = _Setup(cfg, positions)
    lengths = [float(v) for v in lengths]
    if optimized:
        l_ref = _start_lengths(cfg.systems, setup.con)
        setup = setup.at_lengths(lengths)
    else:
        l_ref = lengths
    model = setup.builder(l_ref).build(setup.all_positions(), lengths, want_grad=False)
    return _soil_map(setup, model, float(depth))


# ---------------------------------------------------------------------------
# run folder of a joint run
# ---------------------------------------------------------------------------
def plant_folder(system) -> str:
    """A plant's sub-folder in the run folder of a joint run: ``plant_<index>_<name>``."""
    return f"plant_{int(system.index)}_{safe_name(system.name)}"


def joint_config(cfg: MultiSystemConfig) -> dict:
    """The plain data of a joint run's configuration (``joint_config.json``).

    Loads, positions, areas and parameters are files of the plant folders.  Each plant has
    the depth its soil is averaged down to during the run (``"soil_depth"``, None: the
    site's soil as it is) and that soil (``"soil"``: λ, α, C); ``"soil_cross"`` holds the
    soil between two plants (None without a layer table).
    """
    depths = run_soil_depths(cfg)
    layers = (cfg.soil_profile or {}).get("layers")
    plants = []
    for X, s in enumerate(cfg.systems):
        hours, covered = s.profile_resolution()
        avg = average_layers(layers, depths[X]) if (layers and depths[X] is not None) else None
        plants.append({
            "index": int(s.index), "name": s.name, "folder": plant_folder(s), "role": s.role,
            "goal": s.goal, "bhe_type": s.bhe_type, "start_year": int(s.start_year),
            "flow_configuration_2U": _plant_flow_configuration_2U(s),
            "operate_years": int(s.operate_years), "n_boreholes": int(s.n_boreholes),
            "length": float(s.length), "soil_constraint": bool(s.soil_constraint),
            "dt_seconds": float(s.dt_seconds), "setting_hours": s.setting_hours,
            "profile_hours": hours, "profile_years": covered, "step_hours": s.step_hours,
            "demand_values": int(s.demand_w.size), "borehole_names": list(s.names or []),
            "n_pilots": 0 if s.pilot_positions is None else int(len(s.pilot_positions)),
            "has_area": s.polygon is not None, "given_positions": s.positions is not None,
            # system design: where its start layout came from ("stored", "table, outdated";
            # None: made in the run)
            "start_layout": ((s.start_info or {}).get("source")
                             if s.designs_positions and s.positions is not None else None),
            # saved sensor locations (None: every boundary_sensor_spacing m on the area)
            "n_saved_sensors": None if s.sensor_xy is None else int(len(s.sensor_xy)),
            # its set-up notes in English (a technical record, batch T3)
            "flat_parameters": s.flat is not None, "notes": [in_english(n) for n in s.notes or []],
            # role "opt": the final length rounded up to this step [m] (None: not rounded)
            "round_length": s.round_length,
            # the depth its soil is averaged down to during the run and that soil
            "soil_depth": depths[X],
            "soil": (None if avg is None else
                     {"conductivity": avg.conductivity, "diffusivity": avg.diffusivity,
                      "heat_capacity": avg.heat_capacity}),
            # the fixed-spread flow (None: the flow of its parameters)
            "flow_control": s.flow_control.to_dict() if s.flow_control is not None else None,
        })
        if not fluid_reference.is_default(_reference(s)):
            # where its fluid limits apply (batch P1; absent: the outlet)
            plants[-1]["fluid_reference"] = _reference(s)
    cross = _cross_soils(cfg, depths)
    soil_cross = None
    if cross:
        soil_cross = [{"indices": [int(cfg.systems[X].index), int(cfg.systems[Y].index)],
                       "depth": float(min(depths[X], depths[Y])),
                       "conductivity": c["thermal_conductivity_soil"],
                       "diffusivity": c["thermal_diffusivity_soil"]}
                      for (X, Y), c in sorted(cross.items())]
    return {
        "name": cfg.name, "kind": cfg.kind, "model": cfg.model, "start_year": cfg.start_year,
        "years": cfg.years, "step_hours": cfg.step_hours, "soil": cfg.soil,
        "soil_depth_mode": cfg.soil_depth_mode, "soil_depth": cfg.soil_depth,
        "hull_constraint": cfg.hull_constraint, "hull_dt_max": cfg.hull_dt_max,
        "solver_options": cfg.solver_options.as_dict(), "seed": cfg.seed,
        "convergence_thresholds": cfg.solver_options.stop_dict(),
        "boundary_sensor_spacing": cfg.boundary_sensor_spacing,
        "compute_soil_field": cfg.compute_soil_field, "plot_pad": cfg.plot_pad,
        "plot_coarsity": cfg.plot_coarsity, "max_map_points": cfg.max_map_points,
        "knobs": dict(cfg.knobs or {}), "flow_convention": cfg.flow_convention, "georef": cfg.georef,
        # the layered ground and the depth "soil" was averaged down to (the fallback; None:
        # one soil); each plant its own depth ("soil_depth"), between two the shallower
        "soil_profile": cfg.soil_profile, "soil_average_depth": cfg.soil_average_depth,
        "soil_cross": soil_cross,
        "plants": plants,
    }


def _joint_meta(cfg: MultiSystemConfig) -> dict:
    """The "config" of a joint run's manifest: the joint settings and the plants in short."""
    out = joint_config(cfg)
    out.pop("soil", None)
    out["plants"] = [{k: p[k] for k in ("index", "name", "folder", "role", "goal", "n_boreholes",
                                        "length", "start_year", "operate_years", "step_hours",
                                        "flow_configuration_2U", "soil_depth")}
                     for p in out["plants"]]
    return out


def _joint_record(run_store: Optional[RunStore], cfg: MultiSystemConfig, kind: str,
                  seed: Optional[int] = None) -> Optional[RunRecord]:
    """The record of a joint run's folder (None without a run store; without a folder
    when it cannot be created: :meth:`RunRecord.create`)."""
    return RunRecord.create(run_store, kind, cfg.name, seed=seed, config_meta=lambda: _joint_meta(cfg))


def _joint_inputs(record: RunRecord, cfg: MultiSystemConfig) -> None:
    """The inputs of a joint run; a file that cannot be written only makes the record incomplete
    (the run does not read them back).  The positional files are GeoJSON in the run's CRS
    (``cfg.georef``, :mod:`backend.io.loaders`)."""
    record.json("joint_config", "joint_config.json", lambda: joint_config(cfg), as_input=True)
    points = functools.partial(loaders.write_positions_geojson, georef=cfg.georef)
    depths = run_soil_depths(cfg)
    for X, s in enumerate(cfg.systems):
        folder, key = plant_folder(s), f"plant_{int(s.index)}"
        nested = dict(s.parameters or {})
        if cfg.soil is not None:
            # the plant's own soil the run uses (the site's layers down to its depth)
            nested["soil"] = system_soil_section(cfg, s, depths[X])
        record.input(f"{key}/parameters", f"{folder}/parameters.yaml",
                     params_builder.write_parameters_yaml, nested)
        if s.flat is not None:                # ready SI values, used instead of the parameters
            record.json(f"{key}/parameters_flat", f"{folder}/parameters_flat.json", s.flat, as_input=True)
        record.input(f"{key}/demand", f"{folder}/demand.csv", loaders.write_demand_csv, s.demand_w)
        if s.peaks is not None:               # the peak loads of its monthly table
            record.input(f"{key}/peaks", f"{folder}/peaks.csv", write_peak_loads_csv, s.peaks)
        if s.positions is not None and s.designs_positions:
            # the start layout of a system design and its cells
            k = 0 if s.pilot_positions is None else len(s.pilot_positions)
            rings = next((d.get("start_cells") for d in (cfg.metadata or {}).get("systems") or []
                          if d.get("index") == s.index), None)
            record.input(f"{key}/start_layout", f"{folder}/start_layout.geojson",
                         functools.partial(loaders.write_start_layout_geojson, georef=cfg.georef),
                         {"positions": s.positions, "cells": start_cells(s.start_regions, rings),
                          "n_pilots": k, "names": s.names})
        elif s.positions is not None:
            record.input(f"{key}/boreholes", f"{folder}/boreholes.geojson", points, s.positions)
        if s.pilot_positions is not None and len(s.pilot_positions):
            record.input(f"{key}/pilots", f"{folder}/pilots.geojson", points, s.pilot_positions)
        if s.polygon is not None:
            record.input(f"{key}/property", f"{folder}/property.geojson",
                         functools.partial(loaders.write_polygon_geojson, georef=cfg.georef),
                         s.polygon)
        if s.sensor_xy is not None:
            record.input(f"{key}/sensors", f"{folder}/sensors.geojson", points, s.sensor_xy)


def record_joint_run(record: RunRecord, cfg: MultiSystemConfig, result,
                     simulation: MultiSimulationResult) -> None:
    """Outputs and manifest of a finished joint run; never raises.

    ``result`` is the run's result (a MultiSimulationResult, or the
    OptimizationResult of an optimization), ``simulation`` its per-plant series.
    Sets ``run_dir`` on the result, on ``simulation`` and on every plant's
    result (``metadata["plant_folder"]``: the plant's sub-folder).  Per plant:
    the outlet and inlet series (NaN outside its operating years) and, for an
    optimization, its final positions; then the common time axis, the shared
    soil map, the convergence history and the manifest.  A file that cannot be
    written is logged and noted in ``result`` (:meth:`RunRecord.mark`); without
    a folder (it could not be created) only the note.
    """
    try:
        if record.directory is None:
            record.mark(result)
            return
        optimization = result is not simulation
        result.run_dir = simulation.run_dir = record.directory
        plants = []
        for s, plant in zip(cfg.systems, simulation.systems):
            folder = plant_folder(s)
            plant.run_dir = record.directory
            plant.metadata["plant_folder"] = folder
            save_simulation_outputs(record, plant, folder, soil=False)
            if optimization:
                record.output(f"plant_{int(s.index)}/bhe_layout", f"{folder}/bhe_layout.geojson",
                              functools.partial(loaders.write_positions_geojson, georef=cfg.georef),
                              plant.positions)
            plants.append({"index": int(s.index), "name": s.name, "role": s.role, "folder": folder})
        record.output("time_years", "time_years.csv", write_series_csv, simulation.time_years)
        if simulation.soil_field is not None:
            record.output("soil_field", "soil_field.npz",
                          functools.partial(write_soil_field_npz, georef=cfg.georef),
                          simulation.soil_field)
        meta = result.metadata or {}
        if optimization:
            record.output("convergence", "convergence.npz", write_convergence_npz, result)
        record.mark(result)
        summary = result.to_summary()
        extra = {"plants": plants, "boundary": (simulation.metadata or {}).get("boundary") or {}}
        if optimization:
            summary["systems"] = [{k: v for k, v in d.items() if k != "positions"}
                                  for d in meta.get("systems") or []]
            summary["total_drilled_m"] = meta.get("total_drilled_m")
            extra.update(success=bool(result.success), message=result.message,
                         violations=list(meta.get("violations") or []),
                         # the length correction with the final check's physics (None: none)
                         length_correction=meta.get("length_correction"))
        extra.update(notes=list(meta.get("notes") or []),
                     setup_notes=list((cfg.metadata or {}).get("notes") or []))
        status = manifest_status(result) if optimization else "done"
        if not record.manifest(status=status, summary=summary, runtime_seconds=result.runtime_seconds,
                               extra=extra):
            record.mark(result)
    except Exception as exc:  # noqa: BLE001 - the record must never cost the result
        record.errors.append(f"{type(exc).__name__}: {exc}")
        log_exception(exc, "writing the run folder of a joint run")
        record.mark(result)


def run_multi(cfg: MultiSystemConfig, *, run_store=None, progress_cb=None, should_cancel=None):
    """Simulation when every plant is simulated, otherwise the joint optimization."""
    if cfg.kind == "simulation":
        return run_multi_simulation(cfg, run_store=run_store, progress_cb=progress_cb,
                                    should_cancel=should_cancel)
    return run_multi_optimization(cfg, run_store=run_store, progress_cb=progress_cb,
                                  should_cancel=should_cancel)


__all__ = ["run_multi", "run_multi_simulation", "run_multi_optimization", "soil_depth_risk", "KNOBS",
           "DEPTH_MODES", "OWN_SOIL_KEYS", "run_soil_depths", "final_soil_depths",
           "system_soil_section", "joint_soil_map", "joint_groundwater_velocity"]
