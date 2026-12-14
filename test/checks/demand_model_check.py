# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check of the demand model, the load-data import and the export of batch T2 (no window,
no run; about 30 s).

    python -B test/checks/demand_model_check.py

1. Legacy identity: for every demand in ``test/`` and ``test/stage_checks/`` (19 with a
   profile), as stored and as building load, each without and with domestic hot water
   (15 MWh/a, COP 3.2), and each again with the T2 keys at their legacy values
   (``cooling_mode`` "active", ``cop_mode`` "single", ``dhw_source`` "total"):
   ``demand_model.ground_load`` is ``np.array_equal`` to a copy of the formulas before T2
   (``gui_adapter.ground_load_profile`` with ``building_to_ground`` /
   ``split_building_to_ground`` / ``dhw_load``) and to ``gui_adapter.ground_load_profile``.
2. Worked example (demand.md 3.4) within 0.1 W: Office template 150 / 60 MWh/a as building
   load, COP 4.5, EER 5.2, hot water 15 MWh/a at COP 3.2: January 41 131.6 W; July free
   cooling -18 548.8, chiller -22 342.3 (also without the key), 50 % mixed -20 445.5;
   monthly COP (January 4.0) 39 704.6; the year's extraction / injection per cooling type
   (120.36 / 53.38, 120.25 / 64.81, 120.31 / 59.10 MWh/a within 0.01); the summary of
   monthly data has no peak and no full-load hours without peaks of the monthly table, and
   both with a heating peak (batch P1: 80 kW + 1.71 kW hot water, (150 + 15) MWh / 81.7 kW
   = 2019 h; before 80 kW and 1875 h).
3. Peaks: ``monthly_table.peak_loads`` with ``factors`` gives P*_heat = g_h·P_h + q_DHW and
   P*_cool = -P_c + q_DHW for free cooling; ``factors=None`` with a scalar ``dhw_w`` equals a
   copy of the old ``peak_loads`` for S5 (as stored and as building load with hot water),
   and so do the factors of ``peak_factors`` for those legacy demands; ``conversion_problem``
   codes for COP 0.8, EER 0, share 120, a short hot-water profile; ``month_index`` (732
   values of a 2-year system: 2 leap years of daily values, also in ``ground_load`` and the
   run's load with monthly COP), ``aggregate`` and ``energies`` (the monthly energies of
   hourly data equal the demand window's 730-h blocks).
4. Import on generated files in a temporary folder: a German CSV (``;``, decimal comma,
   Zeit / Heizlast / Kühllast / TWW [kW], 8760 rows) is guessed as hourly, 1 year, building,
   roles none / heat / cool / dhw, kW and gives ``profile_values = (H - C)·1000``,
   ``profile_dhw = D·1000`` without a split; one hour with heating and cooling stores the
   split; an English CSV with negative cooling uses the amounts; an XLSX with two sheets
   picks "Lasten"; the annual row 150;60 with the Office curve equals ``_template_split``;
   one column with a decimal comma, also with whole numbers between ("0", "8"; monthly with
   and without a header, hourly in Excel's "Standard" format); a headerless "hour,value"
   file of whole numbers and two headerless columns of whole numbers keep the comma as
   separator; net with heating, an ``.xls`` file, annual values in kW,
   a text cell, too few values and 3 of 5 years without "Repeat the last year" raise
   ``ImportProblem``; extra values are cut with a message; 3 of 5 years with the option set
   ``repeat_last_year``; ``template_result``.
5. Export: CSV in both styles and XLSX re-import to the same ``profile_values`` (and
   ``profile_dhw``) within 1e-9 relative (an hourly building load with hot water from the
   file, S1's hourly ground load, a monthly template); a ground load with hot water (hourly
   and monthly) re-imports with hot water still on to the same values and the same year-1
   extraction (the hot water counted once), its annual rows show both ground columns; the
   annual and monthly rows agree with ``summary``; PNG / SVG / PDF written by
   ``save_chart`` from an Agg figure.
6. Batch P1.  V-05b: the ground load during a 13.5 kW January heating peak (building load,
   COP 4.5, hot water 15 MWh/a at COP 3.2, as an annual total and as a monthly file column;
   and as a ground load) is g_h·P + q_DHW = 11.68 kW without ``peak_dhw_included`` (absent
   or False) and g_h·(P - D) + q_DHW = 10.35 kW with it (a ground load: exactly P); under
   (a) P = Q_h + D - 1 W is "below the monthly mean including hot water", under (b) valid;
   ``peak_dhw_source_w``; ``summary`` peak_w heat P + D (b) / P (a); S5 (no hot water) gives
   the same peaks either way.  V-10a: "No cooling" has no cooling part, g_cool 0, ground =
   heating x g_h + hot water (exactly 0 for cooling values without a split), cooling peaks
   skipped for a building load only (``has_peaks``, ``peak_counts``, ``problems``,
   ``peak_loads``, ``plant_peaks``), the texts ("COP 4.5, no cooling", "keine Kühlung"),
   V-10b "no cooling (no cooling in the load data)", ``data_cooling_mwh``.  ROB-08:
   ``load_is_zero`` on nine cases (also against ``input_rules.load_is_zero``).  V-01a:
   ``template_result(edited=True)`` keeps the distribution in the record.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import glob
import json
import math
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# batch P1: run isolated (the load templates are read from the data folder's library)
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
    os.environ.setdefault(_key, os.path.join(tempfile.mkdtemp(prefix="demand_model_check_"), _sub))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
# the check texts have arrows: UTF-8 also when the output goes to a file (cp1252 console)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import numpy as np  # noqa: E402

from backend.models import timestep  # noqa: E402
from backend.models.peaks import PeakLoads, window_end_h  # noqa: E402
from database.load_templates import SHIPPED  # noqa: E402
from gui.core import demand_export, demand_import, demand_model, gui_adapter  # noqa: E402
from gui.core import monthly_table  # noqa: E402

FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


# ---------------------------------------------------------------------------
# copies of the formulas before T2 (gui_adapter / monthly_table / demand_dialog)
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


def ref_peak_loads(demand, n_values, *, cop, eer, dhw_w):
    """monthly_table.peak_loads before T2 (scalar factors, constant hot water)."""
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


def ref_template_split(heat_share, cool_share, heat_mwh, cool_mwh):
    heat = np.zeros(12, dtype=float)
    cool = np.zeros(12, dtype=float)
    if heat_mwh > 0:
        share = np.asarray(heat_share, dtype=float)
        heat = share / share.sum() * (heat_mwh * 1e6) / timestep.MONTH_HOURS
    if cool_mwh > 0:
        share = np.asarray(cool_share, dtype=float)
        cool = share / share.sum() * (cool_mwh * 1e6) / timestep.MONTH_HOURS
    return heat, cool


def ref_table_blocks(values):
    """The demand window's 730-h blocks of one year of hourly data (energy [MWh])."""
    blocks = np.asarray(values[:8760], dtype=float).reshape(12, timestep.MONTH_HOURS)
    heat, cool = np.clip(blocks, 0.0, None), np.clip(-blocks, 0.0, None)
    return heat.sum(axis=1) / 1e6, cool.sum(axis=1) / 1e6


def peaks_equal(a, b):
    if a is None or b is None:
        return a is None and b is None
    names = ("dp", "hours", "end_h", "load_w")
    return all(np.array_equal(getattr(a, f"{kind}_{name}"), getattr(b, f"{kind}_{name}"),
                              equal_nan=True)
               for kind in ("heat", "cool") for name in names)


def stored_demands():
    found = []
    paths = sorted(glob.glob(os.path.join(ROOT, "test", "*.optigeos")))
    paths += sorted(glob.glob(os.path.join(ROOT, "test", "stage_checks", "*.optigeos")))
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            project = json.load(handle)
        for key, states in sorted((project.get("arrays") or {}).items()):
            demand = (states or {}).get("demand") or {}
            if demand.get("profile_values"):
                found.append((f"{os.path.basename(path)} #{key}", demand))
    return found


OFFICE = next(item for item in SHIPPED if item["name"] == "Office building")


# ---------------------------------------------------------------------------
# 1 legacy identity
# ---------------------------------------------------------------------------
def section_identity():
    print("\n1. Legacy identity of the conversion")
    demands = stored_demands()
    check(len(demands) == 19, f"19 stored demands with a profile ({len(demands)})")
    dhw = {"dhw": True, "dhw_total": "15", "dhw_cop": "3.2"}
    legacy_keys = {"cooling_mode": "active", "cop_mode": "single", "dhw_source": "total"}
    compared = mismatched = 0
    for name, demand in demands:
        arr = np.asarray(demand["profile_values"], dtype=float)
        split = ref_profile_split(demand, arr.size)
        model_split = demand_model.profile_split(demand, arr.size)
        same_split = (split is None and model_split is None) or (
            split is not None and model_split is not None
            and np.array_equal(split[0], model_split[0]) and np.array_equal(split[1], model_split[1]))
        if not same_split:
            mismatched += 1
            print(f"      profile_split differs: {name}")
        for variant in (
            dict(demand),
            dict(demand, source="building"),
            dict(demand, **dhw),
            dict(demand, source="building", **dhw),
        ):
            for keys in ({}, legacy_keys):
                d = dict(variant, **keys)
                ref = ref_ground_load_profile(d, arr, split)
                got = demand_model.ground_load(d, arr, split)
                adapter = gui_adapter.ground_load_profile(d, arr, split)
                compared += 1
                if not (np.array_equal(ref, got) and np.array_equal(adapter, got)):
                    mismatched += 1
                    print(f"      differs: {name} source={d.get('source')} dhw={d.get('dhw')} "
                          f"keys={bool(keys)}")
                if split is not None:  # without the split argument, as some callers do
                    compared += 1
                    if not np.array_equal(ref_ground_load_profile(d), demand_model.ground_load(d)):
                        mismatched += 1
                        print(f"      differs without split: {name}")
    check(mismatched == 0, f"ground_load == the formula before T2 and gui_adapter ({compared} cases)")
    bad = []
    for name, demand in demands:
        info = demand_model.summary(demand)
        values = list(info.annual.values()) + list(info.peak_w.values())
        if info.kind != "ground" or not all(v is None or math.isfinite(v) for v in values) \
                or info.annual["extraction"] is None:
            bad.append(name)
    check(not bad, f"summary of every stored demand: ground load, finite energies {bad or ''}")


# ---------------------------------------------------------------------------
# 2 worked example
# ---------------------------------------------------------------------------
def office_demand(**extra):
    heat, cool = demand_import.template_split(OFFICE["heat"], OFFICE["cool"], 150.0, 60.0)
    demand = {
        "source": "building", "cop": "4.5", "eer": "5.2",
        "profile_values": list(heat - cool), "profile_heat": list(heat),
        "profile_cool": list(cool), "dhw": True, "dhw_total": "15", "dhw_cop": "3.2",
    }
    demand.update(extra)
    return demand


def section_example():
    print("\n2. Worked example (Office template, building load)")
    heat, cool = demand_import.template_split(OFFICE["heat"], OFFICE["cool"], 150.0, 60.0)
    ref_heat, ref_cool = ref_template_split(OFFICE["heat"], OFFICE["cool"], 150.0, 60.0)
    check(np.array_equal(heat, ref_heat) and np.array_equal(cool, ref_cool),
          "demand_import.template_split == the dialog's _template_split")

    def ground(**extra):
        d = office_demand(**extra)
        return demand_model.ground_load(d, None, demand_model.profile_split(d, 12)), d

    cases = (
        ("free cooling", {"cooling_mode": "passive"}, -18548.8, (120.36, 53.38)),
        ("chiller", {"cooling_mode": "active"}, -22342.3, (120.25, 64.81)),
        ("without key", {}, -22342.3, (120.25, 64.81)),
        ("mixed 50 %", {"cooling_mode": "mixed", "free_cooling_share": "50"}, -20445.5,
         (120.31, 59.10)),
    )
    for label, extra, july, (ext, inj) in cases:
        g, d = ground(**extra)
        check(abs(g[0] - 41131.6) < 0.1, f"{label}: January {g[0]:.1f} W (41131.6)")
        check(abs(g[6] - july) < 0.1, f"{label}: July {g[6]:.1f} W ({july})")
        s = demand_model.summary(d, 1)
        check(abs(s.annual["extraction"] - ext) < 0.01 and abs(s.annual["injection"] - inj) < 0.01,
              f"{label}: extraction {s.annual['extraction']:.2f} / injection "
              f"{s.annual['injection']:.2f} MWh/a ({ext} / {inj})")
    months = ["4.0", "4.0", "4.3", "4.6", "4.9", "5.1", "5.2", "5.2", "5.0", "4.7", "4.3", "4.1"]
    g, d = ground(cooling_mode="passive", cop_mode="monthly", cop_monthly=months)
    check(abs(g[0] - 39704.6) < 0.1, f"monthly COP: January {g[0]:.1f} W (39704.6)")
    check(abs(g[11] - (heat[11] * (1 - 1 / 4.1) + 15e6 / 8760 * (1 - 1 / 3.2))) < 1e-6,
          "monthly COP: December uses its own COP 4.1")
    s = demand_model.summary(office_demand(cooling_mode="passive"), 1)
    check(abs(s.annual["heat"] - 150) < 1e-9 and abs(s.annual["cool"] - 60) < 1e-9
          and abs(s.annual["dhw"] - 15) < 1e-6,
          f"summary: heating / cooling / hot water {s.annual['heat']:.2f} / "
          f"{s.annual['cool']:.2f} / {s.annual['dhw']:.2f} MWh/a")
    check(all(value is None for value in s.peak_w.values())
          and all(value is None for value in s.full_load_hours.values()),
          "summary of monthly data without peaks: no peak, no full-load hours (a monthly mean "
          "is no peak)")
    peaks = {"heat": {"1": {"power_w": 80000.0, "hours": 6, "position": "end"}}}
    s_peak = demand_model.summary(office_demand(cooling_mode="passive", monthly_peaks=peaks), 1)
    flh = s_peak.full_load_hours
    # batch P1 (V-05b): the heating peak includes the hot water (80 kW + 1.71 kW, added during
    # the peak), its full-load hours count the hot water's 15 MWh/a too
    with_dhw = 80000.0 + 15e6 / 8760
    check(abs(s_peak.peak_w["heat"] - with_dhw) < 1e-6
          and abs(flh["heat"] - 165e6 / with_dhw) < 1e-6
          and s_peak.peak_w["extraction"] is not None
          and abs(flh["extraction"] - s_peak.annual["extraction"] * 1e6
                  / s_peak.peak_w["extraction"]) < 1e-6
          and s_peak.peak_w["cool"] is None and flh["cool"] is None
          and s_peak.peak_w["injection"] is None,
          f"summary with a heating peak of the monthly table: full-load hours heating "
          f"{flh['heat']:.0f} h, extraction {flh['extraction']:.0f} h; no cooling peak")
    check(s.cooling_mode == "passive" and s.origin == "table" and s.hours_per_value == 730,
          f"summary: free cooling, origin {s.origin}, 730 h per value")
    ground_s = demand_model.summary({"source": "ground", "profile_values": [1000.0] * 12}, 1)
    check(ground_s.building_mwh["heat"] is None and ground_s.cop is None
          and abs(ground_s.annual["extraction"] - 8.76) < 1e-9,
          "summary of a ground load: no building side, extraction 8.76 MWh/a")
    text = demand_model.conversion_text(office_demand(cooling_mode="mixed", free_cooling_share="50"),
                                        german=True)
    check(text == "COP 4,5, 50 % freie Kühlung + Kältemaschine EER 5,2", f"report text: {text}")


# ---------------------------------------------------------------------------
# 3 peaks, problems, aggregation
# ---------------------------------------------------------------------------
def section_peaks():
    print("\n3. Peaks, conversion problems and aggregation")
    peaks = {"heat": {"1": {"power_w": 80000.0, "hours": 6, "position": "end"}},
             "cool": {"7": {"power_w": 40000.0, "hours": 6, "position": "end"}}}
    d = office_demand(cooling_mode="passive", monthly_peaks=peaks)
    g_heat, g_cool, dhw = demand_model.peak_factors(d, 12)
    found = monthly_table.peak_loads(d, 12, cop=4.5, eer=5.2, dhw_w=dhw, factors=(g_heat, g_cool))
    q_dhw = 15e6 / 8760 * (1 - 1 / 3.2)
    check(abs(found.heat_load_w[0] - ((1 - 1 / 4.5) * 80000 + q_dhw)) < 1e-6,
          f"P*_heat = g_h·P_h + q_DHW ({found.heat_load_w[0]:.1f} W)")
    check(abs(found.cool_load_w[6] - (-40000 + q_dhw)) < 1e-6,
          f"P*_cool = -P_c + q_DHW with free cooling ({found.cool_load_w[6]:.1f} W)")
    active = office_demand(cooling_mode="active", monthly_peaks=peaks)
    g_heat, g_cool, dhw = demand_model.peak_factors(active, 12)
    found = monthly_table.peak_loads(active, 12, cop=4.5, eer=5.2, dhw_w=dhw, factors=(g_heat, g_cool))
    check(abs(found.cool_load_w[6] - (-(1 + 1 / 5.2) * 40000 + q_dhw)) < 1e-6,
          "P*_cool = -(1 + 1/EER)·P_c + q_DHW with the chiller")
    s5 = next(d for name, d in stored_demands() if name.startswith("S5_monthly_peaks"))
    for label, demand, n in (("S5 as stored", s5, 12), ("S5 as stored, 3 years", s5, 36),
                             ("S5 building + hot water", dict(s5, source="building", dhw=True,
                                                              dhw_total="15", dhw_cop="3.2"), 24)):
        cop = ref_safe_float(demand.get("cop")) or 4.0
        eer = ref_safe_float(demand.get("eer")) or 5.0
        q = ref_dhw_ground_w(demand) or 0.0
        ref = ref_peak_loads(demand, n, cop=cop, eer=eer, dhw_w=q)
        got = monthly_table.peak_loads(demand, n, cop=cop, eer=eer, dhw_w=q)
        check(peaks_equal(ref, got), f"{label}: factors=None, scalar dhw_w == before T2")
        g_heat, g_cool, dhw = demand_model.peak_factors(demand, n)
        got = monthly_table.peak_loads(demand, n, cop=cop, eer=eer, dhw_w=dhw,
                                       factors=(g_heat, g_cool))
        check(peaks_equal(ref, got), f"{label}: peak_factors == before T2")
    codes = {
        "COP 0.8": ({"source": "building", "cop": "0.8"}, "cop"),
        "monthly COP 0.9": ({"source": "building", "cop_mode": "monthly",
                             "cop_monthly": [""] * 11 + ["0,9"]}, "cop"),
        "EER 0 (chiller)": ({"source": "building", "eer": "0", "cooling_mode": "active"}, "eer"),
        "EER 0 (free cooling)": ({"source": "building", "eer": "0", "cooling_mode": "passive"}, ""),
        "share 120": ({"source": "building", "cooling_mode": "mixed", "free_cooling_share": "120"},
                      "share"),
        "short hot-water profile": ({"source": "building", "dhw": True, "dhw_source": "profile",
                                     "dhw_cop": "3", "profile_values": [1.0] * 12,
                                     "profile_dhw": [1.0] * 11}, "dhw_profile"),
        "negative hot water": ({"source": "ground", "dhw": True, "dhw_source": "profile",
                                "dhw_cop": "3", "profile_values": [1.0] * 12,
                                "profile_dhw": [1.0] * 11 + [-1.0]}, "dhw_profile"),
        "valid": (office_demand(cooling_mode="mixed", free_cooling_share="50"), ""),
    }
    for label, (demand, code) in codes.items():
        got = demand_model.conversion_problem(demand)
        check(got == code, f"conversion_problem {label}: {got!r} ({code!r})")
    profile = {"source": "building", "dhw": True, "dhw_source": "profile", "dhw_cop": "4",
               "profile_values": [1000.0] * 12, "profile_dhw": [400.0] * 12}
    check(np.allclose(demand_model.ground_load(profile), 1000 * 0.75 + 400 * 0.75),
          "hot water from the file: + profile_dhw·(1 - 1/COP) per value")
    check(np.array_equal(demand_model.month_index(12), np.arange(12))
          and np.array_equal(np.bincount(demand_model.month_index(8760)), np.full(12, 730))
          and int(np.sum(demand_model.month_index(365) == 0)) == 31
          and int(np.sum(demand_model.month_index(17520) == 11)) == 1460,
          "month_index: 12, 8760 (730 h blocks), 365 (31 days in January), 2 years")
    leap = demand_model.month_index(732, 2)
    check(np.array_equal(leap[:366], demand_model.month_index(366))
          and np.array_equal(leap[366:], leap[:366]),
          "month_index(732, 2): 2 leap years of daily values (not 61 years of monthly ones)")
    two = {"source": "building", "cop": "4", "cooling_mode": "passive", "cop_mode": "monthly",
           "cop_monthly": ["2"] + ["4"] * 11, "profile_values": [1000.0] * 732}
    january = np.flatnonzero(np.isclose(demand_model.ground_load(two, years=2), 500.0))
    check(np.array_equal(january, np.r_[0:31, 366:397]),
          f"monthly COP on 732 daily values of a 2-year system: January's COP on days 1-31 of "
          f"each year ({january[:3]} …, {january.size} days)")
    run_values, _note = gui_adapter.demand_from_state({"demand": two}, 2)
    january = np.flatnonzero(np.isclose(run_values, 500.0))
    check(run_values.size == 730 and np.array_equal(january, np.r_[0:31, 365:396]),
          "the run's load (29 February dropped): January's COP on days 1-31 of each year")
    rng = np.random.default_rng(3)
    hourly = rng.normal(0, 20000, 8760)
    ext, inj = demand_model.energies(hourly, 1, "monthly")
    ref_ext, ref_inj = ref_table_blocks(hourly)
    check(np.array_equal(ext, ref_ext) and np.array_equal(inj, ref_inj),
          "energies of hourly data per month == the demand window's 730-h blocks")
    means = demand_model.aggregate(hourly, 1, "monthly")
    check(np.allclose(means, hourly.reshape(12, 730).mean(axis=1), rtol=0, atol=1e-9)
          and np.allclose(demand_model.aggregate(np.tile(means, 2), 730, "annual"),
                          np.full(2, hourly.mean())),
          "aggregate: monthly means of hourly data, annual means of monthly data")
    daily = hourly.reshape(365, 24).mean(axis=1)
    check(np.allclose(demand_model.aggregate(daily, 24, "monthly") * 730,
                      np.repeat(daily, 24).reshape(12, 730).sum(axis=1)),
          "aggregate: daily data in 730-h months (energy kept)")


# ---------------------------------------------------------------------------
# 4 import
# ---------------------------------------------------------------------------
def write_text(path, lines, encoding="utf-8"):
    with open(path, "w", encoding=encoding, newline="\n") as handle:
        handle.write("\n".join(lines) + "\n")


def de(value):
    return f"{value:.3f}".replace(".", ",")


def section_import(folder):
    print("\n4. Import of generated files")
    h = np.arange(8760)
    heat = np.round(np.clip(60 * np.cos(2 * np.pi * h / 8760) + 10, 0, None), 3)
    cool = np.round(np.clip(-40 * np.cos(2 * np.pi * h / 8760) - 5, 0, None), 3)
    cool = np.where(heat > 0, 0.0, cool)  # heating or cooling in an hour, never both
    dhw = np.round(1.5 + 0.5 * np.sin(2 * np.pi * h / 24), 3)
    check(not np.any((heat > 0) & (cool > 0)), "generated data: no hour with heating and cooling")
    path_de = os.path.join(folder, "lastgang_de.csv")
    write_text(path_de, ["Zeit;Heizlast [kW];Kühllast [kW];TWW [kW]"] + [
        f"{i:05d}h;{de(heat[i])};{de(cool[i])};{de(dhw[i])}" for i in range(8760)
    ], encoding="utf-8-sig")
    started = time.perf_counter()
    raw = demand_import.read_table(path_de)
    spec, notes = demand_import.guess_spec(raw, 1)
    print(f"      read and guessed in {time.perf_counter() - started:.2f} s")
    check(raw.delimiter == ";" and raw.decimal == "," and raw.n_rows == 8760 and raw.header_row == 1,
          f"German CSV: ';', decimal comma, 8760 rows, header in line 1 ({raw.delimiter!r}, "
          f"{raw.decimal!r}, {raw.n_rows})")
    check(spec.kind == "building" and spec.resolution == "hourly" and spec.years == 1
          and spec.unit == "kW" and spec.roles == ("none", "heat", "cool", "dhw"),
          f"German CSV guessed: {spec.kind}, {spec.resolution}, {spec.years} year, {spec.unit}, "
          f"{spec.roles}")
    check("8760" in notes["resolution"] and "TWW" not in notes["unit"],
          f"notes: {notes['resolution']} | {notes['unit']}")
    result = demand_import.apply_spec(raw, spec, 1, path=path_de)
    keys = result.keys
    check(np.allclose(keys["profile_values"], (heat - cool) * 1000, rtol=1e-12, atol=0)
          and np.allclose(keys[demand_model.DHW_PROFILE_KEY], dhw * 1000, rtol=1e-12, atol=0),
          "German CSV: profile_values = (H - C)·1000, profile_dhw = D·1000")
    check(keys["profile_heat"] is None and keys["profile_cool"] is None
          and keys["dhw"] is True and keys[demand_model.DHW_SOURCE_KEY] == "profile"
          and keys["source"] == "building" and keys["template_name"] is None,
          "German CSV: no split, hot water from the file switched on, building load")
    record = result.record
    check(record["origin"] == "file" and record["columns"].get("dhw") == "TWW [kW]"
          and record["unit"] == "kW" and record["years"] == 1 and record["rows"] == 8760,
          f"import record: {record['columns']}")
    check(abs(result.totals["heat"] - heat.sum() / 1000) < 1e-6, f"totals: {result.totals}")

    both = heat.copy()
    both[100], cool_both = 5.0, cool.copy()
    cool_both[100] = 3.0
    path_both = os.path.join(folder, "beide.csv")
    write_text(path_both, ["Zeit;Heizlast [kW];Kühllast [kW]"] + [
        f"{i:05d}h;{de(both[i])};{de(cool_both[i])}" for i in range(8760)])
    raw_b = demand_import.read_table(path_both)
    keys_b = demand_import.apply_spec(raw_b, demand_import.guess_spec(raw_b, 1)[0], 1).keys
    check(keys_b["profile_heat"] is not None and abs(keys_b["profile_values"][100] - 2000.0) < 1e-9
          and keys_b["profile_cool"][100] == 3000.0,
          "one hour with heating and cooling: the split is stored")

    path_en = os.path.join(folder, "load_en.csv")
    write_text(path_en, ["hour,heating (kWh),cooling (kWh)"] + [
        f"{i + 1},{heat[i]:.3f},{-cool[i]:.3f}" for i in range(8760)])
    raw_en = demand_import.read_table(path_en)
    spec_en, _notes = demand_import.guess_spec(raw_en, 1)
    result_en = demand_import.apply_spec(raw_en, spec_en, 1)
    check(raw_en.delimiter == "," and spec_en.unit == "kWh"
          and spec_en.roles == ("none", "heat", "cool"),
          f"English CSV: ',', kWh, roles {spec_en.roles}")
    check(np.allclose(result_en.keys["profile_values"], (heat - cool) * 1000, rtol=1e-12, atol=0),
          "English CSV with negative cooling: the amounts are used")

    import pandas as pd  # noqa: E402

    path_xl = os.path.join(folder, "lastgang.xlsx")
    with pd.ExcelWriter(path_xl, engine="openpyxl") as writer:
        pd.DataFrame({"Info": ["Lastgang Büro 2025"]}).to_excel(writer, sheet_name="Info", index=False)
        pd.DataFrame({"Zeit": pd.date_range("2025-01-01", periods=8760, freq="h"),
                      "Heizlast kW": heat, "Kühllast kW": cool}).to_excel(
            writer, sheet_name="Lasten", index=False)
    raw_xl = demand_import.read_table(path_xl)
    spec_xl, _notes = demand_import.guess_spec(raw_xl, 1)
    keys_xl = demand_import.apply_spec(raw_xl, spec_xl, 1).keys
    check(raw_xl.sheet == "Lasten" and raw_xl.sheets == ("Info", "Lasten")
          and spec_xl.roles == ("none", "heat", "cool") and spec_xl.unit == "kW",
          f"XLSX: sheet {raw_xl.sheet!r} of {raw_xl.sheets}, roles {spec_xl.roles}")
    check(np.allclose(keys_xl["profile_values"], (heat - cool) * 1000, rtol=1e-12, atol=0)
          and keys_xl[demand_model.IMPORT_KEY]["sheet"] == "Lasten",
          "XLSX: profile_values and the sheet in the record")

    path_year = os.path.join(folder, "jahr.csv")
    write_text(path_year, ["Heizen [MWh];Kühlen [MWh]", "150;60"])
    raw_y = demand_import.read_table(path_year)
    spec_y, _notes = demand_import.guess_spec(raw_y, 1)
    spec_y.curve = "Office building"
    keys_y = demand_import.apply_spec(raw_y, spec_y, 1).keys
    ref_heat, ref_cool = ref_template_split(OFFICE["heat"], OFFICE["cool"], 150.0, 60.0)
    check(spec_y.resolution == "annual" and spec_y.unit == "MWh"
          and np.array_equal(keys_y["profile_values"], ref_heat - ref_cool)
          and keys_y["resolution"] == "monthly_1",
          "annual row 150;60 with the Office curve == _template_split")

    path_one = os.path.join(folder, "eine_spalte.csv")
    write_text(path_one, [de(v) for v in heat])
    raw_one = demand_import.read_table(path_one)
    spec_one, notes_one = demand_import.guess_spec(raw_one, 1)
    keys_one = demand_import.apply_spec(raw_one, spec_one, 1).keys
    check(raw_one.width == 1 and spec_one.roles == ("net",) and notes_one["columns"]
          and np.allclose(keys_one["profile_values"], heat * 1000, rtol=1e-12, atol=0),
          "one column with a decimal comma, no header: the net load (kW)")
    monthly_de = ["20,5", "18,3", "12,7", "6,2", "0", "0", "0", "0", "-3,5", "8", "14,1", "0,8"]
    for label, header in (("with the header 'Heizlast [MWh]'", ["Heizlast [MWh]"]),
                          ("without a header", [])):
        path_whole = os.path.join(folder, "monat_ganz.csv")
        write_text(path_whole, header + monthly_de)
        raw_w = demand_import.read_table(path_whole)
        spec_w, _notes = demand_import.guess_spec(raw_w, 1)
        spec_w.unit = "MWh"
        keys_w = demand_import.apply_spec(raw_w, spec_w, 1).keys
        expected = np.array([float(v.replace(",", ".")) * 1e6 / 730 for v in monthly_de])
        if header:  # a heating column: its amounts
            expected = np.abs(expected)
        check(raw_w.width == 1 and raw_w.decimal == ","
              and np.allclose(keys_w["profile_values"], expected, rtol=1e-12, atol=0),
              f"one decimal-comma column with whole numbers (0, 8) between, {label}: no value "
              f"split ({raw_w.width} column(s), {spec_w.roles})")
    general = [f"{v:g}".replace(".", ",") for v in heat]  # Excel "Standard": 13 for 13,0
    path_general = os.path.join(folder, "standard.csv")
    write_text(path_general, general)
    raw_g = demand_import.read_table(path_general)
    keys_g = demand_import.apply_spec(raw_g, demand_import.guess_spec(raw_g, 1)[0], 1).keys
    check(raw_g.width == 1 and np.allclose(keys_g["profile_values"], heat * 1000, rtol=1e-12, atol=0),
          "hourly decimal-comma column with whole numbers in the first weeks: one column")
    path_counter = os.path.join(folder, "zaehler.csv")
    write_text(path_counter, [f"{i + 1},{5000 + i % 7}" for i in range(8760)])
    raw_k = demand_import.read_table(path_counter)
    spec_k, _notes = demand_import.guess_spec(raw_k, 1)
    keys_k = demand_import.apply_spec(raw_k, spec_k, 1).keys
    check(raw_k.width == 2 and raw_k.delimiter == "," and spec_k.roles == ("none", "net")
          and np.allclose(keys_k["profile_values"], (5000 + np.arange(8760) % 7) * 1000.0),
          f"headerless 'hour,value' with whole numbers: two columns, the counter not used "
          f"({raw_k.width} column(s), {spec_k.roles})")
    pairs = [f"{int(h)},{int(c)}" for h, c in zip(heat, np.round(cool))]
    path_pairs = os.path.join(folder, "ganzzahlig.csv")
    write_text(path_pairs, pairs)
    raw_p = demand_import.read_table(path_pairs)
    check(raw_p.width == 2 and raw_p.delimiter == ",",
          f"headerless two columns of whole numbers (second 0-45): two columns ({raw_p.width})")

    def raises(label, func):
        try:
            func()
        except demand_import.ImportProblem as exc:
            check(True, f"{label}: ImportProblem ({str(exc).splitlines()[0][:70]})")
            return str(exc)
        check(False, f"{label}: ImportProblem expected")
        return ""

    raises("net with heating", lambda: demand_import.apply_spec(
        raw, demand_import.ImportSpec(roles=("none", "heat", "net", "none")), 1))
    xls = os.path.join(folder, "alt.xls")
    write_text(xls, ["x"])
    raises(".xls file", lambda: demand_import.read_table(xls))
    raises("annual values in kW", lambda: demand_import.apply_spec(
        raw_y, demand_import.ImportSpec(resolution="annual", unit="kW", roles=("heat", "cool"),
                                        curve="Office building"), 1))
    path_text = os.path.join(folder, "text.csv")
    lines = ["Zeit;Heizlast [kW];Kühllast [kW]"] + [
        f"{i:05d}h;{de(heat[i])};{de(cool[i])}" for i in range(8760)]
    lines[51] = "00050h;abc;1,0"
    write_text(path_text, lines)
    raw_t = demand_import.read_table(path_text)
    message = raises("a text cell in a used column", lambda: demand_import.apply_spec(
        raw_t, demand_import.guess_spec(raw_t, 1)[0], 1))
    check("abc" in message and "52" in message, "the message names the cell and its line")
    path_short = os.path.join(folder, "kurz.csv")
    write_text(path_short, ["Heizlast [kW]"] + [de(v) for v in heat[:8000]])
    raw_s = demand_import.read_table(path_short)
    spec_s = demand_import.ImportSpec(resolution="hourly", years=1, unit="kW", roles=("heat",))
    raises("too few values", lambda: demand_import.apply_spec(raw_s, spec_s, 1))
    path_cut = os.path.join(folder, "lang.csv")
    write_text(path_cut, ["Heizlast [kW]"] + [de(v) for v in heat] + ["1,0"])
    raw_c = demand_import.read_table(path_cut)
    spec_c, _notes = demand_import.guess_spec(raw_c, 1)
    result_c = demand_import.apply_spec(raw_c, spec_c, 1)
    check(spec_c.resolution == "hourly" and len(result_c.keys["profile_values"]) == 8760
          and result_c.messages and "8761" in result_c.messages[0],
          "8761 values: the first 8760 are used, with a message")
    path_3y = os.path.join(folder, "drei_jahre.csv")
    write_text(path_3y, ["Heizlast [kW]"] + [de(v) for v in np.tile(heat, 3)])
    raw_3 = demand_import.read_table(path_3y)
    spec_3, _notes = demand_import.guess_spec(raw_3, 5)
    check(spec_3.years == 3 and spec_3.repeat, "3 of 5 years: 'Repeat the last year' pre-ticked")
    keys_3 = demand_import.apply_spec(raw_3, spec_3, 5).keys
    check(keys_3["repeat_last_year"] is True and len(keys_3["profile_values"]) == 3 * 8760
          and keys_3["resolution"] == "hourly_sim",
          "3 of 5 years with the option: kept, repeat_last_year set")
    spec_3.repeat = False
    raises("3 of 5 years without the option", lambda: demand_import.apply_spec(raw_3, spec_3, 5))
    result_t = demand_import.template_result(OFFICE, "150", "60", "building")
    check(result_t.keys["template_name"] == "Office building"
          and np.array_equal(result_t.keys["profile_values"], ref_heat - ref_cool)
          and result_t.keys["profile_heat"] is None
          and result_t.record["origin"] == "template" and result_t.record["kind"] == "building",
          "template_result: Office 150 / 60 MWh/a, building load")
    raises("template without totals", lambda: demand_import.template_result(OFFICE, "", "0", "ground"))
    return keys, heat, cool, dhw


# ---------------------------------------------------------------------------
# 5 export
# ---------------------------------------------------------------------------
def reimport(path, years=1):
    raw = demand_import.read_table(path)
    spec, _notes = demand_import.guess_spec(raw, years)
    return demand_import.apply_spec(raw, spec, years).keys, spec


def rel_equal(a, b, tol=1e-9):
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if a.shape != b.shape:
        return False
    scale = max(float(np.max(np.abs(b))), 1e-300)
    return bool(np.all(np.abs(a - b) <= tol * np.maximum(np.abs(b), 1e-6 * scale)))


def section_export(folder, imported):
    print("\n5. Export")
    demand = {key: value for key, value in imported.items() if value is not None}
    demand.update({"cop": "4.5", "eer": "5.2", "cooling_mode": "passive", "dhw_cop": "3.2"})
    headers, rows = demand_export.table_rows(demand, resolution="hourly", period="all", years=1)
    check(headers[3:] == ["Heating [kW]", "Cooling [kW]", "Hot water [kW]", "Ground load [kW]"]
          and len(rows) == 8760,
          f"hourly table: {headers}")
    for style in ("de", "en"):
        delimiter, decimal = demand_export.CSV_STYLES[style]
        path = os.path.join(folder, f"export_{style}.csv")
        demand_export.write_csv(path, headers, rows, delimiter=delimiter, decimal=decimal)
        keys, spec = reimport(path)
        check(spec.kind == "building" and spec.roles[3:] == ("heat", "cool", "dhw", "none")
              and rel_equal(keys["profile_values"], demand["profile_values"])
              and rel_equal(keys[demand_model.DHW_PROFILE_KEY], demand[demand_model.DHW_PROFILE_KEY]),
              f"CSV ({style}: {delimiter!r}, {decimal!r}) re-imports to the same profile_values "
              "and profile_dhw")
    path_xl = os.path.join(folder, "export.xlsx")
    demand_export.write_xlsx(path_xl, demand_export.workbook(
        demand, resolution="hourly", period="all", years=1, app_version="check"))
    keys, spec = reimport(path_xl)
    raw = demand_import.read_table(path_xl)
    check(raw.sheet == "Load profile" and set(raw.sheets) == {"Load profile", "Monthly values", "Settings"}
          and rel_equal(keys["profile_values"], demand["profile_values"]),
          f"XLSX ({raw.sheets}) re-imports to the same profile_values")
    settings = dict(demand_export.settings_rows(demand, years=1, app_version="check")[1])
    check(settings.get("Data") == "Imported file" and settings.get("Unit") == "kW"
          and settings.get("Domestic hot water") == "from the file"
          and settings.get("App version") == "check",
          f"settings sheet: {sorted(settings)[:6]} …")

    s1 = next(d for name, d in stored_demands() if name.startswith("S1_simulation"))
    headers, rows = demand_export.table_rows(s1, resolution="hourly", period=1, years=1)
    path = os.path.join(folder, "s1_de.csv")
    demand_export.write_csv(path, headers, rows, delimiter=";", decimal=",")
    keys, spec = reimport(path)
    check(headers == ["Year", "Hour", "Month", "Ground load [kW]"] and spec.kind == "ground"
          and rel_equal(keys["profile_values"], s1["profile_values"]),
          "S1 (hourly ground load): CSV re-imports as ground load to the same values")

    def again(demand, keys):
        """``demand`` after the demand window applied an import (hot water kept as it was)."""
        out = dict(demand)
        for key in ("source", "profile_values", "profile_heat", "profile_cool"):
            if keys.get(key) is None:
                out.pop(key, None)
            else:
                out[key] = keys[key]
        return out

    hot = dict(s1, dhw=True, dhw_total="15", dhw_cop="3.2")
    before = demand_model.summary(hot, 1)
    headers, rows = demand_export.table_rows(hot, resolution="hourly", period=1, years=1)
    path = os.path.join(folder, "s1_hot_de.csv")
    demand_export.write_csv(path, headers, rows, delimiter=";", decimal=",")
    keys, spec = reimport(path)
    after = demand_model.summary(again(hot, keys), 1)
    check(headers[3:] == ["Hot water [kW]", "Ground load [kW]", "Ground load with hot water [kW]"]
          and spec.kind == "ground" and spec.roles[3:] == ("none", "net", "none")
          and rel_equal(keys["profile_values"], s1["profile_values"])
          and abs(after.annual["extraction"] - before.annual["extraction"]) < 1e-6
          and abs(after.annual["injection"] - before.annual["injection"]) < 1e-6,
          f"ground load with hot water (15 MWh/a), hourly CSV: re-imported with hot water still "
          f"on, the hot water counts once (extraction {before.annual['extraction']:.2f} → "
          f"{after.annual['extraction']:.2f} MWh/a)")
    monthly_ground = {"source": "ground", "dhw": True, "dhw_total": "15", "dhw_cop": "3.2",
                      "profile_values": [41000.0, 35000.0, 22000.0, 9000.0, -4000.0, -15000.0,
                                         -21000.0, -18000.0, -6000.0, 8000.0, 24000.0, 37000.0]}
    before = demand_model.summary(monthly_ground, 1)
    headers, rows = demand_export.table_rows(monthly_ground, resolution="monthly", period=1, years=1)
    path = os.path.join(folder, "monat_hot_en.csv")
    demand_export.write_csv(path, headers, rows, delimiter=",", decimal=".")
    keys, spec = reimport(path)
    after = demand_model.summary(again(monthly_ground, keys), 1)
    check("Extraction with hot water [MWh]" in headers and spec.kind == "ground"
          and rel_equal(keys["profile_values"], monthly_ground["profile_values"])
          and abs(after.annual["extraction"] - before.annual["extraction"]) < 1e-6,
          f"ground load with hot water, monthly CSV: the same values, extraction "
          f"{before.annual['extraction']:.2f} → {after.annual['extraction']:.2f} MWh/a")
    headers, rows = demand_export.table_rows(monthly_ground, resolution="annual", period="all", years=2)
    column = {name: [row[i] for row in rows] for i, name in enumerate(headers)}
    check(abs(column["Extraction with hot water [MWh]"][0] - before.annual["extraction"]) < 1e-9
          and column["Extraction [MWh]"][0] < column["Extraction with hot water [MWh]"][0]
          and column["Peak extraction with hot water [kW]"] == [None, None],
          "annual rows of a monthly ground load with hot water: as entered and the run's "
          "(with hot water), no peak without peaks of the monthly table")

    template = demand_import.template_result(OFFICE, 150, 60, "building").keys
    template = {key: value for key, value in template.items() if value is not None}
    headers, rows = demand_export.table_rows(template, resolution="monthly", period=1, years=1)
    path = os.path.join(folder, "monat_en.csv")
    demand_export.write_csv(path, headers, rows, delimiter=",", decimal=".")
    keys, spec = reimport(path)
    check(spec.resolution == "monthly" and spec.unit == "MWh"
          and rel_equal(keys["profile_values"], template["profile_values"]),
          f"monthly template: CSV re-imports to the same values ({spec.roles})")

    info = demand_model.summary(demand, 1)
    headers, rows = demand_export.table_rows(demand, resolution="annual", period="all", years=3)
    column = {name: [row[i] for row in rows] for i, name in enumerate(headers)}
    check(len(rows) == 3 and abs(column["Extraction [MWh]"][0] - info.annual["extraction"]) < 1e-9
          and abs(column["Peak extraction [kW]"][2] * 1e3 - info.peak_w["extraction"]) < 1e-6,
          "annual rows over 3 operating years agree with summary")
    headers, rows = demand_export.table_rows(demand, resolution="monthly", period=2, years=3)
    column = {name: [row[i] for row in rows] for i, name in enumerate(headers)}
    check(len(rows) == 12 and column["Year"][0] == 2
          and np.allclose(column["Heating [MWh]"], info.building_mwh["heat"])
          and "Heating peak [kW]" in headers,
          "monthly rows of year 2 (one year of data repeated) with the month's highest power")
    peaks = {"heat": {"1": {"power_w": 80000.0, "hours": 6, "position": "end"}}}
    monthly = office_demand(cooling_mode="passive", monthly_peaks=peaks)
    headers, rows = demand_export.table_rows(monthly, resolution="monthly", period=1, years=1)
    first = dict(zip(headers, rows[0]))
    check(first["Heating peak [kW]"] == 80.0 and first["Heating peak duration [h]"] == 6
          and first["Heating peak position"] == "End of month",
          "monthly data: the monthly table's peak, its duration and position")
    name = demand_export.default_file_name("Büro Süd", "BHE system 1", "monthly", "csv")
    check(name == "Büro_Süd_BHE_system_1_load_profile_monthly.csv", f"file name: {name}")

    from matplotlib.figure import Figure

    figure = Figure(figsize=(4, 3))
    axes = figure.add_subplot(111)
    axes.plot(np.arange(12), np.asarray(template["profile_values"]) / 1e3)
    for ext in demand_export.CHART_FORMATS:
        path = os.path.join(folder, f"chart.{ext}")
        demand_export.save_chart(figure, path)
        check(os.path.isfile(path) and os.path.getsize(path) > 500,
              f"chart as {ext.upper()} ({os.path.getsize(path)} bytes)")


# ---------------------------------------------------------------------------
# 6 batch P1: peaks with hot water (V-05b), "No cooling" (V-10a), a load of zeros (ROB-08)
# ---------------------------------------------------------------------------
_MONTHS_MWH = (7, 6, 5, 2, 0, 0, 0, 0, 0, 2, 5, 6.5)


def v05_demand(source="building", included=None, dhw_source="total"):
    """The analysis' V-05 case: January 7 MWh, a 13.5 kW heating peak (6 h), hot water
    15 MWh/a at COP 3.2 (an annual total, or the same as a monthly file column)."""
    demand = {
        "source": source, "cop": "4.5", "eer": "5.2", "cooling_mode": "passive",
        "dhw": True, "dhw_total": "15", "dhw_cop": "3.2",
        "profile_values": [monthly_table.mean_w(e) for e in _MONTHS_MWH],
        "monthly_peaks": {"heat": {"1": {"power_w": 13500.0, "hours": 6, "position": "end"}}},
    }
    if dhw_source == "profile":
        demand.update(dhw_source="profile", profile_dhw=[15e6 / 8760] * 12)
    if included is not None:
        demand["peak_dhw_included"] = included
    return demand


def _peak_load_kw(demand, n=12):
    """The ground load during January's heating peak [kW] as the run builds it."""
    g_heat, g_cool, dhw = demand_model.peak_factors(demand, n)
    conv = demand_model.conversion(demand)
    found = monthly_table.peak_loads(demand, n, cop=conv.cop or 4.0, eer=conv.eer or 5.0,
                                     dhw_w=dhw, factors=(g_heat, g_cool))
    return float(found.heat_load_w[0]) / 1e3


def section_p1():
    print("\n6. Batch P1: peaks with hot water, 'No cooling', a load of zeros")
    d_b = 15e6 / 8760  # the building's hot water [W]
    d_g = d_b * (1 - 1 / 3.2)  # its ground part
    g_h = 1 - 1 / 4.5
    # V-05b: the table of the analysis (building and ground load, total and file column)
    rows = []
    for source in ("building", "ground"):
        for dhw_source in ("total", "profile"):
            for included in (None, False, True):
                demand = v05_demand(source, included, dhw_source)
                got = _peak_load_kw(demand)
                if source == "building":
                    want = (g_h * (13500 - (d_b if included else 0.0)) + d_g) / 1e3
                else:
                    want = (13500 - (d_g if included else 0.0) + d_g) / 1e3
                rows.append((source, dhw_source, included, round(got, 3)))
                check(abs(got - want) < 1e-9, f"V-05b {source}, hot water {dhw_source}, "
                      f"peak_dhw_included {included}: ground load during the peak {got:.3f} kW")
    building = {r[2]: r[3] for r in rows if r[0] == "building" and r[1] == "total"}
    check(building == {None: 11.677, False: 11.677, True: 10.345},
          f"V-05b numbers: (b) 11.68 kW, (a) 10.35 kW {building}")
    ground = {r[2]: r[3] for r in rows if r[0] == "ground" and r[1] == "total"}
    check(ground[True] == 13.5, f"(a) for a ground load the ground sees exactly P ({ground[True]})")
    # the rules under (a): P - D below the mean
    mean = monthly_table.mean_w(7)
    tight = v05_demand(included=True)
    tight["monthly_peaks"]["heat"]["1"]["power_w"] = mean + d_b - 1.0
    codes = [p.code for p in monthly_table.problems(tight)]
    text = monthly_table.peak_problem(tight)
    check(codes == ["below_mean"] and "monthly mean including hot water" in text,
          f"(a) P = Q_h + D - 1 W: below_mean ({text[:70]}…)")
    loose = v05_demand(included=False)
    loose["monthly_peaks"]["heat"]["1"]["power_w"] = mean + d_b - 1.0
    check(not monthly_table.problems(loose), "(b) the same peak is valid (P > Q_h)")
    check(np.allclose(demand_model.peak_dhw_source_w(v05_demand(included=True), 12), d_b)
          and not np.any(demand_model.peak_dhw_source_w(v05_demand(included=False), 12))
          and not np.any(demand_model.peak_dhw_source_w(
              dict(v05_demand(included=True), dhw=False), 12)),
          "peak_dhw_source_w: D while included and hot water on, else zeros")
    # summary peak_w["heat"]: P + D (b) or P (a)
    heat_b = demand_model.summary(v05_demand(included=False)).peak_w["heat"]
    heat_a = demand_model.summary(v05_demand(included=True)).peak_w["heat"]
    check(abs(heat_b - (13500 + d_b)) < 1e-6 and abs(heat_a - 13500) < 1e-9,
          f"summary peak_w heat: (b) {heat_b / 1e3:.2f} kW, (a) {heat_a / 1e3:.2f} kW")
    # S5 as stored: no hot water, both options give the same peaks
    s5 = next(d for name, d in stored_demands() if name.startswith("S5_monthly_peaks"))
    found = [monthly_table.peak_loads(dict(s5, peak_dhw_included=flag), 12, cop=4.0, eer=5.0,
                                      dhw_w=0.0) for flag in (False, True)]
    check(peaks_equal(found[0], found[1]), "S5 (no hot water): both options give the same peaks")
    # V-10a: "No cooling"
    office = office_demand(cooling_mode="none")
    parts = demand_model.building_parts(office)
    conv = demand_model.conversion(office)
    ground_w = demand_model.ground_load(office)
    check(not np.any(parts.cool_w) and not np.any(conv.g_cool)
          and np.allclose(ground_w, np.asarray(office["profile_heat"]) * conv.g_heat[0] + d_g),
          "'No cooling': no cooling part, g_cool 0, ground = heating x g_h + hot water")
    check(demand_model.peak_factors(office, 12)[1].tolist() == [0.0] * 12,
          "peak_factors: g_cool 0")
    unsplit = {k: v for k, v in office.items() if k not in ("profile_heat", "profile_cool")}
    got = demand_model.ground_load(unsplit)
    check(np.all(got >= 0) and not np.any(np.signbit(got)),
          "'No cooling' without a split: the cooling values give exactly 0")
    peaks = {"heat": {"1": {"power_w": 80000.0, "hours": 6, "position": "end"}},
             "cool": {"7": {"power_w": 40000.0, "hours": 6, "position": "end"}}}
    for source, used in (("building", (1, 0)), ("ground", (1, 1))):
        d = office_demand(cooling_mode="none", source=source, monthly_peaks=peaks)
        check(monthly_table.peak_counts(d) == used and monthly_table.has_peaks(d),
              f"'No cooling', {source} load: peaks used {monthly_table.peak_counts(d)}")
    cooling_only = office_demand(cooling_mode="none", monthly_peaks={"cool": peaks["cool"]})
    check(not monthly_table.has_peaks(cooling_only) and not monthly_table.problems(cooling_only)
          and gui_adapter.plant_peaks({"demand": cooling_only}, np.zeros(12), "S") == (None, []),
          "'No cooling' with cooling peaks only: no peaks are used")
    d = office_demand(cooling_mode="none", monthly_peaks=peaks)
    found = monthly_table.peak_loads(d, 12, cop=4.5, eer=5.2, dhw_w=d_g)
    check(found.counts() == (1, 0), f"peak_loads skips the cooling peaks {found.counts()}")
    check(demand_model.conversion_text(office) == "COP 4.5, no cooling"
          and demand_model.cooling_text(office) == "no cooling"
          and demand_model.cooling_text(office, german=True) == "keine Kühlung"
          and demand_model.conversion_text(office, german=True) == "COP 4,5, keine Kühlung",
          "texts of 'No cooling' (English and the German report)")
    heating_only = office_demand(cooling_mode="passive", profile_cool=[0.0] * 12,
                                 profile_values=office["profile_heat"])
    check(demand_model.cooling_text(heating_only) == "no cooling (no cooling in the load data)"
          and demand_model.no_cooling_in_data(heating_only)
          and not demand_model.no_cooling_in_data(office_demand()),
          "V-10b: data without cooling says so whatever the cooling type")
    check(abs(demand_model.data_cooling_mwh(office) - 60.0) < 1e-9,
          f"data_cooling_mwh of the office with 'No cooling': {demand_model.data_cooling_mwh(office)}")
    # ROB-08: load_is_zero
    zero = {"source": "building", "profile_values": [0.0] * 12}
    cases = {
        "12 zeros": (zero, True),
        "8760 zeros": ({"source": "ground", "profile_values": [0.0] * 8760}, True),
        "no profile": ({"source": "building"}, False),
        "zeros + hot water": (dict(zero, dhw=True, dhw_total="15", dhw_cop="3.2"), False),
        "zeros + a peak": (dict(zero, monthly_peaks=peaks), False),
        "cooling only, 'No cooling'": ({"source": "building", "cooling_mode": "none",
                                        "profile_values": [-1000.0] * 12}, True),
        "cooling only, free cooling": ({"source": "building", "cooling_mode": "passive",
                                        "profile_values": [-1000.0] * 12}, False),
        "NaN": ({"source": "building", "profile_values": [float("nan")] * 12}, False),
        "heating": (v05_demand(), False),
    }
    for label, (demand, want) in cases.items():
        got = demand_model.load_is_zero(demand)
        check(got is want, f"load_is_zero {label}: {got}")
    try:
        from gui.core import input_rules  # pylint: disable=import-outside-toplevel
    except ImportError:
        input_rules = None
    if input_rules is not None:
        same = [label for label, (demand, _w) in cases.items()
                if input_rules.load_is_zero(demand) != demand_model.load_is_zero(demand)]
        check(not same, f"input_rules.load_is_zero agrees on every case {same}")
    # V-01a: the record of an edited distribution (display only)
    shares = {"name": "Residential building", "heat": [30.0] + [0.0] * 11, "cool": [0.0] * 12}
    result = demand_import.template_result(shares, "100", "0", "building", edited=True)
    plain = demand_import.template_result("Residential building", "100", "0", "building")
    check(result.record.get("edited") is True
          and result.record["distribution"]["heat"][0] == 30.0
          and "distribution" not in plain.record and "edited" not in plain.record
          and abs(result.keys["profile_values"][0] * 730 / 1e6 - 100) < 1e-9,
          "template_result(edited=True): the record keeps the distribution")


def main():
    started = time.perf_counter()
    section_identity()
    section_example()
    section_peaks()
    with tempfile.TemporaryDirectory(prefix="optigeos_demand_") as folder:
        keys, _heat, _cool, _dhw = section_import(folder)
        section_export(folder, keys)
    section_p1()
    print(f"\n{time.perf_counter() - started:.1f} s")
    if FAILED:
        print(f"\n{len(FAILED)} check(s) FAILED:")
        for what in FAILED:
            print("  - " + what)
        sys.exit(1)
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
