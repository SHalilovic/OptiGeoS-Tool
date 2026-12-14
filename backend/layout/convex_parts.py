# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Convex decomposition of an available area and borehole cells that respect d_min.

The v2 system design keeps every borehole in its buffered Voronoi cell.  Those
cell constraints are linear only for convex cells, and a Voronoi cell clipped
to a concave area, an area with a hole or one of several parts can be
non-convex (the start layout can then collapse or leave the area, and the
constraint region can lie outside the cell).  The remedy:

1. :func:`convex_parts` -- split the area into convex parts: an exact
   constrained Delaunay triangulation of every polygon part (holes included),
   then a Hertel-Mehlhorn merge (two pieces merge when they share an edge and
   their union stays convex; at most four times the optimal number of parts).
2. :func:`apportion` -- distribute the boreholes over the parts (largest
   remainder on the part areas; pilots first, parts too narrow for a borehole
   get none).
3. A CVT per part (:class:`PartitionedGeometryManager`): every Voronoi cell of a
   convex part is convex and inside the area.
4. The buffered cells are built over the whole area, so a seam between two
   parts is an internal edge (d_min/2 on each side).  Where two boreholes
   could still come closer than d_min -- across a narrow notch, a thin hole,
   between parts or between neighbouring plots -- :func:`separate_close_cells`
   adds a separating half-plane to both cells, and :func:`keep_off_points` cuts
   cells away from fixed boreholes (pilots, simulated plants).
"""
from __future__ import annotations

import numpy as np
import shapely
from shapely.geometry import GeometryCollection, Point, Polygon
from shapely.strtree import STRtree

from ..i18n import ui_text

# a hull deficit below this share of the area counts as convex (a vertex on an edge, the
# curvature of a parallel after the UTM projection, digitising noise)
NEAR_CONVEX = 1e-4
# vertices closer than this to the line of their neighbours are dropped before splitting [m]
SIMPLIFY_TOL = 0.01

__all__ = [
    "polygon_parts", "is_convex", "convex_parts", "apportion", "host_parts", "boundary_sensors",
    "keep_off_points", "separate_close_cells", "cells_to_halfplanes", "PartitionedGeometryManager",
    "make_geometry",
]

_REL_TOL = 1e-9


def polygon_parts(area) -> list[Polygon]:
    """The polygon parts of a (Multi)Polygon / collection, valid, 2D, largest first."""
    if area is None:
        return []
    g = shapely.make_valid(shapely.force_2d(area))
    parts = []
    stack = [g]
    while stack:
        geom = stack.pop()
        if isinstance(geom, Polygon):
            if not geom.is_empty and geom.area > 0.0:
                parts.append(shapely.remove_repeated_points(geom))
        elif hasattr(geom, "geoms"):
            stack.extend(geom.geoms)
    return sorted(parts, key=lambda p: -p.area)


def is_convex(poly: Polygon, rel_tol: float = 1e-7) -> bool:
    """Polygon without holes whose area equals its convex hull's (relative tolerance)."""
    if not isinstance(poly, Polygon) or poly.is_empty or len(poly.interiors):
        return False
    hull = poly.convex_hull.area
    return hull - poly.area <= rel_tol * max(hull, 1e-12)


def _shared_length(a: Polygon, b: Polygon) -> float:
    inter = a.boundary.intersection(b.boundary)
    return float(inter.length) if not inter.is_empty else 0.0


def convex_parts(area, *, min_area: float = 1e-6) -> list[Polygon]:
    """Exact cover of ``area`` by convex polygons (Hertel-Mehlhorn on a constrained triangulation).

    A convex single polygon is returned as it is.  Every part is a simple
    convex polygon; the union of the parts is the area (up to rounding).
    """
    out: list[Polygon] = []
    for poly in polygon_parts(area):
        if is_convex(poly, NEAR_CONVEX):
            out.append(poly)
            continue
        # near-collinear vertices would leave slivers no borehole cell survives
        simple = shapely.simplify(poly, SIMPLIFY_TOL, preserve_topology=True)
        if isinstance(simple, Polygon) and not simple.is_empty and simple.is_valid:
            poly = simple
        tris = [t for t in shapely.get_parts(shapely.constrained_delaunay_triangles(poly))
                if t.area > min_area * 1e-3]
        pieces = list(tris)
        merged = True
        while merged:
            merged = False
            tree = STRtree(pieces)
            # candidate pairs by the longest shared edge first (fewer slivers)
            pairs = []
            for i, a in enumerate(pieces):
                for j in tree.query(a, predicate="intersects"):
                    j = int(j)
                    if j <= i:
                        continue
                    length = _shared_length(a, pieces[j])
                    if length > 1e-9:
                        pairs.append((length, i, j))
            used = set()
            new_pieces = []
            for length, i, j in sorted(pairs, reverse=True):
                if i in used or j in used:
                    continue
                union = shapely.union(pieces[i], pieces[j])
                if isinstance(union, Polygon) and is_convex(union):
                    union = shapely.remove_repeated_points(shapely.normalize(union))
                    new_pieces.append(union)
                    used.update((i, j))
                    merged = True
            new_pieces += [p for k, p in enumerate(pieces) if k not in used]
            pieces = new_pieces
        out.extend(p for p in pieces if p.area > min_area)
    return sorted(out, key=lambda p: -p.area)


def apportion(n: int, parts: list[Polygon], *, clearance: float = 0.0,
              pilots: np.ndarray | None = None) -> tuple[list[int], list[list[int]]]:
    """``(boreholes per part, pilot indices per part)`` for ``n`` boreholes in total.

    Largest remainder on the part areas.  Every pilot belongs to the part that
    covers it (the larger part on a seam) and counts towards that part's share.
    A part whose interior shrinks to nothing at ``clearance`` gets no free
    borehole.
    """
    k = len(parts)
    pilot_of: list[list[int]] = [[] for _ in range(k)]
    if pilots is not None:
        for i, p in enumerate(np.asarray(pilots, float).reshape(-1, 2)):
            pt = Point(p)
            hosts = [j for j, part in enumerate(parts) if part.buffer(1e-6).covers(pt)]
            if not hosts:  # outside every part: the nearest
                hosts = [int(np.argmin([part.distance(pt) for part in parts]))]
            pilot_of[max(hosts, key=lambda j: parts[j].area)].append(i)
    usable = [part.area if (clearance <= 0.0 or not part.buffer(-clearance).is_empty) else 0.0
              for part in parts]
    n_free = n - sum(len(p) for p in pilot_of)
    if n_free < 0:
        raise ValueError("more pilot boreholes than boreholes")
    total = sum(usable)
    if total <= 0.0:
        if n_free:
            raise ValueError(ui_text("The available area is too narrow for a borehole at this clearance."))
        return [len(p) for p in pilot_of], pilot_of
    # free boreholes by largest remainder on the usable area, after the pilots
    target = np.array([n * a / total for a in usable])
    free = np.maximum(target - np.array([len(p) for p in pilot_of]), 0.0)
    if free.sum() > 0:
        free = free * (n_free / free.sum())
    base = np.floor(free).astype(int)
    rest = n_free - int(base.sum())
    order = np.argsort(-(free - base))
    for j in order[:rest]:
        base[j] += 1
    base = np.where(np.array(usable) > 0.0, base, 0)
    short = n_free - int(base.sum())
    if short > 0:  # parts without usable area dropped their share: give it to the largest
        base[int(np.argmax(usable))] += short
    return [int(b) + len(p) for b, p in zip(base, pilot_of)], pilot_of


def host_parts(points, parts: list[Polygon], *, nearest: bool = False) -> list[int]:
    """The part each point belongs to: the part that covers it (within 1e-6 m), the
    larger part on a seam -- the rule :func:`apportion` uses for pilots.  A point outside
    every part gets the nearest part with ``nearest``, else -1."""
    out = []
    for p in np.asarray(points, float).reshape(-1, 2):
        pt = Point(p)
        hosts = [j for j, part in enumerate(parts) if part.buffer(1e-6).covers(pt)]
        if not hosts:
            if not nearest or not parts:
                out.append(-1)
                continue
            hosts = [int(np.argmin([part.distance(pt) for part in parts]))]
        out.append(max(hosts, key=lambda j: parts[j].area))
    return out


def boundary_sensors(area, spacing: float) -> np.ndarray:
    """Soil sensors on the exterior of every part (holes are not property lines)."""
    from optigeos_v2.src.voronoi_creator import discretize_polygon_exterior

    pts = [np.asarray(discretize_polygon_exterior(Polygon(p.exterior), spacing=spacing), float).reshape(-1, 2)
           for p in polygon_parts(area)]
    pts = [p for p in pts if len(p)]
    return np.vstack(pts) if pts else np.zeros((0, 2))


# ---------------------------------------------------------------------------
# cells: half-plane cuts that keep d_min where the Voronoi buffer cannot
# ---------------------------------------------------------------------------
def cells_to_halfplanes(cell: Polygon) -> np.ndarray:
    """(M, 3) rows [a, b, c] with a*x + b*y + c <= 0 of a convex polygon (unit normals)."""
    from optigeos_v2.src.voronoi_creator import _mixed_buffer_halfspaces

    return _mixed_buffer_halfspaces(cell, cell, 0.0, 0.0, 1e-9)


def _cut(cell: Polygon, rows: list) -> Polygon:
    from optigeos_v2.src.voronoi_creator import _polygon_from_halfspaces

    if not rows:
        return cell
    return _polygon_from_halfspaces(np.vstack([cells_to_halfplanes(cell), rows]))


def keep_off_points(cells, starts, points, d: float, tol: float = 1e-9):
    """Cut every cell that comes closer than ``d`` to a fixed point by n.(x - p) >= d.

    ``n`` is the unit vector from the point to the cell's start position.
    Returns ``(cells, any cut)``; raises when a cell disappears.
    """
    points = np.asarray(points, float).reshape(-1, 2)
    out, cut = [], False
    for cell, start in zip(cells, np.asarray(starts, float).reshape(-1, 2)):
        rows = []
        for p in points:
            if cell.distance(Point(p)) >= d - tol:
                continue
            n = start - p
            norm = float(np.linalg.norm(n))
            if norm < 1e-12:
                raise ValueError("A borehole starts on a fixed borehole.")
            n = n / norm
            rows.append([-n[0], -n[1], float(n @ p) + d])
        if rows:
            cell = _cut(cell, rows)
            if cell.is_empty:
                raise ValueError("A borehole cell disappeared next to a fixed borehole "
                                 "(the minimum distance cannot be kept).")
            cut = True
        out.append(cell)
    return out, cut


def separate_close_cells(cells, starts, d, tol: float = 1e-9, max_rounds: int = 3):
    """Separate every pair of cells closer than ``d`` by parallel half-planes d apart.

    ``d`` is one distance, or one per cell (a pair then needs the larger of its
    two values).  For cells i, j with start points s_i, s_j:
    n = (s_j - s_i)/|s_j - s_i|, m = (s_i + s_j)/2; cell i gets
    n.(x - m) <= -d/2, cell j n.(x - m) >= d/2.  Inside a convex area the
    Voronoi buffer already keeps d; this catches pairs across a notch, a hole,
    separate parts or neighbouring plots.
    Returns ``(cells, number of separated pairs)``.
    """
    cells = list(cells)
    starts = np.asarray(starts, float).reshape(-1, 2)
    d_of = np.broadcast_to(np.asarray(d, float), (len(cells),))
    reach = float(d_of.max()) if len(cells) else 0.0
    total = 0
    for _ in range(max_rounds):
        tree = STRtree(cells)
        pairs = set()
        for i, c in enumerate(cells):
            for j in tree.query(c, predicate="dwithin", distance=reach - tol):
                j = int(j)
                need = max(d_of[i], d_of[j])
                if j > i and cells[i].distance(cells[j]) < need - tol:
                    pairs.add((i, j))
        if not pairs:
            break
        rows: dict[int, list] = {}
        for i, j in sorted(pairs):
            need = float(max(d_of[i], d_of[j]))
            v = starts[j] - starts[i]
            norm = float(np.linalg.norm(v))
            if norm < 1e-12:
                raise ValueError("Two boreholes start at the same position.")
            n = v / norm
            m = 0.5 * (starts[i] + starts[j])
            # i: n.x - (n.m - d/2) <= 0 ; j: -n.x + (n.m + d/2) <= 0
            rows.setdefault(i, []).append([n[0], n[1], -(float(n @ m) - need / 2)])
            rows.setdefault(j, []).append([-n[0], -n[1], float(n @ m) + need / 2])
        for k, extra in rows.items():
            cut = _cut(cells[k], extra)
            if cut.is_empty:
                raise ValueError("A borehole cell disappeared while keeping the minimum distance "
                                 "to a neighbouring borehole (too many boreholes for the area?).")
            cells[k] = cut
        total += len(pairs)
    return cells, total


# ---------------------------------------------------------------------------
class PartitionedGeometryManager:
    """``GeometryManager`` for any available area (concave, holes, several parts).

    Same interface the optimizers use: ``positions``, ``regions`` (cells, the
    fixed points first), ``fixed_points``, ``n_fixed``, ``beta``,
    ``initialize_layout(...)``, ``get_spatial_constraints(...)``.
    """

    def __init__(self, polygon, Nb: int, fixed_points=None):
        self.polygon = polygon
        self.Nb = int(Nb)
        self.fixed_points = (None if fixed_points is None
                             else np.asarray(fixed_points, dtype=float).reshape(-1, 2))
        self.n_fixed = 0 if self.fixed_points is None else len(self.fixed_points)
        self.positions = None
        self.regions = None
        self.beta = None
        self.parts = convex_parts(polygon)
        self.notes: list[str] = []

    def initialize_layout(self, advection_vector, beta="auto", delta=0.0, seed=None,
                          start_points=None):
        """Flow-biased CVT per convex part (one beta for the whole area: the smallest of
        the parts' Algorithm 1 values).  Returns the positions, the pilots first.

        ``start_points`` (``Nb - n_fixed`` free start positions, e.g. the BHE table):
        each point belongs to the part that covers it (:func:`host_parts`; a point
        outside every part raises), and each part's CVT starts from its points instead
        of random ones; the free positions then keep the order of ``start_points``.
        Without them the free boreholes are spread over the parts by :func:`apportion`
        and drawn from ``seed`` (free positions part by part, largest part first).
        """
        from optigeos_v2.src.voronoi_creator import weighted_lloyd_algorithm

        norm = np.linalg.norm(advection_vector)
        v_unit = np.divide(advection_vector, norm, out=np.zeros_like(np.asarray(advection_vector, float)),
                           where=norm > 1e-12)
        start = None
        if start_points is None:
            counts, pilot_of = apportion(self.Nb, self.parts, clearance=delta, pilots=self.fixed_points)
            start_of = [None] * len(self.parts)
        else:
            start = np.asarray(start_points, float).reshape(-1, 2)
            if len(start) + self.n_fixed != self.Nb:
                raise ValueError(f"{len(start)} start points and {self.n_fixed} pilot(s) for "
                                 f"{self.Nb} boreholes")
            host = host_parts(start, self.parts)
            outside = [i for i, j in enumerate(host) if j < 0]
            if outside:
                raise ValueError(ui_text("Start position(s) outside the available area: {points}.")
                                 .format(points=", ".join(str(i + 1) for i in outside)))
            pilot_of = [[] for _ in self.parts]
            if self.n_fixed:
                for i, j in enumerate(host_parts(self.fixed_points, self.parts, nearest=True)):
                    pilot_of[j].append(i)
            start_of = [[i for i, j in enumerate(host) if j == k] for k in range(len(self.parts))]
            counts = [len(pilot_of[k]) + len(start_of[k]) for k in range(len(self.parts))]
        layouts = []
        betas = []
        for k, (part, n_k) in enumerate(zip(self.parts, counts)):
            if n_k == 0:
                continue
            fixed = None if not pilot_of[k] else self.fixed_points[pilot_of[k]]
            sp = None if start_of[k] is None else start[start_of[k]]
            if beta == "auto" and n_k - len(pilot_of[k]) > 0:
                _p, _c, b = weighted_lloyd_algorithm(part, n_k, v_unit, beta="auto", delta=delta,
                                                     iterations=200, seed=seed, fixed_points=fixed,
                                                     start_points=sp)
                betas.append(float(b))
            layouts.append((k, part, n_k, fixed, sp))
        # one flow bias for the whole area: the smallest of the parts' Algorithm 1 values
        self.beta = (min(betas) if betas else 0.0) if beta == "auto" else float(beta)
        pilot_pts, pilot_cells, free_pts, free_cells = [], [], [], []
        order_pilots, order_free = [], []
        for k, part, n_k, fixed, sp in layouts:
            pts, cells, _b = weighted_lloyd_algorithm(part, n_k, v_unit, beta=self.beta, delta=delta,
                                                      iterations=200, seed=seed, fixed_points=fixed,
                                                      start_points=sp)
            pts = np.asarray(pts, float).reshape(-1, 2)
            cells = list(cells.geoms) if hasattr(cells, "geoms") else list(cells)
            n_fix = 0 if fixed is None else len(fixed)
            for i in range(n_fix):
                order_pilots.append(pilot_of[k][i])
                pilot_pts.append(self.fixed_points[pilot_of[k][i]])
                pilot_cells.append(cells[i])
            free_pts += list(pts[n_fix:])
            free_cells += cells[n_fix:]
            if sp is not None:
                order_free += start_of[k]
        # the pilots first, in the caller's order
        if self.n_fixed:
            rank = np.argsort(order_pilots)
            pilot_pts = [pilot_pts[r] for r in rank]
            pilot_cells = [pilot_cells[r] for r in rank]
        if start is not None and free_pts:
            # the free positions in the order of the start points
            rank = np.argsort(order_free)
            free_pts = [free_pts[r] for r in rank]
            free_cells = [free_cells[r] for r in rank]
        self.positions = np.asarray(pilot_pts + free_pts, float).reshape(-1, 2)
        self.regions = GeometryCollection(pilot_cells + free_cells)
        if len(self.parts) > 1:
            self.notes.append(ui_text("Area split into {n} convex parts (boreholes per part: "
                                      "{counts}).").format(n=len(self.parts),
                                                           counts=", ".join(str(c) for c in counts)))
        return self.positions

    def buffered_cells(self, d_bhe: float, d_neigh: float | None = None) -> list[Polygon]:
        """Buffered cells of the free boreholes, kept d_bhe from the fixed points and each other."""
        from optigeos_v2.src.voronoi_creator import create_buffered_linear_constraints

        k = self.n_fixed
        free = GeometryCollection(list(self.regions.geoms)[k:])
        if not len(free.geoms):
            return []
        _A, _b, cells = create_buffered_linear_constraints(
            free, delta_bhe=d_bhe, property_polygon=self.polygon, delta_neigh=d_neigh)
        starts = self.positions[k:]
        if k:
            cells, _cut_any = keep_off_points(cells, starts, self.fixed_points, d_bhe)
        cells, n_pairs = separate_close_cells(cells, starts, d_bhe)
        if n_pairs:
            self.notes.append(ui_text("Minimum distance across area parts: {n} borehole pair(s) "
                                      "separated.").format(n=n_pairs))
        return cells

    def get_spatial_constraints(self, d_bhe, d_neigh=None, has_length_var=True):
        from scipy.optimize import LinearConstraint
        from optigeos_v2.src.voronoi_creator import assemble_global_system, get_linear_constraints

        k = self.n_fixed
        cells = self.buffered_cells(d_bhe, d_neigh)
        if not cells:
            raise ValueError("Every borehole is fixed: there are no cells to constrain.")
        A, b = assemble_global_system(*get_linear_constraints(cells))
        if k:
            A = np.hstack([np.zeros((A.shape[0], 2 * k)), A])
        if has_length_var:
            A = np.hstack([np.zeros((A.shape[0], 1)), A])
        return LinearConstraint(A, lb=-np.inf, ub=b), cells


def make_geometry(polygon, nb: int, fixed_points=None):
    """``GeometryManager`` for a convex single polygon (unchanged v2 behaviour),
    :class:`PartitionedGeometryManager` for every other area."""
    from optigeos_v2.src.geometry_manager import GeometryManager

    parts = polygon_parts(polygon)
    if len(parts) == 1 and is_convex(parts[0], NEAR_CONVEX):
        # the caller's polygon itself when it is one: bit-identical to before
        single = polygon if isinstance(polygon, Polygon) else parts[0]
        return GeometryManager(single, nb, fixed_points=fixed_points)
    return PartitionedGeometryManager(polygon, nb, fixed_points=fixed_points)
