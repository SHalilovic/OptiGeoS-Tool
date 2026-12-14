# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the soil map refined around the boreholes (batch P2, item 4): rings of
points around every borehole and a grid between them, drawn and read through a
triangulation (about 20 s, of which the S1 simulation takes about 10 s).

    python -B test/checks/soil_map_rings_check.py

1. Point set (``simulation_service.map_points``), synthetic: 3 x 3 boreholes 6 m apart and
   one 40 m away, an L-shaped area, mesh 2 m, buffer 5 m, r_b 0.076 m, budget 20 000: the
   first ring of every borehole at r_b (1e-5 m: points kept as float32) with 16 points; every ring point within
   min(2 x mesh, 0.45 x the nearest-neighbour distance) of its borehole; no grid point
   within sqrt(q) x the outermost ring of a borehole (q = exp(2π / 16)); every point in the
   map's region; at most the budget; the triangles start at their smallest index and are
   sorted by it, their centroids lie in the region, a probe in the L's notch is in no
   triangle, no triangle is smaller than 1e-9 m², every borehole centre lies in a triangle.
   A budget below twice the 16-angle rings: 8 points per ring, the rings within half of
   it; a tiny budget: no rings (``no_rings``), the meshgrid of before (no triangles).
2. Drawing and reading (Agg, no window) of an analytic field on that point set
   (``simulation_service.soil_field_of``): ``map_value_at`` is the value at a point of the
   map and the mean of the three values at a triangle's centroid (1e-12 K), None in the
   notch and outside the map, the change is the value minus ``t_soil_base``;
   ``draw_soil_map`` gives a ``TriContourSet`` whose levels span the values' min..max
   (temperature and change); a meshgrid field still gives a ``QuadContourSet`` (results
   of before batch P2).
3. Record: ``encode_soil_field`` -> JSON -> ``decode_soil_field`` (batch P3: points in
   float32 and the region, no triangles; read: triangulated again) gives the same
   triangles, the points within float32 and the values within 1e-6 K; a record of batch
   P2 (float64 points, triangles) decodes with its triangles; a meshgrid record decodes
   with ``triangles`` None; ``write_soil_field_npz`` writes the triangles.
4. S1 simulated once (as the stage checks build it): its map has triangles, the first
   ring at 0.076 m; the stage number nanmax(temp_grid) - t_soil_base lies within 0.01 K
   below 1.3131 K (a dense-ring reference) and above 1.28653 K (the 4 m grid of before);
   its stored size as batch P2 kept it and now (smaller), read back with the same triangles.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain °, ², π: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# an own data folder: the check never reads or changes the user's settings
_BASE = os.environ.get("OPTIGEOS_DATA_DIR") or os.path.join(tempfile.gettempdir(), "optigeos_checks")
os.makedirs(_BASE, exist_ok=True)
DATA_DIR = tempfile.mkdtemp(prefix="soil_map_rings_", dir=_BASE)
os.environ["OPTIGEOS_DATA_DIR"] = DATA_DIR
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

import run_checks  # noqa: E402  (S1 is read and simulated as the stage checks do)

FAILED = []
R_B = 0.076         # [m] the borehole radius of the synthetic case (S1's too)
MESH = 2.0          # [m]
PAD = 5.0           # [m]
BUDGET = 20000
NOTCH = (40.0, 40.0)        # a probe in the L's notch, outside the region
S1_DENSE = 1.3131           # [K] S1's map maximum with dense rings and a 2.5 cm search
S1_GRID = 1.28653           # [K] S1's map maximum on the 4 m grid of before (batch P1)


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def synthetic():
    """``(region, positions)``: 3 x 3 boreholes 6 m apart, one 40 m away, an L-shaped area."""
    from shapely.geometry import Polygon

    from backend.services import simulation_service as ss

    block = [(x, y) for y in (4.0, 10.0, 16.0) for x in (4.0, 10.0, 16.0)]
    positions = np.array(block + [(56.0, 10.0)])
    area = Polygon([(0, 0), (60, 0), (60, 20), (20, 20), (20, 60), (0, 60)])
    return ss.map_region(positions, [area], PAD), positions


def ring_points(points, positions):
    """The ring points of ``points`` and, for each, the index of its borehole and the distance."""
    rings = points.xy[len(points.xy) - points.rings:]
    d = np.hypot(rings[:, None, 0] - positions[None, :, 0], rings[:, None, 1] - positions[None, :, 1])
    k = np.argmin(d, axis=1)
    return rings, k, d[np.arange(len(rings)), k]


def point_set(region, positions):
    import shapely
    from matplotlib.tri import Triangulation
    from scipy.spatial import cKDTree

    from backend.services import simulation_service as ss

    inner = np.full(len(positions), R_B)
    points = ss.map_points(region, positions, inner, MESH, BUDGET)
    xy, tri = points.xy, points.triangles
    check(tri is not None and not points.no_rings and points.rings > 0,
          f"1 budget {BUDGET}: {len(xy)} points ({points.rings} on rings), "
          f"{0 if tri is None else len(tri)} triangles")
    if tri is None:
        return points
    nb = len(positions)
    d_all = np.hypot(xy[:, None, 0] - positions[None, :, 0], xy[:, None, 1] - positions[None, :, 1])
    first = [float(d_all[:, k].min()) for k in range(nb)]
    on_first = [int(np.sum(np.abs(d_all[:, k] - R_B) < 1e-5)) for k in range(nb)]
    check(all(abs(r - R_B) < 1e-5 for r in first) and on_first == [16] * nb,
          f"1 the first ring of every borehole at r_b = {R_B} m (closest points {min(first):.15f} .. "
          f"{max(first):.15f} m) with 16 points ({sorted(set(on_first))})")
    nearest = cKDTree(positions).query(positions, k=2)[0][:, 1]
    outer_max = np.minimum(ss.MAP_RING_OUTER * MESH, ss.MAP_RING_GAP * nearest)
    rings, owner, dist = ring_points(points, positions)
    r_out = np.array([dist[owner == k].max() for k in range(nb)])
    check(bool(np.all(r_out <= outer_max + 1e-5)) and bool(np.all(dist >= R_B - 1e-5)),
          f"1 every ring point between r_b and min(2 mesh, 0.45 nn) of its borehole (outermost rings "
          f"{r_out.min():.3f} .. {r_out.max():.3f} m, at most {outer_max.min():.3f} .. {outer_max.max():.3f} m)")
    grid_xy = xy[:len(xy) - points.rings]
    q = math.exp(2.0 * math.pi / 16)
    d_grid = np.hypot(grid_xy[:, None, 0] - positions[None, :, 0], grid_xy[:, None, 1] - positions[None, :, 1])
    margin = float(np.min(d_grid - math.sqrt(q) * r_out[None, :]))
    check(margin > 0.0, f"1 no grid point within sqrt(q) x the outermost ring of a borehole "
                        f"(smallest margin {margin:.3f} m, {len(grid_xy)} grid points)")
    inside = shapely.intersects_xy(region, xy[:, 0], xy[:, 1])
    check(bool(inside.all()) and len(xy) <= BUDGET,
          f"1 every point in the region ({int(inside.sum())} of {len(xy)}), at most the budget {BUDGET}")
    ordered = bool(np.all(tri[:, 0] == tri.min(axis=1))) and bool(np.all(np.diff(tri[:, 0]) >= 0))
    corners = xy[tri]
    centroids = corners.mean(axis=1)
    e1, e2 = corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]
    area = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0])
    in_region = shapely.intersects_xy(region, centroids[:, 0], centroids[:, 1])
    finder = Triangulation(xy[:, 0], xy[:, 1], tri).get_trifinder()
    notch = int(finder(*NOTCH))
    centres = finder(positions[:, 0], positions[:, 1])
    check(ordered and bool(in_region.all()) and notch == -1 and float(area.min()) >= 1e-9
          and bool(np.all(centres >= 0)),
          f"1 triangles sorted by their smallest index ({ordered}), centroids in the region "
          f"({int(in_region.sum())} of {len(tri)}), the notch {NOTCH} in none ({notch}), smallest "
          f"area {float(area.min()):.2e} m², every borehole centre in a triangle ({int(np.sum(centres >= 0))} of {nb})")

    # a budget below twice the 16-angle rings: 8 points per ring
    budget8 = 2 * points.rings - 2
    eight = ss.map_points(region, positions, inner, MESH, budget8)
    d8 = np.hypot(eight.xy[:, None, 0] - positions[None, :, 0], eight.xy[:, None, 1] - positions[None, :, 1])
    on8 = sorted({int(np.sum(np.abs(d8[:, k] - R_B) < 1e-5)) for k in range(nb)})
    check(eight.triangles is not None and on8 == [8] and 0 < eight.rings <= budget8 // 2
          and len(eight.xy) <= budget8,
          f"1 budget {budget8}: 8 points per ring ({on8}), {eight.rings} ring points (at most "
          f"{budget8 // 2}), {len(eight.xy)} points in all")
    tiny = ss.map_points(region, positions, inner, MESH, 100)
    xv, yv, inside_grid = tiny.grid
    check(tiny.no_rings and tiny.triangles is None and tiny.rings == 0 and xv.ndim == 2
          and len(tiny.xy) == int(inside_grid.sum()) <= 100,
          f"1 budget 100: no rings ({tiny.no_rings}), the meshgrid {xv.shape} with "
          f"{int(inside_grid.sum())} points inside, no triangles")
    return points


def analytic(xy):
    """A smooth field [°C] with a bump at the block of boreholes."""
    x, y = xy[:, 0], xy[:, 1]
    return 11.0 + 0.02 * x - 0.015 * y + 1.5 * np.exp(-((x - 10.0) ** 2 + (y - 10.0) ** 2) / 40.0)


def drawing(points, positions):
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.contour import QuadContourSet
    from matplotlib.figure import Figure
    from matplotlib.tri import TriContourSet

    from backend.services import simulation_service as ss
    from gui.core import plots

    base = 11.5
    field = ss.soil_field_of(points, analytic(points.xy), positions=positions,
                             t_soil_base=base, depth_model={})
    values = np.asarray(field.temp_grid)
    tri = points.triangles
    # vertices of triangles of the grid and of the rings (the rows are sorted by their
    # smallest index, the ring points come last)
    nodes = np.unique(tri[[0, len(tri) // 3, len(tri) // 2, -1]].ravel())
    errors = [abs(plots.map_value_at(field, *points.xy[i]) - values[i]) for i in nodes]
    check(max(errors) < 1e-12, f"2 map_value_at at {len(nodes)} points of the map is their value "
                               f"(largest error {max(errors):.1e} K)")
    picks = [0, len(tri) // 4, len(tri) // 2, len(tri) - 1]
    errors = []
    for t in picks:
        cx, cy = points.xy[tri[t]].mean(axis=0)
        errors.append(abs(plots.map_value_at(field, cx, cy) - values[tri[t]].mean()))
    check(max(errors) < 1e-12, f"2 map_value_at at {len(picks)} triangle centroids is the mean of "
                               f"the three values (largest error {max(errors):.1e} K)")
    cx, cy = points.xy[tri[picks[1]]].mean(axis=0)
    change = plots.map_value_at(field, cx, cy, quantity=plots.CHANGE)
    check(change is not None and abs(change - (values[tri[picks[1]]].mean() - base)) < 1e-12,
          f"2 quantity 'change': the value minus t_soil_base ({change:+.6f} K)")
    outside = [plots.map_value_at(field, *p) for p in (NOTCH, (-100.0, -100.0), (1e6, 1e6))]
    check(outside == [None, None, None], f"2 in the notch and outside the map: None ({outside})")

    def draw(soil_field, quantity):
        fig = Figure(figsize=(9.0, 5.0), dpi=100)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        contours = plots.draw_soil_map(fig, ax, soil_field, texts={"temperature": "T"},
                                       quantity=quantity)
        fig.canvas.draw()
        return contours

    for quantity, shown in ((plots.TEMPERATURE, values), (plots.CHANGE, values - base)):
        contours = draw(field, quantity)
        levels = np.asarray(contours.levels)
        low, high = float(shown.min()), float(shown.max())
        check(isinstance(contours, TriContourSet) and levels[0] <= low and levels[-1] >= high,
              f"2 draw_soil_map ({quantity}): a {type(contours).__name__}, levels "
              f"{levels[0]:+.3f} .. {levels[-1]:+.3f} span {low:+.3f} .. {high:+.3f}")
    xv, yv, inside = points.grid
    grid_field = ss.soil_field_of(
        ss.MapPoints(xy=np.column_stack([xv[inside], yv[inside]]), triangles=None, grid=points.grid,
                     coarsity=points.coarsity),
        analytic(np.column_stack([xv[inside], yv[inside]])),
        positions=positions, t_soil_base=base, depth_model={})
    contours = draw(grid_field, plots.TEMPERATURE)
    check(isinstance(contours, QuadContourSet) and not isinstance(contours, TriContourSet)
          and plots.map_triangulation(grid_field) is None,
          f"2 a meshgrid field {np.shape(grid_field.temp_grid)}: a {type(contours).__name__} (as before)")
    return field, grid_field


def p2_record(field):
    """``field`` as batch P2 stored it: float64 points and the triangles."""
    from backend.io import result_record as rr

    enc = rr.encode_soil_field(field)
    enc.pop("region", None)
    enc.pop("xy", None)
    enc["dt"] = rr.pack(np.asarray(field.temp_grid, dtype=float) - float(field.t_soil_base), "f4")
    enc["points"] = rr.pack(np.column_stack([np.ravel(field.xv), np.ravel(field.yv)]), "f8")
    enc["triangles"] = rr.pack(rr._triangle_steps(field.triangles), "i4")  # noqa: SLF001
    return enc


def record(field, grid_field):
    from backend.io import result_record as rr
    from backend.services import simulation_service as ss

    enc = json.loads(json.dumps(rr.encode_soil_field(field)))
    back = rr.decode_soil_field(enc)
    # batch P3: the points in float32 and the region, no triangles; read: triangulated again
    moved = float(max(np.max(np.abs(back.xv - field.xv)), np.max(np.abs(back.yv - field.yv))))
    same_tri = back.triangles is not None and np.array_equal(back.triangles, field.triangles)
    err = float(np.max(np.abs(back.temp_grid - field.temp_grid)))
    size = len(json.dumps(enc))
    exact = np.array_equal(back.xv, np.float32(field.xv)) and np.array_equal(
        rr.unpack(enc["dt"]),
        np.float32(np.asarray(field.temp_grid) - float(field.t_soil_base)).astype(float))
    check("triangles" not in enc and "points" not in enc and enc["xy"]["codec"] == "delta"
          and "region" in enc and moved < 1e-4 and same_tri and err < 1e-6 and exact,
          f"3 record round trip: no triangles stored, points float32 (moved {moved:.1e} m), "
          f"float32 bits exact after the delta codec ({exact}), "
          f"triangles equal ({same_tri}), values within {err:.1e} K ({size / 1024:.0f} KB of "
          f"JSON, {len(field.xv)} points)")
    old = p2_record(field)
    back = rr.decode_soil_field(json.loads(json.dumps(old)))
    again = rr.encode_soil_field(back)
    check(np.array_equal(back.xv, field.xv) and np.array_equal(back.triangles, field.triangles)
          and "triangles" in again and again["points"]["dtype"] == "f8",
          "3 a record of batch P2 (float64 points, triangles) decodes with its triangles and is "
          "written so again")
    enc = json.loads(json.dumps(rr.encode_soil_field(grid_field)))
    back = rr.decode_soil_field(enc)
    check(back.triangles is None and "triangles" not in enc and np.shape(back.xv) == np.shape(grid_field.xv),
          f"3 a meshgrid record decodes as before: triangles None, grid {np.shape(back.xv)}")
    path = os.path.join(DATA_DIR, "soil_field.npz")
    ss.write_soil_field_npz(field, path)
    with np.load(path) as npz:
        written = "triangles" in npz.files and np.array_equal(npz["triangles"], field.triangles)
    check(written, "3 write_soil_field_npz writes the triangles")


def s1():
    from backend.adapters import params_builder
    from backend.services import simulation_service as ss
    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter

    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    states = run_checks._plant_states(project, "1")
    start, years, operate, plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants)
    started = time.perf_counter()
    result = run_simulation(cfg)
    print(f"      S1 simulated in {time.perf_counter() - started:.1f} s", flush=True)
    sf = result.soil_field
    flat = params_builder.flatten_parameters(cfg.parameters)
    r_b = ss.map_inner_radius(flat)
    positions = np.asarray(sf.positions, dtype=float).reshape(-1, 2)
    xy = np.column_stack([np.ravel(sf.xv), np.ravel(sf.yv)])
    closest = [float(np.min(np.hypot(xy[:, 0] - p[0], xy[:, 1] - p[1]))) for p in positions]
    check(sf.triangles is not None and abs(r_b - R_B) < 1e-12
          and max(abs(c - R_B) for c in closest) < 1e-5,
          f"4 S1's map: {len(xy)} points, {0 if sf.triangles is None else len(sf.triangles)} "
          f"triangles, the first ring at {min(closest):.6f} .. {max(closest):.6f} m (r_b {r_b} m)")
    number = float(np.nanmax(sf.temp_grid) - sf.t_soil_base)
    check(S1_DENSE - 0.01 <= number <= S1_DENSE and number > S1_GRID,
          f"4 S1 soil_dT_max_K {number!r} K: within 0.01 K below {S1_DENSE} K, above {S1_GRID} K")
    # the stored size of S1's map: batch P2 (float64 points, triangles) and now (batch P3)
    from backend.io import result_record as rr

    before = len(json.dumps(p2_record(sf)))
    enc = rr.encode_soil_field(sf)
    after = len(json.dumps(enc))
    started = time.perf_counter()
    back = rr.decode_soil_field(json.loads(json.dumps(enc)))
    took = time.perf_counter() - started
    check(after < before and back.triangles is not None
          and np.array_equal(back.triangles, sf.triangles),
          f"4 S1's stored map: {before / 1024:.1f} KB (batch P2) -> {after / 1024:.1f} KB of JSON, "
          f"read and triangulated again in {took:.2f} s, the same triangles")


def main():
    app = run_checks._setup()
    started = time.perf_counter()
    region, positions = synthetic()
    points = point_set(region, positions)
    if points.triangles is not None:
        field, grid_field = drawing(points, positions)
        record(field, grid_field)
    s1()
    print(f"      {time.perf_counter() - started:.0f} s in all", flush=True)
    del app
    shutil.rmtree(DATA_DIR, ignore_errors=True)
    if FAILED:
        print(f"\n{len(FAILED)} check(s) failed.")
        return 1
    print("\nall checks passed.")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
