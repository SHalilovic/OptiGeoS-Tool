# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Configuration and results of a run of several coupled BHE systems.

Several plants on neighbouring plots share one ground: their fields interact,
so they are computed in one model (``optigeos_v2.multipop``, one population per
system).  Each system has its own BHE type and borehole radius, fluid, flow,
load, timeline and -- when it is optimized -- its own area, constraints and
goal.  The site is shared (the layers, T0, qGEO and the groundwater flow); each system
averages the layers down to its own depth, as in a calculation of that system alone, and
the terms between two systems use the layers down to the shallower of the two depths
(see :class:`MultiSystemConfig`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

import numpy as np

from ..errors import InputError
from ..i18n import ui_join, ui_text
from . import timestep
from .config import SECONDS_PER_HOUR, SolverOptions, add_note, check_new_fields, sensor_array
from .flow import FlowControl, flow_control_of
from .peaks import PeakLoads, checked_peaks
from .results import SimulationResult, SoilField

ROLES = ("sim", "opt")
GOALS = ("systemdesign", "length")


@dataclass
class SystemSpec:
    """One plant of a multi-system run (positions and areas in the run's common frame)."""

    index: int                         # plant number 1..3 (name, colour)
    name: str
    role: str                          # "sim" (fixed design) or "opt" (optimized)
    parameters: dict                   # nested parameters of this plant (bhe, fluid with the
                                       # system's total flow, constraints); its soil section is
                                       # MultiSystemConfig.soil with the layers averaged down to
                                       # this system's depth (``soil_depth``; without a profile
                                       # MultiSystemConfig.soil as it is)
    demand_w: np.ndarray               # ground load [W], + = extraction: 8760 hourly, 365 daily
                                       # or 12 monthly values, one year or every operating year
                                       # (8784 / 366 per leap year: 29 February is dropped)
    bhe_type: str = "2U"
    goal: str = "systemdesign"         # role "opt": "systemdesign" (L + positions) or "length"
    start_year: int = 0                # timeline start [years from the project start]
    operate_years: int = 10
    positions: Optional[np.ndarray] = None    # (n, 2): sim, goal "length"; system design: its start
                                       # layout (the pilots first; None: the run makes a random
                                       # one, scripts and the backend API)
    names: list = field(default_factory=list)  # borehole names (pilots first for an optimized layout)
    pilot_positions: Optional[np.ndarray] = None
    # system design: the convex cells of the start ``positions`` (shapely Polygons, same order;
    # None: their Voronoi cells, made at the start of the run), and how the start layout was
    # made ({"source", "mode", "beta", "seed", "computed", "notes", "note"}, as
    # OptimizationConfig.start_info)
    start_regions: Optional[list] = None
    start_info: Optional[dict] = None
    polygon: Any = None                # available area (shapely, common frame) or None
    n_boreholes: int = 0
    length: float = 100.0              # sim: borehole length; opt: start length [m]
    soil_constraint: bool = True       # soil limit at this plant's boundary (needs a polygon)
    sensor_xy: Optional[np.ndarray] = None  # (n, 2) saved sensor locations (common frame); None:
                                       # every MultiSystemConfig.boundary_sensor_spacing m on the
                                       # exterior of ``polygon``
    flat: Optional[dict] = None        # ready flat SI parameters (tests, validation): used as
                                       # they are instead of flattening ``parameters``
    dt_seconds: float = SECONDS_PER_HOUR   # the plant's time step setting [s]
    round_length: Optional[float] = None   # role "opt": the final length is rounded up to a
                                       # multiple of this step [m] (never above L_max); None: not
    notes: list = field(default_factory=list)  # set-up notes of this plant (a dropped 29 February);
                                       # MultiSystemConfig adds them to its metadata["notes"]
    # peak loads of a monthly ``demand_w`` (backend.models.peaks.PeakLoads, ground side, one
    # entry per value of ``demand_w``, tiled over the operating years like the load); None: no
    # peaks, and peaks without any peak become None.
    peaks: Optional[PeakLoads] = None
    # The fields after peaks were added later: pass them by keyword.
    # The depth [m] this system's soil is averaged down to during the run (MultiSystemConfig.
    # soil_profile): a simulated system its borehole length, an optimized one its reference
    # depth, else its start length; the final state of an optimization averages again down to
    # each system's own final length.  None: MultiSystemConfig.soil_average_depth (the legacy
    # common soil of all systems).
    soil_depth: Optional[float] = None
    # the fixed-spread flow of this system (backend.models.flow.FlowControl, or its to_dict;
    # None: the constant flow of ``parameters``); see SimulationConfig.flow_control
    flow_control: Optional["FlowControl"] = None
    # batch P1 (later units fill and use them; the defaults keep today's behaviour): where
    # T_min / T_max apply and the free-cooling check, as SimulationConfig
    # (backend.models.config.check_new_fields)
    fluid_reference: str = "outlet"
    free_cooling: Optional[dict] = None

    def _error(self, text) -> InputError:
        """An InputError with this system's name in front."""
        return InputError(ui_join(": ", [str(self.name), text]))

    def __post_init__(self):
        if self.role not in ROLES:
            raise self._error(ui_text("unknown role {role} (possible: simulated, optimized).")
                              .format(role=str(self.role)))
        if self.goal not in GOALS:
            raise self._error(ui_text("unknown optimization goal {goal} (possible: system design, "
                                      "length).").format(goal=str(self.goal)))
        self.flow_control = flow_control_of(self.flow_control)
        if self.soil_depth is not None:
            self.soil_depth = float(self.soil_depth)
            if not (np.isfinite(self.soil_depth) and self.soil_depth > 0.0):
                raise self._error(ui_text("the depth the soil is averaged down to must be greater "
                                          "than 0 m (is {depth} m).").format(
                    depth=str(self.soil_depth)))
        try:
            check_new_fields(self)
        except InputError as exc:
            raise self._error(exc.message) from None
        self.demand_w = np.asarray(self.demand_w, dtype=float).ravel()
        if self.positions is not None:
            self.positions = np.asarray(self.positions, dtype=float).reshape(-1, 2)
            if not self.n_boreholes:
                self.n_boreholes = len(self.positions)
        if self.pilot_positions is not None:
            self.pilot_positions = np.asarray(self.pilot_positions, dtype=float).reshape(-1, 2)
        if self.start_regions is not None:
            self.start_regions = list(getattr(self.start_regions, "geoms", self.start_regions))
            if self.positions is None or len(self.start_regions) != len(self.positions):
                raise self._error(ui_text("the initial layout is incomplete: every start position "
                                          "needs its cell. Compute the initial layout again in "
                                          "the system configuration."))
        self.sensor_xy = sensor_array(self.sensor_xy)
        if self.operate_years < 1:
            raise self._error(ui_text("the operating years must be at least 1 (is {years}).")
                              .format(years=str(self.operate_years)))
        if self.role == "sim" and self.positions is None:
            raise self._error(ui_text("a simulated BHE system needs borehole positions."))
        if self.role == "opt" and self.goal == "systemdesign" and self.polygon is None:
            raise self._error(ui_text("the system design needs an available area."))
        try:
            timestep.step_hours(self.dt_seconds)
            self.demand_w, note = timestep.drop_leap_day(self.demand_w, int(self.operate_years))
            if note and note not in self.notes:
                self.notes.append(note)
            hours, _covered = self.profile_resolution()
            self.peaks = checked_peaks(self.peaks, self.demand_w, hours)
        except ValueError as exc:
            # the name in front of the message, kept as it was made (a UiText stays one)
            raise self._error(exc.args[0] if exc.args and isinstance(exc.args[0], str)
                              else str(exc)) from None

    @property
    def designs_positions(self) -> bool:
        return self.role == "opt" and self.goal == "systemdesign"

    def profile_resolution(self) -> tuple:
        """``(hours per value, years covered)`` of the load (one year or every operating year)."""
        return timestep.profile_resolution(self.demand_w.size, int(self.operate_years))

    @property
    def setting_hours(self) -> int:
        """The plant's time step setting [h]."""
        return timestep.step_hours(self.dt_seconds)

    @property
    def step_hours(self) -> int:
        """The plant's own calculation step [h]: the coarser of setting and profile."""
        return timestep.calculation_step(self.setting_hours, self.profile_resolution()[0])


@dataclass
class MultiSystemConfig:
    """A simulation (all plants "sim") or optimization (any plant "opt") of coupled plants.

    The site is one: ``soil`` is the nested soil section of the site (T0, the
    groundwater flow and, with a layered ground, ``geothermal_profile``: the
    undisturbed temperature follows the layers).  With a layer table
    (``soil_profile``) each system averages λ, α and the gradient down to its own
    depth (:attr:`SystemSpec.soil_depth`), and the terms between two systems use
    the layers down to the shallower of the two depths; the λ and α of ``soil``
    (averaged down to the deepest system) are then only the fallback.  Without a
    table every system uses ``soil`` as it is.  Times are on one axis from the
    earliest start to the latest end; a plant carries zero load outside its own
    operating years.  The axis has the smallest calculation step of the plants
    (``step_hours``).
    """

    systems: list
    soil: Optional[dict]                # nested soil section of the site (see the class notes)
    georef: Optional[dict] = None       # the common metric frame -> lon/lat
    model: str = "coupled1d"            # one population per system (coupled 1D)
    soil_depth_mode: str = "moving"     # "moving" (mean of L/2), "start", "fixed", "argmax"
    soil_depth: float = 50.0            # [m], for "fixed"
    hull_constraint: bool = True        # total field on the convex hull of all areas
    hull_dt_max: Optional[float] = None # [K]; None: the smallest limit of the plants
    solver_options: SolverOptions = field(default_factory=SolverOptions)
    seed: int = 42
    boundary_sensor_spacing: float = 10.0
    compute_soil_field: bool = True
    plot_pad: float = 30.0              # [m] the soil map: every area and the boreholes' hull,
    plot_coarsity: float = 2.0          # this margin around them, on a grid of this spacing [m]
                                        # between the boreholes, rings around each (batch P2)
    max_map_points: int = 10000         # rings and grid together: the rings take at most half,
                                        # the grid is coarsened until at most the rest of the points
                                        # lie in the map (the points outside are not evaluated;
                                        # 2 500 before batch 12: a 2.5 m instead of a 5 m grid)
    knobs: dict = field(default_factory=dict)   # multipop resolution (n_seg, n_times, n_fine, n_quad_f)
    # one borehole's flow in the analytical BHE solution and the fluid term (since 2026-11-10;
    # "system"/"shared" are legacy, see optigeos_v2.multipop.multipop_setup.ModelBuilder)
    flow_convention: str = "per_borehole"
    # the layered ground (backend.models.soil_profile), set for every joint run with layers
    # (simulations included); None: ``soil`` as it is for every system.  ``soil_average_depth``
    # is the legacy common depth [m] ``soil`` was averaged down to: a system without its own
    # ``soil_depth`` uses it, and when no system has one the final state of a joint
    # optimization averages the layers again down to the deepest final length (as before
    # the soil and flow batch).  Batch P2: a profile with "aquifer" / "velocity" (groundwater
    # in the aquifer layers only) gives every system one velocity, v · the smallest aquifer
    # share over the systems' depths (multi_system_service._Setup)
    soil_profile: Optional[dict] = None
    soil_average_depth: Optional[float] = None
    name: str = "multi-system"
    metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        if not self.systems:
            raise InputError(ui_text("The joint calculation needs at least one BHE system."))
        if len({s.index for s in self.systems}) != len(self.systems):
            raise InputError(ui_text("Two BHE systems have the same number."))
        if self.metadata is None:
            self.metadata = {}
        for s in self.systems:          # a plant's set-up notes (a dropped 29 February)
            for note in getattr(s, "notes", None) or []:
                # the name in front, both kept language-neutral (backend.i18n.ui_join)
                add_note(self.metadata, ui_join(": ", [str(s.name), str(note)]))

    # --- what the live optimization window and the run manager read ---------
    @property
    def kind(self) -> str:
        return "optimization" if any(s.role == "opt" for s in self.systems) else "simulation"

    @property
    def mode(self) -> str:
        return "multi"

    @property
    def start_year(self) -> int:
        return int(min(s.start_year for s in self.systems))

    @property
    def years(self) -> int:
        return int(max(s.start_year + s.operate_years for s in self.systems) - self.start_year)

    @property
    def n_boreholes(self) -> int:
        return int(sum(s.n_boreholes for s in self.systems))

    @property
    def step_hours(self) -> int:
        """The step of the common time axis [h]: the smallest calculation step of the plants."""
        return timestep.common_step(s.step_hours for s in self.systems)

    @property
    def polygon(self):
        return None

    @property
    def pilot_positions(self):
        return None


@dataclass
class MultiSimulationResult:
    """Output of a multi-system simulation (also the final state of an optimization).

    ``systems`` holds one :class:`SimulationResult` per plant (its outlet and
    inlet series, NaN outside its operating years); ``soil_field`` is the shared
    ground map with every plant's boreholes.
    """

    systems: list                       # [SimulationResult], in config order
    indices: list                       # plant numbers, in config order
    names: list
    time_years: np.ndarray
    years: int
    start_year: int
    soil_field: Optional[SoilField] = None
    run_dir: Optional[str] = None
    runtime_seconds: Optional[float] = None
    metadata: dict = field(default_factory=dict)

    def system(self, index: int) -> Optional[SimulationResult]:
        for i, res in zip(self.indices, self.systems):
            if i == index:
                return res
        return None

    def to_summary(self) -> dict:
        return {
            "kind": "multi_simulation",
            "systems": [
                {"index": i, "name": n, **res.to_summary()}
                for i, n, res in zip(self.indices, self.names, self.systems)
            ],
            "years": self.years,
            "runtime_seconds": self.runtime_seconds,
        }


def nan_outside(series: np.ndarray, window: tuple) -> np.ndarray:
    """Copy of ``series`` with NaN outside ``[first, end)`` (an idle plant's outlet)."""
    out = np.array(series, dtype=float)
    first, end = window
    out[:first] = np.nan
    out[end:] = np.nan
    return out


class _NanAwareResult(SimulationResult):
    """SimulationResult whose KPIs ignore the idle (NaN) years of a plant.

    The series extremes count the finite values in the hours the pump runs
    (``SimulationResult._counted``: every hour with a constant flow; with a variable
    flow ``flow_rate`` is 0 in the idle years, too); ``min/max_mean_fluid_temperature``
    (the series and, with peak loads, every peak event) build on them.  The values are
    those of ``np.nanmin`` / ``np.nanmax`` with a constant flow.  (Before the soil and
    flow batch this class had its own NaN-aware extremes; the base class has them now.)"""


PlantSimulationResult = _NanAwareResult

__all__ = ["SystemSpec", "MultiSystemConfig", "MultiSimulationResult", "PlantSimulationResult",
           "nan_outside", "ROLES", "GOALS"]
