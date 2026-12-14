# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the per-pair soil and the layered ground temperature in the core (about 2 min).

    python test/checks/multipop_soil_pairs_check.py

The soil and flow batch gives each BHE system of a joint run its own soil and the
ground temperature the layers:

* ``optigeos_v2/ground_profile.py`` -- T_g(z) = T0 + g_1 z + sum_k dg_k (z - z_k)_+
  with g_i = qGEO / lambda_i, and the moments U, U', U'' that the ground term
  ``BHEFieldSolver._Psi_ground`` (and its first and second length derivatives) needs;
* ``MultiPopCoupledModel`` with ``ground["alpha"]``, ``ground["ks"]`` as (P, P)
  population-pair matrices (``multipop_kernel``), built by ``ModelBuilder`` from
  ``sys_defs[X]["soil"]`` (a system's own soil) and ``cross_soil`` (between two
  systems); ``MultiPopSoilConstraint`` reads each source population's heat with that
  population's own soil.

On the stage-check projects ``S3_multi_simulation`` (layers 30 / 70 / 120 m) and
``S4_sim2``, with models built here through ``ModelBuilder`` (no service needed):

1. ground profile: U against ``scipy.integrate.quad`` (relative 1e-12), U' = T_g(L) + M U
   and U'' = T_g'(L) + M U'; Psi', Psi'' of a solver against central differences
   (steps of 0.01 m, 1e-6 relative); Psi and Psi' continuous at the layer bottom 30 m; a
   table with one lambda gives the linear code bit for bit; the mean temperature over
   [0, L] rises over the linear profile of the soil averaged down to L by +0.078 / +0.111
   / +0.300 / +0.367 K at 50 / 70 / 100 / 120 m;
2. equal soils: the kernel with explicit equal own and cross soils equals the scalar
   kernel of before (``np.array_equal`` of the outlets, the fluid Jacobian rows; the soil
   values and Jacobians of the fixed, grid and argmax depths, separable and dense: within
   1e-12) on S3 and S4, and for one system alone (P = 1); the pair rules of
   ``ModelBuilder`` (one system of several populations keeps its soil everywhere; a pair
   without a cross soil takes the means of lambda and C);
3. S3 with each system's own soil (averaged down to 120 / 100 m), the cross terms down to
   100 m and the layered ground temperature: outlet min / max 9.569 / 21.155 and 7.792 /
   25.383 degC (+-0.005 K); system 2 in the joint model against system 2 alone within
   0.005 K; with system 1 moved 2 km away both systems equal their models alone within
   1e-6 K; the layered ground temperature leaves the soil Delta-T readings unchanged
   (bit for bit);
4. the analytic Jacobian of that model against central differences (0.01 m) for L_1, L_2,
   an x of system 1 and a y of system 2: fluid rows and the soil rows of system 2's
   sensors at 55 m, separable and dense, within 1e-5 of the column's largest entry;
5. the soil values with two soils, separable against dense: fixed, grid and argmax
   depths within 1e-12 K, the grid Jacobian within 1e-12 of its largest entry.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import copy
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

FAILED = []
K0 = 273.15
LAYERS_S3 = [(30.0, 1.7, 2.5), (70.0, 2.3, 2.2), (120.0, 3.4, 2.55)]
Q_S3 = 0.065


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def rel(a, b):
    """max |a - b| / max |b|."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    return float(np.max(np.abs(a - b)) / max(float(np.max(np.abs(b))), 1e-300))


def profile_rows(layers, q):
    """The rows [[bottom, q / lambda_i], ...] of ``geothermal_profile``."""
    return [[float(b), float(q) / float(lam)] for b, lam, _cv in layers if lam and lam > 0]


def soil_at(layers, q, depth):
    """A system's own soil keys: the layers averaged down to ``depth``."""
    from backend.models.soil_profile import average_layers

    a = average_layers(layers, depth)
    return {"thermal_conductivity_soil": a.conductivity,
            "thermal_diffusivity_soil": a.diffusivity,
            "geothermal_gradient": q / a.conductivity}


def cross_of(soil):
    return {k: soil[k] for k in ("thermal_conductivity_soil", "thermal_diffusivity_soil")}


# ---------------------------------------------------------------------------------------
#  the models, built here from the joint service's set-up
# ---------------------------------------------------------------------------------------
def setup_of(name):
    """(cfg, setup, plants) of a stage-check project at its stored layout."""
    from backend.services import multi_system_service as mss
    from gui.core import gui_adapter

    path = os.path.join(ROOT, "test", "stage_checks", name + ".optigeos")
    plants = run_checks._run_plants(run_checks._load_project(path))
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    su = mss._Setup(cfg, [s.positions for s in cfg.systems])
    return cfg, su, plants


def base_flat(su, profile=None, soil=None):
    """The base parameters of the builder, without (or with the given) ground profile and
    with the given base soil (None: the set-up's)."""
    base = dict(su.base)
    base.pop("geothermal_profile", None)
    if profile:
        base["geothermal_profile"] = profile
    base.update(soil or {})
    return base


def builder(su, lengths, systems=None, own=None, cross=None, profile=None, soil=None):
    """A ModelBuilder of the set-up's ``systems`` (indices; None: all), each with its own
    soil ``own[X]`` (None: the base soil), ``cross[(X, Y)]`` (X < Y) between two."""
    from backend.services import multi_system_service as mss
    from optigeos_v2.multipop.multipop_setup import ModelBuilder

    systems = list(range(len(su.systems))) if systems is None else list(systems)
    pop_defs, sys_defs, off = [], [], 0
    for i, X in enumerate(systems):
        n = len(su.members[X])
        pop_defs.append(dict(members=np.arange(off, off + n), kind=su.systems[X].bhe_type,
                             system=i, name=su.systems[X].name, L_ref=float(lengths[X])))
        sd = dict(load=su.loads[X], flow_total=float(su.flats[X]["flow_rate_fluid"]),
                  params=mss._system_params(su.flats[X]))
        if own is not None and own[X] is not None:
            sd["soil"] = own[X]
        sys_defs.append(sd)
        off += n
    cross_i = None
    if cross is not None:
        cross_i = {(i, j): cross[(min(X, Y), max(X, Y))]
                   for i, X in enumerate(systems) for j, Y in enumerate(systems) if i < j}
    knobs = dict(mss.KNOBS)
    knobs.update(su.cfg.knobs or {})
    return ModelBuilder(base_flat(su, profile, soil), pop_defs, sys_defs, su.time_sec,
                        L_ref=100.0, knobs=knobs, flow_convention=su.cfg.flow_convention,
                        cross_soil=cross_i)


def positions_of(su, systems):
    return np.vstack([su.positions[X] for X in systems])


def legacy_model(mb, positions, lengths, want_grad=True):
    """The model as before the soil and flow batch: scalar soil, every population solver
    on the base parameters."""
    from optigeos_v2.multipop.multipop_kernel import MultiPopCoupledModel, Population, System

    pops = [Population(d["members"], float(L), sol, RD1, system=d["system"],
                       name=d.get("name"), rb=rb)
            for d, (sol, RD1), rb, L in zip(mb.pop_defs, mb._sol, mb._rb, lengths)]
    systems = [System(s["load"], cf, per_borehole_fluid=mb.flow_convention == "per_borehole")
               for s, cf in zip(mb.sys_defs, mb.C_f)]
    ground = dict(mb.ground, alpha=float(mb.P["thermal_diffusivity_soil"]),
                  ks=float(mb.P["thermal_conductivity_soil"]))
    m = MultiPopCoupledModel(np.asarray(positions, float), pops, systems, ground,
                             mb._factory, t_max=1.02 * float(mb.time_sec[-1]), **mb.knobs)
    m.build(want_grad=want_grad)
    m.march()
    return m


def extremes(T, su, systems):
    """[(min, max) degC] of each system's outlet over its operating window."""
    out = []
    for i, X in enumerate(systems):
        w0, w1 = su.windows[X]
        t = np.asarray(T[i, w0:w1], float) - K0
        out.append((float(t.min()), float(t.max())))
    return out


# ---------------------------------------------------------------------------------------
def check_ground_profile(su):
    from scipy.integrate import quad

    from backend.models.soil_profile import average_layers
    from optigeos_v2.ground_profile import ground_moments, ground_temperature, parse_profile
    from optigeos_v2.multipop.multipop_setup import make_bhe_solution
    from optigeos_v2.src.FLS_classes import BHEFieldSolver

    rows = profile_rows(LAYERS_S3, Q_S3)
    g1, zk, dg = parse_profile(rows)
    check(np.array_equal(zk, [30.0, 70.0]) and abs(g1 - Q_S3 / 1.7) < 1e-15
          and np.allclose(dg, [Q_S3 / 2.3 - Q_S3 / 1.7, Q_S3 / 3.4 - Q_S3 / 2.3], rtol=1e-15),
          "parse_profile: breaks at 30 and 70 m, the gradient steps of the layers")
    check(parse_profile(None) is None and parse_profile([]) is None
          and parse_profile([[30, 0.02], [70, 0.02], [120, 0.02]]) is None
          and parse_profile([[100, 0.03]]) is None,
          "parse_profile: None without rows and for one gradient")

    T0 = 283.65
    worst = worst_d = worst_dd = 0.0
    for L in (25.0, 50.0, 71.0, 100.0, 150.0):
        for M in (-0.02, -0.004, 1e-9, 0.003, 0.015):
            U, dU, ddU = ground_moments(T0, (g1, zk, dg), L, M)
            q = quad(lambda z: np.exp(M * (L - z)) * ground_temperature(T0, 0.0, rows, z),
                     0.0, L, points=[z for z in (30.0, 70.0) if z < L] or None, epsabs=0,
                     epsrel=1e-13, limit=200)[0]
            worst = max(worst, abs(U - q) / abs(q))
            worst_d = max(worst_d, abs(dU - (ground_temperature(T0, 0.0, rows, L) + M * U))
                          / abs(dU))
            grad_L = Q_S3 / (1.7 if L < 30 else 2.3 if L < 70 else 3.4)
            worst_dd = max(worst_dd, abs(ddU - (grad_L + M * dU)) / abs(ddU))
    check(worst <= 1e-12, f"U against quadrature: relative {worst:.1e} (<= 1e-12)")
    check(worst_d <= 1e-12 and worst_dd <= 1e-12,
          f"U' = T_g(L) + M U, U'' = T_g'(L) + M U': relative {worst_d:.1e}, {worst_dd:.1e}")

    # a solver of S3's second system with the layered profile
    nb = len(su.members[1])
    flat = dict(su.flats[1], number_of_boreholes=nb)
    flat.pop("geothermal_profile", None)
    sol, _rd = make_bhe_solution(flat, su.systems[1].bhe_type, 100.0,
                                 float(flat["flow_rate_fluid"]) / nb)
    dummy = np.zeros(4)
    lin = BHEFieldSolver(dummy, flat, None, sol, output_celsius=False)
    lay = BHEFieldSolver(dummy, dict(flat, geothermal_profile=rows), None, sol,
                         output_celsius=False)
    one = BHEFieldSolver(dummy, dict(flat, geothermal_profile=[[30, 0.02], [120, 0.02]]), None,
                         sol, output_celsius=False)
    same = all(one._Psi_ground(L) == lin._Psi_ground(L)
               and one._DPsi_ground(L) == lin._DPsi_ground(L)
               and one._DDPsi_ground(L) == lin._DDPsi_ground(L)
               and one.ground_temperature(L / 2) == lin.T_ground + lin.geo_gradient * L / 2
               for L in (40.0, 100.0))
    check(same and lay.geo_profile is not None and lin.geo_profile is None,
          "one lambda (or no profile): the linear ground term bit for bit")
    worst1 = worst2 = 0.0
    for L in (20.0, 55.0, 100.0, 140.0):
        h = 1e-2        # smaller steps: the round-off of Psi' decides (as for the linear code)
        d1 = (lay._Psi_ground(L + h) - lay._Psi_ground(L - h)) / (2 * h)
        d2 = (lay._DPsi_ground(L + h) - lay._DPsi_ground(L - h)) / (2 * h)
        worst1 = max(worst1, abs(d1 - lay._DPsi_ground(L)) / abs(lay._DPsi_ground(L)))
        worst2 = max(worst2, abs(d2 - lay._DDPsi_ground(L)) / abs(lay._DDPsi_ground(L)))
    check(worst1 <= 1e-6 and worst2 <= 1e-6,
          f"Psi_ground', Psi_ground'' against central differences: {worst1:.1e}, {worst2:.1e} "
          f"(<= 1e-6)")
    e = 1e-7
    jump0 = abs(lay._Psi_ground(30.0 + e) - lay._Psi_ground(30.0 - e))
    jump1 = abs(lay._DPsi_ground(30.0 + e) - lay._DPsi_ground(30.0 - e))
    check(jump0 <= 1e-6 * abs(lay._DPsi_ground(30.0)) + 1e-9 and
          jump1 <= 1e-5 * abs(lay._DPsi_ground(30.0)),
          f"C1 at the layer bottom 30 m: jumps {jump0:.1e} K, {jump1:.1e} K/m over 2e-7 m")
    check(abs(lay.ground_temperature(50.0) - (lay.T_ground + Q_S3 / 1.7 * 30 + Q_S3 / 2.3 * 20))
          < 1e-12, "BHEFieldSolver.ground_temperature follows the layers")

    want = {50: 0.078, 70: 0.111, 100: 0.300, 120: 0.367}
    got = {}
    for L, w in want.items():
        lam = average_layers(LAYERS_S3, L).conductivity
        mean = quad(lambda z: ground_temperature(0.0, 0.0, rows, z), 0, L,
                    points=[30, 70])[0] / L
        got[L] = mean - Q_S3 / lam * L / 2
    check(all(abs(got[L] - w) <= 6e-4 for L, w in want.items()),
          "mean ground temperature over [0, L] above the linear profile: "
          + " / ".join(f"{got[L]:+.3f}" for L in want) + " K at 50 / 70 / 100 / 120 m")


# ---------------------------------------------------------------------------------------
def soil_readings(m, th, xy, comps, sens, kernel, z_kw):
    from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint

    con = MultiPopSoilConstraint(m, xy, kernel=kernel, **z_kw)
    if comps is None:
        return con.values(th), None
    return con.values_and_jacobian(th, comps, sens=sens)


def check_equal_soils(name, cfg, su):
    from backend.services import multi_system_service as mss

    L = [float(s.length) for s in cfg.systems]
    S = len(su.systems)
    pos = positions_of(su, range(S))
    th = su.time_sec
    mb = builder(su, L)
    base = mb.P
    soil0 = {k: base[k] for k in ("thermal_conductivity_soil", "thermal_diffusivity_soil",
                                  "geothermal_gradient")}
    mb_eq = builder(su, L, own=[dict(soil0) for _ in range(S)],
                    cross={(0, 1): cross_of(soil0)})
    t = time.perf_counter()
    m_old = legacy_model(mb, pos, L)
    t_old = time.perf_counter() - t
    t = time.perf_counter()
    m_new = mb_eq.build(pos, L)
    t_new = time.perf_counter() - t
    T_old, T_new = m_old.outlet(th), m_new.outlet(th)
    check(np.array_equal(T_old, T_new) and m_new.alpha_pq.shape == (S, S),
          f"{name}: equal own and cross soils, outlets equal to the scalar kernel bit for bit "
          f"(build {t_new:.1f} s / {t_old:.1f} s)")
    k1, k2 = int(su.members[0][2]), int(su.members[1][1])
    comps = [("L", 0), ("L", 1), ("pos", k1, 0), ("pos", k2, 1)]
    rows = [sorted({int(np.argmin(T_old[X])), int(np.argmax(T_old[X])), 100}) for X in range(S)]
    a = m_old.outlet_and_jacobian_at(th, comps, rows)
    b = m_new.outlet_and_jacobian_at(th, comps, rows)
    check(np.array_equal(a[0], b[0]) and np.array_equal(a[1], b[1]),
          f"{name}: fluid rows and Jacobian equal bit for bit")
    xy = mss._plant_sensors(su.systems[1], cfg.boundary_sensor_spacing)[:10]
    worst = 0.0
    for kernel in ("separable", "dense"):
        for tag, kw in (("fixed", dict(z_soil=55.0, z_mode="fixed")),
                        ("grid", dict(z_grid=np.linspace(15.0, 90.0, len(xy)), z_mode="grid")),
                        ("argmax", dict(z_mode="argmax"))):
            jac = tag != "argmax"
            xs = xy if tag != "argmax" else xy[:2]
            u0, J0 = soil_readings(m_old, th, xs, comps if jac else None,
                                   m_old._last_sens, kernel, kw)
            u1, J1 = soil_readings(m_new, th, xs, comps if jac else None,
                                   m_new._last_sens, kernel, kw)
            worst = max(worst, float(np.max(np.abs(u0 - u1))))
            if jac:
                worst = max(worst, rel(J1, J0))
    check(worst <= 1e-12, f"{name}: soil values and Jacobians (fixed, grid, argmax; separable "
                          f"and dense) equal within {worst:.1e} (<= 1e-12)")

    # P = 1: the second system alone
    mb1 = builder(su, L, systems=[1])
    mb1_eq = builder(su, L, systems=[1], own=[None, dict(soil0)])
    p1 = positions_of(su, [1])
    T0 = legacy_model(mb1, p1, [L[1]], want_grad=False).outlet(th)
    T1 = mb1_eq.build(p1, [L[1]], want_grad=False).outlet(th)
    check(np.array_equal(T0, T1), f"{name}: one system alone (P = 1), bit for bit")


def check_pair_rules(su, layers, q):
    """ModelBuilder's pair matrices: individual lengths, a missing cross soil, the solvers."""
    L = [float(s.length) for s in su.systems]
    own = [soil_at(layers, q, 120.0), soil_at(layers, q, 50.0)]
    # one system of three populations (individual lengths): its own soil everywhere
    from backend.services import multi_system_service as mss
    from optigeos_v2.multipop.multipop_setup import ModelBuilder

    mem = su.members[1]
    parts = np.array_split(np.arange(len(mem)), 3)
    pop_defs = [dict(members=p, kind=su.systems[1].bhe_type, system=0, L_ref=L[1]) for p in parts]
    sys_defs = [dict(load=su.loads[1], flow_total=float(su.flats[1]["flow_rate_fluid"]),
                     params=mss._system_params(su.flats[1]), soil=own[1])]
    mb = ModelBuilder(base_flat(su), pop_defs, sys_defs, su.time_sec,
                      knobs=dict(mss.KNOBS), flow_convention=su.cfg.flow_convention)
    a, k = np.asarray(mb.ground["alpha"]), np.asarray(mb.ground["ks"])
    check(a.shape == (3, 3) and np.all(a == own[1]["thermal_diffusivity_soil"])
          and np.all(k == own[1]["thermal_conductivity_soil"]),
          "one system of 3 populations: its own soil for every population pair")
    # two systems without a cross soil: arithmetic means of lambda and C
    mb2 = builder(su, L, own=own)
    la, lb = (o["thermal_conductivity_soil"] for o in own)
    ca, cb = (o["thermal_conductivity_soil"] / o["thermal_diffusivity_soil"] for o in own)
    a2, k2 = np.asarray(mb2.ground["alpha"]), np.asarray(mb2.ground["ks"])
    check(abs(k2[0, 1] - 0.5 * (la + lb)) < 1e-15 and k2[0, 1] == k2[1, 0]
          and abs(a2[0, 1] - 0.5 * (la + lb) / (0.5 * (ca + cb))) < 1e-20
          and a2[0, 0] == own[0]["thermal_diffusivity_soil"]
          and a2[1, 1] == own[1]["thermal_diffusivity_soil"],
          "two systems without a cross soil: lambda and C averaged, own soils on the diagonal")
    m = mb2.build(positions_of(su, [0, 1]), L, march=False, want_grad=False)
    check(all(m.pops[p].solver.ks == own[p]["thermal_conductivity_soil"]
              and m.pops[p].solver.alpha == own[p]["thermal_diffusivity_soil"]
              and m.soil_of(p) == (own[p]["thermal_diffusivity_soil"],
                                   own[p]["thermal_conductivity_soil"])
              for p in range(2)),
          "each population's solver (ground term, peak pulse) has its system's own soil")


# ---------------------------------------------------------------------------------------
def check_s3_physics(cfg, su, layers, q):
    from backend.services import multi_system_service as mss

    L = [float(s.length) for s in cfg.systems]
    depths = list(L)            # simulated systems: their borehole lengths
    own = [soil_at(layers, q, d) for d in depths]
    cross = {(0, 1): cross_of(soil_at(layers, q, min(depths)))}
    rows = profile_rows(layers, q)
    th = su.time_sec
    pos = positions_of(su, [0, 1])
    mb = builder(su, L, own=own, cross=cross, profile=rows)
    m = mb.build(pos, L)
    T = m.outlet(th)
    ex = extremes(T, su, [0, 1])
    want = [(9.569, 21.155), (7.792, 25.383)]
    check(all(abs(a - b) <= 0.005 for e, w in zip(ex, want) for a, b in zip(e, w)),
          "S3, own soils (120 / 100 m), cross 100 m, layered ground: outlet "
          + ", ".join(f"{lo:.3f} / {hi:.3f}" for lo, hi in ex) + " degC (9.569 / 21.155, "
          "7.792 / 25.383 +-0.005)")
    alone = []
    for X in (0, 1):
        mbx = builder(su, L, systems=[X], own=own, profile=rows)
        alone.append(extremes(mbx.build(positions_of(su, [X]), [L[X]], want_grad=False)
                              .outlet(th), su, [X])[0])
    d2 = max(abs(a - b) for a, b in zip(ex[1], alone[1]))
    check(d2 <= 0.005, f"S3 system 2 joint against alone: {d2:.4f} K (<= 0.005)")
    far = [su.positions[0] + np.array([2000.0, 0.0]), su.positions[1]]
    m_far = mb.build(np.vstack(far), L, want_grad=False)
    ex_far = extremes(m_far.outlet(th), su, [0, 1])
    d_far = max(abs(a - b) for X in (0, 1) for a, b in zip(ex_far[X], alone[X]))
    check(d_far <= 1e-6, f"S3 system 1 moved 2 km away: both systems equal their models alone "
                         f"within {d_far:.1e} K (<= 1e-6)")
    # the layered ground temperature moves the fluid, not the soil Delta-T
    xy = mss._plant_sensors(su.systems[1], cfg.boundary_sensor_spacing)[:12]
    m_lin = builder(su, L, own=own, cross=cross).build(pos, L, want_grad=False)
    u8 = soil_readings(m, th, xy, None, None, "separable", dict(z_soil=55.0))[0]
    u0 = soil_readings(m_lin, th, xy, None, None, "separable", dict(z_soil=55.0))[0]
    shift = float(np.max(m.outlet(th) - m_lin.outlet(th)))
    check(np.array_equal(u8, u0) and shift > 0.1,
          f"S3: the layered ground temperature raises the outlet (up to {shift:.3f} K) and "
          f"leaves the soil Delta-T bit for bit")
    return mb, m, L, xy


def check_fd(su, mb, m, L, xy):
    """The analytic Jacobian of the two-soil model against central differences."""
    th = su.time_sec
    pos0 = positions_of(su, [0, 1])
    k1, k2 = int(su.members[0][3]), int(su.members[1][2])
    comps = [("L", 0), ("L", 1), ("pos", k1, 0), ("pos", k2, 1)]
    T = m.outlet(th)
    rows = [sorted({int(np.argmin(T[X])), int(np.argmax(T[X])), 4000, 8000}) for X in range(2)]
    _Tr, J = m.outlet_and_jacobian_at(th, comps, rows)
    sens = m._last_sens
    kw = dict(z_soil=55.0, z_mode="fixed")
    Js = {k: soil_readings(m, th, xy, comps, sens, k, kw)[1] for k in ("separable", "dense")}

    def at(Ls, pos):
        mm = mb.build(pos, Ls, want_grad=False)
        TT = mm.outlet(th)
        fl = np.concatenate([TT[X, rows[X]] for X in range(2)])
        return fl, {k: soil_readings(mm, th, xy, None, None, k, kw)[0]
                    for k in ("separable", "dense")}

    h = 1e-2
    worst = {"fluid": 0.0, "separable": 0.0, "dense": 0.0}
    for ic, comp in enumerate(comps):
        if comp[0] == "L":
            Lp, Lm = list(L), list(L)
            Lp[comp[1]] += h
            Lm[comp[1]] -= h
            (fp, sp), (fm, sm) = at(Lp, pos0), at(Lm, pos0)
        else:
            pp, pm = pos0.copy(), pos0.copy()
            pp[comp[1], comp[2]] += h
            pm[comp[1], comp[2]] -= h
            (fp, sp), (fm, sm) = at(L, pp), at(L, pm)
        worst["fluid"] = max(worst["fluid"], rel((fp - fm) / (2 * h), J[:, ic])
                             if np.max(np.abs(J[:, ic])) > 0 else 0.0)
        for k in ("separable", "dense"):
            worst[k] = max(worst[k], rel((sp[k] - sm[k]) / (2 * h), Js[k][:, ic]))
    check(max(worst.values()) <= 1e-5,
          "two soils + layered ground, Jacobian against central differences (L1, L2, x, y): "
          f"fluid {worst['fluid']:.1e}, soil separable {worst['separable']:.1e}, dense "
          f"{worst['dense']:.1e} (<= 1e-5)")
    return comps, sens


def check_sep_dense(su, m, xy, comps, sens):
    th = su.time_sec
    worst_v = worst_j = 0.0
    for tag, kw in (("fixed", dict(z_soil=40.0, z_mode="fixed")),
                    ("grid", dict(z_grid=np.linspace(10.0, 110.0, len(xy)), z_mode="grid")),
                    ("argmax", dict(z_mode="argmax"))):
        xs = xy if tag != "argmax" else xy[::5]
        jac = tag != "argmax"
        us, Js = soil_readings(m, th, xs, comps if jac else None, sens, "separable", kw)
        ud, Jd = soil_readings(m, th, xs, comps if jac else None, sens, "dense", kw)
        worst_v = max(worst_v, float(np.max(np.abs(us - ud))))
        if jac:
            worst_j = max(worst_j, rel(Js, Jd))
    check(worst_v <= 1e-12 and worst_j <= 1e-12,
          f"two soils: sensors separable against dense (fixed, grid, argmax): values "
          f"{worst_v:.1e} K, Jacobian {worst_j:.1e} (<= 1e-12)")


def main():
    run_checks._setup()
    from gui.core import gui_adapter

    t0 = time.perf_counter()
    cfg3, su3, plants3 = setup_of("S3_multi_simulation")
    prof = gui_adapter.soil_profile_of(plants3[0]["states"])
    layers = [tuple(r) for r in prof["layers"]]
    q = float(prof["heat_flow"])
    check(layers == LAYERS_S3 and q == Q_S3,
          f"S3_multi_simulation's layers {layers}, qGEO {q} (the table of this check)")
    check_ground_profile(su3)
    check_equal_soils("S3_multi_simulation", cfg3, su3)
    cfg4, su4, _p4 = setup_of("S4_sim2")
    check_equal_soils("S4_sim2", cfg4, su4)
    del cfg4, su4
    check_pair_rules(su3, layers, q)
    mb, m, L, xy = check_s3_physics(cfg3, su3, layers, q)
    comps, sens = check_fd(su3, mb, m, L, xy)
    check_sep_dense(su3, m, xy, comps, sens)
    print(f"\n{time.perf_counter() - t0:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
