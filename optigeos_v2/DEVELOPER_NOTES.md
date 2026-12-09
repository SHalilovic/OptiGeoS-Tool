# optigeos_v2: developer notes

The notes of the research code OptiGeoS v2 (the computation core).

optigeos sizes and lays out borehole heat exchanger (BHE) fields. It computes fluid
and soil temperatures from an analytical finite-line-source model with a TRCM
borehole, and optimises borehole length and positions against temperature
constraints. `v2/` is the active development tree.

## Commands

Install (from `optigeos/v2/`), which now yields a real importable package:

```bash
python -m venv optigeos_env && source optigeos_env/bin/activate
pip install -e .
```

Everything is a hard dependency — `pygfunction`, `GHEtool`, `tabulate`, `openpyxl`
and `pytest` included — so every script and every comparison runs off one install.

The **one** optional extra is the Ipopt backend for the joint optimisation:

```bash
pip install -e ".[ipopt]"                  # needs an Ipopt pkg-config can find
conda install -c conda-forge cyipopt       # or take the prebuilt Ipopt + MUMPS
```

cyipopt ships no wheels, so the `pip` route compiles against a local COIN-OR Ipopt.
If there is none, build one (`ThirdParty-Mumps`, then Ipopt `--with-mumps`) or use
conda. Without cyipopt the default `--solver scipy` is unaffected and everything else
runs; selecting `ipopt` then raises with those instructions.

**A run is one YAML config plus optional overrides.** No constant is edited in
source to change a run.

```bash
python run_simulate.py configs/uniform.yaml       # uniform flux, multipole resistances
python run_simulate.py configs/coupled1d.yaml     # flux free in depth
python run_simulate.py configs/coupled2d.yaml     # flux free in depth AND borehole
python run_optimize.py configs/length_opt.yaml    # CASE 1: L only
python run_optimize.py configs/joint_opt.yaml     # CASE 2: L + positions

# any knob can be overridden without touching the file
python run_simulate.py configs/coupled2d.yaml --years 2 --n-seg 4 --suffix _probe
python run_optimize.py configs/joint_opt.yaml --maxiter 10 --no-plots
python run_optimize.py configs/length_opt.yaml --soil-constraint off
python run_optimize.py configs/joint_opt.yaml --cvt-beta 0.05   # or --cvt-beta auto
python run_optimize.py configs/joint_opt.yaml --solver ipopt    # or --solver scipy

python -m optigeos_v2.src.bhe_resistances          # the multipole self-test
```

`configs/comparison_6m.yaml` is the 6 m benchmark case — see below.

`configs/*.yaml` carry `paths:`, `bhe:`, `run:`, `plot:`, `resolution:` and `opt:`
blocks. Relative paths resolve against **the config file's own folder** (`root: ..`
points them at the v2 tree), so the working directory never matters. Unknown keys and
bad enum values raise at load rather than silently defaulting. `resolution:` is a
named preset — `optimisation` = `(40, 600)`, `simulation` = `(60, 2000)`, i.e.
`(n_times, n_fine)` — and only affects the optimisation path, which rebuilds the kernel
per design point.

Sample inputs live in `Daten/TEST_Simulation`, `Daten/TEST_Length_Optimization` and
`Daten/TEST_Coupled_optimization`.

### Cost

A run is 20 years x 8760 hourly steps over 25 boreholes. The coupled solver is
rebuilt at every optimiser design point (the depth profile depends on `L` and the
positions), so each `trust-constr` iteration costs a fraction of a second — a coupled-2D
build is ~0.34 s and its march ~0.5 s on the 6 m case, against ~35 s before the depth
integrals went closed form. `resolution: optimisation` (`40, 600`) is the default for
the optimisation configs; switch to `resolution: simulation` (`60, 2000`), or pass
`--resolution simulation`, for a final polish run started from the coarse optimum.

**There is no depth-quadrature knob any more, anywhere.** All four kernels take their
depth integrals from the closed forms in `optigeos_v2/depth_integrals.py`, so `n_quad`
is gone from the presets, from `RunConfig`, from the axial/coupled kernels **and** from
`multipop` and the case-study `KNOBS`. `n_fine`, the tau grid, is the accuracy knob that
still bites; `n_quad_f` survives, but that is the `f4`/`f5` integral of Diersch
Eq. (107), a different quadrature this work did not touch.

`step_kernel.DEFAULT_N_FINE` (4000) is a **separate** grid, for the time integral of
Eq. (26) — see below. It is not `RunConfig.n_fine`, which sizes the kernels' own tau
grid, and it is not exposed as a run knob because it costs nothing at any useful value.

`multipop` was the last holdout and the hardest, because its blocks couple an observing
borehole of length `L_obs` to a source of length `L_src`. The *values* needed nothing new
— Propositions 1 and 3 never required the observation and source edges to share an `L` —
but the derivative had to split into `d/dL_obs` and `d/dL_src` (`wall_kernel_dL_obs` /
`_src`, `output_kernel_dL_obs` / `_src`), since the two populations are independent
design variables. The single-length `wall_kernel_dL` / `output_kernel_dL` are now
*defined* as the sum of the two halves, so the split cannot drift away from the forms
the coupled-1D Jacobian was verified against. Section 7 of the `.tex` has the derivation.

`multipop` ran at `n_quad = 28` against the coupled kernels' 160, so it moved much
further: **+16 mK** on the case-study outlet temperature (against <= 1.5 mK for the
coupled kernels) and ~3 % on the depth tables themselves. At short lag its trapezoid was
not merely inaccurate but **divergent** — `dZ/dL` is bounded at 0.52 on the case-study
geometry and the 28-point rule returned 16.8 at `tau = 0.1 s`, where `sigma ~ 6e-4 m` and
no node lands inside the step. Build cost fell 2.38 s -> 0.18 s.

### Tests

`pytest`, 134 tests, ~3.5 minutes. Baselines are captured at `years: 2` so the suite
stays runnable; they live in `tests/baselines/*.npz` (~1 MB total) and are committed.

```bash
pytest tests/ -q
pytest tests/ -q -k uniform_reduction      # the kernel invariant
pytest tests/ --regen                      # re-bless baselines after a DELIBERATE change
```

| file | what it pins |
|---|---|
| `test_regression.py` | the five routines' output arrays against `tests/baselines/`, `rtol=atol=1e-9` |
| `test_uniform_reduction.py` | a uniform profile through the coupled machinery reproduces `BHEFieldSolver` |
| `test_resistances.py` | the multipole self-test, plus `Rb`/`Ra` for the shipped parameter files |
| `test_fixed_layout_guard.py` | the coupled solvers still refuse a changed `L`/positions |
| `test_config.py` | every shipped config loads; bad values raise |
| `test_units.py` | temperatures reach plots and CSVs in degC, never Kelvin |
| `test_comparison_6m.py` | the 6 m case, its validity guards, and the model ordering |
| `test_soil_constraint.py` | the optional boundary constraint in all three modes, and that it tracks the plotted map |
| `test_cvt_centroid.py` | the closed-form CVT centroids (Lemma 1) and the auto-`beta` layout |
| `test_depth_integrals.py` | the closed-form depth integrals against optigeos' own `_V_kernel`/`_DV_kernel`, and the O(h^2) convergence of the quadrature they replaced |
| `test_nlp_solver.py` | the two NLP backends agree on one problem, and each reads only its own options |
| `test_optimisation_plot.py` | the optimisation figure draws the same plume `plot_soil_map` does, every isotherm labelled |
| `test_step_kernel.py` | the exact step convolution against the closed form `E1(a/t)`, its `O(h^2)` convergence |
| `test_coupled_jacobian.py` | the fluid Jacobian's ADJOINT mode against its forward mode and against central differences — the guard that was missing when the adjoint drifted 3 % |
| `test_coupled_hessian.py` | the second-order march against central differences of the first-order one (`h^2`), its exact symmetry, and the graph-Laplacian structure of `d2R/dp dp` |
| `test_phi_functions.py` | `_phi_functions` (phi_1, phi_2 of `Psi_ground`) against a 120-digit reference to ~2 eps for 1e-20 <= abs(z) <= 32, finite at z = 0 (was NaN); and `_Psi_ground` / `_DPsi_ground` against quadrature of Eq. (19) / central differences with a FORCED `geo_gradient` (the shipped 0 multiplies phi_2 by zero, so the baselines cannot see it) |

The regression baselines were originally captured from the pre-refactor scripts, which
the refactored pipeline reproduced **bit-for-bit** (max |diff| = 0 on all five routines),
verifying the restructuring as non-behavioural. They have since been re-blessed **three times**,
each time for one deliberate move:

1. the closed-form depth integrals — outlet fluid temperature by <= 1.5 mK and `L*` by
   0.23 mm, i.e. removing the old 160-point depth quadrature's ~1e-3 relative error;
2. the exact hourly convolution, Eq. (26) — see below. Outlet fluid temperature by
   **+0.61 K** at the peak and `L*` by **+2.62 m**;
3. the adjoint Jacobian fix — **`length_opt` and `joint_opt` only**, since only they
   run an optimiser. Not a physics move: the model is untouched and the resistances
   are bit-identical. See **The adjoint Jacobian was differentiating the wrong
   discretisation**.

`--regen` is the only way a baseline moves, which makes a physics change a reviewable
diff.

**On the uniform-reduction tolerance.** The `~1e-14` quoted below is the *algebraic*
identity `V(L,t) = sum_s V_s(L,t)`. End to end, the fluid temperature also passes
through the axial kernel's interpolated time quadrature, so the reduction lands at
`5.7e-5 K` (1U) / `2.4e-5 K` (2U) on a ~30 K signal — about 1e-6 relative. Measured to
be independent of `n_seg`, i.e. it is the time quadrature, not the depth profile. The
test pins those numbers to `rel=1e-3` rather than asserting zero.

That last claim is now **demonstrated, not inferred**: the depth quadrature was removed
outright (closed forms) and these two numbers did not move. What is left is the `n_fine`
tau grid: under Eq. (26) the 1U figure is `5.69e-5` and the 2U one `3.01e-5`, because the
two paths reach the same integral by two quadratures rather than by two samplings.

Legacy harnesses under `optigeos_v2/*/test_*.py` are the older standalone
`PASS`/`FAIL` scripts. **All ten run now**, along with every script in
`comparison_6m/`, since the case data was restored and the dependencies are no longer
optional. 13 PASS / 0 FAIL across the assertion-carrying ones; the analytic Jacobians
vs central differences are a live check again (soil Jacobian max rel diff 2.1e-6).
They are not part of the pytest suite — run them directly.

## Repository layout

| path | role |
|---|---|
| `optigeos/v2/optigeos_v2/` | **the package.** `pip install -e .` puts it on the path; there is no `sys.path` manipulation anywhere in the tree |
| `optigeos_v2/src/` | the core solver: `FLS_classes`, `bhe_resistances`, `helpers`, `voronoi_creator`, `optimization_manager`, `geometry_manager`, `MFLS_visualize` |
| `optigeos_v2/{axial_imposed,coupled_1d,coupled_2d}/` | the three flux variants (was `axial_flux_profile_imposed`, `coupled_axial_flux_1D`, `coupled_axial_lateral_2D`) |
| `optigeos_v2/gradients/` | the coupled adjoint + optimisation managers (was `coupled_gradients`). `coupled_hessian.py` is the second-order machinery — derived, verified, not wired to a solver; see **The constraint Hessian** |
| `optigeos_v2/multipop/` | the per-borehole-length kernel, **one copy** (was duplicated byte-for-byte across two folders). Its depth tables are closed form; the pointwise `Z_seg`/`dZ_dd`/`dZ_dH` remain for `multipop_soil`, which evaluates at a sensor depth rather than integrating |
| `optigeos_v2/soil_map_axial.py` | shared soil-map machinery, at package root |
| `optigeos_v2/depth_integrals.py` | the two depth integrals and their `d/dL` (and `d^2/dL^2`) in closed form — used by both axial kernels, the coupled-1D Jacobian **and** `multipop`, so value and derivative cannot drift apart. Handles two different lengths (observation vs source), which is what `multipop` needs |
| `optigeos_v2/step_kernel.py` | how a load convolution is discretised — see **The convolution is exact for a piecewise-constant load**. One helper, used by every kernel construction site in the tree, so the four models cannot drift apart on it |
| `optigeos_v2/{config,io,pipeline,report,optimize,nlp,cli}.py` | run configuration and the shared spine — see Architecture |
| `configs/`, `run_simulate.py`, `run_optimize.py` | how runs are launched |
| `tests/` | pytest suite + committed baselines |
| `comparison_6m/` | the 6 m benchmark against GHEtool: `case.py` (the single case definition, with the validity guards), `run_optigeos.py`, `run_ghetool.py`, `compare.py`, `three_way_bc.py`, `bc_error_sweep.py`, `explain_difference.py` + `data/` and `results/` |
| `case_studies/{per_bhe_length,two_system,multi_system}/` | the three multipop case studies: their own `run_case_study.py`, `verify_gradients.py`, data and results |
| `case_studies/pygfunction_comparison/` | optigeos (coupled_1d AND coupled_2d) vs pygfunction: fluid temperature (via GHEtool's UBWT wrapper, reusing `comparison_6m/` data) AND, new, the soil temperature FIELD via pygfunction's `finite_line_source` called directly against optigeos' own FLS kernel |
| `case_studies/opengeosys_comparison/` | optigeos (coupled_1d AND coupled_2d) vs two REAL OpenGeoSys `HEAT_TRANSPORT_BHE` FEM benchmarks fetched from `ufz/ogs`: `3D_Beier_sandbox` (single 1U BHE, dry sand, no advection) and `3D_BHE_GW_advection` (single 1U BHE, porous aquifer, prescribed Darcy flow) -- the first independent NUMERICAL reference for optigeos' advective finite-line-source term |
| `case_studies/fimbul_comparison/` | optigeos (coupled_1d AND coupled_2d) vs Fimbul.jl (SINTEF's Julia/JutulDarcy geothermal Darcy-flow simulator, NOT MATLAB/MRST): a baseline U-tube sub-case reusing Fimbul's own validated closed-loop example, and a multilayer sub-case reusing `multilayer_velocity_error/`'s exact 3-layer groundwater-velocity table in a real layered Darcy-flow domain -- an initial ad hoc estimate suggested a ~2.25x borehole-resistance discrepancy, but a direct comparison of the two tools' actual resistance-network formulas for the same geometry shows they agree to ~5-7%; the real, still-open finding is a boundary-condition mismatch (Fimbul's baseline mesh holds the far field fixed by construction to isolate its pipe/grout model, while optigeos' ground response is always transient) and a fixed-vs-decaying load mismatch in the multilayer sub-case |
| `case_studies/cross_tool_benchmark/` | aggregates the three comparisons above (no new simulation run) into one baseline table/figure across all four tools and one advection/multilayer table/figure across optigeos, OpenGeoSys and Fimbul.jl (pygfunction excluded, no advection capability) -- every number cited from the sibling case study that computed it, not recomputed, since a first attempt at recomputing RMS/correlation from the raw CSVs on a different time-grid alignment silently disagreed with the already-validated sibling numbers |
| `optigeos/v1/` | frozen demo, Tk GUI. Do not develop here. |
| `optigeos/version_2_smajil/` | untracked copy exported for a collaborator; **now stale** relative to this tree |
| `optigeos/archive/`, `optigeos/exports/` | dead code and pickled intermediates |

### External-tool validation, together

`comparison_6m/` and the four `case_studies/*_comparison/` (or `_benchmark/`)
directories above are optigeos' only checks against independent
implementations (see "What is checked, and what is not"): pygfunction/GHEtool
(closed-form g-function, no advection), OpenGeoSys (a real transient 3D FEM,
two of its own published `HEAT_TRANSPORT_BHE` benchmarks), and Fimbul.jl (a
real Darcy-flow FV simulator, the only one of the three that can represent
layered/advective ground). `cross_tool_benchmark/` is the place to read all
three at once; it found that the size of the optigeos-vs-reference gap grows
sharply from pygfunction (~1 K RMS, a boundary-condition difference) to
OpenGeoSys (~8 K, dominated by optigeos' lack of borehole thermal
capacitance) to Fimbul (~30 K) -- three different causes, not one common
error. The Fimbul gap was initially misdiagnosed as a ~2.25x
borehole-resistance discrepancy; comparing the two tools' actual
resistance-network formulas directly (same geometry) shows they agree to
~5-7%, so the real cause is a boundary-condition mismatch (Fimbul's baseline
mesh holds the far field fixed by construction; optigeos' ground response is
always transient) -- see `fimbul_comparison/README.md`'s "CORRECTED"
section, which documents both the original (wrong) estimate and the fix.

## Architecture

### The pipeline

`load_parameters` (`src/helpers.py`) reads the YAML, parses every value through
pint and returns a **flat dict of plain SI floats** — the `fluid:`, `bhe:`,
`constraints:` and `soil:` blocks are merged into one namespace, and `soil.advection`
additionally yields `advection_velocity` / `advection_direction` / `advection_vector`.
From there:

```
config.load_run_config(yaml)  ->  RunConfig            (validated, paths resolved)
pipeline.load_inputs          ->  demand, positions, polygon, params  (io.py)
pipeline.build_resistances    ->  BHE_{1U,2U,CXA,CXC}.calculate()
pipeline.build_all            ->  BHEAnalyticalSolution + a BHEFieldSolver subclass
pipeline.run_model            ->  dict[str, ndarray]   PURE: no plots, no file IO
report.* / optimize.*         ->  plots, CSVs, or an optimisation manager
```

`pipeline.run_model` is what the regression tests call, which is why it must stay free
of plotting and IO. `report.py` owns everything presentational — the two-panel fluid
plot, the soil contour map, the optimisation figure, the resistance summaries — that
used to be pasted into four scripts. `pipeline.rb_ra` is the single Rb/Ra derivation; do not re-derive it inline.
`pipeline.require(params, *keys)` fails early on a parameter YAML missing a whole block
(the simulation YAMLs carry `length` and no `constraints:`, the optimisation YAMLs the
reverse).

### The solver hierarchy is the core abstraction

`src/FLS_classes.BHEFieldSolver` (~1750 lines) is the uniform-flux baseline. Its
substance is the kernel set — `_Psi_self` (hourly convolution), `_Psi_inter`
(inter-borehole, monthly-lumped at `hrs_block=730`), `_Psi_ground`, `_Psi_fluid`,
`_psi_func` — **each paired with a `_D…` twin** (`_DPsi_self`, `_DPsi_inter`, …)
holding the analytic derivatives with respect to `L` and to the borehole positions.
Those derivatives are what the optimiser consumes; there is no autodiff and no
finite differencing in the hot path.

Each flux variant subclasses this and replaces only the **content** of the two ground
kernels. Everything downstream — the analytical BHE solution, the shape of the
convolutions, their discretisation (`step_kernel`), the monthly lumping — is untouched.
That is why the standing regression is that a *uniform* profile through the new
machinery must reproduce the baseline to ~1e-15: anything larger means a kernel
reconstruction has drifted.

### The four flux models

optigeos' baseline spreads each borehole's load evenly over its depth
(`q_prime_bhe = q_base / L / Nb`) and equally across boreholes. Each variant is a
strict relaxation of the one before, and each is verified to reduce to its predecessor:

| folder | flux free in | unknowns per time level |
|---|---|---|
| `src/` | nothing (uniform) | — |
| `axial_flux_profile_imposed/` | depth, wall temperature **imposed** uniform | `n+1` |
| `coupled_axial_flux_1D/` | depth, wall temperature an **output** | `n+1` |
| `coupled_axial_lateral_2D/` | depth **and** borehole | `n*Nb+1` |

Last-year mean fluid temperature, 5x5 2U field, 20 years, no advection/gradient
(`python optigeos_v2/coupled_2d/run_comparison_2d.py`):

```
 spacing   uniform   imposed    cpl-1D    cpl-2D   GHEtool    2D-1D   2D-GHE
     6 m     32.53     29.88     30.62     30.22     29.21    -0.40    +1.01
    30 m     21.14     21.02     21.06     21.06     20.79    -0.00    +0.27
```

Against uniform flux at 6 m: axial alone **-1.91 K**, lateral a further **-0.40 K**,
both **-2.31 K**. At 30 m everything collapses to ~0.1 K — no interaction, nothing to
redistribute. The effect scales with borehole interaction, so it matters exactly where
an optimiser wants to go.

All four optigeos columns rose by ~0.09 K when the convolution went exact (see below);
GHEtool is a different tool and did not move, so the `2D-GHE` gap widened accordingly.
The four columns' *differences* — which is what this table is for — are unchanged to
0.01 K, because the discretisation is shared.

**Prefer `coupled_axial_lateral_2D/` (variant 2).** `axial_flux_profile_imposed/`
imposes a uniform wall temperature and then feeds that result into a model which
resolves `T_s(z)` properly — an inconsistency, and it overstates the axial part
(-2.65 K against -1.91 K). It is kept because the coupled variants inherit its
machinery and because the comparison isolates the closure.

`optigeos_v2/soil_map_axial.py` defines `BHEFieldSolverCoupledSoil` and
`BHEFieldSolverCoupled2DSoil`, the classes the coupled 1D and 2D runs instantiate.
It sits at package root because it is shared soil-map machinery, not part of the
imposed closure — it used to live inside the *imposed* folder, which misled readers.

### Optimisation

Two managers, one per forward model:

* `src/optimization_manager.OptimizationManager` — for the uniform-flux solver.
  `trust-constr`, objective `L`, design vector `x = [L, p_x^1, p_y^1, …]`.
  `FluidConstraintWrapper` and `SoilConstraintWrapper` each cache `_compute(x)` so
  that `fun` and `jac` share a single evaluation of the model.
* `coupled_gradients/coupled_optimization_manager.py` — same structure, coupled-1D
  backend. It **rebuilds the solver at every new design point**, because the depth
  profile depends on `(L, positions)`. Fluid Jacobian rows come from the discrete
  adjoint of the marched profile solve (`coupled_gradients/coupled_gradient.py`);
  soil rows from `coupled_gradients/coupled_soil.py` (explicit per-sensor part plus
  the implicit part through the shared sensitivity marches, reusing the forward-march
  LU factors).

### Which NLP solver runs the joint problem

`optigeos_v2/nlp.py` is the driver. The problem — linear objective `L`, `Bounds` on
`L`, the separation `LinearConstraint`, and one or two `NonlinearConstraint`s carrying
the analytic Jacobians — is built once by `CoupledOptimizationManager` and handed to
either backend. Both consume the *same* scipy constraint objects, so **a solver swap
is never a reformulation**:

| `opt.solver` | driver | availability |
|---|---|---|
| `scipy` (default) | `scipy.optimize.minimize(method="trust-constr")` | always |
| `ipopt` | COIN-OR Ipopt via `cyipopt.minimize_ipopt` | `pip install -e ".[ipopt]"` |

`--solver {scipy,ipopt}` overrides it per run. The regression baseline stays on
`scipy`: it pins the trust-constr iterate path, not just `L*`.

**The two option namespaces do not overlap** — trust-constr speaks
`gtol`/`xtol`/`barrier_tol`/`maxiter`/`verbose`, Ipopt speaks
`tol`/`max_iter`/`print_level`/`mu_strategy`/`linear_solver`. So `opt.options` is
keyed by solver, each block merged over `nlp.DEFAULT_OPTIONS[solver]`:

```yaml
opt:
  solver: ipopt
  options:
    scipy: {verbose: 2, gtol: 1.0e-4, xtol: 1.0e-4, barrier_tol: 1.0e-8, maxiter: 150}
    ipopt: {print_level: 5, tol: 1.0e-4, max_iter: 150, linear_solver: mumps}
```

A *flat* `options:` mapping is still read as the selected solver's options — that is
what the pre-Ipopt configs meant, and they keep running. `--maxiter` lands in
`maxiter` or `max_iter` as appropriate (`nlp.MAXITER_KEY`).

Two things that are easy to get wrong:

* **Neither backend gets a Lagrangian *constraint* Hessian, and measurement says
  that is fine.** The objective Hessian is supplied and is exactly zero (the
  objective is `L`). The constraint curvature is approximated: trust-constr builds
  its own per-constraint `BFGS`, Ipopt runs `hessian_approximation: limited-memory`
  (L-BFGS). That is why the two do not take the same steps.

  It is natural to assume trust-constr *cannot* use a constraint Hessian and that
  `scipy.optimize.BFGS` can. **It is the other way round.** trust-constr is the only
  scipy method that consumes `NonlinearConstraint(hess=...)` — signature
  `hess(x, v) -> grad^2(fun . v)` — and `scipy.optimize.BFGS` is a
  `HessianUpdateStrategy`, i.e. the default *approximation* an exact Hessian would
  replace. So the two backends that would benefit are exactly trust-constr and Ipopt.

  The second derivatives are **derived in full** in
  `gradients/constraint_hessians_coupled1D.tex`, and the closed forms only they need
  are implemented and tested. They are **not wired to the solvers**, because the
  profiling says they cannot pay: on `joint_opt` at `years: 2` trust-constr converges
  in **26 iterations, 23 solver builds, 52 CG iterations** — fewer than two Krylov
  steps per outer iteration. There is essentially no trust-region subproblem for
  better curvature to improve. See **The constraint Hessian** below.
* **`linear_solver` is a property of the local Ipopt build, not of optigeos.** A stock
  Ipopt defaults to HSL's `ma27` and dies at *run* time with
  `libhsl.so: cannot open shared object file` if HSL is absent. The default here is
  therefore `mumps`, which every free build ships; an Ipopt configured without MUMPS
  rejects the option outright, and `nlp.solve` re-raises that with the fix.
  `test_nlp_solver.py::test_ipopt_actually_reaches_a_working_linear_solver` fails
  loudly rather than leaving it to discover mid-optimisation.
* **HSL's `ma27` is opt-in, and bring-your-own-licence.** `nlp.resolve_hsllib` fills
  in Ipopt's `hsllib` option from the `OPTIGEOS_HSL_LIB` env var whenever
  `opt.options.ipopt.linear_solver` names an HSL solver (`ma27`/`ma57`/`ma77`/
  `ma86`/`ma97`), so a config only ever states `linear_solver: ma27` — the
  machine-specific library path never has to live in a committed YAML. HSL's
  licence forbids redistributing the compiled library, so there is no bundled
  fallback: build `libcoinhsl.so` yourself (an academic licence at
  https://www.hsl.rl.ac.uk/ipopt/ is free) with
  `meson setup builddir --buildtype=release --prefix=$PREFIX && meson compile
  -C builddir && meson install -C builddir`, then `export
  OPTIGEOS_HSL_LIB=$PREFIX/lib/.../libcoinhsl.so`. Neither `linear_solver` nor
  `hsllib` set: `resolve_options` raises before Ipopt gets the chance to fail
  with a bare dlopen error. A config may also set `opt.options.ipopt.hsllib`
  directly, which wins over the env var. Leaving `linear_solver` at the
  default `mumps` never touches any of this.

`constr_violation` is recomputed by `nlp.constraint_violation` for **both** backends —
trust-constr reports one and Ipopt does not, so without this the printed number would
mean two different things. Ipopt's `success` counts status 0 (`Solve_Succeeded`) and 1
(`Solved_To_Acceptable_Level`); cyipopt counts only 0, but a design that met
`acceptable_tol` is still a usable answer and the message says which it was.

Layout and spatial constraints: `GeometryManager` (`src/geometry_manager.py`) is a
thin delegator — `initialize_layout` calls `voronoi_creator.weighted_lloyd_algorithm`
for the flow-biased CVT starting layout, `get_spatial_constraints` calls
`create_buffered_linear_constraints` for the minimum-separation `LinearConstraint`.
`discretize_polygon_exterior` places the soil sensors along the property boundary.

### Reading the optimisation figure: which line is the constraint

Exactly one isotherm is drawn: `base + Delta_T_max_border`, the bound the optimiser
**actually enforced** — there used to be a second, purely presentational `plot_dt`
line (a fixed viewing choice, nothing enforced it), which is gone, because an
unlabelled black line reads as "the constraint" regardless of which level it is
actually drawn at. `draw_soil_field` / `plot_soil_map` / `plot_optimised_layout` all
take `delta_t_max` explicitly and draw nothing when it is `None` (no soil constraint
in effect) rather than falling back to a fixed default.

The line carries both its rise *and* its absolute °C in the legend. On the shipped
25-borehole case at `L* = 100.07 m`: the +5 K line is at 20.0 °C and closes around the
field core, and the map reaches 19.95 °C at the sensors.

Two further things the figure cannot show but that decide feasibility:

* **The bound applies at the sensors, nowhere else.** `discretize_polygon_exterior`
  puts them on the property boundary at `sensor_spacing` (10 m). It is a discretisation
  of a continuous bound: between two sensors the field is unconstrained, so a contour
  may bulge past the boundary without any constraint being violated.
* **The constraint and the map are computed differently.** `CoupledSoilConstraint`
  uses the **monthly-lumped** convolution (`hrs_block=730`, the optimiser-grade form
  the original `calculate_DeltaT_soil_temperature` used); the map uses the **full
  hourly** one. The evaluation instant is the last hour, which is a load peak, and
  lumping shaves the peak — so **the constraint reads slightly low**. Measured on the
  shipped case: constraint `4.727 K`, map `4.954 K` at the same 32 sensors, a `0.228 K`
  one-sided optimism. Both are under the 5 K bound, so that optimum is genuinely
  feasible — but a design the constraint calls feasible at 4.95 K may be marginally
  over on the hourly field. `test_soil_constraint.py` pins the gap so it cannot grow
  unnoticed; closing it means giving the constraint an hourly evaluation at `t*`, which
  costs the optimiser a full convolution per design point.

### The optimisation figure shows the plume

`optimization_result{suffix}.png` used to be a bare scatter of initial vs optimised
positions. It now draws that overlay **on top of the thermal plume the optimum
produces** — the same map `plot_soil_map` makes for
`soil_temperature_coupled1D_soilmap.png`, i.e. `soil_map_axial.AxialSoilMapMixin`'s
map, consistent with the depth profile the coupled solver actually solved, evaluated
at `soil_z_fraction * L*` at the last hour.

Two consequences worth knowing:

* `make_coupled_solver_factory` now builds `BHEFieldSolverCoupledSoil` rather than the
  plain `BHEFieldSolverCoupled`. The mixin only **adds** the two meshgrid methods, so
  the fluid results are bit-identical (the whole suite passes unmoved); it is what
  makes the optimum's plume available at all.
* `run_joint` rebuilds the solver once at `(L*, coords)` after the optimiser stops, and
  uses that one build for both the plume and a fluid-temperature figure. With
  `plot_soil: false` the figure degrades to the old scatter and no rebuild happens.

The **Voronoi cells are drawn green** — the BUFFERED cells,
`CoupledOptimizationManager.buffered_polygons` (from `GeometryManager.
get_spatial_constraints`, which narrows each of `GeometryManager.regions` inward by
`d_min/2`), not the raw tessellation. They are not decoration: they are the position
constraint itself, one borehole confined to cell `k` for the whole run, which is what
guarantees the `d_min` separation (neighbours end up `delta` either side of the
bisector they share). So the cells drawn are exactly where each borehole was *allowed*
to go, and a marker sitting on a cell edge is an active constraint, not an error. On
the shipped optimum four boreholes sit on their buffered face to within 6e-10 m, and
the tightest pair is 10.99 m apart against `d_min = 8 m`.

### The flow-biased CVT starting layout

`weighted_lloyd_algorithm` distributes the boreholes as a centroidal Voronoi
tessellation under the density `rho(x) = exp(-beta * x.v_hat)` (Eq. 54 of
`v1/Fast_Gradient_Based_Framework...pdf`), which packs cells upstream where the
groundwater has not yet been warmed. The cell centroids are **closed form** —
Lemma 1 of the same notes turns both integrals into a per-edge boundary sum
(`compute_exp_centroid`), exact for any simple polygon, convex or not. The old
Monte-Carlo version (15000 samples nearest-assigned to cells) is gone, and with it
its sampling noise; the layout is now deterministic given the seed, and a pass is
~10x faster.

**`beta` is now physical, in 1/m** — `x.v_hat` is a distance in metres, not the
old `(proj - p_min)/(p_max - p_min)` normalised to the polygon's extent. The
shipped `cvt_beta: 4.0` would be absurd under the new reading; `configs/joint_opt.yaml`
says `auto` instead. On the 25-borehole 80x80 m case `auto` lands at `0.064 1/m`.

`opt.cvt_beta` is a number or `auto`, overridable with `--cvt-beta`:

* a number — used as given.
* `auto` — `compute_maximal_beta_global` (Algorithm 1 of the notes) is run on the
  uniform tessellation, giving the largest `beta` whose weighted centroids all stay
  `cvt_delta` inside their cells. `cvt_delta` defaults to `d_min/2`, the same margin
  `create_buffered_linear_constraints` buffers by, so the clearance is exactly what
  the separation constraint needs: neighbours end up `delta` either side of the
  bisector they share, i.e. `d_min` apart.

  **Algorithm 1 alone is not enough, and this is the one place the implementation
  goes past the notes.** It answers the question for a *fixed* tessellation, but the
  tessellation moves with `beta`: at the `0.174 1/m` it returns for the shipped case,
  the sharpened cells are smaller than the ones it was handed, the tightest clearance
  falls to 2.24 m against the 4 m asked for, and `get_spatial_constraints` then dies
  with "one of the regions has disappeared". So its answer is taken as the upper
  bracket and `beta_rounds` (8) bisection steps walk it down to the largest `beta`
  whose *converged* layout still clears `delta` — one Lloyd run per step, ~6 s total.
  The last feasible layout is the one returned, so the optimiser always starts
  strictly inside its linear constraints.

`weighted_lloyd_algorithm` returns `(points, cells, beta)` and `GeometryManager`
keeps the chosen `beta` on `self.beta`.

The `joint_opt` baseline was re-blessed for the new starting layout: `L*` is
unmoved (87.9545 m against 87.9479 at `maxiter=3`, `years: 2`) and the resistances
are bit-identical; the positions differ because they start somewhere else.

### Fixed-layout guard

The coupled solvers deliberately **raise** when handed a different `L` or different
positions, and their gradient methods raise `NotImplementedError` rather than return
stale derivatives. This is intentional — the depth profile is solved for one geometry.
The optimisation path goes through the rebuild-per-design-point managers above; do not
"fix" the guard.

## The convolution is exact for a piecewise-constant load

Section 8 of `optigeos_v2/axial_imposed/optigeos_axial_profile-2.pdf` (and §8 of the
`.tex` beside it) observed that every ground term was discretised as

```
Psi(t_n) = psi(L) * dt * sum_k q'(t_k) g(t_n - t_k)          Eq. (24)
```

— the impulse response **sampled** at the lag and multiplied by the step. For a
constant load that is a right-endpoint Riemann sum of `int_0^t g ds`. It under-counts,
and badly at short lag, because

```
g(s) ~ (1/s) exp(-d^2/4 a s)     peaks at   t* = d^2/4a
```

which for the self term (`d = r_b = 0.075 m`) is **1519 s — inside the first hourly
step**, so the rectangle rule misses the maximum entirely: −1.7 % at hour 1, −11.2 % at
hour 3, −8.3 % at hour 24, settling near −3 % once the slowly-varying tail dominates.

**Eq. (26) is now what optigeos evaluates.** Hourly demand *is* piecewise constant, so
the convolution has no quadrature error to make:

```
Psi(t_n) = psi(L) * sum_k q'_k [G(t_n - t_{k-1}) - G(t_n - t_k)],    G(t) = int_0^t g ds
```

Read left to right this keeps the load `q'` and replaces the sampled kernel with the
exactly integrated one, `K_j = G(t_j) − G(t_{j−1})`. Same array shape, same single FFT,
same monthly lumping of the inter-borehole term, same caches, same derivative structure
— **the whole adoption is one substitution at each kernel construction site.** Reading
it right to left instead (convolving load *increments* against `G`) would have been a
reformulation; this is not.

`d/dL` and `d/dpos` commute with the time integral, so the derivative kernels go through
the same helper and no Jacobian was re-derived. Against central differences, after:
fluid **2.2e-6**, soil **2.2e-6** (coupled-1D); `multipop` clean `h^2`, `5.1e-8 → 1.3e-8
→ 3.2e-9`. Its own soil partition identity `sum_X u^{X<-X} = u` is still 1.4e-17.

`G` has no closed form, so it is built by §9.2's recipe — `{0} u logspace u T`,
cumulative trapezoid, difference at the nodes — **with the convolution node times in the
grid**, so a step is read off rather than interpolated. `n_fine` (default 4000) converges
`O(h^2)`: 6.7e-5 relative at 500, 2.1e-6 at 4000, 1.2e-7 at 20000, against the 3.2 % of
Eq. (24). Cost: one kernel evaluation on `Nt + n_fine` points instead of `Nt`, i.e. a run
is 0–25 % slower.

### There is no discretisation switch any more

Eq. (26) is the only ground-convolution discretisation optigeos evaluates. A
transitional `run.conv_scheme` / `--conv-scheme` knob (`exact` vs the
pre-adoption `rectangle` sampling, Eq. 24) existed briefly, to verify the
restructuring was non-behavioural — with the pre-adoption baselines in place,
all 101 tests passed under `rectangle` at `rtol=atol=1e-9`, so nothing but the
discretisation had moved — and to A/B the size of the move below. It has since
been removed entirely, along with the `rectangle` code path and every test
that exercised it: `step_kernel` no longer takes a `scheme` argument, and
`RunConfig` no longer has a `conv_scheme` field.

### What it moved

Identically for all three flux variants, on the shipped 25-borehole case at `years: 2`:

| | |
|---|---|
| peak outlet temperature | **+0.60 K** |
| last-year mean outlet | **+0.10 K** |
| `L*`, `length_opt` | **88.457 → 91.081 m (+2.62 m, +3.0 %)** |
| borehole resistances, depth profiles, segment lengths | bit-identical |

The sizing move is the point, and its direction is the one Section 8 predicted: the old
scheme under-predicted the ground response, hence over-predicted performance and
**under-sized**. A field sized against Eq. (24) is optimistic by ~3 % of its borehole
metres. **Re-baseline any calibrated or validated case.** (The profiles being bit-
identical is the other half of the argument: the depth-profile march uses the cumulative
kernel `GA`, not the load convolution, so nothing outside the convolution was touched.)

## The adjoint Jacobian was differentiating the wrong discretisation

**Fixed.** `gradients/coupled_gradient.py` computes the fluid Jacobian two ways --
forward mode (`value_and_jacobian_forward`) and adjoint mode (`gradient_adjoint`).
**The optimiser uses the adjoint one.**

When the ground convolution moved to Eq. (26), every kernel *construction* site was
migrated to `step_kernel` — but the adjoint's `rho`, which is `dC/d(Delta q)` and is
therefore a derivative of that same forward stage, was left sampling the kernel at
the lag and scaling by `dt` (Eq. 24). The adjoint consequently returned **the
pre-adoption Jacobian whatever the forward model was doing**:

| | adjoint | forward mode | central difference |
|---|---|---|---|
| `dT/dL` | −1.017936 | −1.048882 | −1.048882 |
| `dT/dp` | −3.3334e-04 | −3.3348e-04 | −3.3348e-04 |

i.e. `dT/dL` **3.0 % low** — exactly the size of the Eq. (24) → (26) move itself,
which is what made it invisible: the number looked like a discretisation difference
because it *was* one, just in the wrong place. The position columns were only 0.04 %
off, because that channel is monthly-lumped (`hrs_block=730`) where the sampled and
integrated kernels nearly agree; the error lives in the **self** channel, whose
kernel peaks at 1519 s *inside* the first hourly step.

Both channels now go through `step_kernel`. After the fix, adjoint = forward mode =
central differences to 1.0000.

**Why nothing caught it.** `gradients/test_fd.py` does compare the two modes, but its
"13 PASS / 0 FAIL" counts only the blocks that assert, and this comparison *printed*
its ratio without asserting — the same failure mode that hid the `_DPsi_inter` factor
of 2 (Open work 4b). The guard is now `tests/test_coupled_jacobian.py`, in the suite,
and it asserts.

**What it moves.** `length_opt`'s `L*` is unmoved at print precision (91.081 m) — the
safeguarded Newton converges to the same root from a corrected `dR/dL`, so only the
iterate path differs and `test_regression.py::test_length_optimisation_matches_baseline`
fails at `rtol=1e-9`. `joint_opt` moves for real: trust-constr descends on the
corrected gradient, and works harder for it —

| | before (wrong `dT/dL`) | after |
|---|---|---|
| iterations / builds / CG | 19 / 17 / 35 | 26 / 23 / 52 |
| wall time | 140 s | 370 s |
| `L*` | 91.547 m | **91.542 m** |

i.e. the optimum itself moves 5 mm, but the path to it no longer follows a gradient
that disagrees with the model by 3 %.

**Both baselines were re-blessed** for this — the third deliberate re-bless, after the
closed-form depth integrals and Eq. (26). What moved:

| | `length_opt` | `joint_opt` (baseline is the `maxiter: 3` run) |
|---|---|---|
| `L*` | 91.081452 -> 91.081436 m (**-16 um**) | 87.9546 -> 88.0147 m (**+6.0 cm**) |
| fluid series | 4.1e-06 K | — |
| positions | — | shift <= **1.4 mm**, tightest pair 9.7475 -> 9.7473 m (`d_min = 8`) |
| `res_RD1/RD2/RD12` | **bit-identical** | **bit-identical** |

The resistances not moving is the check that this is an optimiser-path change and
nothing else: they are computed once, before any derivative is taken. `length_opt`'s
peak outlet goes 37.999996 -> 38.000000 degC, i.e. the corrected `dR/dL` lands the
safeguarded Newton *closer* to the bound, not further.

## The constraint Hessian: derived, verified, deliberately not wired

`gradients/constraint_hessians_coupled1D.tex` derives `grad^2` of both inequality
constraints. Two structural facts collapse most of it:

* **Positions enter the whole coupled-1D model only through the scalar neighbour
  aggregate `R(tau; p)`**, and every stage downstream of `R` is *linear* in it. So the
  entire position-position block inherits its curvature from `d2R/dp2` alone — a
  graph-Laplacian of elementary pair terms — and **no second-order kernel derivative
  appears in it at all**. The mixed `L`-position entries need only the *first*
  `L`-derivatives that already exist. Of the `N^2` entries exactly one, `(L, L)`,
  needed a closed form that did not: Propositions 5 and 6.
* **The march residual is jointly linear in the state and in the kernel tables**, so
  the second-order tangent solves the *same* block-triangular system as the first
  (same LU factors), driven by cross terms of first-order tangents. One adjoint plus
  the `N` tangents `march_sensitivities` already caches gives every entry — there is
  no second-order adjoint anywhere in this.

Implemented and pinned by tests:

| | where | verified |
|---|---|---|
| `wall_kernel_dL2`, `output_kernel_dL2` (Props 5, 6) | `depth_integrals.py` | `O(h^2)`, ratio 4.00, at `L = 60…214 m`; and against a second difference of the *value* |
| `_DDA_vals`, `_DDpsi_func`, `_DDPsi_ground`, `_DDPsi_fluid` | `src/FLS_classes.py` | central differences of the first derivatives (`DDf1..DDf5` already existed) |
| `d2R/dp dp`, `d2/dL2` of the BHE operators, the second-order march | `gradients/coupled_hessian.py` | against central differences of the first-order march: clean `h^2` on every pair, symmetry exact to 0.0 |

**`Psi_ground''` is untested by the shipped case** — `geo_gradient = 0` makes
`Psi_ground` exactly `L`-independent — so `test_depth_integrals.py` forces a gradient.

**What is NOT implemented: the output-stage assembly (Eq. 11 of the note), and the
soil rows.** So there is no `opt.hessian` switch and nothing reaches the solvers. That
is a measurement-driven stop, not an oversight:

* **The trust-region subproblem is not the bottleneck.** On the shipped `joint_opt`
  trust-constr uses **52 CG iterations across 26 outer iterations** (35 / 19 before
  the adjoint fix) — under two Krylov steps per iteration. A Hessian improves the
  *model* of that subproblem; here the subproblem is already solved almost exactly,
  in a couple of steps, because the objective is linear (`grad^2 f == 0` exactly) and
  the active set is small. What limits the iteration count is the barrier path and
  the constraint nonlinearity, neither of which curvature touches.
* **Direct comparison: no change.** An *exact* Hessian — central differences of the
  analytic Jacobian, so accurate to ~1e-9, far tighter than the solver needs — gave
  **12 iterations against BFGS's 12** (9 boreholes) and **11 against 11** (25
  boreholes, `n_seg: 4`), to identical `L*`. **Caveat:** both reduced cases converged
  with `L` resting on `L_min`, so the fluid constraint was not binding; they do
  exercise the 50-variable position subspace (the two runs reach different layouts)
  but they are not a test of a binding-constraint optimum. The argument that carries
  the shipped case is the CG count above, not these two runs.
* **Cost.** The pair assembly is `O(N^2 M^2 n^2)`, comparable to the whole existing
  Jacobian, so a design point carrying its Hessian costs roughly twice one that does
  not. Breaking even needs the build count more than halved.

The one place curvature is likely to earn its keep is `multipop`'s multi-system
problem, whose objective `sum_X N_X L_X^2` is genuinely quadratic — there a constraint
Hessian *completes* a second-order model rather than substituting for a missing one.

## BHE thermal resistances (audit: DONE)

Borehole resistances used to follow the Bauer et al. (2011) shape-factor correlations
as reproduced in Diersch et al. (2011), *Computers & Geosciences* 37, Part 1, §5.
They now come from the **multipole method** (`src/bhe_resistances.py`).

`src/FLS_classes.py` — `BHE_1U`, `BHE_2U`, `BHE_CXA`, `BHE_CXC`:

* advective film + pipe wall resistances: unchanged (Diersch Eqs. 32–34, 47, 49)
* `R_fig` / `R_gs` / `R_gg*`: from `src/bhe_resistances.trcm_params_{1U,2U}`, which
  computes `(Rb, Ra)` by multipole and inverts the TRCM network onto them
* mapping to `R^Δ_1` / `R^Δ_12`: Diersch Eqs. (117)/(118), unchanged in form
* everything downstream (`BHEAnalyticalSolution`, `BHEFieldSolver`): untouched

The multipole reference was validated to the last published digit against
Claesson & Hellström (2011) Table 1 (12/12), Claesson & Javed (2019) Tables 1–3
(27/27) and their effective-`Rb*` columns (12/12), plus a second independent
implementation of the C&J closed forms (18/18). Swept over 256 combinations of
borehole/pipe diameter, shank spacing, grout and soil conductivity and flow rate:
48 rejected up front with a clear `ValueError` (genuinely overlapping pipes),
0 ill-posed, 208 OK with a worst round-trip error of 4.4e-16.

Real defects found in optigeos, in severity order:

1. **`R^Δ_1` for the 2U was 2x too large.** Eq. (118) reads `R^Δ_1 = (R_fig + R_gs)/2`;
   the code had `R_fig + R_gs`, the 1U line of Eq. (117) copy-pasted. A 2U channel is
   two pipes in parallel. The ratio against the network was exactly 2.000.
2. **`R^Δ_12` for the 2U dropped a square.** Eq. (118) reads
   `(R_fig²/4)·(u2²·v − 1/v)`; the code had `u2·v`.
3. **Wrong Ra, flagged by negative inter-grout resistances.** The Y–Δ identity behind
   Eqs. (40), (41), (53) has no positive solution once `R_gs` is small; both shipped
   parameter sets land there. The sign itself is *not* the defect (see below) — the
   defect is that the resulting Ra was off by −86 % … +169 % (2U).
4. **Coaxial was unusable.** `BHE_CXA` omitted every advective film resistance
   (Eqs. 58–60), returned no `RD2` (KeyError downstream), and called
   `.to(...).magnitude` on plain floats. `BHE_CXC` did not exist.
5. **Singular at wide spacing.** The `arcosh` argument reaches 1 at `r_c = r_b − r_p`
   → NaN. Latent for the shipped configs, hit by the optimiser.
6. **No conductivity-contrast (σ) dependence** in the correlations, and the flow
   configuration was silently fixed.

Net effect on the shipped parameter files: 2U `Rb` was **77 % too high**
(0.2525 → 0.1424 m·K/W), 1U `Rb` **6 % too low** (0.1909 → 0.2037).
**Re-baseline any calibrated or validated case before trusting new optima.**

### Two claims in the earlier notes that are WRONG

The first audit pass worked from the Diersch PDF text layer alone. Two of its
conclusions did not survive checking against the papers:

* **"`R_g` is scaled wrong, ratio 1.38–2.33 against a required 4" — no.** That measures
  a *divisor* form of Eqs. (39)/(52). Bauer et al. (2011) Eqs. (31)/(32), the primary
  source of the constants, separate the correction polynomial with an explicit `x`;
  Diersch's re-typesetting lost it. optigeos multiplied, which is correct. The true
  ratio is 3.64–3.83 against 4 (2U) and 1.48–1.95 against 2 (1U).
* **"Eq. (118) is a 1U formula mis-ported" — no.** Eq. (118) is correct as published.
  It was *optigeos* that mis-transcribed it, in two places (defects 1 and 2).

Consequently the predicted direction of the fix was backwards for the 2U: `Rb` roughly
**halves** rather than doubling, so previously "optimal" fields come out **over**sized,
not undersized. The 1U moves the other way, by ~6 %.

### Flow configuration (2U) — read before benchmarking

Diersch is internally inconsistent. Eqs. (14)–(17) couple `g1(i1)↔g2(i2)` through
`Φ_gg2`, the *diagonal*-pair resistance, so the numerical TRCM wires the inlets
diagonally. But Eq. (116)'s `1/v = 2/R_gg1 + 2/R_gg2` counts two diagonal *and* two
adjacent links, which is the *adjacent* wiring.

`BHE_2U` supports both via `flow_configuration_2U`:

* `'adjacent'` (default) — Eq. (116) exactly as published; what EED and GLHEPro assume.
* `'diagonal'` — `v = R_gg1/4`, the Eqs. (14)–(17) wiring of Fig. 2.

Two ways to set it, both live:

1. In the YAML under `bhe:` — `flow_configuration_2U: "diagonal"`. This works because
   `src/helpers.py` `STRING_PARAMS` exempts the key from pint unit parsing. **Any other
   string-valued key added to a YAML block must be listed in `STRING_PARAMS` too, or
   `load_parameters` raises `UndefinedUnitError` on it.**
2. In the calling script, by writing the key into the parameter dict before
   constructing `BHE_2U` (see `FLOW_CONFIG_2U` in the `simulate_main_new_*` scripts).

An unrecognised value raises `ValueError` rather than silently defaulting. Both
round-trip to machine precision; `Rb` is identical either way, only `Ra` moves — on the
25-borehole test case 0.846 (adjacent) vs 0.620 (diagonal) m·K/W, a 36 % difference.
If optigeos is ever benchmarked against EED, keep the default.

### Negative resistances are expected — do not "fix" them

* `R_gg` / `R_gg2` from the calibration can be negative: four grout nodes cannot
  represent every `(Rb, Ra)` pair with positive elements. `trcm_params_*` checks the
  grout conductance matrix stays positive definite, so the network is still well-posed
  and `Rb` and `Ra` are exact.
* `R^Δ_12` is negative whenever `Ra > 4·Rb` — widely spaced pipes in a poorly conducting
  grout. The Δ network is only a reparametrisation, so this is correct, and
  `BHEAnalyticalSolution` handles it: `γ²` is proportional to
  `1/R^Δ_1 + 2/R^Δ_12 = 2/Ra_delta > 0` for any physical `Ra`, so γ is always real and
  δ positive.

Any acceptance test asserting `R^Δ_12 > 0` will produce false alarms across roughly a
third of a realistic geometry sweep. Test the round-trip to `(Rb, Ra)` instead.

### Conventions that are easy to get wrong

* `pipe_distance` is the **adjacent** spacing `w`. `BHE_2U` forms the diagonal
  `s = w·√2` and passes `r_c = s/2`. Confirmed against `parameters_test_2U.yaml`
  (`53 mm` annotated `s = 75 mm`). For the 1U, `w` is the shank spacing and the pipes
  sit at `±w/2`.
* **Ra convention.** `bhe_resistances.internal_resistance` follows Claesson & Javed and
  imposes unit flux on **each pipe**, so its `Ra` is the mean fluid ΔT for unit per-pipe
  flux. The delta network works with the total flux of a **channel**. A 1U channel is one
  pipe (`Ra_delta = Ra`), a 2U channel is two (`Ra_delta = Ra/2`). Mixing these up looks
  exactly like a factor-2 bug.
* Coaxial needs no multipole: a centred pipe is radially symmetric, so
  `R_g = ln(D/d_o)/(2πλ_g)` (Eq. 69) is already exact and σ-independent.
* Use `method="closed1"` if the resistances ever move inside an optimiser loop (closed
  form, no iteration, <1 %); `method="multipole", J=10` otherwise. They are currently
  computed once per run, so the default `J=10` is used.
* `trcm_params_*` picks a feasible grout-node factor ξ automatically. ξ affects only
  where capacity sits, not steady-state resistances — transient behaviour is preserved.

### The soil constraint is optional, and explicit

The boundary soil-temperature constraint bounds `max_e |u_e(L)|` by
`Delta_T_max_border` at sensors placed along the property boundary
(`discretize_polygon_exterior`). It is switched by `soil_constraint:` under `run:`,
not by whether a `geometry:` happens to be set:

| value | behaviour |
|---|---|
| `auto` (default) | on when a `geometry` is configured, off otherwise |
| `on` | required — a missing `geometry` raises at config load |
| `off` | never, even with a `geometry` configured |

`--soil-constraint {auto,on,off}` overrides it per run. With no sensors,
`LengthOnlyOptimizer` simply drops the soil term from the residual and sizes on the
fluid envelope alone; the residual print shows which branch is active at each `L`.

When the constraint is active, `Delta_T_max_border` **must** be stated in the
parameter file — the optimiser used to fall back to a silent 3.0 K, which is a physics
choice that should be reviewable. `Daten/TEST_Length_Optimization/parameters_test.yaml`
now states the 3 K that was previously implicit, so the shipped result is unchanged.

On the shipped 25-borehole case the soil term is computed but not binding: `T_max`
dominates and `L* = 88.451 m` either way. That is a property of this case, not a
general one. Enabling it does move the last bits — the soil branch joins the residual
`max()`, which perturbs the safeguarded-Newton iterate path, so `L*` shifts by
9.2e-08 m and the fluid series by 2.4e-08 K. The `length_opt` baseline was re-blessed
for that; it is a root-finder artefact, not physics.

## The `1/Nb` in `_Psi_inter` is exact, not a mean-field assumption

Easy to misread, and worth stating plainly because it changes what the step from
variant 1 to variant 2 actually buys.

optigeos **does** resolve the borehole wall temperature both vertically and per
borehole — visible in the soil temperature calculation, where `_mathcal_Z` / `eval_xy`
evaluate the field at any `(x, y, z)`.

That information is not *discarded* on the way to the fluid temperature, it is
*integrated*. Each borehole's outlet temperature is the depth integral of its own wall
temperature against the Diersch Eq. (112) weighting; averaging those over the boreholes
collapses the double sum `sum_k sum_{j!=k} R(d_kj)` into the single scalar kernel
`_Psi_inter` computes. The `1/Nb` is the algebra of that average, not an approximation.

The collapse is exact **only because `q` is the same for every borehole**: that is what
lets `q'` be factored out of the double sum. As soon as `q_k` differs per borehole it
cannot be, and the full `Nb x Nb` coupling has to be carried — which is exactly what
variant 2 builds. So:

* Variant 1's use of the field-averaged ground operator in its profile solve is **not**
  an extra approximation layered on top. The approximation in variant 1 is the shared
  profile itself, nothing else.
* The step from variant 1 to variant 2 is **not** "adding lateral resolution the model
  was missing". The resolution was always there. It is "letting the flux differ between
  boreholes, so that resolution can no longer be integrated out for free".

## What is checked, and what is not

Checked:

* `V(L,t) = sum_s V_s(L,t)` to ~5e-14 (`tests/test_depth_integrals.py`), so a uniform
  profile reproduces the baseline **exactly** — including the monthly lumping of the
  inter-borehole term. This is now an *identity between two independent closed forms*
  rather than a quadrature converging onto one: `_V_kernel` and `_DV_kernel` are derived
  separately from `depth_integrals.py`, which is what makes the agreement evidence.
* `T_out` from the borehole side (Diersch Eq. 112) against the ground side
  (`psi(L)*G + Psi_fluid`, through the `V_s`): 1.8e-4. Different operators, so a real
  check. They are *not* the same quantity — `G` is the pre-`psi` field signal — and
  comparing them directly gives a spurious 99 % disagreement.
* Variant 2 collapses onto variant 1 at 300 m separation to 0.001 %.
* Centre borehole carries 0.0231 against the edge's 0.0580 (uniform 0.0400), correlation
  with distance from centre +0.959 — the centre sheds load outward, which nothing in the
  formulation puts there.
* The analytic Jacobians against central finite differences of the unmodified forward
  model (`optigeos_v2/gradients/test_fd.py`, `test_fd_soil.py`). **Live again** — both
  run; the soil Jacobian agrees with FD to 2.1e-6 relative.
* The five routines against committed baselines, and the fixed-layout guard, and the
  shipped parameter files' `Rb`/`Ra` — see Tests.

Not checked: there is no independent implementation of this closure. MIFT-style
g-functions impose equal flow and discretise the depth instead of integrating it
analytically, so they cannot confirm it; a 3D FEM reference or measured data would be
needed. **GHEtool imposes uniform borehole wall temperature — the same idealisation the
`imposed` variant borrows — so its proximity to GHEtool is an artefact of shared
assumptions, not accuracy.**

## Open: the field boundary condition is the dominant remaining error

optigeos applies `q_total/Nb` to every borehole — **uniform heat flux**. GHEtool and
every established tool use **uniform borehole wall temperature**; the physics for a
parallel-connected field is **MIFT** (shared inlet fluid temperature, Robin fluid/wall
coupling, wall temperature free to vary).

Measured against MIFT at 20 years, 7.99 W/m:

| boreholes | 4 m | 6 m | 10 m | 30 m |
|---|---|---|---|---|
| 9 | +0.95 | +0.73 | +0.44 | +0.08 |
| 25 | +3.58 | +2.42 | +1.15 | +0.10 |
| 100 | +13.75 | +7.26 | +2.31 | +0.11 |

UBWT's error is 2–4x smaller and of the opposite sign. Uniform flux is within ±0.5 K
only at ≥15 m for 9 boreholes and ≥30 m for 25+. Errors scale linearly with specific
load. The bias grows with density, so it distorts the *shape* of the optimum, not just
its scale, and pushes the optimiser toward wider spacing and more borehole metres than
the physics warrants. Fixing it is not a kernel swap — uniform flux is what lets the
solver use one FFT convolution for the whole field, and the bulk of the work is
re-deriving the analytic position/length gradients the optimiser depends on.

## Conventions when editing

* **Cancel points.** Any long Python loop in the core calls `optigeos_v2.cancel.check()`
  once per block (a level of a march, a block of radii, a chunk of map points, a
  multipole iteration).  Outside a `cancel.scope(...)` it is a single thread-local read
  and changes nothing; the planning tool's simulation runs inside a scope and turns
  `cancel.Cancelled` into its own cancel.  Never put it inside numba code, and never
  between two statements whose order matters for a cached state (a cancelled call may
  leave a kernel half-marched; the next call marches again from its start).
* Results are written with the config's `suffix:` so existing baselines are never
  overwritten and can be diffed. Preserve that habit.
* **Solvers run in Kelvin, output is degC.** `build_solver` sets
  `output_celsius=False`, so every absolute temperature that reaches a plot or a CSV
  must pass through `pipeline.as_celsius(solver, ...)`. Deltas need no conversion.
  Getting this wrong is silent: the soil map once plotted a Kelvin field against a
  degC baseline, giving a 14 -> 288 colour scale and a uniformly red map.
  `report.soil_field` is split out from `report.plot_soil_map` so `tests/test_units.py`
  can check the scale without rendering, and `report.draw_soil_field` is split out
  again so `report.plot_optimised_layout` draws the *same* plume rather than a second
  implementation of it.
* A run is configured by a `configs/*.yaml`, never by editing a constant in source.
  Adding a knob means adding a field to `RunConfig` — unknown YAML keys raise.
* Any change that moves the numbers must be a deliberate `pytest --regen`, in its own
  commit, with the baseline diff reviewed. Never regen to make a red suite green.
* Deviations from Diersch carry an inline `# CHANGED:` block naming the equation and
  the reason. Match that style — it is how the audit stays legible.
* Any change to a ground kernel must keep the uniform-profile regression at ~1e-15.

## Deeper documentation

CLAUDE.md points; it does not restate. The derivations, linear systems and sign
conventions live in:

* `optigeos_v2/closed_form_depth_integrals.tex` — the four closed forms (values and
  `d/dL`) behind `depth_integrals.py`, with their numerical verification
* `optigeos_v2/axial_imposed/axial_flux_profile.tex` §8–§9 — the exact convolution of a
  piecewise-constant load behind `step_kernel.py`: why the right-endpoint sum
  under-counts, the Abel summation, and how `G` is built
* `optigeos_v2/axial_imposed/README.md` + `axial_flux_profile.tex`
* `optigeos_v2/coupled_1d/README.md`
* `optigeos_v2/coupled_2d/README.md`
* `optigeos_v2/gradients/README.md` + `analytic_gradients_coupled1D.tex` (+ `.pdf`)
* `optigeos_v2/gradients/constraint_hessians_coupled1D.tex` — the SECOND derivatives
  of both inequality constraints: the position factorisation that removes second-order
  kernel derivatives from the whole position block, the two new closed forms
  (Propositions 5 and 6), the second-order march, the one-adjoint assembly, the cost
  count, and the measurements that say not to wire it up
* `optigeos_v2/multipop/theory_multi_system.tex` — the `|S| >= 1` generalisation:
  active/passive systems, per-system commissioning times, the quadratic
  objective, the two soil-constraint families, and the coupled-1D/2D ansatz as
  a choice of profile-block set
* `case_studies/*/README.md` + their theory PDFs


## Known broken references

Effectively none left. For the record, what was fixed and what to watch:

* `comparison_6m/` is **restored**. All eight legacy harnesses and every
  `comparison_6m/` script run. Paths now resolve through `optigeos_v2.PROJECT_ROOT`
  rather than a `.parent` chain, so moving a module no longer silently breaks them.
* **GHEtool API drift** — the restored scripts were written against an older API.
  Three changes were needed, each marked `# CHANGED:` at the call site:
  * `ConstantFlowRate(flow_per_borehole=True)` — the kwarg is gone in >= 2.4; `mfr`
    is per borehole already, so dropping it preserves the semantics.
  * `DoubleUTube(config=...)` — also gone. Note this was never the knob it looked
    like: pygfunction's `config` is `'parallel'`/`'series'` (flow *between* U-tubes),
    not Diersch's adjacent/diagonal *inlet* wiring. The GHEtool side runs at
    pygfunction's default; `flow_configuration_2U` governs the optigeos side only.
  * `ResultsHourly.Tf_inlet` / `.Tf_outlet` — >= 2.4 reports only the mean fluid `Tf`
    and the wall `Tb`. The two ends are now derived from `Tf` and the load
    (`T_out = Tf + q/(2*m_total*cp)`), matching optigeos' sign convention, and are
    marked `(*)` wherever they are printed or written.
  These reproduce the documented reference: GHEtool's last-year mean at 6 m comes out
  at **29.21 degC** against the 29.20 recorded in the table above, and
  `run_comparison_2d.py` reproduces the five-model table to 0.01 K.
* `optigeos/version_2_smajil/` was a byte-identical copy of the old `v2/`. It is
  **stale** — it still has the flat script layout. Re-export or delete it.
* `optigeos/archive/Eskilson/resistances.py` still carries the pre-multipole
  correlations but is imported nowhere.
* The same 65718-byte `demand.csv` exists in five places (`Daten/*/`,
  `case_studies/*/data/`, `comparison_6m/data/`). Harmless, but the configs could
  point at one copy.

## Case study 1 is now 25 boreholes over 10 years

`case_studies/per_bhe_length/run_case_study.py` was a **3 x 3** field over **20 years**.
It is now **5 x 5 (25 boreholes) over 10 years**, which is a more realistic field for the
shipped demand -- and, as a side effect, a far better-conditioned optimisation.

| | 3 x 3, 20 yr | 5 x 5, 10 yr |
|---|---|---|
| stage (a), one shared length | 213.93 m (1925 m total) | 146.91 m (3673 m total) |
| stage (b), per-BHE | 954.7 m, path-dependent | **1336.3 m, `viol 0`** |
| builds at a negative length | 1 of 69 (HEAD), 113 of 123 (rerun) | **0 of 60** |
| stage (b) wall time | ~1050 s | **645 s** |

The stage-(b) optimum puts **23 of 25 boreholes on the `L_min = 50 m` floor and two at
93.14 m**, and the two long ones are the **downstream** corners (`x = +12 m`) -- the
advection direction, not a symmetric pair. The fluid constraint is exactly binding
(38.000 C) and the soil has 0.26 K of slack, so the `LOAD_SCALE = 0.42` calibration
("both constraint families active") still holds: soil binds in stage (a), fluid in
stage (b).

**`YEARS = 10` is not a free speed-up.** The ground is still warming at 20 years, so the
same field sized for a 20-year horizon needs **31 % more borehole** (stage (a): 192.4 m
against 146.9 m). Set `YEARS` back to 20 for a 20-year design; after the vectorisation
below that costs ~32 min, not the ~100 min it did before.

### The stage-(b) formulation is still fragile — it just is not triggered here

At 3 x 3 the run was **chaotic in its starting point**, and this predated the closed-form
work. Measured then:

| run | x0 | result |
|---|---|---|
| HEAD, its own x0 | 213.933267 | 954.72 m, `viol 0` |
| HEAD, x0 from the closed forms | 213.975404 | **-2284 m, `viol 754`** (negative lengths) |
| closed forms, its own x0 | 213.975404 | 549.7 m, `viol 1.7e+02` |

A **4 cm** change in `x0` sent HEAD's *own* optimiser to a wildly infeasible point; the
two trajectories agreed to 0.2 % for eleven iterations and then bifurcated. That was never
a gradient defect -- on the exact case-study geometry and sensors the analytic Jacobians
match central differences to **1e-8 (fluid, clean 4x convergence at 214/130/60 m)** and
**7e-8 (soil, 32 sensors)**, and the model agreed with HEAD to <= 0.08 K over ten design
points spanning `L_min` to `L_max`.

The cause is the formulation: `Bounds` is passed with the default `keep_feasible=False`,
so `trust-constr` treats `L_min <= L <= L_max` as an ordinary inequality and freely
evaluates the model at **negative** lengths, where the constraint surface is meaningless;
the trust radius reached 9.9e+03 on a design box 250 m wide. The 5 x 5 configuration does
not go there, but nothing prevents it. **The fix is `keep_feasible=True` on the bounds
and/or an `initial_tr_radius` cap** -- still open (Open work 6).

## `multipop` is vectorised: 49.8 s -> 10.5 s per design point

At 25 populations the old Jacobian was **74 % pure-Python loop overhead** -- 6.25 million
6x6 mat-vecs in `sensitivities`. Profiled and fixed, in descending order of payoff:

| change | what it was |
|---|---|
| `sensitivities`: `einsum` over `(p, q, mu)` | four nested Python loops per level; only the march over levels *must* stay sequential |
| `_dG_lag`: only the non-zero blocks | for an `("L", j)` component just `2P-1` of `P*P` blocks are non-zero, so 92 % of the cumulative integration and lag interpolation was on exact zeros |
| `_G_hist(m)`: cache the `G_lag` gather | identical for every design component, was re-gathered 25 times |
| `_outlet_core`: pre-sum the system weights | `'p,mqs,pqsk->mk'` inside the component loop costs `M*P*P*n*K`; contracting `p` into `K_int` once leaves `M*P*n*K`, a factor `P` |

Measured on the 25-borehole case (build + march + fluid J + soil J): **49.8 s -> 10.5 s**
at 20 years, 11.7 s -> 10.5 s of that from the code rather than the horizon. Every
intermediate agrees with the pre-vectorisation implementation to **<= 7.9e-14 relative**
(`T`, `J`, `u`, `Js`, `dq`, `pi`), for both `("L", p)` and `("pos", i, c)` components.

**`_interp` was a red herring.** It made 1.15 M `np.interp` calls, but each covers 210
lags, so a hand-vectorised gather measured *identical* (0.096 s vs 0.099 s). The win was
not calling it on mostly-zero data.

## Many systems: active, passive, and staggered commissioning

`optigeos_v2/multipop/theory_multi_system.tex` generalises the two-system case
study to any `|S| >= 1`, split into an **active** subset `A` (lengths and
positions optimised) and a **passive** complement `P` given entirely as data.
`case_studies/multi_system/` is the reference implementation: 3 systems on an
L-shaped development, 2 active and 1 passive that has already run a year.

The kernel needed almost nothing — `multipop_kernel.py` was already generic in
`S`, with the inlet unknown and the energy row both indexed by *system*. What
was added:

* **`multipop_soil.MultiPopSoilConstraint(..., groups=)`** — a sensor subset
  plus a **source mask** per constraint family, all sharing one `_C` build.
  This is what makes the note's two soil families cheap: soil 1 is one group
  per system with the mask on that system's boreholes; soil 2 is one group on
  the convex hull with no mask. The masks restrict the **sources only** — the
  increments they multiply are those of the fully coupled solve — so
  `u^{X<-X}` is *not* what a solo model of `X` returns. Pinned by the exact
  partition identity `sum_X u^{X<-X} = u` (1.4e-17 K).
* **`multipop_setup.align_histories`** — staggered commissioning as one hourly
  axis from `-a_max` to `T_end` with each load at its own start. There is no
  seed-history term: the FLS Green's function admits no propagator for an
  arbitrary initial field, so the state carried forward is the **flux history**,
  and extending the axis *is* the representation. Its one approximation is that
  an undrilled borehole still redistributes at zero net load; measured at
  **0.035 %** of the boundary reading (Sec. 3 of the note has the exact
  epoch/seed alternative and why it is not implemented).
* **`multipop_optimization.MultiSystemSpec` / `solve_multi_systems`** — problem
  (9) of the note. `solve_two_systems` hardcoded `S = 2` in five places; the new
  driver is generic, carries the **quadratic** objective `sum_X N_X L_X^2` with
  its exact constant Hessian (every earlier problem here is linear, so this is
  the first with real objective curvature), routes through `nlp.solve` so
  `--solver ipopt` works, and passes `Bounds(keep_feasible=True)`.
* **The length tie.** `MultiSystemSpec.tie()` is the prolongation `T (+) I` of
  Eq. (13): block-level derivatives times the tie give design-level ones. It is
  the identity in the coupled-1D ansatz (`P = |S|`) and non-trivial in
  coupled-2D (`P = N_b`, one profile per borehole, lengths still tied per
  system) — which is how the 2D ansatz gets analytic gradients that the
  standalone `coupled_2d/` solver does not have. Verified through the tie in 2D
  against central differences: clean `h^2`, `11 -> 2.6 -> 0.63` (x1e-6).
* **`soil_precheck`** — a passive property already over its own `dT_1` at the
  end of the horizon is design-independent and cannot be repaired by any active
  design. The case study diagnoses it by name and exits, rather than handing an
  infeasible problem to the NLP.

**The coupled-2D ansatz is the expensive knob**: the kernel build carries
`|P|^2` blocks, so `P = N_b` costs `(N_b/|S|)^2` times `P = |S|` — 81x on the
shipped 27-borehole case. Default `1d`.

## Monthly peak loads: short pulses on the monthly steps (`peak_pulse.py`)

planning tool, Batch 13 (2026-11-22). A monthly load table may carry one peak per month
and load type: a power `P` held for `d` whole hours (1..729, default 6) whose window ends
`p` hours after the month start (`end` 730, `middle` (730 + d)//2, `start` d). **The run
is not changed** — it keeps its 730-h steps on the monthly means, so every existing
result and key stays as it was. The outlet at the end of every peak window is added
afterwards, heating and cooling as **separate scenarios** (as in EED).

**Loads** (ground side, built by the backend; the core only sees `dP`): the run load is
`q = g_h Q_h - g_c Q_c + q_DHW`; the window carries the net load `P* = g_h P_h + q_DHW`
(heating) or `-g_c P_c + q_DHW` (cooling) — the other load type pauses during a peak and
its energy moves to the other hours. `dP = P* - q` (>= 0 heating, <= 0 cooling). The
month keeps its energy: `q + dP` in the window, `q - b` outside it, with
`b = dP d/(730 - d)`, i.e. `-b` over the month plus `a = dP 730/(730 - d)` over the window.

**The scenario temperature** at the end `t_e` of event `e` (month start `M_e`):

```
T_e = T_run(t_e)
      - c * SUM_{e' of kind(e), M_e' < t_e} [ a_e' (S(t_e - t_e' + d_e') - S(t_e - t_e'))
                                            - b_e' (S(t_e - M_e') - S(t_e - M_e' - 730 h)) ]
      - R_f * dP_e

S(x) = int_0^x g_self(tau) dtau     g_self = solver._g_self(L)   (S = 0 for x <= 0)
c    = psi(L) / (L N)               R_f   = (psi(L) - 1) / (m_dot c_p)_total
```

* **Full history**: every earlier event of the same kind and its base reduction.
* **One self kernel for every model**: the uniform finite-line-source self response
  `_g_self`, which every solver class inherits (the coupled 1D/2D classes subclass
  `BHEFieldSolver`, a multipop population's `solver` is one). One code path; exact
  `d/dL` through `_Dg_self_dL` and `_Dpsi_func`; no position dependence (the
  correction has a zero position derivative); no kernel or adjoint changed.
* **`T_run(t)`**: at a node the run's value. Between nodes of a 730-h axis (positions
  `middle` / `start`), `j = ceil(t/h) - 1`, `w = (t - j h)/h`:
  `T_run = (1-w) T_{j-1} + w T_j - c [C(t) - (1-w) C(t_{j-1}) - w C(t_j)]
  - R_f (1-w)(q_j - q_{j-1})`, and `T_0 - c [C(t) - C(t_0)]` for `j = 0`, with
  `C(x) = sum_i q_i [S(x - t_i + h) - S(x - t_i)]`. The self term is corrected exactly,
  the inter-borehole term interpolated linearly — as the tool's hourly run interpolates
  its 730-h lumped inter term. Window-start minima are not evaluated (EED does not
  either; about 30 mK in S1).
* **Finer axes** (joint runs, `h < 730`): the run has values at its nodes only, so the
  event is read at a node `t^_e` next to the window end (`end_h`: `floor(t/h) h`, or `ceil`
  when the window would then start before its month); since batch T3 the pulse sums keep
  the true window ends `t_e = M_e + p_e` (`true_end_h`; before, the pulses moved with the
  reading and pulled a start-of-month window away from the end-of-month window of the month
  before: February in S5 came out 0.17 K (6 h) and 0.21 K (24 h) too warm).
  `shift_h = true_end_h - end_h`, `t_years = true_end_h / 8760`.  What stays approximate:
  the read time (`|t^_e - t_e| < h`) and a step over a month start that is not a node (it
  mixes two months' loads); both matter right after the month's load change only, so an
  event whose window begins at its month start while the month start or the window end is
  not a node is `approximate`.  Against 1-h runs (S1 field with the S5 table next to an
  hourly neighbour): approximate events 46 / 14 / 113 / 355 mK at most on 2 / 3 / 6 / 24-h
  steps (S5's February 10.9 mK at 6 h, 45.1 mK at 24 h), the others within 0.04 / 0.62 /
  1.06 / 5.15 mK.  On a 2-h step nothing moves except the end of a start-of-month window of
  an odd number of hours (shift -1 h, approximate).  A 1-h axis and a 730-h axis read at
  `t_e` exactly.  The joint service stores `peak_step_info` as `metadata["peak_step"]` and a
  run note (`backend/services/peak_notes.py`).  The proper fix -- the self response of the
  true monthly history at `t_e` against the run's history at `t^_e` -- is not built.
* **Inlet** at a peak: `T_e - P*/(m_dot c_p)_total` (`PeakEvents.inlet`).
* **Quadrature**: the trapezoid rule on `fine_grid`'s grid built over the lags
  themselves, `{0} u logspace(min(T_LO, lag_min/2), lag_max, N_FINE) u lags` — every lag
  a whole number of hours and a grid point. `step_kernel.py` is not changed.
* **Not affected**: the inter-borehole term, the soil / property-boundary constraint and
  the ground map (the monthly energy is kept; a 6-h pulse reaches a sensor at 3 m with
  a factor of about e^-104), neighbours in joint runs, the climate temperature.

**Validation** (`test/checks/peak_pulse_check.py`, S1 field, 25 BHEs, 3 years, the S5
peak table; the tool's own hourly run of the explicit scenario series, read at the hour
`end_h - 1`):

| model | positions | max error (heating / cooling) | limit |
|---|---|---|---|
| uniform | end | 0.007 / 0.009 mK | 0.1 mK |
| uniform | S5 mixed (Feb heating start, Aug cooling middle) | 0.007 / 0.009 mK | 0.1 mK |
| uniform | start (every window end between nodes, January j = 0) | 0.008 / 0.009 mK | 0.1 mK |
| coupled 1D | S5 mixed | 1.39 / 1.54 mK | 3 mK |

The coupled 1D error is the uniform self kernel against the model's own (2.2 mK over 10
years in the judge's scratch run; the own kernel gives 0.93 mK, which is the base run's
own monthly-vs-hourly difference, but needs a re-march per call). For comparison the
EED form (one pulse `dP` over `d`, no history) errs by 22–93 mK. Cost: build 0.12 s
once, 0.02–0.08 s per evaluation (50 years, 24 events a year, 812 between nodes).

**API** (numpy only, no backend import):

```python
MONTH_H = 730
PulseResponse(solver, L, n_bhe, mcp_total, *, grad=False)
    .of_solver(solver, L, *, grad=False)        # n_bhe = solver.Nb, mcp = m_dot_total_times_cp
    .of_multipop(model, X, *, grad=False)       # pops of X (common L), systems[X].N / .C_f
    .psi, .dpsi, .Rf, .dRf, .coef, .dcoef       # d* = 0.0 without grad
    .S(lags_h), .dS(lags_h)
PeakEvents.build(*, step_h, n_steps, step_load_w, offset_h, month_load_w,
                 heat_dp, heat_hours, heat_end_h, cool_dp, cool_hours, cool_end_h)  # or None
    .n, .K, .step_h
    .kind, .month, .calendar_month, .year, .hours, .end_h, .shift_h, .dp_w, .load_w, .t_years
    .base_rows(ids=None), .correction(pulse), .d_correction(pulse)
    .values(T, pulse), .extend(T, pulse), .rows(ids, node_rows, v_nodes, J_nodes, pulse, l_col)
    .inlet(values, mcp_total), .describe(k)
```

`build` validates the month arrays (equal lengths; where `dp != 0`: whole hours 1..729,
window end in `[d, 730]`, the month inside the axis) and sorts the events by window end,
heating first on ties. The unique lags are collected once (design-independent); the
history sums run in chunks of 64 events against a table of `S` indexed by the lag in
hours, so no `K x U` matrix is stored; `C` is formed only for window ends between nodes.
`correction` / `d_correction` are cached per `PulseResponse` object.

**Optimizer hooks** (every new argument defaults to None; without it the old code runs
unchanged). The fluid rows live in **E-space**: ids `< n` are the run's nodes, ids `>= n`
the events `n + k`. An event row is `sum_j w_j J_j + (dk/dL) e_L`, with `w = {j: 1}` at
a node and `{j-1: 1-w, j: w}` between nodes. The length column is mandatory: about
42 mK/m for a 100 kW peak, against about 18 mK/m of a base row.

| site | hook |
|---|---|
| `CoupledOptimizationManager(..., peaks=None)` | `_find_peak_index(factory, L_ref, positions, peaks=None)` takes argmin/argmax of `peaks.extend(T, ...)`; `res.primary_index` holds E ids; the ground-load evaluator has no peaks |
| `CoupledDesignEvaluator(..., peaks=None)` | the node rows of the ids and of `peaks.base_rows(ids)` through `outlet_rows_adjoint`, then `peaks.rows(..., l_col=0)` |
| `LengthOnlyOptimizer(..., peaks=None)` | `rec["pulse"]`, `rec["E"]`; the residual reads `rec.get("E", rec["T"])`; an active event: weighted `gradient_adjoint` L entries plus `d_correction` |
| `OptimizationManager(..., peaks=None)`, `FluidConstraintWrapper(..., peaks=None)` | critical E ids at L = 100; the full series and Jacobian as before, then `peaks.rows(..., l_col=0)` |
| `critical_indices(..., events=None)` | candidates: the window's nodes and all events of X (`nt + k`) |
| `MultiPopEvaluator(..., peaks=None, l_cols=None)` | node rows per X, tie, then `PeakEvents.rows` per X with `of_multipop` and `l_cols.get(X)` (None: no length column, e.g. a passive system); X-major in crit order |
| `solve_multi_systems(..., peaks=None)` | event values at x0 into `critical_indices`; `l_cols = {X: a for a, X in enumerate(spec.active)}`; `res.crit` holds E ids. `solve_per_bhe_lengths` has no peaks |

Checked against central differences (0.01 m) in `peak_pulse_check`: the event part of a
row (the row minus its weighted node rows) agrees to about 3e-9 relative in the length
column and 3e-12 K/m in the position columns, for all four evaluators. The whole event
rows of the coupled-1D evaluator on a monthly axis differ from a central difference by
up to 1.2e-4 of the column's largest entry — entirely the node rows' own adjoint error
(see Open work 8).

## Layered ground temperature and per-pair soil (`ground_profile.py`, multipop)

planning tool, the soil and flow batch (2026-11-24). The edit list with the measured
numbers is in `VENDORED.md` ("Layered ground temperature", "Per-pair soil in the multipop
kernel"); the checks are in `test/checks/multipop_soil_pairs_check.py`.

**Layered ground temperature** (`ground_profile.py`, new). The flat key
`geothermal_profile` holds `[[bottom_m, q_GEO / lambda_i], ...]` in depth order (the
backend writes it with `soil_profile.geothermal_profile`; it is absent for one lambda or
q_GEO = 0, and the linear code then runs bit for bit). With g_i = q_GEO / lambda_i, z_k the
bottom of layer k (k < n) and dg_k = g_{k+1} - g_k (the last layer continues below the
table):

```
T_g(z) = T0 + g_1 z + SUM_k dg_k (z - z_k)_+
U(L)   = int_0^L e^{M (L - z)} T_g(z) dz
       = T0 L phi1(ML) + g_1 L^2 phi2(ML) + SUM_{z_k < L} dg_k w_k^2 phi2(M w_k),  w_k = L - z_k
U'     = T_g(L) + M U          U'' = T_g'(L) + M U'
Psi_ground(L) = psi(L) SUM_m A_m(L) U_m(L)     (Psi', Psi'' by the product rule as before)
```

* `parse_profile(rows)` -> `(g_1, z_k, dg_k)`, only the steps with dg_k != 0; None for no
  rows or one gradient. `ground_temperature(T0, gradient, rows, z)` (scalar or array;
  `T0 + gradient z` without rows). `ground_moments(T0, parsed, L, M, phi)` -> (U, U', U'')
  with `phi = BHEFieldSolver._phi_functions`.
* `BHEFieldSolver.__init__` keeps `self.geo_profile`; `_Psi_ground`, `_DPsi_ground`,
  `_DDPsi_ground` use the moments when it is set (signatures unchanged), and
  `ground_temperature(z)` [K] gives the map bases (`calculate_soil_temperature_on_meshgrid`
  at L/2, `soil_map_axial` at z, `report.py`). Uniform, coupled 1D / 2D, axial,
  `coupled_gradient.py` and the multipop populations inherit it.
* Psi_ground is C^1 in L across a layer bottom (T_g is continuous, its kink only enters
  U''), so the length gradients stay exact: U against `quad` 3.4e-16 relative, Psi' and
  Psi'' against central differences 3e-9 / 6e-8.
* Only the undisturbed temperature is layered. lambda and alpha of the kernel stay one
  homogeneous value per system (the layers averaged down to its depth), so a truly
  layered conduction problem is still open.

**Per-pair soil** (`multipop_kernel.py`, `multipop_setup.py`, `multipop_soil.py`). Each
system X of a joint run has its own lambda_X, alpha_X (and gradient); a pair of systems
uses the cross soil (the backend: the layers down to the shallower depth). For populations
p, q of systems X, Y, (alpha_pq, lambda_pq) is the own soil when X = Y, else the cross
soil, so an individual-length run (one system, many populations) keeps its soil
everywhere:

```
R_pq(r, tau) = exp(-r^2 / (4 alpha_pq tau)) / tau     D_pq(tau) = exp(-|v|^2 tau / (4 alpha_pq))
S_pq(k, j)   = exp(<x_k - x_j, v> / (2 alpha_pq))      CD_pq(tau) = D_pq(tau) / (4 pi lambda_pq)
Lambda^pq    = delta_pq R_pp(r_b,p) + (1/N_p) SUM_{k in p} SUM_{j in q, j != k} S_pq R_pq(r_kj)
G^pq(tau)    = int_0^tau CD_pq Lambda^pq Zbar^pq;  K_self[p] = CD_pp R_pp(r_b,p) V^pp;  K_int[p,q] = CD_pq Lambda_int^pq V^pq
```

* `ground["alpha"]` and `ground["ks"]` are scalars or (P, P) matrices (row = observing,
  column = source population), kept as `model.alpha_pq`, `model.ks_pq`; `model.CD` is
  (P, P, K). `soil_of(p)` gives the diagonal, `alpha_of_boreholes()` alpha per borehole.
  The operations and their order are those of the scalar kernel, so equal soils give the
  former model bit for bit (checked on `S3_multi_simulation`, `S4_sim2` and P = 1).
* The sensors and the map (`multipop_soil.py`) evaluate each SOURCE population's heat
  with that population's own soil (`_base(r, tau, p)`, `_length_classes` grouped by
  (L, alpha)); the cross contributions enter through the joint solve's dq. Separable
  against dense with two soils: 7.8e-16 K; Jacobian against FD (h = 1e-2 m): fluid
  9.4e-7, soil 3.6e-7.
* `ModelBuilder(FLS_params, pop_defs, sys_defs, time_sec, L_ref=100.0, knobs=None,
  flow_convention="per_borehole", cross_soil=None)`: `sys_defs[X]["soil"]` = SI floats
  `{"thermal_conductivity_soil", "thermal_diffusivity_soil", "geothermal_gradient"}` of
  system X go into `params[X]` (resistances, analytical solution, C_f and the population
  solver, `factory(sol, params)`); `cross_soil = {(X, Y): {"thermal_conductivity_soil":
  lam, "thermal_diffusivity_soil": alpha}}` with X < Y ((Y, X) is read too). A pair
  without a cross soil gets the common soil when both own soils are equal, else the means
  of lambda and of C = lambda / alpha with alpha = mean lambda / mean C: for scripts with
  flat parameters only (the backend always passes `cross_soil`).
* Side effect (a fix): a system's peak pulse (`PulseResponse.of_multipop`, `_g_self`) now
  uses its own borehole radius and lambda instead of system 1's.
* S3 with own soils (120 / 100 m), cross soil at 100 m and the layered ground: outlets
  9.569 / 21.155 and 7.792 / 25.383 degC; system 2 joint against alone 0.0011 K; system 1
  moved 2 km away 0.0 K. Build + march + Jacobian of S3: 0.69 s against 0.76 s before.

The variable flow of the planning tool (fixed spread, `backend/services/flow_control.py`)
needs no core change: it uses `build_resistances`, `BHEAnalyticalSolution`,
`BHEFieldSolver` and `ThermalPhysics.get_nusselt` as they are, and reaches the layered
ground term through the flat key above.

## Planning tool T3: speed-ups with references kept

* Multipole series once per pipe pair (`bhe_resistances._fluid_temperatures`) and the
  memo of `multipop_setup.make_bhe_solution` (`clear_solution_cache()`): bit for bit.
* Coupled 2D with many boreholes (`multipop_kernel`): the depth-block memo is bit for
  bit; `sensitivities` marches all components at once from the row/column blocks of
  dLambda and dG and differs from `_sensitivities_reference` at round-off (1e-15 of the
  outlet Jacobian).  `_dLam_pos` no longer exists: `_dLam_rowcol` / `_dLam_dense(i, c)`.
* Soil maps in chunks of points (`FLS_classes.MAP_PAIR_BYTES`, `map_point_chunks`,
  `map_radii_chunked`, `map_field`): bit for bit.
* Speed-up F (`voronoi_creator.compute_exp_centroids`): round-off (<= 1.3e-10 m).
* The references (`_sensitivities_reference`, `_dlambda_dpos`, `_dG_lag`, `map_radii`,
  `compute_exp_centroid`, `_poly_pow_trunc`) stay until a later stage-check round has
  confirmed the new code; `test/checks/core_speed_check.py` compares against them and
  against copies of the former `_fluid_temperatures`, `_depth_tables` and map routines.

## Open work, in priority order

1. The uniform-flux boundary condition (see above) — still the dominant error.
2. `src/optimization_manager.OptimizationManager.__init__` runs a full forward solve
   (`_find_peak_index`) while `CoupledOptimizationManager` defers everything to `run()`.
   Align them, and drop the mutable dict default argument.
3. `GeometryManager.get_spatial_constraints` silently depends on `initialize_layout`
   having run (`self.regions is None` otherwise). Should raise.
4. `helpers.load_ground_loads` is called by nothing;
   `find_critical_temperature_indices` ignores its `top_k` argument.
4b. **`BHEFieldSolver.calculate_avg_outlet_fluid_jacobian`'s POSITION columns are a
   factor 2 short.** `gradients/test_fd.py`'s last block central-differences the
   uniform-flux solver against its own analytic Jacobian: the `L` column matches to
   1.0, every position column comes out at **exactly 0.500** (0.43-0.54 with advection
   on, i.e. the same defect plus the advection term). The cause is in `_DPsi_inter`:
   `_Psi_inter` sums the lower triangle against `S_kj + S_jk = 2 cosh(.)`, i.e. the
   whole double sum, but moving borehole `p` perturbs the pairs `(p,j)` AND `(j,p)`
   while the position block sums only `sum_j S_pj R_pj`. Pre-existing and unrelated to
   the convolution work — verified identical at `6cc32aa` — but it is live: it is the
   Jacobian `src/optimization_manager.OptimizationManager` optimises against. The
   harness prints the ratio without asserting on it, which is why "13 PASS / 0 FAIL"
   never caught it. The coupled managers are unaffected (they use
   `gradients/coupled_gradient.py`, which agrees with FD to 2.2e-6).
5. The GHEtool side of the comparison can no longer express the 2U inlet wiring
   (see above), so the `adjacent` vs `diagonal` question is now only testable
   within optigeos.
6. Case study 1 stage (b)'s `trust-constr` formulation (see above) — `keep_feasible`
   and the trust radius. Pre-existing, but now visible.
7. The constraint Hessian's output-stage assembly (Eq. 11 of
   `gradients/constraint_hessians_coupled1D.tex`) and the soil rows are the only
   pieces not implemented. Everything they rest on is, and is tested. Do this only if
   a problem with real objective curvature needs it — the measurements in **The
   constraint Hessian** say it loses on the current joint problem.
8. The coupled-1D adjoint length column on a **monthly** axis (the optimisation-grade
   factory of the planning tool, 3 x 3 field of `S1`, 3 years) differs from a converged
   central difference at single nodes: node 34 -9.300090 against -9.297621 mK/m
   (2.7e-4 of that row, 3.6e-5 of the column's largest entry), node 18 1.5e-5; the other
   nodes 5e-8 to 2e-6. `outlet_rows_adjoint` and `gradient_adjoint` agree with each
   other exactly, so it is the adjoint itself, not speed-up D. Found by
   `peak_pulse_check` (Batch 13); unrelated to the peaks.
