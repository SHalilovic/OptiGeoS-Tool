# Vendored copy of `optigeos_v2`

This folder is a copy of the research code `optigeos_v2` (OptiGeoS v2, package
version 2.0), the computation core of the planning tool.

- Source: the research code OptiGeoS v2 of the OptiGeoS project (not public).
- Copied: 2026-11-04. The source is not under version control, so there is no
  commit hash; the date and path identify the copy.
- Copied: the Python modules and their READMEs. Left out: result data, LaTeX
  notes and PDFs, the package's own `test_*.py` files and the `run_comparison*`
  scripts. The project documentation of the source (`CLAUDE.md`) is kept as
  `DEVELOPER_NOTES.md`.
- Permission to copy: given by the authors.

The package name is kept (`optigeos_v2`): the modules import each other by that
name.  It is imported from the application root (no `pip install`).  The old v1
core (`optigeos`, folder `simple backend information/`) was removed from the
application in stage 5; keeping the name `optigeos_v2` still avoids a clash with
an old editable `optigeos` install.

Changes made for the planning tool are listed here, so a later update from the
source can be merged:

- **Pilot boreholes (fixed positions) in the start layout**
  - `src/voronoi_creator.py`: `weighted_lloyd_algorithm(..., fixed_points=None)`
    puts the given points first and never moves them (`_lloyd_pass(...,
    n_fixed)`); Algorithm 1 (`compute_maximal_beta_global`) and
    `_layout_margin(..., n_fixed)` look only at the free cells;
    `_sample_points_in_polygon` returns an empty array for 0 points.
  - `src/geometry_manager.py`: `GeometryManager(polygon, Nb, fixed_points=None)`
    (`n_fixed`, `fixed_points`); `initialize_layout` passes them on;
    `get_spatial_constraints` builds no cell rows for the fixed points and puts
    zero columns for them in front; `_keep_off_fixed_points` cuts a free cell
    that comes closer than `d_bhe` to a fixed point by the half-plane
    `n.(x - p) >= d_bhe` (only needed when the start layout is closer than
    `d_bhe`, the Algorithm 1 fallback; otherwise the cells are unchanged).
- **Start strictly inside the bounds** (`multipop/multipop_optimization.py`,
  `solve_multi_systems`): x0 is moved 0.1 % of the bound range inside;
  with `Bounds(keep_feasible=True)` trust-constr stopped after one iteration
  when the start length sat on L_max.
- **Length bound kept feasible** (Open work 6 of `DEVELOPER_NOTES.md`):
  `gradients/coupled_optimization_manager.py` (`CoupledOptimizationManager.run`)
  and `src/optimization_manager.py` (`_setup_bounds`, `run`) pass
  `Bounds(..., keep_feasible=[True, False, ...])` and start the length 0.1 %
  inside its bounds.  Without it a 16-borehole system design ended at
  L = −48 m (the model evaluated at negative lengths).
- **Multi-system runs** (`multipop/`), all opt-in; with the defaults the
  case-study scripts gave the same numbers as before (sim2, opt1_sim1 and opt2
  reproduce `summary.json` to 1e-4 K).  Since 2026-11-10 the default flow
  convention is `"per_borehole"`; the case-study numbers need
  `flow_convention="shared"` (see **Per-borehole flow** below):
  - `multipop_kernel.py`: `Population(..., rb=None)`, one borehole radius per
    population (`_rb(p)` in `Lam_self`, `K_self` and the length derivative
    `dKs`).  Before, every population used the ground's single `rb`.
  - `multipop_setup.py`: `ModelBuilder(..., flow_convention="shared")`.
    `"system"` gives each system's analytical BHE solution that system's own
    total flow (`make_bhe_solution(..., flow_total=)`), the convention of the
    single-system pipeline (`pipeline.build_solver`): with it, one system alone
    agrees with the single-system coupled-1D solver to 0.002 K, while the
    shared template flow of the case-study scripts (10.34 kg/s for every
    system) is 3.9 K off for a 12-borehole system with 5.0 kg/s.  (Superseded
    on 2026-11-10: the default is now `"per_borehole"`, `flow_total=` became
    `solution_flow=`; see **Per-borehole flow** below.)  Also
    `sys_defs[X]["params"]` (the system's fluid and borehole parameters),
    `pop_defs[i]["L_ref"]`, the population radius from its borehole diameter,
    and `build(..., want_grad=True)` (False: forward run only).
  - `multipop_soil.py`: `z_mode="moving"` with `z_weights`: z* = sum_p w_p L_p
    (the mean over the systems of L/2), recomputed at every design; the
    Jacobian gains (du/dz*) w_p through a `kind="dz"` kernel.  Checked against
    central differences (relative error 2e-10 for lengths, 2e-8 for positions).
  - `multipop_optimization.py`: `critical_indices(..., windows=)` and
    `solve_multi_systems(..., windows=)` (each system's critical hours only in
    its own operating years), `moving_z_weights`, and the moving depth passed
    through `MultiPopEvaluator` and `soil_precheck`.  A `soil1`/`soil2` entry
    may carry its own `"t_eval_idx"` (`MultiSystemSpec.soil_setup` copies it
    into the group; `soil_by_time` evaluates one time after the other): the
    app reads a system's own boundary at the end of its own operation.
- **Exchange of critical hours** (opt-in; without the new arguments nothing
  changes): the fluid rows are the argmin and argmax hours of the outlet at
  x0 and stay fixed in the solve, so a design far from x0 can peak at another
  hour (the opt2 scenario in the app: S2 from 90 m to 25 m, peak 39.36 °C at
  a new hour with T_max = 38 °C).  `multipop/multipop_optimization.py`:
  `critical_indices(..., extra=)` and `solve_multi_systems(..., crit_extra=)`
  add hours, `res.crit` and the callback's `state.crit` give the hours used.
  `gradients/coupled_optimization_manager.py`: `run(..., extra_index=)` and
  `res.primary_index`.  The app re-solves from the result with the hours
  that it violates (`backend/services/`, at most two extra rounds).
- **Stable weighted centroid** (`src/voronoi_creator.py`): `compute_exp_centroid`
  uses the Taylor series of I0 and I1 for |k.(P_next - P)| < 1e-3 (before:
  the closed forms down to 1e-10).  The closed form of I1 divides a difference
  of order df^2 by df^2; for a Voronoi edge almost perpendicular to the flow
  the centroid came out up to 1.4 km off, and 10 of 12 start boreholes of the
  opt2 scenario fell onto one point.  For |k| diam < 1e-4 it returns the
  first-order expansion z0 + Cov k (`_centroid_first_order`): there the O(|k|)
  parts of the edge sums cancel (0.4 m error at |k| = 1e-8 1/m).
  `_layout_margin` also rejects a layout in which two free generators share a
  cell.
- **Pilot positions pinned in the optimizers** (lower bound = upper bound):
  `gradients/coupled_optimization_manager.py` (`CoupledOptimizationManager.run`)
  and `src/optimization_manager.py` (`OptimizationManager._setup_bounds`).
- **Memory leak with numpy 2.3** (`step_kernel.py`, `coupled_2d/coupled_kernel_2d.py`):
  `np.cumsum(..., out=view)` keeps a reference to the `out` array in numpy
  2.3.1, so every `step_kernel` call leaked its `cum` array (about 0.7 GB per
  design evaluation of a 16-borehole, 5-year optimization; 17 GB committed
  after 20 iterations).  The cumulative sum is now assigned
  (`cum[..., 1:] = np.cumsum(...)`); the result is bit-identical.
- **Per-iteration callback** (live progress, cancel):
  `multipop/multipop_optimization.py` (`solve_multi_systems(..., callback=None)`)
  and `multipop/coupled2d_optimization.py` (`solve_coupled2d_length/joint(...,
  callback=None)`), both forwarded to `nlp.solve`.
- **Time steps other than 1 h** (the app's time step setting: 1, 2, 3, 4, 6,
  8, 12, 24 h or one month of 730 h): every `hrs_block` argument (default
  730) is now a number of HOURS, as its name says.  `step_kernel.py` gains
  `BLOCK_HOURS = 730` and `block_steps(hrs_block, nodes)`, which turns it into
  steps of the node grid, `round(hrs_block h / dt)`, at least one.  It is
  applied at each place that lumps the inter-borehole term:
  `src/FLS_classes.py` (`_Psi_inter`, `_DPsi_inter`,
  `calculate_DeltaT_soil_temperature`), `axial_imposed/FLS_classes_axial.py`
  (`_Psi_field`, whose kernel cache is now also keyed by the step),
  `gradients/coupled_gradient.py` (`_conv_pieces`), `gradients/coupled_soil.py`
  (`CoupledSoilConstraint._prep`), `multipop/multipop_kernel.py`
  (`_outlet_core`) and `multipop/multipop_soil.py`
  (`MultiPopSoilConstraint._prep`).  On the hourly grid this is 730 steps as
  before: the stage-check projects give bit-identical results.  A 24-h grid
  lumps 30 steps (720 h), a monthly grid one step.  Before, a coarser grid
  lumped 730 steps (two years at 24 h).  The conversion sits in the core
  because several internal calls do not forward `hrs_block`
  (`CoupledDesignEvaluator._ensure`, `CoupledOptimizationManager._find_peak_index`,
  `LengthOnlyOptimizer._build`, `OptimizationManager`), so a step count
  passed by the caller would not reach them, and an outlet value would be
  lumped differently from its gradient.  The self term needs no change: it is
  convolved at the step of the grid it is given, and the coupled kernel
  tables are log-spaced from 1 h, so any step of 1 h or more works.  Checked
  on the S1 field: a daily load on 24-h steps against the same load on 1-h
  steps agrees to 0.0002 K at the day ends, and the adjoint dT/dL and the
  coupled soil du/dL agree with central differences to about 1e-6 at 1 h,
  24 h and 730 h.
- **Soil reading of the uniform model at the evaluation time**
  (`src/FLS_classes.py`, `calculate_DeltaT_soil_temperature`): the lumped
  response is now read at the time of step `t_eval_idx` itself, linearly
  between the block ends (as `_Psi_inter` maps its blocks with `np.interp`),
  for the value and both gradients.  Before, it took the end of the block
  holding that step.  At 3, 4, 6, 8, 12 and 24 h the blocks do not divide a
  year, so the end of the padded last block lay up to 717 h after the horizon
  and the soil value came out too high (S2 field, 1 year at 3 h: 0.0960 K
  instead of 0.0837 K).  On the hourly grid (and at 2 h and one month) the
  last block ends on the horizon: `t_eval_idx = -1` gives bit-identical
  results.  The coupled models already read at the exact time.
- **Per-borehole flow in the analytical BHE solution and the fluid term**
  (2026-11-10).  The field solvers mixed the total field flow with
  per-borehole quantities: the resistances were computed with the flow of one
  borehole (m/Nb), but `BHEAnalyticalSolution` got the TOTAL flow m, so
  beta1, beta2 and beta12 = 1/(R^Delta m c_p) were Nb times too small, and
  `BHEFieldSolver._Psi_fluid` / `_DPsi_fluid` / `_DDPsi_fluid` divided the
  load of one borehole (q/Nb) by the total capacity rate m c_p, Nb times too
  small as well.  The fluid temperatures of a field depended on its borehole
  count: 4 boreholes 3 km apart, each like one borehole alone (0.3 kg/s,
  3 kW), came out 0.77 K off the single borehole in every model.  Now:
  - `src/FLS_classes.py`: `per_borehole_params(FLS_params, nb=None)` (a copy
    with flow / nb); `BHEAnalyticalSolution` takes the flow of ONE borehole
    (docstring); `BHEFieldSolver.m_dot_bhe_times_cp` (property, total / Nb)
    in `_Psi_fluid`, `_DPsi_fluid` and `_DDPsi_fluid`.  A solver's FLS_params
    keep the TOTAL flow; `m_dot_total_times_cp` stays for the inlet
    (`calculate_inlet_fluid`: total load over total flow, the same ratio as
    per borehole).
  - Analytical solution with one borehole's flow: `pipeline.build_all`
    (`build_resistances` builds its per-borehole parameters with
    `per_borehole_params` and returns them), `pipeline.build_solver`
    docstring, `cli._uniform_reference`, `optimize._factory`,
    `uncertainty._run_one_draw`, `axial_imposed/run_simulation_axial.py`.
    `gradients/testcase.py`: FLS_params carry the total flow (0.5 kg/s x Nb),
    the solution 0.5 kg/s per BHE, as the case always meant; its outlet is
    bit-identical to before.  `gradients/benchmark.py` scales the total flow
    with the borehole count it sets.
  - `multipop/multipop_setup.py`: `ModelBuilder(..., flow_convention=
    "per_borehole")` is the new default: system X's analytical solution gets
    flow_total_X / N_X (the flow of its resistances; every borehole of a
    system has the same flow, whatever its population), and
    `multipop_kernel.System(..., per_borehole_fluid=True)` divides the load of
    one borehole by one borehole's capacity rate C_f / N_X in the power term
    (`System.fluid_capacity_rate`, value and Jacobian).  `"system"` (the app
    until 2026-11-10) and `"shared"` (the case-study scripts, the default
    until 2026-11-10) are kept as legacy conventions and reproduce the old
    numbers bit for bit; pass `flow_convention="shared"` to reproduce the
    case-study results.  `make_bhe_solution(..., flow_total=)` became
    `solution_flow=` (None: the per-borehole flow); an old caller passing
    `flow_total=` gets a TypeError.  `coupled2d_optimization._build_coupled2d`
    uses the default and so runs with the per-borehole flow too (before:
    `"shared"`, which there equals `"system"`).  The single-field pipeline
    (`pipeline.build_all` and the other entry points above) has no legacy
    switch.
  - The app (`backend/`) builds every analytical solution with one borehole's
    flow (`simulation_service.build_solver`, `optimization_service`
    `_coupled1d_factory` / `_uniform_solver`, `_multipop` with
    `flow_convention="per_borehole"`), and `MultiSystemConfig.flow_convention`
    defaults to `"per_borehole"`.
  - Unchanged on purpose: the inlet, the resistances (already per borehole)
    and every field or system of ONE borehole: bit-identical values,
    Jacobians and joint runs.
  - Effect, multi-borehole fields only (checks of 2026-11-10): one borehole
    vs 4 non-interacting boreholes agree to 2e-13 K in the uniform, coupled
    1D, coupled 2D and multipop models (before 0.77 K); a joint run of two
    plants 3 km apart (4 and 3 boreholes, own flows and loads) equals each
    plant run alone to 1e-13 K; `S2_length` (25 boreholes, 10 years): L* =
    42.28 -> 39.56 m (989 m in total, 9 evaluations, T_max active).
    Gradients against central differences as before: dT/dL 1e-8 (uniform,
    coupled-1D forward mode, multipop), coupled-1D adjoint 1.7e-6 (about the
    same as one borehole at that per-borehole flow), positions 1e-6 to 6e-5
    (the uniform model's position gradient is still the known half of the
    difference quotient).  The effective borehole resistance of the model now
    equals Hellstrom's uniform-wall-temperature Rb* for any borehole count
    (before: +27 % at 4 boreholes, +35 % at 25, 2U at 0.3 kg/s).
  - Stage checks (`test/stage_checks/`): the references in `expected.json`
    were rewritten on 2026-11-10 with this fix; every multi-borehole fluid
    temperature and every length held by a fluid limit moved (`S1_simulation`
    outlet 8.51 / 22.47 -> 9.21 / 20.79 °C), soil values only through the new
    designs.  `test/stage_checks/README.md` (*Changes to the stage-2
    numbers*) lists the main changes.
  - `DEVELOPER_NOTES.md` and the folder READMEs are the source's text and
    were not changed: multi-borehole fluid temperatures and lengths quoted
    there were most likely computed with the old flow (see `KNOWN_ISSUES.md`,
    *Research side*).
- **Uniform model: position gradient of the inter-borehole term**
  (`src/FLS_classes.py`, `BHEFieldSolver._DPsi_inter`, 2026-11-11).  The
  value counts every borehole pair in both roles, k as observer of j and k as
  source seen by j (`_R_sum_neighbors`: S_kj + S_jk = 2 cosh(<p_k - p_j, v>/2a)),
  but the position block differentiated only the observer side,
  sum_j S_kj R_kj.  Without groundwater flow that is exactly half the
  derivative; with flow the size is wrong and some components have the wrong
  sign (ratio to the difference quotient -6 ... 3).  The position columns of
  `calculate_avg_outlet_fluid_jacobian` are this block (dT/dp = -dPsi_inter/dp),
  and that is the Jacobian `src/optimization_manager.OptimizationManager`
  optimizes against: the app's uniform-model system design.
  - Now dRbar/dp_k = (1/Nb) sum_{j != k} [ (v/2a) (S_kj - S_jk) R_kj
    + (S_kj + S_jk) R_kj (p_j - p_k) / (2a tau) ]: 2 sinh in the advection
    part, 2 cosh in the diffusion part, as `gradients/coupled_gradient.py`
    (`_dRn_table`) already has it.  `S_adv` and `S_dif` replace `S_mat`
    (three expressions); the cost is the same.
  - Checked against 4-point central differences (4 boreholes without flow,
    6 and 9 boreholes in irregular layouts with flow; 1 year at 1 h, 3 years
    at 24 h and at 730 h): every position component to 3e-9 ... 1e-7 of the
    largest difference quotient of the row (4e-7 at hour 500, before the end
    of the first 730-h block); before 0.47 ... 1.3.
    `test/gradient_checks/uniform_jacobian_fd.py` asserts this (about 5 s;
    the old method fails it).  The research harness only printed the ratio.
  - Unchanged, bit for bit: every value (outlet, `_Psi_inter`, soil), the
    dT/dL column, the soil Jacobian (already right: 3e-8), uniform
    simulations and the uniform length search (values only).  Stage checks:
    `S1_simulation` and `S2_length` match their references, and with
    `--model uniform` give the same output before and after (neither calls
    `_DPsi_inter`); no reference in `expected.json` is a uniform system
    design.  The coupled and multipop models have their own position
    derivatives and never used this one.
  - Effect, uniform-model system designs only: trust-constr now stops at a
    real KKT point.  Small runs (`OptimizationManager`, 20 x 20 m box,
    9 boreholes, flow (3e-7, 1e-7) m/s, 1 year): before, 25 iterations and
    "gtol satisfied" (optimality 1.6e-5) at L = 137.761 m, where the
    Lagrangian gradient measured with the correct Jacobian is 0.16; after,
    39 iterations, L = 137.736 m, optimality 8.3e-5 reported and measured.
    6 boreholes (24 x 18 m, flow): 22 -> 21 iterations, L = 137.615 ->
    137.609 m (true residual of the old end point 0.047).
    `S2_systemdesign --model uniform` (16 boreholes, 5 years, 20 iterations,
    not converged either way): L = 61.436 -> 61.213 m (983.0 -> 979.4 m in
    total), optimality 5.8e-3 -> 4.9e-3.  Under groundwater flow a design
    can need more iterations than before.
  - The source still has the one-sided formula.  `DEVELOPER_NOTES.md` (Open
    work 4b) and `gradients/README.md` (*Bug in the existing uniform-flux
    fluid gradient*) describe this defect; they are the source's text and
    stay unchanged.  The remark "still the known half" under **Per-borehole
    flow** above is history.
- **One soil evaluation per time, at the rows it needs**
  (`multipop/multipop_optimization.py`, `soil_by_time`, 2026-11-14, batch 6,
  speed-up A).  A group of soil rows may carry its own `t_eval_idx` (a plant
  read at the end of its own operation): the app gives it Nt-1, while the hull
  keeps the default -1.  Both are the same time (`_prep` reads
  `th[t_eval_idx]`) but counted as two, so every soil evaluation of a joint
  run whose plants end with the axis ran twice on all sensors (in the
  "argmax" mode twice the depth search).
  - Now the indices are taken modulo Nt (`_time_index`; out-of-range ones
    stay as they are) and each distinct time is one evaluation.  With several
    distinct times each one reads only the rows of its groups
    (`MultiPopSoilConstraint.restricted(rows)`, a shallow copy with those rows
    of `eval_xy` and `z_grid`, the groups' rows renumbered), except in the
    "argmax" mode, where every time reads all rows: its depth scan widens the
    range for all sensors at once, so a row's z* can depend on the other rows.
    A time whose groups have no rows is not evaluated (empty blocks).
  - Where times merge the result is bit for bit the old one (one evaluation of
    all rows, as before for each time): `S3_multi_systemdesign`'s optimizer
    rows (own end 26279, hull -1) take one evaluation instead of two, values
    and Jacobian equal bit for bit (with the old kernel 33.7 s -> 16.7 s;
    `S4_sim2`'s rows 15.9 s -> 9.0 s); in the "argmax" mode one depth search
    instead of two per evaluation and per final check (counted on S3).  A row
    read at a time of its own can differ in the last digits (summation order
    of the matrix products): the example project's final readings (times
    218999, 87599, -1) read 33 + 134 rows instead of 3 x 167, rows within
    4e-16 K, the readings equal.
- **Separable soil kernel of the multipop sensor constraint**
  (`multipop/multipop_soil.py`, 2026-11-14, batch 6, speed-up C).  The soil
  values, their Jacobian and the joint soil map (`values`,
  `values_and_jacobian` in the depth modes "fixed" and "moving") were most of
  the time of a joint run: for every population, segment and kind (value,
  1/tau, dZ/dL, dZ/dz) `_C` formed pref R(r, tau) D(tau) Z(z*, tau) on all
  unique radii x about 4100 lags, then a cumulative sum and one FFT per load,
  and kept the (sensors x boreholes x segments x months) tensors; the example
  project's soil map peaked at 1.7 GB.
  - The kernel is a product of a radial, a depth and a time factor, and the
    time part of `_C` (step integration on the fine lag grid, convolution with
    the monthly load, interpolation at the lags t* - t_m) is linear and
    independent of the design.  `_time_weights` writes it as weights
    Om^X (S, M, lags) (trapezoid weights of the block integrals times the
    convolution and interpolation; no FFT); the profile increments collapse
    onto the lag axis (eta, zeta per population), and the value and every
    Jacobian column (1/tau, dZ/dL, dZ/dz, one column per design component from
    its sensitivity increments) are one matrix product with pref R D of the
    unique radii (`_separable`, `_radial`), in blocks of 64 sorted radii that
    leave out the lags at which R = exp(-r^2/4 alpha tau)/tau underflows to
    exactly zero.  The module docstring has the formulas.
  - Same API, groups, masks, `_reduce` and Jacobian assembly.  New: the
    constructor argument `kernel` ("separable", the default; "dense" = the
    `_C` path, kept for one stage as the reference of
    `test/checks/soil_separable_check.py` and equal to the previous code bit
    for bit) and `restricted(rows)` (above).  Unchanged: the per-sensor modes
    "argmax" and "grid" (`_C_persensor`, `_resolve_zstar`; separable since
    2026-11-15, next entry) and `values(_C=)`.
  - Agreement with "dense" (round-off only): `S3_multi_systemdesign` start
    design (134 sensors, 19 components, moving and fixed depth) values within
    2.9e-15 K, Jacobian within 4.4e-15 of its largest entry (length columns
    1.1e-14, the implicit dq-sensitivity columns 1.7e-15); `S4_sim2` (58
    sensors, 44 components) 8.9e-16 K and 3.2e-15; the example project
    (`test/Beispielprojekt.optigeos`, every 3rd of 134 sensors, 51
    components) 1.6e-15 K and 4.3e-15; soil maps (S3 334, S4 400 of 523,
    example 338 points) within 4.0e-15 K.  `values` and the value of
    `values_and_jacobian` can differ by 1e-15 K (other matrix product).
  - Time and memory (same laptop and process, 2026-11-14, under load from
    other processes; "dense" = the previous code): S3 values_and_jacobian
    13.7 s -> 0.13 s, values 5.2 s -> 0.07 s, its whole map (334 points)
    11.9 s -> 0.17 s; S4_sim2 values_and_jacobian 14.5 s -> 0.09 s, a map
    chunk of 400 points 18.2 s -> 0.18 s; the example 0.30 s for
    values_and_jacobian on all 134 sensors (dense 14.9 s on 45 of them) and
    0.23 s for its whole map (338 points; dense 27.8 s in 9 x 40 points).  The separable
    evaluation adds about 10-30 MB to the process; the dense map chunk of
    400 points needed up to 1.4 GB.  With A: one optimizer evaluation's soil
    on S3 33.7 s -> 0.13 s; `S4_sim2`'s joint simulation 35 s -> 0.9-2.2 s
    (0.8 s at the 24-h step); `S3_multi_systemdesign` (10 iterations)
    210 s -> 50 s with the same iterations and numbers as `expected.json`
    (p1 length 102.5013446266003 m, boundary 2.7e-13 K); `S3_multi_length`
    matches its reference (7 iterations, converged, 19.6 s); the example
    project's soil 0.2-0.25 s per evaluation (2 x 25 s before), final
    readings 0.1-0.23 s (24 s), soil map 0.2-0.31 s (39 s).
- **Per-sensor soil depths on the separable form** (speed-up E;
  `multipop/multipop_soil.py`, `gradients/coupled_soil.py`, 2026-11-15,
  batch 7).  The depth modes with one depth per sensor -- "argmax" (each
  sensor's worst depth z*) and "grid" (a given depth per row; the tool's
  single-plant "start" and "fixed" depth) -- still formed per-sensor tensors:
  for every population, segment and call a kernel on all (sensor, borehole)
  pairs x about 4100 lags, a cumulative sum and an FFT per load, without
  sharing equal radii; the depth search did that for 25 depths (`scan`) and
  for one sensor at a time in each of about 12 brentq steps.  One joint
  argmax evaluation of `S3_multi_systemdesign` took 140-280 s.
  - `MultiPopSoilConstraint` (joint runs, coupled 2-D): new
    `_persensor_setup` (the time weights `Om` of batch 6, eta, the length
    classes and, for "argmax", the radial weights rho_{e,p,i} = sum_{k in p}
    S_v base(r_ek, tau_i) per sensor and population, from the raw radii, by
    chunks of sensors that leave out the lags at which R is exactly zero;
    `_radial_weights` keeps kappa = sum_p rho_p eta_p instead when a length
    class has more than n populations, e.g. coupled 2-D), `_zstar_separable`
    (scan = one matrix product per class; dG/dz of sensor e = - sum over the
    classes of kappa_e . dZ/dz(z) on the lags at which the sensor's weights
    are not zero, all segments in one call, the bracket ends memoised) and
    `_separable_persensor` (the dict of `_separable` at one depth per row:
    T, Tt and the dZ/dL columns by base x zeta per sensor chunk, the implicit
    columns through C^X[e,k,s,m] = sum_i base Z Om^X[m,i], one matrix
    product per chunk and population, contracted as `_contract_ne` does;
    chunks of at most 32 MB per array).  `values`, `values_and_jacobian`
    and `_resolve_zstar` dispatch to them; the scan grid, the range doubling,
    the bracket, the f == 0 end points, brentq (scipy defaults) and the grid
    fallback are the same code for both kernels.  Populations of equal length
    share their depth factors (coupled 2-D: one class for all boreholes).
  - `CoupledSoilConstraint` (single plant, coupled 1-D): the same for "grid"
    and "argmax" (`_persensor_setup` with `step_kernel_weights`,
    `_zstar_separable`, `_separable_persensor`: T, the 1/tau kernel, the
    implicit tensor A[e,m,s] = -(L Nb) sum_i rho_e,i Z_s(z_e, tau_i) Om[m,i]
    by one matrix product per chunk, the fixed-z length kernel via rho; the
    depth factor once per distinct depth of a chunk), new
    `_values_and_jacobian_separable`; "argmax" forms the setup once in
    `_prep` (`P["sep"]`, `P["z_eval"]` kept).  "fraction" and "absolute"
    unchanged.
  - Both classes: new constructor argument `kernel` ("separable", the
    default; "dense" = the previous per-sensor tensors and search, bit for bit,
    kept for one stage as the reference of `test/checks/soil_depth_check.py`)
    and the records `last_zstar` / `last_zstar_branch` (z* and "brentq",
    "fallback", "lo", "hi" of the most recent search; `restricted` clears them).
    No cache on the objects.  The envelope Jacobian (z* frozen) is unchanged.
  - Agreement with "dense" (`test/checks/soil_depth_check.py`, 2026-11-15):
    "grid" on `S3_multi_systemdesign` (67 sensors, 19 components, read at the
    end and at a third of the axis) rows within 1.8e-15 K, Jacobian within
    6.0e-15 of its largest entry, implicit columns 1.4e-15; the single plant
    of `S2_length` (28 sensors each at the start depth L/2 and at a spread of
    depths, 51 columns) 6.7e-16 K and 6.2e-15.  "argmax": the same branch (all
    brentq here) and z* within 9.8e-13 m for every sensor whose field is at
    least 1e-4 K, rows within 2.7e-15 K, Jacobian within 1.2e-14 of its
    largest entry (S3 every 7th sensor read at two times through
    `soil_by_time`; `S2_length` coupled 1-D every 5th sensor; its first 9
    boreholes as coupled 2-D, 4 sensors).  Weaker fields are not compared:
    there the dense kernel's FFT round-off (relative to the sensor's larger
    values later on the axis) decides the depth -- on S3 after one year a
    hull sensor at 2e-6 K differs by 3.5e-10 m (dense dG/dz off by about
    1e-21, separable 1e-24 at its root), and at hull sensors the heat has not
    reached (1e-60 .. 1e-13 K) the dense scan values are FFT noise of about
    1e-37 K, so the dense search ends on a random depth or the grid fallback;
    the separable form computes these fields to round-off, so its search there
    is reproducible.  The shared-depth modes are untouched
    (`test/checks/soil_separable_check.py` gives the numbers of batch 6).  Not
    a stage-check case: no project uses "argmax", the single-plant "start" /
    "fixed" or the joint "grid" mode; `S4_opt1_sim1` (joint, "fixed" = one
    shared depth) matches `expected.json` (28 iterations).
  - Time (same laptop, under load from other processes): one joint argmax
    evaluation of `S3_multi_systemdesign` (134 sensors, 19 components)
    275 s -> 4.5 s (the search 256 s -> 2.6 s), its final argmax check
    (values) > 286 s -> 5.4 s, the whole run with max. 1 iteration > 590 s
    (stopped by the watchdog in the final check) -> 27 s; the single plant of
    `S2_length` (56 sensors, 25 boreholes, 10 years) at the start depth
    values_and_jacobian 18.7 s -> 0.17 s (without the sensitivity marches of
    the design, 1.2 s, the same for both), values 6.2 s -> 0.13 s, in
    "argmax" values_and_jacobian 220 s -> 2.3 s, values 2.0 s (one search
    each); coupled 2-D argmax (56 sensors, 25
    populations, 75 components) values_and_jacobian 1.8 s, values 1.3 s
    (`soil_by_time` on 6 of the sensors: dense 58 s, separable 0.4 s).
    Memory: the per-sensor setup and chunks add about 30-60 MB (S3 run peak
    370 MB, before 476 MB).
- **Single-plant soil maps: separable radial lookup, exact radii**
  (2026-11-14, batch 6).  The two map routines
  (`soil_map_axial.AxialSoilMapMixin.calculate_DeltaT_soil_temperature_on_meshgrid`,
  coupled 1D / 2D, and `src/FLS_classes.BHEFieldSolver`'s routine of the same
  name, uniform model) built their radial table with one `step_kernel` and one
  FFT convolution of length 2·Nt per radius (and segment), read at the lags:
  about 0.3 s per radius for a 10-year hourly coupled run, so the app stayed
  at the default 50 radii, which put the maps and the boundary reading 0.02 to
  0.06 K too high (radial-lookup measurement of 2026-11-14).  The time part of
  every term is linear and does not depend on r, so the table is now the same
  finite sum in another order:
  - `step_kernel.py`: `step_kernel_weights(nodes, weights, n_fine, t_lo)`,
    `step_kernel` transposed: `(tau, omega)` with
    `step_kernel(g, nodes) @ weights == g(tau) @ omega` for every g (the
    trapezoid, cumulative-sum and difference weights of Eq. 26 on the
    quadrature grid, `tau` its positive nodes).  `step_kernel` is unchanged.
  - Coupled models: `soil_map_axial._lag_load_weights` gives the weight of
    each step K[n] in the convolution with q' read at the lag t* - t_m (the
    former `np.interp`, clamped at both ends); with Omega =
    `step_kernel_weights(time, those weights)` the increments and the
    segments' depth factors are contracted first,
    zeta[l] = sum_s Z_s(z, tau_l) sum_m Omega[l, m] dq[m, s] (per borehole in
    variant 2D), and the table for all radii is
    -(L·Nb) · (pref R(r_i, tau_l) D(tau_l)) @ zeta.  With one profile for all
    boreholes the increments dq are contracted into the load weights before
    the transpose (`_lag_load_weights(q, nodes, lags, dq)`: N x n_seg columns
    instead of N x M, `step_kernel_weights` being linear), so the time
    weights take a few MB; variant 2D keeps Omega (F x M, 44 MB at 10 years
    hourly, about 90 MB while it is built) and adds zeta (F x Nb) in place.
    Uniform model: one read-out step j* (`t_eval_idx`), Omega =
    `step_kernel_weights(time, -q'[j* - n])`, zeta = Z(L/2, tau) · Omega.
  - `src/FLS_classes.py`: `BHEFieldSolver._radial_soil_response` evaluates
    pref·R·D on the quadrature nodes in blocks of radii of at most
    `MAP_BLOCK_BYTES` (32 MB) and multiplies by zeta; `map_radii` and
    `MAP_R_MIN` (0.05 m, the table's former first radius).
  - New argument `radii=None` of both routines: None as before (`n_rad_bins`
    radii log-spaced from 0.05 m to 2·max|point| + max|borehole|, linear
    interpolation in r); `"exact"` evaluates every distinct point–borehole
    distance (rounded to 1e-9 m; below 0.05 m the value at 0.05 m, as the
    table reads it) and reads it without interpolation; with more than
    `FLS_classes.EXACT_MAX_RADII` = 4 000 distinct distances (many sensors x
    many boreholes) it tabulates 4 000 radii log-spaced over the points' own
    distances and interpolates linearly instead, within about 1e-5 K of exact
    (a bounded cost of about 10 s at 10 years hourly).  The defaults
    (`n_rad_bins=50`, `radii=None`) and the outputs, the advection factor and
    `z_eval` are unchanged, so the core's own callers (`report.py`,
    `src/MFLS_visualize.py`) get the same numbers to round-off.
  - Checked by `test/checks/soil_lookup_check.py`, which reproduces the
    former FFT routines (`S1_simulation`, 25 boreholes, 10 years hourly):
    the same radii give the same map to 2.1e-14 of the largest |ΔT| for
    coupled 1D, coupled 2D (a profile per borehole) and the uniform model, at
    the last step and at a step in the middle of the run.  The exact reading
    at the 56 boundary sensors (1 400 distances) is 0.7852085262 K (coupled
    1D) and 0.8145016063 K (uniform), 2e-11 K from the FFT routine at the
    same distances.  The `S2_length` optimized layout, simulated with its area
    as the boundary: 1.40098 K (the FFT routine at the exact distances: the
    same to 5e-11 K).
  - Cost (development laptop, other load on it): a fixed part of 0.1 s
    (uniform) to 0.6–1.8 s (coupled 1D / 2D) per call, then about 2.5 ms per
    radius at Nt = 87 600.  `S1_simulation` coupled 1D: map at 400 radii
    1.7 s (FFT form: about 2.5 min; at 50 radii it took 15–38 s), the 56
    sensors at their exact distances 3.9 s (FFT form: 7.7 min).
  - The app (`backend/services/simulation_service.py`) passes
    `n_rad_bins=MAP_RADIAL_BINS` = 400 to every single-plant map (the
    paper's value, `MAP_RADIAL_BINS` of its `report.py`) and reads the property-boundary sensors in a call of
    their own with `radii="exact"`.  Joint runs and the optimizers' soil
    constraints never used this table and are unchanged.
- **One pint registry per thread** (`src/helpers.py`, `unit_registry`,
  2026-11-14, speed-up B of batch 6).  `load_parameters`, `to_celsius` and
  `load_ground_loads` built a new `UnitRegistry` on every call, and pint reads
  its definition file at a registry's first conversion: 0.2–0.45 s per call,
  and the app flattens a run's parameters 2–6 times
  (`params_builder.flatten_parameters`).  They now share one registry per
  thread (`threading.local`): a registry caches parsed units and is not
  thread-safe, and the final simulation of an optimization runs in a
  background thread.
  - Bit-identical: the 33 parameter sets of the stage-check projects and the
    example project, flattened in two orders and again in a second thread,
    equal the results of a registry per call exactly, and so do the joint
    configurations built from them.
  - Cost: the first call of a thread as before (about 0.3 s), every further
    call 10–25 ms instead of 0.2–0.35 s (107 calls: 26.3 s -> 2.2 s; a joint
    run's 6 calls 1.9–2.0 s -> 0.3–0.4 s).
  - The source still builds a registry per call.  `FLS_classes.py` keeps its
    own in `BHEFieldSolver.to_celsius` (not used by the app).
- **Quadrature grids of `step_kernel` kept** (`step_kernel.py`,
  `_cached_fine_grid`, 2026-11-14, speed-up B of batch 6).  `step_kernel`
  built its grid (`fine_grid`: a log grid, a sort of `len(nodes) + n_fine`
  times and a search) on every call, although a run integrates its kernels on
  two or three node grids (the hourly axis, the monthly blocks).  It now keeps
  the grids of the 8 most recently used node grids (under a lock; a hit needs
  the same nodes bit for bit and the same `n_fine` and `t_lo`; the kept
  arrays are read-only, `step_kernel` only reads them).  `fine_grid` itself is
  unchanged and not cached.
  - Bit-identical: `fine_grid` and `step_kernel` on monthly, daily and 10- and
    25-year hourly grids (`n_fine` 220 and 4000) hash the same before and
    after; `S1_simulation` (with its soil map), `S4_sim2` and one evaluation of
    `S3_multi_systemdesign` give the same arrays.
  - Gain per kernel: 0.1–0.4 ms on a monthly grid, about 7 ms on a 10-year and
    20–27 ms on a 25-year hourly grid.  In the profiles of 2026-11-11 the
    rebuilt grids took 21 s of the `S3_multi_systemdesign` run with the
    worst-depth search ("argmax", max. 1 iteration, 88 992 kernels) and 5.8 s
    of the example project's run with max. 2 iterations (1104 kernels, most
    of them hourly).  Measured without the separable soil evaluations of
    the same batch: `S1_simulation`, `S3_multi_systemdesign` and `S4_sim2`
    built 2 grids each (for 52, 312 and 32 kernels).  With them the
    single-plant maps and boundary readings (`step_kernel_weights`) and the
    joint soil of the fixed and moving depth (`MultiPopSoilConstraint._time_weights`)
    build their grid with `fine_grid` directly, once per call; the cache
    serves the fluid kernels and the dense references (since 2026-11-15 also
    of the per-sensor depth modes "argmax" and "grid", `_C_persensor` and
    `_C_tensor_persensor`).
  - Memory: at most 8 grids, about 5 MB each for a 25-year hourly axis
    (0.6 MB for 3 years).
- **The quadrature grid ends at the last node** (`step_kernel.py`,
  `fine_grid`, 2026-11-14, batch 6).  The last point of its log grid,
  `10**log10(t_max)`, can round a few ulp above `t_max = nodes[-1]` (on this
  machine for 75 of the 150 run lengths of 1–50 years at the 1-, 24- and 730-h
  step, 6 and 9 years among them; not for the 3, 5 and 10 years of the stage
  checks), which left one interval after the last node.
  `step_kernel` never read it (its cumulative sum is read at the nodes), but
  the transposed forms of batch 6 (`step_kernel_weights`,
  `MultiPopSoilConstraint._time_weights`) give every interval a step and
  failed there with an IndexError: every single-plant map and boundary
  reading and every joint soil evaluation of such a run length.  `fine_grid`
  now drops the points above `t_max`; `step_kernel` is unchanged bit for bit
  (the dropped point lay after the last one it reads).  Checked by
  `test/checks/soil_lookup_check.py` (1–50 years at 1, 24 and 730 h, and
  `step_kernel_weights` against `step_kernel` on a run length that
  overshoots) and `test/checks/soil_separable_check.py` (the block ends of
  joint runs, 1–50 years at 1 and 24 h).
- **CVT started from given points** (`src/voronoi_creator.py`,
  `weighted_lloyd_algorithm(..., start_points=None)`; `src/geometry_manager.py`,
  `GeometryManager.initialize_layout(..., start_points=None)`, passed on; 2026-11-15,
  batch 7).  The planning tool computes the start layout of a system design before
  the run, in the plant configuration (`backend/layout/start_layout.py`), and one of
  its modes starts the flow-biased CVT from the BHE table instead of random points:
  `start_points` are the `n_points - k` free generators (after the k fixed points);
  `seed` is then not used, the uniform pass, Algorithm 1 and the beta bisection are
  unchanged.  A wrong count raises a ValueError.  With the default (`None`) the
  points are drawn as before: `weighted_lloyd_algorithm` of bc104d5 and the changed
  one give the same points, cells and beta bit for bit on the start layouts of
  `S2_systemdesign_pilots` (16 BHEs, 2 pilots) and `S3_multi_systemdesign` (9 BHEs),
  and so does the backend's `PartitionedGeometryManager.initialize_layout` (not
  vendored; it gets the same parameter, each start point in the convex part that
  covers it) on an L-shaped area with and without a pilot (checked once against the
  files of bc104d5, 2026-11-15).  `test/checks/start_layout_check.py` checks the
  start layout of the plant configuration against the run's own of batch 6.
- **The optimizers read their fluid rows through adjoint bases** (speed-up D,
  2026-11-15, batch 7: `step_kernel.py`, `multipop/multipop_kernel.py`,
  `multipop/multipop_optimization.py`, `gradients/coupled_gradient.py`,
  `gradients/coupled_optimization_manager.py`).  An optimizer bounds the outlet
  at 2–4 critical hours, but every evaluation built the whole hourly series:
  - joint runs and the coupled-2D single plant (`MultiPopEvaluator._ensure`):
    `outlet_and_jacobian` / `_outlet_core`, per plant pair and design component
    an hourly step kernel (`_eval_lag_sum` on about Nt + 4000 lags) and an FFT
    over the axis, of which 2–4 rows were read;
  - the single-plant coupled-1D system design (`CoupledDesignEvaluator._ensure`):
    the full value series and, per critical hour, `CoupledJacobian.gradient_adjoint`
    (an hourly step kernel of M x n = 320 columns over th[:i+1] for rho, 0.12 GB
    per array at 5 years; the explicit L part with whole-axis kernels and FFTs;
    per position column a monthly kernel, an FFT and an interpolation over the
    axis).
  - The row (load * step_kernel(g_W, nodes))[i] is linear in the lag table W and
    does not depend on the design, so its transpose, a basis Psi_i of the shape
    of W (M x K-1), is built once per hour and run, and every value and Jacobian
    column at hour i is a dot product with it (methods note, 4.6).
    `step_kernel.py`: `lag_sum_adjoint` (the transposed lagged log
    interpolation, `np.interp`'s clamping included), `step_bases` (bases from the
    step weights of rows through `step_kernel_weights`, i.e. on the quadrature
    grid `step_kernel` uses; all rows of a grid in one call, at most 16 columns,
    the zero weights after the last weighted node left out, zero bases for rows
    without load), `interp_pairs`, `block_means`, `bases_signature`.
  - Joint / coupled 2D: `MultiPopCoupledModel.fluid_row_bases(th, keys)`
    ({(Y, i): (Psi_self, Psi_inter)}) and `outlet_and_jacobian_at(th, components,
    rows, bases=)` (rows system by system in `crit_idx` order; sets
    `_last_sens` for the soil; `_d_output_kernels` once per component instead of
    once per plant pair and component, used at once; no rows: (0, ncomp)).
    `outlet_and_jacobian`, `_outlet_core` and `outlet` are unchanged (the
    reference; `outlet` still picks the critical hours and gives the final
    series).  `MultiPopEvaluator(fluid_bases=)`, `solve_multi_systems(fluid_bases=)`:
    a dict owned by the caller (the joint service: one per run, so exchange
    rounds build only their new hours; not on the `ModelBuilder`, whose
    zero-load copies are shallow); it carries a signature (time axis, block
    length, `fine_grid` defaults, `te`, `tau`, every system's load) and is
    cleared when that changes.  `MultiPopEvaluator.T_series` is None (no reader).
  - Coupled 1D: `CoupledJacobian.row_bases(rows, th)` ({i: (Psi_head,
    Psi_full, Psi_inter)}, with the load q_base, so independent of L and the
    positions: the self term on the quadrature grid of th[:i+1], as the rho of
    `gradient_adjoint`, and on the whole axis, as the forward value and the
    explicit L part; the monthly inter term) and `outlet_rows_adjoint(t_idx, th,
    bases=)` (values and adjoint rows; the row-independent L and position
    contractions once for all rows, with `dGA_lag_position`, which the soil
    constraint's sensitivity marches share).  The same quadrature grids as
    before, so the rows equal the old ones to round-off and the iteration paths
    stay.  `CoupledDesignEvaluator(fluid_bases=)`; `CoupledOptimizationManager`
    keeps one dict for all its runs (the ground-load evaluator its own).
    `gradient_adjoint` is unchanged (the reference; the length search
    `LengthOnlyOptimizer.residual_and_derivative` and `gradients/benchmark.py`
    still call it).  `CoupledDesignEvaluator.T_series` is None (no reader).
  - Agreement (`test/checks/fluid_rows_check.py`; Jacobian relative to its
    largest entry): joint against `outlet_and_jacobian`: `S3_multi_systemdesign`
    start design (1 h, 3 years, 20 rows, 19 components) 1.1e-13 K, 5.7e-15; at
    24 h (padded last block) 5.7e-14 K, 3.9e-16; one month 5.7e-14 K, 6.1e-16;
    `S4_opt2` (44 components) 0 K, 4.0e-15; the example project (25 years, rows
    of both plants, among them plant 1 before its start) 3.4e-13 K, 7.5e-15;
    coupled 2D (12 of `S1_simulation`'s boreholes, 36 components) 5.7e-14 K,
    1.6e-14 (all 25 boreholes, 75 components, once: 2.1e-14).  Coupled 1D
    against the full series and `gradient_adjoint` (25 boreholes, the table of
    `S2_systemdesign` at bc104d5; since batch 7 it holds the 16 BHEs of its start
    layout, and the check runs on those; 2 years, 8
    rows): 5.7e-14 K, length column 6.3e-15, position block 6.2e-16; a second
    design 7.2e-15 / 9.2e-16; 24 h 1.8e-15 / 1.0e-15.  One whole evaluation
    before / after the change (fluid_v, fluid_J at the start design of
    `S3_multi_systemdesign` and the example): 5.7e-14 K, 1.2e-15 absolute, the
    soil rows bit for bit.  Stage checks: every number and iteration count of
    `expected.json` (`S2_systemdesign` 20, `S2_systemdesign_pilots` 20,
    `S2_length` 1, `S3_multi_length` 7, `S3_multi_systemdesign` 10,
    `S4_opt1_sim1` 28, `S4_opt2` 25); at full precision `S3_multi_length` is
    bit for bit the reference, `S3_multi_systemdesign` within 1.0e-13 m in the
    length (9.1e-13 m total), `S4_opt2` 4.0e-13 m, `S4_opt1_sim1` 6.3e-11 m in
    the smallest distance and 3.1e-12 K in the soil readings,
    `S2_systemdesign` 2.7e-13 m in the length (4.3e-12 m total) and 1.7e-13 K
    in the outlet, `S2_systemdesign_pilots` 1.3e-13 m (2.1e-12 m total).
  - Time and memory (2026-11-15, the laptop under load from four other
    processes; first / second evaluation, the first builds the bases):
    one joint evaluation (`MultiPopEvaluator._ensure` at the start design)
    `S3_multi_systemdesign` 3.0 / 2.7 s -> 0.75 / 0.66 s (bases 0.09 s), the
    example project 64 / 56 s -> 2.0 / 1.1 s (bases 0.83 s), its peak working
    set 505 -> 330 MB; of the rest most is the forward sensitivities (0.3 s and
    0.5-0.7 s), which the soil shares.  Whole runs: `S3_multi_systemdesign`
    22-26 s (about 40 s before, `test/stage_checks/README.md`), `S4_opt1_sim1`
    28-31 s (3.5-4 min), `S4_opt2` 41-46 s (6-6.5 min), `S3_multi_length`
    10-12 s, the example project with 20 iterations 75 s (about 25 min at the
    speed of 2026-11-14).  Coupled 2D, one plant of 25 boreholes, 10 years, 75
    components, the fluid rows of one evaluation: 45.6 s -> 29.5 s, of which
    `sensitivities` 28 s (unchanged).  Coupled 1D, one `S2_systemdesign`
    evaluation 17.2 / 18.0 s -> 10.1 / 10.3 s (fluid 7.1 / 6.0 s -> 0.71 / 0.47
    s, bases 0.27 s), peak working set 799 -> 431 MB; the soil constraint
    (9-9.5 s) is now most of it; the whole runs `S2_systemdesign` 211 s and
    `S2_systemdesign_pilots` 213 s (about 4-4.5 and 3-5 min before).
- **Layered ground temperature** (the soil and flow batch): the undisturbed
  temperature rises in every layer with q_GEO / lambda of that layer,
  T_g(z) = T0 + g_1 z + sum_k dg_k (z - z_k)_+ (below the table with the deepest
  layer's gradient); before, one gradient q_GEO / lambda of the soil averaged
  down to the length.
  - `ground_profile.py` (new): `parse_profile(rows)` -> (g_1, z_k, dg_k) of the
    flat key `geothermal_profile` (rows `[[bottom_m, q_GEO/lambda_i], ...]`;
    only the steps dg_k != 0; None for no rows or one gradient),
    `ground_temperature(T0, gradient, rows, z)` (T0 + g z without a profile)
    and `ground_moments(T0, parsed, L, M, phi)` -> (U, U', U'') of
    U = int_0^L e^{M (L - z)} T_g(z) dz in closed form (phi1, phi2 of
    `_phi_functions`; U' = T_g(L) + M U, U'' = T_g'(L) + M U').  Psi_ground is
    C^1 in L across a layer bottom.
  - `src/FLS_classes.py`: `BHEFieldSolver.__init__` reads
    `geo_profile = parse_profile(FLS_params.get("geothermal_profile"))`; new
    `ground_temperature(z)` [K]; `_Psi_ground`, `_DPsi_ground` and
    `_DDPsi_ground` use `ground_moments` when `geo_profile` is set, else the
    code of before, unchanged (bit for bit); the map base of
    `calculate_soil_temperature_on_meshgrid` is `ground_temperature(L/2)`.
    Every solver class (uniform, coupled 1D / 2D, axial, `coupled_gradient`,
    multipop populations) inherits it.
  - `soil_map_axial.py`: the map base is `ground_temperature(z)`;
    `report.py` (CLI): the map base at L/2 likewise.
  - Checks (`test/checks/multipop_soil_pairs_check.py`): U against
    `scipy.integrate.quad` 3.4e-16 relative (S3's layers 30 / 70 / 120 m,
    lambda 1.7 / 2.3 / 3.4, q_GEO 0.065); Psi', Psi'' against central
    differences <= 1e-6; continuous at 30 m; one lambda gives the linear code
    bit for bit.  The mean temperature over [0, L] lies +0.078 / +0.111 /
    +0.300 / +0.367 K above the linear profile at 50 / 70 / 100 / 120 m; S3's
    outlets rise by up to 0.36 K, the soil Delta-T readings stay bit for bit.
- **Per-pair soil in the multipop kernel** (the soil and flow batch): each BHE
  system of a joint run keeps its own soil (the layers averaged down to its own
  depth), the pairs of two systems the layers down to the shallower depth.
  - `multipop/multipop_kernel.py`: `ground["alpha"]`, `ground["ks"]` scalars or
    (P, P) population-pair matrices (row = observing, column = source
    population), held as `alpha_pq`, `ks_pq`; `Population(..., params=None)`
    (its solver is `factory(sol, params)`); `soil_of(p)`,
    `alpha_of_boreholes()`; `_R`, `_D`, `_S` take `alpha=None` (None: the
    scalar of before); alpha_pq in `_lambda_tables` (alpha_pp for the self
    term), `_dlambda_dpos`, `_depth_tables` (`wall_kernel`, `output_kernel` and
    their derivatives; V^pp normalised with population p's own solver);
    `model.CD` is (P, P, K), CD[p, q] = D_pq / (4 pi ks_pq) (a read-only
    broadcast for one soil), in `G_tau`, `_output_kernel_tables` (K_self with
    CD[p, p] and R at alpha_pp), `_d_output_kernels` and `_dG_lag`.  The
    operations and their order are those of before, so one soil gives the
    former model bit for bit.
  - `multipop/multipop_setup.py`: `ModelBuilder(..., cross_soil=None)`;
    `sys_defs[X]["soil"]` (lambda, alpha, gradient of system X) goes into the
    system's parameters (`params[X]`: resistances, analytical solution, C_f and
    the population solver); `ground["alpha"|"ks"]` are (P, P) matrices: own
    soil within a system, `cross_soil[(X, Y)]` between two, else the common soil
    of equal own soils or the means of lambda and C = lambda/alpha (scripts with
    flat parameters only).  Side effect (a fix): a system's peak pulse
    (`PulseResponse.of_multipop`, `_g_self`) uses its own borehole radius and
    lambda; before, plant 1's.
  - `multipop/multipop_soil.py`: each SOURCE population's heat with its own soil
    (`soil_of(p)`): `_prep` (S_v with `alpha_of_boreholes()`, `alpha_k` kept),
    `_C`, `_depth_factor`, `_radial`, `_base(r, tau, p)`,
    `_first_lag(tau, r, alpha)`, `_depth_factor_z(kind, L, alpha, tau, z)`,
    `_length_classes` (by (L, alpha): `[(L, alpha, pops)]`),
    `_radial_weights`, `_separable_persensor`, `_zstar_separable` (seg holds
    (d, H, alpha)), `_C_persensor`; the explicit position term of
    `values_and_jacobian` and `_values_and_jacobian_persensor` with borehole
    i's own alpha.  The dense reference gets the same changes.
  - Checks (`test/checks/multipop_soil_pairs_check.py`): equal soils against the
    scalar kernel on `S3_multi_simulation`, `S4_sim2` and one system alone:
    outlets, fluid rows and Jacobians bit for bit, soil values and Jacobians
    (fixed, grid, argmax; separable and dense) 0 K; against the kernel before
    the change (scratch run): every outlet, fluid row, Jacobian and soil value
    of both projects bit for bit.  S3 with own soils (120 / 100 m), cross 100 m
    and the layered ground: outlets 9.569 / 21.155 and 7.792 / 25.383 degC;
    system 2 joint against alone 0.0011 K; with system 1 2 km away 0 K.  The
    analytic Jacobian against central differences (0.01 m; L_1, L_2, x, y):
    fluid 9.4e-7, soil 3.6e-7 (separable and dense); sensors with two soils,
    separable against dense: 7.8e-16 K, Jacobian 1.3e-15.  Time of one build,
    march and Jacobian (S3, 14 components): 0.77 s before, 0.76 s with one soil,
    0.68 s with two soils (medians of five, interleaved).
- **Length-only rows of the coupled-1D length search** (speed-up b, batch T3;
  `gradients/coupled_gradient.py`, `gradients/coupled_soil.py`,
  `gradients/coupled_optimization_manager.py`).  `LengthOnlyOptimizer.residual_and_derivative`
  read dR/dL from `CoupledJacobian.gradient_adjoint(idx)[0]` (an hourly step kernel of
  M x n columns over th[:i+1], whole-axis kernels and FFTs of the explicit L part and the
  whole position block, of which only column 0 was read: 5.0-6.7 s per Tmax step on
  S2_length, 25 BHEs, 10 years hourly) and, for the soil term, from the full
  `values_and_jacobian` (1 + 2 Nb sensitivity marches).
  - `CoupledJacobian.outlet_rows_adjoint(t_idx, time_hourly, hrs_block=730, bases=None,
    length_only=False)`: with `length_only` no position contractions (`dGA_lag_position`,
    `v_pos`, `Q_pos`, `dsc_all`) and no position block; rows (nr, 1).  Column 0 is the
    same code, so it equals the full call's column 0 bit for bit.
  - `CoupledJacobian.march_sensitivity_L()`: the length's sensitivity march alone (M, n),
    cached as `_march_sens_L`; `march_sensitivities` reuses it (the same call, bit for bit).
  - `CoupledSoilConstraint.values_and_jacobian(time_hourly, t_eval_idx=-1,
    length_only=False)`: with `length_only` J (Ne, 1) from `march_sensitivity_L`; separable
    forms directly, `kernel="dense"` slices the full Jacobian (the reference).
  - `LengthOnlyOptimizer`: `_fluid_bases` / `_ground_bases` (adjoint bases per hour, kept for
    the search; their signature clears them when the axis or the load changes); fluid,
    ground and peak-event terms through `outlet_rows_adjoint(..., length_only=True)`, the soil
    term through `values_and_jacobian(..., length_only=True)`.  `gradient_adjoint` stays as
    the reference (`gradients/benchmark.py`, `test/checks/core_grad_check.py`).
  - Numbers (S2_length with L_min = 10 m, so that Newton runs): dR/dL at 27.5 m within
    2.1e-14 relative of `gradient_adjoint` (5.27 s for the reference, 0.02 s for the
    length rows once the build and the bases exist; design: 3.4e-14); the soil dR/dL at
    80 m equal to the full Jacobian's (0 relative); the search takes the same 7 steps to
    39.9042237862527 m (before 39.904223786252494 m, 2.0e-13 m apart), 7.7 s for the whole
    search (9 builds).  Design measurement of the whole optimization: 176 -> 41 s with (a)
    and (c), peak working set 1387 -> 534 MB (b alone).  The stage case S2_length stops at
    L_min (no Newton step): unchanged.

- **Shared-depth soil modes on the separable form** (speed-up c, batch T3;
  `gradients/coupled_soil.py`).  "fraction" (z = z_frac L, the moving depth of the projects
  saved before batch 9 and of S2_*) and "absolute" (fixed z) still evaluated the dense
  `_C_tensor` (per segment a step kernel on all unique radii, an FFT per radius and the lag
  interpolation, three times per Jacobian): 7.8 of 8.3 s per evaluation of S2_systemdesign.
  - New `_separable_shared(P, jac=False)`: the time weights of `_persensor_setup` (the same
    `_C_tensor` time structure), zeta = sum_s eta_s Z_s(z) at the one depth, the base
    C_lam R D on the sorted unique radii in chunks of `_CHUNK_BYTES` from their first lag
    at which R is not zero (a chunk without one ends the loop); T_u, and with `jac` Tp_u
    (1/tau), TdL_u (dZ/dL of the mode: `_DZ_segment_dL` in "fraction",
    `_DZ_segment_dL_fixed_z` in "absolute"), rho_e (S-weighted base, `np.add.at` per chunk)
    and A[e, m, s] = -(L Nb) sum_i rho_e,i Z_s(tau_i) Om[m, i] per sensor chunk.
  - `values` and `values_and_jacobian` use it by default (`_values_and_jacobian_shared`);
    `kernel="dense"` keeps `_C_tensor` (`_values_and_jacobian_dense`, the former body) as the
    reference, to be removed after one stage like the other `kernel="dense"` paths.
  - Numbers (S2_systemdesign start design, 16 BHEs, 56 sensors, 896 unique radii):
    "fraction" values within 8.9e-16 K, Jacobian within 3.2e-15 of its largest entry;
    "absolute" (z = 40 m) 1.3e-15 K / 5.2e-15; `values_and_jacobian` 7.3 s -> 0.7 s,
    `values` 2.4 s -> 0.08 s.  Design measurement of the whole S2_systemdesign run:
    175.2 -> 43.0 s, 20 iterations in both, 71 m in both, raw length 2.9e-13 m and
    positions 6.5e-13 m apart, outlet bit-identical, SciPy's inner counters moved (nfev
    17 -> 18, CG 78 -> 74); expected.json unchanged within its tolerances, integers equal.

- **Worst-depth search widened per sensor** (speed-up d, batch T3; NEW `depth_search.py`,
  `multipop/multipop_soil.py`, `gradients/coupled_soil.py`,
  `multipop/multipop_optimization.py`).  `_resolve_zstar` doubled the scan range for ALL
  sensors as soon as one sensor's discrete maximum lay at the top of the grid, so a
  sensor's z* could depend on the other sensors and `soil_by_time` read all rows at every
  read time in the "argmax" mode.
  - `depth_search.argmax_depths(Ne, z0, scan, dgdz_of, n_grid=25, max_doublings=6,
    what="")` -> `(z_star, branch, level)`: level 0 scans all rows, level k only the rows
    still pending on the range doubled k times; each sensor keeps the first grid on which
    its maximum is interior; the refine (lo / hi / brentq / grid fallback) is the former
    one.  RuntimeError as before (`what` names the constraint and the start range).
  - Both `_resolve_zstar` call it; `_zstar_separable` / `_zstar_dense` return
    `scan(z_grid, rows=None)` (separable: the rows' weights only; dense: all, then the
    rows); new attribute `last_zstar_level` (the doublings per sensor; `restricted`
    clears it).
  - `soil_by_time`: the "argmax" mode is restricted per read time like the others
    (`restricted`).
  - Numbers: S3_multi_systemdesign start design, 134 sensors: with the default range no
    sensor widens and the depths equal the former search bit for bit (as in all 88
    searches / 8757 depths of the research runs); with the start range forced to
    0.3 x max(L) 132 sensors widen once, 2 keep level 0, every compared sensor's |u(z*)| is
    at least the maximum of a 200-depth scan of its range, the top-level depths equal the
    former search's; `soil_by_time` with the systems at a third of the axis and the hull at
    the end reads 56 + 78 rows instead of 2 x 134 and is within 1.2e-27 K / 3.3e-16 of the
    largest Jacobian entry of one evaluation per group on all rows.  Design measurement:
    S3 with the neighbour to year 6 60.0 -> 37.5 s, example project 91.2 -> 79.0 s.  No
    stage project uses "argmax".

- **Peak pulses at the true window times** (batch T3; `peak_pulse.py`).  On an axis finer
  than a month (joint runs, h < 730) the window end was snapped to a node and the pulse
  sums (`_history_chunks`, `_history_lags`) used the snapped end too, so neighbouring
  windows moved apart (S5: January's end-of-month window and February's start window
  touch at 1 February; on 6 h they ended up 6 h apart and February came out 0.17 K too
  warm, on 24 h 0.21 K).
  - `PeakEvents.build`: new int64 arrays `true_end_h` (the window end as entered) and
    `month_start_h`, bool `approximate` (the window begins at its month start and the month
    start or the window end is not a node, h < 730); `t_years = true_end_h / 8760`;
    `end_h` (the read node, unchanged snap rule), `shift_h = true_end_h - end_h`, `_j`,
    `_jm`, `_w`, `_fluid` unchanged; `_history_chunks` / `_history_lags` use `true_end_h`
    (so `_sums`, `correction`, `d_correction` follow); `describe` adds "approximate".
  - Formula (module docstring): T_e = T_run(t^_e) - c sum_{e' in kappa, M_e' < t_e}
    [a_e' (S(t_e - t_e' + d_e') - S(t_e - t_e')) - b_e' (S(t_e - M_e') - S(t_e - M_e' - 730))]
    - R_f (dP_e + f_e), t_e = M_e + p_e the true end, t^_e the read node.
  - Bit for bit on 1-h and 730-h axes (t^_e = t_e): S5_monthly_peaks, all 11 numbers equal
    to expected.json, its 190 events with end_h == true_end_h and none approximate.
    Against the 1-h joint run (peak_run_check.joint_config, B's step sets the common step):
    6 h approximate events 10.9 mK (before 166.8), others 1.06 mK; 24 h 45.1 mK (before
    213.4), others 5.15 mK; 2 h all 0.036 mK; table V1 (start windows of odd duration) on
    2 h: the 8 approximate events 46.1 mK, the others 0.036 mK.  A's minimum with peaks:
    9.3114 -> 9.1555 degC (6 h), 9.3580 -> 9.1000 degC (24 h); 1-h value 9.1446 degC.
  - New `backend/services/peak_notes.py` (Qt-free): `peak_step_info(events)` (None on 1-h
    and monthly axes and when nothing moved and nothing is approximate; else {step_h,
    max_shift_h, count, events [[kind, month], ...]}), `peak_step_note(info)` (the warning or
    the shift note, a UiText; the event list through `ui_join`), `peak_step_warning(result)`
    (from `metadata["peak_step"]`).  The joint service stores the info and the note (backend,
    W2).
  - Check: `test/checks/core_grad_check.py --part peaks`.
- **Multipole resistances: the image-term power series built once** (`src/bhe_resistances.py`,
  `_fluid_temperatures`; planning tool T3, 2026-11-25).  The fixed point of the multipole
  method (Eqs. 36-38, up to 200 iterations) rebuilt, in every iteration, for every pipe
  pair (m, n) and every order j = 1..J, the truncated power series b_{m,n}^j from 1 with j
  pure-Python polynomial products (`_poly_pow_trunc`), although b depends on the geometry
  only.  The series are now built once per pipe pair before the loop, incrementally
  (b^j = b^(j-1) * b with `_poly_mul_trunc`), which is exactly the product sequence
  `_poly_pow_trunc` forms: bit for bit the same resistances.  One 2U solution about 1.5 s
  -> 0.2 s (the two 2U matrices of `S3_multi_systemdesign` 2.99 s -> 0.39 s, equal to the
  former code with `np.array_equal`).  `_poly_pow_trunc` is kept (unused by this path).
  The module still runs as a script (`python bhe_resistances.py`): the cancel import
  falls back to a no-op there.
- **Memo of the BHE solutions** (`multipop/multipop_setup.py`, `make_bhe_solution`,
  `SOLUTION_CACHE_SIZE` = 64, `clear_solution_cache()`; T3).  The joint length correction
  builds a new `ModelBuilder` per tuple of soil depths and a coupled-2D field one
  population per borehole; both recomputed identical 2U solutions.  `make_bhe_solution`
  now keeps a process-wide memo keyed on every input (kind, L_ref, flow per BHE,
  solution flow, `geom_over` and the whole flat `FLS_params`, pickled; arrays with dtype
  and shape); an equal call returns the same `(BHEAnalyticalSolution, RD1)` objects
  (`BHEAnalyticalSolution` is assigned only in its `__init__`, so sharing is safe).
  Least recently used dropped above 64 entries; thread-safe (lock around the dict, the
  computation outside it); an unpicklable input computes without the memo.  Bit for bit:
  the five new states of `S3_multi_systemdesign`'s length correction computed again with
  the memo, the set-ups and the builders cleared give the same outlets, inlets, boundary
  readings and margins.  With the series above: the S3 correction about 20-25 s -> 2.2 s
  (5 new states), the whole S3 joint run 8 s; the design measured the example project's
  correction 31.9 s -> 6.7 s.
- **Coupled 2D with many boreholes** (`multipop/multipop_kernel.py`; T3).  One population
  per borehole (P = N_b) made the P*P population pairs dominate:
  - `_depth_tables`: each distinct block -- key (alpha_pq, L_q, L_p and the A/M values
    of population p) -- is computed once and copied to the equal pairs (the V parts from
    raw copies, since the diagonal is normalised in place); bit for bit the former tables
    (12 BHEs: 2.46 s -> 0.06 s; 25 BHEs: build 13 s -> 1.6 s).
  - `_dlambda_rowcol(tau)` -> (row, col), each (Nb, P, 2, K): d Lambda^{pq}/d p_i is
    non-zero only in the row and the column of pop(i); the loops and additions are those
    of `_dlambda_dpos` in the same order, so every entry is bit-equal (12 BHEs 5.8 MB ->
    1.0 MB; 25 BHEs about 55 MB -> 4 MB).  `_dLam_rowcol` replaces `_dLam_pos` (which no
    longer exists); `_dLam_dense(i, c)` gives the former `_dLam_pos[:, :, i, c, :]` bit for
    bit (`_d_output_kernels` stays dense); `_pop_index()`, `_ensure_dlam_rowcol()`.
  - `_dG_blocks(comp)` -> (j, Grow, Gcol): the two non-zero blocks of dG (bit-equal to
    `_dG_lag`'s blocks); `_lag_levels()`.
  - `sensitivities(components)`: the dG terms against the forward dq from the two blocks,
    all lags at once and summed per level (`np.add.reduceat`), then ONE march for all
    components (history, level and M contractions over the component axis, `lu_solve`
    with a matrix right-hand side).  Same return; round-off: 12 BHEs (36 components) dq
    within 7.4e-19 of 2.1e-6, pi 8.7e-19 of 6.1e-4, `outlet_and_jacobian_at` 6.0e-16 of
    the largest entry; the S3 joint evaluator's fluid J within 3.4e-21 of 0.22, soil J
    6.9e-18 of 0.17.  Times: 12 BHEs 2.28 s -> 0.33 s; 25 BHEs (75 components) set-up
    42 s -> 0.4 s (memo + series), build 13 s -> 1.6 s, sensitivities 32 s -> 2.0 s, the
    former +245 MB sensitivity peak gone.  The design measured the joint runs: S3 same 10
    iterations, positions within 3e-13 m; S4_opt2 same 25 iterations, positions within
    4.1e-12 m, lengths 72 / 51 m equal, run 38 s -> 14 s.
  - Kept as references (core_speed_check.py uses them): `_sensitivities_reference`
    (the former per-component march), `_dlambda_dpos`, `_dG_lag` (its position path now
    reads `_dLam_dense`).
- **Ground temperature maps in chunks of points** (`src/FLS_classes.py`,
  `soil_map_axial.py`; T3).  Both `calculate_DeltaT_soil_temperature_on_meshgrid` (uniform
  model and the axial/coupled mixin) formed every point x borehole array at once (about
  50-60 B per pair).  New in `FLS_classes`: `MAP_PAIR_BYTES` = 8 MB per (points,
  boreholes) array, `map_point_chunks(n_points, n_boreholes)`,
  `map_radii_chunked(mesh_xy, pos, n_rad_bins, radii, chunks)` -> (r, exact) (radii
  "exact": the distinct rounded distances gathered with `np.union1d`, or min/max once
  more than `EXACT_MAX_RADII` are seen; a distance's index is
  `np.searchsorted(exact, np.round(d, 9))`, `np.unique`'s inverse) and
  `map_field(mesh_xy, pos, v, alpha, chunks, read)` (differences, distances, advection
  factor and the reading per chunk).  `map_radii` is unchanged (other callers).
  `soil_map_axial._segment_kernels` stacks the segment kernels (one cancel point each).
  Bit for bit: `S1_simulation` coupled 1D, coupled 2D and uniform, exact readings of 100
  points (inverse path) and 161 points (4 023 distances: the log grid) and a 3 000-point
  map with 400 radii, at 7 and 3 points per chunk, equal one chunk and a copy of the
  former routines (9 cases); 200 000 points x 25 BHEs (400 radii): peak 238 -> 103 MB,
  2.6 s both; 20 000 points exact: 115 -> 103 MB (8.3 -> 10.3 s: two distance passes and
  noise).  The rest of the peak is the time weights, which do not depend on the points.
- **Speed-up F: the centroids of a Lloyd pass at once** (`src/voronoi_creator.py`,
  `compute_exp_centroids(polys, k)`, `_lloyd_pass`; T3).  The same per-edge terms of
  Lemma 1 (exp shifted by each polygon's own max k.P, Taylor series below |df| = 1e-3)
  for the edges of all cells in one go, summed per polygon with `np.bincount`; k = 0 the
  geometric centroids (`shapely.centroid`), |k| diam < 1e-4 `_centroid_first_order`;
  cells with holes work (the per-cell function fails on rings of different lengths).
  No warm start.  400 CVT cells of `S2_systemdesign`'s area: k = 0 and |k| = 1e-8 equal
  the per-cell function, beta = 0.25 within 2.1e-14 m (161 -> 4 ms); a cell with a hole
  within 1.8e-15 m of the closed form.  `compute_start_layout_for_config` of
  `S2_systemdesign` (random, seed 42): within 0 m of the stored layout, the same beta
  0.2541942303741023, 7.7 s with the configuration (21-26 s before); the design measured
  the example project 31 s -> 13 s, layouts within 1.3e-10 m.  `compute_exp_centroid`
  is unchanged and still used by Algorithm 1 (`compute_maximal_beta_global`, brentq per
  cell).  `start_layout_check.py` passes.
- **Cancel points** (NEW `cancel.py`; T3).  `Cancelled`, `active()`, `check()`,
  `scope(should_cancel)` (thread-local, nests, restores the previous one also on an
  exception; `scope(None)` is inert).  `check()` is one attribute read outside a scope,
  so the optimizer's own core calls (no scope) are unaffected; the planning tool's
  simulation service and joint simulation run their core calls inside a scope.  One
  `check()` per iteration in: `FLS_classes.BHEFieldSolver._radial_soil_response` (per
  block of radii), `map_radii_chunked` / `map_field` (per chunk of points),
  `soil_map_axial._lag_load_weights` (per lag), `_segment_kernels` (per segment) and
  the per-borehole zeta loop (per segment), `axial_kernel.AxialFieldKernel.step_response`
  (per level) / `impulse_response` (per increment), `coupled_kernel.
  CoupledAxialFieldKernel.step_response` (per level), `coupled_kernel_2d.
  CoupledFieldKernel2D._build` (per lag level, per distinct distance, per source
  borehole, per segment), `step_response` (per level), `impulse_response` (per
  increment), `bhe_resistances._fluid_temperatures` (per multipole iteration),
  `multipop_kernel.MultiPopCoupledModel` `_lambda_tables` / `_depth_tables` (per
  population), `build` (per population of the BHE operators, per level of the lag
  table), `march` (per level), `_outlet_core` (per source system).  No numerical
  statement changed: `S1_simulation` (coupled 1D, soil limit on) inside a
  never-cancelling scope gives the outlet, inlet, map grid and boundary_dt
  0.7852085262258524 of a run without one bit for bit (832 checks per run; coupled 2D
  1 141, uniform 96).  A map cancelled at its 70th of 138 checks stops 0.15 s after the
  start of the call; the exact boundary reading at 82 of 162, 0.27 s.  Not interruptible:
  a single numpy/BLAS call between two checks and the first numba compilation.

## Batch P1: overflow-free advection (`optigeos_v2/advection.py`)

Planning tool, batch P1 (partner tests: PE-09, PE-03, V-26, PE-07; unit U1, the
single-plant kernels; U5 extends this section in wave 2).  The moving line source
multiplied separately computed factors D(t) = exp(-|v|^2 t / 4 alpha), 2cosh(v.d / 2 alpha)
(borehole pairs) or exp(v.d / 2 alpha) (sensors) and R(r, t) = exp(-r^2 / 4 alpha t) / t.
The product is bounded, but the direction factor overflows to inf once
|v.d| / 2 alpha > 709.78 (alpha = 9.3e-7 m2/s: v >= 1.3e-5 m/s for a field 100 m long in
the flow direction, lower for clay or larger fields), and inf * 0 gave NaN: the system
design stopped with "AssertionError: re-derived GA table does not match the kernel's"
(PE-09; both tables were entirely NaN), the length search with "the model gives non-finite
T / soil_u" (PE-03: 2 BHEs at 1e-3 m/s), simulations returned NaN (V-26: S1 at 1e-4 m/s).

- **NEW `advection.py`** (numpy only, no backend / GUI import).  Exact identities, one
  exponential each, every exponent <= 0:
  - pair term  D 2cosh(v.d / 2a) R(d, t) = [exp(-|d - v t|^2 / 4at) + exp(-|d + v t|^2 / 4at)] / t:
    `pair_terms(pos, v, alpha, tau, chunk=4096)` (E+, E- per chunk of the i > j pairs in
    `np.tril_indices` order), `decayed_pair_sum` = (1/Nb) sum_{i>j} (E+ + E-) (the
    normalisation of the former `_C_split`);
  - self term  R(r_b, t) D = exp(-(r_b^2 + |v|^2 t^2) / 4at) / t: `decayed_self`;
  - position derivative  D d(S R)/dp_i = -E+ (d - v t)/(2at) - E- (d + v t)/(2at):
    `pair_gradient` (+ for i, - for j; whole rows per block, `np.add.reduceat` and one
    slice per row instead of `np.add.at`, which took 7.8 s instead of 2.6 s for 150 BHEs);
  - sensor / map term  exp(v.d / 2a) R(r, t) D = exp((v.d - |v| r) / 2a) * exp(-(r - |v| t)^2 / 4at) / t:
    `shift_factor(dvec, r, v, alpha)` (<= 1) times `decayed_radial(r, v, alpha, tau)`
    (r and tau broadcast); `scaled_radial(r, v, alpha, tau, w)` = sum_l w_l
    decayed_radial(r, t_l) (chunks of radii); `one_sided(dvec, v, alpha, tau)` =
    exp(-|d - v t|^2 / 4at) / t (source -> receiver, for the joint kernels of U5).
  The signatures are fixed for wave 2 (functions may be added).
- **`axial_imposed/axial_kernel.py`**: NEW `AxialFieldKernel._C_split_decayed(tau)` ->
  (R(r_b) D, D R_nb) from `advection`; `_build` takes scale_self = pref Rs_d and
  scale_inter = pref Rn_d (was pref D Rs, pref D Rn); `_C` returns the decayed total (not
  used by the app).  `_C_split` (and the `pdist` import) removed.
- **`gradients/coupled_gradient.py`, convention change**: `_rebuild_tables` takes
  Rs_k / Rn_k from `_C_split_decayed` (the decayed values) and sets **CD = pref**
  (`np.full(K, pref)`; was pref D): the decay is inside the tables.  `_dRn_table` is
  `advection.pair_gradient`, D times the former 2sinh / 2cosh table.  So every CD * dRn
  (`dGA_lag_position`, the position columns of the forward and adjoint Jacobians,
  `outlet_rows_adjoint`) and every scale is the former value.  The four asserts are
  explicit raises (an assert vanishes under `python -O` and had no message): a non-finite
  GA / gV_self / gV_inter table first raises `FloatingPointError("non-finite field kernel
  (v = ... m/s, alpha = ... m2/s, largest pair distance ... m)")` (NaN != NaN made it look
  like a mismatch), a real mismatch `RuntimeError("internal consistency check failed:
  re-derived GA table does not match the kernel's")` (also "... gV_self table ...",
  "... march residual too large at level p", "... re-derived A4 operator ...").
  `backend/errors.explain` maps them to plain messages.
- **`gradients/coupled_soil.py`** (soil limit): S_ek = `advection.shift_factor` (<= 1,
  method `_shift`) and every radial table is C_lam exp(-(r - |v| tau)^2 / 4 alpha tau) / tau
  (method `_radial`, the decay inside, not applied a second time: `_C_tensor`,
  `_C_tensor_persensor`, `_base`, `_separable_shared`).  The products S T, the explicit
  position derivative S [-(v/2a) T + (d/2a) T'] and rho = sum_k S base are the former
  values term by term; the tables still depend on r only.  `_first_lag`: the cut-off is
  the smaller root of (r - |v| tau)^2 = 4 alpha tau E (E = 746),
  tau_- = 2 r^2 / (2 r |v| + 4 alpha E + sqrt(4 alpha E (4 r |v| + 4 alpha E))), r^2 / 4 alpha E at
  v = 0 (the former cut); tau_- grows with r, so the smallest radius of a chunk still
  gives its first lag and the `break` of `_separable_shared` stays valid.  The shift
  factor's own exponent (|v| r - v.d) / 2 alpha >= 0 is left out (lower bound 0), so only
  terms that are exactly 0.0 are skipped (a cut on r alone would drop non-zero terms at
  v > 0).
- **`src/helpers.py` `load_parameters`** (PE-07): when the velocity is not 0, a direction
  with norm <= 1e-12 or a non-finite component raises `ValueError("groundwater direction
  must be a non-zero vector when the velocity is not zero")` (before: silently the zero
  vector, i.e. no groundwater).  With velocity 0 the vector stays [0, 0] (a non-finite
  direction gave a NaN vector before).
- **Verified** (`test/checks/groundwater_numerics_check.py`, 160 s): against the former
  product form wherever it is finite, within 3.3e-14 (pair aggregate), 5.7e-14 (self
  term), 3.4e-14 (dRn), 2.9e-14 (sensor sum), 1.2e-13 (pointwise) of its largest value
  (2 BHEs, 5 x 5, two fields 150 m apart, the PE-09 parcel; 0 to 1e-2 m/s; 2 directions),
  and finite in all 198 cases where the former form overflows.  S1 fluid series (2 years)
  at 0 / 1e-7 / 1e-6 / 1e-5 m/s within 5.7e-14 K of the former form; at 1e-4 and 1e-3
  finite (NaN before: 11.19-14.79 and 11.22-14.72 degC), the range narrowing toward the
  undisturbed temperature.  Soil limit (S2_systemdesign start design, 56 sensors;
  "fraction" / "argmax" separable, "fraction" dense) within 1.0e-14 K, Jacobian within
  9.8e-14 of its largest entry; at 1e-5 m/s / 30 deg the former form is NaN for 10 of 56
  sensors, the new one finite.  2 BHEs 8 m and 30 m apart at 1e-3 m/s: the length search
  converges (127 m) with and without the soil limit.  PE-09 (52 BHEs, pilot, 1e-4 m/s,
  max |v.d| / 2 alpha = 4173): the first two design evaluations run, GA finite.  Stage
  checks: all 11 pass; largest change against the code before 5.7e-14 K
  (S2_systemdesign, S2_systemdesign_pilots), 6.7e-16 K (S2_length), 0 for the others
  (S1's whole 10-year series: 1.1e-13 K).  `core_grad_check`, `soil_lookup_check`,
  `soil_separable_check`, `stop_threshold_check` pass (S2_length's length search 1.5e-13 m
  from its reference).
- **Not ported (NF-EN-03)**: `gradients/coupled_hessian.py` (not used by the app).
  `_ddR_table` (L128-136) still builds the second position derivatives with 2cosh / 2sinh
  (overflows like the former tables), and `ddGA_lag` / `ddgV_lag_tables` multiply them by
  `cj.CD`, which is pref alone now: its (p_a, p_b) blocks miss D(tau) when v > 0 (exact at
  v = 0; the (L, p_a) blocks use `cj.dRn` and are right).  Port it to the one-exponential
  form with the decay inside (d^2/dp dp of E+ + E-) before it is used again.
- **Wave 2 (U5): the joint, 2-D, reference-solver and map kernels** (PE-02, V-26,
  PL-06c, NF-EN-01).  The same identities; the decay is inside every table, no separate
  exp(v.d / 2 alpha) * R * D product is left in these files:
  - `multipop/multipop_kernel.py` (joint runs; coupled 2-D length classes): `_S` removed.
    NEW `_one_sided(dvec, tau, alpha)` = `advection.one_sided` (exp(<x_k - x_j, v> / 2a) R D
    seen by k from j) and NEW `_self_term(p, tau)` = `advection.decayed_self` (R(r_b,p) D).
    `_lambda_tables`: Lam_self = R(r_b) D, Lam_int = (1/N_p) sum one_sided (one call per
    observing borehole, all its sources at once).  `_dlambda_rowcol` / `_dlambda_dpos`:
    E (v/2a - d/2a tau) with E = one_sided (same loops and additions, so the row / column
    blocks still equal the dense table bit for bit).  **CD[p, q] = 1/(4 pi ks_pq)** (was
    D_pq / (4 pi ks_pq)), so every CD * Lambda, CD * dLambda, G, K_self, K_int and dK is the
    former value; `_output_kernel_tables` and `_d_output_kernels` take R(r_b) D from
    `_self_term`.  A non-finite Lambda or G table raises `FloatingPointError("non-finite
    joint kernel table (v = ... m/s, alpha = ... m2/s, largest pair distance ... m)")` (NEW
    `_nonfinite_text`) before the march, instead of scipy's "array must not contain infs or
    NaNs" in its `lu_factor` (PE-02: S3_multi_length at 3e-5 m/s).  `_R` and `_D` are kept
    (no caller in the tables any more).
  - `multipop/multipop_soil.py` (joint soil limit and joint maps): `_prep`'s Sv =
    `advection.shift_factor` (<= 1, each source borehole's own alpha); NEW
    `_radial_base(r, tau, p)` = C_lam exp(-(r - |v| tau)^2 / 4 alpha_p tau) / tau (the decay
    inside), used by `_C`, `_radial`, `_base` and `_C_persensor`; NEW module function
    `_zero_lag(r, vm, alpha)` (the tau_- cut of `coupled_soil._first_lag`) in `_radial` and
    `_first_lag`; NEW `_speed()`.  Sv T, rho = sum Sv base and the explicit position
    derivative Sv [-(v/2a) T + (d/2a) Tt] (`values`, `values_and_jacobian`,
    `_values_and_jacobian_persensor`, the depth search) are the former products term by
    term.  `_C` / `_radial` read the distance rounded to 1e-12 m, the shift factor the
    exact one: |v| 5e-13 m / 2 alpha relative (2.5e-14 at 1e-7 m/s).
  - `coupled_2d/coupled_kernel_2d.py`: `_pair_geometry`'s S[k, k'] =
    exp((<x_k - x_k', v> - |v| u) / 2 alpha) with u the pair's grouped distance (r_b on the
    diagonal).  Not clipped at 1: |d| - u <= dist_tol, so the exponent is at most
    |v| dist_tol / 2 alpha and S * block is the former S R(u) D exactly.  `_build`: the
    ground blocks integrate pref `decayed_radial(u)` Z (no `_decay_kernel` any more), the
    self output kernel pref `decayed_self`, the neighbour factor
    C_k' = (1/Nb) sum_{k != k'} `one_sided(x_k - x_k')`; a non-finite table raises
    `FloatingPointError("non-finite field kernel ...")` (NEW `_nonfinite_text`).  `_G_at`
    (S * block) is unchanged.
  - `src/FLS_classes.py` (the reference solver `BHEFieldSolver`, the "uniform" model, and
    the map helpers both map routines use): `_R_sum_neighbors` = `advection.decayed_pair_sum`
    (now WITH the decay: `_Psi_inter` and the L kernel of `_DPsi_inter` no longer multiply
    `_decay_kernel`); the position kernel of `_DPsi_inter` = pref `advection.pair_gradient`
    V (was the 2sinh / 2cosh sums times D / Nb; `pdist` / `squareform` are no longer used
    there); `calculate_DeltaT_soil_temperature`: S_matrix = `shift_factor`, the radial
    kernel of g_soil = `decayed_radial` (no `_decay_kernel`), the Jacobian formula
    unchanged (S T and S Tt are the former products term by term);
    `_radial_soil_response` = the scaled radial table (next item); `map_field`'s S =
    `shift_factor(diff, max(dist, MAP_R_MIN), v, alpha)`, the radius the table reads.
    `_g_self` / `_Dg_self_dL` keep R(r_b) * D (they cannot overflow).
  - `soil_map_axial.py`: the lookup is the scaled table of `_radial_soil_response`, read
    through `map_field` (shift factor); comments only.
- **NF-EN-01: the soil maps under flow (numbers change, more accurate).**  The maps
  interpolate a radial table linearly on 400 log radii.  Before, the table was
  T(r) = sum_l pref R(r, t_l) D(t_l) zeta_l and the reading was multiplied by
  exp(v.d / 2 alpha), which amplified the interpolation error of T: on rings at 40 / 70 /
  100 m around S1 8.4e-5 K at 1e-7 m/s, 3.9e-3 K at 1e-6 and 0.57 K at 3e-6 m/s (where the
  exact value is 0.30 K); garbage at 1e-5, NaN beyond.  Now the table is the scaled one,
  T~(r) = exp(|v| r / 2 alpha) T(r) = sum_l pref exp(-(r - |v| t_l)^2 / 4 alpha t_l) / t_l
  zeta_l, which is smooth in r at every v, and the reading is multiplied by the shift
  factor exp((v.d - |v| r) / 2 alpha) <= 1: the same rings are within 5.3e-5 / 1.8e-4 /
  1.9e-4 K of the exact sum (1.8e-4 K at 1e-5, 3.2e-4 K at 3e-5 m/s).  At the exact
  distances (radii="exact": the boundary readings) the value is the former one: the table
  reads the distance rounded to 1e-9 m and the shift factor the exact one, |v| 5e-10 m /
  2 alpha relative (2e-11 at 1e-7 m/s, 2.5e-7 at 1e-3 m/s).  Stage projects (v = 1e-7):
  the 400-radii maps of the single plants change by up to 8.5e-4 K (2.8e-4 of the largest
  |dT|): soil_dT_max of S1_simulation 1.28683 -> 1.28653 K, of S5_monthly_peaks
  1.29925 -> 1.29896 K.  The fluid series, the boundary readings and every number of the
  joint projects change by round-off only (at most 1e-11 relative).
- **Verified (U5)** (`test/checks/groundwater_numerics_check.py`, parts `multi`, `map`,
  `fls` added; all parts 256 s):
  - joint runs: S3_multi_simulation at 6e-6 m/s equals the values before U5 within
    1.4e-13 K (outlets, samples, boundary readings) and the former product form put back
    in memory within 5.7e-14 K (whole series); S3_multi_length at 3e-5 m/s (PE-02) runs
    and converges (plant 1 50 m, every series and reading finite), where the former
    tables are not finite;
  - maps: S1 rings as above (NF-EN-01); a simulation with the map and the boundary reading
    at 3e-5 m/s runs (2354 finite map points);
  - reference solver at 1e-7 m/s against the former formula: fluid series 0 (below one
    ulp of 285 K), `_DPsi_inter` 8.6e-16, `calculate_DeltaT_soil_temperature` 1.8e-15 and
    its Jacobian 1.0e-14 of the largest value, exact map readings 1.8e-11; at 3e-5 m/s the
    former soil values are not finite for 29 of 48 points, the new ones are finite;
    coupled 2-D (9 BHEs of S1, 1 year) within 1.1e-13 K of the former form at 1e-7 and
    1e-5 m/s;
  - the final simulation of the 2-BHE length runs at 1e-3 m/s (part `length`) is done,
    with a finite boundary reading.
  Stage checks (all 11 projects, against the same worktree with the five files of before
  U5 loaded in their place): fluid series unchanged (single plants bit for bit, joint
  projects 1.4e-12 K at most); boundary readings 2.1e-11 relative at most; soil_dT_max_K
  S1 1.2868324 -> 1.2865316 K and S5 1.2992470 -> 1.2989590 K (NF-EN-01, 2.3e-4
  relative); expected.json unchanged (tolerance 0.05 K).
- **Check references (U17).**  Two checks that compare with the maps of before were
  moved to NF-EN-01: `test/checks/soil_lookup_check.py` builds its FFT reference maps
  like the core (the lookup scaled by exp(|v| r / 2 alpha), the reading times
  `advection.shift_factor`; `MAP400_REF` 1.28653 K, 1.28683 K before NF-EN-01), and
  `test/checks/core_grad_check.py` part peaks compares S5_monthly_peaks' soil_dT_max_K on
  its own (within 5e-4 K of expected.json or 1.2989590327562315 K), the other numbers
  bit for bit as before.  `test/stage_checks/expected.json` is unchanged.

## Batch P1: where the fluid limits apply (`fluid_shift`, OW-01)

Planning tool, batch P1 (owner item OW-01, partner request V-03; unit U6).  T_min / T_max
can now be checked at the BHE outlet (heat pump inlet, the default and the behaviour of
before), at the BHE inlet (heat pump outlet) or at the mean of the two.  The core keeps
its outlet rows: the inlet and the mean differ from the outlet by a shift that does not
depend on the design, s = w q / (m c_p) (w = 1 inlet, 1/2 mean; q the ground load, m the
mass flow of the whole field; with a variable flow the flow of each hour, on pump-on
steps only).  So the checked temperature is T - s and a limit on it is a bound on the
outlet row, T_min + s[idx] <= T[idx] <= T_max + s[idx]; the Jacobians are unchanged.  The
backend builds s (`backend/models/fluid_reference.py`, `shift_series`; equal to
`flow_control.inlet_of` bit for bit) and passes it as `fluid_shift`.

- **`gradients/coupled_optimization_manager.py`** (coupled 1D):
  - NEW helpers `_shift_array`, `_shifted`, `_shifted_bounds`;
  - `CoupledOptimizationManager(..., fluid_shift=None)`: `_find_peak_index(..., shift=None)`
    takes argmin / argmax of T - s (E-space with peaks: the nodes, then one value per
    event, w load_w / (m c_p));
  - the fluid `NonlinearConstraint` gets array bounds T_min + s[primary] / T_max +
    s[primary] (primary and extra rows); `res.fluid_lb` / `res.fluid_ub` keep the bounds
    used;
  - the ground-load rows (`ground_factory`, not used by the app) are not shifted;
    `CoupledDesignEvaluator` is unchanged;
  - `LengthOnlyOptimizer(..., fluid_shift=None)`: `_residual_terms` reads the T_max /
    T_min terms on `rec["E"|"T"] - s` (the same indices and derivative path).
- **`src/optimization_manager.py`** (uniform model): `_shifted`;
  `OptimizationManager(..., fluid_shift=None)`: the critical indices on T - s (also in
  E-space), array bounds on the two fluid rows; the SLSQP printout shows the checked
  value; `FluidConstraintWrapper` is unchanged.
- **`src/helpers.py`**: `find_critical_temperature_indices(f, top_k, *args, shift=None)`
  (keyword only).
- **`multipop/multipop_optimization.py`** (joint runs, coupled 2-D):
  `critical_indices(..., shift=None)` with `{X: (nt + K_X,)}` (the length is checked, a
  ValueError otherwise); NEW `_fluid_row_bounds`; `solve_per_bhe_lengths(...,
  fluid_shift=None)` (no peaks there: E-space = the steps only, as before);
  `solve_multi_systems(..., fluid_shift=None)`: per-row bounds T_min^X + s_X[idx];
  `res.fluid_lb` / `res.fluid_ub`.  A system that is not in the dict is computed as
  before.
- **With `fluid_shift=None` every path is the code of before, bit for bit.**  Verified:
  the 11 stage checks (177 of 177 numbers; every stage project uses the outlet) and
  `test/checks/fluid_reference_check.py` part core (S2_length's length search with no
  argument, None and a zero shift identical; `shift=None` equals no argument in every
  index function; 81 checks of the whole file pass).  The same T_min / T_max give longer
  boreholes at the inlet: S2_length 50 m (outlet), 51 m (mean), 55 m (inlet);
  S3_multi_length system 1 at the inlet 53 m (50 m at the outlet).
- **Left as before:** the simulation note "Outlet temperature with peak loads: ..."
  (`backend/services/simulation_service.py`, `peak_note`) and the passive pre-check note do
  not name the point; the outlet's violation and exchange texts still say "Outlet
  temperature ..." (owner question, decision 1).
