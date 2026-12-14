# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check of the GUI adapter part of batch T2: demand conversion, pipe distance definition,
BHE distance check in the project summary, wording (no window, no run; about 20 s).

    python -B test/checks/adapter_t2_check.py

a. Legacy identity: for every demand in ``test/`` and ``test/stage_checks/`` (19 with a
   profile), as stored and as building load, each without and with domestic hot water
   (15 MWh/a, COP 3.2) and each again with the T2 keys at their legacy values,
   ``gui_adapter.ground_load_profile`` (with and without the split argument) and the load of
   ``demand_from_state`` (leap day dropped, last year repeated, with the operating years of
   the project and without) are ``np.array_equal`` to a copy of the formulas before T2;
   ``plant_peaks`` of S5 (as stored, 3 years, building load with hot water) equals a copy of
   the old scalar ``peak_loads``.  The run note of a building load names the conversion.
b. ``run_cache.inputs_key``: unchanged when the legacy-equivalent keys are added
   (``cooling_mode`` "active", ``dhw_source`` "total", ``cop_mode`` "single", a share and
   monthly values while they are off, ``import``, the legacy ``pipe_distance_definition``)
   and for "passive" on a ground load; changed by ``cooling_mode`` "passive" on a building
   load, monthly COP values, hot water from the file and ``centre_opposite`` on a Double-U.
c. Pipe distance (pipe.md 6 items 2, 3 and the adapter part of 7): the four ways of writing
   70 mm opposite (2U, d_p 32, S1) give r_c 35.000 mm and Rb 0.069875 through
   ``parameters_from_state`` -> ``flatten_parameters`` -> ``build_resistances``, equal to the
   core's multipole matrix of explicit pipe positions (and pygfunction when installed); the
   legacy 70 mm adjacent gives 0.049071; 1U 83 mm centre == 49.6 mm clear; the flat
   ``pipe_distance`` of every stage project is its stored value (the string of before T2);
   ``pipe_distance_text`` in English and German.
d. Project summary: the BHE distance row of a 4×3 grid at 6 m with d_min 8 carries the pair
   warning (17 pairs, the first 10 named; a warning, not an issue); a plausibility finding on
   d_min lands on that row; the labels "BHE distance" / "Property distance" / "Initial
   layout" / "Pipe distance"; the demand rows (data, cooling, COP, hot water from the file,
   year-1 ground load); every stage project builds its summary.
e. The strict set-up check: 2U DN50 at 70 mm opposite stops with the message in user terms
   (single run and joint run with the system's name); the displays never raise.
f. C23: hot water from the file adds ``profile_dhw · (1 − 1/COP)`` per value in
   ``demand_from_state``; ``dhw_load`` is None; a short or invalid column gives the
   ``dhw_problem`` text and stops the run; no annual total is needed; the run note.
g. Texts: the config messages (BHE distance, property distance, initial layout), the
   plausibility labels, no "plant" / "start layout" in the user-visible literals of the four
   adapter files, every ``translate`` / ``QT_TRANSLATE_NOOP`` call on one line.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import ast
import copy
import glob
import json
import math
import os
import re
import sys
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))

import numpy as np  # noqa: E402

import run_checks  # noqa: E402
from backend.models import timestep  # noqa: E402
from backend.models.peaks import PeakLoads, window_end_h  # noqa: E402

FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return ok


def raises(fn, *words):
    """``(ok, message)``: ``fn()`` raised a ValueError whose message has every word."""
    try:
        fn()
    except ValueError as exc:
        text = str(exc)
        return all(w in text for w in words), text
    return False, "(no error)"


# ---------------------------------------------------------------------------
# copies of the formulas before T2 (gui_adapter.ground_load_profile, _demand_notes,
# monthly_table.peak_loads)
# ---------------------------------------------------------------------------
def ref_safe_float(text):
    if text is None:
        return None
    try:
        s = str(text).strip().replace(",", ".")
        return float(s) if s else None
    except ValueError:
        return None


def ref_finite(value):
    number = ref_safe_float(value)
    return number if number is not None and math.isfinite(number) else None


def ref_building_to_ground(load_w, cop, eer):
    out = np.array(load_w, dtype=float)
    heating = out > 0
    cooling = out < 0
    if cop and cop > 0:
        out[heating] = out[heating] * (1.0 - 1.0 / cop)
    if eer and eer > 0:
        out[cooling] = out[cooling] * (1.0 + 1.0 / eer)
    return out


def ref_split_building_to_ground(heat_w, cool_w, cop, eer):
    heat = np.array(heat_w, dtype=float)
    cool = np.array(cool_w, dtype=float)
    if cop and cop > 0:
        heat = heat * (1.0 - 1.0 / cop)
    if eer and eer > 0:
        cool = cool * (1.0 + 1.0 / eer)
    return heat - cool


def ref_dhw_ground_w(demand):
    demand = demand or {}
    if not demand.get("dhw"):
        return None
    total, cop = ref_finite(demand.get("dhw_total")), ref_finite(demand.get("dhw_cop"))
    if total is None or total < 0 or cop is None or cop < 1:
        return None
    building_w = total * 1e6 / timestep.HOURS_PER_YEAR
    return building_w * (1.0 - 1.0 / cop)


def ref_ground_load_profile(demand, values=None, split=None):
    demand = demand or {}
    arr = np.asarray(demand.get("profile_values") if values is None else values, dtype=float)
    arr = arr.ravel()
    if demand.get("source") == "building":
        cop = ref_safe_float(demand.get("cop")) or 4.0
        eer = ref_safe_float(demand.get("eer")) or 5.0
        if split is not None:
            arr = ref_split_building_to_ground(split[0], split[1], cop, eer)
        else:
            arr = ref_building_to_ground(arr, cop, eer)
    elif split is not None:
        arr = np.asarray(split[0], dtype=float) - np.asarray(split[1], dtype=float)
    ground_w = ref_dhw_ground_w(demand)
    if ground_w is None:
        return arr
    return np.asarray(arr, dtype=float) + ground_w


def ref_profile_split(demand, size):
    heat, cool = (demand or {}).get("profile_heat"), (demand or {}).get("profile_cool")
    if heat is None or cool is None:
        return None
    heat = np.asarray(heat, dtype=float).ravel()
    cool = np.asarray(cool, dtype=float).ravel()
    if heat.size != int(size) or cool.size != int(size):
        return None
    return heat, cool


def ref_demand_from_state(demand, years=None):
    """The load of ``gui_adapter.demand_from_state`` before T2 (stored values only)."""
    arr = np.asarray(demand["profile_values"], dtype=float).ravel()
    split = ref_profile_split(demand, arr.size)
    arr = ref_ground_load_profile(demand, arr, split)
    repeat = bool(demand.get("repeat_last_year"))
    partial = timestep.partial_years(arr.size, years) if repeat else None
    if partial is not None:
        arr, _leap = timestep.drop_leap_day(arr, partial[1])
        arr, _repeated = timestep.repeat_last_year(arr, years)
    else:
        arr, _leap = timestep.drop_leap_day(arr, years)
    return arr


def ref_peak_loads(demand, n_values, *, cop, eer, dhw_w):
    """monthly_table.peak_loads before T2 (scalar factors, constant hot water)."""
    from gui.core import monthly_table

    peaks = monthly_table.read_peaks(demand)
    if not any(peaks[kind] for kind in monthly_table.KINDS):
        return None
    n = int(n_values)
    values = np.asarray(demand["profile_values"], dtype=float).ravel()
    run_years, n_stored = n // 12, values.size // 12
    problem = monthly_table.peak_problem(demand, run_years)
    if problem:
        raise ValueError(problem)
    building = (demand or {}).get("source") == "building"
    g_h = 1.0 - 1.0 / cop if building and cop and cop > 0 else 1.0
    g_c = 1.0 + 1.0 / eer if building and eer and eer > 0 else 1.0
    dhw = float(dhw_w or 0.0)
    arrays = {f"{kind}_{name}": np.zeros(n) for kind in monthly_table.KINDS
              for name in ("dp", "hours", "end_h")}
    arrays.update({f"{kind}_load_w": np.full(n, np.nan) for kind in monthly_table.KINDS})
    year_cache = {}
    for y in range(run_years):
        stored = min(y, n_stored - 1)
        if stored not in year_cache:
            year_cache[stored] = monthly_table.year_means(demand, stored)
        q_h, q_c = year_cache[stored]
        for month in range(1, 13):
            i, m = 12 * y + month - 1, month - 1
            mean = g_h * q_h[m] - g_c * q_c[m] + dhw
            for kind in monthly_table.KINDS:
                peak = peaks[kind].get(month)
                if peak is None:
                    continue
                if kind == "heat":
                    dp = max(g_h * (float(peak.power_w) - q_h[m]) + g_c * q_c[m], 0.0)
                else:
                    dp = min(-(g_c * (float(peak.power_w) - q_c[m]) + g_h * q_h[m]), 0.0)
                if dp == 0.0:
                    continue
                hours = monthly_table._valid_hours(peak.hours)  # pylint: disable=protected-access
                arrays[f"{kind}_dp"][i] = dp
                arrays[f"{kind}_hours"][i] = hours
                arrays[f"{kind}_end_h"][i] = window_end_h(peak.position, hours)
                arrays[f"{kind}_load_w"][i] = mean + dp
    return PeakLoads(**arrays)


def peaks_equal(a, b):
    if a is None or b is None:
        return a is None and b is None
    names = ("dp", "hours", "end_h", "load_w")
    return all(np.array_equal(getattr(a, f"{kind}_{name}"), getattr(b, f"{kind}_{name}"),
                              equal_nan=True)
               for kind in ("heat", "cool") for name in names)


# ---------------------------------------------------------------------------
# projects
# ---------------------------------------------------------------------------
def project_paths():
    paths = sorted(glob.glob(os.path.join(ROOT, "test", "*.optigeos")))
    return paths + sorted(glob.glob(os.path.join(ROOT, "test", "stage_checks", "*.optigeos")))


def operating_years(project, key):
    """The array's operating years on the project's timeline (None when not given)."""
    from gui.core import project as project_mod

    try:
        start, end = project_mod.timeline(project).get(str(key), ("", ""))
        start, end = int(start or 0), int(end or 0)
    except (TypeError, ValueError):
        return None
    return end - start if 0 <= start < end else None


def stored_demands():
    found = []
    for path in project_paths():
        with open(path, encoding="utf-8") as handle:
            project = json.load(handle)
        for key, states in sorted((project.get("arrays") or {}).items()):
            demand = (states or {}).get("demand") or {}
            if demand.get("profile_values"):
                name = f"{os.path.basename(path)} #{key}"
                found.append((name, demand, operating_years(project, key)))
    return found


def stage_states(name, key="1"):
    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks", name + ".optigeos"))
    return project, run_checks._plant_states(project, key)


# ---------------------------------------------------------------------------
# a  legacy identity of the demand path
# ---------------------------------------------------------------------------
def section_a():
    from gui.core import gui_adapter as ga

    print("\na. Legacy identity of ground_load_profile, demand_from_state and plant_peaks")
    demands = stored_demands()
    check(len(demands) == 19, f"19 stored demands with a profile ({len(demands)})")
    dhw = {"dhw": True, "dhw_total": "15", "dhw_cop": "3.2"}
    legacy = {"cooling_mode": "active", "cop_mode": "single", "dhw_source": "total"}
    compared = 0
    bad = []
    for name, demand, years in demands:
        arr = np.asarray(demand["profile_values"], dtype=float)
        split = ref_profile_split(demand, arr.size)
        for variant in (
            dict(demand),
            dict(demand, source="building"),
            dict(demand, **dhw),
            dict(demand, source="building", **dhw),
        ):
            for keys in ({}, legacy):
                d = dict(variant, **keys)
                ref = ref_ground_load_profile(d, arr, split)
                got = ga.ground_load_profile(d, arr, split)
                plain = ga.ground_load_profile(d)
                compared += 2
                if not (np.array_equal(ref, got) and np.array_equal(ref_ground_load_profile(d), plain)):
                    bad.append(f"{name} ground_load_profile {d.get('source')} {d.get('dhw')} {bool(keys)}")
                for yrs in {None, years}:
                    compared += 1
                    load, _note = ga.demand_from_state({"demand": d}, yrs)
                    if not np.array_equal(ref_demand_from_state(d, yrs), load):
                        bad.append(f"{name} demand_from_state years={yrs} {d.get('source')}")
    check(not bad, f"equal to the formulas before T2 in {compared} cases {bad[:3] or ''}")

    s5 = next(d for name, d, _y in demands if name.startswith("S5_monthly_peaks"))
    for label, demand, n in (
        ("S5 as stored", s5, 12),
        ("S5 as stored, 3 years", s5, 36),
        ("S5 building load + hot water, 2 years", dict(s5, source="building", **dhw), 24),
    ):
        cop = ref_safe_float(demand.get("cop")) or 4.0
        eer = ref_safe_float(demand.get("eer")) or 5.0
        ref = ref_peak_loads(demand, n, cop=cop, eer=eer, dhw_w=ref_dhw_ground_w(demand) or 0.0)
        got, notes = ga.plant_peaks({"demand": demand}, np.zeros(n), "S5")
        check(peaks_equal(ref, got) and len(notes) == 1,
              f"plant_peaks {label}: equal to the scalar path before T2")

    _project, states = stage_states("S1_simulation")
    building = copy.deepcopy(states)
    building["demand"]["source"] = "building"
    _load, note = ga.demand_from_state(building, 10)
    check("building load → ground load: COP 4.5, chiller EER 5.2, 8760 values" in note,
          f"run note of a legacy building load names the conversion: {note[:90]}")
    building["demand"]["cooling_mode"] = "passive"
    _load, note = ga.demand_from_state(building, 10)
    check("COP 4.5, free cooling, 8760 values" in note, "... and free cooling")
    _load, note = ga.demand_from_state(states, 10)
    check(note.startswith("Load profile: imported (ground load, 8760 values)."),
          "the ground-load run note is unchanged")


# ---------------------------------------------------------------------------
# b  inputs_key
# ---------------------------------------------------------------------------
def section_b():
    from gui.core import pipe_spacing, run_cache
    from gui.core import gui_adapter as ga

    print("\nb. inputs_key with the T2 keys")
    project, _states = stage_states("S1_simulation")
    base = run_cache.copy_inputs(project)
    key0 = run_cache.inputs_key(base)

    def variant(change, inputs=None):
        data = copy.deepcopy(base if inputs is None else inputs)
        change(data["arrays"]["1"])
        return data, run_cache.inputs_key(data)

    def legacy_keys(st):
        d = st["demand"]
        d.update(cooling_mode="active", dhw_source="total", cop_mode="single",
                 free_cooling_share="50", cop_monthly=["4"] * 12, eer_monthly=["5"] * 12,
                 profile_dhw=[1.0] * 3,
                 **{"import": {"origin": "file", "file": "x.csv", "date": "2026-11-25"}})
        ews = st["ews"]
        ews[pipe_spacing.KEY] = pipe_spacing.LEGACY[ga.bhe_type_from_name(ews.get("ews_type_name"))]

    _data, key = variant(legacy_keys)
    check(key == key0, "legacy-equivalent demand keys, an import record and the legacy pipe "
          "definition leave the key unchanged")
    _data, key = variant(lambda st: st["demand"].update(cooling_mode="passive"))
    check(key == key0, "cooling_mode 'passive' on a ground load leaves the key unchanged")
    building, key_b = variant(lambda st: st["demand"].update(source="building"))
    check(key_b != key0, "source building changes the key (as before T2)")
    _data, key = variant(lambda st: st["demand"].update(cooling_mode="active"), building)
    check(key == key_b, "building load + cooling_mode 'active' (legacy) = without the key")
    _data, key = variant(lambda st: st["demand"].update(cooling_mode="passive"), building)
    check(key != key_b, "building load + cooling_mode 'passive' changes the key")
    _data, key2 = variant(lambda st: st["demand"].update(cooling_mode="mixed",
                                                         free_cooling_share="50"), building)
    _data, key3 = variant(lambda st: st["demand"].update(cooling_mode="mixed",
                                                         free_cooling_share="40"), building)
    check(len({key_b, key2, key3}) == 3, "mixed cooling and its share count")
    _data, key = variant(lambda st: st["demand"].update(cop_mode="monthly",
                                                        cop_monthly=["4"] * 12), building)
    check(key != key_b, "monthly COP values change the key")
    _data, key = variant(lambda st: st["demand"].update(dhw=True, dhw_cop="3", dhw_source="profile",
                                                        profile_dhw=[1.0] * 8760))
    _data, key_tot = variant(lambda st: st["demand"].update(dhw=True, dhw_cop="3", dhw_total="5"))
    check(key != key0 and key_tot != key0 and key != key_tot,
          "hot water from the file and the annual total change the key differently")
    _data, key = variant(lambda st: st["ews"].update({pipe_spacing.KEY: "centre_opposite"}))
    check(key != key0, "centre_opposite on a Double-U changes the key")
    project4, _states4 = stage_states("S4_sim2")
    base4 = run_cache.copy_inputs(project4)
    key4 = run_cache.inputs_key(base4)
    _data, key = variant(lambda st: st["ews"].update({pipe_spacing.KEY: "centre_adjacent"}), base4)
    check(key == key4, "centre_adjacent on a Single-U (= its legacy centre_opposite) keeps the key")
    _data, key = variant(lambda st: st["ews"].update({pipe_spacing.KEY: "clear_opposite"}), base4)
    check(key != key4, "clear_opposite on a Single-U changes the key")
    check(base == run_cache.copy_inputs(project), "inputs_key does not change its inputs")


# ---------------------------------------------------------------------------
# c  pipe distance: resistances, flat values, texts
# ---------------------------------------------------------------------------
def explicit_positions(value, code, d_p, bhe_type):
    """Pipe centres [mm] straight from the words of the definition (not via pipe_spacing)."""
    if bhe_type == "1U":
        cc = value + d_p if code.startswith("clear") else value
        return [(cc / 2, 0.0), (-cc / 2, 0.0)]
    if code in ("centre_opposite", "clear_opposite"):
        o = value if code == "centre_opposite" else value + d_p
        return [(o / 2, 0.0), (0.0, o / 2), (-o / 2, 0.0), (0.0, -o / 2)]
    a = value if code == "centre_adjacent" else value + d_p
    return [(a / 2, a / 2), (-a / 2, a / 2), (-a / 2, -a / 2), (a / 2, -a / 2)]


def section_c():
    from backend.adapters import params_builder
    from backend.services import simulation_service
    from gui.core import gui_adapter as ga
    from gui.core import pipe_spacing
    from optigeos_v2.src import FLS_classes, bhe_resistances

    print("\nc. Pipe distance definition through the calculation")
    captured = []
    orig2, orig1 = FLS_classes.trcm_params_2U, FLS_classes.trcm_params_1U

    def cap2(**kw):
        p = orig2(**kw)
        captured.append(("2U", kw, p))
        return p

    def cap1(**kw):
        p = orig1(**kw)
        captured.append(("1U", kw, p))
        return p

    try:
        import pygfunction as gt
    except ImportError:
        gt = None

    def tool_path(states, value_text, code, bhe_type):
        st = copy.deepcopy(states)
        st["ews"]["ews"]["Mittenabstand U-Rohr"] = value_text
        if code is None:
            st["ews"].pop(pipe_spacing.KEY, None)
        else:
            st["ews"][pipe_spacing.KEY] = code
        nested, _notes = ga.parameters_from_state(st, strict=True)
        flat = params_builder.flatten_parameters(nested)
        captured.clear()
        simulation_service.build_resistances(flat, bhe_type, 1, 100.0)
        _kind, kw, p = captured[-1]
        r_c = kw["r_c"] if bhe_type == "2U" else kw["x_p"]
        geom = st["ews"]["ews"]
        d_p = float(geom["Außendurchmesser"])
        used = ga.pipe_distance_definition(st["ews"])
        pos = [(x / 1000.0, y / 1000.0)
               for x, y in explicit_positions(float(value_text), used, d_p, bhe_type)]
        R = bhe_resistances.multipole_resistance_matrix(pos, kw["r_p"], kw["r_b"], kw["k_s"],
                                                        kw["k_g"], kw["R_p"], J=10)
        rb_matrix = bhe_resistances.borehole_resistance(R)
        rb_pyg = None
        if gt is not None:
            Rg, _Rd = gt.pipes.thermal_resistances(pos, kw["r_p"], kw["r_b"], kw["k_s"], kw["k_g"],
                                                   kw["R_p"], J=10)
            rb_pyg = 1.0 / np.linalg.inv(Rg).sum()
        return r_c * 1000.0, p["Rb"], rb_matrix, rb_pyg, flat["pipe_distance"]

    FLS_classes.trcm_params_2U, FLS_classes.trcm_params_1U = cap2, cap1
    try:
        _project, s1 = stage_states("S1_simulation")
        d_p = 32.0
        ways = [
            ("70", "centre_opposite"),
            (repr(70.0 / math.sqrt(2)), "centre_adjacent"),
            ("38", "clear_opposite"),
            (repr(70.0 / math.sqrt(2) - d_p), "clear_adjacent"),
        ]
        rows = [tool_path(s1, v, c, "2U") for v, c in ways]
        check(all(abs(r[0] - 35.0) < 1e-9 for r in rows),
              f"2U, four ways of 70 mm opposite: r_c {[round(r[0], 6) for r in rows]} mm")
        check(all(round(r[1], 6) == 0.069875 for r in rows),
              f"... Rb {[round(r[1], 6) for r in rows]} m·K/W (0.069875)")
        check(all(abs(r[1] - r[2]) <= 1e-9 * r[2] for r in rows),
              "... equal to the core's multipole matrix of explicit positions (rel 1e-9)")
        if gt is not None:
            check(all(abs(r[1] - r[3]) <= 1e-9 * r[3] for r in rows),
                  "... and to pygfunction (rel 1e-9)")
        else:
            print("note  pygfunction not installed: its comparison is skipped")
        legacy = tool_path(s1, "70", None, "2U")
        check(round(legacy[1], 6) == 0.049071 and abs(legacy[0] - 49.49747468305833) < 1e-9
              and legacy[4] == 0.07,
              f"legacy 70 mm (no key = adjacent): Rb {legacy[1]:.6f}, r_c {legacy[0]:.3f} mm, "
              f"flat pipe_distance {legacy[4]} m")
        _project, s4 = stage_states("S4_sim2")
        centre = tool_path(s4, "83", "centre_opposite", "1U")
        clear = tool_path(s4, "49.6", "clear_opposite", "1U")
        check(abs(centre[0] - 41.5) < 1e-9 and abs(clear[0] - 41.5) < 1e-9
              and abs(centre[1] - clear[1]) <= 1e-12 * centre[1] and round(centre[1], 6) == 0.203672,
              f"1U: 83 mm centre == 49.6 mm clear (x_p {centre[0]:.4f} / {clear[0]:.4f} mm, Rb "
              f"{centre[1]:.6f})")
    finally:
        FLS_classes.trcm_params_2U, FLS_classes.trcm_params_1U = orig2, orig1

    # every stage project: the value passed exactly as before T2
    bad, count = [], 0
    for path in project_paths():
        project = run_checks._load_project(path)
        for key, raw in sorted((project.get("arrays") or {}).items()):
            geom = ((raw or {}).get("ews") or {}).get("ews") or {}
            text = geom.get("Mittenabstand U-Rohr")
            if ga.safe_float(text) is None:
                continue
            count += 1
            states = run_checks._plant_states(project, key)
            nested, _notes = ga.parameters_from_state(states, strict=True)
            flat = params_builder.flatten_parameters(nested)
            stored = ga.safe_float(text)
            same = nested["bhe"]["pipe_distance"] == f"{stored} mm"
            if not same or not math.isclose(flat["pipe_distance"], stored / 1000.0, rel_tol=1e-12):
                bad.append(f"{os.path.basename(path)} #{key}")
    check(count == 19 and not bad,
          f"{count} stored BHE states: the flat pipe_distance is the stored value {bad or ''}")

    ews = {"ews_type_name": "Doppel-U PE100 32x2.9mm", "ews": {"Mittenabstand U-Rohr": "70"},
           pipe_spacing.KEY: "centre_opposite"}
    german = ga.pipe_distance_text(ews, german=True)
    english = ga.pipe_distance_text(ews)
    check(german == "70 mm (Mittelpunktabstand gegenüberliegender Rohre)",
          f"pipe_distance_text German: {german}")
    check(english == "70 mm (centre distance of opposite pipes)", f"... English: {english}")
    legacy_ews = {"ews_type_name": "Doppel-U", "ews": {"Mittenabstand U-Rohr": "70,5"}}
    check(ga.pipe_distance_text(legacy_ews) == "70.5 mm (centre distance of adjacent pipes)"
          and ga.pipe_distance_text({"ews": {"Mittenabstand U-Rohr": " "}}) is None,
          "... without a key: the legacy meaning (decimal comma read); blank: None")
    check(ga.PIPE_DISTANCE_FIELD == "Mittenabstand U-Rohr"
          and ga.pipe_distance_definition({}) == "centre_adjacent"
          and ga.pipe_distance_definition({"ews_type_name": "Einfach-U",
                                           pipe_spacing.KEY: "clear_adjacent"}) == "clear_opposite"
          and ga.pipe_distance_definition_is_legacy({"ews_type_name": "Einfach-U",
                                                     pipe_spacing.KEY: "centre_adjacent"})
          and not ga.pipe_distance_definition_is_legacy(ews),
          "pipe_distance_definition / _is_legacy: resolved and normalized per type")
    internal = ga.pipe_distance_internal_mm(
        {"ews_type_name": "Doppel-U", "ews": {"Mittenabstand U-Rohr": "38"},
         pipe_spacing.KEY: "clear_opposite"}, d_p_default=32.0)
    check(abs(internal - 70.0 / math.sqrt(2)) < 1e-12 and ga.pipe_distance_internal_mm({}) is None,
          f"pipe_distance_internal_mm: 38 mm clear opposite with d_p 32 -> {internal:.6f} mm")


# ---------------------------------------------------------------------------
# d  project summary
# ---------------------------------------------------------------------------
def grid_rows():
    """A 4×3 grid of BHEs 6 m apart, saved with 9 decimals (the table's frame)."""
    from gui.core import geo

    ref = geo._resolve_ref(None)  # pylint: disable=protected-access
    xy = np.array([[6.0 * i, 6.0 * j] for j in range(3) for i in range(4)])
    pairs = geo.metres_to_latlon_pairs(xy, ref)
    return [[f"BHE-{k + 1}", f"{lat:.9f}", f"{lon:.9f}"] for k, (lat, lon) in enumerate(pairs)]


def summary_rows(states, simulation=True, optimization=False):
    from gui.core.project_summary import build_plant_summary

    summary = build_plant_summary({"name": "P", "states": states, "start": "0", "end": "10",
                                   "simulation": simulation, "optimization": optimization})
    return summary, {(s.number, r.label): r for s in summary.sections for r in s.rows}


def section_d():
    from gui.core import geo, pipe_spacing
    from gui.core import gui_adapter as ga

    print("\nd. Project summary rows")
    _project, s1 = stage_states("S1_simulation")
    states = copy.deepcopy(s1)
    states["config"] = {"depth": "100", "table_data": grid_rows()}
    states["boundary"] = dict(states.get("boundary") or {}, d_min="8")
    summary, rows = summary_rows(states)
    row = rows.get((3, "BHE distance"))
    pairs = geo.bhes_too_close(states["config"], 8.0)
    want = ("BHE pairs closer than 8 m: "
            + ", ".join(f"{a}–{b} ({m:.2f} m)" for a, b, m in pairs[:10]) + " …")
    check(len(pairs) == 17 and row is not None and not row.issue and row.warning == want
          and row.warning.count("(6.00 m)") == 10,
          f"BHE distance row: a warning (not an issue) naming 10 of 17 pairs: {row.warning[:70]}…")
    check(summary.sections[2].title == "System configuration"
          and (3, "Property distance") in rows
          and rows[(3, "Property distance")].value == "4 m (blank: half the BHE distance)",
          "section 'System configuration', row 'Property distance' (blank: half the BHE distance)")
    states["boundary"]["d_min"] = "6"
    _summary, rows = summary_rows(states)
    check(not rows[(3, "BHE distance")].warning, "d_min 6: no pair warning (C24 tolerance)")
    states["boundary"]["d_min"] = "2"
    summary, rows = summary_rows(states)
    labels = [r.label for r in summary.sections[2].rows]
    check(labels.count("BHE distance") == 1 and "Unusual value" in rows[(3, "BHE distance")].warning,
          f"a plausibility finding on d_min lands on the BHE distance row: "
          f"{rows[(3, 'BHE distance')].warning}")
    check(rows[(2, "Pipe distance")].value == "70 mm (centre distance of adjacent pipes)"
          and not rows[(2, "Pipe distance")].issue,
          f"pipe row: {rows[(2, 'Pipe distance')].value}")
    states["ews"] = dict(states["ews"], **{pipe_spacing.KEY: "centre_opposite"})
    _summary, rows = summary_rows(states)
    check(rows[(2, "Pipe distance")].value == "70 mm (centre distance of opposite pipes)",
          "... with centre_opposite")

    # the demand rows
    demand = copy.deepcopy(s1["demand"])
    demand.update(source="building", cop="4.5", eer="5.2", cooling_mode="passive", dhw=True,
                  dhw_cop="3.2", dhw_source="profile",
                  profile_dhw=[2000.0] * len(demand["profile_values"]),
                  **{"import": {"origin": "file", "file": "office.xlsx", "sheet": "Lasten"}})
    states = copy.deepcopy(s1)
    states["demand"] = demand
    _summary, rows = summary_rows(states)
    info = ga.demand_model.summary(demand, 10)
    ext, inj = info.annual["extraction"], info.annual["injection"]
    check(rows[(4, "Data")].value == "File office.xlsx, sheet Lasten"
          and rows[(4, "Cooling")].value == "Free cooling (passive)"
          and rows[(4, "COP")].value == "4.5" and (4, "EER") not in rows,
          "demand rows: data (file, sheet), cooling 'Free cooling (passive)', COP, no EER row")
    dhw_row = rows[(4, "Domestic hot water")]
    expected = 2000.0 * 8760 / 1e6 * (1 - 1 / 3.2)
    check(dhw_row.value == f"Yes, from the load file, COP 3.2 → {expected:.1f} MWh/a from the ground"
          and not dhw_row.issue, f"hot water from the file: {dhw_row.value}")
    check(rows[(4, "Ground load (year 1)")].value
          == f"Extraction {ext:.1f} MWh/a, injection {inj:.1f} MWh/a",
          f"year-1 ground load: {rows[(4, 'Ground load (year 1)')].value}")
    demand.update(cooling_mode="mixed", free_cooling_share="40", cop_mode="monthly",
                  cop_monthly=["3.9"] + [""] * 10 + ["5.2"], dhw_source="total", dhw_total="15")
    _summary, rows = summary_rows(states)
    check(rows[(4, "Cooling")].value == "Free cooling (40 %) and chiller"
          and rows[(4, "COP")].value == "Monthly values 3.9–5.2"
          and rows[(4, "EER")].value == "5.2" and rows[(4, "Free-cooling share")].value == "40 %"
          and rows[(4, "Domestic hot water")].value
          == "Yes, 15 MWh/a, COP 3.2 → 10.3 MWh/a from the ground",
          "mixed cooling, monthly COP, share, hot water as annual total")
    demand.update(cop="", cop_monthly=["4"] * 12)
    _summary, rows = summary_rows(states)
    blank_ok = not rows[(4, "COP")].issue
    demand.update(cop_monthly=["4"] * 11 + [""])
    _summary, rows = summary_rows(states)
    check(blank_ok and rows[(4, "COP")].issue == "Value is missing",
          "a blank single COP is an issue only while a month uses it")
    states["demand"] = {k: v for k, v in s1["demand"].items()}
    states["demand"]["template_name"] = "Office building"
    _summary, rows = summary_rows(states)
    check(rows[(4, "Data")].value == "Template: Office building", "data row of a template")
    # S1 keeps its values with an empty profile_path: a profile saved before T2
    _summary, rows = summary_rows(s1)
    check(rows[(4, "Data")].value == "Saved profile (before the import assistant)"
          and (4, "Cooling") not in rows,
          f"S1 (ground load saved before T2): '{rows[(4, 'Data')].value}', no cooling row")
    states["demand"] = dict(s1["demand"], profile_path="C:/data/S1_load.csv")
    _summary, rows = summary_rows(states)
    check(rows[(4, "Data")].value == "File S1_load.csv", "... with a profile_path: 'File S1_load.csv'")

    # every stage project builds its summary; the initial-layout row
    bad = []
    for path in project_paths():
        project = run_checks._load_project(path)
        for key in sorted(project.get("arrays") or {}):
            try:
                summary_rows(run_checks._plant_states(project, key), True, True)
            except Exception as exc:  # pylint: disable=broad-except
                bad.append(f"{os.path.basename(path)} #{key}: {exc!r}")
    check(not bad, f"the summary of every array of every project builds {bad[:2] or ''}")
    _project, s2 = stage_states("S2_systemdesign_pilots")
    _summary, rows = summary_rows(s2, False, True)
    check((6, "Initial layout") in rows and not rows[(6, "Initial layout")].issue,
          f"section 6 'Initial layout': {rows.get((6, 'Initial layout')).value}")
    s2 = copy.deepcopy(s2)
    del s2["config"]["start_layout"]
    _summary, rows = summary_rows(s2, False, True)
    check(rows[(6, "Initial layout")].issue
          == "No initial layout: compute it in the system configuration (Borehole field)",
          f"... missing: {rows[(6, 'Initial layout')].issue}")


# ---------------------------------------------------------------------------
# e  strict geometry check
# ---------------------------------------------------------------------------
def section_e():
    from gui.core import gui_adapter as ga
    from gui.core import pipe_spacing

    print("\ne. Set-up message for an impossible BHE geometry")
    _project, s1 = stage_states("S1_simulation")
    states = copy.deepcopy(s1)
    states["ews"]["ews"].update({"Außendurchmesser": "50", "Mittenabstand U-Rohr": "70",
                                 "Bohrlochdurchmesser": "180"})
    states["ews"][pipe_spacing.KEY] = "centre_opposite"
    want = ("The BHE geometry is not possible: the pipes overlap (pipe distance 70 mm, centre "
            "distance of opposite pipes; outside diameter 50 mm; borehole diameter 180 mm). "
            "Correct it in the BHE window.")
    ok, msg = raises(lambda: ga.parameters_from_state(states, strict=True), want)
    check(ok, f"2U DN50 at 70 mm opposite, strict: {msg}")
    try:
        ga.parameters_from_state(states)
        ga.pipe_geometry_message(s1)
        quiet = True
    except ValueError:
        quiet = False
    check(quiet and ga.pipe_geometry_message(s1) == "" and ga.pipe_geometry_message(states) == want,
          "the displays (strict False) never raise; S1 as stored has no problem")
    ok, msg = raises(lambda: ga.build_simulation_config_for_array(1, states, years=10), want)
    check(ok, "the simulation builder stops with it")
    wide = copy.deepcopy(states)
    wide["ews"]["ews"]["Bohrlochdurchmesser"] = "110"
    wide["ews"]["ews"]["Mittenabstand U-Rohr"] = "72"
    ok, msg = raises(lambda: ga.parameters_from_state(wide, strict=True),
                     "the pipes extend outside the borehole")
    check(ok, f"72 mm opposite in 110 mm: outside: {msg}")
    project, _ = stage_states("S3_multi_simulation")
    plants = run_checks._run_plants(project)
    plants = copy.deepcopy(plants)
    plants[-1]["states"]["ews"]["ews"].update({"Außendurchmesser": "50", "Mittenabstand U-Rohr": "70",
                                               "Bohrlochdurchmesser": "180"})
    plants[-1]["states"]["ews"][pipe_spacing.KEY] = "centre_opposite"
    name = ga._plant_label(plants[-1].get("name"), int(plants[-1]["index"]))  # pylint: disable=protected-access
    ok, msg = raises(lambda: ga.build_multi_system_config(plants), f"{name}: {want}")
    check(ok, f"the joint run names the BHE system: {msg[:60]}…")
    touching = copy.deepcopy(s1)
    touching["ews"]["ews"]["Mittenabstand U-Rohr"] = "32"  # adjacent pipes touch (legacy 2U)
    check(ga.pipe_geometry_message(touching) == "", "touching pipes are no problem (tolerance)")


# ---------------------------------------------------------------------------
# f  hot water from the file (C23)
# ---------------------------------------------------------------------------
def section_f():
    from gui.core import gui_adapter as ga

    print("\nf. Hot water from a file column")
    _project, s1 = stage_states("S1_simulation")
    base = copy.deepcopy(s1["demand"])
    base["source"] = "building"
    n = len(base["profile_values"])
    column = 1500.0 + 500.0 * np.sin(np.arange(n) * 2 * np.pi / 24.0)
    demand = dict(base, dhw=True, dhw_cop="3.2", dhw_source="profile", profile_dhw=column.tolist())
    demand.pop("dhw_total", None)
    load, note = ga.demand_from_state({"demand": demand}, 10)
    expected = ref_ground_load_profile(base) + column * (1.0 - 1.0 / 3.2)
    check(np.array_equal(load, expected),
          "demand_from_state adds profile_dhw·(1 − 1/COP) per value (bit for bit)")
    check(ga.dhw_load(demand) is None and ga.dhw_problem(demand) == "",
          "dhw_load is None for the file column; no annual total needed")
    energy = column.sum() / 1e6 * (1.0 - 1.0 / 3.2)
    check(f"Domestic hot water: from the load file ({energy:.1f} MWh/a from the ground in year 1, "
          "COP 3.2), added to the ground load per time step." in note, f"run note: {note[-120:]}")
    text = ("Domestic hot water from the file is switched on, but the project has no hot-water "
            "values that fit the load profile: please import the file again in the heating / "
            "cooling demand window.")
    for label, bad in (("short", column[:-1].tolist()), ("NaN", [float("nan")] + column[1:].tolist()),
                       ("negative", [-1.0] + column[1:].tolist()), ("missing", None)):
        d = dict(demand, profile_dhw=bad)
        if bad is None:
            d.pop("profile_dhw")
        ok, msg = raises(lambda d=d: ga.demand_from_state({"demand": d}, 10), text)
        check(ga.dhw_problem(d) == text and ok, f"{label} column: dhw_problem and the run stops")
    d = dict(demand, dhw_cop="0.5")
    check(ga.dhw_problem(d).startswith("Domestic hot water is switched on, but its COP"),
          "the COP rule (1 or more) stays for the file column")
    check(ga.dhw_load(dict(base, dhw=True, dhw_total="15", dhw_cop="3.2")).ground_mwh > 0,
          "the annual total keeps its DhwLoad")


# ---------------------------------------------------------------------------
# g  texts
# ---------------------------------------------------------------------------
def section_g():
    import importlib.util

    from gui.core import gui_adapter as ga
    from gui.core import plausibility

    print("\ng. Texts")
    _project, s2 = stage_states("S2_systemdesign_pilots")
    s = copy.deepcopy(s2)
    s["boundary"]["d_min"] = "6"
    st = ga.start_layout_status(s)
    check(any(r == "the BHE distance changed from 5 m to 6 m" for r in st["reasons"]),
          f"status reason: {st['reasons']}")
    s = copy.deepcopy(s2)
    s["config"]["boundary_distance"] = "3"
    st = ga.start_layout_status(s)
    check(any(r.startswith("the property distance changed from blank (half the BHE distance) to 3 m")
              for r in st["reasons"]), f"... {st['reasons']}")
    cfg = s2["config"]
    ok, msg = raises(lambda: ga.compute_start_layout_for_config(cfg, 4, 0, groundwater=False,
                                                                velocity=None, direction_deg=None,
                                                                mode="random"),
                     "The BHE distance must be greater than 0.")
    check(ok, f"d_min 0: {msg}")
    ok, msg = raises(lambda: ga.compute_start_layout_for_config(cfg, 4, 5, groundwater=False,
                                                                velocity=None, direction_deg=None,
                                                                mode="random", d_neigh="-1"),
                     "The property distance must be a number of 0 or more.")
    check(ok, f"property distance -1: {msg}")
    check(plausibility.label("d_min") == "BHE distance"
          and plausibility.label("boundary_distance") == "Property distance",
          "plausibility labels 'BHE distance' / 'Property distance'")
    params, notes = ga.parameters_from_state(dict(s2, config=dict(s2["config"], boundary_distance="3")))
    check(any("Property distance" in n for n in notes) and params["constraints"]["d_neigh"] == "3.0 m",
          "the inputs note names the property distance")

    spec = importlib.util.spec_from_file_location("chrome_check", os.path.join(ROOT, "test", "checks",
                                                                               "chrome_check.py"))
    chrome = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(chrome)
    files = ["gui/core/gui_adapter.py", "gui/core/run_cache.py", "gui/core/project_summary.py",
             "gui/core/plausibility.py"]
    hits = [f"{f}:{line}" for f in files for line, _t in chrome._wording_hits(os.path.join(ROOT, f))]  # pylint: disable=protected-access
    check(not hits, f"no 'plant' / 'start layout' in the user-visible literals {hits[:4] or ''}")
    with open(os.path.join(ROOT, "data", "plausibility_ranges.json"), encoding="utf-8") as handle:
        whats = [v.get("what", "") for v in json.load(handle)["ranges"].values()]
    check(not any(re.search(r"\b[Pp]lants?\b", w) for w in whats), "plausibility ranges: no 'plant'")
    multi = []
    for f in files:
        with open(os.path.join(ROOT, f), encoding="utf-8") as handle:
            tree = ast.parse(handle.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
                if name in ("translate", "QT_TRANSLATE_NOOP") and node.lineno != node.end_lineno:
                    multi.append(f"{f}:{node.lineno}")
    check(not multi, f"every translate / QT_TRANSLATE_NOOP call on one line {multi or ''}")


def main():
    t0 = time.perf_counter()
    run_checks._setup()
    for section in (section_a, section_b, section_c, section_d, section_e, section_f, section_g):
        try:
            section()
        except Exception as exc:  # pylint: disable=broad-except
            import traceback

            traceback.print_exc()
            check(False, f"{section.__name__} raised {exc!r}")
    print(f"\n{len(FAILED)} failed, {time.perf_counter() - t0:.1f} s")
    if FAILED:
        sys.exit(1)
    print("all checks passed")


if __name__ == "__main__":
    main()
