# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the soil evaluation of joint runs (40-90 s, about 400 MB).

    python test/checks/soil_separable_check.py

``optigeos_v2.multipop.multipop_soil.MultiPopSoilConstraint`` evaluates the soil
values, their Jacobian and the joint soil map in a separable form (batch 6); the
previous evaluation stays reachable for one stage as ``kernel="dense"``.  At the
start designs of two stage-check projects, built as the joint service builds them:

* ``S3_multi_systemdesign`` (moving depth; the optimizer's sensors and groups) and
  ``S4_sim2`` (fixed depth; the sensors of the readings, both plants differentiated):
  the values and ``values_and_jacobian`` (every row; the length and the position
  columns) agree within 1e-12 K and 1e-12 of the largest entry, and so do the
  implicit columns (the dq-sensitivity contraction) on their own; at the end of
  the axis and at a read time a third of the way in;
* one chunk of 400 points of ``S4_sim2``'s joint soil map (the dense reference in
  4 x 100 points): 1e-12 K;
* ``soil_by_time`` (merged evaluation times): -1 and Nt-1 are one evaluation, equal
  bit for bit to one evaluation per group; with several times each one reads only the
  rows of its groups (also their "grid" depths, and in the "argmax" mode); a time
  whose groups have no rows is not evaluated;
* the quadrature grid of the monthly block ends (``step_kernel.fine_grid``, which the
  separable form reads interval by interval) ends at the last block end for 1-50
  years at the 1-h and 24-h step.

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
from optigeos_v2.multipop.multipop_optimization import soil_by_time  # noqa: E402
from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint  # noqa: E402

TOL = 1e-12
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


def diff(a, b):
    """(max |a - b|, max |b|)."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float(np.max(np.abs(a - b))), float(np.max(np.abs(b)))


def start_design(name):
    """(cfg, setup, model, lengths, active) of a stage-check project at the start design.

    Since batch 7 the projects store their start layouts (the builder gives them as the
    designing plants' positions); a project without one would stop at the builder, the
    run-time layout below is kept for a system design given without positions."""
    from backend.services import multi_system_service as mss
    from gui.core import gui_adapter

    path = os.path.join(ROOT, "test", "stage_checks", name + ".optigeos")
    project = run_checks._load_project(path)
    cfg, _notes = gui_adapter.build_multi_system_config(run_checks._run_plants(project))
    flats = [mss._flat_of(s, cfg) for s in cfg.systems]
    cons = [mss._constraints(f) for f in flats]
    advection = np.asarray(flats[0]["advection_vector"], float)
    d_any = max(c["d_min"] for c in cons)
    positions = []
    np.random.seed(cfg.seed)
    for X, s in enumerate(cfg.systems):
        if s.designs_positions and s.positions is None:   # a start layout made here (no stored one)
            others = [np.asarray(o.positions, float).reshape(-1, 2) for o in cfg.systems
                      if o is not s and not o.designs_positions]
            geo = mss._ShiftedGeometry(s.polygon, int(s.n_boreholes), None,
                                       exclude=np.vstack(others) if others else None,
                                       d_exclude=d_any)
            positions.append(np.asarray(geo.initialize_layout(advection, beta="auto",
                                                              delta=cons[X]["d_min"] / 2.0,
                                                              seed=cfg.seed), float))
        else:
            positions.append(np.asarray(s.positions, float).reshape(-1, 2))
    setup = mss._Setup(cfg, positions)
    lengths = mss._start_lengths(cfg.systems, setup.con)
    model = setup.builder(lengths).build(setup.all_positions(), lengths)
    active = [X for X, s in enumerate(cfg.systems) if s.role == "opt"]
    return cfg, setup, model, lengths, active


def sensors(cfg, setup, plants, own_time):
    """Each plant's boundary (own sources, its own end with ``own_time``) and the hull."""
    from backend.layout.convex_parts import boundary_sensors
    from backend.services import multi_system_service as mss

    xy, groups, off = [], [], 0
    for X in plants:
        s = setup.systems[X]
        if s.polygon is None:
            continue
        pts = mss._plant_sensors(s, cfg.boundary_sensor_spacing)
        mask = np.zeros(setup.nb)
        mask[setup.members[X]] = 1.0
        groups.append({"rows": np.arange(off, off + len(pts)), "mask": mask})
        if own_time:
            groups[-1]["t_eval_idx"] = int(setup.windows[X][1] - 1)
        xy.append(pts)
        off += len(pts)
    pts = boundary_sensors(mss._hull(setup.systems), cfg.boundary_sensor_spacing)
    groups.append({"rows": np.arange(off, off + len(pts)), "mask": None})
    xy.append(pts)
    return np.vstack(xy), groups


def compare(label, model, th, xy, groups, comps, kw):
    """Separable against dense: values, values_and_jacobian, the implicit columns."""
    sens = model.sensitivities(comps)
    sep = MultiPopSoilConstraint(model, xy, **kw)
    den = MultiPopSoilConstraint(model, xy, kernel="dense", **kw)
    resp = {}      # the contracted responses each values_and_jacobian works with
    for con, name in ((sep, "_separable"), (den, "_dense")):
        def record(*a, _f=getattr(con, name), _name=name, **k):
            resp[_name] = _f(*a, **k)
            return resp[_name]
        setattr(con, name, record)
    t = time.perf_counter()
    u_s, J_s = sep.values_and_jacobian(th, comps, sens=sens, groups=groups)
    t_s = time.perf_counter() - t
    t = time.perf_counter()
    u_d, J_d = den.values_and_jacobian(th, comps, sens=sens, groups=groups)
    t_d = time.perf_counter() - t
    print(f"      {label}: {xy.shape[0]} sensors, {len(comps)} components, values_and_jacobian "
          f"{t_s:.2f} s separable, {t_d:.1f} s dense")
    d, s = diff(u_s, u_d)
    check(d <= TOL, f"{label}: values_and_jacobian rows, max |du| = {d:.1e} K "
                    f"(|u| up to {s:.2f} K)")
    nL = sum(c[0] == "L" for c in comps)
    for what, cols in (("length", slice(0, nL)), ("position", slice(nL, None))):
        d, s = diff(J_s[:, cols], J_d[:, cols])
        check(d <= TOL * s, f"{label}: {what} columns, max |dJ| = {d:.1e} "
                            f"({d / s:.1e} of the largest)")
    d, s = diff(resp["_separable"]["impl"], resp["_dense"]["impl"])
    check(d <= TOL * s, f"{label}: implicit (dq-sensitivity) columns, max |d| = {d:.1e} "
                        f"({d / s:.1e} of the largest)")
    d, s = diff(sep.values(th, groups=groups), den.values(th, groups=groups))
    check(d <= TOL, f"{label}: values, max |du| = {d:.1e} K")
    # a read time before the end of the axis (a plant that stops earlier)
    t_mid = th.size // 3
    u_s, J_s = sep.values_and_jacobian(th, comps, sens=sens, t_eval_idx=t_mid, groups=groups)
    u_d, J_d = den.values_and_jacobian(th, comps, sens=sens, t_eval_idx=t_mid, groups=groups)
    d, s = diff(u_s, u_d)
    dj, sj = diff(J_s, J_d)
    check(d <= TOL and dj <= TOL * sj,
          f"{label}, read at step {t_mid}: max |du| = {d:.1e} K (|u| up to {s:.2f} K), "
          f"max |dJ| = {dj:.1e} ({dj / sj:.1e} of the largest)")
    d, s = diff(sep.values(th, t_eval_idx=t_mid, groups=groups),
                den.values(th, t_eval_idx=t_mid, groups=groups))
    check(d <= TOL, f"{label}, read at step {t_mid}: values, max |du| = {d:.1e} K")


def check_joint():
    from backend.services.simulation_service import map_grid, map_region
    from backend.services import multi_system_service as mss

    # S3: a system design next to a simulated plant, the optimizer's rows (moving depth)
    cfg, setup, model, lengths, active = start_design("S3_multi_systemdesign")
    th = setup.time_sec
    xy, groups = sensors(cfg, setup, active, own_time=True)
    comps = [("L", X) for X in active] + [("pos", int(i), c) for X in active
                                          for i in setup.members[X] for c in (0, 1)]
    kw = dict(z_soil=float(np.mean(lengths)) / 2.0, z_mode="moving",
              z_weights=mss._z_weights(model))
    compare("S3_multi_systemdesign, moving depth", model, th, xy, groups, comps, kw)

    # the optimizer's groups: its own end (Nt-1) and the hull (-1) are one time
    sens = model.sensitivities(comps)
    con = MultiPopSoilConstraint(model, xy, **kw)
    calls = []
    orig = con.values_and_jacobian
    con.values_and_jacobian = lambda *a, **k: calls.append(1) or orig(*a, **k)
    u, J = soil_by_time(con, th, groups, components=comps, sens=sens)
    parts = [orig(th, comps, sens=sens, t_eval_idx=g.get("t_eval_idx", -1), groups=[g])
             for g in groups]
    check(len(calls) == 1 and np.array_equal(u, np.concatenate([p[0] for p in parts]))
          and np.array_equal(J, np.vstack([p[1] for p in parts])),
          f"S3: own end (index {th.size - 1}) and hull (-1) in one evaluation ({len(calls)}), "
          "equal bit for bit to one evaluation per group")

    # S4: two simulated plants, the readings' sensors, fixed depth
    cfg, setup, model, lengths, _active = start_design("S4_sim2")
    th = setup.time_sec
    plants = list(range(len(cfg.systems)))
    xy, groups = sensors(cfg, setup, plants, own_time=False)
    comps = [("L", X) for X in plants] + [("pos", int(i), c) for X in plants
                                          for i in setup.members[X] for c in (0, 1)]
    z = float(np.mean(lengths)) / 2.0
    compare("S4_sim2, fixed depth", model, th, xy, groups, comps,
            dict(z_soil=z + 3.7, z_mode="fixed"))

    # one chunk of the joint soil map, as service._soil_map evaluates it
    region = map_region(setup.all_positions(), [s.polygon for s in setup.systems], cfg.plot_pad)
    coarsity = float(cfg.plot_coarsity)
    while True:
        xv, yv, inside = map_grid(region, coarsity)
        if int(inside.sum()) <= cfg.max_map_points:
            break
        coarsity *= 1.25
    mesh = np.column_stack([xv[inside], yv[inside]])[:400]
    t = time.perf_counter()
    u_s = MultiPopSoilConstraint(model, mesh, z_soil=z, z_mode="fixed").values(th)
    t_s = time.perf_counter() - t
    t = time.perf_counter()
    u_d = np.concatenate([MultiPopSoilConstraint(model, mesh[a:a + 100], z_soil=z, z_mode="fixed",
                                                 kernel="dense").values(th)
                          for a in range(0, len(mesh), 100)])
    t_d = time.perf_counter() - t
    d, s = diff(u_s, u_d)
    check(d <= TOL, f"S4_sim2 soil map, {len(mesh)} points: max |du| = {d:.1e} K "
                    f"(|u| up to {s:.2f} K; {t_s:.2f} s separable, {t_d:.1f} s dense)")


class _Stub(MultiPopSoilConstraint):
    """Row values from the row's x, the time and its "grid" depth; records each evaluation."""

    def __init__(self, xy, calls, z_mode="fixed", z_grid=None):
        super().__init__(None, xy, z_grid=z_grid, z_mode=z_mode)
        self.calls = calls

    def _rows(self, time_hourly, t_eval_idx):
        self.calls.append((int(t_eval_idx), self.eval_xy[:, 0].tolist()))
        z = 0.0 if self.z_grid is None else 1e6 * self.z_grid
        return self.eval_xy[:, 0] + 1e3 * time_hourly[t_eval_idx] + z

    def values(self, time_hourly, t_eval_idx=-1, groups=None):
        u = self._rows(time_hourly, t_eval_idx)
        return np.concatenate([u if g.get("rows") is None else u[g["rows"]] for g in groups])

    def values_and_jacobian(self, time_hourly, components, t_eval_idx=-1, sens=None, groups=None):
        u = self.values(time_hourly, t_eval_idx, groups)
        return u, u[:, None] * np.arange(1.0, len(components) + 1.0)


def check_times():
    th = np.arange(1.0, 11.0)
    xy = np.column_stack([np.arange(8.0), np.zeros(8)])
    z_grid = np.arange(8.0) / 100.0
    groups = [{"rows": [0, 1, 2], "t_eval_idx": 9}, {"rows": [3, 4], "t_eval_idx": 4},
              {"rows": [5, 6, 7]}, {"rows": [1, 6], "t_eval_idx": -6}]

    def expected(grid):
        out = []
        for g in groups:
            t = g.get("t_eval_idx", -1) % th.size
            out.append(xy[g["rows"], 0] + 1e3 * th[t] + (1e6 * z_grid[g["rows"]] if grid else 0.0))
        return np.concatenate(out)

    for mode, grid, rows in (("fixed", False, {4: [1, 3, 4, 6], 9: [0, 1, 2, 5, 6, 7]}),
                             ("grid", True, {4: [1, 3, 4, 6], 9: [0, 1, 2, 5, 6, 7]}),
                             ("argmax", False, {4: [1, 3, 4, 6], 9: [0, 1, 2, 5, 6, 7]})):
        for comps in (None, [("L", 0), ("L", 1)]):
            calls = []
            stub = _Stub(xy, calls, z_mode=mode, z_grid=z_grid if grid else None)
            u, J = soil_by_time(stub, th, groups, components=comps)
            want = expected(grid)
            got = {t: [int(x) for x in r] for t, r in calls}
            ok = np.array_equal(u, want) and got == rows and len(calls) == 2
            if comps is not None:
                ok = ok and np.array_equal(J, want[:, None] * np.array([1.0, 2.0]))
            check(ok, f"soil_by_time, {mode}{' with Jacobian' if comps else ''}: times -1 = 9 and "
                      f"-6 = 4 in two evaluations of the rows {rows}, got {got}")
    calls = []
    soil_by_time(_Stub(xy, calls), th, [{"rows": [0, 1], "t_eval_idx": 4}, {"rows": None},
                                        {"rows": [2], "t_eval_idx": 4}])
    got = {t: [int(x) for x in r] for t, r in calls}
    check(got == {4: [0, 1, 2], 9: list(range(8))},
          f"soil_by_time: a time with a group of all rows (rows None) reads all rows, got {got}")
    for mode in ("fixed", "grid"):
        calls = []
        stub = _Stub(xy, calls, z_mode=mode, z_grid=z_grid if mode == "grid" else None)
        u, J = soil_by_time(stub, th, [{"rows": [0, 1]}, {"rows": [], "t_eval_idx": 4}],
                            components=[("L", 0)])
        got = {t: [int(x) for x in r] for t, r in calls}
        want = xy[[0, 1], 0] + 1e3 * th[-1] + (1e6 * z_grid[[0, 1]] if mode == "grid" else 0.0)
        check(got == {9: [0, 1]} and np.array_equal(u, want) and J.shape == (2, 1),
              f"soil_by_time, {mode}: a time whose groups have no rows is not evaluated, got {got}")


def check_block_grids():
    from optigeos_v2.step_kernel import BLOCK_HOURS, block_steps, fine_grid

    bad = []
    for years in range(1, 51):
        for step_h, per_year in ((1.0, 8760), (24.0, 365)):
            th = np.arange(1, years * per_year + 1) * step_h * 3600.0
            hb = block_steps(BLOCK_HOURS, th)
            nblk = -(-th.size // hb)
            tc = np.arange(1, nblk + 1) * hb * step_h * 3600.0
            fine, take = fine_grid(tc)
            if fine[-1] != tc[-1] or take[-1] != fine.size - 1:
                bad.append((years, int(step_h)))
    check(not bad, f"quadrature grid of the block ends ends at the last block, 1-50 years at "
                   f"1 and 24 h (wrong: {bad})")


def main():
    run_checks._setup()
    check_times()
    check_block_grids()
    check_joint()
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
