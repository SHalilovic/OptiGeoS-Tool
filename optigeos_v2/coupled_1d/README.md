# Self-consistent axial flux profile (variant 1)

`../axial_flux_profile/` obtains the depth profile by **imposing** a uniform
borehole wall temperature, then feeds the result into a model that resolves
`T_s(z)` properly. Those are two different assumptions, and importing the answer
from one into the other is inconsistent — it is the same borrowed-idealisation
problem as taking a boundary condition from a g-function calculation.

Here nothing is imposed on `T_s`. The flux follows from the coupling optigeos
already contains between the wall temperature and the fluid, so `T_s(z)` is an
**output** that varies with depth — which is what the rest of the model assumes.

**Variant 1**: `q` varies with `z`, every borehole carries the same profile
(mean-field laterally). Variant 2 (`q` varying with `z` *and* borehole) uses the
same construction with the index widened, and is not implemented here.

## The formulation

```
ground side    theta(z,t) = FLS response to the flux history        (the G matrix)
borehole side  phi_i, phi_o from Diersch Eq. (107), i.e. f1..f5     (BHEAnalyticalSolution)
coupling       q'(z) = [phi_i(z) + phi_o(z) - 2 theta(z)] / R^Delta
```

in **depression variables** (`theta = T_undisturbed − T_wall`, positive for
extraction — optigeos' own sign convention). Eq. (107) is linear and homogeneous,
so it holds unchanged in those variables. The heat flowing *into* the fluid is
`(phi_i − theta)/R^Delta`: when extracting, the fluid is colder than the wall,
`phi_i > theta`, and `q' > 0`.

Getting that sign wrong is easy and the symptom is unmistakable — the top segment
runs away (22.7x uniform instead of 4.7x), the wall-temperature spread inflates
to 2.05, and the field response swings by 1000 % at early times.

### The linear system

Unknowns at each time level: `q_1..q_n` (specific load per segment, W/m) and the
inlet depression `phi_in`. With `theta` eliminated via
`theta = T_hist + Gd (q − q_prev)`:

```
[ R^Delta I − M Gd ] q  −  (u + a_in v) phi_in  =  M (T_hist − Gd q_prev)
N_b H^T q                                        =  q_total

M     = v b^T + (A4 − A5) − 2 I
a_in  = (f1(L)+f2(L)) / (f3(L)−f2(L))
b     = (A4+A5)[L,:] / (f3(L)−f2(L))
u_s   = f1(z_s) − f2(z_s),   v_s = f2(z_s) + f3(z_s)
A4[s,s'] = int over segment s' of f4(z_s − x) dx   (zero where x > z_s)
```

`(n+1) x (n+1)`, the same size as the imposed-uniform version. `T_out` follows
from Eq. (112) and is not an independent unknown.

## What is shared with the imposed-uniform variant

Everything except the profile solve. `CoupledAxialFieldKernel` subclasses
`AxialFieldKernel` and overrides `step_response` only, so the output kernel, the
`V_s`, the graded segmentation, and optigeos' convolutions — hourly self term,
monthly-lumped inter term, same kernel discretisation (`conv_kernel`, Section 8)
— are the *same code*. A comparison between the two therefore isolates the
closure and nothing else.

`src/FLS_classes.py` and `../axial_flux_profile/` are unmodified.

## Verification

`python coupled_axial_flux/test_coupled_kernel.py`

```
1. energy balance: max |sum_s phi_s - 1| = 2.22e-16                        PASS

2. outlet depression: borehole side (Eq. 112) vs ground side
   psi(L) = 64.9979,  Psi_fluid per unit load = 6.1600e-05
      t [yr]      Eq.(112)   psi*G+Psi_f   rel diff
        0.93  2.812743e-04  2.812458e-04   1.01e-04
       20.00  7.745861e-04  7.744491e-04   1.77e-04                        PASS

3. wall temperature along depth, 20 yr (normalised, should NOT be uniform)
   0.721 0.926 1.049 1.091 1.094 1.080 1.045 0.993   spread/mean 0.373     PASS

4. coupled vs imposed-uniform profile at 20 yr (relative specific load)
   coupled   4.714  2.502  1.177  0.723  0.698  0.841  1.221  1.782
   imposed   7.074  2.785  1.084  0.652  0.634  0.753  1.171  2.037
   field response: max relative difference 5.583 %
```

Test 2 is the one that matters. `phi_out` computed from the **borehole side**
(Eq. 112, through `f1..f5`) agrees with the **ground side**
(`psi(L)·G + Psi_fluid`, through the `V_s` kernels) to **1.8e-4**. Those are
different operators over different discretisations, so the agreement is evidence
the closure is coherent rather than a tautology. Note the two are *not* the same
quantity — `G` is the pre-`psi` field signal — and comparing them directly
without optigeos' own decomposition gives a spurious 99 % disagreement.

Test 3 confirms the point of the exercise: `T_s` varies 37 % along the depth
instead of being forced flat.

## What the closure changes

The self-consistent profile is **less extreme at the ends** — top segment 4.71
versus 7.07 relative load. That is the expected direction: the imposed-uniform
condition forces the top to work hard enough to hold the wall at the same
temperature as the rest of the borehole, whereas the coupling only requires it to
satisfy the local fluid–wall balance. The field response differs by **5.6 % at
20 years**, so the shortcut was in the right region but not negligible.

## Files

| file | role |
|---|---|
| `coupled_kernel.py` | `CoupledAxialFieldKernel` — the coupled profile solve |
| `FLS_classes_coupled.py` | `BHEFieldSolverCoupled` — swaps the kernel, inherits the rest |
| `test_coupled_kernel.py` | the four checks above |
| `run_comparison_coupled.py` | uniform / imposed / coupled / GHEtool on 6 m and 30 m |

## Scope

Fixed layout only, as for the parent class: the profile is solved for the
geometry given to the constructor, `calculate_avg_outlet_fluid` raises if called
with a different `L` or positions, and the gradient methods raise
`NotImplementedError`. This is for simulation, not optimisation.

GHEtool appears in the comparison as an independent reference with its own
idealisations, not as ground truth — see `../comparison_6m/README.md`.
