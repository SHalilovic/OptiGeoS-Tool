# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
coupled_gradient.py -- analytic Jacobian of the coupled-1D outlet temperature.

Differentiates the model EXACTLY as implemented in
`coupled_axial_flux/coupled_kernel.py` + `axial_flux_profile/FLS_classes_axial.py`
(no change to the forward model), with respect to the design vector
theta = [L, p_x^1, p_y^1, ..., p_x^Nb, p_y^Nb].

Structure
---------
The discrete forward model is a chain

    (L, p) -> fine-grid tables (curA, curV_raw, R_nb)      [quadrature]
           -> cumulative/impulse kernels (GA, gV_self/inter) [trapz, interp]
           -> marched profile increments Delta q(m)          [(n+1) solves]
           -> impulse kernels g_self (hourly), g_inter (coarse)
           -> FFT convolutions with the load, psi(L)         [unchanged]

Positions enter ONLY through the scalar neighbour aggregate

    R_nb(tau) = (1/Nb) sum_{k>j} S_kj (1/tau) exp(-d_kj^2 / 4 alpha tau)

evaluated at the fine build grid tau_k -- everything downstream is linear in
those values (given Delta q).  L enters the tables (segment edges scale with
L), the BHE operators M, u, v, b, a_in, H of the coupled solve, psi(L), the
load q/(L Nb), Psi_ground and Psi_fluid.

Two modes:
  * forward-mode  : full (Nt, 1 + 2 Nb) Jacobian, one sensitivity march +
                    one set of convolutions per design component;
  * adjoint mode  : one backward march per requested time index, then all
                    1 + 2 Nb components by contraction. This is what the
                    optimiser should use (it only evaluates 2 peak indices).

Both reuse the (n+1)x(n+1) LU factors of the forward march.

planning tool (batch T3, speed-up b): a search over L alone needs the length
column only -- `outlet_rows_adjoint(..., length_only=True)` (no position
contractions) and `march_sensitivity_L` (one sensitivity march instead of
1 + 2 Nb, for the soil constraint's length column).

planning tool (batch P1, overflow-free advection): the decay D(tau) is inside
the tables (Rs_k = R(r_b) D, Rn_k = D R_nb, dRn = D dR_nb/dp, from
`optigeos_v2.advection`), so CD = C_lambda; the products CD * Rn and CD * dRn
are the former values without the 2cosh / 2sinh overflow. The consistency
checks raise (FloatingPointError for a non-finite kernel, RuntimeError
"internal consistency check failed: ...") instead of asserting.
"""
import numpy as np
from scipy.linalg import lu_factor, lu_solve
from scipy.signal import fftconvolve

from optigeos_v2 import advection
from optigeos_v2.step_kernel import (bases_signature, block_means, block_steps,
                                      interp_pairs, step_bases, step_kernel)

from optigeos_v2.depth_integrals import (output_kernel, output_kernel_dL,
                                         wall_kernel, wall_kernel_dL)


# ---------------------------------------------------------------------------
# Pointwise depth kernel and its d/dL. NOT used for the depth integrals any
# more -- those are closed form in `optigeos_v2.depth_integrals` -- but
# `coupled_soil.py` evaluates them at a single sensor depth, which is an
# evaluation rather than a quadrature.
def _Z_segment(z, d, H, alpha, t):
    from scipy.special import erf
    s = 2.0 * np.sqrt(alpha * t)
    return 0.5 * (erf((z - d) / s) - erf((z - d - H) / s)
                  + erf((z + d) / s) - erf((z + d + H) / s))


def _DZ_segment_dL(z, d, H, L, alpha, t):
    """d/dL of Z(z; d, H, t) when z, d and H all scale linearly with L."""
    s = 2.0 * np.sqrt(alpha * t)
    inv = 1.0 / (s * np.sqrt(np.pi))
    y1, y2 = (z - d) / L, (z - d - H) / L
    y3, y4 = (z + d) / L, (z + d + H) / L
    return inv * (y1 * np.exp(-((z - d) / s) ** 2)
                  - y2 * np.exp(-((z - d - H) / s) ** 2)
                  + y3 * np.exp(-((z + d) / s) ** 2)
                  - y4 * np.exp(-((z + d + H) / s) ** 2))


# ---------------------------------------------------------------------------
# Pointwise z/d/H derivatives of the same kernel, needed for the exact-argmax
# depth constraint (theory_argmax_z_multisource.tex,
# theory_sensor_placement.tex) -- see `coupled_soil.py`'s z_mode="argmax".
def _Z_exps(z, d, H, alpha, t):
    """exp(-a^2) for the four erf arguments of `_Z_segment`, plus the shared
    1/(sigma*sqrt(pi)) prefactor -- shared by the z/d/H derivatives below
    (mirrors `multipop_kernel._Z_exps`)."""
    s = 2.0 * np.sqrt(alpha * t)
    a = (z - d) / s
    b = (z - d - H) / s
    c = (z + d) / s
    e = (z + d + H) / s
    pref = 1.0 / (s * np.sqrt(np.pi))
    return pref, np.exp(-a * a), np.exp(-b * b), np.exp(-c * c), np.exp(-e * e)


def _dZ_segment_dz(z, d, H, alpha, t):
    """d/dz of Z(z; d, H, t) at fixed d, H -- the depth-argmax stationarity
    ingredient: this changes sign from + to - at the true argmax z*."""
    pref, ea, eb, ec, ee = _Z_exps(z, d, H, alpha, t)
    return pref * (ea - eb + ec - ee)


def _dZ_segment_dd(z, d, H, alpha, t):
    """d/dd of Z(z; d, H, t) at fixed z, H (== `multipop_kernel.dZ_dd`)."""
    pref, ea, eb, ec, ee = _Z_exps(z, d, H, alpha, t)
    return pref * (-ea + eb + ec - ee)


def _dZ_segment_dH(z, d, H, alpha, t):
    """d/dH of Z(z; d, H, t) at fixed z, d (== `multipop_kernel.dZ_dH`)."""
    pref, ea, eb, ec, ee = _Z_exps(z, d, H, alpha, t)
    return pref * (eb - ee)


def _DZ_segment_dL_fixed_z(z, d, H, L, alpha, t):
    """d/dL of Z(z; d(L), H(L), t) at FIXED z -- d and H scale linearly with L
    (segment edges/lengths are fixed fractions of L), but z does NOT. An
    adaptive argmax z*(theta) must be held fixed w.r.t. L by the envelope
    theorem (theory_sensor_placement.tex: dI/dz = 0 at z=z*, so the dz*/dL
    term vanishes identically -- it must not be reintroduced here). Contrast
    with `_DZ_segment_dL`, which assumes z ALSO scales linearly with L (the
    z = z_frac*L convention) and would silently reintroduce exactly that
    spurious term if reused for an adaptive z*."""
    return (_dZ_segment_dd(z, d, H, alpha, t) * (d / L)
            + _dZ_segment_dH(z, d, H, alpha, t) * (H / L))


class CoupledJacobian:
    """
    Analytic Jacobian machinery for a built `BHEFieldSolverCoupled`.

    Parameters
    ----------
    solver : BHEFieldSolverCoupled (output_celsius=False for raw Kelvin)
    """

    def __init__(self, solver):
        self.s = solver
        self.k = solver.axial_kernel
        if self.k.uniform_profile:
            raise ValueError("uniform_profile kernel: use the standard "
                             "BHEFieldSolver gradients instead.")
        if not self.k._built:
            self.k._build()
        if not self.k._bhe_built:
            self.k._build_bhe_operators()
        self.k.step_response()

        self._rebuild_tables()
        self._march_prep()
        self._operator_derivs_L()
        self._dRn_table()

    # ------------------------------------------------------------------
    # fine-grid tables and their derivatives
    # ------------------------------------------------------------------
    def _rebuild_tables(self):
        k, s_ = self.k, self.k.solver
        L = k.L
        alpha, pref = s_.alpha, 1.0 / (4.0 * np.pi * s_.ks)
        tau = k._tau
        K = tau.size

        t_safe = np.maximum(tau, 1e-6)
        # planning tool (batch P1, overflow-free advection): the decay D(tau)
        # is inside the tables -- Rs_k = R(r_b) D, Rn_k = D R_nb
        # (`AxialFieldKernel._C_split_decayed`) and dRn = D dR_nb/dp
        # (`_dRn_table`) -- so CD is C_lambda alone. Before, CD = C_lambda D
        # multiplied tables whose 2cosh / 2sinh factors overflow (PE-09).
        Rs_k, Rn_k = k._C_split_decayed(t_safe)
        self.CD = np.full(K, pref)              # C_lambda on nodes (D in the tables)
        self.Rs_k, self.Rn_k = Rs_k, Rn_k
        scale_self = pref * Rs_k
        scale_inter = pref * Rn_k
        scale = scale_self + scale_inter
        scale[tau <= 0.0] = 0.0
        scale_self[tau <= 0.0] = 0.0
        scale_inter[tau <= 0.0] = 0.0
        self.scale, self.scale_self, self.scale_inter = \
            scale, scale_self, scale_inter

        sol = k.sol
        DW = sol.f3(L) - sol.f2(L)
        DWp = sol.Df3(L) - sol.Df2(L)
        Am, Mm = s_._AM_vals(L)
        dAm = [-a * DWp / DW for a in Am]        # d/dL of C_m / DW(L)

        V_an_all = np.asarray(s_._V_kernel(L, t_safe), float)
        DV_an_all = np.asarray(s_._DV_kernel(L, t_safe), float)

        # The depth integrals and their d/dL in closed form -- Propositions 1-4
        # of ../closed_form_depth_integrals.tex -- over the whole tau grid at
        # once. The forward kernels call the SAME module, which is what keeps
        # this Jacobian differentiating the discretisation its forward model
        # actually uses; the GA check below pins that.
        curA_u = wall_kernel(k.edges, alpha, tau)            # (K, n, n)
        dcurA_u = wall_kernel_dL(k.edges, L, alpha, tau, A=curA_u)
        cVq = output_kernel(k.edges, L, Am, Mm, alpha, tau)   # (K, n)
        dcVq = output_kernel_dL(k.edges, L, Am, Mm, dAm, alpha, tau)

        # Rescale onto optigeos' closed-form V, carried through the derivative.
        # sum_s V_s = V is now an identity, so phi = 1 and dphi = 0 to
        # round-off; kept so the reduction stays exact by construction.
        tot, dtot = cVq.sum(axis=1), dcVq.sum(axis=1)
        nz = tot != 0.0
        phi = np.ones(K)
        np.divide(V_an_all, tot, out=phi, where=nz)
        dphi = np.zeros(K)
        np.divide(DV_an_all - phi * dtot, tot, out=dphi, where=nz)
        curV_raw = cVq * phi[:, None]
        dcurV_raw = dcVq * phi[:, None] + cVq * dphi[:, None]

        self.curA_u, self.dcurA_u = curA_u, dcurA_u
        self.curV_raw, self.dcurV_raw = curV_raw, dcurV_raw

        # consistency of the re-derived tables against the kernel's own.
        # planning tool (batch P1): explicit raises instead of asserts (those
        # vanish under python -O and gave no message); a non-finite kernel is
        # reported as such first -- NaN != NaN made it look like a mismatch.
        if not (np.isfinite(k._GA).all() and np.isfinite(k._gV_self).all()
                and np.isfinite(k._gV_inter).all()):
            raise FloatingPointError(self._nonfinite_text())
        GA_check = self._cumtrapz(scale[:, None, None] * curA_u)
        if not np.allclose(GA_check, k._GA, rtol=1e-12, atol=1e-14):
            raise RuntimeError("internal consistency check failed: re-derived GA "
                               "table does not match the kernel's")
        gvs_check = curV_raw * scale_self[:, None]
        if not np.allclose(gvs_check, k._gV_self, rtol=1e-12, atol=1e-16):
            raise RuntimeError("internal consistency check failed: re-derived "
                               "gV_self table does not match the kernel's")

        # d/dL tables (scale factors are L-independent)
        self.dGA_L = self._cumtrapz(scale[:, None, None] * dcurA_u)
        self.dgV_self_L = dcurV_raw * scale_self[:, None]
        self.dgV_inter_L = dcurV_raw * scale_inter[:, None]

    def _nonfinite_text(self):
        """The developer text of a non-finite field kernel (planning tool,
        batch P1): speed, diffusivity and the largest pair distance."""
        k, s_ = self.k, self.k.solver
        v = float(np.linalg.norm(np.asarray(s_.advection_vector, float)))
        pos = np.asarray(k.pos, float)
        dmax = (float(np.max(np.linalg.norm(pos[:, None, :] - pos[None, :, :], axis=2)))
                if len(pos) > 1 else 0.0)
        return (f"non-finite field kernel (v = {v:.3g} m/s, alpha = {s_.alpha:.3g} m2/s, "
                f"largest pair distance {dmax:.1f} m)")

    def _cumtrapz(self, y):
        tau = self.k._tau
        dt = np.diff(tau)
        out = np.zeros_like(y)
        acc = np.zeros(y.shape[1:])
        for i in range(1, tau.size):
            acc = acc + 0.5 * (y[i] + y[i - 1]) * dt[i - 1]
            out[i] = acc
        return out

    def _interp_lags(self, table, lags):
        """np.interp of a (K, ...) node table onto lag values (linear in tau,
        mirroring AxialFieldKernel._interp)."""
        flat = table.reshape(table.shape[0], -1)
        out = np.empty((len(lags), flat.shape[1]))
        for j in range(flat.shape[1]):
            out[:, j] = np.interp(lags, self.k._tau, flat[:, j])
        return out.reshape((len(lags),) + table.shape[1:])

    # ------------------------------------------------------------------
    # neighbour aggregate derivative on the fine grid
    # ------------------------------------------------------------------
    def _dRn_table(self):
        """dRn[:, i, c] = D(tau) dR_nb/dp_{i,c} on the fine grid, (K, Nb, 2).

        d/dp_i [ D S_ij R_ij ] summed over j != i (each unordered pair
        containing i appears exactly once in R_nb). planning tool (batch P1):
        with the decay inside, in the overflow-free form of
        `advection.pair_gradient`,
            -E+ (d - v tau) / (2 alpha tau) - E- (d + v tau) / (2 alpha tau),
            E+- = exp(-|d -+ v tau|^2 / 4 alpha tau) / tau,  d = p_i - p_j,
        which is D times the former sh_ij v / (2 alpha) R - ch_ij R d / (2 alpha
        tau) (2sinh / 2cosh overflowed); CD = C_lambda therefore (see
        `_rebuild_tables`), and every CD * dRn below is the former value."""
        k, s_ = self.k, self.k.solver
        tau = np.maximum(k._tau, 1e-6)
        dRn = advection.pair_gradient(k.pos, np.asarray(s_.advection_vector, float),
                                      s_.alpha, tau)
        dRn[self.k._tau <= 0.0] = 0.0
        self.dRn = dRn                                    # (K, Nb, 2)

    # ------------------------------------------------------------------
    # the march: states, factors, lags
    # ------------------------------------------------------------------
    def _march_prep(self):
        k = self.k
        n, M = k.n_seg, k.times.size
        te = np.concatenate(([0.0], k.times))             # te[m] = t_{m-1}
        self.te = te
        lag_of = np.full((M, M), -1, dtype=int)
        lags = []
        for p in range(M):
            for m in range(p + 1):
                lag_of[p, m] = len(lags)
                lags.append(k.times[p] - te[m])
        self.lag_of, self.lags = lag_of, np.asarray(lags)
        self.GA_lag = self._interp_lags(k._GA, self.lags)
        self.dGA_L_lag = self._interp_lags(self.dGA_L, self.lags)

        RD1, Mmat = k.RD1, k._M
        uv = k._u + k._a_in * k._v
        Hn = k.H * k.nb
        self.uv, self.Hn, self.Mmat = uv, Hn, Mmat

        dq = k._dq
        q = np.cumsum(dq, axis=0)
        self.dq_state, self.q_state = dq, q
        self.phi_state = k.T_in_hist.copy()

        self.A_lu = []
        self.Theta = np.empty((M, n))
        self.T_hist = np.empty((M, n))
        for p in range(M):
            Th = np.zeros(n)
            for m in range(p):
                Th += self.GA_lag[lag_of[p, m]] @ dq[m]
            Gd = self.GA_lag[lag_of[p, p]]
            A = np.zeros((n + 1, n + 1))
            A[:n, :n] = RD1 * np.eye(n) - Mmat @ Gd
            A[:n, n] = -uv
            A[n, :n] = Hn
            self.A_lu.append(lu_factor(A))
            self.T_hist[p] = Th
            self.Theta[p] = Th + Gd @ dq[p]
            # residual check of the recomputed state (planning tool, batch P1:
            # an explicit raise, not an assert)
            r_top = RD1 * q[p] - Mmat @ self.Theta[p] - uv * self.phi_state[p]
            if not np.max(np.abs(r_top)) < 1e-8 * max(1.0, RD1 * np.max(np.abs(q[p]))):
                raise RuntimeError("internal consistency check failed: march "
                                   f"residual too large at level {p}")

    # ------------------------------------------------------------------
    # d/dL of the BHE operators of the coupled solve
    # ------------------------------------------------------------------
    def _operator_derivs_L(self):
        k = self.k
        sol, L, n = k.sol, k.L, k.n_seg
        z_mid = k._z_mid

        def seg_int_and_dL(fun, Dfun, z_obs, sp):
            lo, hi = k.edges[sp], min(k.edges[sp + 1], z_obs)
            if hi <= lo:
                return 0.0, 0.0
            x = np.linspace(lo, hi, k._n_quad_f)
            val = float(np.trapezoid(fun(z_obs - x), x))
            dval = (val + float(np.trapezoid((z_obs - x) * Dfun(z_obs - x),
                                             x))) / L
            return val, dval

        A4 = np.zeros((n, n)); dA4 = np.zeros((n, n))
        A5 = np.zeros((n, n)); dA5 = np.zeros((n, n))
        for s in range(n):
            for sp in range(n):
                A4[s, sp], dA4[s, sp] = seg_int_and_dL(sol.f4, sol.Df4,
                                                       z_mid[s], sp)
                A5[s, sp], dA5[s, sp] = seg_int_and_dL(sol.f5, sol.Df5,
                                                       z_mid[s], sp)
        A4L = np.zeros(n); dA4L = np.zeros(n)
        A5L = np.zeros(n); dA5L = np.zeros(n)
        for sp in range(n):
            A4L[sp], dA4L[sp] = seg_int_and_dL(sol.f4, sol.Df4, L, sp)
            A5L[sp], dA5L[sp] = seg_int_and_dL(sol.f5, sol.Df5, L, sp)

        DW = sol.f3(L) - sol.f2(L)
        DWp = sol.Df3(L) - sol.Df2(L)
        f1L, f2L = sol.f1(L), sol.f2(L)
        Df1L, Df2L = sol.Df1(L), sol.Df2(L)

        da_in = ((Df1L + Df2L) * DW - (f1L + f2L) * DWp) / DW ** 2
        db = ((dA4L + dA5L) * DW - (A4L + A5L) * DWp) / DW ** 2
        du = (sol.Df1(z_mid) - sol.Df2(z_mid)) * (z_mid / L)
        dv = (sol.Df2(z_mid) + sol.Df3(z_mid)) * (z_mid / L)
        dM = np.outer(dv, k._b) + np.outer(k._v, db) + (dA4 - dA5)

        # consistency with the kernel's own operators (planning tool, batch
        # P1: an explicit raise, not an assert)
        if not np.allclose(A4, np.array(
                [[self._seg_check(sol.f4, z_mid[s], sp) for sp in range(n)]
                 for s in range(n)]), rtol=1e-12):
            raise RuntimeError("internal consistency check failed: re-derived "
                               "A4 operator does not match the kernel's")
        self.dM_L, self.duv_L = dM, du + da_in * k._v + k._a_in * dv
        self.da_in_L, self.db_L = da_in, db

    def _seg_check(self, fun, z_obs, sp):
        k = self.k
        lo, hi = k.edges[sp], min(k.edges[sp + 1], z_obs)
        if hi <= lo:
            return 0.0
        x = np.linspace(lo, hi, k._n_quad_f)
        return float(np.trapezoid(fun(z_obs - x), x))

    # ------------------------------------------------------------------
    # march sensitivities (forward mode) for one design direction
    # ------------------------------------------------------------------
    def _march_sensitivity(self, dGA_lag, dM=None, duv=None, dHn_flag=False):
        """
        Forward-sensitivity march for one design direction eta.

        Differentiating the level-p residual
            F_p^q = RD1 q_p - M Theta_p - uv phi_p = 0,
            F_p^E = Hn . q_p - 1 = 0,
            Theta_p = sum_{m<=p} GA(t_p - t_{m-1}) Dq_m,
        and moving the unknowns (dq_p, dphi_p) to the left gives the SAME
        matrix A_p as the forward solve (LU reused) and the RHS

            rhs_q = M [ sum_{m<p} (dGA Dq_m + GA dDq_m)
                        + dGd Dq_p - Gd dq_{p-1} ]
                    + dM Theta_p + duv phi_p
            rhs_E = - dHn . q_p        (= -1/L for eta = L, else 0)

        Returns increments dDq (M, n) and dphi (M,).
        """
        k = self.k
        n, M = k.n_seg, k.times.size
        Mmat, Hn = self.Mmat, self.Hn
        lag_of = self.lag_of
        Dq, q, phi = self.dq_state, self.q_state, self.phi_state

        dDq = np.zeros((M, n))
        dq_prev = np.zeros(n)
        dphi = np.zeros(M)
        for p in range(M):
            Gd = self.GA_lag[lag_of[p, p]]
            acc = np.zeros(n)
            for m in range(p):
                if dGA_lag is not None:
                    acc += dGA_lag[lag_of[p, m]] @ Dq[m]
                acc += self.GA_lag[lag_of[p, m]] @ dDq[m]
            if dGA_lag is not None:
                acc += dGA_lag[lag_of[p, p]] @ Dq[p]
            acc -= Gd @ dq_prev
            rhs = np.zeros(n + 1)
            rhs[:n] = Mmat @ acc
            if dM is not None:
                rhs[:n] += dM @ self.Theta[p]
            if duv is not None:
                rhs[:n] += duv * phi[p]
            if dHn_flag:
                rhs[n] = -(1.0 / k.L) * float(Hn @ q[p])   # = -1/L
            dx = lu_solve(self.A_lu[p], rhs)
            dqp = dx[:n]
            dphi[p] = dx[n]
            dDq[p] = dqp - dq_prev
            dq_prev = dqp
        return dDq, dphi

    # ------------------------------------------------------------------
    # cached sensitivity marches for ALL design components (shared by the
    # fluid forward mode and by the soil-constraint Jacobian)
    # ------------------------------------------------------------------
    def dGA_lag_position(self, i, c):
        """Interpolated dGA/dp_{i,c} at the march lags (built on demand)."""
        key = (i, c)
        if not hasattr(self, "_dGA_pos_cache"):
            self._dGA_pos_cache = {}
        if key not in self._dGA_pos_cache:
            CD = self.CD.copy()
            CD[self.k._tau <= 0.0] = 0.0
            dsc = CD * self.dRn[:, i, c]
            dGA_i = self._cumtrapz(dsc[:, None, None] * self.curA_u)
            self._dGA_pos_cache[key] = (
                self._interp_lags(dGA_i, self.lags), dsc)
        return self._dGA_pos_cache[key]

    def march_sensitivities(self):
        """dDelta q for every design component, cached.

        Returns dict with keys 'L' and (i, c) for i < Nb, c in {0, 1};
        values are (M, n) arrays of increment sensitivities.  planning tool
        (batch T3): the length's march of `march_sensitivity_L`, when that ran
        first, is reused (the same call)."""
        if hasattr(self, "_march_sens"):
            return self._march_sens
        out = {"L": self.march_sensitivity_L()}
        for i in range(self.k.nb):
            for c in range(2):
                dGA_lag, _ = self.dGA_lag_position(i, c)
                out[(i, c)], _ = self._march_sensitivity(dGA_lag)
        self._march_sens = out
        return out

    def march_sensitivity_L(self):
        """planning tool (batch T3, speed-up b): dDelta q of the length alone
        (M, n) -- the 'L' entry of `march_sensitivities`, without the 2 Nb
        position marches.  Cached (``_march_sens_L``); bit for bit the march
        `march_sensitivities` makes for 'L' (it reuses this one)."""
        if hasattr(self, "_march_sens"):
            return self._march_sens["L"]
        if not hasattr(self, "_march_sens_L"):
            self._march_sens_L, _ = self._march_sensitivity(
                self.dGA_L_lag, dM=self.dM_L, duv=self.duv_L, dHn_flag=True)
        return self._march_sens_L

    # ------------------------------------------------------------------
    # output stage helpers (mirror impulse_response / _Psi_field exactly)
    # ------------------------------------------------------------------
    def _assemble_g(self, weights, table, times_eval):
        """sum_m sum_s weights[m, s] * interp(log lag; log_tau, table[1:, s])
        (times the L*Nb factor applied by the caller)."""
        k = self.k
        te = self.te
        th = np.asarray(times_eval, float)
        out = np.zeros_like(th)
        for m in range(k.times.size):
            lag = th - te[m]
            sel = lag > 0.0
            if not np.any(sel):
                continue
            loglag = np.log(lag[sel])
            for s in range(k.n_seg):
                w = weights[m, s]
                if w == 0.0:
                    continue
                out[sel] += w * np.interp(loglag, k._log_tau, table[1:, s])
        return out

    def _conv_pieces(self, L, time_hourly, hrs_block):
        s = self.s
        # planning tool: hrs_block is hours; the block in steps of time_hourly
        hrs_block = block_steps(hrs_block, time_hourly)
        Nt = len(time_hourly)
        dt = time_hourly[1] - time_hourly[0]
        qp = s.q_base / (L * s.Nb)
        n_blocks = int(np.ceil(Nt / hrs_block))
        tc = np.arange(1, n_blocks + 1) * hrs_block * dt
        loads_pad = np.pad(qp, (0, n_blocks * hrs_block - Nt), "edge")
        loads_c = np.mean(loads_pad.reshape(-1, hrs_block), axis=1)
        return qp, dt, Nt, n_blocks, tc, loads_c

    # ------------------------------------------------------------------
    def value_and_jacobian_forward(self, time_hourly, hrs_block=730):
        """Full forward-mode Jacobian: returns (T (Nt,), J (Nt, 1+2Nb))."""
        s, k = self.s, self.k
        L, nb = k.L, k.nb
        th = np.asarray(time_hourly, float)
        qp, _, Nt, n_blocks, tc, loads_c = self._conv_pieces(L, th, hrs_block)
        LNb = L * nb
        dq = self.dq_state

        # ---- value path (mirrors the solver exactly) -------------------
        # CHANGED (Section 8): the kernels are INTEGRATED over each hourly /
        # monthly step (Eq. 26) instead of sampled at the lag and scaled by the
        # step (Eq. 24). d/dL commutes with that integral, so the L-derivative
        # kernel is integrated the same way -- and, sharing one quadrature
        # grid with the value, in the same call via a leading axis.
        dDq_L, _ = self._march_sensitivity(self.dGA_L_lag, dM=self.dM_L,
                                           duv=self.duv_L, dHn_flag=True)

        def g_self_pair(tau):
            g0 = self._assemble_g(dq, k._gV_self, tau) * LNb
            dg = (self._assemble_g(dDq_L, k._gV_self, tau)
                  + self._assemble_g(dq, self.dgV_self_L, tau)) * LNb + g0 / L
            return np.stack([g0, dg])

        def g_inter_pair(tau):
            g0 = self._assemble_g(dq, k._gV_inter, tau) * LNb
            dg = (self._assemble_g(dDq_L, k._gV_inter, tau)
                  + self._assemble_g(dq, self.dgV_inter_L, tau)) * LNb + g0 / L
            return np.stack([g0, dg])

        K_self, dK_self_L = step_kernel(g_self_pair, th)
        K_inter, dK_inter_L = step_kernel(g_inter_pair, tc)

        C_self = fftconvolve(qp, K_self, mode="full")[:Nt]
        conv_c = fftconvolve(loads_c, K_inter, mode="full")[:n_blocks]
        C_inter = np.interp(th, tc, conv_c)
        psi, Dpsi = s._psi_func(L), s._Dpsi_func(L)
        Psi_field = psi * (C_self + C_inter)
        T = s._Psi_ground(L) - Psi_field - s._Psi_fluid(L)

        J = np.zeros((Nt, 1 + 2 * nb))

        # ---- L column --------------------------------------------------
        dC_self_L = fftconvolve(-qp / L, K_self, mode="full")[:Nt] \
            + fftconvolve(qp, dK_self_L, mode="full")[:Nt]
        dconv_c_L = fftconvolve(-loads_c / L, K_inter,
                                mode="full")[:n_blocks] \
            + fftconvolve(loads_c, dK_inter_L, mode="full")[:n_blocks]
        dC_inter_L = np.interp(th, tc, dconv_c_L)
        dPsi_field_L = Dpsi * (C_self + C_inter) + psi * (dC_self_L
                                                          + dC_inter_L)
        J[:, 0] = s._DPsi_ground(L) - dPsi_field_L - s._DPsi_fluid(L)

        # ---- position columns ------------------------------------------
        CD = self.CD.copy()
        CD[k._tau <= 0.0] = 0.0
        for i in range(nb):
            for c in range(2):
                col = 1 + 2 * i + c
                dRn_i = self.dRn[:, i, c]
                dsc = CD * dRn_i
                dGA_i = self._cumtrapz(dsc[:, None, None] * self.curA_u)
                dGA_i_lag = self._interp_lags(dGA_i, self.lags)
                dgVint_i = self.curV_raw * dsc[:, None]
                dDq_i, _ = self._march_sensitivity(dGA_i_lag)
                dK_self_i = step_kernel(
                    lambda tau, w=dDq_i: self._assemble_g(
                        w, k._gV_self, tau) * LNb, th)
                dK_inter_i = step_kernel(
                    lambda tau, w=dDq_i, tb=dgVint_i: (
                        self._assemble_g(w, k._gV_inter, tau)
                        + self._assemble_g(dq, tb, tau)) * LNb,
                    tc)
                dC_self_i = fftconvolve(qp, dK_self_i, mode="full")[:Nt]
                dconv_i = fftconvolve(loads_c, dK_inter_i,
                                      mode="full")[:n_blocks]
                dC_inter_i = np.interp(th, tc, dconv_i)
                J[:, col] = -psi * (dC_self_i + dC_inter_i)

        return T, J

    # ------------------------------------------------------------------
    # adjoint mode: gradient row(s) at chosen time indices
    # ------------------------------------------------------------------
    def gradient_adjoint(self, t_idx, time_hourly, hrs_block=730):
        """Jacobian row dT[t_idx]/dtheta via the discrete adjoint of the
        march. Returns (row (1+2Nb,), lambdas) -- one backward march total."""
        s, k = self.s, self.k
        L, nb, n, M = k.L, k.nb, k.n_seg, k.times.size
        th = np.asarray(time_hourly, float)
        qp, dt, Nt, n_blocks, tc, loads_c = self._conv_pieces(L, th, hrs_block)
        LNb = L * nb
        dq = self.dq_state
        psi, Dpsi = s._psi_func(L), s._Dpsi_func(L)
        te = self.te
        i_star = int(t_idx)
        t_star = th[i_star]

        # ---- rho: dC/dDelta q_s(m), exact discrete correlations ---------
        # self part (hourly): C_self[i*] = dt * sum_h qp[i*-h] g_self[h]
        # CHANGED (Section 8): rho is the derivative of the FORWARD stage, so
        # it must be discretised the way the forward stage is. It used to
        # sample the kernel at the lag and scale by the step -- Eq. (24) --
        # while `value_and_jacobian_forward` and the solver had moved to the
        # exactly integrated kernel of Eq. (26). That made the ADJOINT return
        # the pre-adoption Jacobian whatever the forward model was doing:
        # dT/dL came out 3.0 % low (the size of the Eq. 24 -> (26) move
        # itself), while forward mode matched central differences exactly.
        # Both channels now go through `step_kernel`, so the two modes agree.
        #
        #   rho[m, s] = d C / d Delta q[m, s]
        #             = sum_h  (load at the matching lag) * K^{(m,s)}[h],
        #   K^{(m,s)}  = step_kernel(tau -> L Nb gV(tau - t_{m-1}, s)),
        #
        # i.e. one kernel per (m, s), built for every m at once through
        # step_kernel's leading axes.
        rho = np.zeros((M, n))
        qrev = qp[i_star::-1]                      # qp[i*-h], h = 0..i*
        th_head = th[:i_star + 1]                  # the nodes that contribute

        def _lagged(table, tau):
            """(M, n, len(tau)) table evaluated at the lags tau - t_{m-1},
            zero where the lag is not positive -- the `sel` guard, batched."""
            tau = np.atleast_1d(np.asarray(tau, float))
            out = np.zeros((M, n, tau.size))
            for m in range(M):
                lag = tau - te[m]
                sel = lag > 0.0
                if not np.any(sel):
                    continue
                logu = np.log(lag[sel])
                for seg in range(n):
                    out[m, seg, sel] = np.interp(logu, k._log_tau,
                                                 table[1:, seg])
            return out * LNb

        if th_head.size:
            K_self_m = step_kernel(lambda tau: _lagged(k._gV_self, tau),
                                   th_head)                    # (M, n, i*+1)
            rho += K_self_m @ qrev

        # inter part (coarse, then linear interp back to the hourly instant)
        jb = np.searchsorted(tc, t_star)
        if jb == 0:
            wpair = [(0, 1.0)]
        elif jb >= n_blocks:
            wpair = [(n_blocks - 1, 1.0)]
        else:
            w1 = (t_star - tc[jb - 1]) / (tc[jb] - tc[jb - 1])
            wpair = [(jb - 1, 1.0 - w1), (jb, w1)]
        # gamma[c] = d conv_c(t*) / d K_inter[c]; the hb*dt that used to sit
        # here was the old sampled step, and now lives inside K_inter.
        gamma = np.zeros(n_blocks)
        for b, wb in wpair:
            gamma[:b + 1] += wb * loads_c[b::-1]
        K_inter_m = step_kernel(lambda tau: _lagged(k._gV_inter, tau),
                                tc)                             # (M, n, n_blocks)
        rho += K_inter_m @ gamma

        # dJ/dq_p = -psi * (rho_p - rho_{p+1})
        eJ = np.zeros((M, n))
        eJ[:M - 1] = -psi * (rho[:M - 1] - rho[1:])
        eJ[M - 1] = -psi * rho[M - 1]

        # ---- backward march ---------------------------------------------
        lam_q = np.zeros((M, n))
        lam_E = np.zeros(M)
        a_vec = np.zeros((M, n))                  # M^T lam_q
        MmatT = self.Mmat.T
        for p in range(M - 1, -1, -1):
            rhs = np.zeros(n + 1)
            rhs[:n] = eJ[p]
            for r in range(p + 1, M):
                B = (self.GA_lag[self.lag_of[r, p]]
                     - self.GA_lag[self.lag_of[r, p + 1]])
                rhs[:n] += B.T @ a_vec[r]
            lam = lu_solve(self.A_lu[p], rhs, trans=1)
            lam_q[p] = lam[:n]
            lam_E[p] = lam[n]
            a_vec[p] = MmatT @ lam_q[p]

        row = np.zeros(1 + 2 * nb)

        # ---- explicit L part + adjoint L contraction --------------------
        # Kernels integrated over each step, as in the forward mode above.
        def g_self_pair(tau):
            g0 = self._assemble_g(dq, k._gV_self, tau) * LNb
            return np.stack([g0, self._assemble_g(dq, self.dgV_self_L, tau)
                             * LNb + g0 / L])

        def g_inter_pair(tau):
            g0 = self._assemble_g(dq, k._gV_inter, tau) * LNb
            return np.stack([g0, self._assemble_g(dq, self.dgV_inter_L, tau)
                             * LNb + g0 / L])

        K_self, dK_self_L0 = step_kernel(g_self_pair, th)
        K_inter, dK_inter_L0 = step_kernel(g_inter_pair, tc)

        C_self = fftconvolve(qp, K_self, mode="full")[:Nt]
        conv_c = fftconvolve(loads_c, K_inter, mode="full")[:n_blocks]
        C_inter = np.interp(th, tc, conv_c)

        dC_self_L0 = fftconvolve(-qp / L, K_self, mode="full")[:Nt] \
            + fftconvolve(qp, dK_self_L0, mode="full")[:Nt]
        dconv_L0 = fftconvolve(-loads_c / L, K_inter,
                               mode="full")[:n_blocks] \
            + fftconvolve(loads_c, dK_inter_L0, mode="full")[:n_blocks]
        dC_inter_L0 = np.interp(th, tc, dconv_L0)
        DPg = np.broadcast_to(np.asarray(s._DPsi_ground(L), float), (Nt,))
        DPf = np.broadcast_to(np.asarray(s._DPsi_fluid(L), float), (Nt,))
        dJdL = (DPg[i_star]
                - (Dpsi * (C_self[i_star] + C_inter[i_star])
                   + psi * (dC_self_L0[i_star] + dC_inter_L0[i_star]))
                - DPf[i_star])
        # adjoint contraction: - sum_p lam^T dF_p/dL
        for p in range(M):
            dF_top = -self.dM_L @ self.Theta[p] - self.duv_L * self.phi_state[p]
            acc = np.zeros(n)
            for m in range(p + 1):
                acc += self.dGA_L_lag[self.lag_of[p, m]] @ dq[m]
            dF_top -= self.Mmat @ acc
            dJdL -= float(lam_q[p] @ dF_top) + lam_E[p] * (1.0 / L)
        row[0] = dJdL

        # ---- position block ---------------------------------------------
        CD = self.CD.copy()
        CD[k._tau <= 0.0] = 0.0
        for i in range(nb):
            for c in range(2):
                col = 1 + 2 * i + c
                dRn_i = self.dRn[:, i, c]
                dsc = CD * dRn_i
                dGA_i = self._cumtrapz(dsc[:, None, None] * self.curA_u)
                dGA_i_lag = self._interp_lags(dGA_i, self.lags)
                dgVint_i = self.curV_raw * dsc[:, None]
                # explicit output part (Delta q frozen)
                dK_inter_i0 = step_kernel(
                    lambda tau, tb=dgVint_i: self._assemble_g(
                        dq, tb, tau) * LNb, tc)
                dconv_i0 = fftconvolve(loads_c, dK_inter_i0,
                                       mode="full")[:n_blocks]
                dJdp = -psi * np.interp(th, tc, dconv_i0)[i_star]
                # adjoint contraction
                for p in range(M):
                    acc = np.zeros(n)
                    for m in range(p + 1):
                        acc += dGA_i_lag[self.lag_of[p, m]] @ dq[m]
                    dJdp -= float(lam_q[p] @ (-self.Mmat @ acc))
                row[col] = dJdp

        return row

    # ------------------------------------------------------------------
    # planning tool (2026-11-15, speed-up D): values and adjoint rows at a
    # few hours, through bases built once per hour and run
    # ------------------------------------------------------------------
    def row_bases(self, rows, time_hourly, hrs_block=730):
        r"""
        ``{i: (Psi_head, Psi_full, Psi_inter)}``, each (M, K-1) on the lag
        grid of the kernel (`te`, `k._log_tau`), for the hours ``rows``:

            Psi_head : the hourly self term on the quadrature grid of
                       th[:i+1] -- the grid of the rho of `gradient_adjoint`;
            Psi_full : the hourly self term on the grid of the whole axis --
                       the grid of the forward value and of the explicit L
                       part (`step_kernel(., th)`);
            Psi_inter: the monthly-lumped inter term (block grid tc, read at
                       th[i] as `np.interp` reads it).

        With the load q_base (not q_base / (L Nb)) they do not depend on the
        design: the convolution of the per-metre load with the kernel scaled
        by L Nb is the convolution of q_base with the unscaled one.  So
        ``fftconvolve(q_base, step_kernel(g_W, th[:i+1]))[i] == sum(Psi_head *
        W)`` for every lag table W and g_W the lag sum of `_assemble_g`, and
        likewise for the others (`step_kernel.step_bases`): the quadrature
        grids of `gradient_adjoint` and of the forward value, so the rows agree
        with them to round-off.
        """
        s, k = self.s, self.k
        th = np.asarray(time_hourly, float)
        Nt = th.size
        hb = block_steps(hrs_block, th)        # as _conv_pieces
        n_blocks = int(np.ceil(Nt / hb))
        tc = np.arange(1, n_blocks + 1) * hb * (th[1] - th[0])
        qb = np.asarray(s.q_base, float)
        lcb = block_means(qb, hb, n_blocks)
        t_start, log_lags = self.te[:k.times.size], k._log_tau
        rows = sorted({int(i) for i in rows})
        head, full_cols, inter_cols = {}, [], []
        for i in rows:
            if not 0 <= i < Nt:
                raise IndexError(f"row {i} outside the time axis of {Nt} steps")
            a = qb[i::-1]
            head[i] = step_bases(th[:i + 1], [(i, a)], t_start, log_lags)[0]
            full_cols.append((i, a))
            pairs = interp_pairs(th[i], tc)
            b_max = max(b for b, _w in pairs)
            ac = np.zeros(b_max + 1)
            for b, wt in pairs:
                ac[:b + 1] += wt * lcb[b::-1]
            inter_cols.append((b_max, ac))
        pf = step_bases(th, full_cols, t_start, log_lags)
        pi = step_bases(tc, inter_cols, t_start, log_lags)
        return {i: (head[i], pf[c], pi[c]) for c, i in enumerate(rows)}

    def outlet_rows_adjoint(self, t_idx, time_hourly, hrs_block=730,
                            bases=None, length_only=False):
        """
        planning tool (2026-11-15, speed-up D): the outlet temperature and its
        adjoint Jacobian row at the hours ``t_idx`` --
        ``(T (nr,), rows (nr, 1+2Nb))``, equal to
        ``solver.calculate_avg_outlet_fluid(L, pos, th)[t_idx]`` and
        ``gradient_adjoint(i)`` for each i to round-off.

        planning tool (batch T3, speed-up b): with ``length_only`` the rows
        are the length column alone, ``(nr, 1)``: no position contractions of
        the forward march (``dGA_lag_position``, ``v_pos``) and no position
        block.  Column 0 is the same code either way, so it equals
        ``rows[:, 0]`` of the full call bit for bit (the dR/dL of
        `LengthOnlyOptimizer`).

        Instead of an hourly step kernel of M x n columns on th[:i+1] (rho),
        the full hourly kernels and FFTs of the explicit L part and a monthly
        kernel, FFT and whole-axis interpolation per position column, every
        convolution at hour i is a contraction with the bases of `row_bases`
        (``bases``: a dict the caller keeps for a run, filled here for new
        hours; it carries a signature of the time axis, block length, lag
        grids and load and is cleared when they change; None: one for this
        call).  The row-independent sums (the L and position contractions of
        the forward march, with ``dGA_lag_position``, which the soil
        constraint's sensitivities share) are formed once for all rows.  The
        backward march per row is the one of `gradient_adjoint`.
        """
        s, k = self.s, self.k
        L, nb, n, M = k.L, k.nb, k.n_seg, k.times.size
        th = np.asarray(time_hourly, float)
        Nt = th.size
        idx = [int(i) + Nt if int(i) < 0 else int(i)
               for i in np.atleast_1d(t_idx)]
        if bases is None:
            bases = {}
        sig = bases_signature(block_steps(hrs_block, th), th, self.te[:M],
                              k._log_tau, np.asarray(s.q_base, float))
        if bases.get("signature") != sig:
            bases.clear()
            bases["signature"] = sig
        need = sorted(set(idx) - bases.keys())
        if need:
            bases.update(self.row_bases(need, th, hrs_block))

        dq = self.dq_state
        psi, Dpsi = s._psi_func(L), s._Dpsi_func(L)
        # q_base / (L Nb) against kernels scaled by L Nb (exactly 1 when the
        # solver and the kernel count the same boreholes)
        fac = (L * nb) / (L * s.Nb)
        g1 = slice(1, None)
        W_self = dq @ k._gV_self[g1].T                    # (M, K-1)
        W_inter = dq @ k._gV_inter[g1].T
        W_self_L = dq @ self.dgV_self_L[g1].T
        W_inter_L = dq @ self.dgV_inter_L[g1].T
        Pg = s._Psi_ground(L)
        Pf = np.broadcast_to(np.asarray(s._Psi_fluid(L), float), (Nt,))
        DPg = np.broadcast_to(np.asarray(s._DPsi_ground(L), float), (Nt,))
        DPf = np.broadcast_to(np.asarray(s._DPsi_fluid(L), float), (Nt,))

        # ---- row-independent parts of the adjoint contractions -------------
        dF_top = np.empty((M, n))
        for p in range(M):
            f = -self.dM_L @ self.Theta[p] - self.duv_L * self.phi_state[p]
            acc = np.zeros(n)
            for m in range(p + 1):
                acc += self.dGA_L_lag[self.lag_of[p, m]] @ dq[m]
            f -= self.Mmat @ acc
            dF_top[p] = f
        if not length_only:
            Q_pos = dq @ self.curV_raw[g1].T
            CD = self.CD.copy()
            CD[k._tau <= 0.0] = 0.0
            dsc_all = (CD[:, None, None] * self.dRn)[g1]      # (K-1, Nb, 2)
            v_pos = np.empty((nb, 2, M, n))
            for i in range(nb):
                for c in range(2):
                    dGA_i_lag = self.dGA_lag_position(i, c)[0]
                    for p in range(M):
                        acc = np.zeros(n)
                        for m in range(p + 1):
                            acc += dGA_i_lag[self.lag_of[p, m]] @ dq[m]
                        v_pos[i, c, p] = -self.Mmat @ acc

        T = np.empty(len(idx))
        rows = np.zeros((len(idx), 1 if length_only else 1 + 2 * nb))
        MmatT = self.Mmat.T
        for r, i_star in enumerate(idx):
            P_head, P_full, P_inter = bases[i_star]
            # ---- rho: dC/dDelta q_s(m), on the head grid --------------------
            rho = fac * (P_head @ k._gV_self[g1] + P_inter @ k._gV_inter[g1])
            eJ = np.zeros((M, n))
            eJ[:M - 1] = -psi * (rho[:M - 1] - rho[1:])
            eJ[M - 1] = -psi * rho[M - 1]
            # ---- backward march (as gradient_adjoint) ----------------------
            lam_q = np.zeros((M, n))
            lam_E = np.zeros(M)
            a_vec = np.zeros((M, n))
            for p in range(M - 1, -1, -1):
                rhs = np.zeros(n + 1)
                rhs[:n] = eJ[p]
                for q in range(p + 1, M):
                    B = (self.GA_lag[self.lag_of[q, p]]
                         - self.GA_lag[self.lag_of[q, p + 1]])
                    rhs[:n] += B.T @ a_vec[q]
                lam = lu_solve(self.A_lu[p], rhs, trans=1)
                lam_q[p] = lam[:n]
                lam_E[p] = lam[n]
                a_vec[p] = MmatT @ lam_q[p]
            # ---- value and explicit L part (whole-axis grid) ----------------
            C_self = fac * float(np.sum(P_full * W_self))
            C_inter = fac * float(np.sum(P_inter * W_inter))
            # -C/L + (dC + C/L) of gradient_adjoint, with C/L cancelled
            dC_self_L0 = fac * float(np.sum(P_full * W_self_L))
            dC_inter_L0 = fac * float(np.sum(P_inter * W_inter_L))
            T[r] = Pg - psi * (C_self + C_inter) - Pf[i_star]
            dJdL = (DPg[i_star]
                    - (Dpsi * (C_self + C_inter)
                       + psi * (dC_self_L0 + dC_inter_L0))
                    - DPf[i_star])
            for p in range(M):
                dJdL -= float(lam_q[p] @ dF_top[p]) + lam_E[p] * (1.0 / L)
            rows[r, 0] = dJdL
            if length_only:
                continue
            # ---- position block ---------------------------------------------
            expl = fac * (np.sum(P_inter * Q_pos, axis=0)
                          @ dsc_all.reshape(dsc_all.shape[0], -1))   # (2 Nb,)
            for i in range(nb):
                for c in range(2):
                    dJdp = -psi * expl[2 * i + c]
                    for p in range(M):
                        dJdp -= float(lam_q[p] @ v_pos[i, c, p])
                    rows[r, 1 + 2 * i + c] = dJdp
        return T, rows
