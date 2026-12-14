# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
coupled_optimization_manager.py -- optimisation on the COUPLED-1D model with
analytic Jacobians for both the fluid- and the soil-temperature constraints.

Replaces `src/optimization_manager.py` for the coupled solver.  Structure and
constraint layout follow the original (objective L, spatial LinearConstraint,
fluid rows at the two critical time indices, soil rows at the boundary
sensors); what changes is the evaluation backend:

* the coupled solver is REBUILT at every new design point -- the depth
  profile depends on (L, positions), which is exactly why the plain coupled
  solver guards against being moved;
* the fluid Jacobian rows come from the discrete adjoint of the marched
  profile solve (`coupled_gradient.CoupledJacobian.gradient_adjoint`;
  planning tool, 2026-11-15: the evaluator reads the values and rows at the
  critical hours through `outlet_rows_adjoint`, the same rows through
  adjoint bases of the hours kept for the run);
* the soil Jacobian comes from `coupled_soil.CoupledSoilConstraint`
  (explicit per-sensor part + implicit part through the shared sensitivity
  marches, LU factors of the forward march reused);
* everything is cached per design vector, so a solver's separate fun/jac
  calls at the same x cost one build.

The NLP itself is handed to `optigeos_v2.nlp.solve`, which drives either
`scipy.optimize.minimize(method="trust-constr")` or COIN-OR Ipopt (through
cyipopt) on the same constraint objects.  `solver=` selects one; its options
live in their own namespace -- see `nlp.py`.

All temperatures are handled in KELVIN internally (output_celsius=False), as
in `optimization.py`.

Also provides `LengthOnlyOptimizer` (fixed positions, only L): a safeguarded
Newton on the max-violation residual R(L) -- monotone decreasing in L -- using
the analytic dR/dL from the same machinery, with bisection fallback and a
pure-Brent mode.

planning tool (Batch 13, 2026-11-22): `peaks` (a `peak_pulse.PeakEvents` of the
run axis, default None) adds the outlet at the end of every peak window of a
monthly load table.  The fluid rows then live in E-space: ids < n are the run's
nodes, ids >= n the events (n + k); an event row is the weighted node row plus
dk/dL in the length column.  Without peaks every path is unchanged.

planning tool (batch P1, OW-01): `fluid_shift` (default None) moves the point
the fluid limits apply to away from the outlet: the checked temperature is
T_out - s with a shift s that does not depend on the design (s = w q / (m c_p),
w = 1 for the BHE inlet, 0.5 for the mean fluid temperature; one value per
node, followed by one per peak event when there are peaks -- E-space).  The
critical indices are the argmin / argmax of T_out - s, the fluid rows stay the
outlet rows and get the bounds T_min + s[idx] <= T_out[idx] <= T_max + s[idx];
the length search reads its Tmax / Tmin terms on T_out - s (same idx, same
derivative).  With None every path is unchanged, bit for bit.
"""
import numpy as np
from scipy.optimize import NonlinearConstraint, Bounds

from optigeos_v2 import nlp
from optigeos_v2.gradients.coupled_gradient import CoupledJacobian
from optigeos_v2.gradients.coupled_soil import CoupledSoilConstraint
from optigeos_v2.peak_pulse import PulseResponse


def _shift_array(fluid_shift):
    """planning tool (batch P1): the fluid shift as a float vector (None stays None)."""
    if fluid_shift is None:
        return None
    return np.asarray(fluid_shift, dtype=float).ravel()


def _shifted(T, shift):
    """planning tool (batch P1): ``T - shift`` (the checked temperature); ``shift`` must
    hold one value per entry of ``T`` (nodes, then the peak events)."""
    if shift.size != np.size(T):
        raise ValueError(f"fluid_shift has {shift.size} values, the fluid series "
                         f"{np.size(T)} (one per node, then one per peak event)")
    return T - shift


def _shifted_bounds(lo, hi, shift, index):
    """planning tool (batch P1): the bounds of fluid rows at ``index`` (E ids):
    ``lo + s[index]``, ``hi + s[index]`` as arrays."""
    s = shift[np.asarray(index, dtype=int)]
    return lo + s, hi + s


# ---------------------------------------------------------------------------
def make_coupled_solver_factory(q_sys_full, FLS_params, bhe_solution, RD1,
                                n_seg=8, t_max=None, n_times=40, n_fine=600,
                                solver_class=None):
    """Returns factory(L, pos) -> built coupled solver (output in Kelvin).

    The resolution knobs trade precompute time per design point against
    kernel accuracy; n_times/n_fine = 40/600 is a sensible
    optimisation-grade compromise (the defaults 60/2000/160 are
    simulation-grade)."""
    if solver_class is None:
        # the plain coupled solver plus the axial soil-map mixin: the mixin only
        # ADDS the meshgrid methods, so the fluid results are bit-identical, and
        # the optimiser's final design point can be plotted as a thermal plume
        # consistent with the profile it actually solved
        from optigeos_v2.soil_map_axial import BHEFieldSolverCoupledSoil as solver_class

    def factory(L, pos):
        s = solver_class(
            q_sys_full, FLS_params, eval_xy=None, bhe_solution=bhe_solution,
            output_celsius=False, axial_positions=np.asarray(pos, float),
            axial_length=float(L), n_seg=n_seg, t_max=t_max, RD1=RD1)
        k = s.axial_kernel
        k.times = np.logspace(np.log10(3600.0), np.log10(k.t_max), n_times)
        k._n_fine = int(n_fine)
        return s

    return factory


# ---------------------------------------------------------------------------
class CoupledDesignEvaluator:
    """
    Rebuilds the coupled solver + Jacobian machinery at each NEW design x
    and caches every quantity the optimiser asks for at that x.
    """

    def __init__(self, solver_factory, time_sec, primary_index,
                 eval_xy=None, z_frac=0.5, z_mode="fraction", z_grid=None,
                 hrs_block=730,
                 verbose=False, fluid_bases=None, peaks=None):
        # planning tool (Batch 13): `peaks` (PeakEvents) -- primary_index holds
        # E ids (>= n: peak events); None: node ids only, as before
        self.peaks = peaks
        self.factory = solver_factory
        self.time_sec = np.asarray(time_sec, float)
        self.primary_index = np.atleast_1d(primary_index).astype(int)
        self.eval_xy = None if eval_xy is None else np.asarray(eval_xy, float)
        self.z_frac, self.z_mode = z_frac, z_mode
        self.z_grid, self.hrs_block = z_grid, hrs_block
        self.verbose = verbose
        # planning tool (2026-11-15, speed-up D): the adjoint bases of the
        # fluid rows (`CoupledJacobian.outlet_rows_adjoint`); a caller passes
        # one dict to every evaluator of a run (exchange rounds).  None: a dict
        # of this evaluator.
        self.fluid_bases = {} if fluid_bases is None else fluid_bases
        self.last_x = None
        self.n_builds = 0

    def _ensure(self, x_vec):
        x_vec = np.asarray(x_vec, float)
        if self.last_x is not None and np.array_equal(x_vec, self.last_x):
            return
        L = float(x_vec[0])
        pos = x_vec[1:].reshape(-1, 2)
        solver = self.factory(L, pos)
        cj = CoupledJacobian(solver)
        # planning tool (2026-11-15, speed-up D): the value and the adjoint row
        # at the critical hours only, through bases kept for the run (was: the
        # full outlet series, read at these hours, and gradient_adjoint per
        # hour); equal to round-off
        if self.peaks is None:
            vals, rows = cj.outlet_rows_adjoint(self.primary_index, self.time_sec,
                                                hrs_block=self.hrs_block,
                                                bases=self.fluid_bases)
        else:
            # planning tool (Batch 13): the node rows the ids need, then the
            # event rows from them (+ dk/dL in the length column 0)
            ids = self.primary_index
            n = self.time_sec.size
            node_rows = sorted({int(i) for i in ids if int(i) < n}
                               | {int(j) for j in self.peaks.base_rows(ids)})
            vals, rows = cj.outlet_rows_adjoint(node_rows, self.time_sec,
                                                hrs_block=self.hrs_block,
                                                bases=self.fluid_bases)
            pulse = PulseResponse.of_solver(solver, L, grad=True)
            vals, rows = self.peaks.rows(ids, node_rows, vals, rows, pulse, l_col=0)
        self.T_series = None      # no full series any more (it had no reader)
        self.fluid_vals = vals
        self.fluid_rows = rows
        if self.eval_xy is not None:
            soil = CoupledSoilConstraint(solver, self.eval_xy, cj=cj,
                                         z_frac=self.z_frac,
                                         z_mode=self.z_mode,
                                         z_grid=self.z_grid,
                                         hrs_block=self.hrs_block)
            self.soil_vals, self.soil_rows = soil.values_and_jacobian(
                self.time_sec, t_eval_idx=-1)
        self.solver, self.cj = solver, cj
        self.last_x = np.copy(x_vec)
        self.n_builds += 1
        if self.verbose:
            print(f"    [evaluator] build #{self.n_builds}: L={L:8.3f}  "
                  f"T*={np.array2string(self.fluid_vals, precision=3)}"
                  + ("" if self.eval_xy is None else
                     f"  |dT_soil|max={np.max(np.abs(self.soil_vals)):.3f}"),
                  flush=True)   # Ipopt prints from C: unbuffered keeps order

    # scipy-facing callables ------------------------------------------------
    def fluid_fun(self, x):
        self._ensure(x); return self.fluid_vals

    def fluid_jac(self, x):
        self._ensure(x); return self.fluid_rows

    def soil_fun(self, x):
        self._ensure(x); return self.soil_vals

    def soil_jac(self, x):
        self._ensure(x); return self.soil_rows


# ---------------------------------------------------------------------------
class CoupledOptimizationManager:
    """
    Minimise L over x = [L, p_1x, p_1y, ...] for the coupled-1D model.

    constraints_cfg needs: T_min, T_max [K], Delta_T_max_border [K],
    L_min, L_max [m], d_min [m]; optionally d_neigh [m] (minimum clearance
    to the property boundary, separate from the d_min/2 BHE-to-BHE margin --
    see `GeometryManager.get_spatial_constraints`). Defaults to d_min/2.
    When `ground_factory` is given, constraints_cfg additionally needs
    T_min_ground, T_max_ground [K].

    `solver` is "scipy" (trust-constr) or "ipopt"; `options` is that solver's
    own option dict, defaulted from `nlp.DEFAULT_OPTIONS` when omitted.

    `z_mode` selects how the soil constraint chooses its evaluation depth:
    "fraction" (default, unchanged) uses `z_frac * L` for every sensor;
    "argmax" resolves each sensor's own exact worst-case depth instead (see
    `CoupledSoilConstraint`'s docstring) -- the constraint stays
    differentiable via the envelope theorem, so no other change to this
    manager is needed.

    `ground_factory`, when given, is a second solver factory -- same
    signature as `solver_factory`, built from a second (typically monthly,
    typically tighter-bounded) demand series -- that adds a second,
    independent fluid-temperature constraint (the "ground load" one,
    alongside the "peak load" one `solver_factory` always provides), rebuilt
    at every design point exactly like the peak-load evaluator.

    planning tool (Batch 13): `peaks` (a `peak_pulse.PeakEvents` of the time
    axis) adds the peak events of a monthly load table to the candidates of the
    critical indices and to the fluid rows; `res.primary_index` then holds E ids
    (>= n: events).  The ground-load evaluator has no peaks.

    planning tool (batch P1): `fluid_shift` (E-space, see the module notes): the
    critical indices on T - s, the fluid rows bounded by T_min + s[idx] /
    T_max + s[idx] (`res.fluid_lb` / `res.fluid_ub` keep the bounds used).  The
    fluid values the rows return stay the outlet.  The ground-load rows are not
    shifted.  None: as before.
    """

    def __init__(self, solver_factory, geometry_mgr, time_sec,
                 constraints_cfg, eval_xy=None, solver="scipy",
                 options=None, z_frac=0.5, z_mode="fraction", z_grid=None,
                 hrs_block=730, verbose=True, ground_factory=None, peaks=None,
                 fluid_shift=None):
        self.peaks = peaks
        self.fluid_shift = _shift_array(fluid_shift)
        self.factory = solver_factory
        self.ground_factory = ground_factory
        self.geo = geometry_mgr
        self.time_sec = np.asarray(time_sec, float)
        self.cfg = constraints_cfg
        self.eval_xy = eval_xy
        self.solver = nlp.resolve_solver({"solver": solver})
        self.options = dict(options) if options else \
            dict(nlp.DEFAULT_OPTIONS[self.solver])
        self.z_frac, self.z_mode = z_frac, z_mode
        self.z_grid, self.hrs_block = z_grid, hrs_block
        self.verbose = verbose
        # planning tool (2026-11-15, speed-up D): the fluid rows' adjoint bases
        # of every run() of this manager (the exchange rounds of the app share
        # the time axis and the load); the ground-load evaluator has its own
        self.fluid_bases, self.ground_fluid_bases = {}, {}

    def _find_peak_index(self, factory, L_ref, positions, peaks=None, shift=None):
        s = factory(L_ref, positions)
        T = s.calculate_avg_outlet_fluid(L_ref, positions, self.time_sec)
        T = np.asarray(getattr(T, "magnitude", T), float)
        if peaks is not None:     # planning tool (Batch 13): E = [nodes, events]
            T = peaks.extend(T, PulseResponse.of_solver(s, L_ref))
        if shift is not None:     # planning tool (batch P1): on the checked T - s
            T = _shifted(T, _shift_array(shift))
        return int(np.argmin(T)), int(np.argmax(T))

    def run(self, x0, viz_callback=None, extra_index=None):
        """planning tool: `extra_index` constrains further hours after argmin
        and argmax at x0 (no repeats) -- the hours an earlier run found
        critical at its result; the hours used are returned as
        `res.primary_index` (exchange of critical hours)."""
        x0 = np.asarray(x0, float)
        pos0 = x0[1:].reshape(-1, 2)
        i_min, i_max = self._find_peak_index(self.factory, float(x0[0]), pos0,
                                             self.peaks, self.fluid_shift)
        if self.verbose:
            print(f"critical time indices (peak load): "
                  f"argmin={i_min}, argmax={i_max}")
        primary = [i_min, i_max]
        for i in (extra_index if extra_index is not None else ()):
            if int(i) not in primary:
                primary.append(int(i))
        self.evaluator = CoupledDesignEvaluator(
            self.factory, self.time_sec, primary_index=primary,
            eval_xy=self.eval_xy, z_frac=self.z_frac, z_mode=self.z_mode,
            z_grid=self.z_grid, hrs_block=self.hrs_block, verbose=self.verbose,
            fluid_bases=self.fluid_bases, peaks=self.peaks)

        lin_con, self.buffered_polygons = self.geo.get_spatial_constraints(
            self.cfg["d_min"], self.cfg.get("d_neigh"), has_length_var=True)
        if self.fluid_shift is None:
            f_lb, f_ub = self.cfg["T_min"], self.cfg["T_max"]
        else:
            # planning tool (batch P1): the limits on T - s are bounds on the outlet
            f_lb, f_ub = _shifted_bounds(self.cfg["T_min"], self.cfg["T_max"],
                                         self.fluid_shift, primary)
        constraints = [lin_con,
                       NonlinearConstraint(self.evaluator.fluid_fun,
                                           lb=f_lb,
                                           ub=f_ub,
                                           jac=self.evaluator.fluid_jac)]
        if self.eval_xy is not None:
            constraints.append(
                NonlinearConstraint(self.evaluator.soil_fun,
                                    lb=-self.cfg["Delta_T_max_border"],
                                    ub=self.cfg["Delta_T_max_border"],
                                    jac=self.evaluator.soil_jac))

        self.ground_evaluator = None
        if self.ground_factory is not None:
            gi_min, gi_max = self._find_peak_index(
                self.ground_factory, float(x0[0]), pos0)
            if self.verbose:
                print(f"critical time indices (ground load): "
                      f"argmin={gi_min}, argmax={gi_max}")
            self.ground_evaluator = CoupledDesignEvaluator(
                self.ground_factory, self.time_sec, primary_index=[gi_min, gi_max],
                eval_xy=None, z_frac=self.z_frac,
                hrs_block=self.hrs_block, verbose=self.verbose,
                fluid_bases=self.ground_fluid_bases)
            constraints.append(
                NonlinearConstraint(self.ground_evaluator.fluid_fun,
                                    lb=self.cfg["T_min_ground"],
                                    ub=self.cfg["T_max_ground"],
                                    jac=self.ground_evaluator.fluid_jac))

        n = len(x0)
        lb, ub = np.full(n, -np.inf), np.full(n, np.inf)
        lb[0], ub[0] = self.cfg["L_min"], self.cfg["L_max"]
        # fixed (pilot) boreholes are the first positions: lb == ub pins them
        k = getattr(self.geo, "n_fixed", 0)
        if k:
            fixed = np.asarray(self.geo.fixed_points, dtype=float).ravel()
            lb[1:1 + 2 * k] = fixed
            ub[1:1 + 2 * k] = fixed
        # planning tool (Open work 6): the length bound is kept feasible --
        # with the default keep_feasible=False trust-constr evaluates the model
        # at negative lengths and can end there; x0 strictly inside the bound
        keep = np.zeros(n, dtype=bool)
        keep[0] = True
        inner = 1e-3 * (ub[0] - lb[0])
        x0 = x0.copy()
        x0[0] = np.clip(x0[0], lb[0] + inner, ub[0] - inner)

        # objective L, so the gradient is e_0 and the objective Hessian is 0;
        # the curvature that matters is the constraints', which trust-constr
        # builds itself and Ipopt approximates with L-BFGS (see nlp.py)
        res = nlp.solve(self.solver,
                        fun=lambda x: x[0],
                        jac=lambda x: np.concatenate(([1.0],
                                                      np.zeros(len(x) - 1))),
                        hess=lambda x: np.zeros((len(x), len(x))),
                        x0=x0, bounds=Bounds(lb, ub, keep_feasible=keep),
                        constraints=constraints,
                        callback=viz_callback, options=self.options)
        if self.verbose:
            builds = f"{self.evaluator.n_builds}"
            if self.ground_evaluator is not None:
                builds += f" (+{self.ground_evaluator.n_builds} ground)"
            print(f"{self.solver}: success={res.success}, L*={res.x[0]:.3f} m,"
                  f" solver builds: {builds}")
        res.primary_index = list(primary)
        if self.fluid_shift is not None:   # planning tool (batch P1)
            res.fluid_lb, res.fluid_ub = f_lb, f_ub
        return res


# ---------------------------------------------------------------------------
class LengthOnlyOptimizer:
    """
    Case 1: positions fixed, only L.  Finds the root of the max-violation
    residual (paper Eq. 50 extended by the soil bound, and optionally the
    ground-load fluid bound)

        R(L) = max( T_max(L) - T_max^fluid,  T_min^fluid - T_min(L),
                    T_max_ground(L) - T_max^ground,
                    T_min^ground - T_min_ground(L),
                    max_e |u_e(L)| - Delta_T_max_border )

    which is monotone decreasing in L.  method='newton' uses the analytic
    dR/dL of the active branch (adjoint fluid row / soil dL column),
    safeguarded by a shrinking bracket; method='brentq' needs values only.

    `ground_factory`, when given, is a second solver factory -- same
    signature as `solver_factory`, built from a second (typically monthly,
    typically tighter-bounded) demand series -- rebuilt alongside the
    peak-load solver at every L, and cfg then additionally needs
    T_min_ground, T_max_ground [K].

    planning tool (Batch 13): `peaks` (a `peak_pulse.PeakEvents` of the time
    axis) adds the peak events to the Tmax / Tmin terms: a build then also
    holds `rec["pulse"]` and `rec["E"]` (nodes and events), the residual reads
    E, and an active event's dR/dL is its weighted node rows plus dk/dL.

    planning tool (batch T3, speed-up b): dR/dL is read through the length
    column alone -- `CoupledJacobian.outlet_rows_adjoint(..., length_only=True)`
    for the fluid terms, with adjoint bases kept on the optimizer
    (``_fluid_bases``, ``_ground_bases``: they do not depend on L, their
    signature clears them when the axis or the load changes), and
    `CoupledSoilConstraint.values_and_jacobian(..., length_only=True)` (one
    sensitivity march) for the soil term.  Within 3.4e-14 relative of the
    former `gradient_adjoint(idx)[0]` / full soil Jacobian, about 0.03 s
    instead of 5-7 s (fluid) and 0.15 s instead of 10-13 s (soil) per step on
    S2_length.  `gradient_adjoint` stays the reference.

    planning tool (batch P1): `fluid_shift` (E-space, see the module notes): the
    Tmax / Tmin terms read T - s (``rec["E"]`` / ``rec["T"]`` minus the shift;
    the records keep the outlet).  The shift does not depend on L, so the idx
    of a term and its dR/dL are those of the outlet row.  None: as before.
    """

    def __init__(self, solver_factory, positions, time_sec, cfg,
                 eval_xy=None, z_frac=0.5, z_mode="fraction", z_grid=None,
                 hrs_block=730,
                 verbose=True, ground_factory=None, peaks=None, fluid_shift=None):
        self.peaks = peaks
        self.fluid_shift = _shift_array(fluid_shift)
        self.factory = solver_factory
        self.ground_factory = ground_factory
        self.pos = np.asarray(positions, float)
        self.time_sec = np.asarray(time_sec, float)
        self.cfg = cfg
        self.eval_xy = None if eval_xy is None else np.asarray(eval_xy, float)
        self.z_frac, self.z_mode = z_frac, z_mode
        self.z_grid, self.hrs_block = z_grid, hrs_block
        self.verbose = verbose
        self._cache = {}
        self.n_builds = 0
        self.n_ground_builds = 0
        # planning tool (batch T3): adjoint bases of the fluid rows per hour
        # (`CoupledJacobian.row_bases`), kept for the search
        self._fluid_bases = {}
        self._ground_bases = {}

    def _build(self, L, need_grad):
        key = (round(float(L), 10), need_grad)
        key_v = (round(float(L), 10), False)
        if key in self._cache:
            return self._cache[key]
        if need_grad and key_v in self._cache:
            del self._cache[key_v]
        solver = self.factory(L, self.pos)
        self.n_builds += 1
        cj = CoupledJacobian(solver) if need_grad else None
        T = solver.calculate_avg_outlet_fluid(L, self.pos, self.time_sec)
        T = np.asarray(getattr(T, "magnitude", T), float)
        soil_u = soil_obj = None
        if self.eval_xy is not None:
            soil_obj = CoupledSoilConstraint(solver, self.eval_xy, cj=cj,
                                             z_frac=self.z_frac,
                                             z_mode=self.z_mode,
                                             z_grid=self.z_grid,
                                             hrs_block=self.hrs_block)
            soil_u = soil_obj.values(self.time_sec, t_eval_idx=-1)
        ground_cj = T_ground = None
        if self.ground_factory is not None:
            ground_solver = self.ground_factory(L, self.pos)
            self.n_ground_builds += 1
            ground_cj = CoupledJacobian(ground_solver) if need_grad else None
            T_ground = ground_solver.calculate_avg_outlet_fluid(
                L, self.pos, self.time_sec)
            T_ground = np.asarray(getattr(T_ground, "magnitude", T_ground), float)
        rec = dict(solver=solver, cj=cj, T=T, soil_u=soil_u,
                   soil_obj=soil_obj, cj_ground=ground_cj, T_ground=T_ground)
        if self.peaks is not None:      # planning tool (Batch 13)
            rec["pulse"] = PulseResponse.of_solver(solver, L, grad=need_grad)
            rec["E"] = self.peaks.extend(T, rec["pulse"])
        self._cache[key] = rec
        return rec

    def _residual_terms(self, rec):
        T = rec.get("E", rec["T"])
        if self.fluid_shift is not None:   # planning tool (batch P1): T - s
            T = _shifted(T, self.fluid_shift)
        terms = [("Tmax", np.max(T) - self.cfg["T_max"], int(np.argmax(T))),
                 ("Tmin", self.cfg["T_min"] - np.min(T), int(np.argmin(T)))]
        if rec["soil_u"] is not None:
            e = int(np.argmax(np.abs(rec["soil_u"])))
            terms.append(("soil", abs(rec["soil_u"][e])
                          - self.cfg["Delta_T_max_border"], e))
        if rec["T_ground"] is not None:
            Tg = rec["T_ground"]
            terms.append(("Tmax_ground", np.max(Tg) - self.cfg["T_max_ground"],
                         int(np.argmax(Tg))))
            terms.append(("Tmin_ground", self.cfg["T_min_ground"] - np.min(Tg),
                         int(np.argmin(Tg))))
        return terms

    def residual(self, L):
        rec = self._build(L, need_grad=False)
        terms = self._residual_terms(rec)
        R = max(t[1] for t in terms)
        if self.verbose:
            msg = "  ".join(f"{n}:{v:+.4f}" for n, v, _ in terms)
            print(f"  L={L:8.3f}  R={R:+.5f}   ({msg})")
        return R

    def residual_and_derivative(self, L):
        rec = self._build(L, need_grad=True)
        terms = self._residual_terms(rec)
        name, R, idx = max(terms, key=lambda t: t[1])
        cj = rec["cj"]

        def length_column(jac, rows, bases):
            """dT/dL at the hours ``rows`` (planning tool, batch T3)."""
            return jac.outlet_rows_adjoint(rows, self.time_sec,
                                           hrs_block=self.hrs_block, bases=bases,
                                           length_only=True)[1][:, 0]

        if (self.peaks is not None and name in ("Tmax", "Tmin")
                and idx >= rec["T"].size):
            # planning tool (Batch 13): a peak event -- its node rows (length
            # column of the adjoint) weighted, plus dk/dL
            nodes = self.peaks.base_rows([idx])
            col = length_column(cj, [int(j) for j in nodes], self._fluid_bases)[:, None]
            _v, row = self.peaks.rows([idx], nodes, rec["T"][nodes], col,
                                      rec["pulse"], l_col=0)
            dR = row[0, 0] if name == "Tmax" else -row[0, 0]
        elif name == "Tmax":
            dR = length_column(cj, [idx], self._fluid_bases)[0]
        elif name == "Tmin":
            dR = -length_column(cj, [idx], self._fluid_bases)[0]
        elif name == "Tmax_ground":
            dR = length_column(rec["cj_ground"], [idx], self._ground_bases)[0]
        elif name == "Tmin_ground":
            dR = -length_column(rec["cj_ground"], [idx], self._ground_bases)[0]
        else:
            u, J = rec["soil_obj"].values_and_jacobian(self.time_sec,
                                                       t_eval_idx=-1,
                                                       length_only=True)
            dR = np.sign(u[idx]) * J[idx, 0]
        if self.verbose:
            print(f"  L={L:8.3f}  R={R:+.5f}  dR/dL={dR:+.5f}  "
                  f"(active: {name})")
        return R, float(dR)

    def solve(self, method="brentq", xtol=1e-3, rtol=1e-4, maxiter=40):
        lo, hi = self.cfg["L_min"], self.cfg["L_max"]
        R_lo = self.residual(lo)
        if R_lo <= 0.0:
            print("  L_min already feasible.")
            return lo
        R_hi = self.residual(hi)
        if R_hi > 0.0:
            raise ValueError(f"infeasible even at L_max={hi}: R={R_hi:.4f}")

        if method == "brentq":
            from scipy.optimize import brentq
            return brentq(self.residual, lo, hi, xtol=xtol)

        # safeguarded Newton on the shrinking bracket [lo, hi]
        L = 0.5 * (lo + hi)
        for it in range(maxiter):
            R, dR = self.residual_and_derivative(L)
            if abs(R) < rtol:
                return L
            if R > 0.0:
                lo = max(lo, L)
            else:
                hi = min(hi, L)
            L_new = L - R / dR if dR != 0.0 else 0.5 * (lo + hi)
            if not (lo < L_new < hi):
                L_new = 0.5 * (lo + hi)
            if abs(L_new - L) < xtol:
                return L_new
            L = L_new
        return L
