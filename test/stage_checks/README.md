# Stage checks — optigeos_v2 core

Small projects for checking the tool after each stage of the move to the
`optigeos_v2` computation core.  The load profiles and the T-log are stored in
the project files, so the projects run on any machine.

- **S1, S2** (one plant): plant 1 of `test/Beispielprojekt.optigeos`, 25
  boreholes in Garching, real hourly load profile, three layers (clay/silt,
  water-saturated, 0–30 m; sandstone 30–70 m; granite 70–120 m), with
  groundwater flow.
- **S3** (two neighbouring plants): the S1/S2 plant plus plant 2 of the example
  project as its neighbour (8 double-U boreholes, 100 m, flow from a fixed
  3 K spread).  Plant 2's load is scaled by 0.35: at full load it exceeds
  T_max = 40 °C on its own, and the tool would then drop its fluid bound with a
  note.
- **S4** (the v2 multi-system scenarios): the scenarios `sim2`, `opt1_sim1` and
  `opt2` of `case_studies/multi_system/scenarios`, entered as a user would.
  The setup has two rectangular plots 8 m apart:
  - S1: 48 × 36 m, 12 single-U boreholes at 110 m;
  - S2: 36 × 36 m, 9 single-U boreholes at 90 m.

  `S4_opt2` starts both plants at 100 m, as the research run does.  The
  inputs are the parameters of `parameters_test.yaml` (λ 1.9 W/(m K),
  groundwater 1e-7 m/s towards east) and the shared demand, scaled per plant.
  The limits are T 0–38 °C, ΔT 1.5 K, d_min 8 m and L 50–150 m (L_min from
  the template).  In `S4_opt1_sim1` the
  soil constraint sits at the scenarios' fixed depth z* = 50 m; `S4_opt2` uses
  the moving depth (see *Reference numbers*).  The projects leave out the
  random per-system perturbation of the scenario script (`noise`,
  `demand_noise`).
  The numbers therefore differ from the scenarios' `summary.json`; the
  engine itself reproduces those (see *Validation* below).
- **S5** (batch 13, the monthly table with peak loads): S1 with its hourly
  ground load turned into a monthly table, as a user would type it (made by
  `make_s5_monthly_peaks.py` in this folder; `--check` compares the stored
  file).  The energies are the means of the extraction and the injection part
  of S1's 8760 hourly values per 730-h block (18.18 / 193.10 MWh/a), the peaks
  the largest hourly value of each part per block: heating 64.95, 60.74, 43.52,
  37.85 kW (January–April) and 5.74, 42.31, 57.21 kW (October–December),
  cooling 35.77 … 139.73 kW in every month.  The duration is 6 h, or the whole
  hours that fit into the month's energy (April heating 4 h, October heating
  5 h).  Every peak ends at the end of its month, except the February heating
  peak (start of the month) and the August cooling peak (middle), which cover
  window ends between the monthly steps.

| Project | Plants (timeline) | Run | What it checks |
|---|---|---|---|
| `S1_simulation` | 1: 0 → 10 | Simulation | v2 simulation (coupled 1D), results window, soil map |
| `S2_length` | 1: 0 → 10 | Optimization, goal *Length (depth only)* | length search with fixed positions, fluid and soil constraint |
| `S2_systemdesign` | 1: 0 → 5 | Optimization, goal *System design*, 16 BHE (20 iterations) | the stored start layout (flow-biased Voronoi, computed in the plant configuration), joint optimization of length and positions |
| `S2_systemdesign_pilots` | 1: 0 → 5 | as above, BHE-1 and BHE-25 are pilots | pilots keep their position |
| `S3_multi_simulation` | 1: 0 → 10, 2: 2 → 10 | both simulated together | joint simulation with a later start, shared soil map, plant selector in the results window |
| `S3_multi_length` | 1 and 2: 0 → 3 | plant 1 *Length*, plant 2 simulated | the neighbour's heat in plant 1's fluid constraint and in the constraint on the hull of both plots; plant 2's fluid bounds |
| `S3_multi_systemdesign` | 1 and 2: 0 → 3 | plant 1 *System design* with 9 BHE (10 iterations), plant 2 simulated | a joint system design next to a simulated neighbour (plant 2 is 51.5 m from plant 1's area, so the d_min exclusion around its boreholes does not act here) |
| `S4_sim2` | S1 and S2: 0 → 10 | both simulated | scenario `sim2` |
| `S4_opt1_sim1` | S1 and S2: 0 → 10 | S1 simulated, S2 *System design* (40 iterations) | scenario `opt1_sim1` |
| `S4_opt2` | S1 and S2: 0 → 10 | both *System design* (moving soil depth, up to 150 iterations) | scenario `opt2`, two plants optimized together |
| `S5_monthly_peaks` | 1: 0 → 10 | Simulation, monthly steps | the monthly table with peak loads (7 heating and 12 cooling peaks a year, 190 events): the outlet at every peak, the KPIs including the peaks, markers in the results and the report |

## In the app

1. `python main.py` → **Open project** → one of the files above.
2. **Calculation** → *Simulation* or *Optimization*.
   - With more than one active plant, every plant with *Simulation* or
     *Optimization* ticked is calculated **together**: one shared ground, each
     plant in its own years of the timeline.
   - If one plant is optimized, the live optimization window opens. Its info
     panel shows the boreholes per plant ("9 + 8"), and the status line lists
     every plant's length.  Otherwise a progress dialog runs the joint
     simulation.
   - The results windows have a **plant selector**.  The other plants are
     drawn in their own colours on the map, and the soil map is the shared
     field of all plants.
   - After a single-plant optimization the live window says finished as
     soon as the solve ends, and **Results** opens at once.  The final layout
     is then simulated in the background (no window; the status bar shows
     *Simulating the final layout…*).  A results window opened meanwhile says
     so in its fluid and thermal tabs and fills them when the simulation is
     done; the report judges with the run's own values until then and says
     that the simulation is still running.  A limit that only the simulation
     finds turns the result into *limits exceeded* (status, map label).
     Starting another calculation, closing the project or opening another
     one cancels the background simulation.  A joint run simulates every
     plant within the run, as before.  A cancelled single-plant run is not
     simulated, and the fluid tab says so.
   - **Results** and the report show the most recent calculation; a source
     line names it and says when the inputs were changed after it.  *As a new
     scenario* in the Save dialog of the results window keeps the run's inputs
     with its results, and loading that scenario in **Scenarios**
     shows them again (the fluid curves as a min/max envelope).  The project
     file itself does not keep the last calculation.
3. The run length is the plant's duration: its timeline in the project window,
   stored in the project file.  The same value is the duration in
   **Simulation parameters** and **Optimization parameters**.  A change in either
   form moves the timeline's end year.
4. The computation model can be changed in **Edit → Simulation parameters**
   and **Edit → Optimization parameters** (*Computation model*).  A joint run of
   several plants always uses coupled 1D (with a note when another model is
   chosen).  The optimization parameters also set the depth of the soil
   constraint (default: moving, the mean of L/2 over the plants;
   `S4_opt1_sim1`: fixed 50 m) and the minimum depth L_min (*Min. depth*,
   default 50 m from the template; no stage-check project saves its own), the
   lower bound of every optimized length.  With a fixed depth deeper than
   L_min, the live window warns in its configuration panel, from the start of
   the run, for each optimized plant: its length can fall below that depth,
   where the soil value is read below the borehole bottom and hardly limits
   the length (see `S4_opt2`).  `S4_opt1_sim1` no longer shows this warning:
   its z\* = 50 m is not deeper than L_min = 50 m, so S2 cannot end below it
   (with the earlier L_min of 10 m it ended at 25.8 m).  A length that ends
   below the depth also gets a run note.
5. **Max. iterations** in **Edit → Optimization parameters** is saved per plant;
   each stage-check project saves its own limit (20, 10, 40 or 150).  A plant
   without saved settings uses the core's default, 150 (`optigeos_v2/nlp.py`;
   before, the tool used 20).  A joint run uses the limit of the first
   optimized plant.  The length search of a single plant (coupled 1D,
   uniform) does not use the limit.  The **convergence thresholds** below it
   (length change 0.5 m, position change 0.1 m; no stage-check project saves
   them, so all run with these defaults) end a run earlier: after two
   successive iterations below both, when every limit is kept (0.02 K).  The
   run is then *converged* ("Stopped by the convergence thresholds: …"); a
   joint run uses the first optimized plant's values, and the length search
   stops once the length is known to within the length threshold (its
   feasible end).  0 in either field switches this off.
6. **Time step:** one per plant, the same field in **Simulation parameters**
   and **Optimization parameters** (1, 2, 3, 4, 6, 8, 12 or 24 h, or one month;
   default 1 h).  The resolution of the load profile is taken from its length
   (8760 hourly, 365 daily or 12 monthly values per year), and the calculation
   runs in the coarser of the two: a daily profile always in 24-h steps.  A
   step above 1 h averages the load (the energy is kept) and smooths the
   extreme fluid temperatures; the inter-borehole term stays lumped in blocks
   of about one month.  A joint run uses the smallest step of its plants.
   Every stage-check project uses 1 h with an hourly profile.

What a joint run does:

- **Subsurface:** λ and α are averaged down to the deepest plant (with a note).
- **Fluid limits:** each plant is checked in its own operating years.
- **Soil limit, per plant:** the plant's own heat (not its neighbours'),
  read on its own boundary at the end of its own operation.
- **Soil limit, total field:** read on the convex hull of all plots at the end
  of the horizon (*hull_dT*).  The hull can include land between the plots.
- **Bounds dropped by a pre-check:** a simulated plant may already violate its
  fluid bound on its own, or the simulated plants alone may exceed the hull
  limit.  The bound is then dropped, with a note.
- **Critical hours:** the optimizer bounds the outlet at the coldest and the
  warmest hour of the start design.  If the result peaks at another hour
  beyond a limit (by more than 0.02 K), the optimization continues from the
  result with that hour added, at most two more rounds, with a note.  The
  iteration limit applies to each round.  A result that still breaks a fluid
  limit after the last round is reported as not successful.  The
  single-plant system design (coupled 1D) does the same; coupled 2D and the
  uniform model do not.
- **Limits at the end** (every optimization, single and joint): the final
  design is checked against every limit the run used: each plant's fluid
  limits in its own years (the full outlet series for the coupled-1D design;
  for a single plant also the simulation of the final design, every step),
  the soil limit on each optimized plant's boundary (with the depth rule the
  constraint used), and the hull.  A value more than 0.02 K beyond its limit
  makes the result not successful, with a message and a run note such as
  `BHE system 1: Outlet temperature 69.30 °C > T_max 40 °C` (the checks run
  without the app's translator, so notes are English; German in the app).  The app then shows
  *limits exceeded* in red with the broken limits, in the live window and the
  results window (in a joint run for every plant, its own limits first).

The notes are part of the result (`metadata["notes"]`) and are printed by the
check script below.  In the app the **Notes (n)** button lists the notes of
the set-up and of the run: in the live optimization window (under the Cancel
button), in the simulation results (under the key figures) and in the results
window (summary card).  When a run ends, the live window also lists the run's notes
under the result.  While a run goes on, the live window and the progress dialog
of a simulation do not list them; the Notes button has them.

## Headless (same code, no windows)

From the repository root:

```
python test/stage_checks/run_checks.py                  # all projects
python test/stage_checks/run_checks.py S2_length        # one project (name, or prefix)
python test/stage_checks/run_checks.py S3 S4            # all projects of stages 3 and 4
python test/stage_checks/run_checks.py --model uniform  # with another computation model
python test/stage_checks/run_checks.py --update         # store the numbers as the new reference
```

The script reads each project as the app does: shared subsurface, run length
from the timeline, run configuration from the project-window code
(`gui/core/gui_adapter.py`).  A single-plant optimization also simulates its
final design within the run (`run_optimization`'s default; the app runs the
same simulation as a background job after the run, with the same limit
check); the script prints that simulation's outlet min/max as a note (not
compared).  A project with more than one runnable plant goes
through the joint run (`build_multi_system_config` →
`backend/services/multi_system_service.py`).  The script then prints the key
numbers and compares them with `expected.json`: temperatures within 0.05 K,
everything else within 1 %.

The script uses its own data folder (`optigeos_stage_checks` in Python's temp
folder, `tempfile.gettempdir()`: `TMPDIR`, `TEMP` or `TMP`, usually `%TEMP%`;
unless `OPTIGEOS_DATA_DIR` is set), so it never reads or changes your material
library or settings; the blank λ / cᵥ of the S1–S3 layers come from the
materials supplied with the program (printed as a note).

A joint run prints:

- per plant, with the prefix `p1_`, `p2_`: the role (`sim`/`opt`), the
  borehole count, the length, fluid min/max, and ΔT on its own boundary;
- `hull_dT_K`: ΔT on the hull of all plots;
- `min_distance_m`: the closest pair of boreholes over all plants;
- for a joint optimization also `converged`, `iterations`,
  `total_length_m` (the drilled metres of all plants) and `limits_ok` (no
  limit broken by more than 0.02 K at the end; a single-plant optimization
  prints it too).

The exit code is 1 when a number differs, a reference value is missing from
the run, a project has no reference yet, or a project fails.  With `--update`
it is 1 only when a project fails: differences and missing references are
then overwritten.  A failing project prints its traceback and the others still
run; with `--update` it is not stored.  The exit code is 2 when no project
matches the names given.  `--model` has no effect on the joint runs (always
coupled 1D; the script says so).
References for the default model (coupled 1D) are stored under the project
name; references for another model are stored as `NAME@model` (first run that
model with `--update`).

## Reference numbers (coupled 1D)

`expected.json` holds all values (rewritten on 2026-11-14 for batch 6 and
batch 4 and on 2026-11-10 with the per-borehole flow fix, see *Changes to the
stage-2 numbers*).  Runtimes are from the development machine (2026-11-15,
batch 7) and vary with its load.
The single-plant optimizations include the simulation of the final design
(about 1.5–5 s; 22–36 s before batch 6); the check runs it
right after the optimization, the app in the background after the results are
shown.

One plant:

| Project | Result | Fluid min / max | Soil ΔT at the boundary | Runtime |
|---|---|---|---|---|
| `S1_simulation` | 25 × 120 m, last-year mean outlet 15.12 °C | 9.57 / 21.15 °C | 1.29 K (soil map) | ≈ 8–10 s |
| `S2_length` | L* = 50.00 m (L_min), 1250 m in total, 1 evaluation; length correction: kept (1 check) | 2.89 / 38.06 °C | 1.65 K | ≈ 25 s |
| `S2_systemdesign` | L* = 61.79 m, rounded 62 m, corrected to 71 m, 1136 m in total, 20 iterations | 2.88 / 39.57 °C | 1.84 K | ≈ 3 min |
| `S2_systemdesign_pilots` | L* = 63.77 m, rounded 64 m, corrected to 71 m, 1136 m in total, pilots unchanged | 2.88 / 39.72 °C | 1.93 K | ≈ 3–3.5 min |
| `S5_monthly_peaks` | 25 × 120 m, 190 peaks, last-year mean outlet 15.12 °C | 9.14 / 21.33 °C with the peaks (heating peak at the start of February, year 1 / cooling peak at the end of July, year 10); 11.62 / 17.66 °C with the monthly mean loads | 1.30 K (soil map) | ≈ 2–5 s |

`S2_length` stops at L_min = 50 m after one evaluation (status *at_min*,
`converged` true): at L_min every limit is already kept, so the bound, not a
limit, sets the length, and the run notes say that a shorter borehole may
keep the limits too ("Length 50.0 m is at the minimum depth L_min = 50 m: …";
`run_checks.py` prints the notes, `expected.json` does not compare them).
Before batch 4 (L_min = 10 m) T_max held it at
39.56 m after 7 Newton steps (9 evaluations: L_min, L_max, then the steps).
The length search reports *not converged* at its limit of 40 Newton
steps (the feasible end of the bracket is shown) and *no feasible length*
only when a limit is still violated at L_max; any other error of an
evaluation stops the run with its traceback in the run log.

Joint runs (plant 1 · plant 2; soil ΔT: each plant's own heat on its own
boundary, then the total field on the hull):

| Project | Result | Fluid min / max | Soil ΔT | Runtime |
|---|---|---|---|---|
| `S3_multi_simulation` | 25 × 120 m · 8 × 100 m | 9.57 / 21.15 · 7.79 / 25.38 °C | 0.79 · 1.00, hull 1.00 K | ≈ 4–5 s |
| `S3_multi_length` | plant 1: L* = 50.00 m (L_min), converged after 7 iterations (convergence thresholds); lengths checked, kept | 2.89 / 37.30 · 7.79 / 24.97 °C | 0.52 · 0.71, hull 0.52 K | ≈ 12 s |
| `S3_multi_systemdesign` | plant 1: 9 × 110 m after the length correction (optimizer 103.09 m, rounded 104 m, 10 iterations), 1790 m in total | 3.59 / 38.69 · 7.79 / 24.97 °C | 1.99 (soil limit active) · 0.71, hull 1.97 K | ≈ 30 s |
| `S4_sim2` | 12 × 110 m · 9 × 90 m | 12.77 / 21.91 · 12.78 / 22.01 °C | 1.38 · 1.18, hull 1.34 K | ≈ 1 s |
| `S4_opt1_sim1` | S2: 9 × 50.00 m (L_min; S1 simulated), converged after 27 iterations (convergence thresholds) | 12.77 / 21.91 · 10.84 / 27.42 °C | 1.37 · 1.07, hull 1.23 K | ≈ 20 s |
| `S4_opt2` | 12 × 71.49 m · 9 × 50.75 m, 1315 m in total, converged after 25 iterations | 11.44 / 25.70 · 10.90 / 27.24 °C | 1.50 · 1.40, hull 1.50 K | ≈ 30 s |

Plant 2 of the S3 projects keeps its 8 × 100 m in every run (simulated).  In
`S4_opt1_sim1` the simulated S1's outlet differs from `S4_sim2` by 0.001 K,
although S2 changes from 9 × 90 m to 9 × 50 m: at 8 m plot spacing S2 hardly
reaches S1's outlet.  S1's own boundary value agrees to 1.4e-3 K: it counts
only S1's boreholes, but their heat flow comes from the coupled solve of
both plants.

`S4_opt2` uses the moving soil depth (the mean of L/2 over both plants), not
the scenario's fixed z\* = 50 m.  With the fixed depth the run did not
converge, also from the research start (100 m): it was still running after
125 iterations (measured before the per-borehole flow fix of 2026-11-10 and
with L_min = 10 m; the lengths below are from that run).  Since batch 4
L_min = 50 m = z\* keeps both lengths at or above z\*; the fixed-depth run
has not been repeated.

- **S1 passes z\*.** S1 slides down along its soil limit until its length is
  below z\* = 50 m.  From there the soil value is read below the borehole
  bottom and falls, so the soil limit lets go.
- **The solver crawls.** Both plants end held only by T_max (33.27 m and
  26.56 m).  The lengths no longer change, but the optimality falls by only
  about 2e-4 per iteration; after 125 iterations it is still 2.3e-2.

The research run stayed above z\*: S1 = 81.3 m, held by its soil limit.
With the moving depth the same start converges after 25 iterations.  S1's
soil limit and the hull limit are active (1.50 K on S1's boundary, 1.50 K
on the hull); S2 stays at 1.40 K, and both outlets stay well inside
0–38 °C.

## Validation of the multi-system engine (stage 3)

The joint run was checked against the stored v2 results, with the research
inputs and the research's flow convention (`flow_convention="shared"`, kept
as a legacy option, see below), at the stored designs:

| Scenario | v2 `summary.json` | Tool (multi-system service) |
|---|---|---|
| `sim2` | outlet max 26.29445 / 29.11971 °C | 26.2945 / 29.1196 °C, soil maxima equal |
| `opt1_sim1` | L_S2 = 53.885 m | 53.884 m |
| `opt2` | L = 81.288 / 53.978 m | 81.288 / 53.978 m, soil maxima equal |

The project path (`S4_sim2` through `gui_adapter`) gives the same outlet
temperatures as the engine called directly, to 1e-7 K.  The moving soil depth
z* and its derivative were checked against central differences (relative error
2e-10 for lengths, 2e-8 for positions).

**Flow convention.** Since 2026-11-10 the tool gives each borehole's
analytical BHE solution the flow of that borehole, the plant's flow (from the
BHE window) divided by its borehole count, the same flow its resistances are
computed with; the fluid term divides one borehole's load by one borehole's
capacity rate (`flow_convention="per_borehole"`, the default of
`ModelBuilder` and `MultiSystemConfig`).  One plant then agrees with the
single-plant coupled-1D solver up to the discretisation (about 0.01 K),
whatever its borehole count.  Two older conventions put a total flow into the
solution of one borehole: `"system"` (the tool until 2026-11-10: the plant's
own total flow) and `"shared"` (the research scripts: the template flow,
10.34 kg/s, for every system).  Both make the β too small (N times with
`"system"`) and the fluid term N times too small, so the fluid temperature
swing grows with the borehole count.  They are kept only to reproduce old
numbers bit for bit.  With `"system"` the stored scenarios gave
`sim2` outlet max 22.43 / 22.63 °C, `opt1_sim1` L_S2 = 27.18 m and `opt2`
L = 81.34 / 27.28 m; they have not been run with the per-borehole flow.

## Changes to the stage-2 numbers

**Batch P2 (groundwater only in the aquifer layers, decision 6; the soil map refined
around the boreholes; drilling area, required inputs, recovery copy; 2026-12-06):
`expected.json` unchanged.**  S1, S2_length, S2_systemdesign, S2_systemdesign_pilots,
the three S3 projects and S5 had `layer_gw` [false, true, true]; every layer is marked
now (the S4 projects had [true] already; `test/Beispielprojekt.optigeos` too).  With
every layer marked the calculation is the one before batch P2 (no aquifer keys in the
soil profile, v over the whole length), so the groundwater change moves no number; the
PE-12a note no longer shows.  `test/checks/aquifer_velocity_check.py` part `stage` checks
it.  Item 4 (the soil map refined around the boreholes: rings of points from the
borehole wall outwards and a grid between them, drawn through a triangulation) moves two
numbers on purpose: `soil_dT_max_K` of `S1_simulation` from 1.28653 K (after P1;
`expected.json` 1.28683) to 1.30756 K and of `S5_monthly_peaks` from 1.29896 K
(`expected.json` 1.29925) to 1.31616 K (+0.021 / +0.017 K, inside the 0.05 K tolerance;
`expected.json` keeps the former values).  The 4 m grid missed the peak of the warm plume
about 3 m downstream of a borehole (a dense-ring reference gives 1.3131 / 1.3184 K).
Every other number is unchanged: the limits read the sensors, not the map; the joint
maps change but no stage number reads them.  `test/checks/core_grad_check.py` part peaks
pins S5 at 1.3161568226799023 K (± 5e-4 K); `test/checks/soil_map_rings_check.py` is
new.  No stage project has a drilling area (`drill_polygons`), and none gets a finding of
the extended decision 17a (never-saved windows, blank T_min / T_max).

**Batch P1 (partner feedback: overflow-free groundwater kernels, fluid limits at the
outlet / inlet / mean, base-load and free-cooling checks, input checks; 2026-12-05):
`expected.json` unchanged.**  One number moves on purpose: the single-plant soil maps
under groundwater flow are read from a scaled radial table times a shift factor
(NF-EN-01, `optigeos_v2/VENDORED.md`), so `soil_dT_max_K` of `S1_simulation` goes from
1.28683 to 1.28653 K and of `S5_monthly_peaks` from 1.29925 to 1.29896 K (about 2e-4
relative, more accurate, inside the 0.05 K tolerance; `expected.json` keeps the former
values).  Every other number is unchanged to round-off: fluid series and lengths at most
1.1e-13 K / 8.0e-11 m (`S4_opt1_sim1` min_distance_m), the boundary readings 2.1e-11
relative; S2_systemdesign's trust-constr counters moved (nfev 18 -> 17, CG 74 -> 78) with
the same design within 5.7e-14 K.  Every stage project keeps the defaults of the new
inputs (limits at the BHE outlet, no base-load limits, no free-cooling check, heat flux
input), so `fluid_shift` is None and those paths are the code of before.  Runs of the
projects with groundwater now carry the note that the flow acts on the whole borehole
length (PE-12a; until batch P2, see above); the stage checks do not compare notes.
The three wave gates of the batch ran all 11 projects: 177 of 177 numbers match.  `test/checks/soil_lookup_check.py`
(`MAP400_REF` 1.28653 K) and `core_grad_check.py` part peaks (S5 soil_dT_max_K on its
own) follow NF-EN-01.

**Batch T3 (speed-ups, peak pulses at true times, cancel points, notes, report;
2026-11-25): no number changes.** One run of all 11 projects without `--update`
(finish of T3, 126 s in all) matched `expected.json`; the iteration counts are
unchanged (S2_systemdesign 20, S2_systemdesign_pilots 20, S3_multi_length 7,
S3_multi_systemdesign 10, S4_opt1_sim1 27, S4_opt2 25). Speed-up c (separable
shared-depth soil) changes S2_systemdesign, S2_systemdesign_pilots and
S2_length by round-off only (S2_systemdesign: raw length 2.9e-13 m, positions
6.5e-13 m apart; SciPy's inner counters moved, nfev 17 -> 18, CG 78 -> 74);
speed-up b does not reach the stage cases (S2_length stops at L_min); speed-up
d is bit-identical where no sensor widens (no stage project uses the worst
depth); speed-up e changes the joint Jacobian at round-off (S3 positions 3e-13
m, S4_opt2 4.1e-12 m); a and f and the cancel points are bit-identical; the
peak pulses at true times are bit-identical on S5_monthly_peaks (730-h axis,
all 11 numbers equal). Stage runtimes of this run: S2_systemdesign 28.8 s,
S2_systemdesign_pilots 24.9 s, S4_opt2 15.9 s, S4_opt1_sim1 12.5 s,
S3_multi_systemdesign 7.0 s.

**Batch T2 (usability, location, demand window, maps, report, pipe distance;
2026-11-25): no number changes.**  No stage project has the new demand keys
(`cooling_mode`, `free_cooling_share`, `cop_mode`, `cop_monthly`, `eer_monthly`,
`dhw_source`, `profile_dhw`, `import`) or `pipe_distance_definition`, so the
load conversion and the pipe distance keep their old meaning (an absent key is
the meaning of before; `adapter_t2_check.py`: the flat `pipe_distance` of all 19
BHE states is the stored value, S1–S3 and S5 0.07 m Double-U adjacent, S4
0.083 m Single-U; the ground load of all 19 demands is bit-identical).  One run
of all projects without `--update` (finish of T2) matched `expected.json`.  Run
notes read differently ("system configuration", "initial layout", the
conversion named in the load note); the stage checks do not compare notes.  The
distance checks of the System configuration allow 0.5 % (`geo.distance_tol`),
so `S4_opt2` system 1 no longer shows a false property-distance note (BHE-3 and
BHE-5 are 4.006 m from the boundary in UTM, 3.998 m in the table frame).

**The soil and flow batch (length correction, per-system soil, layered ground
temperature, fixed-spread flow mode; 2026-11-24).**  One full run of all
projects (`run_checks.py`, 520 s), compared with the expected changes of the
batch plan; seven projects were stored from that run (the numbers exactly as
`--update` writes them, without a second run): `S1_simulation`, `S2_length`,
`S2_systemdesign`, `S2_systemdesign_pilots`, `S3_multi_length`,
`S3_multi_simulation`, `S5_monthly_peaks`.  The S4 projects (one layer, qGEO 0)
pass unchanged.  `S3_multi_systemdesign` ends outside the planned range (below)
and was stored afterwards with `--update`, after the review fixes.  Reasons: A the length correction after the optimizer
(positions kept, whole metres) and A4 the soil limit in the single-system final
check; B each system's own soil in joint runs (cross terms at the shallower
depth); B8 the layered ground temperature T(z) = T0 + qGEO·∫dz/λ(z), which the
stage projects' layers (S1–S3, S5: 30 / 70 / 120 m, λ 1.7 / 2.3 / 3.4 W/(m·K),
qGEO 0.065 W/m²) raise by +0.078 / +0.111 / +0.300 / +0.367 K in the mean over
50 / 70 / 100 / 120 m.  New notes are not compared: the laminar note (Re 2126
per pipe at 1.2 m³/h per Double-U borehole with glycol) for system 1 of S1, S2,
S3 and S5, the length-correction notes, the per-system soil notes and the
profile note.

- `S1_simulation` (B8, +0.364 K on every outlet value): `outlet_max_C` 20.790 →
  21.154, `outlet_min_C` 9.206 → 9.570, `outlet_last_year_mean_C` 14.756 →
  15.120 °C; `soil_dT_max_K` 1.28683 unchanged (2.5e-14: a ΔT does not see the
  ground temperature).
- `S5_monthly_peaks` (B8, +0.364 K): `outlet_max_C` 20.964 → 21.329,
  `outlet_min_C` 8.781 → 9.145, `outlet_series_max_C` 17.297 → 17.661,
  `outlet_series_min_C` 11.257 → 11.622, `outlet_last_year_mean_C` 14.757 →
  15.122 °C; `soil_dT_max_K` 1.29925 and 190 peaks unchanged.
- `S2_length` (A, A4, B8): 50 m, 1250 m, converged, 1 iteration and limits kept
  stay; the correction checks 50 m with the soil averaged down to 50 m (λ 1.940
  instead of 2.608 W/(m·K) at 120 m) and keeps it (1 evaluation), so the
  reported readings are those of 50 m: `outlet_min_C` 3.530 → 2.894,
  `outlet_max_C` 33.935 → 38.063 °C, `soil_dT_boundary_K` 1.401 → 1.650 K (the
  final check's boundary reading, within the plan's 2.89 ± 0.05 / 38.06 ± 0.05 /
  1.650 ± 0.01).
- `S2_systemdesign` (A, B8): the optimizer ends at 61.79 m, rounded 62 m; at 62 m
  with the soil of 62 m the layout breaks T_max (44.17 °C) and the soil limit
  (2.08 K), so the correction lengthens to 71 m (70 m still breaks a limit):
  `length_m` 62 → 71, `total_length_m` 992 → 1136, `limits_ok` False → True,
  `outlet_min_C` 1.768 → 2.882, `outlet_max_C` 40.002 → 39.570 °C,
  `soil_dT_boundary_K` 1.966 → 1.839 K; `min_distance_m` 8.681 → 8.778 m (the
  optimizer sees the layered ground temperature, so its positions move a
  little).  Planned: 71 (70–72) m, 1120–1152 m, about 2.9 / 39.6 °C (≤ 40.02),
  about 1.83 K (≤ 2.02).  Converged stays False, 20 iterations.
- `S2_systemdesign_pilots` (A, B8): 63.77 m, rounded 64 m, breaks T_max (43.22
  °C) and the soil limit (2.12 K) at 64 m, corrected to 71 m: `length_m` 64 →
  71, `total_length_m` 1024 → 1136, `limits_ok` False → True, `outlet_min_C`
  2.241 → 2.882 (the same 16 boreholes at 71 m as `S2_systemdesign`: the
  heating minimum of year 1 hardly depends on the layout), `outlet_max_C`
  38.910 → 39.721 °C, `soil_dT_boundary_K` 2.000 → 1.928 K; `min_distance_m`
  6.4795 → 6.4789 m; pilots kept.  Planned: 71 m, 1136 m, about 39.7 °C, about
  1.93 K.
- `S3_multi_simulation` (B, B8): system 1 +0.364 K (`p1_outlet_min_C` 9.205 →
  9.569, `p1_outlet_max_C` 20.791 → 21.155 °C); system 2 now uses its own soil
  averaged down to 100 m (λ 2.450 instead of 2.608 at 120 m) and the layered
  ground (`p2_outlet_min_C` 7.520 → 7.792, `p2_outlet_max_C` 24.574 → 25.383 °C,
  `p2_soil_dT_boundary_K` 0.969 → 1.004 K, `hull_dT_K` 0.964 → 0.996 K);
  `p1_soil_dT_boundary_K` 0.786128 unchanged (3e-7 K: system 1's heat flows come
  from the joint solve with system 2's new soil).
- `S3_multi_length` (A, B, B8): 50 m kept (lengths checked, 1 state), 2050 m,
  converged after 7 iterations, limits kept: `p1_outlet_min_C` 3.376 → 2.893,
  `p1_outlet_max_C` 34.070 → 37.303 °C (the final state with system 1's soil at
  50 m), `p1_soil_dT_boundary_K` and `hull_dT_K` 0.483 → 0.524 K,
  `p2_outlet_min_C` 7.493 → 7.792, `p2_outlet_max_C` 24.672 → 24.971 °C (own
  soil and B8); `p2_soil_dT_boundary_K` 0.70848 unchanged (2e-8 K).
- `S3_multi_systemdesign` — **stored at 110 m, outside the planned range**.  The run
  gives `p1_length_m` 110 (planned 106–107), `total_length_m` 1790 (planned 1754
  or 1763), `limits_ok` True, `p1_outlet_min_C` 3.591, `p1_outlet_max_C` 38.693
  °C (planned about 40.0), `p1_soil_dT_boundary_K` 1.990 K and `hull_dT_K` 1.973
  K (planned ≤ 2.02), `p2_outlet_min_C` / `p2_outlet_max_C` 7.792 / 24.971 °C and
  `p2_soil_dT_boundary_K` 0.707 K (as planned); 10 iterations, not converged.
  The optimizer (10 iterations) sees the layered ground temperature and ends on
  other positions at 103.09 m (soil 2.087 K, T_max 40.20 °C), rounded 104 m; at
  that layout the soil limit with the soil of the final length needs 110 m (the
  soil limit is active, T_max is not).  At the batch-11 positions the same
  correction gives the planned 103 → 106 m (R(103) +1.058, R(105) +0.344,
  R(106) −0.0004 K).  This follows the batch's rule (the positions are kept, only the
  length is corrected), so the 110 m are the reference now (`KNOWN_ISSUES.md`).
- S4 projects: unchanged (single layer and qGEO 0: no profile, no correction).

Run times (one run, 2026-11-24): `S2_length` 26 s (final simulation with the
boundary reading 9.4 s), `S2_systemdesign` 183 s, `S2_systemdesign_pilots`
196 s, `S3_multi_length` 12 s, `S3_multi_systemdesign` 30 s (the joint
correction about 20 s: each new state rebuilds the model with the 2U multipole
resistances of every population), the others as before.

**Batch 13 (monthly table with peak loads; 2026-11-23).**  S1–S4 have no peaks
and keep every number (one full run of all projects, no `--update`).  The new
project `S5_monthly_peaks` was stored on its own (`run_checks.py
S5_monthly_peaks --update`).  For a simulation with peaks `run_checks.py`
compares `outlet_min_C` / `outlet_max_C` as the design values over the
monthly series and the peaks (the result's KPIs, what the limit check and the
results window use) and adds `outlet_series_min_C` / `outlet_series_max_C`
(the monthly series alone) and `peaks` (the number of events); projects
without peaks print the same keys as before.  The stored values agree with
the batch-13 design sketch (the same formula evaluated directly, without the
tool's run path) to 3e-5 K: 8.7805 / 20.9643 °C with the peaks and
11.2575 / 17.2972 °C for the series.  The pulse method itself is checked
against the tool's own hourly runs of the explicit base + peak series by
`test/checks/peak_pulse_check.py` (uniform model 0.01 mK, Coupled 1D 1.5 mK
over 3 years) and at service level by `test/checks/peak_run_check.py`.  The
soil-map maximum of S5 (1.30 K) differs from S1's (1.29 K) because the map is
computed from the monthly load; the peaks do not enter the map.

**Batch 11 (calculation inputs; 2026-11-22).**  The owner applies the new rules
to every project (no old values written in).  The full run found 13 numbers in
five projects that differ from the batch-8 reference, all of them explained below;
`expected.json` was then re-stored for `S2_systemdesign`, `S2_systemdesign_pilots`,
`S3_multi_length`, `S3_multi_systemdesign` and `S4_opt2` only.  Three optimizations
now end with `limits_ok` false: `S2_systemdesign` (62 m; the final check at 62 m,
λ 2.01 instead of 2.61 W/(m·K), gives 44.08 °C > 40 °C), `S2_systemdesign_pilots`
(64 m, 43.13 °C) and `S3_multi_systemdesign` (103 m, 40.75 °C, boundary and hull
2.04 K).  The other five projects keep every number.  Changes:

- **Rounding (ID 239).**  Optimized lengths are rounded up to whole metres before
  the final simulation and the report (a length less than 1 mm above a whole
  metre is that metre).  `S2_systemdesign` 61.12 → 62 m (total 977.97 → 992 m),
  `S2_systemdesign_pilots` 63.76 → 64 m (1020.20 → 1024 m),
  `S3_multi_systemdesign` plant 1 102.50 → 103 m (total 1722.51 → 1727 m),
  `S4_opt2` 71.49 / 50.75 → 72 / 51 m (total 1314.66 → 1323 m).  Lengths that
  end on L_min stay (`S2_length`, `S3_multi_length`, `S4_opt1_sim1`: 50 m).
- **Averaging at the final length (ID 23).**  An optimization still averages the
  soil down to its start length (no stage-check project has a reference depth;
  S1–S3: 120 m), but its final check (the simulation of the final layout, the
  final state of a joint run) averages the layers again down to the final length
  (a joint run: the deepest final length).  The S1–S3 layers (λ 2.61 W/(m·K) at
  120 m, 1.94 at 50 m) therefore change the final values of `S2_systemdesign`,
  `S2_systemdesign_pilots` (single runs: `converged` and `limits_ok` can turn
  false when the final check finds a limit broken, with a warning; the outlet
  and soil numbers come from the optimizer and stay), `S3_multi_length` (final
  soil down to 100 m, plant 2's length: every p1/p2 outlet, boundary and hull
  value moves) and `S3_multi_systemdesign` (down to 103 m).  `S2_length` keeps
  every compared number (its final simulation, printed only, now reads
  2.82 / 37.98 °C at 50 m).  The S4 projects have one layer: no change from this,
  but `S4_opt2`'s final state moves with its rounded lengths (outlets, boundary,
  hull).
- **Simulations (ID 23).**  A simulation averages over the borehole length; a
  stored reference depth is not used.  No stage-check project stores one, so
  `S1_simulation`, `S3_multi_simulation` and `S4_sim2` stay (S1 checked:
  9.206 / 20.790 °C).
- **Deepest layer (ID 24).**  Below the layer table the deepest layer is extended
  down to the averaging depth.  No stage-check run reaches below its table (S1–S3
  end at 120 m, S4 at 150 m), so nothing moves from this alone.
- **Materials (ID 214).**  `Luft` (cᵥ 0.0 → 0.0012 MJ/(m³·K)) and `Kunststoff (PE)`
  (no cᵥ → 1.8 MJ/(m³·K)) are not used by any stage-check project.
- The freezing point of the fluid (ID 140) is a warning only: no number changes.

**Changes in batch 7 (speed-ups D and E, start layouts stored with the projects,
convergence thresholds; 2026-11-15).**  Only one stored number moves: `S4_opt1_sim1`
now ends after 27 instead of 28 iterations, stopped by the convergence thresholds
(still converged, the same 9 × 50.00 m; the smallest distance moves by 8e-8 m).
Every other number agrees with the batch-6 reference to round-off (at most 1.4e-7 m
in a total length, 8e-8 m in a distance, 4e-9 K), with the same iteration counts.
- **Start layouts.**  A system design now starts from the start layout computed in
  the plant configuration (*Borehole field*, *Start layout for the optimization*) and
  stored with the plant (`config["start_layout"]`); a run without one is blocked.
  The system-design projects (`S2_systemdesign`, `S2_systemdesign_pilots`,
  `S3_multi_systemdesign`, `S4_opt1_sim1`, `S4_opt2`) and
  `test/Beispielprojekt.optigeos` were given theirs by `store_start_layouts.py` (in
  this folder): mode "random", seed 42, the plant's count (the Optimization
  parameters' 16, 16, 9, 9, 12 + 9 and 25), d_min, groundwater and pilots, as the
  runs made their start layout until batch 6.  Their BHE tables now hold these
  start positions (the pilots first) instead of the grids the runs ignored:
  `S2_systemdesign` 16 instead of 25 rows, `S3_multi_systemdesign` 9 instead of 25.
  The layouts are the single-plant runs' own layouts of batch 6 bit for bit in
  metres (the joint runs' within 1e-9 m: they were made in the joint frame); stored
  in lat/lon (full precision) and mapped into the run's frame again they differ by
  about 2e-9 m, which is where the round-off changes above come from.
  `store_start_layouts.py --check` computes the layouts again and compares them
  with the stored ones (1e-6 m), and `test/checks/start_layout_check.py` checks
  the computation, the stored layouts and the staleness rules.
- **Convergence thresholds.**  The projects save no thresholds, so they run with
  the defaults 0.5 m / 0.1 m (item 5 of *In the app*).  `S3_multi_length` stops by
  them at iteration 7, on the same design as SciPy's gtol stop before (message
  "Stopped by the convergence thresholds: …", not compared); `S4_opt1_sim1` after
  27 instead of 28 iterations (Δp 0.092 / 0.086 m in iterations 25 and 27);
  `S2_systemdesign`, `S2_systemdesign_pilots`, `S3_multi_systemdesign` and
  `S4_opt2` are unchanged (their boreholes still move more than 0.1 m per
  iteration, so they end at their iteration limit or by SciPy's own test);
  `S2_length` stops at L_min before any search step.
  `test/checks/stop_threshold_check.py` checks the thresholds.
- **Speed-ups D and E** change nothing beyond round-off (`test/checks/fluid_rows_check.py`,
  `test/checks/soil_depth_check.py`; each also matched every number of
  `expected.json` on its own).  With the start layout out of the run they make the
  system designs much faster: `S4_opt2` about 28 s (6–6.5 min in batch 6),
  `S4_opt1_sim1` about 20 s (3.5–4 min), `S3_multi_systemdesign` about 12 s
  (about 40 s), `S2_systemdesign` about 2.5–3 min (4–4.5 min).

**Changes in batch 6 (single-plant map, exact boundary reading, speed-ups A–C;
2026-11-14).**  Only one stored number moves: the `S1_simulation` map maximum
1.3099 → 1.2868 K, because a single plant's map now reads the radial response
from a table of 400 radii instead of 50 (the old table read 0.02–0.06 K too
high).  A simulation's boundary sensors are now read at their exact distances
(`S1_simulation` with its soil limit switched on: 0.78521 K; not a stored
number, `test/checks/soil_lookup_check.py` checks it).  The separable soil
evaluations, the merged evaluation times and the set-up caches leave every
other number within 7e-12 of its relative value (`S4_opt1_sim1`'s smallest
distance 9.804489789 m moves by 7e-11 m) and every iteration count unchanged;
the runs are faster (the full set about 20 instead of 40–65 minutes).

**Changes in batch 4 (minimum depth 50 m, map extent; 2026-11-14).**
`expected.json` was rewritten for two changes:

- the minimum depth L_min is 50 m (template, before 10 m; *Min. depth* in the
  optimization parameters), so optimized lengths below 50 m now stop there:
  `S2_length` 39.56 → 50 m after one evaluation (*at_min*; outlet
  1.20 / 40.00 → 3.53 / 33.93 °C, boundary 1.45 → 1.40 K), `S3_multi_length`
  plant 1 38.68 → 50.00 m (converged after 7 instead of 11 iterations), and
  `S4_opt1_sim1` S2 25.77 → 50.00 m, now converged after 28 iterations
  instead of *not converged* after 40 (hull 1.01 → 1.23 K).  The bound also
  enters the trust-constr barrier, so the other system designs and `S4_opt2`
  move slightly (at most 0.03 m: `S2_systemdesign_pilots` 63.73 → 63.76 m);
- the ground temperature map covers the available area (holes filled) plus
  the visualization buffer instead of the borehole field plus the buffer
  (`S1_simulation`: 2 354 instead of 2 070 points), and its maximum moves
  1.33 → 1.31 K.

The simulations (`S3_multi_simulation`, `S4_sim2`) are unchanged.  No
stage-check project has saved sensor locations, so every run keeps its
automatic sensors every 10 m.

**Per-borehole flow (2026-11-10).**  Each borehole's analytical solution and
its fluid term used the plant's total flow with that borehole's resistances
and load, so the fluid temperatures of a field depended on its borehole count
(see *Flow convention* above and `optigeos_v2/VENDORED.md`, *Per-borehole
flow*).  The fix moves the multi-borehole numbers, and `expected.json` was
rewritten with it:

- fluid temperature swings are smaller: `S1_simulation` 8.51 / 22.47 →
  9.21 / 20.79 °C, the joint simulations by 0.2–1.7 K;
- optimized lengths are shorter where a fluid limit holds them: `S2_length`
  42.28 → 39.56 m, `S2_systemdesign` 67.03 → 61.12 m (with pilots 67.24 →
  63.73 m), `S3_multi_length` 41.28 → 38.68 m, `S3_multi_systemdesign`
  118.99 → 102.50 m (now also at its soil and hull limit), `S4_opt1_sim1`
  26.26 → 25.77 m; `S4_opt2`, held by its soil and hull limits, barely moves
  (71.49 / 50.77 → 71.49 / 50.75 m);
- soil values change through the new designs only (the soil map of a given
  layout moves by about 0.01 K).

Two input fixes of stage 3 moved the single-plant numbers slightly:

- **Flow:** the run now uses the flow of the BHE window (per borehole, per
  plant, or from a fixed spread).  Before, every run used the template's
  10.34 kg/s for the whole field, whatever the borehole count and the entry
  in the window (S1/S2: 1.2 m³/h per borehole, 8.75 kg/s for 25 boreholes).
- **Viscosity:** the viscosity field is read in mPa·s.  A value below 0.1 is
  taken as Pa·s, which is how the fluid library fills it; the BHE window now
  converts it to mPa·s.

A third fix touches the system designs: the flow-biased start layout lost
precision for Voronoi edges almost perpendicular to the flow, and in `S4_opt2`
10 of 12 start boreholes fell onto one point.  The fix is in
`optigeos_v2/VENDORED.md`, *Stable weighted centroid*.  The exchange of
critical hours (see *What a joint run does*) leaves the stage-2 numbers as
they are: their final peaks do not exceed a limit by more than 0.02 K, so
no second round starts.

The system designs except `S4_opt2` and `S4_opt1_sim1` (converged after 25
and 27 iterations; the latter stopped by the convergence thresholds since batch 7,
28 iterations before) stop at the iteration limit saved in the project (20 or 10;
shown as *not converged*); their final values are within 0.02 K of the limits
(`limits_ok` true).
Over the last iterations the length changes by less than 0.5 m.  Limits of the
S1–S3 projects: T_min −3 °C, T_max 40 °C, ΔT_max at the boundary 2 K, d_min 5 m,
L_min 50 m (template), L_max 150 m.
