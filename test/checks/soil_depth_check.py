# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the per-sensor soil depths on the separable form (3-5 min, < 600 MB).

    python test/checks/soil_depth_check.py

Speed-up E (batch 7, 2026-11-15): the soil constraints evaluate the per-sensor depth
modes -- "grid" (a given depth per sensor row; the single plant's start and fixed
depth) and "argmax" (each sensor's worst depth, a scan of 25 depths and a brentq
refine) -- in the separable form of batch 6: ``MultiPopSoilConstraint`` (joint runs,
coupled 2-D) and ``CoupledSoilConstraint`` (single plant, coupled 1-D).  The previous
per-sensor tensors and depth search stay reachable for one stage as
``kernel="dense"``.  Against them, at start designs built as the services build them:

* "grid": the values, ``values_and_jacobian`` (every row; the length and the position
  columns) and, for the joint form, the implicit (dq-sensitivity) columns on their own
  agree within 1e-12 K and 1e-12 of the largest entry: ``S3_multi_systemdesign`` (the
  optimizer's sensors and groups, every 2nd sensor, at a spread of depths; also read at
  a third of the axis) and the single plant of ``S2_length`` (its 25 table positions,
  every 2nd sensor at the start depth L/2 and the others at a spread of depths);
* "argmax", on a subset of the sensors (the dense search takes minutes on all of
  them): every sensor ends on the same branch (brentq, grid fallback, bracket end),
  |dz*| <= 1e-11 m (brentq stops within about 2e-12 m), the values at z* within
  1e-12 K and the Jacobian within 1e-12 of its largest entry -- ``S3`` (every 7th
  sensor) with the plant group read at its own time (a third of the axis) and the hull
  at the end, through ``soil_by_time`` (one search per time on the rows of its groups:
  since batch T3 the depth range is widened per sensor (``optigeos_v2.depth_search``),
  so the "argmax" mode is restricted per read time like the others; within 1e-12 K and
  1e-12 of the largest Jacobian entry of one evaluation per group on all rows -- the
  matrix products sum in another order), the single plant of ``S2_length`` (coupled 1-D,
  every 5th sensor) and its first 9 boreholes as coupled 2-D (one population per
  borehole: the depth factors shared by the length class; 4 sensors).  A sensor with a weak field
  at the read time (|u| < 1e-4 K) is listed, not compared: there the dense kernel's FFT
  round-off decides its depth (``same_search``).

Exit code 1 on a failed check.
"""

from __future__ import annotations

import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import soil_separable_check as ssc  # noqa: E402  (paths, data folder, project loading)

from optigeos_v2.multipop.multipop_optimization import soil_by_time  # noqa: E402
from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint  # noqa: E402

run_checks = ssc.run_checks
ROOT = ssc.ROOT
TOL = 1e-12
TOL_Z = 1e-11      # [m]: brentq's own stopping width is about 2e-12 m
FIELD_MIN = 1e-4   # [K]: a weaker field is not compared (see same_search)
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


diff = ssc.diff


def subset(xy, groups, step):
    """Every ``step``-th sensor, the groups' rows renumbered."""
    keep = np.arange(0, len(xy), step)
    new = {int(r): j for j, r in enumerate(keep)}
    out = []
    for g in groups:
        h = dict(g)
        h["rows"] = np.array([new[int(r)] for r in g["rows"] if int(r) in new], int)
        out.append(h)
    return xy[keep], out


def recorder(con, th):
    """Record (z*, branch, read step, sensor rows) of every depth search of ``con`` and of
    the copies its ``restricted`` makes (batch T3: ``soil_by_time`` reads each time at the
    rows of its groups also in the "argmax" mode); rows None: all sensors of ``con``."""
    calls = []

    def install(obj, rows):
        orig = type(obj)._resolve_zstar.__get__(obj)

        def wrapped(P_, *a, **k):
            z = orig(P_, *a, **k)
            t = int(np.searchsorted(th, P_["lags"][0]))     # lags[0] = t* - 0
            calls.append((np.array(z, float), list(obj.last_zstar_branch), t, rows))
            return z
        obj._resolve_zstar = wrapped
        if hasattr(type(obj), "restricted"):
            make = type(obj).restricted.__get__(obj)

            def restricted(sub_rows):
                sub = make(sub_rows)
                picked = np.asarray(sub_rows, int)
                install(sub, picked if rows is None else rows[picked])
                return sub
            obj.restricted = restricted
    install(con, None)
    return calls


def same_search(label, rec_s, rec_d, field):
    """The depth searches of the separable and the dense kernel: branch and z*.

    ``field(z, t, rows)``: |u| of the sensor rows ``rows`` (None: all) at the depths z,
    read at step t; a search covers the rows its recorder gives (``recorder``: since
    batch T3 one search per read time at the rows of its groups).  A sensor
    with a weak field at the read time (|u| < FIELD_MIN = 1e-4 K at both kernels' z*,
    far below the 0.02 K tolerance of the limits) is listed, not compared: the dense
    kernel's FFT round-off, relative to the sensor's larger values later on the axis,
    decides its depth there.  On S3 after one year: dG/dz of the dense kernel is off by
    about 1e-21 at |u| = 2e-6 K (dz* 3.5e-10 m; the separable dG/dz is 1e-24 at its own
    z*), and at hull sensors the heat has not reached (1e-60 .. 1e-13 K) the dense values
    are FFT noise of about 1e-37 K, so their depth (and a branch: grid fallback) is
    random there; the separable form has no such noise."""
    if len(rec_s) != len(rec_d) or not rec_s:
        check(False, f"{label}: {len(rec_s)} separable and {len(rec_d)} dense depth searches")
        return
    for k, ((z_s, b_s, t, r_s), (z_d, b_d, t_d, r_d)) in enumerate(zip(rec_s, rec_d)):
        same_rows = (r_s is None and r_d is None) or (
            r_s is not None and r_d is not None and np.array_equal(r_s, r_d))
        u = np.maximum(np.abs(field(z_s, t, r_s)), np.abs(field(z_d, t, r_s)))
        cold = np.flatnonzero(u < FIELD_MIN)
        hot = np.flatnonzero(u >= FIELD_MIN)
        flips = [int(e) for e in hot if b_s[e] != b_d[e]]
        counts = {b: [b_d[e] for e in hot].count(b) for b in sorted({b_d[e] for e in hot})}
        dz = float(np.max(np.abs(z_s[hot] - z_d[hot]))) if hot.size else 0.0
        tag = (f"{label}, search {k + 1} (step {t}, "
               + ("all rows" if r_s is None else f"{len(r_s)} rows") + ")")
        names = cold if r_s is None else r_s[cold]
        check(t == t_d and same_rows and hot.size > 0,
              f"{tag}: {hot.size} sensors compared, {cold.size} with a weak field "
              f"(|u| < {FIELD_MIN:g} K, up to {np.max(u[cold]) if cold.size else 0.0:.1e} K: "
              f"rows {names.tolist()})")
        check(not flips, f"{tag}: same branch for the compared sensors ({counts}; "
                         f"differing: {flips})")
        check(dz <= TOL_Z, f"{tag}: max |dz*| = {dz:.1e} m "
                           f"(z* {np.min(z_d[hot]):.2f} .. {np.max(z_d[hot]):.2f} m)")


def rows_and_columns(label, u_s, J_s, u_d, J_d, nL):
    d, s = diff(u_s, u_d)
    check(d <= TOL, f"{label}: rows, max |du| = {d:.1e} K (|u| up to {s:.2f} K)")
    for what, cols in (("length", slice(0, nL)), ("position", slice(nL, None))):
        if J_d[:, cols].size == 0:
            continue
        d, s = diff(J_s[:, cols], J_d[:, cols])
        check(d <= TOL * s, f"{label}: {what} columns, max |dJ| = {d:.1e} "
                            f"({d / s:.1e} of the largest)")


# ---------------------------------------------------------------- joint (multipop)
def compare_grid_joint(label, model, th, xy, groups, comps, z_grid, sens):
    kw = dict(z_mode="grid", z_grid=z_grid)
    sep = MultiPopSoilConstraint(model, xy, **kw)
    den = MultiPopSoilConstraint(model, xy, kernel="dense", **kw)
    resp = {}
    orig = sep._separable_persensor

    def record(*a, **k):
        out = orig(*a, **k)
        if "impl" in out:          # values_and_jacobian (values has no columns)
            resp["sep"] = out
        return out
    sep._separable_persensor = record
    nL = sum(c[0] == "L" for c in comps)
    for t in (-1, th.size // 3):
        tag = f"{label}" + ("" if t == -1 else f", read at step {t}")
        t0 = time.perf_counter()
        u_s, J_s = sep.values_and_jacobian(th, comps, t_eval_idx=t, sens=sens, groups=groups)
        t_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        u_d, J_d = den.values_and_jacobian(th, comps, t_eval_idx=t, sens=sens, groups=groups)
        t_d = time.perf_counter() - t0
        print(f"      {tag}: {xy.shape[0]} sensors, {len(comps)} components, "
              f"values_and_jacobian {t_s:.2f} s separable, {t_d:.1f} s dense", flush=True)
        rows_and_columns(tag, u_s, J_s, u_d, J_d, nL)
        d, s = diff(sep.values(th, t_eval_idx=t, groups=groups), u_d)
        check(d <= TOL, f"{tag}: values, max |du| = {d:.1e} K")
        if t == -1:
            P_ = den._prep(th, t)
            C = den._C_persensor(P_, z_grid)
            impl = np.stack([den._contract_ne(xy.shape[0], C, sens["dq"][ic])
                             for ic in range(len(comps))], axis=2)
            del C
            d, s = diff(resp["sep"]["impl"], impl)
            check(d <= TOL * s, f"{tag}: implicit (dq-sensitivity) columns, max |d| = {d:.1e} "
                                f"({d / s:.1e} of the largest)")


def compare_argmax_joint(label, model, th, xy, groups, comps, sens, kw):
    sep = MultiPopSoilConstraint(model, xy, z_mode="argmax", **kw)
    den = MultiPopSoilConstraint(model, xy, z_mode="argmax", kernel="dense", **kw)
    rec_s, rec_d = recorder(sep, th), recorder(den, th)
    t0 = time.perf_counter()
    u_s, J_s = soil_by_time(sep, th, groups, components=comps, sens=sens)
    t_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    u_d, J_d = soil_by_time(den, th, groups, components=comps, sens=sens)
    t_d = time.perf_counter() - t0
    times = sorted({g.get("t_eval_idx", -1) % th.size for g in groups})
    print(f"      {label}: {xy.shape[0]} sensors, {len(comps)} components, read at steps "
          f"{times}, soil_by_time {t_s:.2f} s separable, {t_d:.1f} s dense", flush=True)
    same_search(label, rec_s, rec_d, lambda z, t, rows: MultiPopSoilConstraint(
        model, xy if rows is None else xy[rows], z_mode="grid", z_grid=z).values(
            th, t_eval_idx=t))
    rows_and_columns(label, u_s, J_s, u_d, J_d, sum(c[0] == "L" for c in comps))
    # the values alone (the final check of a joint run): the same depth search
    u_v, _ = soil_by_time(sep, th, groups)
    d, s = diff(u_v, u_d)
    check(d <= TOL, f"{label}: values, max |du| = {d:.1e} K")
    # one evaluation per time at its groups' rows (batch T3: also in the argmax mode)
    # against one evaluation per group on all rows: equal up to the summation order of
    # the matrix products (bit for bit with one read time)
    parts = [sep.values_and_jacobian(th, comps, sens=sens, t_eval_idx=g.get("t_eval_idx", -1),
                                     groups=[g]) for g in groups]
    du, _s = diff(u_s, np.concatenate([p[0] for p in parts]))
    dJ, sJ = diff(J_s, np.vstack([p[1] for p in parts]))
    check(du <= TOL and dJ <= TOL * sJ,
          f"{label}: soil_by_time within {du:.1e} K and {dJ:.1e} ({dJ / sJ:.1e} of the largest) "
          f"of one evaluation per group on all rows")


def check_joint():
    cfg, setup, model, lengths, active = ssc.start_design("S3_multi_systemdesign")
    th = setup.time_sec
    xy, groups = ssc.sensors(cfg, setup, active, own_time=True)
    comps = [("L", X) for X in active] + [("pos", int(i), c) for X in active
                                          for i in setup.members[X] for c in (0, 1)]
    sens = model.sensitivities(comps)
    Lm = float(max(lengths))
    # grid depths: every 2nd sensor, a spread of depths
    xs, gs = subset(xy, groups, 2)
    compare_grid_joint("S3_multi_systemdesign, grid depths (every 2nd sensor)", model, th, xs, gs,
                       comps, np.linspace(2.0, 1.4 * Lm, xs.shape[0]), sens)

    # argmax: every 7th sensor; the plant's group read at a third of the axis (its own
    # time), the hull at the end
    xs, gs = subset(xy, groups, 7)
    for g in gs:
        if g.get("mask") is not None:
            g["t_eval_idx"] = th.size // 3
    compare_argmax_joint("S3_multi_systemdesign, argmax (every 7th sensor)", model, th, xs, gs,
                         comps, sens, dict(z_soil=float(np.mean(lengths)) / 2.0))


# ---------------------------------------------------------------- single plant
def single_plant(name):
    """(run, solver, cj, sensors, time axis, start length, positions) of a single plant."""
    from backend.adapters import params_builder
    from backend.services import optimization_service as osv
    from gui.core import gui_adapter
    from optigeos_v2.gradients.coupled_gradient import CoupledJacobian

    project = run_checks._load_project(
        os.path.join(ROOT, "test", "stage_checks", name + ".optigeos"))
    states = run_checks._plant_states(project, "1")
    _start, _years, operate, _plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    flat = params_builder.flatten_parameters(cfg.parameters)
    con = osv._constraints(flat)
    demand = cfg.build_full_demand()
    th = np.asarray(cfg.build_time_seconds(len(demand)), float)
    run = osv._Run(cfg, flat, con, demand, th, "coupled1d", "argmax", None)
    xy = run._sensors(True)
    pos = np.asarray(cfg.fixed_positions, float).reshape(-1, 2)
    L = run._l_start()
    solver = run._coupled1d_factory(len(pos), L)(L, pos)
    cj = CoupledJacobian(solver)
    solver.calculate_avg_outlet_fluid(L, pos, th)
    return run, solver, cj, xy, th, L, pos


def compare_single(label, solver, cj, xy, th, kw, argmax=False):
    from optigeos_v2.gradients.coupled_soil import CoupledSoilConstraint

    sep = CoupledSoilConstraint(solver, xy, cj=cj, **kw)
    den = CoupledSoilConstraint(solver, xy, cj=cj, kernel="dense", **kw)
    rec_s, rec_d = recorder(sep, th), recorder(den, th)
    t0 = time.perf_counter()
    u_s, J_s = sep.values_and_jacobian(th, t_eval_idx=-1)
    t_s = time.perf_counter() - t0
    t0 = time.perf_counter()
    u_d, J_d = den.values_and_jacobian(th, t_eval_idx=-1)
    t_d = time.perf_counter() - t0
    print(f"      {label}: {xy.shape[0]} sensors, {J_d.shape[1]} columns, values_and_jacobian "
          f"{t_s:.2f} s separable, {t_d:.1f} s dense", flush=True)
    if argmax:
        same_search(label, rec_s, rec_d, lambda z, t, rows: CoupledSoilConstraint(
            solver, xy if rows is None else xy[rows], z_mode="grid", z_grid=z).values(
                th, t_eval_idx=t))
    rows_and_columns(label, u_s, J_s, u_d, J_d, 1)
    n_before = len(rec_s)
    d, s = diff(sep.values(th, t_eval_idx=-1), u_d)
    check(d <= TOL, f"{label}: values, max |du| = {d:.1e} K"
                    + (" (with its own depth search)" if argmax and len(rec_s) > n_before else ""))


def check_single():
    run, solver, cj, xy, th, L, pos = single_plant("S2_length")
    xs = xy[1::2]
    compare_single("S2_length (coupled 1-D), start depth L/2 (every 2nd sensor)", solver, cj, xs,
                   th, dict(z_mode="grid", z_grid=np.full(xs.shape[0], 0.5 * L)))
    xs = xy[::2]
    compare_single("S2_length (coupled 1-D), grid depths (every 2nd sensor)", solver, cj, xs, th,
                   dict(z_mode="grid", z_grid=np.linspace(2.0, 1.4 * L, xs.shape[0])))
    compare_single("S2_length (coupled 1-D), argmax (every 5th sensor)", solver, cj, xy[::5], th,
                   dict(z_mode="argmax"), argmax=True)

    # its first 9 boreholes as coupled 2-D: one population per borehole, one length
    # class (all 25: a model build of about 45 s and 750 MB)
    del solver, cj
    pos = pos[:9]
    _spec, build_fn, _positions_of, _fixed = run._multipop(pos, list(range(len(pos))), xy, L)
    model = build_fn(np.hstack([[L], pos.ravel()]))
    comps = [("L", 0), ("L", 5), ("pos", 0, 0), ("pos", 7, 1)]
    sens = model.sensitivities(comps)
    xs = xy[3::14]
    compare_argmax_joint("S2_length, 9 boreholes (coupled 2-D), argmax (every 14th sensor)",
                         model, th, xs,
                         [{"rows": np.arange(xs.shape[0]), "mask": None}], comps, sens,
                         dict(z_soil=0.5 * L))


def main():
    run_checks._setup()
    t0 = time.perf_counter()
    check_joint()
    check_single()
    print(f"\n{time.perf_counter() - t0:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
