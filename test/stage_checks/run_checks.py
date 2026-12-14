# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless checks of the stage-check projects (run from the repository root).

    python test/stage_checks/run_checks.py                 # all cases
    python test/stage_checks/run_checks.py S2_length       # one case (name, or prefix)
    python test/stage_checks/run_checks.py --model uniform # another field model
    python test/stage_checks/run_checks.py --update        # store the numbers as reference

Each project is read like the app reads it (the shared subsurface goes to every
plant, the run length comes from the plant's timeline in the project window),
the configuration is built by the same code as in the project window
(``gui.core.gui_adapter``) and the calculation runs on the same backend.  The
key numbers are compared with ``expected.json`` (written with ``--update``):
temperatures within 0.05 K, everything else within 1 %.  The exit code is 1
when a number differs or has no reference, or when a project fails (it prints
its traceback, the others still run); with ``--update`` only when a project
fails (a failed project is not stored).  It is 2 when a name matches no project.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
# notes contain λ, ΔT, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# an own data folder: the checks never read or change the user's material library and
# settings (blank λ / cᵥ of a layer come from the materials supplied with the program).
# A fixed folder, not a temporary one: the script ends with os._exit (no clean-up).
os.environ.setdefault(
    "OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_stage_checks"))

import numpy as np  # noqa: E402

EXPECTED = os.path.join(HERE, "expected.json")
REL_TOL = 0.01     # relative tolerance of the comparison ...
ABS_TOL_K = 0.05   # ... absolute for temperatures [K]
DEFAULT_MODEL = "coupled1d"  # references without "@model" are for this model


def _setup():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from database import initialize
    from gui.core import settings

    initialize()
    settings.load()
    from backend.models.config import CORE_DEFAULT_MAXITER
    from optigeos_v2 import nlp

    core = nlp.DEFAULT_OPTIONS["scipy"]["maxiter"]
    if core != CORE_DEFAULT_MAXITER:   # the GUI shows CORE_DEFAULT_MAXITER as the default
        print(f"WARNING: CORE_DEFAULT_MAXITER = {CORE_DEFAULT_MAXITER}, but the core's default is {core}")
    return app


def _load_project(path):
    """The project as the app reads it, without putting it on the recent-projects list."""
    from gui.core import project as project_mod

    add_recent, project_mod.add_recent = project_mod.add_recent, lambda _path: None
    try:
        return project_mod.load_project(path)
    finally:
        project_mod.add_recent = add_recent


def _plant_states(project, key):
    from gui.core import project as project_mod

    states = dict(project["arrays"][key])
    shared = project_mod.shared_subsurface(project)
    if shared:
        states["subsurface"] = project_mod.plant_subsurface(shared, states.get("subsurface"))
    return states


def _timeline(project, key="1"):
    """``(start, years, operate, plant_years)`` as the project window computes them.

    Same rules as ``ProjectWindow._array_years`` / ``_timeline_period``: the
    active plants' timeline boxes; a plant's run reaches the latest end year.
    """
    from gui.core import project as project_mod

    defaults_active = {"1": True, "2": False, "3": False}
    plants = []
    for k, (start_text, end_text) in project_mod.timeline(project).items():
        options = (project["arrays"].get(k) or {}).get("options") or {}
        if not options.get("aktiv", defaults_active[k]):
            continue
        try:
            start, end = int(start_text or 0), int(end_text or 0)
            operate = max(1, end - start)
        except ValueError:
            start, operate = 0, 50
        plants.append({"index": int(k), "start": start, "end": start + operate, "operate": operate})
    mine = next(p for p in plants if p["index"] == int(key))
    total = max(mine["operate"], max(p["end"] for p in plants) - mine["start"])
    return mine["start"], total, mine["operate"], plants


def _simulate(project, states, model, key="1"):
    from backend.adapters import params_builder
    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter

    if model:
        states.setdefault("simparams", {})["model"] = model
    start, years, operate, plants = _timeline(project, key)
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        int(key), states, years=years, start=start, operate_years=operate, plant_years=plants)
    t = time.perf_counter()
    res = run_simulation(cfg)
    out = np.asarray(res.outlet_temperature, float)
    per_year = int(getattr(res, "steps_per_year", 8760))   # 8760 at the 1-h step
    last = out[-per_year:] if out.size >= per_year else out
    numbers = {
        "model": cfg.model,
        "years": int(cfg.years),
        "boreholes": int(len(cfg.positions)),
        "length_m": float(params_builder.flatten_parameters(cfg.parameters)["length"]),
        "outlet_max_C": float(out.max()),
        "outlet_min_C": float(out.min()),
    }
    peaks = getattr(res, "peaks", None)
    if peaks is not None:
        # peak loads of a monthly table (batch 13): min / max are the design values over
        # the series and the peaks (the result's KPIs), the series alone is printed too
        numbers.update(
            outlet_max_C=float(res.max_mean_fluid_temperature),
            outlet_min_C=float(res.min_mean_fluid_temperature),
            outlet_series_max_C=float(res.max_outlet_series),
            outlet_series_min_C=float(res.min_outlet_series),
            peaks=int(len(peaks)),
        )
    numbers["outlet_last_year_mean_C"] = float(last.mean())
    sf = res.soil_field
    # NaN outside the map's region (the open area and the boreholes plus the buffer)
    numbers["soil_dT_max_K"] = (None if sf is None
                                else float(np.nanmax(sf.temp_grid) - sf.t_soil_base))
    numbers["runtime_s"] = time.perf_counter() - t
    # where the layers' λ / cᵥ come from when they are not stored in the project
    layers = (states.get("subsurface") or {}).get("layers")
    numbers["_notes"] = gui_adapter.soil_library_notes(layers)
    return numbers


def _optimize(project, states, model, key="1"):
    from backend.services.optimization_service import run_optimization
    from gui.core import gui_adapter

    if model:
        states.setdefault("optimization", {})["model"] = model
    # the live window passes the plant's timeline years (ProjectWindow._array_years)
    _start, _years, operate, _plants = _timeline(project, key)
    cfg, notes = gui_adapter.build_optimization_config_for_array(int(key), states, years=operate)
    last = {}

    def sink(progress):
        if getattr(progress, "iteration", None) is None:
            return      # the simulation of the final design (SimulationProgress)
        last.update(t_out_min=progress.t_out_min, t_out_max=progress.t_out_max,
                    soil_dt=progress.soil_dt)

    t = time.perf_counter()
    res = run_optimization(cfg, progress_cb=sink)
    pos = np.asarray(res.optimal_positions, float)
    d = [np.linalg.norm(pos[i] - pos[j]) for i in range(len(pos)) for j in range(i)]
    numbers = {
        "model": cfg.model,
        "goal": cfg.mode,
        "years": int(cfg.years),
        "boreholes": int(len(pos)),
        "length_m": float(res.optimal_length),
        "total_length_m": float(res.optimal_length * len(pos)),
        "converged": bool(res.success),
        "iterations": int(res.n_iterations),
        "min_distance_m": float(min(d)) if d else None,
        "outlet_min_C": last.get("t_out_min"),
        "outlet_max_C": last.get("t_out_max"),
        "soil_dT_boundary_K": last.get("soil_dt"),
        # no limit broken by more than 0.02 K at the end (the service's check)
        "limits_ok": not res.metadata.get("violations"),
    }
    if cfg.pilot_positions is not None and len(cfg.pilot_positions):
        k = len(cfg.pilot_positions)
        numbers["pilots_kept"] = bool(
            int(res.metadata.get("n_pilots") or 0) == k
            and np.allclose(pos[:k], np.asarray(cfg.pilot_positions, float), atol=1e-6))
    numbers["runtime_s"] = time.perf_counter() - t
    numbers["_notes"] = [n for n in notes if n] + list(res.metadata.get("notes") or [])
    # the simulation of the final design (printed, not compared)
    sim = res.metadata.get("simulation")
    if sim is not None:
        numbers["_notes"].append(
            f"final simulation: outlet {sim.min_mean_fluid_temperature:.2f} / "
            f"{sim.max_mean_fluid_temperature:.2f} °C ({sim.runtime_seconds:.1f} s)")
    else:
        numbers["_notes"].append(f"final simulation: none ({res.metadata.get('simulation_status')})")
    return numbers


def _run_plants(project):
    """Every active plant, as the project window runs them."""
    from gui.core import project as project_mod

    defaults_active = {"1": True, "2": False, "3": False}
    plants = []
    for k, (start_text, end_text) in project_mod.timeline(project).items():
        options = (project["arrays"].get(k) or {}).get("options") or {}
        if not options.get("aktiv", defaults_active[k]):
            continue
        # batch P1, decision 8: every active plant runs; without a choice it is simulated
        role = "opt" if options.get("optimierung") else "sim"
        start, end = int(start_text or 0), int(end_text or 0)
        plants.append({"index": int(k), "name": f"Anlage {k}", "states": _plant_states(project, k),
                       "start": start, "operate": max(1, end - start), "role": role})
    return plants


def _multi(plants):
    """Several plants in one run (shared ground): the numbers of every plant and of the hull."""
    from backend.services.multi_system_service import run_multi
    from gui.core import gui_adapter

    cfg, notes = gui_adapter.build_multi_system_config(plants)
    t = time.perf_counter()
    res = run_multi(cfg)
    numbers = {"model": cfg.model, "kind": f"multi_{cfg.kind}", "years": int(cfg.years)}
    if cfg.kind == "simulation":
        sims, boundary = res.systems, res.metadata.get("boundary", {})
    else:
        sim = res.metadata["simulation"]
        sims, boundary = sim.systems, sim.metadata.get("boundary", {})
        numbers.update(converged=bool(res.success), iterations=int(res.n_iterations),
                       total_length_m=float(res.metadata["total_drilled_m"]),
                       limits_ok=not res.metadata.get("violations"))
    all_pos = []
    for s, r in zip(cfg.systems, sims):
        p = f"p{s.index}_"
        numbers[p + "role"] = s.role
        numbers[p + "boreholes"] = int(r.n_boreholes)
        numbers[p + "length_m"] = float(r.length)
        numbers[p + "outlet_min_C"] = r.min_mean_fluid_temperature
        numbers[p + "outlet_max_C"] = r.max_mean_fluid_temperature
        numbers[p + "soil_dT_boundary_K"] = boundary.get(str(s.index))
        all_pos.append(np.asarray(r.positions, float))
    numbers["hull_dT_K"] = boundary.get("hull")
    pos = np.vstack(all_pos)
    d = [np.linalg.norm(pos[i] - pos[j]) for i in range(len(pos)) for j in range(i)]
    numbers["min_distance_m"] = float(min(d)) if d else None
    numbers["runtime_s"] = time.perf_counter() - t
    numbers["_notes"] = list(notes) + list(res.metadata.get("notes") or [])
    return numbers


def run_case(path, model=None):
    project = _load_project(path)
    plants = _run_plants(project)
    if len(plants) > 1:
        if model:
            print("  note: --model is ignored: several plants always run on coupled 1D")
        return _multi(plants)
    # one runnable plant: that plant (the project window runs the first runnable one)
    key = str(plants[0]["index"]) if plants else "1"
    states = _plant_states(project, key)
    options = states.get("options") or {}
    if options.get("optimierung"):
        return _optimize(project, states, model, key)
    return _simulate(project, states, model, key)


def _same(a, b, key):
    if isinstance(a, (bool, str)) or a is None or b is None:
        return a == b
    if key.endswith("_C") or key.endswith("_K"):
        return abs(a - b) <= ABS_TOL_K
    return abs(a - b) <= REL_TOL * max(abs(b), 1e-9)


def _fmt(v):
    if isinstance(v, float):
        return f"{v:.3f}"
    return str(v)


def _select(paths, cases):
    """``(chosen paths, names that match nothing)``: exact names first, else prefixes."""
    names = {os.path.splitext(os.path.basename(p))[0]: p for p in paths}
    chosen, unmatched = [], []
    for case in cases:
        hits = [names[case]] if case in names else [p for n, p in names.items() if n.startswith(case)]
        if not hits:
            unmatched.append(case)
        chosen.extend(h for h in hits if h not in chosen)
    return chosen, unmatched


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="*", help="project names, or prefixes (default: all)")
    parser.add_argument("--model", choices=("coupled1d", "coupled2d", "uniform"),
                        help="field model instead of the one saved in the project")
    parser.add_argument("--update", action="store_true", help="store the numbers as reference")
    args = parser.parse_args()

    paths = sorted(glob.glob(os.path.join(HERE, "*.optigeos")))
    if args.cases:
        names = ", ".join(os.path.splitext(os.path.basename(p))[0] for p in paths)
        paths, unmatched = _select(paths, args.cases)
        if unmatched:
            # stop before anything runs: a mistyped name must not pass silently
            print(f"no project matches {', '.join(map(repr, unmatched))} (projects: {names})")
            sys.stdout.flush()
            os._exit(2)
    _setup()
    expected = json.load(open(EXPECTED, encoding="utf-8")) if os.path.isfile(EXPECTED) else {}

    failed = missing = errors = 0
    for path in paths:
        name = os.path.splitext(os.path.basename(path))[0]
        print(f"\n=== {name}{'' if not args.model else ' (' + args.model + ')'} ===", flush=True)
        try:
            numbers = run_case(path, args.model)
        except Exception as exc:  # one broken project must not stop (or unstore) the others
            errors += 1
            traceback.print_exc(file=sys.stdout)
            print(f"  ERROR {type(exc).__name__}: {exc}")
            continue
        for note in numbers.pop("_notes", []):
            print(f"  note: {note}")
        key_name = name if numbers.get("model") == DEFAULT_MODEL else f"{name}@{numbers.get('model')}"
        ref = expected.get(key_name)
        if ref is None:
            missing += 1
            print(f"  (no reference {key_name!r} in expected.json)")
            ref = {}
        for key in list(numbers) + [k for k in ref if k not in numbers]:
            if key == "runtime_s":
                print(f"  {key:26s} {numbers[key]:10.1f}")
                continue
            if key not in numbers:
                failed += 1
                print(f"  {key:26s} {'missing':>10s}   DIFF (reference {_fmt(ref[key])})")
                continue
            value = numbers[key]
            if key in ref:
                ok = _same(value, ref[key], key)
                failed += 0 if ok else 1
                mark = "ok" if ok else f"DIFF (reference {_fmt(ref[key])})"
            else:
                mark = "(no reference)"
            print(f"  {key:26s} {_fmt(value):>10s}   {mark}")
        if args.update:
            expected[key_name] = {k: v for k, v in numbers.items() if k != "runtime_s"}
    if args.update:
        with open(EXPECTED, "w", encoding="utf-8", newline="\n") as f:
            json.dump(expected, f, indent=2, ensure_ascii=False)
        print(f"\nreference written: {EXPECTED}"
              + (f" ({errors} project(s) failed and were not stored)" if errors else ""))
    elif failed or missing or errors:
        parts = [f"{failed} number(s) differ"] if failed else []
        if missing:
            parts.append(f"{missing} project(s) without a reference (store one with --update)")
        if errors:
            parts.append(f"{errors} project(s) failed")
        print("\n" + "; ".join(parts))
    else:
        print("\nall numbers match the reference")
    # Qt and the solver threads can delay a normal exit
    sys.stdout.flush()
    os._exit(1 if errors or ((failed or missing) and not args.update) else 0)


if __name__ == "__main__":
    main()
