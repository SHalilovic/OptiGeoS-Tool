# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Timing data points for the cost statement in the derivation document."""
import time
import numpy as np

from optigeos_v2.gradients.testcase import build_case
from optigeos_v2.gradients.coupled_gradient import CoupledJacobian
from optigeos_v2.src.FLS_classes import BHEFieldSolver


def bench(Nb, years, positions=None):
    case = build_case(Nb=min(Nb, 4), L0=100.0, years=years)
    if positions is not None:
        case["positions"] = positions
        # the total flow keeps the per-BHE flow of `sol` (flow convention 2026-11-10)
        fp = case["FLS_params"]
        fp["flow_rate_fluid"] *= positions.shape[0] / fp["number_of_boreholes"]
        fp["number_of_boreholes"] = positions.shape[0]
        Nb = positions.shape[0]
    L0, pos0, tsec = case["L0"], case["positions"], case["time_sec"]

    t0 = time.time()
    s = case["make_solver"](L0, pos0)
    T = s.calculate_avg_outlet_fluid(L0, pos0, tsec)
    t_fwd = time.time() - t0

    t0 = time.time()
    cj = CoupledJacobian(s)
    t_setup = time.time() - t0

    t0 = time.time()
    _, J = cj.value_and_jacobian_forward(tsec)
    t_full = time.time() - t0

    i_min = int(np.argmin(T))
    t0 = time.time()
    row = cj.gradient_adjoint(i_min, tsec)
    t_adj = time.time() - t0

    orig = BHEFieldSolver(case["q_base"], case["FLS_params"], None,
                          case["sol"], output_celsius=False)
    t0 = time.time()
    Jo = orig.calculate_avg_outlet_fluid_jacobian(L0, pos0, tsec)
    t_orig = time.time() - t0

    print(f"Nb={Nb:3d} Nt={len(tsec):6d}: forward {t_fwd:6.2f}s | "
          f"grad-setup {t_setup:6.2f}s | full fwd-mode J {t_full:6.2f}s | "
          f"adjoint row {t_adj:6.2f}s | original uniform-flux J {t_orig:6.2f}s")
    assert np.max(np.abs(row - J[i_min])) < 1e-10 * max(1, np.abs(row).max())


if __name__ == "__main__":
    bench(4, 2.0)
    g = np.array([[i * 6.0, j * 6.0] for i in range(3) for j in range(3)])
    bench(9, 2.0, positions=g)
    g5 = np.array([[i * 6.0, j * 6.0] for i in range(5) for j in range(5)])
    bench(25, 2.0, positions=g5)
