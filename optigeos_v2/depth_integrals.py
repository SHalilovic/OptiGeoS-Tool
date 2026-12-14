# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
depth_integrals.py -- closed forms for the two depth quadratures.

WHY THIS EXISTS
---------------
Four places integrate the finite-line-source depth kernel over a segment:

    axial_imposed/axial_kernel.py    _build          (curA, curV)
    coupled_2d/coupled_kernel_2d.py  _build, _Vs_on  (Zt,   Vs)
    gradients/coupled_gradient.py    cA, cVq  and their d/dL
    multipop/multipop_kernel.py      _depth_tables   (Zbar, V) and their d/dL

All four used a trapezoid rule at every tau node, which is what `_build` spent
its time on. Both integrands are elementary, so the quadrature axis disappears
entirely -- and with it a real discretisation error: the shipped n_quad = 160
was off by 1.1e-3 relative at short times, and `multipop`'s 28 by 3.0e-2.

The derivations, the numerical verification and the notation are in
`closed_form_depth_integrals.tex` next to this file. In brief, with

    sigma = 2 sqrt(alpha t),  c_i = r_i L the segment edges,  H_s = c_{s+1}-c_s
    Phi(x) = x erf(x) + exp(-x^2)/sqrt(pi),        Phi' = erf
    K(u;nu) = [exp(nu^2) erf(u+nu) - exp(-2 nu u) erf(u)] / (2 nu),
                                                  dK/du = erf(u) exp(-2 nu u)

the kernel telescopes over contiguous segments, so every result below is a
difference of a table evaluated at the EDGES.

WHY ONE MODULE
--------------
The gradient module has to differentiate the same discretisation its forward
model uses, or `test_fd.py` diverges. Keeping the value and its d/dL side by
side here is what stops those two drifting apart.

CONVENTIONS
-----------
* `tau` may contain 0; those rows come back zero, and a 1e-6 floor is applied
  elsewhere, exactly as the loops being replaced did.
* d/dL is taken at FIXED normalised depth (z = L x, so the edges and the
  observation interval scale with L) -- the convention `_DZ_segment_dL` used.
* TWO LENGTHS. `multipop` couples an observing borehole of length L_obs to a
  source of length L_src, so it needs the derivative SPLIT: `..._dL_obs` moves
  the observation interval (and, for the output kernel, the weighting), and
  `..._dL_src` moves the source edges. The single-length `wall_kernel_dL` /
  `output_kernel_dL` are defined as the sum of the two, so the split cannot
  drift away from the form the coupled-1D Jacobian was verified against.
* `Am`, `Mm` are the weighting's two-exponential coefficients, i.e. optigeos'
  own `BHEFieldSolver._AM_vals(L)`. They are not re-derived here.
"""
import numpy as np
from scipy.special import erf

__all__ = ["wall_kernel", "wall_kernel_dL", "wall_kernel_dL2",
           "wall_kernel_dL_obs", "wall_kernel_dL_src",
           "output_kernel", "output_kernel_dL", "output_kernel_dL2",
           "output_kernel_dL_obs", "output_kernel_dL_src"]

_INV_SQRT_PI = 1.0 / np.sqrt(np.pi)


# --------------------------------------------------------------------------
def _Phi(x):
    """Antiderivative of erf. Both terms are >= 0 for every real x, so this
    cancels nowhere and needs no stable-branch guard."""
    return x * erf(x) + np.exp(-x * x) * _INV_SQRT_PI


def _sigma(tau, alpha):
    return 2.0 * np.sqrt(alpha * np.maximum(tau, 1e-6))


def _K(u, nu):
    """Weighted antiderivative; dK/du = erf(u) exp(-2 nu u)."""
    return (np.exp(nu * nu) * erf(u + nu)
            - np.exp(-2.0 * nu * u) * erf(u)) / (2.0 * nu)


def _dK_du(u, nu):
    return erf(u) * np.exp(-2.0 * nu * u)


def _J(c, L, M, sg):
    """
    J(e; M) = int_0^L F(z,e) exp(-M z) dz at every edge e, for every tau.

    `c` are the SOURCE edges, `L` the OBSERVATION depth: nothing here ties the
    two to one borehole length, which is what lets `multipop` use it for an
    off-diagonal block (see `wall_kernel` on the two-length case).

    c (n+1,), sg (K,)  ->  (K, n+1).
    """
    q, e = sg[:, None], c[None, :]
    if M == 0.0:                     # constant weighting: the unweighted form
        T = lambda u: _Phi((u - e) / q) + _Phi((u + e) / q)   # noqa: E731
        return 0.5 * q * (T(L) - T(0.0))
    nu = (M * sg / 2.0)[:, None]
    return 0.5 * q * (np.exp(-M * e) * (_K((L - e) / q, nu) - _K(-e / q, nu))
                      + np.exp(M * e) * (_K((L + e) / q, nu) - _K(e / q, nu)))


def _dJ_dLobs(c, L, M, sg):
    """
    d`_J`/dL through the UPPER LIMIT alone, the source edges held fixed.

    By the fundamental theorem this is just the integrand at z = L,
    F(L,e) exp(-M L) -- no K and no branch on M. (Expanding dK/du = erf(u)
    exp(-2 nu u) in the K form of `_J` reproduces exactly this.)
    """
    q, e = sg[:, None], c[None, :]
    return 0.5 * (erf((L - e) / q) + erf((L + e) / q)) * np.exp(-M * L)


def _dJ_de(c, L, M, sg):
    """d`_J`/de: the SOURCE edges move, the observation depth L held fixed."""
    q, e = sg[:, None], c[None, :]
    if M == 0.0:
        return 0.5 * (-erf((L - e) / q) + erf((L + e) / q)
                      - 2.0 * erf(e / q))
    nu = (M * sg / 2.0)[:, None]
    return 0.5 * q * (
        -M * np.exp(-M * e) * (_K((L - e) / q, nu) - _K(-e / q, nu))
        + np.exp(-M * e) / q * (-_dK_du((L - e) / q, nu) + _dK_du(-e / q, nu))
        + M * np.exp(M * e) * (_K((L + e) / q, nu) - _K(e / q, nu))
        + np.exp(M * e) / q * (_dK_du((L + e) / q, nu) - _dK_du(e / q, nu)))


def _dJ_dL(c, L, M, sg):
    """d`_J`/dL when the edges scale WITH L (e = r L), i.e. one borehole:
    the upper limit and the source edges move together."""
    return _dJ_dLobs(c, L, M, sg) + (c / L)[None, :] * _dJ_de(c, L, M, sg)


# --------------------------------------------------------------------------
def wall_kernel(edges, alpha, tau, edges_src=None):
    """
    A[k,s,p] = (1/H_s) int_{c_s}^{c_{s+1}} Z(z; e_p, e_{p+1}-e_p, tau_k) dz.

    Proposition 1: a second difference -- in the observation index s and the
    source index p -- of one table of Phi.

    `edges` are the observation edges. `edges_src` are the source edges when
    they belong to a DIFFERENT borehole length (`multipop`'s off-diagonal
    blocks); by default they are the same. Proposition 1 never required the
    two to share an L: the table is indexed independently in i and j.

    Returns (len(tau), n_obs, n_src).
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    d = c if edges_src is None else np.asarray(edges_src, dtype=float)
    H = np.diff(c)
    sg = _sigma(tau, alpha)
    q = sg[:, None, None]
    ci, cj = c[None, :, None], d[None, None, :]
    T = _Phi((ci - cj) / q) + _Phi((ci + cj) / q)
    A = T[:, 1:, :-1] - T[:, :-1, :-1] - T[:, 1:, 1:] + T[:, :-1, 1:]
    A *= (sg[:, None] / (2.0 * H))[:, :, None]
    A[tau <= 0.0] = 0.0
    return A


def wall_kernel_dL_obs(edges, L, alpha, tau, edges_src=None, A=None):
    """
    d/dL_obs of `wall_kernel`: the OBSERVATION edges scale (c_i = r_i L), the
    source edges are held fixed. Proposition 2a. Pass `A` to reuse an
    already-computed value.
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    d = c if edges_src is None else np.asarray(edges_src, dtype=float)
    H, r = np.diff(c), c / L
    sg = _sigma(tau, alpha)
    q = sg[:, None, None]
    ci, cj = c[None, :, None], d[None, None, :]
    ri = r[None, :, None]
    E = (erf((ci - cj) / q) + erf((ci + cj) / q)) * ri
    dA = E[:, 1:, :-1] - E[:, :-1, :-1] - E[:, 1:, 1:] + E[:, :-1, 1:]
    dA /= (2.0 * H)[None, :, None]
    dA -= (wall_kernel(c, alpha, tau, d) if A is None else A) / L
    dA[tau <= 0.0] = 0.0
    return dA


def wall_kernel_dL_src(edges, alpha, tau, edges_src, L_src):
    """
    d/dL_src of `wall_kernel`: the SOURCE edges scale (e_j = r_j L_src), the
    observation edges are held fixed. Proposition 2b. The 1/H_s prefactor
    belongs to the observation segment, so there is no -A/L term here.
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    d = np.asarray(edges_src, dtype=float)
    H, rj = np.diff(c), (d / L_src)[None, None, :]
    sg = _sigma(tau, alpha)
    q = sg[:, None, None]
    ci, cj = c[None, :, None], d[None, None, :]
    E = (-erf((ci - cj) / q) + erf((ci + cj) / q)) * rj
    dA = E[:, 1:, :-1] - E[:, :-1, :-1] - E[:, 1:, 1:] + E[:, :-1, 1:]
    dA /= (2.0 * H)[None, :, None]
    dA[tau <= 0.0] = 0.0
    return dA


def wall_kernel_dL(edges, L, alpha, tau, A=None):
    """
    d/dL of `wall_kernel` for ONE borehole length -- Proposition 2, the case
    where observation and source edges are the same and scale together. It is
    literally the sum of the two one-sided derivatives, so the two-length
    forms cannot drift away from the single-length one.
    """
    return (wall_kernel_dL_obs(edges, L, alpha, tau, A=A)
            + wall_kernel_dL_src(edges, alpha, tau, edges, L))


def output_kernel(edges, L, Am, Mm, alpha, tau):
    """
    V[k,p] = int_0^L Z(z; e_p, e_{p+1}-e_p, tau_k) w(z) dz -- Proposition 3.

    `Am`, `Mm` are `BHEFieldSolver._AM_vals(L)`: w(z) = sum_m Am exp(Mm (L-z)).
    `L` and the weighting belong to the OBSERVING borehole; `edges` are the
    source edges, which may come from a different length (`multipop`).

    Returns (len(tau), n_src).
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    sg = _sigma(tau, alpha)
    V = np.zeros((tau.size, c.size - 1))
    for A_m, M_m in zip(Am, Mm):
        J = _J(c, L, M_m, sg)
        V += A_m * np.exp(M_m * L) * (J[:, :-1] - J[:, 1:])
    V[tau <= 0.0] = 0.0
    return V


def output_kernel_dL_obs(edges, L, Am, Mm, dAm, alpha, tau):
    """
    d/dL_obs of `output_kernel`: the weighting, the coefficients and the upper
    limit move; the source edges are held fixed. Proposition 4a. `dAm` is
    dAm/dL, i.e. -Am (f3'(L) - f2'(L)) / (f3(L) - f2(L)); it is passed in so
    this module stays independent of the BHE solution.
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    sg = _sigma(tau, alpha)
    dV = np.zeros((tau.size, c.size - 1))
    for A_m, M_m, dA_m in zip(Am, Mm, dAm):
        eML = np.exp(M_m * L)
        J = _J(c, L, M_m, sg)
        dJ = _dJ_dLobs(c, L, M_m, sg)
        dV += ((dA_m + A_m * M_m) * eML * (J[:, :-1] - J[:, 1:])
               + A_m * eML * (dJ[:, :-1] - dJ[:, 1:]))
    dV[tau <= 0.0] = 0.0
    return dV


def output_kernel_dL_src(edges, L_src, L, Am, Mm, alpha, tau):
    """
    d/dL_src of `output_kernel`: only the source edges scale
    (e_p = r_p L_src). Proposition 4b. The weighting belongs to the observing
    borehole and does not move, so no dAm enters.
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    r = (c / L_src)[None, :]
    sg = _sigma(tau, alpha)
    dV = np.zeros((tau.size, c.size - 1))
    for A_m, M_m in zip(Am, Mm):
        dJ = r * _dJ_de(c, L, M_m, sg)
        dV += A_m * np.exp(M_m * L) * (dJ[:, :-1] - dJ[:, 1:])
    dV[tau <= 0.0] = 0.0
    return dV


def output_kernel_dL(edges, L, Am, Mm, dAm, alpha, tau):
    """
    d/dL of `output_kernel` for ONE borehole length -- Proposition 4, the sum
    of the two one-sided derivatives (see `wall_kernel_dL`).
    """
    return (output_kernel_dL_obs(edges, L, Am, Mm, dAm, alpha, tau)
            + output_kernel_dL_src(edges, L, L, Am, Mm, alpha, tau))


# --------------------------------------------------------------------------
# Second L-derivatives -- Propositions 5 and 6 of
# `constraint_hessians_coupled1D.tex`.
#
# These exist for ONE borehole length only (observation and source edges scale
# together), which is the only case the coupled-1D Hessian needs.  `multipop`'s
# two-length split has no second-order consumer, so it is not provided; adding
# it means differentiating `_dJ_dLobs` / `_dJ_de` separately rather than the
# total, exactly as Propositions 2 and 4 split the first derivative.
def _d2J_dL2(c, L, M, sg):
    r"""
    d^2 `_J` / dL^2 with the edges scaling, e = r L.

    With :math:`J(L,e)=\int_0^L F(z,e)e^{-Mz}dz` and the total derivative
    :math:`d/dL = \partial_L + r\,\partial_e`,

        d^2 J/dL^2 = J_LL + 2 r J_Le + r^2 J_ee.

    The three partials are elementary because F depends on (z, e) only through
    z -+ e, hence satisfies :math:`\partial_{ee}F = \partial_{zz}F`; integrating
    that by parts twice against :math:`e^{-Mz}` -- and using F(0,e) = 0 -- turns
    the only non-obvious one back into J itself:

        J_LL = [F_z(L,e) - M F(L,e)] e^{-ML}
        J_Le = F_e(L,e) e^{-ML}
        J_ee = [F_z(L,e) + M F(L,e)] e^{-ML}
               - (2/(sigma sqrt(pi))) e^{-(e/sigma)^2} + M^2 J

    No branch on M is needed here (the M = 0 case is the same expression with
    the last term dropped), unlike `_J` itself.
    """
    q, e = sg[:, None], c[None, :]
    r = (c / L)[None, :]
    Gm = np.exp(-((L - e) / q) ** 2)
    Gp = np.exp(-((L + e) / q) ** 2)
    F = 0.5 * (erf((L - e) / q) + erf((L + e) / q))
    Fz = (Gm + Gp) / (q * np.sqrt(np.pi))
    Fe = (-Gm + Gp) / (q * np.sqrt(np.pi))
    eML = np.exp(-M * L)
    J_LL = (Fz - M * F) * eML
    J_Le = Fe * eML
    J_ee = ((Fz + M * F) * eML
            - 2.0 * np.exp(-(e / q) ** 2) / (q * np.sqrt(np.pi))
            + (M * M) * _J(c, L, M, sg))
    return J_LL + 2.0 * r * J_Le + r * r * J_ee


def wall_kernel_dL2(edges, L, alpha, tau, A=None, dA=None):
    r"""
    d^2/dL^2 of `wall_kernel`, edges scaling with L -- Proposition 5.

    Writing :math:`A = (\sigma/(2 H_s))\,\Psi/L` with
    :math:`\Psi = \Delta^2[\Phi((c_i-c_j)/\sigma) + \Phi((c_i+c_j)/\sigma)]`
    and :math:`H_s \propto L`, the L-scaling separates:

        A'  = (sigma/(2 H_s)) Psi'  - A/L
        A'' = (sigma/(2 H_s)) Psi'' - 2 A'/L

    so the second derivative costs one more Gaussian table and reuses the
    first.  `A` / `dA` may be passed to avoid recomputing them.
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    H = np.diff(c)
    sg = _sigma(tau, alpha)
    q = sg[:, None, None]
    ci, cj = c[None, :, None], c[None, None, :]
    dm, dp = ci - cj, ci + cj
    # Psi'' = Delta^2[ (a/sigma)^2 erf'(a L/sigma) + (b/sigma)^2 erf'(b L/sigma) ],
    # a = (c_i - c_j)/L, so (a/sigma)^2 erf'(.) = (dm/(L sigma))^2 (2/sqrt(pi)) e^{-(dm/sigma)^2}
    E = ((dm / q) ** 2 * np.exp(-(dm / q) ** 2)
         + (dp / q) ** 2 * np.exp(-(dp / q) ** 2)) * (2.0 / np.sqrt(np.pi))
    P2 = E[:, 1:, :-1] - E[:, :-1, :-1] - E[:, 1:, 1:] + E[:, :-1, 1:]
    # (sigma/(2 H_s)) Psi'' with the 1/L^2 from (a/sigma)^2 -> (dm/(L sigma))^2
    out = P2 * (sg[:, None] / (2.0 * H))[:, :, None] / (L * L)
    if dA is None:
        dA = wall_kernel_dL(c, L, alpha, tau, A=A)
    out -= 2.0 * dA / L
    out[tau <= 0.0] = 0.0
    return out


def output_kernel_dL2(edges, L, Am, Mm, dAm, ddAm, alpha, tau):
    r"""
    d^2/dL^2 of `output_kernel`, edges scaling with L -- Proposition 6.

    With :math:`W_m = A_m e^{M_m L}` and :math:`\Delta J_p = J_p - J_{p+1}`,
    :math:`V = \sum_m W_m \Delta J_p`, so

        V'' = sum_m [ W_m'' dJ + 2 W_m' dJ' + W_m dJ'' ],
        W_m'  = (A_m' + A_m M_m) e^{M_m L},
        W_m'' = (A_m'' + 2 A_m' M_m + A_m M_m^2) e^{M_m L}.

    `dAm`, `ddAm` are dA_m/dL and d^2A_m/dL^2; they are passed in so this
    module stays independent of the BHE solution (see `output_kernel_dL`).
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    c = np.asarray(edges, dtype=float)
    r = (c / L)[None, :]
    sg = _sigma(tau, alpha)
    ddV = np.zeros((tau.size, c.size - 1))
    for A_m, M_m, dA_m, ddA_m in zip(Am, Mm, dAm, ddAm):
        eML = np.exp(M_m * L)
        W = A_m * eML
        dW = (dA_m + A_m * M_m) * eML
        ddW = (ddA_m + 2.0 * dA_m * M_m + A_m * M_m * M_m) * eML
        J = _J(c, L, M_m, sg)
        dJ = _dJ_dLobs(c, L, M_m, sg) + r * _dJ_de(c, L, M_m, sg)
        ddJ = _d2J_dL2(c, L, M_m, sg)
        ddV += (ddW * (J[:, :-1] - J[:, 1:])
                + 2.0 * dW * (dJ[:, :-1] - dJ[:, 1:])
                + W * (ddJ[:, :-1] - ddJ[:, 1:]))
    ddV[tau <= 0.0] = 0.0
    return ddV
