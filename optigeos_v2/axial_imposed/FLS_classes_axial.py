# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
FLS_classes_axial.py -- optigeos field solver with an axially varying flux profile.

`BHEFieldSolverAxial` subclasses `BHEFieldSolver` and replaces ONLY the ground
response. Everything else -- psi(L), Psi_ground, Psi_fluid, the analytical BHE
solution, the celsius conversion, the soil-temperature maps -- is inherited
untouched. src/FLS_classes.py is not modified.

WHAT CHANGES

    today:   Psi_self + Psi_inter
             = psi(L) * [ conv(q'/L/Nb, g_self) + conv(q'/L/Nb, g_neighbours) ]

    here:    Psi_field
             = psi(L) * conv( dq_total, G_axial )

`G_axial(t)` is the field STEP response with the depth profile solved in
(see axial_kernel.py), so the load is convolved with load INCREMENTS rather than
the load itself. Mathematically identical, one FFT either way, and it avoids
differentiating an interpolated kernel.

FIXED LAYOUT ONLY
-----------------
The profile is precomputed for the geometry handed to the constructor. The
gradient methods therefore raise instead of returning stale derivatives -- this
class must not be used inside an optimiser that varies L or the positions.
`calculate_avg_outlet_fluid` also checks that the positions it is called with are
the ones the kernel was built for.
"""
import sys
from pathlib import Path

import numpy as np
from scipy.signal import fftconvolve

from optigeos_v2.src.FLS_classes import BHEFieldSolver          # noqa: E402
from optigeos_v2.step_kernel import block_steps                  # noqa: E402
from optigeos_v2.axial_imposed.axial_kernel import AxialFieldKernel                       # noqa: E402


class BHEFieldSolverAxial(BHEFieldSolver):
    """
    Parameters
    ----------
    Same as BHEFieldSolver, plus:

    axial_positions : (Nb, 2) array
        The FIXED borehole positions the axial profile is solved for.
    axial_length : float
        The FIXED borehole length L.
    bhe_solution : BHEAnalyticalSolution
        Reused for the Diersch Eq. (112) depth weighting.
    n_seg : int
        Depth segments per borehole. Graded 8 is the recommended default:
        graded 6-8 reach the accuracy of 12+ uniform segments.
    """

    def __init__(self, q_base, FLS_params, eval_xy, bhe_solution,
                 output_celsius=True, *, axial_positions=None,
                 axial_length=None, n_seg=8, t_max=None, uniform_profile=False):
        super().__init__(q_base, FLS_params, eval_xy, bhe_solution,
                         output_celsius=output_celsius)
        if axial_positions is None or axial_length is None:
            raise ValueError("BHEFieldSolverAxial needs axial_positions and "
                             "axial_length: the profile is solved for a FIXED "
                             "geometry.")
        self._axial_pos = np.asarray(axial_positions, dtype=float)
        self._axial_L = float(axial_length)
        self.axial_kernel = AxialFieldKernel(
            self, self._axial_L, self._axial_pos, bhe_solution, n_seg=n_seg,
            t_max=t_max, uniform_profile=uniform_profile)
        self._G_cache = {}

    # -- the one thing that changes ----------------------------------------
    def _Psi_field(self, L, time_hourly, hrs_block=730):
        """
        optigeos' convolutions, UNCHANGED in structure. This mirrors
        `_Psi_self` and `_Psi_inter` line for line:

          self  : hourly,        fftconvolve(q_base/(L*Nb), K_self)
          inter : MONTHLY LUMPED into `hrs_block` blocks, convolved on the
                  coarse grid and interpolated back -- exactly as _Psi_inter

        The ONLY difference is the content of the two kernels: the axially
        redistributed response instead of `g_self` and `g_neighbours`. With a
        uniform profile they are the same arrays, so this reproduces optigeos
        to 0.000 K.

        `K` is the kernel integrated over each step (Eq. 26 of Section 8),
        which is what `* dt` used to approximate; the parent kernels are built
        the same way, so the reduction still holds exactly.

        The self/inter split matters only for the LUMPING. The depth profile
        itself is solved against the TOTAL thermal environment (self plus
        neighbours), which is the correct physics -- see AxialFieldKernel.
        """
        Nt = len(time_hourly)
        dt = time_hourly[1] - time_hourly[0]
        q_prime_bhe = self.q_base / (L * self.Nb)
        # planning tool: hrs_block is hours; the block in steps of time_hourly
        hrs_block = block_steps(hrs_block, time_hourly)

        key = (Nt, hrs_block, float(dt))   # planning tool: dt, a grid of another step
        if key not in self._G_cache:
            th = np.asarray(time_hourly, dtype=float)
            n_blocks = int(np.ceil(Nt / hrs_block))
            time_coarse = np.arange(1, n_blocks + 1) * hrs_block * dt
            self._G_cache[key] = (
                self.axial_kernel.conv_kernel(th, part="self"),
                self.axial_kernel.conv_kernel(time_coarse, part="inter"),
                time_coarse, n_blocks)
        K_self, K_inter, time_coarse, n_blocks = self._G_cache[key]

        # --- self: hourly, as _Psi_self ---------------------------------
        convolve_self = fftconvolve(q_prime_bhe, K_self, mode="full")[:Nt]

        # --- inter: monthly lumped, as _Psi_inter -----------------------
        loads_padded = np.pad(q_prime_bhe, (0, n_blocks * hrs_block - Nt), "edge")
        loads_coarse = np.mean(loads_padded.reshape(-1, hrs_block), axis=1)
        convolve_neigh_c = fftconvolve(loads_coarse, K_inter,
                                       mode="full")[:n_blocks]
        convolve_inter = np.interp(time_hourly, time_coarse, convolve_neigh_c)

        return self._psi_func(L) * (convolve_self + convolve_inter)

    def _check_geometry(self, L, pos):
        if not np.isclose(L, self._axial_L, rtol=1e-9):
            raise ValueError(
                f"axial profile was solved for L = {self._axial_L}, called with "
                f"{L}. Rebuild the solver -- the profile depends on L.")
        if pos is not None and not np.allclose(np.asarray(pos, float),
                                               self._axial_pos):
            raise ValueError(
                "axial profile was solved for different borehole positions. "
                "Rebuild the solver -- the profile depends on the layout.")

    # -- inherited pipeline, with the ground term swapped ------------------
    def calculate_avg_outlet_fluid(self, L, pos, time_hourly, hrs_block=730):
        self._check_geometry(L, pos)
        Psi_ground = self._Psi_ground(L)
        Psi_field = self._Psi_field(L, time_hourly, hrs_block)
        Psi_fluid = self._Psi_fluid(L)
        T_out = Psi_ground - Psi_field - Psi_fluid
        return self.to_celsius(T_out) if self.output_celsius else T_out

    # -- refuse to hand back stale derivatives -----------------------------
    def _unsupported(self, name):
        raise NotImplementedError(
            f"{name} is not available on BHEFieldSolverAxial. The axial flux "
            "profile is precomputed for a FIXED layout and length, so its "
            "derivatives with respect to position and L are not implemented. "
            "Use the standard BHEFieldSolver for optimisation, or extend this "
            "class with implicit differentiation of the profile solve.")

    def calculate_avg_outlet_fluid_jacobian(self, *a, **k):
        self._unsupported("calculate_avg_outlet_fluid_jacobian")

    def calculate_avg_outlet_fluid_with_grad(self, L, pos, time_hourly,
                                             hrs_block=730, grad=True):
        if grad:
            self._unsupported("calculate_avg_outlet_fluid_with_grad(grad=True)")
        return self.calculate_avg_outlet_fluid(L, pos, time_hourly, hrs_block)

    def calculate_DeltaT_soil_temperature(self, *a, **k):
        self._unsupported("calculate_DeltaT_soil_temperature")
