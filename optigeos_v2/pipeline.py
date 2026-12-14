# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The forward model, shared by every entry point.

`run_model` is pure: no plotting, no file IO. It is what the regression tests call.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from optigeos_v2 import io
from optigeos_v2.config import DT, HOURS_IN_YEAR, RunConfig
from optigeos_v2.soil_map_axial import (BHEFieldSolverCoupled2DSoil,
                                        BHEFieldSolverCoupledSoil)
from optigeos_v2.src.FLS_classes import (BHE_1U, BHE_2U, BHE_CXA, BHE_CXC,
                                         BHEAnalyticalSolution, BHEFieldSolver,
                                         per_borehole_params)
from optigeos_v2.src.helpers import load_parameters

BHE_CLASSES = {"1U": BHE_1U, "2U": BHE_2U, "CXA": BHE_CXA, "CXC": BHE_CXC}

# constraint keys each entry point needs from the flattened parameter namespace
FLUID_KEYS = ("T_min", "T_max", "L_min", "L_max")


@dataclass
class Inputs:
    params: dict
    positions: np.ndarray
    nb: int
    q_sys_full: np.ndarray
    time_sec: np.ndarray
    polygon: object = None
    # ground-load demand [W], on the same hourly grid as q_sys_full -- None
    # when no `ground_demand` csv is configured
    q_ground_full: np.ndarray | None = None


def rb_ra(bhe_type: str, resistances: dict) -> tuple[float, float]:
    """Borehole and internal resistance behind a symmetric delta network.

    Ra follows Claesson & Javed (unit flux on EACH pipe), which is what the
    multipole literature tabulates: a 1U channel is one pipe, a 2U channel two.
    """
    a = resistances["analytical"]
    rd1, rd12 = a["RD1"], a["RD12"]
    pipes_per_channel = 2 if bhe_type == "2U" else 1
    return rd1 / 2.0, pipes_per_channel / (1.0 / rd12 + 1.0 / (2.0 * rd1))


def require(params: dict, *keys: str) -> None:
    """Fail early on a parameter YAML that is missing a block."""
    missing = [k for k in keys if k not in params]
    if missing:
        raise KeyError(f"parameter file is missing {missing}. `load_parameters` "
                       f"flattens fluid/bhe/constraints/soil into one namespace, "
                       f"so a whole block may be absent.")


def load_inputs(cfg: RunConfig, positions: np.ndarray | None = None) -> Inputs:
    params = load_parameters(str(cfg.parameters))
    if cfg.flow_configuration_2U is not None:
        params["flow_configuration_2U"] = cfg.flow_configuration_2U

    polygon = io.load_polygon(cfg.geometry) if cfg.geometry else None
    if positions is None and cfg.positions is not None:
        positions = io.load_positions(cfg.positions)
    nb = cfg.nb if positions is None else len(positions)
    if nb is None:
        raise ValueError("need either `positions` or `nb` in the config")
    params["number_of_boreholes"] = nb

    q_ground_full = (io.load_demand(cfg.ground_demand, cfg.years)
                     if cfg.ground_demand is not None else None)

    return Inputs(params=params, positions=positions, nb=nb,
                  q_sys_full=io.load_demand(cfg.demand, cfg.years),
                  time_sec=io.time_vector(cfg.years), polygon=polygon,
                  q_ground_full=q_ground_full)


def build_resistances(cfg: RunConfig, params: dict, nb: int, length: float | None = None):
    """Delta-network resistances. Computed from the PER-BOREHOLE flow rate.

    Returns (resistances, fluid_params): `fluid_params` is `params` with the
    flow of one borehole, the parameters of `BHEAnalyticalSolution` too."""
    fluid_params = per_borehole_params(params, nb)
    L = length if length is not None else params["length"]
    try:
        resistances = BHE_CLASSES[cfg.bhe_type](fluid_params, params, L).calculate()
    except ValueError as exc:
        raise SystemExit(
            f"\nBHE geometry rejected for type {cfg.bhe_type}: {exc}\n"
            f"  borehole_diameter      = {params['borehole_diameter']} m\n"
            f"  outer_diameter_pipe_in = {params['outer_diameter_pipe_in']} m\n"
            f"  pipe_distance          = {params['pipe_distance']} m\n"
            "Check the pipe spacing against the borehole and pipe diameters.") from exc
    return resistances, fluid_params


def build_solver(cfg: RunConfig, inp: Inputs, bhe_solution, rd1, *, uniform=False):
    """Dispatch on cfg.model. Flow-rate convention (2026-11-10): `inp.params`
    carries the TOTAL field flow; `bhe_solution` (like the resistances) must be
    built with the flow of ONE borehole (`build_resistances`' fluid_params, or
    `per_borehole_params`). The solver splits the total itself for the fluid
    term and uses it whole for the inlet. Before, the analytical solution got
    the total flow, which made multi-borehole fluid temperatures depend on Nb."""
    common = dict(eval_xy=None, bhe_solution=bhe_solution, output_celsius=False)
    if cfg.model == "uniform":
        return BHEFieldSolver(inp.q_sys_full, inp.params, **common)

    cls = {"coupled1d": BHEFieldSolverCoupledSoil,
           "coupled2d": BHEFieldSolverCoupled2DSoil}[cfg.model]
    return cls(inp.q_sys_full, inp.params, **common,
               axial_positions=inp.positions, axial_length=inp.params["length"],
               n_seg=cfg.n_seg, t_max=cfg.t_max, RD1=rd1,
               **({"uniform_profile": True} if uniform else {}))


def as_celsius(solver, values):
    """Solver output -> degC. Solvers are built with output_celsius=False, so the
    conversion happens once, here. Anything that plots or writes a temperature
    must go through this -- mixing K and degC is what makes a colour map useless."""
    v = np.asarray(getattr(values, "magnitude", values), float)
    return v if getattr(solver, "output_celsius", False) else v - 273.15


def fluid_series(solver, length, positions, time_sec):
    """Outlet and inlet fluid temperature in degC."""
    outlet = as_celsius(solver, solver.calculate_avg_outlet_fluid(length, positions, time_sec))
    # total load over total flow (= per-borehole load over per-borehole flow)
    inlet = outlet - solver.q_base / solver.m_dot_total_times_cp
    return outlet, inlet


def build_all(cfg: RunConfig, positions=None, *, uniform=False, length=None):
    """Everything up to a ready solver. Returns (inputs, resistances, solver)."""
    inp = load_inputs(cfg, positions)
    resistances, fluid_params = build_resistances(cfg, inp.params, inp.nb, length)
    bhe_solution = BHEAnalyticalSolution(fluid_params, resistances)   # one borehole's flow
    rd1 = resistances["analytical"]["RD1"]
    solver = build_solver(cfg, inp, bhe_solution, rd1, uniform=uniform)
    return inp, resistances, solver


def collect(cfg: RunConfig, inp: Inputs, resistances, solver) -> dict[str, np.ndarray]:
    """The result arrays of one forward solve."""
    outlet, inlet = fluid_series(solver, inp.params["length"], inp.positions, inp.time_sec)
    out = {"outlet_fluid_temperature": outlet, "inlet_fluid_temperature": inlet}
    for k in ("RD1", "RD2", "RD12"):
        out["res_" + k] = np.asarray(float(resistances["analytical"][k]))
    if cfg.model != "uniform":
        times_p, _, profiles = solver.axial_kernel.step_response()
        out["times_p"] = np.asarray(times_p, float)
        out["profiles"] = np.asarray(profiles, float)
        out["H_seg"] = np.asarray(solver.axial_kernel.H, float)
    if cfg.model == "coupled2d":
        out["per_bh"] = np.asarray(
            (solver.axial_kernel.q_field[-1] * solver.axial_kernel.H).sum(axis=1), float)
    return out


def run_model(cfg: RunConfig) -> dict[str, np.ndarray]:
    """The whole forward model, as plain arrays. Pure -- no plots, no file IO."""
    inp, resistances, solver = build_all(cfg)
    return collect(cfg, inp, resistances, solver)
