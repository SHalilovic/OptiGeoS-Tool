# Coupled axial + lateral flux (variant 2)

Variant 1 (`../coupled_axial_flux/`) lets the flux vary with **depth** but gives
every borehole the same profile — a mean-field assumption laterally. Here that is
dropped: `q_{k,s}` is free per borehole `k` **and** per depth segment `s`.

Both redistribution mechanisms then fall out of one coupling, with nothing
imposed on the wall temperature:

```
ground     theta_{k,s}(t) = FLS response to the whole field's flux history
borehole   phi_i,k, phi_o,k from Diersch Eq. (107), per borehole
coupling   q'_{k,s} = [phi_i,k(z_s) + phi_o,k(z_s) - 2 theta_{k,s}] / R^Delta
header     phi_in shared by every borehole
```

The header is what couples the boreholes: they all see one inlet temperature but
take different load shares.

## The linear system

Unknowns: `q_{k,s}` for `k = 1..Nb`, `s = 1..n`, plus the shared inlet `phi_in` —
**`Nb*n + 1`**, i.e. 201 for 25 boreholes and 8 segments (variant 1 had 9).

```
[ R^Delta I - (I_Nb ⊗ M) Gd ] q  -  (1_Nb ⊗ uv) phi_in
                                 =  (I_Nb ⊗ M)(T_hist - Gd q_prev)
sum_{k,s} q_{k,s} H_s = q_total
```

`M`, `u`, `v`, `a_in`, `b` are exactly variant 1's and identical for every
borehole — `_build_bhe_operators` is reused unchanged. Only the ground operator
gains the lateral index:

```
G_{(k,s),(k',s')}(t) = S_{kk'} ∫_0^t pref D(tau) R(d_{kk'},tau) Z[s,s'](tau) dtau
```

with `d_{kk} = r_b`, `S_{kk} = 1`. At each instant that is a Kronecker product of
a radial and a depth matrix; the `tau`-integral is not, which is what makes the
result layout-dependent.

### Keeping it affordable

Stored naively the operator is 200×200 at each of 1830 marching lags — 585 MB.
Instead one cumulative block is built per **distinct pair distance** (~18 for a
5×5 grid versus 625 pairs) and expanded by fancy indexing at each lag: ~17 MB.
A `RuntimeWarning` fires if the distinct-distance count grows large, which is the
failure mode for irregular layouts; `dist_tol` coarsens the grouping if needed.

## Verification

`python coupled_axial_lateral/test_coupled_2d.py`

```
1. energy balance: max |sum q_ks H_s - 1| = 8.88e-16                    PASS
2. per-borehole load at 20 yr (uniform would be 0.0400 each)
   min 0.0231  max 0.0580  spread/mean = 0.873                          PASS
3. correlation(distance from centre, load) = +0.959
   centre-most 0.0231   edge-most 0.0580                                PASS
4. far-apart field (300 m):
   lateral spread 7.49e-15
   field response vs variant 1: max rel diff 0.001%                     PASS
```

**Check 3** is the physically informative one. The centre borehole ends up
carrying `0.0231` against the edge borehole's `0.0580` — a factor 2.5 — with
correlation `+0.959` against distance from the field centre. Nothing in the
formulation puts that there: the centre sits in the hottest ground, so under a
shared inlet temperature it can transfer least and sheds load outward. This is
the mechanism an earlier g-function sweep attributed roughly 20 % of the
boundary-condition effect to, now arising from optigeos' own operators rather
than being imported.

**Check 4** is the strong regression. At 300 m the lateral coupling vanishes to
`7e-15` and the field response collapses onto variant 1 to `0.001 %` — a limit
where the answer is known independently, so it validates the 201-unknown
machinery against the already-verified 9-unknown case.

### A bug check 4 caught

Variant 1 keeps two forms of each output kernel: the **cumulative** `GV` for the
step response and the **integrand** `gV` for the impulse response. Variant 2
initially built only the integrands and used them for both, so `G` decayed like
`1/t` instead of growing (`6.9e-16` against variant 1's `8.8e-6`). The load solve
was never affected — at 300 m the profiles already matched variant 1 to all
printed digits and the per-borehole totals were uniform at `0.11111`, which
localised the fault to the output path immediately. An external comparison would
have shown "disagreement" without saying where.

## Files

| file | role |
|---|---|
| `coupled_kernel_2d.py` | `CoupledFieldKernel2D` — ground operator, marching, output kernels |
| `FLS_classes_coupled_2d.py` | `BHEFieldSolverCoupled2D` — swaps the kernel, inherits the rest |
| `test_coupled_2d.py` | the four checks above |
| `run_comparison_2d.py` | uniform / imposed / coupled-1D / coupled-2D / GHEtool, 6 m and 30 m |

`src/FLS_classes.py`, `../axial_flux_profile/` and `../coupled_axial_flux/` are
unmodified.

## Scope and caveats

* **Fixed layout only**, as for both parents: the profile is solved for the
  geometry given to the constructor, `calculate_avg_outlet_fluid` raises on a
  different `L` or positions, and the gradient methods raise
  `NotImplementedError`. Simulation, not optimisation.
* **Externally unvalidated.** The formulation is internally consistent and
  reduces correctly in the far-field limit, but there is no independent
  implementation of *this* closure to check it against — MIFT-style g-functions
  still impose equal flow and discretise the depth rather than integrating it
  analytically. Confirming it would need a 3D FEM reference or measured data.
* **GHEtool is a reference, not a target.** It imposes uniform borehole wall
  temperature, the same idealisation the `imposed` variant borrows, so agreement
  with it flatters that variant and has no particular reason to hold for the
  coupled ones. See `../comparison_6m/README.md`.
* The output still assumes **equal flow to every borehole**, which is what makes
  one shared `phi_in` the right closure. Unequal flow would need the header
  hydraulics as well.
