# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
step_kernel.py -- exact convolution of a piecewise-constant (hourly) load.

WHAT THIS FIXES
---------------
Section 8 of `axial_imposed/optigeos_axial_profile-2.pdf`. Every ground term in
optigeos is a convolution of the load against an impulse response `g`, and it
used to be discretised as

    Psi(t_n) = psi(L) * dt * sum_k q'(t_k) g(t_n - t_k),               Eq. (24)

i.e. `g` SAMPLED at the lags and multiplied by the step. For a constant load
that is a right-endpoint Riemann sum of `int_0^{t_n} g ds`, Eq. (25). It
under-counts, because `g` is decreasing over most of its range -- and badly at
short lag, because

    g(s) ~ (1/s) exp(-d^2 / 4 a s)

peaks at `t* = d^2/4a`, which for the self term (`d = r_b = 0.075 m`,
`a = 9.26e-7 m^2/s`) is **1519 s, inside the first hourly step**. The rectangle
rule misses the maximum entirely. Measured against a converged
`int_0^t g ds` on the shipped test case:

       hour        exact     rectangle    rel. error
          1   4.2953e-04    4.2217e-04         -1.7 %
          3   9.7858e-04    8.6901e-04        -11.2 %
         24   2.2383e-03    2.0531e-03         -8.3 %
       8760   5.8669e-03    5.6687e-03         -3.4 %
      26280   6.4005e-03    6.2022e-03         -3.1 %

THE EXACT FORM
--------------
Hourly demand is piecewise constant, so the convolution has no quadrature error
to make. With the step response `G(t) = int_0^t g(s) ds` and load increments
`dq'_k = q'_k - q'_{k-1}`, Abel summation gives Eq. (26):

    Psi(t_n) = psi(L) sum_k q'_k [G(t_n - t_{k-1}) - G(t_n - t_k)]
             = psi(L) sum_k dq'_k G(t_n - t_{k-1}).

optigeos uses the FIRST equality, which is the same identity read the other way
round: it is still a convolution of the load `q'` itself, with the sampled
kernel `g(t_j) dt` replaced by the exactly integrated one

    K_j = int_{t_{j-1}}^{t_j} g(s) ds = G(t_j) - G(t_{j-1}).           (*)

That matters for the size of the change. `dt * g(nodes)` and `K` are the same
array shape, entering the same `fftconvolve` against the same load, so the whole
adoption of Eq. (26) was one substitution at each kernel construction site --
`_Psi_self`, `_Psi_inter`, the soil maps, the coupled kernels and multipop --
with the convolution machinery, the monthly lumping and the derivative
structure untouched. It is still ONE FFT per term.

Derivatives come along for free: `d/dL` and `d/dpos` commute with the time
integral, so the derivative kernels are integrated over the same steps by the
same helper. Nothing in a Jacobian has to be re-derived.

HOW G IS OBTAINED
-----------------
There is no closed form -- `R`, `D` and `V(L, .)` are each non-trivial in time
and `V` is itself a depth integral. Section 9.2 of the note prescribes the
construction used here:

  1. a grid `S = {0} u logspace(t_lo, t_max) u T`, `T` the required node times,
     so the answer is READ OFF rather than interpolated (log spacing because the
     integrand is concentrated near `t*` and then decays over many decades);
  2. `g` on `S`, with `g(0) = 0` -- the integrand vanishes as `s -> 0+`, the
     exponential beating the `1/s`, so the lower endpoint contributes nothing
     and there is no singularity to handle;
  3. cumulative trapezoid;
  4. difference at the nodes, which is (*).

`n_fine` is the accuracy knob and converges at `O(h^2)`: on the shipped case the
cumulative response is off by 6.7e-5 relative at `n_fine = 500`, 7.0e-6 at 2000,
2.1e-6 at 4000 (the default) and 1.2e-7 at 20000 -- against the 3.2 % the
rectangle rule carried. The cost is one extra kernel evaluation on
`len(nodes) + n_fine` points, ~0.03 s for a 20-year hourly grid.

`t_lo` is the bottom of the log grid. Every `g` here carries a factor
`exp(-d^2/4 a s)` with `d` at least `r_b`, so the omitted head
`int_0^{t_lo} g ds` is zero to machine precision for any `t_lo` well below
`t* = d^2/4a` (1519 s for the self term, 675 s for the closest soil-map radial
bin at 0.05 m). Kernels evaluated at a much smaller `d` than that would need
`t_lo` lowered.

Eq. (26) is the only discretisation optigeos evaluates now; the pre-adoption
`rectangle` sampling (Eq. 24) is gone, along with the `run.conv_scheme` switch
that used to select it.
"""
import hashlib
import threading

import numpy as np

#: Points in the logarithmic part of the quadrature grid. O(h^2); see above.
DEFAULT_N_FINE = 4000

#: Bottom of the logarithmic grid [s]. See the docstring on when to lower it.
DEFAULT_T_LO = 1e-2

#: planning tool: length of the lumped inter-borehole block [h] (about one
#: month). `hrs_block` arguments are HOURS, as their name says; `block_steps`
#: turns them into steps of the node grid at every lumping site.
BLOCK_HOURS = 730


def block_steps(hrs_block, nodes):
    """
    planning tool: the steps of the uniform grid `nodes` in one lumped block of
    `hrs_block` HOURS -- `round(hrs_block h / dt)`, at least one.

    On the hourly grid this is `hrs_block` itself (730 -> 730), so hourly runs
    lump exactly as before; a 24-h grid lumps 30 steps, a monthly (730 h) grid
    one step (the inter term is then convolved at the step).
    """
    nodes = np.asarray(nodes, dtype=float)
    dt = float(nodes[1] - nodes[0]) if nodes.size > 1 else float(nodes[0])
    return max(1, int(round(float(hrs_block) * 3600.0 / dt)))


def uniform_step(nodes):
    """
    The step `dt` of a convolution node grid `nodes[j] = (j + 1) * dt`.

    Raises unless the grid really is uniform and really does start one step in
    -- both are assumptions of the impulse form this replaces, and getting them
    wrong would silently misalign the kernel against the load.
    """
    nodes = np.asarray(nodes, dtype=float)
    if nodes.ndim != 1 or nodes.size < 1:
        raise ValueError("nodes must be a non-empty 1-D array of times")
    dt = float(nodes[0])
    if dt <= 0.0:
        raise ValueError(f"nodes must start at one step dt > 0, got {dt}")
    if nodes.size > 1:
        d = np.diff(nodes)
        if not np.allclose(d, dt, rtol=1e-9, atol=0.0):
            raise ValueError("nodes must be uniformly spaced by nodes[0]")
    return dt


def step_edges(nodes):
    """
    `(lo, hi)` -- the endpoints of the step ending at each node.

    For callers that already hold a cumulative kernel and only need to know
    where to difference it (the axial / coupled / multipop kernel classes, whose
    `G` is assembled from marched flux increments rather than from a single
    `g`).
    """
    nodes = np.asarray(nodes, dtype=float)
    dt = uniform_step(nodes)
    return nodes - dt, nodes


def fine_grid(nodes, n_fine=None, t_lo=DEFAULT_T_LO):
    """
    `(fine, take)` -- the quadrature grid of Section 9.2 and the indices at
    which `nodes` sit inside it.

    `nodes` are members of `fine` exactly, so the step response is read off
    rather than interpolated.

    planning tool (2026-11-14): `fine` ends at `nodes[-1]`. The last point of
    the log grid, 10**log10(t_max), can round a few ulp ABOVE t_max (about
    half of all run lengths, 6 and 9 years among them); that point and its
    interval were never read by `step_kernel` (its cumulative sum is read at
    `take` only), but the transposed forms (`step_kernel_weights`, the
    separable soil of `multipop_soil`) give every interval a step and would
    index past the last.
    """
    nodes = np.asarray(nodes, dtype=float)
    uniform_step(nodes)
    n_fine = DEFAULT_N_FINE if n_fine is None else int(n_fine)
    t_max = float(nodes[-1])
    lo = min(float(t_lo), 0.5 * float(nodes[0]))
    fine = np.unique(np.concatenate((
        [0.0], np.logspace(np.log10(lo), np.log10(t_max), n_fine), nodes)))
    fine = fine[:np.searchsorted(fine, t_max, side="right")]
    return fine, np.searchsorted(fine, nodes)


#: planning tool: node grids whose quadrature grid `step_kernel` keeps (the
#: most recently used ones; see `_cached_fine_grid`).
FINE_GRID_CACHE_SIZE = 8

_fine_grid_cache = {}     # (size, first, last, n_fine, t_lo) -> (nodes, fine, take)
_fine_grid_lock = threading.Lock()


def _cached_fine_grid(nodes, n_fine=None, t_lo=DEFAULT_T_LO):
    """
    planning tool (2026-11-14): `fine_grid` for `step_kernel`, kept for the
    last `FINE_GRID_CACHE_SIZE` node grids.

    A run integrates many kernels on the same few node grids -- the hourly
    axis of every fluid kernel, the monthly blocks of every soil kernel --
    and building the grid (a log grid, a sort of `len(nodes) + n_fine` times
    and a search) took 0.1 ms on a 10-year monthly and 7 ms on a 10-year
    hourly grid, every time.  A hit needs the same nodes, bit for bit, and
    the same `n_fine` and `t_lo`, so the grid is exactly `fine_grid`'s.  The
    kept arrays are shared and read-only: `step_kernel` only reads them.
    """
    nodes = np.asarray(nodes, dtype=float)
    if nodes.ndim != 1 or nodes.size < 1:
        return fine_grid(nodes, n_fine=n_fine, t_lo=t_lo)    # raises
    n_fine = DEFAULT_N_FINE if n_fine is None else int(n_fine)
    key = (nodes.size, float(nodes[0]), float(nodes[-1]), n_fine, float(t_lo))
    with _fine_grid_lock:
        hit = _fine_grid_cache.pop(key, None)
        if hit is not None and np.array_equal(hit[0], nodes):
            _fine_grid_cache[key] = hit                     # now the most recent
            return hit[1], hit[2]
    fine, take = fine_grid(nodes, n_fine=n_fine, t_lo=t_lo)
    fine.setflags(write=False)
    take.setflags(write=False)
    with _fine_grid_lock:
        _fine_grid_cache[key] = (nodes.copy(), fine, take)
        while len(_fine_grid_cache) > FINE_GRID_CACHE_SIZE:
            del _fine_grid_cache[next(iter(_fine_grid_cache))]   # the least recent
    return fine, take


def step_kernel(g, nodes, n_fine=None, t_lo=DEFAULT_T_LO):
    r"""
    The discretised ground kernel for one convolution, Eq. (26):

        K[..., j] = int_{t_{j-1}}^{t_j} g(s) ds

    Returns the array that multiplies the load inside `fftconvolve`.

    Parameters
    ----------
    g : callable
        `g(tau)` for a 1-D array of POSITIVE lags, returning an array whose
        last axis is the lag axis. Leading axes (unique radii, segments, ...)
        are carried through untouched. It is never called at `tau = 0`.
    nodes : (N,) array
        The uniform convolution grid, `nodes[j] = (j + 1) * dt`.
    n_fine, t_lo :
        Quadrature grid; see the module docstring.
    """
    nodes = np.asarray(nodes, dtype=float)

    fine, take = _cached_fine_grid(nodes, n_fine=n_fine, t_lo=t_lo)
    pos = fine > 0.0
    y = np.zeros(np.shape(np.asarray(g(fine[pos][:1]), dtype=float))[:-1]
                 + (fine.size,))
    y[..., pos] = np.asarray(g(fine[pos]), dtype=float)   # g(0) = 0 by (28)

    cum = np.zeros_like(y)
    # planning tool: assigned, not `out=cum[..., 1:]` -- numpy 2.3 keeps a
    # reference to an `out=` array of cumsum, so every call leaked `cum`
    cum[..., 1:] = np.cumsum(0.5 * (y[..., 1:] + y[..., :-1]) * np.diff(fine),
                             axis=-1)
    return np.diff(cum[..., take], axis=-1, prepend=0.0)


def step_kernel_weights(nodes, weights, n_fine=None, t_lo=DEFAULT_T_LO):
    r"""
    planning tool (2026-11-14): `step_kernel` transposed -- `(tau, omega)` with

        step_kernel(g, nodes) @ weights == g(tau) @ omega

    for EVERY `g` (the same finite sum, summed in another order), `tau` the
    positive nodes of the quadrature grid (`fine_grid(nodes)[0][1:]`).

    `step_kernel` is linear in the samples `y_i = g(fine_i)`, `y_0 = 0`:
    the trapezoid, the cumulative sum and the difference at `take` make

        K[..., n] = sum_{l in step n} h_l / 2 * (y_l + y_{l+1}),

    `h_l = fine_{l+1} - fine_l`, interval l lying in the step n with
    `take[n-1] <= l < take[n]`. So `y_i` (i >= 1) enters the step of interval
    i-1 with `h_{i-1}/2` and the step of interval i with `h_i/2`:

        omega[i-1] = h_{i-1}/2 * weights[n(i-1)] + h_i/2 * weights[n(i)].

    A caller that contracts the step kernel with weights that do not depend
    on `g` (a convolution with the load read at a few times, say) can then
    evaluate any number of kernels `g` -- e.g. one per radius -- as a matrix
    product over the quadrature nodes, with no cumulative sum and no FFT.

    Parameters
    ----------
    nodes : (N,) array
        The uniform convolution grid, as for `step_kernel`.
    weights : (N, ...) array
        The weight of each step `K[..., n]`; trailing axes are carried.
    n_fine, t_lo :
        Quadrature grid; the same defaults as `step_kernel`.
    """
    nodes = np.asarray(nodes, dtype=float)
    weights = np.asarray(weights, dtype=float)
    fine, take = fine_grid(nodes, n_fine=n_fine, t_lo=t_lo)
    # the step of every interval [fine_l, fine_{l+1}]
    step = np.searchsorted(take, np.arange(fine.size - 1), side="right")
    half = (0.5 * np.diff(fine)).reshape((-1,) + (1,) * (weights.ndim - 1))
    omega = weights[step]                 # row l: interval l, for its right end y_{l+1}
    omega *= half
    # ... and interval l+1, for its left end: omega[l] += omega[l+1], in
    # ascending blocks (a block reads the next block's first row before that
    # block is updated; numpy copies only the small overlapping block)
    n_rows = omega.shape[0]
    for a in range(0, n_rows - 1, 4096):
        b = min(a + 4096, n_rows - 1)
        omega[a:b] += omega[a + 1:b + 1]
    return fine[1:], omega


# ---------------------------------------------------------------------------
#  planning tool (2026-11-15, speed-up D): convolution ROWS through adjoint
#  bases.  An optimizer reads a coupled model's outlet at a few hours only;
#  the map (lag table W) -> (load * step_kernel(g_W, nodes))[i] is linear and
#  does not depend on the design, so its transpose -- a basis Psi_i with the
#  shape of W -- is built once per hour and run, and every value and Jacobian
#  column at hour i is a dot product with it.
# ---------------------------------------------------------------------------
#: columns per `step_kernel_weights` call of `step_bases`: bounds the memory to
#: about 3 x 8 B x len(nodes) x 16 (84 MB on a 25-year hourly axis)
ROW_BASIS_CHUNK = 16


def lag_sum_adjoint(tau, omega, t_start, log_lags):
    r"""
    The transpose of the lagged log-interpolation sum with which the coupled
    kernels evaluate their impulse responses (`multipop_kernel._eval_lag_sum`,
    `axial_kernel.impulse_response`, `coupled_gradient._assemble_g`),

        g_W(t) = sum_m 1[t > t_start[m]] np.interp(log(t - t_start[m]),
                                                   log_lags, W[m]),

    i.e. ``Psi (ncol, M, K)`` with

        omega[:, c] @ g_W(tau) == sum(Psi[c] * W)

    for EVERY table W (M, K) (the same finite sum in another order).
    ``tau`` ascending and positive (the quadrature nodes of
    `step_kernel_weights`), ``omega (len(tau), ncol)``, ``t_start (M,)``,
    ``log_lags (K,)`` ascending.  Per level m the lags `tau - t_start[m] > 0`
    are placed between their two `log_lags` neighbours as `np.interp` does
    (clamped at both ends) and their weights summed per interval: the log, the
    search and the interpolation weights once per level for all columns.
    """
    tau = np.asarray(tau, dtype=float)
    omega = np.asarray(omega, dtype=float)
    log_lags = np.asarray(log_lags, dtype=float)
    K = log_lags.size
    out = np.zeros((omega.shape[1], len(t_start), K))
    for m, t0 in enumerate(np.asarray(t_start, dtype=float)):
        lo = int(np.searchsorted(tau, t0, side="right"))   # first lag > 0
        if lo >= tau.size:
            continue
        x = np.log(tau[lo:] - t0)
        j = np.searchsorted(log_lags, x, side="right") - 1
        jj = np.clip(j, 0, K - 2)
        t = (x - log_lags[jj]) / (log_lags[jj + 1] - log_lags[jj])
        t = np.where(j < 0, 0.0, np.where(j >= K - 1, 1.0, t))
        om = omega[lo:]
        # x ascends, so the nodes of one interval form a run: one sum per run
        start = np.flatnonzero(np.r_[True, jj[1:] != jj[:-1]])
        k = jj[start]
        out[:, m, k] += np.add.reduceat(om * (1.0 - t)[:, None], start, axis=0).T
        out[:, m, k + 1] += np.add.reduceat(om * t[:, None], start, axis=0).T
    return out


def step_bases(nodes, cols, t_start, log_lags, chunk=ROW_BASIS_CHUNK):
    r"""
    The adjoint bases of convolution rows: ``Psi (len(cols), M, K)`` with

        sum_j a_c[j] * step_kernel(g_W, nodes)[j] == sum(Psi[c] * W)

    for every table W (M, K), g_W as in `lag_sum_adjoint`.  ``cols`` is a list
    of ``(n_c, a_c)``: the weights a_c (n_c + 1,) of the steps 0..n_c (the later
    steps weigh 0) -- for the row i of a convolution `fftconvolve(load,
    K)[i]` they are the reversed load, ``(i, load[i::-1])``.

    `step_kernel_weights` turns the step weights of up to ``chunk`` columns
    into weights on the quadrature grid `fine_grid(nodes)` -- the grid
    `step_kernel` integrates on, so the bases reproduce it to round-off -- in
    one call; the weights after a chunk's last weighted node are exactly zero
    and left out.  An all-zero column (no load up to the row) gives a zero
    basis without computation.
    """
    nodes = np.asarray(nodes, dtype=float)
    out = np.zeros((len(cols), len(t_start), np.size(log_lags)))
    live = [c for c, (_n, a) in enumerate(cols) if np.any(a)]
    for a0 in range(0, len(live), int(chunk)):
        part = live[a0:a0 + int(chunk)]
        A = np.zeros((nodes.size, len(part)))
        for c, col in enumerate(part):
            n_c, a = cols[col]
            A[:int(n_c) + 1, c] = a
        tau, om = step_kernel_weights(nodes, A)
        del A
        n_last = max(int(cols[col][0]) for col in part)
        keep = int(np.searchsorted(tau, nodes[n_last], side="right"))
        out[part] = lag_sum_adjoint(tau[:keep], om[:keep], t_start, log_lags)
        del om
    return out


def interp_pairs(x, nodes):
    """``[(index, weight)]`` with which `np.interp(x, nodes, f)` reads ``f``
    (clamped at both ends; one pair at or beyond an end)."""
    nodes = np.asarray(nodes, dtype=float)
    if x <= nodes[0]:
        return [(0, 1.0)]
    if x >= nodes[-1]:
        return [(nodes.size - 1, 1.0)]
    j = int(np.searchsorted(nodes, x, side="right") - 1)
    t = (x - nodes[j]) / (nodes[j + 1] - nodes[j])
    return [(j, 1.0 - t), (j + 1, t)]


def block_means(load, hb, n_blocks):
    """The load averaged over blocks of ``hb`` steps, the last block padded
    with the last value -- as the coupled kernels lump their inter term."""
    load = np.asarray(load, dtype=float)
    pad = np.pad(load, (0, n_blocks * hb - load.size), "edge")
    return np.mean(pad.reshape(-1, hb), axis=1)


def bases_signature(hb, *arrays):
    """What row bases depend on besides their rows: the block length ``hb``
    (steps), the quadrature grid's defaults and ``arrays`` (time axis, lag
    grids, loads; a digest).  A cache of bases is valid while it is equal."""
    h = hashlib.blake2b(digest_size=20)
    for a in arrays:
        a = np.ascontiguousarray(a, dtype=float)
        h.update(np.int64(a.size).tobytes())
        h.update(a)
    return (int(hb), int(DEFAULT_N_FINE), float(DEFAULT_T_LO), h.hexdigest())
