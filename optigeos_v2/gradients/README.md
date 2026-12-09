# Coupled-1D analytic design gradients — deliverables

Response to `HANDOFF_analytic_gradients_coupled1D.md`, extended with the
**soil-temperature constraint** and the **optimisation scripts**. The forward
model is untouched everywhere; every derivative is FD-verified against the
model exactly as implemented.

## Files

### In `coupled_gradients/`

| file | what |
|---|---|
| `analytic_gradients_coupled1D.tex` / `.pdf` | the full derivation in the **paper's** notation: symbol map, coupled-1D model, structural lemma (R_nb confinement), corrected `dR_nb/dp`, explicit L-derivatives, sensitivity march, discrete adjoint, **soil-constraint model + Jacobian (Sec. 7)**, optimiser integration (Sec. 9), cost, reuse, verification, honest limits, coupled-2D remark |
| `coupled_gradient.py` | fluid-temperature Jacobian: forward mode (full `(Nt, 1+2Nb)`), adjoint (row per time index), shared cached sensitivity marches (`march_sensitivities`) |
| `coupled_soil.py` | `CoupledSoilConstraint`: profile-consistent soil ΔT at sensor points (monthly-lumped, mirrors the published optimiser-grade choice) + analytic `(Ne, 1+2Nb)` Jacobian — explicit per-(sensor, borehole) part + implicit part through the shared marches |
| `coupled_optimization_manager.py` | `make_coupled_solver_factory` (rebuild-per-design with resolution knobs), `CoupledDesignEvaluator` (build+cache per design: adjoint fluid rows + soil rows), `CoupledOptimizationManager` (trust-constr, mirrors `optimization_manager.py`), `LengthOnlyOptimizer` (safeguarded Newton on the max-violation residual with analytic dR/dL; Brent fallback) |
| `testcase.py`, `test_fd.py`, `test_fd_soil.py`, `benchmark.py` | verification harnesses (see numbers below) |

### At the project root

| file | what |
|---|---|
| `optimize_only_length_coupled1D.py` | **case 1**: positions fixed, only L — coupled-1D solver rebuilt per L, residual includes the soil bound, root found by analytic Newton (`METHOD="brentq"` for derivative-free) |
| `optimization_coupled1D.py` | **case 2**: L + positions simultaneously — trust-constr with adjoint fluid rows and analytic soil rows, CVT initial layout and Voronoi spatial constraints as in `optimization.py` |

Both scripts follow the I/O conventions of `optimize_only_length.py` /
`optimization.py` (demand CSV, YAML parameters, geojson positions/property).
They insert `axial_flux_profile/`, `coupled_axial_flux/` and
`coupled_gradients/` into `sys.path`; if your tree resolves these through the
`optigeos.v1.*` package instead, adjust the three inserts at the top.
Expected YAML constraint keys: `T_min`, `T_max`, `L_min`, `L_max`, `d_min`,
`Delta_T_max_border` (defaults to 3 K if absent).

## Verification (all central FD against the *rebuilt* forward model)

* fluid rows: adjoint ≡ forward mode to 4.4e-16; both vs FD to 3.6e-6 over
  all 1+2Nb components at the argmin/argmax indices;
* soil rows: analytic vs FD to 2.4e-6 over all sensors and components;
  uniform-profile reduction onto the published sensor formula exact to
  1.5e-16;
* the **published soil Jacobian is correct** (FD-clean to 2.1e-6) — the
  symmetrisation bug is confined to the fluid `_DPsi_inter` (see below);
* smoke runs: length-only Newton converges in 3 derivative iterations
  (7 coupled solves); trust-constr consumes both analytic Jacobians and
  moves along the active constraints.

## Headline structure results

* Positions enter the fluid path only through `R_nb(tau_k)` on the kernel
  grid → the whole fluid position block is one adjoint weight vector + the
  standard pair sum; Nb-scaling preserved.
* The soil constraint's *explicit* position dependence is per-(sensor,
  borehole) — same O(Ne·Nb) structure as the published soil Jacobian — and
  its *implicit* dependence goes through the profile, i.e. through the same
  `R_nb`-driven sensitivity marches. The marches (and the forward LU
  factors) are shared between the fluid and soil Jacobians.
* Adjoint is the right mode for the 2 fluid rows; forward-mode marches are
  the right mode for the Ne soil rows. Both are implemented and cached in
  one place.

## Bug in the existing uniform-flux fluid gradient (src/FLS_classes.py)

`_DPsi_inter`'s position block differentiates only the `exp(+x)` half of
`S = 2·cosh(x)`: exactly ½ the true derivative at `v = 0` (FD ratios
0.4999–0.5000), wrong direction under advection (0.44–0.54). `dL` is fine,
and the soil Jacobian is fine. Fix: Proposition 1 of the document
(advection `(v/α)·sinh`, diffusion `(cosh/(α·τ))·(p_j−p_i)`);
`coupled_gradient.CoupledJacobian._dRn_table` is a verified reference.

## Practical notes

* Each optimiser design point rebuilds the coupled solver (the profile
  depends on the design). Resolution knobs `n_times/n_fine/n_quad`
  (optimisation-grade 40/600/80 vs simulation-grade 60/2000/160) control
  the per-point cost (~3–4 s at the verification scale). Recommended
  pattern: coarse-grid optimisation, then a simulation-grade polish from
  the coarse optimum.
* R^Δ is treated as L-independent (resistances built once, as production
  does). The soil constraint is the monthly-lumped sensor model by
  definition (matches the published optimiser-grade choice); its evaluation
  depth is `z = z_frac·L` (mid-depth default, scaling with L exactly as the
  published `Z_mid`).
