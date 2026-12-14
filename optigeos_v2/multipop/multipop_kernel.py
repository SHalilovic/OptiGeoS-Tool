# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
multipop_kernel.py -- coupled axial-flux model for a field made of several
POPULATIONS of boreholes, grouped into one or more hydraulic SYSTEMS.

A *population* is a set of boreholes that are identical in every respect that
matters to the model: same active length L_p, same BHE type (same
BHEAnalyticalSolution and R^Delta), same hydraulic system.  Boreholes in one
population therefore share one depth profile q^p_s(t); boreholes in different
populations do not.

A *system* is one hydraulic circuit: one prescribed load history q_X(t), one
common inlet temperature (depression phi_in^X), equal flow across its
boreholes, and one energy balance.

This single engine covers both extensions of the coupled-1D work:

  * per-BHE length optimisation  -> P = N_b populations of ONE borehole each,
    all in a single system.  Unknowns per time level: N_b * n + 1.
  * two neighbouring systems     -> P = 2 populations (one per system), each
    with N_p boreholes.  Unknowns per time level: 2n + 2.

WHAT IS INHERITED UNCHANGED FROM THE COUPLED-1D MODEL
-----------------------------------------------------
The closure (Diersch Eq. 107 discretised on graded depth segments, plus the
Robin coupling q' = [phi_i + phi_o - 2 theta]/R^Delta in depression
variables), the finite-line-source ground operator with the advection shift
and decay kernels, the step-response march on a logarithmic grid, and the
output path: the profile increments are convolved with ANALYTIC kernels so
the hourly time resolution comes from the kernels, not from the march grid.
The self term is convolved hourly and the inter term monthly-lumped, exactly
as `_Psi_self` / `_Psi_inter`.

THE ONE GENERALISATION THAT MATTERS
-----------------------------------
With several populations the lateral collapse of the coupled-1D model
(one scalar aggregate R_nb) becomes a small MATRIX of aggregates

    Lambda^{pq}(tau) = delta_pq R(r_b,tau)
                     + (1/N_p) sum_{k in p} sum_{j in q, j != k}
                       S_kj R(r_kj, tau)

one per ordered population pair.  Lambda^{pq} != Lambda^{qp} in general (both
because N_p != N_q and because the advection shift S is one-sided across
populations).  Everything downstream -- the ground operator blocks, the
output kernels, the position sensitivities -- enters only through these
P*P scalar functions of lag, which is what keeps the machinery cheap.

For P = 1 the engine reduces to the coupled-1D model exactly; for P = N_b
populations of one borehole it is the laterally resolved (coupled-2D)
closure with heterogeneous segment geometry.

PER-PAIR SOIL (planning tool, the soil and flow batch)
-------------------------------------------------------
``ground["alpha"]`` and ``ground["ks"]`` may be (P, P) matrices instead of
scalars (row: the OBSERVING population p, column: the SOURCE population q).
Every kernel of the pair (p, q) then uses that pair's soil,

    R_pq(r,tau) = exp(-r^2/(4 alpha_pq tau))/tau,  D_pq = exp(-|v|^2 tau/(4 alpha_pq)),
    S_pq(k,j)   = exp(<x_k - x_j, v>/(2 alpha_pq)),  CD_pq = D_pq/(4 pi ks_pq),
    G^pq(tau)   = int_0^tau CD_pq Lambda^pq Zbar^pq,
    K_self[p]   = CD_pp R_pp(r_b,p) V^pp,  K_int[p,q] = CD_pq Lambda_int^pq V^pq,

(batch P1: D_pq now sits inside Lambda^pq and CD_pq = 1/(4 pi ks_pq); see
OVERFLOW-FREE ADVECTION below -- the products are unchanged)

with Zbar^pq and V^pq the depth integrals at alpha_pq; the diagonal of V^pp
is normalised with population p's own solver (built with its own soil through
``Population.params``).  The joint service gives each BHE system its own soil
on the diagonal blocks and the layers averaged down to the shallower system
between two systems; the constants are fixed during a solve, so the analytic
gradients keep their form (alpha_pq in d Lambda_int^pq / d x_k).  Scalars give
the former model bit for bit: every operation is the same, in the same order.

MANY POPULATIONS (planning tool, T3)
------------------------------------
Coupled 2D gives every borehole its own population (P = N_b), so the P*P
population pairs dominate the build and the design sensitivities:

* `_depth_tables` computes each distinct (L_p, L_q, alpha_pq, A/M values of p)
  block once and copies it to the equal pairs -- bit for bit the same tables
  (25 equal boreholes: 625 blocks -> 1, build 13 s -> 1.7 s);
* d Lambda^{pq}/d p_i is non-zero only in the row and the column of pop(i):
  `_dlambda_rowcol` keeps those two blocks (accumulated in the loop order of
  the dense `_dlambda_dpos`, so every entry is bit-equal; 4 MB instead of
  55 MB at 25 boreholes), `_dG_blocks` integrates only them, and
  `sensitivities` marches all design components at once (matrix right-hand
  sides).  The march sums in another order: round-off (outlet Jacobian 1.3e-15
  relative), sensitivities 32 s -> 3 s at 25 boreholes.  `_sensitivities_reference` is the
  former per-component march, kept as the reference of the checks
  (`test/checks/core_speed_check.py`).

Cancel points (`optigeos_v2.cancel.check`) in `build` and `march`.

OVERFLOW-FREE ADVECTION (planning tool, batch P1; PE-02, V-26)
---------------------------------------------------------------
The one-sided shift S_kj = exp(<x_k - x_j, v>/2 alpha) overflowed for
|v.d|/2 alpha > 709.78 (S3_multi_length at 3e-5 m/s: "array must not contain
infs or NaNs" in the march's lu_factor), and inf * 0 gave NaN.  The tables now
use the exact identities of `optigeos_v2.advection` with the decay D inside:

    Lambda_self^pp = R(r_b) D            = exp(-(r_b^2 + |v|^2 tau^2)/4 alpha tau)/tau
    S_kj R(d_kj) D                       = exp(-|d_kj - v tau|^2/4 alpha tau)/tau   (one_sided)
    d/dx_k [S_kj R(d_kj) D]              = -exp(-|d_kj - v tau|^2/4 alpha tau)/tau
                                            * (d_kj - v tau)/(2 alpha tau)

so CD[p, q] = 1/(4 pi ks_pq) (the decay is no longer applied a second time):
every product CD * Lambda, CD * dLambda and K_self, K_int is the former value
(round-off), and nothing can overflow.  A table that is still not finite
raises FloatingPointError("non-finite joint kernel table (v = ..., alpha =
..., largest pair distance ... m)") before the march.
"""
import numpy as np
from scipy.optimize import brentq
from scipy.special import erf

from optigeos_v2 import advection, cancel
from optigeos_v2.depth_integrals import (output_kernel, output_kernel_dL_obs,
                                         output_kernel_dL_src, wall_kernel,
                                         wall_kernel_dL_obs,
                                         wall_kernel_dL_src)
from optigeos_v2.step_kernel import (bases_signature, block_means, block_steps,
                                      interp_pairs, step_bases, step_kernel)

__all__ = ["segment_ratios_graded", "Population", "System",
           "MultiPopCoupledModel"]


def _value_key(value):
    """(dtype, shape, bytes) of `value` as an array: part of a memo key."""
    a = np.asarray(value)
    return (a.dtype.str, a.shape, a.tobytes())


# ---------------------------------------------------------------------------
#  Graded segmentation -- identical to axial_kernel.segment_ratios_graded
# ---------------------------------------------------------------------------
def segment_ratios_graded(n_seg, end_length_ratio=0.02):
    """Segment length FRACTIONS (sum to 1), short at the ends."""
    if n_seg == 1:
        return np.array([1.0])
    if n_seg == 2:
        return np.array([0.5, 0.5])
    e = float(end_length_ratio)
    half, odd = n_seg // 2, n_seg % 2

    def residual(qq):
        s = e * (qq ** half - 1.0) / (qq - 1.0)
        return 2.0 * s + (e * qq ** half if odd else 0.0) - 1.0

    qq = brentq(residual, 1.0 + 1e-12, 50.0)
    left = e * qq ** np.arange(half)
    parts = [left, np.array([e * qq ** half])] if odd else [left]
    r = np.concatenate(parts + [left[::-1]])
    return r / r.sum()


# ---------------------------------------------------------------------------
#  Finite line source depth kernel for a source spanning [d, d+H], and the
#  two partial derivatives needed when d and H scale with a length.
#
#  These are POINTWISE evaluations, kept for `multipop_soil`, which reads the
#  field at one sensor depth.  The depth INTEGRALS are closed form in
#  `optigeos_v2.depth_integrals` and no longer go through these.
# ---------------------------------------------------------------------------
def Z_seg(z, d, H, alpha, t):
    s = 2.0 * np.sqrt(alpha * t)
    return 0.5 * (erf((z - d) / s) - erf((z - d - H) / s)
                  + erf((z + d) / s) - erf((z + d + H) / s))


def _Z_exps(z, d, H, alpha, t):
    """exp(-a^2) for the four erf arguments a, plus 1/(sigma*sqrt(pi))."""
    s = 2.0 * np.sqrt(alpha * t)
    a = (z - d) / s
    b = (z - d - H) / s
    c = (z + d) / s
    e = (z + d + H) / s
    pref = 1.0 / (s * np.sqrt(np.pi))
    return pref, np.exp(-a * a), np.exp(-b * b), np.exp(-c * c), np.exp(-e * e)


def dZ_dd(z, d, H, alpha, t):
    pref, ea, eb, ec, ee = _Z_exps(z, d, H, alpha, t)
    return pref * (-ea + eb + ec - ee)


def dZ_dH(z, d, H, alpha, t):
    pref, ea, eb, ec, ee = _Z_exps(z, d, H, alpha, t)
    return pref * (eb - ee)


def dZ_dz(z, d, H, alpha, t):
    """d/dz of Z_seg(z, d, H, t) at fixed d, H -- the depth-argmax
    stationarity ingredient (theory_argmax_z_multisource.tex): this changes
    sign from + to - at the true argmax z*. Used by `multipop_soil.py`'s
    z_mode="argmax" (== `coupled_gradient._dZ_segment_dz`)."""
    pref, ea, eb, ec, ee = _Z_exps(z, d, H, alpha, t)
    return pref * (ea - eb + ec - ee)


# ---------------------------------------------------------------------------
class Population:
    """
    members : (n_members,) int indices into the model's global position array
    L       : active borehole length [m]
    sol     : BHEAnalyticalSolution for this population's BHE type
    RD1     : R^Delta_1 [m K / W] for this population's BHE type
    system  : index of the hydraulic system this population belongs to
    params  : planning tool (the soil and flow batch): the FLS parameters of
              this population's solver (its system's own soil, borehole and
              fluid values); None: the model's factory default
    """

    def __init__(self, members, L, sol, RD1, system=0, name=None, rb=None,
                 params=None):
        self.members = np.atleast_1d(np.asarray(members, int))
        self.L = float(L)
        self.sol = sol
        self.RD1 = float(RD1)
        self.system = int(system)
        self.name = name or f"pop{system}"
        self.N = self.members.size
        # planning tool: borehole radius of this population (None: the ground's rb)
        self.rb = None if rb is None else float(rb)
        self.params = params


class System:
    """
    load  : (Nt,) load history [W], positive = extraction (optigeos sign)
    C_f   : total fluid capacity rate of THIS system [W/K] (m_dot * c_p)
    N     : number of boreholes (filled in by the model)
    per_borehole_fluid : planning tool (2026-11-10). True (default): the fluid
        term of a borehole is its own load over its own capacity rate C_f / N
        (equal flow in every borehole), consistent with an analytical BHE
        solution built with the per-borehole flow.  False: the legacy term
        with the TOTAL C_f, N times too small -- only for reproducing the
        legacy flow conventions of `multipop_setup.ModelBuilder`.
    """

    def __init__(self, load, C_f, name="sys", per_borehole_fluid=True):
        self.load = np.asarray(load, float)
        self.C_f = float(C_f)
        self.name = name
        self.per_borehole_fluid = bool(per_borehole_fluid)

    def fluid_capacity_rate(self):
        """Capacity rate [W/K] in the fluid term: one borehole's (C_f / N)
        or, legacy, the whole system's C_f."""
        return self.C_f / self.N if self.per_borehole_fluid else self.C_f


# ---------------------------------------------------------------------------
class MultiPopCoupledModel:
    """
    Parameters
    ----------
    positions : (Nb, 2) all borehole positions of all systems
    pops      : list of Population
    systems   : list of System
    ground    : dict with alpha, ks, rb, advection_vector, T_surface, g_geo;
        ground: alpha, ks scalars or (P,P) population-pair matrices (planning
        tool, the soil and flow batch: row = observing population, column =
        source population; the diagonal is each population's own soil)
    pop_solver_factory : callable(sol) -> object exposing _psi_func(L),
        _Dpsi_func(L), _Psi_ground(L), _DPsi_ground(L)  (a BHEFieldSolver
        built with that population's BHEAnalyticalSolution); called as
        callable(sol, params) for a population with ``params``
    """

    def __init__(self, positions, pops, systems, ground, pop_solver_factory,
                 n_seg=8, end_length_ratio=0.02, t_max=None, n_times=40,
                 n_fine=400, n_quad_f=200):
        self.pos = np.asarray(positions, float)
        self.pops = list(pops)
        self.systems = list(systems)
        self.g = dict(ground)
        self.P = len(self.pops)
        self.S = len(self.systems)
        self.nb = self.pos.shape[0]
        self.n = int(n_seg)
        self.ratios = segment_ratios_graded(self.n, end_length_ratio)
        self.chat = np.concatenate(([0.0], np.cumsum(self.ratios)))  # (n+1,)
        self.zmid_frac = 0.5 * (self.chat[:-1] + self.chat[1:])      # (n,)
        self.t_max = float(t_max if t_max is not None else 20 * 8760 * 3600.0)
        self.times = np.logspace(np.log10(3600.0), np.log10(self.t_max),
                                 int(n_times))
        self._n_fine, self._n_quad_f = int(n_fine), int(n_quad_f)
        for p in self.pops:
            params = getattr(p, "params", None)
            p.solver = (pop_solver_factory(p.sol) if params is None
                        else pop_solver_factory(p.sol, params))
        # planning tool (the soil and flow batch): the soil of every population
        # pair, (P, P) floats (row = observing, column = source population)
        P = self.P
        self.alpha_pq = np.array(np.broadcast_to(
            np.asarray(self.g["alpha"], float), (P, P)), dtype=float)
        self.ks_pq = np.array(np.broadcast_to(
            np.asarray(self.g["ks"], float), (P, P)), dtype=float)
        for i, sy in enumerate(self.systems):
            sy.N = sum(p.N for p in self.pops if p.system == i)
            if sy.N == 0:
                raise ValueError(f"system {i} has no boreholes")
        self._built = False

    # -- geometry helpers ---------------------------------------------------
    def edges(self, p):
        return self.chat * self.pops[p].L                      # (n+1,)

    def H(self, p):
        return self.ratios * self.pops[p].L                    # (n,)

    def zmid(self, p):
        return self.zmid_frac * self.pops[p].L                 # (n,)

    def _rb(self, p):
        """Borehole radius of population p (planning tool: one per population)."""
        rb = self.pops[p].rb
        return self.g["rb"] if rb is None else rb

    # -- soil of the populations (planning tool, the soil and flow batch) ----
    def soil_of(self, p):
        """(alpha, ks) of population p's own soil (the diagonal pair)."""
        return float(self.alpha_pq[p, p]), float(self.ks_pq[p, p])

    def alpha_of_boreholes(self):
        """(Nb,) the own-soil diffusivity of each borehole's population."""
        out = np.empty(self.nb)
        for p, pop in enumerate(self.pops):
            out[pop.members] = self.alpha_pq[p, p]
        return out

    def _alpha(self, alpha):
        """``alpha`` or, for None, today's value: the scalar ground diffusivity
        (the first population's own soil for pair matrices)."""
        return self.alpha_pq[0, 0] if alpha is None else alpha

    # -- radial kernels -----------------------------------------------------
    def _R(self, r, tau, alpha=None):
        return (1.0 / tau) * np.exp(-np.asarray(r) ** 2
                                    / (4.0 * self._alpha(alpha) * tau))

    def _D(self, tau, alpha=None):
        v = self.g["advection_vector"]
        return np.exp(-float(np.dot(v, v)) * tau / (4.0 * self._alpha(alpha)))

    def _one_sided(self, dvec, tau, alpha=None):
        """planning tool (batch P1): the one-sided pair term seen BY i FROM j,
        dvec = p_i - p_j ((2,) or (m, 2)), with the decay inside:

            exp(<d, v>/2a) R(|d|, tau) D(tau) = exp(-|d - v tau|^2/4a tau)/tau

        (`advection.one_sided`; (K,) or (K, m)).  Replaces the former shift
        `_S` = exp(<d, v>/2a), which overflowed for |v.d|/2a > 709.78."""
        return advection.one_sided(dvec, self.g["advection_vector"],
                                   self._alpha(alpha), tau)

    def _self_term(self, p, tau):
        """planning tool (batch P1): R(r_b,p, tau) D(tau) of population p in its
        own soil, = exp(-(r_b^2 + |v|^2 tau^2)/4a tau)/tau (`advection.decayed_self`)."""
        return advection.decayed_self(self._rb(p), self.g["advection_vector"],
                                      self.alpha_pq[p, p], tau)

    def _nonfinite_text(self):
        """The developer text of a non-finite table (planning tool, batch P1):
        speed, diffusivity(ies) and the largest pair distance (the cause is
        the velocity times the field's extent along the flow)."""
        v = float(np.linalg.norm(np.asarray(self.g["advection_vector"], float)))
        a = np.unique(self.alpha_pq)
        alpha = (f"{a[0]:.3g}" if a.size == 1
                 else f"{a.min():.3g} to {a.max():.3g}")
        dmax = (float(np.max(np.linalg.norm(self.pos[:, None, :] - self.pos[None, :, :],
                                            axis=2))) if self.nb > 1 else 0.0)
        return (f"non-finite joint kernel table (v = {v:.3g} m/s, alpha = {alpha} m2/s, "
                f"largest pair distance {dmax:.1f} m)")

    # ------------------------------------------------------------------
    #  Lambda^{pq}(tau): the population-pair radial aggregates
    # ------------------------------------------------------------------
    def _lambda_tables(self, tau):
        """(P, P, K) aggregates, split into self / inter parts.

        planning tool (batch P1): with the decay inside (module docstring,
        OVERFLOW-FREE ADVECTION): Lam_self = R(r_b) D, Lam_int = (1/N_p)
        sum_{k in p} sum_{j in q, j != k} exp(-|x_k - x_j - v tau|^2/4a tau)/tau,
        the former S_kj R(d_kj) D; one `_one_sided` call per observing
        borehole k (all its sources j at once)."""
        P, K = self.P, tau.size
        Lam_self = np.zeros((P, P, K))
        Lam_int = np.zeros((P, P, K))
        for p in range(P):
            cancel.check()                 # planning tool (T3): a cancel point
            Lam_self[p, p] = self._self_term(p, tau)
            for q in range(P):
                a = self.alpha_pq[p, q]
                mp, mq = self.pops[p].members, self.pops[q].members
                acc = np.zeros(K)
                for k in mp:
                    src = mq[mq != k]
                    if src.size:
                        acc += np.sum(self._one_sided(self.pos[k] - self.pos[src], tau, a),
                                      axis=1)
                Lam_int[p, q] = acc / self.pops[p].N
        return Lam_self, Lam_int

    def _pop_index(self):
        """(Nb,) the population of every borehole (-1: none), cached."""
        po = self.__dict__.get("_pop_of")
        if po is None:
            po = np.full(self.nb, -1, dtype=int)
            for p, pop in enumerate(self.pops):
                po[pop.members] = p
            self._pop_of = po
        return po

    def _dlambda_rowcol(self, tau):
        """planning tool (T3): d Lambda^{pq}_inter / d p_i as the two blocks
        where it is non-zero, ``(row, col)``, each (Nb, P, 2, K):

            row[i, q] = d Lambda^{pop(i) q} / d p_i     (every q, the diagonal too)
            col[i, p] = d Lambda^{p pop(i)} / d p_i     (p != pop(i); col[i, pop(i)] = 0)

        The loops and the additions are those of the dense `_dlambda_dpos`
        (kept as the reference), in the same order, so every entry equals the
        dense one bit for bit; `_dLam_dense` scatters one component back.

        planning tool (batch P1): the pair term is `_one_sided` (the decay
        inside, CD = 1/(4 pi ks)): E (v/2a - d/2a tau) = -E (d - v tau)/2a tau,
        E = exp(-|d - v tau|^2/4a tau)/tau, the former S R times D."""
        P, K = self.P, tau.size
        v = np.asarray(self.g["advection_vector"], float)
        po = self._pop_index()
        row = np.zeros((self.nb, P, 2, K))
        col = np.zeros((self.nb, P, 2, K))
        for p in range(P):
            for q in range(P):
                alpha = self.alpha_pq[p, q]        # the pair's soil
                mp, mq = self.pops[p].members, self.pops[q].members
                for k in mp:
                    for j in mq:
                        if k == j:
                            continue
                        dvec = self.pos[k] - self.pos[j]
                        E = self._one_sided(dvec, tau, alpha)
                        # derivative wrt the OBSERVING borehole k (pop(k) = p)
                        term_k = E[None, :] * (
                            v[:, None] / (2.0 * alpha)
                            - dvec[:, None] / (2.0 * alpha * tau)[None, :])
                        row[k, q] += term_k / self.pops[p].N
                        # derivative wrt the SOURCE borehole j (pop(j) = q)
                        term_j = E[None, :] * (
                            -v[:, None] / (2.0 * alpha)
                            + dvec[:, None] / (2.0 * alpha * tau)[None, :])
                        if po[j] == p:
                            row[j, q] += term_j / self.pops[p].N
                        else:
                            col[j, p] += term_j / self.pops[p].N
        return row, col

    def _ensure_dlam_rowcol(self, components):
        """`_dLam_rowcol` (the blocks of `_dlambda_rowcol` at the model's tau,
        zero at tau <= 0) when a position component asks for it."""
        if any(c[0] == "pos" for c in components) and \
                not hasattr(self, "_dLam_rowcol"):
            row, col = self._dlambda_rowcol(np.maximum(self.tau, 1e-6))
            row[..., self.tau <= 0.0] = 0.0
            col[..., self.tau <= 0.0] = 0.0
            self._dLam_rowcol = (row, col)

    def _dLam_dense(self, i, c):
        """(P, P, K): d Lambda^{pq}_inter / d (p_i)_c as the dense table, i.e.
        the former ``_dLam_pos[:, :, i, c, :]`` bit for bit (planning tool, T3)."""
        self._ensure_dlam_rowcol([("pos", i, c)])
        row, col = self._dLam_rowcol
        out = np.zeros((self.P, self.P, row.shape[-1]))
        j = int(self._pop_index()[i])
        if j < 0:
            return out
        out[:, j] = col[i][:, c]
        out[j] = row[i][:, c]           # the diagonal block lives in `row`
        return out

    def _dlambda_dpos(self, tau):
        """d Lambda^{pq}_inter / d p_i  -> (P, P, Nb, 2, K).

        Only the inter part depends on the positions; the self part is
        R(r_b) and is position independent.

        planning tool (T3): the reference of `_dlambda_rowcol`, which the
        sensitivities use; not called by the model itself.  Batch P1: the
        decay inside (`_one_sided`), as `_dlambda_rowcol`."""
        P, K = self.P, tau.size
        v = np.asarray(self.g["advection_vector"], float)
        out = np.zeros((P, P, self.nb, 2, K))
        for p in range(P):
            for q in range(P):
                alpha = self.alpha_pq[p, q]        # the pair's soil
                mp, mq = self.pops[p].members, self.pops[q].members
                for k in mp:
                    for j in mq:
                        if k == j:
                            continue
                        dvec = self.pos[k] - self.pos[j]
                        E = self._one_sided(dvec, tau, alpha)
                        # derivative wrt the OBSERVING borehole k
                        term_k = E[None, :] * (
                            v[:, None] / (2.0 * alpha)
                            - dvec[:, None] / (2.0 * alpha * tau)[None, :])
                        out[p, q, k] += term_k / self.pops[p].N
                        # derivative wrt the SOURCE borehole j (signs flip)
                        term_j = E[None, :] * (
                            -v[:, None] / (2.0 * alpha)
                            + dvec[:, None] / (2.0 * alpha * tau)[None, :])
                        out[p, q, j] += term_j / self.pops[p].N
        return out

    # ------------------------------------------------------------------
    #  Depth coupling  Zbar^{pq}_{ss'}(tau)  and output kernels V^{pq}_{s'}
    # ------------------------------------------------------------------
    def _depth_tables(self, tau, want_grad=True):
        """
        Zbar[p][q] : (n, n, K)      observation segs of p, source segs of q
        dZbar_obs[p][q], dZbar_src[p][q] : d/dL_p and d/dL_q
        V[p][q]    : (n, K)         output kernel of p driven by sources of q
        dV_obs, dV_src : d/dL_p and d/dL_q

        Closed form throughout -- `optigeos_v2.depth_integrals`, derived in
        ../closed_form_depth_integrals.tex.  A block couples an OBSERVING
        borehole of length L_p to a SOURCE of length L_q, so the two edge sets
        are independent: the value (Prop. 1, 3) never needed them to share an
        L, and the derivative splits into the one-sided Props. 2a/2b and
        4a/4b.  For p == q the two halves sum to the single-length Props. 2
        and 4, which is what keeps this consistent with the coupled-1D
        Jacobian.

        planning tool (T3): a block depends only on (L_p, L_q, alpha_pq) and
        the A/M values of population p (and the model's tau and segment
        fractions), so every distinct block is computed once and copied to
        the equal pairs -- in coupled 2D all P*P blocks are equal.  The copies
        are bit for bit the computed values; the diagonal normalisation below
        is applied per population as before.
        """
        P, n, K = self.P, self.n, tau.size
        Zb = np.zeros((P, P, n, n, K))
        dZb_o = np.zeros((P, P, n, n, K))
        dZb_s = np.zeros((P, P, n, n, K))
        V = np.zeros((P, P, n, K))
        dV_o = np.zeros((P, P, n, K))
        dV_s = np.zeros((P, P, n, K))
        # key -> (p0, q0, raw V, dV_o, dV_s of that block): Zb, dZb_o and dZb_s are
        # copied from the block (p0, q0), the V parts from the raw copies (the
        # diagonal V blocks are normalised in place below)
        blocks = {}

        for p in range(P):
            cancel.check()                 # planning tool (T3): a cancel point
            Lp = self.pops[p].L
            e_p = self.edges(p)
            solver = self.pops[p].solver
            # the Eq.(112) weighting belongs to the OBSERVING borehole
            Am, Mm = solver._AM_vals(Lp)
            dAm = solver._DA_vals(Lp)
            observer = ((float(Lp),) + _value_key(Am) + _value_key(Mm)
                        + (_value_key(dAm) if want_grad else ()))
            for q in range(P):
                alpha = self.alpha_pq[p, q]       # planning tool: the pair's soil
                Lq = self.pops[q].L
                key = (float(alpha), float(Lq)) + observer
                hit = blocks.get(key)
                if hit is not None:
                    p0, q0, v_raw, dvo_raw, dvs_raw = hit
                    Zb[p, q] = Zb[p0, q0]
                    V[p, q] = v_raw
                    if want_grad:
                        dZb_o[p, q] = dZb_o[p0, q0]
                        dZb_s[p, q] = dZb_s[p0, q0]
                        dV_o[p, q] = dvo_raw
                        dV_s[p, q] = dvs_raw
                    continue
                e_q = self.edges(q)
                A = wall_kernel(e_p, alpha, tau, e_q)            # (K,n,n)
                Zb[p, q] = np.moveaxis(A, 0, -1)
                V[p, q] = output_kernel(e_q, Lp, Am, Mm, alpha, tau).T
                if want_grad:
                    dZb_o[p, q] = np.moveaxis(wall_kernel_dL_obs(
                        e_p, Lp, alpha, tau, e_q, A=A), 0, -1)
                    dZb_s[p, q] = np.moveaxis(wall_kernel_dL_src(
                        e_p, alpha, tau, e_q, Lq), 0, -1)
                    dV_o[p, q] = output_kernel_dL_obs(
                        e_q, Lp, Am, Mm, dAm, alpha, tau).T
                    dV_s[p, q] = output_kernel_dL_src(
                        e_q, Lq, Lp, Am, Mm, alpha, tau).T
                blocks[key] = (p, q, V[p, q].copy(), dV_o[p, q].copy(),
                               dV_s[p, q].copy())
            # ---- normalise the DIAGONAL block onto the closed form.
            # sum_s V^{pp}_s = V(L_p, tau) is Corollary 1 of the .tex, and
            # both sides are now closed form, so phi is 1 to round-off -- it
            # is kept as a live consistency check (and because `_V_kernel` is
            # an independent derivation), not as an error correction.  For
            # p != q there is no closed form to normalise onto: the identity
            # needs the source segments to tile the observation depth, which
            # they do not when L_p != L_q.
            V_an = np.asarray(self.pops[p].solver._V_kernel(Lp, tau), float)
            tot = V[p, p].sum(axis=0)
            ok = tot != 0.0
            phi = np.where(ok, V_an / np.where(ok, tot, 1.0), 1.0)
            if want_grad:
                DV_an = np.asarray(self.pops[p].solver._DV_kernel(Lp, tau),
                                   float)
                dV_raw = dV_o[p, p] + dV_s[p, p]
                dtot = dV_raw.sum(axis=0)
                dphi = np.where(ok, (DV_an - phi * dtot)
                                / np.where(ok, tot, 1.0), 0.0)
                # the full d/dL_p of the rescaled diagonal block is carried
                # in dV_o; dV_s of the diagonal is zeroed so that the
                # (j == p) + (j == q) assembly adds it exactly once
                dV_o[p, p] = dV_raw * phi[None, :] + V[p, p] * dphi[None, :]
                dV_s[p, p] = 0.0
            V[p, p] = V[p, p] * phi[None, :]
        return Zb, dZb_o, dZb_s, V, dV_o, dV_s

    # ------------------------------------------------------------------
    #  BHE operators of Diersch Eq. (107), per population
    # ------------------------------------------------------------------
    def _bhe_operators(self, p, want_grad=True):
        pop = self.pops[p]
        sol, L, n = pop.sol, pop.L, self.n
        edges, zmid = self.edges(p), self.zmid(p)
        nqf = self._n_quad_f

        def seg(fun, Dfun, z_obs, sp):
            lo, hi = edges[sp], min(edges[sp + 1], z_obs)
            if hi <= lo:
                return 0.0, 0.0
            x = np.linspace(lo, hi, nqf)
            val = float(np.trapezoid(fun(z_obs - x), x))
            dval = (val + float(np.trapezoid((z_obs - x) * Dfun(z_obs - x),
                                             x))) / L
            return val, dval

        A4 = np.zeros((n, n)); dA4 = np.zeros((n, n))
        A5 = np.zeros((n, n)); dA5 = np.zeros((n, n))
        for s in range(n):
            for sp in range(n):
                A4[s, sp], dA4[s, sp] = seg(sol.f4, sol.Df4, zmid[s], sp)
                A5[s, sp], dA5[s, sp] = seg(sol.f5, sol.Df5, zmid[s], sp)
        a4L = np.zeros(n); da4L = np.zeros(n)
        a5L = np.zeros(n); da5L = np.zeros(n)
        for sp in range(n):
            a4L[sp], da4L[sp] = seg(sol.f4, sol.Df4, L, sp)
            a5L[sp], da5L[sp] = seg(sol.f5, sol.Df5, L, sp)

        DW = float(sol.f3(L) - sol.f2(L))
        DWp = float(sol.Df3(L) - sol.Df2(L))
        f1L, f2L = float(sol.f1(L)), float(sol.f2(L))
        Df1L, Df2L = float(sol.Df1(L)), float(sol.Df2(L))

        a_in = (f1L + f2L) / DW
        b = (a4L + a5L) / DW
        wm = sol.f1(zmid) - sol.f2(zmid)
        wp = sol.f2(zmid) + sol.f3(zmid)
        M = np.outer(wp, b) + (A4 - A5) - 2.0 * np.eye(n)
        d = wm + a_in * wp
        out = dict(A4=A4, A5=A5, a_in=a_in, b=b, wm=wm, wp=wp, M=M, d=d)
        if want_grad:
            da_in = ((Df1L + Df2L) * DW - (f1L + f2L) * DWp) / DW ** 2
            db = ((da4L + da5L) * DW - (a4L + a5L) * DWp) / DW ** 2
            dwm = (sol.Df1(zmid) - sol.Df2(zmid)) * self.zmid_frac
            dwp = (sol.Df2(zmid) + sol.Df3(zmid)) * self.zmid_frac
            dM = np.outer(dwp, b) + np.outer(wp, db) + (dA4 - dA5)
            out.update(da_in=da_in, db=db, dM=dM,
                       dd=dwm + da_in * wp + a_in * dwp)
        return out

    # ------------------------------------------------------------------
    #  Build the kernel tables
    # ------------------------------------------------------------------
    def build(self, want_grad=True):
        n, P = self.n, self.P
        tau = np.unique(np.concatenate(
            ([0.0], np.logspace(-1, np.log10(self.t_max), self._n_fine))))
        self.tau = tau
        ts = np.maximum(tau, 1e-6)
        # planning tool (the soil and flow batch): CD[p, q] = D_pq/(4 pi ks_pq),
        # (P, P, K); one row per distinct soil (a read-only broadcast for one).
        # Batch P1: CD[p, q] = 1/(4 pi ks_pq) -- the decay D_pq is inside the
        # Lambda tables (module docstring, OVERFLOW-FREE ADVECTION)
        rows = {}
        for p in range(P):
            for q in range(P):
                key = (self.alpha_pq[p, q], self.ks_pq[p, q])
                if key not in rows:
                    cd = np.full(tau.size, 1.0 / (4.0 * np.pi * key[1]))
                    cd[tau <= 0.0] = 0.0
                    rows[key] = cd
        if len(rows) == 1:
            self.CD = np.broadcast_to(next(iter(rows.values())), (P, P, tau.size))
        else:
            self.CD = np.empty((P, P, tau.size))
            for p in range(P):
                for q in range(P):
                    self.CD[p, q] = rows[(self.alpha_pq[p, q], self.ks_pq[p, q])]

        Lam_s, Lam_i = self._lambda_tables(ts)
        for A in (Lam_s, Lam_i):
            A[:, :, tau <= 0.0] = 0.0
        # planning tool (batch P1): the one-exponential forms cannot overflow;
        # a non-finite table (e.g. a NaN position or velocity) stops here with a
        # message instead of reaching the march's lu_factor ("array must not
        # contain infs or NaNs")
        if not (np.isfinite(Lam_s).all() and np.isfinite(Lam_i).all()):
            raise FloatingPointError(self._nonfinite_text())
        self.Lam_self, self.Lam_int = Lam_s, Lam_i
        self.Lam = Lam_s + Lam_i

        Zb, dZo, dZs, V, dVo, dVs = self._depth_tables(ts, want_grad)
        for A in (Zb, dZo, dZs, V, dVo, dVs):
            A[..., tau <= 0.0] = 0.0
        self.Zb, self.dZb_o, self.dZb_s = Zb, dZo, dZs
        self.V, self.dV_o, self.dV_s = V, dVo, dVs

        ops = []
        for p in range(P):
            cancel.check()                 # planning tool (T3): a cancel point
            ops.append(self._bhe_operators(p, want_grad))
        self.ops = ops

        # cumulative ground operator on the tau grid, then at the march lags
        self.G_tau = self._cumtrapz(self.CD[:, :, None, None, :]
                                    * self.Lam[:, :, None, None, :] * Zb)
        if not np.isfinite(self.G_tau).all():          # planning tool (batch P1)
            raise FloatingPointError(self._nonfinite_text())
        M = self.times.size
        te = np.concatenate(([0.0], self.times))
        self.te = te
        lag_of = np.full((M, M), -1, dtype=int)
        lags = []
        # the lags of level m are the contiguous indices lag_of[m, 0] + mu
        # (`sensitivities` sums them per level with np.add.reduceat)
        for m in range(M):
            cancel.check()                 # planning tool (T3): a cancel point
            for mu in range(m + 1):
                lag_of[m, mu] = len(lags)
                lags.append(self.times[m] - te[mu])
        self.lag_of, self.lags = lag_of, np.asarray(lags)
        self.G_lag = self._interp(self.G_tau, self.lags)      # (P,P,n,n,nl)
        self._want_grad = want_grad
        self._built = True
        return self

    def _cumtrapz(self, y):
        """cumulative trapezoid along the LAST axis, over self.tau."""
        dt = np.diff(self.tau)
        out = np.zeros_like(y)
        out[..., 1:] = np.cumsum(0.5 * (y[..., 1:] + y[..., :-1]) * dt,
                                 axis=-1)
        return out

    def _interp_weights(self, x):
        """Linear-interpolation gather for `self.tau` -> x, cached.

        Every table interpolated onto the march lags shares one tau grid and
        one target, so the index/weight pair is computed once instead of per
        row -- `_interp` used to make one `np.interp` call per (p,q,s,s'),
        which at 25 populations is 22500 calls per design component.
        """
        key = (id(x), len(x))
        cache = self.__dict__.setdefault("_iw_cache", {})
        if key not in cache:
            tau = self.tau
            i = np.clip(np.searchsorted(tau, x, side="right") - 1,
                        0, tau.size - 2)
            w = (np.asarray(x, float) - tau[i]) / (tau[i + 1] - tau[i])
            # np.interp clamps outside the grid; reproduce that exactly
            w = np.clip(w, 0.0, 1.0)
            cache[key] = (i, w)
        return cache[key]

    def _interp(self, table, x):
        """interpolate a (..., K) table over self.tau onto the values x."""
        i, w = self._interp_weights(x)
        lo = table[..., i]
        return lo + (table[..., i + 1] - lo) * w

    # ------------------------------------------------------------------
    #  The marched step-response problem
    # ------------------------------------------------------------------
    def _index(self):
        n, P, S = self.n, self.P, self.S
        return P * n + S

    def _assemble(self, m):
        """system matrix A_m of the level-m solve (shared by state,
        sensitivity and adjoint systems)."""
        n, P, S = self.n, self.P, self.S
        Nx = self._index()
        A = np.zeros((Nx, Nx))
        Gm = self.G_lag[:, :, :, :, self.lag_of[m, m]]        # (P,P,n,n)
        for p in range(P):
            op = self.ops[p]
            rp = slice(p * n, (p + 1) * n)
            A[rp, rp] += self.pops[p].RD1 * np.eye(n)
            for q in range(P):
                cq = slice(q * n, (q + 1) * n)
                A[rp, cq] -= op["M"] @ Gm[p, q]
            A[rp, P * n + self.pops[p].system] = -op["d"]
        for p in range(P):
            X = self.pops[p].system
            A[P * n + X, p * n:(p + 1) * n] = self.pops[p].N * self.H(p)
        return A, Gm

    def march(self):
        """
        Solve the step-response march for every system driver.

        Returns dq[X][m, p, s]  (increments of the per-borehole specific
        load [W/m] of population p, for a unit step of system X's load) and
        phi[X][m, Y], pi[X][m, p] (per-borehole load share of population p).
        """
        from scipy.linalg import lu_factor, lu_solve
        if not self._built:
            self.build()
        n, P, S, M = self.n, self.P, self.S, self.times.size
        Nx = self._index()
        self.A_lu, self.Gm_cache = [], []
        for m in range(M):
            A, Gm = self._assemble(m)
            self.A_lu.append(lu_factor(A))
            self.Gm_cache.append(Gm)

        self.dq = np.zeros((S, M, P, n))
        self.phi = np.zeros((S, M, S))
        self.pi = np.zeros((S, M, P))
        self.theta = np.zeros((S, M, P, n))
        self.q_state = np.zeros((S, M, P, n))
        for X in range(S):
            q_prev = np.zeros((P, n))
            for m in range(M):
                cancel.check()             # planning tool (T3): a cancel point
                Gm = self.Gm_cache[m]
                th_hist = np.zeros((P, n))
                for mu in range(m):
                    Gl = self.G_lag[:, :, :, :, self.lag_of[m, mu]]
                    for p in range(P):
                        for q in range(P):
                            th_hist[p] += Gl[p, q] @ self.dq[X, mu, q]
                rhs = np.zeros(Nx)
                for p in range(P):
                    acc = th_hist[p].copy()
                    for q in range(P):
                        acc -= Gm[p, q] @ q_prev[q]
                    rhs[p * n:(p + 1) * n] = self.ops[p]["M"] @ acc
                rhs[P * n + X] = 1.0
                x = lu_solve(self.A_lu[m], rhs)
                q = x[:P * n].reshape(P, n)
                self.phi[X, m] = x[P * n:]
                self.dq[X, m] = q - q_prev
                self.q_state[X, m] = q
                for p in range(P):
                    th = th_hist[p].copy()
                    for qq in range(P):
                        th += Gm[p, qq] @ (q[qq] - q_prev[qq])
                    self.theta[X, m, p] = th
                    self.pi[X, m, p] = float(q[p] @ self.H(p))
                q_prev = q
        return self.dq

    # ------------------------------------------------------------------
    #  Output stage
    # ------------------------------------------------------------------
    def _output_kernel_tables(self):
        """K_self[p,s,K] and K_int[p,q,s,K] on the tau grid (lag kernels).
        planning tool (batch P1): CD = 1/(4 pi ks), so the self term carries
        its decay, R(r_b) D (`_self_term`), as Lam_int does."""
        ts = np.maximum(self.tau, 1e-6)
        K_self = np.stack([
            (self.CD[p, p] * np.where(self.tau <= 0.0, 0.0,
                                      self._self_term(p, ts)))[None, :]
            * self.V[p, p] for p in range(self.P)])           # (P,n,K)
        K_int = (self.CD[:, :, None, :]
                 * self.Lam_int[:, :, None, :] * self.V)      # (P,P,n,K)
        return K_self, K_int

    def _sys_weights(self, X):
        """w_p = (N_p/N_X) psi(L_p) for p in system X, else 0."""
        w = np.zeros(self.P)
        dw = np.zeros((self.P, self.P))          # dw[p, j] = d w_p / d L_j
        NX = self.systems[X].N
        for p in range(self.P):
            if self.pops[p].system != X:
                continue
            pop = self.pops[p]
            w[p] = (pop.N / NX) * pop.solver._psi_func(pop.L)
            dw[p, p] = (pop.N / NX) * pop.solver._Dpsi_func(pop.L)
        return w, dw

    def _eval_lag_sum(self, W, t_eval):
        """sum_m W[m](t - t_{m-1}) with log-lag interpolation, mirroring
        AxialFieldKernel.impulse_response."""
        th = np.asarray(t_eval, float)
        out = np.zeros_like(th)
        logtau = np.log(self.tau[1:])
        for m in range(self.times.size):
            lag = th - self.te[m]
            sel = lag > 0.0
            if not np.any(sel):
                continue
            out[sel] += np.interp(np.log(lag[sel]), logtau, W[m, 1:])
        return out

    def _pi_hourly(self, X, p, time_hourly):
        """quasi-steady per-borehole load share of population p, system X,
        interpolated in log-time from the march levels."""
        th = np.maximum(np.asarray(time_hourly, float), self.times[0])
        return np.interp(np.log(th), np.log(self.times), self.pi[X, :, p])

    def outlet(self, time_hourly, hrs_block=730):
        """T_out,sys for every system: (S, Nt) [K]."""
        return self._outlet_core(time_hourly, hrs_block, grad_components=None)[0]

    def _outlet_core(self, time_hourly, hrs_block, grad_components=None,
                     sens=None):
        """
        Value (and, if grad_components given, the Jacobian) of the system
        outlet temperatures.  `sens` is the dict of forward sensitivities
        produced by `sensitivities`; it is computed on demand if absent.
        """
        S, P, n, M = self.S, self.P, self.n, self.times.size
        th = np.asarray(time_hourly, float)
        Nt = th.size
        dt = th[1] - th[0]
        # planning tool: hrs_block is hours; the block in steps of time_hourly
        hrs_block = block_steps(hrs_block, th)
        nblk = int(np.ceil(Nt / hrs_block))
        tc = np.arange(1, nblk + 1) * hrs_block * dt
        K_self, K_int = self._output_kernel_tables()

        loads_c = {}
        for Y in range(S):
            ld = self.systems[Y].load
            pad = np.pad(ld, (0, nblk * hrs_block - Nt), "edge")
            loads_c[Y] = np.mean(pad.reshape(-1, hrs_block), axis=1)

        T = np.zeros((S, Nt))
        ng = 0 if grad_components is None else len(grad_components)
        J = np.zeros((S, Nt, ng))

        if ng and sens is None:
            sens = self.sensitivities(grad_components)

        for X in range(S):
            w, dw = self._sys_weights(X)
            # ---- ground term (time constant) --------------------------
            Pg = 0.0
            dPg = np.zeros(ng)
            for p in range(P):
                if self.pops[p].system != X:
                    continue
                pop = self.pops[p]
                Pg += (pop.N / self.systems[X].N) * float(
                    pop.solver._Psi_ground(pop.L))
                if ng:
                    for ic, comp in enumerate(grad_components):
                        if comp[0] == "L" and comp[1] == p:
                            dPg[ic] += (pop.N / self.systems[X].N) * float(
                                pop.solver._DPsi_ground(pop.L))
            T[X] += Pg
            if ng:
                J[X] += dPg[None, :]

            # ---- soil term --------------------------------------------
            # Contract the system weights into the inter kernel ONCE. Done
            # inside the component loop as 'p,mqs,pqsk->mk' it costs
            # M*P*P*n*K per component; pre-summing p leaves M*P*n*K, i.e. a
            # factor P (25 on the case study) off the dominant contraction.
            Kw = np.einsum('p,pqsk->qsk', w, K_int)
            for Y in range(S):
                cancel.check()             # planning tool (T3): a cancel point
                dqY = self.dq[Y]                                  # (M,P,n)
                Ws = np.einsum('p,mps,psk->mk', w, dqY, K_self)
                Wi = np.einsum('mqs,qsk->mk', dqY, Kw)
                # CHANGED (Section 8): the response is INTEGRATED over each
                # hourly / monthly step (Eq. 26) rather than sampled at the lag
                # and scaled by it (Eq. 24).
                Ks = step_kernel(lambda tau, W=Ws: self._eval_lag_sum(W, tau),
                                 th)
                Ki = step_kernel(lambda tau, W=Wi: self._eval_lag_sum(W, tau),
                                 tc)
                from scipy.signal import fftconvolve
                cs = fftconvolve(self.systems[Y].load, Ks,
                                 mode="full")[:Nt]
                cic = fftconvolve(loads_c[Y], Ki, mode="full")[:nblk]
                T[X] -= cs + np.interp(th, tc, cic)
                if ng:
                    for ic, comp in enumerate(grad_components):
                        dK_self, dK_int = self._d_output_kernels(comp)
                        dw_c = dw[:, comp[1]] if comp[0] == "L" else \
                            np.zeros(P)
                        ddq = sens["dq"][ic][Y]                   # (M,P,n)
                        dWs = (np.einsum('p,mps,psk->mk', dw_c, dqY, K_self)
                               + np.einsum('p,mps,psk->mk', w, ddq, K_self)
                               + np.einsum('p,mps,psk->mk', w, dqY, dK_self))
                        dWi = (np.einsum('mqs,qsk->mk', dqY,
                                         np.einsum('p,pqsk->qsk', dw_c,
                                                   K_int))
                               + np.einsum('mqs,qsk->mk', ddq, Kw)
                               + np.einsum('mqs,qsk->mk', dqY,
                                           np.einsum('p,pqsk->qsk', w,
                                                     dK_int)))
                        dKs = step_kernel(
                            lambda tau, W=dWs: self._eval_lag_sum(W, tau),
                            th)
                        dKi = step_kernel(
                            lambda tau, W=dWi: self._eval_lag_sum(W, tau),
                            tc)
                        dcs = fftconvolve(self.systems[Y].load, dKs,
                                          mode="full")[:Nt]
                        dcic = fftconvolve(loads_c[Y], dKi,
                                           mode="full")[:nblk]
                        J[X, :, ic] -= dcs + np.interp(th, tc, dcic)

            # ---- power term -------------------------------------------
            # planning tool (2026-11-10): pi_h * ldX is the load of ONE
            # borehole of population p, so it is divided by one borehole's
            # capacity rate C_f / N_X (legacy: the total C_f, see System).
            ldX = self.systems[X].load
            CfX = self.systems[X].fluid_capacity_rate()
            for p in range(P):
                if self.pops[p].system != X:
                    continue
                pop = self.pops[p]
                psi = pop.solver._psi_func(pop.L)
                pi_h = self._pi_hourly(X, p, th)
                fac = pop.N / self.systems[X].N
                T[X] -= fac * (psi - 1.0) * pi_h * ldX / CfX
                if ng:
                    for ic, comp in enumerate(grad_components):
                        dpi = sens["pi"][ic][X, :, p]
                        dpi_h = np.interp(np.log(np.maximum(th,
                                                            self.times[0])),
                                          np.log(self.times), dpi)
                        dpsi = (pop.solver._Dpsi_func(pop.L)
                                if (comp[0] == "L" and comp[1] == p) else 0.0)
                        J[X, :, ic] -= fac * (
                            dpsi * pi_h + (psi - 1.0) * dpi_h) * ldX / CfX
        return T, J

    def _d_output_kernels(self, comp):
        """d K_self, d K_int  for one design component."""
        P, n, K = self.P, self.n, self.tau.size
        dKs = np.zeros((P, n, K))
        dKi = np.zeros((P, P, n, K))
        if comp[0] == "L":
            j = comp[1]
            # planning tool (batch P1): R(r_b) D, the decay inside (CD = 1/(4 pi ks))
            Rb = np.where(self.tau <= 0.0, 0.0,
                          self._self_term(j, np.maximum(self.tau, 1e-6)))
            dKs[j] = (self.CD[j, j] * Rb)[None, :] * (self.dV_o[j, j]
                                                      + self.dV_s[j, j])
            for p in range(P):
                for q in range(P):
                    dV = np.zeros((n, K))
                    if j == p:
                        dV = dV + self.dV_o[p, q]
                    if j == q:
                        dV = dV + self.dV_s[p, q]
                    if j in (p, q):
                        dKi[p, q] = (self.CD[p, q][None, :]
                                     * self.Lam_int[p, q][None, :] * dV)
        else:
            i, c = comp[1], comp[2]
            dLam = self._dLam_dense(i, c)                        # (P,P,K)
            dKi = (self.CD[:, :, None, :] * dLam[:, :, None, :]
                   * self.V)
        return dKs, dKi

    # ------------------------------------------------------------------
    #  Forward-mode design sensitivities
    # ------------------------------------------------------------------
    def _dG_lag(self, comp):
        """d G^{pq} / d(component), interpolated onto the march lags.

        For an ("L", j) component only the blocks touching population j are
        non-zero -- row j through dZb_o and column j through dZb_s, i.e.
        2P-1 of the P*P blocks.  The cumulative integration and the lag
        interpolation therefore run on that slice alone; doing them on the
        full array spent 92 % of the work on exact zeros at P = 25.

        planning tool (T3): the dense form for `_sensitivities_reference`; the
        sensitivities use the row and column blocks of `_dG_blocks`.
        """
        P, n, K = self.P, self.n, self.tau.size
        NL = self.lags.size
        if comp[0] == "L":
            j = comp[1]
            out = np.zeros((P, P, n, n, NL))
            # the non-zero blocks, gathered into one contiguous stack
            pq = [(j, q) for q in range(P)] + [(p, j) for p in range(P)
                                               if p != j]
            dZ = np.empty((len(pq), n, n, K))
            for b, (p, q) in enumerate(pq):
                z = self.dZb_o[p, q] if j == p else 0.0
                if j == q:
                    z = z + self.dZb_s[p, q]
                dZ[b] = z
            lam = np.array([self.Lam[p, q] for p, q in pq])      # (B,K)
            cd = np.array([self.CD[p, q] for p, q in pq])        # (B,K)
            integ = (cd[:, None, None, :]
                     * lam[:, None, None, :] * dZ)
            val = self._interp(self._cumtrapz(integ), self.lags)
            for b, (p, q) in enumerate(pq):
                out[p, q] = val[b]
            return out
        i, c = comp[1], comp[2]
        dLam = self._dLam_dense(i, c)
        integ = (self.CD[:, :, None, None, :]
                 * dLam[:, :, None, None, :] * self.Zb)
        return self._interp(self._cumtrapz(integ), self.lags)

    def _dG_blocks(self, comp):
        """planning tool (T3): d G^{pq} / d(component) at the march lags as the
        two blocks where it is non-zero, ``(j, Grow, Gcol)``, each block
        (P, n, n, NL):

            Grow[q] = dG^{j q},   Gcol[p] = dG^{p j} (p != j),   Gcol[j] = 0,

        j the population of the component (("L", j), or ("pos", i, c) with
        j = pop(i)).  Every block is the one `_dG_lag` gives, bit for bit (the
        same products, the integration and the interpolation per block); the
        other (P-1)^2 blocks are zero and are not formed."""
        P, n, K = self.P, self.n, self.tau.size
        if comp[0] == "L":
            j = int(comp[1])
            zr = np.empty((P, n, n, K))
            for q in range(P):
                z = self.dZb_o[j, q]
                if q == j:
                    z = z + self.dZb_s[j, q]
                zr[q] = z
            zc = np.zeros((P, n, n, K))
            for p in range(P):
                if p != j:
                    zc[p] = self.dZb_s[p, j]
            lr, lc = self.Lam[j], self.Lam[:, j]
        else:
            i, c = int(comp[1]), int(comp[2])
            self._ensure_dlam_rowcol([comp])
            row, col = self._dLam_rowcol
            j = int(self._pop_index()[i])
            NL = self.lags.size
            if j < 0:                       # not a borehole of a population: no effect
                return 0, np.zeros((P, n, n, NL)), np.zeros((P, n, n, NL))
            zr, zc = self.Zb[j], self.Zb[:, j]
            lr, lc = row[i][:, c, :], col[i][:, c, :]
        Grow = self._interp(self._cumtrapz(
            self.CD[j][:, None, None, :] * lr[:, None, None, :] * zr), self.lags)
        Gcol = self._interp(self._cumtrapz(
            self.CD[:, j][:, None, None, :] * lc[:, None, None, :] * zc), self.lags)
        Gcol[j] = 0.0
        return j, Grow, Gcol

    def _lag_levels(self):
        """(u_of, starts): the level mu of every march lag (NL,) and the first
        lag of every level m (M,); the lags of level m are the contiguous
        indices starts[m] .. starts[m] + m (`build`)."""
        M = self.times.size
        u_of = np.empty(self.lags.size, dtype=int)
        for m in range(M):
            u_of[self.lag_of[m, :m + 1]] = np.arange(m + 1)
        return u_of, self.lag_of[:, 0].copy()

    def _G_hist(self, m):
        """G_lag gathered at the lags of levels mu < m -- (P,P,n,n,m).

        Shared by every sensitivity march, so it is built once rather than
        re-gathered per design component.
        """
        cache = self.__dict__.setdefault("_ghist_cache", {})
        if m not in cache:
            cache[m] = self.G_lag[:, :, :, :, self.lag_of[m, :m]]
        return cache[m]

    def sensitivities(self, components):
        """
        Forward-mode sensitivity marches of the design components.

        components : list of ("L", p) and/or ("pos", i, c)
        Returns dict with
            dq[ic] : (S, M, P, n)  sensitivity of the load increments
            pi[ic] : (S, M, P)     sensitivity of the per-borehole shares
        The LU factors of the forward march are reused throughout.

        planning tool (T3): the same equations as `_sensitivities_reference`
        (the former per-component march), evaluated with

        * the dG terms against the forward dq from the two non-zero blocks of
          `_dG_blocks` (row and column of the component's population), all
          lags contracted at once and summed per level (``np.add.reduceat``);
        * ONE march for all components: the history, the level and the M
          contractions are matrix-matrix products over the component axis,
          and `lu_solve` gets a matrix right-hand side (Nx, C).

        The sums run in another order: the result differs at round-off
        (coupled 2D with 25 boreholes, 75 components: dq within 5e-13, pi
        4e-15, the outlet Jacobian 1.3e-15 of their largest entries; 32 s ->
        3 s, without the former 245 MB of dense dLambda/dG tables).
        """
        from scipy.linalg import lu_solve
        if not hasattr(self, "dq"):
            self.march()
        comps = list(components)
        C = len(comps)
        if C == 0:
            return dict(dq=[], pi=[])
        self._ensure_dlam_rowcol(comps)
        n, P, S, M = self.n, self.P, self.S, self.times.size
        Nx = self._index()
        Mst = np.stack([self.ops[p]["M"] for p in range(P)])      # (P,n,n)
        Hst = np.stack([self.H(p) for p in range(P)])             # (P,n)
        u_of, starts = self._lag_levels()
        # b[c, X, m] = sum_{q,r,mu<=m} dG^{pq}_{sr}(lag(m, mu)) dq[X, mu, q, r]: the dG
        # term contracts against the FORWARD dq, so it is known up front
        b = np.zeros((C, S, M, P, n))
        for ic, comp in enumerate(comps):
            j, Grow, Gcol = self._dG_blocks(comp)
            for X in range(S):
                dql = self.dq[X][u_of]                            # (NL,P,n)
                Yr = np.einsum('qsrl,lqr->sl', Grow, dql, optimize=True)
                Yc = np.einsum('psrl,lr->psl', Gcol, dql[:, j, :], optimize=True)
                b[ic, X, :, j, :] += np.add.reduceat(Yr, starts, axis=-1).T
                b[ic, X] += np.add.reduceat(Yc, starts, axis=-1).transpose(2, 0, 1)
            del Grow, Gcol
        length = [(ic, int(comp[1])) for ic, comp in enumerate(comps)
                  if comp[0] == "L"]
        dH = {j: self.H(j) / self.pops[j].L for _ic, j in length}
        out_dq = [np.zeros((S, M, P, n)) for _ in comps]
        out_pi = [np.zeros((S, M, P)) for _ in comps]
        for X in range(S):
            dq_prev = np.zeros((C, P, n))
            ddq = np.zeros((C, M, P, n))
            for m in range(M):
                acc = b[:, X, m].copy()                           # (C,P,n)
                if m:
                    acc += np.einsum('pqsru,cuqr->cps', self._G_hist(m),
                                     ddq[:, :m], optimize=True)
                acc -= np.einsum('pqsr,cqr->cps', self.Gm_cache[m], dq_prev,
                                 optimize=True)
                v = np.einsum('psr,cpr->cps', Mst, acc)
                rhs = np.zeros((Nx, C))
                for ic, j in length:
                    v[ic, j] += (self.ops[j]["dM"] @ self.theta[X, m, j]
                                 + self.ops[j]["dd"]
                                 * self.phi[X, m, self.pops[j].system])
                    rhs[P * n + self.pops[j].system, ic] = -(
                        self.pops[j].N * float(dH[j] @ self.q_state[X, m, j]))
                rhs[:P * n] = v.reshape(C, -1).T
                dx = lu_solve(self.A_lu[m], rhs)
                dqp = dx[:P * n].T.reshape(C, P, n)
                ddq[:, m] = dqp - dq_prev
                dpi = np.einsum('cpr,pr->cp', dqp, Hst)
                for ic, j in length:
                    dpi[ic, j] += float(self.q_state[X, m, j] @ dH[j])
                for ic in range(C):
                    out_pi[ic][X, m] = dpi[ic]
                dq_prev = dqp
            for ic in range(C):
                out_dq[ic][X] = ddq[ic]
        return dict(dq=out_dq, pi=out_pi)

    def _sensitivities_reference(self, components):
        """
        Forward-mode sensitivity marches, one per design component.

        planning tool (T3): the former `sensitivities` (dense dG of `_dG_lag`,
        one march per component), kept as the reference of the checks; the
        model uses `sensitivities`.  Same return.

        The population and history sums are single `einsum` contractions.
        Written as Python loops over (p, q, mu) they were 74 % of a Jacobian
        at P = 25 -- 6.25 million 6x6 mat-vecs.  Only the march over levels
        stays sequential, because level m needs ddq of every earlier level.
        """
        from scipy.linalg import lu_solve
        if not hasattr(self, "dq"):
            self.march()
        self._ensure_dlam_rowcol(components)
        n, P, S, M = self.n, self.P, self.S, self.times.size
        Nx = self._index()
        Mst = np.stack([self.ops[p]["M"] for p in range(P)])      # (P,n,n)
        Hst = np.stack([self.H(p) for p in range(P)])             # (P,n)
        out_dq = []
        out_pi = []
        for comp in components:
            dG = self._dG_lag(comp)
            dH = {}
            if comp[0] == "L":
                j = comp[1]
                dH[j] = self.H(j) / self.pops[j].L
            ddq_all = np.zeros((S, M, P, n))
            dpi_all = np.zeros((S, M, P))
            for X in range(S):
                # the dG term contracts against the FORWARD dq, so the whole
                # history is known up front -- one contraction per level
                b = np.empty((M, P, n))
                for m in range(M):
                    li = self.lag_of[m, :m + 1]
                    b[m] = np.einsum('pqsru,uqr->ps', dG[:, :, :, :, li],
                                     self.dq[X, :m + 1], optimize=True)
                dq_prev = np.zeros((P, n))
                ddq = np.zeros((M, P, n))
                for m in range(M):
                    acc = b[m].copy()
                    if m:
                        acc += np.einsum('pqsru,uqr->ps', self._G_hist(m),
                                         ddq[:m], optimize=True)
                    acc -= np.einsum('pqsr,qr->ps', self.Gm_cache[m], dq_prev,
                                     optimize=True)
                    v = np.einsum('psr,pr->ps', Mst, acc)
                    if comp[0] == "L":
                        j = comp[1]
                        v[j] += (self.ops[j]["dM"] @ self.theta[X, m, j]
                                 + self.ops[j]["dd"]
                                 * self.phi[X, m, self.pops[j].system])
                    rhs = np.zeros(Nx)
                    rhs[:P * n] = v.reshape(-1)
                    if comp[0] == "L":
                        j = comp[1]
                        Xj = self.pops[j].system
                        rhs[P * n + Xj] = -(self.pops[j].N
                                            * float(dH[j]
                                                    @ self.q_state[X, m, j]))
                    dx = lu_solve(self.A_lu[m], rhs)
                    dqp = dx[:P * n].reshape(P, n)
                    ddq[m] = dqp - dq_prev
                    dpi_all[X, m] = np.einsum('pr,pr->p', dqp, Hst)
                    if comp[0] == "L":
                        j = comp[1]
                        dpi_all[X, m, j] += float(self.q_state[X, m, j]
                                                  @ dH[j])
                    dq_prev = dqp
                ddq_all[X] = ddq
            out_dq.append(ddq_all)
            out_pi.append(dpi_all)
        return dict(dq=out_dq, pi=out_pi)

    # ------------------------------------------------------------------
    def outlet_and_jacobian(self, time_hourly, components, hrs_block=730):
        """(T (S,Nt), J (S,Nt,ncomp)).

        planning tool (2026-11-15): the optimizer reads the rows it needs
        through `outlet_and_jacobian_at` (speed-up D); this full-series form
        stays as its reference (`test/checks/fluid_rows_check.py`)."""
        sens = self.sensitivities(components)
        self._last_sens = sens
        return self._outlet_core(time_hourly, hrs_block, components, sens)

    # ------------------------------------------------------------------
    #  planning tool (2026-11-15, speed-up D): the outlet and its Jacobian
    #  at a few rows (the optimizer's critical hours) only
    # ------------------------------------------------------------------
    def fluid_row_bases(self, time_hourly, keys, hrs_block=730):
        r"""
        planning tool (2026-11-15, speed-up D): the adjoint bases of outlet
        rows, ``{(Y, i): (Psi_self, Psi_inter)}``, each (M, K-1), with

            fftconvolve(load_Y, step_kernel(g_W, th))[i]
                == sum(Psi_self * W[:, 1:])                    (hourly self term)
            np.interp(th[i], tc, fftconvolve(lc_Y, step_kernel(g_W, tc)))
                == sum(Psi_inter * W[:, 1:])          (monthly-lumped inter term)

        for EVERY lag table W (M, K), g_W = `_eval_lag_sum(W, .)` -- the same
        finite sums as `_outlet_core` in another order, so equal to round-off.
        A basis depends on the load of the source system Y, the row i, the
        time axis, the block length and the model's lag grids (`te`, `tau`),
        but not on the design: one per (Y, i) and run (methods note, 4.6).

        The step weights of row i are the reversed load load_Y[i - j] (j <= i)
        on the hourly grid and, on the block grid, the block means lc_Y of the
        one or two blocks `np.interp` reads th[i] from; `step_bases` turns them
        into bases, all rows of a grid in one `step_kernel_weights` call.  A
        row without load of Y up to it has a zero basis (no computation).
        """
        th = np.asarray(time_hourly, float)
        Nt = th.size
        dt = th[1] - th[0]
        hb = block_steps(hrs_block, th)          # as _outlet_core
        nblk = int(np.ceil(Nt / hb))
        tc = np.arange(1, nblk + 1) * hb * dt
        keys = sorted({(int(Y), int(i)) for Y, i in keys})
        lcs = {}
        self_cols, inter_cols = [], []
        for Y, i in keys:
            if not 0 <= i < Nt:
                raise IndexError(f"row {i} outside the time axis of {Nt} steps")
            ld = self.systems[Y].load
            if Y not in lcs:
                lcs[Y] = block_means(ld, hb, nblk)
            self_cols.append((i, ld[i::-1]))
            pairs = interp_pairs(th[i], tc)
            b_max = max(b for b, _w in pairs)
            ac = np.zeros(b_max + 1)
            for b, wt in pairs:
                ac[:b + 1] += wt * lcs[Y][b::-1]
            inter_cols.append((b_max, ac))
        t_start, log_lags = self.te[:self.times.size], np.log(self.tau[1:])
        ps = step_bases(th, self_cols, t_start, log_lags)
        pi = step_bases(tc, inter_cols, t_start, log_lags)
        return {k: (ps[c], pi[c]) for c, k in enumerate(keys)}

    def outlet_and_jacobian_at(self, time_hourly, components, rows,
                               hrs_block=730, bases=None):
        """
        planning tool (2026-11-15, speed-up D): `outlet_and_jacobian` at given
        rows only.

        rows  : list (len S) of lists of time indices, ``rows[X]`` those of
                system X (as `critical_indices` returns them).
        bases : a dict the caller keeps (e.g. for a whole run) -- the adjoint
                bases of `fluid_row_bases`, filled here for the rows it does
                not hold yet.  It carries a signature of what the bases depend
                on (time axis, blocks, lag grids, loads) and is cleared when
                that changes.  None: a new dict for this call.

        Returns ``(T_rows (nrows,), J_rows (nrows, ncomp))``, system by system
        in the order of ``rows`` -- ``T[X, i]`` and ``J[X, i, :]`` of
        `outlet_and_jacobian` to round-off (dot products with the bases
        instead of the hourly kernels and FFTs).  Sets ``self._last_sens``
        (the forward sensitivities, which the soil constraint reuses).

        The derivative tables of a component (`_d_output_kernels`, P*P*n*K
        for a position) are built once per component and used at once.
        """
        th = np.asarray(time_hourly, float)
        Nt = th.size
        comps = list(components)
        ng = len(comps)
        S, P = self.S, self.P
        if len(rows) != S:
            raise ValueError(f"rows has {len(rows)} entries, expected {S}")
        rows = [[int(i) + Nt if int(i) < 0 else int(i) for i in r]
                for r in rows]
        sens = self.sensitivities(comps)
        self._last_sens = sens
        if sum(len(r) for r in rows) == 0:
            return np.zeros(0), np.zeros((0, ng))

        if bases is None:
            bases = {}
        sig = bases_signature(block_steps(hrs_block, th), th, self.te, self.tau,
                              *[sy.load for sy in self.systems])
        if bases.get("signature") != sig:
            bases.clear()
            bases["signature"] = sig
        need = {(Y, i) for r in rows for i in r for Y in range(S)} - bases.keys()
        if need:
            bases.update(self.fluid_row_bases(th, need, hrs_block))

        K_self, K_int = self._output_kernel_tables()
        T, J, per_X = {}, {}, {}
        for X in range(S):
            r = rows[X]
            if not r:
                continue
            nr = len(r)
            w, dw = self._sys_weights(X)
            # ---- ground term (time constant) ------------------------------
            Pg = 0.0
            dPg = np.zeros(ng)
            for p in range(P):
                if self.pops[p].system != X:
                    continue
                pop = self.pops[p]
                Pg += (pop.N / self.systems[X].N) * float(
                    pop.solver._Psi_ground(pop.L))
                for ic, comp in enumerate(comps):
                    if comp[0] == "L" and comp[1] == p:
                        dPg[ic] += (pop.N / self.systems[X].N) * float(
                            pop.solver._DPsi_ground(pop.L))
            Tx = np.zeros(nr) + Pg
            Jx = np.zeros((nr, ng)) + dPg[None, :]
            # ---- soil term: the bases against the lag tables ----------------
            Kw = np.einsum('p,pqsk->qsk', w, K_int)
            Bs, Bi = [], []
            for Y in range(S):
                Bs.append(np.stack([bases[(Y, i)][0] for i in r]).reshape(nr, -1))
                Bi.append(np.stack([bases[(Y, i)][1] for i in r]).reshape(nr, -1))
                dqY = self.dq[Y]
                Ws = np.einsum('p,mps,psk->mk', w, dqY, K_self)
                Wi = np.einsum('mqs,qsk->mk', dqY, Kw)
                Tx -= Bs[Y] @ Ws[:, 1:].ravel() + Bi[Y] @ Wi[:, 1:].ravel()
            # ---- power term ----------------------------------------------
            idx = np.asarray(r)
            th_r = th[idx]
            ldX = self.systems[X].load[idx]
            CfX = self.systems[X].fluid_capacity_rate()
            power = []
            for p in range(P):
                if self.pops[p].system != X:
                    continue
                pop = self.pops[p]
                psi = pop.solver._psi_func(pop.L)
                pi_h = self._pi_hourly(X, p, th_r)
                fac = pop.N / self.systems[X].N
                Tx -= fac * (psi - 1.0) * pi_h * ldX / CfX
                power.append((p, psi, pi_h, fac))
            T[X], J[X] = Tx, Jx
            per_X[X] = (w, dw, Kw, Bs, Bi, th_r, ldX, CfX, power)

        # ---- Jacobian: one component at a time --------------------------------
        lt = np.log(self.times)
        for ic, comp in enumerate(comps):
            dK_self, dK_int = self._d_output_kernels(comp)
            for X, (w, dw, Kw, Bs, Bi, th_r, ldX, CfX, power) in per_X.items():
                dw_c = dw[:, comp[1]] if comp[0] == "L" else np.zeros(P)
                Kdw = np.einsum('p,pqsk->qsk', dw_c, K_int)
                wdK = np.einsum('p,pqsk->qsk', w, dK_int)
                Jx = J[X]
                for Y in range(S):
                    dqY = self.dq[Y]
                    ddq = sens["dq"][ic][Y]                       # (M,P,n)
                    dWs = (np.einsum('p,mps,psk->mk', dw_c, dqY, K_self)
                           + np.einsum('p,mps,psk->mk', w, ddq, K_self)
                           + np.einsum('p,mps,psk->mk', w, dqY, dK_self))
                    dWi = (np.einsum('mqs,qsk->mk', dqY, Kdw)
                           + np.einsum('mqs,qsk->mk', ddq, Kw)
                           + np.einsum('mqs,qsk->mk', dqY, wdK))
                    Jx[:, ic] -= (Bs[Y] @ dWs[:, 1:].ravel()
                                  + Bi[Y] @ dWi[:, 1:].ravel())
                for p, psi, pi_h, fac in power:
                    pop = self.pops[p]
                    dpi = sens["pi"][ic][X, :, p]
                    dpi_h = np.interp(np.log(np.maximum(th_r, self.times[0])),
                                      lt, dpi)
                    dpsi = (pop.solver._Dpsi_func(pop.L)
                            if (comp[0] == "L" and comp[1] == p) else 0.0)
                    Jx[:, ic] -= fac * (
                        dpsi * pi_h + (psi - 1.0) * dpi_h) * ldX / CfX
            del dK_self, dK_int
        order = [X for X in range(S) if rows[X]]
        return (np.concatenate([T[X] for X in order]),
                np.vstack([J[X] for X in order]))
