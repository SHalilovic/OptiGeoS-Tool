# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent reference check of the length search with GHEtool (batch P1, PL-REF; about 1 min).

    python -B test/checks/ghetool_reference_check.py               # the three criteria
    python -B test/checks/ghetool_reference_check.py --variations  # + PL-02, PL-04, PL-07 cases

GHEtool (``pip install ghetool==2.4.1``, see ``requirements-dev.txt``; not an app dependency)
sizes the base case of ``plausibility_check.py`` independently: the same field (3 x 4 at
6 m, D = 0, r_b 76 mm), ground (lambda 2.0, c_v 2.2 MJ/(m3 K), 10 degC, 0.06 W/m2),
Double-U from the same pipe data (GHEtool computes its own Rb* by the multipole method),
fluid (0.48 W/(m K), 3800 J/(kg K), 1050 kg/m3, 4 mPa s, 0.35 kg/s per BHE), ground loads
(67.5 MWh/a extraction by month, 30 kW peaks of 6 h in November-March) and limit (0 degC),
L3 (monthly) sizing.  OptiGeoS sizes the same case with its length search and the matching
"Limits apply to" (``fluid_reference``: outlet, mean, inlet).  Pass band: +-5 % per
criterion (the analysis: OptiGeoS 1-3 % longer; its lengths are rounded up to whole metres).

Without GHEtool the check is skipped with a note and exit code 0.  Exit code 1 when a length
lies outside the band.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import numpy as np  # noqa: E402

# the base case, its builders and runners (its import sets the own data / log / numba folders)
import plausibility_check as pc  # noqa: E402

try:   # only for this check (requirements-dev.txt), never needed by the app
    from GHEtool import Borefield  # noqa: E402
    from GHEtool.VariableClasses import (ConstantFlowRate, ConstantFluidData,  # noqa: E402
                                         DoubleUTube, GroundFluxTemperature,
                                         MonthlyGeothermalLoadAbsolute)
except ImportError as _exc:
    print(f"skipped: GHEtool is not installed ({_exc}); install it with "
          "'python -m pip install ghetool==2.4.1' (requirements-dev.txt) to run this check.",
          flush=True)
    sys.stdout.flush()
    os._exit(0)

BAND = 0.05            # +-5 % per criterion
FAILED = []
# GHEtool's name of each criterion and the OptiGeoS "Limits apply to"
CRITERIA = (("outlet", "outlet"), ("average", "mean"), ("inlet", "inlet"))


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def ground_loads(factor=1.0):
    """The base case's ground loads by month: extraction [kWh] and peaks [kW] (COP 4)."""
    share = np.array(pc.HEAT_SHARE)
    ext_kwh = pc.HEAT_MWH * 1000.0 * (1.0 - 1.0 / 4.0) * share * factor
    avg_kw = ext_kwh / 730.0
    peak = np.where(np.isin(np.arange(1, 13), [1, 2, 3, 11, 12]),
                    pc.PEAK_KW * (1.0 - 1.0 / 4.0) * factor, avg_kw)
    return ext_kwh, np.maximum(peak, avg_kw)


def borefield(pipe_mm, basis, k_s=2.0, factor=1.0, n=(3, 4)):
    """A GHEtool borefield of the base case, sized on ``basis`` ("outlet", "average", "inlet")."""
    ext_kwh, peak = ground_loads(factor)
    load = MonthlyGeothermalLoadAbsolute(baseload_extraction=ext_kwh,
                                         baseload_injection=np.zeros(12),
                                         peak_extraction=peak, peak_injection=np.zeros(12),
                                         simulation_period=pc.YEARS)
    load.peak_extraction_duration = 6
    bf = Borefield(load=load)
    bf.ground_data = GroundFluxTemperature(k_s=k_s, T_g=10.0, volumetric_heat_capacity=2.2e6,
                                          flux=0.06)
    bf.create_rectangular_borefield(n[0], n[1], 6.0, 6.0, 100.0, D=0.0, r_b=0.076)
    bf.set_min_fluid_temperature(pc.T_MIN)
    bf.set_max_fluid_temperature(pc.T_MAX)
    bf.fluid_data = ConstantFluidData(k_f=0.48, rho=1050.0, cp=3800.0, mu=0.004)
    bf.flow_data = ConstantFlowRate(mfr=0.35)
    bf.pipe_data = DoubleUTube(k_g=2.0, r_in=0.0131, r_out=0.016, k_p=0.4,
                               D_s=pipe_mm / 1000.0 / np.sqrt(2.0), config="adjacent")
    bf.calculation_setup(L3_sizing=True, size_based_on=basis)
    return bf


def ghetool_length(pipe_mm, basis, **kw):
    t = time.perf_counter()
    length = float(borefield(pipe_mm, basis, **kw).size())
    return length, time.perf_counter() - t


def compare(label, ours, theirs):
    diff = ours / theirs - 1.0
    return check(abs(diff) <= BAND,
                 f"{label}: OptiGeoS {ours:.1f} m, GHEtool {theirs:.1f} m ({100 * diff:+.1f} %, "
                 f"band +-{100 * BAND:g} %)")


def main():
    t0 = time.perf_counter()
    pc.setup()
    from gui.core import gui_adapter

    st = pc.base()
    pipe_mm = gui_adapter.pipe_distance_internal_mm(st["ews"])
    print(f"pipe distance (adjacent centres) {pipe_mm} mm; GHEtool 2.4.1 L3 sizing", flush=True)
    for basis, ref in CRITERIA:
        theirs, dt = ghetool_length(pipe_mm, basis)
        ours = pc.length_search(st, pc.YEARS, reference=ref)
        print(f"      ({ref}: GHEtool {dt:.1f} s, OptiGeoS {ours['runtime']:.1f} s; analysis: "
              f"GHEtool {dict(outlet=102.3, average=111.0, inlet=120.8)[basis]} m)", flush=True)
        compare(f"base case, limit 0 degC at the {ref}", ours["L"], theirs)
    if "--variations" in sys.argv:
        for label, kw, states in (
                ("lambda 3.5 (PL-02), outlet", dict(k_s=3.5), pc._lam_state(3.5)),
                ("heating x2 (PL-04), outlet", dict(factor=2.0), pc.scaled(pc.base(), 2.0)),
                ("24 BHEs 4 x 6 (PL-07), outlet", dict(n=(4, 6)),
                 pc.base_states(nx=4, ny=6, demand=pc.monthly_demand(heat_mwh=pc.HEAT_MWH,
                                                                     peak_kw=pc.PEAK_KW)))):
            theirs, _dt = ghetool_length(pipe_mm, "outlet", **kw)
            ours = pc.length_search(states, pc.YEARS)
            diff = ours["L"] / theirs - 1.0
            # information only: the dense 24-field lies at the band edge (+5.0 % in the analysis)
            print(f"      {label}: OptiGeoS {ours['L']:.1f} m, GHEtool {theirs:.1f} m "
                  f"({100 * diff:+.1f} %)", flush=True)
    print(f"\n{'FAILED: ' + str(len(FAILED)) if FAILED else 'all passed'} "
          f"({time.perf_counter() - t0:.0f} s)", flush=True)
    for f in FAILED:
        print("  - " + f)
    return 1 if FAILED else 0


if __name__ == "__main__":
    CODE = main()
    sys.stdout.flush()
    os._exit(CODE)
