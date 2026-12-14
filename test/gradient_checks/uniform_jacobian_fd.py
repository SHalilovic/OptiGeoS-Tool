# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Uniform model: analytic Jacobians against central differences (run from the repository root).

    python test/gradient_checks/uniform_jacobian_fd.py

Checks `BHEFieldSolver.calculate_avg_outlet_fluid_jacobian` (dT/dL and every
position component, the Jacobian a uniform-model system design optimizes
against) and the soil Jacobian of `calculate_DeltaT_soil_temperature` against
4-point central differences of the model's own values: 4 boreholes without
groundwater flow, 6 and 9 boreholes in irregular layouts with flow, one year on
the hourly grid (rows: coldest, warmest and last hour), and 6 boreholes with
flow over 3 years at a 24-h step.  Parameters: `optigeos_v2/gradients/testcase`,
single-U, L = 100 m, resistances frozen at L0 (as in the app).

Tolerances (relative to the largest difference quotient of the row): positions
1e-6, dT/dL 1e-7, soil 1e-6 (measured on 2026-11-11: <= 2.7e-8, <= 3.2e-9
and <= 2.9e-8).  Before the fix of `_DPsi_inter` (2026-11-11, see
`optigeos_v2/VENDORED.md`) the position error was 0.47 - 1.3: only one side of
the pair sum was differentiated.  The exit code is 1 when a check fails.
About 5 s; no Qt, no project files.
"""
from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, ROOT)

import numpy as np  # noqa: E402

from optigeos_v2.gradients.testcase import build_params  # noqa: E402
from optigeos_v2.src.FLS_classes import (  # noqa: E402
    BHE_1U, BHEAnalyticalSolution, BHEFieldSolver, per_borehole_params)

TOL_POS = 1e-6
TOL_L = 1e-7
TOL_SOIL = 1e-6
H_L = 0.02   # step of the difference quotient in L [m]
H_P = 0.05   # ... in a position coordinate [m]
L0 = 100.0

LAY4 = [[0, 0], [6.0, 0.0], [0.0, 6.5], [7.0, 5.0]]
LAY6 = [[0, 0], [6.2, 0.4], [13.1, -0.8], [1.0, 7.3], [8.4, 6.6], [3.5, 14.2]]
LAY9 = [[0, 0], [5.5, 0.3], [11.8, 1.1], [0.4, 6.1], [6.9, 6.8], [12.2, 5.7],
        [-0.6, 12.9], [6.0, 13.4], [13.5, 12.0]]
SENSORS6 = [[-5, -5], [20, -5], [20, 20], [-5, 20], [7, -5], [20, 7]]


def make_solver(pos, v, years=1.0, step_h=1, eval_xy=None):
    """Uniform-model solver of the test case: total flow 0.5 kg/s per borehole,
    analytical solution with the flow of one borehole, a seasonal load (plus a
    daily one on the hourly grid)."""
    fluid, bhe, soil = build_params()
    soil = dict(soil, advection_vector=np.asarray(v, float))
    nb = len(pos)
    params = dict(fluid)
    params.update(bhe)
    params.update(soil)
    params["number_of_boreholes"] = nb
    params["flow_rate_fluid"] = fluid["flow_rate_fluid"] * nb   # total flow
    res = BHE_1U(fluid, {**bhe, **fluid, **soil}, L=L0).calculate()
    sol = BHEAnalyticalSolution(per_borehole_params(params, nb), res)
    n = int(round(years * 8760 / step_h))
    t = np.arange(1, n + 1) * step_h * 3600.0
    year, day = 8760 * 3600.0, 86400.0
    q = 2000.0 + 3000.0 * np.sin(2 * np.pi * t / year)
    if step_h == 1:
        q = q + 600.0 * np.sin(2 * np.pi * t / day + 1.0)
    xy = None if eval_xy is None else np.asarray(eval_xy, float)
    return BHEFieldSolver(nb * q, params, xy, sol, output_celsius=False), t


def central_difference(f, x0, i, h):
    """4-point central difference of the vector function f along component i."""
    def at(d):
        x = x0.copy()
        x[i] += d
        return f(x)
    return (-at(2 * h) + 8 * at(h) - 8 * at(-h) + at(-2 * h)) / (12 * h)


def difference_jacobian(f, x0):
    return np.column_stack([central_difference(f, x0, c, H_L if c == 0 else H_P)
                            for c in range(len(x0))])


def check_fluid(name, layout, v, years=1.0, step_h=1):
    pos = np.asarray(layout, float)
    s, t = make_solver(pos, v, years, step_h)
    T = np.asarray(s.calculate_avg_outlet_fluid(L0, pos, t), float)
    rows = sorted({int(np.argmin(T)), int(np.argmax(T)), len(t) - 1})
    J = s.calculate_avg_outlet_fluid_jacobian(L0, pos, t)[rows]
    x0 = np.hstack([[L0], pos.ravel()])
    fd = difference_jacobian(
        lambda x: np.asarray(s.calculate_avg_outlet_fluid(x[0], x[1:].reshape(-1, 2), t), float)[rows], x0)
    ok = True
    for r, hour in enumerate(rows):
        e_l = abs(J[r, 0] - fd[r, 0]) / abs(fd[r, 0])
        e_p = np.max(np.abs(J[r, 1:] - fd[r, 1:])) / np.max(np.abs(fd[r, 1:]))
        good = e_l <= TOL_L and e_p <= TOL_POS
        ok &= good
        print(f"  {name:34s} step {hour:5d}: dT/dL {e_l:.1e}  positions {e_p:.1e}  "
              f"{'ok' if good else 'FAIL'}")
    return ok


def check_soil(name, layout, v, sensors):
    pos = np.asarray(layout, float)
    s, t = make_solver(pos, v, eval_xy=sensors)
    _, J = s.calculate_DeltaT_soil_temperature(L0, pos, t, t_eval_idx=-1, gradient=True)
    x0 = np.hstack([[L0], pos.ravel()])
    fd = difference_jacobian(
        lambda x: np.asarray(s.calculate_DeltaT_soil_temperature(
            x[0], x[1:].reshape(-1, 2), t, t_eval_idx=-1), float), x0)
    e = np.max(np.abs(np.asarray(J) - fd), axis=1) / np.max(np.abs(fd), axis=1)
    good = bool(np.max(e) <= TOL_SOIL)
    print(f"  {name:34s} {len(e)} sensors: max {np.max(e):.1e}  {'ok' if good else 'FAIL'}")
    return good


def main():
    t0 = time.perf_counter()
    print("uniform model: fluid Jacobian against central differences (relative error)")
    ok = check_fluid("4 BHE, no flow", LAY4, (0.0, 0.0))
    ok &= check_fluid("6 BHE, flow 1e-7 m/s at 30 deg", LAY6, (0.866e-7, 0.5e-7))
    ok &= check_fluid("9 BHE, flow 5e-7 m/s at -60 deg", LAY9, (0.25e-6, -0.433e-6))
    ok &= check_fluid("6 BHE, flow, 3 years, 24-h step", LAY6, (0.866e-7, 0.5e-7),
                      years=3.0, step_h=24)
    print("uniform model: soil Jacobian against central differences")
    ok &= check_soil("6 BHE, flow 1e-7 m/s at 30 deg", LAY6, (0.866e-7, 0.5e-7), SENSORS6)
    print(f"\n{'all gradients match the difference quotients' if ok else 'GRADIENT CHECK FAILED'}"
          f" ({time.perf_counter() - t0:.1f} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
