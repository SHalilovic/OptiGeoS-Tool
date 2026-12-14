# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the convergence thresholds (about 40 s, about 300 MB).

    python test/checks/stop_threshold_check.py           # logic checks + S3_multi_length
    python test/checks/stop_threshold_check.py --full    # + S2_systemdesign, S2_length (4-5 min)
    python test/checks/stop_threshold_check.py --design  # + S2_systemdesign only (--length: S2_length)

The optimization settings' convergence thresholds (``stop_length`` /
``stop_position`` [m], ``SolverOptions``) stop a run before its iteration limit
after two successive accepted iterations below both, when the design keeps every
limit (``backend.callbacks.progress.OptimizationCallback``,
``backend.services.optimization_service.apply_early_stop``).  Checked:

* the callback on a made-up sequence of SciPy states: a repeated iterate (rejected
  step, barrier restart) is skipped, ``nit`` 1 (a new solve, an exchange round)
  starts anew, one small step is not enough, a large one in between resets, an
  infeasible design does not stop, a threshold of 0 or None never stops, "below"
  is strict, a cancel stays a cancel, ``step()`` (the length search) never stops
  early, the joint ΔL is the largest over the lengths and Δp the largest
  borehole displacement, a length-only design has no Δp;
* ``apply_early_stop``, ``cell_excess`` (a distance in metres), ``readings_feasible``,
  ``SolverOptions`` (the thresholds never reach SciPy), ``gui_adapter.stop_thresholds``;
* the length search (Newton and Brent) on a made-up residual: without the threshold
  as before, with it the feasible end of a bracket narrower than the threshold; a
  Newton search that converges before its bracket narrows ends as before;
* SciPy's trust-constr on a small problem: the callback's True ends the solve
  (status 3) on the iterate the callback saw; the result counts as converged;
* ``S3_multi_length`` as the app builds it (default thresholds 0.5 / 0.1 m): the
  thresholds stop it at iteration 7 with their message, on the same design as the
  run without thresholds (which ends there by SciPy's gtol);
* with ``--full``: ``S2_systemdesign`` (coupled 1D, max. 20 iterations) with a
  position threshold of 15 m stops early (its default 0.1 m does not: the
  positions still move); ``S2_length`` with L_min 10 m (about 2 x 9 evaluations):
  the Newton search stops on the feasible end of a bracket narrower than 0.5 m,
  or, when its steps approach the root from one side (as on 2026-11-15: bracket
  [39.55, 45] m), ends as without the threshold.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import contextlib
import copy
import io
import os
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain Δ, ≤, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)
from backend.callbacks.progress import STOP_STREAK, OptimizationCallback  # noqa: E402
from backend.services import optimization_service as osvc  # noqa: E402

FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


class FakeState:
    """What the callback reads of SciPy's state: ``nit`` and (here) the readings."""

    def __init__(self, nit, values):
        self.nit = nit
        self.values = values


GOOD = {"t_out_min": 5.0, "t_out_max": 30.0, "soil_dt": 1.0}


def make_callback(stop_length=0.5, stop_position=0.125, n_lengths=1, feasible=True,
                  should_cancel=None, sink=None):
    """A callback whose readings are the state's own and whose check returns ``feasible``
    (a bool, or a function of the readings)."""
    def design(xk):
        xk = np.asarray(xk, float)
        return float(xk[0]), xk[n_lengths:].reshape(-1, 2)

    cb = OptimizationCallback(
        sink=sink, should_cancel=should_cancel, readings=lambda st: st.values, design=design,
        stop_length=stop_length, stop_position=stop_position, n_lengths=n_lengths,
        feasible=(feasible if callable(feasible) else (lambda v, xk: feasible)))
    return cb


def run_sequence(cb, steps):
    """Feed ``[(nit, x, values)]``; the callback's return per step."""
    return [bool(cb(np.asarray(x, float), FakeState(nit, values))) for nit, x, values in steps]


def x_of(L, *pos):
    return [L, *pos]


# --------------------------------------------------------------------------- callback
def check_callback():
    print("\n--- callback (made-up SciPy states) ---")
    # exactly representable steps: 0.0625 m (< 0.125) and 0.125 m (not < 0.125)
    base = x_of(100.0, 0.0, 0.0, 10.0, 0.0)

    cb = make_callback()
    out = run_sequence(cb, [
        (1, base, GOOD),                                   # start of the solve
        (2, x_of(99.75, 0.0625, 0.0, 10.0, 0.0), GOOD),    # small 1
        (3, x_of(99.75, 0.0625, 0.0, 10.0, 0.0), GOOD),    # repeated x (rejected step)
        (4, x_of(99.5, 0.0625, 0.0625, 10.0, 0.0), GOOD),  # small 2 -> stop
    ])
    check(out == [False, False, False, True] and not cb.cancelled,
          f"two small accepted steps stop, the repeated iterate in between is skipped ({out})")
    es = cb.early_stop or {}
    check(es.get("iteration") == 4 and es.get("length") == 0.25 and es.get("position") == 0.0625
          and es.get("streak") == STOP_STREAK == 2 and es.get("kind") == "iterations",
          f"early_stop record: iteration 4, largest ΔL 0.25 m, Δp 0.0625 m ({es})")

    cb = make_callback()
    out = run_sequence(cb, [
        (1, base, GOOD),
        (2, x_of(99.75, 0.0, 0.0, 10.0, 0.0), GOOD),       # small
        (3, x_of(99.0, 0.0, 0.0, 10.0, 0.0), GOOD),        # ΔL 0.75: resets
        (4, x_of(98.75, 0.0, 0.0, 10.0, 0.0), GOOD),       # small 1
        (5, x_of(98.5, 0.0, 0.0, 10.0, 0.0), GOOD),        # small 2 -> stop
    ])
    check(out == [False, False, False, False, True],
          f"one small step alone does not stop, a large step resets the count ({out})")

    cb = make_callback()
    out = run_sequence(cb, [
        (1, base, GOOD),
        (2, x_of(100.0, 0.125, 0.0, 10.0, 0.0), GOOD),     # Δp == threshold: not below
        (3, x_of(100.0, 0.25, 0.0, 10.0, 0.0), GOOD),
    ])
    check(out == [False, False, False], f"a change equal to the threshold does not count ({out})")

    cb = make_callback()
    out = run_sequence(cb, [
        (1, base, GOOD),
        (2, x_of(99.5, 0.0, 0.0, 10.0, 0.0), GOOD),        # ΔL == 0.5: not below
        (3, x_of(99.0, 0.0, 0.0, 10.0, 0.0), GOOD),
    ])
    check(out == [False, False, False], f"ΔL equal to the length threshold does not count ({out})")

    bad = dict(GOOD, t_out_max=99.0)
    feasible = lambda v, xk: v["t_out_max"] < 40.0  # noqa: E731
    cb = make_callback(feasible=feasible)
    out = run_sequence(cb, [
        (1, base, GOOD),
        (2, x_of(99.75, 0.0, 0.0, 10.0, 0.0), bad),
        (3, x_of(99.5, 0.0, 0.0, 10.0, 0.0), bad),         # small twice, but infeasible
        (4, x_of(99.25, 0.0, 0.0, 10.0, 0.0), GOOD),       # still small, feasible -> stop
    ])
    check(out == [False, False, False, True],
          f"an infeasible design does not stop; the next small feasible one does ({out})")

    cb = make_callback()
    out = run_sequence(cb, [
        (1, base, GOOD),
        (2, x_of(99.75, 0.0, 0.0, 10.0, 0.0), GOOD),       # small 1 of solve 1
        (1, x_of(99.75, 0.0, 0.0, 10.0, 0.0), GOOD),       # a new solve (exchange round)
        (2, x_of(99.5, 0.0, 0.0, 10.0, 0.0), GOOD),        # small 1 of solve 2
        (3, x_of(99.25, 0.0, 0.0, 10.0, 0.0), GOOD),       # small 2 -> stop
    ])
    check(out == [False, False, False, False, True],
          f"nit 1 (a new solve) starts the comparison and the count anew ({out})")
    check(cb.early_stop is not None and cb.early_stop["iteration"] == 5,
          "the early stop belongs to the second solve (iteration 5)")
    # the record of an earlier solve is cleared by the next one's start
    run_sequence(cb, [(1, x_of(80.0, 0.0, 0.0, 10.0, 0.0), GOOD)])
    check(cb.early_stop is None, "a new solve clears the earlier solve's early_stop")

    for sl, sp in ((0.0, 0.125), (0.5, 0.0), (None, 0.125), (0.5, None)):
        cb = make_callback(stop_length=sl, stop_position=sp)
        out = run_sequence(cb, [(1, base, GOOD)] + [
            (k, x_of(100.0 - 0.0625 * k, 0.0, 0.0, 10.0, 0.0), GOOD) for k in range(2, 8)])
        check(not any(out) and cb.early_stop is None,
              f"thresholds ({sl}, {sp}): no early stop")

    cb = make_callback(should_cancel=lambda: True)
    out = run_sequence(cb, [
        (1, base, GOOD), (2, x_of(99.75, 0.0, 0.0, 10.0, 0.0), GOOD),
        (3, x_of(99.5, 0.0, 0.0, 10.0, 0.0), GOOD)])
    check(all(out) and cb.cancelled and cb.early_stop is None,
          "a cancel stops every iterate, as a cancel (no early_stop)")

    cb = make_callback(feasible=lambda v, xk: 1 / 0)
    with contextlib.redirect_stderr(io.StringIO()) as err:     # the traceback it prints once
        out = run_sequence(cb, [(1, base, GOOD)] + [
            (k, x_of(100.0 - 0.0625 * k, 0.0, 0.0, 10.0, 0.0), GOOD) for k in range(2, 5)])
    check(not any(out) and err.getvalue().count("ZeroDivisionError") == 1,
          "a check that raises never stops the run (its traceback printed once)")

    cb = make_callback()
    cb.readings = lambda st: {}
    out = run_sequence(cb, [(1, base, GOOD)] + [
        (k, x_of(100.0 - 0.0625 * k, 0.0, 0.0, 10.0, 0.0), GOOD) for k in range(2, 5)])
    check(not any(out), "without readings no early stop")

    # joint: two lengths, then the free boreholes
    cb = make_callback(n_lengths=2)
    xj = [100.0, 80.0, 0.0, 0.0, 5.0, 5.0]
    changes = []
    cb.sink = lambda p: changes.append(p.change)
    out = run_sequence(cb, [
        (1, xj, GOOD),
        (2, [99.75, 79.5625, 0.0, 0.0, 5.0625, 5.0], GOOD),   # ΔL max 0.4375, Δp 0.0625
        (3, [99.5, 79.125, 0.0, 0.0, 5.0625, 5.0], GOOD),
    ])
    check(changes[1] == {"length": 0.4375, "position": 0.0625} and out == [False, False, True],
          f"joint: ΔL is the largest over the lengths, Δp per borehole ({changes[1]}, {out})")
    cb = make_callback(n_lengths=2)
    run_sequence(cb, [(1, xj, GOOD)])
    ch = cb._change(np.array([100.0, 80.0, 0.0, 0.0, 5.0 + 0.3, 5.0 + 0.4]), FakeState(2, GOOD))
    check(abs(ch["position"] - 0.5) < 1e-12 and ch["length"] == 0.0,
          f"Δp is the Euclidean displacement of a borehole (0.3, 0.4) -> 0.5 m ({ch})")

    # length only: no positions in the design vector
    cb = make_callback()
    changes = []
    cb.sink = lambda p: changes.append(p.change)
    out = run_sequence(cb, [(1, [60.0], GOOD), (2, [59.75], GOOD), (3, [59.625], GOOD)])
    check(out == [False, False, True] and changes[1] == {"length": 0.25, "position": None}
          and cb.early_stop["position"] is None,
          f"a length-only design: no Δp, the length threshold alone stops ({out}, {changes[1]})")

    # the length search reports through step(): never an early stop there
    cb = make_callback()
    flags = [cb.step(60.0 - 0.01 * k, np.zeros((2, 2)), GOOD) for k in range(6)]
    check(not any(flags) and cb.early_stop is None, "step() (the length search) never stops early")


# --------------------------------------------------------------------------- helpers
def check_helpers():
    print("\n--- service helpers, options ---")
    from scipy.optimize import LinearConstraint, OptimizeResult

    from backend.models.config import DEFAULT_STOP_LENGTH, DEFAULT_STOP_POSITION, SolverOptions
    from gui.core import gui_adapter

    cb = make_callback()
    run_sequence(cb, [(1, [60.0], GOOD), (2, [59.75], GOOD), (3, [59.625], GOOD)])
    res = OptimizeResult(x=np.array([59.625]), success=False, status=3,
                         message="`callback` function requested termination.")
    out = osvc.apply_early_stop(copy.deepcopy(res), cb, it_before=0)
    check(out.success and out.early_stop == cb.early_stop and out.status == 3
          and out.message.startswith("Stopped by the convergence thresholds"),
          f"apply_early_stop: converged, own message ({out.message!r})")
    out = osvc.apply_early_stop(copy.deepcopy(res), cb, it_before=3)
    check(not out.success and "early_stop" not in out,
          "apply_early_stop: an early stop of an earlier solve (iteration <= it_before) is not this one's")
    cb.cancelled = True
    out = osvc.apply_early_stop(copy.deepcopy(res), cb, it_before=0)
    check(not out.success, "apply_early_stop: a cancelled run stays cancelled")
    msg = osvc.early_stop_message({"length": 0.1234, "position": 0.05, "length_threshold": 0.5,
                                   "position_threshold": 0.1, "streak": 2})
    check("0.123 m" in msg and "0.050 m" in msg and "threshold 0.1 m" in msg,
          f"message with positions: {msg!r}")

    # a 10 x 10 m cell, rows as long as the edges (as voronoi_creator builds them)
    A = np.array([[0.0, 0.0, -10.0], [0.0, 10.0, 0.0], [0.0, 0.0, 10.0], [0.0, -10.0, 0.0]])
    ub = np.array([0.0, 100.0, 100.0, 0.0])
    lin = LinearConstraint(A, -np.inf, ub)
    check(osvc.cell_excess(lin, [50.0, 5.0, 5.0]) == 0.0, "cell_excess inside: 0")
    e = osvc.cell_excess(lin, [50.0, 10.002, 5.0])
    check(abs(e - 0.002) < 1e-12, f"cell_excess 2 mm outside: {e:.6g} m (a distance, not x edge length)")
    check(osvc.cell_excess(None, [1.0]) == 0.0, "cell_excess without cells: 0")

    con = {"T_min": 273.15 - 3.0, "T_max": 273.15 + 40.0, "Delta_T_max_border": 2.0}
    rf = osvc.readings_feasible
    check(rf({"t_out_min": -3.0, "t_out_max": 40.019, "soil_dt": 2.019}, con),
          "readings within 0.02 K of the limits: feasible")
    check(not rf({"t_out_min": -3.0, "t_out_max": 40.021, "soil_dt": 1.0}, con),
          "T_max exceeded by 0.021 K: not feasible")
    check(not rf({"t_out_min": -3.0, "t_out_max": 30.0}, con),
          "a missing soil reading (soil checked): not feasible")
    check(rf({"t_out_min": -3.0, "t_out_max": 30.0}, con, soil=False),
          "no soil reading needed without the soil limit")
    check(not rf({"t_out_min": float("nan"), "t_out_max": 30.0, "soil_dt": 1.0}, con),
          "a NaN reading: not feasible")

    opts = SolverOptions(maxiter=20, stop_length=0.5, stop_position=0.1)
    check("stop_length" not in opts.as_dict() and "stop_position" not in opts.as_dict(),
          "SolverOptions.as_dict: the thresholds never reach SciPy")
    check(opts.stop_dict() == {"stop_length": 0.5, "stop_position": 0.1, "active": True}
          and SolverOptions().stop_dict()["active"] is False
          and not SolverOptions(stop_length=0.5, stop_position=0.0).stops_early(),
          "SolverOptions.stop_dict / stops_early (default off, 0 off)")
    st = gui_adapter.stop_thresholds
    defaults = (DEFAULT_STOP_LENGTH, DEFAULT_STOP_POSITION)
    check(defaults == (0.5, 0.1) and st(None) == defaults and st({}) == defaults
          and st({"stop_length": None, "stop_position": ""}) == defaults,
          "stop_thresholds: missing or blank -> defaults 0.5 / 0.1 m")
    check(st({"stop_length": 0, "stop_position": "0,25"}) == (0.0, 0.25)
          and st({"stop_length": -1, "stop_position": "x"}) == defaults,
          "stop_thresholds: 0 kept (off), a comma read, negative / not a number -> default")


# --------------------------------------------------------------------------- length search
class FakeSearch:
    """R(L) = -atan((L - root) / s): a decreasing residual; Newton's steps can straddle the root."""

    def __init__(self, root=73.3, s=5.0):
        self.root, self.s, self.active, self.calls = root, s, None, 0

    def residual(self, L):
        self.calls += 1
        self.active = "Tmax"
        return float(-np.arctan((L - self.root) / self.s))

    def residual_and_derivative(self, L):
        u = (L - self.root) / self.s
        return self.residual(L), float(-1.0 / (self.s * (1.0 + u * u)))


def check_length_search():
    print("\n--- length search (made-up residual) ---")
    con = {"L_min": 10.0, "L_max": 150.0}
    # Newton: root 73.1 m makes the steps straddle the root slowly (the bracket narrows);
    # Brent narrows it anyway
    for newton, root in ((True, 73.1), (False, 73.3)):
        name = "Newton" if newton else "Brent"
        s0 = FakeSearch(root)
        plain = osvc._search_length(s0, con, newton)
        check(plain.status == "converged" and abs(plain.length - root) < 2e-3,
              f"{name} without threshold: converged at {plain.length:.4f} m ({s0.calls} evaluations)")
        s1 = FakeSearch(root)
        stop = osvc._search_length(s1, con, newton, stop_length=0.5)
        n1 = s1.calls
        lo, hi = stop.bracket
        check(stop.status == "threshold" and hi - lo < 0.5 and stop.length == hi
              and s1.residual(hi) <= 0.0 and s1.residual(lo) > 0.0 and 0.0 <= hi - root < 0.5
              and stop.residual == s1.residual(hi) and stop.active == "Tmax",
              f"{name} with 0.5 m: stops on the feasible end {hi:.4f} m of [{lo:.4f}, {hi:.4f}] "
              f"({n1} instead of {s0.calls} evaluations)")
        check(osvc._search_length(FakeSearch(root), con, newton, stop_length=None).length
              == plain.length, f"{name} with the threshold off: as before")
    # Newton that converges before its bracket narrows (root 73.3 m): as without the threshold
    a, b = FakeSearch(73.3), FakeSearch(73.3)
    plain = osvc._search_length(a, con, True)
    stop = osvc._search_length(b, con, True, stop_length=0.5)
    check(stop.status == "converged" and stop.length == plain.length and a.calls == b.calls,
          f"Newton converging before the bracket narrows: as without the threshold "
          f"({stop.length:.4f} m, bracket {stop.bracket[1] - stop.bracket[0]:.2f} m wide)")
    stop = osvc._search_length(FakeSearch(), {"L_min": 73.0, "L_max": 73.4}, True, stop_length=0.5)
    check(stop.status == "threshold" and stop.length == 73.4,
          "a span L_max - L_min below the threshold: L_max (feasible) right away")
    msg = osvc._length_message(stop, {"L_min": 73.0, "L_max": 73.4})
    check("73.40 m is reported" in msg, f"length-search message: {msg!r}")


# --------------------------------------------------------------------------- SciPy
def check_scipy():
    print("\n--- SciPy trust-constr: the callback's True ---")
    from scipy.optimize import Bounds, NonlinearConstraint, minimize

    seen = []

    class Recording(OptimizationCallback):
        def __call__(self, xk, state=None):
            seen.append((np.array(xk), getattr(state, "nit", None)))
            return super().__call__(xk, state)

    # min L  s.t.  L - 10 - 0.01 |p - (3, 4)|^2 >= 0
    def g(x):
        return np.array([x[0] - 10.0 - 0.01 * ((x[1] - 3.0) ** 2 + (x[2] - 4.0) ** 2)])

    def g_jac(x):
        return np.array([[1.0, -0.02 * (x[1] - 3.0), -0.02 * (x[2] - 4.0)]])

    con = NonlinearConstraint(g, 0.0, np.inf, jac=g_jac)
    cb = Recording(readings=lambda st: {"g": float(np.asarray(st.constr[0])[0])},
                   stop_length=0.5, stop_position=0.1,
                   feasible=lambda v, xk: v["g"] >= -1e-6)
    res = minimize(lambda x: x[0], [30.0, 0.0, 0.0], jac=lambda x: np.array([1.0, 0, 0]),
                   hess=lambda x: np.zeros((3, 3)), method="trust-constr",
                   constraints=[con], bounds=Bounds([0, -50, -50], [100, 50, 50]),
                   callback=cb, options={"maxiter": 200, "gtol": 1e-12, "xtol": 1e-14})
    stopped = cb.early_stop is not None
    check(stopped and res.status == 3 and not res.success and np.array_equal(res.x, seen[-1][0]),
          f"the thresholds end the solve with status 3 on the iterate the callback saw "
          f"(iteration {len(seen)}, L = {res.x[0]:.4f})")
    res = osvc.apply_early_stop(res, cb, 0)
    check(res.success and not cb.cancelled, "apply_early_stop: converged, not cancelled")
    nits = [n for _x, n in seen]
    check(nits[0] == 1, f"the first callback of the solve has nit 1 ({nits[:3]})")


# --------------------------------------------------------------------------- real runs
def _project(name):
    return run_checks._load_project(os.path.join(ROOT, "test", "stage_checks", name + ".optigeos"))


def check_s3_multi_length():
    print("\n--- S3_multi_length (joint, the app's configuration) ---")
    from backend.services.multi_system_service import run_multi_optimization
    from gui.core import gui_adapter

    plants = run_checks._run_plants(_project("S3_multi_length"))
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    so = cfg.solver_options
    check(so.stop_length == 0.5 and so.stop_position == 0.1,
          f"a project saved without thresholds gets the defaults ({so.stop_length}, {so.stop_position})")
    t = time.perf_counter()
    res = run_multi_optimization(cfg)
    t1 = time.perf_counter() - t
    stop = res.metadata.get("early_stop") or {}
    print(f"      message: {res.message}")
    check(res.success and stop.get("kind") == "iterations" and res.n_iterations == 7
          and res.message.startswith("Stopped by the convergence thresholds")
          and stop.get("position") is None,
          f"stopped by the thresholds at iteration {res.n_iterations} ({t1:.1f} s), early_stop {stop}")
    check(res.metadata.get("convergence_thresholds") == {"stop_length": 0.5, "stop_position": 0.1,
                                                          "active": True},
          "metadata: the thresholds")
    split = gui_adapter.split_multi_result(res)
    opt = next(e["opt"] for e in split.values() if e["opt"] is not None)
    check(opt.metadata.get("early_stop") == stop, "split_multi_result: the plant's result has early_stop")

    off, _notes = gui_adapter.build_multi_system_config(plants)
    off.solver_options.stop_length = off.solver_options.stop_position = None
    res0 = run_multi_optimization(off)
    dx = float(np.max(np.abs(np.asarray(res0.raw_result.x) - np.asarray(res.raw_result.x))))
    check(res0.success and res0.metadata.get("early_stop") is None and res0.n_iterations == 7
          and dx <= 1e-9,
          f"without thresholds: SciPy's own stop ({res0.message!r}) on the same design "
          f"(|Δx| {dx:.1e} m), total {res0.metadata['total_drilled_m']:.4f} m "
          f"(with: {res.metadata['total_drilled_m']:.4f} m)")


def check_s2_systemdesign():
    print("\n--- S2_systemdesign (coupled 1D, max. 20 iterations) ---")
    from backend.services.optimization_service import run_optimization
    from gui.core import gui_adapter

    project = _project("S2_systemdesign")
    states = run_checks._plant_states(project, "1")
    _s, _y, operate, _p = run_checks._timeline(project, "1")
    states["optimization"] = dict(states.get("optimization") or {}, stop_position=15.0)
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    check(cfg.solver_options.stop_position == 15.0 and cfg.solver_options.maxiter == 20,
          "the saved position threshold reaches the run")
    t = time.perf_counter()
    res = run_optimization(cfg, simulate_final=False)
    stop = res.metadata.get("early_stop") or {}
    print(f"      message: {res.message}")
    check(res.success and stop.get("kind") == "iterations" and res.n_iterations < 20
          and not res.metadata.get("violations"),
          f"stopped by the thresholds after {res.n_iterations} of 20 iterations "
          f"({time.perf_counter() - t:.0f} s), L = {res.optimal_length:.4f} m, early_stop {stop}")


def check_s2_length():
    from backend.services.optimization_service import run_optimization
    from gui.core import gui_adapter

    print("\n--- S2_length with L_min 10 m (coupled 1D Newton) ---")
    project = _project("S2_length")
    states = run_checks._plant_states(project, "1")
    _s, _y, operate, _p = run_checks._timeline(project, "1")
    states["optimization"] = dict(states.get("optimization") or {}, l_min=10.0)
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    off = copy.deepcopy(cfg)
    off.solver_options.stop_length = off.solver_options.stop_position = None
    t = time.perf_counter()
    res0 = run_optimization(off, simulate_final=False)
    t0 = time.perf_counter() - t
    t = time.perf_counter()
    res = run_optimization(cfg, simulate_final=False)
    t1 = time.perf_counter() - t
    s0, s1 = res0.metadata["length_search"], res.metadata["length_search"]
    print(f"      message: {res.message}")
    lo, hi = s1["bracket"] if s1["bracket"] else (float("nan"), float("nan"))
    if s1["status"] == "threshold":
        # the bracket closed first: its feasible end, less than the threshold above the root
        ok = (res.success and hi - lo < 0.5 and res.optimal_length == hi
              and 0.0 <= hi - res0.optimal_length < 0.5 and s1["residual"] <= 0.0
              and (res.metadata.get("early_stop") or {}).get("kind") == "length_search")
    else:
        # Newton approached the root from one side (the bracket stayed wide): as before
        ok = (s1["status"] == "converged" and res.optimal_length == res0.optimal_length
              and res.n_iterations == res0.n_iterations and res.metadata.get("early_stop") is None)
    check(s0["status"] == "converged" and ok and not res.metadata.get("violations"),
          f"Newton: {res0.optimal_length:.4f} m after {res0.n_iterations} evaluations ({t0:.0f} s) "
          f"-> {s1['status']} {res.optimal_length:.4f} m after {res.n_iterations} ({t1:.0f} s), "
          f"bracket [{lo:.4f}, {hi:.4f}]")


def main():
    args = set(sys.argv[1:])
    run_checks._setup()
    check_callback()
    check_helpers()
    check_length_search()
    check_scipy()
    check_s3_multi_length()
    if args & {"--full", "--design"}:
        check_s2_systemdesign()
    if args & {"--full", "--length"}:
        check_s2_length()
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
