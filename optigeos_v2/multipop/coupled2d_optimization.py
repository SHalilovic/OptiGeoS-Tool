# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
coupled2d_optimization.py -- length (and joint) optimisation on the
coupled-2D closure ("flux free in depth AND borehole", CLAUDE.md's
`coupled_axial_lateral_2D` -- the model CLAUDE.md recommends preferring over
`axial_imposed`/`coupled_1d` in production), WITH analytic gradients.

WHY THIS MODULE EXISTS
-----------------------
The standalone `coupled_2d/` solver has no analytic Jacobian of its own
(fluid or soil) -- CLAUDE.md is explicit about this: the only place in this
codebase an equivalent to coupled-2D's gradients exists is `multipop`'s
`P = N_b` special case, "one population per borehole" ("which is how the 2D
ansatz gets analytic gradients that the standalone coupled_2d/ solver does
not have"). This module packages exactly that special case -- a SINGLE
system, one population per borehole, every population's length TIED to one
shared design length (`MultiSystemSpec.tie()`) -- behind an ordinary
optigeos-shaped interface: parameters, positions, demand, a bounds dict.
No "population"/"multipop"/"system" vocabulary appears in these signatures.

Everything here is a thin construction of `multipop_optimization.
MultiSystemSpec` + `solve_multi_systems`, which is where the actual
analytic-gradient machinery (and, via `MultiPopSoilConstraint`'s
`z_mode="argmax"`, the exact-argmax-depth soil constraint) lives -- see that
module and `theory_argmax_z_multisource.tex` / `theory_sensor_placement.tex`
in `case_studies/max_deltaT_depth/`.
"""
import numpy as np

from optigeos_v2.multipop.multipop_optimization import (
    MultiSystemSpec, solve_multi_systems)
from optigeos_v2.multipop.multipop_setup import ModelBuilder
from optigeos_v2.src.voronoi_creator import discretize_polygon_exterior

__all__ = ["solve_coupled2d_length", "solve_coupled2d_joint"]


def _build_coupled2d(FLS_params, positions, demand, years, bhe_type="1U",
                     knobs=None):
    """One system, P = N_b populations (one borehole each) -- the coupled-2D
    ansatz. Returns (ModelBuilder, build_fn(L, positions), time_sec)."""
    positions = np.asarray(positions, float)
    Nb = positions.shape[0]
    P = dict(FLS_params)
    P["number_of_boreholes"] = Nb
    q = np.tile(np.asarray(demand, float), int(years))
    time_sec = np.arange(1, q.size + 1) * 3600.0
    pop_defs = [dict(members=[k], kind=bhe_type, system=0, name=f"bhe{k}")
               for k in range(Nb)]
    sys_defs = [dict(load=q, flow_total=float(P["flow_rate_fluid"]))]
    mb = ModelBuilder(P, pop_defs, sys_defs, time_sec, L_ref=100.0,
                      knobs=knobs)
    return mb, time_sec


def _sensors(polygon, sensor_spacing):
    if polygon is None:
        return None
    return discretize_polygon_exterior(polygon, spacing=sensor_spacing)


def solve_coupled2d_length(FLS_params, positions, demand, years, cfg, L0,
                           bhe_type="1U", polygon=None, sensor_spacing=10.0,
                           z_soil=60.0, z_mode="fixed", knobs=None,
                           options=None, verbose=True, callback=None):
    """
    Length-only optimisation on the coupled-2D closure, positions FIXED --
    the coupled-2D analogue of `src.optimization_manager.OptimizationManager`
    / `gradients.coupled_optimization_manager.LengthOnlyOptimizer`, but with
    the flux free in depth AND borehole rather than shared across the field.

        min  Nb * L
        s.t. T_min <= T_out(t*) <= T_max     at the critical time indices
             |u_e(t_end)| <= Delta_T_max_border   at the boundary sensors
             L_min <= L <= L_max

    Parameters
    ----------
    FLS_params : dict, plain SI floats (as returned by `helpers.load_parameters`)
    positions  : (Nb, 2) fixed borehole positions
    demand     : one year of hourly load [W], tiled to `years`
    cfg        : needs T_min, T_max, L_min, L_max [K, m], and
                 Delta_T_max_border [K] if `polygon` is given
    L0         : initial length [m] (scalar -- every borehole starts equal;
                 the tie means they stay equal, since this is a length-ONLY
                 problem with one shared design length)
    polygon    : property boundary (shapely Polygon); None disables the soil
                 constraint entirely
    z_mode     : "fixed" (default, `z_soil` absolute depth) or "argmax"
                 (each sensor's own exact worst-case depth -- see
                 `multipop_soil.MultiPopSoilConstraint`)
    """
    mb, time_sec = _build_coupled2d(FLS_params, positions, demand, years,
                                    bhe_type=bhe_type, knobs=knobs)
    Nb = np.asarray(positions).shape[0]
    pops_of_system = [list(range(Nb))]

    def build_fn(x):
        L = float(np.asarray(x, float)[0])
        return mb.build(positions, [L] * Nb)

    eval_xy = _sensors(polygon, sensor_spacing)
    spec = MultiSystemSpec(
        members=[np.arange(Nb)], pops_of_system=pops_of_system, active=[0],
        active_bhe=[], L_bounds={0: (float(cfg["L_min"]), float(cfg["L_max"]))},
        fluid_bounds={0: (float(cfg["T_min"]), float(cfg["T_max"]))},
        pos_lb=np.zeros((0, 2)), pos_ub=np.zeros((0, 2)),
        soil1={}, soil2=(None if eval_xy is None else
                        {"xy": eval_xy, "bound": float(cfg["Delta_T_max_border"])}),
        names=["field"])
    res = solve_multi_systems(build_fn, spec, time_sec, x0=[float(L0)],
                              z_soil=z_soil, z_mode=z_mode, options=options,
                              verbose=verbose, callback=callback)
    res.L = res.lengths[0]
    return res


def solve_coupled2d_joint(FLS_params, positions0, demand, years, cfg,
                          pos_lb, pos_ub, L0, bhe_type="1U", polygon=None,
                          sensor_spacing=10.0, z_soil=60.0, z_mode="fixed",
                          lin_con=None, knobs=None, options=None,
                          verbose=True, callback=None):
    """
    Joint length + position optimisation on the coupled-2D closure -- the
    coupled-2D analogue of `gradients.coupled_optimization_manager.
    CoupledOptimizationManager`. Every borehole is a design variable and
    shares one design length (the `tie()` prolongation, per-borehole flux
    profiles).

    `pos_lb`/`pos_ub` are (Nb, 2) box bounds (e.g. buffered Voronoi cells,
    as `GeometryManager.get_spatial_constraints` builds for the single-length
    field); `lin_con`, if given, is an additional `LinearConstraint` (e.g.
    minimum borehole separation) passed straight through to `solve_multi_
    systems`.
    """
    positions0 = np.asarray(positions0, float)
    Nb = positions0.shape[0]
    mb, time_sec = _build_coupled2d(FLS_params, positions0, demand, years,
                                    bhe_type=bhe_type, knobs=knobs)
    pops_of_system = [list(range(Nb))]

    def build_fn(x):
        x = np.asarray(x, float)
        L = float(x[0])
        pos = x[1:].reshape(Nb, 2)
        return mb.build(pos, [L] * Nb)

    eval_xy = _sensors(polygon, sensor_spacing)
    spec = MultiSystemSpec(
        members=[np.arange(Nb)], pops_of_system=pops_of_system, active=[0],
        active_bhe=list(range(Nb)),
        L_bounds={0: (float(cfg["L_min"]), float(cfg["L_max"]))},
        fluid_bounds={0: (float(cfg["T_min"]), float(cfg["T_max"]))},
        pos_lb=np.asarray(pos_lb, float), pos_ub=np.asarray(pos_ub, float),
        soil1={}, soil2=(None if eval_xy is None else
                        {"xy": eval_xy, "bound": float(cfg["Delta_T_max_border"])}),
        names=["field"])
    x0 = np.concatenate([[float(L0)], positions0.ravel()])
    res = solve_multi_systems(build_fn, spec, time_sec, x0=x0, z_soil=z_soil,
                              z_mode=z_mode, lin_con=lin_con, options=options,
                              verbose=verbose, callback=callback)
    res.L = res.lengths[0]
    return res
