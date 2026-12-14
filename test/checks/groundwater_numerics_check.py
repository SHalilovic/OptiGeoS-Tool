# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the overflow-free groundwater advection (batch P1, U1 and U5; about 4 min).

    python -B test/checks/groundwater_numerics_check.py [part ...]

The moving line source multiplied D(t) = exp(-|v|^2 t / 4 alpha), 2cosh(v.d / 2 alpha) or
exp(v.d / 2 alpha) and R(r, t) = exp(-r^2 / 4 alpha t) / t separately; the direction factor
overflowed for |v.d| / 2 alpha > 709.78 and inf * 0 gave NaN (PE-09: system design
"re-derived GA table does not match the kernel's"; PE-03: "the model gives non-finite T /
soil_u"; V-26: NaN results). ``optigeos_v2.advection`` evaluates the same products in one
exponential each. Parts (default: all, in this order; names or comma-separated names):

* ``formula``: every function of ``optigeos_v2.advection`` against the former product form
  (written out below): the pair aggregate (``decayed_pair_sum``), the self term
  (``decayed_self``), the position derivative (``pair_gradient``, the former 2sinh / 2cosh
  ``_dRn_table`` times D), the sensor term (``shift_factor`` x ``scaled_radial``; pointwise
  ``one_sided`` and ``shift_factor`` x ``decayed_radial``); layouts 2 BHEs 8 m apart, a
  5 x 5 grid of 8 m, two such grids 150 m apart, the PE-09 parcel (52 BHEs); v from 0 to
  1e-2 m/s in two directions. Where the former form is finite: within 1e-12 of its largest
  value; where it overflows (inf / NaN): the new form is finite.
* ``s1``: ``S1_simulation`` (25 BHEs), fluid series of 2 years, no soil map: min / max at
  v = 0, 1e-7, 1e-6, 1e-5 m/s equal the values before batch P1 (printed with 4 decimals,
  so within 5e-5 K), and the whole series is within 1e-10 K of the same run with the
  former product form put back into the field kernel (``_C_split_decayed`` replaced, in
  memory); at 1e-4 and 1e-3 (NaN before) finite, and from 0 to 1e-3 the outlet range
  narrows monotonically toward the undisturbed ground temperature.
* ``length``: ``S2_length`` with 2 BHEs, 10 years, flow along the pair at v = 1e-3 m/s:
  8 m apart (PE-03, the partner's spacing) and 30 m apart (its first two BHEs, the
  prototype's case: 127 m): the length search converges between L_min and L_max with the
  soil limit on and off (before: "the model gives non-finite T / soil_u").
* ``soil``: ``S2_systemdesign``'s start design (16 BHEs, boundary sensors) at v = 0, 1e-7,
  1e-6, 1e-5 (and 1e-5 at 30 degrees): the field kernel's tables (scale_self, scale_inter,
  CD * dRn) within 1e-12 of the former form, and the soil limit's values (and Jacobian) of
  ``CoupledSoilConstraint`` -- separable "fraction" and "argmax", dense "fraction" --
  within 1e-10 K (1e-10 of the largest Jacobian entry) of the same constraint with the
  former formula (exp(v.d / 2 alpha), R D, cut-off on r alone; a subclass below).
* ``pe09``: the PE-09 case (52 BHEs on a tilted parcel of about 44 x 95 m, pilot BHE-1,
  d_min 6 m, 50 years, L 50-150 m, demand x 0.2) at v = 1e-4 m/s: the first two design
  evaluations of the system design (``CoupledDesignEvaluator``: ``CoupledJacobian``, fluid
  rows, soil rows) run without an exception, with a finite GA table and finite values.
  The optimization itself is stopped there.
* ``direction``: ``load_parameters`` with the direction [0, 0] (or a non-finite one) and
  v = 1e-6 m/s raises ValueError (PE-07: groundwater was silently off); v = 0 keeps the
  zero vector.
* ``multi`` (U5): joint runs (``multipop_kernel``, ``multipop_soil``). ``S3_multi_simulation``
  at v = 6e-6 m/s: the outlet min / max / mean, 8 samples per plant and the boundary readings
  equal the values before U5 within 1e-6 K, and the whole series and the readings are within
  1e-10 K of the same run with the former product forms put back (in memory); PE-02:
  ``S3_multi_length`` at v = 3e-5 m/s ("array must not contain infs or NaNs" before): the
  joint length search runs and every series and reading is finite (NaN only outside a
  plant's operating years).
* ``map`` (U5, NF-EN-01): ``S1_simulation`` (2 years, coupled 1-D), 72 points on rings at
  40 / 70 / 100 m around the field at v = 1e-7, 1e-6, 3e-6 m/s: the 400-radii map
  (interpolated scaled radial table x shift factor) within 0.01 K of the exact sum (the
  former map: 0.57 K off at 3e-6); and a simulation with the soil map and the boundary
  reading at 3e-5 m/s runs (NaN map / E-NUM before).
* ``fls`` (U5): ``FLS_classes.BHEFieldSolver`` (the uniform model) of S1 at 1e-7 m/s: the
  fluid series (``_Psi_inter``), ``_DPsi_inter``, ``calculate_DeltaT_soil_temperature`` with
  its Jacobian and the exact map readings within 1e-10 of the former formula's largest value
  (the former product forms put back in memory); at 3e-5 m/s finite where the former soil
  values overflow; the coupled 2-D kernel (9 BHEs of S1, 1 year) at 1e-7 and 1e-5 m/s within
  1e-10 K of the former form.

Runs isolated: its own temporary OPTIGEOS_DATA_DIR, OPTIGEOS_LOG_DIR and NUMBA_CACHE_DIR.
Exit code 1 on a failed check, 2 on an unknown part.
"""

from __future__ import annotations

import math
import os
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain °, ≤, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# own temporary folders: the check never reads or changes the user's settings, logs
# or numba cache
TMP = tempfile.mkdtemp(prefix="optigeos_gw_check_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ[_key] = os.path.join(TMP, _sub)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)

STAGE = os.path.join(ROOT, "test", "stage_checks")
FAILED = []
TIMES = {}

# ---------------------------------------------------------------- tolerances
TOL_FORMULA = 1e-12     # formula: of the largest value of the former form
TOL_TABLES = 1e-12      # soil: field-kernel tables, of the largest value
TOL_SOIL_K = 1e-10      # soil: soil-limit values [K] (Jacobian: of its largest entry)
TOL_S1_K = 5e-5 + 1e-9  # s1: the reference values are printed with 4 decimals
TOL_S1_FORMER_K = 1e-10  # s1: the series against the former product form [K]

# s1: min / max of the 2-year fluid series of S1_simulation before batch P1 (current code
# of main cab0cf4, analysis e2e_sim.out)
S1_REFERENCE = {0.0: (9.5696, 20.6645), 1e-7: (9.5699, 20.6459),
                1e-6: (9.5991, 20.1551), 1e-5: (10.2487, 17.7215)}
S1_STRONG = (1e-4, 1e-3)

# formula: the PE-09 parcel's 52 start positions [m] (system design at v = 0, rounded to mm)
PE09_POS = np.array([
    (-0.348, -0.707), (26.431, -6.254), (-10.310, 44.941), (-7.886, -20.972),
    (6.270, -39.605), (32.787, -15.317), (21.038, -29.506), (-35.309, 19.188),
    (-15.896, -7.619), (1.940, -33.231), (-20.823, 15.447), (-12.195, 34.190),
    (22.727, -14.507), (-11.194, -13.938), (17.440, -40.055), (-1.224, 17.775),
    (10.248, 2.447), (2.516, 27.514), (4.011, 9.283), (16.637, -22.227),
    (32.052, -30.233), (-16.149, 23.759), (-3.497, 36.268), (16.824, -5.904),
    (25.121, -35.908), (20.144, 2.590), (-29.734, 32.384), (-4.329, -8.404),
    (-10.634, 16.255), (-1.485, -17.441), (-2.486, -27.025), (-15.275, 7.579),
    (-19.981, 39.335), (-6.834, 26.055), (8.353, 19.043), (13.239, -14.335),
    (10.699, -45.894), (-10.006, -0.479), (7.111, -23.317), (-5.239, 8.120),
    (-38.150, 26.510), (-27.254, 23.193), (6.855, -5.601), (-25.642, 5.825),
    (4.850, -13.344), (27.580, -22.583), (39.076, -24.517), (11.956, -31.433),
    (-30.344, 12.623), (14.132, 11.010), (-21.352, 30.892), (-20.885, -0.988),
])


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def timed(key, fn, *args, **kwargs):
    t0 = time.perf_counter()
    out = fn(*args, **kwargs)
    TIMES[key] = time.perf_counter() - t0
    return out


def rel_diff(new, old):
    """(max |new - old| / max |old| where both are finite, number of non-finite entries of
    old); (nan, n) when nothing is finite."""
    new, old = np.asarray(new, float), np.asarray(old, float)
    ok = np.isfinite(new) & np.isfinite(old)
    bad = int(np.sum(~np.isfinite(old)))
    if not ok.any():
        return float("nan"), bad
    scale = float(np.max(np.abs(old[ok])))
    d = float(np.max(np.abs(new[ok] - old[ok])))
    return (d / scale if scale > 0.0 else d), bad


# ================================================================ the former formulas
# Copies of the code before batch P1 (main cab0cf4): axial_kernel._C_split,
# coupled_gradient._dRn_table, coupled_soil._prep / _base / _first_lag, with the
# solver's _radial_kernel R = (1/t) exp(-r^2 / 4 alpha t) and _decay_kernel D.
def old_R(r, t, alpha):
    return (1.0 / t) * np.exp(-r ** 2 / (4 * alpha * t))


def old_D(t, v, alpha):
    v = np.asarray(v, float)
    return np.exp(-np.dot(v, v) * t / (4.0 * alpha))


def old_self(rb, v, alpha, t):
    """R(r_b, t) D(t)."""
    return old_R(rb, t, alpha) * old_D(t, v, alpha)


def old_pair_sum(pos, v, alpha, t):
    """D(t) R_nb(t), R_nb = (1/Nb) sum_{i>j} 2cosh(v.d / 2 alpha) R(d, t)."""
    pos, v = np.asarray(pos, float), np.asarray(v, float)
    nb = len(pos)
    R_nb = np.zeros_like(t)
    if nb > 1:
        dx = pos[:, 0, None] - pos[None, :, 0]
        dy = pos[:, 1, None] - pos[None, :, 1]
        S = 2.0 * np.cosh((dx * v[0] + dy * v[1]) / (2.0 * alpha))
        d = np.sqrt(dx ** 2 + dy ** 2)
        mask = np.tril(np.ones((nb, nb), bool), k=-1)
        R = old_R(d[None, :, :], t[:, None, None], alpha)
        R_nb = (1.0 / nb) * np.sum(R * (S * mask)[None, :, :], axis=(1, 2))
    return old_D(t, v, alpha) * R_nb


def old_dRn(pos, v, alpha, t):
    """D(t) dR_nb/dp (K, Nb, 2), the former _dRn_table (2sinh / 2cosh) times D."""
    pos, v = np.asarray(pos, float), np.asarray(v, float)
    nb = len(pos)
    dRn = np.zeros((t.size, nb, 2))
    if nb > 1:
        diff = pos[:, None, :] - pos[None, :, :]
        dist2 = np.sum(diff ** 2, axis=2)
        dot = diff @ v
        ch = 2.0 * np.cosh(dot / (2.0 * alpha))
        sh = 2.0 * np.sinh(dot / (2.0 * alpha))
        np.fill_diagonal(dist2, np.inf)
        R = (1.0 / t[:, None, None]) * np.exp(-dist2[None] / (4 * alpha * t[:, None, None]))
        adv = np.einsum('tij,c->tic', sh[None] * R, v) / (2.0 * alpha)
        dif = -np.einsum('tij,ijc->tic', ch[None] * R / t[:, None, None], diff) / (2.0 * alpha)
        dRn = (adv + dif) / nb
    return old_D(t, v, alpha)[:, None, None] * dRn


def old_sensor(xs, pos, v, alpha, t, w):
    """sum_k exp(v.(x - p_k) / 2 alpha) sum_l w_l R(r, t_l) D(t_l), per point of xs."""
    diff = xs[:, None, :] - pos[None, :, :]
    r = np.linalg.norm(diff, axis=2)
    table = (old_R(r[..., None], t, alpha) * old_D(t, v, alpha)) @ w
    return np.sum(np.exp((diff @ np.asarray(v, float)) / (2 * alpha)) * table, axis=1)


# ================================================================ part: formula
def part_formula():
    from optigeos_v2 import advection as adv

    with np.errstate(all="ignore"):
        _formula(adv)


def _formula(adv):
    alpha, rb = 9.3e-7, 0.076
    t_max = 50 * 8760 * 3600.0
    tau = np.unique(np.concatenate(([0.0], np.logspace(-1, np.log10(t_max), 600))))
    t = np.maximum(tau, 1e-6)
    w = np.diff(tau, prepend=0.0)                # simple quadrature weights
    grid = np.array([[i * 8.0, j * 8.0] for i in range(5) for j in range(5)])
    layouts = {"2 BHEs 8 m": np.array([[0.0, 0.0], [8.0, 0.0]]),
               "5x5 grid 8 m": grid,
               "two 5x5 grids 150 m apart": np.vstack([grid, grid + [150.0, 40.0]]),
               "PE-09 parcel (52 BHEs)": PE09_POS}
    xs = np.array([[x, y] for x in (-60.0, -20.0, 16.0, 50.0, 120.0, 300.0)
                   for y in (-30.0, 16.0, 70.0)])
    speeds = (0.0, 1e-8, 1e-7, 1e-6, 6e-6, 1e-5, 2e-5, 1e-4, 1e-3, 1e-2)
    dirs = {"x": np.array([1.0, 0.0]), "diagonal": np.array([math.cos(0.6), math.sin(0.6)])}
    worst = {}        # quantity -> (largest rel. difference, where)
    overflow = {}     # quantity -> number of cases where the former form is not finite
    bad_new = []      # cases where the new form is not finite
    shift_max = 0.0

    def record(name, new, old, case):
        r, nbad = rel_diff(new, old)
        if not np.all(np.isfinite(new)):
            bad_new.append(f"{name} {case}")
        if nbad:
            overflow[name] = overflow.get(name, 0) + 1
        if np.isfinite(r) and r > worst.get(name, (-1.0, ""))[0]:
            worst[name] = (r, case)

    for lname, pos in layouts.items():
        dmax = float(np.max(np.linalg.norm(pos[:, None] - pos[None], axis=2)))
        for dname, e in dirs.items():
            for vm in speeds:
                v = vm * e
                case = f"{lname}, {dname}, v = {vm:.0e} (|v| dmax / 2 alpha = {vm * dmax / 2 / alpha:.3g})"
                record("pair aggregate", adv.decayed_pair_sum(pos, v, alpha, t),
                       old_pair_sum(pos, v, alpha, t), case)
                record("self term", adv.decayed_self(rb, v, alpha, t), old_self(rb, v, alpha, t), case)
                record("dRn derivative", adv.pair_gradient(pos, v, alpha, t),
                       old_dRn(pos, v, alpha, t), case)
                diff = xs[:, None, :] - pos[None, :, :]
                r = np.linalg.norm(diff, axis=2)
                S = adv.shift_factor(diff, r, v, alpha)
                shift_max = max(shift_max, float(np.max(S)))
                record("sensor term (shift x scaled_radial)",
                       np.sum(S * adv.scaled_radial(r, v, alpha, t, w), axis=1),
                       old_sensor(xs, pos, v, alpha, t, w), case)
                # pointwise, a few sensor / borehole pairs over the whole lag grid
                d3 = diff[::4, ::5].reshape(-1, 2)
                r3 = np.linalg.norm(d3, axis=1)
                old_pt = (np.exp((d3 @ v) / (2 * alpha))[None, :]
                          * old_R(r3[None, :], t[:, None], alpha) * old_D(t, v, alpha)[:, None])
                record("one_sided (pointwise)", adv.one_sided(d3, v, alpha, t), old_pt, case)
                record("shift x decayed_radial (pointwise)",
                       adv.shift_factor(d3, r3, v, alpha)[None, :]
                       * adv.decayed_radial(r3[None, :], v, alpha, t[:, None]), old_pt, case)
    for name in ("pair aggregate", "self term", "dRn derivative",
                 "sensor term (shift x scaled_radial)", "one_sided (pointwise)",
                 "shift x decayed_radial (pointwise)"):
        r, case = worst.get(name, (float("nan"), "-"))
        check(np.isfinite(r) and r <= TOL_FORMULA,
              f"formula: {name}: max |new - former| = {r:.1e} of the former's largest value "
              f"where the former is finite (worst: {case}); former not finite in "
              f"{overflow.get(name, 0)} cases")
    n_over = sum(overflow.values())
    check(n_over > 0 and not bad_new,
          f"formula: the new forms are finite in every case ({len(layouts)} layouts x "
          f"{len(dirs)} directions x {len(speeds)} speeds up to 1e-2 m/s), also in the {n_over} "
          f"cases where the former form overflows" + (f"; not finite: {bad_new[:3]}" if bad_new else ""))
    check(shift_max <= 1.0, f"formula: shift_factor <= 1 (largest {shift_max:.17g})")


# ================================================================ shared set-ups
def load(name, velocity, direction=None, keep=0, years=None, soil=None, soil_map=False):
    """A stage project as the app reads it, with groundwater at ``velocity`` [m/s] (off at 0),
    ``direction`` [deg], the first ``keep`` BHEs of plant 1, ``years`` and the soil limit
    on / off (None: as saved)."""
    p = run_checks._load_project(os.path.join(STAGE, name + ".optigeos"))
    sub = p["site"]["subsurface"]
    sub["gw_enabled"] = velocity > 0
    sub["adv_velocity"] = repr(float(velocity))
    if direction is not None:
        sub["adv_direction_deg"] = str(direction)
    a = p["arrays"]["1"]
    if keep:
        a["config"]["table_data"] = a["config"]["table_data"][:keep]
        a["config"].pop("start_layout", None)
        if a.get("optimization"):
            a["optimization"]["n_boreholes"] = keep
    if years:
        for row in p["timeline"].values():
            row["end"] = str(int(row.get("start") or 0) + years)
        if a.get("optimization"):
            a["optimization"]["years"] = years
    if soil is not None and a.get("optimization"):
        a["optimization"]["soil_limit"] = bool(soil)
    a.setdefault("simparams", {})["compute_soil_field"] = bool(soil_map)
    return p


# ================================================================ part: s1
def part_s1():
    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter

    def series(vel):
        p = load("S1_simulation", vel, years=2)
        states = run_checks._plant_states(p, "1")
        cfg, _notes = gui_adapter.build_simulation_config_for_array(
            1, states, years=2, start=0, operate_years=2,
            plant_years=[{"index": 1, "start": 0, "end": 2, "operate": 2}])
        cfg.compute_soil_field = False
        cfg.boundary_polygon = None
        res = run_simulation(cfg)
        return np.asarray(res.outlet_temperature, float), p

    speeds = sorted(S1_REFERENCE) + list(S1_STRONG)
    out, project = {}, None
    for vel in speeds:
        out[vel], project = timed(f"s1: v = {vel:.0e}", series, vel)
    # the same runs with the former product form in the field kernel (in memory)
    from optigeos_v2.axial_imposed import axial_kernel as ak

    def former_split(self, tau):
        s_ = self.solver
        tau = np.atleast_1d(np.asarray(tau, dtype=float))
        v = np.asarray(s_.advection_vector, dtype=float)
        return old_self(s_.rb, v, s_.alpha, tau), old_pair_sum(self.pos, v, s_.alpha, tau)

    new_split = ak.AxialFieldKernel._C_split_decayed
    former = {}
    ak.AxialFieldKernel._C_split_decayed = former_split
    try:
        for vel in sorted(S1_REFERENCE):
            former[vel] = timed(f"s1: v = {vel:.0e}, former form", series, vel)[0]
    finally:
        ak.AxialFieldKernel._C_split_decayed = new_split
    d_former = {vel: float(np.max(np.abs(out[vel] - former[vel]))) for vel in former}
    check(all(d <= TOL_S1_FORMER_K for d in d_former.values()),
          "s1: whole series against the former product form: max |new - former| "
          + ", ".join(f"{v:.0e}: {d:.1e} K" for v, d in sorted(d_former.items())))
    for vel, (ref_min, ref_max) in sorted(S1_REFERENCE.items()):
        s = out[vel]
        lo, hi = float(np.min(s)), float(np.max(s))
        check(np.all(np.isfinite(s)) and abs(lo - ref_min) <= TOL_S1_K and abs(hi - ref_max) <= TOL_S1_K,
              f"s1: v = {vel:.0e}: min / max {lo:.6f} / {hi:.6f} °C, before {ref_min:.4f} / "
              f"{ref_max:.4f} (|d| {abs(lo - ref_min):.1e} / {abs(hi - ref_max):.1e} K, "
              f"allowed {TOL_S1_K:.0e})")
    for vel in S1_STRONG:
        s = out[vel]
        check(np.all(np.isfinite(s)), f"s1: v = {vel:.0e}: series finite ({s.size} steps, NaN before), "
                                      f"min / max {np.nanmin(s):.4f} / {np.nanmax(s):.4f} °C")
    lo = np.array([np.min(out[v]) for v in speeds])
    hi = np.array([np.max(out[v]) for v in speeds])
    check(bool(np.all(np.diff(lo) >= 0.0) and np.all(np.diff(hi) <= 0.0)),
          "s1: the outlet range narrows monotonically from v = 0 to 1e-3: "
          + ", ".join(f"{v:.0e}: {a:.4f}-{b:.4f}" for v, a, b in zip(speeds, lo, hi)))
    # the undisturbed ground temperature along the borehole (the project's log, 0..L)
    tlog = (project["site"]["subsurface"].get("tlog") or []) if project else []
    try:
        z = np.array([float(r[0]) for r in tlog])
        T = np.array([float(r[1]) for r in tlog])
        L = float(z.max())
        t_u = float(np.trapezoid(T, z) / L) if L > 0 else None
    except (TypeError, ValueError, IndexError):
        t_u = None
    if t_u is not None:
        dev = np.maximum(hi - t_u, t_u - lo)
        check(bool(np.all(np.diff(dev) <= 0.0) and lo[-1] <= t_u <= hi[-1]),
              f"s1: toward the undisturbed ground temperature {t_u:.3f} °C (log mean 0-{L:g} m): "
              f"largest distance " + ", ".join(f"{d:.3f}" for d in dev) + " K")


# ================================================================ part: length
def part_length():
    from backend.adapters import params_builder
    from backend.services import optimization_service as osv
    from backend.services.optimization_service import run_optimization
    from gui.core import gui_adapter

    for spacing in (8.0, 30.0):
        for soil in (True, False):
            label = f"soil limit {'on' if soil else 'off'}"
            p = load("S2_length", 1e-3, direction=0, keep=2, years=10, soil=soil)
            rows = p["arrays"]["1"]["config"]["table_data"]
            if spacing != 30.0:          # the second BHE `spacing` m east of the first
                lat, lon = float(rows[0][1]), float(rows[0][2])
                dlon = spacing / (111320.0 * math.cos(math.radians(lat)))
                rows[1] = [rows[1][0], rows[0][1], f"{lon + dlon:.9f}"]
            states = run_checks._plant_states(p, "1")
            cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=10)
            cfg.compute_soil_field = False
            con = osv._constraints(params_builder.flatten_parameters(cfg.parameters))
            pos = np.asarray(cfg.fixed_positions if cfg.fixed_positions is not None
                             else cfg.start_positions, float).reshape(-1, 2)
            what = (f"length: 2 BHEs {np.linalg.norm(pos[1] - pos[0]):.1f} m apart, v = 1e-3 m/s "
                    f"along the pair, {label}")
            try:
                res = timed(f"length: {spacing:g} m, {label}", run_optimization, cfg)
            except Exception as exc:  # noqa: BLE001 -- the failure is the finding
                traceback.print_exc(file=sys.stdout)
                check(False, f"{what}: {type(exc).__name__}: {exc}")
                continue
            L = float(res.optimal_length)
            check(bool(res.success) and np.isfinite(L) and con["L_min"] <= L <= con["L_max"],
                  f"{what}: L = {L:.2f} m (L_min {con['L_min']:g}, L_max {con['L_max']:g}), "
                  f"converged {bool(res.success)}")
            # U5: the simulation of the final design (its boundary reading overflowed in
            # FLS_classes.map_field before U5) is done, with finite values
            meta = res.metadata or {}
            sim = meta.get("simulation")
            fin = sim is not None and bool(np.all(np.isfinite(
                np.asarray(sim.outlet_temperature, float))))
            bdt = None if sim is None else (sim.metadata or {}).get("boundary_dt")
            check(meta.get("simulation_status") == "done" and fin
                  and (bdt is None or np.isfinite(float(bdt))),
                  f"{what}: final simulation {meta.get('simulation_status')}, fluid series finite "
                  f"{fin}, boundary reading "
                  + ("not read" if bdt is None else f"{float(bdt):.4f} K")
                  + (f" ({meta.get('notes')})" if meta.get("simulation_status") != "done" else ""))


# ================================================================ part: soil
def _old_soil_class():
    """``CoupledSoilConstraint`` with the former formula (exp(v.d / 2 alpha), C_lam R D,
    the first-lag cut on r alone): the reference of the part 'soil'."""
    from optigeos_v2.gradients import coupled_soil as cs

    class OldSoil(cs.CoupledSoilConstraint):
        def _shift(self, diff, dist):
            v = self.s.advection_vector
            return np.exp((diff[:, :, 0] * v[0] + diff[:, :, 1] * v[1]) / (2.0 * self.s.alpha))

        def _radial(self, P, r, tau):
            s = self.s
            return P["pref"] * s._radial_kernel(r, tau) * s._decay_kernel(tau)

        def _first_lag(self, tau, r):
            r_min = float(np.min(r))
            return int(np.searchsorted(tau, r_min ** 2 / (4.0 * self.s.alpha * cs._EXP_ZERO)))

    return OldSoil


def _plant_run(project):
    """(cfg, run, positions, time axis) of plant 1, the run object as the optimization
    service makes it (its sensors set) -- as core_grad_check.single_plant."""
    from backend.adapters import params_builder
    from backend.callbacks.progress import OptimizationCallback
    from backend.services import optimization_service as osv
    from gui.core import gui_adapter

    states = run_checks._plant_states(project, "1")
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


def part_soil():
    from optigeos_v2.gradients.coupled_gradient import CoupledJacobian
    from optigeos_v2.gradients.coupled_soil import CoupledSoilConstraint

    OldSoil = _old_soil_class()
    # the project's direction (90 deg) and one with both components; at 1e-5 m/s and
    # 30 deg the former exp(v.d / 2 alpha) overflows for the farthest sensors
    cases = [(0.0, 90), (1e-7, 90), (1e-6, 90), (1e-5, 90), (6e-6, 30), (1e-5, 30)]
    worst_tab, worst_u, worst_J = 0.0, 0.0, 0.0
    for vel, deg in cases:
        tag = f"v = {vel:.0e} at {deg} deg"
        project = load("S2_systemdesign", vel, direction=deg)
        cfg, run, positions, th = _plant_run(project)
        if positions is None or run.eval_xy is None:
            check(False, f"soil: {tag}: S2_systemdesign has no start design or no sensors")
            return
        L = run._l_start()
        t0 = time.perf_counter()
        solver = run._coupled1d_factory(len(positions), L)(L, positions)
        cj = CoupledJacobian(solver)
        solver.calculate_avg_outlet_fluid(L, positions, th)
        TIMES[f"soil: {tag}: solver + CoupledJacobian"] = time.perf_counter() - t0
        k = solver.axial_kernel
        # the field kernel's tables against the former form (pref D R, pref D R_nb, pref D dRn)
        pref = 1.0 / (4.0 * np.pi * solver.ks)
        t_safe = np.maximum(k._tau, 1e-6)
        live = (k._tau > 0.0)
        v = np.asarray(solver.advection_vector, float)
        with np.errstate(all="ignore"):
            ref_self = np.where(live, pref * old_self(solver.rb, v, solver.alpha, t_safe), 0.0)
            ref_inter = np.where(live, pref * old_pair_sum(k.pos, v, solver.alpha, t_safe), 0.0)
            ref_d = np.where(live[:, None, None], pref * old_dRn(k.pos, v, solver.alpha, t_safe), 0.0)
        CD = np.where(live, cj.CD, 0.0)
        r1, _ = rel_diff(cj.scale_self, ref_self)
        r2, _ = rel_diff(cj.scale_inter, ref_inter)
        r3, _ = rel_diff(CD[:, None, None] * cj.dRn, ref_d)
        worst_tab = max(worst_tab, r1, r2, r3)
        check(max(r1, r2, r3) <= TOL_TABLES and np.isfinite(k._GA).all(),
              f"soil: {tag}: {len(positions)} BHEs, kernel tables vs the former form: scale_self "
              f"{r1:.1e}, scale_inter {r2:.1e}, CD * dRn {r3:.1e} (of the largest value); GA finite")
        sens = run.eval_xy
        for label, kw, kernel, jac in (
                ("fraction, separable", dict(z_mode="fraction", z_frac=0.5), "separable", True),
                ("argmax, separable", dict(z_mode="argmax", z_frac=0.5), "separable", True),
                ("fraction, dense", dict(z_mode="fraction", z_frac=0.5), "dense", False)):
            new = CoupledSoilConstraint(solver, sens, cj=cj, kernel=kernel, **kw)
            old = OldSoil(solver, sens, cj=cj, kernel=kernel, **kw)
            t0 = time.perf_counter()
            if jac:
                u_n, J_n = new.values_and_jacobian(th, t_eval_idx=-1)
            else:
                u_n, J_n = new.values(th, t_eval_idx=-1), np.zeros((1, 1))
            with np.errstate(all="ignore"):
                if jac:
                    u_o, J_o = old.values_and_jacobian(th, t_eval_idx=-1)
                else:
                    u_o, J_o = old.values(th, t_eval_idx=-1), np.zeros((1, 1))
            TIMES[f"soil: {tag}: {label} (new + former)"] = time.perf_counter() - t0
            finite_new = bool(np.all(np.isfinite(u_n)) and np.all(np.isfinite(J_n)))
            if not (np.all(np.isfinite(u_o)) and np.all(np.isfinite(J_o))):
                check(finite_new,
                      f"soil: {tag}: {label}, {len(sens)} sensors: the former formula is not finite "
                      f"({int(np.sum(~np.isfinite(u_o)))} of {u_o.size} values, overflow of "
                      f"exp(v.d / 2 alpha)), the new values"
                      + (" and Jacobian" if jac else "") + f" are finite: {finite_new} "
                      f"(|u| up to {np.max(np.abs(u_n)):.4f} K)")
                continue
            du = float(np.max(np.abs(u_n - u_o)))
            dJ = float(np.max(np.abs(J_n - J_o)))
            Jmax = float(np.max(np.abs(J_o))) or 1.0
            worst_u, worst_J = max(worst_u, du), max(worst_J, dJ / Jmax)
            check(finite_new and du <= TOL_SOIL_K and dJ <= TOL_SOIL_K * Jmax,
                  f"soil: {tag}: {label}, {len(sens)} sensors: soil_u max |new - former| = "
                  f"{du:.1e} K (|u| up to {np.max(np.abs(u_o)):.4f} K)"
                  + (f", Jacobian {dJ / Jmax:.1e} of its largest entry" if jac else ""))
    print(f"      soil: largest differences: tables {worst_tab:.1e}, soil_u {worst_u:.1e} K, "
          f"Jacobian {worst_J:.1e}", flush=True)


# ================================================================ part: pe09
class _Stop(BaseException):
    """Ends the system design after the evaluations the part 'pe09' reads (a
    BaseException: no `except Exception` of the run catches it)."""


def part_pe09(velocity=1e-4, n=52, builds=2):
    from backend.services.optimization_service import run_optimization
    from gui.core import gui_adapter
    from optigeos_v2.gradients import coupled_optimization_manager as com

    project = run_checks._load_project(os.path.join(STAGE, "S2_systemdesign_pilots.optigeos"))
    lat0, lon0 = 48.262, 11.668

    def ll(x, y):
        return [lat0 + y / 111320.0, lon0 + x / (111320.0 * math.cos(math.radians(lat0)))]

    ang = math.radians(33.0)
    u = np.array([math.cos(ang), math.sin(ang)])
    w = np.array([math.sin(ang), -math.cos(ang)])
    A = np.array([-67.0, 49.0])
    corners = [A, A + 44 * u, A + 44 * u + 95 * w, A + 95 * w]
    states = project["arrays"]["1"]
    cfgd = states["config"]
    cfgd["freiflaeche_coords"] = [ll(*c) for c in corners] + [ll(*A)]
    for key in ("area_polygons", "start_layout"):
        cfgd.pop(key, None)
    pil = ll(-23.05, 20.45)
    cfgd["table_data"] = [["BHE-1", f"{pil[0]:.9f}", f"{pil[1]:.9f}", "pilot"]]
    sub = project["site"]["subsurface"]
    sub["gw_enabled"] = True
    sub["adv_velocity"] = repr(float(velocity))
    sub["adv_direction_deg"] = "90"
    states["boundary"].update({"d_min": "6", "T_min": "0", "T_max": "38", "dt_max": "5",
                               "d_neigh": "3"})
    states["optimization"] = {"goal": "Systemdesign (Lage + Tiefe)", "n_boreholes": n,
                              "years": 50, "l_min": 50, "l_max": 150, "model": "coupled1d"}
    dem = states["demand"]
    dem["profile_values"] = [0.2 * float(x) for x in dem["profile_values"]]

    plant = run_checks._plant_states(project, "1")
    lay = timed("pe09: start layout", gui_adapter.compute_start_layout_for_config,
                plant["config"], n, 6.0, groundwater=True, velocity=float(velocity),
                direction_deg=90.0, mode="random", d_neigh=3.0)
    cfgd["table_data"] = [[b["name"], f"{b['lat']:.9f}", f"{b['lon']:.9f}"]
                          + (["pilot"] if b["pilot"] else []) for b in lay["bhes"]]
    cfgd["start_layout"] = lay["start_layout"]
    plant = run_checks._plant_states(project, "1")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, plant, years=50)
    n_pil = 0 if cfg.pilot_positions is None else len(cfg.pilot_positions)
    pos0 = np.asarray(cfg.start_positions, float).reshape(-1, 2)
    dmax = float(np.max(np.linalg.norm(pos0[:, None] - pos0[None], axis=2)))
    from backend.adapters import params_builder

    flat = params_builder.flatten_parameters(cfg.parameters)
    vvec = np.asarray(flat["advection_vector"], float)
    arg = float(np.max(np.abs((pos0[:, None] - pos0[None]) @ vvec))
                / (2.0 * float(flat["thermal_diffusivity_soil"])))
    check(len(pos0) == n and n_pil == 1 and arg > 709.78,
          f"pe09: {len(pos0)} BHEs ({n_pil} pilot), largest pair distance {dmax:.1f} m, "
          f"v = {velocity:.0e} m/s at 90 deg: max |v.d| / 2 alpha = {arg:.0f} (the former "
          f"2cosh overflowed above 709.78)")

    seen = []
    orig = com.CoupledDesignEvaluator._ensure

    def ensure(self, x_vec):
        before = self.n_builds
        t0 = time.perf_counter()
        orig(self, x_vec)
        if self.n_builds > before:
            k = self.solver.axial_kernel
            seen.append({
                "L": float(np.asarray(x_vec, float)[0]),
                "ga": bool(np.isfinite(k._GA).all()),
                "fluid": bool(np.isfinite(self.fluid_vals).all() and np.isfinite(self.fluid_rows).all()),
                "soil": (None if self.eval_xy is None else
                         bool(np.isfinite(self.soil_vals).all() and np.isfinite(self.soil_rows).all())),
                "s": time.perf_counter() - t0})
            if len(seen) >= builds:
                raise _Stop()

    com.CoupledDesignEvaluator._ensure = ensure
    err = None
    t0 = time.perf_counter()
    try:
        run_optimization(cfg, simulate_final=False)
    except _Stop:
        pass
    except Exception as exc:  # noqa: BLE001 -- the failure is the finding
        traceback.print_exc(file=sys.stdout)
        err = f"{type(exc).__name__}: {exc}"
    finally:
        com.CoupledDesignEvaluator._ensure = orig
    TIMES["pe09: system design up to the evaluations read"] = time.perf_counter() - t0
    ok = err is None and len(seen) >= builds and all(
        s["ga"] and s["fluid"] and s["soil"] is not False for s in seen)
    check(ok, f"pe09: system design, first {builds} design evaluations: "
              + (err if err else "; ".join(
                  f"#{i + 1} L = {s['L']:.2f} m: GA finite {s['ga']}, fluid rows finite {s['fluid']}, "
                  f"soil rows finite {s['soil']} ({s['s']:.1f} s)" for i, s in enumerate(seen))
                 or "no evaluation reached"))


# ================================================================ part: direction
def part_direction():
    from optigeos_v2.src.helpers import load_parameters

    def params(velocity, direction):
        path = os.path.join(TMP, "direction.yaml")
        with open(path, "w", encoding="utf-8") as f:
            f.write("soil:\n  advection:\n"
                    f"    velocity: \"{velocity} m/s\"\n"
                    f"    direction: [{direction[0]}, {direction[1]}]\n")
        return load_parameters(path)

    for direction in ((0, 0), (".nan", 1), (".inf", 0)):
        shown = "[" + ", ".join(str(c).lstrip(".") for c in direction) + "]"
        try:
            got = params("1e-6", direction)
            check(False, f"direction: v = 1e-6 m/s, direction {shown}: no error "
                         f"(advection_vector {got.get('advection_vector')})")
        except ValueError as exc:
            check("direction" in str(exc),
                  f"direction: v = 1e-6 m/s, direction {shown}: ValueError '{exc}'")
    got = params("0", (0, 0))
    check(np.array_equal(got["advection_vector"], [0.0, 0.0]),
          f"direction: v = 0, direction [0, 0]: no error, advection_vector {got['advection_vector']}")
    got = params("0", (".nan", 1))
    check(np.array_equal(got["advection_vector"], [0.0, 0.0]),
          f"direction: v = 0, direction [nan, 1]: no error, advection_vector "
          f"{got['advection_vector']} (NaN before)")
    got = params("2e-6", (0, 3))
    check(np.allclose(got["advection_vector"], [0.0, 2e-6], rtol=0, atol=1e-20)
          and np.allclose(got["advection_direction"], [0.0, 1.0]),
          f"direction: v = 2e-6 m/s, direction [0, 3]: advection_vector {got['advection_vector']}")


# ================================================================ the former forms (U5)
class _FormerAdvection:
    """The former product forms in place of ``optigeos_v2.advection`` (batch P1, U5): put
    into a kernel module's namespace (``module.advection``), every product is the former
    one -- exp(v.d / 2 alpha), 2cosh / 2sinh and R, D computed separately (the copies
    above). The reference of the parts 'multi' and 'fls' and of the former map in 'map'.
    The decay is in each factor here, as in the new tables (the callers no longer multiply
    D), so the products are the former ones term by term."""

    @staticmethod
    def decayed_pair_sum(pos, v, alpha, tau, chunk=None):
        return old_pair_sum(pos, v, alpha, np.atleast_1d(np.asarray(tau, float)))

    @staticmethod
    def pair_gradient(pos, v, alpha, tau, chunk=None):
        return old_dRn(pos, v, alpha, np.atleast_1d(np.asarray(tau, float)))

    @staticmethod
    def decayed_self(rb, v, alpha, tau):
        tau = np.atleast_1d(np.asarray(tau, float))
        return old_R(rb, tau, alpha) * old_D(tau, v, alpha)

    @staticmethod
    def decayed_radial(r, v, alpha, tau):
        tau = np.asarray(tau, float)
        return old_R(np.asarray(r, float), tau, alpha) * old_D(tau, v, alpha)

    @staticmethod
    def shift_factor(dvec, r, v, alpha):
        d, v = np.asarray(dvec, float), np.asarray(v, float).reshape(2)
        return np.exp((d[..., 0] * v[0] + d[..., 1] * v[1]) / (2.0 * alpha))

    @staticmethod
    def one_sided(dvec, v, alpha, tau):
        d, v = np.asarray(dvec, float), np.asarray(v, float).reshape(2)
        tau = np.atleast_1d(np.asarray(tau, float))
        t = tau.reshape((tau.size,) + (1,) * (d.ndim - 1))
        r = np.linalg.norm(d, axis=-1)
        return (np.exp((d[..., 0] * v[0] + d[..., 1] * v[1]) / (2.0 * alpha))[None]
                * old_R(r[None], t, alpha) * old_D(t, v, alpha))


class _former:
    """``with _former(module, ...):`` the former product forms in the modules' namespaces
    (``advection`` -> :class:`_FormerAdvection`), plus the former
    ``CoupledFieldKernel2D._pair_geometry`` (S = exp(v.d / 2 alpha)) when the coupled 2-D
    kernel is among them; restored on exit."""

    def __init__(self, *modules):
        self.modules, self.saved = modules, []

    def __enter__(self):
        for mod in self.modules:
            self.saved.append((mod, "advection", mod.advection))
            mod.advection = _FormerAdvection
            kernel = getattr(mod, "CoupledFieldKernel2D", None)
            if kernel is not None:
                self.saved.append((kernel, "_pair_geometry", kernel.__dict__["_pair_geometry"]))
                kernel._pair_geometry = _old_pair_geometry_2d
        self.err = np.seterr(all="ignore")
        return self

    def __exit__(self, *exc):
        for obj, name, value in reversed(self.saved):
            setattr(obj, name, value)
        np.seterr(**self.err)
        return False


def _old_pair_geometry_2d(self):
    """``CoupledFieldKernel2D._pair_geometry`` before batch P1: S = exp(v.d / 2 alpha)."""
    from scipy.spatial.distance import pdist, squareform

    nb = self.nb
    d = squareform(pdist(self.pos))
    np.fill_diagonal(d, self.solver.rb)
    v = self.solver.advection_vector
    dx = self.pos[:, 0, None] - self.pos[None, :, 0]
    dy = self.pos[:, 1, None] - self.pos[None, :, 1]
    S = np.exp((dx * v[0] + dy * v[1]) / (2.0 * self.solver.alpha))
    key = np.round(d / self._dist_tol).astype(np.int64)
    uniq, inv = np.unique(key, return_inverse=True)
    u_dist = np.array([d.ravel()[np.flatnonzero(key.ravel() == kk)[0]] for kk in uniq])
    return u_dist, inv.reshape(nb, nb), S


# ================================================================ part: multi (U5)
# S3_multi_simulation at v = 6e-6 m/s before U5 (multipop kernel with exp(v.d / 2 alpha) and
# CD = D / 4 pi lambda; measured on the worktree before the change): per plant the
# outlet's nanmin, nanmax, nanmean [°C] and 8 samples (step, °C), and the boundary readings [K]
S3_SIM_6E6 = {
    "outlet": [(10.010141110543202, 18.393586648545067, 13.435400463720187),
               (8.421806848544406, 21.52207111287015, 13.70629492974435)],
    "samples": [[(0, 12.329537561970199), (12514, 15.04513780400083), (25028, 12.649122223484426),
                 (37542, 12.679294502564915), (50056, 15.358183181721245),
                 (62570, 12.545288659012215), (75084, 16.570374219986718),
                 (87598, 12.466381873292846)],
                [(17520, 12.118277500660156), (27531, 12.348485367479896),
                 (37542, 12.573751700486469), (47553, 16.09568172174488),
                 (57564, 18.67062626855153), (67575, 16.66085307114753),
                 (77586, 12.609996584900955), (87597, 12.213393012137601)]],
    "boundary": {"1": 0.20764545767755643, "2": 0.1388591021985203, "hull": 0.22835519838885526},
}
TOL_MULTI_K = 1e-6      # multi: S3_multi_simulation at 6e-6 against the values before U5
TOL_FORMER_K = 1e-10    # multi / fls: against the former form put back in memory


def _multi_run(name, velocity):
    """(cfg, result) of a joint stage project at ``velocity`` (as run_checks runs it)."""
    from backend.services.multi_system_service import run_multi
    from gui.core import gui_adapter

    plants = run_checks._run_plants(load(name, velocity))
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    return cfg, run_multi(cfg)


def _multi_sims(cfg, res):
    """(plant simulations, boundary readings) of a joint result."""
    if cfg.kind == "simulation":
        return res.systems, res.metadata.get("boundary", {})
    sim = res.metadata["simulation"]
    return sim.systems, sim.metadata.get("boundary", {})


def part_multi():
    from optigeos_v2.multipop import multipop_kernel as mpk
    from optigeos_v2.multipop import multipop_soil as mps

    # 1. S3_multi_simulation at 6e-6 m/s: unchanged against the values before U5
    cfg, res = timed("multi: S3_multi_simulation, 6e-6", _multi_run, "S3_multi_simulation", 6e-6)
    sims, boundary = _multi_sims(cfg, res)
    worst = 0.0
    for s, ref, samples in zip(sims, S3_SIM_6E6["outlet"], S3_SIM_6E6["samples"]):
        o = np.asarray(s.outlet_temperature, float)
        got = (float(np.nanmin(o)), float(np.nanmax(o)), float(np.nanmean(o)))
        worst = max([worst] + [abs(a - b) for a, b in zip(got, ref)]
                    + [abs(float(o[i]) - v) for i, v in samples])
    for key, ref in S3_SIM_6E6["boundary"].items():
        worst = max(worst, abs(float(boundary.get(key, np.nan)) - ref))
    check(np.isfinite(worst) and worst <= TOL_MULTI_K,
          f"multi: S3_multi_simulation at 6e-6 m/s ({len(sims)} plants): outlet min / max / mean, "
          f"8 samples per plant and the boundary readings {', '.join(S3_SIM_6E6['boundary'])} "
          f"equal the values before U5 within {worst:.1e} K (allowed {TOL_MULTI_K:.0e})")
    # ... and the same run with the former product forms put back (in memory)
    with _former(mpk, mps):
        cfg_o, res_o = timed("multi: S3_multi_simulation, 6e-6, former form",
                             _multi_run, "S3_multi_simulation", 6e-6)
    sims_o, boundary_o = _multi_sims(cfg_o, res_o)
    d_out = max(float(np.nanmax(np.abs(np.asarray(a.outlet_temperature, float)
                                       - np.asarray(b.outlet_temperature, float))))
                for a, b in zip(sims, sims_o))
    d_bnd = max(abs(float(boundary[k]) - float(boundary_o[k])) for k in S3_SIM_6E6["boundary"])
    check(d_out <= TOL_FORMER_K and d_bnd <= TOL_FORMER_K,
          f"multi: S3_multi_simulation at 6e-6 m/s against the former product form (in memory): "
          f"whole outlet series {d_out:.1e} K, boundary readings {d_bnd:.1e} K")

    # 2. PE-02: S3_multi_length at 3e-5 m/s (the joint length search)
    try:
        cfg, res = timed("multi: S3_multi_length, 3e-5", _multi_run, "S3_multi_length", 3e-5)
    except Exception as exc:  # noqa: BLE001 -- the failure is the finding
        traceback.print_exc(file=sys.stdout)
        check(False, f"multi: S3_multi_length at 3e-5 m/s: {type(exc).__name__}: {exc}")
        return
    sims, boundary = _multi_sims(cfg, res)
    parts, ok = [], True
    for spec, s in zip(cfg.systems, sims):
        o = np.asarray(s.outlet_temperature, float)
        want = int(round(o.size * spec.operate_years / cfg.years))   # NaN outside its years
        n_fin = int(np.isfinite(o).sum())
        L = float(s.length)
        ok = ok and not np.isinf(o).any() and n_fin == want and np.isfinite(L) and L > 0.0
        parts.append(f"plant {spec.index} ({spec.role}): L = {L:.2f} m, outlet "
                     f"{np.nanmin(o):.3f} to {np.nanmax(o):.3f} °C, {n_fin} of {o.size} values "
                     f"finite ({want} in its years)")
    readings = {k: float(v) for k, v in boundary.items() if k != "z"}
    ok = ok and bool(readings) and all(np.isfinite(v) for v in readings.values())
    total = float(res.metadata.get("total_drilled_m", np.nan))
    check(ok and np.isfinite(total),
          f"multi: S3_multi_length at 3e-5 m/s (PE-02: 'array must not contain infs or NaNs' "
          f"before): the joint length search runs, converged {bool(res.success)}, total "
          f"{total:.1f} m; " + "; ".join(parts) + "; boundary readings "
          + ", ".join(f"{k} {v:.4f} K" for k, v in readings.items()))
    with _former(mpk, mps):
        try:
            _multi_run("S3_multi_length", 3e-5)
            former = "runs"
        except Exception as exc:  # noqa: BLE001 -- information only
            former = f"{type(exc).__name__}: {str(exc).splitlines()[0][:90]}"
    print(f"      multi: S3_multi_length at 3e-5 m/s with the former product form: {former}",
          flush=True)


# ================================================================ part: map (U5)
MAP_RINGS_M = (40.0, 70.0, 100.0)
TOL_MAP_K = 0.01        # map: interpolated (400 radii) against the exact sum


def _s1_solver(velocity, model="coupled1d", years=2, keep=0):
    """(solver, L, positions, time axis) of S1_simulation's plant at ``velocity``, built
    as the simulation builds it (``build_solver``)."""
    from backend.adapters import params_builder
    from backend.services.simulation_service import build_solver
    from gui.core import gui_adapter

    p = load("S1_simulation", velocity, years=years, keep=keep)
    states = run_checks._plant_states(p, "1")
    states.setdefault("simparams", {})["model"] = model
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=0, operate_years=years,
        plant_years=[{"index": 1, "start": 0, "end": years, "operate": years}])
    flat = params_builder.flatten_parameters(cfg.parameters)
    demand = cfg.build_full_demand()
    th = np.asarray(cfg.build_time_seconds(len(demand)), float)
    pos = np.asarray(cfg.positions, float).reshape(-1, 2)
    flat["number_of_boreholes"] = len(pos)
    solver, _res = build_solver(flat, pos, demand, cfg.bhe_type, model, t_max=float(th[-1]))
    return solver, float(flat["length"]), pos, th


def part_map():
    from backend.services import simulation_service as ss
    from gui.core import gui_adapter
    from optigeos_v2.src import FLS_classes as fc

    worst = 0.0
    for vel in (1e-7, 1e-6, 3e-6):
        solver, L, pos, th = timed(f"map: v = {vel:.0e}, solver", _s1_solver, vel)
        c = pos.mean(axis=0)
        ang = np.linspace(0.0, 2.0 * np.pi, 24, endpoint=False)
        pts = np.vstack([c + R * np.c_[np.cos(ang), np.sin(ang)] for R in MAP_RINGS_M])

        def ring(**kw):
            return np.asarray(solver.calculate_DeltaT_soil_temperature_on_meshgrid(
                pts, L, pos, th, -1, ss.MAP_RADIAL_BINS, **kw), float)

        t0 = time.perf_counter()
        interp, exact = ring(), ring(radii="exact")
        TIMES[f"map: v = {vel:.0e}, map and exact"] = time.perf_counter() - t0
        # the former map (exp(v.d / 2 alpha) times the table R D): FLS_classes' map_field and
        # _radial_soil_response serve both map routines
        with _former(fc):
            interp_o, exact_o = ring(), ring(radii="exact")
        err = float(np.max(np.abs(interp - exact)))
        err_o = float(np.max(np.abs(interp_o - exact_o)))
        d_exact = float(np.max(np.abs(exact - exact_o)))
        worst = max(worst, err)
        check(np.all(np.isfinite(interp)) and err <= TOL_MAP_K,
              f"map: S1 at v = {vel:.0e} m/s, {len(pts)} points on rings at "
              f"{'/'.join(f'{r:g}' for r in MAP_RINGS_M)} m: {ss.MAP_RADIAL_BINS}-radii map "
              f"against "
              f"the exact sum: max |error| {err:.1e} K (|dT| up to {np.max(np.abs(exact)):.4f} K; "
              f"former map {err_o:.1e} K; exact sum against the former {d_exact:.1e} K)")
    print(f"      map: largest error {worst:.1e} K", flush=True)

    # the simulation with the map at a velocity where the former map overflowed: the
    # guards of simulation_service (_soil_map, the boundary reading) stay quiet
    p = load("S1_simulation", 3e-5, years=2, soil_map=True)
    states = run_checks._plant_states(p, "1")
    states.setdefault("simparams", {})["soil_limit"] = True
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=2, start=0, operate_years=2,
        plant_years=[{"index": 1, "start": 0, "end": 2, "operate": 2}])
    try:
        res = timed("map: S1 simulation with the map at 3e-5", ss.run_simulation, cfg)
    except Exception as exc:  # noqa: BLE001 -- the failure is the finding
        traceback.print_exc(file=sys.stdout)
        check(False, f"map: S1 simulation with the soil map at 3e-5 m/s: "
                     f"{type(exc).__name__}: {exc}")
        return
    sf = res.soil_field
    n_in = 0 if sf is None else int(np.isfinite(sf.temp_grid).sum())
    bdt = res.metadata.get("boundary_dt")
    check(sf is not None and n_in > 0 and (bdt is None or np.isfinite(bdt)),
          f"map: S1 simulation (2 years) with the soil map at 3e-5 m/s (NaN map / E-NUM before): "
          f"{n_in} map points, {np.nanmin(sf.temp_grid) if sf else np.nan:.3f} to "
          f"{np.nanmax(sf.temp_grid) if sf else np.nan:.3f} °C; boundary reading "
          + ("not read" if bdt is None else f"{bdt:.4f} K"))


# ================================================================ part: fls (U5)
TOL_FLS = 1e-10         # fls: of the former's largest value


def part_fls():
    from optigeos_v2.coupled_2d import coupled_kernel_2d as ck2
    from optigeos_v2.src import FLS_classes as fc

    # 1. the reference solver (BHEFieldSolver, the "uniform" model) of S1 at 1e-7 m/s
    solver, L, pos, th = timed("fls: S1 uniform solver", _s1_solver, 1e-7, "uniform")
    c = pos.mean(axis=0)
    ang = np.linspace(0.0, 2.0 * np.pi, 16, endpoint=False)
    sensors = np.vstack([c + R * np.c_[np.cos(ang), np.sin(ang)] for R in (25.0, 45.0, 80.0)])
    solver.eval_xy = sensors

    def values():
        out = {"T_out (fluid series, _Psi_inter)": solver.calculate_avg_outlet_fluid(L, pos, th),
               "_DPsi_inter (dL, dp)": solver._DPsi_inter(L, pos, th)}
        u, J = solver.calculate_DeltaT_soil_temperature(L, pos, th, gradient=True)
        out["calculate_DeltaT_soil_temperature"] = u
        out["its Jacobian (dL, dp)"] = J
        out["map, exact distances"] = solver.calculate_DeltaT_soil_temperature_on_meshgrid(
            sensors, L, pos, th, radii="exact")
        return {k: np.asarray(v, float) for k, v in out.items()}

    t0 = time.perf_counter()
    new = values()
    with _former(fc):
        old = values()
    TIMES["fls: S1 uniform, new + former"] = time.perf_counter() - t0
    for key in new:
        r, nbad = rel_diff(new[key], old[key])
        check(np.isfinite(r) and r <= TOL_FLS and nbad == 0,
              f"fls: S1 (uniform model, 25 BHEs, {len(sensors)} sensors) at 1e-7 m/s: {key}: "
              f"max |new - former| = {r:.1e} of the former's largest value")
    # at 3e-5 m/s the former sensor factor exp(v.d / 2 alpha) overflows for the far sensors
    solver, L, pos, th = timed("fls: S1 uniform solver at 3e-5", _s1_solver, 3e-5, "uniform")
    solver.eval_xy = sensors
    u_n = np.asarray(solver.calculate_DeltaT_soil_temperature(L, pos, th), float)
    T_n = np.asarray(solver.calculate_avg_outlet_fluid(L, pos, th), float)
    with _former(fc):
        u_o = np.asarray(solver.calculate_DeltaT_soil_temperature(L, pos, th), float)
    check(np.all(np.isfinite(u_n)) and np.all(np.isfinite(T_n)),
          f"fls: S1 (uniform) at 3e-5 m/s: soil values and fluid series finite (|u| up to "
          f"{np.max(np.abs(u_n)):.4f} K); the former: {int(np.sum(~np.isfinite(u_o)))} of "
          f"{u_o.size} soil values not finite")

    # 2. the coupled 2-D kernel (`coupled_kernel_2d`): 9 BHEs of S1, 1 year, new against the
    # former product form
    worst = 0.0
    for vel in (1e-7, 1e-5):
        solver, L, pos, th = timed(f"fls: S1 9 BHEs coupled 2-D solver, {vel:.0e}",
                                   _s1_solver, vel, "coupled2d", years=1, keep=9)
        t0 = time.perf_counter()
        T_n = np.asarray(solver.calculate_avg_outlet_fluid(L, pos, th), float)
        TIMES[f"fls: coupled 2-D at {vel:.0e}"] = time.perf_counter() - t0
        solver, L, pos, th = _s1_solver(vel, "coupled2d", years=1, keep=9)
        with _former(ck2):
            T_o = np.asarray(solver.calculate_avg_outlet_fluid(L, pos, th), float)
        d = float(np.max(np.abs(T_n - T_o)))
        worst = max(worst, d)
        check(np.all(np.isfinite(T_n)) and d <= TOL_FORMER_K,
              f"fls: coupled 2-D, 9 BHEs of S1, 1 year at {vel:.0e} m/s: fluid series against the "
              f"former product form: max |new - former| = {d:.1e} K")


# ================================================================ main
PARTS = {
    "formula": part_formula,
    "s1": part_s1,
    "length": part_length,
    "soil": part_soil,
    "pe09": part_pe09,
    "direction": part_direction,
    "multi": part_multi,
    "map": part_map,
    "fls": part_fls,
}


def main(argv):
    names = [p.strip() for arg in argv for p in arg.split(",") if p.strip()]
    unknown = [p for p in names if p not in PARTS]
    if unknown:
        print(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
        sys.stdout.flush()
        shutil.rmtree(TMP, ignore_errors=True)
        os._exit(2)
    wanted = names or list(PARTS)
    if any(p != "formula" and p != "direction" for p in wanted):
        run_checks._setup()
    t0 = time.perf_counter()
    for name in PARTS:
        if name not in wanted:
            continue
        print(f"\n--- {name} ---", flush=True)
        t1 = time.perf_counter()
        try:
            PARTS[name]()
        except Exception as exc:  # noqa: BLE001 -- one broken part must not stop the others
            traceback.print_exc(file=sys.stdout)
            check(False, f"{name}: {type(exc).__name__}: {exc}")
        TIMES[f"part {name}"] = time.perf_counter() - t1
    print("\ntimes:")
    for key, value in TIMES.items():
        print(f"  {value:8.2f} s  {key}")
    print(f"\n{time.perf_counter() - t0:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    shutil.rmtree(TMP, ignore_errors=True)     # the temporary data, log and numba folders
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main(sys.argv[1:])
