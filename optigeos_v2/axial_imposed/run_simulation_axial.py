# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
run_simulation_axial.py -- run an optigeos simulation with the axial flux profile.

Fixed layout and length: the depth profile is solved once for the geometry given
here and folded into a precomputed field step response, so the hourly loop is
still a single FFT convolution.

Runs the same case twice -- standard optigeos (uniform flux in depth) and the
axial version -- and writes both, so the difference is directly visible.

    python axial_flux_profile/run_simulation_axial.py
"""
import sys
from pathlib import Path

import numpy as np
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from shapely import get_coordinates

HERE = Path(__file__).resolve().parent
from optigeos_v2 import PROJECT_ROOT  # noqa: E402

V1 = PROJECT_ROOT

from optigeos_v2.src.FLS_classes import (BHE_2U, BHEAnalyticalSolution,
                                         BHEFieldSolver)          # noqa: E402
from optigeos_v2.src.helpers import load_parameters               # noqa: E402
from optigeos_v2.axial_imposed.FLS_classes_axial import BHEFieldSolverAxial                 # noqa: E402

CASE = V1 / "comparison_6m" / "data"
RESULTS = HERE / "results"
YEARS = 20
N_SEG = 8                      # graded 8: accuracy of 12+ uniform segments


def main():
    RESULTS.mkdir(parents=True, exist_ok=True)

    params = load_parameters(str(CASE / "parameters_6m.yaml"))
    pos = get_coordinates(gpd.read_file(CASE / "boreholes_6m.geojson").geometry)
    q = np.loadtxt(CASE / "demand.csv", delimiter=",")
    nb = len(pos)
    params["number_of_boreholes"] = nb
    L = params["length"]

    fluid = params.copy()
    fluid["flow_rate_fluid"] = params["flow_rate_fluid"] / nb
    resistances = BHE_2U(fluid, params, L).calculate()
    sol = BHEAnalyticalSolution(fluid, resistances)   # one borehole's flow, as the resistances

    q_full = np.tile(q, YEARS)
    time_sec = np.arange(1, YEARS * 8760 + 1) * 3600.0

    print("=" * 72)
    print(f" optigeos with axial flux profile -- {nb} boreholes, {L:.0f} m, "
          f"graded {N_SEG} segments")
    print("=" * 72)
    print(f"   R^D_1 = {resistances['analytical']['RD1']:.5f} m.K/W   "
          f"(Rb = {resistances['analytical']['RD1']/2:.5f})")

    # ---- baseline: standard optigeos ------------------------------------
    base = BHEFieldSolver(q_full, params, eval_xy=None, bhe_solution=sol,
                          output_celsius=True)
    T_out_base = base.calculate_avg_outlet_fluid(L, pos, time_sec).magnitude
    T_in_base = base.calculate_inlet_fluid(L, pos, time_sec)

    # ---- axial ----------------------------------------------------------
    print("\n   solving the depth profile ...")
    ax = BHEFieldSolverAxial(q_full, params, eval_xy=None, bhe_solution=sol,
                             output_celsius=True, axial_positions=pos,
                             axial_length=L, n_seg=N_SEG,
                             t_max=YEARS * 8760 * 3600.0)
    T_out_ax = ax.calculate_avg_outlet_fluid(L, pos, time_sec).magnitude
    T_in_ax = T_out_ax - q_full / base.m_dot_total_times_cp

    times, _, profiles = ax.axial_kernel.step_response()
    print("   depth profile, load fraction per level (top -> bottom):")
    for lbl, idx in (("  1 yr", np.argmin(np.abs(times - 8760 * 3600.0))),
                     (f" {YEARS} yr", len(times) - 1)):
        print(f"     {lbl}   " + " ".join(f"{v:6.3f}" for v in profiles[idx]))
    print("     uniform  " + " ".join(
        f"{v:6.3f}" for v in (ax.axial_kernel.H / ax.axial_kernel.H.sum())))

    # ---- report ---------------------------------------------------------
    d = T_out_ax - T_out_base
    print(f"\n   {'':<22}{'uniform flux':>14}{'axial profile':>15}{'diff':>10}")
    for lbl, a, b in (("outlet min", T_out_base.min(), T_out_ax.min()),
                      ("outlet max", T_out_base.max(), T_out_ax.max()),
                      ("outlet mean, last yr", T_out_base[-8760:].mean(),
                       T_out_ax[-8760:].mean()),
                      ("inlet min", T_in_base.min(), T_in_ax.min()),
                      ("inlet max", T_in_base.max(), T_in_ax.max())):
        print(f"   {lbl:<22}{a:14.2f}{b:15.2f}{b-a:10.2f}")
    print(f"\n   outlet difference: mean {d.mean():+.2f} K, "
          f"max |diff| {np.abs(d).max():.2f} K")

    # ---- save ------------------------------------------------------------
    hours = np.arange(1, len(T_out_ax) + 1)
    np.savetxt(RESULTS / "axial_fluid_temperatures.csv",
               np.column_stack([hours, T_in_ax, T_out_ax, T_in_base, T_out_base]),
               delimiter=",", comments="",
               header="hour,T_inlet_axial,T_outlet_axial,"
                      "T_inlet_uniform,T_outlet_uniform",
               fmt=["%d", "%.6f", "%.6f", "%.6f", "%.6f"])
    np.savetxt(RESULTS / "axial_depth_profiles.csv",
               np.column_stack([times / (8760 * 3600.0), profiles]),
               delimiter=",", comments="",
               header="time_yr," + ",".join(f"level_{i}" for i in range(N_SEG)),
               fmt="%.6f")
    with open(RESULTS / "axial_summary.txt", "w") as fh:
        fh.write(f"optigeos with axial flux profile, graded {N_SEG} segments\n")
        fh.write(f"boreholes           : {nb} x {L:.1f} m, 6 m spacing\n")
        fh.write(f"simulation period   : {YEARS} years, hourly\n")
        fh.write(f"outlet uniform flux : {T_out_base.min():.3f} .. "
                 f"{T_out_base.max():.3f} degC\n")
        fh.write(f"outlet axial profile: {T_out_ax.min():.3f} .. "
                 f"{T_out_ax.max():.3f} degC\n")
        fh.write(f"mean difference     : {d.mean():+.3f} K\n")
        fh.write(f"profile at {YEARS} yr    : "
                 + " ".join(f"{v:.4f}" for v in profiles[-1]) + "\n")

    t_yr = hours / 8760.0
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5), constrained_layout=True)
    ax1.plot(t_yr, T_out_base, lw=0.7, color="#888888", label="uniform flux")
    ax1.plot(t_yr, T_out_ax, lw=0.7, color="#0d75de", label="axial profile")
    ax1.set_xlabel("Time [Years]"), ax1.set_ylabel("Outlet temperature [°C]")
    ax1.set_title("Outlet fluid temperature"), ax1.grid(True, ls="--", alpha=.6)
    ax1.legend()
    depth_mid = (ax.axial_kernel.edges[:-1] + ax.axial_kernel.edges[1:]) / 2
    for idx, lbl in ((np.argmin(np.abs(times - 8760*3600.0)), "1 yr"),
                     (len(times) - 1, f"{YEARS} yr")):
        ax2.plot(profiles[idx] / (ax.axial_kernel.H / L), depth_mid, "o-",
                 label=lbl)
    ax2.plot(np.ones_like(depth_mid), depth_mid, "k--", lw=1, label="uniform")
    ax2.invert_yaxis()
    ax2.set_xlabel("relative specific load [-]"), ax2.set_ylabel("depth [m]")
    ax2.set_title("Axial flux profile"), ax2.grid(True, ls="--", alpha=.6)
    ax2.legend()
    fig.savefig(RESULTS / "axial_profile.png", dpi=110)

    print(f"\n   written to {RESULTS}")


if __name__ == "__main__":
    main()
