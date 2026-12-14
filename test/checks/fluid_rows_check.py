# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the optimizers' fluid rows (speed-up D; about 3 min, < 600 MB).

    python test/checks/fluid_rows_check.py

Speed-up D (batch 7): the optimizers read the outlet value and its Jacobian at their
critical hours through adjoint bases of those hours, built once per hour and run
(``optigeos_v2.step_kernel.step_bases``).  Joint and coupled-2D runs:
``MultiPopEvaluator`` calls
``optigeos_v2.multipop.multipop_kernel.MultiPopCoupledModel.outlet_and_jacobian_at``; the
full hourly series ``outlet_and_jacobian`` stays as the reference.  The rows agree within
1e-10 K and 1e-12 of the largest Jacobian entry, at start designs built as the joint
service builds them:

* ``S3_multi_systemdesign`` (1 h, 3 years): every plant's critical rows (the simulated
  plant's too), a row in the first block, the rows around the first block end, the last
  step; every design component;
* the same project at the 24-h step (the last block is padded) and at the monthly step
  (one step per block);
* ``S4_opt2`` (two designed plants, 10 years): the critical rows of both; every component;
* the example project ``test/Beispielprojekt.optigeos`` (25 years): rows of both plants,
  among them rows of plant 1 before its start in year 20 (no load: zero bases); the
  lengths and three boreholes' positions as components;
* a coupled-2D single plant (the first 12 of ``S1_simulation``'s boreholes,
  ``optimization_service._Run._multipop``: one population per borehole): the critical
  rows, the first block, the last step; every component (block level, before the tie);
* ``MultiPopEvaluator``: ``fluid_v`` / ``fluid_J`` equal the reference rows, the soil
  rows equal those of the model's own sensitivities bit for bit; a dict of bases shared by
  two solves (an exchange round with more rows) builds only the new rows; a dict built
  for another time axis is cleared; a call without rows gives (0, ncomp).

Single plant, coupled 1D (the default model): ``CoupledDesignEvaluator`` calls
``optigeos_v2.gradients.coupled_gradient.CoupledJacobian.outlet_rows_adjoint``; the
references are the full outlet series and ``gradient_adjoint`` (per row).  Within
1e-10 K and 1e-10 of the largest entry of the length column and of the position block,
on ``S2_systemdesign``'s plant at its table positions, the 16 BHEs of its start layout
(two years: the reference holds M x n hourly kernels up to each row), the critical rows, the first block and the last
step; at a second design with the same dict of bases (no new bases for the same hours);
the evaluator's ``fluid_fun`` / ``fluid_jac``; and at the 24-h step (3 years, padded
last block).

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
from optigeos_v2.multipop.multipop_kernel import MultiPopCoupledModel  # noqa: E402
from optigeos_v2.multipop.multipop_optimization import (MultiPopEvaluator,  # noqa: E402
                                                        critical_indices)

TOL_K = 1e-10     # values [K]
TOL_REL = 1e-12   # Jacobian, of its largest entry
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def joint_start(path, step_h=None, positions=None):
    """(cfg, setup, model, lengths, active) of a project's joint run at its start design.

    ``step_h`` sets every plant's time step; ``positions`` reuses the start layouts of an
    earlier call (the CVT start layout as ``soil_separable_check.start_design`` builds it
    when the configuration has no positions).
    """
    from backend.services import multi_system_service as mss
    from gui.core import gui_adapter

    plants = run_checks._run_plants(run_checks._load_project(path))
    if step_h is not None:
        for plant in plants:
            states = plant["states"]
            states.setdefault("simparams", {})["dt"] = str(int(round(step_h * 3600)))
            if states.get("optimization"):
                states["optimization"]["dt"] = states["simparams"]["dt"]
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    if positions is None:
        flats = [mss._flat_of(s, cfg) for s in cfg.systems]
        cons = [mss._constraints(f) for f in flats]
        advection = np.asarray(flats[0]["advection_vector"], float)
        d_any = max(c["d_min"] for c in cons)
        positions = []
        np.random.seed(cfg.seed)
        for X, s in enumerate(cfg.systems):
            if s.designs_positions and s.positions is None:
                others = [np.asarray(o.positions, float).reshape(-1, 2) for o in cfg.systems
                          if o is not s and not o.designs_positions]
                geo = mss._ShiftedGeometry(s.polygon, int(s.n_boreholes), None,
                                           exclude=np.vstack(others) if others else None,
                                           d_exclude=d_any)
                positions.append(np.asarray(geo.initialize_layout(
                    advection, beta="auto", delta=cons[X]["d_min"] / 2.0, seed=cfg.seed), float))
            else:
                positions.append(np.asarray(s.positions, float).reshape(-1, 2))
    setup = mss._Setup(cfg, positions)
    lengths = mss._start_lengths(cfg.systems, setup.con)
    model = setup.builder(lengths).build(setup.all_positions(), lengths)
    active = [X for X, s in enumerate(cfg.systems) if s.role == "opt"]
    return cfg, setup, model, lengths, active, positions


def joint_components(setup, plants, n_pos=None):
    """("L", X) of ``plants``, then the positions of their boreholes (the first ``n_pos``
    of each plant, all with None)."""
    comps = [("L", X) for X in plants]
    for X in plants:
        members = setup.members[X] if n_pos is None else setup.members[X][:n_pos]
        comps += [("pos", int(i), c) for i in members for c in (0, 1)]
    return comps


def rows_of(model, th, windows=None, extra=None):
    """Every system's critical rows at this design (``critical_indices``), then ``extra``."""
    T0 = np.asarray(model.outlet(th))
    crit = critical_indices(T0, systems=list(range(model.S)), windows=windows)
    for X, more in (extra or {}).items():
        crit[X] += [int(i) for i in more if int(i) not in crit[X]]
    return crit


def compare(label, model, th, rows, comps):
    """Rows only against the full series (``outlet_and_jacobian``) at ``rows``."""
    t = time.perf_counter()
    T, J = model.outlet_and_jacobian(th, comps)
    t_ref = time.perf_counter() - t
    T_ref = np.array([T[X, i] for X, r in enumerate(rows) for i in r])
    J_ref = np.array([J[X, i, :] for X, r in enumerate(rows) for i in r])
    del T, J
    bases = {}
    t = time.perf_counter()
    T_r, J_r = model.outlet_and_jacobian_at(th, comps, rows, bases=bases)
    t_first = time.perf_counter() - t
    t = time.perf_counter()
    T_2, J_2 = model.outlet_and_jacobian_at(th, comps, rows, bases=bases)
    t_second = time.perf_counter() - t
    dT = float(np.max(np.abs(T_r - T_ref)))
    dJ = float(np.max(np.abs(J_r - J_ref)))
    sJ = float(np.max(np.abs(J_ref)))
    n_rows = sum(len(r) for r in rows)
    check(T_r.shape == (n_rows,) and J_r.shape == (n_rows, len(comps))
          and dT <= TOL_K and dJ <= TOL_REL * sJ,
          f"{label}: {n_rows} rows {rows}, {len(comps)} components: max |dT| = {dT:.1e} K, "
          f"max |dJ| = {dJ:.1e} ({dJ / sJ:.1e} of the largest)")
    check(np.array_equal(T_2, T_r) and np.array_equal(J_2, J_r),
          f"{label}: the second call (bases kept) equals the first bit for bit")
    print(f"      {label}: full series {t_ref:.2f} s, rows only {t_first:.2f} s with the bases, "
          f"{t_second:.3f} s with the bases kept ({th.size} steps)", flush=True)
    return bases


def zero_bases(model, bases, keys):
    """True when the bases of ``keys`` are all zero (no load of Y up to the row)."""
    return all(not np.any(bases[k][0]) and not np.any(bases[k][1]) for k in keys)


def check_s3():
    """S3_multi_systemdesign at 1 h, 24 h and one month; the evaluator and the dict."""
    path = os.path.join(ROOT, "test", "stage_checks", "S3_multi_systemdesign.optigeos")
    cfg, setup, model, lengths, active, positions = joint_start(path)
    th = setup.time_sec
    Nt = th.size
    comps = joint_components(setup, active)
    edge = [0, 5, 728, 729, 730, 731, Nt // 2, Nt - 1]
    rows = rows_of(model, th, setup.windows, {X: edge for X in range(model.S)})
    bases_1h = compare("S3_multi_systemdesign, 1 h", model, th, rows, comps)

    # --- the evaluator with a run-level dict, as _optimize_joint passes it ------------
    from backend.services import multi_system_service as mss
    from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint

    mb = setup.builder(lengths)
    pos0 = setup.all_positions()
    members = np.concatenate([setup.members[X] for X in active])
    nA = len(active)

    def build_fn(x):
        L = list(lengths)
        for a, X in enumerate(active):
            L[X] = float(x[a])
        pos = pos0.copy()
        pos[members] = np.asarray(x[nA:], float).reshape(-1, 2)
        return mb.build(pos, L)

    x0 = np.concatenate([[lengths[X] for X in active], pos0[members].ravel()])
    xy = np.vstack([mss._plant_sensors(setup.systems[X], cfg.boundary_sensor_spacing)
                    for X in active])
    crit = rows_of(model, th, setup.windows)
    requested = []
    original = MultiPopCoupledModel.fluid_row_bases

    def recording(self, time_hourly, keys, hrs_block=730):
        requested.append(sorted(keys))
        return original(self, time_hourly, keys, hrs_block)

    MultiPopCoupledModel.fluid_row_bases = recording
    try:
        run_bases = {}
        ev = MultiPopEvaluator(build_fn, comps, th, crit, eval_xy=xy, z_soil=50.0,
                               verbose=False, fluid_bases=run_bases)
        fv, fJ = ev.fluid_fun(x0), ev.fluid_jac(x0)
        m0 = build_fn(x0)
        T, J = m0.outlet_and_jacobian(th, comps)
        T_ref = np.array([T[X, i] for X, r in enumerate(crit) for i in r])
        J_ref = np.array([J[X, i, :] for X, r in enumerate(crit) for i in r])
        del T, J
        u, uJ = MultiPopSoilConstraint(m0, xy, z_soil=50.0).values_and_jacobian(
            th, comps, sens=m0.sensitivities(comps))
        dT = float(np.max(np.abs(fv - T_ref)))
        dJ = float(np.max(np.abs(fJ - J_ref)))
        sJ = float(np.max(np.abs(J_ref)))
        check(dT <= TOL_K and dJ <= TOL_REL * sJ and ev.T_series is None,
              f"MultiPopEvaluator (S3, 1 h): fluid_v / fluid_J at the critical rows {crit}: "
              f"max |dT| = {dT:.1e} K, max |dJ| = {dJ:.1e} ({dJ / sJ:.1e} of the largest)")
        check(np.array_equal(ev.soil_fun(x0), u) and np.array_equal(ev.soil_jac(x0), uJ),
              "MultiPopEvaluator (S3, 1 h): the soil rows (the model's _last_sens) equal those "
              "of the model's own sensitivities bit for bit")
        keys1 = {(Y, i) for r in crit for i in r for Y in range(model.S)}
        check(set(run_bases) - {"signature"} == keys1 and len(requested) == 1,
              f"MultiPopEvaluator: the run's dict holds the {len(keys1)} bases of the rows "
              f"(one fluid_row_bases call: {len(requested)})")
        # an exchange round: the next solve constrains more rows; only those are built
        crit2 = [list(r) + [i for i in (100, Nt - 2) if i not in r] for r in crit]
        requested.clear()
        ev2 = MultiPopEvaluator(build_fn, comps, th, crit2, verbose=False,
                                fluid_bases=run_bases)
        x1 = x0.copy()
        x1[0] += 1.0
        ev2.fluid_fun(x1)
        new = {(Y, i) for r in crit2 for i in r for Y in range(model.S)} - keys1
        got = set(requested[0]) if requested else set()
        check(len(requested) == 1 and got == new,
              f"a second solve with more rows (exchange round) builds only the {len(new)} new "
              f"bases ({sorted(got)})")
    finally:
        MultiPopCoupledModel.fluid_row_bases = original

    T0, J0 = model.outlet_and_jacobian_at(th, comps, [[] for _ in range(model.S)])
    check(T0.shape == (0,) and J0.shape == (0, len(comps)),
          f"no rows: shapes {T0.shape}, {J0.shape} (0, {len(comps)})")

    # --- 24 h: 30 steps per block, the last block padded ------------------------------
    cfg24, setup24, model24, _l, active24, _p = joint_start(path, step_h=24, positions=positions)
    th24 = setup24.time_sec
    Nt24 = th24.size
    hb = 30
    edge24 = [0, 1, hb - 2, hb - 1, hb, hb + 1, Nt24 - hb // 2, Nt24 - 2, Nt24 - 1]
    rows24 = rows_of(model24, th24, setup24.windows, {X: edge24 for X in range(model24.S)})
    padded = Nt24 % hb
    print(f"      24 h: {Nt24} steps, blocks of {hb} steps, the last block holds {padded} steps "
          f"(padded)", flush=True)
    comps24 = joint_components(setup24, active24)
    compare("S3_multi_systemdesign, 24 h", model24, th24, rows24, comps24)
    # a dict built for the 1-h axis: cleared (another time axis), then the same numbers
    keep = dict(bases_1h)
    T_a, J_a = model24.outlet_and_jacobian_at(th24, comps24, rows24, bases=keep)
    T_b, J_b = model24.outlet_and_jacobian_at(th24, comps24, rows24)
    keys24 = {(Y, i) for r in rows24 for i in r for Y in range(model24.S)}
    check(keep["signature"] != bases_1h["signature"] and set(keep) - {"signature"} == keys24
          and np.array_equal(T_a, T_b) and np.array_equal(J_a, J_b),
          "a dict of bases for another time axis (1 h) is cleared and refilled: the 24-h rows "
          "are those of a new dict")
    # --- one month: one step per block (the inter term at the step itself) -----------
    cfgm, setupm, modelm, _l, activem, _p = joint_start(path, step_h=730, positions=positions)
    thm = setupm.time_sec
    rowsm = rows_of(modelm, thm, setupm.windows,
                    {X: [0, 1, thm.size // 2, thm.size - 1] for X in range(modelm.S)})
    compare("S3_multi_systemdesign, one month", modelm, thm, rowsm,
            joint_components(setupm, activem))


def check_s4():
    path = os.path.join(ROOT, "test", "stage_checks", "S4_opt2.optigeos")
    _cfg, setup, model, _l, active, _p = joint_start(path)
    th = setup.time_sec
    rows = rows_of(model, th, setup.windows)
    compare("S4_opt2 (both plants designed)", model, th, rows, joint_components(setup, active))


def check_example():
    path = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
    _cfg, setup, model, _l, active, _p = joint_start(path)
    th = setup.time_sec
    start = setup.windows[0][0]       # plant 1 starts in year 20: no load before
    rows = rows_of(model, th, setup.windows,
                   {0: [343, 83247, start - 1, start, start + 100],
                    1: [start - 1, start + 100]})
    comps = joint_components(setup, list(range(model.S)), n_pos=2)[:2 + 6]
    bases = compare("example project (25 years, plant 1 from year 20)", model, th, rows, comps)
    zero = [(0, i) for i in (343, 83247, start - 1)]
    check(zero_bases(model, bases, zero),
          f"example project: the bases of plant 1's load at rows before its start are zero "
          f"({zero})")
    # plant 1's profile starts with two hours without load: at its first step the hourly
    # basis is zero, the monthly one (the block mean of its first month) is not
    first = bases[(0, start)]
    later = bases[(0, start + 100)]
    check(not np.any(first[0]) and np.any(first[1]) and np.any(later[0]) and np.any(later[1]),
          "example project: at plant 1's first step (no load in its first two hours) only the "
          "monthly basis is non-zero, 100 steps later both are")


def check_coupled2d():
    from backend.adapters import params_builder
    from backend.services import optimization_service as osv
    from gui.core import gui_adapter

    path = os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos")
    project = run_checks._load_project(path)
    states = run_checks._plant_states(project, "1")
    states.setdefault("optimization", {})["goal"] = "Länge (nur Tiefe)"   # the table positions
    _start, _years, operate, _plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    flat = params_builder.flatten_parameters(cfg.parameters)
    con = osv._constraints(flat)
    demand = cfg.build_full_demand()
    th = cfg.build_time_seconds(len(demand))
    run = osv._Run(cfg, flat, con, demand, th, "coupled2d", "fixed", None)
    # the first 12 of the 25 boreholes: a model of 25 populations alone needs about 0.8 GB
    # (its build and sensitivities; checked once in batch 7: max |dT| 5.7e-14 K, |dJ|
    # 2.1e-14 of the largest, 75 components)
    positions = np.asarray(cfg.fixed_positions, float).reshape(-1, 2)[:12]
    nb = len(positions)
    l_start = run._l_start()
    spec, build_fn, _positions_of, _fixed = run._multipop(positions, list(range(nb)), None,
                                                           l_start)
    x0 = np.hstack([[l_start], positions.ravel()])
    model = build_fn(x0)
    rows = rows_of(model, th, None, {0: [0, 729, 730, th.size - 1]})
    compare(f"coupled 2D, one plant ({nb} boreholes, one population each)", model, th, rows,
            spec.components())


def coupled1d_start(name, years, step_h=None):
    """(run, solver factory, positions, L, time axis) of a single plant's coupled-1D run
    on its table positions (the length goal; ``years`` of operation)."""
    from backend.adapters import params_builder
    from backend.services import optimization_service as osv
    from gui.core import gui_adapter

    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks",
                                                    name + ".optigeos"))
    states = run_checks._plant_states(project, "1")
    states.setdefault("optimization", {})["goal"] = "Länge (nur Tiefe)"   # the table positions
    if step_h is not None:
        states.setdefault("simparams", {})["dt"] = str(int(round(step_h * 3600)))
        states["optimization"]["dt"] = states["simparams"]["dt"]
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=years)
    flat = params_builder.flatten_parameters(cfg.parameters)
    demand = cfg.build_full_demand()
    th = cfg.build_time_seconds(len(demand))
    run = osv._Run(cfg, flat, osv._constraints(flat), demand, th, "coupled1d", "fixed", None)
    positions = np.asarray(cfg.fixed_positions, float).reshape(-1, 2)
    L = run._l_start()
    return run, run._coupled1d_factory(len(positions), L), positions, L, th


def compare_coupled1d(label, factory, L, positions, th, extra, bases):
    """``outlet_rows_adjoint`` against the full outlet series and ``gradient_adjoint``."""
    from optigeos_v2.gradients.coupled_gradient import CoupledJacobian

    solver = factory(L, positions)
    cj = CoupledJacobian(solver)
    t = time.perf_counter()
    T_full = np.asarray(solver.calculate_avg_outlet_fluid(L, positions, th), float)
    rows = [int(np.argmin(T_full)), int(np.argmax(T_full))]
    rows += [i for i in extra if i not in rows]
    ref = np.array([cj.gradient_adjoint(i, th) for i in rows])
    t_ref = time.perf_counter() - t
    t = time.perf_counter()
    T_r, R_r = cj.outlet_rows_adjoint(rows, th, bases=bases)
    t_rows = time.perf_counter() - t
    dT = float(np.max(np.abs(T_r - T_full[rows])))
    parts = []
    ok = dT <= TOL_K
    for what, cols in (("length", slice(0, 1)), ("position", slice(1, None))):
        d = float(np.max(np.abs(R_r[:, cols] - ref[:, cols])))
        sc = float(np.max(np.abs(ref[:, cols])))
        ok = ok and d <= 1e-10 * sc
        parts.append(f"{what} column(s) {d:.1e} ({d / sc:.1e} of the largest)")
    check(ok, f"{label}: {len(rows)} rows {rows}, {R_r.shape[1]} components: max |dT| = "
              f"{dT:.1e} K; " + ", ".join(parts))
    print(f"      {label}: full series + gradient_adjoint per row {t_ref:.2f} s, rows "
          f"{t_rows:.2f} s ({th.size} steps)", flush=True)
    return rows, T_full, ref


def check_coupled1d():
    """Single plant, coupled 1D (the default model): the system design's evaluator rows."""
    from optigeos_v2.gradients.coupled_gradient import CoupledJacobian
    from optigeos_v2.gradients.coupled_optimization_manager import CoupledDesignEvaluator

    # two years of S2_systemdesign's plant on its table positions (16 BHEs since batch 7; 25
    # before): the reference (gradient_adjoint) holds M x n hourly kernels up to each row,
    # about 0.7 GB at five years with 25 BHEs
    _run, factory, positions, L, th = coupled1d_start("S2_systemdesign", 2)
    Nt = th.size
    bases = {}
    rows, T_full, ref = compare_coupled1d(
        f"coupled 1D, one plant ({len(positions)} boreholes, 2 years)", factory, L, positions, th,
        [0, 5, 729, 730, Nt // 2, Nt - 1], bases)
    # another design with the same dict: no new bases, the same agreement
    built = []
    original = CoupledJacobian.row_bases

    def recording(self, need, time_hourly, hrs_block=730):
        built.append(list(need))
        return original(self, need, time_hourly, hrs_block)

    CoupledJacobian.row_bases = recording
    try:
        shifted = positions + np.array([0.7, -0.4])
        compare_coupled1d("coupled 1D, another design (L + 7 m, positions moved)", factory,
                          L + 7.0, shifted, th, [0, Nt - 1], bases)
        new = [i for b in built for i in b]
        check(len(new) <= 2 and not set(new) & set(rows),
              f"coupled 1D: the dict of the first design serves the second (bases built only "
              f"for its own new critical hours: {new})")
        # the evaluator of the system design: fluid_fun / fluid_jac at its hours (the
        # references of the first design)
        x = np.hstack([[L], positions.ravel()])
        ev = CoupledDesignEvaluator(factory, th, primary_index=rows[:2], fluid_bases={})
        fv, fJ = ev.fluid_fun(x), ev.fluid_jac(x)
        dT = float(np.max(np.abs(fv - T_full[rows[:2]])))
        dJ = float(np.max(np.abs(fJ - ref[:2])))
        check(dT <= TOL_K and dJ <= 1e-10 * float(np.max(np.abs(ref[:2])))
              and ev.T_series is None,
              f"CoupledDesignEvaluator: fluid_fun / fluid_jac at {rows[:2]}: max |dT| = "
              f"{dT:.1e} K, max |dJ| = {dJ:.1e}")
    finally:
        CoupledJacobian.row_bases = original

    # 24 h: 30 steps per block, the last block padded (3 years: 1095 steps)
    _run, factory, positions, L, th = coupled1d_start("S2_systemdesign", 3, step_h=24)
    Nt = th.size
    compare_coupled1d("coupled 1D, 24 h (3 years)", factory, L, positions, th,
                      [0, 29, 30, Nt - 10], {})


def main():
    run_checks._setup()
    t = time.perf_counter()
    check_s3()
    check_s4()
    check_example()
    check_coupled2d()
    check_coupled1d()
    print(f"\n{time.perf_counter() - t:.0f} s")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
