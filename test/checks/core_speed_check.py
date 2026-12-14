# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the T3 core speed-ups and cancel points (about 6 min, < 0.8 GB).

    python test/checks/core_speed_check.py [--part cancel,a,e,f,g]

Batch T3 (core part ``core_kernel``):

* **cancel** -- ``optigeos_v2.cancel``: ``check()`` outside a scope is a no-op;
  ``scope`` nests, restores the previous one (also on an exception), ``scope(None)`` is
  inert, a scope is per thread.  ``S1_simulation`` (coupled 1D, soil limit on) run inside
  a never-cancelling scope gives the outlet, the inlet, the map grid and ``boundary_dt``
  of a run without a scope bit for bit, and its cancel points are reached in the
  resistances, the march, the lag weights, the segment kernels, the radial table and
  the chunk loops; a map (and the exact boundary reading) inside
  ``scope(lambda: n() > k)`` raises ``Cancelled`` at the (k+1)-th check; coupled 2D
  reaches its build / march / impulse-response points; the multipole resistances and
  ``MultiPopCoupledModel.build`` / ``march`` raise inside a cancelling scope.
* **a** (length correction) -- the 2U multipole resistances of ``S3_multi_systemdesign``'s
  systems with the power series built once equal a copy of the former code bit for bit;
  ``make_bhe_solution`` memo: two ``ModelBuilder`` of equal inputs share the solutions
  (``is``), another soil conductivity gives a new one, the memo keeps at most
  ``SOLUTION_CACHE_SIZE``; the S3 joint optimization: every state of its length
  correction computed again with ``clear_solution_cache()`` and new set-ups and model
  builders before each (every BHE solution anew) equals the state of the run bit for
  bit (plant outlets and inlets, boundary readings, margins); prints the correction
  time.
* **e** (coupled 2D, many BHEs) -- the first 12 of ``S1_simulation``'s boreholes, one
  population each (36 components): ``_depth_tables`` with the block memo equals a copy
  of the former code bit for bit; ``_dlambda_rowcol`` holds exactly the non-zero blocks
  of ``_dlambda_dpos`` (bit for bit) and ``_dLam_dense`` rebuilds its slices;
  ``sensitivities`` vs ``_sensitivities_reference``: dq and pi within 1e-10 of their
  largest entry; ``outlet_and_jacobian_at`` within 1e-12; ``S3_multi_systemdesign``'s
  ``MultiPopEvaluator`` fluid and soil Jacobians within 1e-12; the times of the 25-BHE
  set-up, build and sensitivities.
* **f** (map memory) -- ``S1_simulation`` coupled 1D, coupled 2D and uniform: the map
  (400 radii) and the exact readings (``radii="exact"``) of 100 points (inverse path)
  and 161 points (more than 4000 distances: the log grid) with 7 and 3 points per chunk
  equal one chunk and a copy of the former whole-map routines bit for bit; 200 000 points
  x 25 BHEs (400 radii) and 20 000 points exact: equal, with the peak memory of both.
* **g** (speed-up F) -- ``compute_exp_centroids`` against the per-cell
  ``compute_exp_centroid`` on the cells of a CVT of ``S2_systemdesign``'s area within
  1e-9 m for k = 0, |k| = 1e-8 (first order) and beta = 0.25; a cell with a hole against
  the closed form; ``compute_start_layout_for_config`` of ``S2_systemdesign`` (mode
  "random", seed 42) within 1e-6 m of the stored layout with the same beta; times.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import collections
import ctypes
import os
import sys
import tempfile
import threading
import time
import tracemalloc
from math import comb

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
from optigeos_v2 import advection  # noqa: E402
from optigeos_v2 import cancel  # noqa: E402
from optigeos_v2 import soil_map_axial as SMA  # noqa: E402
from optigeos_v2.axial_imposed.axial_kernel import Z_segment  # noqa: E402
from optigeos_v2.multipop import multipop_setup as MSU  # noqa: E402
from optigeos_v2.multipop.multipop_kernel import MultiPopCoupledModel  # noqa: E402
from optigeos_v2.src import FLS_classes as FC  # noqa: E402
from optigeos_v2.src import bhe_resistances as BR  # noqa: E402
from optigeos_v2.src import voronoi_creator as VC  # noqa: E402
from optigeos_v2.step_kernel import step_kernel_weights  # noqa: E402

STAGE = os.path.join(ROOT, "test", "stage_checks")
S1 = os.path.join(STAGE, "S1_simulation.optigeos")
S2 = os.path.join(STAGE, "S2_systemdesign.optigeos")
S3 = os.path.join(STAGE, "S3_multi_systemdesign.optigeos")
FAILED = []
PARTS = ("cancel", "a", "e", "f", "g")


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def info(text):
    print("      " + text, flush=True)


def peak_ws_mb():
    """The process's peak working set [MB] (Windows), None elsewhere."""
    try:
        import ctypes.wintypes as wt

        class _Counters(ctypes.Structure):
            _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]

        c = _Counters()
        c.cb = ctypes.sizeof(_Counters)
        k32 = ctypes.WinDLL("kernel32")
        k32.GetCurrentProcess.restype = wt.HANDLE
        ps = ctypes.WinDLL("psapi")
        ps.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(_Counters), wt.DWORD]
        ps.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
        return c.PeakWorkingSetSize / 2**20
    except Exception:  # noqa: BLE001  (not Windows: no number)
        return None


def traced(fn, *args, **kwargs):
    """(result, seconds, peak MB of the Python/numpy allocations during the call)."""
    tracemalloc.start()
    tracemalloc.reset_peak()
    t = time.perf_counter()
    try:
        out = fn(*args, **kwargs)
    finally:
        seconds = time.perf_counter() - t
        _cur, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    return out, seconds, peak / 2**20


def same_values(a, b):
    """True when two readings (dicts / lists of numbers, arrays or None) are equal bit for
    bit (NaN equal to NaN)."""
    if isinstance(a, dict) or isinstance(b, dict):
        return (isinstance(a, dict) and isinstance(b, dict) and set(a) == set(b)
                and all(same_values(a[k], b[k]) for k in a))
    if isinstance(a, (list, tuple)) or isinstance(b, (list, tuple)):
        return (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple))
                and len(a) == len(b) and all(same_values(x, y) for x, y in zip(a, b)))
    if a is None or b is None:
        return a is None and b is None
    try:
        return bool(np.array_equal(np.asarray(a, float), np.asarray(b, float), equal_nan=True))
    except (TypeError, ValueError):
        return a == b


def rel_diff(a, b):
    """(max |a - b|, max |a|) over arrays or lists of arrays."""
    if isinstance(a, (list, tuple)):
        pairs = list(zip(a, b))
    else:
        pairs = [(a, b)]
    d = max(float(np.max(np.abs(np.asarray(x) - np.asarray(y)))) for x, y in pairs)
    s = max(float(np.max(np.abs(np.asarray(x)))) for x, _y in pairs)
    return d, s


# ---------------------------------------------------------------------------
# references: copies of the code before T3
# ---------------------------------------------------------------------------
def fluid_temperatures_reference(pos, r_p, r_b, k_s, k_g, R_fp, q, J, it_max=200, tol=1e-13):
    """`bhe_resistances._fluid_temperatures` before T3: the power series of the image
    terms rebuilt (`_poly_pow_trunc`) for every j in every fixed-point iteration."""
    z = np.array([complex(x, y) for (x, y) in pos])
    n = len(z)
    r_p = np.atleast_1d(r_p).astype(float) * np.ones(n)
    R_fp = np.atleast_1d(R_fp).astype(float) * np.ones(n)
    q = np.asarray(q, dtype=float)
    sigma = (k_g - k_s) / (k_g + k_s)
    beta = 2.0 * np.pi * k_g * R_fp
    c = 1.0 / (2.0 * np.pi * k_g)
    T_f = BR._line_source_matrix(pos, r_p, r_b, k_s, k_g, R_fp) @ q
    if J == 0:
        return T_f
    a_img = np.array([[r_b**2 - np.conj(z[nn]) * z[mm] for nn in range(n)]
                      for mm in range(n)], dtype=complex)
    P = np.zeros((n, J), dtype=complex)

    def driving_F():
        F = np.zeros((n, J), dtype=complex)
        for m in range(n):
            gamma = np.zeros(J + 1, dtype=complex)
            for nn in range(n):
                a = a_img[m, nn]
                cz = np.conj(z[nn])
                if nn != m:
                    d = z[m] - z[nn]
                    for k in range(1, J + 1):
                        gamma[k] += q[nn] * c * ((-1)**k) / (k * d**k)
                for k in range(1, J + 1):
                    gamma[k] += q[nn] * sigma * c * (cz**k) / (k * a**k)
                if nn != m:
                    d = z[m] - z[nn]
                    for j in range(1, J + 1):
                        Pnj = P[nn, j - 1]
                        if Pnj == 0.0:
                            continue
                        rp_j = r_p[nn]**j
                        for k in range(1, J + 1):
                            gamma[k] += Pnj * rp_j * ((-1)**k) \
                                * comb(j + k - 1, k) / d**(j + k)
                b = np.zeros(J + 1, dtype=complex)
                b[0] = z[m] / a
                for p in range(1, J + 1):
                    b[p] = z[m] * cz**p / a**(p + 1) + cz**(p - 1) / a**p
                for j in range(1, J + 1):
                    Pnj = P[nn, j - 1]
                    if Pnj == 0.0:
                        continue
                    series = BR._poly_pow_trunc(b, j, J)
                    coeff = sigma * np.conj(Pnj) * r_p[nn]**j
                    for k in range(1, J + 1):
                        gamma[k] += coeff * series[k]
            for k in range(1, J + 1):
                F[m, k - 1] = r_p[m]**k * gamma[k]
        return F

    for _ in range(it_max):
        F = driving_F()
        P_new = np.empty_like(P)
        for m in range(n):
            for k in range(1, J + 1):
                P_new[m, k - 1] = -((1 - k * beta[m]) / (1 + k * beta[m])) \
                    * np.conj(F[m, k - 1])
        denom = np.max(np.abs(P_new))
        err = np.max(np.abs(P_new - P)) / denom if denom > 0 else 0.0
        P = P_new
        if err < tol:
            break
    for m in range(n):
        delta = 0.0 + 0.0j
        for nn in range(n):
            a = a_img[m, nn]
            for j in range(1, J + 1):
                Pnj = P[nn, j - 1]
                if Pnj == 0.0:
                    continue
                if nn != m:
                    delta += Pnj * (r_p[nn] / (z[m] - z[nn]))**j
                delta += sigma * np.conj(Pnj) * (r_p[nn] * z[m] / a)**j
        T_f[m] += delta.real
    return T_f


def depth_tables_reference(model, tau, want_grad=True):
    """`MultiPopCoupledModel._depth_tables` before T3 (every block computed)."""
    from optigeos_v2.depth_integrals import (output_kernel, output_kernel_dL_obs,
                                             output_kernel_dL_src, wall_kernel,
                                             wall_kernel_dL_obs, wall_kernel_dL_src)

    P, n, K = model.P, model.n, tau.size
    Zb = np.zeros((P, P, n, n, K))
    dZb_o = np.zeros((P, P, n, n, K))
    dZb_s = np.zeros((P, P, n, n, K))
    V = np.zeros((P, P, n, K))
    dV_o = np.zeros((P, P, n, K))
    dV_s = np.zeros((P, P, n, K))
    for p in range(P):
        Lp = model.pops[p].L
        e_p = model.edges(p)
        solver = model.pops[p].solver
        Am, Mm = solver._AM_vals(Lp)
        dAm = solver._DA_vals(Lp)
        for q in range(P):
            alpha = model.alpha_pq[p, q]
            Lq = model.pops[q].L
            e_q = model.edges(q)
            A = wall_kernel(e_p, alpha, tau, e_q)
            Zb[p, q] = np.moveaxis(A, 0, -1)
            V[p, q] = output_kernel(e_q, Lp, Am, Mm, alpha, tau).T
            if want_grad:
                dZb_o[p, q] = np.moveaxis(wall_kernel_dL_obs(e_p, Lp, alpha, tau, e_q, A=A),
                                          0, -1)
                dZb_s[p, q] = np.moveaxis(wall_kernel_dL_src(e_p, alpha, tau, e_q, Lq), 0, -1)
                dV_o[p, q] = output_kernel_dL_obs(e_q, Lp, Am, Mm, dAm, alpha, tau).T
                dV_s[p, q] = output_kernel_dL_src(e_q, Lq, Lp, Am, Mm, alpha, tau).T
        V_an = np.asarray(model.pops[p].solver._V_kernel(Lp, tau), float)
        tot = V[p, p].sum(axis=0)
        ok = tot != 0.0
        phi = np.where(ok, V_an / np.where(ok, tot, 1.0), 1.0)
        if want_grad:
            DV_an = np.asarray(model.pops[p].solver._DV_kernel(Lp, tau), float)
            dV_raw = dV_o[p, p] + dV_s[p, p]
            dtot = dV_raw.sum(axis=0)
            dphi = np.where(ok, (DV_an - phi * dtot) / np.where(ok, tot, 1.0), 0.0)
            dV_o[p, p] = dV_raw * phi[None, :] + V[p, p] * dphi[None, :]
            dV_s[p, p] = 0.0
        V[p, p] = V[p, p] * phi[None, :]
    return Zb, dZb_o, dZb_s, V, dV_o, dV_s


def axial_map_reference(self, mesh_xy, L, pos, time_hourly, t_eval_idx=-1, n_rad_bins=50,
                        z_eval=None, radii=None):
    """`AxialSoilMapMixin.calculate_DeltaT_soil_temperature_on_meshgrid` before T3 (all
    point x borehole pairs at once); since batch P1 (U5, NF-EN-01) with the scaled radial
    table of `_radial_soil_response` read with the shift factor (`map_field`)."""
    self._check_geometry(L, pos)
    k = self.axial_kernel
    n, M = k.n_seg, k.times.size
    z = 0.5 * L if z_eval is None else float(z_eval)
    dq, per_borehole = self._axial_increments()
    q_prime_bhe = self.q_base / (L * self.Nb)
    t_star = float(time_hourly[t_eval_idx])
    t_ext = np.concatenate(([0.0], k.times))
    lags = t_star - t_ext[:M]
    diff = mesh_xy[:, np.newaxis, :] - pos[np.newaxis, :, :]
    dist = np.linalg.norm(diff, axis=2)
    r_nodes, inv = FC.map_radii(dist, mesh_xy, pos, n_rad_bins, radii)
    if per_borehole:
        tau, omega = step_kernel_weights(
            time_hourly, SMA._lag_load_weights(q_prime_bhe, time_hourly, lags))
        Zs = np.stack([Z_segment(z, k.edges[s], k.H[s], self.alpha, tau) for s in range(n)])
        zeta = np.zeros((tau.size, dq.shape[1]))
        for s in range(n):
            term = omega @ dq[:, :, s]
            term *= Zs[s][:, None]
            zeta += term
        del omega, term
    else:
        tau, omega_dq = step_kernel_weights(
            time_hourly, SMA._lag_load_weights(q_prime_bhe, time_hourly, lags, dq))
        Zs = np.stack([Z_segment(z, k.edges[s], k.H[s], self.alpha, tau) for s in range(n)])
        zeta = np.sum(Zs * omega_dq.T, axis=0)
        del omega_dq
    scale = L * self.Nb
    lookup = -scale * self._radial_soil_response(r_nodes, tau, zeta).T
    # batch P1 (U5, NF-EN-01): the table is exp(|v| r / 2 alpha) times the former one (the
    # decay inside), so the factor is exp((v.d - |v| r) / 2 alpha) <= 1 at the radius the
    # table reads, max(d, MAP_R_MIN) -- before: exp(v.d / 2 alpha)
    S = advection.shift_factor(diff, np.maximum(dist, FC.MAP_R_MIN), self.advection_vector,
                               self.alpha)
    if inv is not None:
        contrib = (lookup[np.arange(pos.shape[0])[np.newaxis, :], inv]
                   if per_borehole else lookup[inv])
    elif per_borehole:
        contrib = np.empty_like(dist)
        for kk in range(pos.shape[0]):
            contrib[:, kk] = np.interp(dist[:, kk], r_nodes, lookup[kk], right=0.0)
    else:
        contrib = np.interp(dist, r_nodes, lookup, right=0.0)
    return np.sum(contrib * S, axis=1)


def uniform_map_reference(self, mesh_xy, L, pos, time_hourly, t_eval_idx=-1, n_rad_bins=50,
                          radii=None):
    """`BHEFieldSolver.calculate_DeltaT_soil_temperature_on_meshgrid` before T3; since
    batch P1 (U5, NF-EN-01) with the scaled radial table and the shift factor."""
    Nb = self.Nb
    q_prime_bhe = self.q_base / L / Nb
    Nt = len(self.q_base)
    v_vector = self.advection_vector
    alpha = self.alpha
    diff = mesh_xy[:, np.newaxis, :] - pos[np.newaxis, :, :]
    dist_matrix = np.linalg.norm(diff, axis=2)
    r_nodes, inv = FC.map_radii(dist_matrix, mesh_xy, pos, n_rad_bins, radii)
    j_star = int(np.arange(Nt)[t_eval_idx])
    load_w = np.zeros(len(time_hourly))
    load_w[:j_star + 1] = -q_prime_bhe[j_star::-1]
    tau, omega = step_kernel_weights(time_hourly, load_w)
    lookup = self._radial_soil_response(r_nodes, tau, self._mathcal_Z_mid(L, tau) * omega)
    # batch P1 (U5, NF-EN-01): the shift factor of the scaled table (as above)
    S_matrix = advection.shift_factor(diff, np.maximum(dist_matrix, FC.MAP_R_MIN), v_vector,
                                      alpha)
    if inv is not None:
        contrib = lookup[inv]
    else:
        contrib = np.interp(dist_matrix, r_nodes, lookup, right=0.0)
    return np.sum(contrib * S_matrix, axis=1)


# ---------------------------------------------------------------------------
# S1_simulation runs (shared by the parts "cancel" and "f")
# ---------------------------------------------------------------------------
class Probe:
    """A ``should_cancel`` callable: counts its calls, records the function that called
    the cancel point, and answers True from call ``limit + 1`` on (None: never)."""

    def __init__(self, limit=None):
        self.limit = limit
        self.calls = 0
        self.callers = collections.Counter()

    def __call__(self):
        self.calls += 1
        try:
            # frame 0: this call, 1: cancel.check (or the service's own check), 2: its caller
            self.callers[sys._getframe(2).f_code.co_name] += 1
        except ValueError:
            pass
        return self.limit is not None and self.calls > self.limit


def s1_config(model):
    """The simulation config of S1's plant 1 with ``model`` and the soil limit on (the
    map and the boundary sensors are computed)."""
    from gui.core import gui_adapter

    project = run_checks._load_project(S1)
    states = run_checks._plant_states(project, "1")
    states.setdefault("simparams", {})["model"] = model
    states["simparams"]["soil_limit"] = True
    start, years, operate, plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    return cfg


_S1 = {}


def s1_runs():
    """{model: (result, probe, map calls)} of S1 run inside a never-cancelling scope (the
    probe passed as ``should_cancel`` too), plus "coupled1d_plain": a run without a scope.
    The map calls are (solver, mesh, L, positions, time, args, kwargs) of every
    ``calculate_DeltaT_soil_temperature_on_meshgrid`` call of the run."""
    if _S1:
        return _S1
    from backend.services.simulation_service import run_simulation

    t = time.perf_counter()
    cfg = s1_config("coupled1d")
    _S1["coupled1d_plain"] = run_simulation(cfg)
    info(f"S1 coupled 1D without a scope: {time.perf_counter() - t:.1f} s")
    originals = {SMA.AxialSoilMapMixin: SMA.AxialSoilMapMixin.__dict__[
        "calculate_DeltaT_soil_temperature_on_meshgrid"],
        FC.BHEFieldSolver: FC.BHEFieldSolver.__dict__[
            "calculate_DeltaT_soil_temperature_on_meshgrid"]}
    calls = []

    def capturing(orig):
        def wrapped(self, mesh_xy, L, pos, time_hourly, *args, **kwargs):
            calls.append((self, np.asarray(mesh_xy, float), L, np.asarray(pos, float),
                          time_hourly, args, kwargs))
            return orig(self, mesh_xy, L, pos, time_hourly, *args, **kwargs)
        return wrapped

    try:
        for cls, orig in originals.items():
            cls.calculate_DeltaT_soil_temperature_on_meshgrid = capturing(orig)
        for model in ("coupled1d", "coupled2d", "uniform"):
            calls.clear()
            probe = Probe()
            cfg = s1_config(model)
            t = time.perf_counter()
            with cancel.scope(probe):
                res = run_simulation(cfg, should_cancel=probe)
            info(f"S1 {model} inside a never-cancelling scope: {time.perf_counter() - t:.1f} s, "
                 f"{probe.calls} checks")
            _S1[model] = (res, probe, list(calls))
    finally:
        for cls, orig in originals.items():
            cls.calculate_DeltaT_soil_temperature_on_meshgrid = orig
    return _S1


def boundary_call(calls):
    """The exact (boundary) reading among a run's map calls."""
    return next(c for c in calls if c[6].get("radii") == "exact")


def map_call(calls):
    """The map (radii None) among a run's map calls."""
    return next(c for c in calls if c[6].get("radii") is None)


# ---------------------------------------------------------------------------
# cancel
# ---------------------------------------------------------------------------
def part_cancel():
    print("\n=== cancel points ===", flush=True)
    ok = not cancel.active()
    try:
        cancel.check()
    except cancel.Cancelled:
        ok = False
    check(ok, "check() outside a scope is a no-op (active() False)")

    raised = inner_inert = restored = after_exc = False
    with cancel.scope(lambda: True):
        try:
            cancel.check()
        except cancel.Cancelled:
            raised = True
        with cancel.scope(None):
            try:
                cancel.check()
                inner_inert = not cancel.active()
            except cancel.Cancelled:
                inner_inert = False
        try:
            cancel.check()
        except cancel.Cancelled:
            restored = True
        try:
            with cancel.scope(lambda: False):
                raise RuntimeError("inside")
        except RuntimeError:
            after_exc = cancel.active()
    other = {}

    def worker():
        other["active"] = cancel.active()

    with cancel.scope(lambda: True):
        th = threading.Thread(target=worker)
        th.start()
        th.join()
    check(raised and inner_inert and restored and after_exc and other["active"] is False
          and not cancel.active(),
          "scope: raises when should_cancel() is True, scope(None) is inert inside it, the "
          "outer scope comes back after a nested one and after an exception, another thread "
          "sees no scope")

    runs = s1_runs()
    ref = runs["coupled1d_plain"]
    res, probe, calls = runs["coupled1d"]
    same = (np.array_equal(ref.outlet_temperature, res.outlet_temperature)
            and np.array_equal(ref.inlet_temperature, res.inlet_temperature)
            and ref.soil_field is not None and res.soil_field is not None
            and np.array_equal(ref.soil_field.temp_grid, res.soil_field.temp_grid,
                               equal_nan=True)
            and ref.metadata.get("boundary_dt") is not None
            and ref.metadata.get("boundary_dt") == res.metadata.get("boundary_dt"))
    check(same, f"S1 coupled 1D inside a never-cancelling scope: outlet, inlet, map grid and "
                f"boundary_dt ({res.metadata.get('boundary_dt')!r}) equal the run without a "
                f"scope bit for bit")
    need = {"_fluid_temperatures", "step_response", "_lag_load_weights", "_segment_kernels",
            "_radial_soil_response", "map_radii_chunked", "map_field"}
    got = set(probe.callers)
    check(need <= got, f"S1 coupled 1D: cancel points reached in {sorted(need)} "
                       f"(missing: {sorted(need - got)}; {probe.calls} checks: "
                       f"{dict(probe.callers.most_common(9))})")
    _res2, probe2, _c2 = runs["coupled2d"]
    need2 = {"_build", "step_response", "impulse_response", "_radial_soil_response",
             "map_field"}
    got2 = set(probe2.callers)
    check(need2 <= got2, f"S1 coupled 2D: cancel points reached in {sorted(need2)} "
                         f"(missing: {sorted(need2 - got2)}; {probe2.calls} checks)")
    _res3, probe3, _c3 = runs["uniform"]
    need3 = {"_radial_soil_response", "map_radii_chunked", "map_field"}
    check(need3 <= set(probe3.callers),
          f"S1 uniform: cancel points reached in {sorted(need3)} ({probe3.calls} checks)")

    for label, call in (("map", map_call(calls)), ("exact boundary reading",
                                                    boundary_call(calls))):
        solver, mesh, L, pos, th, args, kwargs = call
        method = type(solver).calculate_DeltaT_soil_temperature_on_meshgrid
        count = Probe()
        with cancel.scope(count):
            method(solver, mesh, L, pos, th, *args, **kwargs)
        k = max(1, count.calls // 2)
        stop = Probe(limit=k)
        t = time.perf_counter()
        hit = False
        try:
            with cancel.scope(stop):
                method(solver, mesh, L, pos, th, *args, **kwargs)
        except cancel.Cancelled:
            hit = True
        dt = time.perf_counter() - t
        check(hit and stop.calls == k + 1,
              f"S1 coupled 1D {label} ({len(mesh)} points) inside scope(lambda: n() > {k}): "
              f"Cancelled at check {stop.calls} of {count.calls} ({dt:.2f} s)")

    # the multipole resistances and the multi-population model
    from optigeos_v2.src.bhe_resistances import layout_2U, multipole_resistance_matrix

    hit = False
    try:
        with cancel.scope(lambda: True):
            multipole_resistance_matrix(layout_2U(0.0375), 0.016, 0.076, 2.0, 2.0, 0.08)
    except cancel.Cancelled:
        hit = True
    check(hit, "multipole_resistance_matrix inside a cancelling scope raises Cancelled")
    import fluid_rows_check as frc

    _cfg, setup, _model, lengths, _active, _pos = frc.joint_start(S3)
    mb = setup.builder(lengths)
    hits = []
    for what in ("build", "march"):
        m = mb.build(setup.all_positions(), lengths, march=False)
        try:
            with cancel.scope(lambda: True):
                if what == "build":
                    m.build()
                else:
                    m.march()
            hits.append(False)
        except cancel.Cancelled:
            hits.append(True)
    check(all(hits), f"MultiPopCoupledModel.build / march (S3) inside a cancelling scope raise "
                     f"Cancelled ({hits})")


# ---------------------------------------------------------------------------
# (a) length correction: multipole powers once, solution memo
# ---------------------------------------------------------------------------
def part_a():
    print("\n=== (a) length correction: resistances and solution memo ===", flush=True)
    import fluid_rows_check as frc

    _cfg, setup, _model, lengths, _active, _pos = frc.joint_start(S3)
    captured, made = [], []
    orig_mrm = BR.multipole_resistance_matrix
    orig_make = MSU.make_bhe_solution

    def capture_mrm(*args, **kwargs):
        captured.append((args, kwargs))
        return orig_mrm(*args, **kwargs)

    def capture_make(*args, **kwargs):
        made.append((args, kwargs))
        return orig_make(*args, **kwargs)

    MSU.clear_solution_cache()
    BR.multipole_resistance_matrix = capture_mrm
    MSU.make_bhe_solution = capture_make
    try:
        # the set-up keeps one builder per l_ref: two new ModelBuilder objects
        setup._builders = {}
        t = time.perf_counter()
        mb1 = setup.builder(lengths)
        t_first = time.perf_counter() - t
        setup._builders = {}
        t = time.perf_counter()
        mb2 = setup.builder(lengths)
        t_second = time.perf_counter() - t
    finally:
        BR.multipole_resistance_matrix = orig_mrm
        MSU.make_bhe_solution = orig_make
    info(f"S3 ModelBuilder: {len(made)} BHE solutions, {len(captured)} multipole matrices; "
         f"set-up {t_first:.2f} s, again (memo) {t_second:.3f} s")
    ok, t_new, t_ref = True, 0.0, 0.0
    for args, kwargs in captured:
        t = time.perf_counter()
        R_new = orig_mrm(*args, **kwargs)
        t_new += time.perf_counter() - t
        BR._fluid_temperatures, keep = fluid_temperatures_reference, BR._fluid_temperatures
        try:
            t = time.perf_counter()
            R_ref = orig_mrm(*args, **kwargs)
            t_ref += time.perf_counter() - t
        finally:
            BR._fluid_temperatures = keep
        ok = ok and np.array_equal(R_new, R_ref)
    check(ok and len(captured) > 0,
          f"S3: the {len(captured)} 2U multipole resistance matrices (power series once per "
          f"pipe pair) equal the former code bit for bit ({t_ref:.2f} s -> {t_new:.2f} s)")
    shared = all(a[0] is b[0] and a[1] == b[1] for a, b in zip(mb1._sol, mb2._sol))
    check(mb1 is not mb2 and shared and len(mb1._sol) == len(mb2._sol) > 0,
          f"two ModelBuilder of equal inputs share their {len(mb1._sol)} BHE solutions (is)")
    args, kwargs = made[0]
    params = dict(args[0])
    params["thermal_conductivity_soil"] = 1.1 * float(params["thermal_conductivity_soil"])
    first = MSU.make_bhe_solution(*args, **kwargs)
    other = MSU.make_bhe_solution(params, *args[1:], **kwargs)
    check(MSU.make_bhe_solution(*args, **kwargs) is first and other is not first
          and other[0] is not first[0] and other[1] != first[1],
          f"make_bhe_solution: an equal call returns the same objects, a soil conductivity "
          f"x 1.1 a new solution (RD1 {first[1]:.6f} -> {other[1]:.6f})")
    keep = MSU._new_bhe_solution
    MSU.clear_solution_cache()
    MSU._new_bhe_solution = lambda *a, **k: (object(), float(a[2]))
    try:
        n = MSU.SOLUTION_CACHE_SIZE + 6
        outs = [MSU.make_bhe_solution(args[0], args[1], 10.0 + i, args[3]) for i in range(n)]
        size = len(MSU._SOLUTIONS)
        newest = MSU.make_bhe_solution(args[0], args[1], 10.0 + n - 1, args[3]) is outs[-1]
        oldest = MSU.make_bhe_solution(args[0], args[1], 10.0, args[3]) is not outs[0]
    finally:
        MSU._new_bhe_solution = keep
        MSU.clear_solution_cache()
    check(size == MSU.SOLUTION_CACHE_SIZE and newest and oldest,
          f"the memo keeps the {MSU.SOLUTION_CACHE_SIZE} most recent solutions ({n} made: "
          f"{size} kept, the newest a hit, the oldest dropped)")

    # the joint length correction of S3: every state again without the memo
    from backend.services import multi_system_service as mss

    orig_state = mss._joint_state
    orig_correct = mss._correct_joint_lengths
    seen, cap = [], {}

    def recording(ctx, lengths_):
        key = tuple(round(float(v), 6) for v in lengths_)
        new = cap.get("in_correction") and key not in ctx.states
        state = orig_state(ctx, lengths_)
        if new:
            seen.append(state)
        return state

    def timed(ctx, lengths_):
        cap["in_correction"] = True
        t0 = time.perf_counter()
        try:
            return orig_correct(ctx, lengths_)
        finally:
            cap["seconds"] = time.perf_counter() - t0
            cap["in_correction"] = False
            cap["ctx"] = ctx

    MSU.clear_solution_cache()
    mss._joint_state, mss._correct_joint_lengths = recording, timed
    try:
        t = time.perf_counter()
        numbers = run_checks._multi(run_checks._run_plants(run_checks._load_project(S3)))
        t_run = time.perf_counter() - t
    finally:
        mss._joint_state, mss._correct_joint_lengths = orig_state, orig_correct
    info(f"S3 joint optimization: {t_run:.1f} s, length correction {cap.get('seconds', 0):.2f} s "
         f"for {len(seen)} new states; lengths "
         f"{[numbers.get(k) for k in sorted(numbers) if k.endswith('length_m')]}")
    ctx = cap.get("ctx")
    ok, worst = ctx is not None and len(seen) > 0, ""
    fresh = []
    keep_new = MSU._new_bhe_solution

    def counted(*args_, **kwargs_):
        fresh.append(args_[1])
        return keep_new(*args_, **kwargs_)

    if ok:
        ctx.report = False
        t = time.perf_counter()
        MSU._new_bhe_solution = counted
        try:
            for state in seen:
                # no memo, and no set-up or builder of the run: every BHE solution anew
                MSU.clear_solution_cache()
                ctx.setup._at = {}
                ctx.setup._builders = {}
                ctx.states = {}
                ctx.flow_cache = {}
                diff = state_difference(state, orig_state(ctx, state.lengths))
                if diff:
                    ok, worst = False, diff
        finally:
            MSU._new_bhe_solution = keep_new
        info(f"the {len(seen)} states again, the memo, set-ups and builders cleared before "
             f"each: {time.perf_counter() - t:.1f} s, {len(fresh)} BHE solutions computed")
        ok = ok and len(fresh) >= 2 * len(seen)
    check(ok, f"S3 length correction: the {len(seen)} states computed again with "
              f"clear_solution_cache() (and new set-ups and builders) before each equal the "
              f"run's bit for bit (outlets, inlets, boundary readings, margins)"
              f"{'; differs: ' + worst if worst else ''}")


def state_difference(state, again):
    """What differs between two joint states ("" when they are equal bit for bit)."""
    for X, (a, b) in enumerate(zip(state.plants, again.plants)):
        if not (np.array_equal(a.outlet_temperature, b.outlet_temperature, equal_nan=True)
                and np.array_equal(a.inlet_temperature, b.inlet_temperature, equal_nan=True)):
            return f"plant {X} at {state.lengths}"
    if not (len(state.plants) == len(again.plants)
            and same_values(state.boundary, again.boundary)
            and same_values(state.check, again.check)
            and same_values(state.own, again.own)
            and same_values(state.joint, again.joint)):
        return f"readings at {state.lengths}"
    return ""


# ---------------------------------------------------------------------------
# (e) coupled 2D with many boreholes
# ---------------------------------------------------------------------------
def coupled2d_start(nb):
    """(run, spec, build_fn, x0, time axis) of S1's first ``nb`` boreholes in coupled 2D,
    one population per borehole (``optimization_service._Run._multipop``)."""
    from backend.adapters import params_builder
    from backend.services import optimization_service as osv
    from gui.core import gui_adapter

    project = run_checks._load_project(S1)
    states = run_checks._plant_states(project, "1")
    states.setdefault("optimization", {})["goal"] = "Länge (nur Tiefe)"   # the table positions
    _start, _years, operate, _plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    flat = params_builder.flatten_parameters(cfg.parameters)
    demand = cfg.build_full_demand()
    th = cfg.build_time_seconds(len(demand))
    run = osv._Run(cfg, flat, osv._constraints(flat), demand, th, "coupled2d", "fixed", None)
    positions = np.asarray(cfg.fixed_positions, float).reshape(-1, 2)[:nb]
    l_start = run._l_start()
    spec, build_fn, _positions_of, _fixed = run._multipop(positions, list(range(len(positions))),
                                                           None, l_start)
    return run, spec, build_fn, np.hstack([[l_start], positions.ravel()]), th


def part_e():
    print("\n=== (e) coupled 2D with many boreholes ===", flush=True)
    import fluid_rows_check as frc
    from optigeos_v2.multipop.multipop_optimization import MultiPopEvaluator, critical_indices

    _run, spec, build_fn, x0, th = coupled2d_start(12)
    model = build_fn(x0)
    comps = spec.components()
    ts = np.maximum(model.tau, 1e-6)
    t = time.perf_counter()
    new = model._depth_tables(ts, True)
    t_new = time.perf_counter() - t
    t = time.perf_counter()
    ref = depth_tables_reference(model, ts, True)
    t_ref = time.perf_counter() - t
    check(all(np.array_equal(a, b) for a, b in zip(new, ref)),
          f"12 BHEs ({model.P} populations): _depth_tables with the block memo equals the "
          f"former code bit for bit (Zb, dZb_o, dZb_s, V, dV_o, dV_s; {t_ref:.2f} s -> "
          f"{t_new:.2f} s)")

    dense = model._dlambda_dpos(ts)
    row, col = model._dlambda_rowcol(ts)
    po = model._pop_index()
    ok = True
    for i in range(model.nb):
        j = int(po[i])
        ok = ok and np.array_equal(row[i], dense[j, :, i]) and not np.any(col[i][j])
        for p in range(model.P):
            if p != j:
                ok = ok and np.array_equal(col[i][p], dense[p, j, i])
        rest = np.ones((model.P, model.P), bool)
        rest[j, :] = False
        rest[:, j] = False
        ok = ok and not np.any(dense[:, :, i][rest])
    dense[..., model.tau <= 0.0] = 0.0
    model._ensure_dlam_rowcol([("pos", 0, 0)])
    ok_dense = all(np.array_equal(model._dLam_dense(i, c), dense[:, :, i, c])
                   for i in range(model.nb) for c in (0, 1))
    check(ok and ok_dense,
          f"_dlambda_rowcol holds the row and column blocks of _dlambda_dpos bit for bit (every "
          f"other block of the dense table is zero; {dense.nbytes / 2**20:.1f} MB -> "
          f"{(row.nbytes + col.nbytes) / 2**20:.1f} MB), _dLam_dense rebuilds every slice")

    t = time.perf_counter()
    s_new = model.sensitivities(comps)
    t_new = time.perf_counter() - t
    t = time.perf_counter()
    s_ref = model._sensitivities_reference(comps)
    t_ref = time.perf_counter() - t
    d_dq, m_dq = rel_diff(s_new["dq"], s_ref["dq"])
    d_pi, m_pi = rel_diff(s_new["pi"], s_ref["pi"])
    check(d_dq <= 1e-10 * m_dq and d_pi <= 1e-10 * m_pi,
          f"sensitivities vs _sensitivities_reference ({len(comps)} components): dq "
          f"{d_dq:.1e} of {m_dq:.1e}, pi {d_pi:.1e} of {m_pi:.1e} ({t_ref:.2f} s -> {t_new:.2f} s)")

    T0 = np.asarray(model.outlet(th))
    rows = critical_indices(T0, systems=[0])
    rows[0] += [i for i in (0, 729, 730, th.size - 1) if i not in rows[0]]
    bases = {}
    T_new, J_new = model.outlet_and_jacobian_at(th, comps, rows, bases=bases)
    model.sensitivities = model._sensitivities_reference      # this instance only
    try:
        T_ref, J_ref = model.outlet_and_jacobian_at(th, comps, rows, bases=bases)
    finally:
        del model.sensitivities
    dJ, sJ = rel_diff(J_new, J_ref)
    check(np.array_equal(T_new, T_ref) and dJ <= 1e-12 * sJ,
          f"outlet_and_jacobian_at ({sum(len(r) for r in rows)} rows): T equal, J within "
          f"{dJ:.1e} of {sJ:.1e} ({dJ / sJ:.1e})")

    # S3: the joint evaluator's fluid and soil Jacobians
    from backend.services import multi_system_service as mss

    cfg, setup, model3, lengths, active, _positions = frc.joint_start(S3)
    th3 = setup.time_sec
    comps3 = frc.joint_components(setup, active)
    mb = setup.builder(lengths)
    pos0 = setup.all_positions()
    members = np.concatenate([setup.members[X] for X in active])
    nA = len(active)

    def build3(x):
        L = list(lengths)
        for a, X in enumerate(active):
            L[X] = float(x[a])
        pos = pos0.copy()
        pos[members] = np.asarray(x[nA:], float).reshape(-1, 2)
        return mb.build(pos, L)

    x3 = np.concatenate([[lengths[X] for X in active], pos0[members].ravel()])
    xy = np.vstack([mss._plant_sensors(setup.systems[X], cfg.boundary_sensor_spacing)
                    for X in active])
    crit = frc.rows_of(model3, th3, setup.windows)

    def jacobians():
        ev = MultiPopEvaluator(build3, comps3, th3, crit, eval_xy=xy, z_soil=50.0,
                               verbose=False, fluid_bases={})
        t0 = time.perf_counter()
        out = (ev.fluid_jac(x3), ev.soil_jac(x3))
        return out, time.perf_counter() - t0

    (fJ_new, sJ_new), t_new = jacobians()
    keep = MultiPopCoupledModel.sensitivities
    MultiPopCoupledModel.sensitivities = MultiPopCoupledModel._sensitivities_reference
    try:
        (fJ_ref, sJ_ref), t_ref = jacobians()
    finally:
        MultiPopCoupledModel.sensitivities = keep
    df, mf = rel_diff(fJ_new, fJ_ref)
    ds, ms = rel_diff(sJ_new, sJ_ref)
    check(df <= 1e-12 * mf and ds <= 1e-12 * ms,
          f"S3 MultiPopEvaluator ({len(comps3)} components): fluid J within {df:.1e} of "
          f"{mf:.1e}, soil J within {ds:.1e} of {ms:.1e} (evaluation {t_ref:.2f} s -> "
          f"{t_new:.2f} s)")

    # 25 boreholes: the times of the new code (the former: set-up 42 s, build 13 s,
    # sensitivities 32 s, measured in the design)
    del model, model3, mb
    MSU.clear_solution_cache()
    t = time.perf_counter()
    _run, spec25, build25, x25, _th = coupled2d_start(25)
    t_setup = time.perf_counter() - t
    t = time.perf_counter()
    m25 = build25(x25)
    t_build = time.perf_counter() - t
    t = time.perf_counter()
    m25.sensitivities(spec25.components())
    t_sens = time.perf_counter() - t
    info(f"coupled 2D, 25 BHEs ({len(spec25.components())} components): set-up (with the "
         f"configuration) {t_setup:.2f} s, build {t_build:.2f} s, sensitivities {t_sens:.2f} s; "
         f"peak working set so far {peak_ws_mb() or float('nan'):.0f} MB")


# ---------------------------------------------------------------------------
# (f) the maps in chunks of points
# ---------------------------------------------------------------------------
def part_f():
    print("\n=== (f) ground temperature maps in chunks of points ===", flush=True)
    runs = s1_runs()
    rng = np.random.default_rng(3)
    keep = FC.MAP_PAIR_BYTES
    try:
        for model in ("coupled1d", "coupled2d", "uniform"):
            _res, _probe, calls = runs[model]
            solver, _mesh, L, pos, th, _args, kwargs = boundary_call(calls)
            extra = {k: v for k, v in kwargs.items() if k == "z_eval"}
            method = type(solver).calculate_DeltaT_soil_temperature_on_meshgrid
            reference = (axial_map_reference if isinstance(solver, SMA.AxialSoilMapMixin)
                         else uniform_map_reference)
            nb = len(pos)
            cases = []
            for npts in (100, 161):
                mesh = rng.uniform(-120, 120, (npts, 2))
                mesh[:3] = pos[:3] + 0.01          # distances below MAP_R_MIN
                n_dist = np.unique(np.round(np.linalg.norm(mesh[:, None] - pos[None], axis=2),
                                            9)).size
                cases.append((f"{npts} points exact ({n_dist} distances)", mesh,
                              dict(t_eval_idx=-1, radii="exact", **extra)))
            grid = rng.uniform(-150, 150, (3000, 2))
            cases.append(("3000 points, 400 radii", grid,
                          dict(t_eval_idx=-1, n_rad_bins=400, **extra)))
            for label, mesh, kw in cases:
                FC.MAP_PAIR_BYTES = keep
                one = np.asarray(method(solver, mesh, L, pos, th, **kw))
                old = np.asarray(reference(solver, mesh, L, pos, th, **kw))
                same = np.array_equal(one, old)
                for per_chunk in (7, 3):
                    FC.MAP_PAIR_BYTES = 8 * nb * per_chunk
                    n_chunks = len(FC.map_point_chunks(len(mesh), nb))
                    part = np.asarray(method(solver, mesh, L, pos, th, **kw))
                    same = same and np.array_equal(part, one) and n_chunks > 1
                FC.MAP_PAIR_BYTES = keep
                check(same, f"S1 {model}, {label}: 7 and 3 points per chunk equal one chunk "
                            f"and the former whole-map routine bit for bit")
    finally:
        FC.MAP_PAIR_BYTES = keep

    # a large map on the coupled-1D solver (25 boreholes): memory of both forms
    _res, _probe, calls = runs["coupled1d"]
    solver, _mesh, L, pos, th, _args, kwargs = boundary_call(calls)
    method = type(solver).calculate_DeltaT_soil_temperature_on_meshgrid
    for npts, kw in ((200_000, dict(t_eval_idx=-1, n_rad_bins=400)),
                     (20_000, dict(t_eval_idx=-1, radii="exact"))):
        mesh = rng.uniform(-150, 150, (npts, 2))
        new, t_new, p_new = traced(method, solver, mesh, L, pos, th, **kw)
        old, t_old, p_old = traced(axial_map_reference, solver, mesh, L, pos, th, **kw)
        check(np.array_equal(np.asarray(new), np.asarray(old)),
              f"{npts} points x {len(pos)} BHEs ({'exact' if kw.get('radii') else '400 radii'}): "
              f"equal to the former routine bit for bit; peak {p_old:.0f} -> {p_new:.0f} MB, "
              f"{t_old:.1f} -> {t_new:.1f} s")


# ---------------------------------------------------------------------------
# (g) speed-up F: the centroids of a Lloyd pass at once
# ---------------------------------------------------------------------------
def rect_moments(x0, x1, y0, y1, k):
    """(int e^{k.x}, int x e^{k.x}, int y e^{k.x}) over a rectangle, in closed form."""
    def one(a, b, kk):
        e0 = (np.exp(kk * b) - np.exp(kk * a)) / kk
        e1 = (np.exp(kk * b) * (b / kk - 1 / kk**2) - np.exp(kk * a) * (a / kk - 1 / kk**2))
        return e0, e1

    ix0, ix1 = one(x0, x1, k[0])
    iy0, iy1 = one(y0, y1, k[1])
    return ix0 * iy0, ix1 * iy0, ix0 * iy1


def part_g():
    print("\n=== (g) speed-up F: the centroids of a Lloyd pass at once ===", flush=True)
    from shapely.geometry import Polygon

    import store_start_layouts as ssl
    from gui.core import gui_adapter as ga

    project = run_checks._load_project(S2)
    states = run_checks._plant_states(project, "1")
    boundary, _to_metric, _georef = ga._sensor_frame(states["config"])
    rng = np.random.default_rng(7)
    points = VC._sample_points_in_polygon(boundary, 400, rng)
    cells, idx = VC._voronoi_cells(points, boundary)
    polys = cells[idx]
    unit = np.array([np.cos(0.6), np.sin(0.6)])
    for label, k in (("k = 0", np.zeros(2)), ("|k| = 1e-8 (first order)", 1e-8 * unit),
                     ("beta = 0.25", -0.25 * unit)):
        t = time.perf_counter()
        one = np.array([VC.compute_exp_centroid(c, k) for c in polys])
        t_one = time.perf_counter() - t
        t = time.perf_counter()
        all_ = VC.compute_exp_centroids(polys, k)
        t_all = time.perf_counter() - t
        d = float(np.max(np.abs(all_ - one)))
        check(all_.shape == one.shape and d <= 1e-9,
              f"S2_systemdesign area, {len(polys)} CVT cells, {label}: compute_exp_centroids "
              f"within {d:.1e} m of the per-cell function ({t_one * 1e3:.0f} -> "
              f"{t_all * 1e3:.0f} ms)")

    # a cell with a hole (the hole's ring has one vertex more: the per-cell function cannot
    # take rings of different lengths); the closed form of the rectangles
    outer = [(0, 0), (10, 0), (10, 8), (0, 8)]
    hole = [(2, 3), (5, 3), (5, 4.5), (5, 6), (2, 6)]
    cell = VC._oriented(Polygon(outer, [hole]))
    k = np.array([0.3, -0.2])
    o = rect_moments(0.0, 10.0, 0.0, 8.0, k)
    h = rect_moments(2.0, 5.0, 3.0, 6.0, k)
    exact = np.array([(o[1] - h[1]) / (o[0] - h[0]), (o[2] - h[2]) / (o[0] - h[0])])
    got = VC.compute_exp_centroids(np.array([cell], dtype=object), k)[0]
    try:
        VC.compute_exp_centroid(cell, k)
        per_cell = "works"
    except ValueError:
        per_cell = "fails"
    d = float(np.max(np.abs(got - exact)))
    check(d <= 1e-9, f"a cell with a hole: compute_exp_centroids within {d:.1e} m of the "
                     f"closed form (the per-cell function {per_cell} there)")

    # the configuration's button (mode "random", seed 42) against the stored layout
    t = time.perf_counter()
    results = ssl.layouts_of(S2)
    t_button = time.perf_counter() - t
    plants = {str(p["index"]): p for p in run_checks._run_plants(run_checks._load_project(S2))}
    for key, res in results.items():
        st = plants[key]["states"]
        saved = (st.get("config") or {}).get("start_layout") or {}
        new = res["start_layout"]
        same_n = bool(saved) and len(saved["points"]) == len(new["points"])
        dx = (float(np.abs(ssl._metric(st, saved["points"]) - ssl._metric(st, new["points"])).max())
              if same_n else float("inf"))
        check(same_n and dx <= 1e-6 and saved.get("beta") == new.get("beta"),
              f"S2_systemdesign plant {key}: the start layout of the button (random, seed 42) "
              f"within {dx:.1e} m of the stored one, beta {new.get('beta')} == "
              f"{saved.get('beta')} ({t_button:.1f} s with the configuration; the former "
              f"code: 21-26 s)")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--part", default=",".join(PARTS),
                        help=f"comma-separated parts ({', '.join(PARTS)}; default all)")
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}")
        sys.stdout.flush()
        os._exit(2)
    run_checks._setup()
    t0 = time.perf_counter()
    for name in PARTS:
        if name in parts:
            t = time.perf_counter()
            {"cancel": part_cancel, "a": part_a, "e": part_e, "f": part_f, "g": part_g}[name]()
            info(f"part {name}: {time.perf_counter() - t:.0f} s")
    print(f"\n{time.perf_counter() - t0:.0f} s, peak working set "
          f"{peak_ws_mb() or float('nan'):.0f} MB")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
