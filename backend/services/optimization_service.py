# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Optimization of one borehole field on the optigeos_v2 core.

Two goals (``cfg.mode``):

* ``"systemdesign"`` -- borehole length and positions together (SciPy
  ``trust-constr``) from the start layout made before the run in the plant
  configuration (``cfg.start_positions`` and their cells ``cfg.start_regions``,
  see :mod:`backend.layout.start_layout`; without one, scripts and the backend
  API, the run makes v2's flow-biased centroidal Voronoi tessellation itself),
  every borehole kept in its buffered Voronoi cell;
* ``"length"`` -- only the length, for fixed positions (root search on the
  largest constraint violation, which falls with the length).

Constraints: the outlet fluid temperature within ``T_min``/``T_max`` at the
critical hours, the soil temperature change at the boundary of the area within
``Delta_T_max_border`` (when the run checks it), ``L_min <= L <= L_max`` and the
minimum distance ``d_min``.  With the peak loads of a monthly table (``cfg.peaks``)
the outlet at the end of every peak window is a candidate of the critical times too
(``_Run.events``, ``optigeos_v2.peak_pulse``; E ids beyond the run's steps), in every
model and in the length search; without peaks every path is as before.

Three field models (``cfg.model``), see :mod:`backend.services.simulation_service`:

* ``coupled1d`` (default): ``CoupledOptimizationManager`` / ``LengthOnlyOptimizer``,
  analytic adjoint gradients;
* ``coupled2d``: v2's multi-population machinery with one population per borehole
  (``multipop``), every length tied to one design length;
* ``uniform``: v2's ``OptimizationManager`` on the uniform-flux solver.

The depth the soil constraint is read at follows ``cfg.soil_depth_mode``
("moving" = L/2 of the current length, "start" = L/2 of the start length,
"fixed" = ``cfg.soil_depth``, "argmax" = the worst depth of each sensor).

Live progress goes to an :class:`OptimizationCallback` sink; the run stops at the
next iteration when ``should_cancel`` returns True.  Temperatures are Kelvin
inside the solvers; the live readings are in °C (fluid) and K (soil).

Convergence thresholds (``cfg.solver_options.stop_length`` / ``stop_position``
[m], both > 0): a SciPy solve stops before its iteration limit after two
successive accepted iterations in which the length changed by less than the
length threshold and no borehole moved more than the position threshold, when
the design keeps every limit at the checked times within ``LIMIT_TOL_K`` and its
cells within ``CELL_TOL_M`` (:func:`apply_early_stop`: converged, with its own
message; ``metadata["early_stop"]``).  The length search stops once the length
is known to within the length threshold (status "threshold", the feasible end).

The final length is rounded up to a multiple of ``cfg.round_length`` [m] (the app:
whole metres, switchable; never above L_max) before the final design is simulated;
``metadata["length_rounding"]`` and a run note say by how much.  With a layered
ground (``cfg.soil_profile``) the optimization uses the soil averaged down to
``cfg.soil_average_depth`` (the reference depth, else the start length), and the
simulation of the final design averages the layers again down to the final length
(:func:`final_simulation_config`); ``metadata["soil_averaging"]`` keeps both depths,
and a limit that only this final check breaks gives a warning
(``metadata["final_check_warning"]``).

Length correction (the soil and flow batch): when the final check's physics differ from
the optimizer's -- the soil averaged down to the final length instead of the reference
depth, or the variable flow of a fixed spread (``cfg.flow_control``, hourly profiles on a
1-h step) instead of the constant design flow -- the final length is checked with them
after the rounding, the positions kept (:func:`_correct_length`, :class:`_FinalLength`):
the run's own model at the trial length, with the soil averaged down to it, the layered
ground temperature and the variable-flow correction of :mod:`.flow_control`.  A broken
limit lengthens the design to the shortest length on the rounding grid that keeps every
limit; a binding limit that the final check keeps with room shortens it
(:func:`~backend.services.final_check.grid_length_search`).  The corrected length and its
readings are the result; ``metadata["length_correction"]`` and a run note say what was
corrected.  The correction's checks reach the live view as progress of the phase
"length_correction"; they do not count as iterations.

The final simulation also reads the soil at the boundary (at the depth the optimization
used, :func:`soil_check_depth`), so the soil limit is checked again with it
(:func:`with_simulated_readings`); it uses the plant's flow control.

Where the fluid limits apply (batch P1, OW-01): ``cfg.fluid_reference`` is "outlet" (the
BHE outlet, the default and the behaviour before), "inlet" (the BHE inlet) or "mean".  The
checked temperature is the outlet minus a shift that does not depend on the design
(:mod:`backend.models.fluid_reference`; ``_Run.shift``, built once from the design flow,
E-space with peaks): the optimizers get it as ``fluid_shift`` (critical hours on the
checked temperature, shifted bounds), the length search, the exchange of critical hours,
the final check, the length correction and the simulation of the final design all read
the checked temperature.  The readings ``t_out_min`` / ``t_out_max`` keep their keys and
are that temperature; ``metadata["limits"]["fluid_reference"]`` names it (absent: the
outlet).  With the outlet every path is the one of before.

At the end the final design is simulated (:func:`simulate_final_design`, the
simulation service with the run's inputs), so the results show the fluid
temperatures of the layout the run ended on: ``metadata["simulation"]``, with
``metadata["simulation_status"]``.  Its outlet min/max join the limit check.
A cancelled run is not simulated.  While the simulation runs, the sink gets
:class:`~backend.callbacks.progress.SimulationProgress` reports (stage
"final_simulation" first), and ``should_cancel`` stops it between its steps.

With ``run_optimization(..., simulate_final=False)`` (the app) the run ends
without it: ``metadata["simulation_status"]`` is :data:`SIM_PENDING` and the
limit check uses the optimizer's readings only.  The caller then simulates the
final design as a job of its own (:class:`FinalSimulationRequest`,
:func:`run_final_simulation`; kind "final_simulation" of the run manager) and
applies it with :func:`attach_final_simulation`, which gives the same check,
message and notes as the run with ``simulate_final=True``.

With a run store the run folder gets the inputs at the start, the final layout
and the convergence history after the solve and a manifest; the simulation of
the final design then writes ``final_simulation/`` and updates the manifest
(:func:`finish_final_simulation`), in the run as in the separate job, so both
leave the same record.  A separate job still running when the app closes marks
the manifest's "final_simulation" "aborted (app closed)"
(:func:`abort_final_simulation`, from the run manager's exit hook).
"""
from __future__ import annotations

import copy
import functools
import math
import os
import threading
import time
import traceback
from dataclasses import dataclass, field, replace
from typing import Any, Callable, Optional

import numpy as np

from ..adapters import params_builder
from ..callbacks.progress import OptimizationCallback, OptimizationSink, SimulationProgress
from ..errors import InputError, LayoutError, UserError, explain, numerics_error, run_context
from ..i18n import UiText, ui_join, ui_text
from ..io import loaders
from ..io.run_store import (RunContext, RunRecord, RunStore, log_exception, read_manifest,
                             update_manifest)
from ..layout.convex_parts import boundary_sensors, make_geometry
from ..layout.start_layout import geometry_from_layout
from ..models import fluid_reference
from ..models.config import OptimizationConfig, SimulationConfig
from ..models.peaks import month_name, peak_kind_text
from ..models.results import FinalSimulationResult, OptimizationResult
from ..models.soil_profile import (average_layers, average_summary, effective_velocity,
                                   groundwater_at, soil_section_at)
# the final check and the length correction (shared with multi_system_service); LIMIT_TOL_K
# and final_check_warning are re-exported here for the callers of before
from .final_check import (BIND_TOL_K, LIMIT_TOL_K, CorrectionCancelled, GridSearch,
                          correction_basis, correction_grid, final_check_warning,
                          grid_length_search, length_correction_notes, limit_margin,
                          soil_changed)
from .flow_control import (FlowCancelled, flow_info, flow_series, laminar_note,
                           variable_flow_delta)
from .simulation_service import (MODELS, SimulationCancelled, build_resistances,
                                 free_cooling_notes,
                                 numerics_context, peak_count, peak_events, run_simulation,
                                 save_simulation_outputs, simulation_meta, time_step_info,
                                 write_peak_loads_csv)

_KELVIN = 273.15

# Kernel resolution of the coupled-1D solver inside the optimization: v2's
# "optimisation" preset (the simulation uses the finer 60/2000).
_N_SEG, _N_TIMES, _N_FINE = 8, 40, 600

# depth rules each model can optimize with (the settings window offers the same)
SOIL_DEPTH_SUPPORT = {
    "coupled1d": ("moving", "start", "fixed", "argmax"),
    "coupled2d": ("start", "fixed", "argmax"),
    "uniform": ("moving",),
}


class _Cancelled(Exception):
    """The user stopped a length search."""


@dataclass
class _Outcome:
    length: float
    positions: np.ndarray
    success: bool
    message: str
    raw: Any = None
    notes: list = field(default_factory=list)
    # full outlet series [K] of the result (coupled-1D design), for the limit check; the
    # checked temperature (where the limits apply, batch P1) when it is not the outlet
    outlet_K: Optional[np.ndarray] = None
    # the outlet [K] at the peak events of that design ({0: (K,)}; None without peaks; the
    # checked temperature as outlet_K)
    events_K: Optional[dict] = None
    # how a length search ended (_LengthStop.as_dict), None for the other paths
    search: Optional[dict] = None
    # how the convergence thresholds ended the run (apply_early_stop), None: they did not
    early_stop: Optional[dict] = None


def _to_array(x) -> np.ndarray:
    return np.asarray(getattr(x, "magnitude", x), dtype=float)


def _readings(fluid, soil, n_min: Optional[int] = None) -> dict:
    """Constraint values of an iterate as shown live: outlet fluid [°C], soil [K].

    ``fluid`` holds the outlet temperatures [K] at the critical hours (batch P1: the
    fluid temperature the limits apply to, the callers subtract the shift).  With
    ``n_min`` the first ``n_min`` belong to the minimum and the rest to the
    maximum; without it the coldest and warmest value are taken.  ``soil`` is the
    temperature change at the boundary sensors.
    """
    out = {}
    f = _to_array(fluid).ravel() if fluid is not None else np.zeros(0)
    if f.size:
        if n_min is not None and 0 < n_min < f.size:
            out["t_out_min"] = float(f[:n_min].min() - _KELVIN)
            out["t_out_max"] = float(f[n_min:].max() - _KELVIN)
        else:
            out["t_out_min"] = float(f.min() - _KELVIN)
            out["t_out_max"] = float(f.max() - _KELVIN)
    s = _to_array(soil).ravel() if soil is not None else np.zeros(0)
    if s.size:
        out["soil_dt"] = float(np.abs(s).max())
    return out


def _constraints(flat: dict) -> dict:
    """The bounds the v2 optimizers read (Kelvin, metres)."""
    con = {k: float(flat[k]) for k in ("T_min", "T_max", "L_min", "L_max", "d_min")}
    con["Delta_T_max_border"] = float(flat.get("Delta_T_max_border", 3.0))
    d_neigh = flat.get("d_neigh")
    con["d_neigh"] = None if d_neigh is None else float(d_neigh)
    if not con["L_min"] > 0.0:
        raise ValueError(
            ui_text("The minimum depth L_min ({l_min:g} m) must be greater than 0").format(
                l_min=con["L_min"])
        )
    if not con["L_min"] < con["L_max"]:
        raise ValueError(
            ui_text("The minimum depth L_min ({l_min:g} m) must be smaller than the maximum "
                    "depth L_max ({l_max:g} m)").format(l_min=con["L_min"], l_max=con["L_max"])
        )
    return con


def _soil_depth_mode(cfg: OptimizationConfig, model: str) -> tuple[str, list]:
    mode = str(cfg.soil_depth_mode or "moving")
    allowed = SOIL_DEPTH_SUPPORT[model]
    if mode in allowed:
        return mode, []
    return allowed[0], [
        ui_text("Depth of the soil limit '{mode}' is not possible with the model {model}, "
                "'{used}' is used.").format(mode=mode, model=model, used=allowed[0])
    ]


def _coupled1d_depth(mode: str, n_sensors: int, l_start: float, depth: float) -> dict:
    """z_frac / z_mode / z_grid of the coupled-1D soil constraint."""
    if mode == "moving":
        return {"z_frac": 0.5, "z_mode": "fraction", "z_grid": None}
    if mode == "argmax":
        return {"z_frac": 0.5, "z_mode": "argmax", "z_grid": None}
    z = 0.5 * l_start if mode == "start" else _positive_depth(depth)
    return {"z_frac": 0.5, "z_mode": "grid", "z_grid": np.full(int(n_sensors), z)}


def _multipop_depth(mode: str, l_start: float, depth: float) -> dict:
    """z_soil / z_mode of the multi-population soil constraint."""
    if mode == "argmax":
        return {"z_soil": 0.5 * l_start, "z_mode": "argmax"}
    z = 0.5 * l_start if mode == "start" else _positive_depth(depth)
    return {"z_soil": z, "z_mode": "fixed"}


def _positive_depth(depth) -> float:
    """A fixed depth below the surface [m] (the soil at the surface does not warm up)."""
    try:
        z = float(depth)
    except (TypeError, ValueError):
        z = 50.0
    if not np.isfinite(z) or z <= 0.0:
        raise ValueError(ui_text("The depth of the soil constraint must be positive (got {depth!r} m).")
                         .format(depth=depth))
    return z


def is_cells_message(exc: Exception) -> bool:
    """``exc`` says that a borehole cell vanished (too many boreholes for the area)."""
    text = str(exc)
    return "disappeared" in text or "too large" in text


def cells_message(exc: Exception, d_min: Optional[float], given: bool = False) -> str:
    """A readable message for a borehole cell that vanished (too many boreholes).

    ``given``: the start positions were placed by the user (the BHE table: an
    outdated start layout, or one made from the table), so the advice is to move
    them, not to choose fewer boreholes.  ``d_min`` None (not known): the message
    names the BHE distance without its value.  Any other message is returned as it is.
    """
    text = str(exc)
    if is_cells_message(exc) and d_min is None:
        if given:
            return ui_text("The start positions do not keep the BHE distance (a borehole cell is "
                           "empty). Move the boreholes apart or compute the initial layout again "
                           "in the system configuration. ({error})").format(error=text)
        return ui_text("The boreholes do not fit into the area with the BHE distance (a borehole "
                       "cell is empty). Choose fewer boreholes or a smaller BHE distance. "
                       "({error})").format(error=text)
    if is_cells_message(exc):
        if given:
            return ui_text("The start positions do not keep the minimum distance d_min = {d_min:g} m "
                           "(a borehole cell is empty). Move the boreholes apart or compute the "
                           "initial layout again in the system configuration. ({error})").format(
                d_min=d_min, error=text)
        return ui_text("The boreholes do not fit into the area with the minimum distance d_min = "
                       "{d_min:g} m (a borehole cell is empty). Choose fewer boreholes or a smaller "
                       "d_min. ({error})").format(d_min=d_min, error=text)
    return text


def cells_error(exc: Exception, d_min: Optional[float], given: bool = False,
                name=None) -> Optional[Exception]:
    """The error to raise for a ValueError of the cells / the start layout (None: raise
    ``exc`` itself: an error raised for users already, or one of no known kind, which
    ``backend.errors.explain`` maps).

    A vanished cell: :class:`~backend.errors.LayoutError` with :func:`cells_message`.
    ``name``: the BHE system's name in front of the message (joint runs; then an error for
    users or a message for users (a UiText) is raised again with the name in front).
    """
    if is_cells_message(exc) and not isinstance(exc, UserError):
        message = cells_message(exc, d_min, given)
        if name is not None:
            message = ui_join(": ", [str(name), message])
        return LayoutError(message, details=f"{type(exc).__name__}: {exc}")
    if name is None:
        return None
    if isinstance(exc, UserError):
        return type(exc)(ui_join(": ", [str(name), exc.message]), exc.check, details=exc.details)
    first = exc.args[0] if exc.args else None
    if isinstance(first, UiText):
        return InputError(ui_join(": ", [str(name), first]), details=f"{type(exc).__name__}: {exc}")
    return None


def given_start(info: Optional[dict]) -> bool:
    """True when a start layout (``start_info``) holds positions the user placed: the
    table of an outdated layout, or a layout made from the table (modes "table", "cells")."""
    if not info:
        return False
    return info.get("source") != "stored" or info.get("mode") in ("table", "cells")


def start_cells(regions, rings=None):
    """The cells of a start layout for its record: ``regions`` (Polygons), else the rings
    ``[[x, y], ...]`` the builder made for the live page (an outdated layout: the cells
    the run makes from the table positions), else None."""
    if regions is not None:
        return list(regions)
    if rings:
        from shapely.geometry import Polygon

        return [Polygon(r) for r in rings]
    return None


def start_layout_meta(info: Optional[dict]) -> Optional[dict]:
    """The manifest's "start_layout" of a run (None: the run made its own random layout)."""
    if not info:
        return None
    return {k: info.get(k) for k in ("source", "mode", "beta", "seed", "computed")}


def _options(cfg: OptimizationConfig) -> dict:
    from optigeos_v2 import nlp

    opts = dict(nlp.DEFAULT_OPTIONS["scipy"])
    opts.update(cfg.solver_options.as_dict())
    return opts


# ---------------------------------------------------------------------------
# exchange of critical hours
# ---------------------------------------------------------------------------
EXCHANGE_ROUNDS = 2      # solves after the first one, at most
EXCHANGE_TOL_K = 0.02    # a bound left by more than this at a new hour starts another round
# LIMIT_TOL_K (a final value beyond its limit by more than this breaks it, 0.02 K) comes from
# final_check


def new_critical_hours(T, used, bounds, windows=None, tol=EXCHANGE_TOL_K, events=None) -> dict:
    """Time steps at which an outlet series leaves its bounds and that no solve constrained yet.

    Indices count steps of the run's time axis (hours at the 1-h step).  ``T``
    [K] has one row per system, ``bounds`` {X: (lo, hi)} [K] the constrained
    systems, ``used`` {X: [steps]} the steps constrained so far, ``windows``
    {X: (first, end)} a system's operating steps.  ``events`` {X: (K_X,) outlet [K]
    at the peak events of X} (peak loads of a monthly table): the candidates of X are
    then the steps of its window and all its events, and an event is the E id
    ``T.shape[1] + k`` (as the optimizers count them).  Returns
    ``{X: [(step or E id, value [K], excess [K])]}`` for the hottest and the coldest
    candidate, where they exceed a bound by more than ``tol``.

    Batch P1: ``T`` and ``events`` are the fluid temperature the limits apply to (the
    checked temperature; the outlet by default), ``bounds`` the plain limits.
    """
    T = np.atleast_2d(np.asarray(T, dtype=float))
    windows = windows or {}
    events = events or {}
    nt = T.shape[1]
    found = {}
    for X, (lo, hi) in bounds.items():
        first, end = windows.get(X, (0, nt))
        seg = T[X, first:end]
        if not seg.size:
            continue
        values, ids = seg, first + np.arange(seg.size)
        ev = events.get(X)
        if ev is not None and np.size(ev):
            ev = np.asarray(ev, dtype=float).ravel()
            values = np.concatenate((seg, ev))
            ids = np.concatenate((ids, nt + np.arange(ev.size)))
        have = {int(i) for i in used.get(X, ())}
        hits = []
        a = int(np.argmax(values))
        i = int(ids[a])
        if values[a] > hi + tol and i not in have:
            hits.append((i, float(values[a]), float(values[a] - hi)))
        a = int(np.argmin(values))
        i = int(ids[a])
        if values[a] < lo - tol and i not in have:
            hits.append((i, float(values[a]), float(lo - values[a])))
        if hits:
            found[X] = hits
    return found


def solve_with_exchange(solve, outlet, bounds, used_of, *, windows=None, cancelled=None,
                        note=None, rounds=EXCHANGE_ROUNDS, tol=EXCHANGE_TOL_K):
    """Solve, then solve again from the result while it peaks at an unconstrained hour.

    The v2 optimizers constrain the outlet at the argmin and argmax hours of the
    start design; a result far from the start can peak at another hour.
    ``solve(x, extra)`` runs the optimizer (``x`` None: the original start;
    ``extra`` {X: [hours]}: further hours), ``outlet(x)`` gives the outlet [K]
    (one row per system), ``used_of(res)`` {X: [hours]} the hours a solve
    constrained.  With peak loads ``outlet(x)`` gives ``(T, events)``, ``events``
    {X: outlet [K] at the peak events of X}: the events are candidates too (E ids,
    :func:`new_critical_hours`) and ``res.final_events`` keeps them (``res.final_outlet``
    keeps T).  ``note(found, next_round)`` reports each finding (``next_round`` None:
    no round left).  Iterations add up over the rounds; the iteration limit applies to
    each round.  Batch P1: ``outlet(x)`` returns the fluid temperature the limits apply to
    (the checked temperature: the outlet minus the run's shift), so the new hours, the
    bounds and ``res.final_outlet`` / ``res.final_events`` are that temperature.
    """
    x, extra = None, None
    res = None
    for r in range(rounds + 1):
        res = solve(x, extra)
        if cancelled is not None and cancelled():
            return res
        used = used_of(res)
        T = outlet(res.x)
        events = None
        if isinstance(T, tuple):
            T, events = T
        res.final_outlet = np.atleast_2d(np.asarray(T, dtype=float))  # [K], for the limit check
        if events is not None:
            res.final_events = {X: np.asarray(v, dtype=float).ravel() for X, v in events.items()}
        found = new_critical_hours(T, used, bounds, windows, tol, events=events)
        if not found:
            return res
        last = r == rounds
        if note is not None:
            note(found, None if last else r + 2)
        if last:
            # the result breaks a fluid limit: not a successful optimization
            res.success = False
            res.message = ui_text("Fluid limit exceeded at the end (no further round of the "
                                  "critical-hour check)")
            return res
        extra = {X: list(dict.fromkeys(list(used.get(X, ())) + [i for i, _v, _e in found.get(X, ())]))
                 for X in set(used) | set(found)}
        x = np.asarray(res.x, dtype=float)
    return res


def shallow_depth_notes(lengths, z: float) -> list:
    """Notes for optimized lengths ``[(name, L)]`` shorter than a fixed soil-constraint depth ``z``.

    The soil value is then read below the borehole bottom, where it falls off
    quickly: the constraint hardly limits such a length.
    """
    text = ui_text("Length {length:.1f} m is shorter than the fixed depth of the soil limit z* = "
                   "{z:g} m: the soil value lies below the borehole bottom and hardly limits the "
                   "length (choose the moving depth in the optimization parameters).")
    return [(name + ": " if name else "") + text.format(length=L, z=z)
            for name, L in lengths if float(L) < float(z)]


def min_depth_notes(lengths) -> list:
    """Notes for optimized lengths ``[(name, L, L_min, L_max)]`` that rest on the minimum depth.

    The bound, not a limit, then sets the length (within max(0.05 m, 0.1 % of the
    span): the solvers keep their start a little inside the bounds).
    """
    text = ui_text("Length {length:.1f} m is at the minimum depth L_min = {l_min:g} m: the limits "
                   "may allow a shorter borehole (minimum depth in the optimization parameters).")
    return [(name + ": " if name else "") + text.format(length=L, l_min=lo)
            for name, L, lo, hi in lengths
            if float(L) - float(lo) < max(0.05, 1e-3 * (float(hi) - float(lo)))]


def shallow_depth_risk(plants, z: float) -> list:
    """Before the run: optimized plants ``[(name, L_min, L_start)]`` whose length can fall
    below a fixed soil-constraint depth ``z`` -> ``[{"name", "z", "l_min", "l_start"}]``."""
    return [{"name": n, "z": float(z), "l_min": float(lo), "l_start": float(l0)}
            for n, lo, l0 in plants if float(z) > float(lo)]


def shallow_depth_risk_notes(risks) -> list:
    """Set-up notes of :func:`shallow_depth_risk` (in the app language, like every note)."""
    text = ui_text("Fixed depth of the soil limit z* = {z:g} m, the length can fall to L_min = "
                   "{l_min:g} m (start {l_start:.0f} m). With a length below z*, the soil value lies "
                   "below the borehole bottom and hardly limits the length (choose the moving depth "
                   "in the optimization parameters).")
    return [(r["name"] + ": " if r["name"] else "")
            + text.format(z=r["z"], l_min=r["l_min"], l_start=r["l_start"])
            for r in risks]


def soil_depth_risk(cfg: OptimizationConfig) -> list:
    """:func:`shallow_depth_risk` of a single-plant run, from its configuration (no solve)."""
    model = cfg.model if cfg.model in MODELS else "coupled1d"
    mode, _ = _soil_depth_mode(cfg, model)          # uniform -> "moving": no risk
    soil = cfg.polygon is not None and (cfg.metadata or {}).get("soil_constraint") is not False
    if mode != "fixed" or not soil:
        return []
    try:
        flat = params_builder.flatten_parameters(cfg.parameters)
        lo, hi = float(flat["L_min"]), float(flat["L_max"])
        z = _positive_depth(cfg.soil_depth)
    except Exception:                                # the run reports it; a warning never blocks
        return []
    return shallow_depth_risk([("", lo, float(np.clip(cfg.initial_length, lo, hi)))], z)


def _exchange_templates(reference, next_round, step_h: int, peaks: bool) -> tuple:
    """``(text, peak_text or None)`` of :func:`exchange_notes` for one plant: the outlet texts
    of before for the outlet, else texts naming where the limits apply ({point})."""
    if fluid_reference.is_default(reference):
        if next_round is None:
            text = ui_text("Outlet temperature {value:.2f} °C: the fluid limit is exceeded by "
                           "{excess:.2f} K at the end (no further round).")
        elif int(step_h) == 1:
            text = ui_text("Outlet temperature {value:.2f} °C at an hour that was not critical for the "
                           "start design (limit exceeded by {excess:.2f} K): optimization continued with "
                           "this hour (round {n}).")
        else:
            text = ui_text("Outlet temperature {value:.2f} °C at a time step that was not critical for "
                           "the start design (limit exceeded by {excess:.2f} K): optimization continued "
                           "with this time step (round {n}).")
        peak_text = None
        if peaks and next_round is not None:
            peak_text = ui_text("Outlet temperature {value:.2f} °C at the {peak} ({month}, year "
                                "{year}), which was not critical for the start design (limit "
                                "exceeded by {excess:.2f} K): optimization continued with it "
                                "(round {n}).")
        return text, peak_text
    # batch P1: the limits apply to the BHE inlet or the mean fluid temperature
    if next_round is None:
        text = ui_text("Fluid temperature ({point}) {value:.2f} °C: the fluid limit is exceeded "
                       "by {excess:.2f} K at the end (no further round).")
    elif int(step_h) == 1:
        text = ui_text("Fluid temperature ({point}) {value:.2f} °C at an hour that was not "
                       "critical for the start design (limit exceeded by {excess:.2f} K): "
                       "optimization continued with this hour (round {n}).")
    else:
        text = ui_text("Fluid temperature ({point}) {value:.2f} °C at a time step that was not "
                       "critical for the start design (limit exceeded by {excess:.2f} K): "
                       "optimization continued with this time step (round {n}).")
    peak_text = None
    if peaks and next_round is not None:
        peak_text = ui_text("Fluid temperature ({point}) {value:.2f} °C at the {peak} ({month}, "
                            "year {year}), which was not critical for the start design (limit "
                            "exceeded by {excess:.2f} K): optimization continued with it "
                            "(round {n}).")
    return text, peak_text


def exchange_notes(found: dict, next_round, names=None, step_h: int = 1, describe=None,
                   reference=None) -> list:
    """Notes for :func:`solve_with_exchange` (``names[X]`` prefixes a plant).

    ``step_h`` is the step of the time axis [h]: the critical time is an hour at
    1 h, otherwise a time step.  ``describe(X, i)`` (peak loads, :func:`event_describer`)
    gives ``PeakEvents.describe`` of an E id that is a peak event (None for a time step):
    such a finding names the peak.  ``reference`` (batch P1): where the limits apply, one
    for every plant or ``{X: reference}`` (None / "outlet": the outlet texts of before; the
    values are then the outlet, else the checked temperature).
    """
    out = []
    for X, hits in sorted(found.items()):
        ref = reference.get(X) if isinstance(reference, dict) else reference
        text, peak_text = _exchange_templates(ref, next_round, step_h, describe is not None)
        # the point the limits apply to (only in the texts of the inlet and the mean)
        extra = ({} if fluid_reference.is_default(ref)
                 else {"point": fluid_reference.short(ref)})
        prefix = f"{names[X]}: " if names is not None else ""
        for i, value, excess in hits:
            info = describe(X, i) if peak_text is not None else None
            if info is not None:
                out.append(prefix + peak_text.format(
                    value=value - _KELVIN, peak=peak_kind_text(info["kind"]),
                    month=month_name(info["month"]), year=info["year"], excess=excess,
                    n=next_round, **extra))
            else:
                out.append(prefix + text.format(value=value - _KELVIN, excess=excess, n=next_round,
                                                **extra))
    return out


def event_describer(events):
    """``describe(X, i)`` of :func:`exchange_notes` for ``events`` {X: PeakEvents or None}:
    ``PeakEvents.describe`` of an E id of a peak event of X, None for a time step; None
    when no system has peak events."""
    events = {X: ev for X, ev in (events or {}).items() if ev is not None}
    if not events:
        return None

    def describe(X, i):
        ev = events.get(X)
        if ev is None or int(i) < ev.n:
            return None
        return ev.describe(int(i) - ev.n)

    return describe


# ---------------------------------------------------------------------------
# limits of the final design
# ---------------------------------------------------------------------------
def limit_violations(readings, con, *, system=None, index=None, fluid=True, soil=True,
                     tol=LIMIT_TOL_K, reference=None) -> list:
    """Limits the final design breaks by more than ``tol``: ``[{system, index, kind, value, limit}]``.

    ``readings``: ``t_out_min``/``t_out_max`` [°C], ``soil_dt`` [K] (None or missing:
    not checked); ``con`` from :func:`_constraints` (T in K).  ``kind`` is "T_min",
    "T_max" or "soil"; value and limit in °C for T, in K for the soil.

    A checked reading that is not a number (NaN, inf) is never "kept" (batch P1, V-26): it
    gives ``{"system", "index", "kind": "invalid", "key": its key ("t_out_min",
    "t_out_max", "soil_dt"), "value": nan, "limit": None}``.

    ``reference`` (batch P1, OW-01): where the fluid limits apply ("outlet", "inlet",
    "mean"; ``t_out_min`` / ``t_out_max`` are that temperature).  A fluid entry gets
    ``"reference"`` only when it is not the outlet (:func:`violations_text` then names it).
    """
    reference = fluid_reference.normalise(reference)
    named = {} if fluid_reference.is_default(reference) else {"reference": reference}
    checks = []
    if fluid:
        checks += [("T_min", "t_out_min", con["T_min"] - _KELVIN, -1.0),
                   ("T_max", "t_out_max", con["T_max"] - _KELVIN, 1.0)]
    if soil:
        checks.append(("soil", "soil_dt", con["Delta_T_max_border"], 1.0))
    out = []
    for kind, key, limit, sign in checks:
        value = readings.get(key)
        if value is None:
            continue
        try:
            value = float(value)
        except (TypeError, ValueError):
            value = float("nan")
        fluid_entry = named if key != "soil_dt" else {}
        if not np.isfinite(value):
            out.append({"system": system, "index": index, "kind": "invalid", "key": key,
                        "value": float("nan"), "limit": None, **fluid_entry})
        elif sign * (value - float(limit)) > tol:
            out.append({"system": system, "index": index, "kind": kind,
                        "value": value, "limit": float(limit), **fluid_entry})
    return out


def violation_templates() -> dict:
    """``{kind: template}`` of :func:`violations_text` in the app language ({v} value, {l} limit).

    Batch P1: "T_min_inlet" / "T_max_inlet" / "T_min_mean" / "T_max_mean" are the fluid
    limits at the BHE inlet and on the mean fluid temperature (entries with
    ``"reference"``); "T_min" / "T_max" stay the outlet's.
    """
    return {
        "T_min": ui_text("Outlet temperature {v:.2f} °C < T_min {l:g} °C"),
        "T_max": ui_text("Outlet temperature {v:.2f} °C > T_max {l:g} °C"),
        "T_min_inlet": ui_text("Fluid temperature at the BHE inlet {v:.2f} °C < T_min {l:g} °C"),
        "T_max_inlet": ui_text("Fluid temperature at the BHE inlet {v:.2f} °C > T_max {l:g} °C"),
        "T_min_mean": ui_text("Mean fluid temperature {v:.2f} °C < T_min {l:g} °C"),
        "T_max_mean": ui_text("Mean fluid temperature {v:.2f} °C > T_max {l:g} °C"),
        "soil": ui_text("Soil ΔT at the boundary {v:.2f} K > {l:g} K"),
        "hull": ui_text("Soil ΔT on the hull of all areas {v:.2f} K > {l:g} K"),
        # a reading that is not a number (limit_violations, batch P1): the fluid / the soil
        "invalid": ui_text("Fluid temperature not valid (NaN): the limits cannot be checked."),
        "invalid_soil": ui_text("Soil ΔT at the boundary not valid (NaN): the soil limit cannot "
                                "be checked."),
    }


def violations_text(violations, templates=None) -> str:
    """The broken limits in one line (plant name first, when there is one).

    ``templates``: another wording than :func:`violation_templates` (the report is German);
    a kind it lacks takes the wording of :func:`violation_templates`.  An "invalid" entry of
    the soil reading uses "invalid_soil"; the same line twice is shown once.  A fluid entry
    with ``"reference"`` "inlet" / "mean" (batch P1) uses "T_min_inlet", "T_max_mean", ...
    Joined with ``backend.i18n.ui_join``, so the line stays a language-neutral note.
    """
    templates = templates or violation_templates()
    items = []
    for d in violations:
        kind = d["kind"]
        if kind == "invalid" and d.get("key") == "soil_dt":
            kind = "invalid_soil"
        elif kind in ("T_min", "T_max") and not fluid_reference.is_default(d.get("reference")):
            kind = f"{kind}_{fluid_reference.normalise(d.get('reference'))}"
        template = templates.get(kind) or violation_templates().get(kind)
        if template is None:
            continue
        text = template.format(v=d["value"], l=d["limit"])
        item = ui_join(": ", [str(d["system"]), text]) if d.get("system") else text
        if item not in items:
            items.append(item)
    return ui_join("; ", items)


def violations_note(violations) -> str:
    """The run note of :func:`limit_violations` ("" when nothing is broken)."""
    if not violations:
        return ""
    return ui_text("Limits exceeded at the end: {limits}").format(limits=violations_text(violations))


def flag_violations(success, message, violations):
    """A result beyond a limit is not successful; the message names the limits."""
    if not violations:
        return success, message
    text = violations_note(violations)
    return False, f"{text} ({message})" if message else text


# ---------------------------------------------------------------------------
# convergence thresholds (SolverOptions.stop_length / stop_position)
# ---------------------------------------------------------------------------
CELL_TOL_M = 1e-3   # [m] a borehole outside its cell by more than this stops no run early


def readings_feasible(values, con, *, fluid=True, soil=True, tol=LIMIT_TOL_K) -> bool:
    """The readings of an iterate keep the limits within ``tol`` (:func:`limit_violations`).

    A reading the check needs that is missing or not finite counts as not kept.
    """
    values = values or {}
    need = (("t_out_min", "t_out_max") if fluid else ()) + (("soil_dt",) if soil else ())
    for key in need:
        v = values.get(key)
        try:
            if v is None or not np.isfinite(float(v)):
                return False
        except (TypeError, ValueError):
            return False
    return not limit_violations(values, con, fluid=fluid, soil=soil, tol=tol)


def cell_excess(lin_con, x) -> float:
    """How far the design vector ``x`` lies outside the cells of ``lin_con`` [m].

    The cell constraints ``A x <= ub`` have edge normals as long as their edges:
    each row is scaled to a unit normal, so the value is a distance.  0 inside the
    cells or without cells (``lin_con`` None).
    """
    if lin_con is None:
        return 0.0
    A = lin_con.A
    A = A.toarray() if hasattr(A, "toarray") else np.atleast_2d(np.asarray(A, dtype=float))
    if not A.size:
        return 0.0
    ax = A @ np.asarray(x, dtype=float).ravel()
    norm = np.linalg.norm(A, axis=1)
    norm[norm == 0.0] = 1.0
    ub = np.broadcast_to(np.asarray(lin_con.ub, dtype=float), ax.shape)
    lb = np.broadcast_to(np.asarray(lin_con.lb, dtype=float), ax.shape)
    with np.errstate(invalid="ignore"):
        excess = np.maximum(ax - ub, lb - ax) / norm
    excess = excess[np.isfinite(excess)]
    return float(max(0.0, excess.max())) if excess.size else 0.0


def early_stop_message(stop: dict) -> str:
    """The result message of a solve the convergence thresholds ended (app language)."""
    if stop.get("position") is None:
        text = ui_text("Stopped by the convergence thresholds: in the last {n} iterations no "
                       "length changed by more than {dl:.3f} m (threshold {tl:g} m)")
    else:
        text = ui_text("Stopped by the convergence thresholds: in the last {n} iterations no "
                       "length changed by more than {dl:.3f} m (threshold {tl:g} m) and no "
                       "borehole moved more than {dp:.3f} m (threshold {tp:g} m)")
    return text.format(n=stop.get("streak") or 2, dl=float(stop["length"]),
                       tl=float(stop["length_threshold"]), dp=float(stop.get("position") or 0.0),
                       tp=float(stop["position_threshold"]))


def apply_early_stop(res, callback, it_before: int):
    """``res`` of a solve the convergence thresholds ended counts as converged.

    ``callback.early_stop`` from an iterate after ``it_before`` (the callback's
    iteration count before the solve) marks it: ``res.success`` True, its own
    message, ``res.early_stop`` (the callback's record).  SciPy's status stays 3
    (the callback ended the solve).  A cancelled run is left as it is.
    """
    stop = getattr(callback, "early_stop", None)
    if res is None or getattr(callback, "cancelled", False) or not stop:
        return res
    if int(stop.get("iteration") or 0) <= int(it_before):
        return res
    res.success = True
    res.early_stop = dict(stop)
    res.message = early_stop_message(stop)
    return res


def with_simulated_readings(readings: dict, simulation, *, soil: bool = True) -> dict:
    """``readings`` with the worse of their values and those of ``simulation``.

    The optimizer checks the outlet at its critical hours (or on its own coarser
    time kernels); the simulation of the final design has every step, so a breach
    between the checked hours is caught.  Only the finite values of the steps the pump
    runs count (``simulation.pump_on``: every step with a constant flow; a variable flow
    leaves the pump-off hours out of the limit check).  With peak loads the outlet at
    every peak (``simulation.peaks``) counts too.  With ``soil`` the soil reading becomes
    the larger of the optimizer's and the simulation's at the boundary
    (``simulation.metadata["boundary_dt"]``, when it read one); without, it stays as it is.

    Batch P1: the fluid values are those of the temperature the limits apply to
    (``simulation.checked_temperature`` and ``PeakResult.checked`` of its
    ``fluid_reference``; the outlet for the default, as before).
    """
    out = dict(readings)
    if simulation is None:
        return out
    reference = fluid_reference.normalise(getattr(simulation, "fluid_reference", None))
    if fluid_reference.is_default(reference):
        T = np.asarray(getattr(simulation, "outlet_temperature", None), dtype=float).ravel()
    else:
        T = np.asarray(simulation.checked_temperature, dtype=float).ravel()
    keep = np.isfinite(T)
    on = getattr(simulation, "pump_on", None)
    if on is not None and np.size(on) == T.size:
        keep &= np.asarray(on, dtype=bool).ravel()
    T = T[keep]
    peaks = getattr(simulation, "peaks", None)
    if peaks is not None:
        if fluid_reference.is_default(reference):
            at_peaks = np.asarray(peaks.outlet, dtype=float).ravel()
        else:
            at_peaks = np.asarray(peaks.checked(reference), dtype=float).ravel()
        T = np.concatenate((T, at_peaks[np.isfinite(at_peaks)]))
    if T.size:
        lo, hi = float(T.min()), float(T.max())
        out["t_out_min"] = lo if out.get("t_out_min") is None else min(float(out["t_out_min"]), lo)
        out["t_out_max"] = hi if out.get("t_out_max") is None else max(float(out["t_out_max"]), hi)
    if soil:
        dt = (getattr(simulation, "metadata", None) or {}).get("boundary_dt")
        try:
            dt = None if dt is None else float(dt)
        except (TypeError, ValueError):
            dt = None
        if dt is not None and np.isfinite(dt):
            out["soil_dt"] = dt if out.get("soil_dt") is None else max(float(out["soil_dt"]), dt)
    return out


def with_simulated_outlet(readings: dict, simulation) -> dict:
    """``readings`` with the worse of their outlet min/max (batch P1: of the fluid
    temperature the limits apply to) and those of ``simulation``; the soil reading stays as
    it is (:func:`with_simulated_readings` with ``soil=False``)."""
    return with_simulated_readings(readings, simulation, soil=False)


# ---------------------------------------------------------------------------
# final length (rounded up) and the soil averaged at it
# ---------------------------------------------------------------------------
# a final length less than this above a multiple of the step is that multiple [m]: the
# optimizer's lengths carry round-off (a joint run starts 1e-3 of the range inside L_min and
# can end 0.04 mm above it), which must not add a whole step
ROUND_TOLERANCE_M = 1e-3


def rounded_length(length: float, step=None, l_max=None) -> float:
    """``length`` [m] rounded up to a multiple of ``step`` [m] (None or 0: as it is).

    A length less than :data:`ROUND_TOLERANCE_M` above a multiple is that multiple.  Never
    above ``l_max`` (then L_max itself, or ``length`` when that is already above).
    """
    length = float(length)
    step = float(step or 0.0)
    if not step > 0.0 or not math.isfinite(length):
        return length
    up = math.ceil((length - ROUND_TOLERANCE_M) / step) * step
    if l_max is not None and up > float(l_max):
        up = max(length, float(l_max))
    return float(up)


def length_rounding_note(info: Optional[dict]) -> Optional[str]:
    """The run note of ``metadata["length_rounding"]`` (None: not rounded).

    One plant: ``{"step", "raw", "rounded", "max_up"}``; a joint run also has
    ``"plants"``: ``[{"name", "raw", "rounded"}]`` of its optimized plants.
    """
    if not info or not info.get("step"):
        return None
    plants = info.get("plants")
    if plants:
        # the names kept as they were made (language-neutral notes, backend.i18n)
        items = ui_join(", ", [ui_join(" ", [str(p["name"]), f"{p['raw']:.2f} → {p['rounded']:g} m"])
                               for p in plants])
        return ui_text("Final lengths rounded up to the next {step:g} m (at most +{up:.2f} m): "
                       "{items}.").format(step=info["step"], up=info["max_up"], items=items)
    return ui_text("Final length rounded up to the next {step:g} m: {raw:.2f} m → {rounded:g} m "
                   "(+{up:.2f} m).").format(step=info["step"], raw=info["raw"],
                                            rounded=info["rounded"], up=info["max_up"])


def soil_averaging_info(profile: Optional[dict], depth_opt, depth_final, *,
                        groundwater: Optional[tuple] = None) -> Optional[dict]:
    """``metadata["soil_averaging"]``: the soil the optimization used (averaged down to
    ``depth_opt``) and the one of the final check (down to ``depth_final``), each
    :func:`~backend.models.soil_profile.average_summary`; None without a profile.  Batch P2:
    each with its groundwater record (``gw_*``, groundwater in the aquifer layers only,
    :func:`~backend.models.soil_profile.groundwater_at`); ``groundwater``: the pair (during the
    optimization, final) of a joint run instead (its one velocity)."""
    if not profile or depth_opt is None or depth_final is None:
        return None
    used = average_layers(profile.get("layers"), float(depth_opt))
    final = average_layers(profile.get("layers"), float(depth_final))
    if used is None or final is None:
        return None
    if groundwater is None:
        groundwater = (groundwater_at(profile, float(depth_opt)),
                       groundwater_at(profile, float(depth_final)))
    return {"optimization": average_summary(used, groundwater[0]),
            "final": average_summary(final, groundwater[1])}


def soil_averaging_notes(info: Optional[dict]) -> list:
    """Run notes of ``metadata["soil_averaging"]``: both depths, a table extended for the
    final check, and (batch P2) both effective groundwater velocities when they differ."""
    if not info:
        return []
    used, final = info["optimization"], info["final"]
    notes = [ui_text("Soil values averaged down to {opt:g} m during the optimization (λ = "
                     "{lam_opt:.3f} W/(m·K)); the simulation of the final layout averages them "
                     "down to the final length {final:g} m (λ = {lam_final:.3f} W/(m·K)).").format(
        opt=used["depth"], lam_opt=used["conductivity"], final=final["depth"],
        lam_final=final["conductivity"])]
    if final.get("extended_by", 0.0) > 0.0 and not used.get("extended_by", 0.0) > 0.0:
        notes.append(ui_text("The layer table ends at {bottom:g} m: for the final check the "
                             "deepest layer is extended down to {depth:g} m.").format(
            bottom=final["profile_bottom"], depth=final["depth"]))
    v_opt, v_final = used.get("gw_effective"), final.get("gw_effective")
    if v_opt is not None and v_final is not None and abs(float(v_opt) - float(v_final)) > \
            1e-12 * max(abs(float(v_opt)), abs(float(v_final))):
        notes.append(ui_text("Effective groundwater velocity {v_opt:.3g} m/s during the "
                             "optimization (aquifer {h_opt:g} of {opt:g} m), {v_final:.3g} m/s "
                             "at the final length (aquifer {h_final:g} of {final:g} m).").format(
            v_opt=float(v_opt), h_opt=round(float(used.get("gw_aquifer") or 0.0), 1),
            opt=round(float(used.get("gw_depth") or used["depth"]), 1), v_final=float(v_final),
            h_final=round(float(final.get("gw_aquifer") or 0.0), 1),
            final=round(float(final.get("gw_depth") or final["depth"]), 1)))
    return notes


# final_check_warning (the warning of a limit only the final check breaks) lives in
# final_check and is imported above


# ---------------------------------------------------------------------------
# simulation of the final design
# ---------------------------------------------------------------------------
# result.metadata["simulation_status"]: how the simulation of the final design went
SIM_DONE = "done"                    # metadata["simulation"] holds it
SIM_PENDING = "pending"              # simulate_final=False: the caller simulates it as a job of its own
SIM_RUN_CANCELLED = "run_cancelled"  # the optimization was cancelled: not simulated
SIM_CANCELLED = "cancelled"          # cancelled while the final design was simulated
SIM_FAILED = "failed"                # the simulation failed (run note with the reason)


def final_simulation_note(status: str, error: Optional[str] = None) -> Optional[str]:
    """The run note of a final simulation that gives no fluid temperatures (None otherwise).

    ``status`` :data:`SIM_CANCELLED` or :data:`SIM_FAILED` (``error``: the reason).
    """
    if status == SIM_CANCELLED:
        return ui_text("The simulation of the final layout was cancelled: its fluid temperatures are not "
                       "available.")
    if status == SIM_FAILED:
        return ui_text("The simulation of the final layout failed, so its fluid temperatures are not "
                       "available: {error}").format(error=error or "?")
    return None


def final_simulation_config(cfg: OptimizationConfig, length: float, positions,
                            model: Optional[str] = None) -> SimulationConfig:
    """The simulation of a design of ``cfg``: the run's inputs at ``length`` and ``positions``.

    Same parameters, load, years, time step (the coarser of setting and profile),
    field model, BHE type and frame (georef) as the optimization.  The time axes
    agree: ``OptimizationConfig.start_year`` counts the plant's own years from 1
    and the optimizer gets the hours elapsed since its first hour, while
    ``SimulationConfig.start_year`` is where the simulation's axis starts [years];
    the simulation therefore starts at ``start_year - 1`` (0: the first hour).

    With a layered ground (``cfg.soil_profile`` and ``cfg.soil_average_depth``) the soil is
    averaged again down to ``length`` (``metadata["soil_average"]``); the fluid of the
    plant (``cfg.metadata["fluid"]``, e.g. its freezing point) travels with it.

    When the run checks the soil limit (:func:`_soil_checked`) the simulation reads the
    soil at the boundary too: the area and the saved sensors in the frame of the
    positions (:func:`_area_in_result_frame`, :func:`_sensors_in_result_frame`), at the
    depth the optimization used (:func:`soil_check_depth`).  The plant's flow control
    (``cfg.flow_control``) goes with it; the limits are not judged there
    (``check_limits`` stays False: :func:`attach_final_simulation` judges them).  Where the
    limits apply (``cfg.fluid_reference``, batch P1) goes with it too, so the result's
    checked temperature is the one the optimization used, and so does the free-cooling input (``cfg.free_cooling``, an attribute;
    None: no check), whose results :func:`attach_final_simulation` reports.
    """
    if model is None:
        model = cfg.model if cfg.model in MODELS else "coupled1d"
    params = copy.deepcopy(cfg.parameters)
    params.setdefault("bhe", {})["length"] = f"{float(length)!r} m"
    meta = {"georef": (cfg.metadata or {}).get("georef")}
    if cfg.soil_profile and cfg.soil_average_depth is not None:
        params["soil"], avg = soil_section_at(params.get("soil"), cfg.soil_profile, float(length))
        # batch P2: with the effective groundwater velocity at the final length (aquifer layers)
        meta["soil_average"] = average_summary(avg, groundwater_at(cfg.soil_profile, float(length)))
    if (cfg.metadata or {}).get("fluid") is not None:
        meta["fluid"] = dict(cfg.metadata["fluid"])
    boundary = {}
    if _soil_checked(cfg):
        area = _area_in_result_frame(cfg)
        if area is not None:
            boundary = dict(boundary_polygon=area, sensor_xy=_sensors_in_result_frame(cfg),
                            boundary_sensor_spacing=float(cfg.boundary_sensor_spacing),
                            boundary_depth=soil_check_depth(cfg, model))
    return SimulationConfig(
        parameters=params,
        positions=np.asarray(positions, dtype=float).reshape(-1, 2),
        demand_w=cfg.demand_w,
        years=int(cfg.years),
        start_year=int(cfg.start_year) - 1,
        operate_years=None,              # the plant runs every year of the optimization
        tile_demand=cfg.tile_demand,
        dt_seconds=cfg.dt_seconds,
        bhe_type=cfg.bhe_type,
        model=model,
        compute_soil_field=bool(cfg.compute_soil_field),
        plot_pad=float(cfg.plot_pad),
        plot_coarsity=float(cfg.plot_coarsity),
        map_area=_area_in_result_frame(cfg),
        max_map_points=int(cfg.max_map_points),
        name=cfg.name,
        metadata=meta,
        peaks=cfg.peaks,                 # the peak loads of a monthly table (None: none)
        flow_control=getattr(cfg, "flow_control", None),
        # where T_min / T_max apply (batch P1): the result's checked temperature
        fluid_reference=fluid_reference.normalise(getattr(cfg, "fluid_reference", None)),
        # the check of the final simulation (batch P1, V-23; None: off): the free-cooling
        # input (an attribute of OptimizationConfig set by the app's builder);
        # attach_final_simulation reports it
        free_cooling=getattr(cfg, "free_cooling", None),
        **boundary,
    )


def _soil_checked(cfg: OptimizationConfig) -> bool:
    """The run checks the soil limit at the boundary of its area (as ``_Run._soil_wanted``)."""
    return cfg.polygon is not None and (cfg.metadata or {}).get("soil_constraint") is not False


def soil_check_depth(cfg: OptimizationConfig, model: Optional[str] = None) -> Optional[float]:
    """The depth [m] the final check reads the soil at the boundary at: the one the
    optimization used.  None (L/2 of the final length) for the depth rules "moving" and
    "argmax"; L/2 of the start length (clipped to [L_min, L_max]) for "start";
    ``cfg.soil_depth`` for "fixed".  ``model``: the run's field model (the uniform model
    always reads at L/2)."""
    if model is None:
        model = cfg.model if cfg.model in MODELS else "coupled1d"
    mode, _notes = _soil_depth_mode(cfg, model if model in SOIL_DEPTH_SUPPORT else "coupled1d")
    if mode == "fixed":
        return float(cfg.soil_depth)
    if mode == "start":
        flat = params_builder.flatten_parameters(cfg.parameters)
        return 0.5 * float(np.clip(cfg.initial_length, float(flat["L_min"]), float(flat["L_max"])))
    return None


def _frame_offset(cfg: OptimizationConfig):
    """``(dx, dy)`` [m] that moves the area's frame (``metadata["area_georef"]``) to the frame of
    the run's positions (``metadata["georef"]``): (0, 0) when they are the same or without
    ``area_georef``; None when their projections differ."""
    meta = cfg.metadata or {}
    if "area_georef" not in meta:
        return 0.0, 0.0
    area, frame = meta["area_georef"], meta.get("georef")
    if area == frame:
        return 0.0, 0.0
    if not area or not frame or area.get("crs") != frame.get("crs"):
        return None
    (ax, ay), (fx, fy) = area["offset"], frame["offset"]
    return float(ax) - float(fx), float(ay) - float(fy)


def _area_in_result_frame(cfg: OptimizationConfig):
    """``cfg.polygon`` in the frame of the run's positions (``metadata["georef"]``), for the map.

    A length optimization of boreholes outside the area keeps its positions in their
    own frame and the area in its frame (``metadata["area_georef"]``): the area is
    moved by the difference of the two frames' offsets (None when their projections
    differ).  Without ``area_georef`` the area is in the positions' frame.
    """
    from shapely.affinity import translate

    meta = cfg.metadata or {}
    if cfg.polygon is None or "area_georef" not in meta or meta["area_georef"] == meta.get("georef"):
        return cfg.polygon
    offset = _frame_offset(cfg)
    if offset is None:
        return None
    return translate(cfg.polygon, xoff=offset[0], yoff=offset[1])


def _sensors_in_result_frame(cfg: OptimizationConfig):
    """The saved sensor locations ``cfg.sensor_xy`` moved like the area
    (:func:`_area_in_result_frame`); None without saved sensors or when the frames'
    projections differ."""
    if cfg.sensor_xy is None:
        return None
    offset = _frame_offset(cfg)
    if offset is None:
        return None
    xy = np.array(cfg.sensor_xy, dtype=float).reshape(-1, 2)
    return xy + np.asarray(offset, dtype=float)


def _report_stage(sink, stage: str, fraction: float, message: str) -> None:
    if sink is not None:
        try:
            sink(SimulationProgress(stage=stage, fraction=float(fraction), message=message))
        except Exception:
            pass


def simulate_final_design(cfg: OptimizationConfig, model: str, length: float, positions, *,
                          progress_cb=None, should_cancel=None):
    """``(SimulationResult or None, status, note or None)``: the final design simulated.

    Reports the stage "final_simulation" first, then the simulation's own steps.
    ``status`` is :data:`SIM_DONE`, :data:`SIM_CANCELLED` (``should_cancel``
    between two steps of the simulation) or :data:`SIM_FAILED` (the run log keeps
    the traceback); the note says why the layout has no simulation.
    """
    _report_stage(progress_cb, "final_simulation", 0.0, ui_text("simulating the final layout"))
    try:
        sim_cfg = final_simulation_config(cfg, length, positions, model)
        sim = run_simulation(sim_cfg, progress_cb=progress_cb, should_cancel=should_cancel)
    except SimulationCancelled:
        return None, SIM_CANCELLED, final_simulation_note(SIM_CANCELLED)
    except Exception as exc:
        traceback.print_exc()        # the run log keeps it (console output of the run thread)
        report = explain(exc, run_context(cfg))
        reason = report.message if report is not None else f"{type(exc).__name__}: {exc}"
        return None, SIM_FAILED, final_simulation_note(SIM_FAILED, reason)
    return sim, SIM_DONE, None


@dataclass
class FinalSimulationRequest:
    """The simulation of a finished optimization's final design, as a job of its own.

    The run manager runs it as kind "final_simulation" (:func:`run_final_simulation`);
    :func:`attach_final_simulation` applies its result to the optimization result.
    Make one with :meth:`of`.
    """
    config: OptimizationConfig       # the optimization's configuration
    model: str                       # the field model the run used (metadata["model"])
    length: float                    # [m] the final design
    positions: np.ndarray            # (Nb, 2) [m]
    name: str = ""
    run_dir: Optional[str] = None    # the optimization's run folder
    optimization_log: Optional[str] = None   # the optimization's run log
    # a copy of the optimization result (its limit check is repeated on it; the
    # result itself is never changed by the job)
    optimization: Optional[OptimizationResult] = field(default=None, repr=False)

    @classmethod
    def of(cls, cfg: OptimizationConfig, result: OptimizationResult,
           log_path: Optional[str] = None) -> "FinalSimulationRequest":
        """The request for ``result`` (a run of ``cfg``; ``log_path``: its run log)."""
        meta = result.metadata or {}
        model = meta.get("model") or (cfg.model if cfg.model in MODELS else "coupled1d")
        return cls(config=cfg, model=str(model), length=float(result.optimal_length),
                   positions=np.array(result.optimal_positions, dtype=float).reshape(-1, 2),
                   name=cfg.name or "", run_dir=result.run_dir, optimization_log=log_path,
                   optimization=_result_copy(result))

    def simulation_config(self) -> SimulationConfig:
        """The :class:`SimulationConfig` that is simulated (for the run log)."""
        return final_simulation_config(self.config, self.length, self.positions, self.model)


def run_final_simulation(request: FinalSimulationRequest, *, progress_cb=None,
                         should_cancel=None) -> FinalSimulationResult:
    """Simulate a request's design (:func:`simulate_final_design`); never raises for a failure.

    ``should_cancel`` stops it between the simulation's steps (status
    :data:`SIM_CANCELLED`); a failure gives :data:`SIM_FAILED` with the reason in
    the note and the traceback on the console (the run log keeps it).  Then
    :func:`finish_final_simulation`: the limit check with it and its record in
    the optimization's run folder.
    """
    t0 = time.perf_counter()
    sim, status, note = simulate_final_design(
        request.config, request.model, request.length, request.positions,
        progress_cb=progress_cb, should_cancel=should_cancel)
    fin = FinalSimulationResult(simulation=sim, status=status, note=note, run_dir=request.run_dir,
                                runtime_seconds=time.perf_counter() - t0)
    return finish_final_simulation(request, fin)


FINAL_FOLDER = "final_simulation"     # the final simulation's files in the optimization's run folder
# one lock per run folder: a final simulation's manifest update and the exit hook's
# (abort_final_simulation); another folder's update never holds up the exit
_MANIFEST_LOCKS: dict = {}
_MANIFEST_LOCKS_GUARD = threading.Lock()


def _manifest_lock(run_dir: str) -> threading.Lock:
    """The lock of the manifest in ``run_dir``."""
    key = os.path.normcase(os.path.abspath(run_dir))
    with _MANIFEST_LOCKS_GUARD:
        lock = _MANIFEST_LOCKS.get(key)
        if lock is None:
            lock = _MANIFEST_LOCKS[key] = threading.Lock()
        return lock


def _result_copy(result: OptimizationResult) -> OptimizationResult:
    """A copy of ``result`` that :func:`attach_final_simulation` may change (metadata copied)."""
    snap = copy.copy(result)
    snap.metadata = {k: (v if k == "simulation" else copy.deepcopy(v))
                     for k, v in (result.metadata or {}).items()}
    return snap


def _join_notes(*notes) -> Optional[str]:
    text = ui_join(" ", [n for n in notes if n])
    return text or None


def _final_config(request: FinalSimulationRequest) -> dict:
    """What a final simulation simulated (final_simulation.json)."""
    try:
        meta = simulation_meta(request.simulation_config())
    except Exception as exc:
        meta = {"error": f"{type(exc).__name__}: {exc}"}
    meta.update(length=float(request.length), model=request.model,
                n_boreholes=int(len(request.positions)))
    return meta


def finish_final_simulation(request: FinalSimulationRequest,
                            fin: FinalSimulationResult) -> FinalSimulationResult:
    """The limit check with ``fin`` and its record in the optimization's run folder; never raises.

    The check is :func:`attach_final_simulation` on a copy of the request's
    optimization result (``fin.verdict``; the caller attaches ``fin`` to its own
    result and gets the same).  With a run folder (``request.run_dir``) the
    simulation's series and soil map go into ``final_simulation/`` (the files of
    a simulation run) with ``final_simulation.json`` (status, note, runtime,
    what was simulated), and ``manifest.json`` gets the verdict (with the
    top-level "record_error" when the record failed) and a "final_simulation"
    section (``fin.manifest_updated``; ``fin.manifest_error`` when it could not
    be written).  A file that cannot be written is logged and noted in
    ``fin.note`` (``fin.record_error``).  Returns ``fin``.
    """
    try:
        record = None
        if request.run_dir:
            ctx = RunContext(run_id=os.path.basename(os.path.normpath(request.run_dir)),
                             kind="final_simulation", name=request.name or "",
                             directory=request.run_dir, created_utc="")
            record = RunRecord(ctx)
            files = []
            if fin.simulation is not None:
                files = save_simulation_outputs(record, fin.simulation, FINAL_FOLDER)
            info = {"status": fin.status, "note": fin.note, "runtime_seconds": fin.runtime_seconds,
                    "config": _final_config(request),
                    "summary": fin.simulation.to_summary() if fin.simulation is not None else None}
            name = f"{FINAL_FOLDER}/final_simulation.json"
            if record.json("final_simulation/info", name, info):
                files.append(name)
            fin.files = files
            if record.errors:
                fin.note = _join_notes(fin.note, record.note())
                fin.record_error = record.error
        snap = None
        if request.optimization is not None:
            snap = attach_final_simulation(_result_copy(request.optimization), fin.simulation,
                                           fin.status, fin.note, record_error=fin.record_error)
            meta = snap.metadata
            fin.verdict = {"success": bool(snap.success), "message": snap.message,
                           "violations": copy.deepcopy(meta.get("violations") or []),
                           "final_readings": dict(meta.get("final_readings") or {})}
        if record is not None:
            changes = _verdict(snap) if snap is not None else {}
            if snap is not None and snap.metadata.get("record_error"):
                changes["record_error"] = snap.metadata["record_error"]
            changes["final_simulation"] = _final_section(fin)
            with _manifest_lock(request.run_dir):
                if snap is None and fin.record_error and not _manifest_record_error(request.run_dir):
                    # no optimization to judge (a request made without one): the
                    # top level still says the record is incomplete, an earlier reason wins
                    changes["record_error"] = fin.record_error
                fin.manifest_updated = record.write("manifest.json", update_manifest, request.run_dir,
                                                    changes)
            if not fin.manifest_updated:
                fin.manifest_error = record.errors[-1] if record.errors else None
                if fin.record_error is None:
                    fin.note = _join_notes(fin.note, record.note())
                    fin.record_error = record.error
    except Exception as exc:  # noqa: BLE001 - the record must never cost the simulation
        log_exception(exc, "recording the final simulation")
        error = f"{type(exc).__name__}: {exc}"
        fin.record_error = fin.record_error or error
        if request.run_dir and not fin.manifest_updated:
            fin.manifest_error = fin.manifest_error or error
    return fin


def _manifest_record_error(run_dir: str):
    """The top-level "record_error" of the manifest in ``run_dir`` (None: none, or unreadable)."""
    try:
        return read_manifest(run_dir).get("record_error")
    except Exception:  # noqa: BLE001 - update_manifest starts it again and says why
        return None


def abort_final_simulation(request: FinalSimulationRequest, status: str, *,
                           timeout: float = 0.5) -> bool:
    """Mark a final simulation that will not finish (the app closes) in the run folder.

    Only a manifest whose "final_simulation" is still "pending" changes: its
    status becomes ``status``, and the files already in ``final_simulation/`` are
    listed (the one being written then may be incomplete).  Waits at most
    ``timeout`` [s] for the job's own manifest update (that one wins); atomic
    write (:func:`update_manifest`); never raises.  True when the manifest was
    rewritten.
    """
    run_dir = getattr(request, "run_dir", None)
    if not run_dir:
        return False
    try:
        lock = _manifest_lock(run_dir)
        if not lock.acquire(timeout=max(0.0, float(timeout))):
            return False
    except Exception:
        return False
    try:
        section = read_manifest(run_dir).get("final_simulation") or {}
        if section.get("status") not in (None, SIM_PENDING):
            return False
        folder = os.path.join(run_dir, FINAL_FOLDER)
        files = sorted(f"{FINAL_FOLDER}/" + os.path.relpath(os.path.join(root, f), folder).replace(os.sep, "/")
                       for root, _dirs, names in os.walk(folder) for f in names if not f.endswith(".tmp"))
        update_manifest(run_dir, {"final_simulation": {"status": status, "note": None,
                                                       "runtime_seconds": None, "files": files}})
        return True
    except Exception:  # noqa: BLE001 - at exit: never in the way
        return False
    finally:
        lock.release()


_READING_KEYS = ("t_out_min", "t_out_max", "soil_dt")


def _plain_readings(values: dict) -> dict:
    """The readings checked against the limits, as plain floats (missing ones left out)."""
    return {k: float(v) for k, v in values.items() if k in _READING_KEYS and v is not None}


def _drop_last(notes: list, text) -> None:
    """Remove the last ``text`` from ``notes`` (nothing when it is not there)."""
    if text and text in notes:
        del notes[len(notes) - 1 - notes[::-1].index(text)]


def attach_final_simulation(result: OptimizationResult, simulation, status: str,
                            note: Optional[str] = None, *,
                            record_error: Optional[str] = None) -> OptimizationResult:
    """Apply the simulation of ``result``'s final design to ``result`` (in place; returns it).

    ``simulation`` is the :class:`SimulationResult` (None when it was cancelled or
    failed), ``status`` one of :data:`SIM_DONE`, :data:`SIM_CANCELLED`,
    :data:`SIM_FAILED`, ``note`` the reason when there is no simulation (or that
    its record is incomplete), ``record_error`` the first failure of the final
    simulation's record (``FinalSimulationResult.record_error``; it becomes
    ``metadata["record_error"]`` unless the result has one).  The limits are
    checked again with the worse of the optimizer's readings and the simulated
    outlet and, when the run checks the soil limit, the simulated soil at the boundary
    (:func:`with_simulated_readings`; the pump-on steps of a variable flow);
    ``success``, ``message``, ``metadata["violations"]``,
    ``["final_readings"]`` and the notes then are those of
    ``run_optimization(simulate_final=True)``.  The notes also get the map notes of
    the simulation (``metadata["map_notes"]``: a coarser grid, no memory for the
    map) and its flow notes (``metadata["flow_notes"]``: the variable flow, the laminar
    warning; that warning replaces the optimization's own one when it differs).  A note
    already in the notes is not added again.  Applying it again replaces the earlier one.

    Batch P1: the simulation's check becomes the optimization's: ``metadata["free_cooling"]``
    (V-23, with its note); a simulation without it (none, cancelled, failed, or no such
    input) removes it.
    """
    meta = result.metadata
    if record_error and not meta.get("record_error"):
        meta["record_error"] = record_error
    con = meta.get("constraints")
    if con is None:            # not a result of run_optimization: nothing to check again
        meta.update(simulation=simulation, simulation_status=status)
        return result
    notes = list(meta.get("notes") or [])
    _drop_last(notes, meta.get("violations_note"))   # the check without the simulation
    _drop_last(notes, meta.get("simulation_note"))   # an earlier attach
    _drop_last(notes, meta.get("final_check_warning"))
    for text in ((meta.get("simulation_map_notes") or []) + (meta.get("simulation_flow_notes")
                                                              or [])
                 + (meta.get("simulation_check_notes") or [])):
        _drop_last(notes, text)
    sim_meta = getattr(simulation, "metadata", None) or {}
    soil_on = bool(meta.get("soil_constraint"))
    # where the limits apply (batch P1; a result without the key: the outlet)
    reference = fluid_reference.of_metadata(meta)
    final = with_simulated_readings(dict(meta.get("optimizer_readings") or {}), simulation,
                                    soil=soil_on)
    violations = limit_violations(final, con, soil=soil_on, reference=reference)
    # batch P1: the free-cooling check (V-23) of the final simulation
    cooling = sim_meta.get("free_cooling") if simulation is not None else None
    success, message = flag_violations(meta.get("solver_success"), meta.get("solver_message"),
                                       violations)
    # the limits only the final check breaks (the soil averaged down to the final length when
    # the length correction did not check it, the variable flow)
    kept = {v.get("kind") for v in limit_violations(dict(meta.get("optimizer_readings") or {}),
                                                     con, soil=soil_on, reference=reference)}
    warning = final_check_warning(meta.get("soil_averaging"),
                                  [v for v in violations if v.get("kind") not in kept],
                                  checked=meta.get("length_correction") is not None,
                                  flow=sim_meta.get("flow"))
    # the notes this check adds (one already there, e.g. the same record note of the
    # run folder, is not added twice; then it is not the check's to drop either)
    note = note if note and note not in notes else None
    if note:
        notes.append(note)
    map_notes = []
    for text in (sim_meta.get("map_notes") or []):
        if text and text not in notes:
            notes.append(text)
            map_notes.append(text)
    # the final simulation's laminar warning (its own soil and flow) replaces the
    # optimization's one (the soil of the optimization, the constant design flow)
    own_laminar = meta.get("laminar_note")
    if own_laminar and laminar_note(sim_meta.get("flow")) not in (None, own_laminar):
        _drop_last(notes, own_laminar)
    flow_notes = []
    for text in (sim_meta.get("flow_notes") or []):
        if text and text not in notes:
            notes.append(text)
            flow_notes.append(text)
    check_notes = []
    for text in free_cooling_notes(cooling):
        if text and text not in notes:
            notes.append(text)
            check_notes.append(text)
    v_note = violations_note(violations)
    v_note = v_note if v_note and v_note not in notes else None
    if v_note:
        notes.append(v_note)
    warning = warning if warning and warning not in notes else None
    if warning:
        notes.append(warning)
    result.success = bool(success)
    result.message = message
    meta.update(
        simulation=simulation,
        simulation_status=status,
        simulation_note=note,
        violations=violations,
        violations_note=v_note,
        final_check_warning=warning,
        final_readings=_plain_readings(final),
        notes=notes,
    )
    if map_notes:
        meta["simulation_map_notes"] = map_notes
    else:
        meta.pop("simulation_map_notes", None)
    if flow_notes:
        meta["simulation_flow_notes"] = flow_notes
    else:
        meta.pop("simulation_flow_notes", None)
    meta.pop("base_load", None)   # of a batch P1 result (the base-load check was removed)
    for key, value in (("free_cooling", cooling), ("simulation_check_notes", check_notes)):
        if value:
            meta[key] = copy.deepcopy(value)
        else:
            meta.pop(key, None)
    return result


# ---------------------------------------------------------------------------
# entry point
# ---------------------------------------------------------------------------
def run_optimization(
    cfg: OptimizationConfig,
    *,
    run_store: Optional[RunStore] = None,
    progress_cb: Optional[OptimizationSink] = None,
    should_cancel: Optional[Callable[[], bool]] = None,
    simulate_final: bool = True,
) -> OptimizationResult:
    """Optimize one borehole field (``cfg.mode``: "systemdesign" or "length").

    Parameters
    ----------
    cfg:
        Fully-populated :class:`OptimizationConfig` (its ``parameters`` must
        include a ``constraints`` section).
    run_store:
        If given, a reproducible run directory is created (inputs + optimal
        layout + manifest; the final simulation in ``final_simulation/``).  A
        folder that cannot be created or a file that cannot be written does not
        stop the run: the result gets ``metadata["record_error"]`` and a run
        note (without a folder its ``run_dir`` is None).  A run that raises
        leaves a manifest with status "failed" and the error (the exception goes
        on unchanged).
    progress_cb:
        Optional sink receiving :class:`~backend.callbacks.progress.OptimizationProgress`
        each iteration -- feeds the live window -- and
        :class:`~backend.callbacks.progress.SimulationProgress` while the final
        design is simulated.
    should_cancel:
        Optional zero-arg predicate; when it returns True the optimizer stops at
        the next iteration (the last layout is then not simulated), or the
        simulation of the final design between two of its steps.
    simulate_final:
        True: simulate the final design before returning (its outlet joins the
        limit check).  False: return without it (``simulation_status``
        :data:`SIM_PENDING`, the check uses the optimizer's readings); the caller
        simulates it with :class:`FinalSimulationRequest` and applies it with
        :func:`attach_final_simulation`.
    """
    t_start = time.perf_counter()
    # the inputs (batch P1): one InputError listing every problem, else warnings for the notes
    # (the simulation of the final design checks its own inputs in run_simulation)
    from ..validation import add_notes, validate_optimization

    warnings = validate_optimization(cfg)

    record = RunRecord.create(run_store, "optimization", cfg.name, seed=cfg.seed,
                              config_meta=lambda: optimization_meta(cfg))
    try:
        result = _optimize(cfg, record, progress_cb, should_cancel, t_start)
        add_notes(result.metadata, warnings)
        if record is not None:
            _persist(record, cfg, result)
        if simulate_final and not result.metadata.get("cancelled"):
            # the final design simulated, so the results show its fluid temperatures (a
            # cancelled run stops before: its last layout is not simulated); the same
            # steps as the app's separate job, so the run folder gets the same record
            fin = run_final_simulation(FinalSimulationRequest.of(cfg, result),
                                       progress_cb=progress_cb, should_cancel=should_cancel)
            attach_final_simulation(result, fin.simulation, fin.status, fin.note,
                                    record_error=fin.record_error)
            result.runtime_seconds = time.perf_counter() - t_start
        return result
    except BaseException as exc:
        if record is not None:
            record.failed(exc)
        raise


def optimization_meta(cfg: OptimizationConfig, model: Optional[str] = None,
                      depth_mode: Optional[str] = None) -> dict:
    """The "config" of an optimization's manifest (``model``/``depth_mode``: those the run used;
    "peaks": the number of peak events, only with peaks; "flow_control": the fixed spreads
    and the variable flow, only when the BHE system has them; "fluid_reference": where the
    fluid limits apply, only when it is not the outlet)."""
    meta = _optimization_meta(cfg, model, depth_mode)
    n_peaks = peak_count(cfg.build_full_peaks())
    if n_peaks > 0:
        meta["peaks"] = n_peaks
    fc = getattr(cfg, "flow_control", None)
    if fc is not None:
        meta["flow_control"] = fc.to_dict()
    # where T_min / T_max apply (batch P1), only when it is not the outlet
    reference = fluid_reference.normalise(getattr(cfg, "fluid_reference", None))
    if not fluid_reference.is_default(reference):
        meta["fluid_reference"] = reference
    return meta


def _optimization_meta(cfg: OptimizationConfig, model: Optional[str],
                       depth_mode: Optional[str]) -> dict:
    return {
        "mode": cfg.mode, "model": model or cfg.model, "years": cfg.years, "start_year": cfg.start_year,
        "tile_demand": cfg.tile_demand, "step_hours": cfg.step_hours, "dt_seconds": cfg.dt_seconds,
        "n_boreholes": cfg.n_boreholes, "bhe_type": cfg.bhe_type, "seed": cfg.seed,
        "initial_length": cfg.initial_length, "boundary_sensor_spacing": cfg.boundary_sensor_spacing,
        # saved sensor locations of the soil limit (None: every boundary_sensor_spacing m)
        "n_saved_sensors": (len(cfg.sensor_xy) if cfg.polygon is not None
                            and cfg.sensor_xy is not None else None),
        "soil_depth_mode": depth_mode or cfg.soil_depth_mode, "soil_depth": cfg.soil_depth,
        "compute_soil_field": cfg.compute_soil_field, "plot_pad": cfg.plot_pad,
        "plot_coarsity": cfg.plot_coarsity, "solver_options": cfg.solver_options.as_dict(),
        "convergence_thresholds": cfg.solver_options.stop_dict(),
        "flow_configuration_2U": (((cfg.parameters or {}).get("bhe") or {}).get(
            "flow_configuration_2U", "adjacent") if cfg.bhe_type == "2U" else None),
        # where the start layout came from (None: the run made a random one, seed)
        "start_layout": start_layout_meta(cfg.start_info if cfg.start_positions is not None else None),
        # the final length rounded up to this step [m] (None: not rounded), and the depth
        # the soil was averaged down to for the optimization (None: one soil)
        "round_length": cfg.round_length,
        "soil_average_depth": cfg.soil_average_depth,
        "soil_profile": cfg.soil_profile,
    }


def _record_inputs(record: RunRecord, cfg: OptimizationConfig) -> None:
    """A copy of an optimization's inputs in its run folder; the run does not read them
    back, so a file that cannot be written only makes the record incomplete.

    The positional files are GeoJSON in the run's CRS (:mod:`backend.io.loaders`): the
    boreholes, the pilots and the start layout in the frame of the positions
    (``metadata["georef"]``), the property and its sensors in the frame of the area
    (``metadata["area_georef"]``, else the positions' frame).
    """
    meta = cfg.metadata or {}
    georef = meta.get("georef")
    area_georef = meta.get("area_georef") or georef
    points = functools.partial(loaders.write_positions_geojson, georef=georef)
    record.input("parameters", "parameters.yaml", params_builder.write_parameters_yaml, cfg.parameters)
    record.input("demand", "demand.csv", loaders.write_demand_csv, cfg.demand_w)
    if cfg.peaks is not None:
        record.input("peaks", "peaks.csv", write_peak_loads_csv, cfg.peaks)
    if cfg.polygon is not None:
        record.input("property", "property.geojson",
                     functools.partial(loaders.write_polygon_geojson, georef=area_georef),
                     cfg.polygon)
        if cfg.sensor_xy is not None:
            record.input("sensors", "sensors.geojson",
                         functools.partial(loaders.write_positions_geojson, georef=area_georef),
                         cfg.sensor_xy)
    if cfg.fixed_positions is not None:
        record.input("boreholes", "boreholes.geojson", points, cfg.fixed_positions)
    if cfg.pilot_positions is not None and len(cfg.pilot_positions):
        record.input("pilots", "pilots.geojson", points, cfg.pilot_positions)
    if cfg.start_positions is not None and cfg.fixed_positions is None:
        # the start layout from the plant configuration (cells: those stored, or None
        # when the run makes them from the positions)
        k = 0 if cfg.pilot_positions is None else len(cfg.pilot_positions)
        record.input("start_layout", "start_layout.geojson",
                     functools.partial(loaders.write_start_layout_geojson, georef=georef),
                     {"positions": cfg.start_positions,
                      "cells": start_cells(cfg.start_regions, meta.get("start_cells")),
                      "n_pilots": k, "names": meta.get("bhe_names")})


def _optimize(cfg: OptimizationConfig, record: Optional[RunRecord], progress_cb, should_cancel,
              t_start: float) -> OptimizationResult:
    """The optimization itself, up to its result (``record``: the run folder)."""
    if record is not None:
        _record_inputs(record, cfg)
    flat = params_builder.flatten_parameters(cfg.parameters)
    model = cfg.model if cfg.model in MODELS else "coupled1d"
    con = _constraints(flat)
    demand_full = cfg.build_full_demand()
    time_sec = cfg.build_time_seconds(len(demand_full))
    depth_mode, notes = _soil_depth_mode(cfg, model)
    time_step = time_step_info(cfg, len(demand_full))
    if record is not None:
        record.config_meta = lambda: optimization_meta(cfg, model, depth_mode)

    # the convergence thresholds: each path sets callback.feasible (_Run._feasible)
    callback = OptimizationCallback(sink=progress_cb, should_cancel=should_cancel,
                                    stop_length=cfg.solver_options.stop_length,
                                    stop_position=cfg.solver_options.stop_position)
    run = _Run(cfg, flat, con, demand_full, time_sec, model, depth_mode, callback)
    try:
        outcome = run.length_only() if cfg.mode == "length" else run.system_design()
    except ValueError as exc:
        given = cfg.start_positions is not None and given_start(cfg.start_info)
        err = cells_error(exc, con["d_min"], given=given)
        if err is None:
            raise                   # raised for users already, or of no known kind
        raise err from exc
    outcome.notes[:0] = notes + run.geometry_notes
    # the final design against the limits: the readings of the last iterate (the
    # constrained hours) and the full outlet series where the run has it (coupled-1D
    # design); the length correction may replace them; the simulation of the final design
    # (every step) joins later, in attach_final_simulation.  Batch P1: all of them are the
    # fluid temperature the limits apply to (run.reference; outlet_K / events_K too)
    final = dict(callback.last_values)
    if outcome.outlet_K is not None and np.size(outcome.outlet_K):
        T = np.asarray(outcome.outlet_K, dtype=float)[0] - _KELVIN
        final.update(t_out_min=float(np.min(T)), t_out_max=float(np.max(T)))
        # and the outlet at the peak events of that design (peak loads of a monthly table)
        at_peaks = (outcome.events_K or {}).get(0)
        if at_peaks is not None and np.size(at_peaks):
            P = np.asarray(at_peaks, dtype=float).ravel() - _KELVIN
            final.update(t_out_min=min(final["t_out_min"], float(np.min(P))),
                         t_out_max=max(final["t_out_max"], float(np.max(P))))
    readings_opt = _plain_readings(final)
    readings = dict(readings_opt)
    # the final length: rounded up (cfg.round_length; a cancelled run keeps its last length),
    # then checked with the final check's physics (the length correction: the soil averaged
    # down to it, the variable flow), then the soil of the final check averaged down to it
    # (cfg.soil_profile)
    length, rounding, averaging, correction = float(outcome.length), None, None, None
    # the flow of the final check (the variable flow when it applies) and metadata["flow"]
    run.flow, fc_on = _final_check_flow(run, outcome)
    own_laminar = laminar_note(run.flow_info)
    if own_laminar:
        outcome.notes.append(own_laminar)
    if not callback.cancelled:
        if cfg.round_length:
            length = rounded_length(outcome.length, cfg.round_length, con["L_max"])
            rounding = {"step": float(cfg.round_length), "raw": float(outcome.length),
                        "rounded": length, "max_up": max(0.0, length - float(outcome.length))}
            outcome.notes.append(length_rounding_note(rounding))
        correction = _correct_length(run, outcome, length, readings_opt, fc_on)
        if correction is not None:
            length = float(correction["to"])
            readings = dict(correction["readings"])
            outcome.notes += length_correction_notes(correction)
        # (the correction can cancel the run: then it is treated as cancelled, as before)
        if not callback.cancelled:
            averaging = soil_averaging_info(cfg.soil_profile, cfg.soil_average_depth, length)
            outcome.notes += soil_averaging_notes(averaging)
    if depth_mode in ("fixed", "start") and run.eval_xy is not None:
        z_fixed = 0.5 * run._l_start() if depth_mode == "start" else _positive_depth(cfg.soil_depth)
        outcome.notes += shallow_depth_notes([("", length)], z_fixed)
    # also for a length search that stops at L_min (at_min): no window shows the message
    # of a successful run, only its notes
    if not callback.cancelled:
        outcome.notes += min_depth_notes([("", length, con["L_min"], con["L_max"])])
    violations = limit_violations(readings, con, soil=run.eval_xy is not None,
                                  reference=run.reference)
    success, message = flag_violations(outcome.success, outcome.message, violations)
    limits = {"t_min": con["T_min"] - _KELVIN, "t_max": con["T_max"] - _KELVIN,
              "dt_max": con["Delta_T_max_border"] if run.eval_xy is not None else None}
    if not fluid_reference.is_default(run.reference):
        limits["fluid_reference"] = run.reference   # batch P1 (absent: the outlet)
    v_note = violations_note(violations)
    if v_note:
        outcome.notes.append(v_note)

    runtime = time.perf_counter() - t_start
    return OptimizationResult(
        optimal_length=length,
        optimal_positions=np.asarray(outcome.positions, dtype=float).reshape(-1, 2),
        success=bool(success),
        message=message,
        n_iterations=callback.iteration,
        n_boreholes=int(len(outcome.positions)),
        length_history=np.asarray(callback.length_history, dtype=float),
        objective_history=np.asarray(callback.objective_history, dtype=float),
        final_soil_field=None,
        run_dir=record.directory if record is not None else None,
        runtime_seconds=runtime,
        raw_result=outcome.raw,
        metadata={
            "cancelled": callback.cancelled,
            # None: the positions are the table rows, its pilot marks apply
            "n_pilots": run.n_pilots,
            "georef": cfg.metadata.get("georef"),
            "mode": cfg.mode,
            "core": f"optigeos_v2 {model}",
            "model": model,
            "soil_constraint": run.eval_xy is not None,
            "soil_depth_mode": depth_mode if run.eval_xy is not None else None,
            # limits the final design breaks (limit_violations), [] when it keeps them
            "violations": violations,
            # the values checked against the limits: t_out_min/t_out_max [°C] (the fluid
            # temperature the limits apply to), soil_dt [K] (those of the length correction
            # at the reported length when it ran)
            "final_readings": dict(readings),
            # the limits the run kept [°C, K] (dt_max None: no soil limit at the boundary;
            # "fluid_reference": where T_min / T_max apply, only when not the outlet)
            "limits": limits,
            # how the length search ended (None: no length search)
            "length_search": outcome.search,
            # the convergence thresholds of the run [m] and how they ended it (None: they
            # did not; kind "iterations" or "length_search")
            "convergence_thresholds": cfg.solver_options.stop_dict(),
            "early_stop": None if callback.cancelled else outcome.early_stop,
            # the step of the run: the coarser of setting and load profile
            "time_step": time_step,
            # the simulation of the final design (SimulationResult, None when not
            # simulated) and how it went (SIM_DONE, SIM_PENDING, SIM_RUN_CANCELLED, ...)
            "simulation": None,
            "simulation_status": SIM_RUN_CANCELLED if callback.cancelled else SIM_PENDING,
            # the simulation draws a soil map (cfg.compute_soil_field)
            "soil_map": bool(cfg.compute_soil_field),
            # what attach_final_simulation checks again: the limits [K, m], the optimizer's
            # readings (corrected by the length correction when it ran), the solver's own
            # verdict, and the notes the check added
            "constraints": dict(con),
            "optimizer_readings": dict(readings),
            "solver_success": bool(outcome.success),
            "solver_message": outcome.message,
            "violations_note": v_note or None,
            "simulation_note": None,
            # the final length rounded up ({"step", "raw", "rounded", "max_up"} [m]; None:
            # not rounded), the soil of the optimization and of the final check
            # (soil_averaging_info; None: one soil), and the warning of a limit only the
            # final check breaks (attach_final_simulation)
            "length_rounding": rounding,
            "soil_averaging": averaging,
            "final_check_warning": None,
            # the length correction with the final check's physics (_correct_length; None:
            # not needed, nothing evaluated), and the flow: metadata["flow"] of the
            # optimizer's constant design flow (flow_control.flow_info) with "final_check"
            # (the flow of the final check: "constant", "variable", "variable_not_applied"),
            # and the laminar warning of it in the notes (attach_final_simulation replaces it
            # with the final simulation's)
            "length_correction": correction,
            "flow": run.flow_info,
            "laminar_note": own_laminar,
            # the plant's fluid as the app gives it ({"name", "freezing_point"}; display only)
            "fluid": (cfg.metadata or {}).get("fluid"),
            "notes": list(outcome.notes),
        },
    )


def write_convergence_npz(result: OptimizationResult, path: str) -> None:
    """The convergence history of a run: ``length_history``, ``objective_history``."""
    np.savez_compressed(path, length_history=result.length_history,
                        objective_history=result.objective_history)


def manifest_status(result: OptimizationResult) -> str:
    """The manifest status of a finished optimization: "cancelled", "done" or "error"
    (finished without success: not converged or a limit broken)."""
    meta = result.metadata or {}
    return "cancelled" if meta.get("cancelled") else ("done" if result.success else "error")


def _verdict(result: OptimizationResult) -> dict:
    """The manifest fields that the limit check decides (:func:`attach_final_simulation`)."""
    meta = result.metadata or {}
    return {"status": manifest_status(result), "summary": result.to_summary(),
            "success": bool(result.success), "message": result.message,
            "violations": copy.deepcopy(meta.get("violations") or []),
            "final_readings": dict(meta.get("final_readings") or {}),
            "notes": list(meta.get("notes") or [])}


def _final_section(fin: Optional[FinalSimulationResult], status: Optional[str] = None) -> dict:
    """The manifest's "final_simulation": how the simulation of the final design went."""
    if fin is None:
        return {"status": status, "note": None, "runtime_seconds": None, "files": []}
    out = {"status": fin.status, "note": fin.note, "runtime_seconds": fin.runtime_seconds,
           "files": list(fin.files or [])}
    if fin.record_error:
        out["record_error"] = fin.record_error
    return out


def _persist(record: RunRecord, cfg: OptimizationConfig, result: OptimizationResult) -> None:
    """Outputs and manifest of a finished optimization; never raises.

    The final layout and the convergence history; the manifest has the verdict
    so far and the final simulation as "pending" (or "run_cancelled"), which
    :func:`finish_final_simulation` replaces.  A file that cannot be written is
    logged and noted in ``result`` (:meth:`RunRecord.mark`).
    """
    # the final layout in the run's CRS (the frame of the positions, metadata["georef"])
    record.output("bhe_layout", "bhe_layout.geojson",
                  functools.partial(loaders.write_positions_geojson,
                                    georef=(result.metadata or {}).get("georef")),
                  result.optimal_positions)
    record.output("convergence", "convergence.npz", write_convergence_npz, result)
    record.mark(result)
    extra = _verdict(result)
    status, summary = extra.pop("status"), extra.pop("summary")
    extra["setup_notes"] = list((cfg.metadata or {}).get("notes") or [])
    extra["final_simulation"] = _final_section(None, (result.metadata or {}).get("simulation_status"))
    # what the length correction checked and corrected (None: it did not run)
    extra["length_correction"] = copy.deepcopy((result.metadata or {}).get("length_correction"))
    if not record.manifest(status=status, summary=summary, runtime_seconds=result.runtime_seconds,
                           extra=extra):
        record.mark(result)


# ---------------------------------------------------------------------------
# one run
# ---------------------------------------------------------------------------
class _CellsProbe:
    """A geometry manager that keeps the last cell constraint it built (``lin_con``).

    v2's ``CoupledOptimizationManager`` builds its cell constraint inside ``run``
    and does not keep it; the convergence thresholds need it to check the cells.
    Every other attribute is the wrapped manager's.
    """

    def __init__(self, geo):
        self._geo = geo
        self.lin_con = None

    def __getattr__(self, name):
        return getattr(self._geo, name)

    def get_spatial_constraints(self, *args, **kwargs):
        out = self._geo.get_spatial_constraints(*args, **kwargs)
        self.lin_con = out[0]
        return out


class _Run:
    def __init__(self, cfg, flat, con, demand_full, time_sec, model, depth_mode, callback):
        self.cfg, self.flat, self.con = cfg, flat, con
        self.demand_full = np.asarray(demand_full, dtype=float)
        self.time_sec = np.asarray(time_sec, dtype=float)
        self.model, self.depth_mode, self.callback = model, depth_mode, callback
        self.n_pilots: Optional[int] = 0
        self.eval_xy = None
        self.geometry_notes: list = []
        # the peak events of a monthly table on the run axis (PeakEvents), built once and
        # passed to every optimizer path; None without peaks (every path as before)
        full_peaks = getattr(cfg, "build_full_peaks", lambda: None)()
        self.events = peak_events(full_peaks, self.demand_full, getattr(cfg, "step_hours", 0))
        # the flow of the final check (_final_check_flow): the variable flow per step
        # [kg/s, 0 = pump off] when it applies, else None; and metadata["flow"]
        self.flow: Optional[np.ndarray] = None
        self.flow_info: Optional[dict] = None
        # where T_min / T_max apply (batch P1, OW-01) and the shift of that temperature
        # (T_checked = T_out - shift [K], built once from the design flow; E-space with
        # peaks: the steps, then the peak events); None for the outlet (every path as before)
        self.reference = fluid_reference.normalise(getattr(cfg, "fluid_reference", None))
        self.shift: Optional[np.ndarray] = self._fluid_shift()

    def _mcp(self) -> float:
        """m c_p of the total design flow [W/K] (the inlet's ``q / (m c_p)`` of the services)."""
        return float(self.flat["flow_rate_fluid"]) * float(self.flat["specific_heat_capacity_fluid"])

    def _fluid_shift(self) -> Optional[np.ndarray]:
        """The shift of the checked temperature at the design flow (None: the outlet):
        ``w q / (m c_p)`` of every step, with peaks followed by ``w load / (m c_p)`` of every
        peak event (:func:`backend.models.fluid_reference.shift_series`)."""
        if fluid_reference.is_default(self.reference):
            return None
        mcp = self._mcp()
        shift = fluid_reference.shift_series(self.demand_full, mcp, self.reference)
        if self.events is not None:
            at_events = fluid_reference.shift_series(np.asarray(self.events.load_w, dtype=float),
                                                     mcp, self.reference)
            shift = np.concatenate((shift, at_events))
        return shift

    def checked(self, values, ids) -> np.ndarray:
        """The checked temperature of outlet ``values`` [K] at the E ids ``ids`` (the steps,
        then the peak events): ``values - shift[ids]``; ``values`` as they are for the outlet."""
        values = _to_array(values).ravel()
        if self.shift is None:
            return values
        ids = np.asarray(ids, dtype=int).ravel()
        if ids.size != values.size:      # (not the rows of these ids: shown as they are)
            return values
        return values - self.shift[ids]

    def checked_series(self, T) -> np.ndarray:
        """The checked temperature of a whole outlet series ``T`` [K] (the steps, with peaks
        the events appended: E-space); ``T`` itself for the outlet."""
        if self.shift is None:
            return T
        T = _to_array(T).ravel()
        if T.size == self.shift.size:
            return T - self.shift
        if T.size == self.demand_full.size:      # the steps only (no peak events)
            return T - self.shift[:T.size]
        raise ValueError(f"fluid series of {T.size} values, the shift has {self.shift.size} "
                         f"({self.demand_full.size} steps)")

    # --- shared pieces -----------------------------------------------------
    def _sensors(self, wanted: bool):
        """Boundary sensors of the soil constraint, or None when it is off."""
        if not wanted or self.cfg.polygon is None:
            return None
        if self.cfg.sensor_xy is not None:     # the saved sensor locations
            return np.array(self.cfg.sensor_xy, dtype=float)
        # the exterior of every part of the area (holes are not property lines)
        xy = boundary_sensors(self.cfg.polygon, self.cfg.boundary_sensor_spacing)
        return xy if len(xy) else None

    def _soil_wanted(self, default: bool) -> bool:
        flag = (self.cfg.metadata or {}).get("soil_constraint")
        return default if flag is None else bool(flag)

    def _l_start(self) -> float:
        return float(np.clip(self.cfg.initial_length, self.con["L_min"], self.con["L_max"]))

    def _feasible(self, cells=None):
        """``feasible(values, xk)`` of the convergence thresholds (OptimizationCallback).

        The readings within LIMIT_TOL_K of the limits the run checks (the same
        check as at the end of :func:`_optimize`) and the design within CELL_TOL_M of
        its cells; ``cells``: the cell constraint (a LinearConstraint on the
        design vector), a zero-argument function giving it (None while unknown:
        not feasible), or None without cells.
        """
        soil = self.eval_xy is not None
        con = self.con

        def feasible(values, xk):
            if not readings_feasible(values, con, soil=soil):
                return False
            if cells is None:
                return True
            lin_con = cells() if callable(cells) else cells
            return lin_con is not None and cell_excess(lin_con, xk) <= CELL_TOL_M

        return feasible

    def _flat_for(self, nb: int, length: float) -> dict:
        flat = dict(self.flat)
        flat["number_of_boreholes"] = int(nb)
        flat["length"] = float(length)
        return flat

    # Flow convention of the two factories below (2026-11-10, as
    # simulation_service.build_solver): ``flat`` carries the total field flow
    # (the solver splits it for the fluid term, the inlet uses it whole); the
    # resistances and the analytical BHE solution get one borehole's flow.
    def _coupled1d_factory(self, nb: int, l_res: float):
        from optigeos_v2.gradients.coupled_optimization_manager import make_coupled_solver_factory
        from optigeos_v2.src.FLS_classes import BHEAnalyticalSolution, per_borehole_params

        flat = self._flat_for(nb, l_res)
        res = build_resistances(flat, self.cfg.bhe_type, nb, l_res)
        return make_coupled_solver_factory(
            self.demand_full, flat, BHEAnalyticalSolution(per_borehole_params(flat, nb), res),
            res["analytical"]["RD1"],
            n_seg=_N_SEG, t_max=float(self.time_sec[-1]),
            n_times=_N_TIMES, n_fine=_N_FINE,
        )

    def _uniform_solver(self, nb: int, l_res: float, eval_xy):
        from optigeos_v2.src.FLS_classes import BHEAnalyticalSolution, BHEFieldSolver, per_borehole_params

        flat = self._flat_for(nb, l_res)
        res = build_resistances(flat, self.cfg.bhe_type, nb, l_res)
        return BHEFieldSolver(self.demand_full, flat, eval_xy,
                              BHEAnalyticalSolution(per_borehole_params(flat, nb), res),
                              output_celsius=False)

    def _multipop_builder(self, nb: int, l_start: float):
        """The ``ModelBuilder`` of the coupled-2D field: one population per borehole (the
        run's flat parameters at ``l_start``)."""
        from optigeos_v2.multipop.multipop_setup import ModelBuilder

        flat = self._flat_for(nb, l_start)
        pop_defs = [dict(members=[k], kind=self.cfg.bhe_type, system=0, name=f"bhe{k}")
                    for k in range(nb)]
        sys_defs = [dict(load=self.demand_full, flow_total=float(flat["flow_rate_fluid"]))]
        # one borehole's flow in the analytical solution and the fluid term
        return ModelBuilder(flat, pop_defs, sys_defs, self.time_sec, L_ref=100.0,
                            flow_convention="per_borehole")

    def _multipop(self, positions0: np.ndarray, free: list, eval_xy, l_start: float):
        """Coupled-2D field: one population per borehole, one shared design length.

        ``free`` are the boreholes whose positions are design variables (in
        order); the others keep ``positions0``.
        """
        from optigeos_v2.multipop.multipop_optimization import MultiSystemSpec

        positions0 = np.asarray(positions0, dtype=float).reshape(-1, 2)
        nb = len(positions0)
        mb = self._multipop_builder(nb, l_start)
        free = list(free)
        fixed = [k for k in range(nb) if k not in set(free)]

        def positions_of(x):
            x = np.asarray(x, dtype=float)
            pos = positions0.copy()
            if free:
                pos[free] = x[1:].reshape(-1, 2)
            return pos

        def build_fn(x):
            return mb.build(positions_of(x), [float(np.asarray(x)[0])] * nb)

        if free:
            minx, miny, maxx, maxy = self.cfg.polygon.bounds
            pos_lb = np.tile([minx, miny], (len(free), 1)).astype(float)
            pos_ub = np.tile([maxx, maxy], (len(free), 1)).astype(float)
        else:
            pos_lb = pos_ub = np.zeros((0, 2))
        spec = MultiSystemSpec(
            members=[np.arange(nb)], pops_of_system=[list(range(nb))], active=[0],
            active_bhe=free,
            L_bounds={0: (self.con["L_min"], self.con["L_max"])},
            fluid_bounds={0: (self.con["T_min"], self.con["T_max"])},
            pos_lb=pos_lb, pos_ub=pos_ub, soil1={},
            soil2=(None if eval_xy is None
                   else {"xy": eval_xy, "bound": self.con["Delta_T_max_border"]}),
            names=["field"],
        )
        return spec, build_fn, positions_of, fixed

    def _solve_multipop(self, spec, build_fn, positions_of, x0, lin_con, l_start):
        from optigeos_v2.multipop.multipop_optimization import solve_multi_systems

        self.callback.design = lambda xk: (float(xk[0]), positions_of(xk))
        # fluid is the first constraint of solve_multi_systems, soil the second; the fluid
        # rows are the outlet at state.crit[0] (batch P1: shown as the checked temperature)
        self.callback.readings = lambda state: _readings(
            self.checked(state.constr[0], (getattr(state, "crit", None) or [[]])[0]),
            state.constr[1] if self.eval_xy is not None else None)
        self.callback.feasible = self._feasible(lin_con)
        depth = _multipop_depth(self.depth_mode, l_start, self.cfg.soil_depth)
        it_before = self.callback.iteration
        res = solve_multi_systems(
            build_fn, spec, self.time_sec, x0=np.asarray(x0, dtype=float), **depth,
            options=_options(self.cfg), lin_con=lin_con, verbose=False,
            callback=self.callback,
            fluid_bases={},     # the fluid rows' adjoint bases of this one solve (speed-up D)
            # the peak events of the one system (None: no peaks)
            peaks=None if self.events is None else {0: self.events},
            # where the limits apply (batch P1; None: the outlet, as before)
            fluid_shift=None if self.shift is None else {0: self.shift},
        )
        return apply_early_stop(res, self.callback, it_before)

    # --- system design: length + positions ----------------------------------
    def system_design(self) -> _Outcome:
        cfg, con = self.cfg, self.con
        if cfg.polygon is None:
            raise InputError(ui_text("The system design needs an available area for the "
                                     "boreholes."))
        pilots = cfg.pilot_positions
        if pilots is not None and len(pilots) == 0:
            pilots = None
        start = cfg.start_positions
        nb = int(cfg.n_boreholes) if start is None else len(start)
        if pilots is not None and len(pilots) >= nb:
            return self._all_pilots(np.asarray(pilots, dtype=float).reshape(-1, 2))
        if start is not None:
            # the start layout of the plant configuration and its cells: no CVT in the run
            info = cfg.start_info or {}
            geo = geometry_from_layout(
                cfg.polygon, start, cfg.start_regions, fixed_points=pilots,
                notes=list(info.get("notes") or []) + ([info["note"]] if info.get("note") else []),
                beta=info.get("beta"), names=(cfg.metadata or {}).get("bhe_names"))
            self.n_pilots = geo.n_fixed
            positions = np.array(geo.positions, dtype=float)
        else:
            # scripts / the backend API without a start layout: the random CVT of before
            np.random.seed(cfg.seed)
            # convex area: v2's GeometryManager; any other area: convex parts
            geo = make_geometry(cfg.polygon, nb, fixed_points=pilots)
            self.n_pilots = geo.n_fixed
            positions = geo.initialize_layout(
                self.flat["advection_vector"], beta="auto", delta=con["d_min"] / 2.0, seed=cfg.seed)
        self.geometry_notes = list(getattr(geo, "notes", []))
        positions = np.asarray(positions, dtype=float).reshape(-1, 2)
        if geo.n_fixed:
            positions[: geo.n_fixed] = geo.fixed_points
        l_start = self._l_start()
        self.eval_xy = self._sensors(self._soil_wanted(True))
        x0 = np.hstack([[l_start], positions.ravel()])
        if geo.n_fixed:
            # pinned bounds hold only within the solver tolerance: show the pilots exactly
            pilot_xy = np.asarray(geo.fixed_points, dtype=float)

            def design(xk):
                pos = np.asarray(xk[1:], dtype=float).reshape(-1, 2).copy()
                pos[: len(pilot_xy)] = pilot_xy
                return float(xk[0]), pos

            self.callback.design = design

        if self.model == "coupled1d":
            res = self._joint_coupled1d(geo, x0, l_start)
        elif self.model == "uniform":
            res = self._joint_uniform(geo, x0, l_start)
        else:
            res = self._joint_coupled2d(geo, positions, l_start)

        # notes the cells added while the constraints were built (pairs separated
        # across area parts), after the solve
        for note in getattr(geo, "notes", []):
            if note not in self.geometry_notes:
                self.geometry_notes.append(note)
        length = float(res.x[0])
        if self.model == "coupled2d":
            final = self.callback.design(res.x)[1]
        else:
            final = np.asarray(res.x[1:], dtype=float).reshape(-1, 2).copy()
        if geo.n_fixed:
            # pinned bounds hold only within the solver tolerance: report the pilots exactly
            final[: geo.n_fixed] = geo.fixed_points
        return _Outcome(length, final, bool(getattr(res, "success", False)),
                        str(getattr(res, "message", "")), raw=res,
                        outlet_K=getattr(res, "final_outlet", None),
                        events_K=getattr(res, "final_events", None),
                        early_stop=getattr(res, "early_stop", None))

    def _all_pilots(self, pilots: np.ndarray) -> _Outcome:
        """Every borehole is a pilot: the layout is fixed, only the length is optimized."""
        self.n_pilots = len(pilots)
        self.eval_xy = self._sensors(self._soil_wanted(True))
        if self.model == "coupled2d":
            out = self._length_coupled2d(pilots)
        else:
            out = self._length_search(pilots)
        out.positions = pilots.copy()
        out.notes.append(ui_text("All boreholes are pilot boreholes: the layout is fixed, only the "
                                 "length is optimized."))
        return out

    def _joint_coupled1d(self, geo, x0, l_start):
        from optigeos_v2.gradients.coupled_optimization_manager import CoupledOptimizationManager

        nb = int(len(x0) - 1) // 2
        factory = self._coupled1d_factory(nb, l_start)
        n_sensors = 0 if self.eval_xy is None else len(self.eval_xy)
        # the manager builds its cell constraint in run(): the probe keeps it for the
        # convergence thresholds
        probe = _CellsProbe(geo)
        manager = CoupledOptimizationManager(
            factory, probe, self.time_sec, self.con, eval_xy=self.eval_xy, solver="scipy",
            options=_options(self.cfg), verbose=False,
            **_coupled1d_depth(self.depth_mode, n_sensors, l_start, self.cfg.soil_depth),
            peaks=self.events,
            fluid_shift=self.shift,      # batch P1: where the limits apply (None: the outlet)
        )
        # constraints of CoupledOptimizationManager.run: [spatial, fluid (critical hours), soil];
        # the coldest and the warmest constrained hour are shown (batch P1: the checked
        # temperature at the run's primary ids)
        self.callback.readings = lambda state: _readings(
            self.checked(state.constr[1], manager.evaluator.primary_index),
            state.constr[2] if self.eval_xy is not None else None)
        self.callback.feasible = self._feasible(lambda: probe.lin_con)
        x_start = np.asarray(x0, dtype=float)

        def solve(x, extra):
            it_before = self.callback.iteration
            res = manager.run(x_start if x is None else x, self.callback,
                              extra_index=None if not extra else extra.get(0))
            return apply_early_stop(res, self.callback, it_before)

        def outlet(x):
            # batch P1: the checked temperature (the outlet minus the shift; the outlet itself
            # for the outlet), against the plain limits
            L, pos = float(x[0]), np.asarray(x[1:], dtype=float).reshape(-1, 2)
            fsolver = factory(L, pos)
            T = _to_array(fsolver.calculate_avg_outlet_fluid(L, pos, self.time_sec))
            if self.events is None:
                return self.checked_series(T)[None, :]
            from optigeos_v2.peak_pulse import PulseResponse

            # with peak loads also the outlet at every peak event (E ids >= the steps)
            ev = self.events.values(T, PulseResponse.of_solver(fsolver, L))
            if self.shift is not None:
                nt = T.size
                return (T - self.shift[:nt])[None, :], {0: ev - self.shift[nt:]}
            return T[None, :], {0: ev}

        describe = event_describer({0: self.events})
        return solve_with_exchange(
            solve, outlet, {0: (self.con["T_min"], self.con["T_max"])},
            lambda res: {0: list(res.primary_index)},
            cancelled=lambda: self.callback.cancelled,
            note=lambda found, nxt: self.geometry_notes.extend(
                exchange_notes(found, nxt, step_h=self.cfg.step_hours, describe=describe,
                               reference=self.reference)))

    def _joint_uniform(self, geo, x0, l_start):
        from optigeos_v2.src.optimization_manager import OptimizationManager

        nb = int(len(x0) - 1) // 2
        solver = self._uniform_solver(nb, l_start, self.eval_xy)
        manager = OptimizationManager(solver, geo, self.time_sec, self.con,
                                      options=_options(self.cfg), peaks=self.events,
                                      fluid_shift=self.shift)
        if self.eval_xy is None:
            manager.constraints = [manager.lin_con, manager.fluid_con]
            # OptimizationManager.run reads the soil wrapper once more after success
            manager.soil_wrapper.fun = lambda x: np.zeros(1)
        i_fluid = manager.constraints.index(manager.fluid_con)
        i_soil = manager.constraints.index(manager.soil_con) if self.eval_xy is not None else None
        # the fluid rows: the outlet at [min_index, max_index] (batch P1: shown checked)
        self.callback.readings = lambda state: _readings(
            self.checked(state.constr[i_fluid], [manager.min_index, manager.max_index]),
            state.constr[i_soil] if i_soil is not None else None,
            n_min=1)
        self.callback.feasible = self._feasible(manager.lin_con)
        it_before = self.callback.iteration
        res = manager.run(x0, self.callback)
        return apply_early_stop(res, self.callback, it_before)

    def _joint_coupled2d(self, geo, positions, l_start):
        from scipy.optimize import LinearConstraint

        nb = len(positions)
        k = geo.n_fixed
        free = list(range(k, nb))
        spec, build_fn, positions_of, _fixed = self._multipop(positions, free, self.eval_xy, l_start)
        lin_con, _cells = geo.get_spatial_constraints(
            self.con["d_min"], self.con["d_neigh"], has_length_var=True)
        # GeometryManager's rows act on [L, all positions]; the design vector holds
        # the free boreholes only (the pilots' columns are zero)
        keep = np.r_[0, np.arange(1 + 2 * k, 1 + 2 * nb)]
        A = np.asarray(lin_con.A, dtype=float)[:, keep]
        lin_con = LinearConstraint(A, lin_con.lb, lin_con.ub)
        x0 = np.hstack([[l_start], positions[free].ravel()])
        return self._solve_multipop(spec, build_fn, positions_of, x0, lin_con, l_start)

    # --- length only (fixed positions) ----------------------------------------
    def length_only(self) -> _Outcome:
        cfg = self.cfg
        if cfg.fixed_positions is not None:
            positions = np.asarray(cfg.fixed_positions, dtype=float).reshape(-1, 2)
            self.n_pilots = None  # the table rows: their pilot marks apply
        elif cfg.start_positions is not None:
            # a start layout given without fixed positions: its positions
            positions = np.asarray(cfg.start_positions, dtype=float).reshape(-1, 2)
            self.geometry_notes = list((cfg.start_info or {}).get("notes") or [])
        else:
            if cfg.polygon is None:
                raise InputError(ui_text("The length optimization needs borehole positions or "
                                         "an available area."))
            np.random.seed(cfg.seed)
            geo = make_geometry(cfg.polygon, int(cfg.n_boreholes))
            positions = np.asarray(geo.initialize_layout(
                self.flat["advection_vector"], beta="auto", delta=self.con["d_min"] / 2.0,
                seed=cfg.seed), dtype=float).reshape(-1, 2)
            self.geometry_notes = list(getattr(geo, "notes", []))
        # without a stated choice the soil constraint is checked whenever an area is set
        self.eval_xy = self._sensors(self._soil_wanted(True))
        if self.model == "coupled2d":
            return self._length_coupled2d(positions)
        return self._length_search(positions)

    def _length_search(self, positions) -> _Outcome:
        """Root of the largest violation R(L) on [L_min, L_max] (coupled-1D, uniform).

        Any error of an evaluation propagates (the run log keeps its traceback);
        only a limit still violated at L_max means "no feasible length".
        """
        con = self.con
        l_res = 0.5 * (con["L_min"] + con["L_max"])
        newton = self.model == "coupled1d"
        if newton:
            search = _coupled1d_length_class()(self, positions, l_res, self._l_start())
        else:
            search = _UniformLength(self, positions, l_res)
        # the length threshold of the convergence thresholds (both set: SolverOptions)
        opts = self.cfg.solver_options
        stop_length = float(opts.stop_length) if opts.stops_early() else None
        try:
            stop = _search_length(search, con, newton, stop_length=stop_length)
        except _Cancelled:
            last = self.callback.last_length
            return _Outcome(con["L_max"] if last is None else last, positions, False, ui_text("cancelled"))
        # the live view (and the limit check on the last readings) ends on the reported design;
        # report() uses the readings stored for that length (a cached length is not rebuilt,
        # so residual() would leave the readings of another iterate in place)
        if self.callback.last_length is None or abs(self.callback.last_length - stop.length) > 1e-9:
            try:
                search.report(stop.length)
            except _Cancelled:
                pass
        early = None
        if stop.status == "threshold":
            lo, hi = stop.bracket
            early = {"kind": "length_search", "iteration": self.callback.iteration,
                     "length": float(hi - lo), "position": None,
                     "length_threshold": stop_length,
                     "position_threshold": float(opts.stop_position), "streak": None}
        return _Outcome(stop.length, positions, stop.status in ("converged", "at_min", "threshold"),
                        _length_message(stop, con, self.reference), search=stop.as_dict(),
                        early_stop=early)

    def _length_coupled2d(self, positions) -> _Outcome:
        l_start = self._l_start()
        spec, build_fn, positions_of, _fixed = self._multipop(positions, [], self.eval_xy, l_start)
        res = self._solve_multipop(spec, build_fn, positions_of, [l_start], None, l_start)
        return _Outcome(float(res.x[0]), positions, bool(getattr(res, "success", False)),
                        str(getattr(res, "message", "")), raw=res,
                        early_stop=getattr(res, "early_stop", None))


# ---------------------------------------------------------------------------
# the length search: root of the largest violation R(L)
# ---------------------------------------------------------------------------
# v2's LengthOnlyOptimizer.solve as the app called it: solve(method="newton", xtol=1e-3, rtol=1e-4)
_LENGTH_XTOL = 1e-3     # [m] Newton step; Brent bracket
_LENGTH_RTOL = 1e-4     # [K] |R| below this is the root
_LENGTH_MAXITER = 40    # Newton steps


@dataclass
class _LengthStop:
    """How a length search ended.

    ``status``: "converged", "at_min" (L_min is feasible), "infeasible" (R(L_max) > 0),
    "maxiter" (Newton step limit) or "threshold" (the bracket became narrower than
    the length threshold: its feasible end is reported).  ``residual`` is the
    largest violation R [K] at the length ``at`` (> 0: a limit is violated),
    ``active`` its limit.
    """
    length: float
    status: str
    residual: float
    at: float
    active: Optional[str] = None
    steps: int = 0
    bracket: tuple = ()

    def as_dict(self) -> dict:
        """Plain values for the result metadata and the run log."""
        return {"status": self.status, "length": float(self.length),
                "residual": float(self.residual), "at": float(self.at), "active": self.active,
                "steps": int(self.steps), "bracket": [float(b) for b in self.bracket]}


class _Narrow(Exception):
    """The bracket of a length search became narrower than the length threshold."""


def _search_length(search, con: dict, newton: bool, stop_length: Optional[float] = None) -> _LengthStop:
    """Root of the largest violation R(L) on [L_min, L_max] (R falls with L).

    ``search.residual(L)`` gives R and sets ``search.active``; with ``newton``
    (coupled 1D) ``search.residual_and_derivative(L)`` gives R and dR/dL for
    v2's safeguarded Newton (the steps of ``LengthOnlyOptimizer.solve``, which
    does not say why it stopped); otherwise Brent.  "infeasible" only when R
    is still positive at L_max: any error of an evaluation propagates, so the
    run log keeps its traceback.  With ``stop_length`` [m] (the length
    threshold) the search stops once the bracket [lo, hi] -- R(lo) > 0 >= R(hi)
    -- is narrower than it and reports its feasible end ``hi`` ("threshold").
    """
    lo, hi = float(con["L_min"]), float(con["L_max"])
    r_lo = search.residual(lo)
    if r_lo <= 0.0:
        return _LengthStop(lo, "at_min", r_lo, lo, search.active)
    r_hi = search.residual(hi)
    if r_hi > 0.0:
        return _LengthStop(hi, "infeasible", r_hi, hi, search.active, bracket=(lo, hi))
    narrow = stop_length is not None and float(stop_length) > 0.0
    # the feasible end of the bracket: its residual and limit
    feas = {"lo": lo, "hi": hi, "r": r_hi, "active": search.active, "steps": 0}

    def threshold_stop():
        return _LengthStop(feas["hi"], "threshold", feas["r"], feas["hi"], feas["active"],
                           feas["steps"], (feas["lo"], feas["hi"]))

    if narrow and hi - lo < stop_length:
        return threshold_stop()
    if not newton:
        from scipy.optimize import brentq

        if not narrow:
            # brentq raises RuntimeError when it does not converge
            L = float(brentq(search.residual, lo, hi, xtol=_LENGTH_XTOL))
            return _LengthStop(L, "converged", search.residual(L), L, search.active)

        def residual(L):
            R = search.residual(L)
            feas["steps"] += 1
            if R > 0.0:
                feas["lo"] = max(feas["lo"], float(L))
            elif float(L) < feas["hi"]:
                feas.update(hi=float(L), r=float(R), active=search.active)
            if feas["hi"] - feas["lo"] < stop_length:
                raise _Narrow()
            return R

        try:
            L = float(brentq(residual, lo, hi, xtol=_LENGTH_XTOL))
        except _Narrow:
            return threshold_stop()
        return _LengthStop(L, "converged", search.residual(L), L, search.active)
    L = L_last = 0.5 * (lo + hi)
    R = r_hi
    for step in range(1, _LENGTH_MAXITER + 1):
        R, dR = search.residual_and_derivative(L)
        if not np.isfinite(dR):
            run = getattr(search, "_run", None) or getattr(search, "run", None)
            raise numerics_error(
                numerics_context(run.flat, run.demand_full, [L]) if run is not None else None,
                details=f"length search: dR/dL = {dR} at L = {L:.3f} m")
        if abs(R) < _LENGTH_RTOL:
            return _LengthStop(L, "converged", R, L, search.active, step, (lo, hi))
        if R > 0.0:
            lo = max(lo, L)
        else:
            if L < hi:
                feas.update(r=float(R), active=search.active)
            hi = min(hi, L)
        if narrow and hi - lo < stop_length:
            feas.update(lo=lo, hi=hi, steps=step)
            return threshold_stop()
        L_new = L - R / dR if dR != 0.0 else 0.5 * (lo + hi)
        if not (lo < L_new < hi):
            L_new = 0.5 * (lo + hi)
        if abs(L_new - L) < _LENGTH_XTOL:
            return _LengthStop(L_new, "converged", R, L, search.active, step, (lo, hi))
        L_last, L = L, L_new
    # step limit: the shortest length known to be feasible (R(hi) <= 0)
    return _LengthStop(hi, "maxiter", R, L_last, search.active, _LENGTH_MAXITER, (lo, hi))


def _length_message(stop: _LengthStop, con: dict, reference=None) -> str:
    """The result message of a length search (in the app language, like the other run messages).

    ``reference`` (batch P1): where the fluid limits apply; a fluid limit at the BHE inlet or
    on the mean fluid temperature is named with :func:`backend.models.fluid_reference.short`
    (the outlet texts of before otherwise)."""
    if stop.status == "at_min":
        return ui_text("The minimum depth L_min = {l_min:g} m already keeps every limit (a shorter "
                       "borehole may keep them too)").format(l_min=con["L_min"])
    if (stop.status == "infeasible" and stop.active in ("Tmax", "Tmin")
            and not fluid_reference.is_default(reference)):
        if stop.active == "Tmax":
            text = ui_text("No feasible length up to L_max = {l_max:g} m: at L_max the fluid "
                           "temperature ({point}) is {r:.3f} K above T_max")
        else:
            text = ui_text("No feasible length up to L_max = {l_max:g} m: at L_max the fluid "
                           "temperature ({point}) is {r:.3f} K below T_min")
        return text.format(l_max=con["L_max"], r=stop.residual,
                           point=fluid_reference.short(reference))
    if stop.status == "infeasible":
        # the limit behind R
        if stop.active == "Tmax":
            text = ui_text("No feasible length up to L_max = {l_max:g} m: at L_max the outlet "
                           "temperature is {r:.3f} K above T_max")
        elif stop.active == "Tmin":
            text = ui_text("No feasible length up to L_max = {l_max:g} m: at L_max the outlet "
                           "temperature is {r:.3f} K below T_min")
        elif stop.active == "soil":
            text = ui_text("No feasible length up to L_max = {l_max:g} m: at L_max the soil "
                           "temperature at the boundary changes by {r:.3f} K more than ΔT_max")
        else:
            text = ui_text("No feasible length up to L_max = {l_max:g} m: at L_max a limit is "
                           "violated by {r:.3f} K")
        return text.format(l_max=con["L_max"], r=stop.residual)
    if stop.status == "maxiter":
        lo, hi = stop.bracket
        return ui_text("Length search not converged after {steps} steps: the length lies between "
                       "{lo:.2f} and {hi:.2f} m, {hi:.2f} m is reported (feasible); last residual "
                       "R = {r:+.4f} K at L = {at:.2f} m").format(
            steps=stop.steps, lo=lo, hi=hi, r=stop.residual, at=stop.at)
    if stop.status == "threshold":
        lo, hi = stop.bracket
        return ui_text("Length search stopped by the convergence threshold: the length lies "
                       "between {lo:.2f} and {hi:.2f} m (less than the length threshold apart), "
                       "{hi:.2f} m is reported (feasible)").format(lo=lo, hi=hi)
    return ui_text("successful")


# ---------------------------------------------------------------------------
# length search models with live progress
# ---------------------------------------------------------------------------
def _coupled1d_length_class():
    from optigeos_v2.gradients.coupled_optimization_manager import LengthOnlyOptimizer

    class Coupled1DLength(LengthOnlyOptimizer):
        """v2's length search model, reporting every new solver build."""

        active = None   # limit of the last residual: "Tmax", "Tmin" or "soil"

        def __init__(self, run: _Run, positions, l_res, l_start):
            n_sensors = 0 if run.eval_xy is None else len(run.eval_xy)
            super().__init__(
                run._coupled1d_factory(len(positions), l_res), positions, run.time_sec, run.con,
                eval_xy=run.eval_xy, verbose=False,
                **_coupled1d_depth(run.depth_mode, n_sensors, l_start, run.cfg.soil_depth),
                peaks=run.events,
                # batch P1: the Tmax / Tmin terms on the checked temperature (None: outlet)
                fluid_shift=run.shift,
            )
            self._run = run
            self._readings_at = {}   # round(L, 10) -> readings of that length

        def report(self, L):
            """Report length ``L`` to the live view with its own readings (built if needed)."""
            values = self._readings_at.get(round(float(L), 10))
            if values is None:
                self.residual(L)          # a fresh build reports itself
            elif self._run.callback.step(L, self.pos, values):
                raise _Cancelled()

        def _build(self, L, need_grad):
            key = (round(float(L), 10), need_grad)
            fresh = key not in self._cache
            rec = super()._build(L, need_grad)
            if fresh:
                # the outlet series, with peak loads also at every peak event ("E")
                fluid = rec.get("E", rec["T"])
                # NaN compares False and would push the search to L_min: stop instead
                for name, value in (("T", fluid), ("soil_u", rec["soil_u"])):
                    if value is not None and not np.all(np.isfinite(value)):
                        run = self._run
                        raise numerics_error(
                            numerics_context(run.flat, run.demand_full, [float(L)]),
                            details=f"length search: the model gives non-finite {name} "
                                    f"at L = {float(L):.3f} m")
                # the readings of the checked temperature (batch P1; the outlet by default)
                fluid = self._run.checked_series(fluid)
                values = _readings(np.array([fluid.min(), fluid.max()]), rec["soil_u"],
                                   n_min=1)
                self._readings_at[round(float(L), 10)] = values
                if self._run.callback.step(L, self.pos, values):
                    raise _Cancelled()
            return rec

        def _residual_terms(self, rec):
            terms = super()._residual_terms(rec)
            self.active = max(terms, key=lambda t: t[1])[0]
            return terms

    return Coupled1DLength


class _UniformLength:
    """The residual R(L) of the uniform-flux model (searched by Brent, see _search_length)."""

    def __init__(self, run: _Run, positions, l_res):
        self.run = run
        self.pos = np.asarray(positions, dtype=float)
        self.solver = run._uniform_solver(len(self.pos), l_res, run.eval_xy)
        self._cache = {}
        self._readings_at = {}   # round(L, 10) -> readings of that length
        self.active = None   # limit of the last residual: "Tmax", "Tmin" or "soil"

    def report(self, L):
        """Report length ``L`` to the live view with its own readings (computed if needed)."""
        values = self._readings_at.get(round(float(L), 10))
        if values is None:
            self.residual(L)
        elif self.run.callback.step(L, self.pos, values):
            raise _Cancelled()

    def values(self, L):
        """``(T, soil)`` at length ``L``: the outlet series [K] (with peak loads the outlet at
        every peak event appended) and the soil ΔT at the sensors at the end [K] (None
        without the soil limit)."""
        run = self.run
        T = _to_array(self.solver.calculate_avg_outlet_fluid(float(L), self.pos, run.time_sec))
        if run.events is not None:
            from optigeos_v2.peak_pulse import PulseResponse

            # with peak loads: the outlet series and the outlet at every peak event
            T = run.events.extend(T, PulseResponse.of_solver(self.solver, float(L)))
        soil = None
        if run.eval_xy is not None:
            soil = _to_array(self.solver.calculate_DeltaT_soil_temperature(
                float(L), self.pos, run.time_sec, t_eval_idx=-1, gradient=False))
        return T, soil

    def residual(self, L):
        key = round(float(L), 10)
        if key in self._cache:
            value, self.active = self._cache[key]
            return value
        con, run = self.run.con, self.run
        T, soil = self.values(L)
        # batch P1: the limits on the checked temperature (the outlet by default)
        T = run.checked_series(T)
        names, terms = ["Tmax", "Tmin"], [T.max() - con["T_max"], con["T_min"] - T.min()]
        if soil is not None:
            names.append("soil")
            terms.append(float(np.abs(soil).max()) - con["Delta_T_max_border"])
        # NaN compares False (and max() hides it): stop instead
        if not np.all(np.isfinite(terms)):
            raise numerics_error(
                numerics_context(run.flat, run.demand_full, [float(L)]),
                details=f"length search: the model gives non-finite values at L = {float(L):.3f} m "
                        f"({dict(zip(names, map(float, terms)))})")
        i = int(np.argmax(terms))
        value, self.active = float(terms[i]), names[i]
        self._cache[key] = (value, self.active)
        values = _readings(np.array([T.min(), T.max()]), soil, n_min=1)
        self._readings_at[key] = values
        if run.callback.step(L, self.pos, values):
            raise _Cancelled()
        return value


# ---------------------------------------------------------------------------
# the length correction after the optimizer (the soil and flow batch)
# ---------------------------------------------------------------------------
class _Coupled2DLength:
    """The coupled-2D model of a fixed layout at a trial length (one population per
    borehole, as the optimizer's :meth:`_Run._multipop`), for the length correction."""

    def __init__(self, run: _Run, positions):
        self.run = run
        self.pos = np.asarray(positions, dtype=float).reshape(-1, 2)
        self.builder = run._multipop_builder(len(self.pos), run._l_start())

    def values(self, L):
        """``(T, soil)`` at length ``L``, as :meth:`_UniformLength.values` (the soil at the
        run's depth rule, :func:`_multipop_depth`)."""
        from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint

        run = self.run
        model = self.builder.build(self.pos, [float(L)] * len(self.pos), want_grad=False)
        T = np.asarray(model.outlet(run.time_sec), dtype=float)[0]
        if run.events is not None:
            from optigeos_v2.peak_pulse import PulseResponse

            # with peak loads: the outlet series and the outlet at every peak event
            T = run.events.extend(T, PulseResponse.of_multipop(model, 0))
        soil = None
        if run.eval_xy is not None:
            depth = _multipop_depth(run.depth_mode, run._l_start(), run.cfg.soil_depth)
            soil = _to_array(MultiPopSoilConstraint(model, run.eval_xy, **depth)
                             .values(run.time_sec))
        return T, soil


def _final_check_flow(run: _Run, outcome: _Outcome) -> tuple:
    """``(flow, applies)``: the flow of the final check of ``run``'s design.

    With ``cfg.flow_control`` set to the variable flow, an hourly profile and a 1-h step
    (``FlowControl.applies``) the final check uses the variable flow: ``flow`` is its total
    mass flow per step [kg/s, 0 = pump off] (:func:`~backend.services.flow_control.
    flow_series` of the run's load and design flow) and ``applies`` True; otherwise
    ``(None, False)``.  Also sets ``run.flow_info``, the result's ``metadata["flow"]``: the
    optimizer's constant design flow (:func:`~backend.services.flow_control.flow_info`, Re
    per pipe and the borehole resistance at the design flow) with ``"final_check"``, the
    flow of the final check ("constant", "variable" or "variable_not_applied").  The
    optimizer itself always uses the constant design flow.
    """
    cfg, flat = run.cfg, run.flat
    fc = getattr(cfg, "flow_control", None)
    step = time_step_info(cfg, len(run.demand_full))
    applies = fc is not None and fc.applies(step.get("step_h"), step.get("profile_h"))
    flow = None
    if applies:
        flow = flow_series(run.demand_full, float(flat["flow_rate_fluid"]),
                           float(flat["specific_heat_capacity_fluid"]), fc)
    if fc is not None and fc.variable:
        final_check = "variable" if applies else "variable_not_applied"
    else:
        final_check = "constant"
    nb = len(outcome.positions)
    length = float(outcome.length)
    try:
        from optigeos_v2.pipeline import rb_ra

        rb = rb_ra(cfg.bhe_type, build_resistances(run._flat_for(nb, length), cfg.bhe_type, nb,
                                                   length))[0]
        info = flow_info(flat, cfg.bhe_type, nb, run.demand_full, length=length,
                         fc=None if fc is None else replace(fc, variable=False), rb=rb,
                         peaks=cfg.build_full_peaks())
        info["final_check"] = final_check
    except Exception:  # noqa: BLE001 - the flow's metadata and warning never cost the run
        traceback.print_exc()     # the run log keeps it
        info = None
    run.flow_info = info
    return flow, applies


class _FinalLength:
    """R(L) of the final design (positions fixed), with the final check's physics.

    ``R(L) = max(max T̂ - T_max, T_min - min T̂, [ΔT̂ - ΔT_max,border])`` [K] (> 0: a limit is
    broken; it falls with L):

    * T̂: the outlet series [K] of the run's own model (coupled 1D, uniform or coupled 2D) at
      L, with the soil averaged down to L (``cfg.soil_profile``; the flat carries the
      layered ground temperature ``geothermal_profile``) and the resistances at L; with
      peak loads also the outlet at every peak event.  With the variable flow (``flow``)
      T̂ is that series plus the variable-flow correction Δ(L)
      (:func:`~backend.services.flow_control.variable_flow_delta`, recomputed and cached
      at every L), over the pump-on steps only (peak loads need a monthly profile, so they
      never come with it);
    * ΔT̂: the largest |ΔT| at the run's sensors at the end of the run, at the run's depth
      rule (only with the soil limit; the flow does not change it).

    Batch P1 (OW-01): T̂ is the fluid temperature the limits apply to: the outlet minus the
    run's shift (:attr:`_Run.shift`, the design flow), with the variable flow minus
    ``w q / (m(t) c_p)`` on the pump-on steps (:attr:`shift`); the outlet by default.

    Every new evaluation is reported to the live view (``callback.correction_step``); a
    cancel raises :class:`~backend.services.final_check.CorrectionCancelled`.
    """

    def __init__(self, run: _Run, positions, flow=None):
        self.run = run
        self.pos = np.asarray(positions, dtype=float).reshape(-1, 2)
        self.flow = None if flow is None else np.asarray(flow, dtype=float).ravel()
        self.on = None if self.flow is None else self.flow > 0.0
        # the shift of the checked temperature with the variable flow (batch P1): w q / (m(t)
        # c_p) on the pump-on steps; None for the outlet or a constant flow (run.shift then)
        self.shift: Optional[np.ndarray] = None
        if self.flow is not None and run.shift is not None:
            self.shift = fluid_reference.shift_series(
                run.demand_full[:self.flow.size], run._mcp(), run.reference, flow=self.flow,
                design_flow=float(run.flat["flow_rate_fluid"]),
                cp=float(run.flat["specific_heat_capacity_fluid"]))
        self.order: list = []          # the lengths evaluated, in order
        self.flow_classes: Optional[int] = None
        self._cache: dict = {}         # round(L, 6) -> evaluate(L)
        self._delta: dict = {}         # round(L, 6) -> Δ(L) [K]
        self._res_cache: dict = {}     # the resistance sets of the flow classes

    def flat(self, L) -> dict:
        """The run's flat parameters with the soil averaged down to ``L`` (as
        :func:`final_simulation_config`); without a layered ground the run's own."""
        cfg = self.run.cfg
        if cfg.soil_profile and cfg.soil_average_depth is not None:
            params = dict(cfg.parameters)
            params["soil"], _avg = soil_section_at(cfg.parameters.get("soil"), cfg.soil_profile,
                                                   float(L))
            return params_builder.flatten_parameters(params)
        return dict(self.run.flat)

    def cached(self, L) -> Optional[dict]:
        """:meth:`evaluate` of ``L`` when it was evaluated, else None (nothing computed)."""
        return self._cache.get(round(float(L), 6))

    def model_values(self, L) -> tuple:
        """``(T, soil, flat)`` of the run's model at ``L`` (no flow correction): the outlet
        [K] (peak events appended), the soil ΔT at the sensors [K] (None) and the flat."""
        run = self.run
        L = float(L)
        flat = self.flat(L)
        run_l = copy.copy(run)
        run_l.flat = flat
        run_l.callback = OptimizationCallback()    # silent: the correction reports itself
        if run.model == "coupled1d":
            rec = _coupled1d_length_class()(run_l, self.pos, L, run._l_start())._build(L, False)
            T = np.asarray(rec.get("E", rec["T"]), dtype=float).ravel()
            soil = rec["soil_u"]
        elif run.model == "uniform":
            T, soil = _UniformLength(run_l, self.pos, L).values(L)
        else:
            T, soil = _Coupled2DLength(run_l, self.pos).values(L)
        return T, (None if soil is None else _to_array(soil).ravel()), flat

    def delta(self, flat: dict, L) -> np.ndarray:
        """Δ(L) [K] of the variable flow (cached by the length)."""
        key = round(float(L), 6)
        if key not in self._delta:
            run = self.run
            f = dict(flat, number_of_boreholes=len(self.pos), length=float(L))
            try:
                d, stats = variable_flow_delta(
                    f, self.pos, run.demand_full, run.time_sec, run.cfg.bhe_type, self.flow,
                    float(L), should_cancel=run.callback.should_cancel,
                    res_cache=self._res_cache)
            except FlowCancelled:
                run.callback.cancelled = True
                raise CorrectionCancelled() from None
            self._delta[key] = np.asarray(d, dtype=float)
            self.flow_classes = int(stats.get("classes") or 0)
        return self._delta[key]

    def evaluate(self, L) -> dict:
        """``{"R", "active", "readings", "lam"}`` at ``L`` (cached by round(L, 6)): R [K], its
        limit ("Tmax", "Tmin", "soil"), the readings (``t_out_min`` / ``t_out_max`` [°C],
        ``soil_dt`` [K]) and λ of the soil averaged down to L [W/(m·K)]."""
        hit = self.cached(L)
        if hit is not None:
            return hit
        run, con = self.run, self.run.con
        L = float(L)
        T, soil, flat = self.model_values(L)
        if self.flow is not None:
            T = T[:self.flow.size] + self.delta(flat, L)
            if self.shift is not None:     # batch P1: the checked temperature, m(t)
                T = T - self.shift
            T = T[self.on]
        else:
            T = run.checked_series(T)      # batch P1: the outlet minus the shift (E-space)
        names, terms, readings = [], [], {}
        if T.size:
            names += ["Tmax", "Tmin"]
            terms += [float(T.max() - con["T_max"]), float(con["T_min"] - T.min())]
            readings.update(t_out_min=float(T.min() - _KELVIN), t_out_max=float(T.max() - _KELVIN))
        if soil is not None and soil.size:
            dt = float(np.abs(soil).max())
            names.append("soil")
            terms.append(dt - float(con["Delta_T_max_border"]))
            readings["soil_dt"] = dt
        # NaN compares False (and max() hides it): stop instead
        if not terms or not np.all(np.isfinite(terms)):
            raise numerics_error(
                numerics_context(flat, run.demand_full, [L]),
                details=f"length correction: the model gives non-finite values at "
                        f"L = {L:.3f} m ({dict(zip(names, terms))})")
        i = int(np.argmax(terms))
        out = {"R": float(terms[i]), "active": names[i], "readings": readings,
               "lam": float(flat["thermal_conductivity_soil"])}
        self._cache[round(L, 6)] = out
        self.order.append(L)
        if run.callback.correction_step(L, self.pos, readings):
            raise CorrectionCancelled()
        return out

    def residual(self, L) -> float:
        """R(L) [K] (:meth:`evaluate`)."""
        return self.evaluate(L)["R"]

    def report(self, L) -> None:
        """Report ``L`` to the live view again with its cached readings (evaluated if needed),
        so the live view ends on the reported design."""
        hit = self.cached(L)
        if hit is None:
            self.evaluate(L)          # a fresh evaluation reports itself
        elif self.run.callback.correction_step(float(L), self.pos, hit["readings"]):
            raise CorrectionCancelled()


def _lambda_at(profile: Optional[dict], depth) -> Optional[float]:
    """λ [W/(m·K)] of ``profile``'s layers averaged down to ``depth`` (None: no average)."""
    if not profile or depth is None:
        return None
    avg = average_layers(profile.get("layers"), float(depth))
    return None if avg is None else float(avg.conductivity)


_BINDING_SEARCH = ("converged", "threshold", "maxiter", "infeasible")   # "at_min" never binds


def _correct_length(run: _Run, outcome: _Outcome, l0: float, readings_opt: dict,
                    fc_on: bool) -> Optional[dict]:
    """The length correction of a single run: ``metadata["length_correction"]`` (None when
    nothing was evaluated: a cancelled run, or the final check's physics are the
    optimizer's).

    It runs when the soil averaged down to ``l0`` (the rounded final length) differs from the
    soil of the optimization (``cfg.soil_profile`` and ``cfg.soil_average_depth``,
    :func:`~backend.services.final_check.soil_changed`) or when the final check uses the
    variable flow (``fc_on``).  ``R(l0)`` is always evaluated (:class:`_FinalLength`); then
    :func:`~backend.services.final_check.grid_length_search` on the rounding grid
    (:func:`~backend.services.final_check.correction_grid`): a broken limit lengthens the
    design; a binding limit (a length search that ended on a limit, else the optimizer's
    readings within ``BIND_TOL_K`` of a limit) that the final check keeps shortens it.  The
    result length is reported once more, so the live view ends on it.  A cancel during
    the correction gives the status "cancelled" with the optimizer's length ``l0`` (the
    run is then cancelled).
    """
    cfg, con, callback = run.cfg, run.con, run.callback
    if callback.cancelled:
        return None
    l0 = float(l0)
    depth_opt = cfg.soil_average_depth
    soil_on = bool(cfg.soil_profile and depth_opt is not None
                   and soil_changed(cfg.soil_profile, depth_opt, l0))
    if not soil_on and not fc_on:
        return None
    t0 = time.perf_counter()
    basis = correction_basis(soil_on, fc_on)
    step, lo, hi = correction_grid(cfg.round_length, con["L_min"], con["L_max"])
    soil = run.eval_xy is not None
    if outcome.search is not None:
        binds = outcome.search.get("status") in _BINDING_SEARCH
    else:
        binds = limit_margin(readings_opt, con, soil=soil) >= -BIND_TOL_K
    final = _FinalLength(run, outcome.positions, flow=run.flow if fc_on else None)
    try:
        r0 = final.residual(l0)          # the check at the final length: always done
    except CorrectionCancelled:
        g = GridSearch(l0, "cancelled", float("nan"), [])
    else:
        g = grid_length_search(final.residual, l0, lo, hi, step, r0=r0, shorten=binds)
    status, length = g.status, float(g.length)
    if status != "cancelled":
        try:
            final.report(length)
        except CorrectionCancelled:
            status = "cancelled"
    if status == "cancelled":
        length = l0              # the optimizer's length (the run is cancelled)
    if not final.order:
        return None
    at_from, at_to = final.cached(l0), final.cached(length)
    readings = dict(at_to["readings"]) if at_to is not None else dict(readings_opt)
    # the grid length just below the result, when it was evaluated and breaks a limit
    broken_below = [L for L in final.order if L < length - 1e-9 and final.cached(L)["R"] > 0.0]
    below = None
    if broken_below and abs(max(broken_below) - (length - step)) < 1e-6:
        below = float(max(broken_below))
    profile = cfg.soil_profile if soil_on else None
    out = {
        "status": status,
        "basis": basis,
        "from": l0,
        "to": length,
        "raw": float(outcome.length),
        "step": float(step),
        "binds": bool(binds),
        "below": below,
        "l_max": float(hi),
        "depth_opt": None if depth_opt is None else float(depth_opt),
        "lambda_opt": _lambda_at(profile, depth_opt),
        "lambda_from": _lambda_at(profile, l0),
        "lambda_to": _lambda_at(profile, length),
        "evaluations": [{"length": float(L), "residual": final.cached(L)["R"],
                         "active": final.cached(L)["active"],
                         "readings": dict(final.cached(L)["readings"])} for L in final.order],
        "broken_at_from": (limit_violations(at_from["readings"], con, soil=soil,
                                            reference=run.reference)
                           if at_from is not None else []),
        "broken_at_to": (limit_violations(readings, con, soil=soil, reference=run.reference)
                         if at_to is not None else []),
        "readings": readings,
        "optimizer_readings": dict(readings_opt),
        # the limits the optimizer's own result breaks (its soil, the constant flow; the
        # length before rounding), and whether it converged: the note says so when the
        # correction lengthens a layout the optimizer already left beyond a limit
        "optimizer_broken": limit_violations(readings_opt, con, soil=soil,
                                             reference=run.reference),
        "optimizer_converged": bool(outcome.success
                                    or (outcome.search or {}).get("status") == "infeasible"),
        "flow_classes": final.flow_classes if fc_on else None,
        "runtime_seconds": time.perf_counter() - t0,
    }
    # batch P2: the effective groundwater velocity (aquifer layers only) at the three depths,
    # only for a profile that has it (velocity_from / velocity_to: the notes)
    if profile is not None and effective_velocity(profile, l0) is not None:
        out["velocity_opt"] = effective_velocity(profile, depth_opt)
        out["velocity_from"] = effective_velocity(profile, l0)
        out["velocity_to"] = effective_velocity(profile, length)
    return out
