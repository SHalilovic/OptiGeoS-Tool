# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the backend input validation and the result guards (batch P1, PE-04,
PE-03b/c, V-26, PL-06b).

    python test/checks/backend_validation_check.py            # every part
    python test/checks/backend_validation_check.py pe04 gw    # some parts

Parts:

* ``pe04``: the PE-04 table (S1_simulation as the app builds it, one year, no map): a NaN /
  inf load value, a borehole length of 0 m and -50 m, a flow of -1 and 0 kg/s, 1.5 years,
  -3 operating years, a ground λ of -2, two boreholes at one position and a NaN position
  each raise one :class:`backend.errors.InputError` from ``run_simulation`` that names the
  field (no run folder, nothing computed); several problems are listed in one error; two
  boreholes 1.5 m apart are a warning, which reaches the result's notes.
* ``gw``: :func:`backend.validation.groundwater_plausibility` at 1e-7 / 3e-5 / 3e-4 / 2e-2
  m/s gives the levels 0 / 1 / 2 / 3 (texts, Darcy velocity, Péclet number; a negative
  stored velocity by its magnitude, NaN refused); a simulation at 3e-5 m/s validates with
  the W1 warning, at 2e-2 m/s it is refused.
* ``nan``: a simulation whose load gets a NaN value after the validation raises
  :class:`backend.errors.ModelNumericsError` (code E-NUM, the cause "load profile") and
  never returns a result "without violations".
* ``limits``: ``limit_violations`` with a NaN reading returns the "invalid" entry (fluid and
  soil), its text, a run with it is not successful and its readings are not feasible.
* ``config``: the new config fields (defaults, type checks with InputError) and the plain
  set-up errors of the configs.
* ``stage``: the 11 stage-check projects, built with ``gui.core.gui_adapter`` exactly as
  ``test/stage_checks/run_checks.py`` builds them, validate with no error and no warning
  (and the simulation of the final design of each optimization with a start layout).

Runs in its own data, log and numba folders; exit code 1 on a failed check.
"""
from __future__ import annotations

import copy
import os
import shutil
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
TMP = tempfile.mkdtemp(prefix="optigeos_validation_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)

PARTS = ("pe04", "gw", "nan", "limits", "config", "stage")
STAGE = os.path.join(ROOT, "test", "stage_checks")
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==", flush=True)


def _project(name):
    return run_checks._load_project(os.path.join(STAGE, f"{name}.optigeos"))  # pylint: disable=protected-access


def _s1_config():
    """S1_simulation for one year without the map (as analysis/repro_pe04.py)."""
    from gui.core import gui_adapter

    project = _project("S1_simulation")
    states = run_checks._plant_states(project, "1")  # pylint: disable=protected-access
    states.setdefault("simparams", {})["compute_soil_field"] = False
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=1, start=0, operate_years=1,
        plant_years=[{"index": 1, "start": 0, "end": 1, "operate": 1}])
    cfg.compute_soil_field = False
    return cfg


def _fluid_key(cfg, word):
    return next(k for k in cfg.parameters["fluid"] if word in k)


def _expect_input_error(cfg, fields, what):
    """``run_simulation(cfg)`` raises one InputError naming every field of ``fields``."""
    from backend.errors import InputError
    from backend.services.simulation_service import run_simulation

    t0 = time.perf_counter()
    try:
        run_simulation(cfg)
    except InputError as exc:
        text = str(exc)
        named = all(f in text for f in fields)
        check(named and exc.code == "E-INP" and "InputError" not in text and "Traceback" not in text,
              f"{what}: InputError naming {fields} ({time.perf_counter() - t0:.2f} s): "
              + " | ".join(text.splitlines()[1:]))
        return exc
    except Exception as exc:  # pylint: disable=broad-exception-caught
        check(False, f"{what}: {type(exc).__name__}: {exc} instead of an InputError")
        return None
    check(False, f"{what}: no error")
    return None


# ---------------------------------------------------------------------------
def part_pe04():
    section("PE-04: invalid inputs of a direct backend run")
    from backend.validation import validate_simulation

    base = _s1_config()
    check(validate_simulation(base) == [], "S1 (one year) validates without a warning")

    def mutated(fn):
        cfg = copy.deepcopy(base)
        fn(cfg)
        return cfg

    def load_value(value):
        def fn(c):
            c.demand_w = c.demand_w.copy()
            c.demand_w[100] = value
        return fn

    def bhe(key, value):
        def fn(c):
            c.parameters["bhe"][key] = value
        return fn

    def fluid(word, value):
        def fn(c):
            c.parameters["fluid"][_fluid_key(c, word)] = value
        return fn

    def soil_lambda(c):
        key = next(k for k in c.parameters["soil"] if "conductivity" in k)
        c.parameters["soil"][key] = "-2 W/m/K"

    def years15(c):
        c.years = 1.5

    def operate(c):
        c.operate_years = -3

    def duplicate(c):
        c.positions = c.positions.copy()
        c.positions[1] = c.positions[0]

    def nan_position(c):
        c.positions = c.positions.copy()
        c.positions[1, 0] = np.nan

    cases = [
        ("NaN load value", load_value(np.nan), ["Load profile", "value 101"]),
        ("inf load value", load_value(np.inf), ["Load profile", "value 101"]),
        ("length 0 m", bhe("length", "0 m"), ["Borehole depth"]),
        ("length -50 m", bhe("length", "-50 m"), ["Borehole depth"]),
        ("flow -1 kg/s", fluid("flow", "-1 kg/s"), ["Volume flow"]),
        ("flow 0 kg/s", fluid("flow", "0 kg/s"), ["Volume flow"]),
        ("years = 1.5", years15, ["Years"]),
        ("operate_years = -3", operate, ["Operating years"]),
        ("soil lambda -2", soil_lambda, ["Ground thermal conductivity"]),
        ("two BHEs at one position", duplicate, ["Borehole positions", "borehole diameter"]),
        ("NaN position", nan_position, ["Borehole positions", "not valid numbers"]),
    ]
    for what, fn, fields in cases:
        _expect_input_error(mutated(fn), fields, what)
    # every problem in one error
    both = mutated(lambda c: (fluid("flow", "-1 kg/s")(c), bhe("length", "0 m")(c),
                              load_value(np.nan)(c)))
    exc = _expect_input_error(both, ["Volume flow", "Borehole depth", "Load profile"],
                              "three problems at once")
    if exc is not None:
        check(len(str(exc).splitlines()) == 4, "one line per problem after the lead line")

    # two boreholes 1.5 m apart: a warning, and the result's notes carry it
    def close(c):
        c.positions = c.positions.copy()
        c.positions[1] = c.positions[0] + np.array([1.5, 0.0])

    cfg = mutated(close)
    warnings = validate_simulation(cfg)
    check(len(warnings) == 1 and "closer than 2 m" in warnings[0],
          f"two boreholes 1.5 m apart: a warning ({warnings})")
    from backend.services.simulation_service import run_simulation

    t0 = time.perf_counter()
    res = run_simulation(cfg)
    notes = [str(n) for n in res.metadata.get("notes") or []]
    check(any("closer than 2 m" in n for n in notes),
          f"the warning is a run note of the result ({time.perf_counter() - t0:.1f} s)")


# ---------------------------------------------------------------------------
def part_gw():
    section("groundwater velocity classes (PE-03b/c)")
    from backend.validation import V_BLOCK, V_STRONG, V_WARN, groundwater_plausibility

    check((V_WARN, V_STRONG, V_BLOCK) == (1e-5, 1e-4, 1e-2), "V_WARN / V_STRONG / V_BLOCK")
    kw = dict(cv_ground=2.2e6, alpha=1e-6, rb=0.076)
    expect = {1e-7: 0, 3e-5: 1, 3e-4: 2, 2e-2: 3}
    for v, level in expect.items():
        g = groundwater_plausibility(v, **kw)
        text_ok = (g.text is None) if level == 0 else bool(g.text)
        check(g.level == level and text_ok,
              f"v = {v:g} m/s: level {g.level} (expected {level}), Pe_rb {g.pe_rb:.3g}, "
              f"Darcy {g.darcy_m_per_day:.3g} m/day")
    g1 = groundwater_plausibility(3e-5, **kw)
    check("Peclet number at the borehole about 1.14" in g1.text and "FEFLOW" in g1.text,
          "W1 names the Péclet number and a numerical model")
    g2 = groundwater_plausibility(3e-4, **kw)
    check("Darcy velocity of about 14 m/day" in g2.text and "k_f" in g2.text,
          "W2 adds the Darcy velocity and the unit hint")
    g3 = groundwater_plausibility(2e-2, **kw)
    check("0.01 m/s" in g3.text and "m/day Darcy velocity" in g3.text, "level 3 names the limit")
    check(groundwater_plausibility(3e-5).pe_rb is None
          and "Peclet" not in groundwater_plausibility(3e-5).text,
          "without α / r_b: no Péclet number in the text")
    check(groundwater_plausibility(3e-4).darcy_m_per_day is None
          and "Please check the unit" in groundwater_plausibility(3e-4).text,
          "without cᵥ: no Darcy velocity, the unit hint stays")
    check(groundwater_plausibility(-3e-5, **kw).level == 1, "a negative stored velocity: its magnitude")
    check(groundwater_plausibility(float("nan")).level == 3, "NaN: refused")
    check(abs(groundwater_plausibility(1e-5 * 1.0000001).level - 1) == 0
          and groundwater_plausibility(1e-5).level == 0, "the bound 1e-5 itself is normal")

    from backend.errors import InputError
    from backend.validation import validate_simulation

    base = _s1_config()
    adv = base.parameters["soil"].get("advection")
    if not check(adv is not None, "S1 has groundwater (advection)"):
        return
    cfg = copy.deepcopy(base)
    cfg.parameters["soil"]["advection"]["velocity"] = "3e-05 m/s"
    warnings = validate_simulation(cfg)
    check(len(warnings) == 1 and "groundwater velocity is high" in warnings[0],
          "a simulation at 3e-5 m/s: the W1 warning")
    cfg.parameters["soil"]["advection"]["velocity"] = "-3e-04 m/s"
    warnings = validate_simulation(cfg)
    check(len(warnings) == 1 and "m/day" in warnings[0], "-3e-4 m/s (an old stored sign): W2")
    cfg.parameters["soil"]["advection"]["velocity"] = "0.02 m/s"
    try:
        validate_simulation(cfg)
        check(False, "a simulation at 2e-2 m/s is refused")
    except InputError as exc:
        check("Groundwater velocity" in str(exc) and "0.01 m/s" in str(exc),
              "a simulation at 2e-2 m/s is refused: " + str(exc).splitlines()[-1])


# ---------------------------------------------------------------------------
def part_nan():
    section("a NaN load inside the run: an error, never 'no violations'")
    from backend.errors import ModelNumericsError, explain
    from backend.services.simulation_service import run_simulation

    cfg = _s1_config()
    cfg.check_limits = True
    full = cfg.build_full_demand().copy()
    full[100] = np.nan
    # after the validation (it checks demand_w): the run's own series gets the NaN
    cfg.build_full_demand = lambda: full.copy()
    t0 = time.perf_counter()
    result = None
    try:
        result = run_simulation(cfg)
    except ModelNumericsError as exc:
        report = explain(exc)
        check(exc.code == "E-NUM" and report.code == "E-NUM",
              f"ModelNumericsError, code E-NUM ({time.perf_counter() - t0:.1f} s)")
        check("load profile" in str(exc).lower(), "the cause: the load profile: " + str(exc))
        check("not finite" in exc.details, "the details name the series: " + exc.details)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        check(False, f"{type(exc).__name__}: {exc} instead of ModelNumericsError")
    check(result is None, "no result (never 'no violations')")


# ---------------------------------------------------------------------------
def part_limits():
    section("limit_violations with a NaN reading")
    from backend.services.optimization_service import (flag_violations, limit_violations,
                                                        readings_feasible, violation_templates,
                                                        violations_text)

    con = {"T_min": 273.15 + 0.0, "T_max": 273.15 + 38.0, "Delta_T_max_border": 3.0}
    nan = float("nan")
    v = limit_violations({"t_out_min": nan, "t_out_max": 12.0, "soil_dt": 1.0}, con)
    check(len(v) == 1 and v[0]["kind"] == "invalid" and v[0]["key"] == "t_out_min"
          and np.isnan(v[0]["value"]), f"t_out_min NaN: the 'invalid' entry ({v})")
    v2 = limit_violations({"t_out_min": nan, "t_out_max": nan}, con, soil=False,
                          system="Anlage 1", index=1)
    text = violations_text(v2)
    check(len(v2) == 2 and text.count("not valid (NaN)") == 1 and text.startswith("Anlage 1: "),
          f"both fluid readings NaN: one line with the name ({text})")
    v3 = limit_violations({"t_out_min": 5.0, "t_out_max": 12.0, "soil_dt": nan}, con)
    check(len(v3) == 1 and v3[0]["key"] == "soil_dt"
          and "soil limit cannot be checked" in violations_text(v3),
          "soil reading NaN: its own text")
    check("invalid" in violation_templates(), "violation_templates has 'invalid'")
    check(violations_text(v, templates={"T_min": "x {v} {l}"}).startswith("Fluid temperature"),
          "a template set without 'invalid' (the report) falls back")
    success, message = flag_violations(True, "converged", v)
    check(success is False and "not valid" in message, "a run with it is not successful")
    check(not readings_feasible({"t_out_min": nan, "t_out_max": 12.0}, con, soil=False),
          "NaN readings are not feasible")
    check(limit_violations({"t_out_min": 5.0, "t_out_max": 12.0, "soil_dt": 1.0}, con) == [],
          "finite readings inside the limits: no violation")


# ---------------------------------------------------------------------------
def part_config():
    section("config fields and plain set-up errors")
    from backend.errors import InputError
    from backend.models.config import OptimizationConfig, SimulationConfig
    from backend.models.multi import MultiSystemConfig, SystemSpec

    base = _s1_config()
    check(base.fluid_reference == "outlet" and base.free_cooling is None,
          "SimulationConfig defaults: outlet, None")

    def sim(**kw):
        kw.setdefault("years", 1)
        return SimulationConfig(parameters=base.parameters, positions=base.positions,
                                demand_w=base.demand_w, **kw)

    def raises(fn, what, word=None):
        try:
            fn()
        except InputError as exc:
            return check(word is None or word in str(exc), f"{what}: InputError: {exc}")
        except Exception as exc:  # pylint: disable=broad-exception-caught
            return check(False, f"{what}: {type(exc).__name__}: {exc}")
        return check(False, f"{what}: no error")

    raises(lambda: sim(fluid_reference="BHE"), "fluid_reference 'BHE'", "outlet, inlet, mean")
    raises(lambda: sim(free_cooling={"limit_c": 18.0, "mode": "x"}), "free_cooling mode 'x'")
    raises(lambda: SimulationConfig(parameters=base.parameters, positions=base.positions,
                                    demand_w=base.demand_w, years=1.5), "years 1.5", "1.5")
    raises(lambda: SimulationConfig(parameters=base.parameters, positions=base.positions,
                                    demand_w=base.demand_w, years=1, bhe_type="CXA"),
           "bhe_type CXA", "CXA")
    cfg = sim(fluid_reference="inlet",
              free_cooling={"limit_c": 18.0, "mode": "mixed", "share_entered": None,
                            "cooling_w": np.zeros(8760)})
    check(cfg.fluid_reference == "inlet", "inlet kept")
    check(isinstance(sim(years=np.int64(1)), SimulationConfig), "years as a numpy int")
    params = copy.deepcopy(base.parameters)
    params["constraints"] = {"T_min": "0 degC", "T_max": "38 degC", "d_min": "6 m",
                             "Delta_T_max_border": "3 K", "L_min": "50 m", "L_max": "150 m"}
    opt = OptimizationConfig(parameters=params, polygon=None, demand_w=base.demand_w,
                             n_boreholes=4, years=1)
    check(opt.fluid_reference == "outlet", "OptimizationConfig defaults")
    no_limits = {k: v for k, v in base.parameters.items() if k != "constraints"}
    raises(lambda: OptimizationConfig(parameters=no_limits, polygon=None,
                                      demand_w=base.demand_w, n_boreholes=4, years=1),
           "an optimization without limits", "limits")
    raises(lambda: OptimizationConfig(parameters=params, polygon=None, demand_w=base.demand_w,
                                      n_boreholes=0, years=1), "n_boreholes 0")
    spec = SystemSpec(index=1, name="Anlage 1", role="sim", parameters=base.parameters,
                      demand_w=base.demand_w, operate_years=1, positions=base.positions,
                      length=100.0)
    check(spec.fluid_reference == "outlet" and spec.free_cooling is None,
          "SystemSpec defaults")
    raises(lambda: SystemSpec(index=1, name="Anlage 1", role="sim", parameters=base.parameters,
                              demand_w=base.demand_w, operate_years=1, positions=base.positions,
                              fluid_reference="x"), "SystemSpec fluid_reference 'x'", "Anlage 1")
    raises(lambda: SystemSpec(index=1, name="Anlage 2", role="sim", parameters=base.parameters,
                              demand_w=base.demand_w, operate_years=1, positions=None),
           "a simulated system without positions", "Anlage 2: ")
    raises(lambda: MultiSystemConfig(systems=[], soil=None), "a joint run without systems")
    raises(lambda: MultiSystemConfig(systems=[spec, spec], soil=None), "two systems, one number")


# ---------------------------------------------------------------------------
def _stage_configs(name):
    """``[(kind, cfg)]`` of a stage project, built as run_checks.run_case builds it."""
    from gui.core import gui_adapter

    project = _project(name)
    plants = run_checks._run_plants(project)  # pylint: disable=protected-access
    if len(plants) > 1:
        cfg, _notes = gui_adapter.build_multi_system_config(plants)
        return [("multi", cfg)]
    key = str(plants[0]["index"]) if plants else "1"
    states = run_checks._plant_states(project, key)  # pylint: disable=protected-access
    if (states.get("options") or {}).get("optimierung"):
        _start, _years, operate, _plants = run_checks._timeline(project, key)  # pylint: disable=protected-access
        cfg, _notes = gui_adapter.build_optimization_config_for_array(int(key), states,
                                                                       years=operate)
        return [("optimization", cfg)]
    start, years, operate, plants_t = run_checks._timeline(project, key)  # pylint: disable=protected-access
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        int(key), states, years=years, start=start, operate_years=operate, plant_years=plants_t)
    return [("simulation", cfg)]


def part_stage():
    section("the 11 stage-check projects validate without an error and a warning")
    import glob

    from backend.services.optimization_service import final_simulation_config
    from backend.validation import validate_multi, validate_optimization, validate_simulation

    names = sorted(os.path.splitext(os.path.basename(p))[0]
                   for p in glob.glob(os.path.join(STAGE, "*.optigeos")))
    check(len(names) == 11, f"11 stage projects ({len(names)})")
    for name in names:
        t0 = time.perf_counter()
        try:
            for kind, cfg in _stage_configs(name):
                fn = {"simulation": validate_simulation, "optimization": validate_optimization,
                      "multi": validate_multi}[kind]
                warnings = fn(cfg)
                check(warnings == [], f"{name} ({kind}): no error, no warning "
                      f"({time.perf_counter() - t0:.2f} s){'' if not warnings else ': ' + str(warnings)}")
                if kind == "optimization":
                    pos = cfg.fixed_positions if cfg.fixed_positions is not None else cfg.start_positions
                    if pos is not None:
                        import backend.adapters.params_builder as pb

                        flat = pb.flatten_parameters(cfg.parameters)
                        length = float(np.clip(cfg.initial_length, flat["L_min"], flat["L_max"]))
                        sim_warn = validate_simulation(final_simulation_config(cfg, length, pos))
                        check(sim_warn == [], f"{name}: its final simulation validates too"
                              + ("" if not sim_warn else ": " + str(sim_warn)))
        except Exception as exc:  # pylint: disable=broad-exception-caught
            check(False, f"{name}: {type(exc).__name__}: {exc}")


def main():
    parts = sys.argv[1:] or list(PARTS)
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}; choose from {', '.join(PARTS)}")
        sys.stdout.flush()
        os._exit(2)
    run_checks._setup()  # pylint: disable=protected-access
    t_all = time.perf_counter()
    for name in PARTS:
        if name not in parts:
            continue
        t0 = time.perf_counter()
        try:
            globals()[f"part_{name}"]()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a crash fails the part
            import traceback

            traceback.print_exc()
            check(False, f"part {name} crashed: {type(exc).__name__}: {exc}")
        print(f"      part {name}: {time.perf_counter() - t0:.1f} s", flush=True)
    print(f"\n{time.perf_counter() - t_all:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
