# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the peak loads of the monthly table in the services (Batch 13; about
2 min).

    python test/checks/peak_run_check.py

The peaks of a monthly load table (``backend.models.peaks.PeakLoads``) leave the run
itself unchanged: the services add the outlet at the end of every peak window
(``optigeos_v2.peak_pulse``) and fold it into the result's min / max.  The checks use the
field of ``S1_simulation`` (25 BHEs, 120 m) and the peak table of the stage check
``S5_monthly_peaks``: the monthly means of the heating / cooling part of S1's hourly
ground profile, the peaks their monthly maxima, 6 h (shorter where 6 h of the peak exceed
the month's energy), February heating at the start of the month, August cooling in the
middle, the others at the end.

* Simulation service, 3 years on monthly steps: ``peaks=None`` and all-zero peaks give
  ``np.array_equal`` series and ``result.peaks`` None, and with peaks the series stay the
  same.  The key figures (``min/max_mean_fluid_temperature``, the limit check) are the
  extremes of the series and the peaks; month, year and time of every event agree; the
  inlet at a peak is the outlet minus the peak load over the flow; the run note; the run
  folder has ``peaks.csv``, ``peak_temperatures.csv`` and "peaks" in its manifest.
* Joint simulation on a 1-h common step: the S5 system (2 years from year 1) next to a
  small hourly system (3 years).  The outlet at the peaks is within 5 mK of the joint
  hourly run of the explicit heating and cooling scenario series (q - b in the month,
  q + dP in the window), and both systems' outlet series are bit-identical with and
  without the peaks.
* The exchange of critical times with events (``new_critical_hours``, ``exchange_notes``,
  ``event_describer``), ``with_simulated_outlet`` and ``final_simulation_config``.
* Length search (coupled 1D and uniform) with a binding heating peak: the simulated
  minimum of the final design (with the peaks) is T_min within 0.02 K, at a heating peak.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import copy
import dataclasses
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

MONTH_H = 730
YEARS = 3
TOL_JOINT_K = 5e-3        # 5 mK: joint run with peaks against its hourly scenario run
TOL_LIMIT_K = 0.02        # the length search ends at T_min within the limit tolerance
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


# --- the S1 field and the S5 peak table ---------------------------------------------------
def s1_configs():
    """S1's simulation configuration (YEARS years, no soil map) and its optimization
    configuration (the length goal on the table positions)."""
    from gui.core import gui_adapter

    project = run_checks._load_project(
        os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    states = run_checks._plant_states(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=YEARS, start=0, operate_years=YEARS, plant_years=None,
        compute_soil_field=False)
    states.setdefault("optimization", {})["goal"] = "Länge (nur Tiefe)"   # the table positions
    ocfg, _notes = gui_adapter.build_optimization_config_for_array(1, states, years=YEARS)
    return cfg, ocfg


def s5_table(q):
    """``(monthly mean ground load [W] (12,), PeakLoads (12,))`` of the S5 table, made from
    an hourly ground profile of one year (the net rule: during a heating peak the cooling
    pauses, and the other way round)."""
    from backend.models.peaks import PeakLoads, window_end_h

    q = np.asarray(q, float).reshape(12, MONTH_H)
    qh, qc = np.where(q > 0, q, 0.0), np.where(q < 0, -q, 0.0)
    Qh, Qc = qh.mean(1), qc.mean(1)
    Ph, Pc = qh.max(1), qc.max(1)

    def duration(P, Q):
        if P <= 0 or Q <= 0:
            return 0
        return 6 if P * 6 <= Q * MONTH_H else int(np.floor(Q * MONTH_H / P))

    dh = np.array([duration(Ph[m], Qh[m]) for m in range(12)])
    dc = np.array([duration(Pc[m], Qc[m]) for m in range(12)])
    dp_h = np.where(dh > 0, Ph - Qh + Qc, 0.0)
    dp_c = np.where(dc > 0, -(Pc - Qc + Qh), 0.0)
    eh = np.array([window_end_h("start" if m == 1 else "end", dh[m]) if dh[m] else 0
                   for m in range(12)])
    ec = np.array([window_end_h("middle" if m == 7 else "end", dc[m]) if dc[m] else 0
                   for m in range(12)])
    mean = Qh - Qc
    peaks = PeakLoads(heat_dp=dp_h, heat_hours=dh, heat_end_h=eh, heat_load_w=mean + dp_h,
                      cool_dp=dp_c, cool_hours=dc, cool_end_h=ec, cool_load_w=mean + dp_c)
    return mean, peaks


def scenario(mean, peaks, years, kind):
    """The hourly ground load of one scenario over ``years`` (the table repeated): q - b in
    a month with a peak of ``kind``, q + dP in its window, q in the other months."""
    hourly = np.repeat(np.tile(mean, years), MONTH_H)
    pre = "heat" if kind > 0 else "cool"
    dp_all = np.tile(getattr(peaks, f"{pre}_dp"), years)
    d_all = np.tile(getattr(peaks, f"{pre}_hours"), years)
    e_all = np.tile(getattr(peaks, f"{pre}_end_h"), years)
    for m in np.flatnonzero(dp_all):
        start = MONTH_H * int(m)
        d, e, dp = int(d_all[m]), int(e_all[m]), float(dp_all[m])
        b = dp * d / (MONTH_H - d)
        hourly[start:start + MONTH_H] -= b
        hourly[start + e - d:start + e] += dp + b
    assert np.allclose(hourly.reshape(-1, MONTH_H).mean(1), np.tile(mean, years))
    return hourly


# --- 1. simulation service ----------------------------------------------------------------
def check_simulation(cfg, mean, peaks):
    """Identity without peaks, the key figures with them, the run folder; returns the base
    configuration (monthly, no peaks) and the result with peaks."""
    from backend.io.run_store import RunStore, read_manifest
    from backend.models.peaks import no_peaks
    from backend.services.simulation_service import peak_note, run_simulation, simulation_meta

    base = dataclasses.replace(cfg, demand_w=mean, peaks=None, boundary_polygon=None,
                               sensor_xy=None, metadata=dict(cfg.metadata))
    zero_cfg = dataclasses.replace(base, peaks=no_peaks(12))
    peak_cfg = dataclasses.replace(base, peaks=peaks)
    check(zero_cfg.peaks is None and base.step_hours == MONTH_H,
          "SimulationConfig: all-zero peaks become None; the monthly profile runs on 730-h "
          "steps")
    t = time.perf_counter()
    r0 = run_simulation(base)
    rz = run_simulation(zero_cfg)
    folder = tempfile.mkdtemp(prefix="peak_run_check_")
    try:
        rp = run_simulation(peak_cfg, run_store=RunStore(folder))
        print(f"      three monthly simulations ({YEARS} years, {cfg.model}): "
              f"{time.perf_counter() - t:.1f} s", flush=True)
        same = all(np.array_equal(getattr(a, k), getattr(b, k))
                   for a, b in ((r0, rz), (r0, rp))
                   for k in ("outlet_temperature", "inlet_temperature", "time_years"))
        check(same and r0.peaks is None and rz.peaks is None,
              "peaks=None and all-zero peaks: identical series, result.peaks None; with peaks "
              "the series stay bit-identical")
        pk = rp.peaks
        nh, nc = peaks.counts()
        k_expected = YEARS * (nh + nc)
        check(pk is not None and len(pk) == k_expected
              and int(np.sum(pk.kind > 0)) == YEARS * nh,
              f"with peaks: {0 if pk is None else len(pk)} events ({YEARS} x {nh} heating + "
              f"{YEARS} x {nc} cooling)")
        if pk is None:
            return base, rp
        series = rp.outlet_temperature
        lo = min(float(np.min(series)), pk.outlet_min)
        hi = max(float(np.max(series)), pk.outlet_max)
        check(rp.min_mean_fluid_temperature == lo and rp.max_mean_fluid_temperature == hi
              and rp.min_outlet_series == float(np.min(series)),
              f"key figures = extremes of the series and the peaks: min "
              f"{rp.min_mean_fluid_temperature:.4f} °C (series {rp.min_outlet_series:.4f}), "
              f"max {rp.max_mean_fluid_temperature:.4f} °C (series {rp.max_outlet_series:.4f})")
        readings = rp.metadata.get("final_readings") or {}
        check(readings.get("t_out_min") == lo and readings.get("t_out_max") == hi,
              "the limit check reads the key figures with the peaks")
        hour = pk.time_years * 8760.0 - float(base.start_year) * 8760.0
        index = np.ceil(hour / MONTH_H - 1e-9).astype(int) - 1
        check(np.allclose(hour, np.rint(hour), atol=1e-6)
              and np.array_equal(pk.month, index % 12 + 1)
              and np.array_equal(pk.year, index // 12 + 1),
              "month, year and time of every event agree (the frame of time_years)")
        demand = peak_cfg.build_full_demand()
        k = int(np.argmax(np.abs(demand)))
        mcp = demand[k] / (rp.outlet_temperature[k] - rp.inlet_temperature[k])
        ratio = pk.load_w / (pk.outlet - pk.inlet)
        check(np.allclose(ratio, mcp, rtol=1e-9, atol=0.0),
              "inlet at a peak = outlet - peak load / (m c_p), as the series")
        coldest = pk.at_min()
        check(peak_note(rp) in (rp.metadata.get("notes") or []),
              f"run note: {peak_note(rp)} (coldest event: {coldest})")
        run_dir = rp.run_dir
        manifest = read_manifest(run_dir)
        with open(os.path.join(run_dir, "peak_temperatures.csv"), encoding="utf-8") as f:
            rows = f.read().splitlines()
        check((manifest.get("config") or {}).get("peaks") == k_expected
              and manifest.get("inputs", {}).get("peaks") == "peaks.csv"
              and os.path.isfile(os.path.join(run_dir, "peaks.csv"))
              and manifest.get("outputs", {}).get("peak_temperatures")
              == "peak_temperatures.csv" and len(rows) == k_expected + 1
              and "peaks" not in simulation_meta(base),
              f"run folder: peaks.csv, peak_temperatures.csv ({len(rows) - 1} rows), manifest "
              f"config peaks = {(manifest.get('config') or {}).get('peaks')}; none without "
              "peaks")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return base, rp


# --- 2. joint simulation on a 1-h common step ----------------------------------------------
def joint_config(cfg, demand_a, peaks_a):
    """System A (S1's field, 2 years from year 1; ``demand_a`` monthly with ``peaks_a`` or
    an hourly scenario) next to system B (a 2 x 2 field 30 m away, S1's hourly profile
    times 0.15, 3 years from year 0)."""
    from backend.adapters import params_builder
    from backend.models.multi import MultiSystemConfig, SystemSpec

    flat = params_builder.flatten_parameters(cfg.parameters)
    pos = np.asarray(cfg.positions, float).reshape(-1, 2)
    flat_b = dict(flat, flow_rate_fluid=float(flat["flow_rate_fluid"]) * 4 / len(pos),
                  length=80.0)
    xs = np.arange(2) * 6.0
    pos_b = np.array([(x, y) for y in xs for x in xs]) + [pos[:, 0].max() + 30.0,
                                                          pos[:, 1].mean()]
    a = SystemSpec(index=1, name="A", role="sim", parameters={}, demand_w=demand_a,
                   bhe_type=cfg.bhe_type, start_year=1, operate_years=2, positions=pos,
                   length=float(flat["length"]), flat=dict(flat), soil_constraint=False,
                   peaks=peaks_a)
    b = SystemSpec(index=2, name="B", role="sim", parameters={},
                   demand_w=0.15 * np.asarray(cfg.demand_w, float)[:8760],
                   bhe_type=cfg.bhe_type, start_year=0, operate_years=3, positions=pos_b,
                   length=80.0, flat=flat_b, soil_constraint=False)
    return MultiSystemConfig(systems=[a, b], soil=None, compute_soil_field=False)


def check_joint(cfg, mean, peaks):
    from backend.services.multi_system_service import run_multi_simulation
    from backend.services.simulation_service import peak_note

    t = time.perf_counter()
    with_peaks = joint_config(cfg, mean, peaks)
    check(with_peaks.step_hours == 1, f"joint run: common step {with_peaks.step_hours} h")
    res_p = run_multi_simulation(with_peaks)
    res_n = run_multi_simulation(joint_config(cfg, mean, None))
    refs = {kind: run_multi_simulation(joint_config(cfg, scenario(mean, peaks, 2, kind), None))
            for kind in (1, -1)}
    print(f"      four joint runs (3 years, 1-h step): {time.perf_counter() - t:.1f} s",
          flush=True)
    same = all(np.array_equal(res_p.systems[X].outlet_temperature,
                              res_n.systems[X].outlet_temperature, equal_nan=True)
               and np.array_equal(res_p.systems[X].inlet_temperature,
                                  res_n.systems[X].inlet_temperature, equal_nan=True)
               for X in (0, 1))
    check(same and res_p.systems[1].peaks is None and res_n.systems[0].peaks is None,
          "joint run: the neighbour's (and the system's own) outlet series bit-identical with "
          "and without the peaks")
    pk = res_p.systems[0].peaks
    nh, nc = peaks.counts()
    check(pk is not None and len(pk) == 2 * (nh + nc) and float(np.min(pk.time_years)) > 1.0
          and float(np.max(pk.time_years)) <= 3.0 and np.all(pk.shift_h == 0.0),
          f"joint run: {0 if pk is None else len(pk)} events of A in its years 1..3, no shift "
          "on the 1-h step")
    if pk is None:
        return
    for kind, name in ((1, "heating"), (-1, "cooling")):
        sel = pk.kind == kind
        idx = np.rint((pk.time_years[sel] - float(with_peaks.start_year)) * 8760.0).astype(int)
        ref = refs[kind].systems[0].outlet_temperature[idx - 1]
        err = pk.outlet[sel] - ref
        check(np.all(np.isfinite(ref)) and float(np.max(np.abs(err))) <= TOL_JOINT_K,
              f"joint run, {name}: {int(sel.sum())} events against the joint hourly scenario "
              f"run: max |dT| = {np.max(np.abs(err)) * 1e3:.3f} mK (mean "
              f"{np.mean(err) * 1e3:+.3f}; limit {TOL_JOINT_K * 1e3:.0f} mK); outlet at the "
              f"peaks {np.min(ref):.3f} .. {np.max(ref):.3f} °C")
    note = f"A: {peak_note(res_p.systems[0])}"
    check(note in (res_p.metadata.get("notes") or []) and peak_note(res_n.systems[0]) is None,
          f"joint run note: {note}")


# --- 3. exchange helpers ------------------------------------------------------------------
def check_helpers(base, rp, ocfg, mean, peaks):
    from backend.models.peaks import month_name, peak_kind_text
    from backend.services import optimization_service as osv
    from backend.services.simulation_service import peak_events

    T = np.full((1, 10), 280.0)
    T[0, 3], T[0, 5] = 291.0, 271.0
    bounds, events = {0: (272.0, 290.0)}, {0: np.array([279.0, 270.0])}
    plain = osv.new_critical_hours(T, {0: []}, bounds)
    found = osv.new_critical_hours(T, {0: []}, bounds, events=events)
    used = osv.new_critical_hours(T, {0: [3, 11]}, bounds, events=events)
    check(plain == {0: [(3, 291.0, 1.0), (5, 271.0, 1.0)]}
          and found == {0: [(3, 291.0, 1.0), (11, 270.0, 2.0)]} and used == {},
          f"new_critical_hours: without events {plain}; with events {found} (E id 11 = "
          "event 1); constrained ids are not found again")

    full = dataclasses.replace(base, peaks=peaks).build_full_peaks()
    ev = peak_events(full, base.build_full_demand(), MONTH_H)
    describe = osv.event_describer({0: ev, 1: None})
    k = int(np.argmin(rp.peaks.outlet))
    check(len(full) == ev.n and ev.K == len(rp.peaks) and describe(0, 3) is None
          and describe(0, ev.n + k) == ev.describe(k) and osv.event_describer({0: None}) is None,
          f"event_describer: E id {ev.n + k} -> {ev.describe(k)}, a time step -> None")
    notes = osv.exchange_notes({0: [(ev.n + k, 270.0, 1.5), (4, 271.0, 0.5)]}, 2,
                               describe=describe)
    info = ev.describe(k)
    check(len(notes) == 2 and peak_kind_text(info["kind"]) in notes[0]
          and month_name(info["month"]) in notes[0] and peak_kind_text("heating") not in notes[1]
          and osv.exchange_notes({0: [(4, 271.0, 0.5)]}, 2)
          == [notes[1]],
          f"exchange_notes: {notes[0]}")

    out = osv.with_simulated_outlet({"t_out_min": 99.0, "t_out_max": -99.0, "soil_dt": 1.0}, rp)
    check(out == {"t_out_min": rp.min_mean_fluid_temperature,
                  "t_out_max": rp.max_mean_fluid_temperature, "soil_dt": 1.0},
          "with_simulated_outlet takes the peaks into account")
    ocfg_p = dataclasses.replace(ocfg, demand_w=mean, peaks=peaks)
    sim_cfg = osv.final_simulation_config(ocfg_p, 110.0, ocfg.fixed_positions)
    check(sim_cfg.peaks == ocfg_p.peaks
          and len(sim_cfg.build_full_peaks()) == sim_cfg.build_full_demand().size
          == ocfg_p.build_full_demand().size,
          "final_simulation_config copies the peaks (over the same months)")


# --- 4. length search with a binding heating peak ----------------------------------------
def check_length(base, ocfg, mean, peaks, model):
    from backend.services.optimization_service import run_optimization
    from backend.services.simulation_service import run_simulation

    # T_min 0.05 K below the coldest peak at the start length: the length lands close to
    # it, in the middle of [L_min, L_max] (the length search's resistances are those of the
    # middle, the final simulation's those of the final length)
    probe = run_simulation(dataclasses.replace(base, model=model, peaks=peaks))
    t_min = round(probe.peaks.outlet_min - 0.05, 4)
    params = copy.deepcopy(ocfg.parameters)
    params["constraints"].update(T_min=f"{t_min!r} degC", L_min="90.0 m", L_max="150.0 m")
    cfg = dataclasses.replace(
        ocfg, parameters=params, demand_w=mean, peaks=peaks, model=model,
        compute_soil_field=False, round_length=None, soil_profile=None,
        soil_average_depth=None, metadata=dict(ocfg.metadata, soil_constraint=False))
    t = time.perf_counter()
    res = run_optimization(cfg)
    sim = res.metadata.get("simulation")
    search = res.metadata.get("length_search") or {}
    runtime = time.perf_counter() - t
    if sim is None or sim.peaks is None:
        check(False, f"length search ({model}): no final simulation with peaks "
                     f"({res.metadata.get('simulation_status')})")
        return
    coldest = sim.peaks.at_min()
    err = sim.min_mean_fluid_temperature - t_min
    check(bool(res.success) and search.get("active") == "Tmin"
          and abs(err) <= TOL_LIMIT_K and coldest["kind"] == 1
          and sim.peaks.outlet_min < sim.min_outlet_series
          and not res.metadata.get("violations"),
          f"length search ({model}): {res.optimal_length:.3f} m ({search.get('status')}, "
          f"active {search.get('active')}, {search.get('steps')} steps, {runtime:.1f} s); "
          f"simulated minimum {sim.min_mean_fluid_temperature:.4f} °C at a heating peak "
          f"(month {coldest['month']}, year {coldest['year']}) = T_min {t_min:.4f} "
          f"{err * 1e3:+.1f} mK (limit {TOL_LIMIT_K * 1e3:.0f} mK); series minimum "
          f"{sim.min_outlet_series:.4f} °C; optimizer reading "
          f"{(res.metadata.get('optimizer_readings') or {}).get('t_out_min')}")


def main():
    run_checks._setup()
    t = time.perf_counter()
    cfg, ocfg = s1_configs()
    mean, peaks = s5_table(np.asarray(cfg.demand_w, float)[:8760])
    nh, nc = peaks.counts()
    print(f"      S1 field: {len(cfg.positions)} BHEs; S5 table: heating peaks in {nh} months "
          f"(durations {peaks.heat_hours.tolist()}), cooling peaks in {nc} months "
          f"(durations {peaks.cool_hours.tolist()})", flush=True)
    base, rp = check_simulation(cfg, mean, peaks)
    if rp.peaks is not None:
        check_helpers(base, rp, ocfg, mean, peaks)
    check_joint(cfg, mean, peaks)
    for model in ("coupled1d", "uniform"):
        check_length(base, ocfg, mean, peaks, model)
    print(f"\n{time.perf_counter() - t:.0f} s")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
