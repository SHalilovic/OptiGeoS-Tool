# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
coupled_kernel.py -- self-consistent axial flux profile for optigeos.

WHY THIS EXISTS
---------------
`../axial_flux_profile/` solves the depth profile by IMPOSING a uniform borehole
wall temperature, then feeds the result into a model that resolves T_s(z)
properly. Those are two different assumptions, and importing the answer from one
into the other is inconsistent.

Here nothing is imposed on T_s. The flux follows from the coupling optigeos
already contains between the wall temperature and the fluid:

    ground side   T_s(z,t) = FLS response to the flux history      (the G matrix)
    borehole side T_f(z,t) from Diersch Eq. (107), i.e. f1..f5     (BHEAnalyticalSolution)
    coupling      q'(z) = [phi_i(z) + phi_o(z) - 2 theta(z)] / R^Delta

in DEPRESSION variables (theta = T_undisturbed - T_wall etc., positive for
extraction, which is optigeos' own sign convention). Eq. (107) is linear and
homogeneous, so it holds unchanged in those variables. The heat flowing INTO the
fluid is (phi_i - theta)/R^Delta: for extraction the fluid is colder than the
wall, phi_i > theta, and q' > 0.

T_s(z) comes OUT of the solve, varying with depth, which is what the rest of the
model already assumes. The flux is free to change sign along the depth -- as it
physically can near the ends of a U-tube -- rather than being forced by a
uniformity constraint.

This is variant 1: q varies with z, and every borehole carries the same profile
(mean-field laterally). Variant 2, q varying with z AND borehole, uses the same
construction with the index widened.

WHAT IS UNCHANGED
-----------------
Only the profile solve differs from `../axial_flux_profile/`. The output kernel
is built the same way, from the same V_s, and optigeos' convolutions -- hourly
self term, monthly-lumped inter term -- are used verbatim. So the comparison
against that folder isolates the closure and nothing else.

THE LINEAR SYSTEM
-----------------
Unknowns at each time level: q_1..q_n (specific load per segment, W/m) and the
inlet fluid temperature T_in. With T_s eliminated via T_s = T_hist + Gd (q-q_prev),

    [ R^Delta I - M Gd ]  q  -  (u + a_in v) phi_in = M (T_hist - Gd q_prev)
    N_b H^T q                                        = q_total

    M     = v b^T + (A4 - A5) - 2 I
    a_in  = (f1(L)+f2(L)) / (f3(L)-f2(L))
    b     = (A4+A5)[L,:] / (f3(L)-f2(L))
    u_s   = f1(z_s) - f2(z_s),   v_s = f2(z_s) + f3(z_s)
    A4[s,s'] = int_{segment s'} f4(z_s - x) dx        (zero where x > z_s)

T_out is recovered from Eq. (112) and is not an independent unknown.
"""
import numpy as np
from scipy.integrate import quad

from optigeos_v2 import cancel
from optigeos_v2.axial_imposed.axial_kernel import AxialFieldKernel

__all__ = ["CoupledAxialFieldKernel", "solve_bordered"]


def solve_bordered(A, w, c, f, g=1.0):
    r"""
    Solve the bordered ("arrowhead") system

        [ A    w ] [ x ]   [ f ]
        [ c^T  0 ] [ y ] = [ g ]

    with A (n,n), w and c (n,), x (n,) and y scalar, via the Schur complement
    of the zero corner. The zero means the complement is a scalar:

        x = A^-1 f - y A^-1 w                       (first block row)
        y = (c^T A^-1 f - g) / (c^T A^-1 w)         (substituted into the second)

    Both A^-1 f and A^-1 w come from ONE factorisation of A -- np.linalg.solve
    with the two right-hand sides column-stacked -- so the physical block is
    factorised once and the constraint costs O(n^2) on top, instead of
    factorising the (n+1) x (n+1) bordered matrix.

    Mathematically identical to the direct solve (same LU pivoting family), and
    it keeps the constraint row out of the factorisation, so the assembled
    matrix stays the physics operator.
    """
    xs = np.linalg.solve(A, np.column_stack((f, w)))
    x_f, x_w = xs[:, 0], xs[:, 1]
    y = (c @ x_f - g) / (c @ x_w)
    return x_f - y * x_w, float(y)


class CoupledAxialFieldKernel(AxialFieldKernel):
    """
    Same machinery as `AxialFieldKernel`, but the profile is obtained from the
    fluid/wall coupling instead of an imposed uniform wall temperature.

    Extra parameter
    ---------------
    RD1 : float
        R^Delta_1 = R^Delta_2 [m.K/W], the per-unit-length fluid-to-wall
        resistance of one channel, i.e. `resistances["analytical"]["RD1"]`.
    """

    def __init__(self, *args, RD1=None, n_quad_f=200, **kwargs):
        super().__init__(*args, **kwargs)
        if RD1 is None or not np.isfinite(RD1) or RD1 <= 0:
            raise ValueError("CoupledAxialFieldKernel needs a positive RD1 "
                             "(resistances['analytical']['RD1']).")
        self.RD1 = float(RD1)
        self._n_quad_f = int(n_quad_f)
        self._bhe_built = False

    # ------------------------------------------------------------------
    def _build_bhe_operators(self):
        """
        Discretise Diersch Eq. (107) onto the depth segments.

        A4[s,s'] = int over segment s' of f4(z_s - x) dx, restricted to x <= z_s
        (the solution is causal in depth). Same for A5. Row `L` uses z = L, which
        is what closes the circuit through Eq. (112).
        """
        sol, L, n = self.sol, self.L, self.n_seg
        z_mid = 0.5 * (self.edges[:-1] + self.edges[1:])

        def seg_integral(fun, z_obs, sp):
            lo, hi = self.edges[sp], min(self.edges[sp + 1], z_obs)
            if hi <= lo:
                return 0.0
            x = np.linspace(lo, hi, self._n_quad_f)
            return float(np.trapezoid(fun(z_obs - x), x))

        A4 = np.zeros((n, n))
        A5 = np.zeros((n, n))
        for s in range(n):
            for sp in range(n):
                A4[s, sp] = seg_integral(sol.f4, z_mid[s], sp)
                A5[s, sp] = seg_integral(sol.f5, z_mid[s], sp)

        A4L = np.array([seg_integral(sol.f4, L, sp) for sp in range(n)])
        A5L = np.array([seg_integral(sol.f5, L, sp) for sp in range(n)])

        f1L, f2L, f3L = sol.f1(L), sol.f2(L), sol.f3(L)
        denom = f3L - f2L
        if abs(denom) < 1e-300:
            raise ValueError("f3(L) - f2(L) is zero; the BHE solution is degenerate")

        self._a_in = float((f1L + f2L) / denom)          # T_out coefficient on T_in
        self._b = (A4L + A5L) / denom                    # T_out coefficients on T_s
        self._u = sol.f1(z_mid) - sol.f2(z_mid)
        self._v = sol.f2(z_mid) + sol.f3(z_mid)
        # M = v b^T + (A4 - A5) - 2 I  -- see the module docstring. The sign
        # follows from working in depression variables: R^Delta q =
        # phi_i + phi_o - 2 theta, NOT 2 theta - phi_i - phi_o.
        self._M = np.outer(self._v, self._b) + (A4 - A5) - 2.0 * np.eye(n)
        self._z_mid = z_mid
        self._bhe_built = True

    # ------------------------------------------------------------------
    def step_response(self):
        """
        March the COUPLED system over `self.times` for a unit total load step.

        Returns (times, G, profiles) with the same meaning as the parent class:
        G is the field response used to build the output kernel, and
        profiles[p,s] the load fraction in level s at time p.

        planning tool (T3): one cancel point (`optigeos_v2.cancel.check`) per
        level p.
        """
        if not self._built:
            self._build()
        if not self._bhe_built:
            self._build_bhe_operators()

        n, M = self.n_seg, self.times.size
        t_ext = np.concatenate(([0.0], self.times))
        Hn = self.H * self.nb                     # sum(q_s H_s N_b) = 1 W

        lag_of = np.full((M, M), -1, dtype=int)
        lags = []
        for p in range(M):
            for m in range(p + 1):
                lag_of[p, m] = len(lags)
                lags.append(self.times[p] - t_ext[m])
        GA = self._interp(self._GA, np.asarray(lags))
        GV = self._interp(self._GV, np.asarray(lags))

        dq = np.zeros((M, n))
        q_prev = np.zeros(n)
        G = np.empty(M)
        profiles = np.empty((M, n))
        self.T_in_hist = np.zeros(M)
        self.T_wall = np.empty((M, n))

        uv = self._u + self._a_in * self._v       # coefficient vector on T_in
        eye = np.eye(n)                           # hoisted out of the march

        for p in range(M):
            cancel.check()
            T_hist = np.zeros(n)
            for m in range(p):
                T_hist += GA[lag_of[p, m]] @ dq[m]
            #TODO vectorized: idx = lag_of[p, :p], T_hist = np.einsum('mjk,mk->j', GA[idx], dq[:p])
            Gd = GA[lag_of[p, p]]

            if self.uniform_profile:              # regression path, unchanged
                q = np.full(n, 1.0 / (self.L * self.nb))
            else:
                # Bordered system: the n physical rows plus the single energy
                # balance row. Solved by Schur complement on the physical block
                # (see `solve_bordered`) rather than by factorising the whole
                # (n+1) x (n+1) matrix.
                A_block = self.RD1 * eye - self._M @ Gd
                f = self._M @ (T_hist - Gd @ q_prev)
                q, self.T_in_hist[p] = solve_bordered(A_block, -uv, Hn, f)

            T_s = T_hist + Gd @ (q - q_prev)
            self.T_wall[p] = T_s
            dq[p] = q - q_prev
            q_prev = q
            profiles[p] = q * Hn
            G[p] = sum(GV[lag_of[p, m]] @ dq[m] for m in range(p + 1))
            #TODO vectorized: idx = lag_of[p, :p+1]
            #result = np.einsum('mjk,mk->j', GV[idx], dq[:p+1])

        self.profiles = profiles
        self._dq = dq
        return self.times, G, profiles

    # ------------------------------------------------------------------
    def outlet_from_bhe(self, p):
        """
        T_out at time level `p` from Diersch Eq. (112), i.e. the borehole side.

        Independent of the V_s output path, so comparing the two is a genuine
        consistency check on the whole construction rather than a tautology.
        """
        if not hasattr(self, "T_wall"):
            self.step_response()
        return self._a_in * self.T_in_hist[p] + float(self._b @ self.T_wall[p])
