# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""GUI-agnostic progress reporting.

The services report progress as plain *data* objects, never as a plot: the
optimizer's SciPy callback computes the current state and hands an
:class:`OptimizationProgress` to a user-supplied function (a simulation hands
:class:`SimulationProgress` objects).

In the GUI, that function simply emits a Qt ``Signal`` so the live window can
redraw.  In a script/test, it can just ``print``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

import numpy as np

from ..models.results import SoilField

# A progress sink is any callable taking a progress dataclass.
SimulationSink = Callable[["SimulationProgress"], None]
OptimizationSink = Callable[["OptimizationProgress"], None]


@dataclass
class SimulationProgress:
    stage: str                 # "load" | "resistances" | "fluid" | "soil" | "done"
    fraction: float            # 0.0 .. 1.0
    message: str = ""


@dataclass
class OptimizationProgress:
    """State of one optimization iterate (iteration 1 is the start design, as SciPy counts).

    ``iteration`` keeps SciPy's count (``n_iterations``, the run log's "it n" and the
    early stop use it); the live page shows ``iteration - 1``, so the start design is
    its iteration 0 (batch T3).  A length search (positions fixed) has no start design:
    its first two reports are the min. and the max. depth.

    The constraint readings are what the optimizer checks at this iterate; they
    are None when the solver does not report them.  A run of several coupled
    systems also fills ``systems``: one dict per system, in the order of
    ``cfg.metadata["systems"]``, with the keys ``length``, ``positions``,
    ``t_out_min``, ``t_out_max`` and ``soil_dt``; ``hull_dt`` is then the
    reading of the total field on the convex hull of all systems.  A reading is
    None when the run does not check that limit for that system (a simulated
    system's soil, the fluid of a system that is no fluid constraint, the hull
    without a hull limit), also in the reports of the length correction
    (``phase`` "length_correction"), whose last report is the result state.
    """

    iteration: int
    length: float                       # current borehole length [m]
    objective: float                    # current objective value (== length)
    positions: np.ndarray               # (Nb, 2) current layout
    message: str = ""
    soil_field: Optional[SoilField] = None   # populated every `plot_every` iters
    t_out_min: Optional[float] = None   # coldest checked outlet fluid temperature [°C]
    t_out_max: Optional[float] = None   # warmest checked outlet fluid temperature [°C]
    soil_dt: Optional[float] = None     # largest |ΔT| of the soil at the boundary [K]
    systems: Optional[list] = None
    hull_dt: Optional[float] = None
    # SciPy's iteration state (nfev, optimality, constr_violation, ...), for the run log
    solver: Optional[dict] = None
    # change of the design since the previous accepted iterate of the same solve:
    # {"length": largest |ΔL| [m], "position": largest borehole displacement [m], None
    # when no borehole moves in the design}; None for the first iterate of a solve, a
    # repeated iterate (rejected step, barrier restart) and the length search
    change: Optional[dict] = None
    # None: an iterate of the optimizer; "length_correction": a check of the length
    # correction after the optimizer (OptimizationCallback.correction_step)
    phase: Optional[str] = None


_READINGS = ("t_out_min", "t_out_max", "soil_dt")
# successive accepted iterations whose change stays below both convergence thresholds
# before a run stops early (trust-constr starts with a trust radius of 1 m: one small
# step alone is not convergence)
STOP_STREAK = 2
# fields of SciPy's trust-constr state that go into the run log
_SOLVER_STATE = ("nfev", "optimality", "constr_violation", "tr_radius", "barrier_parameter",
                 "cg_niter")


def _solver_state(state) -> Optional[dict]:
    if state is None:
        return None
    out = {}
    for k in _SOLVER_STATE:
        v = getattr(state, k, None)
        if v is None and isinstance(state, dict):
            v = state.get(k)
        if v is not None:
            try:
                out[k] = float(v)
            except (TypeError, ValueError):
                pass
    return out or None


def _state_value(state, key):
    """``state.key`` of SciPy's iteration state (or a dict), None when missing."""
    if state is None:
        return None
    v = getattr(state, key, None)
    if v is None and isinstance(state, dict):
        v = state.get(key)
    return v


def _default_design(xk):
    xk = np.asarray(xk, dtype=float)
    return float(xk[0]), xk[1:].reshape(-1, 2)


class OptimizationCallback:
    """Adapts an :class:`OptimizationProgress` sink to the optimizers.

    SciPy's ``trust-constr`` calls ``callback(xk, state)`` once per iteration and
    stops early if the callback returns ``True``; that return value implements
    cooperative cancellation via ``should_cancel``.  Searches that are not SciPy
    iterations (the length-only root search) call :meth:`step` directly.

    Parameters
    ----------
    sink:
        Called with an :class:`OptimizationProgress` each iteration (may be None).
    should_cancel:
        Zero-arg predicate; when it returns True the optimization stops.
    readings:
        Optional ``readings(state) -> dict`` giving the constraint readings
        (``t_out_min``, ``t_out_max``, ``soil_dt``) from SciPy's iteration state.
    design:
        Optional ``design(xk) -> (length, positions)``; the default reads
        ``xk = [L, x1, y1, x2, y2, ...]``.  Needed when the design vector holds
        only some of the boreholes (fixed pilots, fixed positions).
    stop_length, stop_position:
        Convergence thresholds [m] (None or 0 in either: no early stop).  A SciPy
        solve stops (the callback returns True, ``cancelled`` stays False) after
        :data:`STOP_STREAK` successive accepted iterates whose change from the
        previous one stays below both -- every length (the first ``n_lengths``
        entries of ``xk``) by less than ``stop_length``, every borehole (the
        coordinate pairs after them) by less than ``stop_position`` -- when
        ``feasible(values, xk)`` accepts the current design.  A repeated iterate
        (rejected step, barrier restart) is skipped; the first iterate of a solve
        (``state.nit == 1``, e.g. an exchange round) starts the comparison anew.
        ``early_stop`` then describes the stop (None otherwise; reset per solve).
        Only :meth:`__call__` stops this way, never :meth:`step` (whose True
        means cancel).
    n_lengths:
        Leading entries of ``xk`` that are lengths (a joint run: one per
        optimized plant).
    feasible:
        ``feasible(values, xk) -> bool``: the current design keeps every limit
        (``values``: the readings of :meth:`_readings`); without it no early stop.

    The length correction after the optimizer reports its checks through
    :meth:`correction_step` (``phase`` "length_correction"); they count in
    ``n_correction`` only.  Its reports carry only the readings the optimizer
    reports (the limits the run checks) and end on the result state: a result that
    is not the last check is reported once more (single and joint runs), so
    ``n_correction`` can be one more than the checks evaluated.
    ``last_systems`` / ``last_hull`` keep the per-system readings and the hull
    reading of the last iterate of a joint run.
    """

    def __init__(
        self,
        sink: Optional[OptimizationSink] = None,
        *,
        should_cancel: Optional[Callable[[], bool]] = None,
        readings: Optional[Callable[[Any], dict]] = None,
        design: Optional[Callable[[Any], tuple]] = None,
        stop_length: Optional[float] = None,
        stop_position: Optional[float] = None,
        n_lengths: int = 1,
        feasible: Optional[Callable[[dict, Any], bool]] = None,
    ) -> None:
        self.sink = sink
        self.should_cancel = should_cancel
        self.readings = readings
        self.design = design or _default_design
        self.stop_length = stop_length
        self.stop_position = stop_position
        self.n_lengths = int(n_lengths)
        self.feasible = feasible
        # how the convergence thresholds ended the current solve (None: they did not)
        self.early_stop: Optional[dict] = None
        self._prev_x: Optional[np.ndarray] = None
        self._streak: list = []
        self._feasible_failed = False

        self.iteration = 0
        self.length_history: list[float] = []
        self.objective_history: list[float] = []
        self.cancelled = False
        self.last_length: Optional[float] = None
        self.last_positions: Optional[np.ndarray] = None
        # readings of the last iterate (t_out_min/t_out_max [°C], soil_dt [K]): the final
        # design's values for the limit check at the end of a run
        self.last_values: dict = {}
        # a joint run: the per-system readings and the hull reading of the last iterate
        self.last_systems: Optional[list] = None
        self.last_hull: Optional[float] = None
        # checks of the length correction reported so far (correction_step)
        self.n_correction = 0
        self._readings_failed = False
        self._solver: Optional[dict] = None

    def _readings(self, state) -> dict:
        if self.readings is None or state is None:
            return {}
        try:
            values = self.readings(state) or {}
        except Exception:
            # Live telemetry must never crash the optimization run; the run log
            # (stderr of the run thread) keeps the first traceback.
            if not self._readings_failed:
                self._readings_failed = True
                import traceback

                traceback.print_exc()
            return {}
        return values

    def stops_early(self) -> bool:
        """Both convergence thresholds are set (> 0)."""
        return all(v is not None and float(v) > 0.0 for v in (self.stop_length, self.stop_position))

    def _change(self, xk, state) -> Optional[dict]:
        """The change of the raw design vector since the previous accepted iterate.

        None for the first iterate of a solve (``nit`` 1, or a vector of another
        size: the comparison starts anew) and for a repeated iterate.
        """
        x = np.asarray(xk, dtype=float).ravel()
        nit = _state_value(state, "nit")
        try:
            first = nit is not None and int(nit) <= 1
        except (TypeError, ValueError):
            first = False
        if first or self._prev_x is None or self._prev_x.shape != x.shape:
            self._prev_x = x.copy()
            self._streak = []
            self.early_stop = None
            return None
        if np.array_equal(x, self._prev_x):
            return None          # rejected step / barrier restart: no new iterate
        d = x - self._prev_x
        self._prev_x = x.copy()
        n = min(max(self.n_lengths, 0), d.size)
        dl = float(np.max(np.abs(d[:n]))) if n else 0.0
        m = (d.size - n) // 2
        p = d[n:n + 2 * m].reshape(-1, 2)
        # None: the design vector has no positions (a length-only solve)
        dp = float(np.max(np.hypot(p[:, 0], p[:, 1]))) if m else None
        return {"length": dl, "position": dp}

    def _converged(self, xk, change: Optional[dict], values: dict) -> bool:
        """The convergence thresholds end the solve at this iterate (sets ``early_stop``)."""
        if change is None or not self.stops_early():
            return False
        dp = change.get("position")
        if not (change["length"] < float(self.stop_length)
                and (dp is None or dp < float(self.stop_position))):
            self._streak = []
            return False
        self._streak = (self._streak + [change])[-STOP_STREAK:]
        if len(self._streak) < STOP_STREAK or not values or self.feasible is None:
            return False
        try:
            ok = bool(self.feasible(values, xk))
        except Exception:
            # the check must never crash the run: no early stop (first traceback kept)
            if not self._feasible_failed:
                self._feasible_failed = True
                import traceback

                traceback.print_exc()
            ok = False
        if not ok:
            return False
        moves = [c["position"] for c in self._streak if c.get("position") is not None]
        self.early_stop = {
            "kind": "iterations",
            "iteration": self.iteration,
            # the largest change over the last STOP_STREAK iterations [m] (position None:
            # no borehole is a design variable)
            "length": max(c["length"] for c in self._streak),
            "position": max(moves) if moves else None,
            "length_threshold": float(self.stop_length),
            "position_threshold": float(self.stop_position),
            "streak": STOP_STREAK,
        }
        return True

    def step(self, length: float, positions, values: Optional[dict] = None,
             change: Optional[dict] = None) -> bool:
        """Record one iterate and report it; True when the run should stop (cancel)."""
        self.last_values = {k: (values or {}).get(k) for k in _READINGS}
        self.last_systems = (values or {}).get("systems")
        self.last_hull = (values or {}).get("hull_dt")
        self.iteration += 1
        length = float(length)
        positions = np.asarray(positions, dtype=float).reshape(-1, 2)
        self.last_length, self.last_positions = length, positions
        self.length_history.append(length)
        self.objective_history.append(length)

        if self.sink is not None:
            extra = {k: (values or {}).get(k) for k in ("systems", "hull_dt")}
            values = {k: (values or {}).get(k) for k in _READINGS}
            progress = OptimizationProgress(
                iteration=self.iteration,
                length=length,
                objective=length,
                positions=positions,
                message=f"iter {self.iteration}: L = {length:.2f} m",
                solver=self._solver,
                change=None if change is None else dict(change),
                **values,
                **extra,
            )
            try:
                self.sink(progress)
            except Exception:
                # A misbehaving UI sink must not abort the computation.
                pass
        self._solver = None

        if self.should_cancel is not None and self.should_cancel():
            self.cancelled = True
            return True
        return False

    def correction_step(self, length: float, positions, values: Optional[dict] = None) -> bool:
        """One evaluation of the length correction for the live view and the run log.

        ``n_correction`` += 1; reports an :class:`OptimizationProgress` with ``iteration``
        ``self.iteration + n_correction``, ``objective`` = ``length``, ``phase``
        "length_correction" and the readings of ``values`` (``t_out_min``, ``t_out_max``,
        ``soil_dt``, ``systems``, ``hull_dt``).  Changes none of ``iteration``,
        ``length_history``, ``objective_history``, ``last_values``, ``last_length``,
        ``last_positions`` or the early-stop state.  True (and ``cancelled`` = True) when
        the run should stop (cancel).
        """
        self.n_correction += 1
        length = float(length)
        if self.sink is not None:
            values = values or {}
            progress = OptimizationProgress(
                iteration=self.iteration + self.n_correction,
                length=length,
                objective=length,
                positions=np.asarray(positions, dtype=float).reshape(-1, 2),
                message=f"length correction {self.n_correction}: L = {length:.2f} m",
                phase="length_correction",
                **{k: values.get(k) for k in _READINGS + ("systems", "hull_dt")},
            )
            try:
                self.sink(progress)
            except Exception:
                # A misbehaving UI sink must not abort the computation.
                pass
        if self.should_cancel is not None and self.should_cancel():
            self.cancelled = True
            return True
        return False

    def __call__(self, xk, state=None) -> bool:
        """SciPy's per-iteration callback: report the iterate; True stops the solve
        (cancel, or the convergence thresholds: see ``early_stop``)."""
        length, positions = self.design(xk)
        try:
            self._solver = _solver_state(state)
        except Exception:
            self._solver = None
        try:
            change = self._change(xk, state)
        except Exception:
            change = None
        values = self._readings(state)
        if self.step(length, positions, values, change=change):
            return True
        return self._converged(xk, change, values)


def _to_array(x) -> np.ndarray:
    """Return a plain float ndarray from a value that may be a Pint quantity."""
    mag = getattr(x, "magnitude", x)
    return np.asarray(mag, dtype=float)
