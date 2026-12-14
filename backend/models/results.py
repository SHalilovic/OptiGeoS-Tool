# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Result objects returned by the service layer.

These carry *raw arrays* (NumPy) plus derived KPIs.  Rendering is the GUI's job:
nothing here touches matplotlib.  ``to_summary()`` gives a JSON-friendly dict of
scalar KPIs suitable for the dashboard / report / run-manifest.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from . import fluid_reference as _fluid_reference


@dataclass
class SoilField:
    """A 2-D soil-temperature snapshot (for the heatmap tab), in one of two forms.

    A meshgrid (results before batch P2, and a map without the rings around the
    boreholes): ``xv``, ``yv`` and ``temp_grid`` are (ny, nx) over the bounding box of the
    map's region (the open area with its holes filled and the boreholes' hull, the
    visualization buffer around them); ``temp_grid`` is NaN at the points outside the
    region, which are not evaluated; ``triangles`` is None.

    Points (batch P2, item 4): ``xv``, ``yv`` and ``temp_grid`` are (N,), the points of
    the map in its region (a grid between the boreholes and rings around each of them),
    every value finite; ``triangles`` (M, 3) are indices into them, the triangles the map
    is drawn and read through.
    """

    xv: np.ndarray            # (ny, nx) meshgrid X, or (N,) points
    yv: np.ndarray            # (ny, nx) meshgrid Y, or (N,) points
    temp_grid: np.ndarray     # [°C] at mid-depth (z = L/2): (ny, nx), NaN outside, or (N,)
    positions: np.ndarray     # (Nb, 2) borehole coords
    t_soil_base: float        # undisturbed baseline soil temperature [°C] at z = L/2
    eval_time_index: int = -1
    # Scalars needed to reconstruct the depth (z) dependence of the field for a
    # 3-D view: {length, alpha, geo_gradient, t_surface, t_eval_seconds}.
    depth_model: dict = field(default_factory=dict)
    # (M, 3) indices into the points of a triangulated map (batch P2); None: a meshgrid
    triangles: Optional[np.ndarray] = None
    # the shapely region the triangles are masked to (batch P3: a result record keeps the
    # points and this region, not the triangles); None: a meshgrid, or not known
    region: Optional[object] = None


_PEAK_FLOAT_FIELDS = ("time_years", "load_w", "outlet", "inlet", "shift_h")
_PEAK_INT_FIELDS = ("kind", "month", "year", "hours")


@dataclass
class PeakResult:
    """The fluid temperatures at the peak loads of a run (batch 13), one entry per peak event.

    Every array has the shape (K,), events sorted by the end of their window:

    * ``time_years``: the end of the peak's window as entered [years, the frame of the
      result's ``time_years``] (batch T3: also on a joint run's common step, where the
      pulses are taken at this true end);
    * ``kind``: +1 heating peak, -1 cooling peak (``peaks.HEATING`` / ``peaks.COOLING``);
    * ``month`` (1..12, calendar month) and ``year`` (1.., the system's operating year);
    * ``hours``: the peak's duration [h]; ``load_w``: the ground load during the peak [W];
    * ``outlet`` / ``inlet``: the mean fluid temperatures at the end of the peak [°C];
    * ``shift_h``: how much earlier than the window end the run's monthly value is read on
      a joint run's common step [h] (negative: later; 0 on 1-h and monthly steps).  A
      peak whose window begins at its month start can then be approximate
      (``metadata["peak_step"]`` of the system's result, ``backend.services.peak_notes``).
    """

    time_years: np.ndarray
    kind: np.ndarray
    month: np.ndarray
    year: np.ndarray
    hours: np.ndarray
    load_w: np.ndarray
    outlet: np.ndarray
    inlet: np.ndarray
    shift_h: np.ndarray

    def __post_init__(self) -> None:
        for name in _PEAK_FLOAT_FIELDS:
            setattr(self, name, np.asarray(getattr(self, name), dtype=float).ravel())
        for name in _PEAK_INT_FIELDS:
            setattr(self, name, np.asarray(getattr(self, name)).astype(np.int64).ravel())
        sizes = {getattr(self, name).size for name in _PEAK_FLOAT_FIELDS + _PEAK_INT_FIELDS}
        if len(sizes) != 1:
            raise ValueError("PeakResult: all arrays need the same length")

    def __len__(self) -> int:
        return int(self.outlet.size)

    def _extreme(self, values: np.ndarray, lowest: bool) -> Optional[int]:
        finite = np.flatnonzero(np.isfinite(values))
        if not finite.size:
            return None
        pick = np.argmin(values[finite]) if lowest else np.argmax(values[finite])
        return int(finite[pick])

    @property
    def outlet_min(self) -> float:
        """The lowest outlet temperature at a peak [°C] (NaN ignored; NaN without one)."""
        k = self._extreme(self.outlet, True)
        return float("nan") if k is None else float(self.outlet[k])

    @property
    def outlet_max(self) -> float:
        """The highest outlet temperature at a peak [°C] (NaN ignored; NaN without one)."""
        k = self._extreme(self.outlet, False)
        return float("nan") if k is None else float(self.outlet[k])

    def checked(self, ref="outlet") -> np.ndarray:
        """The fluid temperature the limits apply to at every peak [°C] (batch P1, OW-01):
        ``outlet`` for "outlet", ``inlet`` for "inlet", their mean for "mean"
        (:func:`backend.models.fluid_reference.checked`)."""
        return np.asarray(_fluid_reference.checked(self.outlet, self.inlet, ref), dtype=float)

    def checked_min(self, ref="outlet") -> float:
        """The lowest :meth:`checked` temperature at a peak [°C] (NaN ignored; NaN without
        one); :attr:`outlet_min` for the outlet."""
        values = self.checked(ref)
        k = self._extreme(values, True)
        return float("nan") if k is None else float(values[k])

    def checked_max(self, ref="outlet") -> float:
        """The highest :meth:`checked` temperature at a peak [°C] (NaN ignored; NaN without
        one); :attr:`outlet_max` for the outlet."""
        values = self.checked(ref)
        k = self._extreme(values, False)
        return float("nan") if k is None else float(values[k])

    def event(self, k: int) -> dict:
        """Event ``k`` as plain numbers: ``{"index", "time_years", "kind", "month", "year",
        "hours", "load_w", "outlet", "inlet", "shift_h"}``."""
        k = int(k)
        out = {"index": k}
        for name in _PEAK_FLOAT_FIELDS:
            out[name] = float(getattr(self, name)[k])
        for name in _PEAK_INT_FIELDS:
            out[name] = int(getattr(self, name)[k])
        return out

    def at_min(self) -> Optional[dict]:
        """The event of :attr:`outlet_min` (:meth:`event`); None without a finite outlet."""
        k = self._extreme(self.outlet, True)
        return None if k is None else self.event(k)

    def at_max(self) -> Optional[dict]:
        """The event of :attr:`outlet_max` (:meth:`event`); None without a finite outlet."""
        k = self._extreme(self.outlet, False)
        return None if k is None else self.event(k)


@dataclass
class SimulationResult:
    """Output of :func:`run_simulation`.

    ``peaks`` (batch 13): the fluid temperatures at the peak loads of a monthly profile
    (:class:`PeakResult`); None without peaks.  ``min/max_mean_fluid_temperature`` are the
    design values: the extremes of the outlet series and, with peaks, of every peak event;
    ``min/max_outlet_series`` are the series alone (the same values without peaks).

    ``flow_rate`` (the soil and flow batch): the total mass flow of every step [kg/s] of a
    variable flow, 0 where the pump is off; None: a constant flow (the pump always runs).
    The series extremes count only the finite values of the steps the pump runs
    (:attr:`pump_on`, :meth:`_counted`): the temperatures of the other steps are shown but
    not checked against the limits.  With a constant flow they are the extremes of the
    finite values, as before.

    ``fluid_reference`` (batch P1, OW-01): where T_min / T_max apply ("outlet", "inlet" or
    "mean"; :mod:`backend.models.fluid_reference`).  ``checked_temperature`` is that fluid
    temperature (the outlet series itself for "outlet"), ``min/max_checked_series`` its
    extremes and ``min/max_checked_temperature`` the design values the limits are checked
    against (the series and, with peaks, every peak event, :meth:`PeakResult.checked`).
    With the outlet they are ``min/max_outlet_series`` / ``min/max_mean_fluid_temperature``
    bit for bit; those outlet properties keep their meaning for every reference.
    """

    time_years: np.ndarray            # (Nt,)
    inlet_temperature: np.ndarray     # (Nt,) [°C]
    outlet_temperature: np.ndarray    # (Nt,) [°C]

    positions: np.ndarray             # (Nb, 2)
    length: float                     # borehole length used [m]
    years: int
    n_boreholes: int

    soil_field: Optional[SoilField] = None
    run_dir: Optional[str] = None
    runtime_seconds: Optional[float] = None
    metadata: dict = field(default_factory=dict)
    # length of one value of the series [h] (1 h, or a coarser calculation step)
    step_hours: float = 1.0
    # fluid temperatures at the peak loads (see the class notes)
    peaks: Optional[PeakResult] = None
    # the fields after peaks were added later: pass them by keyword.
    # total mass flow per step [kg/s] of a variable flow, 0 = pump off; None: constant flow
    flow_rate: Optional[np.ndarray] = None
    # where T_min / T_max apply (batch P1): "outlet" (default), "inlet" or "mean"
    fluid_reference: str = "outlet"

    # --- the steps that count (the pump runs) ---
    @property
    def pump_on(self) -> np.ndarray:
        """(Nt,) bool: the pump runs in this step (every step with a constant flow)."""
        n = int(np.size(self.outlet_temperature))
        if self.flow_rate is None:
            return np.ones(n, dtype=bool)
        on = np.asarray(self.flow_rate, dtype=float).ravel() > 0.0
        if on.size != n:   # not one series: every step counts
            return np.ones(n, dtype=bool)
        return on

    def _counted(self, series) -> np.ndarray:
        """The values of ``series`` that count for the extremes: finite, pump on."""
        values = np.asarray(series, dtype=float).ravel()
        on = self.pump_on
        keep = np.isfinite(values)
        if on.size == values.size:
            keep &= on
        return values[keep]

    def _series_extreme(self, series, lowest: bool) -> float:
        values = self._counted(series)
        if not values.size:
            return float("nan")
        return float(np.min(values) if lowest else np.max(values))

    # --- KPIs (requirements: min/max mean fluid temp) ---
    @property
    def min_outlet_series(self) -> float:
        """The lowest value of the outlet series [°C] (without the peak events; the finite
        values of the steps the pump runs)."""
        return self._series_extreme(self.outlet_temperature, True)

    @property
    def max_outlet_series(self) -> float:
        """The highest value of the outlet series [°C] (without the peak events; the finite
        values of the steps the pump runs)."""
        return self._series_extreme(self.outlet_temperature, False)

    @property
    def min_inlet_series(self) -> float:
        """The lowest borehole inlet temperature [°C] (the finite values of the steps the pump
        runs; NaN without one)."""
        return self._series_extreme(self.inlet_temperature, True)

    @property
    def max_inlet_series(self) -> float:
        """The highest borehole inlet temperature [°C] (the finite values of the steps the
        pump runs; NaN without one)."""
        return self._series_extreme(self.inlet_temperature, False)

    @property
    def min_mean_fluid_temperature(self) -> float:
        """The design minimum of the outlet [°C]: the series and every peak event."""
        value = self.min_outlet_series
        if self.peaks is not None:
            peak = self.peaks.outlet_min
            if peak < value:  # NaN (no finite event) never wins
                value = peak
        return value

    @property
    def max_mean_fluid_temperature(self) -> float:
        """The design maximum of the outlet [°C]: the series and every peak event."""
        value = self.max_outlet_series
        if self.peaks is not None:
            peak = self.peaks.outlet_max
            if peak > value:
                value = peak
        return value

    # --- the fluid temperature the limits apply to (batch P1, OW-01) ---
    @property
    def reference(self) -> str:
        """:attr:`fluid_reference` normalised ("outlet" for None or an unknown value)."""
        return _fluid_reference.normalise(self.fluid_reference)

    @property
    def checked_temperature(self) -> np.ndarray:
        """(Nt,) the fluid temperature the limits apply to [°C]: the outlet series for
        "outlet", the inlet series for "inlet", their mean for "mean"."""
        return _fluid_reference.checked(self.outlet_temperature, self.inlet_temperature,
                                        self.reference)

    @property
    def min_checked_series(self) -> float:
        """The lowest value of :attr:`checked_temperature` [°C] (without the peak events; the
        finite values of the steps the pump runs)."""
        return self._series_extreme(self.checked_temperature, True)

    @property
    def max_checked_series(self) -> float:
        """The highest value of :attr:`checked_temperature` [°C] (without the peak events; the
        finite values of the steps the pump runs)."""
        return self._series_extreme(self.checked_temperature, False)

    @property
    def min_checked_temperature(self) -> float:
        """The design minimum of the checked temperature [°C]: the series and every peak
        event (:attr:`min_mean_fluid_temperature` for the outlet)."""
        value = self.min_checked_series
        if self.peaks is not None:
            peak = self.peaks.checked_min(self.reference)
            if peak < value:  # NaN (no finite event) never wins
                value = peak
        return value

    @property
    def max_checked_temperature(self) -> float:
        """The design maximum of the checked temperature [°C]: the series and every peak
        event (:attr:`max_mean_fluid_temperature` for the outlet)."""
        value = self.max_checked_series
        if self.peaks is not None:
            peak = self.peaks.checked_max(self.reference)
            if peak > value:
                value = peak
        return value

    @property
    def steps_per_year(self) -> int:
        """Values of the series in one year (8760 at 1 h)."""
        return max(1, int(round(8760 / float(self.step_hours or 1.0))))

    @property
    def final_year_outlet(self) -> np.ndarray:
        return self.outlet_temperature[-self.steps_per_year:]

    def to_summary(self) -> dict:
        out = {
            "kind": "simulation",
            "n_boreholes": self.n_boreholes,
            "length_m": self.length,
            "years": self.years,
            "step_hours": self.step_hours,
            "min_mean_fluid_temperature_C": self.min_mean_fluid_temperature,
            "max_mean_fluid_temperature_C": self.max_mean_fluid_temperature,
            "runtime_seconds": self.runtime_seconds,
        }
        if self.peaks is not None:
            out["min_outlet_series_C"] = self.min_outlet_series
            out["max_outlet_series_C"] = self.max_outlet_series
            out["n_peaks"] = len(self.peaks)
        if self.reference != _fluid_reference.DEFAULT:
            # where the limits apply and that temperature's design values (batch P1; left
            # out for the outlet, whose values are the ones above)
            out["fluid_reference"] = self.reference
            out["min_checked_temperature_C"] = self.min_checked_temperature
            out["max_checked_temperature_C"] = self.max_checked_temperature
        flow = (self.metadata or {}).get("flow")
        if isinstance(flow, dict) and flow.get("mode") == "variable":
            share = flow.get("pump_on_share")
            if share is None:
                share = float(np.mean(self.pump_on)) if np.size(self.outlet_temperature) else None
            out["flow_mode"] = "variable"
            out["pump_on_share"] = share
        return out


@dataclass
class FinalSimulationResult:
    """Output of a "final_simulation" job (:func:`run_final_simulation`).

    The simulation of a finished optimization's final design, run as a job of
    its own; ``attach_final_simulation`` applies it to the optimization result.
    ``status`` is "done", "cancelled" or "failed" (``optimization_service.SIM_*``);
    ``note`` says why there is no simulation, or that its record in the run
    folder is incomplete.  ``verdict`` is the limit check of the optimization
    with this simulation (``success``, ``message``, ``violations``,
    ``final_readings``: what ``attach_final_simulation`` gives), ``files`` what
    was written into ``<run_dir>/final_simulation/`` and ``record_error`` the
    first file that could not be written (``attach_final_simulation(...,
    record_error=...)`` puts it into the optimization result).
    ``manifest_updated`` says whether the run folder's ``manifest.json`` got the
    final simulation, ``manifest_error`` why not.
    """

    simulation: Optional[SimulationResult]
    status: str
    note: Optional[str] = None
    run_dir: Optional[str] = None     # the optimization's run folder
    runtime_seconds: Optional[float] = None
    verdict: Optional[dict] = None
    files: list = field(default_factory=list)
    record_error: Optional[str] = None
    manifest_updated: bool = False
    manifest_error: Optional[str] = None

    def to_summary(self) -> dict:
        out = {"kind": "final_simulation", "status": self.status, "note": self.note,
               "runtime_seconds": self.runtime_seconds}
        if self.simulation is not None:
            out["simulation"] = self.simulation.to_summary()
        if self.verdict is not None:
            out["verdict"] = {k: self.verdict.get(k) for k in ("success", "message", "violations")}
        if self.record_error:
            out["record_error"] = self.record_error
        return out


@dataclass
class OptimizationResult:
    """Output of :func:`run_optimization`."""

    optimal_length: float             # [m]
    optimal_positions: np.ndarray     # (Nb, 2)
    success: bool
    message: str
    n_iterations: int
    n_boreholes: int

    # Convergence trace (one entry per recorded iteration)
    length_history: np.ndarray = field(default_factory=lambda: np.empty(0))
    objective_history: np.ndarray = field(default_factory=lambda: np.empty(0))

    final_soil_field: Optional[SoilField] = None
    run_dir: Optional[str] = None
    runtime_seconds: Optional[float] = None
    raw_result: object = None         # the SciPy OptimizeResult (opaque)
    metadata: dict = field(default_factory=dict)

    def to_summary(self) -> dict:
        return {
            "kind": "optimization",
            "success": self.success,
            "message": self.message,
            "n_boreholes": self.n_boreholes,
            "optimal_length_m": self.optimal_length,
            "n_iterations": self.n_iterations,
            "runtime_seconds": self.runtime_seconds,
        }
