# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
coupled_hessian.py -- second derivatives of the coupled-1D constraints.

Companion to `coupled_gradient.py`: same forward model, same discretisation,
one more derivative.  The derivation is `constraint_hessians_coupled1D.tex`
beside this file; the equation numbers quoted below are its.

WHAT IS RETURNED
----------------
`scipy.optimize.NonlinearConstraint` and Ipopt both want the CONTRACTED
Hessian, never the individual rows:

    hess(x, v) = sum_i v_i grad^2 c_i(x)          (N, N), N = 1 + 2 Nb

so `v` is folded into the output stage before any march is run and one pass
serves every row.

THE THREE STRUCTURAL FACTS
--------------------------
1. Positions enter the whole model ONLY through the scalar neighbour aggregate
   R(tau; p) (Sec. 2 of the note), and every stage downstream of R is LINEAR in
   it.  So the position-position block inherits its curvature from d2R/dp2
   alone -- there is no second-order kernel derivative anywhere in it, and the
   mixed L-position entries need only the FIRST L-derivatives that
   `coupled_gradient` already builds.  Of the N^2 entries exactly one, (L, L),
   needed a closed form that did not exist: Propositions 5 and 6, now
   `depth_integrals.wall_kernel_dL2` / `output_kernel_dL2`.

2. The march residual is jointly LINEAR in the state and in the kernel tables,
   so d2F/dy2 = 0 and d2F/dG2 = 0.  The second-order tangent therefore solves
   the SAME block-triangular system as the first (same LU factors), driven by
   cross terms of first-order tangents -- Eq. (10) of the note.

3. The output stage is BILINEAR in (Delta q, g), so its second derivative is a
   sum of four bilinear evaluations and `f_yy` vanishes.

WHAT IS AND IS NOT IMPLEMENTED HERE
-----------------------------------
Implemented and tested (`tests/test_coupled_hessian.py`): the second-order
tables of Secs. 3-4, `d2R/dp dp`, `d2/dL2` of the BHE operators, and the
second-order march of Sec. 5.  **The output-stage assembly (Eq. 11) and the
soil rows are NOT implemented**, so this class produces no Hessian and nothing
here reaches a solver -- there is deliberately no `opt.hessian` switch.

That stop is a measurement, not an oversight.  The pair assembly is
O(N^2 M^2 n^2) and dominates, so a design point carrying its Hessian costs
roughly twice one that does not; meanwhile `trust-constr` on the shipped
25-borehole case converges in 26 iterations / 23 builds / **52 CG iterations**
-- fewer than two Krylov steps per outer iteration.  A Hessian improves the
MODEL of a trust-region subproblem that is already being solved in a couple of
steps, because the objective is linear and the active set is small.  Supplying
an exact Hessian on reduced cases changed the iteration count by nothing
(12 vs 12, 11 vs 11).  See Sec. 8 of the note and "The constraint Hessian" in
CLAUDE.md, which also records the caveat on those two reduced cases.

What is here is kept because it is the expensive half of the derivation, it is
verified, and it is what a future problem with real objective curvature --
`multipop`'s quadratic `sum_X N_X L_X^2` -- would build on.
"""
import numpy as np
from scipy.linalg import lu_solve

from optigeos_v2.depth_integrals import wall_kernel_dL2, output_kernel_dL2


class CoupledHessian:
    """
    Second-derivative machinery for a built `CoupledJacobian`.

    Parameters
    ----------
    cj : CoupledJacobian
        Already constructed for the design point in question.  Its cached
        first-order tangents (`march_sensitivities`) are reused verbatim --
        the Hessian adds no first-order work.
    """

    def __init__(self, cj):
        self.cj = cj
        self.k = cj.k
        self.s = cj.s
        self.n = cj.k.n_seg
        self.M = cj.k.times.size
        self.nb = cj.k.nb
        self.N = 1 + 2 * cj.k.nb
        self._tables_LL()
        self._ddR_table()
        self._operator_derivs_LL()

    # ------------------------------------------------------------------
    # (L, L): the only block needing new closed forms -- Propositions 5, 6
    # ------------------------------------------------------------------
    def _tables_LL(self):
        cj, k, s_ = self.cj, self.k, self.k.solver
        L, alpha = k.L, s_.alpha
        tau = k._tau

        ddcurA = wall_kernel_dL2(k.edges, L, alpha, tau,
                                 A=cj.curA_u, dA=cj.dcurA_u)

        Am, Mm = s_._AM_vals(L)
        dAm = s_._DA_vals(L)
        ddAm = s_._DDA_vals(L)
        ddcVq = output_kernel_dL2(k.edges, L, Am, Mm, dAm, ddAm, alpha, tau)

        # The phi rescale of `_rebuild_tables` is the identity to round-off
        # (sum_s V_s = V is exact in closed form), so phi = 1, dphi = 0 and
        # therefore ddphi = 0.  Taking d2V_an/dL2 := sum_s d2cVq_s/dL2 -- the
        # same identity the forward kernel relies on -- makes that exact rather
        # than approximate, and keeps the second derivative consistent with the
        # value and the first derivative.
        self.ddcurA_u = ddcurA
        self.ddcurV_raw = ddcVq

        self.ddGA_LL = cj._cumtrapz(cj.scale[:, None, None] * ddcurA)
        self.ddgV_self_LL = ddcVq * cj.scale_self[:, None]
        self.ddgV_inter_LL = ddcVq * cj.scale_inter[:, None]
        self.ddGA_LL_lag = cj._interp_lags(self.ddGA_LL, cj.lags)

    # ------------------------------------------------------------------
    # d2R/dp dp -- Eq. (3) of the note.  Elementary, and the ONLY source of
    # position curvature anywhere in the model.
    # ------------------------------------------------------------------
    def _ddR_table(self):
        k, s_ = self.k, self.k.solver
        tau = np.maximum(k._tau, 1e-6)
        pos, nb, alpha = k.pos, k.nb, s_.alpha
        v = np.asarray(s_.advection_vector, float)
        K = tau.size
        ddR = np.zeros((K, 2 * nb, 2 * nb))
        if nb > 1:
            d = pos[:, None, :] - pos[None, :, :]          # delta_ij (nb, nb, 2)
            d2 = np.sum(d ** 2, axis=2)
            dot = d @ v
            S = 2.0 * np.cosh(dot / (2.0 * alpha))
            Sh = 2.0 * np.sinh(dot / (2.0 * alpha))
            np.fill_diagonal(d2, np.inf)                   # exclude self-pairs
            Phi = (1.0 / tau[:, None, None]) * \
                np.exp(-d2[None] / (4.0 * alpha * tau[:, None, None]))

            # Eq. (2): d2 omega / d delta_c d delta_d, per pair and per tau
            a2 = 4.0 * alpha * alpha
            W = np.empty((K, nb, nb, 2, 2))
            for c in range(2):
                for dd in range(2):
                    kron = 1.0 if c == dd else 0.0
                    W[:, :, :, c, dd] = Phi * (
                        S[None] * (v[c] * v[dd] / a2)
                        - Sh[None] * (v[c] * d[None, :, :, dd]
                                      + v[dd] * d[None, :, :, c])
                        / (a2 * tau[:, None, None])
                        + S[None] * (d[None, :, :, c] * d[None, :, :, dd])
                        / (a2 * tau[:, None, None] ** 2)
                        - S[None] * kron / (2.0 * alpha * tau[:, None, None]))
            W[:, np.arange(nb), np.arange(nb)] = 0.0       # no self-pair

            # graph-Laplacian assembly: diagonal block i sums over neighbours,
            # off-diagonal block (i, j) is minus the single pair term
            for i in range(nb):
                for c in range(2):
                    for dd in range(2):
                        ddR[:, 2 * i + c, 2 * i + dd] = W[:, i, :, c, dd].sum(axis=1)
            for i in range(nb):
                for j in range(nb):
                    if i == j:
                        continue
                    ddR[:, 2 * i:2 * i + 2, 2 * j:2 * j + 2] = -W[:, i, j]
            ddR /= nb
        ddR[k._tau <= 0.0] = 0.0
        self.ddR = ddR                                     # (K, 2Nb, 2Nb)

    # ------------------------------------------------------------------
    # d2/dL2 of the BHE operators of the coupled solve
    # ------------------------------------------------------------------
    def _operator_derivs_LL(self):
        k = self.k
        sol, L, n = k.sol, k.L, k.n_seg
        z_mid = k._z_mid

        def seg_dd(Dfun, DDfun, z_obs, sp):
            r"""d^2/dL^2 of int_{c_sp}^{min(c_sp+1, z_obs)} f(z_obs - x) dx
            when every length scales with L.  Substituting x = L y turns the
            integral into L * I(L), I = int fun(L g) dy with g = (z_obs - x)/L,
            so val'' = 2 I' + L I'' -- in x coordinates

                val'' = [ 2 int (z_obs-x) f'(.) dx + int (z_obs-x)^2 f''(.) dx ] / L^2.
            """
            lo, hi = k.edges[sp], min(k.edges[sp + 1], z_obs)
            if hi <= lo:
                return 0.0
            x = np.linspace(lo, hi, k._n_quad_f)
            g = z_obs - x
            return (2.0 * float(np.trapezoid(g * Dfun(g), x))
                    + float(np.trapezoid(g * g * DDfun(g), x))) / (L * L)

        ddA4 = np.zeros((n, n))
        ddA5 = np.zeros((n, n))
        for s in range(n):
            for sp in range(n):
                ddA4[s, sp] = seg_dd(sol.Df4, sol.DDf4, z_mid[s], sp)
                ddA5[s, sp] = seg_dd(sol.Df5, sol.DDf5, z_mid[s], sp)
        ddA4L = np.array([seg_dd(sol.Df4, sol.DDf4, L, sp)
                          for sp in range(n)])
        ddA5L = np.array([seg_dd(sol.Df5, sol.DDf5, L, sp)
                          for sp in range(n)])
        # the first derivatives of the same integrals, needed for b''
        dA4L = np.array([self._seg_d(sol.f4, sol.Df4, L, sp) for sp in range(n)])
        dA5L = np.array([self._seg_d(sol.f5, sol.Df5, L, sp) for sp in range(n)])
        A4L = np.array([self.cj._seg_check(sol.f4, L, sp) for sp in range(n)])
        A5L = np.array([self.cj._seg_check(sol.f5, L, sp) for sp in range(n)])

        Q = sol.f3(L) - sol.f2(L)                    # DW
        dQ = sol.Df3(L) - sol.Df2(L)
        ddQ = sol.DDf3(L) - sol.DDf2(L)

        def quot_dd(P, dP, ddP):
            """d^2/dL^2 of P/Q."""
            return (ddP / Q - 2.0 * dP * dQ / Q ** 2
                    - P * ddQ / Q ** 2 + 2.0 * P * dQ ** 2 / Q ** 3)

        # a_in = (f1 + f2)(L) / DW
        P = sol.f1(L) + sol.f2(L)
        dP = sol.Df1(L) + sol.Df2(L)
        ddP = sol.DDf1(L) + sol.DDf2(L)
        dda_in = quot_dd(P, dP, ddP)
        # b = (A4L + A5L) / DW
        ddb = quot_dd(A4L + A5L, dA4L + dA5L, ddA4L + ddA5L)

        # u, v are evaluated at z_mid = zeta L with zeta fixed
        zeta = z_mid / L
        ddu = (sol.DDf1(z_mid) - sol.DDf2(z_mid)) * zeta ** 2
        ddv = (sol.DDf2(z_mid) + sol.DDf3(z_mid)) * zeta ** 2
        dv = (sol.Df2(z_mid) + sol.Df3(z_mid)) * zeta
        db = ((dA4L + dA5L) * Q - (A4L + A5L) * dQ) / Q ** 2
        da_in = (dP * Q - P * dQ) / Q ** 2

        self.ddM_L = (np.outer(ddv, k._b) + 2.0 * np.outer(dv, db)
                      + np.outer(k._v, ddb) + (ddA4 - ddA5))
        self.dduv_L = (ddu + dda_in * k._v + 2.0 * da_in * dv
                       + k._a_in * ddv)

    def _seg_d(self, fun, Dfun, z_obs, sp):
        """d/dL of the same segment integral -- mirrors `seg_int_and_dL`."""
        k = self.k
        lo, hi = k.edges[sp], min(k.edges[sp + 1], z_obs)
        if hi <= lo:
            return 0.0
        x = np.linspace(lo, hi, k._n_quad_f)
        val = float(np.trapezoid(fun(z_obs - x), x))
        return (val + float(np.trapezoid((z_obs - x) * Dfun(z_obs - x), x))) / k.L

    # ------------------------------------------------------------------
    # tables at the march lags, per design component / pair
    # ------------------------------------------------------------------
    def _dR_component(self, a):
        """rho_a = dR/dtheta_a on the fine grid; zero for a = L (Eq. 4)."""
        if a == 0:
            return None
        i, c = divmod(a - 1, 2)
        return self.cj.dRn[:, i, c]

    def dGA_lag(self, a):
        """First-order dGA at the march lags for design component `a`."""
        if a == 0:
            return self.cj.dGA_L_lag
        i, c = divmod(a - 1, 2)
        return self.cj.dGA_lag_position(i, c)[0]

    def ddGA_lag(self, a, b):
        """Second-order d2GA at the march lags -- Eq. (5).

        Only three shapes occur, and only the first involves a second-order
        kernel derivative at all:
          (L, L)   cumtrapz(scale * d2curA/dL2)
          (L, p_a) cumtrapz(C_lambda * rho_a * dcurA/dL)
          (p_a,p_b) cumtrapz(C_lambda * R''_ab * curA)
        """
        cj = self.cj
        if a == 0 and b == 0:
            return self.ddGA_LL_lag
        CD = cj.CD.copy()
        CD[self.k._tau <= 0.0] = 0.0
        if a == 0 or b == 0:
            rho = self._dR_component(b if a == 0 else a)
            tab = cj._cumtrapz((CD * rho)[:, None, None] * cj.dcurA_u)
        else:
            ia, ca = divmod(a - 1, 2)
            ib, cb = divmod(b - 1, 2)
            ddR = self.ddR[:, 2 * ia + ca, 2 * ib + cb]
            tab = cj._cumtrapz((CD * ddR)[:, None, None] * cj.curA_u)
        return cj._interp_lags(tab, cj.lags)

    def ddgV_lag_tables(self, a, b):
        """(d2 gV_self, d2 gV_inter) on the fine grid -- Eq. (6).

        gV_self carries no position, so only its (L, L) entry survives.
        """
        cj = self.cj
        CD = cj.CD.copy()
        CD[self.k._tau <= 0.0] = 0.0
        if a == 0 and b == 0:
            return self.ddgV_self_LL, self.ddgV_inter_LL
        zeros = np.zeros_like(cj.curV_raw)
        if a == 0 or b == 0:
            rho = self._dR_component(b if a == 0 else a)
            return zeros, cj.dcurV_raw * (CD * rho)[:, None]
        ia, ca = divmod(a - 1, 2)
        ib, cb = divmod(b - 1, 2)
        ddR = self.ddR[:, 2 * ia + ca, 2 * ib + cb]
        return zeros, cj.curV_raw * (CD * ddR)[:, None]

    def dgV_inter_lag(self, a):
        """d gV_inter / d theta_a on the fine grid."""
        cj = self.cj
        if a == 0:
            return cj.dgV_inter_L
        CD = cj.CD.copy()
        CD[self.k._tau <= 0.0] = 0.0
        return cj.curV_raw * (CD * self._dR_component(a))[:, None]

    def dgV_self_lag(self, a):
        cj = self.cj
        return cj.dgV_self_L if a == 0 else np.zeros_like(cj.curV_raw)

    # ------------------------------------------------------------------
    # the march, with an arbitrary explicit source (Eqs. 9 and 10)
    # ------------------------------------------------------------------
    def _march(self, src_G, src_out, src_E):
        """
        March the linearised system

            A_p y_p + (coupling to y_m, m < p) = source_p,

        the SAME block-triangular operator and the SAME LU factors as the
        forward solve and as `_march_sensitivity`.  `src_G(p)` is the table
        part (it passes through Mmat), `src_out(p)` the part already outside
        it, `src_E(p)` the energy row.

        Returns (dDq (M, n), dq (M, n), dphi (M,)).
        """
        cj = self.cj
        n, M = self.n, self.M
        Mmat = cj.Mmat
        dDq = np.zeros((M, n))
        dq_all = np.zeros((M, n))
        dphi = np.zeros(M)
        dq_prev = np.zeros(n)
        for p in range(M):
            Gd = cj.GA_lag[cj.lag_of[p, p]]
            acc = np.asarray(src_G(p), float).copy()
            for m in range(p):
                acc += cj.GA_lag[cj.lag_of[p, m]] @ dDq[m]
            acc -= Gd @ dq_prev
            rhs = np.zeros(n + 1)
            rhs[:n] = Mmat @ acc + src_out(p)
            rhs[n] = src_E(p)
            dx = lu_solve(cj.A_lu[p], rhs)
            dq_all[p] = dx[:n]
            dphi[p] = dx[n]
            dDq[p] = dx[:n] - dq_prev
            dq_prev = dx[:n]
        return dDq, dq_all, dphi

    def _first_order(self, a):
        """(dDq, dq, dphi, dTheta) for design component `a`.

        Recomputed rather than taken from `march_sensitivities` because the
        second-order source needs dq and dphi as well, which that cache drops.
        """
        if not hasattr(self, "_fo_cache"):
            self._fo_cache = {}
        if a in self._fo_cache:
            return self._fo_cache[a]
        cj = self.cj
        dGA = self.dGA_lag(a)
        Dq = cj.dq_state
        dM = cj.dM_L if a == 0 else None
        duv = cj.duv_L if a == 0 else None

        def src_G(p):
            acc = np.zeros(self.n)
            for m in range(p + 1):
                acc += dGA[cj.lag_of[p, m]] @ Dq[m]
            return acc

        def src_out(p):
            if a != 0:
                return np.zeros(self.n)
            return dM @ cj.Theta[p] + duv * cj.phi_state[p]

        def src_E(p):
            return 0.0 if a != 0 else -(1.0 / self.k.L) * float(cj.Hn @ cj.q_state[p])

        dDq, dq, dphi = self._march(src_G, src_out, src_E)
        # dTheta_p = sum_{m<=p} (dGA(p,m) Dq_m + GA(p,m) dDq_m) -- the FULL
        # first-order tangent of Theta, which Eq. (10) needs.
        dTheta = np.zeros((self.M, self.n))
        for p in range(self.M):
            acc = np.zeros(self.n)
            for m in range(p + 1):
                acc += dGA[cj.lag_of[p, m]] @ Dq[m] + \
                    cj.GA_lag[cj.lag_of[p, m]] @ dDq[m]
            dTheta[p] = acc
        out = (dDq, dq, dphi, dTheta, dGA)
        self._fo_cache[a] = out
        return out

    def second_order_march(self, a, b):
        """Delta q'' for the direction pair (a, b) -- Eq. (10) of the note."""
        cj = self.cj
        Dq = cj.dq_state
        dDq_a, dq_a, dphi_a, dTh_a, dGA_a = self._first_order(a)
        dDq_b, dq_b, dphi_b, dTh_b, dGA_b = self._first_order(b)
        ddGA = self.ddGA_lag(a, b)
        L = self.k.L

        def src_G(p):
            acc = np.zeros(self.n)
            for m in range(p + 1):
                l = cj.lag_of[p, m]
                acc += (ddGA[l] @ Dq[m]
                        + dGA_a[l] @ dDq_b[m]
                        + dGA_b[l] @ dDq_a[m])
            return acc

        def src_out(p):
            out = np.zeros(self.n)
            if a == 0:
                out += cj.dM_L @ dTh_b[p] + cj.duv_L * dphi_b[p]
            if b == 0:
                out += cj.dM_L @ dTh_a[p] + cj.duv_L * dphi_a[p]
            if a == 0 and b == 0:
                out += self.ddM_L @ cj.Theta[p] + self.dduv_L * cj.phi_state[p]
            return out

        def src_E(p):
            # Hn is linear in L, so Hn'' = 0 and Hn'_a = Hn/L only for a = L
            val = 0.0
            if a == 0:
                val -= float(cj.Hn @ dq_b[p]) / L
            if b == 0:
                val -= float(cj.Hn @ dq_a[p]) / L
            return val

        return self._march(src_G, src_out, src_E)[0]
