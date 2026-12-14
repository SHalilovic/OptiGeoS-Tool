# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Plausibility tests PL-01 ... PL-10 of the partners' test protocol (batch P1, PL-CHECK;
headless, about 1 min; with --limits about 1 min more).

    python -B test/checks/plausibility_check.py              # PL-01 ... PL-10
    python -B test/checks/plausibility_check.py PL-02 PL-06  # some tests
    python -B test/checks/plausibility_check.py --no-length  # simulations only (no length searches)
    python -B test/checks/plausibility_check.py --limits     # + LIMIT (PL-LIMIT, KP-4)

The base case is built in code (no project file except the BHE / fluid / grout entries copied
from ``test/stage_checks/S5_monthly_peaks``), the configurations come from the same builders as
in the project window (``gui.core.gui_adapter.build_simulation_config_for_array`` /
``build_optimization_config_for_array``) and run on the same services as the GUI
(``backend.services.simulation_service.run_simulation``,
``backend.services.optimization_service.run_optimization``), without run folders, with an own
temporary data, log and numba folder.  From the analysis of batch P1 (plausibility-tests).

Base case ("a small realistic plant"): 12 Double-U BHEs (3 x 4 grid, 6 m spacing), 100 m,
homogeneous ground lambda 2.0 W/(m K), c_v 2.2 MJ/(m3 K), T0 10 degC, q_geo 0.06 W/m2, no
groundwater; a building heating load of 90 MWh/a (monthly table, COP 4, heating peaks of
40 kW for 6 h in November-March), no cooling; 20 years; 1.2 m3/h per BHE; limits 0 / 35 degC
(BHE outlet, the default "Limits apply to").

Each test changes one parameter and checks the direction (and, where the physics gives one,
the size) of the reaction.  PL-06 also runs 1e-4 and 1e-3 m/s: the results must be finite
(V-26 / PE-02, fixed in batch P1).  LIMIT (only with ``--limits`` or the id): the length
search with the limits at the BHE outlet, the mean fluid temperature and the BHE inlet
(OW-01): outlet < mean < inlet, each within 2 m of the analysis' bisection (103.5 / 112.4 /
122.3 m).
Exit code 1 when a reaction is not plausible.
"""
from __future__ import annotations

import argparse
import copy
import json
import math
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
# own folders: the check never reads or changes the user's settings / library / logs
TMP = tempfile.mkdtemp(prefix="optigeos_plausibility_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))

import numpy as np  # noqa: E402

FAILED: list = []
REPORT: list = []          # (id, text) lines for the notes
MONTH_H = 730
LAT0, LON0 = 48.262, 11.668
T_MIN, T_MAX = 0.0, 35.0   # the limits of the base case [degC] (BHE outlet)


def check(ok, what, pid=""):
    line = ("ok    " if ok else "FAIL  ") + (f"[{pid}] " if pid else "") + what
    print(line, flush=True)
    REPORT.append(line)
    if not ok:
        FAILED.append(line)


def info(text, pid=""):
    line = "      " + (f"[{pid}] " if pid else "") + text
    print(line, flush=True)
    REPORT.append(line)


# --------------------------------------------------------------------------------------
# reusable part 1: the base case as plant states (as the windows save them)
# --------------------------------------------------------------------------------------
HEAT_SHARE = [0.17, 0.15, 0.13, 0.09, 0.05, 0.015, 0.01, 0.01, 0.03, 0.08, 0.12, 0.145]
COOL_SHARE = [0, 0, 0, 0, 0.10, 0.25, 0.35, 0.25, 0.05, 0, 0, 0]


def _offset_lonlat(dx, dy, lat0=LAT0, lon0=LON0):
    """lat / lon of a point ``dx`` m east and ``dy`` m north of (lat0, lon0)."""
    lat = lat0 + dy / 111_320.0
    lon = lon0 + dx / (111_320.0 * math.cos(math.radians(lat0)))
    return lat, lon


def grid_rows(nx, ny, spacing):
    """Table rows ``[name, lat, lon]`` of an ``nx`` x ``ny`` grid with ``spacing`` [m]."""
    rows, k = [], 0
    for j in range(ny):
        for i in range(nx):
            k += 1
            lat, lon = _offset_lonlat(i * spacing, j * spacing)
            rows.append([f"BHE-{k}", f"{lat:.9f}", f"{lon:.9f}"])
    return rows


def area_ring(nx, ny, spacing, margin=10.0):
    """The open area around the grid, ``[[lat, lon], ...]`` (closed ring)."""
    w, h = (nx - 1) * spacing, (ny - 1) * spacing
    corners = [(-margin, -margin), (w + margin, -margin), (w + margin, h + margin),
               (-margin, h + margin), (-margin, -margin)]
    return [list(_offset_lonlat(x, y)) for x, y in corners]


def monthly_demand(heat_mwh=110.0, cool_mwh=0.0, peak_kw=48.0, cop=4.0, eer=5.0,
                   cooling_mode="passive", peak_months=(1, 2, 3, 11, 12), peak_h=6,
                   cool_peak_kw=0.0, cool_peak_months=(6, 7, 8)):
    """A demand window state: monthly table of building loads (mean power per month [W])."""
    heat = [heat_mwh * 1e6 * s / MONTH_H for s in HEAT_SHARE]
    cool = [cool_mwh * 1e6 * s / MONTH_H for s in COOL_SHARE]
    peaks = {"heat": {}, "cool": {}}
    if peak_kw > 0:
        for m in peak_months:
            peaks["heat"][str(m)] = {"power_w": peak_kw * 1e3, "hours": peak_h,
                                     "position": "end"}
    if cool_peak_kw > 0 and cool_mwh > 0:
        for m in cool_peak_months:
            peaks["cool"][str(m)] = {"power_w": cool_peak_kw * 1e3, "hours": peak_h,
                                     "position": "end"}
    return {
        "profile_values": [h - c for h, c in zip(heat, cool)],
        "profile_heat": heat,
        "profile_cool": cool,
        "profile_path": "",
        "source": "building",
        "cop": f"{cop}",
        "eer": f"{eer}",
        "cooling_mode": cooling_mode,
        "total_heating": f"{heat_mwh:.1f}",
        "total_cooling": f"{cool_mwh:.1f}",
        "resolution": "monthly_1",
        "monthly_peaks": peaks,
    }


def subsurface(layers=None, t0=10.0, qgeo=0.06, gw_v=None, gw_dir=0.0):
    """A subsurface window state; ``layers`` rows ``[bottom m, material, lambda, c_v]``."""
    layers = layers or [["200", "Sandstein", "2.0", "2.2"]]
    return {
        "layers": layers,
        # every layer an aquifer (batch P2: groundwater with no marked layer blocks the run;
        # all marked, v acts on the whole length as before)
        "layer_gw": [True] * len(layers),
        "t0": f"{t0}",
        "qgeo": f"{qgeo}",
        "gw_enabled": gw_v is not None,
        "adv_velocity": "" if gw_v is None else f"{gw_v}",
        "adv_direction_deg": f"{gw_dir}",
        "tlog": [],
        "tlog_path": "",
    }


def _s5_ews():
    path = os.path.join(ROOT, "test", "stage_checks", "S5_monthly_peaks.optigeos")
    with open(path, "rb") as f:
        project = json.loads(f.read().decode("utf-8"))
    return copy.deepcopy(project["arrays"]["1"]["ews"])


def base_states(*, nx=3, ny=4, spacing=6.0, depth=100.0, demand=None, sub=None,
                grout_lambda=None, years=20):
    """The plant states of the base case (one BHE system, simulation ticked)."""
    ews = _s5_ews()
    if grout_lambda is not None:
        ews["grout"]["Wärmeleitfähigkeit"] = f"{grout_lambda}"
    return {
        "config": {
            "depth": f"{depth:g}",
            "mode": "Freifläche",
            "freiflaeche_coords": area_ring(nx, ny, spacing),
            "table_data": grid_rows(nx, ny, spacing),
        },
        "demand": demand or monthly_demand(),
        "subsurface": sub or subsurface(),
        "ews": ews,
        "options": {"aktiv": True, "simulation": True, "optimierung": False},
        "boundary": {"d_min": "4", "T_min": f"{T_MIN}", "T_max": f"{T_MAX}", "dt_max": "2",
                     "fluid_type": "water"},
        "optimization": {"goal": "Länge (nur Tiefe)", "years": years, "maxiter": 30,
                         "l_min": "30", "l_max": "300", "soil_limit": False},
        "simparams": {"compute_soil_field": False, "dt": "3600", "years": years,
                      "model": "coupled1d"},
    }


# --------------------------------------------------------------------------------------
# reusable part 2: run a plant state on the backend and read the key numbers
# --------------------------------------------------------------------------------------
def setup():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from database import initialize
    from gui.core import settings

    initialize()
    settings.load()
    return app


def simulate(states, years=20):
    """Key numbers of a simulation of ``states`` over ``years`` (operation = years)."""
    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter

    cfg, notes = gui_adapter.build_simulation_config_for_array(
        1, copy.deepcopy(states), years=years, start=0, operate_years=years, plant_years=None,
        compute_soil_field=False)
    t = time.perf_counter()
    res = run_simulation(cfg)
    out = np.asarray(res.outlet_temperature, float)
    inl = np.asarray(res.inlet_temperature, float)
    per_year = int(round(8760.0 / float(getattr(res, "step_hours", 1.0) or 1.0)))
    yrs = out.size // per_year
    first, last = out[:per_year], out[(yrs - 1) * per_year: yrs * per_year]
    mean = 0.5 * (out + inl)
    pk = res.peaks
    pk_mean_min = (float(np.min(0.5 * (pk.outlet + pk.inlet))) if pk is not None and len(pk)
                   else None)
    pk_in_min = float(np.min(pk.inlet)) if pk is not None and len(pk) else None
    # the outlet at the heating peaks, per year (the design minimum of each year)
    year_min = []
    for y in range(yrs):
        lo = float(np.min(out[y * per_year:(y + 1) * per_year]))
        if pk is not None and len(pk):
            sel = np.asarray(pk.year) == y + 1
            if np.any(sel):
                lo = min(lo, float(np.min(np.asarray(pk.outlet)[sel])))
        year_min.append(lo)
    flat = cfg.parameters
    return {
        "t_out_min": float(res.min_mean_fluid_temperature),     # design (series + peaks)
        "t_out_max": float(res.max_mean_fluid_temperature),
        "t_out_series_min": float(np.nanmin(out)),              # monthly steps alone
        "t_mean_min": min(float(np.nanmin(mean)), pk_mean_min if pk_mean_min is not None
                          else float("inf")),
        "t_in_min": min(float(np.nanmin(inl)), pk_in_min if pk_in_min is not None
                        else float("inf")),
        "t_in_series_min": float(np.nanmin(inl)),               # monthly means (base load)
        "t_mean_series_min": float(np.nanmin(mean)),
        "year1_min": year_min[0],
        "last_min": year_min[-1],
        "year1_mean": float(np.mean(first)),
        "last_mean": float(np.mean(last)),
        "year_min": year_min,
        "n": int(len(cfg.positions)),
        "length": float(res.length),
        "flow": float(flat["fluid"]["flow_rate_fluid"].split()[0]),
        "lambda": flat["soil"]["thermal_conductivity_soil"],
        "alpha": flat["soil"].get("thermal_diffusivity_soil"),
        "runtime": time.perf_counter() - t,
        "notes": notes,
        "res": res,
        "cfg": cfg,
    }


def length_search(states, years=20, reference=None):
    """The required length [m] of the configured BHEs (goal "Length", limits T_MIN / T_MAX).

    ``reference``: where the limits apply ("outlet", "inlet", "mean"; None: the states' own,
    the outlet), through the plant states' "fluid_limits" entry as the limit forms store it."""
    from backend.services.optimization_service import run_optimization
    from gui.core import gui_adapter

    st = copy.deepcopy(states)
    st["options"] = {"aktiv": True, "simulation": False, "optimierung": True}
    if reference is not None:
        st["fluid_limits"] = {"reference": reference}
    cfg, _notes = gui_adapter.build_optimization_config_for_array(1, st, years=years)
    t = time.perf_counter()
    res = run_optimization(cfg)
    sim = res.metadata.get("simulation")
    return {
        "L": float(res.optimal_length),
        "n": int(len(res.optimal_positions)),
        "total": float(res.optimal_length) * int(len(res.optimal_positions)),
        "converged": bool(res.success),
        "violations": res.metadata.get("violations"),
        "t_out_min": None if sim is None else float(sim.min_mean_fluid_temperature),
        # the temperature the limits apply to (the outlet for the default)
        "t_checked_min": None if sim is None else float(sim.min_checked_temperature),
        "reference": getattr(cfg, "fluid_reference", "outlet"),
        "runtime": time.perf_counter() - t,
        "res": res,
    }


def capacity_factor(states, base, t_lim=T_MIN, years=20, scale=2.0):
    """The factor on the heating load that brings the design minimum to ``t_lim``.

    The model is linear in the load at a constant flow: T(s) = T_u - s * D at the same
    time, so two runs give it (s = 1: ``base``; s = ``scale``); a third value (the
    interpolated factor) is not run.  Returns ``(factor, T_u)``."""
    st = copy.deepcopy(states)
    d = st["demand"]
    for key in ("profile_values", "profile_heat", "profile_cool"):
        d[key] = [scale * v for v in d[key]]
    for kind in ("heat", "cool"):
        for e in d["monthly_peaks"].get(kind, {}).values():
            e["power_w"] *= scale
    r2 = simulate(st, years)
    slope = (base["t_out_min"] - r2["t_out_min"]) / (scale - 1.0)
    t_u = base["t_out_min"] + slope
    return (t_u - t_lim) / slope if slope > 0 else float("nan"), t_u


def fmt(r):
    return (f"T_out min {r['t_out_min']:6.2f} (series {r['t_out_series_min']:6.2f}, mean-fluid "
            f"{r['t_mean_min']:6.2f}, inlet {r['t_in_min']:6.2f}), max {r['t_out_max']:6.2f} degC; "
            f"year-1 min {r['year1_min']:6.2f}, last-year min {r['last_min']:6.2f}; "
            f"n {r['n']}, L {r['length']:.0f} m, flow {r['flow']:.3f} kg/s; {r['runtime']:.1f} s")


def rb_of(r):
    """The borehole resistance Rb [m K/W] at the design flow of a simulation result."""
    meta = (r["res"].metadata or {}).get("flow") or {}
    return meta.get("rb_design"), meta.get("re_design"), meta.get("laminar")


def length_by_bisection(states, criterion, years=20, lo=40.0, hi=300.0, tol=0.5):
    """The shortest length [m] whose simulated ``criterion(result) >= T_MIN`` (bisection on
    simulations; for limits the length search does not offer: mean fluid, inlet)."""
    def ok(length):
        st = copy.deepcopy(states)
        st["config"]["depth"] = f"{length:.3f}"
        return criterion(simulate(st, years)) >= T_MIN
    if not ok(hi):
        return float("nan")
    while hi - lo > tol:
        mid = 0.5 * (lo + hi)
        if ok(mid):
            hi = mid
        else:
            lo = mid
    return hi


def scaled(states, factor, kinds=("heat",)):
    """``states`` with the heating (and / or cooling) energy and peaks times ``factor``."""
    st = copy.deepcopy(states)
    d = st["demand"]
    heat = np.asarray(d["profile_heat"], float)
    cool = np.asarray(d["profile_cool"], float)
    if "heat" in kinds:
        heat = heat * factor
    if "cool" in kinds:
        cool = cool * factor
    d["profile_heat"], d["profile_cool"] = list(heat), list(cool)
    d["profile_values"] = list(heat - cool)
    d["total_heating"] = f"{heat.sum() * MONTH_H / 1e6:.1f}"
    d["total_cooling"] = f"{cool.sum() * MONTH_H / 1e6:.1f}"
    for kind in kinds:
        for e in d["monthly_peaks"].get(kind, {}).values():
            e["power_w"] *= factor
    return st


# --------------------------------------------------------------------------------------
# the tests
# --------------------------------------------------------------------------------------
HEAT_MWH, PEAK_KW = 90.0, 40.0
YEARS = 20


def base():
    return base_states(demand=monthly_demand(heat_mwh=HEAT_MWH, peak_kw=PEAK_KW), years=YEARS)


def _lam_state(lam):
    st = base()
    st["subsurface"] = subsurface(layers=[["200", "Sandstein", f"{lam}", "2.2"]])
    return st


def pl01(ctx):
    pid = "PL-01"
    b = ctx["base_sim"]
    st150 = base()
    st150["config"]["depth"] = "150"
    r150 = simulate(st150, YEARS)
    info(f"100 m: {fmt(b)}", pid)
    info(f"150 m: {fmt(r150)}", pid)
    check(r150["t_out_min"] > b["t_out_min"] + 0.5,
          f"deeper BHEs: design minimum rises {b['t_out_min']:.2f} -> {r150['t_out_min']:.2f} degC",
          pid)
    f100, tu100 = capacity_factor(base(), b)
    f150, tu150 = capacity_factor(st150, r150)
    info(f"load factor to reach {T_MIN:g} degC: 100 m {f100:.3f} (T_u {tu100:.2f}), "
         f"150 m {f150:.3f} (T_u {tu150:.2f}) -> extractable power x{f150 / f100:.2f} "
         f"for x1.5 length", pid)
    check(1.25 < f150 / f100 < 1.75,
          f"extractable heating power rises about with the length: x{f150 / f100:.2f}", pid)
    if ctx.get("base_len"):
        total = ctx["base_len"]["total"]
        need = math.ceil(total / 150.0)
        info(f"required total length of the base (length search): {total:.0f} m -> "
             f"{total / 150:.2f} BHEs of 150 m", pid)
        for nx, ny in ((3, 3), (2, 4)):
            st = base_states(nx=nx, ny=ny, depth=150.0,
                             demand=monthly_demand(heat_mwh=HEAT_MWH, peak_kw=PEAK_KW))
            r = simulate(st, YEARS)
            info(f"{nx * ny} x 150 m: {fmt(r)}", pid)
            if nx * ny >= need:
                check(r["t_out_min"] >= T_MIN - 0.05,
                      f"{nx * ny} BHEs of 150 m (>= {need} needed) keep {T_MIN:g} degC: "
                      f"{r['t_out_min']:.2f}", pid)


def pl02(ctx):
    pid = "PL-02"
    rows = []
    for lam in (1.5, 2.0, 2.5, 3.0, 3.5):
        r = simulate(_lam_state(lam), YEARS)
        rows.append((lam, r))
        info(f"lambda {lam}: {fmt(r)}", pid)
    mins = [r["t_out_min"] for _, r in rows]
    check(all(b > a for a, b in zip(mins, mins[1:])),
          "design minimum rises with lambda: " + ", ".join(f"{m:.2f}" for m in mins), pid)
    _f20, tu20 = capacity_factor(_lam_state(2.0), rows[1][1])
    _f35, tu35 = capacity_factor(_lam_state(3.5), rows[4][1])
    info(f"undisturbed level T_u (fit) falls with lambda at a fixed heat flux (gradient "
         f"q/lambda): lambda 2.0 {tu20:.2f}, 3.5 {tu35:.2f} degC", pid)
    if ctx.get("lengths"):
        L20 = length_search(_lam_state(2.0), YEARS)
        L35 = length_search(_lam_state(3.5), YEARS)
        info(f"required length: lambda 2.0 {L20['L']:.0f} m, 3.5 {L35['L']:.0f} m", pid)
        check(L35["L"] < L20["L"],
              f"required length falls with lambda: {L20['L']:.0f} -> {L35['L']:.0f} m", pid)


def pl03(ctx):
    pid = "PL-03"
    rows = []
    for s in (5.0, 6.0, 8.0, 10.0):
        st = base_states(spacing=s, demand=monthly_demand(heat_mwh=HEAT_MWH, peak_kw=PEAK_KW))
        r = simulate(st, YEARS)
        rows.append((s, r))
        info(f"spacing {s:g} m: {fmt(r)}", pid)
    mins = [r["t_out_min"] for _, r in rows]
    check(all(b > a for a, b in zip(mins, mins[1:])),
          "design minimum rises with the spacing: " + ", ".join(f"{m:.2f}" for m in mins), pid)
    per_m = [(b - a) / (s2 - s1) for a, b, (s1, _), (s2, _) in
             zip(mins, mins[1:], rows, rows[1:])]
    check(all(b < a for a, b in zip(per_m, per_m[1:])),
          "the gain per metre of spacing falls (interference fades): "
          + ", ".join(f"{g:.3f} K/m" for g in per_m), pid)
    d1 = rows[2][1]["year1_min"] - rows[0][1]["year1_min"]
    dn = rows[2][1]["last_min"] - rows[0][1]["last_min"]
    check(dn > d1 >= -1e-6,
          f"5 -> 8 m: the gain grows with the years (interference builds up): year 1 "
          f"{d1:+.2f} K, year {YEARS} {dn:+.2f} K", pid)


def pl04(ctx):
    pid = "PL-04"
    b = ctx["base_sim"]
    r2 = simulate(scaled(base(), 2.0), YEARS)
    rh = simulate(scaled(base(), 0.5), YEARS)
    info(f"heating x0.5: {fmt(rh)}", pid)
    info(f"heating x1  : {fmt(b)}", pid)
    info(f"heating x2  : {fmt(r2)}", pid)
    check(r2["t_out_min"] < b["t_out_min"] - 1.0,
          f"doubled heating: design minimum falls {b['t_out_min']:.2f} -> {r2['t_out_min']:.2f}",
          pid)
    # linear model (constant flow): T(s) = T_u - s D  ->  T(0.5) is the midpoint
    t_u = 2 * b["t_out_min"] - r2["t_out_min"]
    pred = t_u - 0.5 * (t_u - b["t_out_min"])
    check(abs(rh["t_out_min"] - pred) < 0.05,
          f"linear in the load: T(0.5) {rh['t_out_min']:.3f} vs {pred:.3f} from T(1), T(2)", pid)
    if ctx.get("lengths"):
        L2 = length_search(scaled(base(), 2.0), YEARS)
        L1 = ctx["base_len"]
        info(f"required length: x1 {L1['L']:.0f} m, x2 {L2['L']:.0f} m "
             f"(ratio {L2['L'] / L1['L']:.2f})", pid)
        check(1.5 < L2["L"] / L1["L"] < 2.6,
              f"doubled heating needs {L2['L'] / L1['L']:.2f} x the length", pid)


def _year_mean(r, year):
    out = np.asarray(r["res"].outlet_temperature, float)
    per = int(round(8760.0 / float(r["res"].step_hours)))
    return float(np.mean(out[(year - 1) * per: year * per]))


def pl05(ctx):
    pid = "PL-05"
    b = ctx["base_sim"]
    ground_heat = HEAT_MWH * (1 - 1 / 4.0)
    rows = [(0.0, b)]
    for cool in (0.5 * ground_heat, ground_heat):
        st = base()
        st["demand"] = monthly_demand(heat_mwh=HEAT_MWH, peak_kw=PEAK_KW, cool_mwh=cool,
                                      cooling_mode="passive")
        rows.append((cool, simulate(st, YEARS)))
    for cool, r in rows:
        info(f"passive cooling {cool:5.1f} MWh/a: {fmt(r)}; annual mean year 1 "
             f"{r['year1_mean']:.2f}, year {YEARS} {r['last_mean']:.2f}", pid)
    decl = [r["year1_min"] - r["last_min"] for _, r in rows]
    check(decl[0] > decl[1] > decl[2],
          "long-term decline of the design minimum shrinks with cooling: "
          + ", ".join(f"{d:.2f} K" for d in decl), pid)
    check(rows[1][1]["t_out_min"] > b["t_out_min"]
          and rows[2][1]["t_out_min"] > rows[1][1]["t_out_min"],
          "design minimum rises with the injected heat: " + ", ".join(
              f"{r['t_out_min']:.2f}" for _, r in rows), pid)
    bal = rows[2][1]
    drift = bal["last_mean"] - _year_mean(bal, 2)
    check(abs(drift) < 0.3,
          f"balanced ground load ({ground_heat:.1f} MWh/a each way): annual mean drifts "
          f"{drift:+.2f} K from year 2 to year {YEARS}", pid)
    check(bal["t_out_max"] > b["t_out_max"],
          f"with cooling the maximum rises {b['t_out_max']:.2f} -> {bal['t_out_max']:.2f}", pid)


def pl06(ctx):
    pid = "PL-06"
    b = ctx["base_sim"]
    rows = [(0.0, b)]
    for v in (1e-8, 1e-7, 1e-6, 1e-5):
        st = base()
        st["subsurface"] = subsurface(gw_v=v, gw_dir=0.0)
        rows.append((v, simulate(st, YEARS)))
    for v, r in rows:
        info(f"v {v:7.0e} m/s: {fmt(r)}", pid)
    mins = [r["t_out_min"] for _, r in rows]
    check(all(bb >= a - 1e-3 for a, bb in zip(mins, mins[1:])),
          "design minimum rises with the groundwater velocity: "
          + ", ".join(f"{m:.2f}" for m in mins), pid)
    r6 = dict(rows)[1e-6]
    check(r6["t_out_min"] > b["t_out_min"] + 0.3,
          f"0 -> 1e-6 m/s: {b['t_out_min']:.2f} -> {r6['t_out_min']:.2f} degC", pid)
    check((r6["year1_min"] - r6["last_min"]) < (b["year1_min"] - b["last_min"]),
          f"1e-6 m/s: long-term decline {r6['year1_min'] - r6['last_min']:.2f} K < without "
          f"groundwater {b['year1_min'] - b['last_min']:.2f} K", pid)
    st = base()
    st["subsurface"] = subsurface(gw_v=1e-6, gw_dir=90.0)
    r90 = simulate(st, YEARS)
    info(f"1e-6 m/s towards 90 deg: {fmt(r90)}", pid)
    check(abs(r90["t_out_min"] - r6["t_out_min"]) < 0.5,
          f"direction changes little for a compact field: 0 deg {r6['t_out_min']:.2f}, 90 deg "
          f"{r90['t_out_min']:.2f}", pid)
    # far beyond the plausible range (PE-02 / PE-03 / V-26): since batch P1 (U1 / U5: the
    # exponents of the moving line source folded) the run gives finite numbers, and the
    # limits are judged on them (a NaN would be an 'invalid' violation, never "kept")
    for v in (1e-4, 1e-3):
        st = base()
        st["subsurface"] = subsurface(gw_v=v)
        try:
            r = simulate(st, YEARS)
        except Exception as exc:  # pylint: disable=broad-except
            check(False, f"v {v:.0e} m/s: no result ({type(exc).__name__}: {exc})", pid)
            continue
        res = r["res"]
        finite = bool(np.all(np.isfinite(res.outlet_temperature))
                      and np.all(np.isfinite(res.inlet_temperature))
                      and (res.peaks is None or np.all(np.isfinite(res.peaks.outlet))))
        info(f"v {v:.0e} m/s: {fmt(r)}; finite series {finite}", pid)
        run_notes = [str(n) for n in (res.metadata.get("notes") or [])]
        info(f"v {v:.0e} m/s: run notes {run_notes}", pid)
        check(finite, f"v {v:.0e} m/s: finite temperatures (series and peaks)", pid)
        check(not any(x.get("kind") == "invalid" for x in res.metadata.get("violations") or [])
              and r["t_out_min"] >= mins[-1] - 1e-3,
              f"v {v:.0e} m/s: a valid reading {r['t_out_min']:.2f} degC, not below 1e-5 m/s "
              f"({mins[-1]:.2f})", pid)


def pl07(ctx):
    pid = "PL-07"
    b = ctx["base_sim"]
    st24 = base_states(nx=4, ny=6, demand=monthly_demand(heat_mwh=HEAT_MWH, peak_kw=PEAK_KW))
    r24 = simulate(st24, YEARS)
    info(f"12 BHEs: {fmt(b)}", pid)
    info(f"24 BHEs: {fmt(r24)}", pid)
    check(r24["t_out_min"] > b["t_out_min"] + 1.0,
          f"same load on 24 BHEs: design minimum {b['t_out_min']:.2f} -> {r24['t_out_min']:.2f}",
          pid)
    f12, _ = capacity_factor(base(), b)
    f24, _ = capacity_factor(st24, r24)
    info(f"load factor to reach {T_MIN:g} degC: 12 BHEs {f12:.3f}, 24 BHEs {f24:.3f} "
         f"-> field power x{f24 / f12:.2f}", pid)
    check(1.6 < f24 / f12 <= 2.05,
          f"field power about proportional to the count (a bit less: interference): "
          f"x{f24 / f12:.2f}", pid)
    if ctx.get("lengths"):
        L24 = length_search(st24, YEARS)
        L12 = ctx["base_len"]
        info(f"required length: 12 x {L12['L']:.0f} m = {L12['total']:.0f} m; 24 x "
             f"{L24['L']:.0f} m = {L24['total']:.0f} m", pid)
        check(L24["L"] < L12["L"], "24 BHEs need shorter BHEs", pid)


def pl08(ctx):
    pid = "PL-08"
    rows = []
    for g in (0.8, 1.2, 2.0, 2.5):
        st = base_states(grout_lambda=g, demand=monthly_demand(heat_mwh=HEAT_MWH, peak_kw=PEAK_KW))
        r = simulate(st, YEARS)
        rb, re_, lam = rb_of(r)
        rows.append((g, r, rb))
        info(f"grout {g}: Rb {rb:.3f} m K/W (Re {re_:.0f}, laminar {lam}); {fmt(r)}", pid)
    rbs = [rb for _, _, rb in rows]
    mins = [r["t_out_min"] for _, r, _ in rows]
    check(all(b < a for a, b in zip(rbs, rbs[1:])), "Rb falls with the grout conductivity", pid)
    check(all(b > a for a, b in zip(mins, mins[1:])),
          "higher Rb -> lower design minimum: " + ", ".join(
              f"Rb {rb:.3f}: {m:.2f}" for rb, m in zip(rbs, mins)), pid)
    # flow: laminar -> turbulent (the jump of Rb at Re 2300)
    for vol in (1.0, 1.2, 1.4, 1.6, 2.0):
        st = base()
        st["ews"]["thermo"]["volumenstrom"] = f"{vol}"
        r = simulate(st, YEARS)
        rb, re_, lam = rb_of(r)
        info(f"flow {vol} m3/h per BHE: Re {re_:.0f} ({'laminar' if lam else 'turbulent'}), "
             f"Rb {rb:.3f}; {fmt(r)}", pid)


def pl09(ctx):
    pid = "PL-09"
    layered = [["30", "Ton/Schluff", "1.5", "2.4"], ["70", "Sandstein", "2.3", "2.2"],
               ["200", "Granit", "3.0", "2.1"]]
    lam_avg = (30 * 1.5 + 40 * 2.3 + 30 * 3.0) / 100.0
    cv_avg = (30 * 2.4 + 40 * 2.2 + 30 * 2.1) / 100.0
    st_l = base()
    st_l["subsurface"] = subsurface(layers=layered)
    r_l = simulate(st_l, YEARS)
    st_h = base()
    st_h["subsurface"] = subsurface(layers=[["200", "Sandstein", f"{lam_avg}", f"{cv_avg}"]])
    r_h = simulate(st_h, YEARS)
    r_lo = simulate(_lam_state(1.5), YEARS)
    r_hi = simulate(_lam_state(3.0), YEARS)
    info(f"layered (1.5 / 2.3 / 3.0): lambda used {r_l['lambda']}, alpha {r_l['alpha']}; "
         f"{fmt(r_l)}", pid)
    info(f"homogeneous {lam_avg:.2f} / {cv_avg:.2f} (the 0-100 m mean): alpha {r_h['alpha']}; "
         f"{fmt(r_h)}", pid)
    info(f"homogeneous 1.5: {fmt(r_lo)}", pid)
    info(f"homogeneous 3.0: {fmt(r_hi)}", pid)
    lam_used = float(str(r_l["lambda"]).split()[0])
    check(abs(lam_used - lam_avg) < 1e-6,
          f"layered: the run uses the depth-weighted mean over the BHE length "
          f"({lam_used:.4f} vs {lam_avg:.4f})", pid)
    check(r_lo["t_out_min"] < r_l["t_out_min"] < r_hi["t_out_min"],
          f"layered result between the homogeneous 1.5 and 3.0: {r_lo['t_out_min']:.2f} < "
          f"{r_l['t_out_min']:.2f} < {r_hi['t_out_min']:.2f}", pid)
    # same mean lambda; only the layered geothermal profile (q/lambda per layer) differs
    q = 0.06
    z = np.linspace(0.0, 100.0, 100001)
    grad = np.where(z < 30, q / 1.5, np.where(z < 70, q / 2.3, q / 3.0))
    tz = np.concatenate([[0.0], np.cumsum(0.5 * (grad[1:] + grad[:-1]) * np.diff(z))])
    tg_l = float(np.trapezoid(tz, z) / 100.0) if hasattr(np, "trapezoid") else float(
        np.trapz(tz, z) / 100.0)
    tg_h = q / lam_avg * 50.0
    info(f"undisturbed mean along 100 m above T0: layered {tg_l:.3f} K, homogeneous "
         f"{tg_h:.3f} K (difference {tg_l - tg_h:+.3f} K)", pid)
    diff = r_l["t_out_min"] - r_h["t_out_min"]
    check(abs(diff - (tg_l - tg_h)) < 0.15,
          f"layered - homogeneous(mean) = {diff:+.3f} K, explained by the layered geothermal "
          f"profile ({tg_l - tg_h:+.3f} K)", pid)
    deep = copy.deepcopy(layered)
    deep[-1:] = [["100", "Granit", "3.0", "2.1"], ["200", "Basalt", "1.0", "2.5"]]
    st_d = base()
    st_d["subsurface"] = subsurface(layers=deep)
    r_d = simulate(st_d, YEARS)
    check(abs(r_d["t_out_min"] - r_l["t_out_min"]) < 1e-6,
          f"a layer below the BHE (100-200 m) changes nothing: {r_d['t_out_min']:.4f} vs "
          f"{r_l['t_out_min']:.4f}", pid)


def pl10(ctx):
    pid = "PL-10"
    r1 = simulate(base(), 1)
    r30 = simulate(base(), 30)
    info(f"1 year  : {fmt(r1)}", pid)
    info(f"30 years: {fmt(r30)}", pid)
    s1 = np.asarray(r1["res"].outlet_temperature)
    a = np.asarray(r30["res"].outlet_temperature)[:s1.size]
    diff = float(np.max(np.abs(a - s1)))
    # not bit-identical: the core's quadrature grid is {0} u logspace(t_lo, t_max) u nodes
    # (optigeos_v2/step_kernel.py, fine_grid), t_max = the run's end, so the O(h^2) quadrature
    # error of year 1 depends on the run length (measured: < 1 mK)
    check(diff < 0.01, f"year 1 of the 30-year run = the 1-year run (max diff {diff:.1e} K)", pid)
    check(abs(r30["year1_min"] - r1["t_out_min"]) < 0.01,
          f"design minimum of year 1 the same: {r30['year1_min']:.4f} vs {r1['t_out_min']:.4f}",
          pid)
    ym = r30["year_min"]
    check(ym[-1] < ym[0] - 1.0, f"long-term decline: year 1 {ym[0]:.2f}, year 30 {ym[-1]:.2f}",
          pid)
    d1, d2, d3 = ym[0] - ym[9], ym[9] - ym[19], ym[19] - ym[29]
    check(d1 > d2 > d3 > 0,
          f"the decline slows down: years 1-10 {d1:.2f} K, 10-20 {d2:.2f} K, 20-30 {d3:.2f} K",
          pid)


#: the lengths of the analysis for T >= 0 degC (bisection on simulations) [m], and the band
LIMIT_BISECTION_M = {"outlet": 103.5, "mean": 112.4, "inlet": 122.3}
LIMIT_BAND_M = 2.0


def limits_location(ctx):
    """Not a protocol test (PL-LIMIT, OW-01 / V-03): the required length for the limits at the
    BHE outlet (the default), the mean fluid temperature (EED, GHEtool default) and the BHE
    inlet (VDI style), each by the length search with that "Limits apply to"."""
    pid = "LIMIT"
    st = base()
    t = time.perf_counter()
    runs = {"outlet": ctx.get("base_len") or length_search(st, YEARS)}
    runs["mean"] = length_search(st, YEARS, reference="mean")
    runs["inlet"] = length_search(st, YEARS, reference="inlet")
    for ref, r in runs.items():
        info(f"limits at the {ref}: L {r['L']:.1f} m ({r['reference']}), final checked minimum "
             f"{r['t_checked_min']:.2f} degC, converged {r['converged']}, violations "
             f"{r['violations']} ({r['runtime']:.1f} s)", pid)
        check(r["reference"] == ref and abs(r["L"] - LIMIT_BISECTION_M[ref]) <= LIMIT_BAND_M,
              f"{ref}: length search {r['L']:.1f} m within {LIMIT_BAND_M:g} m of the analysis' "
              f"bisection {LIMIT_BISECTION_M[ref]} m", pid)
        check(r["t_checked_min"] is not None and r["t_checked_min"] >= T_MIN - 0.02
              and not [v for v in r["violations"] or [] if v.get("kind") in ("T_min", "T_max")],
              f"{ref}: the final {ref} keeps T_min ({r['t_checked_min']:.2f} degC)", pid)
    L_out, L_mean, L_in = (runs[k]["L"] for k in ("outlet", "mean", "inlet"))
    check(L_out < L_mean < L_in,
          f"heating: outlet limit < mean-fluid limit < inlet limit: {L_out:.1f} < {L_mean:.1f} "
          f"< {L_in:.1f} m ({time.perf_counter() - t:.0f} s)", pid)
    # the length search agrees with a bisection on simulations (the outlet)
    L_sim = length_by_bisection(st, lambda r: r["t_out_min"], lo=90.0, hi=120.0, tol=0.25)
    check(abs(L_sim - L_out) <= 1.5,
          f"the length search agrees with a bisection on simulations: {L_out:.1f} vs "
          f"{L_sim:.1f} m", pid)
    # the outlet limit rewards a smaller flow (a larger spread), the inlet limit does not
    rows = []
    for vol in (0.8, 1.2):
        s2 = base()
        s2["ews"]["thermo"]["volumenstrom"] = f"{vol}"
        rows.append((vol, simulate(s2, YEARS)))
    (v_lo, r_lo), (v_hi, r_hi) = rows
    info(f"flow {v_lo} vs {v_hi} m3/h per BHE (both laminar, same Rb): outlet min "
         f"{r_lo['t_out_min']:.2f} vs {r_hi['t_out_min']:.2f}, mean {r_lo['t_mean_min']:.2f} vs "
         f"{r_hi['t_mean_min']:.2f}, inlet {r_lo['t_in_min']:.2f} vs {r_hi['t_in_min']:.2f} degC",
         pid)
    check(r_lo["t_out_min"] > r_hi["t_out_min"] and r_lo["t_in_min"] < r_hi["t_in_min"],
          "with the outlet limit a smaller flow looks better although the BHE inlet (HP outlet, "
          "the coldest fluid) gets colder", pid)


TESTS = {"PL-01": pl01, "PL-02": pl02, "PL-03": pl03, "PL-04": pl04, "PL-05": pl05,
         "PL-06": pl06, "PL-07": pl07, "PL-08": pl08, "PL-09": pl09, "PL-10": pl10,
         "LIMIT": limits_location}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("tests", nargs="*",
                        help="test ids (default: PL-01 ... PL-10; LIMIT with --limits)")
    parser.add_argument("--no-length", action="store_true", help="no length searches")
    parser.add_argument("--limits", action="store_true",
                        help="also LIMIT: the length search at the outlet / mean / inlet")
    args = parser.parse_args(argv)
    unknown = [pid for pid in args.tests if pid not in TESTS]
    if unknown:
        print(f"unknown test id(s) {unknown}; ids: {', '.join(TESTS)}", flush=True)
        return 2
    tests = list(args.tests or [pid for pid in TESTS if pid != "LIMIT"])
    if args.limits and "LIMIT" not in tests:
        tests.append("LIMIT")
    setup()
    t0 = time.perf_counter()
    ctx = {"lengths": not args.no_length}
    ctx["base_sim"] = simulate(base(), YEARS)
    info("base: " + fmt(ctx["base_sim"]))
    for n in ctx["base_sim"]["notes"]:
        info("  note: " + str(n))
    if ctx["lengths"]:
        L = length_search(base(), YEARS)
        ctx["base_len"] = L
        info(f"base length search: L {L['L']:.1f} m x {L['n']} = {L['total']:.0f} m, converged "
             f"{L['converged']}, final T_out min {L['t_out_min']:.2f} degC ({L['runtime']:.1f} s)")
        check(L["t_out_min"] is not None and abs(L["t_out_min"] - T_MIN) < 0.3,
              f"length search ends at the limit: {L['t_out_min']:.2f} degC (rounded up to 1 m)")
    for pid in tests:
        t = time.perf_counter()
        print(f"--- {pid}", flush=True)
        try:
            TESTS[pid](ctx)
        except Exception as exc:  # pylint: disable=broad-except
            import traceback
            traceback.print_exc()
            check(False, f"{pid} raised {type(exc).__name__}: {exc}", pid)
        print(f"      ({time.perf_counter() - t:.1f} s)", flush=True)
    print(f"total {time.perf_counter() - t0:.0f} s; {len(FAILED)} failed", flush=True)
    for line in FAILED:
        print(line)
    return 1 if FAILED else 0


if __name__ == "__main__":
    CODE = main()
    sys.stdout.flush()
    os._exit(CODE)
