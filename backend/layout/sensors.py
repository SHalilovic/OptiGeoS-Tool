# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Soil sensors on the property boundary: the points where the soil limit is checked.

The property boundary is the exterior of every part of the available area (holes
are not property lines).  Everything works in one metric frame (x = east,
y = north, metres), the frame of the run that uses the sensors.

- :func:`uniform_sensors` -- every ``spacing`` m along each exterior, from its
  first vertex: the automatic sensors of every run
  (:func:`~backend.layout.convex_parts.boundary_sensors`).
- :func:`downstream_sensors` -- under groundwater flow, the part of each
  exterior inside a cone around the flow direction: the apex is the centroid
  of the part with its holes filled, the axis points where the water flows to.
  The point where the axis leaves the part (the exit point) is always kept;
  further points lie every ``spacing`` m along the exterior from it and are
  kept when their direction from the apex is within ``spread_deg`` of the
  flow.  A spread of 0 keeps only the exit point.
- :func:`snap_to_border` -- moves points onto the nearest exterior (sensors
  placed by hand).
"""
from __future__ import annotations

import numpy as np
import shapely
from shapely.geometry import LineString, MultiLineString, Polygon

from .convex_parts import boundary_sensors, polygon_parts

__all__ = ["uniform_sensors", "downstream_sensors", "snap_to_border"]

# the angle tolerance of the cone [°]: a point on its edge is kept
_ANGLE_TOL = 1e-9


def uniform_sensors(area, spacing: float) -> np.ndarray:
    """(N, 2) sensors every ``spacing`` m on the exterior of every part of ``area``."""
    return boundary_sensors(area, spacing)


def _unit(direction_xy) -> np.ndarray:
    d = np.asarray(direction_xy, dtype=float).reshape(2)
    norm = float(np.hypot(d[0], d[1]))
    if not np.isfinite(norm) or norm == 0.0:
        raise ValueError("the flow direction must be a non-zero vector")
    return d / norm


def _exit_position(ring, apex: np.ndarray, d: np.ndarray):
    """Arc position on ``ring`` of its farthest crossing with the ray apex + t·d (t > 0),
    None when the ray misses the ring."""
    minx, miny, maxx, maxy = ring.bounds
    corners = np.array([[minx, miny], [minx, maxy], [maxx, miny], [maxx, maxy]])
    reach = 2.0 * float(np.hypot(*(corners - apex).T).max()) + 1.0
    hit = LineString([apex, apex + reach * d]).intersection(ring)
    pts = shapely.get_coordinates(hit)
    if not len(pts):
        return None
    t = (pts - apex) @ d
    ahead = t > 1e-9 * reach
    if not ahead.any():
        return None
    far = pts[ahead][int(np.argmax(t[ahead]))]
    return float(ring.project(shapely.Point(far)))


def downstream_sensors(area, spacing: float, direction_xy, spread_deg: float = 15.0) -> np.ndarray:
    """(N, 2) sensors on the downstream part of every exterior of ``area`` (see the module notes).

    ``direction_xy``: the direction the groundwater flows to (any length);
    ``spread_deg``: the half-angle of the cone [°].  A part whose axis does not
    reach its exterior gives no sensor; (0, 2) when no part gives one.
    """
    if not spacing > 0:
        raise ValueError("the sensor spacing must be positive")
    d = _unit(direction_xy)
    spread = max(0.0, float(spread_deg))
    out = []
    for part in polygon_parts(area):
        filled = Polygon(part.exterior)        # holes are not property lines
        ring = filled.exterior
        apex = np.asarray(filled.centroid.coords[0], dtype=float)
        s0 = _exit_position(ring, apex, d)
        if s0 is None:
            continue
        if spread == 0.0:
            out.append(shapely.get_coordinates(ring.interpolate(s0)))
            continue
        length = float(ring.length)
        k_max = int(np.floor(0.5 * length / spacing))
        ks = np.arange(-k_max, k_max + 1)
        if k_max and abs(2.0 * k_max * spacing - length) <= 1e-9 * length:
            ks = ks[1:]                        # -k_max and k_max meet opposite the exit point
        pts = shapely.get_coordinates(
            shapely.line_interpolate_point(ring, np.mod(s0 + ks * spacing, length)))
        v = pts - apex
        angle = np.degrees(np.arctan2(np.abs(v[:, 0] * d[1] - v[:, 1] * d[0]), v @ d))
        keep = (angle <= spread + _ANGLE_TOL) | (ks == 0)
        out.append(pts[keep])
    out = [p for p in out if len(p)]
    return np.vstack(out) if out else np.zeros((0, 2))


def snap_to_border(points, area) -> np.ndarray:
    """``points`` (N, 2) moved onto the nearest exterior of ``area`` (holes are not property
    lines); unchanged when ``area`` has no part."""
    xy = np.asarray(points, dtype=float).reshape(-1, 2)
    rings = [p.exterior.coords for p in polygon_parts(area)]
    if not rings or not len(xy):
        return xy.copy()
    lines = shapely.shortest_line(shapely.points(xy), MultiLineString(rings))
    return shapely.get_coordinates(lines).reshape(-1, 2, 2)[:, 1].copy()
