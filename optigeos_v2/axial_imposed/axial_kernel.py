# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
axial_kernel.py -- axial (depth-varying) heat flux profile for optigeos.

WHY
---
optigeos spreads each borehole's load evenly over its depth
(`q_prime_bhe = q_base / L / Nb`). Letting the flux vary with depth, so that the
borehole wall temperature comes out uniform along the depth, removes most of the
difference between optigeos' uniform-flux assumption and a field that is allowed
to redistribute -- about 2.4 K on the 6 m / 25-borehole test case at 20 years.

The size of that gap was estimated by comparison with g-function calculations
(pygfunction). Those are a useful INDEPENDENT reference, not ground truth: they
carry their own idealisations (uniform borehole wall temperature or mixed inlet
temperature, pure conduction with no groundwater advection, piecewise-constant
segments). They are used here to cross-check, not as a target to imitate.

WHAT IS KEPT
------------
Everything. The analytic depth integration stays: the wall temperature is still
resolved vertically through `_V_kernel`'s Green's function. The only change is
that the SOURCE is piecewise constant over `n_seg` depth segments instead of
constant, so the single kernel V becomes one kernel V_s per source segment.
Because V(L,t) = sum_s V_s(L,t) exactly (verified to 3e-15), a uniform profile
reproduces optigeos' present behaviour identically.

optigeos' CONVOLUTION IS UNCHANGED. `BHEFieldSolverAxial` still evaluates

    psi(L) * fftconvolve(q_base/(L*Nb), K)

with the same input as `_Psi_self` / `_Psi_inter`. The only difference is the
content of the kernel. With a uniform profile it equals optigeos' own
`g_self + g_neighbours`, so present behaviour is reproduced exactly.

`K` is the impulse response INTEGRATED over each convolution step, Eq. (26) of
Section 8, which is what the old `g(t_j) * dt` approximated -- see
`conv_kernel` below and `optigeos_v2/step_kernel.py`. The baseline solver's
kernels are built the same way, so the reduction is unaffected.

SCOPE -- FIXED LAYOUT ONLY
--------------------------
The profile depends on the layout, on L and on time. This module solves it once
for a GIVEN geometry. It is therefore valid only while the borehole positions and
L are held fixed. Using it inside an optimiser that varies either would silently
use a stale profile -- `BHEFieldSolverAxial` raises rather than allow that.

THE MODEL
---------
Per depth level s, for a unit total field load:

    T_s(t)  = sum_s' (GA[s,s'] * dq_s')(t)      wall temperature at level s
    T_s(t)  = T(t)   for all s                  uniform wall temperature in depth
    sum_s q_s H_s Nb = 1                        energy conservation

    GA[s,s'](t) = int_0^t pref * D(tau) * C(tau) * Z[s,s'](tau) dtau
    C(tau)      = R(r_b,tau) + R_sum_neighbors(tau)     <- the layout, per optigeos

Note GA does NOT factor into (distance) x (depth) even though the integrand does
at each instant: both factors depend on tau, and that is exactly what carries the
layout dependence into the profile. Verified against pygfunction's non-separable
segment factors to 3-4 decimals (see ../mift_single_segment/).

The output uses the fluid-weighted kernel instead of the wall-temperature one:

    GV_s(t) = int_0^t pref * D(tau) * C(tau) * V_s(tau) dtau
    V_s(t)  = int_0^L Z(z; d_s, H_s, t) w(z) dz
    w(z)    = [f4(L-z) + f5(L-z)] / (f3(L) - f2(L))      Diersch Eq. (112)
"""
import numpy as np
from scipy.optimize import brentq
from scipy.special import erf

from optigeos_v2 import advection, cancel
from optigeos_v2.depth_integrals import output_kernel, wall_kernel
from optigeos_v2.step_kernel import step_kernel

__all__ = ["segment_ratios_graded", "AxialFieldKernel"]


# ---------------------------------------------------------------------------
def segment_ratios_graded(n_seg, end_length_ratio=0.02):
    """
    Segment length fractions, short at the ends where the axial gradient in the
    borehole wall temperature is steepest. Graded 6-8 segments reach the accuracy
    of 12+ uniform ones.

    Geometric from each end toward the middle, with the common ratio chosen so
    the fractions sum to 1 and the end segments equal `end_length_ratio`. This
    reproduces pygfunction's `utilities.segment_ratios` exactly -- e.g. n = 8,
    e = 0.02 gives [0.02, 0.0497, 0.1235, 0.3068, ...] -- without taking a
    pygfunction dependency into optigeos.
    """
    if n_seg == 1:
        return np.array([1.0])
    if n_seg == 2:
        return np.array([0.5, 0.5])

    e = float(end_length_ratio)
    half, odd = n_seg // 2, n_seg % 2

    def residual(q):
        s = e * (q ** half - 1.0) / (q - 1.0)
        return 2.0 * s + (e * q ** half if odd else 0.0) - 1.0

    q = brentq(residual, 1.0 + 1e-12, 50.0)
    left = e * q ** np.arange(half)
    parts = [left, np.array([e * q ** half])] if odd else [left]
    r = np.concatenate(parts + [left[::-1]])
    return r / r.sum()


def Z_segment(z, d, H, alpha, t):
    """
    Finite line source depth kernel (with the surface image) for a source on
    [d, d+H], evaluated at depth z. Reduces to optigeos' `_mathcal_Z` for
    d = 0, H = L, and telescopes over contiguous segments.
    """
    s = 2.0 * np.sqrt(alpha * t)
    return 0.5 * (erf((z - d) / s) - erf((z - d - H) / s)
                  + erf((z + d) / s) - erf((z + d + H) / s))


# ---------------------------------------------------------------------------
class AxialFieldKernel:
    """
    Precomputes the field step response G(t) with an axially varying flux
    profile, for a FIXED layout and length.

    Usage
    -----
        k = AxialFieldKernel(solver, L, positions, bhe_solution)
        K = k.conv_kernel(time_hourly)              # drop-in for g_self+g_inter
        T = psi(L) * fftconvolve(q_base/(L*Nb), K)[:Nt]
    """

    def __init__(self, solver, L, pos, bhe_solution, n_seg=8,
                 end_length_ratio=0.02, t_max=None, n_times=60, n_fine=2000,
                 uniform_profile=False):
        self.solver = solver
        self.L = float(L)
        self.pos = np.asarray(pos, dtype=float)
        self.nb = self.pos.shape[0]
        self.sol = bhe_solution
        self.n_seg = int(n_seg)
        self.uniform_profile = bool(uniform_profile)

        r = segment_ratios_graded(self.n_seg, end_length_ratio)
        self.edges = np.concatenate(([0.0], np.cumsum(r) * self.L))
        self.H = np.diff(self.edges)

        self.t_max = float(t_max if t_max is not None else 50 * 8760 * 3600.0)
        self.times = np.logspace(np.log10(3600.0), np.log10(self.t_max), n_times)
        # No depth-quadrature knob: the depth integrals are closed form
        # (`optigeos_v2.depth_integrals`). `n_fine`, the tau grid, is the
        # remaining accuracy knob.
        self._n_fine = int(n_fine)
        self._built = False

    # -- optigeos' own radial aggregation, evaluated at arbitrary tau -------
    def _C_split_decayed(self, tau):
        """
        (R(r_b,tau) D(tau), D(tau) R_sum_neighbors(tau)) kept SEPARATE, because
        optigeos treats them differently: `_Psi_self` convolves hourly,
        `_Psi_inter` lumps into monthly blocks. Replicating that split is what
        lets the axial kernel reproduce optigeos exactly with a uniform profile.

        planning tool (batch P1, overflow-free advection): the decay
        D(tau) = exp(-|v|^2 tau / 4 alpha) is inside both values. The former
        `_C_split` returned R(r_b) and (1/Nb) sum_{i>j} 2cosh(v.d/2 alpha) R(d)
        and the callers multiplied D; 2cosh overflows for |v.d|/2 alpha > 709.78
        and inf * D(tau -> 0) gave NaN (PE-09, PE-03, V-26). The exact
        one-exponential forms of `optigeos_v2.advection`:

            R(r_b) D = exp(-(r_b^2 + |v|^2 tau^2) / 4 alpha tau) / tau
            D R_nb   = (1/Nb) sum_{i>j} [exp(-|d - v tau|^2 / 4 alpha tau)
                                         + exp(-|d + v tau|^2 / 4 alpha tau)] / tau
        """
        s = self.solver
        tau = np.atleast_1d(np.asarray(tau, dtype=float))
        v = np.asarray(s.advection_vector, dtype=float)
        R_self = advection.decayed_self(s.rb, v, s.alpha, tau)
        R_nb = advection.decayed_pair_sum(self.pos, v, s.alpha, tau)
        return R_self, R_nb

    def _C(self, tau):
        """D(tau) (R(r_b,tau) + R_sum_neighbors(tau)), exactly as
        _Psi_self/_Psi_inter -- the decayed total of `_C_split_decayed`
        (planning tool, batch P1: the decay D is included)."""
        R_self, R_nb = self._C_split_decayed(tau)
        return R_self + R_nb

    def _weighting(self, z):
        """w(z) = [f4(L-z) + f5(L-z)] / (f3(L) - f2(L)), Diersch Eq. (112)."""
        zz = self.L - z
        return (self.sol.f4(zz) + self.sol.f5(zz)) / (self.sol.f3(self.L)
                                                      - self.sol.f2(self.L))

    # -- the two cumulative kernels ----------------------------------------
    def _build(self):
        """
        GA[s,s'](t) : step response of the WALL temperature at level s to a unit
                      specific load on level s'  -> drives the profile solve
        GV[s](t)    : step response of the FLUID-weighted output to the same
                      -> produces the field response optigeos consumes
        """
        s_, L, n = self.solver, self.L, self.n_seg
        alpha, pref = s_.alpha, 1.0 / (4.0 * np.pi * s_.ks)

        tau = np.unique(np.concatenate(
            ([0.0], np.logspace(-1, np.log10(self.t_max), self._n_fine))))
        # planning tool (batch P1): the decay D(tau) is inside both tables
        # (`_C_split_decayed`); pref * D * R before, without its overflow
        Rs_d, Rn_d = self._C_split_decayed(np.maximum(tau, 1e-6))
        scale_self = pref * Rs_d
        scale_inter = pref * Rn_d
        scale = scale_self + scale_inter          # the profile sees the TOTAL
        scale[tau <= 0.0] = 0.0
        scale_self[tau <= 0.0] = 0.0
        scale_inter[tau <= 0.0] = 0.0

        # The two depth integrals in closed form (Propositions 1 and 3 of
        # ../closed_form_depth_integrals.tex), evaluated on the whole tau grid
        # at once. These replace a tau x s x s' trapezoid over a depth-node
        # grid, which carried ~1e-3 relative error at short times.
        Am, Mm = s_._AM_vals(L)
        curA_all = wall_kernel(self.edges, alpha, tau)              # (K, n, n)
        curV_all = output_kernel(self.edges, L, Am, Mm, alpha, tau)  # (K, n)

        # sum_s V_s(t) = V(L,t) is now an identity, so this rescale is 1 to
        # round-off where it used to cancel the quadrature error. Kept: it is
        # what makes a uniform profile reproduce optigeos' kernel exactly BY
        # CONSTRUCTION, and a factor drifting off 1 would mean the closed form
        # and optigeos' own V_kernel had diverged.
        V_an = np.asarray(s_._V_kernel(L, np.maximum(tau, 1e-6)), dtype=float)
        tot = curV_all.sum(axis=1)
        f = np.ones_like(tot)
        np.divide(V_an, tot, out=f, where=tot != 0.0)
        curV_raw = curV_all * f[:, None]
        curV_raw[tau <= 0.0] = 0.0

        # cumulative trapezoid over tau, in one pass
        curA = curA_all * scale[:, None, None]
        curV = curV_raw * scale[:, None]
        dtau = np.diff(tau)
        GA = np.concatenate([np.zeros((1, n, n)), np.cumsum(
            0.5 * (curA[1:] + curA[:-1]) * dtau[:, None, None], axis=0)])
        GV = np.concatenate([np.zeros((1, n)), np.cumsum(
            0.5 * (curV[1:] + curV[:-1]) * dtau[:, None], axis=0)])
        gV_self = curV_raw * scale_self[:, None]     # dGV_s/dt, self  -> hourly
        gV_inter = curV_raw * scale_inter[:, None]   # dGV_s/dt, inter -> lumped

        self._tau, self._GA, self._GV = tau, GA, GV
        self._gV_self, self._gV_inter = gV_self, gV_inter
        self._gV = gV_self + gV_inter     # total, for the step response
        self._log_tau = np.log(tau[1:])   # tau[0] = 0; interpolate in log-lag
        self._built = True

    def _interp(self, arr, lags):
        """Interpolate a cumulative kernel onto arbitrary lags."""
        flat = arr.reshape(arr.shape[0], -1)
        out = np.empty((len(lags), flat.shape[1]))
        for j in range(flat.shape[1]):
            out[:, j] = np.interp(lags, self._tau, flat[:, j])
        return out.reshape((len(lags),) + arr.shape[1:])

    # -- the profile solve --------------------------------------------------
    def step_response(self):
        """
        March the axial redistribution over `self.times`.
        Returns (times, G, profiles) with
            G[p]          field response to a unit TOTAL load step  [K/W]
            profiles[p,s] load fraction in level s at time p (sums to 1)

        planning tool (T3): one cancel point (`optigeos_v2.cancel.check`) per
        level p.
        """
        if not self._built:
            self._build()
        n, M = self.n_seg, self.times.size
        t_ext = np.concatenate(([0.0], self.times))
        Hn = self.H * self.nb                       # sum(q_s * H_s * nb) = 1 W

        lag_idx = np.full((M, M), -1, dtype=int)
        lags = []
        for p in range(M):
            for m in range(p + 1):
                lag_idx[p, m] = len(lags)
                lags.append(self.times[p] - t_ext[m])
        GA = self._interp(self._GA, np.asarray(lags))
        GV = self._interp(self._GV, np.asarray(lags))

        dq = np.zeros((M, n))
        q_prev = np.zeros(n)
        G = np.empty(M)
        profiles = np.empty((M, n))

        for p in range(M):
            cancel.check()
            if self.uniform_profile:                # regression mode
                q = 1.0 / (self.L * self.nb) * np.ones(n)
            else:
                T_hist = np.zeros(n)
                for m in range(p):
                    T_hist += GA[lag_idx[p, m]] @ dq[m]
                Gd = GA[lag_idx[p, p]]
                A = np.zeros((n + 1, n + 1))
                b = np.zeros(n + 1)
                A[:n, :n] = Gd
                A[:n, n] = -1.0
                b[:n] = Gd @ q_prev - T_hist
                A[n, :n] = Hn
                b[n] = 1.0
                q = np.linalg.solve(A, b)[:n]

            dq[p] = q - q_prev
            q_prev = q
            profiles[p] = q * Hn
            G[p] = sum(GV[lag_idx[p, m]] @ dq[m] for m in range(p + 1))

        self.profiles = profiles
        self._dq = dq
        return self.times, G, profiles

    def impulse_response(self, time_hourly, part="total"):
        r"""
        g_axial(t), the IMPULSE response: a uniform profile returns exactly
        optigeos' own `g_self + g_neighbours`. Formally g_axial = (L*Nb) dG/dt.

        This is the integrand, not the array the convolution takes -- see
        `conv_kernel`, which discretises it (Section 8) by integrating it over
        each step, Eq. (26); `g_axial(t_j) * dt` was the old Eq. (24) form.

        No numerical differentiation is involved: GV_s is the cumulative integral
        of a known integrand, so

            dG/dt(t) = sum_m sum_s dq_s(m) * gV_s(t - t_m),
            gV_s(tau) = pref * D(tau) * C(tau) * V_s(tau)

        i.e. the same sum as the step response with the cumulative kernel GV
        swapped for its integrand gV.

        planning tool (T3): one cancel point (`optigeos_v2.cancel.check`) per
        increment m.
        """
        if not self._built:
            self._build()
        self.step_response()                      # fills self._dq
        src = {"total": self._gV, "self": self._gV_self,
               "inter": self._gV_inter}[part]
        th = np.asarray(time_hourly, dtype=float)
        t_ext = np.concatenate(([0.0], self.times))
        out = np.zeros_like(th)
        for m in range(self.times.size):
            cancel.check()
            lag = th - t_ext[m]
            sel = lag > 0.0
            if not np.any(sel):
                continue
            for s in range(self.n_seg):
                w = self._dq[m, s]
                if w == 0.0:
                    continue
                out[sel] += w * np.interp(np.log(lag[sel]),
                                          self._log_tau, src[1:, s])
        return out * (self.L * self.nb)

    # -- Eq. (26): the same response, integrated over each step -------------
    def conv_kernel(self, nodes, part="total"):
        r"""
        The array that multiplies the load inside optigeos' convolution:

            int_{t_{j-1}}^{t_j} g(s) ds            Eq. (26)

        Reads `impulse_response`. Inherited by the coupled variants: they
        override `impulse_response`, not this.

        Differencing the cumulative kernels `_GV_*` at the two step edges would
        be cheaper, but they live on the kernel's own `n_fine` log-tau grid,
        which has no node near an hourly lag; reading a step off it doubled the
        uniform-reduction drift. Going through `step_kernel` instead puts the
        node times INTO the quadrature grid, exactly as the baseline solver's
        own kernels do.
        """
        return step_kernel(lambda tau: self.impulse_response(tau, part=part),
                           nodes)
