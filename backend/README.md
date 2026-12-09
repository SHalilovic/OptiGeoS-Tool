# OptiGeoS backend (service layer)

This package connects the PySide6 GUI to the computation core `optigeos_v2`,
vendored in the project root (see `../optigeos_v2/VENDORED.md`): the coupled 1D
(default), coupled 2D and uniform-flux borehole models and the SciPy optimizer
of the borehole length and layout, for one plant or for several plants in a
shared ground.  The GUI **never** imports `optigeos_v2` directly: it calls the
`services` façade, which returns plain NumPy arrays / dataclasses (never
matplotlib figures).

Installation and start: see the root `README.md` (`requirements.txt`).  The core
is imported from the project root; there is nothing to install for it.

## Layout

```
backend/
  models/       config.py   SimulationConfig, OptimizationConfig, SolverOptions
                results.py  SimulationResult, OptimizationResult, SoilField
                multi.py    MultiSystemConfig, SystemSpec (joint runs of several plants)
                peaks.py    PeakLoads: peak loads of a monthly table (batch 13)
                flow.py     FlowControl: fixed spreads and the variable flow
                soil_profile.py  layer table: averaging, geothermal_profile
                timestep.py time step setting vs. load-profile resolution
  adapters/     params_builder: GUI values <-> parameters.yaml (Pint schema), flattened
                to SI units by optigeos_v2.src.helpers.load_parameters
  io/           loaders (CSV/GeoJSON of a run folder), run_store (run folder, hashing,
                manifest), run_log (one log file per calculation), result_record
                (compact JSON record of a run's results for scenarios;
                fluid series as a min/max envelope)
  callbacks/    UI-agnostic progress objects + OptimizationCallback (SciPy adapter)
  services/     run_simulation, run_optimization, run_multi (joint runs), RunManager
                final_check: the length correction (grid search, margins, notes) and
                final_check_warning; flow_control: the variable flow (flow series,
                flow classes, the outlet correction), Re per pipe, flow notes
  layout/       max_packing: maximum number of BHEs in an area (min. distance, margin)
                convex_parts: convex parts of an area and d_min-safe cells (system design)
                start_layout: the start layout of a system design, made before the run
                (random start + flow-biased CVT, CVT from given points, or only the cells
                of given points) and the geometry manager a run makes from it
                sensors: sensor locations of the soil limit on the area's exterior
                (uniform, downstream under groundwater flow, snapped to the border)
```

## Usage

The app builds its configurations from the project state in
`gui/core/gui_adapter.py`; the same builders work headless (this is what
`test/stage_checks/run_checks.py` does):

```python
from backend.services import run_simulation, run_optimization
from gui.core import gui_adapter

# a plant's state from a .optigeos file (gui.core.project.load_project, with the
# project's shared subsurface; see _plant_states in test/stage_checks/run_checks.py)
states = ...
cfg, notes = gui_adapter.build_simulation_config_for_array(1, states, years=20)
result = run_simulation(cfg, progress_cb=print)

result.outlet_temperature   # (Nt,) °C
result.soil_field.temp_grid # (ny, nx) °C at mid-depth, NaN outside the map's region
result.to_summary()         # key figures
```

A missing input stops the builders with a `ValueError` (the set-up message
the app shows, in the app language; English in scripts): no imported load profile, no borehole positions for a
simulation, no available area for a system design.  A length optimization
without an area runs without the soil limit at the boundary (with a note).

A configuration can also be written by hand:

```python
from backend.adapters import params_builder
from backend.models.config import SimulationConfig

params = params_builder.load_nested_yaml("data/default_parameters.yaml")
cfg = SimulationConfig(parameters=params, positions=xy_metres, demand_w=load_w, years=20)
```

`demand_w` is the ground load in W (+ = extraction): 8760 hourly, 365 daily or
12 monthly values per year, for one year (repeated over the operating years) or
for every operating year.  A leap-year profile (8784 hourly or 366 daily values
per year) loses 29 February when the configuration is made, with a note in
`cfg.metadata["notes"]`; the other values are used as they are.

#### Peak loads of a monthly table (batch 13)

A monthly `demand_w` (12 values per year) can carry short peak loads:
`SimulationConfig.peaks`, `OptimizationConfig.peaks` and `SystemSpec.peaks`
(the last field of each, default None) take a `backend.models.peaks.PeakLoads`
with one entry per value of `demand_w`, ground side [W]: `heat_dp` (≥ 0) /
`cool_dp` (≤ 0), the change of the window load against the monthly mean,
`*_hours` (1..729), `*_end_h` (the window end after the month start: 730 end,
(730 + d)//2 middle, d start; `window_end_h`) and `*_load_w` (mean + dp, the
net ground load in the window; NaN without a peak).  A `PeakLoads` without any
peak becomes None; peaks with a non-monthly profile or another length raise
`ValueError`.  `build_full_peaks()` lines them up with `build_full_demand()`
(tiled over the operating years like the load, idle years without peaks).  The
GUI builds them from the demand's `monthly_peaks` key with
`gui_adapter.plant_peaks` (`gui.core.monthly_table.peak_loads`: the net rule,
COP/EER of a building load, domestic hot water in both the mean and the peak).

The run keeps its monthly steps and its outlet series (bit-identical with and
without peaks).  `optigeos_v2/peak_pulse.py` adds each peak as a pulse
(window load mean + dp, the rest of the month lowered so that the month's
energy is kept) and evaluates the outlet at every window end, heating and
cooling peaks as separate scenarios with the full history of earlier peaks of
the same kind (method, accuracy and API: `optigeos_v2/DEVELOPER_NOTES.md`).
The result gets

```python
res.peaks                        # PeakResult or None: time_years, kind (+1 heating /
                                 # -1 cooling), month (1..12), year (1..), hours,
                                 # load_w, outlet / inlet [°C], shift_h; (K,) arrays
res.peaks.at_min(), at_max()     # the event with the lowest / highest outlet (dict)
res.min_mean_fluid_temperature   # design value: min over the series and the peaks
res.max_mean_fluid_temperature   # (the series value without peaks, bit for bit)
res.min_outlet_series            # the series alone (np.min / np.max of the outlet)
res.max_outlet_series
```

so every limit check, summary, stage key and report that reads the KPIs
includes the peaks.  `to_summary()` adds `min_outlet_series_C`,
`max_outlet_series_C` and `n_peaks` only with peaks.  The optimizers bound the
outlet at the peaks too (E-space rows: event ids after the time steps, with
the exact L column; the exchange of critical hours treats events as
candidates).  A joint run evaluates the peaks of each system on the common
axis (on a common step of 3–24 h a window end moves to the last step before
it, with a note).  The run folder gets the input `peaks.csv` (the
`PeakLoads`) and the output `peak_temperatures.csv` (one row per event; also in
`final_simulation/` and the plant folders of a joint run), and the manifest's
`config` gets `"peaks": K`.  The scenario record
(`backend.io.result_record`) stores the events under `"peaks"` (only when
there are some; FORMAT stays 1, older records decode with `peaks` None).

#### Soil map

With `compute_soil_field` (default on) the run maps the ground temperature at
z = L/2 at its end (`result.soil_field`).  The map's region is the convex hull
of the boreholes joined with `map_area` (the plant's open area in the frame of
`positions`, its holes filled; the GUI's builder sets it whenever the plant has
an area, whatever its soil limit), widened by `plot_pad` m (the *visualization
buffer*).  The grid is about `plot_coarsity` m apart over the region's
bounding box (`simulation_service.map_region` / `map_grid`; linspace from edge
to edge, so the realised step is slightly larger); only the points
inside the region are evaluated, and `temp_grid` keeps its `(ny, nx)` shape
with NaN at the others, so read it with NaN-aware functions (`np.nanmax`, a
masked `contourf`).  Maps of older results have no NaN.  The grid has a budget
(`max_map_points`, 20 000; `simulation_service.budget_map_grid`): it starts at
`plot_coarsity`, or coarser where the region's area (sqrt(area /
`max_map_points`)) or its bounding box (an area far from the boreholes) needs
it, and widens by 1.25 until at most `max_map_points` points lie inside and the
bounding box has at most ten times as many cells; a coarser grid than set adds
the run note "Soil map with a … m grid" (the realised step,
`simulation_service.grid_step`).  A map that runs out of memory
(`MemoryError`) is left out with a run note; the fluid result stays, and the
boundary sensors are read in a step of their own (a `MemoryError` there leaves
the soil limit unchecked, with a note).  The simulation of an
optimization's final layout maps the optimization's area
(`OptimizationConfig.polygon`) with the optimization's `max_map_points`; its
map notes (`metadata["map_notes"]`) also go into the optimization's notes
(`attach_final_simulation`).  A joint run's shared map covers every plant's
area and the hull of all boreholes the same way; its grid is coarsened until
at most `max_map_points` points lie inside.  The region only sets what the map
shows.  A single plant's map reads the radial response of the field from a
table of `simulation_service.MAP_RADIAL_BINS` = 400 radii (log-spaced from
0.05 m to the map's extent, linear in between; within about 0.001 K of the
exact field, as the paper's maps; before batch 6 the core's default of 50 radii
put the map 0.02–0.06 K too high).  The core evaluates the table in a separable
form (one matrix product for all radii instead of one FFT per radius), so the
400 radii cost about 1–2 s for a 10-year hourly run.  The boundary sensors (see
below) are not read from the map's table.

#### Limits of a simulation

A simulation only checks its limits; it never keeps them.  With
`check_limits=True` (the GUI's builder sets it) the outlet min/max are judged
against `parameters["constraints"]` `T_min` / `T_max`, and, when
`boundary_polygon` is set (the plant's area in the frame of `positions`), the
soil ΔT on the area's exterior (the saved sensor locations `sensor_xy`, else
sensors every `boundary_sensor_spacing` m, 10 m, as the optimization's; see
below) at z = L/2 at the end of the plant's own operation
against `Delta_T_max_border`.  The rule is the optimization's
(`limit_violations`, a limit counts as kept up to `LIMIT_TOL_K` = 0.02 K beyond
it).  The result then has

```python
res.metadata["limits"]          # {"t_min", "t_max" [°C], "dt_max" [K]}; None: not checked
res.metadata["final_readings"]  # {"t_out_min", "t_out_max" [°C], "soil_dt" [K]}: the values judged
res.metadata["violations"]      # [{system, index, kind, value, limit}], [] when it keeps them
res.metadata["boundary_dt"]     # max |ΔT| on the boundary [K] (only with boundary_polygon)
res.metadata["z_soil"]          # its depth [m]: cfg.boundary_depth, else L/2 (uniform: L/2)
```

and a run note when a limit is broken; `T_min` not below `T_max` skips the fluid
check with a note.  The boundary sensors are a step of their own, read at their
exact distances to the boreholes (`radii="exact"` of the core's map routine: no
radial interpolation; above 4 000 distinct sensor–borehole distances a table of
4 000 radii over the sensors' own distances, within about 1e-5 K), so the
reading depends neither on the map's extent nor on its mesh size and is the
same with or without a map; it agrees with the optimizer's soil reading of the
same layout up to the optimizer's coarser discretisation (the `S2_length`
optimized layout, simulated with its area as the boundary: 1.40098 K against
the optimizer's 1.40053 K, 0.0004 K from its axial kernel and 3e-5 K from its
monthly lumping).  The manifest of the run folder
gets `limits`, `final_readings` and `violations` (status `done`: a simulation
only checks).  The simulation of an optimization's final layout does not check
(the optimization judges it).  In the GUI the limits of a simulation are the
optional fields of the simulation parameters; a blank field uses the
optimization constraints (Optimization parameters), else the template
(`gui_adapter.plant_limits(states, "sim")`).
An optimization result has `metadata["limits"]` too: the limits it kept
(`dt_max` None when the soil limit at the boundary was off; the optimization
settings can switch it off, `optimization["soil_limit"] = False`).

#### Soil sensors at the property boundary

The soil limit is checked at sensors on the exterior of every part of the
available area (holes are not property lines).  Without saved sensors every run
places them itself, every `boundary_sensor_spacing` m (10 m) from the first
vertex of each exterior (`backend.layout.convex_parts.boundary_sensors`).  The
plant configuration can save its own (`config["sensors"]`, see
`gui_adapter.place_sensor_points`): uniform (the same rule with another spacing;
10 m gives the runs' own sensors to 0.1 mm), downstream under groundwater flow,
or placed by hand on the boundary.  `backend.layout.sensors` places them:

- `uniform_sensors(area, spacing)`: as `boundary_sensors`;
- `downstream_sensors(area, spacing, direction_xy, spread_deg)`: per part, the
  apex is the centroid of the part with its holes filled and the axis the flow
  direction (where the water flows to).  The exit point (the farthest crossing
  of the axis with the exterior) is always kept; further points lie every
  `spacing` m along the exterior from it and are kept within `spread_deg` of the
  axis.  Spread 0 keeps only the exit point; a part the axis does not leave
  gives none;
- `snap_to_border(points, area)`: the nearest exterior points.

The builders pass saved sensors in each run's frame as `sensor_xy`
(`SimulationConfig`: frame of `positions`, with `boundary_polygon`;
`OptimizationConfig`: frame of `polygon`; `SystemSpec`: the joint run's common
frame, for the plant's own boundary only, the convex hull keeps its sensors
every 10 m), with the set-up note "Soil limit checked at N saved sensor
locations".  The run folder then has `sensors.geojson` (a joint run: in the
plant's folder) and the manifest config `n_saved_sensors`.

### Optimization with live progress

```python
cfg, notes = gui_adapter.build_optimization_config_for_array(1, states, years=10)

def on_progress(p):     # -> emit a Qt signal in the GUI
    if getattr(p, "iteration", None) is not None:      # OptimizationProgress
        print(p.iteration, p.length, p.t_out_max, p.soil_dt)
    else:                                               # SimulationProgress (final design)
        print(p.stage, p.message)

res = run_optimization(cfg, progress_cb=on_progress, should_cancel=lambda: False)
res.optimal_positions   # (Nb, 2)   res.optimal_length   res.length_history
res.metadata["simulation"]          # SimulationResult of the final design, or None
```

The goal decides the mode: `"length"` (fixed positions, the length only) or
`"systemdesign"` (positions and length; pilot boreholes keep their position).

#### Start layout of a system design

Since batch 7 a system design starts from a layout computed beforehand in the plant
configuration (*Borehole field*), not from one the run draws itself:

```python
res = gui_adapter.compute_start_layout_for_config(
    states["config"], 16, 5.0, groundwater=True, velocity="1e-7", direction_deg="90",
    mode="random")                    # "random" | "table" | "cells"; in a worker thread
res["bhes"]                           # the table rows to write (pilots first)
states["config"]["start_layout"] = res["start_layout"]   # stored with the plant
gui_adapter.start_layout_status(states)   # {"state": "fresh" | "outdated" | "missing", ...}
```

Mode "random" is the start layout the run made itself until batch 6 (random points,
seed 42, and the flow-biased CVT with delta = d_min/2, in the optimization's frame):
the same numbers bit for bit.  "table" starts the CVT from the table positions,
"cells" keeps them and makes only their cells (per convex part of the area, every
point in the part that covers it).  The stored layout (`config["start_layout"]`: the
points and cells in lat/lon at full precision, the inputs and fingerprints of the
area and the table) is used while it is fresh: `cfg.start_positions` (the pilots
first; `n_boreholes` is their count) and `cfg.start_regions` (their cells) in the run
frame, `cfg.start_info` (source, mode, beta, notes), `cfg.metadata["start_cells"]`
(rings for the live page).  It is outdated when the area, the BHE table (positions,
names, pilot marks; not the order of the rows), d_min, the groundwater flow (on/off,
direction; not the speed) or -- in a joint run, mode "random" -- the boreholes of the
other plants that cut the area changed: the run then starts from the table positions
with new Voronoi cells and a note.  Without one the builders stop with a set-up
message (unless every BHE is a pilot); a length optimization needs table positions.
The run makes no CVT: `backend.layout.start_layout.geometry_from_layout` turns the
positions and cells into the geometry manager the optimizers read (cells None: the
Voronoi cells of the positions).  A config built without `start_positions` (scripts,
the examples above with hand-made configs) still makes the random layout in the run,
as before.  Joint runs: `SystemSpec.positions` of a designing plant is its start
layout, `SystemSpec.start_regions` its cells (`MultiSystemConfig.metadata
["systems"][i]["start_cells"]` for the live page); without positions the run makes
it (`multi_system_service._ShiftedGeometry`).

After the solve the final design is simulated with the run's inputs
(`simulate_final_design`: the same parameters, load, years, time step, model
and BHE type, and the soil map settings of `cfg`).  The results window shows
this simulation in its fluid and thermal tabs, and its outlet min/max join the
limit check at the end.  `metadata["simulation_status"]` says how it went:
`"done"`, `"run_cancelled"` (a cancelled run is not simulated), `"cancelled"`
(cancelled during the simulation) or `"failed"` (with a run note).  While it
runs, the sink gets `SimulationProgress` reports (stage `"final_simulation"`
first).

The app does not wait for this simulation.  It runs the optimization with
`simulate_final=False`: the run ends after the solve, with
`metadata["simulation_status"] == "pending"` and the limit check on the
optimizer's own readings.  The simulation of the final design then runs as a
job of its own, and its result is applied to the optimization result:

```python
from backend.services.optimization_service import (
    FinalSimulationRequest, attach_final_simulation, run_final_simulation)

res = run_optimization(cfg, simulate_final=False)       # "pending"
request = FinalSimulationRequest.of(cfg, res)            # or: manager.submit(request)
fin = run_final_simulation(request)                     # never raises for a failure
attach_final_simulation(res, fin.simulation, fin.status, fin.note,
                        record_error=fin.record_error)
```

`attach_final_simulation` checks the limits again with the simulated outlet and
sets `success`, `message`, `violations`, `final_readings`, the simulation and
its status and the run notes exactly as `run_optimization(cfg)` (the default,
`simulate_final=True`) does in one go.  `record_error` (the simulation's record
in the run folder failed) becomes `metadata["record_error"]` unless the result
has one already; a note that is already among the run notes is not added
again.  The scripts and the stage checks use the default.

#### Convergence thresholds

`cfg.solver_options.stop_length` / `stop_position` [m] (`SolverOptions`) end a
run before its iteration limit.  The app sets them from the optimization
settings (*Convergence threshold: length change / position change*): a blank
field, or a project saved without them, uses `DEFAULT_STOP_LENGTH` 0.5 m and
`DEFAULT_STOP_POSITION` 0.1 m (`backend/models/config.py`,
`gui_adapter.stop_thresholds`).  `None` (the dataclass default, so scripts keep
SciPy's own stop) or 0 in either: no early stop.  They are not SciPy options:
`as_dict()` leaves them out (trust-constr rejects an unknown option).

- A trust-constr solve (the system design on every model, a coupled-2D length,
  a joint run) stops after two successive accepted iterations in which no
  length changed by the length threshold or more (a joint run: the largest
  change over the optimized plants) and no free borehole moved by the position
  threshold or more (its displacement), when the design keeps the limits the
  run checks at the end within 0.02 K at the checked times (the fluid at the
  critical hours, the soil sensors, the hull) and lies within 1 mm of its cells.
  A rejected step or a barrier restart (the same iterate again) is skipped;
  each solve of the exchange of critical hours starts anew; trust-constr's
  first steps are at most about 1 m (trust radius), so one small step is not
  enough.  The callback ends the solve (SciPy status 3), and
  `optimization_service.apply_early_stop` makes the result converged with its
  own message ("Stopped by the convergence thresholds: …") and
  `metadata["early_stop"]`: `{"kind": "iterations", "iteration", "length",
  "position", "length_threshold", "position_threshold", "streak"}` (the largest
  change over the last two iterations [m]; `position` None without free
  boreholes).  The exchange of critical hours, the limit check at the end and
  the simulation of the final design follow as after any other stop, so a limit
  broken between the checked hours still makes the result not successful.
- The length search of a single plant (coupled 1D Newton, uniform Brent) stops
  once the bracket [lo, hi] of the root (R(lo) > 0 >= R(hi)) is narrower than
  the length threshold and reports its feasible end `hi`, at most the threshold
  longer than the root: `metadata["length_search"]["status"] == "threshold"`,
  `metadata["early_stop"]["kind"] == "length_search"`.  Newton steps that
  approach the root from one side leave the bracket wide; the search then
  converges as before.
- `metadata["convergence_thresholds"]` (also in the manifest's config and in
  `joint_config.json`): `{"stop_length", "stop_position", "active"}`.  A joint
  run uses the first optimized plant's values, like the iteration limit.
- `OptimizationProgress.change` is the change of an iterate (`{"length",
  "position"}` [m], None for the first iterate of a solve, a repeated one and
  the length search); the run log prints it (`| dL … m dp … m`) and the live
  page shows it next to the iteration count.

#### Final length and layered ground (batch 11)

- `cfg.round_length` [m] (`SystemSpec.round_length` in a joint run): the final
  length is rounded up to a multiple of it before the final design is simulated
  (`rounded_length`; never above L_max; a cancelled run keeps its last length).
  The app passes 1 m unless *Round the optimized length up to whole metres* is
  off.  `metadata["length_rounding"]`: `{"step", "raw", "rounded", "max_up"}`
  (a joint run: `{"step", "max_up", "plants": [{"index", "name", "step", "raw",
  "rounded"}]}`), with a run note.  The optimizer's readings stay those of the
  unrounded length; the final simulation checks the rounded one.
- `cfg.soil_profile` (`backend.models.soil_profile`: `{"layers": [[bottom m, λ,
  cᵥ MJ/(m³·K)], ...], "heat_flow": qGEO W/m²}`) with `cfg.soil_average_depth`
  [m]: the soil of `parameters` was averaged down to that depth for the
  optimization (the app: the reference depth of the subsurface form, else the
  start length).  `final_simulation_config` averages the layers again down to
  the final length (λ, α and qGEO / λ, `soil_section_at`; below the table the
  deepest layer is extended), a joint run its final state down to the deepest
  final length.  `metadata["soil_averaging"]`: `{"optimization", "final"}`
  (`average_summary` each: depth, λ, C, α, table bottom, extension).  A limit
  that only this final check breaks gives `metadata["final_check_warning"]` (a
  run note too).  Without a profile the soil stays as given.  Since the soil and
  flow batch the length correction runs before the final check (next section),
  and a joint run's final state averages each system down to its own final
  length.
- `cfg.metadata["fluid"]` (`{"name", "freezing_point"}`) travels into the
  results' metadata (display only: the app's frost warnings).

#### Length correction, layered ground, variable flow (the soil and flow batch)

New fields (after `peaks`, pass them by keyword):

```python
SimulationConfig(..., boundary_depth=None,   # z [m] of the boundary reading; None: L/2
                 flow_control=None)          # backend.models.flow.FlowControl
OptimizationConfig(..., flow_control=None)
SystemSpec(..., soil_depth=None,             # depth [m] this system's soil is averaged to
           flow_control=None)                # during the run; None: soil_average_depth
SimulationResult(..., flow_rate=None)        # total mass flow per step [kg/s], 0 = pump off
OptimizationProgress(..., phase=None)        # None or "length_correction"
FlowControl(spread_heat_k, spread_cool_k, variable=False, min_fraction=0.10)
```

- **Length correction** (`optimization_service._correct_length`, joint:
  `multi_system_service._correct_joint_lengths`; the search, margins and notes
  are in `backend/services/final_check.py`).  After the rounding the residual
  R(L) = the largest limit margin [K] of the final design (positions fixed) is
  evaluated with the final check's physics: the soil averaged down to L
  (`soil_section_at`), the layered ground temperature and, when the variable
  flow applies, its outlet correction Δ(L).  `grid_length_search` finds the
  shortest grid length (`round_length`, else 0.1 m) with R ≤ 0, lengthening when
  R(L0) > 0.02 K and shortening only when a limit binds (the length search
  ended on a limit, or the optimizer's readings lie within 0.1 K of one); at
  most 12 evaluations per search, 20 states per joint run.
  It runs only when the soil changes with the length (`soil_changed`) or the
  variable flow applies; otherwise `metadata["length_correction"]` is None and
  the numbers are those of before.  Each evaluation reports
  `OptimizationCallback.correction_step` (phase "length_correction"; the
  iteration count does not grow).  `metadata["length_correction"]` (single run):
  `{"status": "kept" | "lengthened" | "shortened" | "at_max" | "max_evals" |
  "cancelled", "basis": ["soil"] | ["flow"] | ["soil", "flow"], "from", "to",
  "raw", "step", "binds", "below", "l_max", "depth_opt", "lambda_opt",
  "lambda_from", "lambda_to", "evaluations": [{"length", "residual", "active",
  "readings"}], "broken_at_from", "broken_at_to", "readings",
  "optimizer_readings", "optimizer_broken", "optimizer_converged",
  "flow_classes", "runtime_seconds"}`; a cancelled
  correction keeps the optimizer's length (`to` = `from`).  A joint run:
  `{"status": "kept" | "changed" | "at_max" | "max_evals" | "cancelled", "basis",
  "systems": [{"index", "name", "from", "to", "step", "binds", "status",
  "reason": "own" | "joint" | None, "below", "readings", "optimizer_broken",
  "optimizer_converged"}], "joint": None | {"status", "percent", "hull_dt",
  "limit", "systems", "optimizer_hull_dt", "optimizer_broken"}, "optimizer_converged",
  "evaluations", "runtime_seconds"}` (the adapter's `_plant_correction(info, index)` gives one
  system's entry in the single-run keys).  `final_readings` and
  `optimizer_readings` are the corrected readings; `optimizer_broken` lists the
  limits the optimizer's own result (its soil, the constant flow, before rounding)
  breaks (`limit_violations`), `optimizer_converged` is the solver's success
  (an infeasible length search counts as converged), `optimizer_hull_dt` the
  optimizer's last hull reading and the joint `optimizer_broken` the simulated
  systems' fluid limits its result breaks (the joint run widens the last iterate's
  readings by `res.final_outlet` / `res.final_events`); a correction that
  lengthens then adds a sentence (`final_check.optimizer_sentence`).  The manifest's `extra` gets
  `length_correction`.  `final_check_warning(info, violations, *, checked,
  flow)` (now in `final_check`, re-exported by `optimization_service`) gives no
  soil warning after a correction; a joint run stores a list of "{name}: …"
  texts.
- **Final check with the soil limit** (A4): `final_simulation_config` passes
  `boundary_polygon`, the saved sensors (`sensor_xy`, moved like the area),
  `boundary_sensor_spacing` and `boundary_depth = soil_check_depth(cfg, model)`
  (worst depth / L/2: None; start: half the clipped start length; fixed: the
  fixed depth) whenever the run checks the soil limit, and always
  `flow_control`.  `with_simulated_readings(readings, simulation, soil=True)`
  takes the outlet extremes over the finite pump-on values (peaks included) and
  the larger soil value.
- **Layered ground temperature**: `soil_section_at` writes
  `geothermal_profile` (`[[bottom_m, qGEO/λ_i], ...]`, None for one λ or qGEO 0)
  into the soil section; the core reads it (`optigeos_v2/ground_profile.py`):
  T(z) = T0 + ∫ qGEO/λ(z) dz in every model, map bases at T(z).  Without it the
  linear profile of before runs bit for bit.
- **Per-system soil of a joint run**: `run_soil_depths(cfg)`,
  `final_soil_depths(cfg, lengths)`, `system_soil_section(cfg, system,
  depth=None)`, `_Setup(cfg, positions, soil_depths=None)` with `own_soil`,
  `cross_soil` (λ, α at the shallower depth of each pair) and
  `at_lengths(lengths)` (the final state; returns itself when nothing changes).
  `MultiSystemConfig.soil` is the site section (T0, advection,
  `geothermal_profile`; its λ / α only the fallback of a system without
  `soil_depth`).  `joint_soil_map(cfg, positions, lengths, depth, *,
  optimized)` is the public map of a stored joint run (the results window's
  recompute).  Joint metadata: `soil_systems` (`[{index, name, depth,
  conductivity, diffusivity, heat_capacity, extended_by}]`), `soil_cross`
  (`[{indices, depth, conductivity, diffusivity}]`), `soil_averaging` in the
  shape `{"systems": [{index, name, optimization, final}]}` (stored results keep
  the old `{"optimization", "final"}`; `gui_adapter._plant_soil_averaging` reads
  both), and per plant result `soil_average`.
- **Variable flow** (`backend/services/flow_control.py`): with
  `flow_control.variable` and an hourly profile on a 1-h step
  (`applicability(...)` None), the run at the constant design flow gets the
  outlet correction Δ of the uniform model over flow classes (`flow_nodes`, PCHIP
  in ln m; `variable_flow_delta`), `outlet += Δ`, `inlet = inlet_of(...)`;
  pump-off steps (no ground load) have flow 0 and are left out of the min. /
  max. and the limit checks (`SimulationResult.pump_on`, `min_inlet_series`,
  `max_inlet_series`).  Otherwise the run keeps the constant flow, mode
  "variable_not_applied" with a reason ("profile", "step", "convention").
  `metadata["flow"]` on every simulation and plant result: `{"mode", "reason",
  "design_kg_s", "per_borehole_kg_s", "re_design", "rb_design", "laminar",
  "spread_heat_k", "spread_cool_k", "spread_at_heat_peak_k",
  "spread_at_cool_peak_k"}` plus, variable only, `"min_fraction", "min_kg_s"`
  (total), `"pump_on_share", "at_min_share", "laminar_share", "re_min",
  "laminar_below_kg_s"` (per BHE), `"transit_min_minutes", "classes",
  "resistance_sets", "seconds", "outlet_constant_min", "outlet_constant_max"`;
  an optimization's `metadata["flow"]` is that of its constant design flow plus
  `"final_check"`.  Notes: `metadata["flow_notes"]` (like `map_notes`), the
  laminar note (Re per pipe < 2300) in every flow mode.  The summary gets
  `flow_mode` and `pump_on_share`, the config meta `flow_control`.

### Joint runs (several plants, one ground)

```python
from backend.services.multi_system_service import run_multi

plants = [{"index": 1, "name": "Anlage 1", "states": s1, "start": 0, "operate": 10, "role": "opt"},
          {"index": 2, "name": "Anlage 2", "states": s2, "start": 2, "operate": 8, "role": "sim"}]
cfg, notes = gui_adapter.build_multi_system_config(plants)
res = run_multi(cfg, progress_cb=on_progress)
```

`run_multi` runs `run_multi_simulation` when every plant is simulated, else
`run_multi_optimization`.  All plants share the site (layers, T0, qGEO,
groundwater); with a layer table each plant averages the layers down to its own
depth (`SystemSpec.soil_depth`: a simulated plant its borehole length, an
optimized one its reference depth, else its start length, the final state its
own final length) and each pair of plants down to the shallower of the two
(the soil and flow batch; before, every plant used the soil averaged down to the
deepest plant).  Each plant runs in its own years, and the soil limit is checked
on every optimized plant's boundary and on the hull of all plots.

A joint simulation checks every plant like a simulation of its own: each
plant's result (`res.systems[i].metadata`) gets `limits`, `final_readings` and
`violations` (the fluid always; the soil ΔT at its own boundary,
`metadata["boundary_dt"]`, only when `SystemSpec.soil_constraint` is set: for a
simulated plant it means "its soil limit is checked"), and
`res.metadata["violations"]` holds all of them (with a run note); the hull is
not judged.  In a joint optimization a simulated plant's fluid limits are
constraints and its soil limit is not checked; every plant's entry of
`metadata["systems"]` and its simulated result get `limits` (the values the run
kept, None for a limit that was not a constraint).

### Background runs

```python
from backend.io.run_store import RunStore
from backend.services import RunManager, RunListener

manager = RunManager(run_store=RunStore("runs"), listener=RunListener(
    on_status=lambda job: ...,        # wrap these as Qt signals
    on_progress=lambda job, p: ...,
    on_finished=lambda job: ...,
))
job_id = manager.submit(cfg, name="Anlage 1")   # SimulationConfig, OptimizationConfig
manager.cancel(job_id)                          # or MultiSystemConfig
```

The kind of a job follows its configuration: `"simulation"`, `"optimization"`,
`"multi_simulation"` / `"multi_optimization"`, and `"final_simulation"` for a
`FinalSimulationRequest` (its result is a `FinalSimulationResult`: simulation,
status, note, the optimization's run folder; a failed simulation ends the job
as an error without raising, with the reason in the note).
`submit(..., options={"simulate_final": False})` passes options to
`run_optimization`; `background=True` marks a job the caller started on its own.

The GUI uses it through `gui/core/compute_bridge.py` (one worker thread; the
listener callbacks become Qt signals).  Never call the services directly on the
UI thread: they block for seconds to minutes.  After a single-plant
optimization the project window submits the final simulation as a background
job (`submit_final_simulation`; signals `backgroundProgress` /
`backgroundFinished`, no window opens) and applies it when it ends.  Every new
calculation cancels a background job first, and so do closing the project
window and opening another project.  Background jobs run one after another on
a daemon thread of their own: a cancelled one finishes its current step there,
so the new run starts at once on the regular worker, and quitting the app does
not wait for it (its log then ends with the status "aborted (app closed)", and
so does the `final_simulation` section of the run folder's manifest while it is
still `pending`; the files already in `final_simulation/` are listed, the one
being written then may be incomplete).  `job.run_dir` and the End section of
the job's log name the run folder, also of a run that failed or was cancelled
without a result.
Joint runs are not affected: their final evaluation is part of the joint run.
After `RunManager.shutdown()`, `submit` raises `RuntimeError` and registers
nothing.

### Run folders and run logs

With a `RunStore` (`run_store=` of the services; the app uses `runs/` in the
app folder, or `runs` in the user data folder when the app folder is not
writable) every run gets a folder `runs/<UTC time>_<name>/`: its inputs are
written at the start, its outputs after the solve, and `manifest.json` at the
end.  The run never reads these files back.  The run log names the folder as
soon as it is made.

Single runs:

```
parameters.yaml              inputs (hashed in the manifest)
demand.csv                   ground load [W] as the run used it (one value per line)
boreholes.geojson            borehole positions [m, the run's local frame]: a simulation,
                             a length optimization
map_area.geojson             simulation with a soil map: the open area the map covers
property.geojson             available area (optimization)
pilots.geojson               pilot boreholes (system design with pilots)
start_layout.geojson         system design: the start layout (points "start" with pilot
                             flag and name, their cells "cell")
outlet_fluid_temperature.csv simulation: the series [°C], one value per step
inlet_fluid_temperature.csv
flow_rate.csv                simulation with the variable flow: total flow [kg/s] per
                             step (0 = pump off)
peaks.csv                    peak loads of a monthly table (input, only with peaks)
peak_temperatures.csv        simulation: outlet / inlet [°C] at every peak (only with peaks)
soil_field.npz               simulation: soil map (xv, yv, temp_grid [°C] with NaN outside
                             the map's region, positions, t_soil_base)
bhe_layout.geojson           optimization: the final layout
convergence.npz              optimization: length_history, objective_history
final_simulation/            optimization: the simulation of the final layout
  outlet_fluid_temperature.csv, inlet_fluid_temperature.csv, soil_field.npz
  final_simulation.json      its status, note, runtime and what was simulated
manifest.json
```

Joint runs (`multi_simulation`, `multi_optimization`):

```
joint_config.json            the joint settings (soil, depth mode, step, years, solver
                             options, seed, ...), every plant (role, goal, lengths,
                             start values, years, folder, soil_depth, its own soil λ /
                             α / C, flow_control) and soil_cross (the pairs' soil)
plant_<index>_<name>/        per plant, the file names of a single run: parameters.yaml
                             (with the plant's own soil section), flow_rate.csv (variable
                             flow), parameters_flat.json (only when the
                             plant was given ready SI values, which the run then uses),
                             demand.csv, boreholes.geojson (a system design:
                             start_layout.geojson), pilots.geojson,
                             property.geojson, outlet/inlet series (NaN outside the
                             plant's operating years), bhe_layout.geojson (optimization:
                             final positions)
time_years.csv               the common time axis [years]
soil_field.npz               the shared soil map (NaN outside the map's region)
convergence.npz              optimization
manifest.json
```

`manifest.json`: run id, kind, name, times, `status`, seed, solver version,
`inputs` with their SHA-256 (`input_sha256`), `outputs`, `runtime_seconds`,
`config`, `summary`, the set-up and run notes; an optimization also `success`,
`message`, `violations`, `final_readings` and `final_simulation` (status
`pending` / `run_cancelled` / `done` / `cancelled` / `failed` / `aborted (app
closed)`, note, runtime, files); a joint run `plants` and the soil readings at
the boundaries.  The `config` of a system design has `start_layout` (`source`
"stored" or "table, outdated", `mode`, `beta`, `seed`, `computed`; None when the
run made its own random layout); a joint run's `joint_config.json` has it per
plant (`start_layout`: the source).
`status` is

- `done`: finished (an optimization: and successful);
- `error`: an optimization that finished without success (not converged or a
  limit broken; `message` and `violations` say which);
- `failed`: the run raised; `error` holds "<ExceptionType>: <message>" (the
  run log has the traceback; the exception reaches the caller unchanged);
- `cancelled`: stopped by the user (a cancelled optimization keeps its last
  layout).

The simulation of an optimization's final layout, in the run
(`simulate_final=True`) as in the app's separate job, writes
`final_simulation/` and rewrites the manifest with the limit check that
includes it (`finish_final_simulation`, the same code as
`attach_final_simulation`), so both ways leave the same folder.

Writing a run folder never costs a result: a file that cannot be written (a
full disk, no permission) is left out, its traceback goes into the run log,
the result gets `metadata["record_error"]` ("<ExceptionType>: <message>") and
a run note, and the manifest gets `record_error` (`record_errors` when there
are several) when it can still be written.  The same holds for the simulation
of an optimization's final layout: a file of `final_simulation/` (or the
manifest update) that cannot be written sets `record_error` of the
`FinalSimulationResult`, of the optimization result (`metadata["record_error"]`
through `attach_final_simulation`, unless it has one) and, when the manifest
can still be written, of its `final_simulation` section and its top level.
A run folder that cannot be created at all (no
permission, a path too long, a full disk) does not stop the run either: it
computes without a folder (`run_dir` None), with the same note and
`record_error`.

- `backend.io.run_log`: one text log per calculation (environment, plants,
  configuration with the SI values, set-up notes, every iteration, result, run
  notes, traceback) with the project embedded.  Recover the project with
  `python -m backend.io.run_log extract LOGFILE OUT.optigeos`.  The background
  simulation of an optimization's final layout has a log of its own (kind
  `final_simulation`, pointing to the optimization's log); the optimization's
  log says so in its "Final simulation" section.

### Maximum number of BHEs in an area

```python
from backend.layout import max_packing

# area: shapely (Multi)Polygon in metres, may be irregular, with holes, in parts
xy = max_packing.max_layout(area, d=6.0, margin=1.0, fixed=pilots_xy)  # fixed rows first
```

Lattice search + insert-and-relax optimisation; the method, benchmark and
references are in the module docstring. Uses `numba` when installed (the first
call compiles for ~15 s, then it is cached), otherwise a slower numpy path.
Command line: `python -m backend.layout.max_packing area.shp -d 6 -o bhes.csv`.

## Notes / limitations

- Temperatures in the flattened parameter dict are SI base units (**Kelvin**);
  the results hold fluid and soil temperatures in °C.
- A simulation job cannot be interrupted mid-flight; cancellation only
  prevents a *queued* run from starting.  (`run_simulation` can stop between
  its steps with `should_cancel`; the run manager uses that only for the
  simulation of an optimization's final design, in the run or as a
  `"final_simulation"` job.)  A step that has started runs to its end (the
  soil map of the `S2_length` final layout takes about 1.5 s; a simulation
  with a soil limit, and since the soil and flow batch the final layout's
  simulation of a run that checks the soil limit, reads its sensors in a
  further step, about 4 s for `S1_simulation`); a cancelled
  background simulation does that on its own thread, next to the new run.  An optimization cancels at
  the next iteration boundary, and its last layout is then not simulated.
- Threaded workers are fine for a prototype (NumPy releases the GIL). For hard
  isolation under many concurrent runs, swap `RunManager`'s executor for a
  `QProcess`/`multiprocessing` backend — the public API stays the same.

## Batch T2: inputs converted in the GUI adapter

- Pipe distance: the BHE window stores the value as typed
  (`ews["ews"]["Mittenabstand U-Rohr"]`) with how it is measured
  (`ews["pipe_distance_definition"]`: `centre_opposite`, `centre_adjacent`,
  `clear_opposite`, `clear_adjacent`; absent = the core's meaning; helpers in
  `gui/core/pipe_spacing.py`).  `gui_adapter._parameters` converts it once to the
  core's `bhe["pipe_distance"]` (Single-U: centre distance of the two pipes;
  Double-U: centre distance of ADJACENT pipes, r_c = value/√2), with direct
  formulas and the outside diameter of the window, else the template's.  A value
  of the core's meaning is passed unchanged (the same float and string, so every
  older project computes bit-identically).  The core (`optigeos_v2`), its
  parameter file and `build_resistances` are unchanged.  With `strict=True` (the
  run builders) an impossible geometry raises a ValueError in user terms before
  the core's own check (tolerance 1e-9 mm, so nothing the core accepts is
  refused); a joint run names the system.
- Demand: a building load is converted to the ground load per value in
  `gui/core/demand_model.py` with free cooling (×1), a chiller (×(1 + 1/EER)) or
  both (×(1 + (1 − s)/EER)), one COP / EER or 12 monthly values (730-h month
  blocks), and hot water from the annual total or a file column (W per value,
  × (1 − 1/COP_DHW)).  `gui_adapter.ground_load_profile` =
  `demand_model.ground_load`; `plant_peaks` uses `demand_model.peak_factors` and
  `monthly_table.peak_loads(..., factors=)`.  The backend and `optigeos_v2` still
  receive the ground load in W per value and are unchanged; a demand without the
  T2 keys is converted bit-identically as before.
- `run_cache.inputs_key`: the T2 demand keys count only where they change the run
  (a building load's `cooling_mode` passive / mixed, its share in mixed mode,
  `cop_mode` monthly with its monthly values, `dhw_source` profile with
  `profile_dhw` while hot water is on; then `dhw_total` is left out); `import` is
  a display key; a legacy pipe definition is left out.
- Backend texts for the user (`ui_text` notes, ValueError guards, run-log lines)
  say "BHE system" and "initial layout"; identifiers, run-folder names
  (`plant_<i>_<name>`), the record class `plant` and project keys are unchanged.
