# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the fixed-spread variable flow (the soil and flow batch).

    python test/checks/flow_mode_check.py                       # every part
    python test/checks/flow_mode_check.py --part sim            # 1-8, about 2 min
    python test/checks/flow_mode_check.py --part joint,final    # 9-10, a few minutes

With a variable flow (``backend.models.flow.FlowControl``) the pump holds a fixed spread
every hour: the simulation service runs at the constant design flow and adds the
quasi-steady flow correction of ``backend.services.flow_control``; hours without a ground
load are pump off and do not count for the limits.  Most checks use system 1 of
``test/Beispielprojekt.optigeos`` with the hourly test profile
``test/01_Simulation/demand_hourly.csv`` (fixed spread 3 K, no map).

--part sim (the simulation service):

1. Minimum flow 100 %: no flow class, the series bit-identical to the constant run.
2. A project saved before the batch (fixed spread 3 K, no new keys): 12.257 kg/s, no
   variable flow.
3. 10 years, 3 / 3 K, minimum 10 %: 11 flow classes and 6 resistance sets; pump on 56.1 %,
   at the minimum 30.9 %, laminar 96.6 % of the pump-on hours; against the constant run
   outlet min -0.07 K, max +0.32 K, inlet min -1.77 K, max +0.37 K (+-0.02 K); the spread
   on pump-on hours at most 3 K; the correction within 0.02 K of a finer node rule (ratio
   1.1 instead of 1.5).
4. Pump-off hours: flow 0, inlet = outlet = the outlet of the constant run; the outlet
   min / max and the limit check count the pump-on hours only.
5. 1 year, heating 3 K / cooling 4 K: |T_out - T_in| is the spread of the hour within
   1e-9 K on every pump-on hour between the minimum and the design flow; the run folder
   has flow_rate.csv, "flow_control" in its configuration and the flow mode in its summary.
6. S5_monthly_peaks (monthly values with peaks): the constant flow with note N3,
   flow_rate None, the series and the peaks bit-identical to the run without it.
7. Laminar warning: N5 at Re 2126 (1.2 m3/h per BHE, 2U glycol), none with the template BHE,
   fluid and flow (0.414 kg/s per BHE, Re 3005; the configuration with the template's BHE and
   fluid sections, as a BHE window never saved ran before the run set-up refused it, batch
   P2).
8. The stored result (``result_record``, through JSON): flow, key figures and
   ``metadata["flow"]``; the run log: the flow line, the pump-on inlet, the "corr" lines
   of the length correction and its metadata.

--part joint (the joint service, after the multi agent's part of the batch):

9. S3_multi_simulation with system 2 on a variable flow: system 2 gets ``flow_rate``;
   system 1 and the boundary readings stay bit-identical.

--part final (the optimization service, after the opt agent's part of the batch):

10. ``final_simulation_config`` passes ``flow_control``; an optimization with a variable
    flow simulates its final layout with it, ``attach_final_simulation`` adds each flow note
    once (also when applied again), and ``with_simulated_readings`` / ``with_simulated_outlet``
    ignore pump-off hours.

The numbers of 3 were measured before the layered ground temperature; the checks compare
the variable with the constant run by differences, which it hardly moves.
Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain °, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)

EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
HOURLY = os.path.join(ROOT, "test", "01_Simulation", "demand_hourly.csv")
STAGE = os.path.join(ROOT, "test", "stage_checks")
YEARS = 10
TOL_DIFF_K = 0.02         # the changes against the constant run (spec numbers before item 8)
TOL_REF_K = 0.02          # the flow correction against a finer node rule
REF_RATIO = 1.1           # the finer node rule (the service: 1.5)
TOL_SPREAD_K = 1e-9
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def _arr(x):
    return np.asarray(x, dtype=float).ravel()


# --- configurations -------------------------------------------------------------------------
def example_states(thermo="spread"):
    """System 1 of the example project with the hourly test profile, no map.  ``thermo``:
    "spread" (fixed spread 3 K, saved before the batch: no new keys) or "project" (as stored:
    1.2 m3/h per BHE); the template BHE, fluid and flow: :func:`template_config`."""
    proj = json.load(open(EXAMPLE, encoding="utf-8"))
    st = copy.deepcopy(proj["arrays"]["1"])
    st["demand"]["profile_path"] = HOURLY
    st["demand"]["profile_values"] = np.loadtxt(HOURLY).tolist()
    st.setdefault("simparams", {})["compute_soil_field"] = False
    if thermo == "spread":
        st["ews"]["thermo"] = {"flow_option": "fest_spreizung", "spreizung": "3",
                               "volumenstrom": ""}
    return st


def example_config(years, thermo="spread"):
    from gui.core import gui_adapter

    if thermo == "template":
        return template_config(years)
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, example_states(thermo), years=years, name="FC")
    return cfg


def template_config(years):
    """System 1 with the template BHE, fluid and flow (no BHE form at all, as systems 2 and 3
    of the stage-check projects): what such a run calculated before batch P2, whose set-up
    refuses a BHE window that was never saved (decision 17a extended).  The "project"
    configuration with the template's ``bhe`` and ``fluid`` sections (its borehole length
    kept), the template's flow per borehole (``flow_rate_from_state({}, nb)``) and the BHE
    type of no BHE window (``_bhe_model_type({})``), as the never-saved path set them."""
    from gui.core import gui_adapter

    cfg = example_config(years, "project")
    template = copy.deepcopy(gui_adapter.default_parameters())
    bhe = dict(template["bhe"], length=cfg.parameters["bhe"]["length"])
    bhe_type = gui_adapter._bhe_model_type({})  # pylint: disable=protected-access
    if bhe_type == "2U":
        bhe["flow_configuration_2U"] = gui_adapter.flow_configuration_2U({})
    nb = len(np.asarray(cfg.positions).reshape(-1, 2))
    flow, _note = gui_adapter.flow_rate_from_state({}, nb)
    cfg.parameters["bhe"] = bhe
    cfg.parameters["fluid"] = dict(template["fluid"], flow_rate_fluid=f"{flow} kg/s")
    cfg.bhe_type = bhe_type
    return cfg


def flat_of(cfg):
    from backend.adapters import params_builder

    flat = params_builder.flatten_parameters(cfg.parameters)
    flat["number_of_boreholes"] = len(np.asarray(cfg.positions).reshape(-1, 2))
    return flat


def with_flow(cfg, heat, cool, variable=True, min_fraction=0.10):
    from backend.models.flow import FlowControl

    out = copy.copy(cfg)
    out.flow_control = FlowControl(float(heat), float(cool), variable, float(min_fraction))
    return out


def simulate(cfg, **kwargs):
    from backend.services.simulation_service import run_simulation

    t = time.perf_counter()
    res = run_simulation(cfg, **kwargs)
    return res, time.perf_counter() - t


# --- part sim -------------------------------------------------------------------------------
def check_sim():
    from backend.services import flow_control as fcm

    cfg = example_config(YEARS)
    flat = flat_of(cfg)
    m_d = float(flat["flow_rate_fluid"])
    cp = float(flat["specific_heat_capacity_fluid"])
    nb = int(flat["number_of_boreholes"])
    q = cfg.build_full_demand()
    profile = flat.get("geothermal_profile")
    print(f"      example system 1: {nb} BHEs x {flat['length']:g} m, {cfg.bhe_type}, "
          f"{YEARS} years, {q.size} steps, design flow {m_d:.4f} kg/s; layered ground temperature "
          f"{'on' if profile is not None else 'off'}", flush=True)

    # 2. a project saved before the batch
    fc0 = cfg.flow_control
    check(abs(m_d - 12.257) < 5e-4 and (fc0 is None or not fc0.variable),
          f"2. fixed spread 3 K without the new keys: {m_d:.4f} kg/s (spec 12.257), "
          f"flow control {fc0.to_dict() if fc0 is not None else None}")

    const, t_const = simulate(cfg)
    meta_c = const.metadata.get("flow") or {}
    check(const.flow_rate is None and meta_c.get("mode") == "constant"
          and abs(float(meta_c.get("design_kg_s") or 0.0) - m_d) == 0.0,
          f"   constant run ({t_const:.1f} s): flow_rate None, metadata flow mode "
          f"{meta_c.get('mode')!r}, design {meta_c.get('design_kg_s')} kg/s")

    # 1. minimum flow 100 %: the identity
    ident, _t = simulate(with_flow(cfg, 3.0, 3.0, True, 1.0))
    mi = ident.metadata.get("flow") or {}
    check(mi.get("mode") == "variable" and mi.get("classes") == 0
          and np.array_equal(ident.outlet_temperature, const.outlet_temperature)
          and np.array_equal(ident.inlet_temperature, const.inlet_temperature),
          f"1. minimum flow 100 %: {mi.get('classes')} flow classes, outlet and inlet "
          "bit-identical to the constant run")

    # 3. the variable flow, 3 / 3 K, 10 %
    vcfg = with_flow(cfg, 3.0, 3.0, True, 0.10)
    vcfg.check_limits = True
    var, t_var = simulate(vcfg)
    mv = var.metadata.get("flow") or {}
    flow = var.flow_rate
    on = None if flow is None else _arr(flow) > 0.0
    check(flow is not None and mv.get("mode") == "variable" and mv.get("classes") == 11
          and mv.get("resistance_sets") == 6,
          f"3. variable flow ({t_var:.1f} s, {t_var - t_const:+.1f} s against the constant run): "
          f"{mv.get('classes')} flow classes (spec 11), {mv.get('resistance_sets')} resistance "
          f"sets (spec 6), correction {mv.get('seconds') or 0.0:.1f} s")
    if flow is None:
        return
    shares = (mv.get("pump_on_share"), mv.get("at_min_share"), mv.get("laminar_share"))
    check(all(s is not None for s in shares)
          and abs(shares[0] - 0.561) < 5e-4 and abs(shares[1] - 0.309) < 5e-4
          and abs(shares[2] - 0.966) < 5e-4,
          "3. pump on {:.1%} (spec 56.1 %), at the minimum {:.1%} (spec 30.9 %), laminar "
          "{:.1%} (spec 96.6 %) of the pump-on hours".format(*[s or 0.0 for s in shares]))
    diffs = {
        "outlet min": (var.min_outlet_series - const.min_outlet_series, -0.07),
        "outlet max": (var.max_outlet_series - const.max_outlet_series, +0.32),
        "inlet min": (var.min_inlet_series - const.min_inlet_series, -1.77),
        "inlet max": (var.max_inlet_series - const.max_inlet_series, +0.37),
    }
    check(all(abs(d - spec) <= TOL_DIFF_K for d, spec in diffs.values()),
          "3. against the constant run: " + ", ".join(
              f"{k} {d:+.3f} K (spec {spec:+.2f})" for k, (d, spec) in diffs.items())
          + f"; constant {const.min_outlet_series:.3f} .. {const.max_outlet_series:.3f} °C, "
            f"variable {var.min_outlet_series:.3f} .. {var.max_outlet_series:.3f} °C")
    t_out, t_in = _arr(var.outlet_temperature), _arr(var.inlet_temperature)
    spread = np.abs(t_out - t_in)[on]
    check(float(spread.max()) <= 3.0 + TOL_SPREAD_K,
          f"3. spread on the pump-on hours at most {float(spread.max()):.12f} K (<= 3 K + 1e-9)")

    # the correction against a finer node rule
    delta = (t_out - _arr(const.outlet_temperature))[on]
    orig = fcm.flow_nodes
    fcm.flow_nodes = lambda *a, **k: orig(*a, **dict(k, ratio=REF_RATIO))
    try:
        t = time.perf_counter()
        ref, stats = fcm.variable_flow_delta(flat, np.asarray(cfg.positions, float), q,
                                             cfg.build_time_seconds(q.size), cfg.bhe_type,
                                             flow, float(flat["length"]))
        t_ref = time.perf_counter() - t
    finally:
        fcm.flow_nodes = orig
    err = np.abs(delta - _arr(ref)[on])
    check(float(err.max()) <= TOL_REF_K,
          f"3. correction against {stats['classes']} classes at ratio {REF_RATIO} ({t_ref:.0f} s): "
          f"max {err.max():.4f} K, mean {err.mean():.5f} K (<= {TOL_REF_K} K)")

    # 4. pump-off hours
    off = ~on
    c_out = _arr(const.outlet_temperature)
    readings = var.metadata.get("final_readings") or {}
    check(off.any() and np.all(_arr(flow)[off] == 0.0)
          and np.array_equal(t_out[off], c_out[off]) and np.array_equal(t_in[off], t_out[off]),
          f"4. {int(off.sum())} pump-off hours: flow 0, inlet = outlet = the constant run's outlet")
    check(var.min_outlet_series == float(t_out[on].min())
          and var.max_outlet_series == float(t_out[on].max())
          and var.min_inlet_series == float(t_in[on].min())
          and var.max_inlet_series == float(t_in[on].max()),
          f"4. outlet {var.min_outlet_series:.3f} .. {var.max_outlet_series:.3f} °C and inlet "
          f"{var.min_inlet_series:.3f} .. {var.max_inlet_series:.3f} °C over the pump-on hours "
          f"(all hours: outlet {t_out.min():.3f} .. {t_out.max():.3f}, inlet {t_in.min():.3f} .. "
          f"{t_in.max():.3f})")
    if "t_out_min" in readings:
        check(readings["t_out_min"] == var.min_mean_fluid_temperature
              and readings["t_out_max"] == var.max_mean_fluid_temperature,
              f"4. limit check of the simulation over the pump-on hours: {readings}")
    else:
        print("      (4. the example has no fluid limits: the limit check is not compared)")

    # 5. separate spreads, the run folder
    check_spreads()

    # 6. a monthly profile
    check_monthly()

    # 7. laminar warning
    check_laminar()

    # 8. the stored result and the run log
    check_record(var, const)


def check_spreads():
    from backend.io.run_store import RunStore

    cfg = with_flow(example_config(1), 3.0, 4.0, True, 0.10)
    flat = flat_of(cfg)
    m_d = float(flat["flow_rate_fluid"])
    q = cfg.build_full_demand()
    folder = tempfile.mkdtemp(prefix="flow_mode_check_")
    try:
        res, t = simulate(cfg, run_store=RunStore(folder))
        m = _arr(res.flow_rate)
        t_out, t_in = _arr(res.outlet_temperature), _arr(res.inlet_temperature)
        mid = (m > 0.10 * m_d * (1 + 1e-9)) & (m < m_d * (1 - 1e-9))
        heat, cool = mid & (q > 0), mid & (q < 0)
        e_h = np.abs((t_out - t_in)[heat] - 3.0)
        e_c = np.abs((t_in - t_out)[cool] - 4.0)
        check(heat.any() and cool.any() and float(e_h.max()) <= TOL_SPREAD_K
              and float(e_c.max()) <= TOL_SPREAD_K,
              f"5. 1 year, 3 / 4 K ({t:.1f} s): spread in {int(heat.sum())} heating hours within "
              f"{e_h.max():.1e} K of 3 K, in {int(cool.sum())} cooling hours within "
              f"{e_c.max():.1e} K of 4 K")
        runs = [os.path.join(folder, d) for d in os.listdir(folder)]
        run_dir = runs[0] if len(runs) == 1 else None
        csv = os.path.join(run_dir, "flow_rate.csv") if run_dir else None
        stored = np.loadtxt(csv, delimiter=",") if csv and os.path.isfile(csv) else None
        manifest = (json.load(open(os.path.join(run_dir, "manifest.json"), encoding="utf-8"))
                    if run_dir else {})
        summary = manifest.get("summary") or {}
        check(stored is not None and stored.size == m.size and np.allclose(stored, m, rtol=1e-12)
              and (manifest.get("config") or {}).get("flow_control") == cfg.flow_control.to_dict()
              and summary.get("flow_mode") == "variable"
              and summary.get("pump_on_share") == float(np.mean(m > 0)),
              f"5. run folder: flow_rate.csv ({None if stored is None else stored.size} values), "
              f"config flow_control {(manifest.get('config') or {}).get('flow_control')}, summary "
              f"flow_mode {summary.get('flow_mode')!r}, pump_on_share "
              f"{summary.get('pump_on_share')}")
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def check_monthly():
    from gui.core import gui_adapter

    project = run_checks._load_project(os.path.join(STAGE, "S5_monthly_peaks.optigeos"))
    states = run_checks._plant_states(project, "1")
    start, years, operate, plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants,
        compute_soil_field=False)
    base, _t = simulate(cfg)
    var, _t = simulate(with_flow(cfg, 3.0, 3.0, True, 0.10))
    mv = var.metadata.get("flow") or {}
    n3 = [n for n in var.metadata.get("flow_notes") or []
          if n.startswith("Variable flow needs an hourly load profile")]
    same = (np.array_equal(var.outlet_temperature, base.outlet_temperature)
            and np.array_equal(var.inlet_temperature, base.inlet_temperature)
            and base.peaks is not None and var.peaks is not None
            and np.array_equal(var.peaks.outlet, base.peaks.outlet)
            and np.array_equal(var.peaks.inlet, base.peaks.inlet))
    check(var.flow_rate is None and mv.get("mode") == "variable_not_applied"
          and mv.get("reason") == "profile" and len(n3) == 1 and n3[0] in var.metadata["notes"]
          and same,
          f"6. S5 ({cfg.step_hours} h steps, {len(base.peaks) if base.peaks is not None else 0} "
          f"peaks): mode {mv.get('mode')!r}, reason {mv.get('reason')!r}, flow_rate "
          f"{var.flow_rate}, series and peaks bit-identical; note: {n3[0] if n3 else None}")


def check_laminar():
    lam, _t = simulate(example_config(1, "project"))
    tpl, _t = simulate(example_config(1, "template"))
    ml, mt = lam.metadata.get("flow") or {}, tpl.metadata.get("flow") or {}
    n5 = [n for n in lam.metadata.get("flow_notes") or []
          if n.startswith("Laminar flow in the borehole pipes: Re = 2126 per pipe")]
    check(ml.get("mode") == "constant" and ml.get("laminar") is True
          and abs(float(ml.get("re_design") or 0.0) - 2126.0) < 1.0
          and abs(float(ml.get("per_borehole_kg_s") or 0.0) - 0.350) < 1e-3
          and len(n5) == 1 and n5[0] in lam.metadata.get("notes", []),
          f"7. 1.2 m3/h per BHE: Re {ml.get('re_design'):.0f} per pipe at "
          f"{ml.get('per_borehole_kg_s'):.3f} kg/s per BHE (spec 2126); note: "
          f"{n5[0] if n5 else None}")
    laminar_notes = [n for n in tpl.metadata.get("notes") or [] if "Laminar" in n]
    check(mt.get("laminar") is False and abs(float(mt.get("re_design") or 0.0) - 3005.0) < 1.0
          and abs(float(mt.get("per_borehole_kg_s") or 0.0) - 0.414) < 1e-3
          and not laminar_notes and "flow_notes" not in tpl.metadata,
          f"7. template flow: Re {mt.get('re_design'):.0f} per pipe at "
          f"{mt.get('per_borehole_kg_s'):.3f} kg/s per BHE (spec 3005), no laminar note")


def check_record(var, const):
    from types import SimpleNamespace

    from backend.callbacks.progress import OptimizationProgress
    from backend.io import result_record as rr
    from backend.io.run_log import RunLog

    enc = json.loads(json.dumps(rr.encode_simulation(var)))
    back = rr.decode_simulation(enc)
    enc_c = json.loads(json.dumps(rr.encode_simulation(const)))
    m = back.flow_rate
    check(m is not None and (m > 0).any() and (m == 0).any()
          and back.min_mean_fluid_temperature == var.min_mean_fluid_temperature
          and back.max_mean_fluid_temperature == var.max_mean_fluid_temperature
          and abs(back.min_inlet_series - var.min_inlet_series) < 1e-4
          and abs(back.max_inlet_series - var.max_inlet_series) < 1e-4
          and back.metadata.get("flow") == var.metadata.get("flow")
          and back.metadata.get("flow_notes") == var.metadata.get("flow_notes")
          and "flow" not in enc_c["series"] and rr.decode_simulation(enc_c).flow_rate is None,
          f"8. stored result: {m.size if m is not None else 0} kept samples with their flow, "
          f"outlet {back.min_mean_fluid_temperature:.6f} .. "
          f"{back.max_mean_fluid_temperature:.6f} °C exact, metadata flow and notes equal; a "
          "constant run stores no flow")

    folder = tempfile.mkdtemp(prefix="flow_mode_log_")
    try:
        log = RunLog.create("check", "flow", folder=folder)
        log.result(var)
        log.result(const)
        pos = np.asarray(var.positions, float)
        log.progress(OptimizationProgress(iteration=12, length=62.0, objective=62.0, positions=pos))
        log.progress(OptimizationProgress(iteration=13, length=71.0, objective=71.0, positions=pos,
                                          t_out_min=1.1, t_out_max=39.9, soil_dt=1.9,
                                          message="length correction 1: L = 71.00 m",
                                          phase="length_correction"))
        correction = {"status": "lengthened", "basis": ["soil", "flow"], "from": 62.0, "to": 71.0,
                      "evaluations": [{"length": 62.0, "residual": 4.0717, "active": "Tmax",
                                       "readings": {"t_out_max": 44.072}}]}
        log.result(SimpleNamespace(success=True, optimal_length=71.0,
                                   metadata={"length_correction": correction,
                                             "flow": var.metadata["flow"]}))
        log._recheck(SimpleNamespace(verdict=None, files=[], run_dir=None))
        log.close("done")
        text = open(log.path, encoding="utf-8").read()
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    mv = var.metadata["flow"]
    flow_line = next((line for line in text.splitlines() if line.startswith("flow: variable")), "")
    lines = text.splitlines()
    check(flow_line.startswith("flow: variable, design ") and "pump on 56.1 %" in flow_line
          and f"classes {mv['classes']} ({mv['resistance_sets']} resistance sets)" in flow_line
          and any(line.startswith("inlet min/max (pump on): ") for line in lines)
          and any(line.startswith("flow: constant, design ") for line in lines)
          and any(line.startswith("inlet min/max: ") for line in lines),
          f"8. run log: {flow_line!r}, the pump-on inlet line, the constant run's lines")
    corr = [line for line in lines if " corr it  13" in line]
    plain = [line for line in lines if "] it  12" in line]
    step = corr[0].split("]", 1)[1].strip() if corr else None
    check(len(corr) == 1 and len(plain) == 1 and "length_correction:" in text
          and "'lengthened'" in text and "Limits checked again with the simulated outlet and soil"
          in text,
          f"8. run log: the correction step {step!r}, the optimizer's step without 'corr', the "
          "length_correction dict, the recheck title")


# --- part joint ------------------------------------------------------------------------------
def check_joint():
    from backend.models.flow import FlowControl
    from backend.services.multi_system_service import run_multi_simulation
    from gui.core import gui_adapter

    project = run_checks._load_project(os.path.join(STAGE, "S3_multi_simulation.optigeos"))
    cfg, _notes = gui_adapter.build_multi_system_config(run_checks._run_plants(project))
    cfg.compute_soil_field = False
    var_cfg = copy.deepcopy(cfg)
    k = next(i for i, s in enumerate(var_cfg.systems) if s.index == 2)
    fc0 = var_cfg.systems[k].flow_control
    heat = fc0.spread_heat_k if fc0 is not None else 3.0
    cool = fc0.spread_cool_k if fc0 is not None else heat
    var_cfg.systems[k].flow_control = FlowControl(heat, cool, True, 0.10)
    t = time.perf_counter()
    const = run_multi_simulation(cfg)
    t_c = time.perf_counter() - t
    t = time.perf_counter()
    var = run_multi_simulation(var_cfg)
    t_v = time.perf_counter() - t
    by_c = dict(zip(const.indices, const.systems))
    by_v = dict(zip(var.indices, var.systems))
    s1c, s1v, s2c, s2v = by_c[1], by_v[1], by_c[2], by_v[2]
    check(s1v.flow_rate is None
          and np.array_equal(s1c.outlet_temperature, s1v.outlet_temperature, equal_nan=True)
          and np.array_equal(s1c.inlet_temperature, s1v.inlet_temperature, equal_nan=True)
          and const.metadata.get("boundary") == var.metadata.get("boundary"),
          f"9. S3 ({t_c:.0f} s constant, {t_v:.0f} s with system 2 variable): system 1 and the "
          f"boundary readings bit-identical ({var.metadata.get('boundary')})")
    m = s2v.flow_rate
    mv = (s2v.metadata or {}).get("flow") or {}
    ok = m is not None and np.size(m) == np.size(s2v.outlet_temperature)
    if ok:
        m = _arr(m)
        on = m > 0.0
        out_v, in_v = _arr(s2v.outlet_temperature), _arr(s2v.inlet_temperature)
        out_c = _arr(s2c.outlet_temperature)
        finite = np.isfinite(out_v)
        ok = (mv.get("mode") == "variable" and on.any() and (~on & finite).any()
              and np.array_equal(in_v[~on & finite], out_v[~on & finite])
              and np.array_equal(out_v[~on & finite], out_c[~on & finite])
              and float(np.nanmax(np.abs(out_v - out_c))) > 0.0)
    check(ok, f"9. system 2: flow_rate set, mode {mv.get('mode')!r}, pump on "
              f"{mv.get('pump_on_share')}, outlet {s2c.min_mean_fluid_temperature:.3f} .. "
              f"{s2c.max_mean_fluid_temperature:.3f} -> {s2v.min_mean_fluid_temperature:.3f} .. "
              f"{s2v.max_mean_fluid_temperature:.3f} °C; pump-off hours keep the constant outlet")


# --- part final ------------------------------------------------------------------------------
def check_final():
    from backend.models.flow import FlowControl
    from backend.services import optimization_service as osv
    from gui.core import gui_adapter

    project = run_checks._load_project(os.path.join(STAGE, "S2_length.optigeos"))
    states = run_checks._plant_states(project, "1")
    ocfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=3)
    fc = FlowControl(3.0, 3.0, True, 0.10)
    ocfg = dataclasses.replace(ocfg, flow_control=fc)
    positions = np.asarray(ocfg.fixed_positions, float)      # the length goal: the table
    sim_cfg = osv.final_simulation_config(ocfg, 60.0, positions)
    check(sim_cfg.flow_control == fc,
          f"10. final_simulation_config passes flow_control: {sim_cfg.flow_control}")

    t = time.perf_counter()
    res = osv.run_optimization(ocfg, simulate_final=True)
    t_o = time.perf_counter() - t
    sim = res.metadata.get("simulation")
    flow_notes = list((getattr(sim, "metadata", None) or {}).get("flow_notes") or [])
    notes = list(res.metadata.get("notes") or [])
    once = bool(flow_notes) and all(notes.count(n) == 1 for n in flow_notes)
    check(sim is not None and sim.flow_rate is not None
          and (res.metadata.get("flow") or {}).get("final_check") == "variable" and once,
          f"10. S2_length, 3 years, variable flow ({t_o:.0f} s): {res.optimal_length:g} m, final "
          f"check {(res.metadata.get('flow') or {}).get('final_check')!r}, "
          f"{len(flow_notes)} flow note(s) once each in the run notes")
    osv.attach_final_simulation(res, sim, osv.SIM_DONE)
    notes = list(res.metadata.get("notes") or [])
    check(all(notes.count(n) == 1 for n in flow_notes),
          "10. attach_final_simulation again: each flow note still once")

    fake = copy.copy(sim)
    out = _arr(sim.outlet_temperature).copy()
    off = np.flatnonzero(_arr(sim.flow_rate) == 0.0)
    if off.size >= 2:
        out[off[0]], out[off[1]] = -50.0, 80.0
    fake.outlet_temperature = out
    start = {"t_out_min": 99.0, "t_out_max": -99.0}
    a = osv.with_simulated_readings(dict(start), fake, soil=False)
    b = osv.with_simulated_outlet(dict(start), fake)
    check(off.size >= 2 and a["t_out_min"] == sim.min_mean_fluid_temperature
          and a["t_out_max"] == sim.max_mean_fluid_temperature and a == b,
          f"10. with_simulated_readings / with_simulated_outlet ignore pump-off hours "
          f"(-50 / 80 °C put there): {a}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--part", default="sim,joint,final",
                        help="comma-separated parts: sim, joint, final (default: all)")
    args = parser.parse_args()
    parts = {p.strip() for p in args.part.split(",") if p.strip()}
    unknown = parts - {"sim", "joint", "final"}
    if unknown:
        parser.error(f"unknown part(s) {sorted(unknown)}")
    run_checks._setup()
    t = time.perf_counter()
    for name, fn in (("sim", check_sim), ("joint", check_joint), ("final", check_final)):
        if name in parts:
            print(f"--- part {name}", flush=True)
            fn()
    print(f"\n{time.perf_counter() - t:.0f} s")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
