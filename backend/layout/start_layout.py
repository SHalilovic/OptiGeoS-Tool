# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Start layouts of the system design, computed before the run (batch 7, 2026-11-15).

The system design starts from a layout made in the plant configuration (a
preprocessing step) instead of one the optimizer draws itself: the start
positions go into the BHE table, and they and their cells (the convex regions
the boreholes move in, before the d_min buffer) are stored with the plant
(``config["start_layout"]``, see ``gui.core.gui_adapter``).  Three modes:

* ``"random"`` -- random points and the flow-biased CVT, the start layout the
  optimizer made itself until batch 6: :func:`compute_start_layout` gives the
  numbers of ``make_geometry(...).initialize_layout(advection, "auto",
  d_min / 2, seed)`` in the same frame;
* ``"table"`` -- the same CVT, started from the given (table) positions;
* ``"cells"`` -- the given positions kept, only their cells
  (:func:`cells_for_positions`).

A run turns the stored layout into the geometry manager the optimizers read
with :func:`geometry_from_layout` (no CVT at run time).

The cells are the Voronoi cells of the positions within the area: within the
area itself when it is one convex polygon (v2's ``GeometryManager``), else within
the convex parts of :func:`backend.layout.convex_parts.convex_parts`, every point
in the part that covers it (the larger part on a seam), so every cell is convex.
Pilot boreholes (fixed positions) come first and keep their place.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from shapely.affinity import translate
from shapely.geometry import GeometryCollection, Point, Polygon
from shapely.ops import unary_union

from ..i18n import ui_text
from .convex_parts import (NEAR_CONVEX, PartitionedGeometryManager, convex_parts, host_parts,
                           is_convex, make_geometry, polygon_parts)

__all__ = ["MODES", "StartLayout", "compute_start_layout", "cells_for_positions",
           "geometry_from_layout", "check_positions", "start_clearance"]

MODES = ("random", "table", "cells")
# a frame whose origin lies this close to the area's centroid counts as centred on it [m]
# (the optimization's own frame: the layout is then made in it, bit for bit as before)
CENTRE_TOL = 1e-6
# two positions closer than this are the same borehole [m]
DUPLICATE_TOL = 1e-6
# a fixed (pilot) point is found among the start positions within this distance [m]
FIXED_TOL = 1e-3
# share of the area the neighbour exclusion must leave (as multi_system_service._ShiftedGeometry)
EXCLUSION_KEEP = 0.05


@dataclass
class StartLayout:
    """A start layout in the caller's frame."""

    positions: np.ndarray            # (N, 2), the pilots first
    regions: list                    # N convex cells (shapely Polygons), in the order of positions
    n_fixed: int = 0                 # the first n_fixed positions are pilots
    beta: Optional[float] = None     # flow bias of the CVT [1/m]; None: no CVT (mode "cells")
    mode: str = "random"
    seed: Optional[int] = None       # the random start (mode "random"), else None
    notes: list = field(default_factory=list)
    excluded: int = 0                # neighbouring boreholes whose surroundings were cut out


def _label(names, i) -> str:
    if names is not None and i < len(names) and str(names[i]):
        return str(names[i])
    return str(i + 1)


def _cover(polygon) -> list:
    """The convex pieces the cells live in, as the geometry managers use them: the polygon
    itself when it is one convex polygon (``make_geometry`` -> v2 ``GeometryManager``),
    else its convex parts."""
    parts = polygon_parts(polygon)
    if len(parts) == 1 and is_convex(parts[0], NEAR_CONVEX):
        return [polygon if isinstance(polygon, Polygon) else parts[0]]
    return convex_parts(polygon)


def check_positions(polygon, positions, names=None, parts=None) -> list:
    """The part (index into ``parts``, default :func:`_cover`) of every position;
    ``ValueError`` naming the positions outside the area or two at the same place."""
    pts = np.asarray(positions, float).reshape(-1, 2)
    parts = _cover(polygon) if parts is None else parts
    if len(pts) > 1:
        d = np.linalg.norm(pts[:, None, :] - pts[None, :, :], axis=2)
        i, j = np.nonzero(np.triu(d < DUPLICATE_TOL, k=1))
        if len(i):
            pairs = ", ".join(f"{_label(names, a)} / {_label(names, b)}" for a, b in zip(i, j))
            raise ValueError(ui_text("Two boreholes at the same position: {pairs}.").format(pairs=pairs))
    host = host_parts(pts, parts)
    outside = [_label(names, i) for i, k in enumerate(host) if k < 0]
    if outside:
        raise ValueError(ui_text("Borehole(s) outside the available area: {names}.")
                         .format(names=", ".join(outside)))
    return host


def cells_for_positions(polygon, positions, n_fixed: int = 0, names=None) -> list:
    """The Voronoi cells of ``positions`` (pilots first, ``n_fixed`` of them) within the area.

    One convex polygon: the Voronoi cells within it (the cells v2's CVT ends on).
    Any other area: per convex part, the cells of the points the part covers (the
    larger part on a seam, the rule of ``apportion``), so every cell is convex.
    Returns one cell per position, in their order.  ``ValueError`` naming the
    boreholes (``names``, else their number) outside the area, at the same place,
    or without a cell of their own.
    """
    from optigeos_v2.src.voronoi_creator import _voronoi_cells

    pts = np.asarray(positions, float).reshape(-1, 2)
    if not len(pts):
        return []
    parts = _cover(polygon)
    host = check_positions(polygon, pts, names, parts)
    cells = [None] * len(pts)
    for k, part in enumerate(parts):
        idx = [i for i, h in enumerate(host) if h == k]
        if not idx:
            continue
        found, which = _voronoi_cells(pts[idx], part)
        which = [int(w) for w in which]
        shared = [i for i, w in zip(idx, which) if which.count(w) > 1]
        if shared:
            raise ValueError(ui_text("Borehole(s) without a cell of their own (too close to another "
                                     "borehole or to the edge of the area): {names}.")
                             .format(names=", ".join(_label(names, i) for i in shared)))
        for i, w in zip(idx, which):
            cells[i] = found[w]
    return cells


def start_clearance(d_min: float, d_neigh=None) -> float:
    """The margin [m] the CVT keeps its weighted centroids inside their cells: ``d_min / 2``
    (the buffer of a cell edge shared with a neighbour), or the minimum distance to the
    property boundary ``d_neigh`` when that is larger (the buffer of a boundary edge in
    the optimization).  ``d_neigh`` None (not given): ``d_min / 2``, the rule up to batch 8."""
    half = float(d_min) / 2.0
    if d_neigh is None:
        return half
    return max(half, float(d_neigh))


def compute_start_layout(polygon, n: int, *, pilots=None, advection=(0.0, 0.0), d_min: float,
                         mode: str = "random", table_points=None, exclude=None, d_exclude=0.0,
                         seed: int = 42, names=None, d_neigh=None) -> StartLayout:
    """The start layout of a system design in ``polygon`` (the caller's metric frame).

    ``n``: the number of boreholes, pilots included (mode "random"; at least the
    pilots).  ``pilots`` (k, 2): fixed positions, the first k of the layout.
    ``advection``: the groundwater flow vector (only its direction matters; zero:
    no flow bias).  ``d_min``: the minimum distance (the CVT keeps d_min/2 to the
    cell edges).  ``d_neigh``: the minimum distance to the property boundary (None:
    d_min/2); the CVT keeps :func:`start_clearance` to the cell edges.  ``mode``:

    * "random": random start points (``seed``) and the flow-biased CVT, the
      numbers of ``make_geometry(polygon, n, pilots).initialize_layout(advection,
      "auto", d_min / 2, seed)`` when the frame is centred on the area;
    * "table": the CVT started from ``table_points`` (the free positions; the
      count is theirs plus the pilots);
    * "cells": ``table_points`` kept, only their cells.

    The layout is made in a frame centred on the area's centroid (the CVT weights
    exp(-beta x.v) are badly conditioned far from the origin) and returned in the
    caller's frame; a frame within 1e-6 m of that centre is used as it is.
    ``exclude`` (m, 2) with ``d_exclude`` (one value, or one per point): fixed
    boreholes of neighbouring plants; in mode "random" a disc of that radius
    around each one closer than it to the area is cut out of the area first, as
    ``multi_system_service._ShiftedGeometry`` does (not when less than 5 % of the
    area would remain).  ``names`` (pilots first, then ``table_points``) only
    label the boreholes in error messages.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    if polygon is None or polygon.is_empty:
        raise ValueError(ui_text("Draw or import the available area first."))
    fixed = (np.zeros((0, 2)) if pilots is None
             else np.asarray(pilots, float).reshape(-1, 2))
    k = len(fixed)
    table = (np.zeros((0, 2)) if table_points is None
             else np.asarray(table_points, float).reshape(-1, 2))
    adv = np.asarray(advection, float).reshape(2)
    if mode == "cells" or (mode == "table" and not len(table)) or (mode == "random" and int(n) <= k):
        # positions given (or every borehole a pilot): only their cells, in the caller's frame
        pos = np.vstack([fixed, table]) if mode != "random" else fixed.copy()
        notes = []
        if mode == "random" and k:
            notes.append(ui_text("All boreholes are pilot boreholes: the layout is fixed."))
        return StartLayout(positions=pos, regions=cells_for_positions(polygon, pos, k, names),
                           n_fixed=k, beta=None, mode=mode, seed=None, notes=notes)
    c = polygon.centroid
    shift = np.array([c.x, c.y], float)
    centred = float(np.hypot(*shift)) <= CENTRE_TOL
    if centred:
        shift = np.zeros(2)
        local = polygon
    else:
        local = translate(polygon, -shift[0], -shift[1])
    notes, excluded = [], 0
    if mode == "random" and exclude is not None and len(exclude):
        ex = np.asarray(exclude, float).reshape(-1, 2)
        dex = np.broadcast_to(np.asarray(d_exclude, float), (len(ex),))
        near = [(p, float(d)) for p, d in zip(ex, dex) if d > 0 and polygon.distance(Point(p)) < d]
        if near:
            holes = unary_union([Point(p - shift).buffer(d, quad_segs=4) for p, d in near])
            cut = local.difference(holes)
            if not cut.is_empty and cut.area > EXCLUSION_KEEP * local.area:
                local = cut
                excluded = len(near)
                notes.append(ui_text("{n} borehole(s) of the neighbouring BHE systems lie closer "
                                     "than {d:g} m to the area: this part stays free.")
                             .format(n=len(near), d=max(d for _p, d in near)))
    local_fixed = fixed - shift if not centred else fixed
    if mode == "table":
        nb = k + len(table)
        check_positions(polygon, np.vstack([fixed, table]), names)
        start = table - shift if not centred else table
    else:
        nb = int(n)
        start = None
    geo = make_geometry(local, nb, fixed_points=local_fixed if k else None)
    delta = start_clearance(d_min, d_neigh)
    if start is None:
        pos = geo.initialize_layout(adv, beta="auto", delta=delta, seed=seed)
    else:
        pos = geo.initialize_layout(adv, beta="auto", delta=delta, seed=seed,
                                    start_points=start)
    pos = np.array(pos, dtype=float).reshape(-1, 2)
    regions = list(geo.regions.geoms)
    notes += [note for note in getattr(geo, "notes", []) if note not in notes]
    if not centred:
        pos = pos + shift
        regions = [translate(cell, shift[0], shift[1]) for cell in regions]
    if k:
        pos[:k] = fixed   # the pilots exactly where they were given
    return StartLayout(positions=pos, regions=regions, n_fixed=k,
                       beta=None if geo.beta is None else float(geo.beta), mode=mode,
                       seed=int(seed) if mode == "random" else None, notes=notes,
                       excluded=excluded)


def _tiles(regions, polygon, rel_tol: float = 1e-6) -> bool:
    """True when the cells cover the area (their areas add up to it)."""
    total = float(sum(cell.area for cell in regions))
    return abs(total - float(polygon.area)) <= rel_tol * max(float(polygon.area), 1e-12)


def geometry_from_layout(polygon, positions, regions=None, n_fixed: int = 0, fixed_points=None,
                         *, notes=None, beta=None, names=None):
    """The geometry manager a run uses for a given start layout (no CVT).

    ``positions`` (N, 2) in the frame of ``polygon``; ``regions``: their N cells in
    the same order (the stored ones), None: :func:`cells_for_positions`.  The pilots
    are the first ``n_fixed`` positions, or ``fixed_points`` (k, 2): each is found
    among the positions (within 1e-3 m; ``ValueError`` otherwise) and moved to
    the front with its cell, in the given order, and set exactly.  Returns v2's
    ``GeometryManager`` for one convex area (as ``make_geometry``), else a
    :class:`PartitionedGeometryManager` -- also when given cells do not cover a
    convex area (a layout made with neighbours cut out: its cells then get the
    separation of the convex-parts manager) -- with ``positions``, ``regions``
    (a GeometryCollection), ``beta`` and ``notes`` set.
    """
    from optigeos_v2.src.geometry_manager import GeometryManager

    pts = np.array(positions, dtype=float).reshape(-1, 2)
    regs = None
    if regions is not None:
        regs = list(regions.geoms) if hasattr(regions, "geoms") else list(regions)
        if len(regs) != len(pts):
            raise ValueError(f"{len(regs)} cells for {len(pts)} start positions")
    if fixed_points is not None and len(fixed_points):
        fp = np.asarray(fixed_points, float).reshape(-1, 2)
        order: list[int] = []
        for p in fp:
            d = np.linalg.norm(pts - p, axis=1)
            d[order] = np.inf
            j = int(np.argmin(d)) if len(d) else -1
            if j < 0 or not d[j] <= FIXED_TOL:
                raise ValueError(ui_text("A pilot borehole is not among the start positions."))
            order.append(j)
        perm = order + [i for i in range(len(pts)) if i not in set(order)]
        pts = pts[perm]
        pts[: len(fp)] = fp
        if regs is not None:
            regs = [regs[i] for i in perm]
        if names is not None:
            names = [names[i] for i in perm if i < len(names)]
        n_fixed = len(fp)
    else:
        n_fixed = int(n_fixed or 0)
        fp = pts[:n_fixed].copy() if n_fixed else None
    given = regs is not None
    if regs is None:
        regs = cells_for_positions(polygon, pts, n_fixed, names)
    geo = make_geometry(polygon, len(pts), fixed_points=fp)
    if isinstance(geo, GeometryManager) and given and not _tiles(regs, geo.polygon):
        geo = PartitionedGeometryManager(polygon, len(pts), fixed_points=fp)
    geo.positions = pts
    geo.regions = GeometryCollection(regs)
    geo.beta = beta
    geo.notes = list(notes or [])
    return geo
