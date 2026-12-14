# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
coupled_kernel_2d.py -- variant 2: flux varying with depth AND with borehole.

Variant 1 (`../coupled_axial_flux/`) lets the flux vary with depth but gives every
borehole the same profile -- a mean-field assumption laterally. Here that is
dropped: q_{k,s} is free per borehole k and per depth segment s, with all
boreholes still fed from one header, so they share the inlet fluid temperature.

Nothing is imposed on the wall temperature. Both redistribution mechanisms --
along the depth, and between boreholes -- fall out of the same coupling:

    ground     theta_{k,s}(t) = FLS response to the whole field's flux history
    borehole   phi_i,k, phi_o,k from Diersch Eq. (107), per borehole
    coupling   q'_{k,s} = [phi_i,k(z_s) + phi_o,k(z_s) - 2 theta_{k,s}] / R^Delta
    header     phi_in shared by every borehole

in depression variables (theta = T_undisturbed - T_wall, positive for extraction).

THE LINEAR SYSTEM
-----------------
Unknowns: q_{k,s} for k = 1..Nb, s = 1..n, plus the shared inlet phi_in --
Nb*n + 1 in total (201 for 25 boreholes and 8 segments). With theta eliminated,

    [ R^Delta I - (I_Nb (x) M) Gd ] q  -  (1_Nb (x) uv) phi_in
                                       = (I_Nb (x) M)(T_hist - Gd q_prev)
    sum_{k,s} q_{k,s} H_s = q_total

M, u, v, a_in, b are exactly variant 1's and identical for every borehole; only
the ground operator gains the lateral index.

THE GROUND OPERATOR
-------------------
    G_{(k,s),(k',s')}(t) = S_{kk'} int_0^t pref D(tau) R(d_{kk'},tau) Z[s,s'](tau) dtau

with d_{kk} = r_b, S_{kk} = 1. At each instant this is a Kronecker product of a
radial and a depth matrix; the tau-integral is not, which is what makes the
result layout dependent. It is assembled from one cumulative block per UNIQUE
pair distance, so cost scales with the number of distinct distances (~18 for a
5x5 grid) rather than with Nb^2.

OUTPUT
------
The field-mean fluid-weighted response sums over SOURCE boreholes with

    C_k'(tau) = (1/Nb) sum_k S_{k k'} R(d_{k k'}, tau),

split into the self part (k = k') and the neighbour part, because optigeos
convolves the first hourly and lumps the second into monthly blocks.

OVERFLOW-FREE ADVECTION (planning tool, batch P1; PE-02, V-26)
---------------------------------------------------------------
S_{kk'} = exp(<x_k - x_k', v>/2 alpha) overflowed for |v.d|/2 alpha > 709.78,
and inf * 0 gave NaN.  With the exact identity of `optigeos_v2.advection`,

    S_{kk'} R(d, tau) D(tau) = exp((v.d - |v| d)/2 alpha) * exp(-(d - |v| tau)^2/4 alpha tau)/tau,

the ground operator keeps its one block per unique distance: the block
integrates pref exp(-(d - |v| tau)^2/4 alpha tau)/tau Z (`decayed_radial`, the
decay and exp(|v| d/2 alpha) inside) and `_S` is the shift factor
exp((v.d - |v| d)/2 alpha) of each pair (<= 1 up to |v| dist_tol/2 alpha,
with the distance the block uses: r_b on the diagonal, where d = 0, so the
self term is R(r_b) D).  The output kernels use `decayed_self` and `one_sided`
(exp(-|x_k - x_k' - v tau|^2/4 alpha tau)/tau = S_{kk'} R D).  Every product is
the former one (round-off); nothing can overflow.
"""
import sys
import warnings
from pathlib import Path

import numpy as np
from scipy.spatial.distance import pdist, squareform

_HERE = Path(__file__).resolve().parent

from optigeos_v2 import advection, cancel                               # noqa: E402
from optigeos_v2.coupled_1d.coupled_kernel import (CoupledAxialFieldKernel,   # noqa: E402
                                                   solve_bordered)
from optigeos_v2.depth_integrals import output_kernel, wall_kernel   # noqa: E402

__all__ = ["CoupledFieldKernel2D"]


class CoupledFieldKernel2D(CoupledAxialFieldKernel):
    """
    Flux free in depth and per borehole. Reuses variant 1's BHE operators
    (`_build_bhe_operators`) unchanged -- they are per borehole and the same for
    every borehole -- and replaces the ground operator, the marching and the
    output kernels.
    """

    def __init__(self, *args, dist_tol=1e-6, max_unique=400, **kwargs):
        super().__init__(*args, **kwargs)
        self._dist_tol = float(dist_tol)
        self._max_unique = int(max_unique)
        self._built2 = False

    # ------------------------------------------------------------------
    def _pair_geometry(self):
        """(u_dist, u_idx, S): the unique pair distances (r_b on the diagonal),
        the index of each pair's distance, and S (Nb, Nb).

        planning tool (batch P1): S[k, k'] is the shift factor
        exp((<x_k - x_k', v> - |v| u)/2 alpha) with u = u_dist[u_idx[k, k']]
        the distance the pair's ground block uses (r_b on the diagonal, where
        the difference is 0); the rest of the former exp(<x_k - x_k', v>/2 alpha),
        exp(|v| u/2 alpha), is inside the blocks (`_build`, `decayed_radial`).
        Not clipped at 1 (as `advection.shift_factor` is): u is the group's
        distance, within dist_tol of |x_k - x_k'|, so the exponent is at most
        |v| dist_tol/2 alpha (5e-4 at 1e-3 m/s) and the product S * block stays
        the former S R(u) D exactly."""
        nb = self.nb
        d = squareform(pdist(self.pos))
        np.fill_diagonal(d, self.solver.rb)
        v = np.asarray(self.solver.advection_vector, dtype=float)
        diff = self.pos[:, None, :] - self.pos[None, :, :]        # x_k - x_k'

        key = np.round(d / self._dist_tol).astype(np.int64)
        uniq, inv = np.unique(key, return_inverse=True)
        u_dist = np.array([d.ravel()[np.flatnonzero(key.ravel() == kk)[0]]
                           for kk in uniq])
        if u_dist.size > self._max_unique:
            warnings.warn(
                f"{u_dist.size} distinct pair distances (Nb = {nb}); the ground "
                f"operator's memory scales with this. Consider a coarser "
                f"dist_tol for an irregular layout.", RuntimeWarning)
        inv = inv.reshape(nb, nb)
        vm = float(np.sqrt(v[0] ** 2 + v[1] ** 2))
        S = np.exp((diff[:, :, 0] * v[0] + diff[:, :, 1] * v[1] - vm * u_dist[inv])
                   / (2.0 * self.solver.alpha))
        return u_dist, inv, S

    def _nonfinite_text(self):
        """The developer text of a non-finite ground table (planning tool,
        batch P1): speed, diffusivity and the largest pair distance."""
        s_ = self.solver
        v = float(np.linalg.norm(np.asarray(s_.advection_vector, float)))
        pos = np.asarray(self.pos, float)
        dmax = (float(np.max(np.linalg.norm(pos[:, None, :] - pos[None, :, :], axis=2)))
                if len(pos) > 1 else 0.0)
        return (f"non-finite field kernel (v = {v:.3g} m/s, alpha = {s_.alpha:.3g} m2/s, "
                f"largest pair distance {dmax:.1f} m)")

    # ------------------------------------------------------------------
    def _build(self):
        """
        Build everything variant 2 needs. The parent `_build` is deliberately NOT
        called: it constructs the field-mean operator, which is exactly the
        approximation being dropped here.

        planning tool (T3): one cancel point (`optigeos_v2.cancel.check`) per
        level p of the lag table, per distinct pair distance, per source
        borehole and per segment of the output kernels.
        """
        s_, L, n, nb = self.solver, self.L, self.n_seg, self.nb
        alpha, pref = s_.alpha, 1.0 / (4.0 * np.pi * s_.ks)

        u_dist, self._u_idx, self._S = self._pair_geometry()
        nu = u_dist.size

        M = self.times.size
        t_ext = np.concatenate(([0.0], self.times))
        lag_of = np.full((M, M), -1, dtype=int)
        lags = []
        for p in range(M):
            cancel.check()
            for m in range(p + 1):
                lag_of[p, m] = len(lags)
                lags.append(self.times[p] - t_ext[m])
        self._lag_of, lags = lag_of, np.asarray(lags)

        tau = np.unique(np.concatenate(
            ([0.0], np.logspace(-1, np.log10(self.t_max), self._n_fine), lags)))
        ts = np.maximum(tau, 1e-6)
        v = np.asarray(s_.advection_vector, dtype=float)
        # planning tool (batch P1): no separate decay D(tau) any more -- it is
        # inside `decayed_radial` / `decayed_self` / `one_sided` (module docstring)

        # --- depth matrix Z[s,s'](tau) -----------------------------------
        # Closed form (Proposition 1 of closed_form_depth_integrals.tex): a
        # second difference of one (n+1)^2 table, with no quadrature axis at
        # all. The 160-point trapezoid this replaces carried ~1e-3 relative
        # error at short times.
        Zt = wall_kernel(self.edges, alpha, tau)

        # --- cumulative ground block per unique distance, at the lags -----
        # The tau march is a cumulative trapezoid, so `cumsum` does it in one
        # pass per distance instead of a Python loop over tau. Sampling it at
        # `lag_at` also gives EVERY lag its value: the old tau-index -> lag
        # dict kept only the last lag of any coincident pair and left the
        # others at zero. No lag coincides on a log time grid, so the shipped
        # cases are unchanged; the vectorised form simply cannot lose one.
        dtau = np.diff(tau)
        lag_at = np.searchsorted(tau, lags)
        # planning tool (batch P1): exp(-(u - |v| tau)^2/4 alpha tau)/tau, the
        # decay and exp(|v| u/2 alpha) inside; times the pair's shift factor
        # `_S` it is the former S R(u) D
        Ru_all = advection.decayed_radial(u_dist[:, None], v, alpha,
                                          ts[None, :])               # (nu, tau)
        if not np.isfinite(Ru_all).all():
            raise FloatingPointError(self._nonfinite_text())
        GAu = np.empty((nu, lags.size, n, n))
        cum = np.empty((tau.size, n, n))
        for iu in range(nu):
            cancel.check()
            integ = (pref * Ru_all[iu])[:, None, None] * Zt
            integ[tau <= 0.0] = 0.0
            cum[0] = 0.0
            # planning tool: assigned, not `out=cum[1:]` (numpy 2.3 keeps a
            # reference to the `out=` array of cumsum)
            cum[1:] = np.cumsum(0.5 * (integ[1:] + integ[:-1]) * dtau[:, None, None],
                                axis=0)
            GAu[iu] = cum[lag_at]
        self._GAu = GAu

        # --- fluid-weighted output kernels, per source borehole ----------
        Vs = self._Vs_on(tau)
        # planning tool (batch P1): R(r_b) D in one exponential (`decayed_self`)
        Rself = advection.decayed_self(s_.rb, v, alpha, ts)
        gself = (pref * Rself / nb)[:, None] * Vs                    # (tau, n)

        # C_k' = (1/Nb) sum_{k != k'} S_kk' R(d_kk') D = (1/Nb) sum exp(-|x_k - x_k'
        # - v tau|^2/4 alpha tau)/tau (`one_sided`, planning tool, batch P1: the
        # former product with D inside; all sources k of k' at once)
        Cinter = np.zeros((nb, tau.size))
        for kp in range(nb):
            cancel.check()
            src = np.flatnonzero(np.arange(nb) != kp)
            if src.size:
                Cinter[kp] = np.sum(advection.one_sided(self.pos[src] - self.pos[kp],
                                                        v, alpha, ts), axis=1)
        Cinter /= nb
        if not (np.isfinite(Cinter).all() and np.isfinite(Rself).all()):
            raise FloatingPointError(self._nonfinite_text())
        ginter = np.einsum("kt,t,tn->ktn", Cinter, np.full(tau.size, pref), Vs)  # (nb, tau, n)

        gself[tau <= 0.0] = 0.0
        ginter[:, tau <= 0.0] = 0.0
        self._gself, self._ginter = gself, ginter

        # Cumulative companions. `step_response` needs the STEP responses
        # (int_0^t g dtau) while `impulse_response` needs the integrands above;
        # variant 1 keeps the same pair as GV / gV. Using the integrand where the
        # cumulative belongs makes G decay like 1/t instead of growing.
        dtau = np.diff(tau)
        inc = 0.5 * (gself[1:] + gself[:-1]) * dtau[:, None]
        self._Gself = np.vstack([np.zeros((1, n)), np.cumsum(inc, axis=0)])
        inc2 = 0.5 * (ginter[:, 1:] + ginter[:, :-1]) * dtau[None, :, None]
        self._Ginter = np.concatenate(
            [np.zeros((nb, 1, n)), np.cumsum(inc2, axis=1)], axis=1)
        self._tau2, self._log_tau2 = tau, np.log(tau[1:])

        # The output kernel at every MARCHING lag, assembled once. The march
        # needs sum_{k,s} dq_{k,s} [Gself_s(lag) + Ginter_{k,s}(lag)], so the
        # two are summed here and `_field_response` is left with a contraction.
        # Interpolating inside the march instead -- the obvious reading of the
        # formula -- costs Nb*n*M(M+1)/2 SCALAR np.interp calls (380k on the 25
        # x 8 x 60 case) and dominated the whole march at ~90 % of its time.
        # Variant 1 evaluates its GV at the lags the same way, via `_interp`.
        pos = lags > 0.0
        ln_lag = np.log(np.where(pos, lags, 1.0))
        W = np.empty((lags.size, nb, n))
        for sp in range(n):
            cancel.check()
            w_self = np.interp(ln_lag, self._log_tau2, self._Gself[1:, sp])
            for k in range(nb):
                W[:, k, sp] = w_self + np.interp(ln_lag, self._log_tau2,
                                                 self._Ginter[k, 1:, sp])
        W[~pos] = 0.0               # the old per-lag `if lag <= 0: continue`
        self._Wout = W

        self._built = True          # satisfy the parent's guards
        self._built2 = True

    # ------------------------------------------------------------------
    def _Vs_on(self, tau):
        """V_s(tau), rescaled so sum_s V_s equals optigeos' closed-form V."""
        s_, L = self.solver, self.L
        Am, Mm = s_._AM_vals(L)
        Vs = output_kernel(self.edges, L, Am, Mm, s_.alpha, tau)

        # sum_s V_s = V(L,t) is now an identity (Corollary 1 of the .tex), so
        # this rescale is 1 to round-off where it used to absorb the
        # quadrature error. Kept because it is what makes the uniform-profile
        # reduction exact BY CONSTRUCTION rather than to a tolerance -- and a
        # factor drifting off 1 would mean the closed form and optigeos' own
        # V_kernel had diverged.
        V_an = np.asarray(s_._V_kernel(L, np.maximum(tau, 1e-6)), dtype=float)
        tot = Vs.sum(axis=1)
        scale = np.ones_like(tot)
        np.divide(V_an, tot, out=scale, where=tot != 0.0)
        Vs *= scale[:, None]
        Vs[tau <= 0.0] = 0.0
        return Vs

    def _G_at(self, lag_index):
        """The (Nb*n, Nb*n) ground operator at one marching lag."""
        n, nb = self.n_seg, self.nb
        big = self._GAu[:, lag_index][self._u_idx] * self._S[:, :, None, None]
        return big.transpose(0, 2, 1, 3).reshape(nb * n, nb * n)

    # ------------------------------------------------------------------
    def step_response(self):
        """planning tool (T3): one cancel point (`optigeos_v2.cancel.check`) per
        level p."""
        if not self._built2:
            self._build()
        if not self._bhe_built:
            self._build_bhe_operators()

        n, nb, M = self.n_seg, self.nb, self.times.size
        N = n * nb
        H_all = np.tile(self.H, nb)
        IM = np.kron(np.eye(nb), self._M)
        uv = np.tile(self._u + self._a_in * self._v, nb)
        eye = np.eye(N)                           # hoisted out of the march

        dq = np.zeros((M, N))
        q_prev = np.zeros(N)
        G = np.empty(M)
        profiles = np.empty((M, n))
        self.q_field = np.empty((M, nb, n))
        self.T_in_hist = np.zeros(M)

        for p in range(M):
            cancel.check()
            T_hist = np.zeros(N)
            for m in range(p):
                T_hist += self._G_at(self._lag_of[p, m]) @ dq[m]
            Gd = self._G_at(self._lag_of[p, p])

            if self.uniform_profile:
                # Regression path: force the flux uniform in depth AND across
                # boreholes, i.e. exactly what optigeos does. sum q H_s over all
                # (k,s) is Nb * L / (L*Nb) = 1, so the constraint is satisfied.
                # Without this branch `uniform_profile=True` is silently ignored
                # and the "uniform" baseline reproduces the coupled answer.
                q = np.full(N, 1.0 / (self.L * self.nb))
            else:
                # Same bordered structure as variant 1, with the segment index
                # widened to (borehole, segment): N physical rows plus the one
                # shared energy balance row. Schur complement on the physical
                # block -- see `solve_bordered` in ../coupled_1d/.
                A_block = self.RD1 * eye - IM @ Gd
                f = IM @ (T_hist - Gd @ q_prev)
                q, self.T_in_hist[p] = solve_bordered(A_block, -uv, H_all, f)

            dq[p] = q - q_prev
            q_prev = q
            qf = q.reshape(nb, n)
            self.q_field[p] = qf
            profiles[p] = (qf * self.H).sum(axis=0)      # field load fraction / level
            G[p] = self._field_response(p, dq)

        self.profiles = profiles
        self._dq2 = dq
        return self.times, G, profiles

    def _field_response(self, p, dq):
        """
        Field response at time level `p`: the flux history contracted against
        the fluid-weighted output kernel at each marching lag.

        `self._Wout` already holds Gself + Ginter at those lags (see `_build`),
        so this is one contraction instead of Nb*n interpolations per history
        step.
        """
        nb, n = self.nb, self.n_seg
        idx = self._lag_of[p, :p + 1]
        return float(np.einsum("mks,mks->",
                               dq[:p + 1].reshape(p + 1, nb, n),
                               self._Wout[idx]))

    # ------------------------------------------------------------------
    def impulse_response(self, time_hourly, part="total"):
        """
        g(t) for optigeos' convolution. `part` selects the hourly self term or
        the monthly-lumped inter term, exactly as the parent classes.

        planning tool (T3): one cancel point (`optigeos_v2.cancel.check`) per
        increment m.
        """
        if not self._built2:
            self._build()
        self.step_response()
        th = np.asarray(time_hourly, dtype=float)
        t_ext = np.concatenate(([0.0], self.times))
        out = np.zeros_like(th)
        nb, n = self.nb, self.n_seg

        for m in range(self.times.size):
            cancel.check()
            lag = th - t_ext[m]
            sel = lag > 0.0
            if not np.any(sel):
                continue
            ll = np.log(lag[sel])
            d = self._dq2[m].reshape(nb, n)
            for s in range(n):
                if part in ("total", "self"):
                    w = d[:, s].sum()
                    if w != 0.0:
                        out[sel] += w * np.interp(ll, self._log_tau2,
                                                  self._gself[1:, s])
                if part in ("total", "inter"):
                    for k in range(nb):
                        if d[k, s] == 0.0:
                            continue
                        out[sel] += d[k, s] * np.interp(
                            ll, self._log_tau2, self._ginter[k, 1:, s])
        return out * (self.L * self.nb)

