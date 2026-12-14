# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the stored results of a scenario (no Qt, a few seconds).

    python test/checks/run_record_check.py

Builds synthetic results (10 and 50 years hourly with a soil map, a joint
plant with idle years, an optimization with its final simulation, a joint run
whose plants share one map), stores them as a version would
(``gui.core.run_cache.encode_run``), sends the record through JSON and reads it
back (``decode_run``).  Checks: the key figures bit-identical (min / max outlet,
positions, lengths, metadata), the result classes, the soil map within 1e-6 K
(maps NaN outside their region keep it there),
the first / last samples, a stored "pending" final simulation read as
"cancelled", re-encoding a read run gives the same record, and the size per
plant series.  Peak loads (batch 13): a simulation and a joint plant with peak
events (``SimulationResult.peaks``) keep every event exactly (values and types) and
their key figures (which then include the peaks); a result without peaks stores no
"peaks" key, and a record without it (an old record) reads with ``peaks`` None.
Variable flow (the soil and flow batch): a simulation and a joint plant with a flow
(``SimulationResult.flow_rate``, 0 = pump off, the pump-off hours warmer and colder than
the rest) keep the flow at the kept samples, their key figures (the pump-on extremes)
exactly and the pump-off temperatures unclipped; a result without a flow stores no
"flow" key, and a record without it reads with ``flow_rate`` None.
Exit code 1 on a failed check.
"""

from __future__ import annotations

import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from backend.io import result_record as rr  # noqa: E402
from backend.io.run_store import plain  # noqa: E402
from backend.models.multi import PlantSimulationResult  # noqa: E402
from backend.models.results import (OptimizationResult, PeakResult,  # noqa: E402
                                    SimulationResult, SoilField)
from gui.core import run_cache  # noqa: E402

FAILED = []
SERIES_KB_MAX = 70.0


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


def soil_field(seed, nx=80, ny=60, positions=None, region=None):
    """A synthetic map; ``region`` [m]: NaN outside a disc of that radius (the map's region)."""
    rng = np.random.default_rng(seed)
    x = np.arange(nx) * 2.0 - 30.0
    y = np.arange(ny) * 2.0 - 25.0
    xv, yv = np.meshgrid(x, y)
    base = 11.734
    grid = base - 3.0 * np.exp(-(xv**2 + yv**2) / 400.0) + rng.normal(0, 0.05, xv.shape)
    if region is not None:
        grid[xv**2 + yv**2 > region**2] = np.nan
    if positions is None:
        positions = rng.uniform(-10, 10, (25, 2))
    return SoilField(
        xv=xv,
        yv=yv,
        temp_grid=grid,
        positions=positions,
        t_soil_base=base,
        eval_time_index=-1,
        depth_model={"length": 120.0, "alpha": 1.1e-6, "geo_gradient": 0.03},
    )


def hourly(years, seed, cls=SimulationResult, window=None, sf=None, start=0.0):
    """A noisy seasonal series of ``years`` hourly values (NaN outside ``window``)."""
    rng = np.random.default_rng(seed)
    n = int(years * 8760)
    t = start + np.arange(n) / 8760.0
    outlet = (
        12.0
        + 6.0 * np.sin(2 * np.pi * t)
        - 0.05 * t
        + rng.normal(0, 0.7, n)
        + 3.0 * (rng.random(n) < 0.002)
    )
    inlet = outlet - 3.0 + rng.normal(0, 0.2, n)
    if window is not None:
        mask = np.ones(n, bool)
        mask[window[0] : window[1]] = False
        outlet[mask] = np.nan
        inlet[mask] = np.nan
    pos = rng.uniform(-10, 10, (25, 2))
    meta = {
        "georef": {"crs": "EPSG:32632", "offset": [691234.5678, 5348765.4321]},
        "core": "optigeos_v2 coupled1d",
        "time_step": {"profile_years": int(years), "step_hours": 1},
        "limits": {"t_min": 0.0, "t_max": 40.0, "dt_max": 1.5},
        "final_readings": {"t_out_min": float(np.nanmin(outlet)), "t_out_max": 30.1},
        "violations": [],
        "boundary_dt": 1.326566264418366,
        "notes": ["a note", "another note"],
        "resistances": {"RD1": 0.0812345, "RD2": 0.0712345},
    }
    return cls(
        time_years=t,
        inlet_temperature=inlet,
        outlet_temperature=outlet,
        positions=pos,
        length=120.0,
        years=int(years),
        n_boreholes=25,
        soil_field=sf,
        run_dir="runs/run-xyz",
        runtime_seconds=12.3456,
        metadata=meta,
        step_hours=1.0,
    )


def peak_events(years, seed, start=0.0):
    """Synthetic peak events (batch 13): a heating peak at every month end and a cooling
    peak in the middle of every month over ``years``, the heating peaks 2-4 K below and the
    cooling peaks 2-4 K above a seasonal outlet, a few shifted ends."""
    rng = np.random.default_rng(seed)
    months = np.arange(12 * int(years))
    kind = np.concatenate([np.ones(months.size, np.int64), -np.ones(months.size, np.int64)])
    m = np.concatenate([months, months])
    end_h = (m + 1) * 730 - np.where(kind > 0, 0, 362)
    order = np.argsort(end_h, kind="stable")
    kind, m, end_h = kind[order], m[order], end_h[order]
    t = start + end_h / 8760.0
    outlet = 12.0 + 6.0 * np.sin(2 * np.pi * t) - kind * rng.uniform(2.0, 4.0, m.size)
    load = kind * rng.uniform(40e3, 140e3, m.size)
    return PeakResult(
        time_years=t, kind=kind, month=m % 12 + 1, year=m // 12 + 1,
        hours=rng.integers(1, 12, m.size), load_w=load, outlet=outlet,
        inlet=outlet - load / 35e3, shift_h=rng.choice([0.0, 0.0, 0.0, 2.0, -1.0], m.size))


def same_peaks(a, b, what):
    """The peak events of a stored result: every array exact, with its type."""
    if a is None or b is None:
        check(a is b, f"{what}: peak events presence")
        return
    names = ("time_years", "kind", "month", "year", "hours", "load_w", "outlet", "inlet",
             "shift_h")
    exact = all(np.array_equal(getattr(a, k), getattr(b, k)) for k in names)
    types = all(getattr(a, k).dtype == getattr(b, k).dtype for k in names)
    check(isinstance(b, PeakResult) and exact and types,
          f"{what}: {len(a)} peak events exact (values and types)")
    check(a.at_min() == b.at_min() and a.at_max() == b.at_max(),
          f"{what}: coldest and warmest peak event kept")


def with_flow(sim, seed):
    """A variable flow for ``sim`` (the soil and flow batch): the pump off in about 44 % of
    the hours (and in idle years), a few pump-off hours 8 K warmer or colder than any
    pump-on hour (not checked), the flow between 10 % and 100 % of 12 kg/s elsewhere."""
    rng = np.random.default_rng(seed)
    n = sim.outlet_temperature.size
    off = (rng.random(n) < 0.44) | ~np.isfinite(sim.outlet_temperature)
    flow = np.where(off, 0.0, rng.uniform(1.2, 12.0, n))
    flow[np.isfinite(sim.outlet_temperature) & ~off] = np.maximum(
        flow[np.isfinite(sim.outlet_temperature) & ~off], 1.2)
    on_out = sim.outlet_temperature[~off]
    lo, hi = float(np.min(on_out)), float(np.max(on_out))
    spikes = np.flatnonzero(off & np.isfinite(sim.outlet_temperature))[::997][:6]
    sim.outlet_temperature[spikes[::2]] = hi + 8.0
    sim.outlet_temperature[spikes[1::2]] = lo - 8.0
    sim.inlet_temperature[off] = sim.outlet_temperature[off]
    sim.flow_rate = flow
    sim.metadata["flow"] = {"mode": "variable", "pump_on_share": float(np.mean(~off))}
    return sim


def same_flow(a, b, what):
    """The flow of a stored result: at the kept samples (float32), the pump-on extremes exact,
    the pump-off temperatures kept as they are."""
    if a.flow_rate is None or b.flow_rate is None:
        check(a.flow_rate is None and b.flow_rate is None, f"{what}: flow presence")
        return
    idx = np.searchsorted(np.asarray(a.time_years), b.time_years)
    fa = np.asarray(a.flow_rate)[idx]
    check(b.flow_rate.size == b.outlet_temperature.size
          and np.allclose(fa, b.flow_rate, rtol=1e-6, atol=0.0)
          and np.array_equal(fa > 0, b.flow_rate > 0),
          f"{what}: flow at the kept samples (pump on / off exact)")
    on = a.pump_on
    check(a.min_outlet_series == float(np.nanmin(a.outlet_temperature[on]))
          and a.max_outlet_series == float(np.nanmax(a.outlet_temperature[on]))
          and a.max_outlet_series < float(np.nanmax(a.outlet_temperature)),
          f"{what}: key figures over the pump-on hours (pump-off spikes not counted)")
    off_b = ~(b.flow_rate > 0) & np.isfinite(b.outlet_temperature)
    outside = off_b & ((b.outlet_temperature > b.max_outlet_series)
                       | (b.outlet_temperature < b.min_outlet_series))
    check(outside.sum() >= 2, f"{what}: {int(outside.sum())} pump-off samples beyond the pump-on "
          "extremes kept unclipped")
    check(b.to_summary().get("flow_mode") == "variable"
          and b.to_summary().get("pump_on_share") == a.metadata["flow"]["pump_on_share"],
          f"{what}: summary flow_mode / pump_on_share")


def optimization(sim, status="done"):
    meta = {
        "cancelled": False,
        "n_pilots": 2,
        "georef": {"crs": "EPSG:32632", "offset": [691234.5678, 5348765.4321]},
        "mode": "systemdesign",
        "model": "coupled1d",
        "soil_constraint": True,
        "violations": [
            {"system": None, "index": None, "kind": "T_min", "value": -1.234, "limit": 0.0}
        ],
        "final_readings": {"t_out_min": -1.234, "t_out_max": 25.0, "soil_dt": 1.4},
        "limits": {"t_min": 0.0, "t_max": 40.0, "dt_max": 1.5},
        "time_step": {"profile_years": 10},
        "simulation": sim if status == "done" else None,
        "simulation_status": status,
        "soil_map": True,
        "constraints": {"T_min": 273.15, "T_max": 313.15, "Delta_T_max_border": 1.5},
        "notes": ["Limits exceeded: T_min"],
    }
    return OptimizationResult(
        optimal_length=123.456789,
        optimal_positions=np.random.default_rng(3).uniform(-20, 20, (16, 2)),
        success=False,
        message="limits exceeded",
        n_iterations=21,
        n_boreholes=16,
        length_history=np.linspace(100, 123.456789, 21),
        objective_history=np.linspace(5, 1, 21),
        run_dir="runs/run-opt",
        runtime_seconds=99.5,
        metadata=meta,
    )


def same_sim(a, b, what):
    check(type(a) is type(b), f"{what}: class {type(b).__name__}")
    check(a.min_mean_fluid_temperature == b.min_mean_fluid_temperature, f"{what}: exact min")
    check(a.max_mean_fluid_temperature == b.max_mean_fluid_temperature, f"{what}: exact max")
    check(np.array_equal(np.asarray(a.positions), b.positions), f"{what}: positions exact")
    check(
        (a.length, a.years, a.n_boreholes, a.step_hours, a.runtime_seconds, a.run_dir)
        == (b.length, b.years, b.n_boreholes, b.step_hours, b.runtime_seconds, b.run_dir),
        f"{what}: scalars exact",
    )
    check(b.metadata == plain(a.metadata), f"{what}: metadata = plain(metadata)")
    ta, tb = np.asarray(a.time_years), b.time_years
    check(ta[0] == tb[0] and ta[-1] == tb[-1], f"{what}: first and last time kept")
    fa = np.flatnonzero(np.isfinite(a.outlet_temperature))
    fb = np.flatnonzero(np.isfinite(b.outlet_temperature))
    check(
        ta[fa[0]] == tb[fb[0]] and ta[fa[-1]] == tb[fb[-1]],
        f"{what}: first and last finite outlet kept",
    )
    # the kept samples are real samples: same time, inlet and outlet (float32)
    idx = np.searchsorted(ta, tb)
    check(np.array_equal(ta[idx], tb), f"{what}: kept times are sample times")
    oa = np.asarray(a.outlet_temperature)[idx]
    ok = np.allclose(oa, b.outlet_temperature, atol=2e-6, equal_nan=True)
    check(ok, f"{what}: kept outlet values within 2e-6 K")


def same_field(a, b, what):
    if a is None or b is None:
        check(a is b, f"{what}: soil map presence")
        return
    check(np.array_equal(a.xv, b.xv) and np.array_equal(a.yv, b.yv), f"{what}: map axes exact")
    nan_a, nan_b = np.isnan(np.asarray(a.temp_grid)), np.isnan(b.temp_grid)
    check(np.array_equal(nan_a, nan_b), f"{what}: NaN outside the map's region kept "
          f"({int(nan_a.sum())} of {nan_a.size} points)")
    err = float(np.nanmax(np.abs(np.asarray(a.temp_grid) - b.temp_grid)))
    check(err < 1e-6, f"{what}: map within 1e-6 K (max error {err:.2e})")
    check(np.array_equal(a.positions, b.positions), f"{what}: map positions exact")


def roundtrip(run):
    t0 = time.perf_counter()
    record = run_cache.encode_run(run)
    t_enc = time.perf_counter() - t0
    text = json.dumps(record, indent=2, ensure_ascii=False)
    back = run_cache.decode_run(json.loads(text))
    again = run_cache.encode_run(back)
    check(again == json.loads(text), "re-encoding the read run gives the same record")
    return record, back, len(text), t_enc


def series_kb(record):
    sizes = []
    encs = [record.get("sim")] + [p.get("sim") for p in (record.get("plants") or {}).values()]
    for enc in encs:
        if enc is not None:
            sizes.append(len(json.dumps(enc["series"])) / 1024)
    return sizes


def main():
    # --- single simulations, 10 and 50 years ------------------------------------------
    for years in (10, 50):
        sf = soil_field(years)
        sim = hourly(years, years, sf=sf)
        inputs = {"arrays": {}, "site": {}, "timeline": {}}
        run = run_cache.new_run("simulation", "run-0001", inputs)
        run.update(sim=sim, array_index=1, array_name="BHE system 1")
        record, back, size, t_enc = roundtrip(run)
        what = f"simulation {years} a"
        same_sim(sim, back["sim"], what)
        same_field(sf, back["sim"].soil_field, what)
        kb = series_kb(record)
        check(all(k <= SERIES_KB_MAX for k in kb), f"{what}: series {kb[0]:.1f} KB <= 70 KB")
        n_kept = record["sim"]["series"]["t"]["shape"][0]
        print(
            f"      {what}: {sim.time_years.size} -> {n_kept} samples, record {size / 1024:.1f} KB,"
            f" encoded in {t_enc * 1000:.0f} ms"
        )
        check(back["opt"] is None and back["kind"] == "simulation", f"{what}: kind, no opt")
        check("peaks" not in record["sim"] and back["sim"].peaks is None,
              f"{what}: no peaks stored, none read")

    # --- peak loads (batch 13): a simulation with peak events ----------------------------
    sim = hourly(10, 31)
    sim.peaks = peak_events(10, 31)
    series_min = float(np.min(sim.outlet_temperature))
    check(sim.min_mean_fluid_temperature == min(series_min, sim.peaks.outlet_min)
          and sim.max_mean_fluid_temperature
          == max(float(np.max(sim.outlet_temperature)), sim.peaks.outlet_max),
          "peaks: the key figures are the extremes of the series and the peaks")
    run = run_cache.new_run("simulation", "run-0005", {"arrays": {}, "site": {},
                                                       "timeline": {}})
    run.update(sim=sim, array_index=1, array_name="BHE system 1")
    record, back, size, _t = roundtrip(run)
    check("peaks" in record["sim"], "peaks: stored under the key 'peaks'")
    same_sim(sim, back["sim"], "simulation with peaks")
    same_peaks(sim.peaks, back["sim"].peaks, "simulation with peaks")
    check(back["sim"].min_outlet_series == sim.min_outlet_series
          and back["sim"].max_outlet_series == sim.max_outlet_series,
          "peaks: the series' own min / max kept")
    print(f"      simulation with {len(sim.peaks)} peaks: record {size / 1024:.1f} KB")
    # an old record (written before batch 13): no "peaks" key
    old = json.loads(json.dumps(record))
    del old["sim"]["peaks"]
    back_old = run_cache.decode_run(old)["sim"]
    check(back_old.peaks is None
          and back_old.min_mean_fluid_temperature == back_old.min_outlet_series,
          "an old record without 'peaks' reads with peaks None (key figures: the series)")
    check("flow" not in record["sim"]["series"] and back["sim"].flow_rate is None,
          "a constant flow: no 'flow' stored, flow_rate None read")

    # --- variable flow (the soil and flow batch): a simulation with pump-off hours -------
    sim = with_flow(hourly(10, 41), 41)
    run = run_cache.new_run("simulation", "run-0006", {"arrays": {}, "site": {},
                                                       "timeline": {}})
    run.update(sim=sim, array_index=1, array_name="BHE system 1")
    record, back, size, _t = roundtrip(run)
    check("flow" in record["sim"]["series"], "variable flow: stored under the series' 'flow'")
    same_sim(sim, back["sim"], "simulation with a variable flow")
    same_flow(sim, back["sim"], "simulation with a variable flow")
    print(f"      simulation with a variable flow: record {size / 1024:.1f} KB")
    old = json.loads(json.dumps(record))
    del old["sim"]["series"]["flow"]
    check(run_cache.decode_run(old)["sim"].flow_rate is None,
          "a record without 'flow' (an old record) reads with flow_rate None")

    # --- optimization with its final simulation (done); its map NaN outside its region --
    sf = soil_field(7, region=40.0)
    sim = hourly(10, 7, sf=sf)
    opt = optimization(sim, "done")
    run = run_cache.new_run("optimization", "run-0002", None)
    run.update(opt=opt, sim=sim, array_index=1, array_name="BHE system 1")
    record, back, size, _t = roundtrip(run)
    o2 = back["opt"]
    check(o2.metadata.get("simulation") is back["sim"], "optimization: its simulation attached")
    check(o2.optimal_length == opt.optimal_length, "optimization: length exact")
    check(np.array_equal(o2.optimal_positions, opt.optimal_positions), "optimization: positions")
    check(np.array_equal(o2.length_history, opt.length_history), "optimization: length history")
    meta = {k: v for k, v in opt.metadata.items() if k != "simulation"}
    meta2 = {k: v for k, v in o2.metadata.items() if k != "simulation"}
    check(meta2 == plain(meta), "optimization: metadata = plain(metadata)")
    check(
        (o2.success, o2.message, o2.n_iterations, o2.n_boreholes)
        == (opt.success, opt.message, opt.n_iterations, opt.n_boreholes),
        "optimization: verdict and counts",
    )
    same_sim(sim, back["sim"], "optimization's simulation")
    same_field(sf, back["sim"].soil_field, "optimization's map (NaN outside)")
    print(f"      optimization record {size / 1024:.1f} KB")

    # --- a pending final simulation is read as cancelled ------------------------------
    opt_p = optimization(None, "pending")
    run = run_cache.new_run("optimization", "run-0003", None)
    run.update(opt=opt_p, sim=None, array_index=1, array_name="BHE system 1")
    record = run_cache.encode_run(run)
    check(record["opt"]["metadata"]["simulation_status"] == "pending", "pending: stored as pending")
    back = run_cache.decode_run(json.loads(json.dumps(record)))
    status = back["opt"].metadata.get("simulation_status")
    check(status == "cancelled", f"pending: read as cancelled ({status})")
    check(back["sim"] is None and back["opt"].metadata.get("simulation") is None, "pending: no sim")
    check(back["record"] == record, "pending: the record itself stays as stored")

    # --- joint run: plants share one map, a plant with idle years ---------------------
    all_positions = np.random.default_rng(5).uniform(-30, 30, (33, 2))
    shared = soil_field(11, nx=50, ny=50, positions=all_positions, region=45.0)
    p1 = hourly(10, 21, cls=PlantSimulationResult, sf=shared)
    p2 = hourly(10, 22, cls=PlantSimulationResult, window=(2 * 8760, 10 * 8760), sf=shared)
    p2.peaks = peak_events(8, 22, start=2.0)        # its 8 operating years (batch 13)
    p3 = with_flow(hourly(10, 23, cls=PlantSimulationResult, window=(1 * 8760, 9 * 8760),
                          sf=shared), 23)           # a variable flow (the soil and flow batch)
    opt1 = optimization(None, "done")
    del opt1.metadata["simulation"], opt1.metadata["simulation_status"]
    limits = {"t_min": 0.0, "t_max": 40.0, "dt_max": 1.5}
    violations = opt1.metadata["violations"]
    plants = {
        1: {"sim": p1, "opt": opt1, "name": "BHE system 1", "array_name": "BHE system 1",
            "violations": violations, "limits": limits},
        2: {"sim": p2, "opt": None, "name": "BHE system 2", "array_name": "BHE system 2",
            "violations": violations, "limits": None},
        3: {"sim": p3, "opt": None, "name": "BHE system 3", "array_name": "BHE system 3",
            "violations": [], "limits": None},
    }
    inputs = {
        "arrays": {"1": {"config": {"depth": 120}}, "2": {"config": {"depth": 100}},
                   "3": {"config": {"depth": 80}}},
        "site": {},
        "timeline": {"1": {"start": "0", "end": "10"}, "2": {"start": "2", "end": "10"},
                     "3": {"start": "1", "end": "9"}},
    }
    run = run_cache.new_run("multi_optimization", "run-0004", inputs)
    run.update(plants=plants, sim=p1, opt=opt1, array_index=1, array_name="BHE system 1")
    record, back, size, _t = roundtrip(run)
    check(len(record["soil_fields"]) == 1, "joint: the shared map is stored once")
    check(record["sim"] is None and record["main_plant"] == 1, "joint: flat keys not duplicated")
    b1, b2 = back["plants"][1], back["plants"][2]
    check(b1["sim"].soil_field is b2["sim"].soil_field, "joint: plants share the read map")
    check(back["sim"] is b1["sim"] and back["opt"] is b1["opt"], "joint: flat keys = main plant")
    same_sim(p1, b1["sim"], "joint plant 1")
    same_sim(p2, b2["sim"], "joint plant 2 (idle years)")
    same_peaks(p2.peaks, b2["sim"].peaks, "joint plant 2 (idle years, peaks)")
    same_peaks(None, b1["sim"].peaks, "joint plant 1 (no peaks)")
    same_field(shared, b1["sim"].soil_field, "joint map")
    gap = b2["sim"].outlet_temperature[b2["sim"].time_years < 2.0]
    check(gap.size > 0 and np.all(np.isnan(gap)), "joint plant 2: idle years stay a gap")
    b3 = back["plants"][3]
    same_sim(p3, b3["sim"], "joint plant 3 (idle years, variable flow)")
    same_flow(p3, b3["sim"], "joint plant 3 (idle years, variable flow)")
    check(b1["sim"].flow_rate is None and b2["sim"].flow_rate is None,
          "joint plants 1 and 2 (constant flow): flow_rate None")
    check(b2["opt"] is None and b1["opt"].optimal_length == opt1.optimal_length, "joint: opts")
    check(b1["violations"] == plain(plants[1]["violations"]), "joint: violations")
    curves = run_cache.series_of(record, 2)
    check(np.array_equal(curves["t"], b2["sim"].time_years), "series_of: plant 2's series")
    check(run_cache.plant_years(run, 2) == 8, "plant_years from the run's timeline")
    print(f"      joint record {size / 1024:.1f} KB, series KB {series_kb(record)}")

    # --- inputs key: the ticks do not count ----------------------------------------
    a = {"arrays": {"1": {"options": {"aktiv": True}, "x": 1}}, "site": {}, "timeline": {}}
    b = {"arrays": {"1": {"options": {"aktiv": False}, "x": 1}}, "site": {}, "timeline": {}}
    c = {"arrays": {"1": {"options": {"aktiv": True}, "x": 2}}, "site": {}, "timeline": {}}
    check(run_cache.inputs_key(a) == run_cache.inputs_key(b), "inputs key ignores the ticks")
    check(run_cache.inputs_key(a) != run_cache.inputs_key(c), "inputs key sees an input")
    # batch P3: another set of active systems makes the run's results outdated
    started = run_cache.new_run("simulation", inputs=a)
    sim_only = {"arrays": {"1": {"options": {"aktiv": True, "simulation": False, "optimierung": True},
                                 "x": 1}}, "site": {}, "timeline": {}}
    check(run_cache.same_inputs(started, run_cache.inputs_key(a), a)
          and run_cache.same_inputs(started, run_cache.inputs_key(sim_only), sim_only)
          and not run_cache.same_inputs(started, run_cache.inputs_key(b), b)
          and run_cache.same_inputs(started, run_cache.inputs_key(b)),
          "same_inputs: another active set is outdated, another Simulation / Optimization tick is not")

    # --- unknown format -------------------------------------------------------------
    try:
        run_cache.decode_run({"format": 99})
        check(False, "an unknown format raises ValueError")
    except ValueError:
        check(True, "an unknown format raises ValueError")

    print("\nFAILED: " + ", ".join(FAILED) if FAILED else "\nall checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    raise SystemExit(main())
