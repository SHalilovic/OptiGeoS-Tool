# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
soil_map_axial.py -- soil temperature map CONSISTENT with the axial flux profile.

WHAT THIS FIXES
---------------
The three axial variants solve for a heat flux that varies with depth (and, in
variant 2, with borehole). The fluid temperatures they report use that profile.
The soil temperature map did not: `calculate_DeltaT_soil_temperature_on_meshgrid`
is inherited from `BHEFieldSolver` unchanged and hard-wires

    q'(z,t) = q(t) / (L * Nb)        uniform over depth and over boreholes

through `q_prime_bhe` and the single depth kernel `_mathcal_Z_mid`. So the maps
in `simulate_main_new_axial*.py` were labelled "qualitative only" -- they were
the uniform-flux field plotted next to axial-flux fluid temperatures.

This module supplies the map that uses the profile the variant actually solved,
as a mixin plus three ready-made solver classes. Nothing in `src/`,
`axial_flux_profile/`, `coupled_axial_flux/` or `coupled_axial_lateral/` is
modified.

The `fixed thermal resistances` version (plain `BHEFieldSolver`) needs no change
and is not touched: there the flux really is uniform in depth, so the inherited
map is already consistent with its own fluid temperatures.

THE FORMULATION
---------------
Write the segment depth kernel (`Z_segment`, and Eq. (Zfull) of
`axial_flux_profile.tex`) for a source spanning [d_s, d_s+H_s] evaluated at
depth z, and the single-borehole soil kernel at radial distance r:

    gZ_s(r, z, tau) = 1/(4 pi lambda) * R(r,tau) * D(tau) * Z(z; d_s, H_s, tau)

The axial kernels solve a UNIT TOTAL STEP load and store the resulting flux
increments `dq[m,s]` on their logarithmic time grid `t_1 < ... < t_M`, exactly
as `impulse_response` consumes them. Superposing those increments and then
convolving with the actual load gives, at evaluation time t*,

    DeltaT_k(t*) = -(L*Nb) * sum_m sum_s dq_k[m,s] * (q' conv gZ_s(d_k,z))(t* - t_m)

with q' = q_base / (L*Nb) and d_k the distance from the evaluation point to
borehole k. The whole field is the sum over k with optigeos' advection factor
S_k, unchanged.

WHY IT IS WRITTEN THIS WAY (cost)
---------------------------------
Evaluating the superposition first and convolving afterwards would need
M * n_seg shifted kernel evaluations per radial bin -- ~10^10 operations on a
50-year hourly run. Reordering the two linear operations, i.e. convolving each
SEGMENT kernel once and then superposing the M increments, costs
`n_rad_bins * n_seg` FFT convolutions (400 here) and a contraction over
(m, s). That is the only reason for the ordering; the result is identical.

planning tool (2026-11-14): SEPARABLE EVALUATION. The time part of every
term is linear and does not depend on r. With `tau_l` the quadrature nodes of
`step_kernel` (Eq. 26: trapezoid on `fine_grid`, cumulated, differenced at the
steps), the hourly convolution with q' and the linear interpolation at the lag
t* - t_m are weights on the samples g(tau_l), so for every radius

    C[r, s, m] = sum_l pref R(r, tau_l) D(tau_l) Z_s(z, tau_l) Omega[l, m]

with Omega = `step_kernel_weights(time, Lambda)` and Lambda[n, m] the weight
of the step K[n] in the lag-interpolated convolution (`_lag_load_weights`).
Contracting with the increments first,

    lookup(r) = -(L*Nb) * sum_l pref R(r, tau_l) D(tau_l) zeta[l],
    zeta[l]   = sum_s Z_s(z, tau_l) sum_m Omega[l, m] dq[m, s]

(zeta[l, k] per borehole in variant 2D), the radial table for ALL radii is one
matrix product, blocked over radii -- the same finite sum as the FFT form in
another order (round-off: 2e-14 of the largest value on a 25-borehole,
10-year hourly field), without one FFT per radius and segment. That makes a fine table cheap (400 radii, as the paper's
maps) and lets the property-boundary sensors be read at their exact distances
(`radii="exact"`): no radial interpolation, and a reading that no longer
depends on the extent of the map it used to share a table with.

planning tool (T3): the point x borehole part (distances, advection factors,
readings) runs in chunks of points (`FLS_classes.map_point_chunks`,
`map_radii_chunked`, `map_field`): the memory no longer grows with
points x boreholes, every number is the one of the whole-map form bit for bit.
Cancel points (`optigeos_v2.cancel.check`): per lag in `_lag_load_weights`, per
segment kernel, per block of radii and per chunk of points.

planning tool (batch P1; V-26, NF-EN-01): SCALED RADIAL TABLE. The table was
lookup(r) = -(L*Nb) sum_l pref R(r, tau_l) D(tau_l) zeta[l], interpolated
linearly in r and multiplied by S_k = exp(<x - p_k, v>/2 alpha). S_k overflowed
for <x - p_k, v>/2 alpha > 709.78 (NaN maps and boundary readings), and the
interpolation error of the steep lookup was amplified by S_k (0.57 K at 3e-6
m/s on the S1 rings at 40-100 m, the exact value there 0.30 K; garbage at
1e-5). The table is now the scaled one,

    lookup(r) = -(L*Nb) sum_l pref exp(-(r - |v| tau_l)^2/4 alpha tau_l)/tau_l zeta[l]
              = exp(|v| r/2 alpha) * (the former lookup),

(`BHEFieldSolver._radial_soil_response`, the decay inside), and `map_field`
multiplies its reading by the shift factor exp((<x - p_k, v> - |v| r)/2 alpha)
<= 1. At the exact distances (radii="exact") this is the former value
(round-off); interpolated, the scaled table is smooth in r at every v (about
3e-5 relative error), so the map changes by about 1.6e-4 relative at 1e-7 m/s
(more accurate) and is right under strong flow.

EXACT REDUCTION
---------------
Because `sum_s Z(z; d_s, H_s, tau) = Z(z; 0, L, tau) = _mathcal_Z(z, L, tau)`
exactly (the segments telescope), a uniform profile has dq[0,s] = 1/(L*Nb) and
dq[m>0,s] = 0, and the expression collapses onto `BHEFieldSolver`'s own map term
by term. `test_soil_map_axial.py` checks this numerically.

DEPTH
-----
The inherited map is evaluated at mid-depth, z = L/2, and that stays the
default so the new map is directly comparable with the old one. With a
depth-varying flux the map genuinely depends on z, so `z_eval` is exposed --
this is the one thing the uniform-flux map could not express.
"""
import os
import sys

import numpy as np


from optigeos_v2 import cancel                                                      # noqa: E402
from optigeos_v2.axial_imposed.axial_kernel import Z_segment                       # noqa: E402
from optigeos_v2.src.FLS_classes import (map_field, map_point_chunks,               # noqa: E402
                                         map_radii_chunked)
from optigeos_v2.step_kernel import step_kernel_weights                             # noqa: E402

__all__ = ["AxialSoilMapMixin", "BHEFieldSolverAxialSoil",
           "BHEFieldSolverCoupledSoil", "BHEFieldSolverCoupled2DSoil"]


def _lag_load_weights(q, nodes, lags, dq=None):
    """
    planning tool (2026-11-14): `lam[n, m]`, the weight of the step kernel's
    `K[n]` in

        np.interp(lags[m], nodes, conv),   conv[j] = sum_{n <= j} q[j - n] K[n],

    i.e. the convolution with the load `q` on the node grid, read at the lag
    by linear interpolation (clamped at both ends, as `np.interp`),
    transposed. Columns of lags <= 0 stay zero.

    With `dq` (M, n_seg) it returns `lam @ dq` (N, n_seg) instead, without
    forming `lam` (N x M: 44 MB for 10 years hourly; n_seg is 8).
    """
    q = np.asarray(q, dtype=float)
    nodes = np.asarray(nodes, dtype=float)
    N = nodes.size
    out = np.zeros((N, len(lags)) if dq is None else (N, np.shape(dq)[1]))
    for m, lag in enumerate(lags):
        cancel.check()                  # planning tool (T3): a cancel point
        if lag <= 0.0:
            continue
        j = min(max(int(np.searchsorted(nodes, lag, side="right")) - 1, 0), N - 1)
        if j == N - 1 or lag <= nodes[0]:
            reads = ((j, 1.0),)
        else:
            w = (lag - nodes[j]) / (nodes[j + 1] - nodes[j])
            reads = ((j, 1.0 - w), (j + 1, w))
        for jj, wt in reads:
            if dq is None:
                out[:jj + 1, m] += wt * q[jj::-1]
            else:
                out[:jj + 1] += np.multiply.outer(wt * q[jj::-1], dq[m])
    return out


def _segment_kernels(z, kernel, alpha, tau):
    """(n_seg, F): `Z_segment` of every depth segment of `kernel` at depth z on the
    nodes `tau`, stacked (planning tool, T3: one cancel point per segment)."""
    rows = []
    for s in range(kernel.n_seg):
        cancel.check()
        rows.append(Z_segment(z, kernel.edges[s], kernel.H[s], alpha, tau))
    return np.stack(rows)


class AxialSoilMapMixin:
    """
    Replaces the two meshgrid soil-temperature methods with versions driven by
    the solved axial flux profile. Mix in FRONT of the solver class.
    """

    # -- the profile the variant actually solved ---------------------------
    def _axial_increments(self):
        """
        (dq, per_borehole).

        dq[m, s]        variants 1 and 2 (`axial_flux_profile/`,
                        `coupled_axial_flux/`) -- one profile shared by every
                        borehole, per_borehole False
        dq[m, k, s]     variant 2D (`coupled_axial_lateral/`) -- the flux is
                        free per borehole, per_borehole True

        Both are increments of the PER-BOREHOLE specific flux [W/m] for a unit
        total step load, in the same normalisation `impulse_response` uses:
        summing `q_s * H_s` over segments and boreholes gives 1 W.
        """
        k = self.axial_kernel
        k.step_response()                     # fills _dq / _dq2 (and _build)
        dq2 = getattr(k, "_dq2", None)
        if dq2 is not None:
            return (np.asarray(dq2, float).reshape(k.times.size, k.nb, k.n_seg),
                    True)
        return np.asarray(k._dq, float), False

    # -- the map -----------------------------------------------------------
    def calculate_DeltaT_soil_temperature_on_meshgrid(
            self, mesh_xy, L, pos, time_hourly, t_eval_idx=-1, n_rad_bins=50,
            z_eval=None, radii=None):
        """
        Same signature as `BHEFieldSolver`'s, plus `z_eval` (default L/2).
        Returns the temperature change at each point of `mesh_xy`.

        `radii` (planning tool, 2026-11-14), see `FLS_classes.map_radii`:
        None tabulates the radial response at `n_rad_bins` log-spaced radii
        and interpolates it linearly in r (a map); "exact" evaluates it at
        every distinct point-borehole distance, without interpolation (the
        property-boundary sensors).

        planning tool (T3): the point x borehole part runs in chunks of points
        (see the module docstring), bit for bit the numbers of the whole-map
        form.
        """
        self._check_geometry(L, pos)
        k = self.axial_kernel
        n, M = k.n_seg, k.times.size
        z = 0.5 * L if z_eval is None else float(z_eval)
        dq, per_borehole = self._axial_increments()

        q_prime_bhe = self.q_base / (L * self.Nb)

        # Lags at which each increment is evaluated. `t_ext[m]` for
        # m = 0..M-1 is exactly the convention `impulse_response` uses:
        # increment m takes effect at the START of interval m.
        t_star = float(time_hourly[t_eval_idx])
        t_ext = np.concatenate(([0.0], k.times))
        lags = t_star - t_ext[:M]

        mesh_xy = np.asarray(mesh_xy, dtype=float)
        pos = np.asarray(pos, dtype=float)
        nb = pos.shape[0]
        chunks = map_point_chunks(len(mesh_xy), nb)
        # the radii of the table, and the exact distances (radii="exact")
        r_nodes, exact = map_radii_chunked(mesh_xy, pos, n_rad_bins, radii, chunks)

        print(f"Pre-computing axial MFLS responses for {r_nodes.size} radii "
              f"x {n} segments ...")

        # C[i, s, m] = (q' conv gZ_s(r_i, z))(t* - t_m), with the step kernel
        # of Eq. (26), as the sum over the quadrature nodes tau_l
        #     C[i, s, m] = sum_l pref R(r_i, tau_l) D(tau_l) Z_s(z, tau_l) Omega[l, m]
        # (module docstring); the increments dq are contracted in before the
        # radii, so the table is one product over l for all radii at once.
        if per_borehole:
            tau, omega = step_kernel_weights(
                time_hourly, _lag_load_weights(q_prime_bhe, time_hourly, lags))
            Zs = _segment_kernels(z, k, self.alpha, tau)          # (n, F)
            zeta = np.zeros((tau.size, dq.shape[1]))              # (F, Nb)
            for s in range(n):
                cancel.check()          # planning tool (T3): a cancel point
                term = omega @ dq[:, :, s]
                term *= Zs[s][:, None]
                zeta += term
            del omega, term
        else:
            # one profile: dq contracted into the load weights first, (N, n)
            # columns instead of (N, M) (step_kernel_weights is linear)
            tau, omega_dq = step_kernel_weights(
                time_hourly, _lag_load_weights(q_prime_bhe, time_hourly, lags, dq))
            Zs = _segment_kernels(z, k, self.alpha, tau)          # (n, F)
            zeta = np.sum(Zs * omega_dq.T, axis=0)                # (F,)
            del omega_dq

        scale = L * self.Nb
        # lookup[i] (shared profile) or lookup[k, i] (per borehole); planning
        # tool (batch P1): the scaled radial table exp(|v| r/2 alpha) * lookup,
        # the decay inside (module docstring, SCALED RADIAL TABLE)
        lookup = -scale * self._radial_soil_response(r_nodes, tau, zeta).T

        # the readings of a chunk's (points, boreholes) distances
        if exact is not None:           # exact distances: read, no interpolation
            def read(dist):
                inv = np.searchsorted(exact, np.round(dist, 9))
                return (lookup[np.arange(nb)[np.newaxis, :], inv]
                        if per_borehole else lookup[inv])
        elif per_borehole:
            def read(dist):
                contrib = np.empty_like(dist)
                for kk in range(nb):
                    contrib[:, kk] = np.interp(dist[:, kk], r_nodes, lookup[kk],
                                               right=0.0)
                return contrib
        else:
            def read(dist):
                return np.interp(dist, r_nodes, lookup, right=0.0)

        # sum_k S_k * reading(d_k), S_k = exp((<x - p_k, v> - |v| r_k) / (2 alpha)) <= 1
        # (batch P1: the shift factor of the scaled table, `map_field`)
        return map_field(mesh_xy, pos, self.advection_vector, self.alpha, chunks, read)

    def calculate_soil_temperature_on_meshgrid(
            self, mesh_xy, L, pos, time_hourly, t_eval_idx=-1, n_rad_bins=50,
            z_eval=None):
        z = 0.5 * L if z_eval is None else float(z_eval)
        # planning tool (the soil and flow batch): T_g(z) of the layered profile
        T_ground_z = self.ground_temperature(z)
        field = self.calculate_DeltaT_soil_temperature_on_meshgrid(
            mesh_xy, L, pos, time_hourly, t_eval_idx, n_rad_bins, z_eval=z)
        total = field + T_ground_z
        if self.output_celsius:
            total = self.to_celsius(total).magnitude
        return total


# ---------------------------------------------------------------------------
#  Ready-made solvers: the existing variants with the consistent map
# ---------------------------------------------------------------------------
from optigeos_v2.axial_imposed.FLS_classes_axial import BHEFieldSolverAxial          # noqa: E402


from optigeos_v2.coupled_1d.FLS_classes_coupled import BHEFieldSolverCoupled      # noqa: E402
from optigeos_v2.coupled_2d.FLS_classes_coupled_2d import BHEFieldSolverCoupled2D  # noqa: E402


class BHEFieldSolverAxialSoil(AxialSoilMapMixin, BHEFieldSolverAxial):
    """Variant 1 (imposed uniform wall temperature) + consistent soil map."""


class BHEFieldSolverCoupledSoil(AxialSoilMapMixin, BHEFieldSolverCoupled):
    """Variant coupled 1D + consistent soil map."""


class BHEFieldSolverCoupled2DSoil(AxialSoilMapMixin, BHEFieldSolverCoupled2D):
    """Variant coupled 2D (flux free per borehole) + consistent soil map."""
