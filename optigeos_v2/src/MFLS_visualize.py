# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
from optigeos_v2.src.FLS_classes import BHEFieldSolver
import numpy as np
import matplotlib.pyplot as plt
from optigeos_v2.src.helpers import to_celsius


class MFLSVisualizerCallback:
    def __init__(self, BHE_solver: BHEFieldSolver, mesh_xy, xv, yv, eval_xy, time_sec, buffered_polygons, T_soil_base, constraint_parameters, predicted_indices, 
                save_path:str, plot_every=1):
        self.BHE_solver = BHE_solver
        self.mesh_xy = mesh_xy
        self.xv = xv
        self.yv = yv
        self.eval_xy = eval_xy
        self.time_sec = time_sec
        self.buffered_polygons = buffered_polygons
        self.constraint_parameters = constraint_parameters
        self.predicted_indices = predicted_indices
        self.save_path = save_path
        self.plot_every = plot_every
        self.iteration = 0
        
        # Initialize Figure with 2 subplots
        plt.ion() 
        # Increased width to accommodate both plots
        self.fig, (self.ax_map, self.ax_zoom) = plt.subplots(1, 2, figsize=(18, 7))
        plt.style.use('seaborn-v0_8-muted')
        
        self.T_soil_base = T_soil_base #to_celsius(soil_parameters["soil_temperature_boundary"]).magnitude
        self.dT_max = constraint_parameters["Delta_T_max_border"]

    def __call__(self, xk, state=None):
        self.iteration += 1
        if not plt.fignum_exists(self.fig.number):
            return
        if self.iteration % self.plot_every != 0:
            return

        try:
            # Extract L and positions
            L_current = xk[0]
            pos_current = xk[1:].reshape(-1, 2)
            time_sec = self.time_sec
            eval_xy = self.eval_xy
            predicted_indices = self.predicted_indices

            temp_field = self.BHE_solver.calculate_soil_temperature_on_meshgrid(
                self.mesh_xy, L_current, pos_current, time_sec, t_eval_idx=-1
            )
            temp_field_c = to_celsius(temp_field).magnitude
            temp_grid = temp_field_c.reshape(self.xv.shape)

            fluid_temp_series = self.BHE_solver.calculate_avg_outlet_fluid(L_current, pos_current, time_sec)
            fluid_temp_c = to_celsius(fluid_temp_series).magnitude

            time_yrs = time_sec / (3600 * 24 * 365) 

            # --- CONTOUR MAP ---
            self.ax_map.clear()
            max_t = np.max(temp_field_c)
            levels = np.linspace(self.T_soil_base - 0.5, max_t + 0.5, 51)
            contour = self.ax_map.contourf(self.xv, self.yv, temp_grid, levels=levels, 
                                        cmap='RdYlBu_r', extend='both')
            
            self.ax_map.contour(self.xv, self.yv, temp_grid, 
                            levels=[self.T_soil_base + self.dT_max], 
                            colors='black', linewidths=2.0)

            self.ax_map.scatter(pos_current[:, 0], pos_current[:, 1], 
                            c='black', marker='x', s=50, label='BHEs', zorder=5)

            for poly in self.buffered_polygons:
                self.ax_map.plot(*poly.exterior.xy, color='green', alpha=0.5, linestyle='--')
            self.ax_map.scatter(eval_xy[:, 0], eval_xy[:, 1], c='black', marker='.', s=10, label='Evaluation Points')
            
            self.ax_map.set_title(f"Iter {self.iteration} | Current L: {L_current:.2f} m")
            self.ax_map.set_aspect('equal')
            self.ax_map.set_xlabel("x [m]")
            self.ax_map.set_ylabel("y [m]")

            # --- LAST YEAR ZOOM ---
            self.ax_zoom.clear()
            last_year_idx = -8760 # Last 8760 hours
            
            self.ax_zoom.plot(time_yrs[last_year_idx:], fluid_temp_c[last_year_idx:], 
                             label='Fluid Temp (OptiGeoS)', color='blue', linewidth=1)
            self.ax_zoom.hlines(y=to_celsius(self.constraint_parameters["T_max"]).magnitude, xmin = time_yrs[last_year_idx], xmax=time_yrs[-1], color='gray', linestyle='--', label='T_max Constraint')
            self.ax_zoom.hlines(y=to_celsius(self.constraint_parameters["T_min"]).magnitude, xmin = time_yrs[last_year_idx], xmax=time_yrs[-1], color='gray', linestyle='--', label='T_min Constraint')
            self.ax_zoom.scatter(time_yrs[predicted_indices], fluid_temp_c[predicted_indices], c='red', marker='o', s=50, label='Predicted Peaks')

            self.ax_zoom.set_title("Zoom: Final Year (Hourly Fluctuations)")
            self.ax_zoom.set_xlabel("Time [Years]")
            self.ax_zoom.set_ylabel("Outlet Temperature [°C]")
            self.ax_zoom.grid(True, alpha=0.3)
            self.ax_zoom.legend(loc='upper right', fontsize='small')

            # Rendering
            plt.tight_layout()
            self.fig.canvas.draw_idle() 
            plt.savefig(self.save_path + f"/optimization_progress_{self.iteration}.png")
            #plt.pause(0.01)

        except Exception as e:
            print(f"Plotting skipped: {e}")

    def plot_final(self, xk):
        plt.ioff()
        
        # If the window was closed, re-initialize the figure
        if not plt.fignum_exists(self.fig.number):
            self.fig, (self.ax_map, self.ax_zoom) = plt.subplots(1, 2, figsize=(18, 7))
            plt.style.use('seaborn-v0_8-muted')

        # Temporarily force the gate open
        temp_plot_every = self.plot_every
        self.plot_every = 1
        
        # Draw
        self.__call__(xk)
        
        # Restore gate
        self.plot_every = temp_plot_every
        
        plt.show(block=True)
