# Axial flux profile for optigeos — fixed-layout implementation

> **Superseded for production use.** This variant obtains the depth profile by
> *imposing* a uniform borehole wall temperature and then feeds that result into a
> model which resolves `T_s(z)` properly -- two different assumptions. It also
> overstates the axial effect (-2.65 K against -1.91 K on the 6 m case). Use
> [`../coupled_axial_lateral/`](../coupled_axial_lateral/) (flux free in depth and
> per borehole) or [`../coupled_axial_flux/`](../coupled_axial_flux/) (depth only),
> which close the system with optigeos' own fluid/wall coupling and impose nothing
> on the wall temperature. This folder is kept because both inherit its machinery,
> and because comparing against it isolates the closure.


optigeos spreads each borehole's load evenly over its depth
(`q_prime_bhe = q_base / L / Nb`). Letting the flux vary with depth, so the
borehole wall temperature comes out uniform along the depth, removes most of the
difference between that uniform-flux assumption and a field allowed to
redistribute — **−2.65 K** on the last-year mean of the 6 m / 25-borehole case at
20 years, and **−0.11 K** at 30 m spacing where the boreholes barely interact.

The size of the gap being closed was estimated by comparison with g-function
calculations; see the caveat below on what that comparison does and does not
establish.

The investigation that established this lives in `../mift_single_segment/`; this
folder is the implementation.

## On the g-function comparisons used throughout this folder

The numbers here are measured against **g-function calculations (pygfunction)**.
Those are an INDEPENDENT REFERENCE, not ground truth, and earlier drafts of this
document overstated their status by calling MIFT "the physics". Correcting that:

g-functions carry their own idealisations:

* the boundary condition is itself a model -- UBWT forces every borehole wall to
  the same temperature, MIFT forces one shared inlet fluid temperature and equal
  flow to every borehole. Neither is what a real header does exactly.
* pure conduction: **no groundwater advection**, which optigeos does model.
* piecewise-constant segments, homogeneous semi-infinite ground, constant
  properties, constant borehole resistance.

optigeos' moving finite line source makes different trade-offs -- it carries
advection and integrates the depth analytically rather than discretising it.

What the comparison legitimately establishes is the SIZE and SIGN of the gap
between a uniform-flux assumption and one that allows redistribution, and that
two independent implementations agree on it. It is not a mandate to reproduce a
g-function's answer, and percentages like "recovers 83-90 %" should be read as
"of the gap measured against that particular reference model", not "of the true
error".

## What is kept, what changes

**Kept.** The vertical resolution of the borehole wall temperature. `_V_kernel`
remains the analytic depth integral of `T_s(z,t)` against the BHE axial Green's
function (Diersch Eq. 112). Also kept: `psi(L)`, `Psi_ground`, `Psi_fluid`, the
analytical BHE solution, the celsius conversion, and the single FFT convolution.

**Changed.** Only the *source*: piecewise constant over `n_seg` depth segments
instead of constant. The single kernel `V` becomes one kernel `V_s` per source
segment.

**The convolutions are optigeos' own, untouched.** `_Psi_field` mirrors
`_Psi_self` and `_Psi_inter` line for line — hourly self term, the inter term
lumped into `hrs_block` monthly blocks, convolved coarse and interpolated back.
Only the *content* of the two kernels differs. With a uniform profile they are
the same arrays optigeos builds, so present behaviour is reproduced to 0.000 K.

`src/FLS_classes.py` is **not modified**. `BHEFieldSolverAxial` subclasses
`BHEFieldSolver` and overrides the ground term only.

## Scope: fixed layout only

The profile depends on the layout, on `L` and on time. It is solved once for the
geometry given to the constructor. Two guards enforce this:

* `calculate_avg_outlet_fluid` raises if called with a different `L` or positions.
* `calculate_avg_outlet_fluid_jacobian`, `..._with_grad(grad=True)` and
  `calculate_DeltaT_soil_temperature` raise `NotImplementedError` rather than
  return derivatives that ignore the profile's dependence on geometry. Dropping
  this class into `OptimizationManager` fails loudly instead of silently
  converging on a stale profile.

## Files

| file | role |
|---|---|
| `axial_kernel.py` | `AxialFieldKernel` — builds `Z[s,s']` and `V_s`, aggregates the layout through optigeos' own `C(τ)`, time-integrates, solves the depth profile, returns `G(t)`. Also `segment_ratios_graded`. |
| `FLS_classes_axial.py` | `BHEFieldSolverAxial` — the solver subclass |
| `test_axial_kernel.py` | acceptance tests |
| `run_simulation_axial.py` | runs the 6 m case both ways and writes the comparison |

## The model

For a unit total field load, per depth level `s`:

```
T_s(t)  = sum_s' (GA[s,s'] * dq_s')(t)     wall temperature at level s
T_s(t)  = T(t)  for all s                  uniform wall temperature in depth
sum_s q_s H_s Nb = 1                       energy conservation

GA[s,s'](t) = int_0^t pref * D(tau) * C(tau) * Z[s,s'](tau) dtau
C(tau)      = R(r_b,tau) + R_sum_neighbors(tau)      <- the layout, per optigeos
```

`GA` does **not** factor into (distance) × (depth), even though the integrand
does at each instant: both factors depend on `tau`, and that is exactly what
carries the layout dependence into the profile. Physically, near boreholes
contribute at early `tau` where `Z` is sharply peaked, distant ones only at late
`tau` where it has smeared — so the layout selects which times dominate.

The output uses the fluid-weighted kernel rather than the wall-temperature one:

```
GV_s(t) = int_0^t pref * D(tau) * C(tau) * V_s(tau) dtau
V_s(t)  = int_0^L Z(z; d_s, H_s, t) w(z) dz
w(z)    = [f4(L-z) + f5(L-z)] / (f3(L) - f2(L))     Diersch Eq. (112)
```

## Verification

Run `python axial_flux_profile/test_axial_kernel.py`:

```
1. uniform profile reproduces optigeos' field response
   max relative error = 1.65e-03        (6.5e-05 at 20 yr)          PASS
2. solved depth profile at 20 yr vs pygfunction reference
   axial_kernel  0.141 0.138 0.134 0.200 0.194 0.093 0.058 0.041
   reference     0.138 0.135 0.131 0.202 0.201 0.094 0.058 0.040
   max abs deviation = 0.0066                                       PASS
3. layout dependence
   isolated      0.042 0.061 0.127 0.287 0.284 0.119 0.052 0.027
   5x5 @  6 m    0.141 0.138 0.134 0.200 0.194 0.093 0.058 0.041
   5x5 @ 30 m    0.050 0.071 0.138 0.275 0.265 0.118 0.054 0.029
   spread 0.0995, isolated deviation from reference 0.0004          PASS
```

Test 1 is the regression guarantee: `V(L,t) = sum_s V_s(L,t)` exactly (verified
separately to 3e-15 in `../mift_single_segment/test_V_additivity.py`), so a
uniform profile reproduces present behaviour. The residual 1.65e-3 is quadrature
in the reconstruction, not physics, and falls to 6.5e-5 by 20 years.

Test 3's isolated case matching an independent pygfunction computation to 0.0004
is the strongest evidence the physics is right.

## Isolating the axial effect

Comparing against the standard solver could mix the axial profile with
implementation differences, so `test_peak_decomposition.py` runs the axial
machinery with `uniform_profile=True` to separate them:

```
30 m:  optigeos  33.69 peak / 20.57 mean last yr
       UNIFORM   33.69 / 20.57      (a) implementation  +0.00 / +0.00  max|d| 0.00
       PROFILE   33.58 / 20.46      (b) AXIAL PROFILE   -0.11 / -0.11

 6 m:  optigeos  45.05 / 32.20
       UNIFORM   45.05 / 32.20      (a) implementation  +0.00 / +0.00  max|d| 0.00
       PROFILE   42.38 / 29.54      (b) AXIAL PROFILE   -2.67 / -2.65
```

**(a) is exactly zero on both fields**, so the axial profile is the only
difference from optigeos and (b) is uncontaminated. Getting there required three
corrections, each of which had been an unrequested change on my part:

* the convolution was switched back to optigeos' own form -- the load `q_prime`
  itself against the field kernel, not load *increments* against a step
  response, which is a different arrangement of the same sum and does not
  isolate the profile;

  (Since then the DISCRETISATION of that convolution has changed for every
  variant alike -- each step of the kernel is integrated exactly rather than
  sampled, Section 8 of `optigeos_axial_profile-2.pdf`. The (a) column above is
  still exactly zero, because the baseline and the axial path are discretised
  the same way; the numbers themselves shift by ~0.6 K at the peak. See
  `optigeos_v2/step_kernel.py`.)
* the per-segment kernels are normalised so `sum_s V_s` matches optigeos'
  closed-form `_V_kernel` exactly, cancelling the quadrature error in rebuilding
  them;
* the inter-borehole term is lumped into monthly blocks exactly as `_Psi_inter`
  does, rather than being merged into one hourly kernel.

**The axial profile lowers the temperature in every case**, which is the expected
direction.

## Notes

* `n_seg = 8` graded is the recommended default: graded 6–8 reach the accuracy of
  12+ uniform segments, because the axial gradient is steepest at the ends.
  `segment_ratios_graded` reproduces pygfunction's construction to 1e-16 without
  taking a pygfunction dependency into optigeos.
* Groundwater advection is preserved — `C(τ)` is built from optigeos' own
  `_radial_kernel`, `_decay_kernel` and the directional `S_ij` factor.
* Building the kernel costs a few tens of seconds per geometry (dominated by the
  quadrature for `Z[s,s'](τ)` on the fine time grid). It is a one-time precompute;
  the hourly loop is unchanged.
