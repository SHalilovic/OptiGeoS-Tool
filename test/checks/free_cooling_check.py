# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the free-cooling check (batch P1, V-23; about 1 min).

    python test/checks/free_cooling_check.py            # every part
    python test/checks/free_cooling_check.py s1 s5      # some parts

With a building load in passive or mixed cooling and a max. temperature for free cooling
(``cfg.free_cooling = {"limit_c", "mode", "share_entered", "cooling_w"}``), the BHE OUTLET
is compared with the limit on the steps the building cools (pump on):
``metadata["free_cooling"] = {"limit_c", "share_covered" (a fraction 0 ... 1), "hours_above" [h],
"max_outlet_in_cooling" [°C], "mode", "share_entered"}``.  A one-pass estimate: the ground
load is not changed.  The stage projects have no building load, so the injection steps of
their ground load stand in for the building's cooling (as the prototype
``proto_freecool.py`` of the analysis).  Parts:

* ``s1``: S1_simulation, passive, 16 °C: share 15.97 % (prototype), 20942 h above, the
  note; 14 / 18 / 20 °C: 2.6 / 55.2 / 97.7 %; mixed with 30 % entered: the note, with 10 %:
  none; without the input no metadata; the temperatures and the ground load identical with
  and without the check;
* ``s5``: S5_monthly_peaks at 16 °C: the monthly series alone 25.4 % (prototype); with the
  cooling peaks counted at the peak outlet a little less;
* ``length``: a cooling series that does not fit the load: no check, a note;
* ``joint``: S3_multi_simulation with the check on system 2: its result carries the entry
  (its own years), system 1 none, the note names the system;
* ``opt``: S2_length with the check (an attribute of OptimizationConfig, as the app sets
  it): the optimization reports it after the final simulation; the length stays.

Exit code 1 on a failed check.
"""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
TMP = tempfile.mkdtemp(prefix="optigeos_free_cooling_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)

PARTS = ("s1", "s5", "length", "joint", "opt")
STAGE = os.path.join(ROOT, "test", "stage_checks")
FAILED = []
_CACHE = {}


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==", flush=True)


def _project(name):
    return run_checks._load_project(os.path.join(STAGE, name + ".optigeos"))


def _settings(demand_w, limit=16.0, mode="passive", entered=None):
    """The free-cooling input with the injection steps of ``demand_w`` as building cooling."""
    cooling = np.clip(-np.asarray(demand_w, float), 0.0, None)
    return {"limit_c": float(limit), "mode": mode, "share_entered": entered, "cooling_w": cooling}


def _sim_config(name):
    from gui.core import gui_adapter

    project = _project(name)
    states = run_checks._plant_states(project, "1")
    start, years, operate, plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    cfg.compute_soil_field = False
    return cfg


def _simulate(name, with_check=True, **kw):
    from backend.services.simulation_service import run_simulation

    key = (name, with_check, tuple(sorted(kw.items())))
    if key not in _CACHE:
        cfg = _sim_config(name)
        if with_check:
            cfg.free_cooling = _settings(cfg.demand_w, **kw)
        t = time.perf_counter()
        res = run_simulation(cfg)
        print(f"      ({name}, check {with_check} {kw}: {time.perf_counter() - t:.1f} s)",
              flush=True)
        _CACHE[key] = (cfg, res)
    return _CACHE[key]


def _prototype_share(outlet, cooling, limit):
    """The prototype's share [%]: cooling energy of the steps with outlet <= limit."""
    c = np.asarray(cooling, float)
    return 100.0 * float(c[np.asarray(outlet) <= limit].sum() / c.sum())


def _pct(entry):
    """The share of an entry in % (``share_covered`` is stored as a fraction 0 ... 1)."""
    value = (entry or {}).get("share_covered")
    return float("nan") if value is None else 100.0 * float(value)


def _notes(meta):
    return [str(n) for n in (meta.get("notes") or [])]


# --------------------------------------------------------------------------- s1
def part_s1():
    section("S1_simulation, injection steps as building cooling")
    from backend.services.simulation_service import (cooling_on_axis, free_cooling_entry,
                                                     free_cooling_notes)

    cfg, res = _simulate("S1_simulation")
    fc = res.metadata.get("free_cooling") or {}
    q = cfg.build_full_demand()
    cooling = np.clip(-q, 0.0, None)
    out = np.asarray(res.outlet_temperature, float)
    check(np.array_equal(cooling_on_axis(cfg, cfg.free_cooling["cooling_w"]), cooling),
          f"the cooling series on the run's steps: the injection steps of the load tiled over "
          f"{cfg.years} years ({cooling.size} steps)")
    share = _pct(fc)
    check(abs(share - 15.97) <= 0.1 and abs(share - _prototype_share(out, cooling, 16.0)) < 1e-9
          and 0.0 <= fc["share_covered"] <= 1.0,
          f"16 °C: share {share:.2f} % (prototype 15.97 % +- 0.1; stored as the fraction "
          f"{fc.get('share_covered', np.nan):.4f})")
    hours = float(np.sum((cooling > 0) & (out > 16.0)))
    check(fc.get("hours_above") == hours == 20942.0,
          f"hours above 16 °C while cooling: {fc.get('hours_above')} h (prototype 20942 h)")
    check(abs(fc.get("max_outlet_in_cooling", np.nan) - float(out[cooling > 0].max())) < 1e-12
          and fc.get("mode") == "passive" and fc.get("share_entered") is None
          and fc.get("limit_c") == 16.0,
          f"max outlet while cooling {fc.get('max_outlet_in_cooling', np.nan):.3f} °C, mode "
          "passive, limit 16 °C")
    want = ("Free cooling: the fluid from the boreholes is warmer than 16 °C in 20942 h. Passive "
            "cooling covers about 16 % of the cooling energy (estimate without the extra heat "
            "of a chiller).")
    check(want in _notes(res.metadata), f"note: '{want}'")
    for limit, proto in ((14.0, 2.6), (18.0, 55.2), (20.0, 97.7)):
        e = free_cooling_entry(res, dict(cfg.free_cooling, limit_c=limit), cooling, q)
        check(abs(_pct(e) - proto) <= 0.1
              and abs(_pct(e) - _prototype_share(out, cooling, limit)) < 1e-9,
              f"{limit:g} °C: share {_pct(e):.2f} % (prototype {proto} %)")
    mixed = free_cooling_entry(res, dict(cfg.free_cooling, mode="mixed", share_entered=30.0),
                               cooling, q)
    texts = free_cooling_notes(mixed)
    check(texts == ["Free cooling covers about 16 % of the cooling energy, less than the 30 % "
                    "entered."], f"mixed, 30 % entered: {texts}")
    check(free_cooling_notes(dict(mixed, share_entered=10.0)) == []
          and free_cooling_notes(dict(mixed, share_entered=None)) == [],
          "mixed, 10 % or no share entered: no note")
    check(free_cooling_notes(free_cooling_entry(res, dict(cfg.free_cooling, limit_c=25.0),
                                                cooling, q)) == [],
          "passive, 25 °C (never above): no note")

    cfg0, res0 = _simulate("S1_simulation", with_check=False)
    check(cfg0.free_cooling is None and "free_cooling" not in res0.metadata,
          "without the input: no metadata['free_cooling']")
    check(np.array_equal(res0.outlet_temperature, res.outlet_temperature)
          and np.array_equal(res0.inlet_temperature, res.inlet_temperature)
          and np.array_equal(cfg0.build_full_demand(), q)
          and res0.metadata.get("final_readings") == res.metadata.get("final_readings")
          and res0.metadata.get("violations") == res.metadata.get("violations"),
          "the ground load, the temperatures and the readings are identical with and without "
          "the check")
    check(_notes(res.metadata)[:-1] == _notes(res0.metadata)
          and sorted(set(res.metadata) - set(res0.metadata)) == ["free_cooling"],
          "the check adds only metadata['free_cooling'] and its note")


# --------------------------------------------------------------------------- s5
def part_s5():
    section("S5_monthly_peaks at 16 °C")
    from backend.services.simulation_service import free_cooling_entry

    cfg, res = _simulate("S5_monthly_peaks")
    fc = res.metadata.get("free_cooling") or {}
    q = cfg.build_full_demand()
    cooling = np.clip(-q, 0.0, None)
    plain = copy.copy(res)
    plain.peaks = None
    alone = free_cooling_entry(plain, cfg.free_cooling, cooling, q)
    out = np.asarray(res.outlet_temperature, float)
    check(abs(_pct(alone) - 25.4) <= 0.1
          and abs(_pct(alone) - _prototype_share(out, cooling, 16.0)) < 1e-9,
          f"the monthly series alone: {_pct(alone):.2f} % (prototype 25.4 %)")
    n_cool = int(np.sum(np.asarray(res.peaks.kind) < 0))
    check(fc.get("share_covered") is not None
          and _pct(alone) - 1.5 <= _pct(fc) <= _pct(alone),
          f"with the {n_cool} cooling peaks at the peak outlet: {_pct(fc):.2f} % "
          "(a little less: the peak hours are warmer)")
    # the month (step) of every peak: its window ends inside the month, at most at its end
    month = np.floor(np.asarray(res.peaks.time_years) * 12.0 - 1e-9).astype(int)
    in_cooling = (np.asarray(res.peaks.kind) < 0) & np.isin(month, np.flatnonzero(cooling > 0))
    warmest = max(float(np.max(res.peaks.outlet[in_cooling])), float(out[cooling > 0].max()))
    check(fc.get("hours_above", 0.0) >= alone["hours_above"]
          and abs(fc.get("max_outlet_in_cooling", np.nan) - warmest) < 1e-9,
          f"hours above {fc.get('hours_above')} h (series alone {alone['hours_above']} h); max "
          f"outlet {fc.get('max_outlet_in_cooling', np.nan):.3f} °C = the warmest of the "
          f"{int(in_cooling.sum())} cooling peaks in a cooling month")
    # the peak hours count with the peak outlet, the rest of the month with the month's
    k = np.flatnonzero(in_cooling)
    moved = float(np.sum(np.asarray(res.peaks.hours)[k]
                         * ((res.peaks.outlet[k] > 16.0).astype(float)
                            - (out[month[k]] > 16.0).astype(float))))
    check(abs(fc.get("hours_above", np.nan) - alone["hours_above"] - moved) < 1e-9,
          f"the peak hours move between below and above the limit: {moved:+.0f} h")


# --------------------------------------------------------------------------- length
def part_length():
    section("a cooling series that does not fit the load")
    from backend.services.simulation_service import run_simulation

    cfg = _sim_config("S5_monthly_peaks")
    settings = _settings(cfg.demand_w)
    settings["cooling_w"] = settings["cooling_w"][:11]
    cfg.free_cooling = settings
    res = run_simulation(cfg)
    want = "Free cooling not checked: the building's cooling series has 11 values, the load 12."
    check("free_cooling" not in res.metadata and want in _notes(res.metadata),
          f"no metadata, note '{want}'")


# --------------------------------------------------------------------------- joint
def part_joint():
    section("S3_multi_simulation with the check on system 2")
    from backend.models import timestep
    from backend.services.multi_system_service import run_multi
    from gui.core import gui_adapter

    plants = run_checks._run_plants(_project("S3_multi_simulation"))
    cfg, _setup_notes = gui_adapter.build_multi_system_config(plants)
    cfg.compute_soil_field = False
    spec = cfg.systems[1]
    spec.free_cooling = _settings(spec.demand_w, limit=14.0)
    t = time.perf_counter()
    res = run_multi(cfg)
    print(f"      ({time.perf_counter() - t:.1f} s)")
    p1, p2 = res.systems
    fc = p2.metadata.get("free_cooling") or {}
    check("free_cooling" not in p1.metadata and fc.get("share_covered") is not None,
          f"system 2: share {_pct(fc):.2f} %, "
          f"{fc.get('hours_above')} h above 14 °C; system 1: no entry")
    a, e = p2.metadata["window"]
    hours, covered = spec.profile_resolution()
    if covered == 1 and hours == int(p2.step_hours):
        cooling = np.tile(np.clip(-spec.demand_w, 0, None), int(spec.operate_years))
        out = np.asarray(p2.outlet_temperature, float)[a:e]
        proto = _prototype_share(out, cooling, 14.0)
        check(abs(_pct(fc) - proto) < 1e-9,
              f"= the share over its own years ({proto:.2f} %)")
    else:
        print(f"      (profile {hours} h on a {p2.step_hours} h step: no independent share)")
    if fc.get("hours_above"):
        check(any(str(n).startswith(f"{spec.name}: Free cooling:")
                  for n in res.metadata.get("notes") or []),
              "the note names the system")


# --------------------------------------------------------------------------- opt
def part_opt():
    section("S2_length with the check: reported after the final simulation")
    from backend.services.optimization_service import run_optimization
    from gui.core import gui_adapter

    with open(os.path.join(STAGE, "expected.json"), encoding="utf-8") as fh:
        expected = json.load(fh)["S2_length"]["length_m"]
    project = _project("S2_length")
    states = run_checks._plant_states(project, "1")
    _s, _y, operate, _p = run_checks._timeline(project, "1")
    cfg, _setup_notes = gui_adapter.build_optimization_config_for_array(1, states, years=operate)
    check(getattr(cfg, "free_cooling", "missing") is None,
          "the app sets OptimizationConfig.free_cooling (None for a ground load)")
    cfg.free_cooling = _settings(cfg.demand_w, limit=15.0)
    t = time.perf_counter()
    res = run_optimization(cfg)
    print(f"      (L = {res.optimal_length:.2f} m, {time.perf_counter() - t:.1f} s)")
    meta = res.metadata
    sim = meta.get("simulation")
    fc = meta.get("free_cooling") or {}
    check(res.optimal_length == expected,
          f"the length stays {res.optimal_length:g} m = expected.json ({expected:g} m)")
    check(sim is not None and (sim.metadata or {}).get("free_cooling") == fc
          and fc.get("share_covered") is not None,
          f"metadata['free_cooling'] from the final simulation: {_pct(fc):.2f} % "
          f"at 15 °C, {fc.get('hours_above')} h above")
    if fc.get("hours_above"):
        check(any(n.startswith("Free cooling: the fluid from the boreholes is warmer than 15 °C")
                  for n in _notes(meta)), "the note joins the optimization's notes")
    check(res.success == (not meta.get("violations")),
          "the check is no limit: success as before")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    unknown = [a for a in args if a not in PARTS]
    if unknown:
        print(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
        sys.stdout.flush()
        os._exit(2)
    t0 = time.perf_counter()
    run_checks._setup()
    parts = args or list(PARTS)
    for name in PARTS:
        if name in parts:
            try:
                globals()[f"part_{name}"]()
            except Exception:   # noqa: BLE001 - a crashing part is a failed part
                import traceback

                traceback.print_exc()
                check(False, f"part {name} raised")
    print(f"\n{'FAILED: ' + str(len(FAILED)) if FAILED else 'all passed'} "
          f"({time.perf_counter() - t0:.0f} s)", flush=True)
    for f in FAILED:
        print("  - " + f)
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
