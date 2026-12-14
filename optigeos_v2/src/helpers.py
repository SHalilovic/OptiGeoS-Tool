# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import json
import numpy as np
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry
import pandas as pd
from shapely import to_geojson

def save_scenarios(filename="bhe_configs.json"):
    scenarios = {}

    # 1. Helper for 3x3 Grids
    for s in [6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30]:
        coords = np.array([-1, 0, 1]) * s
        XX, YY = np.meshgrid(coords, coords)
        bhes = np.vstack([XX.ravel(), YY.ravel()]).T
        
        # Property size scales with spacing
        margin = s + 10
        poly = [(-margin, -margin), (margin, -margin), (margin, margin), (-margin, margin)]
        
        scenarios[f"grid_3x3_spacing_{s}"] = {
            "bhes": bhes.tolist(),
            "polygon": poly
        }

    # 2. L-Shaped Configuration
    # Boreholes in an L-shape
    l_bhes = [[0,0], [8,0], [16,0], [24,0], [0,8], [0,16], [0,24]]
    l_poly = [(-5,-5), (30,-5), (30,5), (5,5), (5,30), (-5,30), (-5,-5)]
    scenarios["L_Shape"] = {"bhes": l_bhes, "polygon": l_poly}

    # 3. E-Shaped Configuration
    # Boreholes forming an E
    e_bhes = [
        [5,5], [5,30], [5,55], # vertical bar
        [20,5], [40,5],         # bottom bar
        [20,30], [40,30],       # middle bar
        [20,55], [40,55]        # top bar
    ]
    # Polygon outlining the E
    e_poly = [
        (0, 0),    # Bottom-Left (Start of backbone)
        (50, 0),   # Tip of Bottom Leg (Bottom-Right)
        (50, 10),  # Top of Bottom Leg
        (20, 10),  # Re-entrant corner 1 (Back into the gap)
        (20, 25),  # Re-entrant corner 2 (Start of Middle Leg)
        (50, 25),  # Tip of Middle Leg (Bottom)
        (50, 35),  # Tip of Middle Leg (Top)
        (20, 35),  # Re-entrant corner 3 (Back into the gap)
        (20, 50),  # Re-entrant corner 4 (Start of Top Leg)
        (50, 50),  # Tip of Top Leg (Bottom)
        (50, 60),  # Tip of Top Leg (Top-Right)
        (0, 60),   # Top-Left (Top of backbone)
        (0, 0)     # Close the polygon
    ]
    scenarios["E_Shape"] = {"bhes": e_bhes, "polygon": e_poly}

    with open(filename, 'w') as f:
        json.dump(scenarios, f, indent=4)
    print(f"Scenarios saved to {filename}")


def load_scenario(name, filename="scenarios.json"):
    with open(filename, 'r') as f:
        data = json.load(f)
    
    if name not in data:
        raise ValueError(f"Scenario {name} not found in {filename}")
    
    scenario = data[name]
    bhes = np.array(scenario['bhes'])
    poly = Polygon(scenario['polygon'])
    return bhes, poly



def check_trend_direction(hourly_loads_one_year):
    """
    Determines the temperature trend apriori.
    Assumes positive load = Heat Injection (Cooling mode)
    Assumes negative load = Heat Extraction (Heating mode)
    """
    # 1. Calculate Net Annual Energy [Watt-hours]
    net_energy = np.sum(hourly_loads_one_year)
    
    # 2. Determine Trend
    if net_energy < 0:
        print(f"Status: UNBALANCED COOLING (Net: {net_energy/1e6:.2f} MWh)")
        print(" Prediction: Average fluid temperature will trend UPWARD.")
        return 1
    elif net_energy > 0:
        print(f"Status: UNBALANCED HEATING (Net: {net_energy/1e6:.2f} MWh)")
        print(" Prediction: Average fluid temperature will trend DOWNWARD.")
        return -1
    else:
        print("Status: PERFECTLY BALANCED")
        print(" Prediction: Fluid temperature will stabilize (No trend).")
        return 0


def to_celsius(temp_kelvin):
    ureg = unit_registry()
    return (temp_kelvin * ureg.kelvin).to(ureg.degC)

def load_ground_loads(file_path, sheet="Test4", column_name="qh.1"):
    #Usage: demand = load_ground_loads(DATA_PATH)
    # Read only what you need
    df = pd.read_excel(file_path, sheet_name=sheet, header=5, engine='openpyxl')
    
    if column_name not in df.columns:
        raise KeyError(f"Column {column_name} not found in {sheet}. Available: {df.columns.tolist()}")
        
    # Convert to unit-aware array immediately
    ureg = unit_registry()
    return df[column_name].to_numpy() * ureg.watt

import threading

import yaml
from pint import UnitRegistry

# ADDED: keys whose YAML value is a plain string SETTING rather than a physical
# quantity. Every other string is still parsed by pint, so a mistyped unit keeps
# raising UndefinedUnitError instead of silently passing through as text.
#   flow_configuration_2U : "adjacent" | "diagonal" -- the 2U inlet wiring,
#                           read by BHE_2U. See CLAUDE.md.
STRING_PARAMS = {"flow_configuration_2U"}

# planning tool (2026-11-14): the pint registry of each thread, see unit_registry()
_REGISTRY = threading.local()


def unit_registry():
    """planning tool: this thread's pint ``UnitRegistry`` (offset units such
    as degC converted to base units), built on its first use.

    A new registry per call made every `load_parameters` pay pint's lazy
    set-up -- reading its definition file at the first conversion, 0.2-0.45 s
    -- and the app flattens a run's parameters 2-6 times.  A reused registry
    converts the same, bit for bit.  It caches parsed units and is not
    thread-safe, and the app runs the final simulation of an optimization in
    a background thread, so every thread keeps its own.
    """
    ureg = getattr(_REGISTRY, "ureg", None)
    if ureg is None:
        ureg = _REGISTRY.ureg = UnitRegistry(autoconvert_offset_to_baseunit=True)
    return ureg


def load_parameters(filepath):
    ureg = unit_registry()

    with open(filepath, 'r') as f:
        data = yaml.safe_load(f)

    def process_dictionary(dictionary):
        processed = {}
        for key, val in dictionary.items():
            if val is None:
                processed[key] = None
            elif isinstance(val, str) and key in STRING_PARAMS:
                # CHANGED: plain string setting, not a quantity -> no unit parsing
                processed[key] = val.strip()
            elif isinstance(val, str):
                processed[key] = ureg(val).to_base_units().magnitude
            else:
                processed[key] = val
        return processed

    # Master dictionary to hold everything
    all_params = {}

    # --- Process Fluid ---
    all_params.update(process_dictionary(data.get('fluid', {})))

    # --- Process BHE ---
    all_params.update(process_dictionary(data.get('bhe', {})))

    # --- Process Constraints ---
    all_params.update(process_dictionary(data.get('constraints', {})))

    # --- Process Soil ---
    s_raw = data.get('soil', {})
    all_params.update(process_dictionary(s_raw))

    # --- Special Case: Advection (nested in soil) ---
    if 'advection' in s_raw and s_raw['advection'] is not None:
        adv_raw = s_raw['advection']
        velocity = ureg(adv_raw['velocity']).to("m/s").magnitude
        
        # Calculate direction unit vector
        direction_array = np.array(adv_raw['direction'], dtype=np.float64)
        norm = np.linalg.norm(direction_array)
        # planning tool (batch P1, PE-07): a zero (or non-finite) direction
        # silently switched the groundwater off although the velocity was not
        # zero; it is an input error now. With velocity 0 it stays the zero
        # vector, as before (and a non-finite direction no longer gives NaN).
        usable = bool(np.all(np.isfinite(direction_array))) and norm > 1e-12
        if velocity != 0 and not usable:
            raise ValueError("groundwater direction must be a non-zero vector when "
                             "the velocity is not zero")
        if usable:
            direction_unit = np.divide(direction_array, norm)
        else:
            direction_unit = np.zeros_like(direction_array)
        
        all_params['advection_velocity'] = velocity
        all_params['advection_direction'] = direction_unit
        all_params['advection_vector'] = velocity * direction_unit

    return all_params

# OLD VERSION THIS HAS BEEN REPLACED BY create_meshgrid_from_geometry to allow Base Geometry types

# def create_meshgrid_from_polygon(polygon: Polygon, plot_pad:float=0.0, plot_coarsity:int=1):
#     minx, miny, maxx, maxy = polygon.exterior.bounds

#     x = np.linspace(
#         minx - plot_pad,
#         maxx + plot_pad,
#         int(abs((minx - plot_pad) - (maxx + plot_pad)) // plot_coarsity)
#     )

#     y = np.linspace(
#         miny - plot_pad,
#         maxy + plot_pad,
#         int(abs((miny - plot_pad) - (maxy + plot_pad)) // plot_coarsity)
#     )

#     xv, yv = np.meshgrid(x, y)

#     mesh_xy = np.column_stack([xv.ravel(), yv.ravel()])

#     return x, y, xv, yv, mesh_xy



def create_meshgrid_from_geometry(geometry: BaseGeometry, plot_pad: float = 0.0, plot_coarsity: float = 1.0):
    # .bounds works for Point, LineString, Polygon, and Multi-types
    minx, miny, maxx, maxy = geometry.bounds

    # Calculate the range including padding
    x_start, x_end = minx - plot_pad, maxx + plot_pad
    y_start, y_end = miny - plot_pad, maxy + plot_pad

    # Calculate number of points. 
    # We use max(1, ...) to ensure at least one point exists even if width/height is 0
    nx = max(1, int(abs(x_end - x_start) // plot_coarsity))
    ny = max(1, int(abs(y_end - y_start) // plot_coarsity))

    # Generate linspace
    # If nx=1, linspace returns the average (the point itself)
    x = np.linspace(x_start, x_end, nx)
    y = np.linspace(y_start, y_end, ny)

    xv, yv = np.meshgrid(x, y)

    # Flatten to get a list of [x, y] coordinates
    mesh_xy = np.column_stack([xv.ravel(), yv.ravel()])

    return x, y, xv, yv, mesh_xy


def find_critical_temperature_indices(f, top_k=5, *args, shift=None):
    #TODO rewrite this for an approximation
    """
    Generalized peak finder that takes a solver function and its arguments.

    Parameters:
        f (callable): Function that returns a temperature time-series (Nt,).
                    Usually BHE_solver.calculate_avg_outlet_fluid.
        trend (int): 1 for heating (injection), -1 for cooling (extraction).
        top_k (int): Number of indices to return for each extreme.
        *args: Arguments to pass to f (e.g., L_ref, positions, time_sec).
        shift (array, keyword only): planning tool (batch P1, OW-01): the shift s
            of the fluid temperature the limits apply to (one value per step):
            the indices are those of f(*args) - s.  None (default): of f(*args),
            as before.

    Returns:
        tuple: (primary_indices, secondary_indices)
            If trend=1: (Max in final year, Min in first year)
            If trend=-1: (Min in final year, Max in first year)
    """
    # 1. Run the simulation for the reference case
    # This evaluates f(100, positions, time_sec) or whatever is passed in *args
    T_approx = f(*args)
    if shift is not None:
        # planning tool (batch P1): the checked temperature T - s
        T_approx = (np.asarray(getattr(T_approx, "magnitude", T_approx), dtype=float)
                    - np.asarray(shift, dtype=float).ravel())
    max_index = np.argmax(T_approx)
    min_index = np.argmin(T_approx)
    return min_index, max_index


def save_geometry_to_txt(filename: str, geometry):
    with open(filename, "w") as f:
        geojson_str = to_geojson(geometry)
        f.write(geojson_str)

if __name__ == "__main__":
    save_scenarios()
