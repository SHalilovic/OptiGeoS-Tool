# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Automatic placement of the maximum number of BHEs in an available area.

Used by the plant configuration ("BHE layout templates" -> "Maximum in area")
through :func:`max_layout`; also usable on its own (see "Command line").

Problem
-------
Given the available area R (shapely Polygon / MultiPolygon in metres; it may be
concave, have holes and consist of several parts, possibly closer to each other
than d), place as many borehole heat exchangers (BHEs, points) as possible such
that

* every BHE lies in R, or in R.buffer(-margin) when a boundary margin is given;
* every pair of BHEs is at least d apart (default d = 6 m).

This is the maximum packing of equal circles of radius d/2 whose centres lie in
R.  The problem is NP-hard in general, so the module computes a very good
(not provably optimal) layout within an interactive time budget.

Method (hybrid of an exact lattice search and insert-and-relax optimisation)
---------------------------------------------------------------------------
0. Input preparation.  Z coordinates are dropped, invalid outlines are repaired
   (make_valid), only polygonal parts are kept and the area is moved to local
   coordinates (bounds minimum = origin), which keeps floating point well
   conditioned for projected CRS (UTM) inputs.  The margin is applied by a
   negative buffer.  Outlines with very many vertices (digitised GIS parcels)
   are replaced for the search by a slightly shrunk and simplified *inner*
   approximation (<= a few cm inside; rejected if it would lose noticeable
   area, e.g. sharp spikes); the final check always uses the exact area.
   Parts closer than d to each other interact and form a cluster; the
   clusters are solved independently (identical clusters only once).

1. Construction: exact lattice search ("row lattices").
   Lattices with row spacing h, in-row spacing s, row shift o, rotation theta
   and translation (u, v) are scored by the exact number of their points in
   the cluster.  The family contains the triangular lattice (densest packing
   of the plane), the square grid, rhombic zig-zag lattices for strips (e.g. 18
   instead of 14 BHEs in a 4 m x 80 m corridor; also two-row zig-zags for
   strips narrower than d/2) and "fit" lattices whose row spacing equals a
   strip width of the area divided by an integer (rows exactly on two parallel
   edges).  For every rotation and row phase the in-row phase is optimised
   exactly by an arc sweep.  The best lattice is completed by a greedy corner
   fill (see 4.) and is the quick, always available solution of the cluster.

2. Improvement: multi-start insert-and-relax.  Starts are
   the best rotated/shifted triangular lattices, edge-anchored (possibly
   sheared or square) lattices with rows on long edges, boundary-ring variants,
   random lattices and the exact lattices of step 1.  Each start is greedily
   filled and then improved: the largest vacancy is located on a cloud of
   sample points, a BHE is inserted there and the elastic energy
       E = sum_{i<j} max(0, d - |p_i - p_j|)^2 + sum_i max(0, -sdf(p_i))^2
   is minimised by L-BFGS (numba, cell lists, exact grid-accelerated signed
   distance) over a window of radius 3d and then over all BHEs (or an 8d
   window for large areas).  The insertion is kept only if the relaxed layout
   satisfies the true constraints.  The best layouts get a deep phase
   (ungated global relaxation + monotonic basin hopping) and a few iterations
   of hole-punching iterated local search (remove the BHEs in a disc, refill).

3. Selection: per cluster the better of the step-1 and step-2 layouts is kept.

4. Gap filling: a final greedy pass places BHEs on "corner positions" (area
   vertices, circle-boundary and circle-circle intersections) wherever space is
   left, so the returned layout is maximal (no further BHE fits without moving
   others).

5. Validation: every BHE must lie within 1e-8 m of the (exact, local) area and
   every pair must be at least d - 1e-8 apart; offending points are dropped
   (in practice none).  Exact fits (BHEs on the boundary, pairs at exactly d,
   e.g. 6 x 6 BHEs in a 30 m square with d = 6 m) are kept.

Determinism and time
--------------------
Without ``time_limit`` the result is reproducible: the work is bounded by
fixed numbers of starts / iterations, fixed seeds and a budget counted in
deterministic *work units* (operation counts of the relaxation kernel,
calibrated to ~1 s per unit on a desktop CPU; 2.4 units for <= 500 BHEs, up
to 13 for very large areas), never by the wall clock.  A generous wall-clock
safety cap (>= 3x the nominal time, started after the numba warm-up) only
stops pathological inputs on very slow machines.  With ``time_limit`` every
cluster first gets its quick lattice layout; ~80 % of the time then left
(quantised to 2 % of the limit) becomes the work budget of the improvement,
shared among the clusters by size, and the limit itself is a hard stop that
returns the best layout found so far.  Results with a limit are reproducible
as long as the hard stop does not bind (it may on slow or loaded machines).
The time limit includes the numba warm-up of the first call.
Typical times on a 14-core desktop (one core is used): 0.3-2 s for areas with
up to ~500 BHEs, ~2.5 s for ~750 BHEs, ~5 s for ~7500 BHEs; adversarial
outlines (long spikes, km-long 3 m strips) up to ~4 s.

Benchmark
---------
18 test areas (rectangles, L/U shapes, triangle, circle, irregular and real
parcel-like outlines, holes, disconnected and nearly touching parts, a 4 m
corridor, 600 m x 400 m; d = 5-10 m), strict check of all constraints:

    square grid aligned with the bounding box      8314 BHEs
    best single method (lattice / boundary-first /
    independent set / greedy / insert-and-relax)   9641-9710
    this module                                    9712  (+16.8 % vs grid)

Interface
---------
    max_layout(area, d, margin=0.0, fixed=None, time_limit=None)
                          -> numpy.ndarray (k + N, 2): the planning-tool entry
                          point: fixed BHEs (pilot boreholes) kept first, then
                          the new ones; 1 mm safety allowance on d and margin
    place(area, d, margin=0.0, time_limit=None) -> numpy.ndarray (N, 2)
    warmup() -> bool      compile / load the numba kernels (call once at GUI
                          start-up, e.g. in a background thread; the first
                          compilation takes ~15-30 s, later starts < 1 s)
    allowed_region(area, margin=0.0) -> geometry the BHEs are placed in
                          (repaired, shrunk area; use it for display / checks)

numba is optional: without it (or if compilation fails) a pure numpy/shapely
path (exact lattice search + gap filling) is used, which is slower and finds
about 1-3 % fewer BHEs.  Errors are logged via the ``logging`` module, never
raised for valid input.

References
----------
Thue (1910), Fejes Toth (1940): hexagonal packing.  Oler (1961): point count
bound for convex regions.  Huang & Ye (2011), "Quasi-physical global
optimization method for solving the equal circle packing problem", Sci. China
Inf. Sci.  Grosso, Jamali, Locatelli & Schoen (2010), "Solving the problem of
packing equal and unequal circles in a circular container", J. Global Optim.
(monotonic basin hopping).  Huang, Li, Akeb & Li (2005), "Greedy algorithms
for packing unequal circles into a rectangular container", JORS (corner
positions).  Lubachevsky & Graham (2003), "Dense packings of equal disks in
rectangles"; Specht, packomania.com (best known packings).

Command line
------------
    python -m backend.layout.max_packing AREA [-d 6] [--margin 0]
                                         [--time-limit S] [-o OUT]

AREA is any file geopandas reads (shapefile, GeoJSON, GeoPackage, ...).
Geographic coordinates (lon/lat) are projected to their UTM zone for the
calculation.  OUT (.csv, .geojson, .shp, .gpkg) receives the BHEs in the CRS
of AREA; without it the count is printed only.  A CSV names its CRS in the column
names (batch T3): ``easting_EPSG<n>`` / ``northing_EPSG<n>`` in a projected CRS,
``lon`` / ``lat`` in a geographic one, ``x`` / ``y`` only without a CRS (or a projected
one without an EPSG code: ``easting`` / ``northing``).
"""
from __future__ import annotations

import logging
import math
import sys
import threading
import time
import types

import numpy as np
import shapely
from scipy.spatial import cKDTree
from shapely import affinity
from shapely.geometry.polygon import orient

from ..i18n import ui_text

_log = logging.getLogger(__name__)

try:  # numba is optional (pure numpy/shapely fallback without it)
    import numba as _nb
except Exception:  # pragma: no cover
    _nb = None

_KERNEL_OPTS = {}          # kernel name -> fastmath flag (for recompilation)


def _jit(fastmath=False):
    """numba.njit with an on-disk cache when possible.

    The cache needs the source file on disk; in a frozen build (PyInstaller
    etc.) numba raises at decoration time, then the kernel is compiled in
    memory only (cache=False).  Without numba the plain Python function is
    returned (it is never used for heavy work, see _kernels_ready)."""
    def deco(f):
        _KERNEL_OPTS[f.__name__] = fastmath
        if _nb is None:
            return f
        for cache in (True, False):
            try:
                return _nb.njit(cache=cache, nogil=True, fastmath=fastmath, error_model="numpy")(f)
            except Exception:
                continue
        return f
    return deco


# ============================================================================
# constants
# ============================================================================
TOL = 1e-9          # internal feasibility tolerance [m]: exact fits are accepted
_ACCEPT = 1e-8      # final check: max. distance outside the area / pair deficit [m]
_EXPAND = 2e-9      # the lattice scan polygon is the area grown by this [m]
_DEPS = 1e-9        # corner filler: distance slack for touching positions [m]
BIG = 1e30
_SQ3 = math.sqrt(3.0) / 2.0
_SEED = 20240607    # fixed seed of every cluster solve (deterministic results)
_VMAX = 2000        # outlines with more vertices are simplified for the search
_NMAX = 2_000_000   # more expected BHEs are rejected (memory), see place()


# ============================================================================
# 1. input preparation
# ============================================================================


def _polygons_of(g):
    """All polygons with positive area contained in g (any geometry type)."""
    out = []
    stack = [g]
    while stack:
        x = stack.pop()
        if x is None or x.is_empty:
            continue
        t = x.geom_type
        if t == "Polygon":
            if x.area > 0:
                out.append(x)
        elif t in ("MultiPolygon", "GeometryCollection"):
            stack.extend(reversed(list(x.geoms)))
    return out


def _clean_region(g):
    """2D, valid, purely polygonal version of g (Polygon / MultiPolygon) or None."""
    if g is None or g.is_empty:
        return None
    g = shapely.force_2d(g)
    if not g.is_valid:
        g = shapely.make_valid(g)
    polys = _polygons_of(g)
    if not polys:
        return None
    if len(polys) == 1:
        r = polys[0]
    else:
        r = shapely.MultiPolygon(polys)
        if not r.is_valid:                    # overlapping / touching parts
            polys = _polygons_of(shapely.union_all(polys))
            if not polys:
                return None
            r = polys[0] if len(polys) == 1 else shapely.MultiPolygon(polys)
    a = r.area
    if not (a > 0) or not math.isfinite(a) or not r.is_valid:
        return None
    return r


def _prepare(area, margin, d=None):
    """Allowed region in local coordinates, the offset to add back and the
    final check.

    Normally the region is exactly area.buffer(-margin) and the final check
    tests containment in it: check = ("region", region).  The negative buffer
    of an outline with very many vertices can take seconds in GEOS; then the
    outline is first simplified with a tolerance tol (<= 0.006 d) and buffered
    by margin + tol, which gives a slightly smaller region (by <= 2 tol), and
    the final check tests the margin exactly by the distance to the original
    boundary: check = ("margin", outline, margin)."""
    region = _clean_region(area)
    if region is None:
        return None
    x0, y0 = region.bounds[:2]
    local = affinity.translate(region, -x0, -y0)
    if margin <= 0:
        local = _clean_region(local)
        return (local, np.array([x0, y0]), ("region", local)) if local is not None else None
    outline = _clean_region(local)
    if outline is None:
        return None
    if d is not None and shapely.get_num_coordinates(outline) > 2 * _VMAX:
        for f in (1e-3, 3e-3, 6e-3):
            tol = f * d
            simple = outline.simplify(tol, preserve_topology=True)
            if shapely.get_num_coordinates(simple) <= 2 * _VMAX:
                break
        allowed = _clean_region(simple.buffer(-(margin + tol)).intersection(outline))
        check = ("margin", outline, margin)
    else:
        allowed = _clean_region(outline.buffer(-margin))
        check = ("region", allowed)
    if allowed is None:
        return None
    return allowed, np.array([x0, y0]), check


def _work_geometry(region, d):
    """Region used for the search.

    Outlines with more than _VMAX vertices make every geometric kernel slow.
    They are replaced by an inner approximation: the region shrunk by eps
    (mitre joins, so the result stays inside), Douglas-Peucker simplified with
    tolerance eps and intersected with the region, so the work region is a
    subset of the exact one.  eps (<= 0.006 d) is the smallest value that
    brings the vertex count down.  The approximation is rejected (the exact
    region is used) if it loses more area than a band of ~2.5 eps along the
    boundary or 0.3 % of the area, e.g. for spiky outlines whose sharp tips a
    negative buffer would cut off."""
    nv = shapely.get_num_coordinates(region)
    if nv <= _VMAX:
        return region
    try:
        for f in (2e-4, 1e-3, 3e-3, 6e-3):             # cheap estimate of the eps needed
            if shapely.get_num_coordinates(region.simplify(f * d, preserve_topology=True)) <= _VMAX:
                break
        eps = f * d
        g = region.buffer(-eps, join_style="mitre", mitre_limit=5.0).simplify(eps, preserve_topology=True)
        g = _clean_region(g.intersection(region))
    except Exception:
        return region
    if g is None or shapely.get_num_coordinates(g) >= nv:
        return region
    loss = region.area - g.area
    if loss > min(2.5 * eps * region.length, 0.003 * region.area):
        return region
    return g


def _clusters(region, d):
    """Group polygon parts that are closer than d (they interact)."""
    parts = [p for p in _polygons_of(region)]
    n = len(parts)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    if n > 1:
        ii, jj = shapely.STRtree(parts).query(parts, predicate="dwithin", distance=d)
        for i, j in zip(ii.tolist(), jj.tolist()):
            if i < j and parts[i].distance(parts[j]) < d:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(parts[i])
    return [g[0] if len(g) == 1 else shapely.MultiPolygon(g) for g in groups.values()]


def _signature(g):
    """Translation-invariant key of a cluster geometry (identical clusters are solved once)."""
    bx, by = g.bounds[:2]
    n = shapely.normalize(affinity.translate(g, -bx, -by))
    return shapely.to_wkt(n, rounding_precision=9, trim=True), (bx, by)


def _upper_bound(g, d):
    """Upper bound on the count: 1 if the diameter is < d, else Oler's bound
    2/sqrt(3) A/d^2 + P/(2d) + 1 for the convex hull (valid for any region).
    Both tests are conservative by 1e-6 m, so exact fits (diameter exactly d)
    and the acceptance tolerance never make the bound too small."""
    hull = g.convex_hull
    x0, y0, x1, y1 = hull.bounds
    if math.hypot(x1 - x0, y1 - y0) < d - 1e-6:
        return 1
    hv = shapely.get_coordinates(hull)
    if len(hv) <= 400:
        dd = np.hypot(hv[:, None, 0] - hv[None, :, 0], hv[:, None, 1] - hv[None, :, 1])
        if dd.max() < d - 1e-6:
            return 1
    return int(math.floor(2.0 / math.sqrt(3.0) * hull.area / (d * d) + hull.length / (2.0 * d) + 1.0 + 1e-6))


# ============================================================================
# 2. geometry: boundary segments + grid-accelerated signed distance (numba)
# ============================================================================


def _segments(region):
    """Oriented boundary segments (region on the left) with normals.

    Returns SEG (M, 10): ax, ay, bx, by, outward normal (2), pseudo-normal at
    a (2), pseudo-normal at b (2).  The pseudo-normal (sum of the normals of
    the two adjacent edges) gives the correct inside/outside sign when the
    closest boundary point is a vertex."""
    segA, segB, prv, nxt = [], [], [], []
    base = 0
    for poly in _polygons_of(region):
        poly = orient(poly, 1.0)            # exterior CCW, holes CW
        for ring in [poly.exterior, *poly.interiors]:
            c = np.asarray(ring.coords, dtype=float)[:, :2]
            if len(c) > 1 and np.all(c[0] == c[-1]):
                c = c[:-1]
            if len(c) < 3:
                continue
            keep = np.ones(len(c), bool)
            keep[1:] = np.any(np.diff(c, axis=0) != 0.0, axis=1)
            c = c[keep]
            if len(c) > 1 and np.all(c[0] == c[-1]):
                c = c[:-1]
            n = len(c)
            if n < 3:
                continue
            k = np.arange(n)
            segA.append(c)
            segB.append(np.roll(c, -1, axis=0))
            prv.append(base + (k - 1) % n)
            nxt.append(base + (k + 1) % n)
            base += n
    if base == 0:
        return None
    A = np.vstack(segA)
    B = np.vstack(segB)
    prv = np.concatenate(prv)
    nxt = np.concatenate(nxt)
    dx, dy = B[:, 0] - A[:, 0], B[:, 1] - A[:, 1]
    L = np.hypot(dx, dy)
    N0 = np.column_stack([dy / L, -dx / L])          # outward normal
    PA = N0[prv] + N0                                 # vertex pseudo-normals
    PB = N0 + N0[nxt]
    return np.ascontiguousarray(np.hstack([A, B, N0, PA, PB]))


@_jit()
def _seg_sdf(px, py, SEG, idx, lo, hi, use_idx):
    """Signed distance (+ inside) of p and its gradient from the segments
    idx[lo:hi] (or lo:hi directly when use_idx is False)."""
    best = 1e300
    bj = -1
    bkind = 1
    bex = 0.0
    bey = 0.0
    for k in range(lo, hi):
        j = idx[k] if use_idx else k
        ax = SEG[j, 0]
        ay = SEG[j, 1]
        dx = SEG[j, 2] - ax
        dy = SEG[j, 3] - ay
        t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
        if t <= 0.0:
            qx = ax
            qy = ay
            kind = 0
        elif t >= 1.0:
            qx = SEG[j, 2]
            qy = SEG[j, 3]
            kind = 2
        else:
            qx = ax + t * dx
            qy = ay + t * dy
            kind = 1
        ex = px - qx
        ey = py - qy
        d2 = ex * ex + ey * ey
        if d2 < best:
            best = d2
            bj = j
            bkind = kind
            bex = ex
            bey = ey
    if bj < 0:
        return BIG, 0.0, 0.0
    if bkind == 0:
        nx_ = SEG[bj, 6]
        ny_ = SEG[bj, 7]
    elif bkind == 2:
        nx_ = SEG[bj, 8]
        ny_ = SEG[bj, 9]
    else:
        nx_ = SEG[bj, 4]
        ny_ = SEG[bj, 5]
    dist = math.sqrt(best)
    side = bex * nx_ + bey * ny_
    if dist > 1e-14:
        if side > 0.0:          # outside
            return -dist, -bex / dist, -bey / dist
        return dist, bex / dist, bey / dist
    return 0.0, -SEG[bj, 4], -SEG[bj, 5]


@_jit()
def _cell(px, py, x0, y0, ginv, nx, ny):
    """Grid cell index of p, or -1 outside the grid."""
    fx = (px - x0) * ginv
    fy = (py - y0) * ginv
    if fx < 0.0 or fy < 0.0:
        return -1
    ix = int(fx)
    iy = int(fy)
    if ix >= nx or iy >= ny:
        return -1
    return iy * nx + ix


@_jit()
def _sdf_any(px, py, c, cstat, cptr, cseg, SEG):
    """Exact signed distance + gradient for a point in cell c (c = -1: no grid)."""
    if c >= 0 and cstat[c] != 3:
        return _seg_sdf(px, py, SEG, cseg, cptr[c], cptr[c + 1], True)
    return _seg_sdf(px, py, SEG, cseg, 0, SEG.shape[0], False)


@_jit()
def _seg_dist2(px, py, SEG, j):
    ax = SEG[j, 0]
    ay = SEG[j, 1]
    dx = SEG[j, 2] - ax
    dy = SEG[j, 3] - ay
    t = ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    ex = px - ax - t * dx
    ey = py - ay - t * dy
    return ex * ex + ey * ey


@_jit()
def _build_grid(SEG, x0, y0, g, nx, ny, far, fexact):
    """Classify grid cells by the signed distance s of their centre:
    1 deep inside (s > half diagonal), 2 outside, 3 far outside (no segment
    list: brute force), 0 boundary band.  Cells 0/2 get the list of segments
    that can be closest to a point of the cell (CSR arrays ptr/seg).

    The exact centre distance is needed only near the boundary: it is first
    computed for blocks of 8 x 8 cells, and a cell whose bounds (block value
    +- distance to the block centre) show that it is deep inside or farther
    than fexact (>= far) outside is not evaluated.  cs holds the exact value
    near the boundary and a bound elsewhere (a lower bound inside, an upper
    bound < -fexact outside)."""
    nc = nx * ny
    M = SEG.shape[0]
    dummy = np.empty(0, np.int64)
    hd = 0.5 * math.sqrt(2.0) * g
    BS = 8
    nbx = (nx + BS - 1) // BS
    nby = (ny + BS - 1) // BS
    sb = np.empty(nbx * nby)
    for bj in range(nby):
        for bi in range(nbx):
            cx = x0 + (bi * BS + 0.5 * BS) * g
            cy = y0 + (bj * BS + 0.5 * BS) * g
            s, _, _ = _seg_sdf(cx, cy, SEG, dummy, 0, M, False)
            sb[bj * nbx + bi] = s
    cs = np.empty(nc)
    stat = np.zeros(nc, np.int8)
    for c in range(nc):
        ix = c % nx
        iy = c // nx
        cx = x0 + (ix + 0.5) * g
        cy = y0 + (iy + 0.5) * g
        b = (iy // BS) * nbx + ix // BS
        bx = x0 + ((ix // BS) * BS + 0.5 * BS) * g
        by = y0 + ((iy // BS) * BS + 0.5 * BS) * g
        dist = math.sqrt((cx - bx) ** 2 + (cy - by) ** 2) + 1e-9
        lo = sb[b] - dist
        hi = sb[b] + dist
        if lo > hd + 1e-9:
            cs[c] = lo
            stat[c] = 1
            continue
        if hi < -fexact:
            cs[c] = hi
            stat[c] = 3
            continue
        s, _, _ = _seg_sdf(cx, cy, SEG, dummy, 0, M, False)
        cs[c] = s
        if s > hd + 1e-9:
            stat[c] = 1
        elif s < -hd - 1e-9:
            stat[c] = 2
            if -s > far:
                stat[c] = 3
    cnt = np.zeros(nc + 1, np.int64)
    for c in range(nc):
        if stat[c] == 1 or stat[c] == 3:
            continue
        cx = x0 + (c % nx + 0.5) * g
        cy = y0 + (c // nx + 0.5) * g
        R = abs(cs[c]) + 2.0 * hd + 1e-9
        R2 = R * R
        k = 0
        for j in range(M):
            if _seg_dist2(cx, cy, SEG, j) <= R2:
                k += 1
        cnt[c + 1] = k
    ptr = np.cumsum(cnt)
    seg = np.empty(ptr[-1], np.int64)
    for c in range(nc):
        if stat[c] == 1 or stat[c] == 3:
            continue
        cx = x0 + (c % nx + 0.5) * g
        cy = y0 + (c // nx + 0.5) * g
        R = abs(cs[c]) + 2.0 * hd + 1e-9
        R2 = R * R
        k = ptr[c]
        for j in range(M):
            if _seg_dist2(cx, cy, SEG, j) <= R2:
                seg[k] = j
                k += 1
    return stat, ptr, seg, cs


class _Geo:
    """Region (local coordinates) with an exact, grid-accelerated signed distance."""

    def __init__(self, region, d):
        self.region = region
        SEG = _segments(region)
        if SEG is None:
            raise ValueError("region without boundary segments")
        x0, y0, x1, y1 = region.bounds
        pad = 3.2 * d               # lattice points within 3.2 d of R lie on the grid
        g = 0.25 * d
        w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
        while (w / g) * (h / g) > 6.0e5:          # cap grid size
            g *= 1.25
        nx = int(math.ceil(w / g))
        ny = int(math.ceil(h / g))
        gx0, gy0 = x0 - pad, y0 - pad
        far = 1.5 * d
        stat, ptr, seg, cs = _build_grid(SEG, gx0, gy0, g, nx, ny, far, max(far, pad + g))
        gp = np.array([gx0, gy0, 1.0 / g, nx, ny], dtype=float)
        self.G = (gp, stat, ptr, seg, SEG)
        self.bounds = (x0, y0, x1, y1)
        self.SEG = SEG
        self.cs = cs
        self.g = g
        self.nx, self.ny = nx, ny
        self.gx0, self.gy0 = gx0, gy0

    def inside(self, P, smin=-TOL):
        P = np.ascontiguousarray(P, dtype=float).reshape(-1, 2)
        return _inside_many(P, smin, *self.G)

    def sdf(self, P):
        P = np.ascontiguousarray(P, dtype=float).reshape(-1, 2)
        return _sdf_many(P, *self.G)

    def near(self, P, ext):
        """Mask of the points that can be within ext of the region (cell test)."""
        fx = np.floor((P[:, 0] - self.gx0) / self.g)
        fy = np.floor((P[:, 1] - self.gy0) / self.g)
        ok = (fx >= 0) & (fy >= 0) & (fx < self.nx) & (fy < self.ny)
        keep = np.zeros(len(P), bool)
        c = (fy[ok] * self.nx + fx[ok]).astype(np.int64)
        keep[ok] = self.cs[c] >= -(ext + 0.75 * self.g + 1e-9)
        return keep

    def active_cells(self):
        """Indices of the cells that intersect the region (boundary or inside)."""
        stat = self.G[1]
        return np.flatnonzero((stat == 0) | (stat == 1))


@_jit()
def _inside_many(P, smin, gp, cstat, cptr, cseg, SEG):
    """sdf(P_i) >= smin for all i (deep cells decided without distance)."""
    x0 = gp[0]
    y0 = gp[1]
    ginv = gp[2]
    nx = int(gp[3])
    ny = int(gp[4])
    out = np.zeros(P.shape[0], np.bool_)
    for i in range(P.shape[0]):
        c = _cell(P[i, 0], P[i, 1], x0, y0, ginv, nx, ny)
        if c < 0:
            continue
        st = cstat[c]
        if st == 1:
            out[i] = True
        elif st == 0:
            s, _, _ = _seg_sdf(P[i, 0], P[i, 1], SEG, cseg, cptr[c], cptr[c + 1], True)
            out[i] = s >= smin
    return out


@_jit()
def _sdf_many(P, gp, cstat, cptr, cseg, SEG):
    """Signed distances (BIG for points deep inside)."""
    x0 = gp[0]
    y0 = gp[1]
    ginv = gp[2]
    nx = int(gp[3])
    ny = int(gp[4])
    out = np.empty(P.shape[0])
    for i in range(P.shape[0]):
        c = _cell(P[i, 0], P[i, 1], x0, y0, ginv, nx, ny)
        if c >= 0 and cstat[c] == 1:
            out[i] = BIG
        else:
            s, _, _ = _sdf_any(P[i, 0], P[i, 1], c, cstat, cptr, cseg, SEG)
            out[i] = s
    return out


@_jit()
def _count_shifts(P, offs, smin, gp, cstat, cptr, cseg, SEG):
    """counts[t] = #{k : sdf(P_k + offs_t) >= smin}  (lattice shift scoring).
    Also returns the number of elementary operations (work clock)."""
    x0 = gp[0]
    y0 = gp[1]
    ginv = gp[2]
    nx = int(gp[3])
    ny = int(gp[4])
    T = offs.shape[0]
    out = np.zeros(T, np.int64)
    ops = T * P.shape[0]
    for t in range(T):
        ox = offs[t, 0]
        oy = offs[t, 1]
        cnt = 0
        for k in range(P.shape[0]):
            px = P[k, 0] + ox
            py = P[k, 1] + oy
            c = _cell(px, py, x0, y0, ginv, nx, ny)
            if c < 0:
                continue
            st = cstat[c]
            if st == 1:
                cnt += 1
            elif st == 0:
                ops += 12 * (cptr[c + 1] - cptr[c])
                s, _, _ = _seg_sdf(px, py, SEG, cseg, cptr[c], cptr[c + 1], True)
                if s >= smin:
                    cnt += 1
        out[t] = cnt
    return out, ops


# ============================================================================
# 3. elastic energy, neighbour lists and L-BFGS relaxation (numba)
# ============================================================================


@_jit()
def _pairs(X, F, cut):
    """Neighbour pairs within `cut`: free-free (i<j) and free-fixed, via cell list.
    Also returns the number of candidate pairs examined (work clock)."""
    n = X.shape[0]
    m = F.shape[0]
    N = n + m
    xmin = 1e300
    ymin = 1e300
    xmax = -1e300
    ymax = -1e300
    for i in range(n):
        xmin = min(xmin, X[i, 0])
        xmax = max(xmax, X[i, 0])
        ymin = min(ymin, X[i, 1])
        ymax = max(ymax, X[i, 1])
    # fixed points farther than cut from the free bbox are irrelevant
    xmin -= cut
    ymin -= cut
    xmax += cut
    ymax += cut
    cs = cut
    nx = int((xmax - xmin) / cs) + 1
    ny = int((ymax - ymin) / cs) + 1
    while nx * ny > 4 * N + 64:
        cs *= 1.5
        nx = int((xmax - xmin) / cs) + 1
        ny = int((ymax - ymin) / cs) + 1
    head = -np.ones(nx * ny, np.int64)
    nxtp = -np.ones(N, np.int64)
    for p in range(N):
        if p < n:
            x = X[p, 0]
            y = X[p, 1]
        else:
            x = F[p - n, 0]
            y = F[p - n, 1]
        if x < xmin or x > xmax or y < ymin or y > ymax:
            continue
        cx = min(int((x - xmin) / cs), nx - 1)
        cy = min(int((y - ymin) / cs), ny - 1)
        c = cy * nx + cx
        nxtp[p] = head[c]
        head[c] = p
    cut2 = cut * cut
    nff = 0
    nfx = 0
    chk = N
    pi = np.empty(0, np.int64)
    pj = np.empty(0, np.int64)
    qi = np.empty(0, np.int64)
    qj = np.empty(0, np.int64)
    for sweep in range(2):
        if sweep == 1:
            pi = np.empty(nff, np.int64)
            pj = np.empty(nff, np.int64)
            qi = np.empty(nfx, np.int64)
            qj = np.empty(nfx, np.int64)
            nff = 0
            nfx = 0
        for i in range(n):
            x = X[i, 0]
            y = X[i, 1]
            cx = min(int((x - xmin) / cs), nx - 1)
            cy = min(int((y - ymin) / cs), ny - 1)
            for ddy in range(-1, 2):
                yy = cy + ddy
                if yy < 0 or yy >= ny:
                    continue
                for ddx in range(-1, 2):
                    xx = cx + ddx
                    if xx < 0 or xx >= nx:
                        continue
                    p = head[yy * nx + xx]
                    while p != -1:
                        chk += 1
                        if p < n:
                            if p > i:
                                dx = X[p, 0] - x
                                dy = X[p, 1] - y
                                if dx * dx + dy * dy < cut2:
                                    if sweep == 1:
                                        pi[nff] = i
                                        pj[nff] = p
                                    nff += 1
                        else:
                            dx = F[p - n, 0] - x
                            dy = F[p - n, 1] - y
                            if dx * dx + dy * dy < cut2:
                                if sweep == 1:
                                    qi[nfx] = i
                                    qj[nfx] = p - n
                                nfx += 1
                        p = nxtp[p]
    return pi, pj, qi, qj, chk


@_jit(fastmath=True)
def _energy(X, F, pi, pj, qi, qj, d, D, Sb, wb, tol, grad, gp, cstat, cptr, cseg, SEG):
    """Penalty energy, gradient (written to grad), true feasibility flag and the
    number of elementary operations (points + pairs + boundary segments visited,
    used by the deterministic work clock)."""
    n = X.shape[0]
    ops = n + pi.shape[0] + qi.shape[0]
    for i in range(n):
        grad[i, 0] = 0.0
        grad[i, 1] = 0.0
    E = 0.0
    D2 = D * D
    minr = 1e300
    for k in range(pi.shape[0]):
        i = pi[k]
        j = pj[k]
        dx = X[i, 0] - X[j, 0]
        dy = X[i, 1] - X[j, 1]
        r2 = dx * dx + dy * dy
        if r2 < D2:
            r = math.sqrt(r2)
            if r < minr:
                minr = r
            ov = D - r
            E += ov * ov
            if r > 1e-12:
                f = 2.0 * ov / r
                grad[i, 0] -= f * dx
                grad[i, 1] -= f * dy
                grad[j, 0] += f * dx
                grad[j, 1] += f * dy
            else:
                grad[i, 0] -= 2.0 * ov
                grad[j, 0] += 2.0 * ov
    for k in range(qi.shape[0]):
        i = qi[k]
        j = qj[k]
        dx = X[i, 0] - F[j, 0]
        dy = X[i, 1] - F[j, 1]
        r2 = dx * dx + dy * dy
        if r2 < D2:
            r = math.sqrt(r2)
            if r < minr:
                minr = r
            ov = D - r
            E += ov * ov
            if r > 1e-12:
                f = 2.0 * ov / r
                grad[i, 0] -= f * dx
                grad[i, 1] -= f * dy
            else:
                grad[i, 0] -= 2.0 * ov
    mins = 1e300
    x0 = gp[0]
    y0 = gp[1]
    ginv = gp[2]
    nx = int(gp[3])
    ny = int(gp[4])
    for i in range(n):
        c = _cell(X[i, 0], X[i, 1], x0, y0, ginv, nx, ny)
        if c >= 0 and cstat[c] == 1:          # deep inside: no boundary term
            continue
        if c >= 0 and cstat[c] != 3:          # a segment test costs ~12 pair tests
            ops += 12 * (cptr[c + 1] - cptr[c])
        else:
            ops += 12 * SEG.shape[0]
        s, gx, gy = _sdf_any(X[i, 0], X[i, 1], c, cstat, cptr, cseg, SEG)
        if s < mins:
            mins = s
        if s < Sb:
            ov = Sb - s
            E += wb * ov * ov
            grad[i, 0] -= 2.0 * wb * ov * gx
            grad[i, 1] -= 2.0 * wb * ov * gy
    feas = (minr >= d - tol) and (mins >= -tol)
    return E, feas, ops


@_jit(fastmath=True)
def _relax(X0, F, d, D, Sb, wb, tol, max_iter, plateau, skin, maxstep, gp, cstat, cptr, cseg, SEG):
    """L-BFGS minimisation of the penalty energy over the free points X0.

    Stops as soon as the configuration is feasible for the true constraints.
    Returns (X, E, feasible, number of elementary operations)."""
    n = X0.shape[0]
    nv = 2 * n
    X = X0.copy()
    cut = D + skin
    half2 = (0.5 * skin) ** 2
    Xref = X.copy()
    pi, pj, qi, qj, chk = _pairs(X, F, cut)
    g = np.empty((n, 2))
    E, feas, nev = _energy(X, F, pi, pj, qi, qj, d, D, Sb, wb, tol, g, gp, cstat, cptr, cseg, SEG)
    nev += chk
    if feas:
        return X, E, True, nev
    M = 7
    Sh = np.zeros((M, nv))
    Yh = np.zeros((M, nv))
    rho = np.zeros(M)
    alpha = np.zeros(M)
    hcount = 0
    hpos = 0
    Xn = np.empty((n, 2))
    gn = np.empty((n, 2))
    q = np.empty(nv)
    stall = 0
    it = 0
    E_chk = E
    while it < max_iter:
        it += 1
        nev += 40 * n                    # L-BFGS two-loop recursion
        gf = g.reshape(nv)
        for k in range(nv):
            q[k] = gf[k]
        for kk in range(hcount):
            idx = (hpos - 1 - kk) % M
            a = 0.0
            for k in range(nv):
                a += Sh[idx, k] * q[k]
            a *= rho[idx]
            alpha[idx] = a
            for k in range(nv):
                q[k] -= a * Yh[idx, k]
        if hcount > 0:
            last = (hpos - 1) % M
            sy = 0.0
            yy = 0.0
            for k in range(nv):
                sy += Sh[last, k] * Yh[last, k]
                yy += Yh[last, k] * Yh[last, k]
            gamma = sy / yy if yy > 1e-300 else 0.5
        else:
            gamma = 0.5
        for k in range(nv):
            q[k] *= gamma
        for kk in range(hcount - 1, -1, -1):
            idx = (hpos - 1 - kk) % M
            b = 0.0
            for k in range(nv):
                b += Yh[idx, k] * q[k]
            b *= rho[idx]
            for k in range(nv):
                q[k] += Sh[idx, k] * (alpha[idx] - b)
        # direction p = -q
        gp_ = 0.0
        for k in range(nv):
            gp_ -= q[k] * gf[k]
        if gp_ >= 0.0:              # not a descent direction: reset
            hcount = 0
            for k in range(nv):
                q[k] = 0.5 * gf[k]
            gp_ = 0.0
            for k in range(nv):
                gp_ -= q[k] * gf[k]
            if gp_ >= 0.0:
                break
        pmax = 0.0
        for i in range(n):
            v = q[2 * i] * q[2 * i] + q[2 * i + 1] * q[2 * i + 1]
            if v > pmax:
                pmax = v
        pmax = math.sqrt(pmax)
        t = 1.0
        if pmax * t > maxstep:
            t = maxstep / pmax
        ok = False
        for ls in range(40):
            for i in range(n):
                Xn[i, 0] = X[i, 0] - t * q[2 * i]
                Xn[i, 1] = X[i, 1] - t * q[2 * i + 1]
            # neighbour list validity
            mv = 0.0
            for i in range(n):
                dx = Xn[i, 0] - Xref[i, 0]
                dy = Xn[i, 1] - Xref[i, 1]
                v = dx * dx + dy * dy
                if v > mv:
                    mv = v
            if mv > half2:
                pi, pj, qi, qj, chk = _pairs(Xn, F, cut)
                nev += chk
                for i in range(n):
                    Xref[i, 0] = Xn[i, 0]
                    Xref[i, 1] = Xn[i, 1]
            En, feas, ops = _energy(Xn, F, pi, pj, qi, qj, d, D, Sb, wb, tol, gn, gp, cstat, cptr, cseg, SEG)
            nev += ops
            if feas:
                return Xn, En, True, nev
            if En <= E + 1e-4 * t * gp_:
                ok = True
                break
            t *= 0.5
        if not ok:
            break
        gnf = gn.reshape(nv)
        Xf = X.reshape(nv)
        Xnf = Xn.reshape(nv)
        sy = 0.0
        for k in range(nv):
            sy += (Xnf[k] - Xf[k]) * (gnf[k] - gf[k])
        if sy > 1e-20:                       # curvature condition: store the pair
            for k in range(nv):
                Sh[hpos, k] = Xnf[k] - Xf[k]
                Yh[hpos, k] = gnf[k] - gf[k]
            rho[hpos] = 1.0 / sy
            hpos = (hpos + 1) % M
            if hcount < M:
                hcount += 1
        if E - En < 1e-9 * E:
            stall += 1
            if stall > 12:
                X[:, :] = Xn
                E = En
                break
        else:
            stall = 0
        for i in range(n):
            X[i, 0] = Xn[i, 0]
            X[i, 1] = Xn[i, 1]
            g[i, 0] = gn[i, 0]
            g[i, 1] = gn[i, 1]
        E = En
        if E < 1e-26:
            break
        # plateau test: a failing relaxation converges to E > 0 slowly
        if plateau > 0.0 and it % 50 == 0:
            if E > plateau * E_chk:
                break
            E_chk = E
    return X, E, False, nev


# ============================================================================
# 4. exact lattice scan (row lattices with exactly optimised in-row phase)
# ============================================================================


def _rings(g):
    out = []
    for p in _polygons_of(g):
        out.append(np.asarray(p.exterior.coords)[:, :2])
        for r in p.interiors:
            out.append(np.asarray(r.coords)[:, :2])
    return out


def _edges(g):
    """All boundary segments as an (n, 4) array x1, y1, x2, y2."""
    segs = [np.hstack([r[:-1], r[1:]]) for r in _rings(g) if len(r) > 1]
    return np.vstack(segs) if segs else np.zeros((0, 4))


def _vertices(g):
    rs = [r[:-1] for r in _rings(g)]
    return np.vstack(rs) if rs else np.zeros((0, 2))


def _grow(g, eps=_EXPAND):
    return g.buffer(eps, join_style="mitre", mitre_limit=2.0)


def _rot(xy, th):
    c, s = math.cos(th), math.sin(th)
    return np.column_stack([xy[:, 0] * c + xy[:, 1] * s, -xy[:, 0] * s + xy[:, 1] * c])


def _unrot(xy, th):
    c, s = math.cos(th), math.sin(th)
    return np.column_stack([xy[:, 0] * c - xy[:, 1] * s, xy[:, 0] * s + xy[:, 1] * c])


class _Shape:
    """Row lattice: rows spaced h, in-row spacing s, shift o between consecutive rows.

    Lattice in the rotated frame: x' = (i + u) s + (j + v) o,  y' = (j + v) h.
    Valid (all distances >= d) when s >= d, h >= d/2 and min(o, s-o)^2 + h^2 >= d^2.
    "zig2" shapes (h < d/2) are valid for two rows only, i.e. in strips of
    width h; their points are validated after materialisation."""

    __slots__ = ("s", "h", "o", "period", "name")

    def __init__(self, s, h, o, period, name):
        self.s, self.h, self.o, self.period, self.name = float(s), float(h), float(o), period, name

    def key(self):
        return (round(self.s, 9), round(self.h, 9), round(self.o, 9))


def _shapes_for_h(d, h):
    """Densest valid row lattices with row spacing h (h >= d/2)."""
    if h < 0.5 * d * (1 + 1e-12):
        h = 0.5 * d * (1 + 1e-12)
    if abs(h - _SQ3 * d) < 1e-9 * d:
        return [_Shape(d, _SQ3 * d, 0.5 * d, math.pi / 3, "tri")]
    if h < _SQ3 * d:
        s = 2.0 * math.sqrt(d * d - h * h)
        return [_Shape(s, h, 0.5 * s, math.pi, "rhomb")]
    omin = math.sqrt(max(0.0, d * d - h * h))
    out = [_Shape(d, h, 0.5 * d, math.pi, "rows")]
    if omin < 0.5 * d - 1e-6 * d:
        out.append(_Shape(d, h, omin, math.pi if omin > 0 else math.pi / 2, "shear"))
        if omin > 0:
            out.append(_Shape(d, h, d - omin, math.pi, "shear"))
    return out


def _generic_shapes(d):
    out = [_Shape(d, _SQ3 * d, 0.5 * d, math.pi / 3, "tri"), _Shape(d, d, 0.0, math.pi / 2, "square")]
    for hr in (0.62, 0.72, 0.8, 0.84, 0.92, 1.0):
        for sh in _shapes_for_h(d, hr * d):
            if sh.key() not in {o.key() for o in out}:
                out.append(sh)
    return out


def _edge_dirs(region, d, kmax=10):
    """Directions (mod pi) of the longest boundary edges."""
    E = _edges(region)
    if len(E) == 0:
        return []
    dx = E[:, 2] - E[:, 0]
    dy = E[:, 3] - E[:, 1]
    ln = np.hypot(dx, dy)
    ang = np.mod(np.arctan2(dy, dx), math.pi)
    out = []
    for i in np.argsort(-ln, kind="stable"):
        if ln[i] < 0.75 * d or len(out) >= kmax:
            break
        if all(abs((ang[i] - a + math.pi / 2) % math.pi - math.pi / 2) > 1e-6 for a in out):
            out.append(float(ang[i]))
    return out


def _fit_shapes(region, th, d, kmax_w=6):
    """Row lattices (rows along th) whose row spacing fits strip widths of the region
    exactly (k rows between two parallel edges), incl. two-row zig-zags for narrow strips."""
    E = _edges(region)
    if len(E) == 0:
        return []
    a = _rot(E[:, :2], th)
    b = _rot(E[:, 2:], th)
    ln = np.hypot(*(b - a).T)
    par = (np.abs(b[:, 1] - a[:, 1]) <= 1e-6 * np.maximum(ln, 1e-12)) & (ln >= 0.5 * d)
    lev = list(a[par, 1]) + [min(a[:, 1].min(), b[:, 1].min()), max(a[:, 1].max(), b[:, 1].max())]
    lev = np.unique(np.round(lev, 7))
    Wall = np.unique(np.round(np.abs(lev[:, None] - lev[None, :]).ravel(), 7))
    W = Wall[Wall >= 0.45 * d]
    W = W[np.argsort(-W)][:kmax_w]
    out, seen = [], set()
    for w in W:
        ks = {math.floor(w / (_SQ3 * d)), math.ceil(w / (_SQ3 * d)), math.floor(w / (0.5 * d)),
              math.floor(w / d), math.ceil(w / d)}
        for k in ks:
            if k <= 0:
                continue
            h = w / k
            if h < 0.5 * d or h > 1.35 * d:
                continue
            for sh in _shapes_for_h(d, h):
                if sh.key() not in seen:
                    seen.add(sh.key())
                    out.append(sh)
    # strips narrower than d/2: two rows on the two edges, zig-zag with s = 2 sqrt(d^2 - w^2)
    # (below ~0.1 d a zig-zag gains nothing over a single row)
    narrow = Wall[(Wall >= 0.1 * d) & (Wall < 0.5 * d)]
    for w in narrow[np.argsort(-narrow)][:2]:
        s = 2.0 * math.sqrt(d * d - w * w)
        sh = _Shape(s, w, 0.5 * s, math.pi, "zig2")
        if sh.key() not in seen:
            seen.add(sh.key())
            out.append(sh)
    return out


# ---- numpy version of the scan (fallback without numba) ---------------------
def _intervals(E, TH, VV, h):
    """Row intervals for every group: returns (g, row, A, B) arrays (rotated frame)."""
    c = np.cos(TH)[:, None]
    sn = np.sin(TH)[:, None]
    X1 = E[None, :, 0] * c + E[None, :, 1] * sn
    Y1 = -E[None, :, 0] * sn + E[None, :, 1] * c
    X2 = E[None, :, 2] * c + E[None, :, 3] * sn
    Y2 = -E[None, :, 2] * sn + E[None, :, 3] * c
    ylo = np.minimum(Y1, Y2)
    yhi = np.maximum(Y1, Y2)
    dy = Y2 - Y1
    with np.errstate(divide="ignore", invalid="ignore"):
        dxdy = np.where(dy != 0, (X2 - X1) / np.where(dy != 0, dy, 1.0), 0.0)
    V = VV[:, None]
    js = np.floor(ylo / h - V).astype(np.int64)
    je = np.ceil(yhi / h - V).astype(np.int64) + 1
    k = np.where(yhi > ylo, je - js, 0).ravel()
    tot = int(k.sum())
    if tot == 0:
        z = np.zeros(0)
        return z.astype(np.int64), z, z, z
    pair = np.repeat(np.arange(k.size), k)
    off = np.arange(tot) - np.repeat(np.cumsum(k) - k, k)
    j = js.ravel()[pair] + off
    g = pair // E.shape[0]
    Y = (j + VV[g]) * h
    ok = (ylo.ravel()[pair] <= Y) & (Y < yhi.ravel()[pair])
    pair, j, g, Y = pair[ok], j[ok], g[ok], Y[ok]
    X = X1.ravel()[pair] + (Y - Y1.ravel()[pair]) * dxdy.ravel()[pair]
    if len(j) == 0:
        z = np.zeros(0)
        return z.astype(np.int64), z, z, z
    jmin = int(j.min())
    nj = int(j.max()) - jmin + 1
    key = g * nj + (j - jmin)
    order = np.lexsort((X, key))
    X = X[order]
    key = key[order]
    A, B, kk = X[0::2], X[1::2], key[0::2]
    gg = kk // nj
    row = (kk % nj + jmin) + VV[gg]
    return gg, row, A, B


def _scan_chunk(E, TH, VV, s, h, o):
    G = len(TH)
    cnt = np.zeros(G)
    ub = np.zeros(G)
    g, row, A, B = _intervals(E, TH, VV, h)
    if len(A) == 0:
        return cnt, ub
    shift = row * o
    a = (A - shift) / s
    L = (B - A) / s
    n = np.floor(L)
    f = L - n
    cnt += np.bincount(g, weights=n, minlength=G)
    st = a - np.floor(a)
    en = st + f
    w = en >= 1.0
    nw = int(w.sum())
    gg = np.concatenate([g, g, g[w], g[w]])
    pos = np.concatenate([st, np.where(w, 2.0, en), np.zeros(nw), en[w] - 1.0])
    typ = np.concatenate([np.zeros(len(st)), np.ones(len(st)), np.zeros(nw), np.ones(nw)])
    order = np.lexsort((typ, pos, gg))
    gg, pos, typ = gg[order], pos[order], typ[order]
    depth = np.cumsum(1.0 - 2.0 * typ)
    starts = np.flatnonzero(np.r_[True, gg[1:] != gg[:-1]])
    # depth is cumulative over all groups: subtract the depth before each group
    before = np.r_[0.0, depth[:-1]][starts]
    sizes = np.diff(np.r_[starts, len(gg)])
    depth = depth - np.repeat(before, sizes)
    gmax = np.maximum.reduceat(depth, starts)
    cnt[gg[starts]] += gmax
    hit = np.flatnonzero(depth == np.repeat(gmax, sizes))
    first = hit[np.r_[True, gg[hit[1:]] != gg[hit[:-1]]]]
    nxt = np.minimum(pos[np.minimum(first + 1, len(pos) - 1)], 1.0)
    ub[gg[first]] = 0.5 * (pos[first] + nxt)
    return cnt, ub


def _np_scan(E, TH, VV, SS, HH, OO, chunk=400000):
    """numpy scan for groups with possibly different shapes."""
    G = len(TH)
    cnt = np.zeros(G)
    ub = np.zeros(G)
    keys = np.stack([SS, HH, OO], axis=1)
    uk, inv = np.unique(keys, axis=0, return_inverse=True)
    inv = inv.ravel()
    per = max(1, chunk // (3 * len(E) + 16))
    for i, (s, h, o) in enumerate(uk):
        m = np.flatnonzero(inv == i)
        for g0 in range(0, len(m), per):
            mm = m[g0:g0 + per]
            cnt[mm], ub[mm] = _scan_chunk(E, TH[mm], VV[mm], s, h, o)
    return cnt, ub


def _np_lattice_points(E, th, shape, v, u):
    """Points of lattice (th, shape, v, u) inside the polygon with edges E."""
    g, row, A, B = _intervals(E, np.array([th]), np.array([v]), shape.h)
    if len(A) == 0:
        return np.zeros((0, 2))
    shift = row * shape.o
    a = (A - shift) / shape.s
    b = (B - shift) / shape.s
    i0 = np.ceil(a - u).astype(np.int64)
    i1 = np.floor(b - u).astype(np.int64)
    c = np.maximum(i1 - i0 + 1, 0)
    rep = np.repeat(np.arange(len(c)), c)
    ii = i0[rep] + np.arange(int(c.sum())) - np.repeat(np.cumsum(c) - c, c)
    xr = (ii + u) * shape.s + shift[rep]
    yr = row[rep] * shape.h
    return _unrot(np.column_stack([xr, yr]), th)


# ---- numba kernels of the scan -----------------------------------------------
@_jit()
def _nb_rows(x1, y1, ylo, yhi, dxdy, v, h, js, xs, xo, st, R, A, B):
    """Row intervals for one row phase v (edges pre-rotated). Returns number of intervals."""
    m = x1.shape[0]
    n = 0
    jlo = 1 << 60
    jhi = -(1 << 60)
    for e in range(m):
        j0 = int(math.floor(ylo[e] / h - v))
        j1 = int(math.ceil(yhi[e] / h - v)) + 1
        for j in range(j0, j1):
            Y = (j + v) * h
            if ylo[e] <= Y and Y < yhi[e]:
                js[n] = j
                xs[n] = x1[e] + (Y - y1[e]) * dxdy[e]
                n += 1
                if j < jlo:
                    jlo = j
                if j > jhi:
                    jhi = j
    if n == 0:
        return 0
    nr = jhi - jlo + 1
    for r in range(nr + 1):
        st[r] = 0
    for i in range(n):
        st[js[i] - jlo + 1] += 1
    for r in range(nr):
        st[r + 1] += st[r]
    for i in range(n):
        r = js[i] - jlo
        xo[st[r]] = xs[i]
        st[r] += 1
    for r in range(nr, 0, -1):
        st[r] = st[r - 1]
    st[0] = 0
    t = 0
    for r in range(nr):
        a0 = st[r]
        a1 = st[r + 1]
        for i in range(a0 + 1, a1):
            x = xo[i]
            q = i - 1
            while q >= a0 and xo[q] > x:
                xo[q + 1] = xo[q]
                q -= 1
            xo[q + 1] = x
        rv = (jlo + r) + v
        for i in range(a0, a1 - 1, 2):
            R[t] = rv
            A[t] = xo[i]
            B[t] = xo[i + 1]
            t += 1
    return t


@_jit()
def _nb_sort(a, n):
    """In-place shell sort of a[:n]."""
    gap = 1
    while gap < n // 3:
        gap = 3 * gap + 1
    while gap >= 1:
        for i in range(gap, n):
            x = a[i]
            j = i
            while j >= gap and a[j - gap] > x:
                a[j] = a[j - gap]
                j -= gap
            a[j] = x
        gap //= 3


@_jit()
def _nb_prep(ex1, ey1, ex2, ey2, th, h):
    c = math.cos(th)
    sn = math.sin(th)
    m = ex1.shape[0]
    x1 = np.empty(m)
    y1 = np.empty(m)
    ylo = np.empty(m)
    yhi = np.empty(m)
    dxdy = np.empty(m)
    k = 0
    cap = 0
    for e in range(m):
        a = ex1[e] * c + ey1[e] * sn
        b = -ex1[e] * sn + ey1[e] * c
        a2 = ex2[e] * c + ey2[e] * sn
        b2 = -ex2[e] * sn + ey2[e] * c
        if b == b2:
            continue
        x1[k] = a
        y1[k] = b
        ylo[k] = min(b, b2)
        yhi[k] = max(b, b2)
        dxdy[k] = (a2 - a) / (b2 - b)
        cap += int(math.ceil(yhi[k] / h) - math.floor(ylo[k] / h)) + 3
        k += 1
    return x1[:k], y1[:k], ylo[:k], yhi[:k], dxdy[:k], cap


@_jit()
def _nb_scan(ex1, ey1, ex2, ey2, TH, VV, SS, HH, OO, cnt, ub):
    """Exact lattice count for every group g = (angle TH, row phase VV, shape SS/HH/OO).

    Every row meets the polygon in intervals [A, B]; an interval of length L
    (in units of s) holds floor(L) points plus one more iff the in-row phase u
    lies on a closed arc of [0, 1).  The best u is the point of maximal arc
    depth (sort + sweep).  Groups with equal angle should be consecutive."""
    G = TH.shape[0]
    m = ex1.shape[0]
    x1 = np.empty(m)
    y1 = np.empty(m)
    ylo = np.empty(m)
    yhi = np.empty(m)
    dxdy = np.empty(m)
    k = 0
    ymin = 0.0
    ymax = 0.0
    cur = np.nan
    cap_alloc = 16
    js = np.empty(cap_alloc, np.int64)
    xs = np.empty(cap_alloc)
    xo = np.empty(cap_alloc)
    R = np.empty(cap_alloc)
    A = np.empty(cap_alloc)
    B = np.empty(cap_alloc)
    pos = np.empty(2 * cap_alloc)
    ep = np.empty(cap_alloc)
    st = np.empty(16, np.int64)
    for g in range(G):
        th = TH[g]
        h = HH[g]
        s = SS[g]
        o = OO[g]
        if not (th == cur):
            cur = th
            c = math.cos(th)
            sn = math.sin(th)
            k = 0
            ymin = 1e300
            ymax = -1e300
            for e in range(m):
                a = ex1[e] * c + ey1[e] * sn
                b = -ex1[e] * sn + ey1[e] * c
                a2 = ex2[e] * c + ey2[e] * sn
                b2 = -ex2[e] * sn + ey2[e] * c
                if b == b2:
                    continue
                x1[k] = a
                y1[k] = b
                ylo[k] = min(b, b2)
                yhi[k] = max(b, b2)
                dxdy[k] = (a2 - a) / (b2 - b)
                if ylo[k] < ymin:
                    ymin = ylo[k]
                if yhi[k] > ymax:
                    ymax = yhi[k]
                k += 1
        if k == 0:
            cnt[g] = 0.0
            ub[g] = 0.0
            continue
        cap = 0
        for e in range(k):
            cap += int(math.ceil(yhi[e] / h) - math.floor(ylo[e] / h)) + 3
        if cap > cap_alloc:
            cap_alloc = cap
            js = np.empty(cap_alloc, np.int64)
            xs = np.empty(cap_alloc)
            xo = np.empty(cap_alloc)
            R = np.empty(cap_alloc)
            A = np.empty(cap_alloc)
            B = np.empty(cap_alloc)
            pos = np.empty(2 * cap_alloc)
            ep = np.empty(cap_alloc)
        nr = int(math.ceil((ymax - ymin) / h)) + 6
        if nr + 2 > st.shape[0]:
            st = np.empty(nr + 2, np.int64)
        K = _nb_rows(x1[:k], y1[:k], ylo[:k], yhi[:k], dxdy[:k], VV[g], h, js, xs, xo, st, R, A, B)
        if K == 0:
            cnt[g] = 0.0
            ub[g] = 0.0
            continue
        base = 0.0
        ns = 0
        ne = 0
        for q in range(K):
            a = (A[q] - R[q] * o) / s
            L = (B[q] - A[q]) / s
            nn = math.floor(L)
            f = L - nn
            base += nn
            st0 = a - math.floor(a)
            en = st0 + f
            pos[ns] = st0
            ns += 1
            if en >= 1.0:
                pos[ns] = 0.0
                ns += 1
                ep[ne] = en - 1.0
            else:
                ep[ne] = en
            ne += 1
        _nb_sort(pos, ns)
        _nb_sort(ep, ne)
        depth = 0
        best = -1
        bpos = 0.0
        bnext = 1.0
        i = 0
        j = 0
        while i < ns:
            if j >= ne or pos[i] <= ep[j]:
                depth += 1
                if depth > best:
                    best = depth
                    bpos = pos[i]
                    nx = 2.0
                    if i + 1 < ns:
                        nx = pos[i + 1]
                    if j < ne and ep[j] < nx:
                        nx = ep[j]
                    bnext = nx
                i += 1
            else:
                depth -= 1
                j += 1
        if bnext > 1.0:
            bnext = 1.0
        cnt[g] = base + best
        ub[g] = 0.5 * (bpos + bnext)


@_jit()
def _nb_points(ex1, ey1, ex2, ey2, th, v, u, s, h, o):
    """Points of one lattice inside the polygon (edges ex1..ey2)."""
    x1, y1, ylo, yhi, dxdy, cap = _nb_prep(ex1, ey1, ex2, ey2, th, h)
    if x1.shape[0] == 0:
        return np.empty((0, 2))
    js = np.empty(cap, np.int64)
    xs = np.empty(cap)
    xo = np.empty(cap)
    nrmax = int(math.ceil((yhi.max() - ylo.min()) / h)) + 4
    st = np.empty(nrmax + 2, np.int64)
    R = np.empty(cap)
    A = np.empty(cap)
    B = np.empty(cap)
    K = _nb_rows(x1, y1, ylo, yhi, dxdy, v, h, js, xs, xo, st, R, A, B)
    c = math.cos(th)
    sn = math.sin(th)
    n = 0
    for k in range(K):
        a = (A[k] - R[k] * o) / s
        L = (B[k] - A[k]) / s
        i0 = math.ceil(a - u)
        i1 = math.floor(a + L - u)
        if i1 >= i0:
            n += int(i1 - i0 + 1)
    out = np.empty((n, 2))
    t = 0
    for k in range(K):
        sh = R[k] * o
        a = (A[k] - sh) / s
        L = (B[k] - A[k]) / s
        i0 = math.ceil(a - u)
        i1 = math.floor(a + L - u)
        yr = R[k] * h
        i = i0
        while i <= i1:
            xr = (i + u) * s + sh
            out[t, 0] = xr * c - yr * sn
            out[t, 1] = xr * sn + yr * c
            t += 1
            i += 1
    return out


def _cols(E):
    return tuple(np.ascontiguousarray(E[:, i]) for i in range(4))


# numba's on-disk cache stores the name of the defining module and re-imports it
# when a cached kernel is loaded.  This file may be imported under different
# names (package import in the GUI, importlib spec loading in scripts), so the
# kernels are attached to one fixed, always importable stub module name.
_KMOD = "_optigeos_max_packing_kernels"


def _pin_kernel_module():
    if _nb is None:
        return
    mod = sys.modules.get(_KMOD)
    if mod is None:
        mod = types.ModuleType(_KMOD)
        sys.modules[_KMOD] = mod
    g = globals()
    for k, v in g.items():
        if not k.startswith("__"):
            setattr(mod, k, v)
    for name in _KERNEL_OPTS:
        f = g.get(name)
        if hasattr(f, "py_func"):
            f.py_func.__module__ = _KMOD


_pin_kernel_module()


def _scan_groups(E, cols, TH, VV, SS, HH, OO):
    """Counts and optimal in-row phases for groups g = (TH, VV, SS, HH, OO)[g]."""
    G = len(TH)
    cnt = np.zeros(G)
    ub = np.zeros(G)
    if G == 0 or len(E) == 0:
        return cnt, ub
    if not _STATE["kernels"]:
        return _np_scan(E, TH, VV, SS, HH, OO)
    f = np.ascontiguousarray
    _nb_scan(*cols, f(TH, dtype=float), f(VV, dtype=float), f(SS, dtype=float), f(HH, dtype=float),
             f(OO, dtype=float), cnt, ub)
    return cnt, ub


def _lattice_points(E, cols, th, shape, v, u):
    """Points of the lattice (th, shape, v, u) inside the polygon with edges E."""
    if len(E) == 0:
        return np.zeros((0, 2))
    if not _STATE["kernels"]:
        return _np_lattice_points(E, th, shape, v, u)
    return _nb_points(*cols, float(th), float(v), float(u), shape.s, shape.h, shape.o)


class _Cand:
    __slots__ = ("n", "th", "shape", "v", "u")

    def __init__(self, n, th, shape, v, u):
        self.n, self.th, self.shape, self.v, self.u = float(n), float(th), shape, float(v), float(u)


class _Searcher:
    """Exact lattice search on one region (scan polygon = region grown by _EXPAND)."""

    def __init__(self, region, d):
        self.region = region
        self.d = d
        self.E = _edges(_grow(region))
        self.V = _vertices(region)
        self.dirs = _edge_dirs(region, d)
        self.cols = _cols(self.E)
        self.cands = []
        self.spent = 0.0          # cost units used so far (deterministic effort cap)
        # cost of one group evaluation ~ edges + row/edge crossings (sorted per row)
        plen = float(np.hypot(self.E[:, 2] - self.E[:, 0], self.E[:, 3] - self.E[:, 1]).sum())
        self.gcost = len(self.E) + 3.0 * plen / d

    def run(self, tasks, nv, nsnap=16, deadline=math.inf, budget=1e6, cap=math.inf):
        """tasks: list of (shape, [angles]).  Every angle is evaluated with nv uniform row
        phases plus the phases that put a row through the lowest / highest vertices.  Groups
        are sent to the kernel in batches of bounded cost; the deadline and the cost cap
        (total units, deterministic) are checked between batches (the first batch always
        runs)."""
        base = (np.arange(nv) + 0.5) / nv
        V = self.V
        items = []
        for shape, angs in tasks:
            angs = np.asarray(angs, dtype=float)
            na = len(angs)
            if na == 0:
                continue
            if len(V):
                yr = -np.sin(angs)[:, None] * V[None, :, 0] + np.cos(angs)[:, None] * V[None, :, 1]
                if yr.shape[1] > nsnap:
                    o = np.argsort(yr, axis=1, kind="stable")
                    yr = np.take_along_axis(yr, np.c_[o[:, :nsnap // 2], o[:, -nsnap // 2:]], axis=1)
                vv = np.hstack([np.broadcast_to(base, (na, nv)), np.mod(yr / shape.h, 1.0)])
            else:
                vv = np.broadcast_to(base, (na, nv))
            items.append((shape, angs, np.ascontiguousarray(vv)))
        m = max(self.gcost, 1.0)
        # split tasks with many groups so that one kernel call costs <= budget
        split = []
        for shape, angs, vv in items:
            per = max(1, int(budget // (vv.shape[1] * m)))
            for a0 in range(0, len(angs), per):
                split.append((shape, angs[a0:a0 + per], vv[a0:a0 + per]))
        items = split
        i = 0
        while i < len(items):
            j, cost = i, 0.0
            while j < len(items) and (j == i or cost + items[j][2].size * m <= budget):
                cost += items[j][2].size * m
                j += 1
            batch = items[i:j]
            TH = np.concatenate([np.repeat(a, vv.shape[1]) for _, a, vv in batch])
            VV = np.concatenate([vv.ravel() for _, _, vv in batch])
            SS = np.concatenate([np.full(vv.size, sh.s) for sh, _, vv in batch])
            HH = np.concatenate([np.full(vv.size, sh.h) for sh, _, vv in batch])
            OO = np.concatenate([np.full(vv.size, sh.o) for sh, _, vv in batch])
            cnt, ub = _scan_groups(self.E, self.cols, TH, VV, SS, HH, OO)
            self.spent += cost
            off = 0
            for shape, angs, vv in batch:
                na, k = vv.shape
                c = cnt[off:off + na * k].reshape(na, k)
                best = np.argmax(c, axis=1)
                for a in range(na):
                    q = off + a * k + best[a]
                    self.cands.append(_Cand(cnt[q], TH[q], shape, VV[q], ub[q]))
                off += na * k
            i = j
            if time.perf_counter() > deadline or self.spent > cap:
                break

    def top(self, k, ub=math.inf, max_zig=2):
        """Best k candidates (distinct angle / shape).  Counts above the upper bound ub
        can only come from two-row zig-zags ("zig2") that are invalid outside narrow
        strips; they are skipped, and at most max_zig zig-zags are taken, so that
        they cannot crowd out the valid lattices."""
        cs = sorted(self.cands, key=lambda c: -c.n)
        out = []
        nzig = 0
        for c in cs:
            if len(out) >= k:
                break
            if c.n > ub or (c.shape.name == "zig2" and nzig >= max_zig):
                continue
            if any(abs(c.th - o.th) < 1e-9 and c.shape is o.shape for o in out):
                continue
            nzig += c.shape.name == "zig2"
            out.append(c)
        return out


# search effort: angles of the triangular / other lattices, uniform row phases (+ vertex
# snaps), refinement of the best candidates, edge directions used, strip widths fitted
_EFFORT = (
    dict(n_tri=12, n_gen=6, nv=12, nsnap=8, nv_fine=48, refine=6, jitter=3, topk=4, kdirs=4, kfit=3),
    dict(n_tri=30, n_gen=12, nv=16, nsnap=16, nv_fine=64, refine=10, jitter=4, topk=6, kdirs=8, kfit=4),
    dict(n_tri=60, n_gen=24, nv=24, nsnap=16, nv_fine=96, refine=16, jitter=5, topk=8, kdirs=10, kfit=6),
)


def _exact_search(region, d, effort, deadline=math.inf, cap=4e7):
    """Good lattice candidates for region (sorted by exact count) and the searcher.

    cap bounds the total scan cost (units of _Searcher.gcost, ~0.5-1 s), so that
    areas with very long boundaries get a coarser but deterministic search."""
    S = _Searcher(region, d)
    S.dirs = S.dirs[:effort["kdirs"]]
    ub = _upper_bound(region, d)
    n_tri, n_gen, nv = effort["n_tri"], effort["n_gen"], effort["nv"]
    gen = []
    for sh in _generic_shapes(d):
        P = sh.period
        n = n_tri if sh.name == "tri" else n_gen
        angs = [i * P / n for i in range(n)]
        for a in S.dirs:
            angs.append(a % P)
            if sh.name != "tri":
                angs.append((a - math.atan2(sh.h, sh.o)) % P)
                angs.append((a - math.atan2(sh.h, sh.o - sh.s)) % P)
        gen.append((sh, sorted(set(round(x, 12) for x in angs))))
    fit = []
    for a in S.dirs:
        for sh in _fit_shapes(region, a, d, effort["kfit"]):
            fit.append((sh, [a % sh.period]))
    # most valuable first (the deadline may cut the list): triangular, fitted, others
    tasks = gen[:1] + fit + gen[1:]
    S.run(tasks, nv, effort["nsnap"], deadline, cap=0.75 * cap)
    # refinement: angle jitter + finer phases around the best candidates
    if time.perf_counter() < deadline and S.spent < cap:
        rtasks = []
        for c in S.top(effort["refine"], ub):
            step = c.shape.period / (n_tri if c.shape.name == "tri" else n_gen) / 2
            angs = [c.th]
            for k in range(effort["jitter"]):
                angs += [c.th - step / 2 ** k, c.th + step / 2 ** k]
            rtasks.append((c.shape, angs))
        S.run(rtasks, effort["nv_fine"], effort["nsnap"], deadline, cap=cap)
    return S.top(effort["topk"], ub), S


def _exact_lattices(region, d, level, deadline=math.inf, cap=4e7):
    """Best exact-scan lattices of region as validated point sets (largest first)."""
    cands, S = _exact_search(region, d, _EFFORT[level], deadline, cap)
    out = []
    for c in cands:
        P = _lattice_points(S.E, S.cols, c.th, c.shape, c.v, c.u)
        out.append(_valid_subset(P, region, d))
    out.sort(key=lambda P: -len(P))
    return out


# ============================================================================
# 5. lattice starts of the relaxation (sampled shifts, edge-anchored rows)
# ============================================================================


def _basis(theta, s, h, o):
    """Lattice basis a = s*u, b = o*u + h*v (u = row direction)."""
    c, si = math.cos(theta), math.sin(theta)
    u = np.array([c, si])
    v = np.array([-si, c])
    return s * u, o * u + h * v


def _shape_from_h(h, dl):
    """Densest (s, o) for row spacing h with min distance dl (rows offset by s/2)."""
    s = max(dl, 2.0 * math.sqrt(max(dl * dl - h * h, 0.0)))
    return s, 0.5 * s


def _lattice_cover(a, b, geo, origin):
    """Lattice points origin + i a + j b that can lie in the region for any
    shift within one cell, ordered by (j, i).

    Points of the bounding box farther than one cell from the region are
    dropped.  For regions much smaller than their bounding box (diagonal
    strips, sparse multi-part clusters) the points are enumerated per grid
    cell near the region, so the cost follows the area, not the bounding box."""
    x0, y0, x1, y1 = geo.bounds
    Bm = np.column_stack([a, b])
    inv = np.linalg.inv(Bm)
    ext = math.hypot(*a) + math.hypot(*b) + 1e-9
    corners = np.array([[x0 - ext, y0 - ext], [x1 + ext, y0 - ext], [x0 - ext, y1 + ext],
                        [x1 + ext, y1 + ext]]) - origin
    ij = corners @ inv.T
    i0, j0 = np.floor(ij.min(0)) - 1
    i1, j1 = np.ceil(ij.max(0)) + 1
    ni, nj = int(i1 - i0 + 1), int(j1 - j0 + 1)
    I = None
    if float(ni) * nj > 2e4 and geo.region.area < 0.3 * (x1 - x0 + 2 * ext) * (y1 - y0 + 2 * ext):
        # sparse region: lattice index boxes of 4 x 4 blocks of grid cells near it
        g = geo.g
        BS = 4
        nbx = (geo.nx + BS - 1) // BS
        cells = np.flatnonzero(geo.cs >= -(ext + 0.75 * g + 1e-9))
        blk = np.unique((cells // geo.nx // BS) * nbx + (cells % geo.nx) // BS)
        side = BS * g
        la = math.hypot(*a)
        hrow = abs(a[0] * b[1] - a[1] * b[0]) / la
        est = len(blk) * (side / la + 2.0) * (side / hrow + 2.0)
        if est < 0.5 * ni * nj:                  # cheaper than the full index box
            cx = geo.gx0 + (blk % nbx) * side - origin[0]
            cy = geo.gy0 + (blk // nbx) * side - origin[1]
            lo_i = np.full(len(blk), np.inf)
            hi_i = np.full(len(blk), -np.inf)
            lo_j, hi_j = lo_i.copy(), hi_i.copy()
            for ox, oy in ((0.0, 0.0), (side, 0.0), (0.0, side), (side, side)):
                ci = inv[0, 0] * (cx + ox) + inv[0, 1] * (cy + oy)
                cj = inv[1, 0] * (cx + ox) + inv[1, 1] * (cy + oy)
                lo_i, hi_i = np.minimum(lo_i, ci), np.maximum(hi_i, ci)
                lo_j, hi_j = np.minimum(lo_j, cj), np.maximum(hi_j, cj)
            bi0 = np.clip(np.floor(lo_i - 1e-6), i0, i1).astype(np.int64)
            bi1 = np.clip(np.ceil(hi_i + 1e-6), i0, i1).astype(np.int64)
            bj0 = np.clip(np.floor(lo_j - 1e-6), j0, j1).astype(np.int64)
            bj1 = np.clip(np.ceil(hi_j + 1e-6), j0, j1).astype(np.int64)
            wi = bi1 - bi0 + 1
            wj = bj1 - bj0 + 1
            tot = wi * wj
            rep_ = np.repeat(np.arange(len(blk)), tot)
            k = np.arange(int(tot.sum())) - np.repeat(np.cumsum(tot) - tot, tot)
            ii = bi0[rep_] + k % wi[rep_]
            jj = bj0[rep_] + k // wi[rep_]
            key = np.unique((jj - int(j0)) * ni + (ii - int(i0)))
            I = (key % ni + i0).astype(float)
            J = (key // ni + j0).astype(float)
    if I is None:
        I, J = np.meshgrid(np.arange(i0, i1 + 1), np.arange(j0, j1 + 1))
        I, J = I.ravel(), J.ravel()
    P = origin + np.outer(I, a) + np.outer(J, b)
    m = (P[:, 0] >= x0 - ext) & (P[:, 0] <= x1 + ext) & (P[:, 1] >= y0 - ext) & (P[:, 1] <= y1 + ext)
    P = P[m]
    return np.ascontiguousarray(P[geo.near(P, ext)])


def _edge_rows(geo, d, dl, max_edges=8):
    """Edge-anchored lattice candidates: rows parallel to a long boundary edge,
    one row on the edge, row spacing h fitted to the widths between this edge
    and the antiparallel edges facing it (k rows exactly fill the width; for
    widths < d/2 a two-row zig-zag)."""
    S = geo.SEG
    A, B = S[:, :2], S[:, 2:4]
    E = B - A
    L = np.hypot(E[:, 0], E[:, 1])
    U = E / L[:, None]
    V = np.column_stack([-U[:, 1], U[:, 0]])                 # inward normal (region left)
    order = np.argsort(-L)
    h_hex = dl * math.sqrt(3) / 2
    out = []
    used = []
    proj_e = None
    for e in order[:max_edges]:
        if L[e] < 1.5 * d:
            break
        th = math.atan2(U[e, 1], U[e, 0])
        c1 = float(V[e] @ A[e])
        key = (round(th % (2 * math.pi), 6), round(c1, 6))
        if key in used:
            continue
        used.append(key)
        # widths to facing antiparallel edges with overlapping extent (vectorised)
        ue0, ue1 = sorted((U[e] @ A[e], U[e] @ B[e]))
        anti = (L >= 0.5 * d) & (U @ U[e] <= -0.999)
        w_all = A @ V[e] - c1
        ua, ub_ = A @ U[e], B @ U[e]
        uf0, uf1 = np.minimum(ua, ub_), np.maximum(ua, ub_)
        ovl = np.minimum(ue1, uf1) - np.maximum(ue0, uf0) > 0.5 * d
        Ws = w_all[anti & ovl & (w_all >= 0.1 * d)]
        hs = {round(h_hex, 12)}
        wset = sorted(set(round(float(w), 9) for w in Ws))
        for W in [w for w in wset if w < 0.5 * dl][:2]:   # narrow strip: two rows on its edges
            hs.add(round(W, 12))
        for W in [w for w in wset if w > 0.4 * d][:6]:
            k_hex = int(math.floor(W / h_hex)) + 1
            ks = range(2, int(W / (0.5 * dl)) + 2) if W < 6 * d else range(k_hex, k_hex + 3)
            for k in ks:
                h = W / (k - 1)
                if 0.5 * dl <= h <= 1.25 * dl:
                    hs.add(round(h, 12))
        # anchor positions along the row: both edge end points and collinear vertices
        rel = A - A[e]
        col = np.abs(rel @ V[e]) < 1e-9
        ts = np.unique(np.concatenate([[0.0, L[e]], rel[col] @ U[e]]))
        for h in sorted(hs):
            s, o = _shape_from_h(h, dl)
            out.append((th, s, h, o, A[e].copy(), ts))
            if h >= dl:
                out.append((th, dl, h, 0.0, A[e].copy(), ts))      # square-like rows
    return out


def _lattice_search(geo, d, rng, keep=6, clock=None):
    """Best few lattice packings (point arrays) of the region (sampled shifts).

    Two kinds of candidates are scored by the number of lattice points inside:
    (i) triangular lattices at many angles with the shift found on a TxT grid
    in the lattice cell and refined by pattern search, (ii) edge-anchored
    (possibly sheared) lattices with rows on long edges, shift sampled along
    the row direction only.  The evaluations are charged to `clock` (work
    units); once 30 % of its budget is used, no new candidates are scored."""
    dl = d
    x0, y0, x1, y1 = geo.bounds
    origin = np.array([x0, y0])
    h_hex = dl * math.sqrt(3) / 2
    s_hex, o_hex = _shape_from_h(h_hex, dl)
    G = geo.G
    n_est = geo.region.area / (h_hex * dl)
    big = n_est > 1500
    results = []          # (count, theta, s, h, o, shift-vector, anchored)
    covers = {}

    def cover(theta, s, h, o):
        key = (theta, s, h, o)
        if key not in covers:
            if len(covers) > 64:
                covers.clear()
            a, b = _basis(theta, s, h, o)
            covers[key] = _lattice_cover(a, b, geo, origin)
        return covers[key]

    def evaluate(theta, s, h, o, shifts_uv=None, shifts_xy=None):
        a, b = _basis(theta, s, h, o)
        P = cover(theta, s, h, o)
        Bm = np.column_stack([a, b])
        if shifts_uv is None:
            shifts_uv = np.linalg.solve(Bm, np.asarray(shifts_xy).T).T
        shifts_uv = shifts_uv - np.floor(shifts_uv)          # reduce into the cell
        shifts_xy = shifts_uv @ Bm.T
        cnt, ops = _count_shifts(P, np.ascontiguousarray(shifts_xy), -TOL, *G)
        if clock is not None:
            clock.add(_Clock.C_OP * ops)
        k = int(np.argmax(cnt))
        return int(cnt[k]), shifts_xy[k].copy()

    T = 7 if big else 10
    uv = (np.stack(np.meshgrid(np.arange(T), np.arange(T)), -1).reshape(-1, 2) + 0.5) / T
    n_uni = 12 if big else 30

    def late():
        return clock is not None and len(results) >= 2 and clock.over(0.3)

    # (i) free triangular lattices
    for th in np.linspace(0, math.pi / 3, n_uni, endpoint=False):
        if late():
            break
        c, w = evaluate(th, s_hex, h_hex, o_hex, shifts_uv=uv)
        results.append([c, th, s_hex, h_hex, o_hex, w, False])
    # (ii) edge anchored lattices
    Tu = 24 if big else 40
    tt = (np.arange(Tu) + 0.5) / Tu
    for (th, s, h, o, anchor, ts) in _edge_rows(geo, d, dl):
        if late():
            break
        u = np.array([math.cos(th), math.sin(th)])
        t_all = np.concatenate([np.mod(ts, s), tt * s])
        shifts = (anchor - origin) + np.outer(t_all, u)
        c, w = evaluate(th, s, h, o, shifts_xy=shifts)
        results.append([c, th, s, h, o, w, True])
    results.sort(key=lambda r: -r[0])

    # refinement of the best distinct candidates
    out = []
    seen = []
    for r in results:
        if len(out) >= keep:
            break
        c0, th, s, h, o, w, anchored = r
        sig = (round(th, 5), round(s, 6), round(h, 6), round(o, 6))
        if sig in seen:
            continue
        seen.append(sig)
        a, b = _basis(th, s, h, o)
        if late():
            pass                                    # no time: skip refinement
        elif anchored:
            u = a / np.hypot(*a)
            step = s / Tu
            for _ in range(3):
                cand = w + np.outer(rng.uniform(-1, 1, 24) * step, u)
                c, w2 = evaluate(th, s, h, o, shifts_xy=np.vstack([w, cand]))
                if c >= c0:
                    c0, w = c, w2
                step *= 0.4
        else:
            step_t, step_w = math.radians(1.0), 0.6 / T
            for _ in range(3):
                for dt in (0.0, -step_t, step_t):
                    a2, b2 = _basis(th + dt, s, h, o)
                    w_uv = np.linalg.solve(np.column_stack([a2, b2]), w)
                    cand = w_uv + rng.uniform(-1, 1, size=(24, 2)) * step_w
                    c, w2 = evaluate(th + dt, s, h, o, shifts_uv=np.vstack([w_uv, cand]))
                    if c > c0 or (dt == 0.0 and c >= c0):
                        c0, w, th = c, w2, th + dt
                step_t *= 0.5
                step_w *= 0.5
        a, b = _basis(th, s, h, o)
        Bm = np.column_stack([a, b])
        w_uv = np.linalg.solve(Bm, w)
        w = Bm @ (w_uv - np.floor(w_uv))
        P = cover(th, s, h, o) + w
        P = P[geo.inside(P)]
        out.append(_greedy_filter(P, d))           # (two-row zig-zags are valid in strips only)
    return out


def _boundary_ring(region, d):
    """BHEs walked along every boundary ring with chord spacing d (a
    'boundary-hugging' row), filtered to pairwise distance >= d."""
    pts = []
    for poly in _polygons_of(region):
        for ring in [poly.exterior, *poly.interiors]:
            C = np.asarray(ring.coords, dtype=float)[:, :2]
            seg = np.hypot(*np.diff(C, axis=0).T)
            cum = np.concatenate([[0.0], np.cumsum(seg)])
            L = cum[-1]
            if L < d:
                continue
            n = int(math.ceil(L / (d / 40.0)))
            t = np.linspace(0.0, L, n, endpoint=False)       # dense samples along the ring
            F = np.column_stack([np.interp(t, cum, C[:, 0]), np.interp(t, cum, C[:, 1])])
            sel = [F[0]]
            cur = F[0]
            for p in F[1:]:
                if (p[0] - cur[0]) ** 2 + (p[1] - cur[1]) ** 2 >= d * d:
                    sel.append(p)
                    cur = p
            if len(sel) > 1 and np.hypot(*(sel[-1] - sel[0])) < d:
                sel.pop()
            pts.extend(sel)
    if not pts:
        return np.zeros((0, 2))
    return _greedy_filter(np.array(pts), d)


def _greedy_filter(P, d):
    """Keep points in order if they are >= d away from all points kept so far."""
    P = np.asarray(P, dtype=float).reshape(-1, 2)
    if len(P) < 2:
        return P
    tree = cKDTree(P)
    if len(tree.query_pairs(d - 1.5 * TOL, output_type="ndarray")) == 0:
        return P                                   # already valid (the usual case)
    keep = np.ones(len(P), bool)
    for i, nb_ in enumerate(tree.query_ball_point(P, d - 1.5 * TOL)):
        if keep[i]:
            for j in nb_:
                if j > i:
                    keep[j] = False
    return P[keep]


def _random_lattice(geo, d, rng):
    """Triangular lattice with random orientation and shift (diversification)."""
    a, b = _basis(rng.uniform(0.0, math.pi / 3), d, d * math.sqrt(3) / 2, d / 2)
    origin = np.array(geo.bounds[:2])
    P = _lattice_cover(a, b, geo, origin) + rng.uniform() * a + rng.uniform() * b
    return P[geo.inside(P)]


# ============================================================================
# 6. vacancy search + insert-and-relax (stateful packer)
# ============================================================================


class _Clock:
    """Budget of one cluster improvement.

    The budget is counted in deterministic *work units* estimated from
    operation counts (relaxation kernel operations, insertion attempts,
    vacancy samples scanned), calibrated to roughly one second per unit on a
    current desktop CPU.  Phase cut-offs therefore do not depend on the
    machine load, and the result is reproducible.  The wall-clock `deadline`
    (safety cap or time limit) is a hard stop on top of that."""

    # calibration of the work model (least squares on benchmark runs)
    C_OP = 1.6e-9        # per elementary operation of the relaxation kernel
    C_CALL = 1.0e-4      # per relaxation call
    C_ATT = 4.5e-4       # per insertion attempt (python overhead, window set-up)
    C_SCAN = 5.9e-9      # per vacancy sample scanned when choosing an insertion
    C_SETUP = 2.5e-5     # per expected BHE: vacancy samples, first fill
    C_GRID = 6.0e-7      # per vertex and boundary length / d: segment lists of the sdf grid

    def __init__(self, budget, deadline):
        self.deadline = deadline
        self.budget = budget
        self.work = 0.0

    def add(self, w):
        self.work += w

    def used(self):
        return self.work

    def over(self, frac=1.0):
        """True when frac of the budget is used up (or the deadline passed)."""
        return self.work > frac * self.budget or time.perf_counter() > self.deadline


class _Packer:
    """Holds the current packing P, a cloud of vacancy samples Q and, for every
    sample, its clearance r = distance to the nearest BHE."""

    def __init__(self, geo, d, rng, clock):
        self.geo = geo
        self.d = d
        self.rng = rng
        self.clock = clock
        # penalty targets: no padding (a padded target would push BHEs that are
        # jammed against fixed neighbours / the boundary into infeasibility)
        self.D = d
        self.Sb = 0.0
        self.wb = 1.0
        self.tol = TOL
        self.plateau = 0.6          # early stop of failing relaxations
        self.ils_vac = 0.0          # ILS: probability of a vacancy-centred hole
        self.skin = 0.35 * d
        # vacancy samples: interior grid (only in grid cells meeting the region,
        # so memory follows the area, not the bounding box) + boundary samples
        # + vertices
        x0, y0, x1, y1 = geo.bounds
        area = geo.region.area
        hs = d / 7.0 if area < 3000 * d * d else d / 5.0
        while area / (hs * hs) > 6e5:
            hs *= 1.2
        Q = [self._grid_samples(geo, hs)]
        Sg = geo.SEG
        AB = Sg[:, 2:4] - Sg[:, :2]
        Ls = np.hypot(AB[:, 0], AB[:, 1])
        ks = np.maximum(1, (Ls / hs).astype(np.int64))
        rep = np.repeat(np.arange(len(Sg)), ks)
        t = (np.arange(int(ks.sum())) - np.repeat(np.cumsum(ks) - ks, ks) + 0.5) / ks[rep]
        nrm = np.column_stack([-AB[:, 1], AB[:, 0]]) / Ls[:, None]      # inward
        Q.append(Sg[rep, :2] + t[:, None] * AB[rep] + 1e-6 * nrm[rep])
        PA = Sg[:, 6:8]
        bis = -PA / np.maximum(np.linalg.norm(PA, axis=1, keepdims=True), 1e-12)
        Q.append(Sg[:, :2] + 2e-6 * bis)
        Q = np.vstack(Q)
        Q = Q[geo.inside(Q, 0.0)]
        self.Q = np.ascontiguousarray(Q)
        self.qtree = cKDTree(self.Q) if len(Q) else None
        self.set_state(np.zeros((0, 2)))

    @staticmethod
    def _grid_samples(geo, hs):
        """Points x0 + hs/2 + i hs, y0 + hs/2 + j hs (row-major order) in active cells."""
        x0, y0, x1, y1 = geo.bounds
        nxs = max(0, int(math.ceil((x1 - (x0 + hs / 2)) / hs)))
        nys = max(0, int(math.ceil((y1 - (y0 + hs / 2)) / hs)))
        if nxs == 0 or nys == 0:
            return np.zeros((0, 2))
        act = geo.active_cells()
        g = geo.g
        ix, iy = act % geo.nx, act // geo.nx
        xs0, ys0 = x0 + hs / 2, y0 + hs / 2
        # cell [gx0 + ix g, gx0 + (ix+1) g): the same expression on both sides of a
        # cell border, so no sample falls between two cells
        i0 = np.clip(np.ceil((geo.gx0 + ix * g - xs0) / hs), 0, nxs).astype(np.int64)
        i1 = np.clip(np.ceil((geo.gx0 + (ix + 1) * g - xs0) / hs), 0, nxs).astype(np.int64)
        j0 = np.clip(np.ceil((geo.gy0 + iy * g - ys0) / hs), 0, nys).astype(np.int64)
        j1 = np.clip(np.ceil((geo.gy0 + (iy + 1) * g - ys0) / hs), 0, nys).astype(np.int64)
        ni = np.maximum(i1 - i0, 0)
        nj = np.maximum(j1 - j0, 0)
        tot = ni * nj
        if tot.sum() == 0:
            return np.zeros((0, 2))
        rep = np.repeat(np.arange(len(act)), tot)
        k = np.arange(int(tot.sum())) - np.repeat(np.cumsum(tot) - tot, tot)
        ii = i0[rep] + k % ni[rep]
        jj = j0[rep] + k // ni[rep]
        key = np.unique(jj * nxs + ii)
        # numpy.arange computes start + i * ((start + step) - start): use the same values
        dx, dy = (xs0 + hs) - xs0, (ys0 + hs) - ys0
        return np.column_stack([xs0 + (key % nxs) * dx, ys0 + (key // nxs) * dy])

    # ------------------------------------------------------------ state
    def set_state(self, P):
        self.P = np.array(P, dtype=float).reshape(-1, 2)
        self.tree = cKDTree(self.P) if len(self.P) else None
        if self.tree is not None and len(self.Q):
            self.r = self.tree.query(self.Q)[0]
        else:
            self.r = np.full(len(self.Q), np.inf)

    def snapshot(self):
        return self.P.copy(), self.r.copy()

    def restore(self, snap):
        self.P, self.r = snap[0].copy(), snap[1].copy()
        self.tree = cKDTree(self.P) if len(self.P) else None

    def _refresh(self, c, R):
        """Recompute the clearance of the samples within R of c."""
        if self.qtree is None:
            return np.zeros(0, dtype=int)
        idx = np.asarray(self.qtree.query_ball_point(c, R), dtype=int)
        if len(idx):
            if self.tree is None:
                self.r[idx] = np.inf
            else:
                self.r[idx] = self.tree.query(self.Q[idx])[0]
        return idx

    def _set_points(self, P):
        self.P = P
        self.tree = cKDTree(P) if len(P) else None

    def remove(self, idx, c, R):
        """Remove BHEs idx (all within R of c)."""
        self._set_points(np.delete(self.P, idx, axis=0))
        self._refresh(c, R + self.d)

    def _relax(self, X, F, max_iter=400):
        out = _relax(np.ascontiguousarray(X), np.ascontiguousarray(F).reshape(-1, 2), self.d, self.D,
                     self.Sb, self.wb, self.tol, max_iter, self.plateau, self.skin, 0.2 * self.d,
                     *self.geo.G)
        self.clock.add(_Clock.C_CALL + _Clock.C_OP * out[3])
        return out

    # ------------------------------------------------------------ moves
    def greedy_fill(self):
        """Insert BHEs at all vacancies with clearance >= d (farthest first)."""
        d = self.d
        if self.qtree is None:
            return 0
        added = []
        r = self.r
        while True:
            k = int(np.argmax(r))
            if r[k] < d - TOL:
                break
            c = self.Q[k]
            added.append(c.copy())
            idx = self.qtree.query_ball_point(c, d)
            if idx:
                idx = np.asarray(idx)
                r[idx] = np.minimum(r[idx], np.hypot(*(self.Q[idx] - c).T))
            r[k] = 0.0
        if added:
            self._set_points(np.vstack([self.P, np.array(added)]))
        return len(added)

    def improve(self, levels, r_min_f=0.6, focus=None):
        """Vacancy-driven insert-and-relax loop; returns the number of BHEs gained.

        Vacancies (samples) are visited by decreasing clearance r.  Each
        insertion is tried at increasing effort levels (rho_f, n_mbh, amp_f,
        max_iter, gate): window radius rho_f*d (None = all BHEs free), number
        of basin-hopping perturbations, their amplitude, the L-BFGS budget and
        a gate (the level is skipped if the previous level ended with an
        energy above gate*d^2, which rarely leads to success).
        A failed vacancy (and its 0.5d neighbourhood) becomes tabu until a
        later success changes its surroundings.  focus = (c, R) restricts the
        vacancies to a disc."""
        d = self.d
        if self.qtree is None:
            return 0
        if len(self.P) == 0:
            return self.greedy_fill()
        sub = None
        if focus is not None:
            sub = np.asarray(self.qtree.query_ball_point(focus[0], focus[1]), dtype=int)
            if len(sub) == 0:
                return 0
        tabu = np.zeros(len(self.Q), bool)
        gained = 0
        clock = self.clock
        nscan = len(self.Q) if sub is None else len(sub)
        while not clock.over():
            clock.add(_Clock.C_SCAN * nscan)
            if sub is None:
                sc = np.where(tabu, -1.0, self.r)
                k = int(np.argmax(sc))
                best_sc = sc[k]
            else:
                sc = np.where(tabu[sub], -1.0, self.r[sub])
                j = int(np.argmax(sc))
                k = int(sub[j])
                best_sc = sc[j]
            if best_sc < r_min_f * d:
                break
            c = self.Q[k]
            clock.add(_Clock.C_ATT)
            if self.r[k] >= d - TOL:                     # free vacancy: direct insertion
                ok, newP, rho = True, np.vstack([self.P, c]), d
            else:
                ok, newP, rho = self._try_insert(c, levels)
            if ok:
                gained += 1
                self._set_points(newP)
                if rho is None:                           # everything moved
                    clock.add(_Clock.C_SCAN * 20 * len(self.Q))
                    self.r = self.tree.query(self.Q)[0]
                    tabu[:] = False
                else:
                    idx = self._refresh(c, rho + 2 * d)
                    tabu[idx] = False
            else:
                idx = self.qtree.query_ball_point(c, 0.5 * d)
                tabu[np.asarray(idx, dtype=int)] = True
                tabu[k] = True
        return gained

    def _try_insert(self, c, levels):
        """Insert a BHE at c and relax a window around it; escalate effort."""
        d = self.d
        P, tree = self.P, self.tree
        E_prev = 0.0
        for (rho_f, n_mbh, amp_f, max_iter, gate) in levels:
            if self.clock.over():
                break
            if gate is not None and E_prev > gate * d * d:
                break                     # previous level failed badly: hopeless
            if rho_f is None:
                free = np.arange(len(P))
                fixed = np.zeros(0, dtype=int)
                rho = None
            else:
                rho = rho_f * d
                free = np.asarray(tree.query_ball_point(c, rho), dtype=int)
                near = np.asarray(tree.query_ball_point(c, rho + 2.0 * d + self.skin), dtype=int)
                fixed = np.setdiff1d(near, free, assume_unique=True)
            X = np.vstack([P[free], c])
            F = P[fixed]
            Xb, Eb, feas, _ = self._relax(X, F, max_iter)
            tries = 0
            while not feas and tries < n_mbh:
                tries += 1
                amp = amp_f * d
                Xt, Et, ft, _ = self._relax(Xb + self.rng.uniform(-amp, amp, size=X.shape), F, max_iter)
                if ft or Et < Eb:
                    Xb, Eb, feas = Xt, Et, ft
            if not feas:
                E_prev = Eb
                continue
            if rho is not None:
                # verify against all other BHEs (the window might have been left)
                others = np.ones(len(P), bool)
                others[free] = False
                bad = False
                for lst in tree.query_ball_point(Xb, d - 2 * TOL):
                    if any(others[j] for j in lst):
                        bad = True
                        break
                if bad:
                    continue
            newP = P.copy()
            newP[free] = Xb[:-1]
            return True, np.vstack([newP, Xb[-1]]), rho
        return False, P, 0.0

    def ils(self, levels, r_min_f=0.6, max_iter=None):
        """Iterated local search on the BHE count: punch a hole (remove the
        BHEs in a disc, preferably at the boundary), re-fill it by
        insert-and-relax, keep the result if no BHE was lost."""
        d = self.d
        best = self.P.copy()
        it = 0
        while not self.clock.over() and len(self.P):
            if max_iter is not None and it >= max_iter:
                break
            it += 1
            snap = self.snapshot()
            n_cur = len(self.P)
            u = self.rng.random()
            if u < self.ils_vac:
                # centre at one of the largest remaining vacancies
                K = min(64, len(self.r))
                top = np.argpartition(-self.r, K - 1)[:K]
                c = self.Q[self.rng.choice(top)].copy()
            else:
                sdf = self.geo.sdf(self.P)
                near_b = np.flatnonzero(sdf < d)
                if len(near_b) and u < 0.85:
                    c = self.P[self.rng.choice(near_b)].copy()
                else:
                    c = self.P[self.rng.integers(len(self.P))].copy()
            R = self.rng.uniform(1.8, 3.0) * d
            self.clock.add(_Clock.C_CALL + _Clock.C_SCAN * 20 * len(self.P))   # sdf, tree rebuild
            idx = self.tree.query_ball_point(c, R)
            self.remove(idx, c, R)
            self.greedy_fill()
            self.improve(levels, r_min_f=r_min_f, focus=(c, R + 2 * d))
            if len(self.P) < n_cur:
                self.restore(snap)
            elif len(self.P) > len(best):
                best = self.P.copy()
        return best


# ============================================================================
# 7. corner-position gap filling and validation
# ============================================================================


def _seg_circle(P, segs, d):
    """Intersections of circles (P, d) with segments."""
    if len(P) == 0 or len(segs) == 0:
        return np.zeros((0, 2))
    ax, ay, bx, by = segs[:, 0], segs[:, 1], segs[:, 2], segs[:, 3]
    tree = cKDTree(P)
    mid = np.column_stack([(ax + bx) / 2, (ay + by) / 2])
    half = 0.5 * np.hypot(bx - ax, by - ay)
    lists = tree.query_ball_point(mid, half + d + 1e-9)
    lens = np.array([len(l) for l in lists])
    if lens.sum() == 0:
        return np.zeros((0, 2))
    si = np.repeat(np.arange(len(segs)), lens)
    pi = np.concatenate([np.asarray(l, dtype=np.int64) for l in lists if len(l)])
    px, py = P[pi, 0], P[pi, 1]
    ux, uy = bx[si] - ax[si], by[si] - ay[si]
    fx, fy = ax[si] - px, ay[si] - py
    A2 = ux * ux + uy * uy
    Bq = 2 * (fx * ux + fy * uy)
    Cq = fx * fx + fy * fy - d * d
    disc = Bq * Bq - 4 * A2 * Cq
    ok = (disc >= 0) & (A2 > 0)
    sq = np.sqrt(np.where(ok, disc, 0))
    A2s = np.where(A2 > 0, A2, 1)
    out = []
    for sgn in (-1.0, 1.0):
        t = (-Bq + sgn * sq) / (2 * A2s)
        mm = ok & (t >= 0) & (t <= 1)
        out.append(np.column_stack([ax[si][mm] + t[mm] * ux[mm], ay[si][mm] + t[mm] * uy[mm]]))
    return np.vstack(out)


def _circle_circle(P, d, pairs):
    if len(pairs) == 0:
        return np.zeros((0, 2))
    p, q = P[pairs[:, 0]], P[pairs[:, 1]]
    m = 0.5 * (p + q)
    w = q - p
    L = np.hypot(w[:, 0], w[:, 1])
    L = np.where(L > 0, L, 1.0)
    hh = np.sqrt(np.maximum(d * d - 0.25 * L * L, 0.0))
    nx, ny = -w[:, 1] / L, w[:, 0] / L
    off = np.column_stack([nx * hh, ny * hh])
    return np.vstack([m + off, m - off])


def _boundary_samples(segs, step):
    out = [segs[:, :2]]
    ln = np.hypot(segs[:, 2] - segs[:, 0], segs[:, 3] - segs[:, 1])
    k = np.floor(ln / step).astype(int)
    idx = np.repeat(np.arange(len(segs)), k)
    if len(idx):
        t = (np.arange(len(idx)) - np.repeat(np.cumsum(k) - k, k) + 1) / (k[idx] + 1)
        sg = segs[idx]
        out.append(np.column_stack([sg[:, 0] + t * (sg[:, 2] - sg[:, 0]), sg[:, 1] + t * (sg[:, 3] - sg[:, 1])]))
    return np.vstack(out)


class _Filler:
    """Greedy filling of the free space on corner positions.

    Candidates: region vertices and boundary samples, intersections of the
    circles of radius d around placed points with each other and with the
    boundary.  If any feasible position is free, a feasible corner position
    exists too, so the result is a maximal packing (up to the sampling of
    curved boundaries).  Corner-tight candidates (touching several objects) and
    candidates in narrow spots (few conflicts) are taken first."""

    def __init__(self, piece, d):
        self.piece = piece
        self.d = d
        self.Rc = _grow(piece)
        shapely.prepare(self.Rc)
        self.segs = _edges(piece)
        self.bsamp = _boundary_samples(self.segs, d / 12.0)

    def fill(self, P, deadline=None, mode=0, rounds=30):
        """Add points to P (inside piece) keeping distance d to all points."""
        d = self.d
        P = np.asarray(P, dtype=float).reshape(-1, 2)
        for _ in range(rounds):
            # one round costs ~1e-5 s per point: stop if it would overrun the deadline
            if deadline is not None and time.perf_counter() + 1e-5 * len(P) > deadline:
                break
            C = [self.bsamp]
            tree = None
            if len(P):
                tree = cKDTree(P)
                pairs = tree.query_pairs(2 * d - 1e-12, output_type="ndarray")
                C.append(_circle_circle(P, d, pairs))
                C.append(_seg_circle(P, self.segs, d))
            C = np.vstack(C)
            if tree is not None and len(C):   # cheap distance filter first, then containment
                dist, _ = tree.query(C, k=1, distance_upper_bound=d)
                C = C[dist >= d - _DEPS]
            if len(C):
                C = C[shapely.contains_xy(self.Rc, C[:, 0], C[:, 1])]
            if len(C) == 0:
                break
            C = np.unique(np.round(C, 9), axis=0)
            ct = cKDTree(C)
            nb = ct.query_ball_point(C, d - _DEPS)
            deg = ct.query_ball_point(C, d - _DEPS, return_length=True)
            if tree is not None:
                tight = tree.query_ball_point(C, d + 1e-6, return_length=True)
            else:
                tight = np.zeros(len(C))
            order = np.lexsort((-tight, deg)) if mode == 0 else np.lexsort((deg, -tight))
            dead = np.zeros(len(C), bool)
            sel = []
            for i in order:
                if dead[i]:
                    continue
                sel.append(i)
                dead[nb[i]] = True
            P = np.vstack([P, C[sel]])
        return P


def _valid_subset(P, region, d, tol=_ACCEPT):
    """Strict validation: drop points farther than tol outside region and, for
    pairs closer than d - tol, the points with most conflicts."""
    P = np.asarray(P, dtype=float).reshape(-1, 2)
    if len(P) == 0:
        return np.zeros((0, 2))
    P = P[np.isfinite(P).all(axis=1)]
    if len(P) == 0:
        return np.zeros((0, 2))
    ok = shapely.contains_xy(region, P[:, 0], P[:, 1])
    if not ok.all():
        rest = np.flatnonzero(~ok)
        ok[rest] = shapely.distance(region, shapely.points(P[rest])) <= tol
    return _drop_conflicts(P[ok], d, tol)


def _drop_conflicts(P, d, tol=_ACCEPT):
    """Remove points so that all pairs are >= d - tol apart (most conflicts first)."""
    if len(P) < 2:
        return P
    tree = cKDTree(P)
    pairs = tree.query_pairs(d - tol, output_type="ndarray")
    if len(pairs):
        # drop the points with most conflicts first while they still have a kept neighbour
        n = len(P)
        both = np.concatenate([pairs, pairs[:, ::-1]])
        both = both[np.argsort(both[:, 0], kind="stable")]
        ptr = np.searchsorted(both[:, 0], np.arange(n + 1))
        nbr = both[:, 1]
        deg = np.diff(ptr)
        keep = np.ones(n, bool)
        for i in np.argsort(-deg, kind="stable"):
            if deg[i] == 0:
                break
            if keep[nbr[ptr[i]:ptr[i + 1]]].any():
                keep[i] = False
        P = P[keep]
    return P


def _final_check(P, check, d):
    """Final strict validation in local coordinates (see _prepare for `check`)."""
    if check[0] == "region":
        return _valid_subset(P, check[1], d)
    _, outline, margin = check                   # exact margin test by boundary distance
    P = np.asarray(P, dtype=float).reshape(-1, 2)
    P = P[np.isfinite(P).all(axis=1)] if len(P) else np.zeros((0, 2))
    if len(P) == 0:
        return np.zeros((0, 2))
    ok = shapely.contains_xy(outline, P[:, 0], P[:, 1])
    rings = [np.asarray(r.coords)[:, :2] for p in _polygons_of(outline) for r in [p.exterior, *p.interiors]]
    lines = shapely.linestrings(np.vstack([np.stack([r[:-1], r[1:]], axis=1) for r in rings]))
    (qi, _), dist = shapely.STRtree(lines).query_nearest(shapely.points(P), return_distance=True,
                                                          all_matches=False)
    dmin = np.full(len(P), np.inf)
    dmin[qi] = dist
    return _drop_conflicts(P[ok & (dmin >= margin - _ACCEPT)], d)


# ============================================================================
# 8. solving one cluster
# ============================================================================


def _construct(region, d, deadline, level, fill_modes=(0,), cap=4e7):
    """Quick solution: best exact-scan lattices + corner gap filling.

    Returns (best filled layout, list of unfilled lattice layouts)."""
    lat = _exact_lattices(region, d, level, deadline, cap)
    filler = _Filler(region, d)
    best = lat[0] if lat else np.zeros((0, 2))
    # fill the best few lattices (the most points before filling is not always the
    # most after); one is enough for large areas
    big = (lat and len(lat[0]) > 2000) or shapely.get_num_coordinates(region) > 1500
    nfill = max(1, len(fill_modes) // 2 + 1) if big else 3
    for P in lat[:nfill]:
        for mode in fill_modes:
            if deadline - time.perf_counter() < 1e-5 * len(P) + 0.005:
                break                       # one filling round would overrun the deadline
            Q = _valid_subset(filler.fill(P, deadline, mode), region, d)
            if len(Q) > len(best):
                best = Q
        if time.perf_counter() > deadline:
            break
    if len(best) == 0 and time.perf_counter() <= deadline:     # tiny piece: no lattice point
        best = _valid_subset(filler.fill(best, None, 0), region, d)
    return best, lat


def _relax_solve(region, d, clock, rng, extra=(), stats=None):
    """Multi-start insert-and-relax for one cluster (see module docstring, step 2).

    A: starts (lattices of _lattice_search, boundary-ring variants, random
       lattices, the exact-scan lattices `extra`) are greedily filled and
       improved by fast insert-and-relax (local window, then gated global
       relaxation);
    B: deep insert-and-relax (ungated global relaxation + monotonic basin
       hopping) on the best results;
    C: hole-punching iterated local search on the best packing.
    The work is bounded by fixed numbers of starts / iterations and by the
    clock (fixed fractions of the budget per phase, see _Clock)."""
    t0 = time.perf_counter()
    geo = _Geo(region, d)
    n_est = region.area / (0.866 * d * d)
    small = n_est <= 700
    huge = n_est > 3000
    starts = _lattice_search(geo, d, rng, keep=4 if small else 2, clock=clock)
    extra = [P for P in extra if len(P)]
    if not small and starts:
        # large areas: an exact lattice is worth a (costly) start only if it is at least as good
        extra = [P for P in extra[:1] if len(P) >= max(len(S) for S in starts)]
    else:
        extra = extra[:2]
    if not starts and not extra:
        return np.zeros((0, 2))
    if clock.over(0.7):                          # (very) small time limit
        return max(starts + extra, key=len)
    if small:
        ring = _boundary_ring(region, d)                     # boundary-hugging variants
        if len(ring):
            rtree = cKDTree(ring)
            for P in starts[:2]:
                far = rtree.query(P)[0] >= d - TOL if len(P) else np.zeros(0, bool)
                starts.append(np.vstack([ring, P[far]]))
        n_rand, n_deep = (6, 3) if n_est <= 150 else (3, 2)
        n_ils = 10
        fast = ((3.0, 0, 0.0, 400, None), (None, 0, 0.0, 1000, 0.01))
        deep = ((3.0, 0, 0.0, 400, None), (None, 0, 0.0, 1000, None), (None, 3, 0.15, 1000, 0.02))
    else:
        n_rand, n_deep = (0 if huge else 1), 1
        n_ils = 80 if huge else 30
        fast = ((3.0, 0, 0.0, 400, None), (8.0, 0, 0.0, 800, None))
        deep = fast if huge else fast + ((None, 0, 0.0, 1000, 0.01),)
    starts += [_random_lattice(geo, d, rng) for _ in range(n_rand)]
    starts += extra              # appended: on ties the starts above are preferred
    pk = _Packer(geo, d, rng, clock)
    pk.ils_vac = 0.5
    # phase A: multi-start (greedy fill + fast insert-and-relax)
    results = []
    for P in starts:
        pk.set_state(P)
        pk.greedy_fill()
        pk.improve(fast)
        results.append(pk.P.copy())
        if clock.over(0.55):        # keep time for phase B
            break
    results.sort(key=lambda R: -len(R))
    if stats is not None:
        stats["A"] = (round(time.perf_counter() - t0, 2), round(clock.work, 2), [len(R) for R in results])
    # phases B + C
    best = _deep_round(pk, results, n_deep, deep, fast, n_ils)
    if stats is not None:
        stats["BC"] = (round(time.perf_counter() - t0, 2), round(clock.work, 2), len(best))
    return best


def _deep_round(pk, results, n_deep, deep, fast, n_ils):
    """Phase B (deep insert-and-relax with basin hopping on the n_deep best
    phase-A results) followed by phase C (hole-punching ILS on the best)."""
    best = results[0]
    for R in results[:n_deep]:
        if pk.clock.over():
            break
        pk.set_state(R)
        pk.improve(deep)
        if len(pk.P) > len(best):
            best = pk.P.copy()
    pk.set_state(best)
    return pk.ils(fast, max_iter=n_ils)


class _Cluster:
    """One group of interacting parts and its solution state."""

    __slots__ = ("geom", "n_est", "key", "origin", "members", "points", "starts", "ub")

    def __init__(self, geom, d):
        self.geom = geom
        self.n_est = geom.area / (_SQ3 * d * d)
        self.key, self.origin = _signature(geom)
        self.members = [self.origin]          # origins of identical clusters (incl. this one)
        self.points = np.zeros((0, 2))
        self.starts = []
        self.ub = None


def _one_point(geom):
    """Emergency solution of a cluster: one BHE inside it."""
    p = shapely.get_coordinates(shapely.point_on_surface(geom))
    return p[:1].astype(float)


def _quick_lattice(geom, d):
    """Fast layout of a cluster the time limit left no time for: the best of a
    few phases of the triangular lattice (rows along x and along y) and the
    square grid, vectorised; at least one BHE."""
    x0, y0, x1, y1 = geom.bounds
    w, h = x1 - x0, y1 - y0
    best = np.zeros((0, 2))
    if (w / d + 2.0) * (h / d + 2.0) <= 4e6:
        shapely.prepare(geom)
        phases = (0.0, 0.5) if (w / d) * (h / d) > 2e5 else (0.0, 1.0 / 3.0, 2.0 / 3.0)
        for hr, shift, swap in ((_SQ3 * d, 0.5, False), (_SQ3 * d, 0.5, True), (d, 0.0, False)):
            lw, lh = (h, w) if swap else (w, h)
            for fv in phases:
                for fu in phases:
                    ys = np.arange(fv * hr, lh + TOL, hr)
                    xs = np.arange(-d, lw + d + TOL, d) + fu * d
                    X = xs[None, :] + (np.arange(len(ys)) % 2 * shift * d)[:, None]
                    P = np.column_stack([X.ravel(), np.repeat(ys, len(xs))])
                    P = P[(P[:, 0] >= -TOL) & (P[:, 0] <= lw + TOL)]
                    if swap:
                        P = P[:, ::-1]
                    P = P + (x0, y0)
                    P = P[shapely.intersects_xy(geom, P[:, 0], P[:, 1])]
                    if len(P) > len(best):
                        best = P
    best = _valid_subset(best, geom, d)
    return best if len(best) else _one_point(geom)


def _solve_clusters(work, d, deadline, time_limit):
    """Solve all clusters of the work region.

    Pass 1 (largest clusters first): quick exact-lattice layout for every
    distinct cluster (identical clusters are solved once).  Pass 2 (smallest
    first): insert-and-relax improvement of every cluster whose quick layout
    is not provably optimal.  The improvement budget (work units: by size in
    the default mode; with a time limit ~80 % of the time left after pass 1)
    is shared among the clusters by size; unused work flows to the next
    clusters.  Effort decisions depend only on the input (and, with a time
    limit, on the quantised time left after pass 1); the wall-clock deadline
    is a hard stop."""
    timed = time_limit is not None
    reps = {}
    for g in _clusters(work, d):
        c = _Cluster(g, d)
        if c.key in reps:
            reps[c.key].members.append(c.origin)
        else:
            reps[c.key] = c
    cl = sorted(reps.values(), key=lambda c: -c.geom.area)
    kernels = _STATE["kernels"]
    w_all = sum(c.n_est + 1.0 for c in cl)

    # ---- pass 1: quick layouts.  The largest cluster always gets one, with at least
    # 20 % of the time limit even if the warm-up / preparation already used it up
    # (bounded overrun instead of a poor layout).
    first_dl = max(deadline, time.perf_counter() + 0.2 * time_limit) if timed else deadline
    for i, c in enumerate(cl):
        try:
            if i > 0 and time.perf_counter() > deadline:
                c.points = _quick_lattice(c.geom, d)
                continue
            many_edges = shapely.get_num_coordinates(c.geom) > 1500
            cap = 2e7                       # scan cost units, ~0.15-0.35 s
            if not kernels:
                level, modes = (2 if c.n_est < 1500 and not many_edges else 1), (0, 1)
            else:
                level, modes = (0 if many_edges or c.n_est > 20000 else 1), (0,)
            if timed:                       # <= ~15 % of the time limit for pass 1
                t_c = 0.15 * time_limit * (c.n_est + 1.0) / w_all
                cap = min(cap, max(2e5, t_c / 1.5e-8))
                if t_c < 0.03:
                    level = 0
            c.points, c.starts = _construct(c.geom, d, first_dl if i == 0 else deadline, level, modes, cap)
            if len(c.points) == 0:
                c.points = _one_point(c.geom)
            c.ub = _upper_bound(c.geom, d)
        except Exception:
            _log.exception("quick BHE layout of a cluster failed")
            c.points = _one_point(c.geom)
    # ---- pass 2: insert-and-relax improvement + final gap filling
    if kernels:
        todo = [c for c in sorted(cl, key=lambda c: c.n_est) if c.ub is None or len(c.points) < c.ub]
        n_todo = sum(c.n_est for c in todo)
        if timed:
            # the time left after pass 1 (quantised to 2 % of the limit, so that small
            # timing jitter rarely changes the budget), minus the final gap filling
            q = 0.02 * time_limit
            left = max(deadline - time.perf_counter(), 0.0)
            left = math.floor(left / q) * q if q > 0 else 0.0
            work_left = 0.85 * left - 1e-5 * n_todo
        else:
            work_left = _work_budget(n_todo)
        for i, c in enumerate(todo):
            if time.perf_counter() > deadline:
                break
            w = sum(x.n_est + 1.0 for x in todo[i:])
            budget = max(work_left, 0.0) * (c.n_est + 1.0) / w
            # set-up: vacancy samples / first fill, and the segment lists of the sdf grid
            # (~ vertices x boundary band; a jagged outline folds into a band ~ sqrt(area))
            band = min(c.geom.length, 6.0 * math.sqrt(c.geom.area))
            setup = 0.02 + _Clock.C_SETUP * c.n_est + _Clock.C_GRID * shapely.get_num_coordinates(c.geom) * band / d
            if budget < setup + 0.03:
                continue          # too little budget even for the set-up: keep the quick layout
            clock = _Clock(budget, deadline)
            try:
                clock.add(setup)
                rng = np.random.default_rng(_SEED)
                P = _relax_solve(c.geom, d, clock, rng, c.starts)
                # maximal layout (a hard-stop guard only: skipped when the deadline is near)
                if deadline - time.perf_counter() > 1e-5 * len(P) + 0.005:
                    P = _Filler(c.geom, d).fill(P, deadline, 0)
                P = _valid_subset(P, c.geom, d)
                if len(P) > len(c.points):
                    c.points = P
            except Exception:
                _log.exception("BHE layout improvement of a cluster failed; keeping the quick layout")
            work_left -= clock.work
    out = []
    for c in cl:
        if len(c.points) == 0:
            continue
        for org in c.members:
            out.append(c.points - np.asarray(c.origin) + np.asarray(org))
    return np.vstack(out) if out else np.zeros((0, 2))


def _work_budget(n_est):
    """Default improvement budget [work units, ~s] by expected BHE count."""
    if n_est <= 500:
        return 2.4
    if n_est <= 1000:
        return 2.4 + 0.0052 * (n_est - 500)
    return min(5.0 + 0.001 * (n_est - 1000), 13.0)


def _nominal_time(n_est):
    """Nominal run time [s] of the default (work-bounded) mode by expected BHE count."""
    if n_est <= 500:
        return 2.8
    if n_est <= 1000:
        return 2.8 + 0.01 * (n_est - 500)
    return min(7.8 + 0.0016 * (n_est - 1000), 18.0)


# ============================================================================
# 9. public interface, warm-up, fallback
# ============================================================================

_STATE = {"kernels": False, "warm": False}
_LOCK = threading.Lock()


def _demo_run():
    """Run every kernel once on a tiny problem (compiles or loads the cache)."""
    demo = shapely.MultiPolygon([shapely.box(0.0, 0.0, 14.0, 9.0), shapely.Point(21.0, 4.0).buffer(3.0)])
    d = 3.0
    Q, lat = _construct(demo, d, math.inf, 0)
    rng = np.random.default_rng(0)
    geo = _Geo(demo, d)
    starts = _lattice_search(geo, d, rng, keep=1)
    pk = _Packer(geo, d, rng, _Clock(10.0, time.perf_counter() + 60.0))
    pk.set_state(starts[0])
    pk.greedy_fill()
    pk.improve(((3.0, 0, 0.0, 50, None), (None, 1, 0.1, 50, None)))
    geo.sdf(pk.P)
    X = np.vstack([pk.P[:2], pk.P[:1] + 0.1])           # force an L-BFGS run
    pk._relax(X, pk.P[2:6], 20)
    return len(Q) > 0 and len(pk.P) > 0


def warmup():
    """Compile (first use) or load (numba disk cache) all kernels.

    Call once at application start-up, ideally in a background thread; place()
    calls it automatically on first use.  A stale or foreign cache is flushed
    and rebuilt; if compilation is impossible the numpy fallback is used.
    Returns True if the fast (numba) kernels are available."""
    with _LOCK:
        if _STATE["warm"]:
            return _STATE["kernels"]
        ok = False
        if _nb is not None and all(hasattr(globals()[n], "py_func") for n in _KERNEL_OPTS):
            _STATE["kernels"] = True
            for attempt in range(3):
                try:
                    ok = _demo_run()
                    if ok:
                        break
                except Exception:
                    _log.warning("numba kernels failed to load (attempt %d); rebuilding", attempt + 1,
                                 exc_info=True)
                g = globals()
                for name, fm in _KERNEL_OPTS.items():
                    try:
                        g[name]._cache.flush()
                    except Exception:
                        pass
                    if attempt == 1:       # last resort: in-memory compilation without cache
                        try:
                            g[name] = _nb.njit(cache=False, nogil=True, fastmath=fm,
                                               error_model="numpy")(g[name].py_func)
                        except Exception:
                            pass
        _STATE["kernels"] = ok
        _STATE["warm"] = True
        if not ok:
            _log.warning("numba kernels unavailable: using the slower numpy fallback")
        return ok


def place(area, d, margin=0.0, time_limit=None):
    """Maximum number of BHEs with pairwise distance >= d inside area (- margin).

    Parameters
    ----------
    area : shapely Polygon / MultiPolygon in metres (any projected CRS).  Other
        geometry types contribute their polygonal parts; Z values are ignored;
        invalid outlines are repaired with shapely.make_valid (see
        allowed_region()).
    d : minimum distance between BHEs [m], > 0.
    margin : minimum distance of every BHE to the area boundary [m] (>= 0);
        the BHEs are placed in area.buffer(-margin).
    time_limit : wall-clock budget [s] or None.  None: fixed, deterministic
        amount of work (typically 0.3-2.5 s for up to ~1000 BHEs, ~5 s for
        ~7500).  With a limit the effort is scaled to it (also deterministic
        as long as the machine keeps up) and the limit is a hard stop: the best
        layout found so far is returned.

    Returns
    -------
    numpy.ndarray of shape (N, 2): BHE coordinates in the CRS of `area`; every
    BHE is inside the allowed region (tolerance 1e-8 m) and all pairs are at
    least d - 1e-8 apart.  Never raises: empty or too small areas, invalid
    arguments and more than _NMAX expected BHEs give an empty (0, 2) array
    (the reason is logged); internal errors are logged and answered with the
    best layout available (in the worst case a plain triangular lattice).
    """
    t0 = time.perf_counter()
    empty = np.zeros((0, 2))
    try:
        d = float(d)
        if not (d > 0) or not math.isfinite(d) or area is None:
            return empty
        try:
            margin = float(margin) if margin is not None else 0.0
        except (TypeError, ValueError):
            margin = 0.0
        if not math.isfinite(margin) or margin < 0:
            margin = 0.0
        timed = time_limit is not None
        if timed:
            try:
                time_limit = max(float(time_limit), 0.0)
            except (TypeError, ValueError):
                timed, time_limit = False, None
            if timed and not math.isfinite(time_limit):
                timed, time_limit = False, None
        prep = _prepare(area, margin, d)
        if prep is None:
            return empty
        region, offset, check = prep
    except Exception:
        _log.exception("invalid BHE placement input")
        return empty
    try:
        n_est = region.area / (_SQ3 * d * d)
        if n_est > _NMAX:
            _log.error("BHE placement: about %.3g BHEs requested (area %.4g m2, d = %g m); more than "
                       "%d are not supported, returning an empty layout", n_est, region.area, d, _NMAX)
            return empty
        warmup()                     # first call: compile / load the numba kernels
        shapely.prepare(region)
        if timed:                    # the time limit includes everything
            deadline = t0 + 0.92 * time_limit - 0.02 - 6e-6 * n_est      # reserve: final check
        else:                        # safety cap only (the work itself is bounded)
            nom = _nominal_time(n_est)
            deadline = time.perf_counter() + max(3.0 * nom, nom + 6.0)
        work = _work_geometry(region, d)
        P = _solve_clusters(work, d, deadline, time_limit if timed else None)
        return _final_check(P, check, d) + offset
    except Exception:
        _log.exception("BHE placement failed; using the plain lattice fallback")
        try:
            return _fallback(region, d) + offset
        except Exception:
            return empty


def allowed_region(area, margin=0.0):
    """The region in which place() puts BHEs, in the coordinates of `area`.

    It is the polygonal part of `area` with Z dropped, invalid outlines
    repaired by shapely.make_valid (a self-intersecting "bow-tie" keeps both
    lobes) and shrunk by `margin`.  Display or check a layout against this
    geometry: for invalid input it differs from area.buffer(-margin).
    Returns None if nothing remains."""
    try:
        m = float(margin) if margin is not None else 0.0
    except (TypeError, ValueError):
        m = 0.0
    prep = _prepare(area, m if math.isfinite(m) and m > 0 else 0.0)
    if prep is None:
        return None
    region, off, _ = prep
    return affinity.translate(region, float(off[0]), float(off[1]))


def _fallback(region, d):
    """Plain triangular lattice anchored at the region bounds (last resort)."""
    x0, y0, x1, y1 = region.bounds
    ys = np.arange(y0, y1 + d, _SQ3 * d)
    pts = []
    for k, y in enumerate(ys):
        xs = np.arange(x0 + (0.5 * d if k % 2 else 0.0), x1 + d, d)
        pts.append(np.column_stack([xs, np.full(len(xs), y)]))
    return _valid_subset(np.vstack(pts), region, d)


# ============================================================================
# 10. planning-tool entry point: fixed BHEs, safety allowance; command line
# ============================================================================

SAFETY = 1e-3        # [m] added to d and to the margin by max_layout()
_LARGE_N = 8000      # more expected BHEs: max_layout() uses a time limit ...
_LARGE_LIMIT = 10.0  # ... of this many seconds (the default mode gets slow)


def max_layout(area, d, margin=0.0, fixed=None, time_limit=None):
    """Most BHEs in ``area`` for the planning tool, keeping ``fixed`` BHEs.

    Parameters
    ----------
    area : shapely Polygon / MultiPolygon in metres.
    d : minimum distance between BHEs [m], > 0.
    margin : minimum distance of the new BHEs to the area boundary [m].
    fixed : (k, 2) BHEs that stay where they are (pilot boreholes), also when
        they are outside the area or closer than d to each other.  The new
        BHEs keep at least d from them.
    time_limit : [s] or None.  None runs the deterministic default mode, or
        _LARGE_LIMIT seconds for areas with more than _LARGE_N expected BHEs.

    Returns
    -------
    numpy.ndarray (k + N, 2): the fixed BHEs (unchanged, first), then the new
    ones.  The new BHEs are computed with d and margin increased by SAFETY
    (1 mm) and checked exactly afterwards, so rounding the coordinates when
    they are stored (lat/lon with 9 decimals ~ 0.1 mm) keeps every distance
    >= d and every BHE inside the area.

    Raises
    ------
    ValueError
        No usable area, d <= 0, margin < 0 or an area too large for d.
    """
    try:
        d = float(d)
        margin = float(margin or 0.0)
    except (TypeError, ValueError):
        raise ValueError("the distances must be numbers") from None
    if not (d > 0) or not math.isfinite(d):
        raise ValueError(ui_text("the minimum distance must be greater than 0"))
    if not (margin >= 0) or not math.isfinite(margin):
        raise ValueError(ui_text("the distance to the boundary must not be negative"))
    F = np.zeros((0, 2)) if fixed is None else np.asarray(fixed, dtype=float).reshape(-1, 2)
    if len(F) and not np.isfinite(F).all():
        raise ValueError("invalid fixed BHE coordinates")
    region = _clean_region(area)
    if region is None:
        raise ValueError(ui_text("the available area is empty"))
    ds, ms = d + SAFETY, margin + SAFETY
    n_est = region.area / (_SQ3 * d * d)
    if n_est > _NMAX:
        raise ValueError(ui_text("the area is too large for d = {d:g} m (about {n:.2g} BHEs)").format(
            d=d, n=n_est))

    # Allowed region: the area shrunk by the margin, minus a disc of radius d around
    # every fixed BHE.  GEOS approximates the arcs (at concave corners, around the
    # fixed BHEs) by chords; both are grown by 1/cos(half segment angle), so the
    # chords lie outside the true circles and the constraints hold exactly.
    x0, y0 = region.bounds[:2]
    local = affinity.translate(region, -x0, -y0)
    grow = 1.0 / math.cos(math.pi / 128)          # quad_segs=32
    if shapely.get_num_coordinates(local) > 2 * _VMAX:
        tol = 1e-3 * d                     # many vertices: GEOS buffers get slow
        simple = local.simplify(tol, preserve_topology=True)
        allowed = simple.buffer(-(ms + tol) * grow, quad_segs=32).intersection(local)
    else:
        allowed = local.buffer(-ms * grow, quad_segs=32)
    FL = F - (x0, y0)
    if len(FL) and not allowed.is_empty:
        r = ds * grow
        near = shapely.dwithin(shapely.points(FL), allowed, r)
        if near.any():
            discs = shapely.buffer(shapely.points(FL[near]), r, quad_segs=32)
            allowed = allowed.difference(shapely.union_all(discs))
    allowed = _clean_region(allowed)
    if allowed is None:
        return F.copy()
    if time_limit is None and allowed.area / (_SQ3 * d * d) > _LARGE_N:
        time_limit = _LARGE_LIMIT
    P = place(allowed, ds, 0.0, time_limit)

    # Exact check against the original constraints (in practice nothing is dropped).
    if len(P):
        ok = shapely.contains_xy(local, P[:, 0], P[:, 1])
        if margin > 0:
            ok &= shapely.distance(local.boundary, shapely.points(P)) >= margin
        if len(FL):
            ok &= cKDTree(FL).query(P)[0] >= d
        if not ok.all():
            _log.warning("max_layout: %d of %d BHEs dropped by the final check", int((~ok).sum()), len(P))
        P = _drop_conflicts(P[ok], d, 0.0)
    return np.vstack([F, P + (x0, y0)])


def _read_area(path):
    """Area file -> (metric geometry, its CRS, the file's CRS)."""
    import geopandas as gpd

    gdf = gpd.read_file(path)
    if gdf.empty:
        raise ValueError(f"{path}: no geometries")
    crs = gdf.crs
    if crs is not None and crs.is_geographic:
        gdf = gdf.to_crs(gdf.estimate_utm_crs())
    elif crs is None:
        x0, y0, x1, y1 = gdf.total_bounds
        if -180 <= x0 <= x1 <= 180 and -90 <= y0 <= y1 <= 90:
            gdf = gdf.set_crs("EPSG:4326")
            crs = gdf.crs
            gdf = gdf.to_crs(gdf.estimate_utm_crs())
    return shapely.union_all(gdf.geometry.values), gdf.crs, crs


def csv_columns(crs) -> tuple:
    """The coordinate columns of the command line's CSV for ``crs`` (a pyproj CRS or None):
    ``("lon", "lat")`` for a geographic CRS, ``("easting_EPSG<n>", "northing_EPSG<n>")``
    for a projected one (``("easting", "northing")`` without an EPSG code), ``("x", "y")``
    without a CRS -- the names of the app's position export (``gui.core.position_export``)."""
    if crs is None:
        return "x", "y"
    if crs.is_geographic:
        return "lon", "lat"
    epsg = crs.to_epsg()
    suffix = f"_EPSG{epsg}" if epsg else ""
    return f"easting{suffix}", f"northing{suffix}"


def main(argv=None):
    """Command line: see the module docstring."""
    import argparse

    ap = argparse.ArgumentParser(prog="python -m backend.layout.max_packing",
                                 description="Place the maximum number of BHEs in an area.")
    ap.add_argument("area", help="area file (shapefile, GeoJSON, GeoPackage, ...)")
    ap.add_argument("-d", "--distance", type=float, default=6.0, help="minimum distance between BHEs [m]")
    ap.add_argument("--margin", type=float, default=0.0, help="minimum distance to the boundary [m]")
    ap.add_argument("--time-limit", type=float, default=None, help="time budget [s]")
    ap.add_argument("-o", "--out", help="output file (.csv, .geojson, .shp, .gpkg)")
    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING)

    import geopandas as gpd

    area, metric_crs, file_crs = _read_area(a.area)
    t = time.perf_counter()
    P = max_layout(area, a.distance, a.margin, time_limit=a.time_limit)
    print(f"{len(P)} BHEs (d = {a.distance:g} m, margin = {a.margin:g} m) in {time.perf_counter() - t:.1f} s")
    if a.out:
        pts = gpd.GeoDataFrame({"name": [f"BHE-{i + 1}" for i in range(len(P))]},
                               geometry=gpd.points_from_xy(P[:, 0], P[:, 1]), crs=metric_crs)
        if file_crs is not None and metric_crs is not None and file_crs != metric_crs:
            pts = pts.to_crs(file_crs)
        if a.out.lower().endswith(".csv"):
            xy = shapely.get_coordinates(pts.geometry.values)
            cx, cy = csv_columns(pts.crs)
            pts.assign(**{cx: xy[:, 0], cy: xy[:, 1]}).drop(columns="geometry").to_csv(a.out, index=False)
        else:
            pts.to_file(a.out)
        print(f"written to {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
