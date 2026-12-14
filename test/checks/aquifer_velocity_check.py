# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of groundwater only in the aquifer layers (batch P2, decision 6): the velocity
scaling v_eff = v · h_aq / L at the averaging depth, again at the final length, the joint run's one
velocity and the report (offscreen; the part ``run`` optimizes S2_length once, about a minute).

    python -B test/checks/aquifer_velocity_check.py
    python -B test/checks/aquifer_velocity_check.py --part profile,final

Parts (all by default):

* ``profile``: ``backend.models.soil_profile`` on the S1 layers (0-30 / 30-70 / 70-120 m) with
  [F, T, T]: the share at 50 / 100 / 120 / 150 m is 20/50, 70/100, 90/120, 120/150 (the
  deepest layer extended); an unmarked deepest layer [T, T, F] at 150 m gives 70/150; every
  layer marked gives exactly v; ``soil_section_at`` writes v_eff and keeps the direction; a
  profile without the keys keeps the advection as written; ``is_homogeneous`` is False for
  one λ with mixed marks; ``gui_adapter.soil_profile_of`` writes the keys only for mixed marks.
* ``final``: ``final_check.soil_changed`` by v_eff alone (one λ, 0-50 m unmarked, 50-150 m
  marked: 100 m vs 120 m), not without the keys; ``averaging_changed`` by ``gw_effective``;
  ``optimization_service.final_simulation_config`` of S2_length with that ground writes
  v · 70/120 at 120 m into the advection and ``metadata["soil_average"]``; the length
  correction notes name both velocities.
* ``run``: S2_length with that ground optimized once: ``metadata["length_correction"]`` is not
  None with the basis ["soil"] and the velocities from / to; the final simulation's
  ``soil_average["gw_effective"]`` is v · (L - 50) / L at the reported length L.
* ``joint``: S3_multi_simulation with [F, T, T]: the set-up's base velocity is v · min(90/120,
  70/100); ``at_lengths([120, 90])`` is a new set-up with v · 60/90; each system's
  ``soil_average`` carries ``gw_joint``.
* ``report``: ``report_facts._groundwater_scope`` and the report rows / sentences: a result
  with ``gw_effective`` (the row "Groundwater: effective velocity v_eff" and sentence 1), a
  joint result (sentence 3), a result without it while the inputs give v_eff (the
  whole-length sentence and sentence 4), no result (from the inputs; no marked layer:
  "blocked"), every layer marked (the whole-length sentence only).
* ``stage``: the 12 test projects: every layer marked, no ``velocity`` key in
  ``soil_profile_of``, the advection "1e-07 m/s" as before.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import glob
import math
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# own folders: the check never reads or changes the user's settings, library or logs
TMP = tempfile.mkdtemp(prefix="optigeos_aquifer_velocity_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import gui_adapter, project, settings  # noqa: E402
from gui.core.i18n import apply_language  # noqa: E402

initialize_database()
settings.load()
apply_language("en")

from backend.models import soil_profile as sp  # noqa: E402

PARTS = ("profile", "final", "run", "joint", "report", "stage")
STAGE = os.path.join(ROOT, "test", "stage_checks")
V = 1e-7
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==")


def close(a, b) -> bool:
    return a is not None and b is not None and math.isclose(float(a), float(b), rel_tol=1e-12,
                                                            abs_tol=1e-20)


def load(path):
    """The project as the app reads it, not put on the recent-projects list."""
    add_recent, project.add_recent = project.add_recent, lambda _path: None
    try:
        return project.load_project(path)
    finally:
        project.add_recent = add_recent


def plant_states(proj, key):
    """A system's states with the shared subsurface, as the project window gives them."""
    states = dict(proj["arrays"][key])
    shared = project.shared_subsurface(proj)
    if shared:
        states["subsurface"] = project.plant_subsurface(shared, states.get("subsurface"))
    return copy.deepcopy(states)


def s1_profile(marks):
    return {"layers": [[30.0, 1.5, 2.2], [70.0, 2.3, 2.2], [120.0, 3.0, 2.1]], "heat_flow": 0.065,
            "aquifer": list(marks), "velocity": V}


ONE_SOIL = [["50", "Sandstein", "", ""], ["150", "Sandstein", "", ""]]


def s2_one_soil():
    """S2_length, system 1, with one material: 0-50 m not marked, 50-150 m marked."""
    proj = load(os.path.join(STAGE, "S2_length.optigeos"))
    states = plant_states(proj, "1")
    states["subsurface"].update(layers=copy.deepcopy(ONE_SOIL), layer_gw=[False, True],
                                gw_enabled=True, adv_velocity="1e-7")
    return proj, states


# --- profile -------------------------------------------------------------------------------
def part_profile():
    section("profile: the share h_aq / L and v_eff (backend.models.soil_profile)")
    p = s1_profile([False, True, True])
    shares = [sp.aquifer_share(p, d) for d in (50, 100, 120, 150)]
    check(shares == [(20.0, 20.0 / 50), (70.0, 70.0 / 100), (90.0, 90.0 / 120),
                     (120.0, 120.0 / 150)],
          f"[F, T, T] at 50 / 100 / 120 / 150 m: {shares}")
    deep = sp.aquifer_share(s1_profile([True, True, False]), 150)
    check(deep == (70.0, 70.0 / 150), f"unmarked deepest layer [T, T, F] at 150 m: {deep}")
    whole = sp.groundwater_at(s1_profile([True, True, True]), 150)
    none = sp.groundwater_at(s1_profile([False, False, False]), 120)
    check(whole["gw_effective"] == V and none["gw_effective"] == 0.0,
          f"all marked: exactly v ({whole['gw_effective']!r}); none marked: 0")
    soil = {"advection": {"velocity": f"{V} m/s", "direction": [0.0, 1.0]}, "x": 1}
    out, _avg = sp.soil_section_at(soil, p, 100.0)
    check(out["advection"] == {"velocity": f"{V * 0.7} m/s", "direction": [0.0, 1.0]}
          and soil["advection"]["velocity"] == f"{V} m/s" and out["x"] == 1,
          f"soil_section_at writes v_eff, keeps the direction and the input ({out['advection']})")
    plain = {k: v for k, v in p.items() if k not in ("aquifer", "velocity")}
    out2, _avg = sp.soil_section_at(soil, plain, 100.0)
    check(out2["advection"] == soil["advection"] and sp.aquifer_share(plain, 100) is None,
          "a profile without the keys keeps the advection")
    one = {"layers": [[50.0, 2.0, 2.2], [150.0, 2.0, 2.2]], "heat_flow": 0.06}
    check(sp.is_homogeneous(one)
          and not sp.is_homogeneous(dict(one, aquifer=[False, True], velocity=V))
          and sp.is_homogeneous(dict(one, aquifer=[False, True], velocity=0.0)),
          "is_homogeneous: one λ with mixed marks and v is not homogeneous")
    _proj, states = s2_one_soil()
    mixed = gui_adapter.soil_profile_of(states)
    states["subsurface"]["layer_gw"] = [True, True]
    marked = gui_adapter.soil_profile_of(states)
    states["subsurface"]["gw_enabled"] = False
    off = gui_adapter.soil_profile_of(states)
    check(mixed.get("aquifer") == [False, True] and mixed.get("velocity") == V
          and "velocity" not in marked and "velocity" not in off,
          f"soil_profile_of: keys only for mixed marks ({mixed.get('aquifer')}, "
          f"{sorted(marked)}, {sorted(off)})")


# --- final ---------------------------------------------------------------------------------
def part_final():
    section("final: the final check compares v_eff (final_check, final_simulation_config)")
    from backend.services import final_check
    from backend.services.optimization_service import final_simulation_config, soil_averaging_info

    one = {"layers": [[50.0, 2.0, 2.2], [150.0, 2.0, 2.2]], "heat_flow": 0.06,
           "aquifer": [False, True], "velocity": V}
    plain = {k: v for k, v in one.items() if k not in ("aquifer", "velocity")}
    check(final_check.soil_changed(one, 100.0, 120.0) and not final_check.soil_changed(plain, 100.0, 120.0)
          and not final_check.soil_changed(one, 120.0, 120.0),
          "soil_changed by v_eff alone (one λ, 100 m vs 120 m), not without the keys")
    info = soil_averaging_info(one, 100.0, 120.0)
    check(final_check.averaging_changed(info)
          and not final_check.averaging_changed(soil_averaging_info(plain, 100.0, 120.0))
          and close(info["optimization"]["gw_effective"], V * 0.5)
          and close(info["final"]["gw_effective"], V * (70.0 / 120.0)),
          f"averaging_changed by gw_effective ({info['optimization'].get('gw_effective')}, "
          f"{info['final'].get('gw_effective')})")
    _proj, states = s2_one_soil()
    cfg, notes = gui_adapter.build_optimization_config_for_array(1, states, years=10)
    used = cfg.parameters["soil"]["advection"]["velocity"]
    sim_cfg = final_simulation_config(cfg, 120.0, cfg.fixed_positions)
    average = (sim_cfg.metadata or {}).get("soil_average") or {}
    note = [str(n) for n in notes if str(n).startswith("Groundwater:")]
    check(cfg.soil_average_depth == 120.0 and used == f"{V * (70.0 / 120.0)} m/s"
          and sim_cfg.parameters["soil"]["advection"]["velocity"] == f"{V * (70.0 / 120.0)} m/s"
          and close(average.get("gw_effective"), V * (70.0 / 120.0))
          and average.get("gw_aquifer") == 70.0 and len(note) == 1 and "70 of 120 m" in note[0],
          f"S2_length one soil: v_eff at the start length 120 m in the optimization and the "
          f"final simulation ({used}, {average.get('gw_effective')}, {note})")
    at_150 = final_simulation_config(cfg, 150.0, cfg.fixed_positions)
    check(at_150.parameters["soil"]["advection"]["velocity"] == f"{V * (100.0 / 150.0)} m/s",
          f"at 150 m: v · 100/150 ({at_150.parameters['soil']['advection']['velocity']})")
    text = final_check.length_correction_notes({
        "status": "lengthened", "basis": ["soil"], "from": 100.0, "to": 120.0,
        "broken_at_from": [], "lambda_from": 2.0, "lambda_to": 2.0,
        "velocity_from": V * 0.5, "velocity_to": V * (70.0 / 120.0)})
    check(text and "Effective groundwater velocity at 100 m: 5e-08 m/s; at 120 m: 5.83e-08 m/s."
          in str(text[0]), f"the correction note names both velocities ({str(text[0])[-90:]})")


# --- run -----------------------------------------------------------------------------------
def part_run():
    section("run: S2_length with 0-50 m unmarked, optimized once (length correction by v_eff)")
    from backend.services.optimization_service import run_optimization
    import run_checks

    proj, states = s2_one_soil()
    _start, _years, operate, _plants = run_checks._timeline(proj, "1")  # pylint: disable=protected-access
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    t0 = time.perf_counter()
    res = run_optimization(cfg)
    meta = res.metadata or {}
    corr = meta.get("length_correction") or {}
    length = float(res.optimal_length)
    sim = meta.get("simulation")
    average = ((getattr(sim, "metadata", None) or {}).get("soil_average") or {})
    want = 0.0 if length <= 50.0 else V * ((length - 50.0) / length)
    print(f"      optimized in {time.perf_counter() - t0:.1f} s: L = {length:g} m, correction "
          f"{corr.get('status')} {corr.get('from')} -> {corr.get('to')}")
    check(meta.get("length_correction") is not None and corr.get("basis") == ["soil"]
          and "velocity_from" in corr and "velocity_to" in corr,
          f"length correction with the basis ['soil'] ({corr.get('basis')}, "
          f"{corr.get('velocity_from')} -> {corr.get('velocity_to')})")
    check(sim is not None and close(average.get("gw_effective"), want)
          and close(corr.get("velocity_to"), want),
          f"final simulation at L = {length:g} m: gw_effective {average.get('gw_effective')} = "
          f"v · (L - 50) / L = {want}")
    averaging = meta.get("soil_averaging") or {}
    check("gw_effective" in (averaging.get("optimization") or {})
          and "gw_effective" in (averaging.get("final") or {}),
          "metadata['soil_averaging'] carries both effective velocities")


# --- joint ---------------------------------------------------------------------------------
def part_joint():
    section("joint: one velocity, v · the smallest share (multi_system_service._Setup)")
    from backend.services import multi_system_service as mss
    import run_checks

    proj = load(os.path.join(STAGE, "S3_multi_simulation.optigeos"))
    project.shared_subsurface(proj)["layer_gw"] = [False, True, True]
    plants = run_checks._run_plants(proj)  # pylint: disable=protected-access
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    depths = [s.soil_depth for s in cfg.systems]
    setup = mss._Setup(cfg, [s.positions for s in cfg.systems])  # pylint: disable=protected-access
    want = V * min(90.0 / 120.0, 70.0 / 100.0)
    check(sorted(depths) == [100.0, 120.0] and close(setup.base["advection_velocity"], want)
          and all(close(f["advection_velocity"], want) for f in setup.flats),
          f"run depths {depths}: base velocity {setup.base['advection_velocity']} = v · 0.7")
    final = setup.at_lengths([120.0, 90.0])
    want_final = V * min(90.0 / 120.0, 60.0 / 90.0)
    check(final is not setup and close(final.base["advection_velocity"], want_final),
          f"at_lengths([120, 90]): a new set-up with v · 60/90 "
          f"({final.base['advection_velocity']})")
    averages = [setup.soil_average(X) for X in range(len(cfg.systems))]
    check(all(a and a.get("gw_joint") and close(a.get("gw_effective"), want) for a in averages)
          and sorted(a["gw_aquifer"] for a in averages) == [70.0, 90.0],
          f"each system's soil_average: the joint v_eff, its own aquifer "
          f"({[(a.get('gw_aquifer'), a.get('gw_depth')) for a in averages]})")
    same = setup.at_lengths(depths)
    check(same is setup, "at_lengths at the run depths: the run's set-up")


# --- report --------------------------------------------------------------------------------
def part_report():
    section("report: the row v_eff and the sentences (report_facts, report_document)")
    from gui.core import report_document, report_facts, report_lang

    proj, states = s2_one_soil()
    sub = states["subsurface"]
    record = gui_adapter.groundwater_record(sub, 120.0)
    scope = report_facts._groundwater_scope  # pylint: disable=protected-access

    def texts(ground_update):
        facts = report_facts.collect(proj, states, {}, years=10, lang="en")
        facts["ground"].update(ground_update)
        with report_lang.use("en"):
            rows = {row[0]: row for row in report_document._geo_rows(facts)}  # pylint: disable=protected-access
            sentences = report_document._aquifer_sentences(facts["ground"])  # pylint: disable=protected-access
        return rows, " ".join(sentences)

    def fields(found):
        return {"gw_scope": found.get("scope"), "gw_effective": found.get("effective"),
                "gw_aquifer_m": found.get("aquifer"), "gw_aquifer_depth": found.get("depth"),
                "gw_joint": bool(found.get("joint")), "gw_now": found.get("now")}

    # a result with gw_effective
    average = sp.average_summary(sp.average_layers([[50, 2.0, 2.2], [150, 2.0, 2.2]], 120.0), record)
    used = scope(sub, average, 120.0, True)
    rows, text = texts(fields(used))
    row = rows.get("Groundwater: effective velocity v_eff")
    check(used["scope"] == "aquifer" and row is not None and row[1] == "5.833·10⁻⁸"
          and row[3] == "calculated: v · 70/120 (aquifer 70 of 120 m)"
          and "acts only in the layers marked as aquifer (70 of 120 m down to the averaging "
          "depth); the calculation uses the effective velocity v_eff = v · 70/120 = 5.833·10⁻⁸ "
          "m/s." in text,
          f"result with gw_effective: row {row} and sentence 1 ({text[:60]}…)")
    joint = scope(sub, dict(average, gw_joint=True), 120.0, True)
    rows, text = texts(fields(joint))
    row = rows.get("Groundwater: effective velocity v_eff")
    check(row is not None and row[3] == "calculated: smallest effective velocity of the BHE systems"
          and "In the joint calculation one velocity applies to all BHE systems" in text
          and "(this system: aquifer 70 of 120 m)" in text, f"joint result: sentence 3 ({row})")
    old = sp.average_summary(sp.average_layers([[50, 2.0, 2.2], [150, 2.0, 2.2]], 120.0))
    before = scope(sub, old, 120.0, True)
    rows, text = texts(fields(before))
    check(before["scope"] == "whole" and before["now"] is not None
          and "Groundwater: effective velocity v_eff" not in rows
          and "acts on the whole borehole length." in text
          and "This result was calculated with v over the whole borehole length; a new "
          "calculation uses only the layers marked as aquifer (70 of 120 m): v_eff = "
          "5.833·10⁻⁸ m/s." in text,
          f"a result stored before batch P2: the whole-length sentence and sentence 4 ({text[-80:]})")
    fresh = scope(sub, None, 120.0, False)
    blocked = scope(dict(sub, layer_gw=[False, False]), None, 120.0, False)
    marked = scope(dict(sub, layer_gw=[True, True]), None, 120.0, False)
    _rows_b, text_b = texts(fields(blocked))
    _rows_m, text_m = texts(fields(marked))
    check(fresh["scope"] == "aquifer" and close(fresh["effective"], V * (70.0 / 120.0))
          and blocked["scope"] == "blocked" and "the calculation is blocked" in text_b
          and marked["scope"] == "whole" and marked.get("now") is None
          and text_m == "In the calculation the groundwater flow acts on the whole borehole length.",
          f"no result: from the inputs ({fresh['scope']}, {blocked['scope']}, {marked['scope']})")
    facts = report_facts.collect(proj, states, {}, years=10, lang="de")
    check(facts["ground"]["gw_scope"] == "aquifer"
          and close(facts["ground"]["gw_effective"], V * (70.0 / 120.0))
          and facts["ground"]["gw_marked_m"] == 70.0,
          f"collect without a run: scope {facts['ground']['gw_scope']}, "
          f"v_eff {facts['ground']['gw_effective']}")


# --- stage ---------------------------------------------------------------------------------
def part_stage():
    section("stage: the 12 test projects have every layer marked (results unchanged)")
    paths = sorted(glob.glob(os.path.join(STAGE, "*.optigeos")))
    paths.append(os.path.join(ROOT, "test", "Beispielprojekt.optigeos"))
    problems, count = [], 0
    for path in paths:
        name = os.path.basename(path)
        proj = load(path)
        subs = [("site", (proj.get("site") or {}).get("subsurface"))] + [
            (f"arrays/{k}", (a or {}).get("subsurface")) for k, a in (proj.get("arrays") or {}).items()]
        for where, sub in subs:
            if isinstance(sub, dict) and "layer_gw" in sub and not all(sub["layer_gw"]):
                problems.append(f"{name} {where}: {sub['layer_gw']}")
        for key, plant in (proj.get("arrays") or {}).items():
            if not plant or not (plant.get("subsurface") or project.shared_subsurface(proj)):
                continue
            states = plant_states(proj, key)
            sub = states.get("subsurface") or {}
            if not sub.get("layers"):
                continue
            count += 1
            profile = gui_adapter.soil_profile_of(states)
            velocity = gui_adapter.parameters_from_state(states)[0]["soil"].get("advection", {})
            if profile and ("velocity" in profile or "aquifer" in profile):
                problems.append(f"{name} {key}: profile keys {sorted(profile)}")
            if sub.get("gw_enabled") and velocity.get("velocity") != "1e-07 m/s":
                problems.append(f"{name} {key}: advection {velocity}")
            if gui_adapter.aquifer_note(sub, gui_adapter.soil_averaging_depth(states)):
                problems.append(f"{name} {key}: an aquifer note")
    check(len(paths) == 12 and count >= 12 and not problems,
          f"{len(paths)} projects, {count} systems: every layer marked, no profile keys, "
          f"advection 1e-07 m/s, no note {problems}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", default=",".join(PARTS))
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        parser.error(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
    start = time.perf_counter()
    for name in parts:
        try:
            globals()[f"part_{name}"]()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # reported
            import traceback

            traceback.print_exc()
            check(False, f"part {name} raised {type(exc).__name__}: {exc}")
    print(f"\n{time.perf_counter() - start:.1f} s")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    return 1 if FAILED else 0


if __name__ == "__main__":
    CODE = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(CODE)  # pylint: disable=protected-access  # Qt threads: exit at once
