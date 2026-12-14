# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
FLS_classes_coupled.py -- optigeos field solver with the SELF-CONSISTENT axial
flux profile.

`BHEFieldSolverCoupled` subclasses `BHEFieldSolverAxial` and swaps only the
kernel object: the depth profile comes from the fluid/wall coupling
(`CoupledAxialFieldKernel`) instead of an imposed uniform wall temperature. Every
other thing -- the output kernel built from V_s, optigeos' hourly self
convolution, its monthly-lumped inter convolution, psi(L), Psi_ground,
Psi_fluid, the geometry guards and the disabled gradients -- is inherited.

src/FLS_classes.py and ../axial_flux_profile/ are not modified.

FIXED LAYOUT ONLY, as for the parent class: the profile is solved for the
geometry handed to the constructor, and the gradient methods raise.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

from optigeos_v2.axial_imposed.FLS_classes_axial import BHEFieldSolverAxial          # noqa: E402
from optigeos_v2.coupled_1d.coupled_kernel import CoupledAxialFieldKernel         # noqa: E402

__all__ = ["BHEFieldSolverCoupled"]


class BHEFieldSolverCoupled(BHEFieldSolverAxial):
    """
    Parameters
    ----------
    Same as BHEFieldSolverAxial, plus:

    RD1 : float
        R^Delta_1 [m.K/W] from `resistances["analytical"]["RD1"]` -- the
        per-unit-length fluid-to-wall resistance that closes the coupling.
    end_length_ratio : float
        Passed to the graded segmentation; must match the parent's default for
        the two variants to be compared segment by segment.
    """

    def __init__(self, *args, RD1=None, end_length_ratio=0.02, **kwargs):
        super().__init__(*args, **kwargs)
        k = self.axial_kernel                       # cheap: construction is lazy
        self.axial_kernel = CoupledAxialFieldKernel(
            self, k.L, k.pos, k.sol,
            n_seg=k.n_seg, end_length_ratio=end_length_ratio,
            t_max=k.t_max, n_times=k.times.size,
            uniform_profile=k.uniform_profile, RD1=RD1)
        self._G_cache = {}                          # kernels differ -> drop cache
