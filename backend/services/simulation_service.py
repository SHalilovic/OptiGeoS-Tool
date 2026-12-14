# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulation façade: run a BHE-field thermal simulation.

The computation core is ``optigeos_v2`` (vendored next to ``backend/``): the
borehole resistances come from the multipole method, every convolution is
integrated exactly per time step, and the field is solved with the coupled-1D
model by default (the load varies with depth through the fluid-wall coupling,
one depth profile shared by all boreholes).  ``cfg.model`` can select the
uniform-flux or the coupled-2D model instead.

Returns raw NumPy arrays (a :class:`SimulationResult`), never figures, and can
persist a reproducible run folder via :class:`~backend.io.run_store.RunStore`
(written through a :class:`~backend.io.run_store.RunRecord`: a folder that cannot
be created or a file that cannot be written never stops the run or loses the
computed result).  Its positional files carry the run's CRS (``metadata["georef"]``:
GeoJSON in that CRS with ``optigeos_frame``, :mod:`backend.io.loaders`; the soil map's
npz with ``georef_crs`` / ``georef_offset``; batch T3).

Cancel (batch T3): ``should_cancel`` is checked between the steps and, through
``optigeos_v2.cancel.scope``, at the core's cancel points inside the long steps (the
multipole resistances, the kernels of the fluid step, the soil map and the boundary
reading), and once more after the last step.  A cancelled simulation raises
:class:`SimulationCancelled` and never returns a result (its run folder's manifest says
"cancelled").

Peak loads (batch 13): a monthly profile can carry one peak per month and load type
(``cfg.peaks``, :class:`~backend.models.peaks.PeakLoads`).  The run itself keeps its
monthly steps; the outlet at the end of every peak window is added afterwards
(``optigeos_v2.peak_pulse``, :func:`peak_events`, :func:`peak_result`) and goes to
``result.peaks``, so the result's min/max outlet (the limit check, the summary) include
the peaks.  Without peaks nothing changes.

The soil and flow batch:

* Variable flow (``cfg.flow_control.variable``, an hourly profile on a 1-h step): the pump
  holds a fixed spread every hour.  The run at the constant design flow gets the
  quasi-steady flow correction of ``backend.services.flow_control`` (the outlet plus
  delta, the inlet at the hour's flow); ``result.flow_rate`` is the flow of every step,
  0 where the pump is off, and those steps do not count for the limits.  Otherwise the
  run keeps the constant design flow (with a note when the variable flow was asked
  for).  ``metadata["flow"]`` describes the flow of every run, and a laminar flow
  (Re per pipe < 2300) gets a note in every mode.
* The soil limit is read at ``cfg.boundary_depth`` (None: L/2) and
  ``metadata["z_soil"]`` is that depth.
* The base temperatures of the maps follow the layers (``geothermal_profile`` of the
  soil section, ``optigeos_v2.ground_profile.ground_temperature``).

Checks on a result (batch P1): the free-cooling check (``cfg.free_cooling``, V-23: the
share of the building's cooling the BHE outlet covers below the free-cooling temperature,
:func:`free_cooling_entry`, ``metadata["free_cooling"]``).  It only reports: the load and
every temperature stay as they are, and without its input nothing changes.
"""
from __future__ import annotations

import copy
import functools
import math
import time
from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np
import shapely
from shapely.geometry import MultiPoint, Polygon
from shapely.ops import unary_union

from optigeos_v2 import cancel

from ..adapters import params_builder
from ..callbacks.progress import SimulationProgress, SimulationSink
from ..errors import InputError, numerics_error
from ..i18n import ui_join, ui_text
from ..io import loaders
from ..io.run_store import RunRecord, RunStore
from ..models import fluid_reference, timestep
from ..models.config import SimulationConfig
from ..models.peaks import month_name, peak_kind_text
from ..models.results import PeakResult, SimulationResult, SoilField
from .flow_control import (FlowCancelled, applicability, flow_info, flow_notes, flow_series,
                           inlet_of, laminar_note, variable_flow_delta)
# the notes on peak loads read on a joint run's common step (batch T3), re-exported here
from .peak_notes import (  # pylint: disable=unused-import  # noqa: F401 (re-exports)
    peak_step_info, peak_step_note, peak_step_warning)

_KELVIN = 273.15
MODELS = ("coupled1d", "coupled2d", "uniform")
# Radii of the radial lookup of a single plant's ground temperature map (the core's
# ``n_rad_bins``, log-spaced from 0.05 m to the map's extent, read by linear
# interpolation; the paper's maps use 400 too).  400 points are within about
# 0.001 K of the exact field (50, the core's default, overestimated it by
# 0.02-0.06 K); the separable evaluation makes them cheap.  The boundary sensors
# are read at their exact distances instead (``radii="exact"``).
MAP_RADIAL_BINS = 400


def _to_array(x) -> np.ndarray:
    """Return a plain float ndarray, unwrapping a Pint quantity if needed."""
    return np.asarray(getattr(x, "magnitude", x), dtype=float)


class SimulationCancelled(Exception):
    """``should_cancel`` returned True: the simulation stopped between two of its steps or
    at a cancel point of the core inside one (``optigeos_v2.cancel``)."""


def _report(sink: Optional[SimulationSink], stage: str, frac: float, msg: str = "") -> None:
    if sink is not None:
        try:
            sink(SimulationProgress(stage=stage, fraction=frac, message=msg))
        except Exception:
            pass


def _check_cancel(should_cancel: Optional[Callable[[], bool]]) -> None:
    if should_cancel is not None and should_cancel():
        raise SimulationCancelled()


def build_resistances(flat: dict, bhe_type: str, nb: int, length: float) -> dict:
    """Delta-network resistances of one BHE (multipole method), per-borehole flow.

    ``flat["flow_rate_fluid"]`` is the total field flow, shared by ``nb`` boreholes.
    """
    from optigeos_v2.pipeline import BHE_CLASSES
    from optigeos_v2.src.FLS_classes import per_borehole_params

    if bhe_type not in BHE_CLASSES:
        raise InputError(ui_text("The borehole type {bhe_type} is not known (possible: "
                                 "{types}).").format(bhe_type=str(bhe_type),
                                                     types=", ".join(sorted(BHE_CLASSES))))
    fluid = per_borehole_params(flat, nb)
    try:
        return BHE_CLASSES[bhe_type](fluid, flat, length).calculate()
    except ValueError as exc:
        # v2 rejects impossible geometry (pipes outside the borehole or overlapping); its own
        # message goes to the details (the run log)
        raise InputError(
            ui_text("The pipes do not fit into the {bhe_type} borehole (borehole diameter "
                    "{diameter} mm, pipe outside diameter {pipe} mm, pipe distance {distance} "
                    "mm).").format(bhe_type=bhe_type,
                                   diameter=_mm(flat.get("borehole_diameter")),
                                   pipe=_mm(flat.get("outer_diameter_pipe_in")),
                                   distance=_mm(flat.get("pipe_distance"))),
            ui_text("borehole diameter, pipe diameter and pipe distance in the BHE window"),
            details=f"{type(exc).__name__}: {exc}",
        ) from exc


def _mm(value) -> str:
    """A length [m] as a text in mm ("?" when it is not a number)."""
    try:
        return f"{float(value) * 1000.0:g}"
    except (TypeError, ValueError):
        return "?"


def numerics_context(flat: dict, demand_full=None, lengths=()) -> dict:
    """The context of :func:`backend.errors.numerics_cause` from a run's flat parameters: the
    groundwater velocity, the diffusivity, invalid values in the load and the shortest
    length (``lengths``; default ``flat["length"]``)."""
    out = {}
    v = flat.get("advection_velocity")
    if v is not None:
        try:
            out["velocity"] = abs(float(v))
        except (TypeError, ValueError):
            pass
    if flat.get("thermal_diffusivity_soil") is not None:
        out["alpha"] = flat.get("thermal_diffusivity_soil")
    if demand_full is not None:
        out["load_has_nan"] = not bool(np.isfinite(np.asarray(demand_full, dtype=float)).all())
    lengths = list(lengths) or ([flat["length"]] if flat.get("length") is not None else [])
    if lengths:
        out["min_length"] = min(float(x) for x in lengths)
    return out


def check_finite(values, context: dict, what: str, on=None) -> None:
    """Raise :class:`~backend.errors.ModelNumericsError` (the cause from ``context``) when a
    value of ``values`` is not finite; ``on``: a mask of the steps that count (the pump runs),
    None: every step.  ``what`` names the series in the details (the run log)."""
    a = np.asarray(values, dtype=float).ravel()
    if on is not None:
        mask = np.asarray(on, dtype=bool).ravel()
        if mask.size == a.size:
            a = a[mask]
    bad = int(np.count_nonzero(~np.isfinite(a)))
    if bad:
        raise numerics_error(context, details=f"{bad} of {a.size} values of {what} are not finite")


def build_solver(flat: dict, positions: np.ndarray, demand_full: np.ndarray, bhe_type: str,
                 model: str = "coupled1d", *, n_seg: int = 8, t_max: Optional[float] = None):
    """``(solver, resistances)`` for a field of ``positions`` at ``flat["length"]``.

    The solver works in Kelvin (``output_celsius=False``).  Flow convention
    (2026-11-10): ``flat["flow_rate_fluid"]`` is the total field flow, shared
    equally by the boreholes.  The resistances and the analytical BHE solution
    describe one borehole and get its flow (total / number of boreholes); the
    solver gets ``flat`` (the total flow), splits it itself for the fluid term
    and uses the total for the inlet (total load / total flow).  Before, the
    analytical solution got the total flow, so the fluid temperatures of a
    field depended on its borehole count (one borehole was right).
    ``t_max`` [s] is the last time the solver is evaluated at (the coupled
    kernels are tabulated up to it); default: one hour per demand value (the
    services pass the end of their time axis, whatever its step).
    """
    from optigeos_v2.soil_map_axial import BHEFieldSolverCoupled2DSoil, BHEFieldSolverCoupledSoil
    from optigeos_v2.src.FLS_classes import BHEAnalyticalSolution, BHEFieldSolver, per_borehole_params

    if model not in MODELS:
        raise InputError(ui_text("The field model {model} is not known (possible: {models}).")
                         .format(model=str(model), models=", ".join(MODELS)))
    positions = np.asarray(positions, dtype=float).reshape(-1, 2)
    length = float(flat["length"])
    nb = len(positions)
    flat = dict(flat, number_of_boreholes=nb)       # the solver splits the flow by it
    resistances = build_resistances(flat, bhe_type, nb, length)
    solution = BHEAnalyticalSolution(per_borehole_params(flat, nb), resistances)
    common = dict(eval_xy=None, bhe_solution=solution, output_celsius=False)
    if model == "uniform":
        return BHEFieldSolver(demand_full, flat, **common), resistances
    cls = BHEFieldSolverCoupledSoil if model == "coupled1d" else BHEFieldSolverCoupled2DSoil
    solver = cls(
        demand_full, flat, **common,
        axial_positions=positions, axial_length=length, n_seg=n_seg,
        t_max=float(len(demand_full) * 3600.0 if t_max is None else t_max),
        RD1=resistances["analytical"]["RD1"],
    )
    return solver, resistances


def run_simulation(
    cfg: SimulationConfig,
    *,
    run_store: Optional[RunStore] = None,
    progress_cb: Optional[SimulationSink] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
) -> SimulationResult:
    """Run a single simulation and return raw temperature series + soil field.

    Parameters
    ----------
    cfg:
        Fully-populated :class:`SimulationConfig`.
    run_store:
        If given, a reproducible run directory (inputs + outputs + manifest) is
        created.  A folder that cannot be created or a file that cannot be
        written does not stop the run: the result gets
        ``metadata["record_error"]`` and a run note (without a folder its
        ``run_dir`` is None).  A run that
        raises leaves a manifest with status "failed" and the error (the
        exception goes on unchanged), a cancelled one "cancelled".  If ``None``,
        nothing is written.
    progress_cb:
        Optional sink receiving :class:`SimulationProgress` updates.
    should_cancel:
        Optional zero-arg predicate, checked between the steps (solver, fluid
        temperatures, soil map, boundary reading), after the last one and, inside
        the steps, at the core's cancel points (``optigeos_v2.cancel.scope``: about
        once per block of the long loops); when it returns True the run stops with
        :class:`SimulationCancelled`.  Only a single numpy call between two cancel
        points (and the first numba compilation) runs to its end.
    """
    t_start = time.perf_counter()
    # --- 0. The inputs (batch P1): one InputError listing every problem, else warnings
    from ..validation import add_notes, validate_simulation

    warnings = validate_simulation(cfg)

    # --- 1. The run folder (none without a run store) ---------------------------
    record = RunRecord.create(run_store, "simulation", cfg.name,
                              config_meta=lambda: simulation_meta(cfg))
    try:
        result = _simulate_cancellable(cfg, record, progress_cb, should_cancel, t_start)
        add_notes(result.metadata, warnings)
        if record is not None:
            record_simulation(record, cfg, result)
    except SimulationCancelled:
        if record is not None:
            record.cancelled()
        raise
    except BaseException as exc:
        if record is not None:
            record.failed(exc)
        raise
    _report(progress_cb, "done", 1.0, ui_text("simulation complete"))
    return result


def peak_count(peaks) -> int:
    """The number of peak events of ``peaks`` (PeakLoads over the run; None: 0)."""
    return 0 if peaks is None else int(sum(peaks.counts()))


def simulation_meta(cfg: SimulationConfig) -> dict:
    """The "config" of a simulation's manifest ("peaks": the number of peak events, only
    with peaks; "fluid_reference": where T_min / T_max apply, only when it is not the
    outlet)."""
    meta = _simulation_meta(cfg)
    n_peaks = peak_count(cfg.build_full_peaks())
    if n_peaks > 0:
        meta["peaks"] = n_peaks
    reference = fluid_reference.normalise(getattr(cfg, "fluid_reference", None))
    if not fluid_reference.is_default(reference):
        meta["fluid_reference"] = reference
    return meta


def _simulation_meta(cfg: SimulationConfig) -> dict:
    return {
        "years": cfg.years, "start_year": cfg.start_year, "operate_years": cfg.operate_years,
        "tile_demand": cfg.tile_demand, "step_hours": cfg.step_hours, "dt_seconds": cfg.dt_seconds,
        "bhe_type": cfg.bhe_type, "model": getattr(cfg, "model", "coupled1d"),
        "n_boreholes": cfg.n_boreholes, "compute_soil_field": cfg.compute_soil_field,
        "plot_pad": cfg.plot_pad, "plot_coarsity": cfg.plot_coarsity,
        "max_map_points": cfg.max_map_points, "map_area": cfg.map_area is not None,
        "check_limits": bool(cfg.check_limits), "soil_boundary": cfg.boundary_polygon is not None,
        # saved sensor locations read at the boundary (None: every boundary_sensor_spacing m)
        "n_saved_sensors": (len(cfg.sensor_xy) if cfg.boundary_polygon is not None
                            and cfg.sensor_xy is not None else None),
        # the Double-U inlet wiring the core computes with (its default: adjacent); None for 1U
        "flow_configuration_2U": (((cfg.parameters or {}).get("bhe") or {}).get(
            "flow_configuration_2U", "adjacent") if cfg.bhe_type == "2U" else None),
        # the layers averaged down to this depth (the app; None: not known)
        "soil_average": (cfg.metadata or {}).get("soil_average"),
        # the fixed spreads and the variable flow (None: the flow is set directly)
        "flow_control": (cfg.flow_control.to_dict()
                         if getattr(cfg, "flow_control", None) is not None else None),
    }


def _simulate_cancellable(cfg: SimulationConfig, record: Optional[RunRecord], progress_cb,
                          should_cancel, t_start: float) -> SimulationResult:
    """:func:`_simulate` inside ``optigeos_v2.cancel.scope(should_cancel)``: the core's
    cancel points ask ``should_cancel`` too; their ``Cancelled`` becomes
    :class:`SimulationCancelled` (``should_cancel`` None: no scope, nothing changes)."""
    try:
        with cancel.scope(should_cancel):
            return _simulate(cfg, record, progress_cb, should_cancel, t_start)
    except cancel.Cancelled:
        raise SimulationCancelled() from None


def _record_inputs(record: RunRecord, cfg: SimulationConfig) -> None:
    """The inputs of a simulation in its run folder: parameters, demand, the boreholes,
    the map area, the property and its sensors (GeoJSON in the run's CRS,
    ``cfg.metadata["georef"]``) and the peak loads.  The run does not read them back, so
    a file that cannot be written only makes the record incomplete."""
    georef = (cfg.metadata or {}).get("georef")
    points = functools.partial(loaders.write_positions_geojson, georef=georef)
    polygon = functools.partial(loaders.write_polygon_geojson, georef=georef)
    positions = np.asarray(cfg.positions, dtype=float).reshape(-1, 2)
    record.input("parameters", "parameters.yaml", params_builder.write_parameters_yaml, cfg.parameters)
    record.input("demand", "demand.csv", loaders.write_demand_csv, cfg.demand_w)
    record.input("boreholes", "boreholes.geojson", points, positions)
    if cfg.compute_soil_field and cfg.map_area is not None:
        record.input("map_area", "map_area.geojson", polygon, cfg.map_area)
    if cfg.boundary_polygon is not None:
        record.input("property", "property.geojson", polygon, cfg.boundary_polygon)
        if cfg.sensor_xy is not None:
            record.input("sensors", "sensors.geojson", points, cfg.sensor_xy)
    if cfg.peaks is not None:
        record.input("peaks", "peaks.csv", write_peak_loads_csv, cfg.peaks)


def _simulate(cfg: SimulationConfig, record: Optional[RunRecord], progress_cb, should_cancel,
              t_start: float) -> SimulationResult:
    """The simulation itself (``record``: the run folder; the inputs are written first)."""
    _report(progress_cb, "load", 0.05, ui_text("writing inputs"))

    # --- 2. Inputs: a copy in the run folder (_record_inputs)
    positions = np.asarray(cfg.positions, dtype=float).reshape(-1, 2)
    if record is not None:
        _record_inputs(record, cfg)
    flat = params_builder.flatten_parameters(cfg.parameters)
    demand_full = cfg.build_full_demand()
    time_sec = cfg.build_time_seconds(len(demand_full))

    flat["number_of_boreholes"] = int(positions.shape[0])
    length = float(flat["length"])
    model = getattr(cfg, "model", "coupled1d")
    time_step = time_step_info(cfg, len(demand_full))

    # --- 3. Borehole resistances + solver -----------------------------------
    _check_cancel(should_cancel)
    _report(progress_cb, "resistances", 0.15, ui_text("computing borehole resistances"))
    solver, resistances = build_solver(flat, positions, demand_full, cfg.bhe_type, model,
                                       t_max=float(time_sec[-1]))

    # --- 4. Fluid temperatures ----------------------------------------------
    _check_cancel(should_cancel)
    _report(progress_cb, "fluid", 0.35, ui_text("computing fluid temperatures"))
    outlet_k = _to_array(solver.calculate_avg_outlet_fluid(length, positions, time_sec))
    outlet = outlet_k - _KELVIN
    # total load over total flow (= one borehole's load over its flow)
    inlet = outlet - _to_array(solver.q_base) / float(solver.m_dot_total_times_cp)
    # the variable flow of a fixed spread (an hourly profile on a 1-h step): the run above
    # at the constant design flow plus the flow correction; flow None: the constant flow
    fc = getattr(cfg, "flow_control", None)
    flow, flow_stats, flow_reason, outlet_constant = None, None, None, None
    if fc is not None and fc.variable:
        flow_reason = applicability(fc, time_step["step_h"], time_step["profile_h"])
        if flow_reason is None:
            outlet_constant = outlet
            flow, delta, flow_stats = _variable_flow(flat, positions, demand_full, time_sec,
                                                     cfg.bhe_type, length, fc, progress_cb,
                                                     should_cancel)
            outlet = outlet + delta
            outlet_k = outlet_k + delta
            inlet = inlet_of(outlet, _to_array(solver.q_base), flow,
                             float(flat["flow_rate_fluid"]),
                             float(flat["specific_heat_capacity_fluid"]))
    # a value that is not finite is an error, never a result (batch P1, V-26 / PL-06b): on
    # the steps the pump runs (a variable flow: flow > 0; else every step)
    numerics = numerics_context(flat, demand_full)
    pump_on = None if flow is None else np.asarray(flow, dtype=float) > 0.0
    check_finite(outlet, numerics, "the outlet temperature", pump_on)
    check_finite(inlet, numerics, "the inlet temperature", pump_on)
    # where T_min / T_max apply (batch P1, OW-01): the result's checked temperature
    reference = fluid_reference.normalise(getattr(cfg, "fluid_reference", None))
    if not fluid_reference.is_default(reference):
        check_finite(fluid_reference.checked(outlet, inlet, reference), numerics,
                     "the fluid temperature the limits apply to", pump_on)
    time_years = cfg.start_year + time_sec / (3600 * 8760)
    # the peak loads of a monthly table: the outlet at the end of every peak window,
    # added to the monthly run (which stays as it is); None without peaks (and always
    # None with a variable flow, which needs an hourly profile)
    full_peaks = cfg.build_full_peaks()
    events = peak_events(full_peaks, demand_full, cfg.step_hours)
    peaks = None
    if events is not None:
        from optigeos_v2.peak_pulse import PulseResponse

        peaks = peak_result(events, outlet_k, PulseResponse.of_solver(solver, length),
                            solver.m_dot_total_times_cp, cfg.start_year)
        check_finite(peaks.outlet, numerics, "the outlet at the peak loads")
        if not fluid_reference.is_default(reference):
            check_finite(peaks.checked(reference), numerics,
                         "the fluid temperature the limits apply to at the peak loads")

    # --- 5. Soil temperature field (optional) -------------------------------
    from optigeos_v2.ground_profile import ground_temperature

    t_surface = float(flat["soil_temperature_boundary"]) - _KELVIN
    geo_gradient = float(flat["geothermal_gradient"])
    # the undisturbed ground temperature at z = L/2 (it follows the layers when the soil
    # section carries a geothermal_profile; else T0 + gradient * L/2)
    t_soil_base = ground_temperature(t_surface, geo_gradient, flat.get("geothermal_profile"),
                                     length / 2)
    soil_field = None
    # soil ΔT on the area boundary (cfg.boundary_polygon): the sensors of the
    # optimization, at z = boundary_depth (None: L/2; the uniform model always reads L/2)
    # at the end of the plant's own operation
    sensors, boundary_dt = None, None
    z_soil = (0.5 * length if model == "uniform"
              else (getattr(cfg, "boundary_depth", None) or 0.5 * length))
    own_end = min(len(time_sec), cfg.operate_steps) - 1
    if cfg.boundary_polygon is not None:
        from ..layout.convex_parts import boundary_sensors

        # the saved sensor locations, else every boundary_sensor_spacing m on the exterior
        sensors = (cfg.sensor_xy if cfg.sensor_xy is not None
                   else boundary_sensors(cfg.boundary_polygon, cfg.boundary_sensor_spacing))
        sensors = sensors if len(sensors) else None
    map_notes = []      # run notes of the map step (a coarser grid, no memory for it)
    if cfg.compute_soil_field:
        _check_cancel(should_cancel)
        _report(progress_cb, "soil", 0.65, ui_text("computing soil temperature field"))
        try:
            soil_field = _soil_map(cfg, solver, flat, positions, length, time_sec, t_soil_base,
                                   map_notes, numerics)
        except MemoryError:
            # the map is display only: the fluid result stays
            soil_field = None
            map_notes.append(ui_text(
                "Not enough memory for the ground temperature map: the result has no map "
                "(choose a larger mesh size or a smaller visualization buffer)."))
    if sensors is not None:
        # a step of its own, at the sensors' exact distances to the boreholes (no
        # radial interpolation): the reading does not depend on the map
        _check_cancel(should_cancel)
        _report(progress_cb, "soil", 0.85, ui_text("soil temperature at the property boundary"))
        kwargs = {} if model == "uniform" else {"z_eval": z_soil}   # uniform: always L/2
        try:
            d_t = _to_array(solver.calculate_DeltaT_soil_temperature_on_meshgrid(
                sensors, length, positions, time_sec, t_eval_idx=own_end, radii="exact",
                **kwargs))
            check_finite(d_t, numerics, "the soil reading at the property boundary")
            boundary_dt = float(np.abs(d_t).max())
        except MemoryError:
            # the fluid result stays; the soil limit is then not checked
            map_notes.append(ui_text(
                "Not enough memory for the soil reading at the property boundary: the soil "
                "limit was not checked."))
    # a cancel during the last step: no result (batch T3)
    _check_cancel(should_cancel)

    runtime = time.perf_counter() - t_start
    analytical = resistances.get("analytical", {})
    # the flow of the run (constant, variable, or variable asked for but not used)
    flow_meta = flow_info(
        flat, cfg.bhe_type, int(positions.shape[0]), demand_full, length=length, fc=fc,
        flow=flow, rb=_borehole_resistance(cfg.bhe_type, resistances), stats=flow_stats,
        reason=flow_reason, outlet_constant=outlet_constant,
        outlet=outlet if flow is not None else None, peaks=full_peaks,
        step_h=time_step["step_h"], profile_h=time_step["profile_h"])
    result = SimulationResult(
        time_years=time_years,
        inlet_temperature=inlet,
        outlet_temperature=outlet,
        positions=positions,
        length=length,
        years=cfg.years,
        n_boreholes=int(positions.shape[0]),
        soil_field=soil_field,
        run_dir=record.directory if record is not None else None,
        runtime_seconds=runtime,
        step_hours=float(cfg.step_hours),
        metadata={
            "georef": cfg.metadata.get("georef"),
            "core": f"optigeos_v2 {model}",
            # the step of the series: the coarser of setting and load profile
            "time_step": time_step,
            "resistances": {k: float(analytical[k]) for k in ("RD1", "RD2", "RD12")
                            if k in analytical and np.isfinite(float(analytical[k]))},
            "flow": flow_meta,
        },
        peaks=peaks,
        flow_rate=flow,
        fluid_reference=reference,
    )
    # what the app sets for the results and the report (display only): the soil averaged
    # over the layers ({"depth", "conductivity", ...}) and the plant's fluid
    # ({"name", "freezing_point"})
    for key in ("soil_average", "fluid"):
        if (cfg.metadata or {}).get(key) is not None:
            result.metadata[key] = dict(cfg.metadata[key])
    if map_notes:
        # "map_notes" also reach an optimization whose final layout this is
        # (optimization_service.attach_final_simulation)
        result.metadata.update(notes=list(map_notes), map_notes=list(map_notes))
    note = peak_note(result)
    if note:
        result.metadata.setdefault("notes", []).append(note)
    # the variable flow, or why it was not used, and a laminar flow; "flow_notes" also
    # reach an optimization whose final layout this is (as "map_notes")
    flow_texts = [n for n in flow_notes(flow_meta) + [laminar_note(flow_meta)] if n]
    if flow_texts:
        result.metadata.setdefault("notes", []).extend(flow_texts)
        result.metadata["flow_notes"] = list(flow_texts)
    if boundary_dt is not None:
        # z_soil: the depth the boundary was read at
        result.metadata.update(boundary_dt=boundary_dt, z_soil=z_soil)
    # batch P1: the free-cooling check (V-23); nothing without its input
    if cfg.check_limits and "T_min" in flat:
        _check_limits(result, flat, boundary_dt)
    free_cooling = getattr(cfg, "free_cooling", None)
    if free_cooling is not None:
        cooling = cooling_on_axis(cfg, free_cooling.get("cooling_w"))
        if cooling is None:
            result.metadata.setdefault("notes", []).append(free_cooling_length_note(
                free_cooling.get("cooling_w"), cfg.demand_w.size))
        else:
            entry = free_cooling_entry(result, free_cooling, cooling, demand_full,
                                       window=(0, min(int(cfg.operate_steps), len(time_sec))))
            result.metadata["free_cooling"] = entry
            texts = free_cooling_notes(entry)
            if texts:
                result.metadata.setdefault("notes", []).extend(texts)
    return result


def _variable_flow(flat: dict, positions, demand_full, time_sec, bhe_type: str, length: float,
                   fc, progress_cb, should_cancel) -> tuple:
    """``(flow, delta, stats)`` of a fixed-spread variable flow (``fc``): the total flow of
    every step [kg/s] (0: pump off), the change of the outlet against the constant design
    flow [K] and the statistics of ``flow_control.variable_flow_delta``.  Reports "fluid"
    progress from 0.35 to 0.6, one step per flow class; a cancel between two classes stops
    the run (:class:`SimulationCancelled`)."""
    flow = flow_series(demand_full, float(flat["flow_rate_fluid"]),
                       float(flat["specific_heat_capacity_fluid"]), fc)

    def class_done(k: int, n: int) -> None:
        _report(progress_cb, "fluid", 0.35 + 0.25 * k / max(int(n), 1),
                ui_text("variable flow: flow class {k} of {n}").format(k=k, n=n))

    try:
        delta, stats = variable_flow_delta(flat, positions, demand_full, time_sec, bhe_type, flow,
                                           length, should_cancel=should_cancel,
                                           progress=class_done)
    except FlowCancelled:
        raise SimulationCancelled() from None
    return flow, np.asarray(delta, dtype=float), stats


def _borehole_resistance(bhe_type: str, resistances: dict) -> Optional[float]:
    """The borehole resistance Rb [m·K/W] of the run's resistances (``rb_ra``), None when
    it cannot be read (for the laminar note only)."""
    from optigeos_v2.pipeline import rb_ra

    try:
        rb = float(rb_ra(bhe_type, resistances)[0])
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    return rb if np.isfinite(rb) else None


# ---------------------------------------------------------------------------
# peak loads of a monthly table (batch 13)
# ---------------------------------------------------------------------------
def peak_events(peaks, step_load_w, step_h: int, *, offset_h: int = 0, month_load_w=None):
    """The peak events (``optigeos_v2.peak_pulse.PeakEvents``) of ``peaks`` on a run axis,
    None without peaks.

    ``peaks``: :class:`~backend.models.peaks.PeakLoads` with one entry per month from the
    plant's first operating month (``build_full_peaks``); ``step_load_w``: the run's step
    load [W] on its axis of ``step_h`` [h] steps; ``offset_h``: where the plant's first
    month starts on the axis [h]; ``month_load_w``: the monthly mean ground load of each
    entry (default: ``step_load_w``, a run on monthly steps).
    """
    if peaks is None:
        return None
    from optigeos_v2.peak_pulse import PeakEvents

    load = np.asarray(step_load_w, dtype=float).ravel()
    months = load if month_load_w is None else np.asarray(month_load_w, dtype=float).ravel()
    return PeakEvents.build(
        step_h=int(step_h), n_steps=int(load.size), step_load_w=load, offset_h=int(offset_h),
        month_load_w=months,
        heat_dp=peaks.heat_dp, heat_hours=peaks.heat_hours, heat_end_h=peaks.heat_end_h,
        cool_dp=peaks.cool_dp, cool_hours=peaks.cool_hours, cool_end_h=peaks.cool_end_h)


def peak_result(events, outlet_k, pulse, mcp_total, start_year: float) -> PeakResult:
    """The fluid temperatures at the peak events ``events`` (:func:`peak_events`): the run's
    outlet ``outlet_k`` [K] on its axis plus the pulses of ``pulse``
    (``PulseResponse``); the inlet is the outlet minus the peak's ground load over the total
    capacity rate ``mcp_total`` [W/K], as the series' inlet.  ``start_year``: where the
    run's axis starts [years] (the frame of the result's ``time_years``)."""
    values = events.values(outlet_k, pulse)
    inlet = events.inlet(values, mcp_total)
    return PeakResult(
        time_years=float(start_year) + events.t_years, kind=events.kind,
        month=events.calendar_month, year=events.year, hours=events.hours,
        load_w=events.load_w, outlet=values - _KELVIN, inlet=inlet - _KELVIN,
        shift_h=events.shift_h)


def peak_note(result) -> Optional[str]:
    """The run note of a result with peak loads (None without): the lowest outlet at a
    heating peak and the highest at a cooling peak, and the range of the series (the
    monthly mean loads)."""
    peaks = getattr(result, "peaks", None)
    if peaks is None or not len(peaks):
        return None
    parts = []
    for kind in (1, -1):
        sel = np.flatnonzero((peaks.kind == kind) & np.isfinite(peaks.outlet))
        if not sel.size:
            continue
        if kind > 0:
            k = int(sel[np.argmin(peaks.outlet[sel])])
            text = ui_text("lowest {t:.2f} °C ({kind}, {month}, year {year})")
        else:
            k = int(sel[np.argmax(peaks.outlet[sel])])
            text = ui_text("highest {t:.2f} °C ({kind}, {month}, year {year})")
        parts.append(text.format(t=float(peaks.outlet[k]), kind=peak_kind_text(kind),
                                 month=month_name(int(peaks.month[k])),
                                 year=int(peaks.year[k])))
    if not parts:
        return None
    return ui_text("Outlet temperature with peak loads: {extremes}; with the monthly mean "
                   "loads {low:.2f} … {high:.2f} °C.").format(
        extremes=ui_join(", ", parts), low=float(result.min_outlet_series),
        high=float(result.max_outlet_series))


def write_peak_loads_csv(peaks, path: str) -> None:
    """The peak loads of a run's input (``PeakLoads``) as CSV (``loaders.write_peaks_csv``)."""
    loaders.write_peaks_csv(path, peaks)


def write_peak_outlet_csv(peaks, path: str) -> None:
    """The fluid temperatures at the peaks (``PeakResult``) as CSV
    (``loaders.write_peak_temperatures_csv``)."""
    loaders.write_peak_temperatures_csv(path, peaks)


def _soil_map(cfg: SimulationConfig, solver, flat: dict, positions, length: float, time_sec,
              t_soil_base: float, notes: list, numerics: Optional[dict] = None) -> SoilField:
    """The ground temperature map at z = L/2 at the end of the run.

    Over :func:`map_region` at the points of :func:`map_points` (batch P2: rings around
    every borehole from its wall outwards and a grid between them, at most
    ``cfg.max_map_points`` points; a coarser grid than set, or a map without the rings,
    adds a note to ``notes``), with a radial lookup of ``MAP_RADIAL_BINS`` radii.  A value
    at a point of the map that is not finite raises
    :class:`~backend.errors.ModelNumericsError` (``numerics``: the context of its cause).
    The map is :func:`soil_field_of` the points: triangulated, or (without the rings) a
    meshgrid that is NaN only outside its region.
    """
    region = map_region(positions, [cfg.map_area], cfg.plot_pad)
    inner = np.full(len(positions), map_inner_radius(flat))
    points = map_points(region, positions, inner, cfg.plot_coarsity, cfg.max_map_points)
    if points.coarsity > cfg.plot_coarsity * 1.01:
        xv, yv, _inside = points.grid
        notes.append(ui_text("Soil map with a {grid:.1f} m grid (at most {n} points).")
                     .format(grid=grid_step(xv, yv, points.coarsity), n=int(cfg.max_map_points)))
    if points.no_rings:
        notes.append(ui_text("Soil map without the rings around the boreholes (too many "
                             "boreholes for at most {n} points).")
                     .format(n=int(cfg.max_map_points)))
    # at mid-depth z = L/2 of the field, as the soil constraint
    values = _to_array(
        solver.calculate_soil_temperature_on_meshgrid(
            points.xy, length, positions, time_sec, t_eval_idx=-1, n_rad_bins=MAP_RADIAL_BINS
        )
    ) - _KELVIN
    check_finite(values, numerics or {}, "the ground temperature map")
    depth_model = {
        "length": length,
        "alpha": float(flat["thermal_diffusivity_soil"]),
        "geo_gradient": float(flat["geothermal_gradient"]),
        "t_surface": float(flat["soil_temperature_boundary"]) - _KELVIN,
        "t_eval_seconds": float(time_sec[-1]),
    }
    if flat.get("geothermal_profile") is not None:
        # the ground temperature of the layers (rows [bottom m, gradient K/m]): a map at
        # another depth takes its base from optigeos_v2.ground_profile.ground_temperature
        depth_model["geothermal_profile"] = [[float(b), float(g)]
                                             for b, g in flat["geothermal_profile"]]
    return soil_field_of(points, values, positions=positions, t_soil_base=t_soil_base,
                         depth_model=depth_model)


def _check_limits(result: SimulationResult, flat: dict, boundary_dt: Optional[float]) -> None:
    """Judge ``result`` against the limits of ``flat`` (a simulation only checks).

    The min/max of the fluid temperature the limits apply to (``result.fluid_reference``,
    batch P1: ``result.min/max_checked_temperature``; the outlet's min/max, the values the
    results show, for the default "outlet") against ``T_min`` / ``T_max``, and
    ``boundary_dt`` (None: not read) against ``Delta_T_max_border``, with the
    optimization's rule (:func:`limit_violations`, ``LIMIT_TOL_K``).  Adds
    ``metadata["limits"]`` (°C, K; None: not checked; ``"fluid_reference"`` only when it is
    not the outlet), ``["final_readings"]`` (``t_out_min`` / ``t_out_max``: the checked
    temperature), ``["violations"]`` and a run note when a limit is broken.  T_min not
    below T_max: the fluid is not checked (a note), the run goes on.
    """
    from .optimization_service import limit_violations, violations_text   # (circular at the top)

    meta = result.metadata
    reference = fluid_reference.normalise(getattr(result, "fluid_reference", None))
    notes = meta.setdefault("notes", [])
    con = {"T_min": float(flat["T_min"]), "T_max": float(flat["T_max"]),
           "Delta_T_max_border": float(flat.get("Delta_T_max_border", 3.0))}
    t_min, t_max = con["T_min"] - _KELVIN, con["T_max"] - _KELVIN
    fluid = t_min < t_max
    if not fluid:
        notes.append(ui_text("Fluid limits not checked: T_min ({t_min:g} °C) is not below "
                             "T_max ({t_max:g} °C).").format(t_min=t_min, t_max=t_max))
    soil = boundary_dt is not None
    # the checked temperature (the outlet's min/max_mean_fluid_temperature for the outlet)
    readings = {"t_out_min": result.min_checked_temperature,
                "t_out_max": result.max_checked_temperature}
    if soil:
        readings["soil_dt"] = float(boundary_dt)
    violations = limit_violations(readings, con, fluid=fluid, soil=soil, reference=reference)
    limits = {"t_min": t_min if fluid else None, "t_max": t_max if fluid else None,
              "dt_max": con["Delta_T_max_border"] if soil else None}
    if not fluid_reference.is_default(reference):
        limits["fluid_reference"] = reference
    meta.update(
        limits=limits,
        final_readings={k: float(v) for k, v in readings.items() if np.isfinite(float(v))},
        violations=violations,
    )
    if violations:
        notes.append(ui_text("Limits exceeded: {limits}").format(limits=violations_text(violations)))


# ---------------------------------------------------------------------------
# checks on a result (batch P1): free cooling (V-23)
# ---------------------------------------------------------------------------
def cooling_on_axis(cfg: SimulationConfig, cooling_w) -> Optional[np.ndarray]:
    """The building's cooling power of ``cfg.free_cooling["cooling_w"]`` [W, >= 0] on the
    run's steps, as :meth:`SimulationConfig.build_full_demand` treats the load (averaged onto
    the step, a one-year profile tiled over the operating years, 0 in the idle years).

    ``cooling_w`` must have one value per value of ``cfg.demand_w`` (a series with 29
    February loses it first, like the load); None when it does not (the check is then left
    out, :func:`free_cooling_length_note`)."""
    if cooling_w is None:
        return None
    values = np.asarray(cooling_w, dtype=float).ravel()
    values = np.where(np.isfinite(values) & (values > 0.0), values, 0.0)
    n = int(np.asarray(cfg.demand_w).size)
    if values.size != n:
        try:
            values, _note = timestep.drop_leap_day(values, cfg._profile_years())
        except ValueError:
            return None
        if values.size != n:
            return None
    proxy = copy.copy(cfg)          # the load's steps applied to the cooling series
    proxy.demand_w = np.asarray(values, dtype=float)
    return np.asarray(proxy.build_full_demand(), dtype=float)


def free_cooling_length_note(cooling_w, n_load: int) -> str:
    """The run note when the cooling series of the free-cooling check does not fit the load."""
    n = 0 if cooling_w is None else int(np.asarray(cooling_w).size)
    return ui_text("Free cooling not checked: the building's cooling series has {n} values, "
                   "the load {m}.").format(n=n, m=int(n_load))


def free_cooling_entry(result, settings: dict, cooling, load=None, *, window=None) -> dict:
    """``metadata["free_cooling"]`` of ``result`` (batch P1, V-23): how much of the building's
    cooling the fluid from the boreholes can cover passively (a one-pass estimate: the ground
    load is not changed, the extra heat a chiller would put into the ground is left out;
    the exact fixed point is V-22, an open decision).

    ``settings``: ``cfg.free_cooling`` (``"limit_c"`` [°C], ``"mode"`` "passive" / "mixed",
    ``"share_entered"`` [%] or None); ``cooling``: the building's cooling power [W] on the
    result's steps (:func:`cooling_on_axis`); ``load``: the ground load on those steps [W]
    (> 0 extraction; for the peaks); ``window``: (first, end) steps of the plant's own
    operation (None: every step).

    The BHE OUTLET (``result.outlet_temperature``: the fluid that goes to the plate heat
    exchanger, whatever point the limits apply to) is compared with ``limit_c`` on the steps
    with building cooling > 0 and the pump on.  Peak loads of a monthly profile: the hours of
    a cooling peak count with the outlet at the peak; they carry the step's cooling plus the
    extra injection of the peak (``load`` minus the peak's ground load; the building's own
    change for passive cooling), the rest of the step's energy (the month's energy is kept)
    counts with the step's outlet.

    The entry: ``{"limit_c", "share_covered", "hours_above", "max_outlet_in_cooling",
    "mode", "share_entered"}``: ``share_covered`` the cooling energy of the steps at or below
    the limit over the whole cooling energy, a fraction 0 ... 1 (None without cooling; the
    entered ``share_entered`` stays in % 0 ... 100 as the input has it), ``hours_above`` [h]
    the cooling hours above the limit, ``max_outlet_in_cooling`` [°C] the warmest outlet
    while the building cools (None without cooling).
    """
    limit = float(settings["limit_c"])
    outlet = np.asarray(result.outlet_temperature, dtype=float).ravel()
    n = outlet.size
    h = float(result.step_hours)
    power = np.zeros(n)
    c = np.asarray(cooling, dtype=float).ravel()[:n]
    power[:c.size] = np.where(np.isfinite(c) & (c > 0.0), c, 0.0)
    on = np.asarray(result.pump_on, dtype=bool).ravel()
    counted = (power > 0.0) & np.isfinite(outlet)
    if on.size == n:
        counted &= on
    if window is not None:
        inside = np.zeros(n, dtype=bool)
        inside[max(0, int(window[0])):min(n, int(window[1]))] = True
        counted &= inside
    energy = power * h                         # [Wh] of every step at its own outlet
    hours = np.full(n, h)
    parts = []                                 # (energy [Wh], hours, outlet) of the peaks
    peaks = getattr(result, "peaks", None)
    if peaks is not None and len(peaks):
        q = None if load is None else np.asarray(load, dtype=float).ravel()
        t0_h = float(np.asarray(result.time_years, dtype=float).ravel()[0]) * 8760.0 - h
        for k in np.flatnonzero((np.asarray(peaks.kind) < 0) & np.isfinite(peaks.outlet)):
            end_h = float(peaks.time_years[k]) * 8760.0 - t0_h
            begin_h = end_h - float(peaks.hours[k])
            first = max(0, int(np.floor(begin_h / h + 1e-9)))
            last = min(n, int(np.ceil(end_h / h - 1e-9)))
            for i in range(first, last):
                if not counted[i]:
                    continue
                overlap = min(end_h, (i + 1) * h) - max(begin_h, i * h)
                if overlap <= 0.0:
                    continue
                extra = 0.0
                if q is not None and i < q.size and np.isfinite(peaks.load_w[k]):
                    extra = max(0.0, float(q[i]) - float(peaks.load_w[k]))
                part = min((power[i] + extra) * overlap, energy[i])
                energy[i] -= part
                hours[i] -= overlap
                parts.append((part, overlap, float(peaks.outlet[k])))
    hot = outlet > limit
    total = float(energy[counted].sum()) + float(sum(p[0] for p in parts))
    covered = (float(energy[counted & ~hot].sum())
               + float(sum(p[0] for p in parts if p[2] <= limit)))
    above = float(hours[counted & hot].sum()) + float(sum(p[1] for p in parts if p[2] > limit))
    warm = [float(outlet[counted].max())] if np.any(counted) else []
    warm += [p[2] for p in parts]
    entered = settings.get("share_entered")
    return {
        "limit_c": limit,
        "share_covered": (covered / total) if total > 0.0 else None,
        "hours_above": float(above),
        "max_outlet_in_cooling": max(warm) if warm else None,
        "mode": str(settings.get("mode") or "passive"),
        "share_entered": None if entered is None else float(entered),
    }


def free_cooling_notes(entry: Optional[dict]) -> list:
    """The run notes of a :func:`free_cooling_entry` ([] when none applies): passive cooling
    with hours above the limit, or mixed cooling covering less than the share entered
    (``share_covered`` a fraction 0 ... 1, ``share_entered`` in %)."""
    if not entry or entry.get("share_covered") is None:
        return []
    share = 100.0 * float(entry["share_covered"])            # [%]
    if entry.get("mode") == "passive" and float(entry.get("hours_above") or 0.0) > 0.0:
        return [ui_text("Free cooling: the fluid from the boreholes is warmer than {limit:g} °C "
                        "in {h:.0f} h. Passive cooling covers about {share:.0f} % of the cooling "
                        "energy (estimate without the extra heat of a chiller).").format(
            limit=float(entry["limit_c"]), h=float(entry["hours_above"]), share=share)]
    entered = entry.get("share_entered")
    if entry.get("mode") == "mixed" and entered is not None and share < float(entered):
        return [ui_text("Free cooling covers about {share:.0f} % of the cooling energy, less "
                        "than the {entered:g} % entered.").format(share=share,
                                                                  entered=float(entered))]
    return []


def record_simulation(record: RunRecord, cfg: SimulationConfig, result: SimulationResult) -> None:
    """Outputs and manifest of a finished simulation; never raises.

    A file that cannot be written is logged (the run log has the traceback) and
    noted in ``result`` (:meth:`RunRecord.mark`); the manifest then has "record_error".
    A simulation that checked its limits adds them, its readings and the broken
    ones (the status stays "done": a simulation only checks).
    """
    save_simulation_outputs(record, result)
    record.mark(result)
    extra = {"setup_notes": list((cfg.metadata or {}).get("notes") or []),
             "notes": list((result.metadata or {}).get("notes") or [])}
    for key in ("limits", "final_readings", "violations", "free_cooling"):
        if key in (result.metadata or {}):
            extra[key] = result.metadata[key]
    if not record.manifest(status="done", summary=result.to_summary(),
                           runtime_seconds=result.runtime_seconds, extra=extra):
        record.mark(result)


def time_step_info(cfg, n_steps: Optional[int] = None) -> dict:
    """The time step of a single-plant run, for the result and the run log.

    ``setting_h`` is the plant's setting, ``profile_h`` the hours per value of its
    load profile, ``step_h`` the step the run is calculated at (the coarser),
    ``steps`` the number of steps.
    """
    hours, covered = cfg.profile_resolution()
    steps = len(cfg.build_full_demand()) if n_steps is None else int(n_steps)
    return {"setting_h": cfg.setting_hours, "profile_h": hours, "profile_years": covered,
            "step_h": cfg.step_hours, "steps": steps}


def _meshgrid(geometry, plot_pad, plot_coarsity):
    from optigeos_v2.src.helpers import create_meshgrid_from_geometry

    return create_meshgrid_from_geometry(geometry, plot_pad=plot_pad, plot_coarsity=plot_coarsity)


def map_region(positions, areas, plot_pad: float):
    """The region a soil map covers: the boreholes and the open areas, ``plot_pad`` [m] around.

    The convex hull of ``positions`` and every part of ``areas`` (shapely
    (Multi)Polygons, None for a plant without an area) with its holes filled,
    widened by ``plot_pad``.  The region only sets what the map shows.
    """
    shapes = [MultiPoint(np.asarray(positions, dtype=float).reshape(-1, 2)).convex_hull]
    for area in areas:
        if area is not None:
            shapes += [Polygon(part.exterior) for part in getattr(area, "geoms", [area])
                       if part.geom_type == "Polygon" and not part.is_empty]
    region = unary_union(shapes)
    return region.buffer(plot_pad) if plot_pad > 0 else region


def map_grid(region, plot_coarsity: float):
    """``(xv, yv, inside)``: the grid of a soil map over ``region`` (:func:`map_region`).

    About ``plot_coarsity`` [m] apart over the region's bounding box (the rule of
    ``create_meshgrid_from_geometry``: floor(width / ``plot_coarsity``) points per axis
    from edge to edge, so the realised step is slightly larger, see :func:`grid_step`;
    x and y steps can differ); ``inside`` marks the points in the region (its
    boundary included), the only ones evaluated: the map is NaN at the others.  A grid
    coarser than the region keeps all its points.
    """
    _x, _y, xv, yv, _mesh = _meshgrid(region, 0.0, plot_coarsity)
    shapely.prepare(region)
    inside = shapely.intersects_xy(region, xv, yv)
    if not inside.any():
        inside[:] = True
    return xv, yv, inside


def budget_map_grid(region, plot_coarsity: float, max_points: int):
    """``(xv, yv, inside, coarsity)``: :func:`map_grid` of ``region`` with at most
    ``max_points`` points inside and at most 10 x ``max_points`` grid cells.

    It starts at ``plot_coarsity`` [m], or at sqrt(region area / ``max_points``) when
    that is coarser, or where the bounding box fits the cell cap when the grid there
    would not (an area far from the boreholes), so a large region never builds a huge
    first grid; then it widens the spacing by 1.25 until both hold.  A region well
    within the budget keeps the grid of :func:`map_grid` at ``plot_coarsity``.
    ``coarsity`` is the requested spacing passed to :func:`map_grid`; the realised grid
    step is slightly larger (linspace over the bounds, :func:`grid_step`).
    """
    max_points = max(1, int(max_points))
    coarsity = max(plot_coarsity, math.sqrt(max(float(region.area), 0.0) / max_points))
    minx, miny, maxx, maxy = region.bounds
    width, height = maxx - minx, maxy - miny
    # the cells of map_grid at this spacing (create_meshgrid_from_geometry's count)
    cells = max(1, int(width // coarsity)) * max(1, int(height // coarsity))
    if cells > 10 * max_points:
        coarsity = max(coarsity, math.sqrt(width * height / (10 * max_points)))
    while True:
        xv, yv, inside = map_grid(region, coarsity)
        if int(inside.sum()) <= max_points and xv.size <= 10 * max_points:
            return xv, yv, inside, coarsity
        coarsity *= 1.25


def grid_step(xv, yv, coarsity: float) -> float:
    """The realised step [m] of a :func:`map_grid` grid requested at ``coarsity``: the
    larger of its x and y steps, at least ``coarsity`` (an axis with one point counts as
    ``coarsity``).  For the notes only: whether a grid was coarsened is decided on the
    requested spacing (an unbudgeted grid is already a little wider than set)."""
    dx = float(xv[0, 1] - xv[0, 0]) if xv.shape[1] > 1 else coarsity
    dy = float(yv[1, 0] - yv[0, 0]) if yv.shape[0] > 1 else coarsity
    return max(dx, dy, float(coarsity))


# The points of a soil map (batch P2, item 4).  The ground changes most around the
# boreholes, so the map adds rings of points around every borehole (dense at its wall,
# sparser outwards) to a grid between them, and is drawn through a triangulation of all
# its points.  Only the map and its largest value shown use them: the soil limit reads
# the sensors at their exact distances (_simulate, the optimizers' sensor constraints).
MAP_RING_ANGLES = 16      # points per ring; 8 when the rings would exceed their share of the budget
MAP_RING_OUTER = 2.0      # outermost ring at 2 grid spacings ...
MAP_RING_GAP = 0.45       # ... but at most 0.45 x the distance to the nearest other borehole
MAP_RING_SHARE = 0.5      # the rings use at most half of the point budget
MAP_RING_INNER = 0.075    # [m] the innermost ring when the borehole diameter is not known
MAP_MIN_TRIANGLE = 1e-9   # [m²] smaller triangles are left out (the drawing needs valid ones)


@dataclass
class MapPoints:
    """The points of a soil map (:func:`map_points`).

    ``xy`` (N, 2) [m]: the background grid's points, then the ring points.  ``triangles``
    (M, 3): indices into ``xy`` of the triangles the map is drawn through, each starting at
    its smallest index, sorted by it (None: the map is the meshgrid of ``grid``, as before
    batch P2).  ``grid`` ``(xv, yv, inside)``: the background grid (:func:`map_grid`; ``xy``
    keeps its inside points away from the rings).  ``coarsity``: the grid's requested
    spacing [m] after the budget.  ``rings``: the number of ring points in ``xy``;
    ``no_rings``: the rings were left out for the point budget.
    """

    xy: np.ndarray
    triangles: Optional[np.ndarray]
    grid: tuple
    coarsity: float
    rings: int = 0
    no_rings: bool = False
    # the region the triangles are masked to (map_triangles; batch P3); None: the meshgrid
    region: Optional[object] = None


def map_inner_radius(flat: dict) -> float:
    """The radius [m] of the innermost ring of a soil map: the borehole radius of ``flat``
    (``borehole_diameter`` / 2; :data:`MAP_RING_INNER` when it is not known)."""
    try:
        radius = float(flat.get("borehole_diameter")) / 2.0
    except (TypeError, ValueError):
        return MAP_RING_INNER
    return radius if math.isfinite(radius) and radius > 0.0 else MAP_RING_INNER


def _ring_radii(inner, outer, angles: int) -> list:
    """The radii [m] of every borehole's rings: from ``inner`` to ``outer`` in the ratio
    exp(2π / ``angles``) (an arc step about as long as the radial step: well-shaped
    triangles), at least one ring."""
    step = 2.0 * math.pi / angles
    return [np.geomspace(a, b, 1 + int(math.ceil(math.log(b / a) / step)))
            for a, b in zip(inner, outer)]


def _sorted_triangles(triangles) -> np.ndarray:
    """``triangles`` (M, 3), each turned to start at its smallest index (the orientation
    stays), the rows sorted by it (stable): small steps from row to row for the record."""
    tri = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    first = np.argmin(tri, axis=1)
    tri = tri[np.arange(len(tri))[:, None], (first[:, None] + np.arange(3)) % 3]
    return tri[np.argsort(tri[:, 0], kind="stable")]


def map_points(region, positions, inner_radii, plot_coarsity: float, max_points: int, *,
               grid=None) -> MapPoints:
    """The points of a soil map over ``region`` (:func:`map_region`) with the boreholes at
    ``positions`` (batch P2, item 4); a :class:`MapPoints`.

    Rings around every borehole k: :data:`MAP_RING_ANGLES` points per ring (every other
    ring turned by half a step), radii from ``inner_radii[k]`` (its borehole radius,
    :func:`map_inner_radius`) out to :data:`MAP_RING_OUTER` x ``plot_coarsity``, at most
    :data:`MAP_RING_GAP` x the distance to the nearest other borehole, in the ratio
    exp(2π / angles): the points are densest at the wall.  The rings take at most
    :data:`MAP_RING_SHARE` of ``max_points``: above that 8 points per ring, then only the
    inner rings of every borehole, else none (``no_rings``).  Ring points outside the
    region are left out.  Between the rings the background grid ``grid(region,
    plot_coarsity, the rest of the budget)`` (default :func:`budget_map_grid`; it returns
    ``(xv, yv, inside, coarsity)``) without its points within sqrt(ratio) x the outermost
    ring of a borehole (so also none inside or on a borehole): at most ``max_points``
    points in all.

    The triangles: the Delaunay triangulation of the points without the triangles whose
    centroid lies outside the region (a concave region, separate areas) or whose area is
    below :data:`MAP_MIN_TRIANGLE`; those inside the first ring stay (the borehole's
    cross-section shows about the wall's value).  Without rings, or when the points
    cannot be triangulated, the map is the background grid's meshgrid (``triangles``
    None, as before batch P2).
    """
    from scipy.spatial import cKDTree

    grid = grid or budget_map_grid
    max_points = max(1, int(max_points))
    pos = np.asarray(positions, dtype=float).reshape(-1, 2)
    nb = len(pos)
    shapely.prepare(region)
    angles, no_rings = MAP_RING_ANGLES, False
    ring_xy, last = np.zeros((0, 2)), np.zeros(nb)
    if nb:
        inner = np.broadcast_to(np.asarray(inner_radii, dtype=float), (nb,))
        inner = np.where(np.isfinite(inner) & (inner > 0.0), inner, MAP_RING_INNER)
        nearest = (cKDTree(pos).query(pos, k=2)[0][:, 1] if nb > 1 else np.full(1, np.inf))
        outer = np.maximum(inner, np.minimum(MAP_RING_OUTER * plot_coarsity,
                                             MAP_RING_GAP * nearest))
        cap = int(math.floor(MAP_RING_SHARE * max_points))
        radii = _ring_radii(inner, outer, angles)
        if angles * sum(len(r) for r in radii) > cap:
            angles = 8
            radii = _ring_radii(inner, outer, angles)
            if angles * sum(len(r) for r in radii) > cap:
                keep = cap // (angles * nb)
                radii = [r[:keep] for r in radii]
        no_rings = not any(len(r) for r in radii)
        parts = []
        for k, (p, rs) in enumerate(zip(pos, radii)):
            for i, r in enumerate(rs):
                t = np.arange(angles) * 2 * np.pi / angles + (i % 2) * np.pi / angles
                parts.append(np.column_stack([p[0] + r * np.cos(t), p[1] + r * np.sin(t)]))
            last[k] = rs[-1] if len(rs) else 0.0
        if parts:
            ring_xy = np.vstack(parts)
            ring_xy = ring_xy[shapely.intersects_xy(region, ring_xy[:, 0], ring_xy[:, 1])]
    xv, yv, inside, coarsity = grid(region, plot_coarsity, max(1, max_points - len(ring_xy)))
    grid_xy = np.column_stack([xv[inside], yv[inside]])
    meshgrid = MapPoints(xy=grid_xy, triangles=None, grid=(xv, yv, inside),
                         coarsity=coarsity, no_rings=no_rings)
    if not len(ring_xy):
        return meshgrid
    if len(grid_xy):
        # no grid point within sqrt(ratio) x a borehole's outermost ring
        ratio = math.exp(2.0 * math.pi / angles)
        near = cKDTree(grid_xy).query_ball_point(pos, math.sqrt(ratio) * last)
        drop = np.zeros(len(grid_xy), dtype=bool)
        for found in near:
            drop[np.asarray(found, dtype=int)] = True
        grid_xy = grid_xy[~drop]
    # rounded to float32 as the triangles are made (map_triangles) and a stored map keeps
    # them: the map's points and triangles must match, or matplotlib finds the
    # triangulation invalid (cursor readout after "Recompute map")
    xy = np.vstack([grid_xy, ring_xy]).astype(np.float32).astype(np.float64)
    triangles = map_triangles(xy, region)
    if triangles is None:
        return meshgrid
    return MapPoints(xy=xy, triangles=triangles, grid=(xv, yv, inside),
                     coarsity=coarsity, rings=int(len(ring_xy)), region=region)


def map_triangles(xy, region) -> Optional[np.ndarray]:
    """The triangles of a soil map's points ``xy`` (N, 2) [m] over ``region`` (a shapely
    geometry, None: no mask): the Delaunay triangulation of the points rounded to float32
    (as a result record keeps them, so a stored map gets the same triangles when it is read
    again; batch P3), without the triangles whose centroid lies outside the region or whose
    area is below :data:`MAP_MIN_TRIANGLE`; each starts at its smallest index, the rows
    sorted by it (:func:`_sorted_triangles`).  None when the points cannot be triangulated
    or no triangle is kept."""
    from scipy.spatial import Delaunay, QhullError

    xy = np.asarray(xy, dtype=np.float32).astype(np.float64).reshape(-1, 2)
    if len(xy) < 3:
        return None
    try:
        simplices = Delaunay(xy).simplices
    except QhullError:
        return None
    corners = xy[simplices]
    edge1, edge2 = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    area = 0.5 * np.abs(edge1[:, 0] * edge2[:, 1] - edge1[:, 1] * edge2[:, 0])
    keep = area >= MAP_MIN_TRIANGLE
    if region is not None:
        centroids = corners.mean(axis=1)
        shapely.prepare(region)
        keep &= shapely.intersects_xy(region, centroids[:, 0], centroids[:, 1])
    if not keep.any():
        return None
    return _sorted_triangles(simplices[keep])


def soil_field_of(points: MapPoints, values, *, positions, t_soil_base,
                  depth_model: dict) -> SoilField:
    """The :class:`SoilField` of ``values`` [°C] at ``points.xy`` (:func:`map_points`):
    triangulated (``xv``, ``yv``, ``temp_grid`` (N,) and ``triangles``), or without
    triangles the background grid's meshgrid, NaN outside the region (as before batch P2)."""
    values = np.asarray(values, dtype=float).ravel()
    if points.triangles is not None:
        return SoilField(
            xv=points.xy[:, 0].copy(), yv=points.xy[:, 1].copy(), temp_grid=values,
            positions=positions, t_soil_base=t_soil_base, depth_model=depth_model,
            triangles=points.triangles, region=points.region,
        )
    xv, yv, inside = points.grid
    temp_grid = np.full(xv.shape, np.nan)
    temp_grid[inside] = values
    return SoilField(
        xv=xv, yv=yv, temp_grid=temp_grid,
        positions=positions, t_soil_base=t_soil_base,
        depth_model=depth_model,
    )


# Kept for a later 3D view of the soil temperature; no caller in the app yet.
def compute_soil_volume(cfg, *, nz: int = 12, max_xy: int = 40,
                        progress_cb=None) -> dict:
    """3-D soil-temperature volume: the field evaluated at ``nz`` depths.

    The coupled model solves the depth profile of the load, so each depth is a
    real evaluation of the solved field (``z_eval``), not a scaled copy of the
    mid-depth one.  The horizontal grid is capped to ``max_xy`` cells per axis.

    Returns ``{xv, yv, z_levels, temp_3d, positions, length}``, ``temp_3d`` of
    shape ``(ny, nx, nz)`` in °C.
    """
    def _report_frac(frac, msg):
        if progress_cb is not None:
            try:
                progress_cb(float(frac), str(msg))
            except Exception:
                pass

    from optigeos_v2.ground_profile import ground_temperature

    _report_frac(0.02, ui_text("loading the parameters"))
    flat = params_builder.flatten_parameters(cfg.parameters)
    positions = np.asarray(cfg.positions, dtype=float).reshape(-1, 2)
    demand_full = cfg.build_full_demand()
    time_sec = cfg.build_time_seconds(len(demand_full))
    flat["number_of_boreholes"] = int(positions.shape[0])
    length = float(flat["length"])
    t_surface = float(flat["soil_temperature_boundary"]) - _KELVIN
    geo_gradient = float(flat["geothermal_gradient"])
    profile = flat.get("geothermal_profile")      # the layers' ground temperature (None: linear)

    solver, _res = build_solver(flat, positions, demand_full, cfg.bhe_type,
                                getattr(cfg, "model", "coupled1d"),
                                t_max=float(time_sec[-1]))

    # decimated horizontal grid
    hull = MultiPoint(positions).convex_hull
    _x, _y, xv, yv, _mesh = _meshgrid(hull, cfg.plot_pad, cfg.plot_coarsity)
    sy = max(1, int(np.ceil(xv.shape[0] / max_xy)))
    sx = max(1, int(np.ceil(xv.shape[1] / max_xy)))
    xv = xv[::sy, ::sx]; yv = yv[::sy, ::sx]
    mesh_xy = np.column_stack([xv.ravel(), yv.ravel()])

    z_levels = np.linspace(0.0, 1.25 * length, nz)
    temp_3d = np.empty((xv.shape[0], xv.shape[1], nz), dtype=float)
    for k, z in enumerate(z_levels):
        kwargs = {} if not hasattr(solver, "axial_kernel") else {"z_eval": float(z)}
        dT = np.asarray(solver.calculate_DeltaT_soil_temperature_on_meshgrid(
            mesh_xy, length, positions, time_sec, t_eval_idx=-1, n_rad_bins=MAP_RADIAL_BINS,
            **kwargs), dtype=float)
        temp_3d[:, :, k] = dT.reshape(xv.shape) + ground_temperature(t_surface, geo_gradient,
                                                                      profile, z)
        _report_frac((k + 1) / nz, ui_text("depth {z:.0f} m ({k}/{n})").format(z=z, k=k + 1, n=nz))

    return {"xv": xv, "yv": yv, "z_levels": z_levels, "temp_3d": temp_3d,
            "positions": positions, "length": length}


def write_series_csv(values, path: str) -> None:
    """One value per line (a fluid temperature series [°C]; "nan" where a plant is idle)."""
    np.savetxt(path, np.asarray(values, dtype=float).ravel(), delimiter=",")


def write_soil_field_npz(soil_field: SoilField, path: str, georef: Optional[dict] = None) -> None:
    """A soil map: ``xv``, ``yv``, ``temp_grid`` [°C], ``positions``, ``t_soil_base``; the
    grid and the positions in metres of the run's frame.  A triangulated map (batch P2)
    also has ``triangles`` (M, 3), indices into its points: then ``xv``, ``yv`` and
    ``temp_grid`` are (N,) points, else a (ny, nx) meshgrid.  With the run's georeference
    (``{"crs", "offset"}``) also ``georef_crs`` (text) and ``georef_offset`` (2 floats [m]):
    a frame point (x, y) is (x + offset_x, y + offset_y) in that CRS (batch T3)."""
    extra = {}
    if getattr(soil_field, "triangles", None) is not None:
        extra["triangles"] = np.asarray(soil_field.triangles, dtype=np.int32)
    if georef and georef.get("crs"):
        extra["georef_crs"] = np.asarray(str(georef["crs"]))
        extra["georef_offset"] = np.asarray(list(georef.get("offset") or (0.0, 0.0))[:2],
                                            dtype=float)
    np.savez_compressed(
        path,
        xv=soil_field.xv,
        yv=soil_field.yv,
        temp_grid=soil_field.temp_grid,
        positions=soil_field.positions,
        t_soil_base=soil_field.t_soil_base,
        **extra,
    )


def save_simulation_outputs(record: RunRecord, result: SimulationResult, folder: str = "",
                            soil: bool = True) -> list:
    """The outlet and inlet series (CSV) and the soil map (npz) of ``result`` in the run folder.

    ``folder``: a sub-folder ("" for the folder itself); ``soil=False`` leaves the
    map out.  The map's npz carries the result's georeference (``metadata["georef"]``).  With peak loads also the fluid temperatures at the peaks
    (``peak_temperatures.csv``), with a variable flow the total flow of every step
    (``flow_rate.csv`` [kg/s], 0 = pump off).  Returns the files written (relative
    paths); a file that cannot be written is left out (:attr:`RunRecord.errors`).
    """
    prefix = f"{folder}/" if folder else ""
    files = []

    def out(stem, ext, writer, value):
        name = f"{prefix}{stem}.{ext}"
        if record.output(prefix + stem, name, writer, value):
            files.append(name)

    out("outlet_fluid_temperature", "csv", write_series_csv, result.outlet_temperature)
    out("inlet_fluid_temperature", "csv", write_series_csv, result.inlet_temperature)
    if getattr(result, "peaks", None) is not None:
        out("peak_temperatures", "csv", write_peak_outlet_csv, result.peaks)
    if getattr(result, "flow_rate", None) is not None:
        out("flow_rate", "csv", write_series_csv, result.flow_rate)
    if soil and result.soil_field is not None:
        georef = (getattr(result, "metadata", None) or {}).get("georef")
        out("soil_field", "npz", functools.partial(write_soil_field_npz, georef=georef),
            result.soil_field)
    return files
