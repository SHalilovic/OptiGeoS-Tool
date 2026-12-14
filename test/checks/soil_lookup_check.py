# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the single-plant soil maps' radial lookup (no window, about 2 min).

    python test/checks/soil_lookup_check.py

Since 2026-11-14 the two map routines of the core
(``optigeos_v2/soil_map_axial.py`` and ``optigeos_v2/src/FLS_classes.py``,
``calculate_DeltaT_soil_temperature_on_meshgrid``) evaluate the radial response
in the separable form (``step_kernel.step_kernel_weights``: one matrix product
for all radii) instead of one step kernel and one FFT per radius.  On the
``S1_simulation`` stage-check project (configured as the app does, soil limit
switched on) this checks:

0. the quadrature grid (``step_kernel.fine_grid``) ends at the last node for
   1-50 years at the 1-h, 24-h and 730-h step, also where its log grid would
   overshoot it by a few ulp (12 years hourly, for one), and
   ``step_kernel_weights`` is ``step_kernel`` transposed on such a horizon
   (1e-12);
1. the separable maps against the former FFT routines, reproduced here, at the
   same radii (the former 50-point log grid at the last step, 12 points for
   coupled 2D; 8 points at a step in the middle of the run): coupled 1D,
   coupled 2D (a depth profile per borehole) and the uniform model, at most
   1e-11 of the largest |ΔT| (since batch P1 the former routines read the scaled
   table and the shift factor of NF-EN-01, as the core does: ``_scaled``);
2. the property-boundary sensors read at their exact distances
   (``radii="exact"``) against the exact references of the radial-lookup
   measurement of 2026-11-14 (the FFT routine at the 1 400 exact distances):
   coupled 1D 0.7852085262 K, uniform 0.8145016063 K, within 1e-9 K;
3. the 400-point map (``simulation_service.MAP_RADIAL_BINS``): maximum 1.28653 K
   (± 1e-4 K; 1.28683 K before batch P1 (NF-EN-01), 1.30988 K with the former
   50 points);
4. the simulation's boundary reading (``run_simulation``) equals the exact
   reading and does not depend on the map's extent (another visualization
   buffer, no map at all): within 1e-12 K;
5. more distinct sensor-borehole distances than ``FLS_classes.EXACT_MAX_RADII``
   (sensors every 2.5 m): the table over the sensors' own distances agrees with
   the exact evaluation within 1e-5 K.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import copy
import os
import sys
import tempfile
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain ΔT, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))

FAILED = []
REL_TOL = 1e-11          # separable vs FFT at the same radii, relative to max |ΔT|
EXACT_REF = {"coupled1d": 0.7852085262044948, "uniform": 0.814501606285706}
EXACT_TOL_K = 1e-9
MAP400_REF, MAP400_TOL_K = 1.28653, 1e-4
CAPPED_TOL_K = 1e-5


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


# ---------------------------------------------------------------------------
#  The former routines (before 2026-11-14), as the reference: one step kernel
#  and one FFT convolution per radius (and segment), read at the lags.
# ---------------------------------------------------------------------------
def _scaled(solver, lookup, r_grid, diff, dist):
    """Batch P1 (U5, NF-EN-01): the maps interpolate the scaled table exp(|v| r / 2 alpha) T(r)
    and multiply the reading by exp((v.d - |v| r) / 2 alpha) <= 1 at the radius the table
    reads, max(d, MAP_R_MIN) (before: T(r) times exp(v.d / 2 alpha))."""
    from optigeos_v2 import advection
    from optigeos_v2.src.FLS_classes import MAP_R_MIN

    v = np.asarray(solver.advection_vector, float)
    vm = float(np.sqrt(v[0] ** 2 + v[1] ** 2))
    scaled = lookup * np.exp(vm * r_grid / (2.0 * solver.alpha))
    return scaled, advection.shift_factor(diff, np.maximum(dist, MAP_R_MIN), v, solver.alpha)


def fft_map_axial(solver, mesh_xy, L, pos, time_hourly, t_eval_idx=-1, n_rad_bins=50, z_eval=None):
    from optigeos_v2.axial_imposed.axial_kernel import Z_segment
    from optigeos_v2.step_kernel import step_kernel

    k = solver.axial_kernel
    n, M = k.n_seg, k.times.size
    z = 0.5 * L if z_eval is None else float(z_eval)
    dq, per_borehole = solver._axial_increments()
    Nt = len(solver.q_base)
    q_prime_bhe = solver.q_base / (L * solver.Nb)
    t_star = float(time_hourly[t_eval_idx])
    lags = t_star - np.concatenate(([0.0], k.times))[:M]
    live = lags > 0.0
    max_dist_est = np.max(np.abs(mesh_xy)) * 2 + np.max(np.abs(pos))
    r_grid = np.logspace(np.log10(0.05), np.log10(max_dist_est), n_rad_bins)
    pref = 1.0 / (4.0 * np.pi * solver.ks)
    n_fft = 2 * Nt
    Q_fft = np.fft.fft(q_prime_bhe, n=n_fft)
    C = np.zeros((n_rad_bins, n, M))
    for i, r in enumerate(r_grid):
        K = step_kernel(
            lambda tau, r=r: (pref * solver._radial_kernel(r, tau) * solver._decay_kernel(tau)
                              * np.stack([Z_segment(z, k.edges[s], k.H[s], solver.alpha, tau)
                                          for s in range(n)])),
            time_hourly)
        for s in range(n):
            conv = np.real(np.fft.ifft(Q_fft * np.fft.fft(K[s], n=n_fft))[:Nt])
            C[i, s, live] = np.interp(lags[live], time_hourly, conv)
    scale = L * solver.Nb
    lookup = (-scale * np.einsum("ism,mks->ki", C, dq) if per_borehole
              else -scale * np.einsum("ism,ms->i", C, dq))
    diff = mesh_xy[:, np.newaxis, :] - pos[np.newaxis, :, :]
    dist = np.linalg.norm(diff, axis=2)
    lookup, S = _scaled(solver, lookup, r_grid, diff, dist)
    if per_borehole:
        contrib = np.empty_like(dist)
        for kk in range(pos.shape[0]):
            contrib[:, kk] = np.interp(dist[:, kk], r_grid, lookup[kk], right=0.0)
    else:
        contrib = np.interp(dist, r_grid, lookup, right=0.0)
    return np.sum(contrib * S, axis=1)


def fft_map_uniform(solver, mesh_xy, L, pos, time_hourly, t_eval_idx=-1, n_rad_bins=50):
    from optigeos_v2.step_kernel import step_kernel

    Nt = len(solver.q_base)
    q_prime_bhe = solver.q_base / L / solver.Nb
    max_dist_est = np.max(np.abs(mesh_xy)) * 2 + np.max(np.abs(pos))
    r_grid = np.logspace(np.log10(0.05), np.log10(max_dist_est), n_rad_bins)
    pref = 1.0 / (4.0 * np.pi * solver.ks)
    n_fft = 2 * Nt
    Q_fft = -np.fft.fft(q_prime_bhe, n=n_fft)
    lookup = np.zeros(n_rad_bins)
    for i, r in enumerate(r_grid):
        K_tau = step_kernel(
            lambda tau, r=r: (pref * solver._radial_kernel(r, tau) * solver._decay_kernel(tau)
                              * solver._mathcal_Z_mid(L, tau)),
            time_hourly)
        lookup[i] = np.real(np.fft.ifft(Q_fft * np.fft.fft(K_tau, n=n_fft))[:Nt])[t_eval_idx]
    diff = mesh_xy[:, np.newaxis, :] - pos[np.newaxis, :, :]
    dist = np.linalg.norm(diff, axis=2)
    lookup, S = _scaled(solver, lookup, r_grid, diff, dist)
    return np.sum(np.interp(dist, r_grid, lookup, right=0.0) * S, axis=1)


# ---------------------------------------------------------------------------
def check_grids():
    """0. The quadrature grid ends at the last node; the transposed kernel there."""
    from optigeos_v2.step_kernel import (DEFAULT_N_FINE, DEFAULT_T_LO, fine_grid, step_kernel,
                                         step_kernel_weights)

    over, bad = [], []
    for years in range(1, 51):
        for step_h in (1.0, 24.0, 730.0):
            nodes = np.arange(1, int(round(years * 8760 / step_h)) + 1) * step_h * 3600.0
            lo = min(DEFAULT_T_LO, 0.5 * nodes[0])
            if np.logspace(np.log10(lo), np.log10(nodes[-1]), DEFAULT_N_FINE)[-1] > nodes[-1]:
                over.append((years, int(step_h)))
            fine, take = fine_grid(nodes)
            if fine[-1] != nodes[-1] or take[-1] != fine.size - 1:
                bad.append((years, int(step_h)))
    check(not bad, f"quadrature grid ends at the last node, 1-50 years at 1, 24 and 730 h "
                   f"(the log grid alone overshoots for {len(over)} of them, e.g. {over[:5]}; "
                   f"wrong: {bad})")
    years, step_h = next((o for o in over if o[1] == 1), (12, 1))
    nodes = np.arange(1, years * 8760 + 1) * 3600.0

    def g(tau):
        return np.stack([np.exp(-tau / 3e8) / np.sqrt(1.0 + tau), 1.0 / (1.0 + tau / 1e6)])

    weights = np.random.default_rng(1).normal(size=(nodes.size, 3))
    ref = step_kernel(g, nodes) @ weights
    tau, omega = step_kernel_weights(nodes, weights)
    err = float(np.abs(g(tau) @ omega - ref).max() / np.abs(ref).max())
    check(err <= 1e-12, f"step_kernel_weights = step_kernel transposed at {years} years hourly "
                        f"(log grid overshoot: {(years, step_h) in over}): {err:.1e} of the largest")


def s1_config(rc, model):
    """The S1_simulation plant as the app configures it, soil limit at the boundary on."""
    from gui.core import gui_adapter

    project = rc._load_project(os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    states = copy.deepcopy(rc._plant_states(project, "1"))
    states.setdefault("simparams", {}).update(soil_limit=True, compute_soil_field=True, model=model)
    start, years, operate, plants = rc._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    return cfg


def s1_case(cfg):
    """The solver, map points and sensors of a simulation of ``cfg`` (as ``_simulate`` builds them)."""
    from backend.adapters import params_builder
    from backend.layout.convex_parts import boundary_sensors
    from backend.services import simulation_service as ss

    flat = params_builder.flatten_parameters(cfg.parameters)
    demand = cfg.build_full_demand()
    time_sec = cfg.build_time_seconds(len(demand))
    positions = np.asarray(cfg.positions, dtype=float).reshape(-1, 2)
    flat["number_of_boreholes"] = int(positions.shape[0])
    solver, _res = ss.build_solver(flat, positions, demand, cfg.bhe_type, cfg.model,
                                   t_max=float(time_sec[-1]))
    region = ss.map_region(positions, [cfg.map_area], cfg.plot_pad)
    xv, yv, inside, _c = ss.budget_map_grid(region, cfg.plot_coarsity, cfg.max_map_points)
    mesh = np.column_stack([xv[inside], yv[inside]])
    sensors = (cfg.sensor_xy if cfg.sensor_xy is not None
               else boundary_sensors(cfg.boundary_polygon, cfg.boundary_sensor_spacing))
    return dict(solver=solver, L=float(flat["length"]), pos=positions, time=time_sec, mesh=mesh,
                sensors=np.asarray(sensors, float), own_end=min(len(time_sec), cfg.operate_steps) - 1)


def new_map(case, model, points, t_eval_idx=-1, **kw):
    s = case["solver"]
    if model != "uniform":
        kw.setdefault("z_eval", 0.5 * case["L"])
    return np.asarray(s.calculate_DeltaT_soil_temperature_on_meshgrid(
        points, case["L"], case["pos"], case["time"], t_eval_idx=t_eval_idx, **kw), float)


def old_map(case, model, points, t_eval_idx=-1, n_rad_bins=50):
    if model == "uniform":
        return fft_map_uniform(case["solver"], points, case["L"], case["pos"], case["time"],
                               t_eval_idx, n_rad_bins)
    return fft_map_axial(case["solver"], points, case["L"], case["pos"], case["time"],
                         t_eval_idx, n_rad_bins, z_eval=0.5 * case["L"])


def check_equivalence(case, model):
    """1. separable vs FFT at the same radii (the FFT routine costs about 0.3 s per radius)."""
    nt = len(case["time"])
    n_last = 12 if model == "coupled2d" else 50
    for t_idx, n_bins in ((-1, n_last), (nt // 2 + 123, 8)):
        label = f"{'last step' if t_idx == -1 else f'step {t_idx}'}, {n_bins} radii"
        t0 = time.perf_counter()
        ref = old_map(case, model, case["mesh"], t_idx, n_bins)
        t_ref = time.perf_counter() - t0
        t0 = time.perf_counter()
        new = new_map(case, model, case["mesh"], t_idx, n_rad_bins=n_bins)
        t_new = time.perf_counter() - t0
        err = float(np.abs(new - ref).max() / np.abs(ref).max())
        check(err <= REL_TOL, f"{model}, {label}: separable = FFT routine, max |diff| / max |ΔT| "
                              f"{err:.1e} (max ΔT {ref.max():.10f} K; FFT {t_ref:.1f} s, "
                              f"separable {t_new:.2f} s)")


def main():
    import run_checks as rc  # (changes to the repository root)

    rc._setup()
    from backend.services import simulation_service as ss

    check_grids()
    for model in ("coupled1d", "coupled2d", "uniform"):
        cfg = s1_config(rc, model)
        t0 = time.perf_counter()
        case = s1_case(cfg)
        print(f"S1 {model}: {len(case['pos'])} boreholes, {len(case['time'])} steps, "
              f"{len(case['mesh'])} map points, {len(case['sensors'])} sensors "
              f"(set-up {time.perf_counter() - t0:.1f} s)", flush=True)
        check_equivalence(case, model)

        if model in EXACT_REF:
            # 2. exact distances at the sensors
            t0 = time.perf_counter()
            u = new_map(case, model, case["sensors"], case["own_end"], radii="exact")
            dt = time.perf_counter() - t0
            got = float(np.abs(u).max())
            check(abs(got - EXACT_REF[model]) <= EXACT_TOL_K,
                  f"{model}: boundary at the exact distances {got:.10f} K = reference "
                  f"{EXACT_REF[model]:.10f} K (diff {got - EXACT_REF[model]:+.1e} K; {dt:.2f} s)")

        if model == "coupled1d":
            # 3. the 400-point map
            t0 = time.perf_counter()
            v400 = new_map(case, model, case["mesh"], n_rad_bins=ss.MAP_RADIAL_BINS)
            dt = time.perf_counter() - t0
            check(ss.MAP_RADIAL_BINS == 400 and abs(v400.max() - MAP400_REF) <= MAP400_TOL_K,
                  f"{ss.MAP_RADIAL_BINS}-point map: max ΔT {v400.max():.6f} K (reference "
                  f"{MAP400_REF} ± {MAP400_TOL_K:g} K; {dt:.2f} s)")

            # 4. the simulation's boundary reading: exact, and not following the map
            readings = {}
            for label, change in (("as set", {}), ("buffer 80 m", {"plot_pad": 80.0}),
                                  ("no map", {"compute_soil_field": False})):
                c = copy.copy(cfg)
                for key, value in change.items():
                    setattr(c, key, value)
                t0 = time.perf_counter()
                res = ss.run_simulation(c)
                readings[label] = float(res.metadata["boundary_dt"])
                print(f"      run_simulation, {label}: boundary {readings[label]:.12f} K "
                      f"({time.perf_counter() - t0:.1f} s)", flush=True)
            spread = max(readings.values()) - min(readings.values())
            check(spread <= 1e-12, f"boundary reading independent of the map (spread {spread:.1e} K)")
            check(abs(readings["as set"] - EXACT_REF[model]) <= EXACT_TOL_K,
                  f"run_simulation reads the exact boundary value ({readings['as set']:.10f} K)")

            # 5. more distinct distances than EXACT_MAX_RADII: a table over the sensors' own range
            from backend.layout.convex_parts import boundary_sensors
            from optigeos_v2.src import FLS_classes

            dense = np.asarray(boundary_sensors(cfg.boundary_polygon, 2.5), float)
            n_dist = np.unique(np.round(np.linalg.norm(
                dense[:, None, :] - case["pos"][None, :, :], axis=2), 9)).size
            t0 = time.perf_counter()
            capped = new_map(case, model, dense, case["own_end"], radii="exact")
            t_cap = time.perf_counter() - t0
            cap = FLS_classes.EXACT_MAX_RADII
            FLS_classes.EXACT_MAX_RADII = 10 ** 9
            try:
                t0 = time.perf_counter()
                exact = new_map(case, model, dense, case["own_end"], radii="exact")
                t_ex = time.perf_counter() - t0
            finally:
                FLS_classes.EXACT_MAX_RADII = cap
            err = float(np.abs(capped - exact).max())
            check(n_dist > cap and err <= CAPPED_TOL_K,
                  f"{len(dense)} sensors, {n_dist} distances (> {cap}): table of {cap} radii = exact "
                  f"within {err:.1e} K (max {np.abs(exact).max():.6f} K; {t_cap:.1f} s, exact "
                  f"{t_ex:.1f} s)")
        del case

    print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed", flush=True)
    return 1 if FAILED else 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)      # Qt and the background threads of the app need no clean-up here
