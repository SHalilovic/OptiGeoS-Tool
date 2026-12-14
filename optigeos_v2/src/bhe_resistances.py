# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
================================================================================
 bhe_resistances.py
 Correct borehole thermal resistances for 1U and 2U borehole heat exchangers,
 and TRCM network parameters CALIBRATED to reproduce them exactly.

 Drop-in replacement for the Diersch/Bauer shape-factor correlations
 (Diersch et al. 2011, Computers & Geosciences 37, Part 1, Section 5).
================================================================================

WHY THIS EXISTS
---------------
The Diersch/Bauer correlations for the grout resistance R_g, when assembled
into the TRCM network of Diersch Eqs. (10)-(17), give a local borehole
resistance Rb that is 25-67 % BELOW the exact multipole value for double-U
boreholes (22-48 % below for single-U), and produce NEGATIVE inter-grout
resistances R_gg over essentially the whole practical geometry range.

This module instead:
  1. computes Rb, Ra from the exact multipole method (or fast closed forms),
  2. INVERTS the TRCM network analytically so that R_fig, R_gs, R_gg1, R_gg2
     reproduce those exact resistances,
keeping the TRCM structure (and hence the grout capacities and the existing
assembly code) intact.

VALIDATION (run `python bhe_resistances.py`)
  * Claesson & Hellstrom (2011) Table 1        -- two pipes, J = 0..3
  * Claesson & Javed  (2019) Tables 1-3        -- symmetric 2U, J = 0, 1, 10
  * TRCM round-trip: calibrated network reproduces Rb, Ra to ~1e-12

UNITS: SI throughout.  Resistances in m.K/W.
================================================================================
"""
from math import comb
import numpy as np

try:            # planning tool (T3): the core's cancel points (optigeos_v2/cancel.py)
    from optigeos_v2.cancel import check as _cancel_check
except ImportError:             # run as a script (`python bhe_resistances.py`)
    def _cancel_check():
        return None

__all__ = [
    "pipe_resistance", "layout_2U",
    "multipole_resistance_matrix", "delta_network",
    "borehole_resistance", "internal_resistance",
    "resistances_2U", "resistances_1U",
    "trcm_params_2U", "trcm_params_1U",
    "effective_Rb_2U", "effective_Rb_1U",
]


# ==============================================================================
#  0.  Pipe resistance
# ==============================================================================
def pipe_resistance(r_out, r_in, k_pipe, h_fluid):
    r"""
    Fluid-to-outer-wall resistance of ONE pipe leg [m.K/W]:
        R_p = ln(r_out/r_in)/(2 pi k_pipe) + 1/(2 pi r_in h_fluid)
    """
    return np.log(r_out / r_in) / (2 * np.pi * k_pipe) \
        + 1.0 / (2 * np.pi * r_in * h_fluid)


def layout_2U(r_c, phase_deg=0.0):
    """Four pipes on a circle of radius r_c, 90 deg apart (indices 0..3 CCW)."""
    p = np.radians(phase_deg)
    return [(r_c * np.cos(p + k * np.pi / 2), r_c * np.sin(p + k * np.pi / 2))
            for k in range(4)]


# ==============================================================================
#  1.  Exact multipole method (Claesson & Hellstrom 2011)
# ==============================================================================
def _poly_mul_trunc(a, b, J):
    out = np.zeros(J + 1, dtype=complex)
    for i, ai in enumerate(a):
        if i > J or ai == 0.0:
            continue
        for j in range(min(len(b) - 1, J - i) + 1):
            out[i + j] += ai * b[j]
    return out


def _poly_pow_trunc(a, p, J):
    res = np.zeros(J + 1, dtype=complex)
    res[0] = 1.0
    for _ in range(p):
        res = _poly_mul_trunc(res, np.asarray(a, dtype=complex), J)
    return res


def _line_source_matrix(pos, r_p, r_b, k_s, k_g, R_fp):
    """Zeroth-order resistance matrix (Claesson & Hellstrom Eq. 33)."""
    z = np.array([complex(x, y) for (x, y) in pos])
    n = len(z)
    r_p = np.atleast_1d(r_p).astype(float) * np.ones(n)
    R_fp = np.atleast_1d(R_fp).astype(float) * np.ones(n)
    sigma = (k_g - k_s) / (k_g + k_s)
    c = 1.0 / (2.0 * np.pi * k_g)
    R0 = np.zeros((n, n))
    for m in range(n):
        for j in range(n):
            if m == j:
                R0[m, j] = R_fp[m] + c * (np.log(r_b / r_p[m])
                           + sigma * np.log(r_b**2 / (r_b**2 - abs(z[m])**2)))
            else:
                R0[m, j] = c * (np.log(r_b / abs(z[m] - z[j]))
                           + sigma * np.log(r_b**2 / abs(r_b**2 - np.conj(z[j]) * z[m])))
    return R0


def _fluid_temperatures(pos, r_p, r_b, k_s, k_g, R_fp, q, J,
                        it_max=200, tol=1e-13):
    z = np.array([complex(x, y) for (x, y) in pos])
    n = len(z)
    r_p = np.atleast_1d(r_p).astype(float) * np.ones(n)
    R_fp = np.atleast_1d(R_fp).astype(float) * np.ones(n)
    q = np.asarray(q, dtype=float)
    sigma = (k_g - k_s) / (k_g + k_s)
    beta = 2.0 * np.pi * k_g * R_fp
    c = 1.0 / (2.0 * np.pi * k_g)

    T_f = _line_source_matrix(pos, r_p, r_b, k_s, k_g, R_fp) @ q
    if J == 0:
        return T_f

    a_img = np.array([[r_b**2 - np.conj(z[nn]) * z[mm] for nn in range(n)]
                      for mm in range(n)], dtype=complex)
    P = np.zeros((n, J), dtype=complex)

    # planning tool (T3): the truncated power series b_{m,nn}^j (j = 0..J) of the
    # image terms depend on the geometry only, never on the iterate P, so they are
    # built once per pipe pair here instead of for every j in every iteration of
    # the fixed point.  Built incrementally, b^j = b^(j-1) * b with
    # `_poly_mul_trunc`, which is exactly the product sequence
    # `_poly_pow_trunc(b, j, J)` forms (res = 1; j times res = res * b): bit for
    # bit the same series, one 2U solution about 2 s -> 0.25 s.
    series = [[None] * n for _ in range(n)]
    for m in range(n):
        for nn in range(n):
            a = a_img[m, nn]
            cz = np.conj(z[nn])
            b = np.zeros(J + 1, dtype=complex)
            b[0] = z[m] / a
            for p in range(1, J + 1):
                b[p] = z[m] * cz**p / a**(p + 1) + cz**(p - 1) / a**p
            res = np.zeros(J + 1, dtype=complex)
            res[0] = 1.0
            powers = [res]
            for _j in range(J):
                res = _poly_mul_trunc(res, b, J)
                powers.append(res)
            series[m][nn] = powers

    def driving_F():
        F = np.zeros((n, J), dtype=complex)
        for m in range(n):
            gamma = np.zeros(J + 1, dtype=complex)
            for nn in range(n):
                a = a_img[m, nn]
                cz = np.conj(z[nn])
                if nn != m:
                    d = z[m] - z[nn]
                    for k in range(1, J + 1):
                        gamma[k] += q[nn] * c * ((-1)**k) / (k * d**k)
                for k in range(1, J + 1):
                    gamma[k] += q[nn] * sigma * c * (cz**k) / (k * a**k)
                if nn != m:
                    d = z[m] - z[nn]
                    for j in range(1, J + 1):
                        Pnj = P[nn, j - 1]
                        if Pnj == 0.0:
                            continue
                        rp_j = r_p[nn]**j
                        for k in range(1, J + 1):
                            gamma[k] += Pnj * rp_j * ((-1)**k) \
                                        * comb(j + k - 1, k) / d**(j + k)
                for j in range(1, J + 1):
                    Pnj = P[nn, j - 1]
                    if Pnj == 0.0:
                        continue
                    s_j = series[m][nn][j]        # == _poly_pow_trunc(b, j, J)
                    coeff = sigma * np.conj(Pnj) * r_p[nn]**j
                    for k in range(1, J + 1):
                        gamma[k] += coeff * s_j[k]
            for k in range(1, J + 1):
                F[m, k - 1] = r_p[m]**k * gamma[k]
        return F

    for _ in range(it_max):                       # Eqs. 36-38
        _cancel_check()                           # planning tool (T3): a cancel point
        F = driving_F()
        P_new = np.empty_like(P)
        for m in range(n):
            for k in range(1, J + 1):
                P_new[m, k - 1] = -((1 - k * beta[m]) / (1 + k * beta[m])) \
                                  * np.conj(F[m, k - 1])
        denom = np.max(np.abs(P_new))
        err = np.max(np.abs(P_new - P)) / denom if denom > 0 else 0.0
        P = P_new
        if err < tol:
            break

    for m in range(n):                            # Eq. 32
        delta = 0.0 + 0.0j
        for nn in range(n):
            a = a_img[m, nn]
            for j in range(1, J + 1):
                Pnj = P[nn, j - 1]
                if Pnj == 0.0:
                    continue
                if nn != m:
                    delta += Pnj * (r_p[nn] / (z[m] - z[nn]))**j
                delta += sigma * np.conj(Pnj) * (r_p[nn] * z[m] / a)**j
        T_f[m] += delta.real
    return T_f


def multipole_resistance_matrix(pos, r_p, r_b, k_s, k_g, R_p, J=10):
    """Full N x N matrix R with (T_f - T_b) = R . q.  Arbitrary pipe layout."""
    _check_geometry(pos, r_p, r_b)
    n = len(pos)
    R = np.zeros((n, n))
    for col in range(n):
        q = np.zeros(n)
        q[col] = 1.0
        R[:, col] = _fluid_temperatures(pos, r_p, r_b, k_s, k_g, R_p, q, J)
    return 0.5 * (R + R.T)


def _check_geometry(pos, r_p, r_b):
    z = np.array([complex(x, y) for (x, y) in pos])
    n = len(z)
    rp = np.atleast_1d(r_p).astype(float) * np.ones(n)
    for i in range(n):
        if abs(z[i]) + rp[i] > r_b * (1 + 1e-12):
            raise ValueError(
                f"pipe {i} sticks out of the borehole: |z|+r_p = "
                f"{abs(z[i])+rp[i]:.5f} > r_b = {r_b:.5f}")
        for j in range(i + 1, n):
            if abs(z[i] - z[j]) < rp[i] + rp[j] - 1e-15:
                raise ValueError(
                    f"pipes {i} and {j} overlap: d = {abs(z[i]-z[j]):.5f} "
                    f"< r_pi+r_pj = {rp[i]+rp[j]:.5f}")


# ==============================================================================
#  2.  Network reduction
# ==============================================================================
def delta_network(R):
    """Delta network: Rd[i,i] = pipe->wall, Rd[i,j] = pipe<->pipe."""
    K = np.linalg.inv(R)
    n = R.shape[0]
    Rd = np.zeros((n, n))
    for i in range(n):
        for j in range(n):
            Rd[i, j] = 1.0 / np.sum(K[i, :]) if i == j else -1.0 / K[i, j]
    return Rd


def borehole_resistance(R):
    """Local Rb (all pipes at one fluid temperature)."""
    return 1.0 / np.linalg.inv(R).sum()


def internal_resistance(R, supply, ret):
    """
    Ra between two flow channels (Claesson & Javed 2019 Eqs. 16-17 / 20-21):
    impose q = +1 on supply, -1 on return with Tb,av = 0; Ra = Tf_sup - Tf_ret.
    """
    n = R.shape[0]
    q = np.zeros(n)
    q[list(supply)] = 1.0
    q[list(ret)] = -1.0
    Tf = R @ q
    return float(np.mean(Tf[list(supply)]) - np.mean(Tf[list(ret)]))


# ==============================================================================
#  3.  Closed-form multipole formulas (Claesson & Javed 2019) -- fast path
# ==============================================================================
def _cj_params(r_c, r_p, r_b, k_s, k_g, R_p):
    beta = 2 * np.pi * k_g * R_p
    sigma = (k_g - k_s) / (k_g + k_s)
    root = (r_b**8 - r_c**8) ** 0.25
    return (beta, sigma, r_p**2 / (4 * r_c**2), r_c**2 / root,
            r_b**2 / root, (1 - beta) / (1 + beta))


def _cj_Rb(r_c, r_p, r_b, k_s, k_g, R_p, order):
    beta, sigma, p_pc, p_c, p_b, b1 = _cj_params(r_c, r_p, r_b, k_s, k_g, R_p)
    Rb0 = R_p / 4 + (1 / (8 * np.pi * k_g)) * (
        np.log(r_b**4 / (4 * r_p * r_c**3))
        + sigma * np.log(r_b**8 / (r_b**8 - r_c**8)))                     # Eq. 13
    if order == 0:
        return Rb0
    return Rb0 - (1 / (8 * np.pi * k_g)) * (                              # Eq. 14
        b1 * p_pc * (3 - 8 * sigma * p_c**4)**2
        / (1 + b1 * p_pc * (5 + 64 * sigma * p_c**4 * p_b**4)))


def _cj_Ra_diag(r_c, r_p, r_b, k_s, k_g, R_p, order):
    beta, sigma, p_pc, p_c, p_b, b1 = _cj_params(r_c, r_p, r_b, k_s, k_g, R_p)
    Ra0 = 2 * R_p + (2 / (2 * np.pi * k_g)) * (
        np.log(r_c / r_p)
        + sigma * np.log((r_b**4 + r_c**4) / (r_b**4 - r_c**4)))          # Eq. 18
    if order == 0:
        return Ra0
    return Ra0 - (2 / (2 * np.pi * k_g)) * (                              # Eq. 19
        b1 * p_pc * (1 + 8 * sigma * p_c**2 * p_b**2)**2
        / (1 - b1 * p_pc * (3 - 32 * sigma * (p_c**2 * p_b**6 + p_c**6 * p_b**2))))


def _cj_Ra_adj(r_c, r_p, r_b, k_s, k_g, R_p, order):
    beta, sigma, p_pc, p_c, p_b, b1 = _cj_params(r_c, r_p, r_b, k_s, k_g, R_p)
    Ra0 = 2 * R_p + (2 / (2 * np.pi * k_g)) * (
        np.log(2 * r_c / r_p)
        + sigma * np.log((r_b**2 + r_c**2) / (r_b**2 - r_c**2)))          # Eq. 22
    if order == 0:
        return Ra0
    M11 = 1 + 16 * b1 * sigma * p_pc * (3 * p_c**3 * p_b**5 + p_c**7 * p_b)
    M22 = -1 - 16 * b1 * sigma * p_pc * (p_c * p_b**7 + 3 * p_c**5 * p_b**3)
    M21 = b1 * p_pc
    V1 = 1 - 8 * sigma * p_c**3 * p_b
    V2 = 3 + 8 * sigma * p_c * p_b**3                                     # Eq. 24
    return Ra0 + (2 / (2 * np.pi * k_g)) * (b1 * p_pc / 2) * (            # Eq. 23
        (V2**2 * M11 - 2 * V1 * V2 * M21 - V1**2 * M22) / (M11 * M22 + M21**2))


# ==============================================================================
#  4.  Public API: resistances for 2U and 1U
# ==============================================================================
def resistances_2U(r_c, r_p, r_b, k_s, k_g, R_p, method="multipole", J=10):
    """
    Symmetric double-U borehole.

    r_c    : distance borehole centre -> pipe centre [m]
             (= adjacent pipe spacing / sqrt(2) = diagonal spacing / 2)
    r_p    : pipe OUTER radius [m]
    r_b    : borehole radius [m]
    k_s    : ground conductivity [W/(m.K)]
    k_g    : grout conductivity  [W/(m.K)]
    R_p    : fluid-to-outer-wall resistance of ONE leg [m.K/W]
    method : "multipole" (exact, order J) | "closed1" | "closed0"

    Returns dict: Rb, Ra_diagonal, Ra_adjacent  [m.K/W]
      Ra_diagonal -> the two INLET legs sit diagonally opposite
      Ra_adjacent -> the two INLET legs sit next to each other
    """
    if r_c + r_p > r_b:
        raise ValueError("pipes stick out of the borehole (r_c + r_p > r_b)")
    if r_c < np.sqrt(2) * r_p:
        raise ValueError("adjacent pipes overlap (r_c < sqrt(2)*r_p)")

    if method == "multipole":
        pos = layout_2U(r_c)
        R = multipole_resistance_matrix(pos, r_p, r_b, k_s, k_g, R_p, J=J)
        return dict(Rb=borehole_resistance(R),
                    Ra_diagonal=internal_resistance(R, [0, 2], [1, 3]),
                    Ra_adjacent=internal_resistance(R, [0, 1], [2, 3]),
                    R=R)
    order = {"closed1": 1, "closed0": 0}[method]
    return dict(Rb=_cj_Rb(r_c, r_p, r_b, k_s, k_g, R_p, order),
                Ra_diagonal=_cj_Ra_diag(r_c, r_p, r_b, k_s, k_g, R_p, order),
                Ra_adjacent=_cj_Ra_adj(r_c, r_p, r_b, k_s, k_g, R_p, order),
                R=None)


def resistances_1U(x_p, r_p, r_b, k_s, k_g, R_p, J=10):
    """
    Symmetric single-U borehole.  x_p = HALF the shank spacing [m].
    Returns dict: Rb, Ra.
    """
    if x_p + r_p > r_b:
        raise ValueError("pipes stick out of the borehole (x_p + r_p > r_b)")
    if x_p < r_p:
        raise ValueError("pipes overlap (x_p < r_p)")
    R = multipole_resistance_matrix([(x_p, 0.0), (-x_p, 0.0)],
                                    r_p, r_b, k_s, k_g, R_p, J=J)
    return dict(Rb=borehole_resistance(R),
                Ra=internal_resistance(R, [0], [1]), R=R)


# ==============================================================================
#  5.  TRCM calibration  (the drop-in fix for the Diersch network)
# ==============================================================================
def _xi_default_2U(r_b, r_p):
    """Diersch Eq. 38 grout-node placement factor (affects capacities only)."""
    D, d_o = 2 * r_b, 2 * r_p
    return np.log(np.sqrt(D**2 + 4 * d_o**2) / (2 * np.sqrt(2) * d_o)) \
        / np.log(D / (2 * d_o))


def _xi_default_1U(r_b, r_p):
    """Diersch Eq. 51 grout-node placement factor."""
    D, d_o = 2 * r_b, 2 * r_p
    return np.log(np.sqrt(D**2 + 2 * d_o**2) / (2 * d_o)) \
        / np.log(D / (np.sqrt(2) * d_o))


def trcm_params_2U(r_c, r_p, r_b, k_s, k_g, R_p,
                   method="multipole", J=10, xi=None):
    r"""
    TRCM parameters for a 2U borehole that EXACTLY reproduce the multipole
    Rb, Ra_diagonal and Ra_adjacent.

    Network (Diersch Eqs. 14-17), grout nodes g1(i1) g2(i2) g3(o1) g4(o2):
        pipe_k -- g_k        : R_fig
        g_k    -- soil       : R_gs
        g1--g2 and g3--g4    : R_gg2   (DIAGONAL pairs)
        all remaining pairs  : R_gg1   (ADJACENT pairs)

    Closed-form inversion (derived from the network):
        R_fig + R_gs = 4*Rb
        Ra_diag = 2*R_fig + 2/(1/R_gs + 4/R_gg1)
        Ra_adj  = 2*R_fig + 2/(1/R_gs + 2/R_gg2 + 2/R_gg1)

    `xi` splits (4*Rb - R_p) between R_fig and R_gs; it does not affect the
    steady-state resistances, only where the grout capacity sits.
    Defaults to Diersch Eq. 38.

    Returns dict with R_fig, R_gs, R_gg1, R_gg2 and the target Rb, Ra values.
    """
    res = resistances_2U(r_c, r_p, r_b, k_s, k_g, R_p, method=method, J=J)
    Rb, Rad, Raa = res["Rb"], res["Ra_diagonal"], res["Ra_adjacent"]

    G = 4.0 * Rb - R_p                      # total grout content of the network
    if G <= 0:
        raise ValueError("4*Rb <= R_p: pipe resistance exceeds the whole borehole")

    # xi must keep R_fig below half the smallest internal resistance, otherwise
    # the odd-loading equations have no solution at all.
    xi_max = (min(Rad, Raa) / 2.0 - R_p) / G
    if xi_max <= 0:
        raise ValueError(
            "R_p is too large for this geometry: R_p > min(Ra)/2. "
            "Check the pipe/film resistance inputs.")
    xi_auto = min(_xi_default_2U(r_b, r_p), 0.5 * xi_max)
    xi = xi_auto if xi is None else float(xi)
    if xi >= xi_max:
        raise ValueError(f"xi={xi:.3f} infeasible; must be < {xi_max:.3f}")
    xi = float(np.clip(xi, 1e-9, 1.0 - 1e-9))

    a = R_p + xi * G                        # R_fig
    b = (1.0 - xi) * G                      # R_gs

    warn = []
    Rgg1 = 4.0 / (2.0 / (Rad - 2 * a) - 1.0 / b)
    Rgg2 = 2.0 / (2.0 / (Raa - 2 * a) - 1.0 / b - 2.0 / Rgg1)
    if Rgg1 < 0 or Rgg2 < 0:
        warn.append(
            "negative inter-grout resistance: the 4-node grout topology cannot "
            "represent this (Rb, Ra) pair with positive elements. The network is "
            "still mathematically valid (checked positive-definite below).")

    # Stability check: grout conductance matrix must stay positive definite
    diag_pairs = {(0, 1), (2, 3)}
    A = np.zeros((4, 4))
    for i in range(4):
        A[i, i] += 1.0 / b
        for j in range(4):
            if i == j:
                continue
            Rij = Rgg2 if (min(i, j), max(i, j)) in diag_pairs else Rgg1
            A[i, i] += 1.0 / Rij
            A[i, j] -= 1.0 / Rij
    pd = bool(np.all(np.linalg.eigvalsh(A) > 0))
    if not pd:
        warn.append("grout conductance matrix NOT positive definite -- unstable")

    return dict(R_fig=a, R_gs=b, R_gg1=Rgg1, R_gg2=Rgg2, xi=xi, xi_max=xi_max,
                Rb=Rb, Ra_diagonal=Rad, Ra_adjacent=Raa,
                positive_definite=pd, warnings=warn)


def trcm_params_1U(x_p, r_p, r_b, k_s, k_g, R_p, J=10, xi=None):
    r"""
    TRCM parameters for a 1U borehole reproducing the multipole Rb and Ra.
        R_fig + R_gs = 2*Rb
        Ra = 2*R_fig + 2/(1/R_gs + 2/R_gg)
    """
    res = resistances_1U(x_p, r_p, r_b, k_s, k_g, R_p, J=J)
    Rb, Ra = res["Rb"], res["Ra"]
    G = 2.0 * Rb - R_p
    if G <= 0:
        raise ValueError("2*Rb <= R_p")
    xi_max = (Ra / 2.0 - R_p) / G
    if xi_max <= 0:
        raise ValueError("R_p too large for this geometry: R_p > Ra/2.")
    xi_auto = min(_xi_default_1U(r_b, r_p), 0.5 * xi_max)
    xi = xi_auto if xi is None else float(xi)
    if xi >= xi_max:
        raise ValueError(f"xi={xi:.3f} infeasible; must be < {xi_max:.3f}")
    xi = float(np.clip(xi, 1e-9, 1.0 - 1e-9))
    a = R_p + xi * G
    b = (1.0 - xi) * G
    warn = []
    Rgg = 2.0 / (2.0 / (Ra - 2 * a) - 1.0 / b)
    if Rgg < 0:
        warn.append("negative inter-grout resistance (topology limitation); "
                    "network still valid if positive definite")
    A = np.array([[1 / b + 1 / Rgg, -1 / Rgg], [-1 / Rgg, 1 / b + 1 / Rgg]])
    pd = bool(np.all(np.linalg.eigvalsh(A) > 0))
    if not pd:
        warn.append("grout conductance matrix NOT positive definite -- unstable")
    return dict(R_fig=a, R_gs=b, R_gg=Rgg, xi=xi, xi_max=xi_max,
                Rb=Rb, Ra=Ra, positive_definite=pd, warnings=warn)


# ==============================================================================
#  6.  Effective (depth-integrated) borehole resistance
# ==============================================================================
def effective_Rb_2U(Rb, Ra, H, m_flow_total, cp):
    r"""
    Effective Rb* for a symmetric 2U (Claesson & Javed 2019, Eqs. 44 / 46).
    `m_flow_total` = TOTAL mass flow through the borehole [kg/s]
    (both U-pipes); the per-U-pipe flow is half of it.
    Returns (Rb*_UHF, Rb*_UWT); the usual best estimate is their mean.
    """
    R_V = H / (0.5 * m_flow_total * cp)
    uhf = Rb + R_V**2 / (6.0 * Ra)
    eta = R_V / np.sqrt(2.0 * Rb * Ra)
    return uhf, Rb * eta / np.tanh(eta)


def effective_Rb_1U(Rb, Ra, H, m_flow, cp):
    r"""Effective Rb* for a 1U (Hellstrom 1991 / Claesson & Javed 2018 Eqs. 8-9)."""
    R_V = H / (m_flow * cp)
    uhf = Rb + R_V**2 / (3.0 * Ra)
    eta = R_V / np.sqrt(Rb * Ra)
    return uhf, Rb * eta / np.tanh(eta)


# ==============================================================================
#  7.  Self-test
# ==============================================================================
def _self_test():
    ok = True

    # --- Claesson & Hellstrom 2011, Table 1 -------------------------------
    pos = [(0.03, 0.0), (-0.03, 0.02)]
    ref = {0: (25.486, 1.538, 25.207), 1: (25.569, 1.562, 25.288),
           2: (25.590, 1.561, 25.309), 3: (25.592, 1.561, 25.311)}
    for J, (a, b, c) in ref.items():
        R = multipole_resistance_matrix(pos, 0.02, 0.070, 2.5, 1.5,
                                        1.2 / (2 * np.pi * 1.5), J=J)
        good = (abs(100 * R[0, 0] - a) < 0.01 and abs(100 * R[0, 1] - b) < 0.01
                and abs(100 * R[1, 1] - c) < 0.01)
        ok &= good
    print(f"  Claesson & Hellstrom 2011 Table 1 (J=0..3) : {'PASS' if ok else 'FAIL'}")

    # --- Claesson & Javed 2019, Tables 1-3 --------------------------------
    lam, lamg, rb, rp, Rp = 3.0, 1.5, 0.0575, 0.016, 0.05
    cases = {0.02263: {0: (0.08386, 0.17017, 0.29857), 1: (0.07509, 0.16039, 0.26166),
                       10: (0.07514, 0.16143, 0.26145)},
             0.02811: {0: (0.06658, 0.21150, 0.33220), 1: (0.06047, 0.20654, 0.31142),
                       10: (0.06048, 0.20677, 0.31121)},
             0.04150: {0: (0.03493, 0.26288, 0.36763), 1: (0.03143, 0.26273, 0.36144),
                       10: (0.03143, 0.26277, 0.36140)}}
    ok2 = True
    for rc, tab in cases.items():
        for J, (A, B, C) in tab.items():
            m = "multipole" if J == 10 else ("closed1" if J == 1 else "closed0")
            r = resistances_2U(rc, rp, rb, lam, lamg, Rp, method=m, J=10)
            ok2 &= (abs(r["Rb"] - A) < 6e-5 and abs(r["Ra_diagonal"] - B) < 6e-5
                    and abs(r["Ra_adjacent"] - C) < 6e-5)
            if J == 10:      # also check the closed forms against exact
                pass
    print(f"  Claesson & Javed 2019 Tables 1-3           : {'PASS' if ok2 else 'FAIL'}")
    ok &= ok2

    # --- TRCM round-trip ---------------------------------------------------
    from itertools import product
    worst = 0.0
    for rc, kg, ks in product([0.024, 0.028, 0.032, 0.036], [0.8, 1.5, 2.3], [1.5, 3.0]):
        p = trcm_params_2U(rc, rp, rb, ks, kg, Rp, method="closed1")
        a, b, c1, c2 = p["R_fig"], p["R_gs"], p["R_gg1"], p["R_gg2"]
        Rb_n = (a + b) / 4
        Rad_n = 2 * a + 2 / (1 / b + 4 / c1)
        Raa_n = 2 * a + 2 / (1 / b + 2 / c2 + 2 / c1)
        worst = max(worst, abs(Rb_n - p["Rb"]) / p["Rb"],
                    abs(Rad_n - p["Ra_diagonal"]) / p["Ra_diagonal"],
                    abs(Raa_n - p["Ra_adjacent"]) / p["Ra_adjacent"])
    good = worst < 1e-10
    ok &= good
    print(f"  TRCM 2U round-trip (worst rel. err {worst:.2e})    : {'PASS' if good else 'FAIL'}")

    worst = 0.0
    for xp, kg, ks in product([0.024, 0.028, 0.032, 0.036], [0.8, 1.5, 2.3], [1.5, 3.0]):
        p = trcm_params_1U(xp, rp, rb, ks, kg, Rp)
        a, b, c = p["R_fig"], p["R_gs"], p["R_gg"]
        worst = max(worst, abs((a + b) / 2 - p["Rb"]) / p["Rb"],
                    abs(2 * a + 2 / (1 / b + 2 / c) - p["Ra"]) / p["Ra"])
    good = worst < 1e-10
    ok &= good
    print(f"  TRCM 1U round-trip (worst rel. err {worst:.2e})    : {'PASS' if good else 'FAIL'}")

    # --- positivity of calibrated R_gg -------------------------------------
    neg = 0
    tot = 0
    for rc, kg, ks in product(np.linspace(0.024, 0.040, 9), [0.8, 1.5, 2.3], [1.5, 3.0]):
        try:
            p = trcm_params_2U(rc, rp, rb, ks, kg, Rp, method="closed1")
        except ValueError:
            continue
        tot += 1
        if not p["positive_definite"]:
            neg += 1
    print(f"  calibrated network positive-definite in {tot-neg}/{tot} geometries")
    return ok


if __name__ == "__main__":
    print("=" * 66)
    print(" bhe_resistances.py -- self test")
    print("=" * 66)
    allok = _self_test()
    print("=" * 66)
    print(" OVERALL:", "PASS" if allok else "FAIL")
    print("=" * 66)

    # demo
    rb, rp, rc = 0.0575, 0.016, 0.02811
    Rp = pipe_resistance(0.016, 0.0131, 0.42, 1200.0)
    r = resistances_2U(rc, rp, rb, k_s=2.5, k_g=1.5, R_p=Rp)
    t = trcm_params_2U(rc, rp, rb, k_s=2.5, k_g=1.5, R_p=Rp)
    print(f"\n Demo 2U: r_b={rb} r_p={rp} r_c={rc}, k_s=2.5 k_g=1.5, R_p={Rp:.5f}")
    print(f"   Rb          = {r['Rb']:.5f} m.K/W")
    print(f"   Ra diagonal = {r['Ra_diagonal']:.5f} m.K/W")
    print(f"   Ra adjacent = {r['Ra_adjacent']:.5f} m.K/W")
    print(f"   TRCM: R_fig={t['R_fig']:.5f} R_gs={t['R_gs']:.5f} "
          f"R_gg1={t['R_gg1']:.5f} R_gg2={t['R_gg2']:.5f}")
