# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
sensor_placement.py -- two independent axes for discretizing the soil
boundary constraint |DeltaT_soil(x, T)| <= DeltaT_max on the property
boundary.

TWO INDEPENDENT DISCRETIZATION ERRORS (see theory_sensor_placement.tex in
`case_studies/max_deltaT_depth/` for the full derivation):
  VERTICAL:   evaluating at the wrong z under-reports the true worst case at
              a given (x, y). Fixed here by either a UNIFORM grid of several
              absolute depths (`uniform_grid_sensors`, no new physics --
              just more constraint rows through the existing per-(x,y,z)
              evaluation path), or the field's own exact argmax z* (the
              "argmax" z_mode on `CoupledSoilConstraint`/
              `MultiPopSoilConstraint`, not this module's concern).
  HORIZONTAL: gaps BETWEEN adjacent boundary sensors are entirely
              unconstrained. Fixed here by equidistributing sensors along
              the boundary by the LOCAL TANGENTIAL GRADIENT of the boundary
              profile (`equidistribute` / `adaptive_boundary_sensors`)
              instead of uniform arc-length spacing.

This module only adds machinery; it does not change what
`discretize_polygon_exterior` (`voronoi_creator.py`) already does -- uniform
spacing remains the default everywhere (`RunConfig.sensor_placement =
"uniform"`, `n_soil_z = 1`, which is IDENTICAL to today's single-depth,
uniform-spacing behaviour; see `optimize.py::soil_sensors`).
"""
import numpy as np
from shapely import get_coordinates, line_interpolate_point

from optigeos_v2.src.voronoi_creator import discretize_polygon_exterior

__all__ = ["uniform_grid_sensors", "equidistribute", "adaptive_boundary_sensors"]


def uniform_grid_sensors(polygon, spacing, n_z, z_max):
    """
    (x, y) via the existing `discretize_polygon_exterior(polygon,
    spacing=spacing)`, crossed with `n_z` uniform absolute depths spanning
    (0, z_max) -- strictly interior, since Z_seg(0, ...) = 0 identically
    (the ground-surface boundary condition) and the same holds in the limit
    z -> infinity, so both endpoints are physically uninformative sensor
    depths.

    Returns (eval_xy (Ns, 2), z_levels) where z_levels is `None` for
    `n_z == 1` -- a deliberate SPECIAL CASE, not a 1-point interior grid, so
    a caller can fall back onto the pre-existing `z_frac * L` (or `z_soil`)
    behaviour for exact backward compatibility (see `optimize.py::
    soil_sensors`) rather than an arbitrary single absolute depth.

    The caller builds one constraint row per (sensor, z_level) pair via the
    existing per-(x,y,z) evaluation path (`z_mode="absolute"` on
    `CoupledSoilConstraint`, or the already-absolute `z_soil` on
    `MultiPopSoilConstraint`), stacking rows -- no new physics here, purely
    more rows.
    """
    eval_xy = discretize_polygon_exterior(polygon, spacing=spacing)
    if n_z == 1:
        return eval_xy, None
    z_levels = np.linspace(0.0, float(z_max), n_z + 2)[1:-1]
    return eval_xy, z_levels


def equidistribute(s_fine, weight, n):
    """
    Place `n` points along `s_fine` so that consecutive points bound equal
    cumulative `weight` -- the standard mesh-equidistribution recipe: denser
    where `weight` (e.g. `|dG/ds|`, floored) is larger. Direct port of
    `case_studies/max_deltaT_depth/run_sensor_placement.py`'s
    `equidistribute`.
    """
    s_fine = np.asarray(s_fine, float)
    weight = np.asarray(weight, float)
    W = np.concatenate(([0.0], np.cumsum(0.5 * (weight[1:] + weight[:-1])
                                          * np.diff(s_fine))))
    targets = np.linspace(0.0, W[-1], n, endpoint=False)
    return np.interp(targets, W, s_fine)


def adaptive_boundary_sensors(polygon, n_sensors, weight_fn,
                              grad_floor_frac=0.05, n_fine=60):
    """
    Gradient-equidistributed boundary sensor placement.

    `weight_fn(xy)` -> (N,) array of the boundary profile G (e.g.
    |DeltaT_soil| at each sensor's own depth strategy -- this function has
    no opinion on depth, it only needs the SHAPE of that field along the
    boundary) evaluated at N candidate points `xy` (N, 2).

    Computed ONCE, from whatever REFERENCE design `weight_fn` was built
    against (e.g. the optimiser's `x0`), and held FIXED for the whole
    optimisation run -- confirmed scope: `eval_xy` is already a fixed array
    passed to every soil constraint at construction time, so this is
    consistent with the rest of the codebase, not a new assumption.

    `n_fine` is far coarser than the case-study prototype's
    `N_BOUNDARY_FINE = 2000`: each `weight_fn` probe is no longer O(1) once
    it goes through an argmax-z root-find on the real marched/segmented
    kernel (see `theory_sensor_placement.tex` and `gradients.coupled_soil`/
    `multipop.multipop_soil`'s `z_mode="argmax"`) -- measured at ~1.3 s per
    candidate point on a 2-year/8-segment coupled-1D case (the per-sensor
    `brentq` refine in `_resolve_zstar` is sequential, not batched, so cost
    scales ~linearly with `n_fine`), i.e. `n_fine=300` would cost minutes
    just for this one-time reference evaluation. Raise it only if the
    resulting placement looks under-resolved for a given boundary shape.
    """
    perim = float(polygon.exterior.length)
    s_fine = np.linspace(0.0, perim, n_fine, endpoint=False)
    xy_fine = get_coordinates(line_interpolate_point(polygon.exterior, s_fine))
    G_fine = np.asarray(weight_fn(xy_fine), dtype=float)

    dGds = np.gradient(G_fine, s_fine, edge_order=2)
    # periodic wrap-around correction at the seam (np.gradient assumes a
    # non-periodic array; the boundary is a closed loop)
    ds0 = s_fine[1] - s_fine[0]
    dGds[0] = (G_fine[1] - G_fine[-1]) / (2 * ds0)
    dGds[-1] = (G_fine[0] - G_fine[-2]) / (2 * ds0)
    weight = np.abs(dGds)
    weight = np.maximum(weight, grad_floor_frac * weight.mean())

    s_sel = equidistribute(s_fine, weight, n_sensors)
    return get_coordinates(line_interpolate_point(polygon.exterior, s_sel))
