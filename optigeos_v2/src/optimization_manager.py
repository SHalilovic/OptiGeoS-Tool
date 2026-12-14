# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np
#from Test_Daten.test_II.parameters import constraint_parameters
from optigeos_v2.src.FLS_classes import BHEFieldSolver  
from scipy.optimize import minimize, LinearConstraint, NonlinearConstraint, Bounds
from optigeos_v2.src.geometry_manager import GeometryManager
from optigeos_v2.src.helpers import find_critical_temperature_indices
from optigeos_v2.peak_pulse import PulseResponse

def _shifted(T, shift):
    """planning tool (batch P1): ``T - shift`` (the checked temperature), one shift value
    per entry of ``T`` (nodes, then peak events)."""
    T = np.asarray(getattr(T, "magnitude", T), dtype=float)
    if shift.size != T.size:
        raise ValueError(f"fluid_shift has {shift.size} values, the fluid series {T.size} "
                         f"(one per node, then one per peak event)")
    return T - shift


class FluidConstraintWrapper:
    # planning tool (batch P1): the values and rows stay the outlet at primary_index;
    # a fluid shift moves the bounds of these rows only (OptimizationManager)
    def __init__(self, solver: BHEFieldSolver, time_sec, primary_index, peaks=None):
        self.solver = solver
        self.time_sec = time_sec
        self.primary_index = primary_index
        # planning tool (Batch 13): `peaks` (peak_pulse.PeakEvents) -- primary_index
        # holds E ids (>= n: the peak events of a monthly load table); None: as before
        self.peaks = peaks
        self.last_x = None
        self.last_f_val = None
        self.last_jac_row = None

    def _compute(self, x_vec):
        # Only recompute if x has changed
        if self.last_x is None or not np.array_equal(x_vec, self.last_x):
            L_val = float(x_vec[0])
            pos_val = x_vec[1:].reshape(-1, 2)

            primary_index = self.primary_index
            
            # 1. Compute full series and full Jacobian at predicted peak indices
            # T_series: (len(primary_index),)
            # T_jac: (len(primary_index), 1 + 2*Nb)
            # T_series_full = self.solver.calculate_avg_outlet_fluid(
            #     L_val, pos_val, self.time_sec
            # )
            T_series_full, T_jac_full = self.solver.calculate_avg_outlet_fluid_with_grad(
                L_val, pos_val, self.time_sec
            )
            
            # 3. Cache the value and the specific row of the Jacobian
            if self.peaks is None:
                self.last_f_val = T_series_full[primary_index]
                self.last_jac_row = T_jac_full[primary_index, :]
            else:
                # planning tool (Batch 13): node rows pass through, event rows are
                # the weighted node rows plus dk/dL in the length column 0
                T_nodes = np.asarray(getattr(T_series_full, "magnitude", T_series_full), float)
                pulse = PulseResponse.of_solver(self.solver, L_val, grad=True)
                self.last_f_val, self.last_jac_row = self.peaks.rows(
                    primary_index, np.arange(T_nodes.size), T_nodes, T_jac_full, pulse,
                    l_col=0)

            self.last_x = np.copy(x_vec)

    def fun(self, x_vec):
        self._compute(x_vec)
        return self.last_f_val

    def jac(self, x_vec):
        self._compute(x_vec)
        return self.last_jac_row

class SoilConstraintWrapper:
    def __init__(self, solver : BHEFieldSolver, time_sec, t_eval_idx):
        self.solver = solver
        self.time_sec = time_sec
        self.t_eval_idx = t_eval_idx
        self.last_x = None
        self.last_f = None
        self.last_jac = None

    def _compute(self, x_vec):
        # Only recompute if x has changed
        if self.last_x is None or not np.array_equal(x_vec, self.last_x):
            L_val = float(x_vec[0])
            pos_val = x_vec[1:].reshape(-1, 2)
            
            # Call your function with gradient=True
            # f = self.solver.calculate_DeltaT_soil_temperature(
            #     L_val, pos_val, self.time_sec, 
            #     t_eval_idx=self.t_eval_idx, 
            #     gradient=False
            # )
            f, jac = self.solver.calculate_DeltaT_soil_temperature(
                L_val, pos_val, self.time_sec, 
                t_eval_idx=self.t_eval_idx, 
                gradient=True
            )
            self.last_x = np.copy(x_vec)
            self.last_f = f
            self.last_jac = jac

    def fun(self, x_vec):
        self._compute(x_vec)
        return self.last_f

    def jac(self, x_vec):
        self._compute(x_vec)
        return self.last_jac



class OptimizationManager:
    """Orchestrates the SciPy minimize process.

    planning tool (batch P1, OW-01): `fluid_shift` (default None) is the shift s
    of the fluid temperature the limits apply to (T_checked = T_out - s, one value
    per node followed by one per peak event; see
    `gradients.coupled_optimization_manager`): the critical indices are the
    argmin / argmax of T_out - s and the fluid rows (the outlet, unchanged) get
    the bounds T_min + s[idx] / T_max + s[idx].  None: as before, bit for bit.
    """
    def __init__(self, solver : BHEFieldSolver, geometry_mgr: GeometryManager, time_sec, constraints_cfg, options = {'verbose': 2, 'gtol': 1e-5, 'xtol': 1e-5, 'barrier_tol': 1e-8},
                 peaks=None, fluid_shift=None):
        self.solver = solver
        self.geo = geometry_mgr
        self.time_sec = time_sec
        self.cfg = constraints_cfg
        self.options = options
        # planning tool (Batch 13): `peaks` (peak_pulse.PeakEvents of the time axis)
        # makes the critical indices E ids (>= n: peak events); None: as before
        self.peaks = peaks
        # planning tool (batch P1): the shift of the checked fluid temperature (E-space)
        self.fluid_shift = None if fluid_shift is None else np.asarray(fluid_shift, dtype=float).ravel()
        self._find_peak_index()
        self._setup_constraints()
        self._setup_objective()

    def _find_peak_index(self):
        solver = self.solver
        time_sec = self.time_sec
        positions = self.geo.positions
        if self.peaks is not None:
            # planning tool (Batch 13): argmin / argmax of E = [nodes, events] at L = 100
            T = solver.calculate_avg_outlet_fluid(100, positions, time_sec)
            E = self.peaks.extend(T, PulseResponse.of_solver(solver, 100))
            if self.fluid_shift is not None:   # planning tool (batch P1): on E - s
                E = _shifted(E, self.fluid_shift)
            self.min_index, self.max_index = int(np.argmin(E)), int(np.argmax(E))
            return
        if self.fluid_shift is not None:
            # planning tool (batch P1): the critical indices of the checked T - s
            self.min_index, self.max_index = find_critical_temperature_indices(
                solver.calculate_avg_outlet_fluid, 1, 100, positions, time_sec,
                shift=self.fluid_shift)
            return
        self.min_index, self.max_index = find_critical_temperature_indices(solver.calculate_avg_outlet_fluid, 1, 100, positions, time_sec)

    def _setup_bounds(self, x):
        n_vars = len(x)
        lb, ub = np.full(n_vars, -np.inf), np.full(n_vars, np.inf)
        lb[0], ub[0] = self.cfg["L_min"], self.cfg["L_max"]
        # fixed (pilot) boreholes are the first positions: lb == ub pins them
        k = getattr(self.geo, "n_fixed", 0)
        if k:
            fixed = np.asarray(self.geo.fixed_points, dtype=float).ravel()
            lb[1:1 + 2 * k] = fixed
            ub[1:1 + 2 * k] = fixed
        # planning tool (Open work 6): the length bound is kept feasible, so
        # trust-constr never evaluates the model at a negative length
        keep = np.zeros(n_vars, dtype=bool)
        keep[0] = True
        self.opt_bounds = Bounds(lb, ub, keep_feasible=keep)

    def _setup_objective(self):
        self.obj = lambda x: x[0]
        self.obj_jac = lambda x: np.concatenate(([1.0], np.zeros(len(x) - 1)))
        self.obj_hess =  lambda x: np.zeros((len(x), len(x)))

    def _setup_constraints(self):
        BHE_solver = self.solver
        time_sec  = self.time_sec
        min_index, max_index = self.min_index, self.max_index
        self.lin_con, self.buffered_polygons = self.geo.get_spatial_constraints(self.cfg["d_min"], self.cfg.get("d_neigh"), has_length_var=True) #LinearConstraint for spatial layout
        
        #TODO change FLUID also to min_index
        self.fluid_wrapper = FluidConstraintWrapper(
        solver=BHE_solver,
        time_sec=time_sec,
        primary_index=np.array([min_index, max_index]),  #primary_index=max_index,
        peaks=self.peaks,
        )

        if self.fluid_shift is None:
            f_lb, f_ub = self.cfg["T_min"], self.cfg["T_max"]
        else:
            # planning tool (batch P1): the limits on T - s are bounds on the outlet rows
            s = self.fluid_shift[np.array([min_index, max_index])]
            f_lb, f_ub = self.cfg["T_min"] + s, self.cfg["T_max"] + s
        self.fluid_con = NonlinearConstraint(
        fun=self.fluid_wrapper.fun,
        jac=self.fluid_wrapper.jac,
        lb=f_lb,
        ub=f_ub
        )
        
        # self.fluid_con = NonlinearConstraint(
        #     fun=lambda x: self.solver.calculate_avg_outlet_fluid(x[0], x[1:].reshape(-1,2), self.time_sec)[self.predicted_peak_idx],
        #     lb=self.cfg["T_min"], ub=self.cfg["T_max"], # Scipy handles if T_min is -inf
        #     # jac= ... (Add your Jacobian wrapper here)
        # )
        self.soil_wrapper = SoilConstraintWrapper(BHE_solver, time_sec, t_eval_idx=-1)
        self.soil_con = NonlinearConstraint(
        fun=self.soil_wrapper.fun,
        jac=self.soil_wrapper.jac,  
        lb= - self.cfg["Delta_T_max_border"], 
        ub= self.cfg["Delta_T_max_border"]
        )
        # self.soil_con = NonlinearConstraint(
        #     fun=lambda x: self.solver.calculate_DeltaT_soil_temperature(x[0], x[1:].reshape(-1,2), self.time_sec, t_eval_idx=-1),
        #     lb=-self.cfg["Delta_T_max_border"], ub=self.cfg["Delta_T_max_border"],
        #     # jac= ... (Add your Jacobian wrapper here)
        # )
        self.constraints = [self.lin_con, self.fluid_con, self.soil_con]

    def run(self, x0, viz_callback=None):
        solver = self.solver
        time_sec = self.time_sec
        constraint_parameters = self.cfg
        self._setup_bounds(x0)
        # keep_feasible needs a start strictly inside the length bound
        x0 = np.array(x0, dtype=float)
        lo, hi = self.opt_bounds.lb[0], self.opt_bounds.ub[0]
        x0[0] = np.clip(x0[0], lo + 1e-3 * (hi - lo), hi - 1e-3 * (hi - lo))

        res = minimize(
            fun=self.obj, jac=self.obj_jac, hess=self.obj_hess, x0=x0, method='trust-constr',
            bounds=self.opt_bounds,
            constraints=self.constraints,
            callback=viz_callback,
            options=self.options
        )

        if res.success:
            min_x_slsqp = res.x[0]

            T_res = solver.calculate_avg_outlet_fluid(min_x_slsqp, res.x[1:].reshape(-1, 2),
                                                      time_sec)
            if self.peaks is None:
                g_at_min_slsqp = T_res[self.max_index]
            else:   # planning tool (Batch 13): max_index is an E id
                g_at_min_slsqp = self.peaks.extend(
                    T_res, PulseResponse.of_solver(solver, min_x_slsqp))[self.max_index]
            if self.fluid_shift is not None:   # planning tool (batch P1): the checked value
                g_at_min_slsqp = g_at_min_slsqp - self.fluid_shift[self.max_index]
            min_g_at_min_slsqp = np.min(g_at_min_slsqp)
            max_g_at_min_slsqp = np.max(g_at_min_slsqp)
            print(f"\nSLSQP Result:")
            print(f"  Optimal x: {min_x_slsqp:.4f}")
            # Check if x is at the boundary
            if np.isclose(min_x_slsqp, constraint_parameters["L_min"]) or np.isclose(min_x_slsqp, constraint_parameters["L_max"]):
                print(f"  X is active at its bound {'a' if np.isclose(min_x_slsqp, constraint_parameters['L_min']) else 'b'}.")
            if np.isclose(min_g_at_min_slsqp, constraint_parameters["T_min"], atol=1e-6):
                print(f"  Constraint min_i g_i(x) >= {constraint_parameters['T_min']} is active.")
            if np.isclose(max_g_at_min_slsqp, constraint_parameters["T_max"], atol=1e-6):
                print(f"  Constraint max_i g_i(x) <= {constraint_parameters['T_max']} is active.")
            close_to_min_deltaT_test = np.isclose(self.soil_wrapper.fun(res.x), -constraint_parameters["Delta_T_max_border"])
            if any(close_to_min_deltaT_test):
                print(f"  Soil temperature rise constraint is active at one or more sensor locations.")

        else:
            print("\nSLSQP did not converge successfully.")
            print(f"  Reason: {res.message}")

        return res


        
