# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
coupled_soil.py -- soil-temperature constraint for the coupled-1D model,
with analytic design Jacobian.

THE CONSTRAINT
--------------
The optimiser needs Delta T_soil at a set of sensor points x_e (typically the
property boundary), at the end of the horizon, CONSISTENT with the solved
axial flux profile -- the sensor-side analogue of
`axial_flux_profile/soil_map_axial.py`'s meshgrid map:

    u_e(t*) = -(L Nb) sum_k S_ek  sum_{m,s} dq_s(m) * C_s(r_ek, t* - t_{m-1})

    C_s(r, u)   = (qbar' conv gZ_s(r))(u)          monthly-lumped convolution
    gZ_s(r,tau) = C_lam * R(r,tau) * D(tau) * Z(z_eval; edge_s, H_s, tau)
    S_ek        = exp(<x_e - p_k, v> / 2 alpha),   r_ek = |x_e - p_k|
    z_eval      = z_frac * L   (default mid-depth, as the inherited map)

The monthly lumping mirrors the ORIGINAL optimiser-grade
`calculate_DeltaT_soil_temperature` ("For optimization, use lumped version"):
boundary sensors sit far from the field, where the kernel is smooth on the
monthly scale.  Sign convention: u_e < 0 under net extraction (an actual
temperature change, as in soil_map_axial.py); the constraint is the symmetric
|u_e| <= Delta T_max, so only consistency matters.

For a uniform profile (dq(1) = 1/(L Nb), rest 0) the segment kernels
telescope, sum_s Z(z; edge_s, H_s, tau) = Z(z; 0, L, tau), and u_e collapses
onto the original solver's sensor formula (up to its block-snap vs. this
module's lag interpolation of the coarse convolution).

THE JACOBIAN
------------
d u_e / d theta splits into

  explicit position (borehole k = i only, same structure as the original):
      d/dp_i [S_ei T_ei] = S_ei [ -(v/2a) T_ei + (x_e - p_i)/(2a) T'_ei ],
      T' built with the R/tau kernel;
  explicit L: the load factor q/(L Nb) and the (L Nb) prefactor cancel; what
      remains is the kernel derivative dgZ_s/dL (all vertical lengths,
      including z_eval, scale linearly with L -- the same four-Gaussian
      formula as the fluid case);
  implicit (both L and positions): through the profile increments dq, i.e.
      the SAME forward-sensitivity marches already used by the fluid
      Jacobian (`CoupledJacobian.march_sensitivities`, LU factors reused):
      the contribution is A_e : dDq_eta with the design-independent tensor
      A_e[m,s] = -(L Nb) sum_k S_ek C_s(r_ek, t* - t_{m-1}).

The derivative of the *whole* model is exact for the model as implemented
(lumped convolution, lag interpolation included) and is FD-verified in
`test_fd_soil.py`.

PER-SENSOR DEPTHS ON THE SEPARABLE FORM (planning tool, 2026-11-15, speed-up E)
----------------------------------------------------------------------------
The modes with one depth per sensor ("grid": the tool's start / fixed depth;
"argmax": each sensor's worst depth) evaluated `_C_tensor_persensor`: per
segment and call a kernel on all (sensor, borehole) pairs x about 4100 lags,
a cumulative sum and an FFT -- and the depth search did that for 25 depths
plus about 12 brentq steps per sensor.  The time part of C_s (step
integration on the fine lag grid, convolution with the block-mean load,
interpolation at the lags t* - t_{m-1}) is linear and design-independent, so
with time weights Om[m, i] (`step_kernel.step_kernel_weights`)

    C_ek[s, m]  = sum_i base(r_ek, tau_i) Z_s(z_e, tau_i) Om[m, i],
    eta_s,i     = sum_m dq_s(m) Om[m, i],   zeta_e,i = sum_s eta_s,i Z_s(z_e, tau_i),
    T_ek        = sum_i base(r_ek, tau_i) zeta_e,i,
    rho_e,i     = sum_k S_ek base(r_ek, tau_i),
    u_e(z)      = -(L Nb) rho_e . zeta(z),   d u_e/dz = -(L Nb) rho_e . zeta^{dz}(z),
    A[e, m, s]  = -(L Nb) sum_i rho_e,i Z_s(z_e, tau_i) Om[m, i]

(`_separable_persensor`, `_resolve_zstar`): the finite sums of the per-sensor
tensors in another order, round-off apart.  `kernel="dense"` keeps the
per-sensor tensors as the reference.

SHARED DEPTH ON THE SEPARABLE FORM (planning tool, batch T3, speed-up c)
--------------------------------------------------------------------------
"fraction" (z = z_frac L, the moving depth of the projects saved before batch
9 and of S2_*) and "absolute" (a fixed z) evaluated the dense `_C_tensor`: per
segment a step kernel on all unique radii, an FFT per radius and the lag
interpolation, three times per Jacobian (7.8 s of 8.3 s per evaluation on the
16-BHE start design of S2_systemdesign).  With one depth z for every sensor the
depth factor is common, zeta_i = sum_s eta_s,i Z_s(z, tau_i), so on the unique
radii r_u

    T_u    = sum_i base(r_u, tau_i) zeta_i,          (Tp_u: zeta_i / tau_i,
    TdL_u  = sum_i base(r_u, tau_i) zeta^{dL}_i       zeta^{dL}: dZ_s/dL of the mode)
    rho_e,i = sum_k S_ek base(r_ek, tau_i),   A[e, m, s] = -(L Nb) sum_i rho_e,i Z_s(z, tau_i) Om[m, i]

(`_separable_shared`, chunks of sorted radii from their first lag at which R is
not zero): 0.49 s per evaluation, within 8.9e-16 K of the dense values and
3.3e-16 of the Jacobian's largest entry.  `kernel="dense"` keeps `_C_tensor` as
the reference; every mode is separable by default.

LENGTH ONLY (planning tool, batch T3, speed-up b): `values_and_jacobian(...,
length_only=True)` returns the length column alone (J (Ne, 1)), with the one
sensitivity march of the length (`CoupledJacobian.march_sensitivity_L`) instead
of 1 + 2 Nb; `coupled_optimization_manager.LengthOnlyOptimizer` reads its dR/dL
from it.

WORST DEPTH PER SENSOR (planning tool, batch T3, speed-up d): the "argmax"
search widens the depth range per sensor (`optigeos_v2.depth_search`); the
doublings of the last search are kept in `last_zstar_level`.

OVERFLOW-FREE ADVECTION (planning tool, batch P1; PE-03, V-26): S_ek =
exp(<x_e - p_k, v>/2 alpha) overflowed for |v.(x_e - p_k)|/2 alpha > 709.78
("the model gives non-finite soil_u"). With the exact identity
(`optigeos_v2.advection`)

    exp(v.d/2 alpha) R(r, tau) D(tau)
        = exp((v.d - |v| r)/2 alpha) * exp(-(r - |v| tau)^2/4 alpha tau)/tau,

S_ek is now the shift factor exp((v.d - |v| r)/2 alpha) <= 1 and every radial
table ("base", `_radial`) is C_lam exp(-(r - |v| tau)^2/4 alpha tau)/tau with
the decay D inside (not applied a second time). Every product S_ek * T_ek, the
explicit position derivative S_ei [-(v/2a) T_ei + (x_e - p_i)/(2a) T'_ei] and
rho_e = sum_k S_ek base(r_ek) are the former values term by term; the radial
tables still depend on r only (unique radii, separable forms unchanged). The
first-lag cut-off (`_first_lag`) uses the shifted exponent.
"""
import numpy as np
from scipy.signal import fftconvolve

from optigeos_v2 import advection
from optigeos_v2.depth_search import argmax_depths
from optigeos_v2.step_kernel import block_steps, step_kernel, step_kernel_weights

from optigeos_v2.gradients.coupled_gradient import (
    CoupledJacobian, _DZ_segment_dL, _DZ_segment_dL_fixed_z, _Z_segment,
    _dZ_segment_dz)

#: planning tool: exp(-x) underflows to exactly 0.0 in double precision for
#: x > 745.2 (the radial factor exp(-(r - |v| tau)^2/4 alpha tau)/tau is zero
#: below the smaller root tau_- of (r - |v| tau)^2 = 4 alpha tau 746, see
#: `CoupledSoilConstraint._first_lag`; r^2/(4 alpha 746) at v = 0).
_EXP_ZERO = 746.0

#: planning tool (2026-11-15): the largest array of one chunk of sensors in
#: the per-sensor depth modes [bytes].
_CHUNK_BYTES = 32 * 2 ** 20


class CoupledSoilConstraint:
    """
    Parameters
    ----------
    solver   : BHEFieldSolverCoupled (built for the design being evaluated)
    eval_xy  : (Ne, 2) sensor coordinates
    cj       : optional CoupledJacobian for the same solver -- required for
               `values_and_jacobian`, not for `values`.
    z_frac   : evaluation depth as a fraction of L (0.5 = mid-depth). Only
               used when `z_mode="fraction"` (the default, unchanged
               behaviour).
    z_abs    : evaluation depth as an ABSOLUTE, physical depth [m], the same
               for every sensor. Only used when `z_mode="absolute"` --
               needed for the "uniform 2-D grid" sensor-placement mode
               (`src/sensor_placement.py`), which evaluates several FIXED
               absolute depths spanning [0, max_k L_k] rather than one
               depth that scales with L.
    z_grid   : (Ne,) array, one ABSOLUTE depth per row of `eval_xy` (NOT
               shared across sensors, unlike `z_abs`). Only used when
               `z_mode="grid"` -- the "uniform 2-D grid" sensor-placement
               mode (`src/sensor_placement.uniform_grid_sensors`): `eval_xy`
               there has each physical (x,y) sensor REPEATED once per depth
               level, and `z_grid` carries that level per row.
    z_mode   : "fraction" (default) evaluates every sensor at the shared
               depth `z_frac * L`, exactly as before. "absolute" evaluates
               every sensor at the shared depth `z_abs` (a fixed physical
               depth, independent of L). "grid" evaluates each ROW of
               `eval_xy` at its own entry of `z_grid` (still a fixed,
               externally supplied depth, not solved for). "argmax" instead
               resolves each sensor's own EXACT argmax depth z*_e -- the
               depth that maximises |DeltaT_soil| at that sensor, given the
               design's actual (non-uniform, marched) flux profile -- via a
               grid-scan + bracketed root-find (`_resolve_zstar`,
               theory_argmax_z_multisource.tex's Theorem-1-style approach,
               adapted to this model's segmented kernel: see that file and
               theory_sensor_placement.tex in
               `case_studies/max_deltaT_depth/`). "grid" and "argmax" share
               the same per-sensor evaluation path (`_separable_persensor`;
               `_C_tensor_persensor` with kernel="dense")
               and only differ in how `P["z_eval"]` (an (Ne,) array either
               way) is obtained -- see `_prep`. The position-derivative code
               is untouched across all four modes; the L-derivative uses
               `_DZ_segment_dL_fixed_z` instead of `_DZ_segment_dL` in
               "absolute", "grid" AND "argmax" mode (picked inside
               `_C_tensor`/`_C_tensor_persensor` based on `z_mode`), because
               in none of those three does z scale with L, so the dz/dL
               term the "fraction"-mode derivative bakes in must not be
               reintroduced -- see `_DZ_segment_dL_fixed_z`'s docstring.
    kernel   : planning tool (2026-11-15). "separable" (default) evaluates
               every mode in the separable form of the module docstring: the
               per-sensor modes "grid" and "argmax" (values, Jacobian and the
               depth search) and, since batch T3, the shared-depth modes
               "fraction" and "absolute" (`_separable_shared`); "dense" keeps
               `_C_tensor_persensor` / `_C_tensor` -- the references of
               `test/checks/soil_depth_check.py` and
               `test/checks/core_grad_check.py`, to be removed after one
               stage.  The depth search (`optigeos_v2.depth_search`) is the
               same for both.
    """

    def __init__(self, solver, eval_xy, cj=None, z_frac=0.5, z_abs=None,
                 z_grid=None, z_mode="fraction", hrs_block=730,
                 kernel="separable"):
        if z_mode not in ("fraction", "absolute", "grid", "argmax"):
            raise ValueError("z_mode must be 'fraction', 'absolute', 'grid' "
                             f"or 'argmax', got {z_mode!r}")
        if kernel not in ("separable", "dense"):
            raise ValueError(f"kernel must be 'separable' or 'dense', got {kernel!r}")
        self.kernel = kernel
        # planning tool: the per-sensor depths of the most recent "argmax"
        # search and how each was found ("brentq", "fallback", "lo", "hi");
        # a record for checks and reports, never read by the evaluation;
        # batch T3: also how often each sensor's range was doubled
        self.last_zstar = None
        self.last_zstar_branch = None
        self.last_zstar_level = None
        if z_mode == "absolute" and z_abs is None:
            raise ValueError("z_mode='absolute' needs z_abs")
        if z_mode == "grid" and z_grid is None:
            raise ValueError("z_mode='grid' needs z_grid")
        self.s = solver
        self.k = solver.axial_kernel
        self.cj = cj
        self.eval_xy = np.asarray(eval_xy, float)
        if z_mode == "grid" and len(z_grid) != len(self.eval_xy):
            raise ValueError(f"z_grid has {len(z_grid)} entries, expected "
                             f"one per row of eval_xy ({len(self.eval_xy)})")
        self.z_grid = None if z_grid is None else np.asarray(z_grid, float)
        self.z_frac = float(z_frac)
        self.z_abs = None if z_abs is None else float(z_abs)
        self.z_mode = z_mode
        self.hrs_block = int(hrs_block)
        self.k.step_response()          # ensures _dq

    # -- shared pieces -----------------------------------------------------
    def _prep(self, time_hourly, t_eval_idx):
        s, k = self.s, self.k
        L, nb, n, M = k.L, k.nb, k.n_seg, k.times.size
        th = np.asarray(time_hourly, float)
        Nt = len(th)
        dt = th[1] - th[0]
        # planning tool: hrs_block is hours; the block in steps of time_hourly
        hb = block_steps(self.hrs_block, th)
        n_blocks = int(np.ceil(Nt / hb))
        tc = np.arange(1, n_blocks + 1) * hb * dt
        qp = s.q_base / (L * nb)
        loads_pad = np.pad(qp, (0, n_blocks * hb - Nt), "edge")
        loads_c = np.mean(loads_pad.reshape(-1, hb), axis=1)

        t_star = float(th[t_eval_idx])
        te = np.concatenate(([0.0], k.times))[:M]
        lags = t_star - te                       # (M,)
        live = lags > 0.0

        diff = self.eval_xy[:, None, :] - k.pos[None, :, :]   # x_e - p_k
        dist = np.linalg.norm(diff, axis=2)                   # (Ne, Nb)
        r_u, inv = np.unique(dist, return_inverse=True)
        inv = inv.reshape(dist.shape)
        v = s.advection_vector
        S = self._shift(diff, dist)

        pref = 1.0 / (4.0 * np.pi * s.ks)
        # No D_c / R_c here any more: the kernel is now evaluated on the
        # quadrature grid inside `_C_tensor`, not on the coarse nodes.

        P = dict(L=L, nb=nb, n=n, M=M, dt=dt, hb=hb, tc=tc,
                  loads_c=loads_c, n_blocks=n_blocks, lags=lags, live=live,
                  diff=diff, dist=dist, r_u=r_u, inv=inv, S=S,
                  pref=pref, v=v)
        if self.z_mode == "argmax":
            if self.kernel == "separable":
                # planning tool: shared by the search and the evaluation
                P["sep"] = self._persensor_setup(P, rho=True)
            P["z_eval"] = self._resolve_zstar(P)   # (Ne,) -- see docstring
        elif self.z_mode == "grid":
            P["z_eval"] = self.z_grid              # (Ne,) externally supplied
        elif self.z_mode == "absolute":
            P["z_eval"] = self.z_abs               # scalar, fixed physical depth
        else:
            P["z_eval"] = self.z_frac * L          # scalar, unchanged default
        return P

    def _C_tensor(self, P, dL_kernel=False, radial_over_tau=False):
        """C[u, s, m] = interp_{lag} of conv(loads_c, gZ_s(r_u)); variants:
        dL_kernel -> d gZ/dL; radial_over_tau -> extra 1/tau factor."""
        k, s = self.k, self.s
        n = P["n"]
        tc, loads_c = P["tc"], P["loads_c"]
        nu, nc = P["r_u"].size, P["n_blocks"]
        C = np.zeros((nu, n, P["M"]))
        lag_live = P["lags"][P["live"]]
        # linear interp weights on the (uniform) coarse grid, clamped left
        j = np.searchsorted(tc, lag_live)
        j0 = np.clip(j - 1, 0, nc - 1)
        j1 = np.clip(j, 0, nc - 1)
        denom = np.where(j1 > j0, tc[j1] - tc[j0], 1.0)
        w = np.where(j1 > j0, (lag_live - tc[j0]) / denom, 0.0)

        def g_seg(tau, seg):
            """(nu, n_tau) sensor kernel for one depth segment."""
            tau = np.atleast_1d(np.asarray(tau, dtype=float))
            base = self._radial(P, P["r_u"][:, None], tau[None, :])
            if radial_over_tau:
                base = base / tau[None, :]
            if dL_kernel:
                # "fraction" mode: z = z_frac*L scales with L (_DZ_segment_dL).
                # "absolute" mode: z is a FIXED physical depth, independent
                # of L -- must use the fixed-z derivative, exactly as
                # "argmax" mode does (see _DZ_segment_dL_fixed_z's docstring).
                if self.z_mode == "fraction":
                    Zs = _DZ_segment_dL(P["z_eval"], k.edges[seg], k.H[seg],
                                        P["L"], s.alpha, tau)
                else:
                    Zs = _DZ_segment_dL_fixed_z(P["z_eval"], k.edges[seg],
                                                k.H[seg], P["L"], s.alpha, tau)
            else:
                Zs = _Z_segment(P["z_eval"], k.edges[seg], k.H[seg],
                                s.alpha, tau)
            return base * Zs[None, :]

        for seg in range(n):
            # CHANGED (Section 8): each monthly block integrated exactly;
            # `* (hb * dt)` is now carried inside K.
            K = step_kernel(lambda tau, sg=seg: g_seg(tau, sg), tc)
            conv = fftconvolve(K, loads_c[None, :], mode="full",
                               axes=1)[:, :nc]
            C[:, seg, P["live"]] = conv[:, j0] * (1 - w) + conv[:, j1] * w
        return C

    # -- z_mode="argmax": per-sensor tensor (no unique-radius dedup) --------
    def _C_tensor_persensor(self, P, dL_kernel=False, dz_kernel=False,
                             radial_over_tau=False):
        """Like `_C_tensor`, but for z_mode="argmax": `P['z_eval']` is a
        (Ne,) array (one exact argmax depth per sensor, from
        `_resolve_zstar`), which breaks `_C_tensor`'s dedup-by-unique-radius
        optimisation -- two sensors at the same distance to a borehole no
        longer share one kernel evaluation once their z* differs. Operates
        directly on the full (Ne, Nb) distance matrix. Returns C shaped
        (Ne, Nb, n, M) -- already the "C_ek" the "fraction"-mode code gathers
        via `C[P['inv']]`, so no such gather is needed here.
        planning tool (2026-11-15): used by kernel="dense" only (the
        reference of `_separable_persensor` and the separable search)."""
        k, s = self.k, self.s
        n = P["n"]
        tc, loads_c = P["tc"], P["loads_c"]
        Ne, nb = P["dist"].shape
        nc = P["n_blocks"]
        C = np.zeros((Ne, nb, n, P["M"]))
        lag_live = P["lags"][P["live"]]
        j = np.searchsorted(tc, lag_live)
        j0 = np.clip(j - 1, 0, nc - 1)
        j1 = np.clip(j, 0, nc - 1)
        denom = np.where(j1 > j0, tc[j1] - tc[j0], 1.0)
        w = np.where(j1 > j0, (lag_live - tc[j0]) / denom, 0.0)
        z_eval = P["z_eval"]                       # (Ne,)

        def g_seg(tau, seg):
            """(Ne, Nb, n_tau)."""
            tau = np.atleast_1d(np.asarray(tau, dtype=float))
            base = self._radial(P, P["dist"][:, :, None], tau[None, None, :])
            if radial_over_tau:
                base = base / tau[None, None, :]
            if dL_kernel:
                Zs = _DZ_segment_dL_fixed_z(z_eval[:, None], k.edges[seg],
                                            k.H[seg], P["L"], s.alpha,
                                            tau[None, :])
            elif dz_kernel:
                Zs = _dZ_segment_dz(z_eval[:, None], k.edges[seg], k.H[seg],
                                    s.alpha, tau[None, :])
            else:
                Zs = _Z_segment(z_eval[:, None], k.edges[seg], k.H[seg],
                                s.alpha, tau[None, :])
            return base * Zs[:, None, :]            # broadcast over Nb

        for seg in range(n):
            K = step_kernel(lambda tau, sg=seg: g_seg(tau, sg), tc)  # (Ne,Nb,len(tc))
            conv = fftconvolve(K, loads_c[None, None, :], mode="full",
                               axes=-1)[..., :nc]
            C[:, :, seg, P["live"]] = conv[..., j0] * (1 - w) + conv[..., j1] * w
        return C

    # -- per-sensor depths on the separable form (planning tool, 2026-11-15) --
    def _persensor_setup(self, P, rho=False):
        """
        tau (nf,), the time weights Om (M, nf) with
            C_ek[s, m] = sum_i base(r_ek, tau_i) Z_s(z_e, tau_i) Om[m, i]
        for the `_C_tensor_persensor` of this P (the block integrals of
        `step_kernel` transposed by `step_kernel_weights`, times the
        convolution with the block-mean load and the interpolation at the
        lags, as there), eta (n, nf) = dq^T Om and, with `rho` (the "argmax"
        search), the radial weights rho (Ne, nf) (`_rho`).
        """
        tc, nblk, M = P["tc"], P["n_blocks"], P["M"]
        lc = P["loads_c"]
        lv = np.flatnonzero(P["live"])
        lags = P["lags"][lv]
        j = np.searchsorted(tc, lags)
        j0 = np.clip(j - 1, 0, nblk - 1)
        j1 = np.clip(j, 0, nblk - 1)
        den = np.where(j1 > j0, tc[j1] - tc[j0], 1.0)
        w = np.where(j1 > j0, (lags - tc[j0]) / den, 0.0)
        Lb = np.zeros((nblk, M))         # weight of block integral j in month m
        for a, mi in enumerate(lv):
            Lb[:j0[a] + 1, mi] += (1.0 - w[a]) * lc[j0[a]::-1]
            Lb[:j1[a] + 1, mi] += w[a] * lc[j1[a]::-1]
        tau, om = step_kernel_weights(tc, Lb)             # (nf,), (nf, M)
        Om = np.ascontiguousarray(om.T)                   # (M, nf)
        sep = dict(tau=tau, Om=Om, eta=self.k._dq.T @ Om)
        if rho:
            sep["rho"] = self._rho(P, tau)
        return sep

    def _first_lag(self, tau, r):
        """The first lag at which the radial factor of `_radial`,
        exp(-(r - |v| tau)^2/4 alpha tau)/tau, is not exactly zero for some
        distance of `r` (the exponential underflows below).

        planning tool (batch P1): with the decay inside the radial factor the
        exponent is (r - |v| tau)^2/4 alpha tau, not r^2/4 alpha tau, so a cut
        on r alone would drop terms that are not zero when v > 0. It exceeds
        E = _EXP_ZERO exactly below the smaller root of
            |v|^2 tau^2 - (2 r |v| + 4 alpha E) tau + r^2 = 0,
            tau_-(r) = 2 r^2 / (2 r |v| + 4 alpha E + sqrt(4 alpha E (4 r |v| + 4 alpha E))),
        r^2/(4 alpha E) at v = 0 (the former cut). tau_- grows with r, so the
        smallest distance gives the first lag (and a chunk of sorted radii
        whose smallest has none has no larger one either). The skipped lags
        are those of the tau grid below tau_-: the exponent exceeds E at every
        one of them. The shift factor exp((v.d - |v| r)/2 alpha) <= 1 adds
        (|v| r - v.d)/2 alpha >= 0 to the exponent of the product; it is left
        out (lower bound 0), so only terms that are exactly zero are skipped.
        """
        r_min = float(np.min(r))
        vm = float(np.linalg.norm(np.asarray(self.s.advection_vector, float)))
        a4e = 4.0 * self.s.alpha * _EXP_ZERO
        vr = 2.0 * r_min * vm
        tau_lo = 2.0 * r_min ** 2 / (vr + a4e + np.sqrt(a4e * (2.0 * vr + a4e)))
        return int(np.searchsorted(tau, tau_lo))

    def _shift(self, diff, dist):
        """S_ek (Ne, Nb) of the differences x_e - p_k `diff` (Ne, Nb, 2) and the
        distances `dist` (Ne, Nb): exp((v.d - |v| r)/2 alpha) <= 1 (planning
        tool, batch P1, `advection.shift_factor`). The rest of the former
        exp(v.d/2 alpha), exp(|v| r/2 alpha), and the decay D are in the radial
        factor (`_radial`): no overflow at any velocity."""
        return advection.shift_factor(diff, dist, self.s.advection_vector, self.s.alpha)

    def _radial(self, P, r, tau):
        """C_lam exp(-(r - |v| tau)^2/4 alpha tau)/tau for r and tau broadcast
        against each other: the radial table of every sensor kernel, with the
        decay D(tau) and exp(|v| r/2 alpha) inside (planning tool, batch P1,
        `advection.decayed_radial`); times P["S"] (`advection.shift_factor`)
        it is the former C_lam R(r, tau) D(tau) exp(v.d/2 alpha)."""
        return P["pref"] * advection.decayed_radial(r, P["v"], self.s.alpha, tau)

    def _base(self, P, r, tau):
        """(nE, Nb, len(tau)): the radial table `_radial` of the distances `r`
        (nE, Nb), bitwise the `base` of `_C_tensor_persensor`."""
        return self._radial(P, r[:, :, None], tau[None, None, :])

    def _rho(self, P, tau):
        """(Ne, nf): rho_e,i = sum_k S_ek base(r_ek, tau_i), per chunk of
        sensors from the chunk's first lag at which R is not zero."""
        Ne, nb = P["dist"].shape
        rho = np.zeros((Ne, tau.size))
        step = max(1, int(_CHUNK_BYTES // (8 * tau.size * nb)))
        for a in range(0, Ne, step):
            E = slice(a, min(a + step, Ne))
            r = P["dist"][E]
            i0 = self._first_lag(tau, r)
            B = self._base(P, r, tau[i0:])
            rho[E, i0:] = (P["S"][E][:, None, :] @ B)[:, 0, :]
        return rho

    def _separable_persensor(self, P, jac=False):
        """
        The per-sensor responses at the depths P["z_eval"] (Ne,): T (Ne, Nb)
        (= einsum("eksm,ms->ek", _C_tensor_persensor(P), dq)) and, with
        `jac`, Tp (the 1/tau kernel), A (Ne, M, n) (the implicit coupling
        tensor of `values_and_jacobian`) and udL (Ne,) = sum_k S_ek TdL_ek
        (the fixed-z length kernel), per chunk of sensors: base of the raw
        distances from the chunk's first non-zero lag, the depth factor once
        per distinct depth of the chunk ("grid": usually one).
        """
        k, s = self.k, self.s
        sep = P.get("sep")
        if sep is None:
            sep = self._persensor_setup(P)
        tau, Om, eta = sep["tau"], sep["Om"], sep["eta"]
        Ne, nb = P["dist"].shape
        n, M, nf = P["n"], P["M"], tau.size
        z = np.broadcast_to(np.asarray(P["z_eval"], float), (Ne,))
        # segment s spans [edges[s], edges[s] + H[s]] (edges has n + 1 entries)
        edges, H = k.edges[:n][None, :, None], k.H[None, :, None]
        scale = P["L"] * nb
        out = {"T": np.zeros((Ne, nb))}
        if jac:
            out.update(Tp=np.zeros((Ne, nb)), A=np.zeros((Ne, M, n)),
                       udL=np.zeros(Ne))
        step = max(1, int(_CHUNK_BYTES // (8 * nf * max(nb, n))))
        for a in range(0, Ne, step):
            E = slice(a, min(a + step, Ne))
            r = P["dist"][E]
            i0 = self._first_lag(tau, r)
            if i0 >= nf:
                continue                  # R is zero at every lag: all zero
            t = tau[i0:]
            B = self._base(P, r, t)                               # (nE, Nb, nf')
            zu, zi = np.unique(z[E], return_inverse=True)
            Zf = _Z_segment(zu[:, None, None], edges, H, s.alpha,
                            t[None, None, :])[zi]                 # (nE, n, nf')
            zeta = np.einsum("si,esi->ei", eta[:, i0:], Zf)
            out["T"][E] = (B @ zeta[:, :, None])[:, :, 0]
            if not jac:
                continue
            out["Tp"][E] = (B @ (zeta / t)[:, :, None])[:, :, 0]
            rho = (P["S"][E][:, None, :] @ B)[:, 0, :]             # (nE, nf')
            del B
            G = (rho[:, None, :] * Zf).reshape(-1, t.size)        # rows (e, s)
            out["A"][E] = (-scale * (G @ Om[:, i0:].T)).reshape(
                -1, n, M).transpose(0, 2, 1)
            del G
            dZf = _DZ_segment_dL_fixed_z(zu[:, None, None], edges, H, P["L"],
                                         s.alpha, t[None, None, :])[zi]
            out["udL"][E] = np.einsum(
                "ei,ei->e", rho, np.einsum("si,esi->ei", eta[:, i0:], dZf))
        return out

    # -- shared depth on the separable form (planning tool, batch T3) ----------
    def _separable_shared(self, P, jac=False):
        """
        The responses at the shared depth P["z_eval"] (a scalar: "fraction",
        "absolute") on the unique radii P["r_u"]: T_u (nu,) (=
        einsum("usm,ms->u", _C_tensor(P), dq)) and, with `jac`, Tp_u (the
        1/tau kernel), TdL_u (the length kernel of the mode: z = z_frac L
        moves with L in "fraction", z is fixed in "absolute") and A (Ne, M, n),
        the implicit coupling tensor -(L Nb) sum_k S_ek C_ek[s, m].  Per chunk
        of the sorted radii from the chunk's first lag at which R is not zero
        (`_first_lag`; once a chunk's smallest radius has none, the larger
        ones have none either).
        """
        k, s = self.k, self.s
        sep = P.get("sep")
        if sep is None:
            sep = P["sep"] = self._persensor_setup(P)
        tau, Om, eta = sep["tau"], sep["Om"], sep["eta"]
        n, M, nf = P["n"], P["M"], tau.size
        z = float(P["z_eval"])
        edges, H = k.edges[:n][:, None], k.H[:, None]
        Zf = _Z_segment(z, edges, H, s.alpha, tau[None, :])               # (n, nf)
        zeta = np.einsum("si,si->i", eta, Zf)                              # (nf,)
        r_u, inv, S = P["r_u"], P["inv"], P["S"]
        nu = r_u.size
        Ne, nb = S.shape
        out = {"T_u": np.zeros(nu)}
        if jac:
            dz_fun = _DZ_segment_dL if self.z_mode == "fraction" else _DZ_segment_dL_fixed_z
            zeta_dL = np.einsum("si,si->i", eta,
                                dz_fun(z, edges, H, P["L"], s.alpha, tau[None, :]))
            zeta_p = zeta / tau
            out.update(Tp_u=np.zeros(nu), TdL_u=np.zeros(nu))
            rho = np.zeros((Ne, nf))
            e_of = np.broadcast_to(np.arange(Ne)[:, None], (Ne, nb)).ravel()
            inv_f, S_f = inv.ravel(), S.ravel()
        step = max(1, int(_CHUNK_BYTES // (8 * nf)))
        for a in range(0, nu, step):
            b = min(a + step, nu)
            i0 = self._first_lag(tau, r_u[a:b])      # r_u is sorted: the chunk's smallest
            if i0 >= nf:
                break                                # every larger radius is zero as well
            t = tau[i0:]
            B = self._radial(P, r_u[a:b, None], t[None, :])                # (nu', nf')
            out["T_u"][a:b] = B @ zeta[i0:]
            if not jac:
                continue
            out["Tp_u"][a:b] = B @ zeta_p[i0:]
            out["TdL_u"][a:b] = B @ zeta_dL[i0:]
            # rho_e += sum over the pairs (e, k) whose radius is in this chunk
            sel = (inv_f >= a) & (inv_f < b)
            Sm = np.zeros((Ne, b - a))
            np.add.at(Sm, (e_of[sel], inv_f[sel] - a), S_f[sel])
            rho[:, i0:] += Sm @ B
        if jac:
            scale = P["L"] * P["nb"]
            A = np.zeros((Ne, M, n))
            est = max(1, int(_CHUNK_BYTES // (8 * nf * n)))
            for a in range(0, Ne, est):
                E = slice(a, min(a + est, Ne))
                G = (rho[E][:, None, :] * Zf[None]).reshape(-1, nf)       # rows (e, s)
                A[E] = (-scale * (G @ Om.T)).reshape(-1, n, M).transpose(0, 2, 1)
            out["A"] = A
        return out

    def _slice_P(self, P, idx):
        """P restricted to a subset of sensors -- used by `_resolve_zstar`'s
        per-sensor refine so it does not recompute all Ne sensors' tensors at
        every root-find iterate of every OTHER sensor (which would make the
        refine cost O(Ne^2))."""
        Q = dict(P)
        Q["diff"] = P["diff"][idx]
        Q["dist"] = P["dist"][idx]
        Q["S"] = P["S"][idx]
        return Q

    def _resolve_zstar(self, P, n_grid=25, z_max_mult=1.5, max_doublings=6):
        """
        Per-sensor argmax depth z*_e (Ne,): the exact argmax over z of
        |DeltaT_soil| at each sensor, for the CURRENT design's actual
        (marched, segmented) flux profile. There is no elementary closed
        form here (contrast `case_studies/max_deltaT_depth/kernels.py`'s
        toy model), so the bracket is found empirically rather than trusted
        analytically (theory_sensor_placement.tex / theory_argmax_z_
        multisource.tex's Theorem 1 do not transfer as a PROOF to this
        segmented setting -- see the plan's Part A.2):

          1. a coarse grid scan of |G(z)| over [0, z_max], z_max starting at
             `z_max_mult * L` and DOUBLING (up to `max_doublings` times) for
             a sensor whose discrete argmax sits on the grid's upper boundary
             -- mirrors `kernels.single_source_zstar`'s robustness fix, and
             RAISES rather than silently returning a boundary value if no
             interior maximum is ever found;
          2. a per-sensor `brentq` refine of the analytic dG/dz = 0
             (`_dZ_segment_dz`) within the bracketing grid interval found in
             step 1.

        planning tool (2026-11-15): G and dG/dz on the separable form
        (`_zstar_separable`, from P["sep"] = `_persensor_setup(P, rho=True)`,
        formed here when missing); kernel="dense" keeps
        `_C_tensor_persensor` (`_zstar_dense`).  The search itself is the
        same code for both.  Records `last_zstar` and `last_zstar_branch`.

        planning tool (batch T3, speed-up d): the search is
        `optigeos_v2.depth_search.argmax_depths`: the range is doubled per
        sensor (only the sensors whose maximum lies on the top of the grid
        are scanned again), so a sensor's depth depends on its own row only;
        bit for bit the former search where no sensor needs a wider range.
        Also records `last_zstar_level` (the doublings per sensor).
        """
        Ne = self.eval_xy.shape[0]
        L = P["L"]
        if self.kernel == "dense":
            scan, dgdz_of = self._zstar_dense(P)
        else:
            if "rho" not in (P.get("sep") or {}):
                P["sep"] = self._persensor_setup(P, rho=True)
            scan, dgdz_of = self._zstar_separable(P)
        z_star, branch, level = argmax_depths(
            Ne, z_max_mult * L, scan, dgdz_of, n_grid=n_grid,
            max_doublings=max_doublings,
            what=f"CoupledSoilConstraint (start range {z_max_mult}*L)")
        self.last_zstar, self.last_zstar_branch = z_star.copy(), branch
        self.last_zstar_level = level
        return z_star

    def _zstar_dense(self, P):
        """(scan, dG/dz of sensor e) of the depth search from
        `_C_tensor_persensor` (kernel="dense": the search before
        2026-11-15, the reference).  ``scan(z_grid, rows)``: rows None = all
        sensors (the reference evaluates all and returns the rows asked for)."""
        Ne = self.eval_xy.shape[0]

        def scan(z_grid, rows=None):
            vals = np.empty((Ne, z_grid.size))
            for i, z in enumerate(z_grid):
                Pz = dict(P)
                Pz["z_eval"] = np.full(Ne, z)
                C = self._C_tensor_persensor(Pz)
                T_ek = np.einsum("eksm,ms->ek", C, self.k._dq)
                vals[:, i] = -P["L"] * P["nb"] * np.sum(P["S"] * T_ek, axis=1)
            return vals if rows is None else vals[rows]

        def dgdz_of(e):
            Pe = self._slice_P(P, [e])

            def dGdz(z, Pe=Pe):
                Pz = dict(Pe)
                Pz["z_eval"] = np.array([z])
                C = self._C_tensor_persensor(Pz, dz_kernel=True)  # (1,Nb,n,M)
                T_k = np.einsum("ksm,ms->k", C[0], self.k._dq)
                return -P["L"] * P["nb"] * np.dot(Pe["S"][0], T_k)
            return dGdz
        return scan, dgdz_of

    def _zstar_separable(self, P):
        """(scan, dG/dz of sensor e) of the depth search on the separable
        form (module docstring): the scan is one matrix product of the radial
        weights rho with the depth factors of all depths (``rows``: only those
        sensors' weights, None: all); dG/dz of sensor e
        forms kappa_e = rho_e eta once and, per brentq step, dZ/dz on the
        lags at which rho_e is not zero (the terms before are exactly zero)."""
        k, s = self.k, self.s
        sep = P["sep"]
        tau, eta, rho = sep["tau"], sep["eta"], sep["rho"]
        nf, n = tau.size, P["n"]
        scale = P["L"] * P["nb"]
        live = rho != 0.0
        first = np.where(live.any(axis=1), np.argmax(live, axis=1), nf)
        del live
        edges, H = k.edges[:n], k.H

        def scan(z_grid, rows=None):
            Zg = _Z_segment(z_grid[:, None, None], edges[None, :, None],
                            H[None, :, None], s.alpha, tau[None, None, :])
            zeta = np.einsum("si,gsi->gi", eta, Zg)               # (ng, nf)
            return -scale * ((rho if rows is None else rho[rows]) @ zeta.T)

        def dgdz_of(e):
            i0 = int(first[e])
            t = tau[None, i0:]
            ke = np.ascontiguousarray(rho[e, None, i0:] * eta[:, i0:])   # (n, nf')
            memo = {}     # brentq evaluates the bracket ends again

            def dGdz(z):
                f = memo.get(z)
                if f is None:
                    f = memo[z] = -scale * float(np.vdot(
                        ke, _dZ_segment_dz(z, edges[:, None], H[:, None], s.alpha, t)))
                return f
            return dGdz
        return scan, dgdz_of

    # -- value -------------------------------------------------------------
    def values(self, time_hourly, t_eval_idx=-1, _P=None, _C=None):
        P = self._prep(time_hourly, t_eval_idx) if _P is None else _P
        scale = P["L"] * P["nb"]
        if self.z_mode in ("argmax", "grid"):
            if _C is None and self.kernel == "separable":
                # planning tool (2026-11-15): the separable per-sensor form
                T_ek = self._separable_persensor(P)["T"]
            else:
                C = self._C_tensor_persensor(P) if _C is None else _C
                T_ek = np.einsum("eksm,ms->ek", C, self.k._dq)
            return -scale * np.sum(P["S"] * T_ek, axis=1)
        if _C is None and self.kernel == "separable":
            # planning tool (batch T3): the separable shared-depth form
            T_ek = self._separable_shared(P)["T_u"][P["inv"]]
            return -scale * np.sum(P["S"] * T_ek, axis=1)
        C = self._C_tensor(P) if _C is None else _C
        Dq = self.k._dq                                        # (M, n)
        T_u = np.einsum("usm,ms->u", C, Dq)                    # (nu,)
        T_ek = T_u[P["inv"]]                                   # (Ne, Nb)
        return -scale * np.sum(P["S"] * T_ek, axis=1)

    # -- value + Jacobian ---------------------------------------------------
    def values_and_jacobian(self, time_hourly, t_eval_idx=-1, length_only=False):
        """
        ``(u (Ne,), J)``: the values and their design Jacobian, J (Ne, 1 + 2 Nb)
        with the columns [L, p_x^1, p_y^1, ...].

        planning tool (batch T3, speed-up b): with ``length_only`` J is the
        length column alone, (Ne, 1), from the one sensitivity march of the
        length (`CoupledJacobian.march_sensitivity_L`) and without the
        position columns -- the dR/dL of `LengthOnlyOptimizer`.  The separable
        forms compute it directly; kernel="dense" slices the full Jacobian
        (the reference).
        """
        if self.cj is None:
            raise ValueError("values_and_jacobian needs a CoupledJacobian")
        if self.kernel == "dense":
            if self.z_mode in ("argmax", "grid"):
                u, J = self._values_and_jacobian_persensor(time_hourly, t_eval_idx)
            else:
                u, J = self._values_and_jacobian_dense(time_hourly, t_eval_idx)
            return (u, J[:, :1]) if length_only else (u, J)
        if self.z_mode in ("argmax", "grid"):
            return self._values_and_jacobian_separable(time_hourly, t_eval_idx,
                                                       length_only=length_only)
        return self._values_and_jacobian_shared(time_hourly, t_eval_idx,
                                                length_only=length_only)

    # -- value + Jacobian, shared depth, separable (batch T3) ------------------
    def _values_and_jacobian_shared(self, time_hourly, t_eval_idx=-1,
                                    length_only=False):
        """`_values_and_jacobian_dense` ("fraction" / "absolute") on the
        separable form (`_separable_shared`): the same u, A tensor, length
        column (with the mode's dZ/dL) and position columns, the tensors
        replaced by their contractions."""
        s, cj = self.s, self.cj
        P = self._prep(time_hourly, t_eval_idx)
        resp = self._separable_shared(P, jac=True)
        inv = P["inv"]
        T_ek, Tp_ek, A = resp["T_u"][inv], resp["Tp_u"][inv], resp["A"]
        nb = P["nb"]
        Ne = self.eval_xy.shape[0]
        scale = P["L"] * nb
        alpha = s.alpha
        u = -scale * np.sum(P["S"] * T_ek, axis=1)
        sens_L = (cj.march_sensitivity_L() if length_only
                  else cj.march_sensitivities()["L"])
        J = np.zeros((Ne, 1 if length_only else 1 + 2 * nb))
        # ---- L column: kernel dL (load factor and prefactor cancel) + profile
        J[:, 0] = (-scale * np.sum(P["S"] * resp["TdL_u"][inv], axis=1)
                   + np.einsum("ems,ms->e", A, sens_L))
        if length_only:
            return u, J
        sens = cj.march_sensitivities()
        # ---- position columns ---------------------------------------------
        for i in range(nb):
            for c in range(2):
                col = 1 + 2 * i + c
                expl = -scale * P["S"][:, i] * (
                    -(P["v"][c] / (2.0 * alpha)) * T_ek[:, i]
                    + (P["diff"][:, i, c] / (2.0 * alpha)) * Tp_ek[:, i])
                J[:, col] = expl + np.einsum("ems,ms->e", A, sens[(i, c)])
        return u, J

    # -- value + Jacobian, shared depth, dense (the reference) -----------------
    def _values_and_jacobian_dense(self, time_hourly, t_eval_idx=-1):
        """"fraction" / "absolute" on the dense `_C_tensor` (kernel="dense",
        before batch T3 the only form; the reference of
        `_values_and_jacobian_shared`)."""
        s, k, cj = self.s, self.k, self.cj
        P = self._prep(time_hourly, t_eval_idx)
        C = self._C_tensor(P)
        Dq = k._dq
        nb, n, M = P["nb"], P["n"], P["M"]
        Ne = self.eval_xy.shape[0]
        scale = P["L"] * nb
        alpha = s.alpha

        u = self.values(time_hourly, t_eval_idx, _P=P, _C=C)

        # per-(e,k) profile-weighted responses
        T_u = np.einsum("usm,ms->u", C, Dq)
        T_ek = T_u[P["inv"]]                                   # (Ne, Nb)
        Cp = self._C_tensor(P, radial_over_tau=True)
        Tp_u = np.einsum("usm,ms->u", Cp, Dq)
        Tp_ek = Tp_u[P["inv"]]

        # implicit coupling tensor A[e, m, s] = -scale sum_k S_ek C_ek[s, m]
        C_ek = C[P["inv"]]                                     # (Ne, Nb, n, M)
        A = -scale * np.einsum("ek,eksm->ems", P["S"], C_ek)   # (Ne, M, n)

        sens = cj.march_sensitivities()

        J = np.zeros((Ne, 1 + 2 * nb))

        # ---- L column ----------------------------------------------------
        # load-factor and prefactor terms cancel exactly; what remains is the
        # kernel dL and the profile sensitivity.
        CdL = self._C_tensor(P, dL_kernel=True)
        TdL_u = np.einsum("usm,ms->u", CdL, Dq)
        J[:, 0] = -scale * np.sum(P["S"] * TdL_u[P["inv"]], axis=1) \
            + np.einsum("ems,ms->e", A, sens["L"])

        # ---- position columns --------------------------------------------
        for i in range(nb):
            for c in range(2):
                col = 1 + 2 * i + c
                expl = -scale * P["S"][:, i] * (
                    -(P["v"][c] / (2.0 * alpha)) * T_ek[:, i]
                    + (P["diff"][:, i, c] / (2.0 * alpha)) * Tp_ek[:, i])
                J[:, col] = expl + np.einsum("ems,ms->e", A, sens[(i, c)])

        return u, J

    # -- value + Jacobian, z_mode="argmax" ----------------------------------
    def _values_and_jacobian_persensor(self, time_hourly, t_eval_idx=-1):
        """Structurally identical to `values_and_jacobian` above (same A
        tensor, same `march_sensitivities()` contraction, same explicit
        position-derivative formula -- the envelope theorem means none of
        that changes when z is an adaptive z*(theta) instead of z_frac*L,
        theory_sensor_placement.tex Sec. 2). The two real differences are:
        (a) `_C_tensor_persensor` (no unique-radius dedup, since z* varies
        per sensor) in place of `_C_tensor` + the `[P['inv']]` gather, and
        (b) `_DZ_segment_dL_fixed_z` in place of `_DZ_segment_dL` for the L
        column, since z* must be held FIXED w.r.t. L (see that function's
        docstring for why the "fraction"-mode derivative would be wrong
        here).

        planning tool (2026-11-15): only for kernel="dense", the reference
        of `_values_and_jacobian_separable`."""
        s, k, cj = self.s, self.k, self.cj
        P = self._prep(time_hourly, t_eval_idx)
        C = self._C_tensor_persensor(P)                        # (Ne,Nb,n,M)
        Dq = k._dq
        nb, n, M = P["nb"], P["n"], P["M"]
        Ne = self.eval_xy.shape[0]
        scale = P["L"] * nb
        alpha = s.alpha

        T_ek = np.einsum("eksm,ms->ek", C, Dq)                 # (Ne, Nb)
        u = -scale * np.sum(P["S"] * T_ek, axis=1)

        Cp = self._C_tensor_persensor(P, radial_over_tau=True)
        Tp_ek = np.einsum("eksm,ms->ek", Cp, Dq)

        # implicit coupling tensor A[e, m, s] = -scale sum_k S_ek C_ek[s, m]
        A = -scale * np.einsum("ek,eksm->ems", P["S"], C)      # (Ne, M, n)

        sens = cj.march_sensitivities()

        J = np.zeros((Ne, 1 + 2 * nb))

        # ---- L column: fixed-z kernel derivative --------------------------
        CdL = self._C_tensor_persensor(P, dL_kernel=True)
        TdL_ek = np.einsum("eksm,ms->ek", CdL, Dq)
        J[:, 0] = -scale * np.sum(P["S"] * TdL_ek, axis=1) \
            + np.einsum("ems,ms->e", A, sens["L"])

        # ---- position columns (identical structure to "fraction" mode) ----
        for i in range(nb):
            for c in range(2):
                col = 1 + 2 * i + c
                expl = -scale * P["S"][:, i] * (
                    -(P["v"][c] / (2.0 * alpha)) * T_ek[:, i]
                    + (P["diff"][:, i, c] / (2.0 * alpha)) * Tp_ek[:, i])
                J[:, col] = expl + np.einsum("ems,ms->e", A, sens[(i, c)])

        return u, J

    # -- value + Jacobian, per-sensor depths, separable (2026-11-15) ---------
    def _values_and_jacobian_separable(self, time_hourly, t_eval_idx=-1,
                                       length_only=False):
        """`_values_and_jacobian_persensor` on the separable form
        (`_separable_persensor`): the same u, A tensor, fixed-z L column and
        position columns (envelope theorem: z* frozen), the per-sensor
        tensors replaced by their contractions.  ``length_only`` (batch T3):
        the L column alone, from the length's sensitivity march only."""
        s, cj = self.s, self.cj
        P = self._prep(time_hourly, t_eval_idx)
        resp = self._separable_persensor(P, jac=True)
        T_ek, Tp_ek, A = resp["T"], resp["Tp"], resp["A"]
        nb = P["nb"]
        Ne = self.eval_xy.shape[0]
        scale = P["L"] * nb
        alpha = s.alpha
        u = -scale * np.sum(P["S"] * T_ek, axis=1)

        sens_L = (cj.march_sensitivity_L() if length_only
                  else cj.march_sensitivities()["L"])
        J = np.zeros((Ne, 1 if length_only else 1 + 2 * nb))
        # ---- L column: fixed-z kernel derivative --------------------------
        J[:, 0] = -scale * resp["udL"] + np.einsum("ems,ms->e", A, sens_L)
        if length_only:
            return u, J
        sens = cj.march_sensitivities()
        # ---- position columns (identical structure to "fraction" mode) ----
        for i in range(nb):
            for c in range(2):
                col = 1 + 2 * i + c
                expl = -scale * P["S"][:, i] * (
                    -(P["v"][c] / (2.0 * alpha)) * T_ek[:, i]
                    + (P["diff"][:, i, c] / (2.0 * alpha)) * Tp_ek[:, i])
                J[:, col] = expl + np.einsum("ems,ms->e", A, sens[(i, c)])
        return u, J
