# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed configuration objects passed from the GUI into the service layer.

These are deliberately *transport* objects: plain data, no compute.  The GUI
builds one of these (via widgets + :mod:`backend.adapters.params_builder`) and
hands it to :func:`backend.services.simulation_service.run_simulation` or
:func:`backend.services.optimization_service.run_optimization`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np

from . import timestep
from ..errors import InputError
from ..i18n import ui_text
from .flow import FlowControl, flow_control_of
from .peaks import PeakLoads, checked_peaks

HOURS_IN_YEAR = 8760
SECONDS_PER_HOUR = 3600.0

#: where the fluid limits T_min / T_max apply (batch P1, OW-01; the behaviour comes with
#: ``backend.models.fluid_reference``): "outlet" = BHE outlet (heat pump inlet; the default,
#: as before), "inlet" = BHE inlet (heat pump outlet), "mean" = mean fluid temperature
FLUID_REFERENCES = ("outlet", "inlet", "mean")
#: the modes of passive (free) cooling of ``free_cooling["mode"]``
FREE_COOLING_MODES = ("passive", "mixed")


def _whole_number(value) -> bool:
    """``value`` is a whole number (an int, or a float without a fraction; not a bool)."""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, np.integer)):
        return True
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    return bool(np.isfinite(number) and number.is_integer())


def check_new_fields(cfg) -> None:
    """The cheap type checks of the fields of batch P1 (``fluid_reference``,
    ``free_cooling``: those ``cfg`` has), raising :class:`~backend.errors.InputError`; the
    values are kept as they are.

    Contracts (the behaviour comes with later units):

    * ``fluid_reference``: one of :data:`FLUID_REFERENCES` (default "outlet").
    * ``free_cooling``: None, or ``{"limit_c": float, "mode": "passive" | "mixed",
      "share_entered": float or None, "cooling_w": array of the building's cooling power
      [W] >= 0 per time step, the same length as the load}``.
    """
    ref = getattr(cfg, "fluid_reference", "outlet")
    if ref not in FLUID_REFERENCES:
        raise InputError(ui_text("The fluid limits apply to an unknown point {value} (possible: "
                                 "outlet, inlet, mean).").format(value=str(ref)))
    cooling = getattr(cfg, "free_cooling", None)
    if cooling is not None:
        if not isinstance(cooling, dict):
            raise InputError(ui_text("The free-cooling settings cannot be read."))
        mode = cooling.get("mode", "passive")
        try:
            limit = float(cooling.get("limit_c"))
        except (TypeError, ValueError):
            limit = float("nan")
        if mode not in FREE_COOLING_MODES or not np.isfinite(limit):
            raise InputError(ui_text("The free-cooling settings are not valid (mode {mode}, "
                                     "temperature {limit}).").format(
                mode=str(mode), limit=str(cooling.get("limit_c"))))


def add_note(metadata: dict, note: str) -> None:
    """Add ``note`` to the set-up notes ``metadata["notes"]`` (once; the GUI's list is kept)."""
    notes = metadata.get("notes")
    if notes is None:
        metadata["notes"] = notes = []
    elif not isinstance(notes, list):
        metadata["notes"] = notes = list(notes)
    if note not in notes:
        notes.append(note)


def sensor_array(xy) -> Optional[np.ndarray]:
    """Saved soil sensor locations as an (N, 2) array; None when none are given (the run
    places them every ``boundary_sensor_spacing`` m on the area boundary)."""
    if xy is None:
        return None
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    return xy if len(xy) else None


class _TimeSteps:
    """Calculation step and load series of a config (see :mod:`backend.models.timestep`).

    ``dt_seconds`` is the plant's time step setting; the step the run uses is
    the coarser of it and the resolution of ``demand_w`` (``step_hours``).
    """

    def _profile_years(self) -> int:
        """Years a profile over the whole run must cover (the operating years)."""
        return int(self.years)

    def _drop_leap_day(self) -> None:
        """A leap-year profile (8784 hourly or 366 daily values per year) loses 29 February.

        The note joins the set-up notes (``metadata["notes"]``).  The GUI's
        builders drop the day themselves (with the note next to the load profile's).
        """
        self.demand_w, note = timestep.drop_leap_day(self.demand_w, self._profile_years())
        if note:
            if self.metadata is None:
                self.metadata = {}
            add_note(self.metadata, note)

    def _check_time_step(self) -> None:
        timestep.step_hours(self.dt_seconds)          # an allowed step, or ValueError
        self.profile_resolution()                     # whole years of load, or ValueError

    def _check_peaks(self) -> None:
        """``peaks`` without any peak becomes None; with peaks the profile must be monthly
        with one value per entry (else ValueError, :func:`peaks.checked_peaks`)."""
        if self.peaks is not None:
            self.peaks = checked_peaks(self.peaks, self.demand_w, self.profile_resolution()[0])

    def profile_resolution(self) -> tuple:
        """``(hours per value, years covered)`` of ``demand_w``."""
        hours, covered = timestep.profile_resolution(self.demand_w.size, self._profile_years())
        if not self.tile_demand and covered != int(self.years):
            raise ValueError(ui_text("Load profile with {n} values does not cover all {years} years "
                                     "(tile_demand=False).").format(
                n=self.demand_w.size, years=int(self.years)))
        return hours, covered

    @property
    def setting_hours(self) -> int:
        """The time step setting [h]."""
        return timestep.step_hours(self.dt_seconds)

    @property
    def step_hours(self) -> int:
        """The step the run is calculated at [h]: the coarser of setting and profile."""
        return timestep.calculation_step(self.setting_hours, self.profile_resolution()[0])

    @property
    def step_seconds(self) -> float:
        return float(self.step_hours) * SECONDS_PER_HOUR

    @property
    def steps_per_year(self) -> int:
        return timestep.steps_per_year(self.step_hours)

    def _base_demand(self) -> tuple:
        """``(series on the step, years covered)``: the profile averaged onto the step."""
        hours, covered = self.profile_resolution()
        return timestep.to_step(self.demand_w, hours, self.step_hours), covered

    def build_time_seconds(self, n_steps: int) -> np.ndarray:
        """End time of each step [s]: ``step, 2 step, ...``."""
        return np.arange(1, n_steps + 1) * self.step_seconds


# Default iteration limit of the computation core (optigeos_v2.nlp.DEFAULT_OPTIONS["scipy"]
# ["maxiter"]); kept here so the GUI can show it without importing scipy.  The stage-check
# script verifies that the two agree.
CORE_DEFAULT_MAXITER = 150

# Default convergence thresholds of the optimization settings [m] (a blank field, or a
# project saved without them): the run stops before its iteration limit once the
# length changes by less than DEFAULT_STOP_LENGTH and no borehole moves more than
# DEFAULT_STOP_POSITION (see SolverOptions.stop_length).
DEFAULT_STOP_LENGTH = 0.5
DEFAULT_STOP_POSITION = 0.1


@dataclass
class SolverOptions:
    """Options forwarded to SciPy's ``trust-constr`` optimizer.

    ``stop_length`` / ``stop_position`` [m] are the convergence thresholds of the
    tool (not SciPy options, so never in :meth:`as_dict`: trust-constr rejects an
    unknown option): a run stops before ``maxiter`` after two successive accepted
    iterations in which every optimized length changed by less than
    ``stop_length`` and no borehole moved more than ``stop_position``, when the
    design keeps every limit (0.02 K, the cells within 1 mm).  The length search
    of a single plant stops once the length is known to within ``stop_length``.
    None or 0 in either: no early stop (the default, so scripts keep the plain
    SciPy behaviour; the app sets them from the optimization settings).
    """

    verbose: int = 2
    gtol: float = 1e-4
    xtol: float = 1e-4
    barrier_tol: float = 1e-8
    maxiter: Optional[int] = None
    stop_length: Optional[float] = None
    stop_position: Optional[float] = None

    def as_dict(self) -> dict:
        opts: dict[str, Any] = {
            "verbose": self.verbose,
            "gtol": self.gtol,
            "xtol": self.xtol,
            "barrier_tol": self.barrier_tol,
        }
        if self.maxiter is not None:
            opts["maxiter"] = self.maxiter
        return opts

    def stops_early(self) -> bool:
        """Both convergence thresholds are set (> 0): the run may stop before ``maxiter``."""
        return all(v is not None and float(v) > 0.0 for v in (self.stop_length, self.stop_position))

    def stop_dict(self) -> dict:
        """The convergence thresholds for the manifest [m] and whether they apply."""
        return {"stop_length": None if self.stop_length is None else float(self.stop_length),
                "stop_position": None if self.stop_position is None else float(self.stop_position),
                "active": self.stops_early()}


@dataclass
class SimulationConfig(_TimeSteps):
    """Everything needed to run a single BHE-field simulation.

    Attributes
    ----------
    parameters:
        Nested ``parameters.yaml`` schema dict (``fluid`` / ``bhe`` / ``soil``
        sections, values as Pint unit strings, e.g. ``"38 degC"``).  This is the
        exact structure consumed by ``optigeos_v2.src.helpers.load_parameters``:
        the service converts it with that loader
        (``params_builder.flatten_parameters``), so the units are converted
        exactly as in the computation core; with a run store it also writes a
        copy (``parameters.yaml``) into the run folder, which the run never
        reads back.
    positions:
        ``(Nb, 2)`` array of borehole x/y coordinates [m].
    demand_w:
        Thermal load time series in Watts: 8760 hourly, 365 daily or 12 monthly
        values for one year (tiled over the operating years when ``tile_demand``
        is True) or for every operating year.  Without ``tile_demand`` it is the
        full series over ``years``.  A leap-year profile (8784 hourly or 366 daily
        values per year) loses 29 February here, with a note in ``metadata["notes"]``.
    dt_seconds:
        The plant's time step setting [s] (``timestep.STEP_HOURS``); the run is
        calculated at the coarser of it and the profile (``step_hours``).
    map_area:
        Shapely (Multi)Polygon of the plant's open area in the frame of
        ``positions`` (None: no area).  The soil map covers it (holes filled) and
        the boreholes' convex hull, ``plot_pad`` m around both; it is NaN outside.
        Display only: it is set whatever the soil limit and wherever the boreholes lie.
    max_map_points:
        Budget of the soil map, the rings around the boreholes and the grid between them
        together (batch P2, ``simulation_service.map_points``): the rings take at most
        half of it, and the grid is coarsened from ``plot_coarsity`` until at most the
        rest of the points lie in the map's region and its bounding box has at most ten
        times as many cells (a run note says so).
    check_limits:
        Judge the result against ``parameters["constraints"]`` (``T_min`` /
        ``T_max`` on the outlet, and ``Delta_T_max_border`` when
        ``boundary_polygon`` is set).  A simulation only checks: the result gets
        ``metadata["limits"]``, ``["final_readings"]`` and ``["violations"]``.
    boundary_polygon:
        Shapely (Multi)Polygon of the plant's area in the frame of ``positions``.
        When set, the soil ΔT on its exterior (sensors every
        ``boundary_sensor_spacing`` m) is read at z = ``boundary_depth`` (None:
        L/2; the uniform model always reads at L/2) at the end of the plant's own
        operation (``metadata["boundary_dt"]``, the depth in ``metadata["z_soil"]``).
    sensor_xy:
        (N, 2) saved sensor locations in the frame of ``positions``; with
        ``boundary_polygon`` set they replace the sensors on its exterior.
    peaks:
        Peak loads of a monthly profile (:class:`backend.models.peaks.PeakLoads`, ground
        side, one entry per value of ``demand_w``); None: no peaks.  Peaks without any
        peak become None; with peaks the profile must be monthly (else ValueError).
        :meth:`build_full_peaks` gives them over the run like :meth:`build_full_demand`.
    boundary_depth:
        z [m] of the soil reading at the boundary (the final check of an optimization
        reads at the depth the optimization used); None: L/2.
    flow_control:
        The fixed-spread flow of the plant (:class:`backend.models.flow.FlowControl`, or
        its ``to_dict``); None: the constant flow of ``parameters``.  With
        ``flow_control.variable`` and an hourly profile on a 1-h step the pump holds the
        spread every hour (``backend.services.flow_control``).
    """

    parameters: dict
    positions: np.ndarray
    demand_w: np.ndarray

    years: int = 20
    start_year: int = 0
    # Years this plant actually runs. The rest of ``years`` is idle (load 0)
    # so it can stop before the shared timeline ends. None means it runs the
    # whole period. Start year is not affected.
    operate_years: int | None = None
    tile_demand: bool = True
    dt_seconds: float = SECONDS_PER_HOUR

    bhe_type: str = "2U"          # "1U", "2U", "CXA" or "CXC"
    # optigeos_v2 field model: "coupled1d" (default: load varies with depth, one
    # profile for all boreholes), "coupled2d" (one profile per borehole, slower)
    # or "uniform" (uniform flux, the old v1 physics)
    model: str = "coupled1d"
    output_celsius: bool = True

    # Soil-temperature heatmap (optional, expensive on fine meshes): the boreholes
    # and ``map_area`` with ``plot_pad`` [m] around them, grid spacing ``plot_coarsity`` [m]
    # between the boreholes, rings of points around each of them (batch P2)
    compute_soil_field: bool = True
    plot_pad: float = 50.0
    plot_coarsity: float = 0.5
    map_area: Any = None
    max_map_points: int = 20000

    name: str = "simulation"
    metadata: dict = field(default_factory=dict)

    # Limits: checked only (see the class notes); the final simulation of an
    # optimization leaves them off (the optimization judges it)
    check_limits: bool = False
    boundary_polygon: Any = None
    boundary_sensor_spacing: float = 10.0
    sensor_xy: Any = None

    # peak loads of a monthly profile (see the class notes)
    peaks: Optional[PeakLoads] = None
    # the fields after peaks were added later: pass them by keyword (see the class notes)
    boundary_depth: Optional[float] = None
    flow_control: Optional["FlowControl"] = None
    # batch P1 (later units fill and use them; the defaults keep today's behaviour), see
    # check_new_fields: where T_min / T_max apply ("outlet", "inlet", "mean") and the check
    # of passive (free) cooling {"limit_c", "mode", "share_entered", "cooling_w"}
    fluid_reference: str = "outlet"
    free_cooling: Optional[dict] = None

    def __post_init__(self) -> None:
        self.positions = np.asarray(self.positions, dtype=float).reshape(-1, 2)
        self.demand_w = np.asarray(self.demand_w, dtype=float).ravel()
        self.sensor_xy = sensor_array(self.sensor_xy)
        self.flow_control = flow_control_of(self.flow_control)
        if self.boundary_depth is not None:
            self.boundary_depth = float(self.boundary_depth)
            if not (np.isfinite(self.boundary_depth) and self.boundary_depth >= 0.0):
                raise InputError(ui_text("The depth of the soil reading at the property boundary "
                                         "must be 0 m or more (is {depth} m).").format(
                    depth=str(self.boundary_depth)))
        if self.bhe_type not in ("1U", "2U"):
            raise InputError(ui_text("The borehole type {bhe_type} cannot be simulated "
                                     "(possible: 1U, 2U).").format(bhe_type=str(self.bhe_type)))
        if not _whole_number(self.years) or self.years < 1:
            raise InputError(ui_text("The number of years must be a whole number of at least 1 "
                                     "(is {years}).").format(years=str(self.years)))
        if self.positions.shape[0] < 1:
            raise InputError(ui_text("The simulation needs at least one borehole position."))
        check_new_fields(self)
        self._drop_leap_day()
        self._check_time_step()
        self._check_peaks()

    @property
    def n_boreholes(self) -> int:
        return int(self.positions.shape[0])

    def _operate(self) -> int:
        operate = self.years if self.operate_years is None else int(self.operate_years)
        return max(1, min(operate, int(self.years)))

    @property
    def operate_steps(self) -> int:
        """Steps from the start of the run to the end of the plant's own operation."""
        return self._operate() * self.steps_per_year

    def _profile_years(self) -> int:
        return self._operate() if self.tile_demand else int(self.years)

    def build_full_demand(self) -> np.ndarray:
        """Return the full-length demand series on the calculation step.

        A one-year profile is tiled over the operating years, a profile over
        every operating year is used as it is.  When operate_years is shorter
        than years, the plant runs for operate_years and the remaining years of
        the shared period are zero.
        """
        base, covered = self._base_demand()
        if not self.tile_demand:
            return base
        operate = self._operate()
        active = np.tile(base, operate) if covered == 1 else base
        idle_years = int(self.years) - operate
        if idle_years <= 0:
            return active
        idle = np.zeros(self.steps_per_year * idle_years, dtype=float)
        return np.concatenate([active, idle])

    def build_full_peaks(self) -> Optional[PeakLoads]:
        """The peak loads over the run, one entry per month of :meth:`build_full_demand`
        (None without peaks): a one-year table tiled over the operating years, then
        months without a peak for the idle years; as they are without ``tile_demand``."""
        if self.peaks is None:
            return None
        _hours, covered = self.profile_resolution()
        if not self.tile_demand:
            return self.peaks
        operate = self._operate()
        active = self.peaks.tiled(operate) if covered == 1 else self.peaks
        idle_years = int(self.years) - operate
        if idle_years <= 0:
            return active
        return active.padded(12 * idle_years)

@dataclass
class OptimizationConfig(_TimeSteps):
    """Everything needed to run a coupled length + position optimization.
    The optimizer minimizes borehole length subject to fluid-temperature,
    soil-ΔT-at-boundary and spatial (min-distance) constraints.  The constraint
    bounds live inside ``parameters['constraints']`` (T_min/T_max, d_min,
    Delta_T_max_border, L_min/L_max).
    """
    parameters: dict              # must include a 'constraints' section
    polygon: Any                  # shapely (Multi)Polygon of the available area
    demand_w: np.ndarray
    n_boreholes: int

    years: int = 20
    # Own operating clock. Year 1 is the first year of this plant.
    # The solver still receives elapsed hours from that first hour.
    start_year: int = 1
    tile_demand: bool = True
    # the plant's time step setting [s]; the run uses the coarser of it and the
    # profile resolution (``step_hours``)
    dt_seconds: float = SECONDS_PER_HOUR

    bhe_type: str = "2U"          # borehole type of the plant (1U, 2U, CXA, CXC)
    initial_length: float = 90.0       # x0 length guess [m]
    boundary_sensor_spacing: float = 10.0  # eval_xy discretization [m]
    # (N, 2) saved sensor locations in the frame of ``polygon``; None: every
    # ``boundary_sensor_spacing`` m on the exterior of the area
    sensor_xy: Any = None
    seed: int = 42

    # optigeos_v2 field model: "coupled1d" (default), "coupled2d" or "uniform"
    model: str = "coupled1d"
    # depth of the soil constraint at the property boundary:
    #   "moving" -- L/2 of the current length (follows the length, default)
    #   "start"  -- L/2 of the start length, then fixed
    #   "fixed"  -- ``soil_depth`` metres below the surface
    #   "argmax" -- the depth of the largest temperature change at each sensor
    soil_depth_mode: str = "moving"
    soil_depth: float = 50.0

    # "systemdesign" = optimize positions + length (coupled);
    # "length"       = optimize only the borehole length for fixed positions.
    mode: str = "systemdesign"
    fixed_positions: Any = None    # (Nb,2) metric positions used in "length" mode
    # (k,2) metric pilot positions (polygon frame) kept fixed in "systemdesign" mode;
    # they are the first k of the optimal positions.
    pilot_positions: Any = None
    # The start layout of a "systemdesign" (polygon frame), made before the run in the
    # plant configuration (backend.layout.start_layout): (Nb, 2) positions, the pilots
    # first (the run then has n_boreholes = Nb), and their Nb convex cells (shapely
    # Polygons, same order; None: the Voronoi cells of the positions, made at the start
    # of the run).  None (scripts, the backend API): the run makes its own random start
    # layout (flow-biased CVT, ``seed``), as before batch 7.  "length" mode without
    # ``fixed_positions`` takes them as its positions.
    start_positions: Any = None
    start_regions: Any = None
    # how the start layout was made, for the run notes and the manifest:
    # {"source": "stored" | "table, outdated", "mode", "beta", "seed", "computed",
    #  "notes": [notes of its computation], "note": a run note (outdated layout)}
    start_info: Optional[dict] = None

    solver_options: SolverOptions = field(default_factory=SolverOptions)

    # Live-telemetry heatmap cadence (0 disables field computation in callback)
    plot_every: int = 20
    # Soil map of the simulation of the final design (run_optimization simulates
    # it at the end): on/off, margin around the boreholes and the area [m] and grid
    # spacing [m], as in SimulationConfig (its map_area is ``polygon``), and the
    # map's point budget (SimulationConfig.max_map_points)
    compute_soil_field: bool = True
    plot_pad: float = 50.0
    plot_coarsity: float = 0.5
    max_map_points: int = 20000

    # The layered ground (backend.models.soil_profile: {"layers": [[bottom m, λ, cᵥ MJ/(m³·K)],
    # ...], "heat_flow": qGEO W/m² or None}) and the depth [m] the soil of ``parameters`` was
    # averaged down to for the optimization (the reference depth, else the start length).
    # With both set, the simulation of the final design averages the layers again down to
    # the final length (results and run folder keep both depths); None: the soil of
    # ``parameters`` as it is (scripts, the backend API).  Batch P2: with groundwater in the
    # aquifer layers only the profile also has "aquifer" (a mark per layer) and "velocity"
    # (v m/s); the advection is then v_eff = v · h_aq / L at each depth L.
    soil_profile: Optional[dict] = None
    soil_average_depth: Optional[float] = None
    # the final length is rounded up to a multiple of this step [m] before the simulation of
    # the final design (never above L_max); None or 0: not rounded
    round_length: Optional[float] = None

    name: str = "optimization"
    metadata: dict = field(default_factory=dict)

    # peak loads of a monthly profile (backend.models.peaks.PeakLoads, ground side, one entry
    # per value of ``demand_w``; None: no peaks; see SimulationConfig)
    peaks: Optional[PeakLoads] = None
    # the fields after peaks were added later: pass them by keyword.
    # The fixed-spread flow of the plant (backend.models.flow.FlowControl, or its to_dict;
    # None: the constant flow of ``parameters``).  The optimizer always uses the constant
    # design flow; with ``flow_control.variable`` the length correction and the simulation of
    # the final design use the variable flow (hourly profiles on a 1-h step only).
    flow_control: Optional["FlowControl"] = None
    # batch P1 (see SimulationConfig): where T_min / T_max apply
    fluid_reference: str = "outlet"

    def __post_init__(self) -> None:
        self.demand_w = np.asarray(self.demand_w, dtype=float).ravel()
        self.sensor_xy = sensor_array(self.sensor_xy)
        self.flow_control = flow_control_of(self.flow_control)
        if self.start_positions is not None:
            self.start_positions = np.asarray(self.start_positions, dtype=float).reshape(-1, 2)
            if self.start_regions is not None:
                self.start_regions = list(getattr(self.start_regions, "geoms", self.start_regions))
                if len(self.start_regions) != len(self.start_positions):
                    raise InputError(ui_text("The initial layout is incomplete: every start "
                                             "position needs its cell. Compute the initial layout "
                                             "again in the system configuration."))
        if not _whole_number(self.n_boreholes) or self.n_boreholes < 1:
            raise InputError(ui_text("The number of boreholes must be a whole number of at least "
                                     "1 (is {n}).").format(n=str(self.n_boreholes)))
        if not _whole_number(self.years) or self.years < 1:
            raise InputError(ui_text("The number of years must be a whole number of at least 1 "
                                     "(is {years}).").format(years=str(self.years)))
        if "constraints" not in self.parameters:
            raise InputError(ui_text("The optimization needs its limits (T_min, T_max, BHE "
                                     "distance, ground ΔT at the property boundary, min. and "
                                     "max. depth)."))
        check_new_fields(self)
        self._drop_leap_day()
        self._check_time_step()
        self._check_peaks()

    def build_full_demand(self) -> np.ndarray:
        """The demand over the own operating years on the calculation step."""
        base, covered = self._base_demand()
        if self.tile_demand and covered == 1:
            return np.tile(base, self.years)
        return base

    def build_full_peaks(self) -> Optional[PeakLoads]:
        """The peak loads over the own operating years, one entry per month of
        :meth:`build_full_demand` (None without peaks)."""
        if self.peaks is None:
            return None
        _hours, covered = self.profile_resolution()
        if self.tile_demand and covered == 1:
            return self.peaks.tiled(self.years)
        return self.peaks

    @property
    def end_year(self) -> int:
        """Last own operating year. Dauer 10 runs from year 1 through year 10."""
        return int(self.start_year) + int(self.years) - 1
