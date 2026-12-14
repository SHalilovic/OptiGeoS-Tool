# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""
testcase.py -- shared small test configuration for the coupled-1D gradient work.

Builds, from plain floats (no pint), everything the solvers need:
  FLS_params, resistances (multipole, via BHE_1U), BHEAnalyticalSolution,
  an hourly load, positions, and a BHEFieldSolverCoupled factory.

Geometry/physics loosely follow Table 2 of the paper (1U pipe), with a
per-BHE mass flow scaled to a single borehole. Values are a TEST configuration:
what matters here is that the gradient of the model-as-implemented matches
finite differences, not the engineering realism of the case.
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent

from optigeos_v2.src.FLS_classes import BHE_1U, BHEAnalyticalSolution   # noqa: E402
from optigeos_v2.coupled_1d.FLS_classes_coupled import BHEFieldSolverCoupled                    # noqa: E402


def build_params():
    fluid = {
        "density_fluid": 1026.0,                # kg/m^3
        "viscosity_fluid": 0.00337,             # kg/m/s
        "specific_heat_capacity_fluid": 4019.0, # J/kg/K
        "thermal_conductivity_fluid": 0.468,    # W/m/K
        "flow_rate_fluid": 0.5,                 # kg/s per BHE
    }
    bhe = {
        "borehole_diameter": 0.150,             # m
        "outer_diameter_pipe_in": 0.0334,       # m
        "pipe_wall_thickness_in": 0.0037,       # m
        "pipe_distance": 0.083,                 # m (shank spacing)
        "conductivity_grout": 0.69,             # W/m/K
        "thermal_conductivity_walls_in": 0.4,   # W/m/K
        "thermal_conductivity_soil": 1.9,       # W/m/K  (needed by multipole)
    }
    soil = {
        "thermal_conductivity_soil": 1.9,       # W/m/K
        "thermal_diffusivity_soil": 9.26e-7,    # m^2/s
        "soil_temperature_boundary": 288.15,    # K
        "geothermal_gradient": 0.03,            # K/m
        "advection_vector": np.array([1.0e-7, 0.0]),  # m/s
    }
    return fluid, bhe, soil


def build_case(Nb=4, L0=100.0, years=2.0):
    fluid, bhe, soil = build_params()

    FLS_params = dict(fluid)
    FLS_params.update(bhe)
    FLS_params.update(soil)
    FLS_params["number_of_boreholes"] = Nb
    # planning tool (2026-11-10): the solver's flow_rate_fluid is the TOTAL
    # field flow; the resistances and the analytical solution get the flow of
    # one BHE. Same numbers as before for the outlet (the fluid term was then
    # per-BHE load over this per-BHE flow taken as the "total").
    FLS_params["flow_rate_fluid"] = fluid["flow_rate_fluid"] * Nb

    # resistances: computed ONCE at L0 (as in production; R^Delta treated
    # as constants by both the existing and the new gradients)
    res = BHE_1U(fluid, {**bhe, **fluid, **soil}, L=L0).calculate()
    sol = BHEAnalyticalSolution(dict(FLS_params, **fluid), res)   # one BHE's flow

    Nt = int(round(years * 8760))
    dt = 3600.0
    time_sec = np.arange(1, Nt + 1) * dt
    t = time_sec
    yr = 8760 * 3600.0
    day = 24 * 3600.0
    # extraction-positive total field load [W], seasonal + daily + trend
    q_base = (8000.0 + 5000.0 * np.sin(2 * np.pi * t / yr)
              + 1000.0 * np.sin(2 * np.pi * t / day + 1.0))

    positions = np.array([[0.0, 0.0], [6.0, 0.0], [0.0, 6.5], [7.0, 5.0]])[:Nb]

    kernel_opts = dict(n_seg=8, t_max=1.05 * Nt * dt, n_times=30,
                       n_fine=400)

    def make_solver(L, pos, uniform_profile=False):
        s = BHEFieldSolverCoupled(
            q_base, FLS_params, eval_xy=None, bhe_solution=sol,
            output_celsius=False,
            axial_positions=np.asarray(pos, float), axial_length=float(L),
            n_seg=kernel_opts["n_seg"], t_max=kernel_opts["t_max"],
            uniform_profile=uniform_profile, RD1=res["analytical"]["RD1"])
        # constructor of the coupled class re-wraps the kernel with defaults;
        # push the reduced resolution knobs in afterwards:
        k = s.axial_kernel
        k.times = np.logspace(np.log10(3600.0), np.log10(kernel_opts["t_max"]),
                              kernel_opts["n_times"])
        k._n_fine = kernel_opts["n_fine"]
        return s

    return dict(FLS_params=FLS_params, res=res, sol=sol, q_base=q_base,
                time_sec=time_sec, positions=positions, L0=L0,
                make_solver=make_solver, kernel_opts=kernel_opts)


if __name__ == "__main__":
    import time as _time
    case = build_case()
    t0 = _time.time()
    s = case["make_solver"](case["L0"], case["positions"])
    T = s.calculate_avg_outlet_fluid(case["L0"], case["positions"],
                                     case["time_sec"])
    t1 = _time.time()
    print(f"forward build+eval: {t1-t0:.1f} s")
    print("T_out[K] first/min/max/last:",
          T[0], T.min(), T.max(), T[-1])
    k = s.axial_kernel
    print("profiles at last march level (load fractions):")
    print(np.array2string(k.profiles[-1], precision=4))
    print("sum check:", k.profiles[-1].sum())
    print("T_in_hist[-1]:", k.T_in_hist[-1])
