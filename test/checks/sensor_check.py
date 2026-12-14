# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless checks of the soil sensor placement (no window, a few seconds).

    python test/checks/sensor_check.py

``backend.layout.sensors`` on shapes in metres: the uniform sensors are the
runs' own (``boundary_sensors``); downstream sensors on a rectangle (flow east,
north and diagonal; spread 0 = the exit point in the middle of the downstream
side; every kept point inside the cone and on the boundary; the point count of
a 15° cone), several parts (one cone each), a concave part whose centre lies
outside it (a flow that never leaves it gives no sensor), holes ignored, and
``snap_to_border``.  Then the round trip of the plant configuration
(``gui.core.gui_adapter``): "Set sensor locations" with 10 m on the area of the
``S2_length`` stage-check project, saved as lat/lon and mapped into the frames of
the simulation, the optimization and a joint run, gives the sensors those runs
place themselves (within 1 mm).  Exit code 1 on a failed check.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile

import numpy as np
from shapely.geometry import MultiPolygon, Point, Polygon, box

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
# the lines contain °, ≥, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))

from backend.layout import sensors  # noqa: E402
from backend.layout.convex_parts import boundary_sensors  # noqa: E402

FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


def angles(points, apex, direction):
    """Angle [°] between (point - apex) and the flow direction."""
    d = np.asarray(direction, float) / np.hypot(*direction)
    v = np.asarray(points, float) - apex
    return np.degrees(np.arctan2(np.abs(v[:, 0] * d[1] - v[:, 1] * d[0]), v @ d))


def on_border(points, area):
    border = area.exterior if isinstance(area, Polygon) else area.boundary
    return max(border.distance(Point(p)) for p in points) < 1e-9


def check_generator():
    rect = box(0.0, 0.0, 100.0, 40.0)        # centre (50, 20)
    apex = np.array([50.0, 20.0])

    uniform = sensors.uniform_sensors(rect, 10.0)
    check(np.array_equal(uniform, boundary_sensors(rect, 10.0)) and len(uniform) == 28,
          f"uniform = boundary_sensors (28 points every 10 m), got {len(uniform)}")

    for direction, exit_point in (((1, 0), (100, 20)), ((0, 1), (50, 40)),
                                  ((1, 1), (70, 40)), ((-1, 0), (0, 20))):
        pts = sensors.downstream_sensors(rect, 2.0, direction, 0.0)
        check(len(pts) == 1 and np.allclose(pts[0], exit_point),
              f"spread 0, flow {direction}: only the exit point {exit_point}, got {pts.tolist()}")

    pts = sensors.downstream_sensors(rect, 2.0, (1, 0), 15.0)
    # the east side within 50·tan 15° = 13.4 m of y = 20, every 2 m from the exit point
    check(len(pts) == 13 and np.allclose(pts[:, 0], 100.0),
          f"15° cone east: 13 points on the east side, got {len(pts)}")
    check(any(np.allclose(p, (100, 20)) for p in pts), "15° cone: the exit point is kept")
    check(angles(pts, apex, (1, 0)).max() <= 15.0 + 1e-9, "15° cone: every point inside it")
    check(on_border(pts, rect), "15° cone: every point on the boundary")

    pts = sensors.downstream_sensors(rect, 5.0, (1, 0), 45.0)
    a = angles(pts, apex, (1, 0))
    top = pts[np.isclose(pts[:, 1], 40.0)]
    check(a.max() <= 45.0 + 1e-9 and len(top) and top[:, 0].min() >= 70.0 - 1e-9,
          "45° cone east: also the corners of the long sides (x ≥ 70), nothing outside")
    spaced = np.sort(pts[np.isclose(pts[:, 0], 100.0)][:, 1])
    check(np.allclose(np.diff(spaced), 5.0), "45° cone: points every 5 m along the boundary")

    # a spread of 90° or more keeps the upstream half out only by the angle
    pts = sensors.downstream_sensors(rect, 10.0, (1, 0), 90.0)
    check(angles(pts, apex, (1, 0)).max() <= 90.0 + 1e-9 and pts[:, 0].min() >= 50.0 - 1e-9,
          "90° cone east: only the half east of the centre")

    # several parts: one cone (one exit point) each
    two = MultiPolygon([rect, box(200.0, 0.0, 300.0, 40.0)])
    pts = sensors.downstream_sensors(two, 2.0, (1, 0), 0.0)
    check(len(pts) == 2 and {tuple(np.round(p, 9)) for p in pts} == {(100.0, 20.0), (300.0, 20.0)},
          f"two parts, spread 0: one exit point each, got {pts.tolist()}")

    # a U open to the north: its centre (30, 27.1) lies in the notch, outside the area
    u_shape = Polygon([(0, 0), (60, 0), (60, 60), (40, 60), (40, 20), (20, 20), (20, 60),
                       (0, 60)])
    pts = sensors.downstream_sensors(u_shape, 2.0, (0, -1), 0.0)
    check(len(pts) == 1 and np.allclose(pts[0], (30, 0)),
          f"U shape, flow south: the farthest crossing (30, 0), got {pts.tolist()}")
    pts = sensors.downstream_sensors(u_shape, 2.0, (0, 1), 15.0)
    check(len(pts) == 0, "U shape, flow north out of the notch: no sensor (the GUI falls back)")

    # holes are not property lines: the cone of the filled part, no sensor on the hole
    holed = Polygon(rect.exterior.coords, [[(40, 10), (60, 10), (60, 30), (40, 30)]])
    pts = sensors.downstream_sensors(holed, 2.0, (1, 0), 15.0)
    check(np.allclose(pts, sensors.downstream_sensors(rect, 2.0, (1, 0), 15.0)),
          "a hole changes nothing (cone of the filled part)")
    check(np.array_equal(sensors.uniform_sensors(holed, 10.0), uniform),
          "uniform sensors ignore the hole")

    snapped = sensors.snap_to_border([(50, 21), (120, 20), (-5, -5), (59, 22)], holed)
    check(np.allclose(snapped, [(50, 40), (100, 20), (0, 0), (59, 40)]),
          f"snap_to_border: nearest exterior point (not the hole), got {snapped.tolist()}")


def _s2_states():
    """The plant of the S2_length stage-check project (configuration only)."""
    path = os.path.join(ROOT, "test", "stage_checks", "S2_length.optigeos")
    with open(path, encoding="utf-8") as f:
        project = json.load(f)
    return {"config": project["arrays"]["1"]["config"]}


def check_round_trip():
    from gui.core import geo
    from gui.core import gui_adapter as ga

    states = _s2_states()
    points, mode = ga.place_sensor_points(states, ga.SENSOR_SPACING)
    saved = {"config": {**states["config"], "sensors": {"mode": mode, "points": points}}}
    lonlat = ga.sensor_lonlat(saved)
    check(mode == "uniform" and len(points) == 56,
          f"Set 10 m on S2: 56 uniform points ({len(points)})")

    def deviation(polygon, to_metric):
        auto = boundary_sensors(polygon, ga.SENSOR_SPACING)
        mine = to_metric(lonlat)
        return float(np.abs(auto - mine).max()) if auto.shape == mine.shape else np.inf

    polygon, _note, to_metric, _georef = ga._area_metric(states, 1)
    dev = deviation(polygon, to_metric)
    check(dev < 1e-3, f"optimization frame: saved = automatic sensors (max {dev:.1e} m)")

    table = np.asarray(ga._table_lonlat(states), dtype=float)
    positions, to_metric, _georef = ga._lonlat_frame(table)
    polygon, _note = ga._area_in_positions_frame(states, positions)
    dev = deviation(polygon, to_metric)
    check(dev < 1e-3, f"simulation frame: saved = automatic sensors (max {dev:.1e} m)")

    to_metric, _georef = ga._common_frame([{"states": states}])
    dev = deviation(ga._to_frame(ga._area_lonlat(states), to_metric), to_metric)
    check(dev < 1e-3, f"joint frame: saved = automatic sensors (max {dev:.1e} m)")

    status = ga.sensor_status(saved)
    check(status["count"] == 56 and status["stale"], "no area_key saved: shown as stale")
    saved["config"]["sensors"]["area_key"] = geo.area_key(geo.area_parts(states["config"]))
    check(not ga.sensor_status(saved)["stale"], "the area's own key: not stale")

    north, mode = ga.place_sensor_points(states, 2.0, True, 90.0, 15.0)
    check(mode == "downstream" and 0 < len(north) < len(points),
          f"downstream 2 m ±15° to the north: {len(north)} points")
    snapped = ga.snap_sensor_points(states, [[p[0] + 1e-5, p[1] - 1e-5] for p in north])
    polygon, _note, to_metric, _georef = ga._area_metric(states, 1)
    xy = to_metric([[lon, lat] for lat, lon in snapped])
    dev = max(polygon.exterior.distance(Point(p)) for p in xy)
    check(dev < 2e-4, f"snap_sensor_points: moved points back on the boundary ({dev:.1e} m)")


def main():
    check_generator()
    check_round_trip()
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
