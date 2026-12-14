# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the joint runs of the soil and flow batch (about 2 min).

    python test/checks/system_soil_check.py               # everything
    python test/checks/system_soil_check.py --part rules  # the depth rules and the correction logic (seconds)
    python test/checks/system_soil_check.py --part sim    # the joint simulations
    python test/checks/system_soil_check.py --part opt    # the joint optimizations

``backend.services.multi_system_service`` gives each BHE system of a joint run its own
soil (the layers averaged down to its own depth), the terms between two systems the
layers down to the shallower depth, the ground temperature of the layers, a length
correction of the final state and the fixed-spread variable flow.  The configurations
are built by ``gui_adapter.build_multi_system_config``; the per-system depths
(``SystemSpec.soil_depth``), ``cfg.soil_profile`` and ``geothermal_profile`` are set
here as well, so the check does not depend on the adapter's version of them.  Checked:

* rules: ``run_soil_depths``, ``final_soil_depths`` (each system its own length; the
  deepest for every system without ``soil_depth``; none without a table or with a table
  of one soil), ``system_soil_section``, ``_cross_soils`` (the shallower depth),
  ``_Setup.at_lengths`` (itself when nothing changes, one set-up per depths, the notes
  shared); the joint length correction on made-up final states (no model): each system
  for its own limits (lengthening; shortening only when its limit binds), the same
  percentage for a joint limit, at_max, the evaluation cap of 20 states, a cancel, and
  no correction when neither the soil nor a variable flow changes the final state; the
  live reports end on the result state (reported once more when it was not the last
  check, batch T3);
* S3_multi_simulation with each system's own soil (120 / 100 m), the cross terms down to
  100 m and the layered ground temperature: outlet min / max 9.569 / 21.155 and
  7.792 / 25.383 degC, boundary 0.7861 / 1.0043 K, hull 0.9959 K (+-0.005);
  ``soil_systems`` depths [120, 100] and ``soil_cross`` at 100 m; the legacy
  configuration (no ``soil_depth``, no table, no ``geothermal_profile``) gives the stored
  numbers (9.205276 / 20.790787, 7.519919 / 24.574361) within 1e-9 K; the public
  ``joint_soil_map`` equals the run's own map within 1e-9 K; with a variable flow for
  system 2 that system gets ``flow_rate`` and the note, system 1 stays bit-identical;
* S3_multi_length: system 1 kept at 50 m (one evaluation, "kept"), 2.893 / 37.303 degC,
  boundary and hull 0.524 K, system 2 7.792 / 24.971 degC, no limit broken;
* S3_multi_systemdesign: the legacy configuration ends where the pre-batch service
  ended (its numbers within 1e-9); at that design the length correction with the
  final check's physics gives R(103) = +1.058, R(105) = +0.344, R(106) = -0.0004 K and
  corrects 103 -> 106 m (lengthened, 3 evaluations); the app's configuration (the
  optimizer itself with each system's own soil) ends "lengthened" on the shortest whole
  length that keeps every limit, with no limit broken.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import os
import sys
import tempfile
import time
from types import SimpleNamespace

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
TOL_K = 0.005        # [K] the numbers of the spec (rounded to 3-4 digits)
TOL_LEGACY = 1e-9    # [K] the legacy configuration against the numbers of before
# S3_multi_systemdesign with the legacy configuration (no soil_depth, no table, no
# geothermal_profile): the pre-batch service on this configuration (measured 2026-11-24)
LEGACY_SD = {"lengths": [103.0, 100.0],
             "outlet": [(2.5408717050434007, 39.85429794336403),
                        (7.519981021039882, 24.175665385262903)],
             "boundary": {"1": 1.9947574724251127, "2": 0.6758786323239226,
                          "hull": 1.9895857803746837}}


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def close(a, b, tol):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


# ---------------------------------------------------------------------------------------
#  configurations
# ---------------------------------------------------------------------------------------
def plants_of(name):
    path = os.path.join(ROOT, "test", "stage_checks", name + ".optigeos")
    return run_checks._run_plants(run_checks._load_project(path))


def layered_cfg(name):
    """``(cfg, plants)`` of a stage-check project as the app builds it, with each system's
    own depth, the layer table and the layered ground temperature set here (spec 0.7)."""
    from backend.models.soil_profile import geothermal_profile
    from gui.core import gui_adapter

    plants = plants_of(name)
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    prof = gui_adapter.soil_profile_of(plants[0]["states"])
    cfg.soil_profile = prof
    cfg.soil = dict(cfg.soil)
    rows = geothermal_profile(prof["layers"], prof["heat_flow"]) if prof else None
    if rows is not None:
        cfg.soil["geothermal_profile"] = rows
    for p, s in zip(plants, cfg.systems):
        s.soil_depth = (float(s.length) if p["role"] == "sim"
                        else float(gui_adapter.soil_averaging_depth(p["states"], "opt")))
    return cfg, plants


def legacy_cfg(cfg):
    """``cfg`` as before the soil and flow batch: one soil for all, no table, no
    ``geothermal_profile``, no ``soil_depth``."""
    out = copy.deepcopy(cfg)
    out.soil = dict(out.soil)
    out.soil.pop("geothermal_profile", None)
    out.soil_profile = None
    out.soil_average_depth = None
    for s in out.systems:
        s.soil_depth = None
    return out


# ---------------------------------------------------------------------------------------
#  rules (no model)
# ---------------------------------------------------------------------------------------
def check_rules():
    print("\n--- depth rules, at_lengths ---")
    from backend.services import multi_system_service as mss

    cfg, _plants = layered_cfg("S3_multi_simulation")
    check(mss.run_soil_depths(cfg) == [120.0, 100.0],
          f"run_soil_depths: each system its own depth {mss.run_soil_depths(cfg)}")
    check(mss.final_soil_depths(cfg, [110.0, 100.0]) == [110.0, 100.0],
          "final_soil_depths: each system its own final length")
    leg = copy.deepcopy(cfg)
    for s in leg.systems:
        s.soil_depth = None
    check(mss.final_soil_depths(leg, [110.0, 100.0]) == [110.0, 110.0]
          and mss.run_soil_depths(leg) == [cfg.soil_average_depth] * 2,
          "without soil_depth (legacy): the common depth in the run, the deepest length at the end")
    flat = copy.deepcopy(cfg)
    flat.soil_profile = None
    one = copy.deepcopy(cfg)
    one.soil_profile = {"layers": [[100.0, 2.0, 2.2]], "heat_flow": 0.065}
    check(mss.run_soil_depths(flat) == [None, None] and mss.final_soil_depths(flat, [1, 2]) == [None, None]
          and mss.run_soil_depths(one) == [None, None] and mss._cross_soils(flat, [120, 100]) is None,
          "no table, or a table of one soil: no depths, no cross soil")
    s1 = cfg.systems[1]
    sec = mss.system_soil_section(cfg, s1, 100.0)
    check(mss.system_soil_section(cfg, s1) == cfg.soil
          and sec["thermal_conductivity_soil"].startswith("2.45")
          and sec.get("geothermal_profile") == cfg.soil["geothermal_profile"],
          f"system_soil_section: cfg.soil without a depth, the layers down to 100 m with it "
          f"({sec['thermal_conductivity_soil']})")
    cross = mss._cross_soils(cfg, [120.0, 100.0])
    check(set(cross) == {(0, 1)} and abs(cross[(0, 1)]["thermal_conductivity_soil"] - 2.45) < 1e-12,
          f"_cross_soils: the shallower depth (100 m: λ {cross[(0, 1)]['thermal_conductivity_soil']:.4f})")

    su = mss._Setup(cfg, [s.positions for s in cfg.systems])
    own = [d["thermal_conductivity_soil"] for d in su.own_soil]
    check(abs(own[0] - 2.6083333333) < 1e-9 and abs(own[1] - 2.45) < 1e-12
          and su.base.get("geothermal_profile") == cfg.soil["geothermal_profile"],
          f"_Setup: own soils λ {own[0]:.4f} / {own[1]:.4f}, the site's ground profile in the base")
    check(su.at_lengths([120.0, 100.0]) is su, "at_lengths at the run's depths: the set-up itself")
    a = su.at_lengths([110.0, 100.0])
    check(a is not su and a is su.at_lengths([110.0, 100.0]) and a.notes is su.notes
          and a.loads is su.loads and a.soil_depths == [110.0, 100.0]
          and a.cross_soil == su.cross_soil and a.own_soil[1] == su.own_soil[1],
          "at_lengths at 110 / 100 m: a new set-up (cached; notes and loads shared; the cross "
          "soil stays at 100 m)")
    sl = mss._Setup(legacy_cfg(cfg), [s.positions for s in cfg.systems])
    check(sl.at_lengths([110.0, 100.0]) is sl and sl.cross_soil is None and sl.soil_systems() is None,
          "legacy: at_lengths is the set-up itself, no cross soil, no soil_systems")


class _States:
    """A made-up ``_joint_state`` (no model): own residuals and the joint residual as
    functions of the lengths, cached and reported as the service does."""

    def __init__(self, mss, own, joint, *, soil=True, flow=(), names=()):
        self.mss, self.own, self.joint = mss, own, joint
        self.soil, self.flow, self.names = soil, set(flow), list(names)
        self.other = object()

    def __call__(self, ctx, lengths):
        mss = self.mss
        lengths = [float(v) for v in lengths]
        key = tuple(round(v, 6) for v in lengths)
        state = ctx.states.get(key)
        if state is not None:
            return state
        rows = [{"length": L, "t_out_min": 1.0, "t_out_max": 30.0, "soil_dt": 1.0} for L in lengths]
        state = mss._JointState(
            lengths=lengths, setup=self.other if self.soil else ctx.setup, model=None,
            plants=[], boundary={}, check={},
            own={X: float(f(lengths)) for X, f in self.own.items()},
            joint=float(self.joint(lengths)),
            joint_parts={"hull": None, "systems": list(self.names)}, flow_notes=[],
            flow_applied=set(self.flow), z=0.0, values={"systems": rows})
        ctx.states[key] = state
        if ctx.report:
            ctx.new_states += 1
            mss._report_state(ctx, state)
        return state


def _context(mss, *, round_length=1.0, last=None, should_cancel=None, active=(0, 1)):
    from backend.callbacks.progress import OptimizationCallback

    con = {"T_min": K0 - 3.0, "T_max": K0 + 40.0, "Delta_T_max_border": 2.0,
           "L_min": 50.0, "L_max": 150.0}
    systems = [SimpleNamespace(index=i + 1, name=f"BHE system {i + 1}", round_length=round_length)
               for i in range(3)]
    cb = OptimizationCallback(should_cancel=should_cancel)
    cb.last_systems = last
    return mss._JointContext(
        cfg=None, setup=object(), systems=systems, active=list(active), first=0,
        l_start=[100.0, 80.0, 90.0],
        pos_final=np.zeros((3, 2)), con=[dict(con) for _ in systems],
        fluid_bounds={0: None, 1: None, 2: None}, soil1={}, soil2=None, z_mode="moving",
        z_soil=None, callback=cb, should_cancel=None, final=True)


def check_correction_logic():
    print("\n--- joint length correction (made-up final states) ---")
    from backend.services import multi_system_service as mss

    real = mss._joint_state
    near = {"t_out_min": 1.0, "t_out_max": 39.95}     # within BIND_TOL_K of T_max: binds
    far = {"t_out_min": 1.0, "t_out_max": 35.0}
    try:
        # own limits both ways: system 1 lengthens, system 2 (binding) shortens
        mss._joint_state = _States(mss, {0: lambda L: 0.3 * (103.4 - L[0]),
                                         1: lambda L: 0.3 * (77.6 - L[1])}, lambda L: -1.0)
        ctx = _context(mss, last=[near, near, far])
        L, _st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        rows = info["systems"]
        check(L == [104.0, 78.0, 90.0] and info["status"] == "changed" and info["basis"] == ["soil"]
              and [r["status"] for r in rows] == ["lengthened", "shortened"]
              and [r["reason"] for r in rows] == ["own", "own"]
              and [r["below"] for r in rows] == [103.0, 77.0] and info["joint"] is None
              and info["evaluations"] == 5 and ctx.callback.n_correction == 6,
              f"own limits: 100 -> 104 m (lengthened), 80 -> 78 m (shortened, binds), below "
              f"{[r['below'] for r in rows]}, {info['evaluations']} evaluations (6 reports: "
              f"the result is reported again at the end)")
        ctx = _context(mss, last=[near, far, far])
        L, _st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        check(L == [104.0, 80.0, 90.0] and info["systems"][1]["status"] == "kept",
              "a system whose limit does not bind is not shortened")

        # a joint limit (a simulated system's fluid limit): the same percentage
        mss._joint_state = _States(
            mss, {0: lambda L: -1.0, 1: lambda L: -1.0},
            lambda L: 0.5 - 0.05 * ((L[0] - 100.0) + (L[1] - 80.0)), names=["BHE system 3"])
        ctx = _context(mss, last=[far, far, far])
        L, _st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        joint = info["joint"] or {}
        check(L == [106.0, 85.0, 90.0] and joint.get("status") == "lengthened"
              and abs(joint.get("percent", 0.0) - 6.0) < 1e-9 and joint.get("systems") == ["BHE system 3"]
              and [r["reason"] for r in info["systems"]] == ["joint", "joint"],
              f"joint limit: +{joint.get('percent', 0):.1f} % for every optimized system "
              f"({L[0]:g} / {L[1]:g} m), reason 'joint'")
        mss._joint_state = _States(mss, {0: lambda L: -1.0, 1: lambda L: -1.0}, lambda L: 1.0)
        ctx = _context(mss, last=[far, far, far])
        L, _st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        check(info["status"] == "at_max" and (info["joint"] or {}).get("status") == "at_max"
              and L[0] == 150.0 and info["systems"][0]["status"] == "at_max",
              f"joint limit never kept: at_max with the longest system at L_max ({L[0]:g} / {L[1]:g} m)")

        # the cap: three optimized systems, a step in R at 149.95 m on a 0.1 m grid (7 new
        # states each); the third search stops when the 20 states are used up
        step = {X: (lambda L, X=X: 1.0 if L[X] < 149.95 else -1.0) for X in range(3)}
        mss._joint_state = _States(mss, step, lambda L: -1.0)
        ctx = _context(mss, round_length=None, last=[far, far, far], active=[0, 1, 2])
        L, _st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        check(info["status"] == "max_evals" and ctx.new_states == 20 and info["evaluations"] == 21
              and L == [150.0, 150.0, 150.0],
              f"the cap: max_evals after {ctx.new_states} new states (at most 20), the shortest "
              f"good lengths found ({L[0]:g} / {L[1]:g} / {L[2]:g} m)")

        # a cancel during the correction: the optimizer's lengths, the run cancelled
        calls = []
        mss._joint_state = _States(mss, {0: lambda L: 0.3 * (103.4 - L[0]),
                                         1: lambda L: -1.0}, lambda L: -1.0)
        ctx = _context(mss, last=[far, far, far],
                       should_cancel=lambda: calls.append(1) or len(calls) >= 3)
        L, st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        check(info["status"] == "cancelled" and L == [100.0, 80.0, 90.0] and ctx.callback.cancelled
              and st.lengths == [100.0, 80.0, 90.0],
              "a cancel: status cancelled, the optimizer's lengths, the run cancelled")

        # no correction without a soil change or a variable flow of a constrained system
        mss._joint_state = _States(mss, {0: lambda L: 1.0, 1: lambda L: 1.0}, lambda L: 1.0,
                                   soil=False)
        ctx = _context(mss, last=[far, far, far])
        L, _st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        check(info is None and L == [100.0, 80.0, 90.0] and ctx.callback.n_correction == 0,
              "the final state has the optimization's soil and no variable flow: no correction")
        mss._joint_state = _States(mss, {0: lambda L: 0.3 * (103.4 - L[0]), 1: lambda L: -1.0},
                                   lambda L: -1.0, soil=False, flow={0})
        ctx = _context(mss, last=[far, far, far])
        L, _st, info = mss._correct_joint_lengths(ctx, [100.0, 80.0, 90.0])
        check(info is not None and info["basis"] == ["flow"] and L[0] == 104.0,
              "a variable flow of an optimized system alone: the correction runs (basis flow)")
    finally:
        mss._joint_state = real


# ---------------------------------------------------------------------------------------
#  joint simulations
# ---------------------------------------------------------------------------------------
def outlets(res):
    return [(r.min_mean_fluid_temperature, r.max_mean_fluid_temperature) for r in res.systems]


def check_simulations():
    print("\n--- S3_multi_simulation (each system its own soil, the layered ground) ---")
    from backend.services import multi_system_service as mss

    cfg, _plants = layered_cfg("S3_multi_simulation")
    t = time.perf_counter()
    res = mss.run_multi(cfg)
    t_run = time.perf_counter() - t
    out, bd = outlets(res), res.metadata["boundary"]
    want = [(9.569, 21.155), (7.792, 25.383)]
    check(all(close(a, b, TOL_K) and close(c, d, TOL_K) for (a, c), (b, d) in zip(out, want)),
          "outlet min / max " + ", ".join(f"{lo:.3f} / {hi:.3f}" for lo, hi in out)
          + f" degC (spec 9.569 / 21.155, 7.792 / 25.383; {t_run:.0f} s with the map)")
    check(close(bd.get("1"), 0.7861, TOL_K) and close(bd.get("2"), 1.0043, TOL_K)
          and close(bd.get("hull"), 0.9959, TOL_K),
          f"boundary {bd.get('1'):.4f} / {bd.get('2'):.4f} K, hull {bd.get('hull'):.4f} K "
          f"(spec 0.7861 / 1.0043 / 0.9959)")
    systems, cross = res.metadata.get("soil_systems") or [], res.metadata.get("soil_cross") or []
    check([d["depth"] for d in systems] == [120.0, 100.0] and len(cross) == 1
          and cross[0]["depth"] == 100.0 and cross[0]["indices"] == [1, 2],
          f"soil_systems depths {[d['depth'] for d in systems]}, soil_cross at "
          f"{[c['depth'] for c in cross]} m")
    avg = [(r.metadata.get("soil_average") or {}).get("depth") for r in res.systems]
    flows = [(r.metadata.get("flow") or {}).get("mode") for r in res.systems]
    check(avg == [120.0, 100.0] and flows == ["constant", "constant"],
          f"each result: soil_average depth {avg}, metadata['flow'] mode {flows}")
    laminar = [n for n in res.metadata["notes"] if "Laminar flow" in n]
    check(len(laminar) == 1 and laminar[0].startswith(f"{cfg.systems[0].name}: "),
          "the laminar note of system 1 (Re 2126 per pipe), with its name")

    sf = res.soil_field
    t = time.perf_counter()
    again = mss.joint_soil_map(cfg, [s.positions for s in cfg.systems],
                               [float(s.length) for s in cfg.systems], res.metadata["z_soil"],
                               optimized=False)
    diff = float(np.nanmax(np.abs(again.temp_grid - sf.temp_grid)))
    check(diff <= 1e-9 and again.t_soil_base == sf.t_soil_base
          and np.array_equal(np.isnan(again.temp_grid), np.isnan(sf.temp_grid)),
          f"joint_soil_map equals the run's map (max |dT| {diff:.1e} K, "
          f"{time.perf_counter() - t:.1f} s)")

    leg = legacy_cfg(cfg)
    leg.compute_soil_field = False
    r0 = mss.run_multi(leg)
    stored = [(9.205276, 20.790787), (7.519919, 24.574361)]
    exact = [(9.205275894664396, 20.79078654199185), (7.5199186049662785, 24.574360953922792)]
    o0 = outlets(r0)
    check(all(close(a, b, TOL_LEGACY) and close(c, d, TOL_LEGACY) for (a, c), (b, d) in zip(o0, exact))
          and all(close(a, b, 5e-7) and close(c, d, 5e-7) for (a, c), (b, d) in zip(o0, stored))
          and r0.metadata.get("soil_systems") is None and r0.metadata.get("soil_cross") is None,
          "legacy configuration: " + ", ".join(f"{lo:.6f} / {hi:.6f}" for lo, hi in o0)
          + " degC (the numbers of before within 1e-9 K)")

    var = copy.deepcopy(cfg)
    var.compute_soil_field = False
    fc = var.systems[1].flow_control
    var.systems[1].flow_control = dataclasses.replace(fc, variable=True)
    t = time.perf_counter()
    rv = mss.run_multi(var)
    t_var = time.perf_counter() - t
    a, b = res.systems[0], rv.systems[0]
    p2 = rv.systems[1]
    info = p2.metadata.get("flow") or {}
    a2 = res.systems[1]
    w0, w1 = rv.systems[1].metadata["window"]
    pump = np.asarray(p2.flow_rate, float) if p2.flow_rate is not None else None
    check(np.array_equal(a.outlet_temperature, b.outlet_temperature, equal_nan=True)
          and np.array_equal(a.inlet_temperature, b.inlet_temperature, equal_nan=True)
          and b.flow_rate is None,
          "variable flow of system 2: system 1 bit-identical to the constant run")
    check(pump is not None and pump.size == len(rv.time_years) and info.get("mode") == "variable"
          and info.get("classes", 0) > 0 and 0.0 < info.get("pump_on_share", 0.0) < 1.0
          and not np.array_equal(a2.outlet_temperature, p2.outlet_temperature, equal_nan=True)
          and np.all(pump[:w0] == 0.0) and np.all(pump[w1:] == 0.0),
          f"system 2: flow_rate set (pump off outside its years), mode variable, "
          f"{info.get('classes')} classes, pump on {info.get('pump_on_share', 0):.1%} "
          f"({t_var:.0f} s)")
    notes = [n for n in rv.metadata["notes"] if n.startswith(f"{cfg.systems[1].name}: Variable flow")]
    check(len(notes) == 1, "system 2: the variable-flow note (N2), with its name")


# ---------------------------------------------------------------------------------------
#  joint optimizations
# ---------------------------------------------------------------------------------------
def readings_of(res):
    sim = res.metadata["simulation"]
    return [(d["length"], r.min_mean_fluid_temperature, r.max_mean_fluid_temperature, d["soil_dt"])
            for d, r in zip(res.metadata["systems"], sim.systems)]


def check_optimizations():
    print("\n--- S3_multi_length ---")
    from backend.services import multi_system_service as mss

    cfg, _plants = layered_cfg("S3_multi_length")
    cfg.compute_soil_field = False
    t = time.perf_counter()
    res = mss.run_multi(cfg)
    rows = readings_of(res)
    lc = res.metadata.get("length_correction") or {}
    s1 = (lc.get("systems") or [{}])[0]
    (L1, lo1, hi1, sd1), (L2, lo2, hi2, _sd2) = rows
    check(L1 == 50.0 and lc.get("status") == "kept" and s1.get("status") == "kept"
          and lc.get("evaluations") == 1 and not res.metadata["violations"],
          f"system 1 kept at {L1:g} m (correction {lc.get('status')}, {lc.get('evaluations')} "
          f"evaluation), limits kept ({time.perf_counter() - t:.0f} s)")
    check(close(lo1, 2.893, TOL_K) and close(hi1, 37.303, TOL_K) and close(sd1, 0.524, TOL_K)
          and close(res.metadata["hull_dt"], 0.524, TOL_K)
          and close(lo2, 7.792, TOL_K) and close(hi2, 24.971, TOL_K),
          f"system 1 {lo1:.3f} / {hi1:.3f} degC, boundary {sd1:.4f} K, hull "
          f"{res.metadata['hull_dt']:.4f} K; system 2 {lo2:.3f} / {hi2:.3f} degC "
          f"(spec 2.893 / 37.303, 0.524, 0.524; 7.792 / 24.971)")
    avg = (res.metadata.get("soil_averaging") or {}).get("systems") or []
    check(len(avg) == 1 and avg[0]["optimization"]["depth"] == 120.0 and avg[0]["final"]["depth"] == 50.0
          and res.metadata.get("final_check_warning") is None,
          "soil_averaging per optimized system (120 m -> 50 m), no final-check warning")

    print("\n--- S3_multi_systemdesign ---")
    cfg, _plants = layered_cfg("S3_multi_systemdesign")
    cfg.compute_soil_field = False
    leg = legacy_cfg(cfg)
    t = time.perf_counter()
    r0 = mss.run_multi(leg)
    sim0 = r0.metadata["simulation"]
    lengths0 = [float(s.length) for s in sim0.systems]
    o0 = outlets(sim0)
    bd0 = sim0.metadata["boundary"]
    check(lengths0 == LEGACY_SD["lengths"] and r0.metadata.get("length_correction") is None
          and all(close(a, b, TOL_LEGACY) and close(c, d, TOL_LEGACY)
                  for (a, c), (b, d) in zip(o0, LEGACY_SD["outlet"]))
          and all(close(bd0.get(k), v, TOL_LEGACY) for k, v in LEGACY_SD["boundary"].items()),
          f"legacy configuration: {lengths0} m, the pre-batch service's numbers within 1e-9 "
          f"({time.perf_counter() - t:.0f} s)")

    # the spec's numbers: the length correction at that design (today's positions)
    from backend.callbacks.progress import OptimizationCallback

    positions = [np.asarray(s.positions, float) for s in sim0.systems]
    setup = mss._Setup(cfg, positions)
    con = setup.con
    bound = cfg.hull_dt_max if cfg.hull_dt_max is not None else min(c["Delta_T_max_border"] for c in con)
    ctx = mss._JointContext(
        cfg=cfg, setup=setup, systems=list(cfg.systems), active=[0], first=0,
        l_start=mss._start_lengths(cfg.systems, con), pos_final=np.vstack(positions), con=con,
        fluid_bounds={0: None, 1: None}, soil1={0: {"bound": con[0]["Delta_T_max_border"]}},
        soil2={"bound": float(bound)}, z_mode="moving", z_soil=None,
        callback=OptimizationCallback(), should_cancel=None, final=True)
    t = time.perf_counter()
    L, state, info = mss._correct_joint_lengths(ctx, lengths0)
    R = {round(k[0]): s.own[0] for k, s in ctx.states.items()}
    want = {103: 1.058, 105: 0.344, 106: -0.0004}
    check(all(close(R.get(k), v, TOL_K) for k, v in want.items()),
          "R(103) / R(105) / R(106) = " + " / ".join(f"{R.get(k, float('nan')):+.4f}" for k in want)
          + " K (spec +1.058 / +0.344 / -0.0004)")
    row = (info or {}).get("systems", [{}])[0]
    check(L[0] == 106.0 and row.get("status") == "lengthened" and info.get("evaluations") == 3
          and row.get("below") == 105.0,
          f"corrected 103 -> {L[0]:g} m ({row.get('status')}, {(info or {}).get('evaluations')} "
          f"evaluations, below {row.get('below')}; {time.perf_counter() - t:.0f} s)")

    # the app's configuration: the optimizer itself runs with each system's own soil and
    # the layered ground temperature.  The spec's 106 +- 1 m holds at the design above (the
    # pre-batch positions); here the optimizer (10 iterations, not converged) ends on
    # another layout -- the layered ground temperature alone moves it to 103.09 m with
    # soil 2.087 K -- so only the rule is checked: lengthened to the shortest whole length
    # that keeps every limit (110 m on 2026-11-24, the soil limit binding)
    t = time.perf_counter()
    res = mss.run_multi(cfg)
    lc = res.metadata.get("length_correction") or {}
    row = (lc.get("systems") or [{}])[0]
    L1, lo1, hi1, sd1 = readings_of(res)[0]
    check(row.get("status") == "lengthened" and not res.metadata["violations"]
          and row.get("below") == L1 - 1.0 and row.get("to") == L1,
          f"the app's configuration: {row.get('from')} -> {L1:g} m (lengthened; {L1 - 1:g} m breaks "
          f"a limit), T_max {hi1:.3f} degC, boundary {sd1:.4f} K, hull "
          f"{res.metadata['hull_dt']:.4f} K, no limit broken ({time.perf_counter() - t:.0f} s)")
    notes = res.metadata["notes"]
    check(any("length corrected for the soil averaged down to the final length" in n for n in notes)
          and res.metadata.get("final_check_warning") is None,
          "the correction note, no final-check warning")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", choices=("rules", "sim", "opt"), default=None)
    args = ap.parse_args()
    run_checks._setup()
    t0 = time.perf_counter()
    if args.part in (None, "rules"):
        check_rules()
        check_correction_logic()
    if args.part in (None, "sim"):
        check_simulations()
    if args.part in (None, "opt"):
        check_optimizations()
    print(f"\n{time.perf_counter() - t0:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
