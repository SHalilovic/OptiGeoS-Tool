# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the start layouts of the system design (batch 7; about 1-2 min).

    python test/checks/start_layout_check.py

Since batch 7 a system design starts from a layout computed beforehand in the plant
configuration (``backend.layout.start_layout``, ``gui.core.gui_adapter``):

* shapes in metres: mode "random" gives the numbers of
  ``make_geometry(...).initialize_layout(...)`` bit for bit (positions, cells, beta), and
  within 1e-6 m in a frame far from the area; the cells of every mode cover the area,
  are convex and hold their own borehole, on a convex and on a concave (L-shaped)
  area, with a pilot; mode "table" keeps the count and the order, mode "cells" the
  positions; :func:`cells_for_positions` of a CVT layout gives its cells bit for bit;
  positions outside the area or at one place raise naming the borehole; the
  neighbour exclusion keeps the layout off a neighbouring borehole;
  :func:`geometry_from_layout` puts the pilots first, keeps the cells with their
  boreholes and switches to the convex-parts manager for cells of a cut area; the run
  folder's ``start_layout.geojson``;
* the stage-check projects (their stored layouts): ``S2_systemdesign_pilots`` -- the
  plant configuration's computation (mode "random") equals the start layout the run
  made itself until batch 6 bit for bit in metres, and the stored one within 1e-6 m;
  the optimization config starts from it (count, pilots first and exact, names,
  cells); ``S3_multi_systemdesign`` -- the joint config starts from the stored layout,
  within 1e-6 m of the run-time layout of batch 6 (``_ShiftedGeometry``);
* staleness (:func:`gui_adapter.start_layout_status`): d_min, the groundwater (on/off,
  direction; not the speed), a moved, renamed or new BHE (not the order of the
  rows), the area and the neighbouring plants' BHEs mark the layout outdated; an
  outdated layout gives the table positions with new cells and a note; without one a
  system design is blocked (single and joint, the project summary too) unless every
  BHE is a pilot; a length optimization without positions is blocked;
* one rule in the overview and the run: a layout cut around another plant's BHEs is
  outdated for a single run; the status builds the area frame only for neighbours,
  once per area; mode "cells" ignores the groundwater; an outdated layout with an
  empty table blocks; every BHE a pilot needs no layout, whatever is stored; the
  length goal shows the table's count; the scenario compare shows a changed start
  layout as one row; sensors downstream of a negative velocity (a reversed flow);
* "Re-optimize fully" (the soil and flow batch, ``gui_adapter.rerun_spec``): the rerun
  of a system design averages the soil down to the corrected length and starts there,
  from the previous result's positions (within 1e-6 m, the pilots exact) in the cells of
  the start layout (bit for bit), with a note; a result with another count or a moved
  pilot raises; the joint run the same for its designing plant.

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
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain β, ≤, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import contextlib  # noqa: E402
import io  # noqa: E402

import run_checks  # noqa: E402  (the projects are read as the stage checks read them)
from backend.layout.convex_parts import is_convex, make_geometry  # noqa: E402
from backend.layout.start_layout import (cells_for_positions, compute_start_layout,  # noqa: E402
                                         geometry_from_layout)

FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def quiet(fn, *args, **kwargs):
    """``fn(...)`` without the CVT's console lines."""
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*args, **kwargs)


def raises(fn, *texts):
    """The message of the ValueError ``fn()`` raises when it contains every one of ``texts``."""
    try:
        quiet(fn)
    except ValueError as exc:
        return all(t in str(exc) for t in texts), str(exc)
    return False, "no error"


def cells_ok(area, positions, cells, label):
    """The cells cover the area, are convex and each holds its own borehole."""
    total = sum(c.area for c in cells)
    check(abs(total - area.area) <= 1e-9 * area.area
          and unary_union(cells).symmetric_difference(area).area <= 1e-6 * area.area,
          f"{label}: the {len(cells)} cells cover the area ({total:.6f} of {area.area:.6f} m²)")
    check(all(is_convex(c) for c in cells), f"{label}: every cell is convex")
    check(len(cells) == len(positions) and all(c.buffer(1e-9).covers(Point(p)) for c, p in zip(cells, positions)),
          f"{label}: every borehole lies in its own cell")


# ---------------------------------------------------------------------------
# shapes in metres
# ---------------------------------------------------------------------------
def backend_shapes():
    print("\n--- shapes in metres (backend.layout.start_layout)")
    rect = box(-30.0, -20.0, 30.0, 20.0)
    flow = np.array([1e-7, 0.0])
    pilot = np.array([[-20.0, -10.0]])
    geo = make_geometry(rect, 6, fixed_points=pilot)
    ref = np.asarray(quiet(geo.initialize_layout, flow, beta="auto", delta=2.5, seed=42))
    lay = quiet(compute_start_layout, rect, 6, pilots=pilot, advection=flow, d_min=5.0, seed=42)
    check(np.array_equal(lay.positions, ref) and lay.beta == geo.beta
          and all(a.equals_exact(b, 0.0) for a, b in zip(lay.regions, geo.regions.geoms)),
          f"convex area, mode random: the numbers of make_geometry().initialize_layout() bit for bit "
          f"(beta {lay.beta:.4f} 1/m)")
    check(np.array_equal(lay.positions[:1], pilot) and lay.n_fixed == 1, "the pilot is first and exact")
    cells_ok(rect, lay.positions, lay.regions, "convex area, mode random")
    again = cells_for_positions(rect, lay.positions, 1)
    check(all(a.equals_exact(b, 0.0) for a, b in zip(again, lay.regions)),
          "cells_for_positions of the CVT layout: its cells bit for bit")
    from shapely.affinity import translate
    far = translate(rect, 5000.0, 3000.0)
    lay_far = quiet(compute_start_layout, far, 6, pilots=pilot + [5000.0, 3000.0], advection=flow,
                    d_min=5.0, seed=42)
    dx = float(np.abs(lay_far.positions - (lay.positions + [5000.0, 3000.0])).max())
    check(dx <= 1e-6, f"a frame 5.8 km from the area: the same layout, made around the centroid "
                      f"(max |dx| {dx:.1e} m)")

    # a concave (L-shaped) area: convex parts
    ell = unary_union([box(0.0, 0.0, 60.0, 20.0), box(0.0, 0.0, 20.0, 60.0)])
    pil = np.array([[5.0, 5.0]])
    lay = quiet(compute_start_layout, ell, 8, pilots=pil, advection=[0.0, 1e-7], d_min=4.0, seed=42)
    check(len(lay.positions) == 8 and np.array_equal(lay.positions[0], pil[0]) and lay.beta is not None,
          f"L-shaped area, mode random: 8 BHEs, the pilot first (beta {lay.beta:.4f} 1/m; "
          f"notes: {lay.notes})")
    cells_ok(ell, lay.positions, lay.regions, "L-shaped area, mode random")
    start = np.array([[30.0, 5.0], [45.0, 15.0], [55.0, 8.0], [8.0, 30.0], [12.0, 50.0],
                      [5.0, 40.0], [15.0, 15.0]])
    tab = quiet(compute_start_layout, ell, 0, pilots=pil, advection=[0.0, 1e-7], d_min=4.0,
                mode="table", table_points=start)
    parts = make_geometry(ell, 8).parts
    from backend.layout.convex_parts import host_parts
    same_part = host_parts(tab.positions[1:], parts) == host_parts(start, parts)
    check(len(tab.positions) == 8 and np.array_equal(tab.positions[0], pil[0]) and same_part,
          f"L-shaped area, mode table: the count of the table, the order kept (each BHE stays in "
          f"the part of its start point), beta {tab.beta:.4f} 1/m")
    cells_ok(ell, tab.positions, tab.regions, "L-shaped area, mode table")
    cel = quiet(compute_start_layout, ell, 0, pilots=pil, d_min=4.0, mode="cells", table_points=start)
    check(np.array_equal(cel.positions, np.vstack([pil, start])) and cel.beta is None,
          "L-shaped area, mode cells: the positions kept bit for bit")
    cells_ok(ell, cel.positions, cel.regions, "L-shaped area, mode cells")

    names = ["P1", "B1", "B2", "B3"]
    ok, msg = raises(lambda: cells_for_positions(ell, [[5, 5], [30, 5], [40, 40], [10, 30]], 1, names),
                     "outside", "B2")
    check(ok, f"a position outside the area raises naming it: {msg}")
    ok, msg = raises(lambda: cells_for_positions(ell, [[5, 5], [30, 5], [30, 5], [10, 30]], 1, names),
                     "same position", "B1 / B2")
    check(ok, f"two BHEs at one place raise naming them: {msg}")
    ok, msg = raises(lambda: compute_start_layout(ell, 0, d_min=4.0, mode="table",
                                                  table_points=[[30, 5], [50, 50]], names=["A", "B"]),
                     "outside", "B")
    check(ok, f"mode table: a start point outside the area raises: {msg}")

    # the exclusion of the neighbouring plants' boreholes
    near = np.array([[0.0, 22.0]])
    exc = quiet(compute_start_layout, rect, 6, advection=flow, d_min=5.0, exclude=near, d_exclude=5.0)
    dmin = float(np.min(np.linalg.norm(exc.positions - near, axis=1)))
    check(exc.excluded == 1 and any("neighbouring BHE systems" in n for n in exc.notes)
          and dmin >= 0.98 * 5.0,
          f"a neighbouring BHE 2 m from the area: its 5 m disc is cut out (nearest start "
          f"{dmin:.2f} m; notes: {exc.notes})")

    # geometry_from_layout: pilots first, cells follow, cut cells -> convex-parts manager
    from optigeos_v2.src.geometry_manager import GeometryManager
    from backend.layout.convex_parts import PartitionedGeometryManager
    lay = quiet(compute_start_layout, rect, 6, pilots=pilot, advection=flow, d_min=5.0, seed=42)
    perm = [3, 1, 0, 5, 2, 4]   # the pilot (index 0) third
    g = geometry_from_layout(rect, lay.positions[perm], [lay.regions[i] for i in perm],
                             fixed_points=pilot)
    check(isinstance(g, GeometryManager) and g.n_fixed == 1
          and np.array_equal(g.positions[0], pilot[0])
          and all(c.equals_exact(lay.regions[i], 0.0)
                  for c, i in zip(g.regions.geoms, [0] + [i for i in perm if i != 0])),
          "geometry_from_layout: the pilot moved to the front with its cell (convex area: v2's manager)")
    lin, _cells = g.get_spatial_constraints(5.0, None, has_length_var=True)
    check(lin.A.shape[1] == 1 + 2 * 6, f"its constraints: {lin.A.shape[0]} rows on L and 6 positions")
    g2 = geometry_from_layout(rect, exc.positions, exc.regions)
    check(isinstance(g2, PartitionedGeometryManager), "cells of a cut area: the convex-parts manager")
    g3 = geometry_from_layout(ell, cel.positions, None, n_fixed=1)
    check(all(a.equals_exact(b, 0.0) for a, b in zip(g3.regions.geoms, cel.regions)),
          "no cells given: the Voronoi cells of the positions (cells_for_positions)")
    ok, msg = raises(lambda: geometry_from_layout(rect, lay.positions[1:], None, fixed_points=pilot),
                     "pilot")
    check(ok, f"a pilot not among the start positions raises: {msg}")

    from backend.io import loaders
    path = os.path.join(tempfile.gettempdir(), "start_layout_check.geojson")
    loaders.write_start_layout_geojson({"positions": lay.positions, "cells": lay.regions, "n_pilots": 1,
                                        "names": ["P", "A", "B", "C", "D", "E"]}, path)
    with open(path, encoding="utf-8") as f:
        fc = json.load(f)
    kinds = [ft["properties"]["kind"] for ft in fc["features"]]
    check(kinds == ["start"] * 6 + ["cell"] * 6 and fc["features"][0]["properties"]["pilot"]
          and fc["features"][1]["properties"]["name"] == "A",
          "start_layout.geojson: 6 start points (the pilot first, names) and 6 cells")
    os.remove(path)


# ---------------------------------------------------------------------------
# the stage-check projects
# ---------------------------------------------------------------------------
def _states(name, key="1"):
    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks", name + ".optigeos"))
    return project, run_checks._plant_states(project, key)


def single_plant():
    from backend.adapters import params_builder
    from gui.core import gui_adapter as ga

    print("\n--- S2_systemdesign_pilots (single plant)")
    _project, states = _states("S2_systemdesign_pilots")
    status = ga.start_layout_status(states)
    check(status["state"] == "fresh" and status["count"] == 16 and status["n_pilots"] == 2,
          f"the stored start layout is fresh: {status['count']} BHEs, {status['n_pilots']} pilots, "
          f"{status['mode']}")
    # the start layout the run made itself until batch 6
    params, _notes = ga.parameters_from_state(states)
    flat = params_builder.flatten_parameters(params)
    polygon, _note, to_metric, _georef = ga._area_metric(states, 1)
    pilots, _ = ga.pilot_positions_for_area(states, polygon, to_metric)
    geo = make_geometry(polygon, 16, fixed_points=pilots)
    t = time.perf_counter()
    old = np.asarray(quiet(geo.initialize_layout, flat["advection_vector"], beta="auto",
                           delta=float(flat["d_min"]) / 2.0, seed=42))
    t_old = time.perf_counter() - t
    sub = states["subsurface"]
    on, vector = ga._start_flow(sub.get("gw_enabled"), sub.get("adv_velocity"), sub.get("adv_direction_deg"))
    check(on and np.array_equal(vector, flat["advection_vector"]),
          f"the groundwater vector of the start layout is the run's bit for bit {vector}")
    # the plant configuration's computation, with the layout it makes in metres
    import backend.layout.start_layout as sl
    made = []

    def keep(*args, **kwargs):
        made.append(compute_start_layout(*args, **kwargs))
        return made[-1]

    sl.compute_start_layout = keep
    try:
        t = time.perf_counter()
        res = quiet(ga.compute_start_layout_for_config, states["config"], 16, 5.0,
                    groundwater=sub.get("gw_enabled"), velocity=sub.get("adv_velocity"),
                    direction_deg=sub.get("adv_direction_deg"), mode="random")
        t_new = time.perf_counter() - t
    finally:
        sl.compute_start_layout = compute_start_layout
    lay = made[0]
    check(np.array_equal(lay.positions, old) and lay.beta == geo.beta
          and all(a.equals_exact(b, 0.0) for a, b in zip(lay.regions, geo.regions.geoms)),
          f"mode random in the optimization's frame = the run's own start layout until batch 6, bit "
          f"for bit (CVT {t_old:.1f} s)")
    xy = to_metric([[b["lon"], b["lat"]] for b in res["bhes"]])
    dx = float(np.abs(xy - old).max())
    saved = states["config"]["start_layout"]
    xs = to_metric([[lon, lat] for lat, lon in saved["points"]])
    ds = float(np.abs(xs - old).max())
    check(dx <= 1e-6 and ds <= 1e-6 and res["start_layout"]["positions_key"] == saved["positions_key"]
          and [b["name"] for b in res["bhes"]] == saved["names"] and res["warning"] is None,
          f"compute_start_layout_for_config ({t_new:.1f} s): within {dx:.1e} m in lat/lon, the stored "
          f"layout within {ds:.1e} m, the same table key and names {saved['names'][:3]}...")
    check([b["pilot"] for b in res["bhes"]] == [True, True] + [False] * 14
          and saved["names"][:2] == ["BHE-1", "BHE-25"],
          "the pilots (rows 1 and 25 of the old table) come first with their names")

    cfg, notes = ga.build_optimization_config_for_array(1, states, years=5)
    d = float(np.abs(cfg.start_positions - old).max())
    check(cfg.n_boreholes == 16 and len(cfg.start_regions) == 16 and d <= 1e-6
          and np.array_equal(cfg.pilot_positions, cfg.start_positions[:2])
          and cfg.metadata["bhe_names"] == saved["names"] and len(cfg.metadata["start_cells"]) == 16
          and cfg.start_info["source"] == "stored",
          f"the optimization config starts from it: 16 BHEs, 2 pilots first, 16 cells, within {d:.1e} m "
          f"of the old start")
    area = sum(c.area for c in cfg.start_regions)
    check(abs(area - polygon.area) <= 1e-6 * polygon.area, "its cells cover the area")

    # staleness
    def variant(change):
        s = copy.deepcopy(states)
        change(s)
        return ga.start_layout_status(s)

    cases = [
        ("d_min 5 -> 6 m", lambda s: s["boundary"].__setitem__("d_min", "6"), "outdated",
         "BHE distance"),
        ("groundwater direction 90 -> 45°",
         lambda s: s["subsurface"].__setitem__("adv_direction_deg", "45"), "outdated", "direction"),
        ("groundwater direction 90 -> 450°",
         lambda s: s["subsurface"].__setitem__("adv_direction_deg", "450"), "fresh", None),
        ("groundwater off", lambda s: s["subsurface"].__setitem__("gw_enabled", False), "outdated",
         "switched off"),
        ("velocity 1e-7 -> 3e-6 m/s", lambda s: s["subsurface"].__setitem__("adv_velocity", "3e-6"),
         "fresh", None),
        ("a BHE moved", lambda s: s["config"]["table_data"][3].__setitem__(
            1, f"{float(s['config']['table_data'][3][1]) + 1e-5:.9f}"), "outdated", "BHE table"),
        ("a BHE renamed", lambda s: s["config"]["table_data"][3].__setitem__(0, "X"), "outdated",
         "BHE table"),
        ("a pilot mark removed", lambda s: s["config"]["table_data"][0].pop(), "outdated", "BHE table"),
        ("the rows in another order", lambda s: s["config"]["table_data"].reverse(), "fresh", None),
        ("the area changed", lambda s: s["config"].__setitem__(
            "freiflaeche_coords", s["config"]["freiflaeche_coords"][:-3]), "outdated", "area"),
    ]
    for label, change, want, word in cases:
        st = variant(change)
        good = st["state"] == want and (word is None or any(word in r for r in st["reasons"]))
        check(good, f"{label}: {st['state']} {st['reasons']}")
    ring = states["config"]["freiflaeche_coords"]
    lat0 = max(float(p[0]) for p in ring)
    lon0 = float(np.mean([float(p[1]) for p in ring]))
    close = [{"lat": lat0 + 2.0 / 111_200.0, "lon": lon0, "d_min": 8.0}]
    far = [{"lat": lat0 + 60.0 / 111_200.0, "lon": lon0, "d_min": 8.0}]
    st_close = ga.start_layout_status(states, neighbours=close)
    st_far = ga.start_layout_status(states, neighbours=far)
    check(st_close["state"] == "outdated" and st_far["state"] == "fresh"
          and ga.start_layout_status(states, neighbours=None)["state"] == "fresh",
          f"a neighbouring plant's BHE 2 m from the area: outdated {st_close['reasons']}; 60 m: fresh; "
          f"not given: not compared")

    # outdated: the table positions (pilots first) with new cells and a note
    s = copy.deepcopy(states)
    s["boundary"]["d_min"] = "6"
    cfg2, notes2 = ga.build_optimization_config_for_array(1, s, years=5)
    rows = ga._start_rows(s["config"])
    order = [i for i, r in enumerate(rows) if r["pilot"]] + [i for i, r in enumerate(rows) if not r["pilot"]]
    table = to_metric([[rows[i]["lon"], rows[i]["lat"]] for i in order])
    check(cfg2.start_regions is None and np.array_equal(cfg2.start_positions, table)
          and cfg2.start_info["source"] == "table, outdated" and cfg2.n_boreholes == 16
          and len(cfg2.metadata["start_cells"]) == 16
          and any("outdated" in n and "table positions" in n for n in notes2),
          "an outdated layout: the table positions (pilots first), new cells, a set-up note")
    check(cfg2.start_info.get("note") and "BHE distance" in cfg2.start_info["note"],
          f"... and the run note: {cfg2.start_info.get('note')}")

    # missing: blocked, unless every BHE is a pilot
    s = copy.deepcopy(states)
    del s["config"]["start_layout"]
    ok, msg = raises(lambda: ga.build_optimization_config_for_array(1, s, years=5),
                     "compute the initial layout in the system configuration (Borehole field) first")
    check(ok, f"no start layout: the system design is blocked: {msg}")
    from gui.core.project_summary import build_plant_summary
    summary = build_plant_summary({"name": "P", "states": s, "start": "0", "end": "5",
                                   "simulation": False, "optimization": True})
    row = next(r for sec in summary.sections for r in sec.rows if r.label == "Initial layout")
    check(bool(row.issue) and row.blocking, f"... and the project summary blocks a calculation: {row.issue}")
    fresh = build_plant_summary({"name": "P", "states": states, "start": "0", "end": "5",
                                 "simulation": False, "optimization": True})
    row = next(r for sec in fresh.sections for r in sec.rows if r.label == "Initial layout")
    n_row = next(r for sec in fresh.sections for r in sec.rows
                 if r.label == "Number of boreholes" and sec.number == 6)
    check(not row.issue and not row.warning and n_row.value == "16",
          f"a fresh layout in the summary: '{row.value}', {n_row.value} boreholes")
    s["config"]["table_data"] = [list(r[:3]) + ["pilot"] for r in s["config"]["table_data"][:5]]
    cfg3, _n = ga.build_optimization_config_for_array(1, s, years=5)
    check(cfg3.start_positions is None and cfg3.n_boreholes == 5 and len(cfg3.pilot_positions) == 5,
          "no start layout and every BHE a pilot: the run optimizes the length of the 5 pilots")
    s = copy.deepcopy(states)
    s["optimization"]["goal"] = "Länge (nur Tiefe)"
    s["config"]["table_data"] = []
    ok, msg = raises(lambda: ga.build_optimization_config_for_array(1, s, years=5), "positions")
    check(ok, f"a length optimization without BHE positions is blocked: {msg}")


def joint():
    from backend.services import multi_system_service as mss
    from gui.core import gui_adapter as ga

    print("\n--- S3_multi_systemdesign (joint run)")
    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks",
                                                    "S3_multi_systemdesign.optigeos"))
    plants = run_checks._run_plants(project)
    cfg, notes = ga.build_multi_system_config(plants)
    s = next(x for x in cfg.systems if x.designs_positions)
    entry = next(d for d in cfg.metadata["systems"] if d["index"] == s.index)
    check(s.positions is not None and len(s.positions) == 9 and len(s.start_regions) == 9
          and s.start_info["source"] == "stored" and np.array_equal(entry["positions"], s.positions)
          and len(entry["start_cells"]) == 9 and s.names == [f"BHE-{i}" for i in range(1, 10)],
          "the designing plant starts from its stored layout (9 BHEs, cells, the live page's entry)")
    # the run-time start layout of batch 6 in the joint frame
    flats = [mss._flat_of(x, cfg) for x in cfg.systems]
    cons = [mss._constraints(f) for f in flats]
    others = [np.asarray(o.positions, float) for o in cfg.systems if not o.designs_positions]
    geo = mss._ShiftedGeometry(s.polygon, 9, None, exclude=np.vstack(others),
                               d_exclude=max(c["d_min"] for c in cons))
    X = cfg.systems.index(s)
    old = np.asarray(quiet(geo.initialize_layout, np.asarray(flats[0]["advection_vector"], float),
                           beta="auto", delta=cons[X]["d_min"] / 2.0, seed=cfg.seed))
    d = float(np.abs(old - s.positions).max())
    check(d <= 1e-6, f"... within {d:.1e} m of the joint run's own start layout until batch 6")
    neighbours = ga.start_layout_neighbours(plants, s.index)
    states = next(p["states"] for p in plants if p["index"] == s.index)
    check(len(neighbours) == sum(len(o) for o in others)
          and ga.start_layout_status(states, neighbours=neighbours)["state"] == "fresh",
          f"the simulated plant's {len(neighbours)} BHEs (about 51 m away) do not make it outdated")
    saved = states["config"].pop("start_layout")
    try:
        ok, msg = raises(lambda: ga.build_multi_system_config(plants), s.name,
                         "compute the initial layout in the system configuration (Borehole field) first")
    finally:
        states["config"]["start_layout"] = saved
    check(ok, f"a joint run without the start layout is blocked: {msg}")


def consistency():
    """The rules the overview, the plant configuration and the run must share (batch-7
    review): neighbours of a single run, the status cache, mode "cells", an empty table,
    every BHE a pilot, the length goal's count, the scenario compare, a reversed flow."""
    from gui.core import gui_adapter as ga
    from gui.core import project as project_mod
    from gui.core.project_summary import build_plant_summary

    print("\n--- one rule everywhere (S2_systemdesign_pilots)")
    _project, states = _states("S2_systemdesign_pilots")

    def summary_rows(st, neighbours=None):
        plant = {"name": "P", "states": st, "start": "0", "end": "5", "simulation": False,
                 "optimization": True}
        if neighbours is not None:
            plant["start_layout_neighbours"] = neighbours
        rows = {}
        for sec in build_plant_summary(plant).sections:
            for r in sec.rows:
                rows[(sec.number, r.label)] = r
        return rows

    # a layout cut around another plant's BHEs, run alone: outdated in the run as in the
    # overview (which passes the empty list of a plant without neighbours)
    s = copy.deepcopy(states)
    s["config"]["start_layout"]["neighbours_key"] = "0123456789abcdef"
    cfg, notes = quiet(ga.build_optimization_config_for_array, 1, s, years=5)
    row = summary_rows(s, neighbours=[])[(6, "Initial layout")]
    check(cfg.start_info["source"] == "table, outdated" and cfg.start_regions is None
          and any("neighbouring" in n for n in notes) and bool(row.warning),
          "a layout cut around a neighbour, run alone: outdated in the run and in the summary")

    # the area frame of the status: not built for an empty neighbour list, kept per area
    calls = []
    original = ga._sensor_frame

    def counting(config):
        calls.append(1)
        return original(config)

    ga._sensor_frame = counting
    ga._STATUS_FRAMES.clear()
    try:
        ga.start_layout_status(states, neighbours=[])
        n_empty = len(calls)
        ring = states["config"]["freiflaeche_coords"]
        far = [{"lat": max(float(p[0]) for p in ring) + 60.0 / 111_200.0,
                "lon": float(ring[0][1]), "d_min": 8.0}]
        for _ in range(3):
            ga.start_layout_status(states, neighbours=far)
    finally:
        ga._sensor_frame = original
    check(n_empty == 0 and len(calls) == 1,
          f"the status builds the area frame {n_empty} times without neighbours and "
          f"{len(calls)} time for three calls with one")

    # mode "cells" does not use the flow: a groundwater change leaves it fresh
    s = copy.deepcopy(states)
    s["config"]["start_layout"]["mode"] = "cells"
    s["subsurface"]["gw_enabled"] = False
    st = ga.start_layout_status(s)
    check(st["state"] == "fresh", f"mode cells, groundwater switched off: {st['state']} {st['reasons']}")

    # an outdated layout with an empty table blocks a calculation (the run would stop)
    s = copy.deepcopy(states)
    s["config"]["table_data"] = []
    row = summary_rows(s)[(6, "Initial layout")]
    check(bool(row.issue) and row.blocking, f"outdated with an empty table blocks: {row.issue}")

    # every BHE a pilot: not needed, whatever is stored (summary and run agree)
    s = copy.deepcopy(states)
    s["config"]["table_data"] = [list(r[:3]) + ["pilot"] for r in s["config"]["table_data"]]
    row = summary_rows(s)[(6, "Initial layout")]
    cfg, notes = quiet(ga.build_optimization_config_for_array, 1, s, years=5)
    check(ga.start_layout_status(s)["state"] == "outdated" and not row.warning and not row.issue
          and cfg.start_positions is None and cfg.n_boreholes == 16
          and not any("outdated" in n for n in notes),
          f"every BHE a pilot with a stored layout: '{row.value}', no outdated note, 16 pilots")

    # the length goal: the overview shows the table's count, as the run takes it
    s = copy.deepcopy(states)
    s["optimization"]["goal"] = "Länge (nur Tiefe)"
    s["optimization"]["n_boreholes"] = 9
    row = summary_rows(s)[(6, "Number of boreholes")]
    check(row.value == "16", f"length goal, 9 saved, 16 in the table: the overview shows {row.value}")

    # the scenario compare: a changed start layout is one row
    a = {"arrays": {"1": {"config": copy.deepcopy(states["config"])}}}
    b = copy.deepcopy(a)
    b["arrays"]["1"]["config"]["start_layout"]["points"][3][0] += 1e-5
    b["arrays"]["1"]["config"]["start_layout"]["computed"] = "later"
    diffs = project_mod.diff_snapshots(a, b)
    check(len(diffs) == 1 and diffs[0]["path"].endswith("start_layout"),
          f"the scenario compare: a changed start layout is {len(diffs)} row(s)")

    # a negative flow velocity is a reversed flow (as in the calculation)
    sub = {"gw_enabled": True, "adv_velocity": "-1e-7", "adv_direction_deg": "0"}
    placed = {"mode": "downstream", "direction_deg": 180.0}
    check(not ga.sensor_flow_mismatch(placed, sub)
          and ga.sensor_flow_mismatch({"mode": "downstream", "direction_deg": 0.0}, sub),
          "sensors placed downstream of a negative velocity: 180° fits, 0° does not")


def rerun():
    """"Re-optimize fully" (the soil and flow batch): the builders start from a result."""
    from backend.models.results import OptimizationResult
    from gui.core import gui_adapter as ga

    def result(cfg_georef, length, positions):
        return OptimizationResult(optimal_length=float(length), optimal_positions=positions,
                                  success=True, message="", n_iterations=1,
                                  n_boreholes=len(positions), metadata={"georef": cfg_georef})

    print("\n--- Re-optimize fully (S2_systemdesign_pilots, S3_multi_systemdesign)")
    _project, states = _states("S2_systemdesign_pilots")
    cfg0, _notes = ga.build_optimization_config_for_array(1, states, years=5)
    k = len(cfg0.pilot_positions)
    found = np.array(cfg0.start_positions, dtype=float)
    found[k:] += [0.3, -0.2]   # the optimized positions (the pilots stay)
    spec = ga.rerun_spec(result(cfg0.metadata["georef"], 71.0, found), source="test")
    check(spec["reference_depth"] == 71.0 and spec["initial_length"] == 71.0
          and len(spec["positions_lonlat"]) == len(found) and spec["source"] == "test"
          and json.loads(json.dumps(spec)) == spec,
          "rerun_spec: the corrected length as both depths, the positions in lon/lat (plain JSON)")
    cfg, notes = ga.build_optimization_config_for_array(1, states, years=5, rerun=spec)
    d = float(np.abs(cfg.start_positions - found).max())
    check(cfg.soil_average_depth == 71.0 and cfg.initial_length == 71.0
          and ga.soil_depth_note(71.0, "rerun") in notes,
          f"the soil averaged down to the corrected length {cfg.soil_average_depth:g} m, the start "
          f"length {cfg.initial_length:g} m, with a note")
    check(d <= 1e-6 and np.array_equal(cfg.pilot_positions, cfg0.pilot_positions)
          and np.array_equal(cfg.start_positions[:k], cfg0.start_positions[:k]),
          f"the previous result's positions within {d:.1e} m, the {k} pilots exactly where they "
          f"were")
    check(len(cfg.start_regions) == len(cfg0.start_regions)
          and all(a.equals_exact(b, 0.0) for a, b in zip(cfg.start_regions, cfg0.start_regions))
          and cfg.metadata["bhe_names"] == cfg0.metadata["bhe_names"]
          and len(cfg.metadata["start_cells"]) == len(found),
          "the cells of the stored start layout bit for bit, its names, the live page's cells")
    note = (f"Initial layout: the {len(found)} positions of the previous result, in the cells of "
            "the initial layout of the system configuration.")
    check(cfg.start_info["source"] == "previous result" and cfg.start_info.get("note") == note
          and note in notes, f"start_info 'previous result' and the note: {note}")
    check(cfg0.soil_average_depth != 71.0
          and ga.build_optimization_config_for_array(1, states, years=5)[0].soil_average_depth
          == cfg0.soil_average_depth, "the form is not changed: the next normal run as before")
    ok, msg = raises(lambda: ga.build_optimization_config_for_array(
        1, states, years=5, rerun=dict(spec, positions_lonlat=spec["positions_lonlat"][:-1])),
        "no longer matches the initial layout")
    check(ok, f"a result with another count raises: {msg}")
    moved = found.copy()
    moved[0] += [0.01, 0.0]
    ok, msg = raises(lambda: ga.build_optimization_config_for_array(
        1, states, years=5, rerun=ga.rerun_spec(result(cfg0.metadata["georef"], 71.0, moved))),
        "no longer matches the initial layout")
    check(ok, f"a pilot 1 cm away raises: {msg}")

    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks",
                                                    "S3_multi_systemdesign.optigeos"))
    plants = run_checks._run_plants(project)
    cfg, _notes = ga.build_multi_system_config(plants)
    X, s = next((i, x) for i, x in enumerate(cfg.systems) if x.designs_positions)
    found = np.array(s.positions, dtype=float)
    found[0 if s.pilot_positions is None else len(s.pilot_positions):] += [0.2, -0.1]
    plants = copy.deepcopy(plants)
    plants[X]["rerun"] = ga.rerun_spec(result(cfg.georef, 106.0, found))
    cfg2, notes2 = ga.build_multi_system_config(plants)
    s2 = cfg2.systems[X]
    d = float(np.abs(s2.positions - found).max())
    check(s2.soil_depth == 106.0 and s2.length == 106.0 and d <= 1e-6
          and all(a.equals_exact(b, 0.0) for a, b in zip(s2.start_regions, s.start_regions))
          and s2.start_info["source"] == "previous result"
          and cfg2.systems[1 - X].soil_depth == cfg.systems[1 - X].soil_depth
          and any("corrected length of the previous run" in n for n in notes2),
          f"joint run: the designing plant at 106 m (its own depth), its result's positions within "
          f"{d:.1e} m in its stored cells; the other plant keeps its depth")


def main():
    run_checks._setup()
    t0 = time.perf_counter()
    backend_shapes()
    single_plant()
    consistency()
    joint()
    rerun()
    print(f"\n{len(FAILED)} failed check(s) ({time.perf_counter() - t0:.0f} s)" if FAILED
          else f"\nall checks passed ({time.perf_counter() - t0:.0f} s)")
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
