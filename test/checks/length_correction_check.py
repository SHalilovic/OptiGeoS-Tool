# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the length correction after the optimizer and the final check's soil
limit (the soil and flow batch).

    python test/checks/length_correction_check.py                 # every part
    python test/checks/length_correction_check.py --part unit,s2  # some of them

The optimizer sizes a design with the soil averaged down to the reference depth and the
constant design flow; the final check simulates it with the soil averaged down to the final
length and, when the BHE system has one, the variable flow.  The length correction
(``optimization_service._correct_length``, ``multi_system_service`` for joint runs) checks the
final design with the final check's physics and moves its length, the positions kept, to the
shortest length on the rounding grid that keeps every limit.  Parts:

* ``unit`` (seconds): the 1-D grid search (``final_check.grid_length_search``: lengthening,
  shortening, a jump, L_max, L_min, a 0.1 m grid, the keep tolerance, a cancel, the
  evaluation cap), ``limit_margin``, ``soil_changed``, ``final_check_warning`` (the checked
  soil, the variable flow, the text of before), ``soil_check_depth`` for every depth rule,
  ``final_simulation_config`` (the area, the saved sensors moved like the area, the depth,
  the flow control), ``with_simulated_readings`` (pump-on steps, the soil at the boundary)
  and ``attach_final_simulation`` (the flow notes, the laminar warning, N8, a re-attach).
* ``s2`` (about 4 min): ``S2_length`` as stored (layers 30/70/120 m, reference depth
  120 m): the correction checks 50 m once and keeps it, the readings are those of the soil
  averaged down to 50 m (soil 1.6497 K), the final simulation reads the soil at the boundary
  too and keeps every limit, without a final-check warning; and two variants in memory with
  T_max 35 °C: the soil averaged down to 30 m (the optimizer goes beyond L_min, the
  correction shortens) and down to 150 m (it lengthens), each time R(L) <= 0 < R(L - 1).
* ``joint`` (several minutes; needs the joint service of the soil and flow batch):
  ``S3_multi_systemdesign``: BHE system 1 lengthened to 110 +- 1 m for the soil limit, every
  limit kept, its T_max about 38.69 °C.
* ``rerun`` (seconds; needs the adapter of the soil and flow batch): "Re-optimize fully" on
  ``S2_systemdesign``'s inputs with 71 m and the stored positions: reference depth and start
  length 71 m, the start positions and cells of the result, the run note, ValueError for a
  wrong count.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import json
import os
import sys
import tempfile
import time
from types import SimpleNamespace

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain °, →: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)

PARTS = ("unit", "s2", "joint", "rerun")
K0 = 273.15
S2_LAYERS = [[30.0, 1.7, 2.5], [70.0, 2.3, 2.2], [120.0, 3.4, 2.55]]
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def _project(name):
    return run_checks._load_project(os.path.join(ROOT, "test", "stage_checks", name + ".optigeos"))


def single_config(name):
    """``(cfg, states)`` of the one-plant optimization project ``name`` as the stage checks
    build it."""
    from gui.core import gui_adapter

    project = _project(name)
    states = run_checks._plant_states(project, "1")
    _start, _years, operate, _plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    return cfg, states


def with_soil_at(cfg, depth, **constraints):
    """A copy of ``cfg`` whose soil is averaged down to ``depth`` for the optimization (as the
    subsurface form's reference depth gives it), with other ``constraints`` (unit strings)."""
    from backend.models.soil_profile import soil_section_at

    out = copy.copy(cfg)
    out.parameters = copy.deepcopy(cfg.parameters)
    out.parameters["soil"], _avg = soil_section_at(out.parameters.get("soil"), cfg.soil_profile,
                                                   float(depth))
    out.parameters["constraints"].update(constraints)
    out.soil_average_depth = float(depth)
    out.metadata = dict(cfg.metadata or {})
    return out


def final_length(cfg, positions):
    """``(run, _FinalLength)`` of ``cfg``'s final design at ``positions`` (a silent callback)."""
    from backend.adapters import params_builder
    from backend.callbacks.progress import OptimizationCallback
    from backend.services import optimization_service as osv

    flat = params_builder.flatten_parameters(cfg.parameters)
    con = osv._constraints(flat)
    demand = cfg.build_full_demand()
    time_sec = cfg.build_time_seconds(len(demand))
    model = cfg.model if cfg.model in osv.MODELS else "coupled1d"
    depth_mode, _notes = osv._soil_depth_mode(cfg, model)
    run = osv._Run(cfg, flat, con, demand, time_sec, model, depth_mode, OptimizationCallback())
    run.eval_xy = run._sensors(run._soil_wanted(True))
    return run, osv._FinalLength(run, positions)


# --- unit ---------------------------------------------------------------------------------
def check_search():
    from backend.services.final_check import (CorrectionCancelled, correction_grid,
                                              grid_length_search)

    def linear(L):
        return 0.45 * (70.62 - L)

    g = grid_length_search(linear, 62.0, 50.0, 150.0, 1.0)
    check(g.length == 71.0 and g.status == "lengthened" and len(g.evaluations) <= 5,
          f"grid search, R = 0.45 (70.62 - L) from 62 m: {g.length:g} m, {g.status}, "
          f"{len(g.evaluations)} evaluations (at most 5) {[(L, round(r, 3)) for L, r in g.evaluations]}")
    g = grid_length_search(linear, 75.0, 50.0, 150.0, 1.0, shorten=True)
    check(g.length == 71.0 and g.status == "shortened",
          f"grid search from 75 m with shortening: {g.length:g} m, {g.status}")
    # the first shortening step overshoots (73 -> 70 breaks a limit): 72 and 71 m still tried
    for slope, l0 in ((0.45, 73.0), (0.8, 75.0), (1.0, 74.0)):
        g = grid_length_search(lambda L, s=slope: s * (70.62 - L), l0, 50.0, 150.0, 1.0,
                               shorten=True)
        check(g.length == 71.0 and g.status == "shortened",
              f"grid search, first shortening step overshoots (R = {slope:g} (70.62 - L) from "
              f"{l0:g} m): {g.length:g} m, {g.status} (71 m, shortened)")
    g = grid_length_search(lambda L: 3.0 * (50.5 - L), 52.0, 50.0, 150.0, 1.0, shorten=True)
    check(g.length == 51.0 and g.status == "shortened",
          f"grid search, the step down is clamped to L_min, which breaks a limit: "
          f"{g.length:g} m, {g.status} (51 m, shortened)")
    g = grid_length_search(lambda L: 0.45 * (72.5 - L), 73.0, 50.0, 150.0, 1.0, shorten=True)
    check(g.length == 73.0 and g.status == "kept",
          f"grid search, the next grid length below l0 breaks a limit: {g.length:g} m, "
          f"{g.status} (73 m, kept)")
    g = grid_length_search(lambda L: 0.45 * (70.3 - L) - 0.25 * (L >= 70.0), 62.0, 50.0, 150.0, 1.0)
    check(g.length == 70.0 and g.status == "lengthened",
          f"grid search over a jump of R at 70 m: {g.length:g} m, {g.status}")
    g = grid_length_search(lambda L: 1.0 - 0.001 * L, 62.0, 50.0, 150.0, 1.0)
    check(g.length == 150.0 and g.status == "at_max",
          f"grid search, no length keeps the limits: {g.length:g} m, {g.status}")
    g = grid_length_search(lambda L: -1.0, 62.0, 50.0, 150.0, 1.0, shorten=True)
    check(g.length == 50.0 and g.status == "shortened",
          f"grid search, every length keeps the limits, shortening from 62 m: {g.length:g} m, "
          f"{g.status}")
    step, lo, hi = correction_grid(None, 50.0, 150.0)
    g = grid_length_search(linear, 62.0, lo, hi, step)
    check(step == 0.1 and abs(g.length - 70.7) < 1e-9 and g.status == "lengthened",
          f"grid search on the 0.1 m grid (no rounding): {g.length:g} m, {g.status}, "
          f"{len(g.evaluations)} evaluations")
    g = grid_length_search(linear, 62.0, 50.0, 150.0, 1.0, r0=0.01)
    check(g.length == 62.0 and g.status == "kept", f"grid search, r0 = 0.01 K: {g.status}")
    calls = []

    def cancelling(L):
        calls.append(L)
        if len(calls) == 3:
            raise CorrectionCancelled()
        return linear(L)

    g = grid_length_search(cancelling, 62.0, 50.0, 150.0, 1.0)
    check(g.status == "cancelled", f"grid search cancelled at the 3rd evaluation: {g.status}, "
                                   f"{g.length:g} m")
    g = grid_length_search(lambda L: 0.02 * (120.0 - L), 62.0, 50.0, 150.0, 1.0, max_evals=3)
    check(g.status == "max_evals" and len(g.evaluations) == 3,
          f"grid search with 3 evaluations at most on a slowly falling R: {g.status}, "
          f"{g.length:g} m")


def check_helpers():
    from backend.services.final_check import final_check_warning, limit_margin, soil_changed
    from backend.services.optimization_service import violations_text

    con = {"T_min": K0, "T_max": K0 + 40.0, "Delta_T_max_border": 2.0}
    m = limit_margin({"t_out_min": 1.104, "t_out_max": 44.072, "soil_dt": 2.0728}, con)
    check(abs(m - 4.072) < 1e-9, f"limit_margin = {m:+.4f} K (+4.072)")
    s2 = {"layers": S2_LAYERS, "heat_flow": 0.065}
    one = {"layers": [[100.0, 2.0, 2.2]], "heat_flow": 0.065}
    check(soil_changed(s2, 120.0, 62.0) and not soil_changed(one, 100.0, 70.0),
          "soil_changed: S2 layers 120 vs 62 m True, one layer 100 vs 70 m False")
    info = {"optimization": {"depth": 120.0, "conductivity": 2.608, "heat_capacity": 2.4e6},
            "final": {"depth": 62.0, "conductivity": 2.010, "heat_capacity": 2.3e6}}
    violations = [{"system": None, "index": None, "kind": "T_max", "value": 44.08, "limit": 40.0}]
    before = ("Final check: with the soil averaged down to the final length ({final:g} m instead "
              "of {opt:g} m during the optimization) the final layout breaks: {limits}. Enter the "
              "expected length as the reference depth in the subsurface form and optimize again."
              ).format(final=62.0, opt=120.0, limits=violations_text(violations))
    flow = {"mode": "variable"}
    n8 = final_check_warning(None, violations, flow=flow)
    check(final_check_warning(info, violations) == before,
          "final_check_warning with the defaults: the text of before")
    check(final_check_warning(info, violations, checked=True) is None,
          "final_check_warning of a checked length (the correction ran), constant flow: None")
    check(n8 is not None and "variable flow" in n8
          and final_check_warning(info, violations, checked=True, flow=flow) == n8,
          f"final_check_warning with the variable flow: {n8}")
    check_optimizer_sentence()


def check_optimizer_sentence():
    """The correction note says when the optimizer's own result already broke a limit."""
    from backend.services.final_check import joint_correction_notes, length_correction_notes
    from gui.core import report_builder

    soil = [{"system": None, "index": None, "kind": "soil", "value": 2.087, "limit": 2.0}]
    single = {"status": "lengthened", "basis": ["soil"], "from": 104.0, "to": 110.0,
              "step": 1.0, "broken_at_from": soil, "optimizer_broken": soil,
              "optimizer_converged": False}
    note = " ".join(length_correction_notes(single))
    check("not converged" in note and "2.09 K > 2 K" in note,
          f"single note with an optimizer result beyond a limit: {note}")
    kept = " ".join(length_correction_notes(dict(single, optimizer_broken=[])))
    check("optimizer" not in kept, f"single note without it: {kept}")
    done = " ".join(length_correction_notes(dict(single, optimizer_converged=True)))
    check("result already breaks" in done, f"single note, optimizer converged: {done}")
    row = {"index": 1, "name": "BHE system 1", "from": 104.0, "to": 110.0, "status": "lengthened",
           "reason": "own", "optimizer_broken": soil, "optimizer_converged": False}
    joint = " ".join(joint_correction_notes({"status": "changed", "basis": ["soil"],
                                             "systems": [row], "joint": None}))
    check(joint.startswith("BHE system 1: length corrected") and "not converged" in joint,
          f"joint note with an optimizer result beyond its own limit: {joint}")
    hull = {"status": "lengthened", "percent": 2.0, "hull_dt": 2.05, "limit": 2.0,
            "systems": [], "optimizer_hull_dt": 2.10}
    row_j = dict(row, reason="joint", optimizer_broken=[])
    joint_h = " ".join(joint_correction_notes({"status": "changed", "basis": ["soil"],
                                               "systems": [row_j], "joint": hull,
                                               "optimizer_converged": False}))
    check("hull of all areas 2.10 K > 2 K" in joint_h,
          f"joint note with the optimizer's hull beyond its limit: {joint_h}")
    # pylint: disable-next=protected-access
    de = " ".join(report_builder._correction_parts(dict(single, lambda_from=2.5, lambda_to=2.536)))
    check("ohne Konvergenz" in de and "2,09 K" in de, f"report paragraph: {de}")
    # nothing moved (the optimizer itself ended at L_max): no repeated limit
    at_max = dict(single, status="at_max", **{"from": 150.0, "to": 150.0, "l_max": 150.0})
    note = " ".join(length_correction_notes(at_max))
    # pylint: disable-next=protected-access
    de = " ".join(report_builder._correction_parts(at_max))
    check("optimizer" not in note and "Konvergenz" not in de,
          f"at_max without a change of length: no optimizer sentence ({note})")
    capped = dict(single, status="max_evals", evaluations=[{}] * 12)
    note = " ".join(length_correction_notes(capped))
    check("stopped after 12 checks" in note and "not converged" in note,
          f"max_evals after lengthening: {note}")
    # a joint run: the simulated systems' fluid limits and the results tooltip
    from gui.core import gui_adapter
    from gui.dialogs import opt_results_dialog

    sim = [{"system": "Sim", "index": 2, "kind": "T_min", "value": -2.3, "limit": -2.0}]
    joint_fluid = {"status": "lengthened", "percent": 4.0, "hull_dt": None, "limit": None,
                   "systems": ["Sim"], "optimizer_hull_dt": None, "optimizer_broken": sim}
    info = {"status": "changed", "basis": ["soil"], "systems": [row_j], "joint": joint_fluid,
            "optimizer_converged": False, "evaluations": 3}
    run_note = " ".join(joint_correction_notes(info))
    # pylint: disable-next=protected-access
    tip = opt_results_dialog._correction_note(gui_adapter._plant_correction(info, 1))
    check("Sim: Outlet temperature -2.30 °C < T_min -2 °C" in run_note and "not converged" in run_note
          and tip == run_note,
          f"joint note with a simulated system's fluid limit; tooltip = run note: {run_note}")
    hull_max = dict(hull, status="at_max")
    info = {"status": "at_max", "basis": ["soil"],
            "systems": [dict(row_j, status="at_max", to=150.0)], "joint": hull_max,
            "optimizer_converged": False, "evaluations": 3}
    # pylint: disable-next=protected-access
    de = " ".join(report_builder._correction_parts(gui_adapter._plant_correction(info, 1)))
    check("Hülle aller Flächen 2,10 K" in de and "ohne Konvergenz" in de,
          f"report, joint at_max through the hull: {de}")


def check_final_config(cfg):
    from shapely.geometry import box

    from backend.models.flow import FlowControl
    from backend.services import optimization_service as osv

    rep = dataclasses.replace
    base = rep(cfg, initial_length=90.0, metadata=dict(cfg.metadata or {}))
    depths = {
        "moving": osv.soil_check_depth(rep(base, soil_depth_mode="moving"), "coupled1d"),
        "argmax": osv.soil_check_depth(rep(base, soil_depth_mode="argmax"), "coupled1d"),
        "start": osv.soil_check_depth(rep(base, soil_depth_mode="start"), "coupled1d"),
        "start, 200 m": osv.soil_check_depth(rep(base, soil_depth_mode="start",
                                                 initial_length=200.0), "coupled1d"),
        "fixed": osv.soil_check_depth(rep(base, soil_depth_mode="fixed", soil_depth=60.0),
                                      "coupled1d"),
        "fixed, uniform": osv.soil_check_depth(rep(base, soil_depth_mode="fixed",
                                                   soil_depth=60.0), "uniform"),
        "moving, coupled 2D": osv.soil_check_depth(rep(base, soil_depth_mode="moving"),
                                                   "coupled2d"),
    }
    check(depths == {"moving": None, "argmax": None, "start": 45.0, "start, 200 m": 75.0,
                     "fixed": 60.0, "fixed, uniform": None, "moving, coupled 2D": 45.0},
          f"soil_check_depth: {depths}")
    pos = np.asarray(cfg.fixed_positions if cfg.fixed_positions is not None
                     else cfg.start_positions, float)
    fc = FlowControl(3.0, 4.0, variable=True, min_fraction=0.2)
    sim = osv.final_simulation_config(rep(base, soil_depth_mode="fixed", soil_depth=60.0,
                                          flow_control=fc), 71.0, pos)
    check(sim.boundary_polygon is not None and sim.boundary_depth == 60.0
          and sim.flow_control == fc and not sim.check_limits
          and sim.boundary_sensor_spacing == float(cfg.boundary_sensor_spacing),
          f"final_simulation_config: the area, the depth {sim.boundary_depth} m, the flow "
          f"control, the limits judged by the optimization")
    off = osv.final_simulation_config(rep(base, metadata=dict(base.metadata, soil_constraint=False)),
                                      71.0, pos)
    check(off.boundary_polygon is None and off.boundary_depth is None,
          "final_simulation_config without the soil limit: no boundary reading")
    sensors = np.array([[0.0, 0.0], [5.0, 1.0]])
    frames = dict(base.metadata, georef={"crs": "EPSG:25832", "offset": [100.0, 200.0]},
                  area_georef={"crs": "EPSG:25832", "offset": [110.0, 190.0]})
    moved = osv.final_simulation_config(rep(base, polygon=box(0, 0, 50, 50), sensor_xy=sensors,
                                            metadata=frames), 71.0, pos)
    check(np.allclose(moved.sensor_xy, sensors + [10.0, -10.0])
          and np.allclose(moved.boundary_polygon.bounds, (10.0, -10.0, 60.0, 40.0)),
          "final_simulation_config: the saved sensors moved like the area (+10 / -10 m)")
    other = dict(frames, area_georef={"crs": "EPSG:4326", "offset": [0.0, 0.0]})
    none = osv.final_simulation_config(rep(base, polygon=box(0, 0, 50, 50), sensor_xy=sensors,
                                           metadata=other), 71.0, pos)
    check(none.boundary_polygon is None and none.sensor_xy is None,
          "final_simulation_config: frames of other projections give no boundary reading")


def check_readings():
    from backend.services import optimization_service as osv

    T = np.array([5.0, 41.0, 20.0, -4.0, np.nan, 12.0])
    on = np.array([True, False, True, False, True, True])
    sim = SimpleNamespace(outlet_temperature=T, pump_on=on, peaks=None,
                          metadata={"boundary_dt": 1.9})
    r = osv.with_simulated_readings({"t_out_min": 6.0, "t_out_max": 19.0, "soil_dt": 1.5}, sim)
    check(r == {"t_out_min": 5.0, "t_out_max": 20.0, "soil_dt": 1.9},
          f"with_simulated_readings: pump-on steps only, the larger soil value: {r}")
    r = osv.with_simulated_readings({"t_out_min": 6.0, "t_out_max": 19.0, "soil_dt": 2.1}, sim)
    check(r["soil_dt"] == 2.1, "with_simulated_readings keeps a larger optimizer soil value")
    r = osv.with_simulated_readings({"t_out_min": 6.0, "t_out_max": 19.0, "soil_dt": 1.5}, sim,
                                    soil=False)
    out = osv.with_simulated_outlet({"t_out_min": 6.0, "t_out_max": 19.0, "soil_dt": 1.5}, sim)
    check(r == out == {"t_out_min": 5.0, "t_out_max": 20.0, "soil_dt": 1.5},
          "with_simulated_readings(soil=False) = with_simulated_outlet: the soil stays")
    const = SimpleNamespace(outlet_temperature=T, peaks=None, metadata={})
    r = osv.with_simulated_readings({"soil_dt": 1.5}, const)
    check(r == {"t_out_min": -4.0, "t_out_max": 41.0, "soil_dt": 1.5}
          and osv.with_simulated_readings({"t_out_min": 1.0}, None) == {"t_out_min": 1.0},
          "with_simulated_readings: every finite step without pump_on; no simulation: unchanged")


def check_attach():
    from backend.services import optimization_service as osv
    from backend.services.flow_control import laminar_note

    con = {"T_min": K0 - 3.0, "T_max": K0 + 40.0, "Delta_T_max_border": 2.0, "L_min": 50.0,
           "L_max": 150.0, "d_min": 5.0}
    own = laminar_note({"mode": "constant", "re_design": 2126.0, "per_borehole_kg_s": 0.35,
                        "rb_design": 0.081})
    flow = {"mode": "variable", "laminar_share": 0.5, "laminar_below_kg_s": 0.38,
            "re_design": 2126.0, "re_min": 213.0}
    sim_laminar = laminar_note(flow)
    averaging = {"optimization": {"depth": 120.0, "conductivity": 2.608, "heat_capacity": 2.4e6},
                 "final": {"depth": 71.0, "conductivity": 2.062, "heat_capacity": 2.3e6}}

    def result(corrected):
        meta = {"constraints": con, "soil_constraint": True, "solver_success": True,
                "solver_message": "ok", "notes": ["set-up", own], "laminar_note": own,
                "optimizer_readings": {"t_out_min": 2.8, "t_out_max": 39.9, "soil_dt": 1.83},
                "soil_averaging": averaging,
                "length_correction": {"status": "lengthened"} if corrected else None}
        return SimpleNamespace(metadata=meta, success=True, message="ok")

    sim = SimpleNamespace(outlet_temperature=np.array([3.0, 41.0, 40.3, 10.0]),
                          pump_on=np.array([True, False, True, True]), peaks=None,
                          metadata={"flow": flow, "boundary_dt": 1.85,
                                    "flow_notes": ["variable flow note", sim_laminar]})
    res = osv.attach_final_simulation(result(True), sim, osv.SIM_DONE)
    meta = res.metadata
    warning = meta.get("final_check_warning") or ""
    check(not res.success and [v["kind"] for v in meta["violations"]] == ["T_max"]
          and abs(meta["final_readings"]["t_out_max"] - 40.3) < 1e-12
          and meta["final_readings"]["soil_dt"] == 1.85 and "variable flow" in warning
          and "reference depth" not in warning,
          f"attach_final_simulation of a corrected result, variable flow: T_max broken at a "
          f"pump-on step (the pump-off 41 °C not counted), soil 1.85 K; warning: {warning}")
    notes = meta["notes"]
    check(own not in notes and notes.count(sim_laminar) == 1
          and notes.count("variable flow note") == 1
          and meta.get("simulation_flow_notes") == ["variable flow note", sim_laminar],
          "attach_final_simulation: the flow notes added, the final simulation's laminar "
          "warning replaces the optimization's")
    again = osv.attach_final_simulation(res, sim, osv.SIM_DONE)
    check(again.metadata["notes"] == notes,
          "attach_final_simulation applied again: the same notes (no doubles)")
    old = osv.attach_final_simulation(result(False), sim, osv.SIM_DONE)
    text = old.metadata.get("final_check_warning") or ""
    check("reference depth" in text and "variable flow" in text,
          f"attach_final_simulation without a correction: the soil warning of before plus the "
          f"flow sentence: {text}")


# --- s2 -----------------------------------------------------------------------------------
def r_below(cfg, info, positions):
    """``(R(to), R(to - step))`` of a length correction: from its evaluations, else computed."""
    known = {round(e["length"], 6): e["residual"] for e in info["evaluations"]}
    to, step = float(info["to"]), float(info["step"])
    out = []
    final = None
    for L in (to, to - step):
        r = known.get(round(L, 6))
        if r is None:
            if final is None:
                _run, final = final_length(cfg, positions)
            r = final.residual(L)
        out.append(r)
    return out


def check_s2():
    from backend.services.optimization_service import run_optimization

    cfg, _states = single_config("S2_length")
    check(cfg.mode == "length" and cfg.soil_average_depth == 120.0
          and cfg.soil_profile is not None and cfg.round_length == 1.0,
          f"S2_length: length goal, soil averaged down to {cfg.soil_average_depth} m, rounding "
          f"{cfg.round_length} m")
    if "geothermal_profile" not in cfg.parameters["soil"]:
        # before the adapter writes it (the layered ground temperature)
        from backend.models.soil_profile import geothermal_profile

        cfg.parameters["soil"]["geothermal_profile"] = geothermal_profile(
            cfg.soil_profile["layers"], cfg.soil_profile["heat_flow"])
    events = []
    t = time.perf_counter()
    res = run_optimization(cfg, progress_cb=lambda p: events.append(p)
                           if getattr(p, "iteration", None) is not None else None)
    secs = time.perf_counter() - t
    meta = res.metadata
    info = meta.get("length_correction") or {}
    fr = meta.get("final_readings") or {}
    sim = meta.get("simulation")
    print(f"      S2_length: {res.optimal_length:g} m in {secs:.0f} s; correction "
          f"{json.dumps({k: info.get(k) for k in ('status', 'basis', 'from', 'to', 'binds')})}; "
          f"final readings {fr}", flush=True)
    check(info.get("status") == "kept" and res.optimal_length == 50.0
          and len(info.get("evaluations") or []) == 1 and info.get("basis") == ["soil"],
          f"S2_length: the correction checks 50 m once and keeps it ({info.get('status')}, "
          f"{len(info.get('evaluations') or [])} evaluation)")
    check(not meta.get("violations") and not meta.get("final_check_warning") and res.success,
          f"S2_length: every limit kept, no final-check warning ({res.message})")
    check(abs(fr.get("soil_dt", 0.0) - 1.6497) <= 0.005
          and abs(fr.get("t_out_min", 0.0) - 2.894) <= 0.02
          and abs(fr.get("t_out_max", 0.0) - 38.063) <= 0.02,
          f"S2_length: final readings soil {fr.get('soil_dt', float('nan')):.4f} K (1.6497 +- "
          f"0.005), outlet {fr.get('t_out_min', float('nan')):.3f} / "
          f"{fr.get('t_out_max', float('nan')):.3f} °C (2.894 / 38.063 with the layered ground "
          f"temperature)")
    bdt = None if sim is None else sim.metadata.get("boundary_dt")
    check(bdt is not None and bdt < 2.0 and abs(bdt - fr.get("soil_dt", 99.0)) <= 0.006,
          f"S2_length: the final simulation reads the soil at the boundary: {bdt} K (< 2, within "
          f"0.006 K of the readings)")
    last = events[-1] if events else None
    check(last is not None and last.phase == "length_correction"
          and abs(last.length - res.optimal_length) < 1e-9
          and abs(last.soil_dt - info["readings"]["soil_dt"]) < 1e-12
          and res.n_iterations == max((p.iteration for p in events if p.phase is None), default=0),
          "S2_length: the live view ends on the reported design (phase length_correction), the "
          "correction's checks are no iterations")
    flow = meta.get("flow") or {}
    check(flow.get("mode") == "constant" and flow.get("final_check") == "constant"
          and meta.get("optimizer_readings") == info.get("readings"),
          f"S2_length: metadata flow ({flow.get('mode')}, final check "
          f"{flow.get('final_check')}, Re {flow.get('re_design')}), the optimizer readings are "
          f"the corrected ones")

    # T_max 35 °C makes the outlet limit bind above L_min (with T_max 40 °C the soil averaged
    # down to 30 m still keeps every limit at L_min = 50 m: nothing to shorten); both variants
    # then end on the same length from either side
    for depth, extra, want in ((30.0, {"T_max": "35.0 degC"}, "shortened"),
                               (150.0, {"T_max": "35.0 degC"}, "lengthened")):
        c = with_soil_at(cfg, depth, **extra)
        t = time.perf_counter()
        r = run_optimization(c, simulate_final=False)
        info = r.metadata.get("length_correction") or {}
        label = f"S2_length, soil averaged down to {depth:g} m, T_max 35 °C"
        if not info:
            check(False, f"{label}: no length correction")
            continue
        r_to, r_below_to = r_below(c, info, r.optimal_positions)
        check(info.get("status") == want and r.optimal_length == info["to"]
              and r_to <= 0.0 < r_below_to and (want != "shortened" or info["raw"] > 50.0),
              f"{label}: optimizer {info['raw']:.2f} m -> rounded {info['from']:g} m -> "
              f"{info['status']} {info['to']:g} m ({len(info['evaluations'])} evaluations, "
              f"{time.perf_counter() - t:.0f} s); R({info['to']:g}) = {r_to:+.4f} K, "
              f"R({info['to'] - info['step']:g}) = {r_below_to:+.4f} K")


# --- joint (the finish wave) -------------------------------------------------------------
def check_joint():
    from backend.services.multi_system_service import run_multi
    from gui.core import gui_adapter

    plants = run_checks._run_plants(_project("S3_multi_systemdesign"))
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    t = time.perf_counter()
    res = run_multi(cfg)
    meta = res.metadata
    info = meta.get("length_correction") or {}
    sim = meta.get("simulation")
    systems = info.get("systems") or []
    first = systems[0] if systems else {}
    L1 = float(sim.systems[0].length) if sim is not None else float("nan")
    t_max = sim.systems[0].max_mean_fluid_temperature if sim is not None else float("nan")
    print(f"      S3_multi_systemdesign: {time.perf_counter() - t:.0f} s; correction "
          f"{json.dumps(info, default=str)[:600]}", flush=True)
    # the layered ground temperature moves the optimizer's end positions (103.09 m, soil
    # 2.087 K); at them the soil limit with the soil of the final length needs 110 m
    check(abs(L1 - 110.0) <= 1.0 and not meta.get("violations")
          and first.get("status") == "lengthened",
          f"S3_multi_systemdesign: BHE system 1 {L1:g} m (110 +- 1), {first.get('status')}, "
          f"limits kept: {not meta.get('violations')}")
    check(abs(t_max - 38.69) <= 0.1,
          f"S3_multi_systemdesign: BHE system 1 outlet max {t_max:.3f} °C (about 38.69; the "
          f"soil limit binds)")


# --- rerun (the finish wave) -------------------------------------------------------------
def check_rerun():
    from backend.layout.start_layout import FIXED_TOL
    from gui.core import gui_adapter

    project = _project("S2_systemdesign")
    states = run_checks._plant_states(project, "1")
    _start, _years, operate, _plants = run_checks._timeline(project, "1")
    base, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    # the stored 62 m design's positions moved a little (a result is not the start layout)
    rng = np.random.default_rng(7)
    pos = np.asarray(base.start_positions, float) + rng.uniform(-0.5, 0.5, (len(base.start_positions), 2))
    k = 0 if base.pilot_positions is None else len(base.pilot_positions)
    if k:
        pos[:k] = np.asarray(base.pilot_positions, float)
    opt = SimpleNamespace(optimal_length=71.0, optimal_positions=pos, metadata=dict(
        georef=(base.metadata or {}).get("georef"), finished_utc="2026-11-24T12:00:00Z"),
        run_dir=None)
    spec = gui_adapter.rerun_spec(opt)
    cfg, notes = gui_adapter.build_optimization_config_for_array(1, copy.deepcopy(states),
                                                                 years=operate, rerun=spec)
    same_cells = (base.start_regions is not None and cfg.start_regions is not None
                  and len(cfg.start_regions) == len(base.start_regions)
                  and all(a.equals(b) for a, b in zip(cfg.start_regions, base.start_regions)))
    check(cfg.soil_average_depth == 71.0 and cfg.initial_length == 71.0
          and np.allclose(cfg.start_positions, pos, atol=1e-6, rtol=0.0) and same_cells,
          f"rerun: reference depth {cfg.soil_average_depth} m, start length "
          f"{cfg.initial_length} m, the result's positions (max dev "
          f"{np.max(np.abs(cfg.start_positions - pos)):.1e} m), the stored cells: {same_cells}")
    check(gui_adapter.soil_depth_note(71.0, "rerun") in notes
          and (cfg.start_info or {}).get("source") == "previous result",
          f"rerun: the set-up notes name the rerun's depth and the previous result "
          f"(start source {(cfg.start_info or {}).get('source')!r}); pilots within "
          f"{FIXED_TOL} m")
    wrong = dict(spec, positions_lonlat=spec["positions_lonlat"][:-1])
    try:
        gui_adapter.build_optimization_config_for_array(1, copy.deepcopy(states), years=operate,
                                                        rerun=wrong)
        raised = False
    except ValueError:
        raised = True
    check(raised, "rerun: a result with another borehole count gives ValueError")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--part", default=",".join(PARTS),
                        help="comma-separated parts: " + ", ".join(PARTS))
    parts = [p.strip() for p in parser.parse_args().part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        parser.error(f"unknown part(s) {unknown}; choose from {PARTS}")
    run_checks._setup()
    t = time.perf_counter()
    if "unit" in parts:
        print("--- unit ---", flush=True)
        check_search()
        check_helpers()
        cfg, _states = single_config("S2_length")
        check_final_config(cfg)
        check_readings()
        check_attach()
    if "s2" in parts:
        print("--- s2 ---", flush=True)
        check_s2()
    if "joint" in parts:
        print("--- joint ---", flush=True)
        check_joint()
    if "rerun" in parts:
        print("--- rerun ---", flush=True)
        check_rerun()
    print(f"\n{time.perf_counter() - t:.0f} s")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
