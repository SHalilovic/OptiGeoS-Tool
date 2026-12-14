# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Length-only and joint (length + positions) optimisation on the coupled-1D model."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from optigeos_v2 import io, nlp, pipeline, report
from optigeos_v2.config import RunConfig
from optigeos_v2.gradients.coupled_optimization_manager import (
    CoupledOptimizationManager, LengthOnlyOptimizer, make_coupled_solver_factory)
from optigeos_v2.gradients.coupled_soil import CoupledSoilConstraint
from optigeos_v2.soil_map_axial import BHEFieldSolverCoupledSoil
from optigeos_v2.src.FLS_classes import BHEAnalyticalSolution, per_borehole_params
from optigeos_v2.src.geometry_manager import GeometryManager
from optigeos_v2.src.sensor_placement import (
    adaptive_boundary_sensors, uniform_grid_sensors)
from optigeos_v2.src.voronoi_creator import discretize_polygon_exterior


@dataclass
class SensorPlan:
    """What `soil_sensors` hands to the optimiser and to the plotting code.

    `eval_xy`/`z_mode`/`z_grid` go straight into `LengthOnlyOptimizer`/
    `CoupledOptimizationManager`, which forward them to `CoupledSoilConstraint`
    unchanged. `eval_xy_plot` is the sensors' UNIQUE (x, y) locations, for
    `plot_soil_map`/`plot_optimised_layout` -- in "uniform" mode with
    `n_soil_z > 1`, `eval_xy` repeats each boundary point once per depth
    level, and the figure only wants the boundary dots drawn once.
    """
    eval_xy: np.ndarray
    z_mode: str = "fraction"
    z_grid: np.ndarray | None = None
    eval_xy_plot: np.ndarray | None = None

    def __post_init__(self):
        if self.eval_xy_plot is None:
            self.eval_xy_plot = self.eval_xy

# the peak-load fluid-temperature constraint: bounds T_min/T_max at the
# hourly demand's own critical (min/max) time indices, always on
CONSTRAINT_KEYS = ("T_min", "T_max", "L_min", "L_max")
# its optional sibling, the ground-load fluid-temperature constraint: a copy
# of the same bound, evaluated against a separate (often monthly, often
# tighter-bounded) demand series -- see `ground_load_series`
GROUND_LOAD_KEYS = ("T_min_ground", "T_max_ground")


def _constraints(params: dict, *, need_d_min: bool, need_border: bool = False,
                 need_ground: bool = False) -> dict:
    pipeline.require(params, *CONSTRAINT_KEYS)
    if need_border:
        # only meaningful when soil sensors exist; a silent default here would
        # be an unreviewed physics choice
        pipeline.require(params, "Delta_T_max_border")
    if need_ground:
        # only meaningful when the ground-load constraint is active; same
        # reasoning as Delta_T_max_border above
        pipeline.require(params, *GROUND_LOAD_KEYS)
    cfg = dict(T_min=params["T_min"], T_max=params["T_max"],
               Delta_T_max_border=params.get("Delta_T_max_border", 3.0),
               L_min=params["L_min"], L_max=params["L_max"])
    if need_ground:
        cfg["T_min_ground"] = params["T_min_ground"]
        cfg["T_max_ground"] = params["T_max_ground"]
    if need_d_min:
        pipeline.require(params, "d_min")
        cfg["d_min"] = params["d_min"]
        # optional: minimum BHE-to-property-boundary clearance, separate
        # from the d_min/2 BHE-to-BHE margin -- defaults to d_min/2 (see
        # GeometryManager.get_spatial_constraints) when not given
        cfg["d_neigh"] = params.get("d_neigh")
    return cfg


def _cvt_beta(cfg: RunConfig):
    """`opt.cvt_beta`: the initial layout's density sharpness.

    A number is the physical sharpness of rho(x) = exp(-beta * x.v_hat), in
    1/m. "auto" hands the choice to Algorithm 1 of the notes
    (`compute_maximal_beta_global`): the largest beta whose weighted centroids
    all still sit `cvt_delta` inside their own cell.
    """
    beta = cfg.opt.get("cvt_beta", "auto")
    if isinstance(beta, str) and beta.strip().lower() == "auto":
        return "auto"
    try:
        beta = float(beta)
    except (TypeError, ValueError):
        raise ValueError(f"cvt_beta must be a number (1/m) or 'auto', "
                         f"got {beta!r}") from None
    if beta < 0:
        raise ValueError(f"cvt_beta must be >= 0, got {beta}")
    return beta


def _factory(cfg: RunConfig, inp, resistances):
    # the analytical solution of ONE borehole: its own flow (inp.params: total)
    bhe_solution = BHEAnalyticalSolution(per_borehole_params(inp.params, inp.nb),
                                         resistances)
    return make_coupled_solver_factory(
        inp.q_sys_full, inp.params, bhe_solution, resistances["analytical"]["RD1"],
        n_seg=cfg.n_seg, t_max=cfg.t_max, n_times=cfg.n_times,
        n_fine=cfg.n_fine)


def _ground_factory(cfg: RunConfig, inp, resistances, q_ground):
    """A second solver factory, identical to `_factory` except its load
    history is the ground-load demand -- same physical BHE (resistances,
    fluid/soil params), same hourly grid, different forcing."""
    return _factory(cfg, replace(inp, q_sys_full=q_ground), resistances)


def soil_sensors(cfg: RunConfig, polygon, *, factory=None, positions=None,
                 L_ref=None, time_sec=None) -> SensorPlan | None:
    """Sensor plan for the boundary soil constraint, or None when it is off.

    `soil_constraint` is a deliberate switch, not a side effect of whether a
    geometry happens to be configured:
      off  -- never, even with a geometry
      on   -- required; a missing geometry is an error (raised at config load)
      auto -- on when a geometry is given, off otherwise (default)

    `sensor_placement` (only consulted when the constraint is on) picks how
    the sensors are laid out -- see `config.SENSOR_PLACEMENT` and
    `src/sensor_placement.py`:
      uniform  (default) -- `n_soil_z == 1` (default) is byte-for-byte
               today's behaviour: boundary points at `sensor_spacing`,
               evaluated at the shared `soil_z_fraction * L` depth.
               `n_soil_z > 1` crosses those boundary points with `n_soil_z`
               uniform absolute depths spanning [0, L_max] -- more
               constraint rows, no root-finding.
      adaptive -- gradient-equidistributed boundary spacing, each sensor at
               its own exact argmax depth, both resolved ONCE from a
               reference design (`factory`/`positions`/`L_ref`/`time_sec`,
               typically the run's starting point) and held fixed for the
               whole optimisation.
    """
    if cfg.soil_constraint == "off":
        print("soil constraint: OFF (fluid envelope only)")
        return None
    if polygon is None:
        if cfg.soil_constraint == "on":
            raise ValueError("soil_constraint: on requires a `geometry`")
        print("soil constraint: OFF (no geometry configured)")
        return None

    if cfg.sensor_placement == "uniform":
        if cfg.n_soil_z == 1:
            xy = discretize_polygon_exterior(polygon, spacing=cfg.sensor_spacing)
            print(f"soil constraint: ON -- {xy.shape[0]} sensors on the "
                  f"property boundary at {cfg.sensor_spacing} m spacing "
                  f"(z = soil_z_fraction * L)")
            return SensorPlan(eval_xy=xy, z_mode="fraction")
        z_max = L_ref if L_ref is not None else 90.0
        xy_u, z_levels = uniform_grid_sensors(polygon, cfg.sensor_spacing,
                                              cfg.n_soil_z, z_max)
        eval_xy = np.repeat(xy_u, len(z_levels), axis=0)
        z_grid = np.tile(z_levels, xy_u.shape[0])
        print(f"soil constraint: ON -- {xy_u.shape[0]} boundary sensors x "
              f"{len(z_levels)} depths in [0, {z_max:.1f}] m "
              f"({eval_xy.shape[0]} constraint rows)")
        return SensorPlan(eval_xy=eval_xy, z_mode="grid", z_grid=z_grid,
                          eval_xy_plot=xy_u)

    # "adaptive": both the boundary spacing and each sensor's depth are
    # resolved once, from a reference design, and then held fixed -- the
    # actual optimisation sees a frozen "grid" (not "argmax": re-solving z*
    # at every design point during optimisation was never the confirmed
    # scope, only a one-off reference evaluation was).
    if factory is None or positions is None or L_ref is None or time_sec is None:
        raise ValueError("sensor_placement: adaptive needs a reference design "
                         "(factory, positions, L_ref, time_sec) to evaluate "
                         "the boundary weight function")
    ref_solver = factory(L_ref, positions)

    def weight_fn(xy):
        con = CoupledSoilConstraint(ref_solver, xy, z_mode="argmax",
                                    hrs_block=730)
        return np.abs(con.values(time_sec, t_eval_idx=-1))

    xy = adaptive_boundary_sensors(polygon, cfg.n_soil_sensors, weight_fn)
    con = CoupledSoilConstraint(ref_solver, xy, z_mode="argmax", hrs_block=730)
    z_star = con._prep(time_sec, -1)["z_eval"]
    print(f"soil constraint: ON -- {xy.shape[0]} adaptive sensors "
          f"(gradient-equidistributed boundary spacing, each at its own "
          f"argmax depth, reference design L = {L_ref:.1f} m)")
    return SensorPlan(eval_xy=xy, z_mode="grid", z_grid=z_star)


def ground_load_series(cfg: RunConfig, q_ground_full):
    """The ground-load demand array, or None when the ground-load
    temperature constraint is off.

    `ground_load_constraint` mirrors `soil_constraint`:
      off  -- never, even with a ground_demand configured
      on   -- required; a missing ground_demand is an error (raised at
              config load)
      auto -- on when a ground_demand is given, off otherwise (default)

    When active, it is a second copy of the fluid-temperature constraint
    (T_min_ground/T_max_ground instead of T_min/T_max), evaluated against
    this separate demand series -- typically a coarser, monthly-averaged
    ground load with tighter bounds, alongside the peak-load constraint's
    hourly demand and more relaxed bounds.
    """
    if cfg.ground_load_constraint == "off":
        print("ground load constraint: OFF (peak load envelope only)")
        return None
    if q_ground_full is None:
        if cfg.ground_load_constraint == "on":
            raise ValueError("ground_load_constraint: on requires a `ground_demand`")
        print("ground load constraint: OFF (no ground_demand configured)")
        return None
    print("ground load constraint: ON")
    return q_ground_full


def run_length(cfg: RunConfig, *, plots=True, show=False) -> dict:
    inp = pipeline.load_inputs(cfg)
    pipeline.require(inp.params, *CONSTRAINT_KEYS)
    # resistances are computed once, at the mid-range length
    L_res = cfg.opt.get("resistance_length") or (
        inp.params["L_min"] + inp.params["L_max"]) / 2
    resistances, fluid_params = pipeline.build_resistances(cfg, inp.params, inp.nb, L_res)
    report.report_resistances(cfg, resistances, fluid_params, inp.params, L_res)

    factory = _factory(cfg, inp, resistances)
    plan = soil_sensors(cfg, inp.polygon, factory=factory, positions=inp.positions,
                        L_ref=L_res, time_sec=inp.time_sec)
    eval_xy = plan.eval_xy if plan is not None else None
    q_ground = ground_load_series(cfg, inp.q_ground_full)
    con = _constraints(inp.params, need_d_min=False, need_border=eval_xy is not None,
                       need_ground=q_ground is not None)
    ground_factory = (_ground_factory(cfg, inp, resistances, q_ground)
                      if q_ground is not None else None)
    method = cfg.opt.get("method", "newton")

    print(f"\nOptimising L in [{con['L_min']}, {con['L_max']}] m "
          f"({method}, {cfg.model}, {inp.nb} boreholes, {cfg.years} years)")
    opt = LengthOnlyOptimizer(factory, inp.positions, inp.time_sec, con,
                              eval_xy=eval_xy, z_frac=cfg.soil_z_fraction,
                              z_mode=plan.z_mode if plan is not None else "fraction",
                              z_grid=plan.z_grid if plan is not None else None,
                              ground_factory=ground_factory)
    L = opt.solve(method=method, xtol=1e-3, rtol=1e-4)
    builds = f"{opt.n_builds} coupled solves"
    if ground_factory is not None:
        builds += f" (+{opt.n_ground_builds} ground)"
    print(f"\nOptimal length: {L:.3f} m ({builds})")

    solver = factory(L, inp.positions)
    outlet, inlet = pipeline.fluid_series(solver, L, inp.positions, inp.time_sec)
    res = {"outlet_fluid_temperature": outlet, "inlet_fluid_temperature": inlet,
           "ideal_length": np.asarray(float(L))}
    for k in ("RD1", "RD2", "RD12"):
        res["res_" + k] = np.asarray(float(resistances["analytical"][k]))
    report.save_results(cfg, res)

    if plots:
        report.plot_fluid_temperature(
            cfg, inp.time_sec, outlet, inlet, limits=inp.params,
            title=f"Coupled length optimisation ({cfg.years} years) -- L* = {L:.2f} m",
            show=show)
        if cfg.plot_soil and inp.polygon is not None:
            report.plot_soil_map(
                cfg, solver, inp.params, inp.positions, inp.time_sec, length=L,
                z_eval=cfg.soil_z_fraction * L, show=show,
                delta_t_max=con["Delta_T_max_border"] if eval_xy is not None else None,
                polygon=inp.polygon,
                eval_xy=plan.eval_xy_plot if plan is not None else None)
    return res


def run_joint(cfg: RunConfig, *, maxiter=None, plots=True, show=False) -> dict:
    if cfg.geometry is None:
        raise ValueError("joint optimisation needs a `geometry` (property boundary)")
    np.random.seed(cfg.opt.get("seed", 42))

    inp = pipeline.load_inputs(cfg)
    pipeline.require(inp.params, "d_min")
    geo = GeometryManager(inp.polygon, inp.nb)
    beta = _cvt_beta(cfg)
    # the notes shrink each cell by delta = d_min / 2 -- the same margin
    # get_spatial_constraints buffers the separation constraint by
    delta = cfg.opt.get("cvt_delta")
    delta = inp.params["d_min"] / 2 if delta is None else float(delta)
    print(f"\nInitial layout: flow-biased CVT, beta = "
          + ("auto (Algorithm 1)" if beta == "auto" else f"{beta:g} 1/m"))
    positions = geo.initialize_layout(inp.params["advection_vector"], beta=beta,
                                      delta=delta, seed=cfg.opt.get("seed", 42))
    print(f"  density sharpness in use: beta = {geo.beta:.4f} 1/m")
    inp.positions = positions

    L0 = cfg.opt.get("L0", 90.0)
    resistances, fluid_params = pipeline.build_resistances(cfg, inp.params, inp.nb, L0)
    report.report_resistances(cfg, resistances, fluid_params, inp.params, L0)

    factory = _factory(cfg, inp, resistances)
    plan = soil_sensors(cfg, inp.polygon, factory=factory, positions=positions,
                        L_ref=L0, time_sec=inp.time_sec)
    eval_xy = plan.eval_xy if plan is not None else None
    q_ground = ground_load_series(cfg, inp.q_ground_full)
    con = _constraints(inp.params, need_d_min=True, need_border=eval_xy is not None,
                       need_ground=q_ground is not None)
    ground_factory = (_ground_factory(cfg, inp, resistances, q_ground)
                      if q_ground is not None else None)

    # the NLP backend and ITS OWN option namespace -- trust-constr's
    # gtol/xtol/maxiter and Ipopt's tol/max_iter are not interchangeable, so
    # `opt.options` may be keyed by solver name (see nlp.py)
    solver = nlp.resolve_solver(cfg.opt)
    options = nlp.resolve_options(cfg.opt, solver, maxiter=maxiter)

    manager = CoupledOptimizationManager(factory, geo, inp.time_sec, con,
                                         eval_xy=eval_xy, solver=solver,
                                         options=options,
                                         z_frac=cfg.soil_z_fraction,
                                         z_mode=plan.z_mode if plan is not None else "fraction",
                                         z_grid=plan.z_grid if plan is not None else None,
                                         ground_factory=ground_factory)
    print(f"Starting {cfg.model} optimisation (L + positions) with {solver}")
    print("  options: " + ", ".join(f"{k}={v}" for k, v in sorted(options.items())))
    out = manager.run(np.hstack([[L0], positions.flatten()]))

    print("\nOptimisation finished!")
    print(f"  success            : {out.success} ({out.message})")
    print(f"  optimal length     : {out.x[0]:.3f} m")
    print(f"  total drilling     : {out.x[0] * inp.nb:.1f} m")
    builds = f"solver builds {manager.evaluator.n_builds}"
    if manager.ground_evaluator is not None:
        builds += f" (+{manager.ground_evaluator.n_builds} ground)"
    print(f"  constraint violation {out.constr_violation:.2e}, {builds}")

    L = float(out.x[0])
    coords = out.x[1:].reshape(-1, 2)
    io.save_layout(cfg, coords)
    io.save_series(cfg, "design_vector", out.x, header="x")
    res = {"design_vector": np.asarray(out.x, float)}
    for k in ("RD1", "RD2", "RD12"):
        res["res_" + k] = np.asarray(float(resistances["analytical"][k]))

    if plots:
        # one rebuild of the coupled solver at the optimum, used for both
        # figures. The factory's class carries `AxialSoilMapMixin`, so the map
        # is the one consistent with the depth profile that was optimised --
        # not the uniform-flux map `BHEFieldSolver` would have drawn.
        print(f"\nRebuilding the coupled solver at the optimum (L* = {L:.3f} m) ...")
        final = factory(L, coords)
        outlet, inlet = pipeline.fluid_series(final, L, coords, inp.time_sec)
        res["outlet_fluid_temperature"] = outlet
        res["inlet_fluid_temperature"] = inlet
        report.save_results(cfg, res)
        report.plot_fluid_temperature(
            cfg, inp.time_sec, outlet, inlet, limits=inp.params,
            title=f"Joint optimisation ({cfg.years} years) -- L* = {L:.2f} m",
            show=show)
        if cfg.plot_soil:
            print(f"   soil map at z = {cfg.soil_z_fraction * L:.1f} m ...")
        report.plot_optimised_layout(
            cfg, positions, coords, solver=final if cfg.plot_soil else None,
            params=inp.params, time_sec=inp.time_sec, length=L,
            polygon=inp.polygon,
            eval_xy=plan.eval_xy_plot if plan is not None else None,
            cells=manager.buffered_polygons,
            delta_t_max=con["Delta_T_max_border"] if eval_xy is not None else None,
            beta=geo.beta, solver_name=solver, show=show)
    return res


def run(cfg: RunConfig, mode: str, *, maxiter=None, plots=True, show=False) -> int:
    if mode == "length":
        run_length(cfg, plots=plots, show=show)
    else:
        run_joint(cfg, maxiter=maxiter, plots=plots, show=show)
    print(f"\nresults -> {cfg.results}")
    return 0
