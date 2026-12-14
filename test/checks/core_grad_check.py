# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the batch T3 core changes of the length search, the soil constraint and
the peak pulses (about 1.5-2 min).

    python test/checks/core_grad_check.py [--part b,c,d,peaks]

* (b) length-only rows of the coupled-1D length search, ``S2_length`` with L_min = 10 m
  (so that Newton runs; 25 BHEs, 10 years hourly): ``outlet_rows_adjoint(rows,
  length_only=True)`` equals the full call's length column and values bit for bit;
  ``LengthOnlyOptimizer.residual_and_derivative`` at 27.5 m (fluid, Tmax) is within
  1e-12 relative of ``gradient_adjoint(idx)[0]`` and at 80 m (soil) within 1e-12
  relative of the full soil Jacobian's length column (a fresh ``CoupledJacobian``);
  ``values_and_jacobian(length_only=True)`` gives one column; the app's length search
  (``optimization_service._search_length``) ends converged within 1e-9 m of
  39.9042237862525 m (measured before T3: 39.904223786252494 m, 7 steps).
* (c) the shared-depth soil modes on the separable form, ``S2_systemdesign``'s start
  design: "fraction" (z = L/2, the projects' moving depth) and "absolute" (z = 40 m),
  ``values`` and ``values_and_jacobian`` against ``kernel="dense"`` within 1e-12 K and
  1e-12 of the Jacobian's largest entry; the length-only column equals the full one.
* (d) the worst-depth search widened per sensor (``optigeos_v2.depth_search``):
  ``S3_multi_systemdesign`` (joint) at its start design, all sensors -- with the default
  range the depths equal the former all-sensor search bit for bit (no sensor widens);
  with the start range forced to 0.3 x max(L) some sensors widen
  (``last_zstar_level.max() >= 1``), the others keep their level, every sensor's |u(z*)|
  (brentq branch, field >= 1e-4 K) is at least the maximum of a 200-depth scan of its
  own range - 1e-12 K, and the sensors at the top level have the depth of the former
  search; ``soil_by_time`` with the systems' groups read at a third of the axis and the
  hull at the end reads only its groups' rows per time (``restricted``) and gives values
  within 1e-12 K and a Jacobian within 1e-12 of its largest entry of one evaluation per
  group on all rows.  The same forced widening on the single plant of ``S2_length``
  (``CoupledSoilConstraint``, coupled 1-D).
* peaks: pulses at the true window ends (``optigeos_v2.peak_pulse``).  The stage case
  ``S5_monthly_peaks`` (730-h axis): every number equal to ``expected.json`` bit for bit
  but ``soil_dT_max_K``, which batch P1 (NF-EN-01, the scaled soil map) moved from
  1.29925 to 1.29896 K and batch P2 (item 4, rings around the boreholes) to 1.31616 K:
  it is checked on its own (within 5e-4 K of 1.3161568226799023 K), its events read at
  their true ends (``end_h == true_end_h``, ``t_years`` =
  ``true_end_h / 8760``, none ``approximate``).  The joint set-up of
  ``peak_run_check.joint_config`` (A = S1 field with the S5 table, 2 years from year 1;
  B = a small hourly neighbour whose step sets the common step), against the 1-h run:
  at 2 h every event within 0.1 mK and no ``peak_step_info``; at 6 h / 24 h the
  approximate events (February heating, a start window after January's end window)
  within 20 / 60 mK, all others within 2 / 8 mK, A's minimum within 60 mK,
  ``peak_step_info`` = {step_h 6 / 24, count 2, events [[1, 2]]} and its note names the
  "6-h" / "24-h" step, ``peak_step_warning`` gives "approx".  Table V1 (every heating
  window at the start of its month, 5/6/14/3/24/7 h) at 2 h: 8 approximate events
  [[1, 1], [1, 4], [1, 10], [1, 12]], the others within 0.1 mK of its 1-h run.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
sys.path.insert(0, HERE)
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

STAGE = os.path.join(ROOT, "test", "stage_checks")
TOL = 1e-12
FIELD_MIN = 1e-4          # [K]: a weaker field is listed, not compared
L_MIN = 10.0              # (b): S2_length with this L_min runs Newton
L_REF = 39.9042237862525  # (b): the length the search found before T3 [m]
FORCED_MULT = 0.3         # (d): start range of the forced widening [x max(L)]
MONTH_H = 730
FAILED = []
TIMES = {}


# S5_monthly_peaks' soil_dT_max_K and the distance from it the run may have.  Batch P1
# (NF-EN-01, the scaled soil map): 1.2989590327562315 K (expected.json: 1.2992469985513413 K);
# batch P2, item 4: rings around the boreholes (the map now reaches the warm plume about
# 3 m downstream of a borehole that the 4 m grid missed)
S5_SOIL_DT_MAX_K = 1.3161568226799023
S5_SOIL_TOL_K = 5e-4


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def diff(a, b):
    """(max |a - b|, max |b|)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    if a.size == 0:
        return 0.0, 0.0
    return float(np.max(np.abs(a - b))), float(np.max(np.abs(b)))


def timed(key, fn, *args, **kwargs):
    t0 = time.perf_counter()
    out = fn(*args, **kwargs)
    TIMES[key] = time.perf_counter() - t0
    return out


def single_plant(name, l_min=None):
    """(cfg, run, positions, time axis) of a stage project's first plant, the run object as
    the optimization service makes it (its sensors set)."""
    from backend.adapters import params_builder
    from backend.callbacks.progress import OptimizationCallback
    from backend.services import optimization_service as osv
    from gui.core import gui_adapter

    project = run_checks._load_project(os.path.join(STAGE, name + ".optigeos"))
    states = run_checks._plant_states(project, "1")
    if l_min is not None:
        states["optimization"] = dict(states.get("optimization") or {}, l_min=l_min)
    _start, _years, operate, _plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    flat = params_builder.flatten_parameters(cfg.parameters)
    con = osv._constraints(flat)
    demand = cfg.build_full_demand()
    th = np.asarray(cfg.build_time_seconds(len(demand)), float)
    depth_mode, _notes = osv._soil_depth_mode(cfg, "coupled1d")
    run = osv._Run(cfg, flat, con, demand, th, "coupled1d", depth_mode, OptimizationCallback())
    run.eval_xy = run._sensors(run._soil_wanted(True))
    given = cfg.fixed_positions if cfg.fixed_positions is not None else cfg.start_positions
    positions = None if given is None else np.asarray(given, float).reshape(-1, 2)
    return cfg, run, positions, th


# ---------------------------------------------------------------- (b) length only
def check_length_only():
    from backend.services import optimization_service as osv
    from optigeos_v2.gradients.coupled_gradient import CoupledJacobian
    from optigeos_v2.gradients.coupled_soil import CoupledSoilConstraint

    cfg, run, positions, th = single_plant("S2_length", l_min=L_MIN)
    con = run.con
    check(con["L_min"] == L_MIN and positions is not None and run.eval_xy is not None,
          f"(b) S2_length: L_min {con['L_min']:g} m, L_max {con['L_max']:g} m, "
          f"{0 if positions is None else len(positions)} BHEs, "
          f"{0 if run.eval_xy is None else len(run.eval_xy)} sensors, soil depth "
          f"'{run.depth_mode}', {th.size} steps")
    if positions is None or run.eval_xy is None:
        return None
    l_res = 0.5 * (con["L_min"] + con["L_max"])
    search = osv._coupled1d_length_class()(run, positions, l_res, run._l_start())

    # fluid step (Tmax active at 27.5 m)
    R, dR = timed("b: dR/dL at 27.5 m (build + length rows, first hour: bases)",
                  search.residual_and_derivative, 27.5)
    rec = search._build(27.5, True)
    name, _R, idx = max(search._residual_terms(rec), key=lambda t: t[1])
    ref = timed("b: gradient_adjoint(idx)[0] (the former dR/dL)",
                rec["cj"].gradient_adjoint, idx, th, hrs_block=search.hrs_block)[0]
    ref = ref if name in ("Tmax", "Tmax_ground") else -ref
    check(name == "Tmax" and abs(dR - ref) <= TOL * abs(ref),
          f"(b) 27.5 m, active {name} at hour {idx}: dR/dL {dR:+.15e} vs gradient_adjoint "
          f"{ref:+.15e} ({abs(dR - ref) / abs(ref):.1e} relative)")
    timed("b: dR/dL at 27.5 m again (cached build and bases: the rows only)",
          search.residual_and_derivative, 27.5)
    rows = sorted({0, int(idx), int(np.argmin(rec["T"])), th.size - 1})
    T_l, J_l = rec["cj"].outlet_rows_adjoint(rows, th, hrs_block=search.hrs_block,
                                             bases=search._fluid_bases, length_only=True)
    T_f, J_f = timed("b: outlet_rows_adjoint, full rows (4 hours)",
                     rec["cj"].outlet_rows_adjoint, rows, th, hrs_block=search.hrs_block,
                     bases=search._fluid_bases)
    check(J_l.shape == (len(rows), 1) and J_f.shape == (len(rows), 1 + 2 * len(positions))
          and np.array_equal(J_l[:, 0], J_f[:, 0]) and np.array_equal(T_l, T_f),
          f"(b) outlet_rows_adjoint(length_only=True) at hours {rows}: shape {J_l.shape}, "
          f"values and length column equal to the full call bit for bit")

    # soil step (soil active at 80 m)
    R, dR = timed("b: dR/dL at 80 m (build + length-only soil column)",
                  search.residual_and_derivative, 80.0)
    rec = search._build(80.0, True)
    name, _R, idx = max(search._residual_terms(rec), key=lambda t: t[1])
    soil_ref = CoupledSoilConstraint(rec["solver"], run.eval_xy, cj=CoupledJacobian(rec["solver"]),
                                     z_frac=search.z_frac, z_mode=search.z_mode,
                                     z_grid=search.z_grid, hrs_block=search.hrs_block)
    u, J = timed("b: full soil Jacobian (1 + 2 Nb columns, fresh marches)",
                 soil_ref.values_and_jacobian, th, t_eval_idx=-1)
    ref = float(np.sign(u[idx]) * J[idx, 0])
    check(name == "soil" and abs(dR - ref) <= TOL * abs(ref),
          f"(b) 80 m, active {name} at sensor {idx}: dR/dL {dR:+.15e} vs the full "
          f"Jacobian {ref:+.15e} ({abs(dR - ref) / abs(ref):.1e} relative)")
    u_l, J_l = rec["soil_obj"].values_and_jacobian(th, t_eval_idx=-1, length_only=True)
    d, s = diff(J_l[:, 0], J[:, 0])
    check(J_l.shape == (len(run.eval_xy), 1) and d <= TOL * s and diff(u_l, u)[0] <= TOL,
          f"(b) soil values_and_jacobian(length_only=True): shape {J_l.shape}, length column "
          f"within {d:.1e} of the full one (largest {s:.2e})")

    # the app's length search
    opts = cfg.solver_options
    stop_length = float(opts.stop_length) if opts.stops_early() else None
    stop = timed("b: length search (_search_length, Newton)", osv._search_length,
                 search, con, True, stop_length=stop_length)
    check(stop.status == "converged" and abs(stop.length - L_REF) <= 1e-9,
          f"(b) length search: {stop.status} after {stop.steps} steps at "
          f"{stop.length!r} m (before T3 {L_REF!r} m; |dL| = {abs(stop.length - L_REF):.1e} m), "
          f"active {stop.active}, {search.n_builds} builds")
    return run, rec


# ---------------------------------------------------------------- (c) shared depth
def check_shared_depth():
    from optigeos_v2.gradients.coupled_gradient import CoupledJacobian
    from optigeos_v2.gradients.coupled_soil import CoupledSoilConstraint

    cfg, run, positions, th = single_plant("S2_systemdesign")
    ok = positions is not None and run.eval_xy is not None
    check(ok, f"(c) S2_systemdesign start design: {0 if positions is None else len(positions)} "
              f"BHEs, {0 if run.eval_xy is None else len(run.eval_xy)} sensors, soil depth "
              f"'{run.depth_mode}'")
    if not ok:
        return
    L = run._l_start()
    solver = run._coupled1d_factory(len(positions), L)(L, positions)
    cj = CoupledJacobian(solver)
    solver.calculate_avg_outlet_fluid(L, positions, th)
    xy = run.eval_xy
    for label, kw in (("fraction (z = L/2)", dict(z_mode="fraction", z_frac=0.5)),
                      ("absolute (z = 40 m)", dict(z_mode="absolute", z_abs=40.0))):
        sep = CoupledSoilConstraint(solver, xy, cj=cj, **kw)
        den = CoupledSoilConstraint(solver, xy, cj=cj, kernel="dense", **kw)
        n_radii = sep._prep(th, -1)["r_u"].size
        u_s, J_s = timed(f"c: {label}: values_and_jacobian separable",
                         sep.values_and_jacobian, th, t_eval_idx=-1)
        u_d, J_d = timed(f"c: {label}: values_and_jacobian dense",
                         den.values_and_jacobian, th, t_eval_idx=-1)
        v_s = timed(f"c: {label}: values separable", sep.values, th, t_eval_idx=-1)
        v_d = timed(f"c: {label}: values dense", den.values, th, t_eval_idx=-1)
        du, umax = diff(u_s, u_d)
        dv, _vmax = diff(v_s, v_d)
        dJ, Jmax = diff(J_s, J_d)
        check(du <= TOL and dv <= TOL,
              f"(c) {label}, {xy.shape[0]} sensors, {n_radii} unique radii: values max |du| = "
              f"{du:.1e} K, values alone {dv:.1e} K (|u| up to {umax:.3f} K)")
        check(dJ <= TOL * Jmax,
              f"(c) {label}: Jacobian {J_s.shape}, max |dJ| = {dJ:.1e} ({dJ / Jmax:.1e} of the "
              f"largest {Jmax:.3e})")
        u_l, J_l = sep.values_and_jacobian(th, t_eval_idx=-1, length_only=True)
        check(J_l.shape == (xy.shape[0], 1) and np.array_equal(J_l[:, 0], J_s[:, 0])
              and np.array_equal(u_l, u_s),
              f"(c) {label}: length_only gives the full call's length column bit for bit")


# ---------------------------------------------------------------- (d) worst depth
def former_search(Ne, z0, scan, dgdz_of, n_grid=25, max_doublings=6):
    """The worst-depth search before T3 (all sensors widened together), the reference."""
    from scipy.optimize import brentq

    z_max = z0
    for _ in range(max_doublings):
        z_grid = np.linspace(1e-3, z_max, n_grid)
        idx = np.argmax(np.abs(scan(z_grid, None)), axis=1)
        if np.all(idx < n_grid - 1):
            break
        z_max *= 2.0
    else:
        raise RuntimeError("former search: no interior maximum")
    z_star = np.empty(Ne)
    for e in range(Ne):
        i = int(idx[e])
        lo, hi = z_grid[max(i - 1, 0)], z_grid[min(i + 1, n_grid - 1)]
        f = dgdz_of(e)
        f_lo, f_hi = f(lo), f(hi)
        if f_lo == 0.0:
            z_star[e] = lo
        elif f_hi == 0.0:
            z_star[e] = hi
        elif f_lo * f_hi < 0.0:
            z_star[e] = brentq(f, lo, hi)
        else:
            z_star[e] = z_grid[i]
    return z_star


def widened(label, con, scan, dgdz_of, z_of_level, run_search):
    """The forced-widening checks of one constraint: levels, |u(z*)| against a 200-depth scan
    of each sensor's own range, the top-level sensors against the former search."""
    z = run_search()
    level = np.asarray(con.last_zstar_level, int)
    branch = list(con.last_zstar_branch)
    Ne = z.size
    counts = {int(k): int(np.sum(level == k)) for k in np.unique(level)}
    check(level.max() >= 1,
          f"{label}: sensors per doubling level {counts} (widened per sensor)")
    u_star = np.array([scan(np.array([z[e]]), np.array([e]))[0, 0] for e in range(Ne)])
    scan_max = np.empty(Ne)
    for k in np.unique(level):
        rows = np.flatnonzero(level == k)
        scan_max[rows] = np.max(np.abs(scan(np.linspace(1e-3, z_of_level(k), 200), rows)), axis=1)
    hot = np.array([branch[e] == "brentq" and abs(u_star[e]) >= FIELD_MIN for e in range(Ne)])
    short = (scan_max - np.abs(u_star))[hot]
    worst = float(np.max(short)) if short.size else 0.0
    others = {b: int(sum(1 for e in range(Ne) if not hot[e] and branch[e] == b))
              for b in sorted(set(branch))}
    check(hot.sum() > 0 and worst <= TOL,
          f"{label}: |u(z*)| >= max of a 200-depth scan of its range for {int(hot.sum())} "
          f"sensors (worst shortfall {worst:.1e} K); not compared (weak field or other branch): "
          f"{others}")
    ref = former_search(Ne, z_of_level(0), scan, dgdz_of)
    top = hot & (level == level.max())
    d_top = float(np.max(np.abs(z[top] - ref[top]))) if top.any() else 0.0
    low = hot & (level < level.max())
    d_low = float(np.max(np.abs(z[low] - ref[low]))) if low.any() else 0.0
    check(d_top <= 1e-9,
          f"{label}: {int(top.sum())} sensors at the top level have the former search's depth "
          f"(max |dz*| {d_top:.1e} m); the {int(low.sum())} sensors that keep a lower level "
          f"differ by up to {d_low:.1e} m (information)")


def check_worst_depth(single=None):
    import soil_separable_check as ssc
    from optigeos_v2.multipop.multipop_optimization import soil_by_time
    from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint

    cfg, setup, model, lengths, active = ssc.start_design("S3_multi_systemdesign")
    th = setup.time_sec
    xy, groups = ssc.sensors(cfg, setup, active, own_time=True)
    kw = dict(z_soil=float(np.mean(lengths)) / 2.0)
    L_max = max(pop.L for pop in model.pops)
    con = MultiPopSoilConstraint(model, xy, z_mode="argmax", **kw)
    P_ = con._prep(th, -1)
    sep = con._persensor_setup(P_, rho=True)
    scan, dgdz_of = con._zstar_separable(sep)
    # the default range: no sensor widens, the former search bit for bit
    z0 = timed("d: S3 depth search, all sensors (default range)", con._resolve_zstar, P_, sep=sep)
    ref = former_search(xy.shape[0], 1.5 * L_max, scan, dgdz_of)
    check(int(np.max(con.last_zstar_level)) == 0 and np.array_equal(z0, ref),
          f"(d) S3_multi_systemdesign, {xy.shape[0]} sensors, default range 1.5 x max(L): no "
          f"sensor widens and the depths equal the former search bit for bit "
          f"(z* {np.min(z0):.2f} .. {np.max(z0):.2f} m)")
    widened("(d) S3, start range 0.3 x max(L)", con, scan, dgdz_of,
            lambda k: FORCED_MULT * L_max * 2.0 ** int(k),
            lambda: timed("d: S3 depth search, forced widening",
                          con._resolve_zstar, P_, z_max_mult=FORCED_MULT, sep=sep))

    # soil_by_time: the systems' groups at a third of the axis, the hull at the end
    gs = [dict(g) for g in groups]
    for g in gs:
        if g.get("mask") is not None:
            g["t_eval_idx"] = th.size // 3
    comps = [("L", X) for X in active] + [("pos", int(i), c) for X in active
                                          for i in setup.members[X] for c in (0, 1)]
    sens = timed("d: S3 sensitivities", model.sensitivities, comps)
    con = MultiPopSoilConstraint(model, xy, z_mode="argmax", **kw)
    read = []
    orig = con.restricted

    def restricted(rows):
        read.append(len(rows))
        return orig(rows)
    con.restricted = restricted
    u, J = timed("d: S3 soil_by_time (two read times, argmax)", soil_by_time, con, th, gs,
                 components=comps, sens=sens)
    con.restricted = orig
    parts = [con.values_and_jacobian(th, comps, sens=sens, t_eval_idx=g.get("t_eval_idx", -1),
                                     groups=[g]) for g in gs]
    u_ref = np.concatenate([p[0] for p in parts])
    J_ref = np.vstack([p[1] for p in parts])
    du, umax = diff(u, u_ref)
    dJ, Jmax = diff(J, J_ref)
    check(len(read) == 2 and sum(read) == xy.shape[0] and du <= TOL and dJ <= TOL * Jmax,
          f"(d) S3 soil_by_time, argmax: rows read per time {read} of {xy.shape[0]} (restricted), "
          f"values within {du:.1e} K (|u| up to {umax:.3f} K), Jacobian within {dJ:.1e} "
          f"({dJ / Jmax:.1e} of the largest) of one evaluation per group on all rows")

    if single is None:
        return
    # the single plant (coupled 1-D): the same forced widening
    from optigeos_v2.gradients.coupled_soil import CoupledSoilConstraint

    run, rec = single
    xs = run.eval_xy
    cs = CoupledSoilConstraint(rec["solver"], xs, cj=rec["cj"], z_mode="argmax")
    P = cs._prep(run.time_sec, -1)            # the default search
    check(int(np.max(cs.last_zstar_level)) == 0,
          f"(d) S2_length (coupled 1-D, {xs.shape[0]} sensors), default range 1.5 x L: no "
          f"sensor widens")
    scan1, dgdz1 = cs._zstar_separable(P)
    L = P["L"]
    widened("(d) S2_length (coupled 1-D), start range 0.3 x L", cs, scan1, dgdz1,
            lambda k: FORCED_MULT * L * 2.0 ** int(k),
            lambda: cs._resolve_zstar(P, z_max_mult=FORCED_MULT))


# ---------------------------------------------------------------- peaks
def check_s5_identity():
    from optigeos_v2 import peak_pulse

    seen = []
    build = peak_pulse.PeakEvents.build.__func__

    def spy(cls, **kw):
        ev = build(cls, **kw)
        if ev is not None:
            seen.append(ev)
        return ev
    peak_pulse.PeakEvents.build = classmethod(spy)
    try:
        numbers = timed("peaks: S5_monthly_peaks stage case", run_checks.run_case,
                        os.path.join(STAGE, "S5_monthly_peaks.optigeos"), None)
    finally:
        peak_pulse.PeakEvents.build = classmethod(build)
    numbers.pop("_notes", None)
    with open(os.path.join(STAGE, "expected.json"), encoding="utf-8") as f:
        ref = json.load(f)["S5_monthly_peaks"]
    # batch P1 (NF-EN-01): the single-plant soil map reads a scaled radial table, so its
    # maximum moved 1.2992469985513413 -> 1.2989590327562315 K; batch P2 (item 4, rings
    # around the boreholes) -> 1.3161568226799023 K (expected.json unchanged, inside the
    # stage tolerance); every other number stays bit for bit
    own = ("runtime_s", "soil_dT_max_K")
    differ = [k for k, v in numbers.items() if k not in own and ref.get(k) != v]
    check(not differ, f"peaks: S5_monthly_peaks, {len(numbers) - 2} numbers equal to "
                      f"expected.json bit for bit (outlet_min_C {numbers.get('outlet_min_C')!r}, "
                      f"{numbers.get('peaks')} peaks; differing: {differ})")
    soil, soil_ref = numbers.get("soil_dT_max_K"), ref.get("soil_dT_max_K")
    soil_ok = soil is not None and abs(float(soil) - S5_SOIL_DT_MAX_K) <= S5_SOIL_TOL_K
    check(soil_ok, f"peaks: S5_monthly_peaks soil_dT_max_K {soil!r} K (batch P2, rings around "
                   f"the boreholes: within {S5_SOIL_TOL_K:g} K of {S5_SOIL_DT_MAX_K!r} K; "
                   f"expected.json {soil_ref!r} K)")
    ok = bool(seen) and all(
        ev.step_h == MONTH_H and np.array_equal(ev.end_h, ev.true_end_h)
        and np.array_equal(ev.t_years, ev.true_end_h / 8760.0)
        and not np.any(ev.approximate) and np.all(ev.shift_h == 0.0) for ev in seen)
    check(ok, f"peaks: S5's events on the 730-h axis ({[(ev.step_h, ev.K) for ev in seen]}): "
              f"end_h == true_end_h, t_years = true_end_h / 8760, none approximate")


def check_joint_peaks():
    import peak_run_check as prc
    from backend.models.multi import MultiSystemConfig
    from backend.services import multi_system_service as mss
    from backend.services.multi_system_service import run_multi_simulation
    from backend.services.peak_notes import peak_step_info, peak_step_note, peak_step_warning

    cfg, _ocfg = prc.s1_configs()
    mean, peaks = prc.s5_table(np.asarray(cfg.demand_w, float)[:8760])
    durations = np.array([5, 6, 14, 3, 24, 7, 5, 6, 14, 3, 24, 7])
    hours = np.where(peaks.heat_dp != 0, durations, 0)
    v1 = dataclasses.replace(peaks, heat_hours=hours, heat_end_h=hours)

    def joint(table, step_h):
        a, b = prc.joint_config(cfg, mean, table).systems
        b = dataclasses.replace(b, dt_seconds=float(step_h) * 3600.0)
        return MultiSystemConfig(systems=[a, b], soil=None, compute_soil_field=False)

    def run(table, step_h, label):
        jc = joint(table, step_h)
        setup = mss._Setup(jc, [s.positions for s in jc.systems])
        ev = setup.events.get(0)
        res = timed(f"peaks: joint run {label} {step_h} h", run_multi_simulation, jc)
        pk = res.systems[0].peaks
        out = {(int(k), int(y), int(m)): float(v)
               for k, y, m, v in zip(pk.kind, pk.year, pk.month, pk.outlet)}
        flags = {(int(k), int(y), int(m)): bool(f)
                 for k, y, m, f in zip(ev.kind, ev.year, ev.calendar_month, ev.approximate)}
        return dict(step=jc.step_hours, ev=ev, out=out, flags=flags,
                    a_min=float(res.systems[0].min_mean_fluid_temperature))

    def errors(r, ref):
        ap = [abs(v - ref["out"][k]) for k, v in r["out"].items() if r["flags"][k]]
        ot = [abs(v - ref["out"][k]) for k, v in r["out"].items() if not r["flags"][k]]
        return max(ap, default=0.0), max(ot, default=0.0), len(ap), len(ot)

    ref = run(peaks, 1, "S5 table")
    check(ref["step"] == 1 and peak_step_info(ref["ev"]) is None
          and not any(ref["flags"].values()),
          f"peaks: joint run on the 1-h step: {len(ref['out'])} events of A, none approximate, "
          f"no peak_step_info")
    r2 = run(peaks, 2, "S5 table")
    ea, eo, na, no = errors(r2, ref)
    check(r2["step"] == 2 and peak_step_info(r2["ev"]) is None and na == 0 and eo <= 1e-4,
          f"peaks: 2-h step: no peak_step_info, {no} events within {eo * 1e3:.3f} mK of the "
          f"1-h run (limit 0.1 mK)")
    for h, lim_a, lim_o in ((6, 0.020, 0.002), (24, 0.060, 0.008)):
        r = run(peaks, h, "S5 table")
        ea, eo, na, no = errors(r, ref)
        info = peak_step_info(r["ev"])
        note = peak_step_note(info) if info else ""
        warn = peak_step_warning(type("R", (), {"metadata": {"peak_step": info}})())
        check(r["step"] == h and info is not None and info["step_h"] == h
              and info["count"] == 2 and info["events"] == [[1, 2]]
              and f"{h}-h" in note and warn[0] == "approx" and warn[1] == note,
              f"peaks: {h}-h step: peak_step_info {info}; note: {note!r}; warning "
              f"{warn[0]!r}")
        check(na == 2 and ea <= lim_a and eo <= lim_o
              and abs(r["a_min"] - ref["a_min"]) <= 0.060,
              f"peaks: {h}-h step against the 1-h run: {na} approximate events within "
              f"{ea * 1e3:.2f} mK (limit {lim_a * 1e3:.0f}; before T3 166.8 / 213.4 mK at "
              f"6 / 24 h), {no} others within {eo * 1e3:.2f} mK (limit {lim_o * 1e3:.0f}); A's "
              f"minimum {r['a_min']:.4f} °C vs {ref['a_min']:.4f} °C")
    check(peak_step_warning(type("R", (), {"metadata": {}})()) == (None, "")
          and peak_step_warning(object()) == (None, "")
          and peak_step_warning(type("R", (), {"metadata": {"peak_step": {
              "step_h": 6, "max_shift_h": 4.0, "count": 0, "events": []}}})()) == (None, ""),
          "peaks: peak_step_warning without peak_step, without metadata and with count 0: "
          "(None, '')")
    shift_note = peak_step_note({"step_h": 6, "max_shift_h": 4.0, "count": 0, "events": []})
    many = peak_step_note({"step_h": 2, "max_shift_h": 1.0, "count": 8,
                           "events": [[1, 1], [1, 4], [1, 10], [1, 12]]})
    check("6-h" in shift_note and "4 h away" in shift_note and many.count(";") == 3
          and "…" in many,
          f"peaks: the shift note {shift_note!r}; four pairs are named as three and '…': "
          f"{many!r}")
    v1_ref = run(v1, 1, "V1")
    r = run(v1, 2, "V1")
    ea, eo, na, no = errors(r, v1_ref)
    info = peak_step_info(r["ev"])
    check(info is not None and info["count"] == 8
          and info["events"] == [[1, 1], [1, 4], [1, 10], [1, 12]] and eo <= 1e-4,
          f"peaks: V1 (heating windows at the month start) on the 2-h step: peak_step_info "
          f"{info}; {no} others within {eo * 1e3:.3f} mK of its 1-h run (limit 0.1 mK); the "
          f"{na} approximate ones within {ea * 1e3:.1f} mK (information)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", default="b,c,d,peaks",
                    help="comma-separated parts: b, c, d, peaks (default: all)")
    parts = {p.strip() for p in ap.parse_args().part.split(",") if p.strip()}
    run_checks._setup()
    t0 = time.perf_counter()
    single = None
    if "b" in parts:
        single = check_length_only()
    if "c" in parts:
        check_shared_depth()
    if "d" in parts:
        check_worst_depth(single)
    if "peaks" in parts:
        check_s5_identity()
        check_joint_peaks()
    print("\ntimes:")
    for key, value in TIMES.items():
        print(f"  {value:8.2f} s  {key}")
    print(f"\n{time.perf_counter() - t0:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
