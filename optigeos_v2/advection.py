# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
advection.py -- overflow-free factors of the moving line source (MFLS) with
groundwater advection.

planning tool (batch P1; PE-09, PE-03, V-26). The kernels multiplied three
separately computed factors,

    D(t)    = exp(-|v|^2 t / 4 alpha)                    decay
    S       = 2 cosh(v.d / 2 alpha)   or   exp(v.d / 2 alpha)   direction
    R(r, t) = exp(-r^2 / 4 alpha t) / t                  radial

with d = p_i - p_j (a borehole pair) or d = x - p (sensor or map point minus
borehole), r = |d|, v the advection velocity vector [m/s], alpha the thermal
diffusivity [m2/s] and t the lag [s]. The product is bounded, but S overflows
once |v.d| / 2 alpha > 709.78 (for alpha = 9.3e-7 m2/s: v >= 1.3e-5 m/s for a
field 100 m long in the flow direction), and inf * 0 then gives NaN: the GA
table of the system design (PE-09 "re-derived GA table does not match"), the
non-finite T / soil_u of the length search (PE-03) and the NaN results (V-26).

The functions below evaluate the same products in one exponential each. These
are exact algebraic identities, not approximations:

    pair term   D 2cosh(v.d / 2 alpha) R(d, t)
                    = [exp(-|d - v t|^2 / 4 alpha t) + exp(-|d + v t|^2 / 4 alpha t)] / t
    self term   R(r_b, t) D(t) = exp(-(r_b^2 + |v|^2 t^2) / 4 alpha t) / t
    sensor term exp(v.d / 2 alpha) R(r, t) D(t)
                    = exp((v.d - |v| r) / 2 alpha) * exp(-(r - |v| t)^2 / 4 alpha t) / t
                  (the first factor is <= 1 because v.d <= |v| r; the second
                  depends on r only, so a radial table by r stays possible)
    derivative  D d(S R)/dp_i = -E+ (d - v t) / (2 alpha t) - E- (d + v t) / (2 alpha t),
                  E+- = exp(-|d -+ v t|^2 / 4 alpha t) / t

Every exponent is <= 0 (the self term and the radial factor) or the sum is a
sum of such terms, so nothing can overflow; underflow to 0 is the correct
limit. Verified against the product form in
test/checks/groundwater_numerics_check.py (part 'formula').

numpy only: this module must not import the backend or the GUI.
"""
import numpy as np

__all__ = ["PAIR_CHUNK", "pair_terms", "decayed_self", "decayed_pair_sum",
           "pair_gradient", "one_sided", "decayed_radial", "scaled_radial",
           "shift_factor"]

#: pairs per chunk: the (K, chunk) temporaries stay no larger than the
#: (K, Nb, Nb) tensors of the former product form.
PAIR_CHUNK = 4096

#: radii per chunk of `scaled_radial` (times len(tau) elements per temporary)
_RADIAL_ELEMENTS = 4 * 2 ** 20


def _vector(v):
    """The velocity as a float (2,) vector."""
    return np.asarray(v, dtype=float).reshape(2)


def _speed(v):
    """|v| of a (2,) vector or of a scalar speed."""
    return float(np.sqrt(np.sum(np.square(np.asarray(v, dtype=float)))))


def _gauss(gx, gy, a4t, t):
    """exp(-(gx^2 + gy^2) / a4t) / t, in place in one temporary."""
    e = gx * gx
    e += gy * gy
    e /= a4t
    np.negative(e, out=e)
    np.exp(e, out=e)
    e /= t
    return e


def pair_terms(pos, v, alpha, tau, chunk=PAIR_CHUNK):
    """
    Yields (E_plus, E_minus) per chunk of the i > j pairs of `pos` (Nb, 2),
    each of shape (K, p) for tau (K,):

        E_plus  = exp(-|d - v t|^2 / 4 alpha t) / t
        E_minus = exp(-|d + v t|^2 / 4 alpha t) / t,      d = pos[i] - pos[j]

    Identity: E_plus + E_minus = D(t) 2cosh(v.d / 2 alpha) R(|d|, t), and
    E_plus - E_minus = D(t) 2sinh(v.d / 2 alpha) R(|d|, t). The pairs come in the
    order of np.tril_indices(Nb, k=-1), `chunk` pairs at a time (the last chunk
    shorter).
    """
    pos = np.asarray(pos, dtype=float)
    v = _vector(v)
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    i, j = np.tril_indices(len(pos), k=-1)
    t = tau[:, None]
    a4t = 4.0 * alpha * t
    vxt, vyt = v[0] * t, v[1] * t
    chunk = max(1, int(chunk))
    for a in range(0, i.size, chunk):
        d = pos[i[a:a + chunk]] - pos[j[a:a + chunk]]     # p_i - p_j (i > j)
        dx, dy = d[None, :, 0], d[None, :, 1]
        yield (_gauss(dx - vxt, dy - vyt, a4t, t),
               _gauss(dx + vxt, dy + vyt, a4t, t))


def decayed_self(rb, v, alpha, tau):
    """
    The self term with the decay inside, (K,) for tau (K,):

        R(r_b, t) D(t) = exp(-(r_b^2 + |v|^2 t^2) / 4 alpha t) / t

    `v` is the velocity vector (or a scalar speed).
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    v2 = _speed(v) ** 2
    return np.exp(-(rb ** 2 + v2 * tau ** 2) / (4.0 * alpha * tau)) / tau


def decayed_pair_sum(pos, v, alpha, tau, chunk=PAIR_CHUNK):
    """
    The neighbour aggregate of the field kernel with the decay inside, (K,):

        D(t) R_nb(t) = (1/Nb) sum_{i>j} D(t) 2cosh(v.d_ij / 2 alpha) R(d_ij, t)
                     = (1/Nb) sum_{i>j} (E_plus + E_minus)

    the normalisation of the former `AxialFieldKernel._C_split` (each unordered
    pair once, divided by Nb). Zero for a single borehole.
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    pos = np.asarray(pos, dtype=float)
    nb = len(pos)
    out = np.zeros(tau.shape, dtype=float)
    if nb > 1:
        for ep, em in pair_terms(pos, v, alpha, tau, chunk=chunk):
            out += np.sum(ep + em, axis=1)
        out /= nb
    return out


def pair_gradient(pos, v, alpha, tau, chunk=PAIR_CHUNK):
    """
    d/dp_{i,c} of `decayed_pair_sum`, (K, Nb, 2):

        D d(S R)/dp_i = -E_plus (d - v t) / (2 alpha t) - E_minus (d + v t) / (2 alpha t)

    per pair d = p_i - p_j (i > j), added to borehole i with + and to borehole j
    with -, with the same 1/Nb. This is D(t) times the former
    `CoupledJacobian._dRn_table` (2sinh / 2cosh form).

    The pairs are taken in blocks of whole rows i of np.tril_indices (about
    `chunk` pairs, at least one row): the + side is one np.add.reduceat over the
    rows of the block, the - side one slice per row (pairs j = 0 .. i-1). The
    same sums as np.add.at, which was 2-3 times slower (150 boreholes: 7.8 s
    instead of 2.6 s per table).
    """
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    pos = np.asarray(pos, dtype=float)
    nb = len(pos)
    out = np.zeros((tau.size, nb, 2), dtype=float)
    if nb < 2:
        return out
    v = _vector(v)
    I, J = np.tril_indices(nb, k=-1)
    t = tau[:, None]
    a4t = 4.0 * alpha * t
    c2at = 2.0 * alpha * t
    vxt, vyt = v[0] * t, v[1] * t
    chunk = max(1, int(chunk))
    i = 1                                   # row 0 has no pair j < 0
    while i < nb:
        i1 = i + 1                          # rows [i, i1): (i1(i1-1) - i(i-1)) / 2 pairs
        while i1 < nb and (i1 * (i1 + 1) - i * (i - 1)) // 2 <= chunk:
            i1 += 1
        s0, s1 = i * (i - 1) // 2, i1 * (i1 - 1) // 2
        d = pos[I[s0:s1]] - pos[J[s0:s1]]  # p_i - p_j (i > j)
        dx, dy = d[None, :, 0], d[None, :, 1]
        gxm, gym = dx - vxt, dy - vyt       # d - v t
        gxp, gyp = dx + vxt, dy + vyt       # d + v t
        ep = _gauss(gxm, gym, a4t, t)
        em = _gauss(gxp, gyp, a4t, t)
        # gx = -(E+ (dx - vx t) + E- (dx + vx t)) / 2 alpha t, in place
        gxm *= ep
        gxp *= em
        gxm += gxp
        gxm /= c2at
        gx = np.negative(gxm, out=gxm)
        gym *= ep
        gyp *= em
        gym += gyp
        gym /= c2at
        gy = np.negative(gym, out=gym)
        rows = np.arange(i, i1)
        starts = rows * (rows - 1) // 2 - s0
        out[:, i:i1, 0] += np.add.reduceat(gx, starts, axis=1)
        out[:, i:i1, 1] += np.add.reduceat(gy, starts, axis=1)
        for r, st in zip(rows.tolist(), starts.tolist()):
            out[:, :r, 0] -= gx[:, st:st + r]          # d/dp_j = -d/dp_i
            out[:, :r, 1] -= gy[:, st:st + r]
        i = i1
    out /= nb
    return out


def one_sided(dvec, v, alpha, tau):
    """
    The directional source -> receiver term with the decay inside,
    (K,) + dvec.shape[:-1] for dvec (..., 2) = receiver - source and tau (K,):

        exp(-|d - v t|^2 / 4 alpha t) / t  =  exp(v.d / 2 alpha) R(|d|, t) D(t)

    (one half of a pair term: the pair term is one_sided(d) + one_sided(-d)).
    """
    d = np.asarray(dvec, dtype=float)
    v = _vector(v)
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    t = tau.reshape((tau.size,) + (1,) * (d.ndim - 1))
    gx = d[..., 0][None] - v[0] * t
    gy = d[..., 1][None] - v[1] * t
    return np.exp(-(gx ** 2 + gy ** 2) / (4.0 * alpha * t)) / t


def decayed_radial(r, v, alpha, tau):
    """
    The radial factor with the decay inside, r and tau broadcast against each
    other (numpy rules; e.g. r[..., None] with tau (K,)):

        exp(-(r - |v| t)^2 / 4 alpha t) / t  =  exp(|v| r / 2 alpha) R(r, t) D(t)

    Times `shift_factor` it is the sensor / map term exp(v.d / 2 alpha) R D.
    `v` is the velocity vector (or a scalar speed).
    """
    r = np.asarray(r, dtype=float)
    tau = np.asarray(tau, dtype=float)
    vm = _speed(v)
    return np.exp(-(r - vm * tau) ** 2 / (4.0 * alpha * tau)) / tau


def scaled_radial(r, v, alpha, tau, w):
    """
    The tabulated radial response with the decay inside, r.shape:

        sum_l w_l exp(-(r - |v| t_l)^2 / 4 alpha t_l) / t_l

    for tau (K,) and weights w (K,) (e.g. quadrature weights times a load
    convolution). Times `shift_factor` it equals sum_l w_l exp(v.d / 2 alpha)
    R(r, t_l) D(t_l), without the overflow of exp(v.d / 2 alpha). Evaluated in
    chunks of radii.
    """
    r = np.asarray(r, dtype=float)
    tau = np.atleast_1d(np.asarray(tau, dtype=float))
    w = np.asarray(w, dtype=float).reshape(tau.size)
    flat = r.reshape(-1)
    out = np.empty(flat.size, dtype=float)
    step = max(1, _RADIAL_ELEMENTS // max(1, tau.size))
    for a in range(0, flat.size, step):
        out[a:a + step] = decayed_radial(flat[a:a + step, None], v, alpha, tau[None, :]) @ w
    return out.reshape(r.shape)


def shift_factor(dvec, r, v, alpha):
    """
    The direction factor of the sensor / map term, dvec.shape[:-1]:

        exp((v.d - |v| r) / 2 alpha)  <=  1,      d = dvec (..., 2), r = |d| (...)

    (v.d <= |v| r; round-off above 0 is cut). Times `decayed_radial(r, ...)` it is
    exp(v.d / 2 alpha) R(r, t) D(t). Pass the r the radial factor uses.
    """
    d = np.asarray(dvec, dtype=float)
    r = np.asarray(r, dtype=float)
    v = _vector(v)
    vm = _speed(v)
    x = (d[..., 0] * v[0] + d[..., 1] * v[1] - vm * r) / (2.0 * alpha)
    return np.exp(np.minimum(x, 0.0))
