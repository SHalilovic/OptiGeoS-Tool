# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
multipop_soil.py -- soil-temperature constraint for the multi-population
coupled model, with analytic design Jacobian.

The constraint bounds the temperature CHANGE at sensor points x_e (property
boundary) at the end of the horizon, built from the SOLVED depth profiles --
the multi-population generalisation of `coupled_gradients/coupled_soil.py`
and the sensor-side counterpart of `axial_flux_profile/soil_map_axial.py`:

    u_e(t*) = - sum_p sum_{k in p} S_v(x_e, p_k)
                sum_s sum_X sum_m dq^{X}_{p,s}(m) * C^{X,p}_{ek,s}(t*-t_{m-1})

    C^{X,p}_{ek,s}(u) = ( qbar_X  *  C_lam R(r_ek,.) D(.) Z(z*; d_{p,s},
                          H_{p,s}, .) ) (u)                [monthly lumped]
    S_v(x_e, p_k)     = exp( <x_e - p_k, v> / 2 alpha )

with r_ek = |x_e - p_k|.  The convolution is monthly-lumped exactly as the
optimiser-grade `calculate_DeltaT_soil_temperature` of the published solver;
boundary sensors sit where the kernel peaks at d^2/4alpha, months to years.
Sign convention as in soil_map_axial.py: u_e is the actual temperature
change, negative under net extraction.  The constraint is |u_e| <= dT_max.

EVALUATION DEPTH.  z* is an ABSOLUTE depth, not a fraction of L.  With
several populations of different length (and, for two systems, two different
lengths) there is no single "mid-depth", and the soil field is shared, so a
fixed absolute depth is the only coherent choice.  It also removes the
observation-depth term from the L-derivative: only the SOURCE segments scale
with L.

JACOBIAN.  d u_e / d(design) splits, as in the single-system case, into
  * explicit position: borehole i's own term only, through S_v and R;
  * explicit length  : through the source segments of population j,
        dZ/dL_j = chat_{s-1} dZ/dd + sigma_s dZ/dH;
  * implicit         : through the profile increments dq, i.e. the SAME
        forward sensitivity marches the fluid Jacobian already uses
        (MultiPopCoupledModel.sensitivities -- forward LU factors reused).

SEPARABLE EVALUATION (planning tool, 2026-11-14).  The sensor kernel is a
product of a radial, a depth and a time factor,

    g_{ek,s}(tau) = base(r_ek, tau) Z_{p,s}(z*, tau),
    base(r, tau)  = C_lam R(r, tau) D(tau),

and everything `_C` does to it in time -- the step integration on the fine
lag grid tau_i (`step_kernel`: trapezoid, differenced at the block ends), the
convolution with the block-mean load of system X and the linear
interpolation at the lag t* - t_m -- is linear.  So, with time weights
Om^X[m, i] that depend on the time axis, the loads and t* only,

    C^X[e,k,s,m] = sum_i base(r_ek, tau_i) Z_{p,s}(z*, tau_i) Om^X[m, i],

and every contraction with profile increments collapses onto the lag axis:

    eta_{p,s,i} = sum_X sum_m dq^X[m,p,s] Om^X[m,i]
    zeta_{p,i}  = sum_s eta_{p,s,i} Z_{p,s}(z*, tau_i)
    T[e,k]      = sum_i base(r_ek, tau_i) zeta_{p(k),i}.

The value and every Jacobian column (Z, Z/tau for the position derivative,
the dZ/dL combination, dZ/dz of the moving depth, and one zeta per design
component from the sensitivity increments) are stacked and multiplied with
base(r_u, tau) of the unique radii in one matrix product per population
(`_separable`), in blocks of sorted radii that leave out the lags at which R
is exactly zero (`_radial`).  It is the finite sum of `_C` + `_contract` in
another order: equal to round-off (about 1e-15 relative), with R D formed
once per radius instead of once per radius, segment and kind, no FFT, and a
memory bound by the block.  `_C` / `_contract` stay as the reference
(`kernel="dense"`).

PER-SENSOR DEPTHS (planning tool, 2026-11-15, speed-up E).  The depth modes
"grid" (a given depth per sensor row) and "argmax" (each sensor's worst depth
z*_e) use the same factorisation with the depth factor at the sensor's own
depth,

    T[e,k] = sum_i base(r_ek, tau_i) zeta_{p(k)}(z_e)_i,

per chunk of sensors (`_separable_persensor`: base of the raw radii, as in
`_C_persensor`; the implicit columns through C^X[e,k,s,m] = sum_i base Z
Om^X[m,i], one matrix product per chunk and population).  The depth search of
"argmax" splits the field into radial weights per sensor and population that
do not depend on z,

    rho_{e,p,i} = sum_{k in p} S_v(x_e, p_k) base(r_ek, tau_i),
    u_e(z)      = - sum_p rho_{e,p} . zeta_p(z),
    d u_e / dz  = - sum_p rho_{e,p} . zeta^{dz}_p(z)      (zeta with dZ/dz),

so the scan of all depths is one matrix product and each brentq step one
depth factor per length class (populations of equal length share it) on the
lags at which the sensor's weights are not zero (`_resolve_zstar`).  The scan,
the range doubling, the bracket, the end-point tests and the grid fallback are
those of before; `_C_persensor` and the previous search and Jacobian
(`_values_and_jacobian_persensor`) stay as the reference (`kernel="dense"`).

WORST DEPTH PER SENSOR (planning tool, batch T3, speed-up d).  The search is
`optigeos_v2.depth_search.argmax_depths`: a sensor whose discrete maximum lies
on the top of the grid is scanned again on the doubled range, the others keep
their grid (before, the range of every sensor was doubled).  A sensor's depth
then depends on its own row only, so `multipop_optimization.soil_by_time`
evaluates each read time at its groups' rows also in this mode
(`restricted`).  Bit for bit the former depths wherever no sensor needs a
wider range (every measured run); the doublings of the last search are kept in
`last_zstar_level`.

PER-POPULATION SOIL (planning tool, the soil and flow batch).  With per-pair
soil in the model (`MultiPopCoupledModel.soil_of`), each SOURCE population's
heat is evaluated with that population's own soil (alpha_p, ks_p):

    base_p(r, tau) = R_pp(r, tau) D_pp(tau) / (4 pi ks_p),   Z(z; d, H, alpha_p, tau),
    S_p(x, x_k)    = exp(<x - x_k, v> / (2 alpha_p)),
    d u / d x_{i,c} (explicit) = -(v_c / 2 alpha_p(i)) T_i + (diff_c / 2 alpha_p(i)) Tt_i.

The cross terms between populations enter through the increments dq, which
the joint solve computes with the cross soils.  The length classes of the
per-sensor depths group populations by (L, alpha); the dense reference gets
the same changes.  One soil for all populations gives the former values bit
for bit.

OVERFLOW-FREE ADVECTION (planning tool, batch P1; PE-02, V-26).  S_v =
exp(<x_e - p_k, v>/2 alpha) overflowed for |v.(x_e - p_k)|/2 alpha > 709.78
(boundary sensors and maps of joint runs at about 1e-5 m/s and more).  With
the exact identity of `optigeos_v2.advection`,

    exp(v.d/2 alpha) R(r, tau) D(tau)
        = exp((v.d - |v| r)/2 alpha) * exp(-(r - |v| tau)^2/4 alpha tau)/tau,

S_v is now the shift factor exp((v.d - |v| r)/2 alpha) <= 1 (`_prep`) and every
radial table is base(r, tau) = C_lam exp(-(r - |v| tau)^2/4 alpha tau)/tau
(`_radial_base`: the decay D and exp(|v| r/2 alpha) inside, not applied a
second time) -- in `_C`, `_radial`, `_base` and `_C_persensor`.  Every product
S_v T, rho = sum_k S_v base and the explicit position derivative
S_v [-(v/2a) T + (d/2a) Tt] are the former values term by term (round-off);
the tables still depend on r only.  The first-lag cut-offs (`_radial`,
`_first_lag`) use the shifted exponent (the smaller root tau_- of
(r - |v| tau)^2 = 4 alpha tau E, as `gradients/coupled_soil.py`).
"""
import copy

import numpy as np
from scipy.signal import fftconvolve

from optigeos_v2 import advection
from optigeos_v2.depth_search import argmax_depths
from optigeos_v2.step_kernel import block_steps, fine_grid, step_kernel

from optigeos_v2.multipop.multipop_kernel import Z_seg, dZ_dd, dZ_dH, dZ_dz

__all__ = ["MultiPopSoilConstraint"]

#: planning tool: unique radii per block of the radial factor base(r, tau) of
#: the separable evaluation.  It bounds the memory (64 x nf doubles, 2 MB on a
#: 25-year lag grid) and, the radii being sorted, lets each block skip the
#: short lags at which R is exactly zero for all of its radii (`_radial`; 64
#: was the fastest of 16 ... 256 on the S3 / S4 stage-check maps and sensors).
_RADII_BLOCK = 64

#: exp(-x) underflows to exactly 0.0 in double precision for x > 745.2 (the
#: radial factor exp(-(r - |v| tau)^2/4 alpha tau)/tau is zero below the smaller
#: root tau_- of (r - |v| tau)^2 = 4 alpha tau 746, `_zero_lag`; r^2/(4 alpha 746)
#: at v = 0).
_EXP_ZERO = 746.0


def _zero_lag(r, vm, alpha):
    """planning tool (batch P1): tau_-(r), the lag below which the radial factor
    exp(-(r - vm tau)^2/4 alpha tau)/tau underflows to exactly 0.0 (its exponent
    exceeds E = _EXP_ZERO): the smaller root of
        vm^2 tau^2 - (2 r vm + 4 alpha E) tau + r^2 = 0,
        tau_- = 2 r^2 / (2 r vm + 4 alpha E + sqrt(4 alpha E (4 r vm + 4 alpha E))),
    r^2/(4 alpha E) at vm = 0 (the former cut).  It grows with r, so the
    smallest radius of a sorted block gives the block's first lag.  The shift
    factor's own exponent (|v| r - v.d)/2 alpha >= 0 is left out (a lower
    bound), so only terms that are exactly zero are skipped.  As
    `gradients/coupled_soil.CoupledSoilConstraint._first_lag`."""
    r = np.asarray(r, dtype=float)
    a4e = 4.0 * alpha * _EXP_ZERO
    vr = 2.0 * r * vm
    return 2.0 * r ** 2 / (vr + a4e + np.sqrt(a4e * (2.0 * vr + a4e)))

#: planning tool (2026-11-15): the largest array of one chunk of sensors in
#: the per-sensor depth modes (`_separable_persensor`, `_radial_weights`)
#: [bytes]; bounds their memory to a few times this.
_CHUNK_BYTES = 32 * 2 ** 20


class MultiPopSoilConstraint:
    """
    model   : a built + marched MultiPopCoupledModel
    eval_xy : (Ne, 2) sensor coordinates
    z_soil  : absolute evaluation depth [m], shared by every sensor. Only
              used when z_mode="fixed" (the default, unchanged behaviour).
    z_grid  : (Ne,) array, one ABSOLUTE depth per row of `eval_xy` (not
              shared, unlike `z_soil`). Only used when z_mode="grid" -- the
              "uniform 2-D grid" sensor-placement mode
              (`src/sensor_placement.uniform_grid_sensors`): `eval_xy` there
              has each physical (x,y) sensor REPEATED once per depth level,
              and `z_grid` carries that level per row.
    z_mode  : "fixed" (default) evaluates every sensor at the shared depth
              `z_soil`, exactly as before. "grid" evaluates each ROW of
              `eval_xy` at its own entry of `z_grid` (still a fixed,
              externally supplied depth, not solved for). "argmax" instead
              resolves each sensor's own EXACT argmax depth z*_e -- the
              depth that maximises |DeltaT_soil| at that sensor, given the
              field's actual per-population depth profiles -- via a
              grid-scan + bracketed root-find (`_resolve_zstar`; see
              `theory_argmax_z_multisource.tex` /
              `theory_sensor_placement.tex` in
              `case_studies/max_deltaT_depth/`, and
              `gradients/coupled_soil.py`'s `z_mode` for the coupled-1D
              analogue this mirrors). z* is solved PER SENSOR, not per
              constraint group: the `groups` masks below restrict which
              SOURCES count, not which sensors should share a depth.
              "grid" and "argmax" share the same per-sensor evaluation path
              (`_separable_persensor`; `_C_persensor` with kernel="dense")
              and only differ in how the (Ne,) z array is obtained
              (`_z_for_persensor`). Unlike coupled_1d, this
              L-derivative code needs NO change across any of the three
              modes -- `dZ_dd`/`dZ_dH` already differentiate at fixed z
              (z_soil was always an absolute depth, independent of any
              population's L), so the same "dZ" combination used by `_C`
              below is reused unmodified in `_C_persensor`.
    kernel  : planning tool. "separable" (default) evaluates every mode in the
              separable form of the module docstring (the per-sensor modes
              "grid" and "argmax" since 2026-11-15, including the depth
              search); "dense" keeps the previous `_C` / `_C_persensor`
              tensors and depth search -- the reference of
              `test/checks/soil_separable_check.py` and
              `test/checks/soil_depth_check.py`, to be removed after one
              stage.
    """

    def __init__(self, model, eval_xy, z_soil=50.0, z_grid=None,
                 z_mode="fixed", hrs_block=730, z_weights=None,
                 kernel="separable"):
        # planning tool: z_mode="moving" -- z* = sum_p z_weights[p] * L_p, a
        # depth that follows the design (e.g. the mean over the systems of
        # L/2); its L-derivative enters the Jacobian (values_and_jacobian).
        if z_mode not in ("fixed", "grid", "argmax", "moving"):
            raise ValueError("z_mode must be 'fixed', 'grid', 'argmax' or "
                             f"'moving', got {z_mode!r}")
        if kernel not in ("separable", "dense"):
            raise ValueError(f"kernel must be 'separable' or 'dense', got {kernel!r}")
        self.kernel = kernel
        if z_mode == "grid" and z_grid is None:
            raise ValueError("z_mode='grid' needs z_grid")
        self.z_weights = None
        if z_mode == "moving":
            if z_weights is None or len(z_weights) != len(model.pops):
                raise ValueError("z_mode='moving' needs one z_weight per population")
            self.z_weights = np.asarray(z_weights, float)
            z_soil = float(sum(w * p.L for w, p in zip(self.z_weights, model.pops)))
        self.m = model
        self.eval_xy = np.asarray(eval_xy, float)
        if z_mode == "grid" and len(z_grid) != len(self.eval_xy):
            raise ValueError(f"z_grid has {len(z_grid)} entries, expected "
                             f"one per row of eval_xy ({len(self.eval_xy)})")
        self.z_grid = None if z_grid is None else np.asarray(z_grid, float)
        self.z_soil = float(z_soil)
        self.z_mode = z_mode
        self.hrs_block = int(hrs_block)
        # planning tool: the per-sensor depths of the most recent "argmax"
        # search and how each was found ("brentq", "fallback" = the grid
        # optimum, "lo" / "hi" = a bracket end with dG/dz == 0); a record
        # for checks and reports, never read by the evaluation; batch T3:
        # also how often each sensor's range was doubled
        self.last_zstar = None
        self.last_zstar_branch = None
        self.last_zstar_level = None

    def restricted(self, rows):
        """planning tool: a shallow copy that reads only the sensor rows
        `rows` of `eval_xy` (and of `z_grid`), in that order.  A row's value
        and Jacobian do not depend on the other sensors (up to the summation
        order of the matrix products) -- since batch T3 also in the "argmax"
        mode, whose depth search widens the range per sensor
        (`optigeos_v2.depth_search`).  The object keeps no evaluation cache
        (the per-sensor setup is formed per call); the copy starts without the
        record of the last depth search."""
        rows = np.asarray(rows, int)
        sub = copy.copy(self)
        sub.eval_xy = self.eval_xy[rows]
        if self.z_grid is not None:
            sub.z_grid = self.z_grid[rows]
        sub.last_zstar = sub.last_zstar_branch = sub.last_zstar_level = None
        return sub

    # ------------------------------------------------------------------
    def _prep(self, time_hourly, t_eval_idx):
        m = self.m
        th = np.asarray(time_hourly, float)
        # planning tool: hrs_block is hours; the block in steps of time_hourly
        Nt, dt, hb = th.size, th[1] - th[0], block_steps(self.hrs_block, th)
        nblk = int(np.ceil(Nt / hb))
        tc = np.arange(1, nblk + 1) * hb * dt
        loads_c = []
        for sy in m.systems:
            pad = np.pad(sy.load, (0, nblk * hb - Nt), "edge")
            loads_c.append(np.mean(pad.reshape(-1, hb), axis=1))
        t_star = float(th[t_eval_idx])
        lags = t_star - m.te[:m.times.size]
        live = lags > 0.0

        diff = self.eval_xy[:, None, :] - m.pos[None, :, :]     # x_e - p_k
        dist = np.linalg.norm(diff, axis=2)                     # (Ne, Nb)
        v = np.asarray(m.g["advection_vector"], float)
        # planning tool (the soil and flow batch): each source borehole's own soil
        alpha_k = m.alpha_of_boreholes()                        # (Nb,)
        # planning tool (batch P1): the shift factor exp((v.d - |v| r)/2 alpha) <= 1;
        # exp(|v| r/2 alpha) and the decay are in the radial tables (`_radial_base`)
        Sv = advection.shift_factor(diff, dist, v, alpha_k[None, :])   # (Ne, Nb)

        pop_of = np.zeros(m.nb, int)
        for p, pop in enumerate(m.pops):
            pop_of[pop.members] = p
        return dict(th=th, Nt=Nt, dt=dt, hb=hb, nblk=nblk, tc=tc,
                    loads_c=loads_c, lags=lags, live=live, diff=diff,
                    dist=dist, Sv=Sv, pop_of=pop_of, alpha_k=alpha_k)

    def _radial_base(self, r, tau, p):
        """planning tool (batch P1): base(r, tau) = C_lam exp(-(r - |v| tau)^2/
        4 alpha tau)/tau of population p's own soil, r and tau broadcast
        (`advection.decayed_radial`): the decay D and exp(|v| r/2 alpha) inside;
        times `_prep`'s Sv (the shift factor) it is the former
        C_lam R(r, tau) D(tau) exp(<x - p_k, v>/2 alpha), without overflow."""
        alpha, ks = self.m.soil_of(p)
        return ((1.0 / (4.0 * np.pi * ks))
                * advection.decayed_radial(r, self.m.g["advection_vector"], alpha, tau))

    def _speed(self):
        """|v| [m/s] (planning tool, batch P1)."""
        return float(np.linalg.norm(np.asarray(self.m.g["advection_vector"], float)))

    def _C(self, P_, kind="Z", over_tau=False, dL_pop=None):
        """
        C[X][p] : (Ne, Nb, n, M) lumped responses, non-zero only where
        borehole k belongs to population p.  `kind` selects the depth factor:
          "Z"  -> Z(z*; d_{p,s}, H_{p,s})           (value)
          "dZ" -> dZ/dL_{dL_pop} of that factor      (length derivative)
        `over_tau` inserts the extra 1/tau needed by the position derivative.
        """
        m, S = self.m, self.m.S
        tc = P_["tc"]
        Ne, Nb, n, M = self.eval_xy.shape[0], m.nb, m.n, m.times.size
        out = [np.zeros((Ne, Nb, n, M)) for _ in range(S)]
        for p, pop in enumerate(m.pops):
            if kind == "dZ" and dL_pop != p:
                continue
            # planning tool (the soil and flow batch): the source's own soil
            alpha = m.soil_of(p)[0]
            mem = pop.members
            r = P_["dist"][:, mem]                              # (Ne, npm)
            r_u, inv = np.unique(np.round(r, 12), return_inverse=True)
            inv = inv.reshape(r.shape)
            d_all = m.chat[:-1] * pop.L
            H_all = m.ratios * pop.L

            def g_seg(tau, s, p=p):
                """(nu, n_tau) sensor kernel for one depth segment."""
                tau = np.atleast_1d(np.asarray(tau, dtype=float))
                # planning tool (batch P1): the decay inside (`_radial_base`)
                base = self._radial_base(r_u[:, None], tau[None, :], p)
                if over_tau:
                    base = base / tau[None, :]
                if kind == "Z":
                    Zs = Z_seg(self.z_soil, d_all[s], H_all[s], alpha, tau)
                elif kind == "dz":
                    # planning tool: derivative with respect to the depth z*
                    Zs = dZ_dz(self.z_soil, d_all[s], H_all[s], alpha, tau)
                else:
                    Zs = (dZ_dd(self.z_soil, d_all[s], H_all[s], alpha, tau)
                          * m.chat[s]
                          + dZ_dH(self.z_soil, d_all[s], H_all[s], alpha, tau)
                          * m.ratios[s])
                return base * Zs[None, :]

            for s in range(n):
                # CHANGED (Section 8): each monthly block of the kernel is
                # integrated exactly; `* (hb * dt)` is carried inside K.
                K = step_kernel(lambda tau, sg=s: g_seg(tau, sg), tc)  # (nu, nblk)
                for X in range(S):
                    conv = fftconvolve(K, P_["loads_c"][X][None, :],
                                       mode="full",
                                       axes=1)[:, :P_["nblk"]]
                    vals = np.zeros((r_u.size, M))
                    lv = P_["live"]
                    if np.any(lv):
                        # linear interpolation along the coarse-lag axis,
                        # vectorised over the unique radii
                        j = np.searchsorted(tc, P_["lags"][lv])
                        j0 = np.clip(j - 1, 0, tc.size - 1)
                        j1 = np.clip(j, 0, tc.size - 1)
                        den = np.where(j1 > j0, tc[j1] - tc[j0], 1.0)
                        w = np.where(j1 > j0,
                                     (P_["lags"][lv] - tc[j0]) / den, 0.0)
                        vals[:, lv] = (conv[:, j0] * (1.0 - w)[None, :]
                                       + conv[:, j1] * w[None, :])
                    out[X][:, mem, s, :] = vals[inv]
        return out

    # -- separable form (planning tool, 2026-11-14; module docstring) --------
    def _time_weights(self, P_):
        r"""
        (tau, Om): the positive lags tau_i (nf,) of the step-kernel grid of the
        block ends (`step_kernel.fine_grid`; g(0) = 0 drops tau = 0) and the
        time weights Om (S, M, nf) with

            C^X[e,k,s,m] = sum_i g_{ek,s}(tau_i) Om[X, m, i]

        for the `_C` of this `P_`.  Om = (block integrals) x (load
        convolution and lag interpolation):
          * the integral of block j is the trapezoid sum over the fine
            intervals i that lie in it, K_j = sum_i h_i/2 (g_i + g_{i+1})
            (what cumsum and the difference at `take` do in `step_kernel`);
          * month m reads conv(t* - t_m), conv_a = sum_{j<=a} K_j lc_{a-j},
            interpolated linearly between the block ends a = j0, j1 (as in
            `_C`); months whose lag is not positive keep zero weights.
        No FFT: O(S M nf) and design-independent.
        """
        m = self.m
        tc, nblk, M = P_["tc"], P_["nblk"], m.times.size
        fine, take = fine_grid(tc)
        h = np.diff(fine)
        # interval [fine[i], fine[i+1]] lies in block blk[i]
        blk = np.searchsorted(take, np.arange(h.size), side="right")
        lv = np.flatnonzero(P_["live"])
        lags = P_["lags"][lv]
        j = np.searchsorted(tc, lags)
        j0 = np.clip(j - 1, 0, tc.size - 1)
        j1 = np.clip(j, 0, tc.size - 1)
        den = np.where(j1 > j0, tc[j1] - tc[j0], 1.0)
        w = np.where(j1 > j0, (lags - tc[j0]) / den, 0.0)
        Om = np.zeros((m.S, M, fine.size))
        for X in range(m.S):
            lc = P_["loads_c"][X]
            Lb = np.zeros((M, nblk))      # weight of K_j in month m's value
            for a, mi in enumerate(lv):
                Lb[mi, :j0[a] + 1] += (1.0 - w[a]) * lc[j0[a]::-1]
                Lb[mi, :j1[a] + 1] += w[a] * lc[j1[a]::-1]
            Q = Lb[:, blk] * (0.5 * h)[None, :]          # (M, intervals)
            Om[X, :, :-1] += Q                           # left ends g_i
            Om[X, :, 1:] += Q                            # right ends g_{i+1}
        return fine[1:], Om[:, :, 1:]

    def _depth_factor(self, kind, p, tau):
        """(n, nf) depth factor of population p's segments at z* (`_C`'s
        `kind`: "Z", "dZ" = dZ/dL of that factor, "dz" = dZ/dz*), at the
        population's own diffusivity."""
        m, alpha = self.m, self.m.soil_of(p)[0]
        L = m.pops[p].L
        d = (m.chat[:-1] * L)[:, None]
        H = (m.ratios * L)[:, None]
        t = tau[None, :]
        if kind == "Z":
            return Z_seg(self.z_soil, d, H, alpha, t)
        if kind == "dz":
            return dZ_dz(self.z_soil, d, H, alpha, t)
        return (dZ_dd(self.z_soil, d, H, alpha, t) * m.chat[:-1, None]
                + dZ_dH(self.z_soil, d, H, alpha, t) * m.ratios[:, None])

    def _radial(self, P_, p, tau, cols):
        """(Ne, n_members, ncol): sum_i base(r_ek, tau_i) cols[i, :] for the
        members k of population p.  base = C_lam R D is formed once per
        unique radius (rounded as in `_C`), in blocks of `_RADII_BLOCK`
        sorted radii.  R = exp(-r^2 / 4 alpha tau) / tau is exactly zero (the
        exponential underflows) for tau < r^2 / (4 alpha 746); a block leaves
        out these lags of its smallest radius, terms that are zero in the
        full sum (most of the lag grid at map distances).  Population p's own
        soil (planning tool, the soil and flow batch).

        planning tool (batch P1): base = `_radial_base` (the decay inside) and
        the cut at `_zero_lag` (the shifted exponent; r^2/(4 alpha 746) at v = 0)."""
        m = self.m
        r = P_["dist"][:, m.pops[p].members]
        r_u, inv = np.unique(np.round(r, 12), return_inverse=True)
        inv = inv.reshape(r.shape)
        alpha = m.soil_of(p)[0]
        tau0 = _zero_lag(r_u, self._speed(), alpha)   # base = 0 below
        out = np.empty((r_u.size, cols.shape[1]))
        for a in range(0, r_u.size, _RADII_BLOCK):
            rb = r_u[a:a + _RADII_BLOCK]
            i0 = int(np.searchsorted(tau, tau0[a]))
            base = self._radial_base(rb[:, None], tau[None, i0:], p)
            out[a:a + rb.size] = base @ cols[i0:]
            del base          # before the next block is formed
        return out[inv]

    def _separable(self, P_, components=None, sens=None):
        """
        The contracted responses in the separable form.  T (Ne, Nb) =
        `_contract(_C(P_), m.dq)`; with `components` also
          Tt   = the same with `over_tau=True` (position derivative),
          expl = {p: the same with kind="dZ", dL_pop=p} for every length
                 component's population,
          Uz   = the same with kind="dz" ("moving" depth only, else None),
          impl = (Ne, Nb, nc), `_contract(_C(P_), sens["dq"][ic])`.
        """
        m = self.m
        Ne, Nb = P_["dist"].shape
        tau, Om = self._time_weights(P_)
        eta = np.tensordot(m.dq, Om, axes=([0, 1], [0, 1]))       # (P, n, nf)
        out = {"T": np.zeros((Ne, Nb))}
        jac = components is not None
        if jac:
            nc = len(components)
            L_pops = sorted({c[1] for c in components if c[0] == "L"})
            moving = self.z_mode == "moving"
            dq_c = np.stack(sens["dq"]) if nc else np.zeros((0,) + m.dq.shape)
            out.update(Tt=np.zeros((Ne, Nb)),
                       expl={p: np.zeros((Ne, Nb)) for p in L_pops},
                       Uz=np.zeros((Ne, Nb)) if moving else None,
                       impl=np.zeros((Ne, Nb, nc)))
        for p, pop in enumerate(m.pops):
            Zf = self._depth_factor("Z", p, tau)
            zeta = np.einsum("si,si->i", eta[p], Zf)
            cols = [zeta]
            if jac:
                cols.append(zeta / tau)
                if p in L_pops:
                    cols.append(np.einsum("si,si->i", eta[p],
                                          self._depth_factor("dZ", p, tau)))
                if moving:
                    cols.append(np.einsum("si,si->i", eta[p],
                                          self._depth_factor("dz", p, tau)))
                # one zeta per component from its sensitivity increments
                eta_c = np.tensordot(dq_c[:, :, :, p, :], Om,
                                     axes=([1, 2], [0, 1]))          # (nc, n, nf)
                cols.extend(np.einsum("csi,si->ci", eta_c, Zf))
            res = self._radial(P_, p, tau, np.column_stack(cols))
            mem = pop.members
            out["T"][:, mem] = res[..., 0]
            if jac:
                out["Tt"][:, mem] = res[..., 1]
                k = 2
                if p in L_pops:
                    out["expl"][p][:, mem] = res[..., k]
                    k += 1
                if moving:
                    out["Uz"][:, mem] = res[..., k]
                    k += 1
                out["impl"][:, mem, :] = res[..., k:]
        return out

    def _dense(self, P_, components, sens):
        """The responses of `_separable` from the `_C` tensors (reference)."""
        m = self.m
        C = self._C(P_)
        out = {"T": self._contract(C, m.dq),
               "Tt": self._contract(self._C(P_, over_tau=True), m.dq),
               "expl": {p: self._contract(self._C(P_, kind="dZ", dL_pop=p), m.dq)
                        for p in sorted({c[1] for c in components if c[0] == "L"})},
               "Uz": (self._contract(self._C(P_, kind="dz"), m.dq)
                      if self.z_mode == "moving" else None)}
        impl = np.zeros(out["T"].shape + (len(components),))
        for ic in range(len(components)):
            impl[:, :, ic] = self._contract(C, sens["dq"][ic])
        out["impl"] = impl
        return out

    # -- per-sensor depths on the separable form (planning tool, 2026-11-15) --
    def _length_classes(self):
        """[(L, alpha, [p, ...])]: the populations by length and own soil
        diffusivity.  Equal length and soil, equal depth factor (d and H are
        fractions of L): coupled 2-D has one population per borehole and one
        shared length.  planning tool (the soil and flow batch): the soil is
        part of the class, since Z depends on alpha."""
        classes = {}
        for p, pop in enumerate(self.m.pops):
            key = (float(pop.L), float(self.m.soil_of(p)[0]))
            classes.setdefault(key, []).append(p)
        return [(L, a, pops) for (L, a), pops in classes.items()]

    def _depth_factor_z(self, kind, L, alpha, tau, z):
        """(len(z), n, len(tau)): the depth factor (`_C`'s `kind`: "Z", "dZ",
        "dz") of a population of length L and diffusivity alpha at one depth
        per row of `z` -- the elementwise expressions of `_C_persensor`."""
        m = self.m
        d = (m.chat[:-1] * L)[None, :, None]
        H = (m.ratios * L)[None, :, None]
        zz = np.asarray(z, float).reshape(-1, 1, 1)
        t = np.asarray(tau, float)[None, None, :]
        if kind == "Z":
            return Z_seg(zz, d, H, alpha, t)
        if kind == "dz":
            return dZ_dz(zz, d, H, alpha, t)
        return (dZ_dd(zz, d, H, alpha, t) * m.chat[:-1][None, :, None]
                + dZ_dH(zz, d, H, alpha, t) * m.ratios[None, :, None])

    def _first_lag(self, tau, r, alpha):
        """The first lag at which the radial factor at diffusivity alpha is not
        exactly zero for some radius of `r` (the exponential underflows below,
        as in `_radial`).  planning tool (batch P1): at `_zero_lag` of the
        smallest radius (the shifted exponent of the decay-inside factor)."""
        r_min = float(np.min(r))
        return int(np.searchsorted(tau, float(_zero_lag(r_min, self._speed(), alpha))))

    def _base(self, r, tau, p):
        """(nE, npm, len(tau)): the radial table base(r, tau) (`_radial_base`,
        the decay inside) of the raw radii `r` (nE, npm) in population p's own
        soil, bitwise the `base` of `_C_persensor`."""
        return self._radial_base(r[:, :, None], tau[None, None, :], p)

    def _persensor_setup(self, P_, rho=False):
        """
        The pieces of the per-sensor depth modes that the depth search and
        the evaluation share, formed once per `values` /
        `values_and_jacobian` call (no cache on the object): `tau`, `Om`
        (`_time_weights`), `eta` (P, n, nf), the length `classes` and, with
        `rho` (the "argmax" search), the radial `weights` of each class
        (`_radial_weights`).
        """
        tau, Om = self._time_weights(P_)
        eta = np.tensordot(self.m.dq, Om, axes=([0, 1], [0, 1]))   # (P, n, nf)
        sep = dict(tau=tau, Om=Om, eta=eta, classes=self._length_classes())
        if rho:
            sep["weights"] = self._radial_weights(P_, tau, eta, sep["classes"])
        return sep

    def _radial_weights(self, P_, tau, eta, classes):
        """
        Per length class, the sensors' radial weights of the depth search:
          ("rho", W)   W (len(pops), Ne, nf), W[j, e] = rho_{e,p} of the
                       class's j-th population p (classes of up to n
                       populations, e.g. the plants of a joint run);
          ("kappa", K) K (Ne, n, nf) = sum_{p in class} rho_{e,p} eta_p
                       (larger classes: coupled 2-D, one population per
                       borehole), so the memory stays within n x Ne x nf.
        rho_{e,p,i} = sum_{k in p} S_v(x_e, p_k) base(r_ek, tau_i), zero where
        R underflows for every member (those lags are not formed).
        """
        m = self.m
        Ne, nf, n = P_["dist"].shape[0], tau.size, m.n
        out = []
        for _L, alpha, pops in classes:
            kappa = len(pops) > n
            W = np.zeros((Ne, n, nf) if kappa else (len(pops), Ne, nf))
            for j, p in enumerate(pops):
                mem = m.pops[p].members
                step = max(1, int(_CHUNK_BYTES // (8 * nf * len(mem))))
                for a in range(0, Ne, step):
                    E = slice(a, min(a + step, Ne))
                    r = P_["dist"][E][:, mem]
                    i0 = self._first_lag(tau, r, alpha)
                    B = self._base(r, tau[i0:], p)
                    rho = (P_["Sv"][E][:, mem][:, None, :] @ B)[:, 0, :]
                    del B
                    if kappa:
                        W[E, :, i0:] += rho[:, None, :] * eta[p][None, :, i0:]
                    else:
                        W[j, E, i0:] = rho
            out.append(("kappa" if kappa else "rho", W))
        return out

    def _separable_persensor(self, P_, z, components=None, sens=None, sep=None):
        """
        The contracted responses of `_separable` (the same dict: T, and with
        `components` Tt, expl, impl; Uz None) with one depth per sensor row,
        z (Ne,) ("grid", "argmax").  Per chunk of sensors and population p:
          * B[e,k,i] = base(r_ek, tau_i) of the raw radii (`_base`, as
            `_C_persensor`), from the chunk's first lag at which R is not
            exactly zero (`_first_lag`);
          * zeta[e,i] = sum_s eta_{p,s,i} Z_{p,s}(z_e, tau_i) (the depth
            factor once per length class); T = B zeta, Tt = B (zeta/tau),
            expl[p] = B (the same with the "dZ" factor);
          * impl: C^X[e,k,s,m] = sum_i B[e,k,i] Z_{p,s}(z_e, tau_i) Om^X[m,i],
            one matrix product of (B Z) with the time weights, contracted with
            each component's sensitivity increments as `_contract_ne` does.
        The finite sums of `_C_persensor` + `_contract_ne` in another order.
        """
        m = self.m
        sep = self._persensor_setup(P_) if sep is None else sep
        tau, Om, eta = sep["tau"], sep["Om"], sep["eta"]
        nf, n, S, M = tau.size, m.n, m.S, m.times.size
        Ne, Nb = P_["dist"].shape
        z = np.asarray(z, float).reshape(-1)
        jac = components is not None
        nc = len(components) if jac else 0
        L_pops = sorted({c[1] for c in components if c[0] == "L"}) if jac else []
        out = {"T": np.zeros((Ne, Nb))}
        if jac:
            out.update(Tt=np.zeros((Ne, Nb)),
                       expl={p: np.zeros((Ne, Nb)) for p in L_pops},
                       Uz=None, impl=np.zeros((Ne, Nb, nc)))
        if nc:
            Om2 = Om.reshape(S * M, nf)                          # rows (X, m)
            dq_c = np.stack(sens["dq"])                          # (nc, S, M, P, n)
            # each population's increments, columns (s, X, m)
            dq_p = [dq_c[:, :, :, p, :].transpose(0, 3, 1, 2).reshape(nc, n * S * M)
                    for p in range(len(m.pops))]
        npm = max(len(pop.members) for pop in m.pops)
        per_sensor = 8 * nf * max(n, npm * n if nc else npm)
        step = max(1, int(_CHUNK_BYTES // per_sensor))
        for a in range(0, Ne, step):
            E = slice(a, min(a + step, Ne))
            for L, alpha, pops in sep["classes"]:
                r_of = {p: P_["dist"][E][:, m.pops[p].members] for p in pops}
                i0_of = {p: self._first_lag(tau, r_of[p], alpha) for p in pops}
                ic0 = min(i0_of.values())
                Zc = self._depth_factor_z("Z", L, alpha, tau[ic0:], z[E])
                dZc = (self._depth_factor_z("dZ", L, alpha, tau[ic0:], z[E])
                       if any(p in L_pops for p in pops) else None)
                for p in pops:
                    mem = m.pops[p].members
                    i0 = i0_of[p]
                    if i0 >= nf:
                        continue          # R is zero at every lag: all zero
                    t = tau[i0:]
                    B = self._base(r_of[p], t, p)                # (nE, npm, nf')
                    Zf = Zc[:, :, i0 - ic0:]                      # (nE, n, nf')
                    zeta = np.einsum("si,esi->ei", eta[p][:, i0:], Zf)
                    out["T"][E, mem] = (B @ zeta[:, :, None])[:, :, 0]
                    if not jac:
                        continue
                    out["Tt"][E, mem] = (B @ (zeta / t)[:, :, None])[:, :, 0]
                    if p in L_pops:
                        zd = np.einsum("si,esi->ei", eta[p][:, i0:],
                                       dZc[:, :, i0 - ic0:])
                        out["expl"][p][E, mem] = (B @ zd[:, :, None])[:, :, 0]
                    if nc:
                        nE, nk = B.shape[0], B.shape[1]
                        G = (B[:, :, None, :] * Zf[:, None, :, :]).reshape(-1, t.size)
                        C = (G @ Om2[:, i0:].T).reshape(nE * nk, n * S * M)
                        del G
                        out["impl"][E, mem, :] = (C @ dq_p[p].T).reshape(nE, nk, nc)
                    del B
        return out

    # ------------------------------------------------------------------
    def _contract(self, C, dq_src):
        """T[e, k] = sum_s sum_X sum_m dq^X_{p(k),s}(m) C^X[e,k,s,m]."""
        m = self.m
        T = np.zeros((self.eval_xy.shape[0], m.nb))
        for X in range(m.S):
            for p, pop in enumerate(m.pops):
                T[:, pop.members] += np.einsum(
                    'eksm,ms->ek', C[X][:, pop.members], dq_src[X][:, p, :])
        return T

    def _contract_ne(self, Ne, C, dq_src):
        """Like `_contract`, but with an explicit sensor count `Ne` instead
        of reading `self.eval_xy.shape[0]` -- needed for z_mode="argmax",
        where `_resolve_zstar`'s per-sensor refine calls this on a P_ sliced
        down to one sensor (`_slice_P`), so the result must be shaped for
        THAT slice, not the full sensor set."""
        m = self.m
        T = np.zeros((Ne, m.nb))
        for X in range(m.S):
            for p, pop in enumerate(m.pops):
                T[:, pop.members] += np.einsum(
                    'eksm,ms->ek', C[X][:, pop.members], dq_src[X][:, p, :])
        return T

    # -- z_mode="argmax": per-sensor tensor (no unique-radius dedup) --------
    def _C_persensor(self, P_, z_eval, kind="Z", over_tau=False, dL_pop=None):
        """Like `_C`, but for z_mode="argmax": `z_eval` is a (Ne,) array
        (one exact argmax depth per sensor, from `_resolve_zstar`), which
        breaks `_C`'s dedup-by-unique-radius optimisation -- two sensors at
        the same distance to a borehole no longer share one kernel
        evaluation once their z* differs. Operates directly on the full
        (Ne, npm) per-population distance matrix. `kind="dz"` (new, not in
        `_C`) is the z-derivative used by `_resolve_zstar`'s root-find.
        `Ne` is read from `P_['dist'].shape[0]`, not `self.eval_xy`, so this
        also works on a `_slice_P`-restricted P_ (one sensor at a time).
        planning tool (2026-11-15): used by kernel="dense" only (the
        reference of `_separable_persensor` and the separable search)."""
        m, S = self.m, self.m.S
        tc = P_["tc"]
        Ne, Nb, n, M = P_["dist"].shape[0], m.nb, m.n, m.times.size
        out = [np.zeros((Ne, Nb, n, M)) for _ in range(S)]
        for p, pop in enumerate(m.pops):
            if kind == "dZ" and dL_pop != p:
                continue
            # planning tool (the soil and flow batch): the source's own soil
            alpha = m.soil_of(p)[0]
            mem = pop.members
            r = P_["dist"][:, mem]                              # (Ne, npm)
            d_all = m.chat[:-1] * pop.L
            H_all = m.ratios * pop.L

            def g_seg(tau, s, p=p):
                """(Ne, npm, n_tau)."""
                tau = np.atleast_1d(np.asarray(tau, dtype=float))
                # planning tool (batch P1): the decay inside (`_radial_base`)
                base = self._radial_base(r[:, :, None], tau[None, None, :], p)
                if over_tau:
                    base = base / tau[None, None, :]
                if kind == "Z":
                    Zs = Z_seg(z_eval[:, None], d_all[s], H_all[s], alpha,
                              tau[None, :])
                elif kind == "dZ":
                    Zs = (dZ_dd(z_eval[:, None], d_all[s], H_all[s], alpha,
                               tau[None, :]) * m.chat[s]
                          + dZ_dH(z_eval[:, None], d_all[s], H_all[s], alpha,
                                 tau[None, :]) * m.ratios[s])
                else:  # "dz" -- the depth-argmax stationarity derivative
                    Zs = dZ_dz(z_eval[:, None], d_all[s], H_all[s], alpha,
                              tau[None, :])
                return base * Zs[:, None, :]        # broadcast over npm

            for s in range(n):
                K = step_kernel(lambda tau, sg=s: g_seg(tau, sg), tc)  # (Ne,npm,len(tc))
                for X in range(S):
                    conv = fftconvolve(K, P_["loads_c"][X][None, None, :],
                                       mode="full", axes=-1)[..., :P_["nblk"]]
                    vals = np.zeros((Ne, len(mem), M))
                    lv = P_["live"]
                    if np.any(lv):
                        j = np.searchsorted(tc, P_["lags"][lv])
                        j0 = np.clip(j - 1, 0, tc.size - 1)
                        j1 = np.clip(j, 0, tc.size - 1)
                        den = np.where(j1 > j0, tc[j1] - tc[j0], 1.0)
                        w = np.where(j1 > j0,
                                     (P_["lags"][lv] - tc[j0]) / den, 0.0)
                        vals[:, :, lv] = (conv[..., j0] * (1.0 - w)[None, None, :]
                                          + conv[..., j1] * w[None, None, :])
                    out[X][:, mem, s, :] = vals
        return out

    def _slice_P(self, P_, idx):
        """P_ restricted to a subset of sensors -- used by
        `_resolve_zstar`'s per-sensor refine so it does not recompute all Ne
        sensors' tensors at every root-find iterate of every OTHER sensor
        (which would make the refine cost O(Ne^2))."""
        Q = dict(P_)
        Q["diff"] = P_["diff"][idx]
        Q["dist"] = P_["dist"][idx]
        Q["Sv"] = P_["Sv"][idx]
        return Q

    def _zstar_dense(self, P_):
        """(scan, dG/dz of sensor e) of the depth search from `_C_persensor`
        (kernel="dense": the search before 2026-11-15, the reference).
        ``scan(z_grid, rows)``: rows None = all sensors (the reference
        evaluates all and returns the rows asked for)."""
        m = self.m
        Ne = self.eval_xy.shape[0]

        def scan(z_grid, rows=None):
            vals = np.empty((Ne, z_grid.size))
            for i, z in enumerate(z_grid):
                C = self._C_persensor(P_, np.full(Ne, z))
                T = self._contract_ne(Ne, C, m.dq)
                vals[:, i] = -np.sum(P_["Sv"] * T, axis=1)
            return vals if rows is None else vals[rows]

        def dgdz_of(e):
            Pe = self._slice_P(P_, [e])

            def dGdz(z, Pe=Pe):
                C = self._C_persensor(Pe, np.array([z]), kind="dz")
                T = self._contract_ne(1, C, m.dq)
                return -float(np.dot(Pe["Sv"][0], T[0]))
            return dGdz
        return scan, dgdz_of

    def _zstar_separable(self, sep):
        """(scan, dG/dz of sensor e) of the depth search on the separable
        form (module docstring): u_e(z) = - sum over the length classes of
        the radial weights (`_radial_weights`) times the depth factors at z.
        The scan is one matrix product per class (``scan(z_grid, rows)``:
        only those sensors' weights, None: all); dG/dz of sensor e forms
        kappa_e = sum_p rho_{e,p} eta_p once and, per brentq step, dZ/dz of
        each class on the lags at which the sensor's weights are not zero."""
        m = self.m
        tau, eta = sep["tau"], sep["eta"]
        classes, weights = sep["classes"], sep["weights"]
        nf = tau.size
        Ne = (weights[0][1].shape[0] if weights[0][0] == "kappa"
              else weights[0][1].shape[1])
        # first lag at which a weight of the sensor is not zero (before it,
        # every term is exactly zero)
        live = np.zeros((Ne, nf), bool)
        for kind, W in weights:
            live |= np.any(W != 0.0, axis=1 if kind == "kappa" else 0)
        first = np.where(live.any(axis=1), np.argmax(live, axis=1), nf)
        del live
        # planning tool (the soil and flow batch): (d, H, alpha) of each class
        seg = [((m.chat[:-1] * L)[:, None], (m.ratios * L)[:, None], alpha)
               for L, alpha, _pops in classes]

        def scan(z_grid, rows=None):
            ne = Ne if rows is None else len(rows)
            vals = np.zeros((ne, z_grid.size))
            for (L, alpha, pops), (kind, W) in zip(classes, weights):
                Zg = self._depth_factor_z("Z", L, alpha, tau, z_grid)   # (ng, n, nf)
                if kind == "kappa":
                    Wr = W if rows is None else W[rows]
                    vals -= Wr.reshape(ne, -1) @ Zg.reshape(z_grid.size, -1).T
                else:
                    for j, p in enumerate(pops):
                        zeta = np.einsum("si,gsi->gi", eta[p], Zg)
                        vals -= (W[j] if rows is None else W[j][rows]) @ zeta.T
            return vals

        def dgdz_of(e):
            i0 = int(first[e])
            t = tau[None, i0:]
            ke = []
            for (_L, _alpha, pops), (kind, W) in zip(classes, weights):
                if kind == "kappa":
                    k = W[e, :, i0:]
                else:
                    k = sum(W[j, e, None, i0:] * eta[p][:, i0:]
                            for j, p in enumerate(pops))
                ke.append(np.ascontiguousarray(k))
            memo = {}     # brentq evaluates the bracket ends again

            def dGdz(z):
                f = memo.get(z)
                if f is None:
                    f = 0.0
                    for k, (d, H, a) in zip(ke, seg):
                        f += np.vdot(k, dZ_dz(z, d, H, a, t))
                    f = memo[z] = -float(f)
                return f
            return dGdz
        return scan, dgdz_of

    def _resolve_zstar(self, P_, n_grid=25, z_max_mult=1.5, max_doublings=6,
                       sep=None):
        """
        Per-sensor argmax depth z*_e (Ne,): the exact argmax over z of
        |DeltaT_soil| at each sensor, for the CURRENT design's actual
        per-population depth profiles. Mirrors `coupled_soil.
        CoupledSoilConstraint._resolve_zstar` exactly (see that docstring
        for why the bracket is found empirically, not analytically): a
        coarse grid scan of |G(z)| over [0, z_max] (z_max starting at
        `z_max_mult * max_p(L_p)` -- the longest population, since a
        multi-length field's sandwiching bound spans up to the longest
        source -- and DOUBLING on failure, raising if still unbracketed),
        then a per-sensor `brentq` refine of the analytic dG/dz = 0
        (`dZ_dz`) within the bracketing grid interval.

        planning tool (2026-11-15): G and dG/dz on the separable form
        (`_zstar_separable`, `sep` = `_persensor_setup(P_, rho=True)`, formed
        here when not given); kernel="dense" keeps `_C_persensor`
        (`_zstar_dense`).  The search itself is the same code for both.
        Records `last_zstar` and `last_zstar_branch`.

        planning tool (batch T3, speed-up d): the search is
        `optigeos_v2.depth_search.argmax_depths` -- the range is doubled per
        sensor, so a sensor's depth depends on its own row only; bit for bit
        the former search where no sensor needs a wider range.  Also records
        `last_zstar_level` (the doublings per sensor).
        """
        m = self.m
        Ne = self.eval_xy.shape[0]
        L_max = max(pop.L for pop in m.pops)
        if self.kernel == "dense":
            scan, dgdz_of = self._zstar_dense(P_)
        else:
            if sep is None or "weights" not in sep:
                sep = self._persensor_setup(P_, rho=True)
            scan, dgdz_of = self._zstar_separable(sep)
        z_star, branch, level = argmax_depths(
            Ne, z_max_mult * L_max, scan, dgdz_of, n_grid=n_grid,
            max_doublings=max_doublings,
            what=f"MultiPopSoilConstraint (start range {z_max_mult}*max(L))")
        self.last_zstar, self.last_zstar_branch = z_star.copy(), branch
        self.last_zstar_level = level
        return z_star

    # ------------------------------------------------------------------
    #  Groups: one sensor set + one SOURCE mask per constraint family
    # ------------------------------------------------------------------
    #  `groups` is a list of dicts with optional keys
    #      rows : indices into eval_xy   (None -> every sensor)
    #      mask : (Nb,) 0/1 over the SOURCE boreholes (None -> every borehole)
    #  Soil constraint 1 of the multi-system note is one group per system,
    #  `mask` selecting that system's boreholes; soil constraint 2 is a single
    #  group with `mask=None` on the hull sensors.  The masks restrict the
    #  SOURCES only: the increments dq they multiply are those of the fully
    #  coupled solve, and the sum over system drivers is untouched, so
    #  u^{X<-X} is NOT what a solo model of X would return.
    #  Every group shares one evaluation, which is what the whole split costs.
    _ALL = [{"rows": None, "mask": None}]

    @staticmethod
    def _reduce(Uek, W, groups):
        """(e,k)-resolved value/Jacobian -> stacked constraint rows."""
        us, Js = [], []
        for g in groups:
            mk = g.get("mask")
            if mk is None:
                u, J = -Uek.sum(axis=1), -W.sum(axis=1)
            else:
                mk = np.asarray(mk, float)
                u, J = -(Uek @ mk), -np.einsum("ekc,k->ec", W, mk)
            rows = g.get("rows")
            if rows is not None:
                r = np.asarray(rows, int)
                u, J = u[r], J[r]
            us.append(u); Js.append(J)
        return np.concatenate(us), np.vstack(Js)

    def _z_for_persensor(self, P_, sep=None):
        """The (Ne,) z array for "argmax"/"grid" mode -- solved via
        `_resolve_zstar` or read straight from the externally supplied
        `z_grid`, respectively (see this class's docstring).  `sep`: the
        `_persensor_setup` of this call, shared with the search."""
        if self.z_mode == "argmax":
            return self._resolve_zstar(P_, sep=sep)
        return self.z_grid

    def values(self, time_hourly, t_eval_idx=-1, _P=None, _C=None,
               groups=None):
        m = self.m
        P_ = self._prep(time_hourly, t_eval_idx) if _P is None else _P
        if self.z_mode in ("argmax", "grid") and (_C is not None
                                                  or self.kernel == "dense"):
            z_star = self._z_for_persensor(P_)
            C = self._C_persensor(P_, z_star) if _C is None else _C
            Uek = P_["Sv"] * self._contract_ne(self.eval_xy.shape[0], C, m.dq)
        elif self.z_mode in ("argmax", "grid"):
            # planning tool (2026-11-15): the separable per-sensor form
            sep = self._persensor_setup(P_, rho=self.z_mode == "argmax")
            z_star = self._z_for_persensor(P_, sep)
            Uek = P_["Sv"] * self._separable_persensor(P_, z_star, sep=sep)["T"]
        elif _C is not None or self.kernel == "dense":
            C = self._C(P_) if _C is None else _C
            Uek = P_["Sv"] * self._contract(C, m.dq)
        else:
            Uek = P_["Sv"] * self._separable(P_)["T"]
        if groups is None:
            return -np.sum(Uek, axis=1)
        u, _ = self._reduce(Uek, np.zeros(Uek.shape + (0,)), groups)
        return u

    # ------------------------------------------------------------------
    def values_and_jacobian(self, time_hourly, components, t_eval_idx=-1,
                            sens=None, groups=None):
        persensor = self.z_mode in ("argmax", "grid")
        if persensor and self.kernel == "dense":
            return self._values_and_jacobian_persensor(
                time_hourly, components, t_eval_idx, sens, groups)
        m = self.m
        P_ = self._prep(time_hourly, t_eval_idx)
        if sens is None:
            sens = m.sensitivities(components)
        # planning tool: the contracted responses, separable (default) or
        # from the `_C` tensors (reference); per-sensor depths (2026-11-15):
        # at each sensor's own depth, z* of "argmax" frozen (envelope theorem,
        # `_values_and_jacobian_persensor`)
        if persensor:
            sep = self._persensor_setup(P_, rho=self.z_mode == "argmax")
            resp = self._separable_persensor(
                P_, self._z_for_persensor(P_, sep), components, sens, sep)
        else:
            resp = (self._dense if self.kernel == "dense" else self._separable)(
                P_, components, sens)
        T, Tt, impl = resp["T"], resp["Tt"], resp["impl"]
        v = np.asarray(m.g["advection_vector"], float)
        Ne, Nb = self.eval_xy.shape[0], m.nb
        Uek = P_["Sv"] * T
        W = np.zeros((Ne, Nb, len(components)))
        for ic, comp in enumerate(components):
            if comp[0] == "L":
                W[:, :, ic] = P_["Sv"] * (resp["expl"][comp[1]] + impl[:, :, ic])
            else:
                i, c = comp[1], comp[2]
                alpha = P_["alpha_k"][i]      # planning tool: borehole i's own soil
                W[:, :, ic] = P_["Sv"] * impl[:, :, ic]
                W[:, i, ic] += P_["Sv"][:, i] * (
                    -(v[c] / (2.0 * alpha)) * T[:, i]
                    + (P_["diff"][:, i, c] / (2.0 * alpha)) * Tt[:, i])
        if self.z_mode == "moving":
            # planning tool: z* = sum_p w_p L_p moves with the lengths --
            # d u / d L_p gains (d u / d z*) * w_p
            Uz = P_["Sv"] * resp["Uz"]
            for ic, comp in enumerate(components):
                if comp[0] == "L" and self.z_weights[comp[1]] != 0.0:
                    W[:, :, ic] += Uz * self.z_weights[comp[1]]
        return self._reduce(Uek, W, groups or self._ALL)

    # -- value + Jacobian, z_mode="argmax" or "grid" ------------------------
    def _values_and_jacobian_persensor(self, time_hourly, components,
                                       t_eval_idx=-1, sens=None, groups=None):
        """Structurally identical to `values_and_jacobian` above (same
        `_reduce`, same `m.sensitivities()` contraction, same explicit
        position-derivative formula, and -- unlike coupled_1d -- the SAME
        `dZ_dd`/`dZ_dH` combination for the L column, since that was always
        a fixed-z derivative here: only `_C` -> `_C_persensor` (no
        unique-radius dedup, since z varies per sensor) and `_contract` ->
        `_contract_ne` (explicit Ne) actually change -- see this class's
        docstring. Serves both "argmax" (z* solved) and "grid" (z externally
        supplied) via `_z_for_persensor`.

        planning tool (2026-11-15): only for kernel="dense", the reference
        of the separable per-sensor path of `values_and_jacobian`
        (`_separable_persensor`)."""
        m = self.m
        P_ = self._prep(time_hourly, t_eval_idx)
        z_star = self._z_for_persensor(P_)
        Ne, Nb = self.eval_xy.shape[0], m.nb

        C = self._C_persensor(P_, z_star)
        T = self._contract_ne(Ne, C, m.dq)
        if sens is None:
            sens = m.sensitivities(components)
        Ct = self._C_persensor(P_, z_star, over_tau=True)
        Tt = self._contract_ne(Ne, Ct, m.dq)
        v = np.asarray(m.g["advection_vector"], float)
        Uek = P_["Sv"] * T
        W = np.zeros((Ne, Nb, len(components)))
        for ic, comp in enumerate(components):
            if comp[0] == "L":
                dC = self._C_persensor(P_, z_star, kind="dZ", dL_pop=comp[1])
                expl = self._contract_ne(Ne, dC, m.dq)
                impl = self._contract_ne(Ne, C, sens["dq"][ic])
                W[:, :, ic] = P_["Sv"] * (expl + impl)
            else:
                i, c = comp[1], comp[2]
                alpha = P_["alpha_k"][i]      # planning tool: borehole i's own soil
                impl = self._contract_ne(Ne, C, sens["dq"][ic])
                W[:, :, ic] = P_["Sv"] * impl
                W[:, i, ic] += P_["Sv"][:, i] * (
                    -(v[c] / (2.0 * alpha)) * T[:, i]
                    + (P_["diff"][:, i, c] / (2.0 * alpha)) * Tt[:, i])
        return self._reduce(Uek, W, groups or self._ALL)
