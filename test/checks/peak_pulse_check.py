# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the peak pulses of the monthly table (Batch 13; about 2 min).

    python test/checks/peak_pulse_check.py

Batch 13 adds one peak per month and load type to a monthly load table.  The run keeps
its monthly steps; ``optigeos_v2.peak_pulse`` adds the outlet temperature at the end of
every peak window afterwards (``PeakEvents``, the uniform self response ``PulseResponse``
for every model).  This check compares it with the tool's own hourly run of the explicit
scenario series and checks the optimizers' event rows against central differences:

* ``S1_simulation``'s field (25 BHEs, 120 m), 3 years, the peak table of the stage check
  ``S5_monthly_peaks``: the monthly means of the heating / cooling part of S1's hourly
  ground profile, the peaks their monthly maxima, 6 h (shorter where 6 h of the peak
  exceed the month's energy).  Positions: "end" (all at the month end), "S5 mixed"
  (February heating at the start, August cooling in the middle) and, for the uniform
  model, "start" (all at the start: a window end before the first node).
* Reference: an hourly run of each scenario (heating and cooling separately) with
  q - b in the month, q + dP in the window and q in the other months, read at the hour
  ``end_h - 1``.  Uniform model within 0.1 mK, coupled 1D within 3 mK (it uses the
  uniform self response).  The base run's own monthly-vs-hourly difference is printed.
* ``PeakEvents.build`` with all-zero peaks gives None.
* Central differences (0.01 m in L and in the positions) of the event rows of
  ``CoupledDesignEvaluator`` (3 x 3 field, coupled 1D), the active event of
  ``LengthOnlyOptimizer.residual_and_derivative``, the uniform ``FluidConstraintWrapper``
  and ``MultiPopEvaluator`` (one system, 4 populations tied to one length): the length
  column within 1e-4 relative, the position columns within 1e-3 of the column's largest
  entry or 1e-6 K/m.  This holds for the event part of a row (the row minus its weighted
  node rows: what the peaks add); the whole row may differ in addition by its node rows'
  own error, which is printed (the coupled-1D adjoint on a monthly axis is up to
  2.7e-4 relative off a central difference at single nodes, without peaks too).
  Also: ``critical_indices`` and ``_find_peak_index`` with events.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import os
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain °, ≤, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)
from optigeos_v2.peak_pulse import MONTH_H, PeakEvents, PulseResponse  # noqa: E402

YEARS = 3
TOL_UNIFORM_K = 1e-4      # 0.1 mK
TOL_COUPLED_K = 3e-3      # 3 mK
DELTA = 0.01              # central differences [m]
TOL_L_REL = 1e-4
TOL_POS_REL = 1e-3
TOL_POS_ABS = 1e-6        # K/m
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


# --- the S1 field and the S5 peak table ---------------------------------------------------
def s1_setup():
    """(flat, positions, L, bhe_type, hourly ground profile of one year, optimization config)."""
    from backend.adapters import params_builder
    from gui.core import gui_adapter

    project = run_checks._load_project(
        os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    states = run_checks._plant_states(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=YEARS, start=0, operate_years=YEARS, plant_years=None,
        compute_soil_field=False)
    flat = params_builder.flatten_parameters(cfg.parameters)
    positions = np.asarray(cfg.positions, float).reshape(-1, 2)
    flat["number_of_boreholes"] = len(positions)
    q = np.asarray(cfg.demand_w, float)[:8760]
    states.setdefault("optimization", {})["goal"] = "Länge (nur Tiefe)"   # the table positions
    ocfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=YEARS)
    return flat, positions, float(flat["length"]), cfg.bhe_type, q, ocfg


def s5_table(q):
    """Monthly means, peaks, durations of the heating and cooling part of an hourly profile
    (the table of S5_monthly_peaks): (mean_net, dp_heat, d_heat, dp_cool, d_cool) per month."""
    q = q.reshape(12, MONTH_H)
    qh, qc = np.where(q > 0, q, 0.0), np.where(q < 0, -q, 0.0)
    Qh, Qc = qh.mean(1), qc.mean(1)
    Ph, Pc = qh.max(1), qc.max(1)

    def duration(P, Q):
        if P <= 0 or Q <= 0:
            return 0
        return 6 if P * 6 <= Q * MONTH_H else int(np.floor(Q * MONTH_H / P))

    dh = np.array([duration(Ph[m], Qh[m]) for m in range(12)])
    dc = np.array([duration(Pc[m], Qc[m]) for m in range(12)])
    # the net rule: during a heating peak the cooling pauses, and the other way round
    dp_h = np.where(dh > 0, Ph - Qh + Qc, 0.0)
    dp_c = np.where(dc > 0, -(Pc - Qc + Qh), 0.0)
    return Qh - Qc, dp_h, dh, dp_c, dc


def window_end(position, d):
    return {"end": MONTH_H, "middle": (MONTH_H + d) // 2, "start": d}[position]


def position_of(pattern, kind, month):
    if pattern in ("end", "start"):
        return pattern
    if kind > 0 and month == 1:          # S5 mixed: February heating at the start
        return "start"
    if kind < 0 and month == 7:          # August cooling in the middle
        return "middle"
    return "end"


def events_of(table, pattern, scale=1.0, years=YEARS):
    """PeakEvents of the table on a monthly axis of ``years`` (loads times ``scale``)."""
    mean, dp_h, dh, dp_c, dc = table
    eh = np.array([window_end(position_of(pattern, 1, m), dh[m]) if dh[m] else 0
                   for m in range(12)])
    ec = np.array([window_end(position_of(pattern, -1, m), dc[m]) if dc[m] else 0
                   for m in range(12)])
    q_run = np.tile(mean, years) * scale
    ev = PeakEvents.build(
        step_h=MONTH_H, n_steps=12 * years, step_load_w=q_run, offset_h=0, month_load_w=q_run,
        heat_dp=np.tile(dp_h, years) * scale, heat_hours=np.tile(dh, years),
        heat_end_h=np.tile(eh, years), cool_dp=np.tile(dp_c, years) * scale,
        cool_hours=np.tile(dc, years), cool_end_h=np.tile(ec, years))
    return ev, q_run


def scenario(ev, q_run, kind):
    """The hourly series of one scenario: q - b in the month, q + dP in the window."""
    hourly = np.repeat(q_run, MONTH_H)
    for k in np.flatnonzero(ev.kind == kind):
        start = MONTH_H * int(ev.month[k])
        d, t, dp = int(ev.hours[k]), int(ev.end_h[k]), float(ev.dp_w[k])
        b = dp * d / (MONTH_H - d)
        hourly[start:start + MONTH_H] -= b
        hourly[t - d:t] += dp + b
    assert np.allclose(hourly.reshape(-1, MONTH_H).mean(1), q_run)
    return hourly


def outlet(flat, positions, load, bhe_type, model, step_h):
    """(solver, outlet [K]) of a run of ``load`` on a ``step_h`` axis."""
    from backend.services.simulation_service import build_solver

    th = (np.arange(len(load)) + 1) * step_h * 3600.0
    solver, _r = build_solver(flat, positions, load, bhe_type, model, t_max=float(th[-1]))
    T = solver.calculate_avg_outlet_fluid(float(flat["length"]), positions, th)
    return solver, np.asarray(getattr(T, "magnitude", T), float)


def check_hourly(model, patterns, tol, setup, table):
    flat, positions, L, bhe_type, _q, _ocfg = setup
    _ev, q_run = events_of(table, "end")
    t = time.perf_counter()
    solver, T_m = outlet(flat, positions, q_run, bhe_type, model, MONTH_H)
    t_m = time.perf_counter() - t
    t = time.perf_counter()
    _s, T_h = outlet(flat, positions, np.repeat(q_run, MONTH_H), bhe_type, model, 1)
    ends = (np.arange(q_run.size) + 1) * MONTH_H - 1
    print(f"      {model}: monthly run {t_m:.2f} s, hourly run {time.perf_counter() - t:.1f} s; "
          f"the base run's own monthly-vs-hourly difference at the month ends "
          f"{np.max(np.abs(T_h[ends] - T_m)) * 1e3:.3f} mK", flush=True)
    for pattern in patterns:
        ev, _q = events_of(table, pattern)
        pulse = PulseResponse.of_solver(solver, L)
        t = time.perf_counter()
        values = ev.values(T_m, pulse)
        t_ev = time.perf_counter() - t
        for kind, name in ((1, "heating"), (-1, "cooling")):
            sel = ev.kind == kind
            _s, T_s = outlet(flat, positions, scenario(ev, q_run, kind), bhe_type, model, 1)
            ref = T_s[ev.end_h[sel] - 1]
            err = values[sel] - ref
            n_off = int(np.sum(ev.end_h[sel] % MONTH_H != 0))
            check(np.max(np.abs(err)) <= tol,
                  f"{model}, {pattern}, {name}: {int(sel.sum())} events ({n_off} between "
                  f"nodes) against the hourly scenario run: max |dT| = "
                  f"{np.max(np.abs(err)) * 1e3:.3f} mK (mean {np.mean(err) * 1e3:+.3f}; limit "
                  f"{tol * 1e3:.1f} mK); outlet at the peaks {np.min(ref) - 273.15:.3f} .. "
                  f"{np.max(ref) - 273.15:.3f} °C, the pulses {t_ev * 1e3:.0f} ms")


# --- central differences --------------------------------------------------------------
def fd_rows(label, ev, pulse, ids, analytic, f, x, cols):
    """The event rows of ``analytic`` (rows of the E ids ``ids``, which hold the nodes of
    their events) against central differences of ``f`` (all E values) in ``cols``.

    Two errors per event row: the whole row, and its event part (the row minus its
    weighted node rows: what the peak hooks add, i.e. dk/dL in the length column and
    nothing in a position column).  The event part must meet the tolerance; the whole
    row may in addition differ by its node rows' own (adjoint) error, which is printed.
    """
    n = ev.n
    ids = [int(i) for i in ids]
    where = {i: r for r, i in enumerate(ids)}
    nodes = [i for i in ids if i < n]
    rows_ev = [r for r, i in enumerate(ids) if i >= n]
    W = np.zeros((len(rows_ev), len(ids)))          # the node weights of each event row
    for a, r in enumerate(rows_ev):
        _v, w = ev.rows([ids[r]], nodes, np.zeros(len(nodes)), np.eye(len(nodes)), pulse,
                        l_col=None)
        for b, node in enumerate(nodes):
            W[a, where[node]] = w[0, b]
    fd = np.empty((len(ids), len(cols)))
    for c_i, c in enumerate(cols):
        xp, xm = x.copy(), x.copy()
        xp[c] += DELTA
        xm[c] -= DELTA
        fd[:, c_i] = (f(xp)[ids] - f(xm)[ids]) / (2.0 * DELTA)
    an = np.asarray(analytic, float)[:, cols]
    whole = np.abs(an[rows_ev] - fd[rows_ev])
    node_err = np.abs(W) @ np.abs(an - fd)
    part = np.abs((an[rows_ev] - W @ an) - (fd[rows_ev] - W @ fd))
    scale = np.max(np.abs(fd[rows_ev]), axis=0)
    tol = np.where(np.array(cols) == 0, TOL_L_REL * scale,
                   np.maximum(TOL_POS_REL * scale, TOL_POS_ABS))
    ok_part = np.all(part <= tol)
    ok_whole = np.all(whole <= tol + node_err)
    L_i = cols.index(0)
    s = scale[L_i]
    pos = [c_i for c_i, c in enumerate(cols) if c != 0]
    check(ok_part and ok_whole,
          f"{label}: {len(rows_ev)} event rows; L column ({s * 1e3:.2f} mK/m): whole rows "
          f"{whole[:, L_i].max() / s:.1e}, event part {part[:, L_i].max() / s:.1e}, the node "
          f"rows' own error {node_err[:, L_i].max() / s:.1e} (relative); {len(pos)} position "
          f"columns: whole rows {whole[:, pos].max():.1e} K/m, event part "
          f"{part[:, pos].max():.1e} K/m (largest entry {scale[pos].max() * 1e3:.2f} mK/m)")


def event_ids(ev, values):
    """E ids: the coldest and the warmest event, the first and the last window end between
    nodes of each kind (February heating, August cooling), a node, and the nodes the
    events are read from (their rows are the reference of the event rows)."""
    n = ev.n
    off = np.flatnonzero(ev.end_h % MONTH_H != 0)
    pick = [int(np.argmin(values)), int(np.argmax(values))]
    for kind in (1, -1):
        k = off[ev.kind[off] == kind]
        pick += [int(k[0]), int(k[k > 0][-1])] if k.size else []
    ids = [n + k for k in dict.fromkeys(pick)] + [n // 2]
    return ids + [int(j) for j in ev.base_rows(ids) if int(j) not in ids]


def small_field(nx, spacing=6.0):
    xs = np.arange(nx) * spacing
    return np.array([(x, y) for y in xs for x in xs], float)


def check_gradients(setup, table):
    from backend.adapters import params_builder
    from backend.services import optimization_service as osv
    from optigeos_v2.gradients.coupled_optimization_manager import (CoupledDesignEvaluator,
                                                                    CoupledOptimizationManager,
                                                                    LengthOnlyOptimizer)
    from optigeos_v2.multipop.multipop_optimization import MultiPopEvaluator, critical_indices
    from optigeos_v2.src.optimization_manager import FluidConstraintWrapper

    flat, _positions, L, bhe_type, _q, ocfg = setup
    flat_o = params_builder.flatten_parameters(ocfg.parameters)
    con = osv._constraints(flat_o)
    th = (np.arange(12 * YEARS) + 1) * MONTH_H * 3600.0

    # --- coupled 1D, 3 x 3 field: the system design's evaluator -----------------------
    pos9 = small_field(3)
    ev9, q9 = events_of(table, "mixed", scale=9 / 25)
    run = osv._Run(ocfg, flat_o, con, q9, th, "coupled1d", "fixed", None)
    factory = run._coupled1d_factory(len(pos9), L)

    def e_coupled(x):
        s = factory(float(x[0]), x[1:].reshape(-1, 2))
        T = s.calculate_avg_outlet_fluid(float(x[0]), x[1:].reshape(-1, 2), th)
        return ev9.extend(T, PulseResponse.of_solver(s, float(x[0])))

    x9 = np.hstack([[L], pos9.ravel()])
    E9 = e_coupled(x9)
    ids = event_ids(ev9, E9[ev9.n:])
    t = time.perf_counter()
    evaluator = CoupledDesignEvaluator(factory, th, primary_index=ids, fluid_bases={},
                                       peaks=ev9)
    fv, fJ = evaluator.fluid_fun(x9), evaluator.fluid_jac(x9)
    t_ev = time.perf_counter() - t
    check(np.max(np.abs(fv - E9[ids])) <= 1e-9,
          f"CoupledDesignEvaluator (3 x 3, coupled 1D): values at the E ids {ids} equal the "
          f"forward run plus PeakEvents (max |dT| = {np.max(np.abs(fv - E9[ids])):.1e} K; "
          f"{t_ev:.2f} s)")
    fd_rows("CoupledDesignEvaluator", ev9,
            PulseResponse.of_solver(evaluator.solver, L), ids, fJ, e_coupled, x9,
            [0, 1, 2, 9, 10, 17, 18])

    manager = CoupledOptimizationManager(factory, None, th, con, verbose=False, peaks=ev9)
    i_min, i_max = manager._find_peak_index(factory, L, pos9, ev9)
    check((i_min, i_max) == (int(np.argmin(E9)), int(np.argmax(E9))) and i_min >= ev9.n,
          f"CoupledOptimizationManager._find_peak_index with peaks: E ids {i_min}, {i_max} "
          f"(nodes 0..{ev9.n - 1})")

    # --- coupled 1D length search: the active event ------------------------------------
    cfg_len = dict(con, T_min=float(np.min(E9)) + 0.5, T_max=float(np.max(E9)) + 5.0,
                   L_min=50.0, L_max=250.0)
    opt = LengthOnlyOptimizer(factory, pos9, th, cfg_len, verbose=False, peaks=ev9)
    R, dR = opt.residual_and_derivative(L)
    rec = opt._build(L, True)
    name, _v, idx = max(opt._residual_terms(rec), key=lambda term: term[1])

    def e_len(ell):
        return opt._build(ell, False)["E"][idx]

    fd = -(e_len(L + DELTA) - e_len(L - DELTA)) / (2.0 * DELTA)
    check(name == "Tmin" and idx >= ev9.n and abs(dR - fd) <= TOL_L_REL * abs(fd)
          and abs(R - 0.5) < 1e-9,
          f"LengthOnlyOptimizer.residual_and_derivative: active {name} at E id {idx} "
          f"({ev9.describe(idx - ev9.n)}), dR/dL = {dR * 1e3:.4f} mK/m, central difference "
          f"{fd * 1e3:.4f} mK/m ({abs(dR - fd) / abs(fd):.1e} relative)")

    # --- uniform model: the fluid constraint ---------------------------------------------
    from backend.services.simulation_service import build_solver

    flat9 = dict(flat_o, number_of_boreholes=len(pos9), length=L)
    usolver, _r = build_solver(flat9, pos9, q9, bhe_type, "uniform", t_max=float(th[-1]))

    def e_uniform(x):
        T = usolver.calculate_avg_outlet_fluid(float(x[0]), x[1:].reshape(-1, 2), th)
        return ev9.extend(T, PulseResponse.of_solver(usolver, float(x[0])))

    wrapper = FluidConstraintWrapper(usolver, th, np.array(ids), peaks=ev9)
    uv, uJ = wrapper.fun(x9), wrapper.jac(x9)
    check(np.max(np.abs(uv - e_uniform(x9)[ids])) <= 1e-9,
          "FluidConstraintWrapper (uniform): values at the E ids equal the run plus PeakEvents")
    fd_rows("FluidConstraintWrapper (uniform)", ev9, PulseResponse.of_solver(usolver, L), ids,
            uJ, e_uniform, x9, list(range(x9.size)))

    # --- multipop: one system, 4 populations tied to one length -------------------------
    pos4 = small_field(2)
    ev4, q4 = events_of(table, "mixed", scale=4 / 25)
    run4 = osv._Run(ocfg, flat_o, con, q4, th, "coupled2d", "fixed", None)
    spec, build_fn, _positions_of, _fixed = run4._multipop(pos4, list(range(len(pos4))), None, L)
    x4 = np.hstack([[L], pos4.ravel()])

    def e_multi(x):
        m = build_fn(x)
        return ev4.extend(m.outlet(th)[0], PulseResponse.of_multipop(m, 0))

    E4 = e_multi(x4)
    crit = critical_indices(E4[None, :ev4.n], events={0: E4[ev4.n:]})
    check(crit == [[int(np.argmin(E4)), int(np.argmax(E4))]],
          f"critical_indices with events: {crit[0]} = argmin / argmax over nodes and events")
    ids4 = event_ids(ev4, E4[ev4.n:])
    mev = MultiPopEvaluator(build_fn, spec.components(), th, [ids4], verbose=False,
                            tie=spec.tie(), fluid_bases={}, peaks={0: ev4}, l_cols={0: 0})
    mv, mJ = mev.fluid_fun(x4), mev.fluid_jac(x4)
    check(np.max(np.abs(mv - E4[ids4])) <= 1e-9 and mJ.shape == (len(ids4), x4.size),
          f"MultiPopEvaluator (1 system, 4 tied populations): values at the E ids {ids4} "
          f"equal the run plus PeakEvents, rows {mJ.shape}")
    fd_rows("MultiPopEvaluator", ev4, PulseResponse.of_multipop(mev.model, 0), ids4, mJ,
            e_multi, x4, list(range(x4.size)))


def main():
    run_checks._setup()
    t = time.perf_counter()
    setup = s1_setup()
    table = s5_table(setup[4])
    _mean, dp_h, dh, dp_c, dc = table
    print(f"      S1 field: {len(setup[1])} BHEs, L = {setup[2]:.0f} m; peak table: heating "
          f"{int(np.sum(dh > 0))} months (durations {dh.tolist()}), cooling "
          f"{int(np.sum(dc > 0))} months (durations {dc.tolist()})", flush=True)
    zero = PeakEvents.build(step_h=MONTH_H, n_steps=24, step_load_w=np.ones(24), offset_h=0,
                            month_load_w=np.ones(24), heat_dp=np.zeros(24),
                            heat_hours=np.full(24, 6), heat_end_h=np.full(24, MONTH_H),
                            cool_dp=np.zeros(24), cool_hours=np.zeros(24),
                            cool_end_h=np.zeros(24))
    check(zero is None, "PeakEvents.build with all-zero peaks gives None")
    check_hourly("uniform", ("end", "mixed", "start"), TOL_UNIFORM_K, setup, table)
    check_hourly("coupled1d", ("mixed",), TOL_COUPLED_K, setup, table)
    check_gradients(setup, table)
    print(f"\n{time.perf_counter() - t:.0f} s")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
