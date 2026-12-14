# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
multipop_optimization.py -- optimisation drivers for the two multi-population
extensions of the coupled-1D framework.

Both problems minimise total drilled length subject to the fluid-temperature
envelope at the critical time indices, the soil-temperature bound at the
property-boundary sensors, and geometric bounds, using ANALYTIC Jacobians
for every temperature constraint (multipop_kernel + multipop_soil).

Because the depth profiles depend on the design, the coupled model is
REBUILT at every new design vector; `MultiPopEvaluator` caches every
quantity at that point so scipy's separate fun/jac calls cost one build.

planning tool (Batch 13, 2026-11-22): `peaks` {X: peak_pulse.PeakEvents}
adds the peak events of a monthly load table.  A system's critical ids then
live in E-space: ids < nt are time indices, ids >= nt its events (nt + k).
Without peaks every path is unchanged.

planning tool (batch P1, OW-01): `fluid_shift` {X: E-space array} moves the
point the fluid limits of system X apply to away from the outlet: the checked
temperature is T_out - s_X (s_X = w q_X / C_f,X, w = 1 BHE inlet, 0.5 mean;
one value per time index, then one per peak event of X).  The critical
indices of X are chosen on T_out - s_X and its fluid rows (the outlet,
unchanged) get the bounds T_min + s_X[idx] / T_max + s_X[idx].  Without it
(None, or a system not in the dict) every path is unchanged, bit for bit.
"""
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import minimize, NonlinearConstraint, Bounds

from optigeos_v2 import nlp
from optigeos_v2.multipop.multipop_soil import MultiPopSoilConstraint
from optigeos_v2.peak_pulse import PulseResponse

__all__ = ["MultiPopEvaluator", "solve_per_bhe_lengths", "solve_two_systems",
           "MultiSystemSpec", "solve_multi_systems", "soil_precheck",
           "critical_indices", "moving_z_weights"]


class MultiPopEvaluator:
    """
    build_fn(x)      -> a built + marched MultiPopCoupledModel
    components       -> design components, in the order of x
    crit_idx[X]      -> list of time indices constrained for system X
    fluid_bases      -> planning tool (2026-11-15, speed-up D): the dict of
                        adjoint bases of the fluid rows
                        (`MultiPopCoupledModel.outlet_and_jacobian_at`); a
                        caller passes one dict to every evaluator of a run so
                        that later solves (exchange rounds) reuse the rows
                        they share.  None: a dict of this evaluator.
    peaks, l_cols    -> planning tool (Batch 13): {X: PeakEvents} and
                        {X: design column of L_X} (after the tie; a system
                        without a column has no length derivative).  crit_idx
                        then holds E ids (>= nt: events of X).  None: as before.
    """

    def __init__(self, build_fn, components, time_sec, crit_idx,
                 eval_xy=None, z_soil=50.0, z_mode="fixed", z_grid=None,
                 hrs_block=730, verbose=True, soil_groups=None, tie=None,
                 t_eval_idx=-1, z_weights=None, fluid_bases=None, peaks=None,
                 l_cols=None):
        self.peaks = peaks
        self.l_cols = l_cols
        self.build_fn = build_fn
        self.components = list(components)
        self.time_sec = np.asarray(time_sec, float)
        self.crit_idx = crit_idx
        self.eval_xy = None if eval_xy is None else np.asarray(eval_xy, float)
        self.z_soil, self.z_mode = float(z_soil), z_mode
        self.z_grid = None if z_grid is None else np.asarray(z_grid, float)
        self.hrs_block = int(hrs_block)
        self.verbose = verbose
        # soil_groups: list of dicts(rows, mask) over `eval_xy`; see
        # MultiPopSoilConstraint.  None -> one group, all sensors, all sources.
        self.soil_groups = soil_groups
        # tie: (n_components, n_design) prolongation applied to every Jacobian.
        # It is the matrix T (+) I of Eq. (13) of theory_multi_system.tex, which
        # turns block-level derivatives into design-level ones when several
        # profile blocks share one design length (the coupled-2D ansatz).
        self.tie = None if tie is None else np.asarray(tie, float)
        self.t_eval_idx = int(t_eval_idx)
        # planning tool: z_mode="moving" weights (z* = sum_p w_p L_p)
        self.z_weights = None if z_weights is None else np.asarray(z_weights, float)
        self.fluid_bases = {} if fluid_bases is None else fluid_bases
        self.last_x = None
        self.n_builds = 0

    def _tied(self, J):
        return J if self.tie is None else J @ self.tie

    def _ensure(self, x):
        x = np.asarray(x, float)
        if self.last_x is not None and np.array_equal(x, self.last_x):
            return
        m = self.build_fn(x)
        # planning tool (2026-11-15, speed-up D): the critical rows only, X-major
        # in crit_idx order (was: the full hourly series of outlet_and_jacobian,
        # read at these rows); it also sets m._last_sens for the soil below
        if not self.peaks:
            rows_v, rows_J = m.outlet_and_jacobian_at(
                self.time_sec, self.components, self.crit_idx,
                hrs_block=self.hrs_block, bases=self.fluid_bases)
            self.fluid_v = rows_v
            self.fluid_J = self._tied(rows_J)
        else:
            self._peak_rows(m)
        self.T_series = None      # no full series any more (it had no reader)
        if self.eval_xy is not None:
            soil = MultiPopSoilConstraint(m, self.eval_xy, z_soil=self.z_soil,
                                          z_mode=self.z_mode,
                                          z_grid=self.z_grid,
                                          hrs_block=self.hrs_block,
                                          z_weights=self.z_weights)
            self.z_star = soil.z_soil
            sv, sJ = soil_by_time(soil, self.time_sec, self.soil_groups,
                                  self.t_eval_idx, components=self.components,
                                  sens=m._last_sens)
            self.soil_v, self.soil_J = sv, self._tied(sJ)
        self.model = m
        self.last_x = np.copy(x)
        self.n_builds += 1
        if self.verbose:
            msg = (f"    [build {self.n_builds:3d}] "
                   f"L={np.array2string(np.array([p.L for p in m.pops]), precision=2)} "
                   f"T*={np.array2string(self.fluid_v, precision=2)}")
            if self.eval_xy is not None:
                msg += f" |dT_soil|max={np.max(np.abs(self.soil_v)):.3f}"
            print(msg, flush=True)

    def _peak_rows(self, m):
        """planning tool (Batch 13): the fluid rows with peak events.  The node
        rows each system's ids need (its time indices and the nodes of its
        events), tied, then the event rows per system (`PeakEvents.rows`, the
        length derivative in the column ``l_cols[X]``); X-major in crit order."""
        nt = self.time_sec.size
        l_cols = self.l_cols or {}
        node_rows = []
        for X, ids in enumerate(self.crit_idx):
            ev = self.peaks.get(X)
            if ev is None:
                node_rows.append([int(i) for i in ids])
            else:
                node_rows.append(sorted({int(i) for i in ids if int(i) < nt}
                                        | {int(j) for j in ev.base_rows(ids)}))
        rows_v, rows_J = m.outlet_and_jacobian_at(
            self.time_sec, self.components, node_rows,
            hrs_block=self.hrs_block, bases=self.fluid_bases)
        rows_J = self._tied(rows_J)
        values, jac = [np.zeros(0)], [np.zeros((0, rows_J.shape[1]))]
        start = 0
        for X, ids in enumerate(self.crit_idx):
            stop = start + len(node_rows[X])
            v, J = rows_v[start:stop], rows_J[start:stop]
            start = stop
            ev = self.peaks.get(X)
            if ev is not None:
                pulse = PulseResponse.of_multipop(m, X, grad=l_cols.get(X) is not None)
                v, J = ev.rows(ids, node_rows[X], v, J, pulse, l_col=l_cols.get(X))
            values.append(v)
            jac.append(J)
        self.fluid_v = np.concatenate(values)
        self.fluid_J = np.vstack(jac)

    def fluid_fun(self, x):
        self._ensure(x); return self.fluid_v

    def fluid_jac(self, x):
        self._ensure(x); return self.fluid_J

    def soil_fun(self, x):
        self._ensure(x); return self.soil_v

    def soil_jac(self, x):
        self._ensure(x); return self.soil_J


def soil_by_time(soil, time_sec, groups, t_default=-1, components=None, sens=None):
    """planning tool: soil rows of ``groups`` where a group may carry its own
    ``"t_eval_idx"`` (e.g. a system read at the end of its own operation):
    one evaluation per distinct time, rows in the groups' order.  Returns
    ``(values, jacobian)`` with ``components``, else ``(values, None)``.

    Time indices are taken modulo the length of the time axis, so -1 and
    Nt-1 are one time and one evaluation.  With several distinct times, each
    is evaluated only at the sensor rows its groups use
    (`MultiPopSoilConstraint.restricted`; the values agree with an evaluation
    of all rows up to the summation order of the matrix products) -- since
    batch T3 also in the "argmax" depth mode: its depth search widens the
    range per sensor (`optigeos_v2.depth_search`), so a row's z* depends on
    that row only (before, every time read all rows there)."""
    groups = groups or [{"rows": None, "mask": None}]
    nt = len(time_sec)
    times = [_time_index(g.get("t_eval_idx", t_default), nt) for g in groups]

    def evaluate(con, sub, t):
        if components is None:
            return con.values(time_sec, t_eval_idx=t, groups=sub), None
        return con.values_and_jacobian(time_sec, components, sens=sens,
                                       t_eval_idx=t, groups=sub)

    if len(set(times)) == 1:
        return evaluate(soil, groups, times[0])
    parts = {}
    for t in sorted(set(times)):
        idx = [i for i, ti in enumerate(times) if ti == t]
        sub = [groups[i] for i in idx]
        con = soil
        if all(g.get("rows") is not None for g in sub):
            need = np.unique(np.concatenate([np.asarray(g["rows"], int) for g in sub]))
            if need.size == 0:      # no row at this time: nothing to evaluate
                for i in idx:
                    parts[i] = (np.zeros(0), None if components is None
                                else np.zeros((0, len(components))))
                continue
            if need.size < soil.eval_xy.shape[0]:
                con = soil.restricted(need)
                sub = [dict(g, rows=np.searchsorted(need, np.asarray(g["rows"], int)))
                       for g in sub]
        v, J = evaluate(con, sub, t)
        start = 0
        for i, g in zip(idx, sub):
            n = (len(g["rows"]) if g.get("rows") is not None
                 else con.eval_xy.shape[0])
            parts[i] = (v[start:start + n], None if J is None else J[start:start + n])
            start += n
    v = np.concatenate([parts[i][0] for i in range(len(groups))])
    J = None if components is None else np.vstack([parts[i][1] for i in range(len(groups))])
    return v, J


def _time_index(i, nt):
    """planning tool: time index ``i`` of an axis of ``nt`` steps in [0, nt)
    (an index out of range is returned as it is and fails where it is read)."""
    i = int(i)
    return i % nt if -nt <= i < nt else i


def critical_indices(T, start=0, systems=None, windows=None, extra=None, events=None,
                     shift=None):
    """argmin and argmax of each system's outlet series over [start:].

    `start` skips a pre-history prefix: with staggered commissioning the axis
    begins before the design instant and only [0, T_end] may be constrained.
    `systems` selects which rows get constrained -- a system not listed gets an
    empty list, so its outlet is computed and reported but never bounded.
    planning tool: `windows` {X: (first, end)} restricts system X to its own
    operating period (absolute indices; an idle system's outlet is not
    physical), overriding `start` for that system.  `extra` {X: [indices]}
    adds further hours after argmin and argmax (no repeats): the hours an
    earlier solve found critical at its result (exchange of critical hours).
    Returned indices are ABSOLUTE, i.e. index into the full series.
    planning tool (Batch 13): `events` {X: (K_X,) outlet at the peak events
    of X}: the candidates of X are its window's nodes and all its events, and
    an event is returned as the E id nt + k (nt = T.shape[1]).
    planning tool (batch P1): `shift` {X: (nt + K_X,) E-space shift}: the
    argmin / argmax of X are taken on T - s (its nodes and events); a system
    without a shift as before.
    """
    keep = set(range(T.shape[0]) if systems is None else systems)
    windows = windows or {}
    extra = extra or {}
    out = []
    for X in range(T.shape[0]):
        if X not in keep:
            out.append([])
            continue
        first, end = windows.get(X, (start, T.shape[1]))
        seg = T[X, first:end]
        ev = None if events is None else events.get(X)
        s = None if shift is None else shift.get(X)
        if s is not None:
            # planning tool (batch P1): the checked temperature T - s (nodes, events)
            s = np.asarray(s, float).ravel()
            nt = T.shape[1]
            n_ev = len(ev) if ev is not None else 0
            if s.size != nt + n_ev:
                raise ValueError(f"fluid_shift of system {X} has {s.size} values, expected "
                                 f"{nt + n_ev} (one per time index, then one per peak event)")
            seg = seg - s[first:end]
            if n_ev:
                ev = np.asarray(ev, float) - s[nt:]
        if ev is not None and len(ev):
            nt = T.shape[1]
            cand = np.concatenate((seg, np.asarray(ev, float)))
            ids = np.concatenate((np.arange(first, first + seg.size), nt + np.arange(len(ev))))
            idxs = [int(ids[np.argmin(cand)]), int(ids[np.argmax(cand)])]
        else:
            idxs = [first + int(np.argmin(seg)), first + int(np.argmax(seg))]
        for i in extra.get(X, ()):
            if int(i) not in idxs:
                idxs.append(int(i))
        out.append(idxs)
    return out


def moving_z_weights(pops_of_system, n_pops=None):
    """planning tool: weights w_p with z* = sum_p w_p L_p = mean over the
    systems of (their mean population length) / 2."""
    n_pops = n_pops or (max(p for pops in pops_of_system for p in pops) + 1)
    w = np.zeros(int(n_pops))
    S = len(pops_of_system)
    for pops in pops_of_system:
        for p in pops:
            w[p] = 1.0 / (2.0 * S * len(pops))
    return w


def _critical_indices(T, n_each=1):
    """Backwards-compatible alias used by the two earlier case studies."""
    return critical_indices(T)


def _fluid_row_bounds(crit, fluid_bounds, fluid_shift):
    """planning tool (batch P1): ``(f_lb, f_ub)`` of the fluid rows (X-major in
    ``crit`` order): ``T_min^X + s_X[idx]`` / ``T_max^X + s_X[idx]`` for a system
    with a shift, the plain bounds for the others (a system left out of
    ``fluid_bounds`` has no rows)."""
    lbs, ubs = [], []
    for X, idxs in enumerate(crit):
        if not len(idxs):
            continue
        lo, hi = fluid_bounds.get(X, (0.0, 0.0))
        s = None if fluid_shift is None else fluid_shift.get(X)
        if s is None:
            shift = np.zeros(len(idxs))
        else:
            shift = np.asarray(s, float).ravel()[np.asarray(idxs, int)]
        lbs.append(lo + shift)
        ubs.append(hi + shift)
    if not lbs:
        return np.zeros(0), np.zeros(0)
    return np.concatenate(lbs), np.concatenate(ubs)


# ---------------------------------------------------------------------------
def solve_per_bhe_lengths(build_fn, n_len, time_sec, cfg, x0, eval_xy=None,
                          z_soil=50.0, z_mode="fixed", options=None,
                          verbose=True, fluid_shift=None):
    """
    PROBLEM 1 -- one system, one length per POPULATION, fixed positions.

    With one population per borehole this is the per-BHE length problem;
    with a single population containing every borehole it collapses to the
    uniform-length problem of `optimize_only_length_coupled1D.py`, which is
    how the baseline of the case study is produced.

        min  sum_p L_p
        s.t. T_min <= T_out,sys(t*) <= T_max     at the critical indices
             |u_e(t_end)| <= dT_max              at the sensors
             L_min <= L_k <= L_max

    planning tool (batch P1): `fluid_shift` {X: (nt,) shift} -- the limits on
    T_out - s_X (critical indices on T - s, bounds T_min + s[idx] /
    T_max + s[idx]); None: as before.
    """
    comps = [("L", p) for p in range(n_len)]
    m0 = build_fn(np.asarray(x0, float))
    T0 = m0.outlet(time_sec)
    if fluid_shift is None:
        crit = _critical_indices(T0)
    else:
        crit = critical_indices(T0, shift=fluid_shift)
    if verbose:
        print(f"critical time indices per system: {crit}")
    ev = MultiPopEvaluator(build_fn, comps, time_sec, crit, eval_xy=eval_xy,
                           z_soil=z_soil, z_mode=z_mode, verbose=verbose)
    if fluid_shift is None:
        f_lb, f_ub = cfg["T_min"], cfg["T_max"]
    else:
        f_lb, f_ub = _fluid_row_bounds(crit, {X: (cfg["T_min"], cfg["T_max"])
                                              for X in range(len(crit))}, fluid_shift)
    cons = [NonlinearConstraint(ev.fluid_fun, lb=f_lb,
                                ub=f_ub, jac=ev.fluid_jac)]
    if eval_xy is not None:
        cons.append(NonlinearConstraint(
            ev.soil_fun, lb=-cfg["Delta_T_max_border"],
            ub=cfg["Delta_T_max_border"], jac=ev.soil_jac))
    res = minimize(fun=lambda x: float(np.sum(x)),
                   jac=lambda x: np.ones_like(x),
                   hess=lambda x: np.zeros((len(x), len(x))),
                   x0=np.asarray(x0, float), method="trust-constr",
                   bounds=Bounds(np.full(n_len, cfg["L_min"]),
                                 np.full(n_len, cfg["L_max"])),
                   constraints=cons,
                   options=options or {"verbose": 2, "gtol": 1e-6,
                                       "xtol": 1e-8, "maxiter": 200})
    res.evaluator = ev
    return res


def solve_two_systems(build_fn, n_pop_boreholes, time_sec, cfg, x0,
                      eval_xy=None, z_soil=50.0, z_mode="fixed", lin_con=None,
                      options=None, pos_lb=None, pos_ub=None, verbose=True):
    """
    PROBLEM 2 -- two neighbouring systems, one length each, all positions.

        min  N_A L_A + N_B L_B
        s.t. per-system fluid envelope at the critical indices
             |u_e(t_end)| <= dT_max at the sensors of BOTH properties
             p^k in its own cell of its own property (box bounds
                 pos_lb / pos_ub -- a partition of each property into
                 cells separated by d_min, which enforces the minimum
                 borehole spacing with linear constraints only)
             L_min <= L_X <= L_max

    x = [L_A, L_B, p_1x, p_1y, ..., p_Nx, p_Ny]
    """
    NA, NB = n_pop_boreholes
    Nb = NA + NB
    comps = [("L", 0), ("L", 1)] + [("pos", i, c) for i in range(Nb)
                                    for c in (0, 1)]
    m0 = build_fn(np.asarray(x0, float))
    T0 = m0.outlet(time_sec)
    crit = _critical_indices(T0)
    if verbose:
        print(f"critical time indices per system: {crit}")
    ev = MultiPopEvaluator(build_fn, comps, time_sec, crit, eval_xy=eval_xy,
                           z_soil=z_soil, z_mode=z_mode, verbose=verbose)
    lbT = np.array([cfg["T_min"]] * len(crit[0]) + [cfg["T_min"]] * len(crit[1]))
    ubT = np.array([cfg["T_max"]] * len(crit[0]) + [cfg["T_max"]] * len(crit[1]))
    cons = [NonlinearConstraint(ev.fluid_fun, lb=lbT, ub=ubT,
                                jac=ev.fluid_jac)]
    if eval_xy is not None:
        cons.append(NonlinearConstraint(
            ev.soil_fun, lb=-cfg["Delta_T_max_border"],
            ub=cfg["Delta_T_max_border"], jac=ev.soil_jac))
    if lin_con is not None:
        cons.append(lin_con)
    n = len(x0)
    lb, ub = np.full(n, -np.inf), np.full(n, np.inf)
    lb[:2], ub[:2] = cfg["L_min"], cfg["L_max"]
    if pos_lb is not None:
        lb[2:] = np.asarray(pos_lb, float).ravel()
    if pos_ub is not None:
        ub[2:] = np.asarray(pos_ub, float).ravel()
    w = np.zeros(n); w[0], w[1] = NA, NB

    res = minimize(fun=lambda x: float(w @ x), jac=lambda x: w,
                   hess=lambda x: np.zeros((n, n)),
                   x0=np.asarray(x0, float), method="trust-constr",
                   bounds=Bounds(lb, ub), constraints=cons,
                   options=options or {"verbose": 2, "gtol": 1e-6,
                                       "xtol": 1e-8, "maxiter": 200})
    res.evaluator = ev
    return res


# ---------------------------------------------------------------------------
#  PROBLEM 3 -- |S| >= 1 systems, an ACTIVE subset designed, the rest PASSIVE
#  theory_multi_system.tex, Eq. (9)
# ---------------------------------------------------------------------------
@dataclass
class MultiSystemSpec:
    """Everything that turns a built model into problem (9) of the note.

    Systems are indexed 0..S-1 in the order the ModelBuilder was given them.

    members         : global borehole indices of each system      (len S)
    pops_of_system  : population indices of each system           (len S)
                      -- one entry per system in the coupled-1D ansatz, N_X
                      entries in the coupled-2D ansatz, where the lengths are
                      tied by Eq. (13).
    active          : indices of the active systems, in design-vector order
    active_bhe      : global borehole indices that are design variables
    L_bounds        : {X: (L_min, L_max)} for every active X   -- per system
    fluid_bounds    : {X: (T_min, T_max)}; systems absent from this mapping are
                      computed and reported but NOT constrained.  The default
                      of the note is every system, passive included ("do no
                      harm" to the existing neighbour).
    pos_lb, pos_ub  : (len(active_bhe), 2) box bounds, the cells V_k
    soil1           : {X: {"xy": (Ne,2), "bound": dT, "z_grid": (Ne,) optional}}
                      -- soil constraint 1, sensors on d(Omega_X), SOURCES
                      restricted to system X. Empty dict disables the family.
                      "z_grid" (an absolute depth per row, from
                      `src/sensor_placement.py`'s uniform or adaptive
                      placement) is optional; when given for ANY group it
                      must be given for every group (`soil1` and `soil2`
                      alike) -- `solve_multi_systems` runs one `z_mode` for
                      the whole evaluator, so a mix would be ambiguous.
    soil2           : {"xy": (Ne,2), "bound": dT, "z_grid": (Ne,) optional}
                      or None -- soil constraint 2, sensors on the convex
                      hull, every borehole a source.
    names           : display names, one per system
    """
    members: list
    pops_of_system: list
    active: list
    active_bhe: list
    L_bounds: dict
    fluid_bounds: dict
    pos_lb: np.ndarray
    pos_ub: np.ndarray
    soil1: dict = field(default_factory=dict)
    soil2: object = None
    names: list = None

    # -- derived ---------------------------------------------------------
    @property
    def n_sys(self):
        return len(self.members)

    @property
    def nb(self):
        return int(max(int(np.max(m)) for m in self.members if len(m)) + 1)

    @property
    def n_design(self):
        return len(self.active) + 2 * len(self.active_bhe)

    def label(self, X):
        return self.names[X] if self.names else f"sys{X}"

    def components(self):
        """Block-level design components, in the order `tie` expects."""
        comps = [("L", p) for X in self.active for p in self.pops_of_system[X]]
        comps += [("pos", i, c) for i in self.active_bhe for c in (0, 1)]
        return comps

    def tie(self):
        """T (+) I of Eq. (13): block components -> design variables."""
        comps = self.components()
        M = np.zeros((len(comps), self.n_design))
        pop_owner = {}
        for a, X in enumerate(self.active):
            for p in self.pops_of_system[X]:
                pop_owner[p] = a
        npos = 0
        for j, c in enumerate(comps):
            if c[0] == "L":
                M[j, pop_owner[c[1]]] = 1.0
            else:
                M[j, len(self.active) + npos] = 1.0
                npos += 1
        return M

    def soil_setup(self):
        """(eval_xy, groups, lb, ub, labels, z_grid) for the two soil
        families. `z_grid` is `None` unless every included group carries a
        "z_grid" entry (see the class docstring), in which case it is the
        row-matched concatenation to hand `MultiPopSoilConstraint` /
        `MultiPopEvaluator` as `z_mode="grid"`."""
        xy, groups, lb, ub, labels, zg = [], [], [], [], [], []
        off = 0
        for X in sorted(self.soil1):
            g = self.soil1[X]
            pts = np.asarray(g["xy"], float)
            mask = np.zeros(self.nb)
            mask[np.asarray(self.members[X], int)] = 1.0
            xy.append(pts)
            groups.append({"rows": np.arange(off, off + len(pts)),
                           "mask": mask})
            if g.get("t_eval_idx") is not None:   # planning tool: own time
                groups[-1]["t_eval_idx"] = int(g["t_eval_idx"])
            lb.append(np.full(len(pts), -float(g["bound"])))
            ub.append(np.full(len(pts), +float(g["bound"])))
            labels += [f"soil1[{self.label(X)}]"] * len(pts)
            zg.append(g.get("z_grid"))
            off += len(pts)
        if self.soil2 is not None:
            g = self.soil2
            pts = np.asarray(g["xy"], float)
            xy.append(pts)
            groups.append({"rows": np.arange(off, off + len(pts)),
                           "mask": None})
            if g.get("t_eval_idx") is not None:   # planning tool: own time
                groups[-1]["t_eval_idx"] = int(g["t_eval_idx"])
            lb.append(np.full(len(pts), -float(g["bound"])))
            ub.append(np.full(len(pts), +float(g["bound"])))
            labels += ["soil2[hull]"] * len(pts)
            zg.append(g.get("z_grid"))
            off += len(pts)
        if not xy:
            return None, None, None, None, [], None
        n_have = sum(z is not None for z in zg)
        if n_have not in (0, len(zg)):
            raise ValueError("MultiSystemSpec.soil_setup: 'z_grid' was given "
                             "for some soil1/soil2 groups but not others -- "
                             "give it for all of them, or none")
        z_grid = (np.concatenate([np.asarray(z, float) for z in zg])
                  if n_have else None)
        return (np.vstack(xy), groups, np.concatenate(lb),
                np.concatenate(ub), labels, z_grid)


def soil_precheck(model, time_sec, spec, z_soil=60.0, z_mode="fixed",
                  hrs_block=730, t_eval_idx=-1, systems=None):
    # planning tool: z_mode="moving" reads z* from the model's lengths
    """Evaluate the soil families on a GIVEN model and report over-bound rows.

    Called on a PASSIVE-ONLY model this is the design-independent pre-check of
    the note: a passive property already over its own Delta T_1 at the end of
    the horizon cannot be brought back by any active design (only by the
    second-order zero-net-load redistribution the neighbours induce), so the
    row must be diagnosed here rather than surface as a generic NLP failure.

    Returns a list of dicts, one per violated row.
    """
    eval_xy, groups, lb, ub, labels, z_grid = spec.soil_setup()
    if eval_xy is None:
        return []
    keep = None if systems is None else set(systems)
    if z_grid is not None:
        z_mode = "grid"
    con = MultiPopSoilConstraint(
        model, eval_xy, z_soil=z_soil, z_mode=z_mode, z_grid=z_grid,
        hrs_block=hrs_block,
        z_weights=(moving_z_weights(spec.pops_of_system, len(model.pops))
                   if z_mode == "moving" else None))
    u, _ = soil_by_time(con, time_sec, groups, t_eval_idx)
    bad = []
    for e, (val, lo, hi, lab) in enumerate(zip(u, lb, ub, labels)):
        if keep is not None and not any(f"[{spec.label(X)}]" in lab
                                        for X in keep):
            continue
        if val < lo or val > hi:
            bad.append({"row": e, "label": lab, "value": float(val),
                        "bound": float(hi)})
    return bad


def solve_multi_systems(build_fn, spec, time_sec, x0, *, start_index=0,
                        z_soil=60.0, z_mode="fixed", hrs_block=730,
                        t_eval_idx=-1, solver="scipy", options=None,
                        lin_con=None, verbose=True, callback=None,
                        windows=None, crit_extra=None, fluid_bases=None,
                        peaks=None, fluid_shift=None):
    r"""
        min   sum_{X in A} N_X L_X^2
        s.t.  T_min^X <= T_out^X(t*) <= T_max^X     X in S_f, t* in T*_X
              |u^{X<-X}(x_e)| <= dT_1^X             X in S,  x_e on dOmega_X
              |u(x_e)|        <= dT_2               x_e on the convex hull
              p^k in V_k                            active boreholes
              L_min^X <= L_X <= L_max^X             X in A

    x = [L_X for X in spec.active] + [p^k for k in spec.active_bhe, flattened]

    `start_index` is the first hourly sample of the design horizon: with
    staggered commissioning the axis begins in the pre-history and only
    [0, T_end] may be constrained.  The objective is strictly convex in L, so
    unlike every earlier problem here its Hessian is exact and constant --
    trust-constr is handed it; Ipopt keeps its L-BFGS Lagrangian.

    `z_mode="fixed"` (default, unchanged) evaluates every soil sensor at the
    absolute depth `z_soil`. `z_mode="argmax"` instead resolves each
    sensor's own exact worst-case depth (see `MultiPopSoilConstraint`'s
    docstring) -- z* is solved per sensor, independent of the soil1/soil2
    source masks, so it composes with both constraint families unchanged.
    `z_mode` is overridden to `"grid"` automatically whenever `spec`'s
    soil1/soil2 groups carry a "z_grid" entry (see `MultiSystemSpec`'s
    docstring and `src/sensor_placement.py`) -- that is placement DATA
    attached to the sensors, not a solver knob, so it is read from `spec`
    rather than passed here.

    `callback(xk, state)` is handed to the NLP (trust-constr; returning True
    stops it) -- planning tool: live progress and cancellation.
    planning tool: `z_mode="moving"` reads the soil constraint at z* = the
    mean over the systems of L/2, recomputed at every design (exact
    Jacobian); `windows` {X: (first, end)} are the systems' operating periods
    for the critical fluid indices (see `critical_indices`).
    planning tool: the critical hours are chosen at x0 and stay fixed in the
    solve, so a design far from x0 can peak at another hour.  `crit_extra`
    {X: [indices]} constrains further hours (see `critical_indices`); the
    hours used are returned as `res.crit` and handed to `callback` as
    `state.crit` (the fluid rows are system by system, `len(crit[X])` each),
    so a caller can re-solve with the hours its result violates.
    planning tool (2026-11-15, speed-up D): `fluid_bases` is the dict of the
    fluid rows' adjoint bases (see `MultiPopEvaluator`); a caller that solves
    again on the same time axis and loads (exchange rounds) passes the same
    dict to every solve.  None: one dict for this solve.
    planning tool (Batch 13): `peaks` {X: peak_pulse.PeakEvents} adds the peak
    events of a monthly load table: their values at x0 are candidates of the
    critical indices, and `res.crit` / `state.crit` then hold E ids (>= the
    number of time steps: events of X).  None: as before.
    planning tool (batch P1, OW-01): `fluid_shift` {X: (nt + K_X,) E-space
    shift} -- the fluid limits of X apply to T_out - s_X: its critical ids are
    chosen on T - s_X and its rows bounded by T_min^X + s_X[idx] /
    T_max^X + s_X[idx] (`res.fluid_lb` / `res.fluid_ub`).  The rows' values
    stay the outlet.  None (or X not in it): as before.
    """
    comps, tie = spec.components(), spec.tie()
    nA, n = len(spec.active), spec.n_design
    x0 = np.asarray(x0, float)
    if x0.size != n:
        raise ValueError(f"x0 has {x0.size} entries, expected {n}")

    m0 = build_fn(x0)
    T0 = m0.outlet(time_sec)
    events = None
    if peaks:
        events = {X: ev.values(T0[X], PulseResponse.of_multipop(m0, X))
                  for X, ev in peaks.items() if ev is not None}
    crit = critical_indices(T0, start=start_index,
                            systems=sorted(spec.fluid_bounds), windows=windows,
                            extra=crit_extra, events=events, shift=fluid_shift)
    if verbose:
        for X, idxs in enumerate(crit):
            tag = "constrained" if idxs else "not constrained"
            print(f"  {spec.label(X):<10s} T range "
                  f"[{T0[X, start_index:].min():7.3f}, "
                  f"{T0[X, start_index:].max():7.3f}]   {tag}")

    eval_xy, groups, s_lb, s_ub, labels, z_grid = spec.soil_setup()
    if z_grid is not None:
        z_mode = "grid"
    z_weights = (moving_z_weights(spec.pops_of_system, len(m0.pops))
                 if z_mode == "moving" else None)
    l_cols = {X: a for a, X in enumerate(spec.active)} if peaks else None
    ev = MultiPopEvaluator(build_fn, comps, time_sec, crit, eval_xy=eval_xy,
                           z_soil=z_soil, z_mode=z_mode, z_grid=z_grid,
                           hrs_block=hrs_block,
                           verbose=verbose, soil_groups=groups, tie=tie,
                           t_eval_idx=t_eval_idx, z_weights=z_weights,
                           fluid_bases=fluid_bases, peaks=peaks, l_cols=l_cols)
    ev.soil_labels = labels

    # `.get`, not `[]`: a system left out of fluid_bounds has an empty `idxs`,
    # but Python still evaluates the element before multiplying the list by 0.
    if fluid_shift is None:
        f_lb = np.concatenate([[spec.fluid_bounds.get(X, (0.0, 0.0))[0]] * len(idxs)
                               for X, idxs in enumerate(crit)] or [[]])
        f_ub = np.concatenate([[spec.fluid_bounds.get(X, (0.0, 0.0))[1]] * len(idxs)
                               for X, idxs in enumerate(crit)] or [[]])
    else:
        # planning tool (batch P1): the limits on T - s_X, per critical row
        f_lb, f_ub = _fluid_row_bounds(crit, spec.fluid_bounds, fluid_shift)
    cons = [NonlinearConstraint(ev.fluid_fun, lb=f_lb, ub=f_ub,
                                jac=ev.fluid_jac)]
    if eval_xy is not None:
        cons.append(NonlinearConstraint(ev.soil_fun, lb=s_lb, ub=s_ub,
                                        jac=ev.soil_jac))
    if lin_con is not None:
        cons.append(lin_con)

    lb, ub = np.full(n, -np.inf), np.full(n, np.inf)
    for a, X in enumerate(spec.active):
        lb[a], ub[a] = spec.L_bounds[X]
    lb[nA:] = np.asarray(spec.pos_lb, float).ravel()
    ub[nA:] = np.asarray(spec.pos_ub, float).ravel()
    # keep_feasible: the model is meaningless at L <= 0, and trust-constr will
    # walk there otherwise (CLAUDE.md, open work 6).
    x0 = np.clip(x0, lb, ub)
    # planning tool: start strictly inside the bounds -- with keep_feasible,
    # trust-constr stops after one iteration ("gtol satisfied") when x0 lies on
    # a bound the objective pushes against, e.g. a start length L0 = L_max
    span = ub - lb
    inner = np.where(np.isfinite(span) & (span > 0), 1e-3 * span, 0.0)
    x0 = np.minimum(np.maximum(x0, lb + inner), ub - inner)

    wN =np.array([spec.members[X].size if hasattr(spec.members[X], "size")
                   else len(spec.members[X]) for X in spec.active], float)
    H = np.zeros((n, n))
    H[np.arange(nA), np.arange(nA)] = 2.0 * wN

    def fun(x):
        return float(wN @ (np.asarray(x, float)[:nA] ** 2))

    def jac(x):
        g = np.zeros(n)
        g[:nA] = 2.0 * wN * np.asarray(x, float)[:nA]
        return g

    cb = callback
    if callback is not None:
        def cb(xk, state):
            try:
                state.crit = crit   # planning tool: the fluid-row layout
            except AttributeError:
                pass
            return callback(xk, state)

    res = nlp.solve(solver, fun=fun, jac=jac, hess=lambda x: H, x0=x0,
                    bounds=Bounds(lb, ub, keep_feasible=True),
                    constraints=cons, callback=cb,
                    options=options or nlp.DEFAULT_OPTIONS[solver])
    res.evaluator = ev
    res.crit = crit
    res.spec = spec
    if fluid_shift is not None:   # planning tool (batch P1): the bounds used
        res.fluid_lb, res.fluid_ub = f_lb, f_ub
    res.lengths = {X: float(res.x[a]) for a, X in enumerate(spec.active)}
    res.positions = res.x[nA:].reshape(-1, 2)
    return res
