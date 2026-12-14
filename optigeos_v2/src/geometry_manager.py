# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np
from scipy.optimize import LinearConstraint
from shapely.geometry import GeometryCollection, Point, Polygon
from optigeos_v2.src.voronoi_creator import (
    _mixed_buffer_halfspaces, _polygon_from_halfspaces, assemble_global_system,
    create_buffered_linear_constraints, get_linear_constraints, weighted_lloyd_algorithm,
)


class GeometryManager:
    """Handles spatial layout, Voronoi tessellation, and linear constraints.

    ``fixed_points`` (k, 2) are boreholes with a given position (planning tool:
    pilot boreholes): they are the first k positions, keep their place in the
    layout and get no cell constraint (the optimizer pins them through its
    bounds, see ``n_fixed``).
    """
    def __init__(self, polygon: Polygon, Nb: int, fixed_points=None):
        self.polygon = polygon
        self.Nb = Nb
        self.fixed_points = (None if fixed_points is None
                             else np.asarray(fixed_points, dtype=float).reshape(-1, 2))
        self.n_fixed = 0 if self.fixed_points is None else len(self.fixed_points)
        self.positions = None
        self.regions = None
        self.beta = None

    def initialize_layout(self, advection_vector, beta="auto", delta=0.0, seed=None,
                          start_points=None):
        """Generates the initial borehole positions using weighted Lloyd's.

        `beta` is the sharpness of the flow-biased density exp(-beta * x.v_hat),
        in 1/m, or "auto" to let Algorithm 1 pick the largest beta whose
        weighted centroids stay `delta` inside their own cells (the notes use
        delta = d_min / 2, the same margin the separation constraint buffers by).
        The chosen value is kept on `self.beta`.

        `start_points` (planning tool): the start positions of the free
        boreholes (Nb - n_fixed of them) instead of random ones (see
        `weighted_lloyd_algorithm`); None draws them from `seed` as before.
        """
        norm = np.linalg.norm(advection_vector)
        v_unit = np.divide(advection_vector, norm, out=np.zeros_like(advection_vector), where=norm > 1e-12)
        self.positions, self.regions, self.beta = weighted_lloyd_algorithm(
            self.polygon, self.Nb, v_unit, beta=beta, delta=delta,
            iterations=200, seed=seed, fixed_points=self.fixed_points,
            start_points=start_points
        )
        return self.positions

    def get_spatial_constraints(self, d_bhe: float, d_neigh: float = None, has_length_var=True):
        """Generates linear constraints Ap <= b for the optimizer.

        Each Voronoi cell is narrowed inward by two different margins,
        depending on which edge is being buffered: `d_bhe/2` on an edge
        shared with a neighbouring cell (so two boreholes in adjacent cells
        end up `d_bhe` apart), and `d_neigh` on an edge that coincides with
        the property boundary (the minimum BHE-to-property-line clearance).
        `d_neigh` defaults to `d_bhe/2`, i.e. no boundary edge is treated
        specially -- the previous, undifferentiated behaviour.
        """
        k = self.n_fixed
        regions = self.regions if not k else GeometryCollection(list(self.regions.geoms)[k:])
        A_global, b_global, buffered_polys = create_buffered_linear_constraints(
            regions, delta_bhe=d_bhe, property_polygon=self.polygon,
            delta_neigh=d_neigh
        )
        if k:
            buffered_polys, cut = self._keep_off_fixed_points(buffered_polys, d_bhe)
            if cut:
                A_global, b_global = assemble_global_system(*get_linear_constraints(buffered_polys))
            # no rows for the fixed points: zero columns in front
            A_global = np.hstack([np.zeros((A_global.shape[0], 2 * k)), A_global])

        if has_length_var:
            # Add zero-column for the length variable L at index 0
            zeros_col = np.zeros((A_global.shape[0], 1))
            A_ext = np.hstack([zeros_col, A_global])
        else:
            A_ext = A_global
            
        constraint = LinearConstraint(A_ext, lb=-np.inf, ub=b_global)
        return constraint, buffered_polys

    def _keep_off_fixed_points(self, cells, d_bhe, tol=1e-9):
        """Planning tool: every free cell keeps ``d_bhe`` from every fixed point.

        A fixed point has no cell rows, so the bisector buffer of ``d_bhe/2``
        on the free side alone keeps a free borehole only ``d_bhe/2`` plus half
        their start distance away -- less than ``d_bhe`` when the start layout
        is closer than that (Algorithm 1 fallback, beta = 0).  A cell that comes
        closer is cut by the half-plane ``n.(x - p) >= d_bhe``, ``n`` the unit
        vector from the fixed point ``p`` to the cell's start point (parallel
        to their bisector).  Cells already far enough stay as they are.
        Returns ``(cells, any cell cut)``.
        """
        k = self.n_fixed
        out, cut = [], False
        for i, cell in enumerate(cells):
            start = np.asarray(self.positions[k + i], dtype=float)
            rows = []
            for p in self.fixed_points:
                if cell.distance(Point(p)) >= d_bhe - tol:
                    continue
                n = start - p
                norm = np.linalg.norm(n)
                if norm < 1e-12:
                    raise ValueError("A borehole starts on a fixed (pilot) borehole.")
                n = n / norm
                rows.append([-n[0], -n[1], float(n @ p) + d_bhe])
            if rows:
                hs = _mixed_buffer_halfspaces(cell, self.polygon, 0.0, 0.0, 1e-6)
                cell = _polygon_from_halfspaces(np.vstack([hs, rows]))
                if cell.is_empty:
                    raise ValueError("Buffer distance is too large; one of the regions has "
                                     "disappeared (too close to a pilot borehole).")
                cut = True
            out.append(cell)
        return out, cut
