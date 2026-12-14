# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
FLS_classes_coupled_2d.py -- optigeos field solver with the flux free in depth
AND per borehole (variant 2).

`BHEFieldSolverCoupled2D` subclasses variant 1's `BHEFieldSolverCoupled` and
swaps only the kernel object. Everything else -- optigeos' hourly self
convolution, its monthly-lumped inter convolution, psi(L), Psi_ground,
Psi_fluid, the geometry guards and the disabled gradients -- is inherited.

src/FLS_classes.py, ../axial_flux_profile/ and ../coupled_axial_flux/ are all
left unmodified.

FIXED LAYOUT ONLY, as for its parents.
"""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent

from optigeos_v2.coupled_1d.FLS_classes_coupled import BHEFieldSolverCoupled      # noqa: E402
from optigeos_v2.coupled_2d.coupled_kernel_2d import CoupledFieldKernel2D         # noqa: E402

__all__ = ["BHEFieldSolverCoupled2D"]


class BHEFieldSolverCoupled2D(BHEFieldSolverCoupled):
    """
    Parameters
    ----------
    Same as BHEFieldSolverCoupled, plus:

    dist_tol : float
        Tolerance for grouping pair distances. The ground operator is assembled
        from one cumulative block per DISTINCT distance, so a coarser tolerance
        trades a little accuracy for memory on irregular layouts.
    """

    def __init__(self, *args, dist_tol=1e-6, max_unique=400, **kwargs):
        super().__init__(*args, **kwargs)
        k = self.axial_kernel                       # variant 1's kernel, unbuilt
        self.axial_kernel = CoupledFieldKernel2D(
            self, k.L, k.pos, k.sol,
            n_seg=k.n_seg, t_max=k.t_max, n_times=k.times.size,
            uniform_profile=k.uniform_profile, RD1=k.RD1,
            dist_tol=dist_tol, max_unique=max_unique)
        self._G_cache = {}                          # kernels differ -> drop cache
