# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
ground_profile.py -- the undisturbed ground temperature of a layered subsurface.

planning tool (the soil and flow batch): the geothermal heat flux q_GEO crosses
every layer, so the temperature rises in layer i with its own gradient
g_i = q_GEO / lambda_i,

    T_g(z) = T0 + g_1 z + sum_k dg_k (z - z_k)_+ ,      dg_k = g_{k+1} - g_k,

z_k the bottom of layer k (k < n); the last layer continues below the table.
Before, the core used one gradient q_GEO / lambda(L) of the soil averaged down
to the length, T_g(z) = T0 + g z.

The profile reaches the core as the flat key ``geothermal_profile``: rows
``[[bottom_m, g_i], ...]`` in depth order (``backend.models.soil_profile.
geothermal_profile``).  ``parse_profile`` turns them into (g_1, z_k, dg_k) with
only the steps dg_k != 0; it gives None when there is nothing to step (no rows,
one gradient), and the core then keeps its linear code bit for bit.

The ground term of the fluid temperature (``BHEFieldSolver._Psi_ground``) needs
the moments of T_g against the two exponential modes of the BHE solution,

    U(L)   = int_0^L exp(M (L - z)) T_g(z) dz,
    U(L)   = T0 L phi1(ML) + g_1 L^2 phi2(ML) + sum_{z_k < L} dg_k w_k^2 phi2(M w_k),
    U'(L)  = T0 e^{ML}     + g_1 L phi1(ML)   + sum_{z_k < L} dg_k w_k phi1(M w_k)
           = T_g(L) + M U,
    U''(L) = (T0 M + g_1) e^{ML}              + sum_{z_k < L} dg_k e^{M w_k},

w_k = L - z_k, phi1(x) = (e^x - 1)/x, phi2(x) = (e^x - 1 - x)/x^2 (the
cancellation-free ``BHEFieldSolver._phi_functions``).  Each step term is
w^2 phi2(M w) = int_0^w e^{M(w - s)} s ds, so U is continuous with its first
derivative across a layer bottom (U'' jumps by dg_k there): Psi_ground is C^1
in L.  ``ground_moments`` returns (U, U', U'').
"""
from __future__ import annotations

from typing import Optional

import numpy as np

__all__ = ["parse_profile", "ground_temperature", "ground_moments"]


def parse_profile(rows) -> Optional[tuple]:
    """(g_1, z_k, dg_k) of the profile rows ``[[bottom_m, gradient_K_per_m], ...]``.

    z_k (array) are the bottoms of the layers whose gradient differs from the next
    layer's, dg_k (array, all != 0) those differences; g_1 is the top layer's
    gradient.  The rows are taken in depth order.  None for None, no rows or one
    gradient (then T0 + g z of the flat gradient is exact)."""
    if rows is None:
        return None
    rows = [(float(b), float(g)) for b, g in rows]
    if not rows:
        return None
    rows.sort(key=lambda r: r[0])
    g1 = rows[0][1]
    z = np.array([b for b, _g in rows[:-1]], float)
    dg = np.diff(np.array([g for _b, g in rows], float))
    keep = dg != 0.0
    if not np.any(keep):
        return None
    return g1, z[keep], dg[keep]


def _parsed_of(rows):
    """``rows`` as (g_1, z_k, dg_k): profile rows are parsed, a parsed tuple is kept."""
    if (isinstance(rows, tuple) and len(rows) == 3
            and isinstance(rows[1], np.ndarray) and isinstance(rows[2], np.ndarray)):
        return rows
    return parse_profile(rows)


def ground_temperature(T0, gradient, rows, z):
    """The undisturbed ground temperature at depth z [m] (scalar or array), in the
    unit of T0: ``T0 + gradient * z`` without a profile (``rows`` None, empty or
    one gradient), else ``T0 + g_1 z + sum_k dg_k (z - z_k)_+``.  ``rows``: the
    profile rows of ``geothermal_profile`` or a ``parse_profile`` result."""
    parsed = _parsed_of(rows)
    if parsed is None:
        return T0 + gradient * z
    g1, zk, dg = parsed
    zz = np.asarray(z, float)
    out = T0 + g1 * zz
    for k, d in zip(zk, dg):
        out = out + d * np.maximum(zz - k, 0.0)
    return out[()] if isinstance(out, np.ndarray) else out


def _phi_default(x):
    from optigeos_v2.src.FLS_classes import BHEFieldSolver

    return BHEFieldSolver._phi_functions(None, x)


def ground_moments(T0, parsed, L, M, phi=None) -> tuple:
    """(U, U', U'') of the module docstring for one mode M at length L (scalars or
    arrays of L).  ``parsed``: a ``parse_profile`` result (not None); ``phi``:
    ``BHEFieldSolver._phi_functions`` (x -> (phi1(x), phi2(x)))."""
    phi = _phi_default if phi is None else phi
    g1, zk, dg = parsed
    ML = M * L
    phi1, phi2 = phi(ML)
    e_ML = np.exp(ML)
    U = T0 * L * phi1 + g1 * L ** 2 * phi2
    dU = T0 * e_ML + g1 * L * phi1
    ddU = (T0 * M + g1) * e_ML
    Larr = np.asarray(L, float)
    for k, d in zip(zk, dg):
        below = Larr > k
        if not np.any(below):
            continue
        w = np.where(below, Larr - k, 0.0)
        f1, f2 = phi(M * w)
        U = U + d * w ** 2 * f2
        dU = dU + d * w * f1
        ddU = ddU + np.where(below, d * np.exp(M * w), 0.0)
    if Larr.ndim == 0:
        return float(U), float(dU), float(ddU)
    return U, dU, ddU
