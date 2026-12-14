# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Store the start layout of every system design in the stage-check projects (batch 7).

    python test/stage_checks/store_start_layouts.py            # compute and store
    python test/stage_checks/store_start_layouts.py --check    # compute again and compare only
    python test/stage_checks/store_start_layouts.py S3         # one project (name or prefix)

Since batch 7 a system design starts from the start layout computed in the plant
configuration (``config["start_layout"]``, ``gui_adapter.compute_start_layout_for_config``);
a run without one is blocked.  This script computes it for every active plant of the
projects below that optimizes its positions, as the plant configuration does in mode
"random" (seed 42) with the plant's inputs and the rule of the runs until batch 6:

* the count of the Optimization parameters, else the table's, else 9, at least the
  pilots in the area (until batch 6 the run ignored the table positions except the
  pilots, so e.g. ``S2_systemdesign`` had 25 rows and 16 boreholes);
* d_min of the Optimization parameters (else the template), the groundwater of the
  (shared) subsurface, the pilot rows inside the area;
* in a joint project the fixed BHEs of the other plants that are simulated or optimize
  their length (``gui_adapter.start_layout_neighbours``; none of them lies close
  enough to cut an area in these projects).

It writes the BHE table (the start positions, the pilots first, 9 decimals as the plant
configuration saves them) and ``config["start_layout"]``; the rest of the file stays as
it is (``save_project``'s JSON: indent 2, UTF-8, CRLF line ends, no final line end).
``--check`` writes nothing: it computes the layouts again and compares them with the
stored ones (positions within 1e-6 m, the same cells, the layout "fresh"); exit code 1
on a difference.  About 15-20 s per layout (the CVT), 2 minutes for all.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

import run_checks  # noqa: E402  (sets the path, the data folder and the console)

PROJECTS = [
    os.path.join(HERE, name + ".optigeos")
    for name in ("S2_systemdesign", "S2_systemdesign_pilots", "S3_multi_systemdesign",
                 "S4_opt1_sim1", "S4_opt2")
] + [os.path.join(ROOT, "test", "Beispielprojekt.optigeos")]


def _count(states) -> int:
    """The number of boreholes a system design had until batch 6 (before the pilots)."""
    from gui.core import gui_adapter as ga

    opt = states.get("optimization") or {}
    return int(ga._safe_float(opt.get("n_boreholes")) or ga.configured_borehole_count(states, 1) or 9)


def layouts_of(path) -> dict:
    """``{plant key: compute_start_layout_for_config(...) result}`` of the project's system designs."""
    from gui.core import gui_adapter as ga

    project = run_checks._load_project(path)
    plants = run_checks._run_plants(project)
    out = {}
    for p in plants:
        states = p["states"]
        if p["role"] != "opt" or ga.is_length_goal(states.get("optimization")):
            continue
        sub = states.get("subsurface") or {}
        neighbours = ga.start_layout_neighbours(plants, p["index"]) if len(plants) > 1 else None
        out[str(p["index"])] = ga.compute_start_layout_for_config(
            states["config"], _count(states), ga.plant_limits(states, "opt")["d_min"],
            groundwater=sub.get("gw_enabled"), velocity=sub.get("adv_velocity"),
            direction_deg=sub.get("adv_direction_deg"), mode="random", neighbours=neighbours)
    return out


def table_rows(bhes) -> list:
    """The BHE table as the plant configuration saves it."""
    from gui.core import gui_adapter as ga

    return [[b["name"], f"{b['lat']:.9f}", f"{b['lon']:.9f}"] + ([ga.PILOT_FLAG] if b["pilot"] else [])
            for b in bhes]


def write_project(path, project) -> None:
    """``project`` in the format of ``save_project`` on Windows (CRLF, no final line end)."""
    text = json.dumps(project, indent=2, ensure_ascii=False).replace("\n", "\r\n")
    with open(path, "wb") as f:
        f.write(text.encode("utf-8"))


def _metric(states, latlon):
    import numpy as np

    from gui.core import gui_adapter as ga

    _polygon, to_metric, _georef = ga._sensor_frame(states["config"])
    return np.asarray(to_metric([[lon, lat] for lat, lon in latlon]), float)


def check(path, results) -> bool:
    """The stored layouts against ``results`` (computed again)."""
    import numpy as np

    from gui.core import gui_adapter as ga

    project = run_checks._load_project(path)
    plants = {str(p["index"]): p for p in run_checks._run_plants(project)}
    ok = True
    for key, res in results.items():
        states = plants[key]["states"]
        saved = (states.get("config") or {}).get("start_layout")
        if not saved:
            print(f"  plant {key}: FAIL no start layout stored")
            ok = False
            continue
        neighbours = ga.start_layout_neighbours(list(plants.values()), key) if len(plants) > 1 else None
        status = ga.start_layout_status(states, neighbours=neighbours)
        new = res["start_layout"]
        same_n = len(saved["points"]) == len(new["points"]) and saved["n_pilots"] == new["n_pilots"]
        dx = (float(np.abs(_metric(states, saved["points"]) - _metric(states, new["points"])).max())
              if same_n else float("inf"))
        cells = same_n and all(len(a) == len(b) for a, b in zip(saved["cells"], new["cells"]))
        good = status["state"] == "fresh" and same_n and dx <= 1e-6 and cells \
            and saved["names"] == new["names"]
        ok = ok and good
        print(f"  plant {key}: {'ok  ' if good else 'FAIL'} {status['state']} {status['reasons']} "
              f"n={len(new['points'])} pilots={new['n_pilots']} max |dx| {dx:.2e} m "
              f"beta {saved.get('beta')} / {new.get('beta')}")
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cases", nargs="*", help="project names, or prefixes (default: all)")
    parser.add_argument("--check", action="store_true", help="compare only, write nothing")
    args = parser.parse_args()
    paths = PROJECTS
    if args.cases:
        paths, unmatched = run_checks._select(PROJECTS, args.cases)
        if unmatched:
            print(f"no project matches {', '.join(map(repr, unmatched))}")
            sys.stdout.flush()
            os._exit(2)
    run_checks._setup()
    failed = False
    for path in paths:
        print(f"\n=== {os.path.relpath(path, ROOT)} ===", flush=True)
        results = layouts_of(path)
        if args.check:
            failed = not check(path, results) or failed
            continue
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        for key, res in results.items():
            config = raw["arrays"][key]["config"]
            config["table_data"] = table_rows(res["bhes"])
            config["start_layout"] = res["start_layout"]
            sl = res["start_layout"]
            print(f"  plant {key}: {sl['n']} BHE ({sl['n_pilots']} pilots), beta {sl['beta']}, "
                  f"d_min {sl['d_min']:g} m, groundwater {sl['groundwater']} {sl['direction_deg']:g}°, "
                  f"{res['seconds']:.1f} s" + (f", warning: {res['warning']}" if res["warning"] else ""))
            for note in res["notes"]:
                print(f"    note: {note}")
        write_project(path, raw)
        print(f"  written: {os.path.relpath(path, ROOT)}")
    sys.stdout.flush()
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
