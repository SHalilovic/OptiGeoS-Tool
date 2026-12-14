# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np
import matplotlib.pyplot as plt
from functools import lru_cache
from scipy.optimize import minimize
from pint import UnitRegistry

from scipy.spatial.distance import pdist, squareform
from scipy.signal import fftconvolve
from scipy.special import erfcx, erf
from scipy.spatial.distance import cdist
from scipy.interpolate import interp1d
from math import factorial

# ---------------------------------------------------------------------------
# CHANGED (phi_2 cancellation, Psi_ground): phi_1(z) = (e^z - 1)/z is cancellation-
# free as expm1(z)/z, but phi_2(z) = (e^z - 1 - z)/z^2 was evaluated as
# (expm1(z) - z)/z^2, whose numerator ~ z^2/2 subtracts two nearly equal numbers:
# relative error ~ 2*eps/|z| (1e-14 at |z| = 0.1, 1e-8 at 1e-6, 100 % below 1e-12),
# and 0/0 = NaN at z = 0 for both. z = M_l L, so it is small for short boreholes or
# very high flow. Below PHI_TAYLOR_THRESHOLD both are now the Taylor series
# phi_k(z) = sum_j z^j/(j+k)!, PHI_TAYLOR_TERMS terms (truncation < 1e-19 at the
# threshold); above it the closed forms, where the cancellation costs < 1 digit.
# Measured against a 120-digit reference: max relative error < 4e-16 (~2 eps, the
# floor of expm1 itself) over 1e-20 <= |z| <= 32, phi(0) = (1, 1/2). A threshold of
# 1/2 leaves a 5.5e-16 hump just above the switch, hence 1. See
# `tests/test_phi_functions.py`.
# ---------------------------------------------------------------------------
PHI_TAYLOR_THRESHOLD = 1.0
PHI_TAYLOR_TERMS = 20
_PHI1_COEF = tuple(1.0 / factorial(j + 1) for j in range(PHI_TAYLOR_TERMS))
_PHI2_COEF = tuple(1.0 / factorial(j + 2) for j in range(PHI_TAYLOR_TERMS))

# ---------------------------------------------------------------------------
# CHANGED (BHE thermal-resistance audit): the borehole thermal resistances of
# the TRCM are now obtained from the MULTIPOLE METHOD instead of the Bauer
# et al. (2011) shape-factor correlations used by Diersch et al. (2011).
# See the block comment above BHE_1U for the rationale and the references.
# ---------------------------------------------------------------------------
from .bhe_resistances import trcm_params_1U, trcm_params_2U

# ---------------------------------------------------------------------------
# CHANGED (Section 8 of axial_imposed/optigeos_axial_profile-2.pdf): the ground
# convolutions no longer SAMPLE the impulse response at the lags and multiply
# by the step -- Eq. (24), a right-endpoint Riemann sum that misses the kernel's
# maximum at t* = r_b^2/4a = 1519 s inside the first hourly step and under-
# counts by 1.7-11 % at short lag, ~3 % on design timescales. Hourly demand is
# piecewise constant, so each step is integrated exactly instead, Eq. (26).
# Same load, same one FFT, same monthly lumping: only the kernel array changes.
# See `optigeos_v2/step_kernel.py`.
# ---------------------------------------------------------------------------
from ..step_kernel import block_steps, step_kernel, step_kernel_weights

# planning tool (the soil and flow batch): the undisturbed ground temperature of
# a layered subsurface, T_g(z) = T0 + q_GEO int_0^z dz'/lambda(z'), read from the
# flat key "geothermal_profile" (rows [bottom_m, q_GEO/lambda_i]); see
# `optigeos_v2/ground_profile.py`.  Without the key (or with one gradient) the
# linear T0 + g z of before is used, bit for bit.
from ..ground_profile import ground_moments, ground_temperature, parse_profile

# planning tool (T3): cooperative cancel points (`optigeos_v2/cancel.py`): one
# check per block of radii and per chunk of map points; inert outside a scope.
from .. import cancel

# ---------------------------------------------------------------------------
# planning tool (batch P1; PE-02, V-26, NF-EN-01): OVERFLOW-FREE ADVECTION.
# The moving line source multiplied D(t) = exp(-|v|^2 t/4a), the direction
# factor 2cosh(v.d/2a) (pairs) or exp(v.d/2a) (sensors, map points) and
# R(r, t) = exp(-r^2/4at)/t separately; the direction factor overflowed for
# |v.d|/2a > 709.78 and inf * 0 gave NaN (maps, boundary readings, the
# reference solver). `optigeos_v2.advection` gives the same products in one
# exponential each (exact identities): the pair sum (`_R_sum_neighbors`, now
# with the decay inside), its position derivative (`_DPsi_inter`), and the
# sensor / map term exp(v.d/2a) R D = shift_factor (<= 1) times
# exp(-(r - |v| t)^2/4at)/t (`calculate_DeltaT_soil_temperature`,
# `_radial_soil_response` + `map_field`). `_decay_kernel` is not applied again
# where the decay is inside. The soil maps now interpolate the scaled radial
# table, which is smooth in r at every v (NF-EN-01: the former table times
# exp(v.d/2a) amplified the interpolation error to 0.57 K at 3e-6 m/s).
# ---------------------------------------------------------------------------
from .. import advection

# planning tool (2026-11-14): the radial lookup of the soil maps
# (`calculate_DeltaT_soil_temperature_on_meshgrid` here and in
# `soil_map_axial.AxialSoilMapMixin`). Smallest radius [m] of the table: nearer
# distances read the value there (the quadrature grid of `step_kernel` is
# resolved for d >= r_b, see its docstring).
MAP_R_MIN = 0.05
# Memory of one block of the radial factor (radii x quadrature nodes; batch P1:
# pref exp(-(r - |v| tau)^2/4 alpha tau)/tau, the decay inside).
MAP_BLOCK_BYTES = 32 * 2**20
# radii="exact": at most this many distinct distances are evaluated one by one
# (about 2.5 ms each at 10 years hourly); with more (many sensors x many
# boreholes) the response is tabulated at this many radii log-spaced over the
# points' own distances and read by linear interpolation -- within about 1e-5 K
# of exact (400 radii over the whole map: about 1e-3 K), at a bounded cost.
EXACT_MAX_RADII = 4000


def map_radii(dist, mesh_xy, pos, n_rad_bins, radii=None):
    """
    `(r, inv)`: the radii at which a soil map evaluates its radial response.

    radii=None: `n_rad_bins` radii log-spaced from MAP_R_MIN to
    2*max|point| + max|borehole| (at least every distance of `dist`), read by
    linear interpolation in r; `inv` is None.
    radii="exact": every distinct distance of `dist` (rounded to 1e-9 m;
    below MAP_R_MIN the value at MAP_R_MIN, as the table reads it), and `inv`
    (shape of `dist`) the index of each distance among them: no interpolation.
    With more than EXACT_MAX_RADII distinct distances: EXACT_MAX_RADII radii
    log-spaced over the points' own distances, read by linear interpolation
    (`inv` None; see EXACT_MAX_RADII).
    """
    if radii is None:
        max_dist_est = np.max(np.abs(mesh_xy)) * 2 + np.max(np.abs(pos))
        return (np.logspace(np.log10(MAP_R_MIN), np.log10(max_dist_est), n_rad_bins),
                None)
    if isinstance(radii, str) and radii == "exact":
        r, inv = np.unique(np.round(dist, 9), return_inverse=True)
        r = np.maximum(r, MAP_R_MIN)
        if r.size > EXACT_MAX_RADII:
            grid = np.logspace(np.log10(r[0]), np.log10(r[-1]), EXACT_MAX_RADII)
            # the ends exactly: no distance beyond the table (read as 0 there)
            grid[0], grid[-1] = r[0], max(r[-1], float(np.max(dist)))
            return grid, None
        return r, inv.reshape(np.shape(dist))
    raise ValueError(f"radii must be None or 'exact', got {radii!r}")


# planning tool (T3): the soil maps form their point x borehole arrays
# (differences, distances, advection factors, readings) per chunk of points, so
# their memory no longer grows with points x boreholes (200 000 points x 25
# boreholes: 255 -> 120 MB; 20 000 x 1 000: about 1 GB -> 60 MB).  One
# (points, boreholes) float array of a chunk holds at most this many bytes.
# Every number is the one of the whole-map form, bit for bit (each point's
# reading is its own row: the same operations, the same order).
MAP_PAIR_BYTES = 8 * 2**20


def map_point_chunks(n_points, n_boreholes):
    """Slices of at most max(1, MAP_PAIR_BYTES // (8 n_boreholes)) points
    covering ``range(n_points)`` (planning tool, T3)."""
    step = max(1, int(MAP_PAIR_BYTES // (8 * max(int(n_boreholes), 1))))
    return [slice(a, min(a + step, int(n_points))) for a in range(0, int(n_points), step)]


def map_radii_chunked(mesh_xy, pos, n_rad_bins, radii, chunks):
    """
    `(r, exact)`: `map_radii` without the whole point x borehole distance matrix
    (planning tool, T3).

    radii=None: the `n_rad_bins` log-spaced radii of `map_radii`; `exact` None.
    radii="exact": the distinct distances (rounded to 1e-9 m), gathered chunk by
    chunk with `np.union1d`, as `r` (below MAP_R_MIN the value there) and as
    `exact` (sorted, unclamped): a distance d reads the index
    ``np.searchsorted(exact, np.round(d, 9))``, which is `np.unique`'s inverse.
    Once more than EXACT_MAX_RADII distinct distances are seen only the smallest
    and largest are kept: the same log-spaced grid as `map_radii` (`exact` None).
    """
    if radii is None:
        return map_radii(None, mesh_xy, pos, n_rad_bins, None)[0], None
    if not (isinstance(radii, str) and radii == "exact"):
        raise ValueError(f"radii must be None or 'exact', got {radii!r}")
    uniq = np.zeros(0)
    over = False
    lo, hi, dmax = np.inf, -np.inf, -np.inf
    for c in chunks:
        cancel.check()
        d = np.linalg.norm(mesh_xy[c][:, np.newaxis, :] - pos[np.newaxis, :, :], axis=2)
        rd = np.round(d, 9)
        dmax = max(dmax, float(d.max()))
        if not over:
            uniq = np.union1d(uniq, rd)
            if uniq.size > EXACT_MAX_RADII:
                over = True
                lo, hi = float(uniq[0]), float(uniq[-1])
                uniq = None
        else:
            lo, hi = min(lo, float(rd.min())), max(hi, float(rd.max()))
    if not over:
        return np.maximum(uniq, MAP_R_MIN), uniq
    r0, r1 = max(lo, MAP_R_MIN), max(hi, MAP_R_MIN)
    grid = np.logspace(np.log10(r0), np.log10(r1), EXACT_MAX_RADII)
    # the ends exactly: no distance beyond the table (read as 0 there)
    grid[0], grid[-1] = r0, max(r1, dmax)
    return grid, None


def map_field(mesh_xy, pos, v, alpha, chunks, read):
    """
    sum_k read(dist)[e, k] * S_ek for every point e, chunk by chunk (planning
    tool, T3): dist[e, k] = |x_e - p_k| -- the map's last step, as the
    whole-map form computed it.  `read(dist)` gives the radial reading of a
    chunk's (points, boreholes) distances.

    planning tool (batch P1; V-26, NF-EN-01): S_ek is the shift factor
    exp((<x_e - p_k, v> - |v| r_ek) / (2 alpha)) <= 1 (`advection.shift_factor`),
    r_ek = max(dist, MAP_R_MIN) the radius the table reads; `read` must give
    the SCALED radial table, sum_l pref exp(-(r - |v| tau_l)^2/4 alpha tau_l)/
    tau_l zeta_l (`BHEFieldSolver._radial_soil_response`).  The product is the
    former exp(<x_e - p_k, v>/2 alpha) * table(r) without its overflow (the
    former S was inf beyond |v.d|/2 alpha = 709.78), and the interpolated table
    is smooth in r at every v.
    """
    v = np.asarray(v, dtype=float)
    out = np.empty(len(mesh_xy))
    for c in chunks:
        cancel.check()
        diff = mesh_xy[c][:, np.newaxis, :] - pos[np.newaxis, :, :]
        dist = np.linalg.norm(diff, axis=2)
        S = advection.shift_factor(diff, np.maximum(dist, MAP_R_MIN), v, alpha)
        del diff
        out[c] = np.sum(read(dist) * S, axis=1)
    return out

#####


class ThermalPhysics:
    """Core physics for dimensionless numbers as defined in Section 5.1.1 (Eq 32-34)"""
    
    @staticmethod
    def get_reynolds(rho, velocity, diameter, viscosity):
        return (rho * velocity * diameter / viscosity) #.magnitude

    @staticmethod
    def get_prandtl(viscosity, specific_heat, thermal_cond_fluid):
        return (viscosity * specific_heat / thermal_cond_fluid) #.magnitude

    @staticmethod
    def get_nusselt(re, pr, d_inner, length):
        """Implementation of Equation (32) for laminar, turbulent, and transition flow."""
        if re < 2300:
            return 4.364  # Laminar

        gamma = (re - 2300) / (10**4 - 2300)
        gamma = np.clip(gamma, 0, 1)

        def nu_turb(re_val, xi_val):
            # Eq 32 - second part
            return ((xi_val/8) * re_val * pr) / (1 + 12.7 * np.sqrt(xi_val/8) * (pr**(2/3) - 1)) * (1 + (d_inner/length)**(2/3))

        if re >= 10**4:
            xi = (1.8 * np.log10(re) - 1.5)**-2
            return nu_turb(re, xi)
        else:
            # Transition range.
            # CHANGED: the transition branch of Eq. (32) evaluates the turbulent
            # expression AT Re = 1e4, where xi = (1.8*log10(1e4) - 1.5)^-2 =
            # 0.0308 (the paper writes 0.0308 out explicitly). The previous code
            # passed Re = 1e4 but kept xi at the ACTUAL Re, so the blend did not
            # match the published correlation and was discontinuous at Re = 1e4.
            return (1 - gamma) * 4.364 + gamma * nu_turb(10**4, 0.0308)

    @staticmethod
    def get_nusselt_annulus(re, pr, d_ratio, d_h, length):
        """
        ADDED: Nusselt number for the ANNULAR channel of a coaxial BHE,
        Diersch et al. (2011) Eq. (62) [CXA] / Eq. (77) [CXC].

        d_ratio : (outer diameter of the inner pipe) / (inner diameter of the
                  outer pipe) -- the annulus diameter ratio
        d_h     : hydraulic diameter of the annulus
        """
        a = d_ratio
        # laminar, heat transfer at both annulus walls
        nu_lam = 3.66 + (4 - 0.102 / (a + 0.02)) * a**0.04
        # annulus correction factor for the turbulent branch
        f_ann = (0.86 * a**0.84 + 1 - 0.14 * a**0.6) / (1 + a)

        def nu_turb(re_val, xi_val):
            return ((xi_val/8) * re_val * pr) / (1 + 12.7 * np.sqrt(xi_val/8) * (pr**(2/3) - 1)) \
                   * (1 + (d_h/length)**(2/3)) * f_ann

        if re < 2300:
            return nu_lam
        if re >= 10**4:
            xi = (1.8 * np.log10(re) - 1.5)**-2
            return nu_turb(re, xi)
        gamma = np.clip((re - 2300) / (10**4 - 2300), 0, 1)
        return (1 - gamma) * nu_lam + gamma * nu_turb(10**4, 0.0308)

class BHEBase:
    def __init__(self, fluid_params, bhe_params, L):
        self.f = fluid_params
        self.b = bhe_params

        self.rho = self.f['density_fluid']
        self.mu =self.f['viscosity_fluid']
        self.cp = self.f['specific_heat_capacity_fluid']
        self.lam_f =self.f['thermal_conductivity_fluid']
        self.lam_g = self.b['conductivity_grout']
        self.lam_p = self.b['thermal_conductivity_walls_in']
        self.Q = self.f['flow_rate_fluid'] / self.rho
        self.D = self.b['borehole_diameter']

        self.L = L #* self.b['borehole_diameter'].units # Ensure L has correct units for calculations

    def calc_r_adv(self, velocity, d_inner):
        re = ThermalPhysics.get_reynolds(self.rho, velocity, d_inner, self.mu)
        pr = ThermalPhysics.get_prandtl(self.mu, self.cp, self.lam_f)
        nu = ThermalPhysics.get_nusselt(re, pr, d_inner, self.L)
        return 1 / (nu * self.lam_f * np.pi)

    def calc_r_con_a(self, r_out, r_in):
        return np.log(r_out / r_in) / (2 * np.pi * self.lam_p)

    # CHANGED: added. The multipole method needs the SOIL conductivity, which the
    # Bauer shape-factor correlations ignored (they depend on lambda_grout only).
    # `bhe_params` is the flattened parameter dict, so the soil block is present.
    def get_lam_soil(self):
        try:
            return self.b['thermal_conductivity_soil']
        except KeyError:
            raise KeyError(
                "'thermal_conductivity_soil' is required for the multipole "
                "borehole resistances. Pass the full parameter dictionary "
                "(fluid + bhe + soil) as `bhe_params`.")


# ===========================================================================
# CHANGED -- borehole thermal resistances now come from the MULTIPOLE METHOD
# ===========================================================================
# WHAT WAS HERE BEFORE
#   R_g was evaluated from the Bauer et al. (2011) shape-factor correlations
#   reproduced as Diersch et al. (2011) Part 1, Eqs. (39) [2U] and (52) [1U],
#   and the inter-grout resistances R_gg from Eqs. (40),(41),(53).
#
# WHY IT WAS REPLACED
#   1. The correlations depend on lambda_grout only. The true resistance also
#      depends on the grout/soil contrast sigma = (k_g-k_s)/(k_g+k_s), so they
#      cannot be correct across grout/soil pairings.
#   2. Eqs. (40),(41),(53) invert a Y-Delta identity that has NO positive
#      solution over much of the practical geometry range. Both shipped
#      parameter sets land in that range: parameters_test.yaml (1U) returned
#      R_gg = -0.282 m.K/W and parameters_test_2U.yaml R_gg1 = -0.058 m.K/W.
#      A negative R_gg is not fatal on its own -- see the note below -- but
#      here it came with an Ra that was simply wrong (the legacy 2U Ra error
#      spans -86 % to +169 % over a 153-geometry sweep).
#   3. They are singular when the pipes approach the borehole wall: the
#      arcosh argument reaches 1 at r_c = r_b - r_p, giving R_g -> 0 and NaN.
#
# WHAT IS USED INSTEAD
#   `bhe_resistances.trcm_params_*` computes (Rb, Ra) with the multipole
#   method -- Claesson & Hellstrom (2011), Claesson & Javed (2019), validated
#   to the last published digit against 57 tabulated benchmark values -- and
#   then INVERTS the TRCM network to the R_fig / R_gs / R_gg it needs:
#       1U:  R_fig + R_gs = 2*Rb ;  Ra = 2*R_fig + 2/(1/R_gs + 2/R_gg)
#       2U:  R_fig + R_gs = 4*Rb ;  Ra_diag / Ra_adj likewise
#   The split of the grout content between R_fig and R_gs is set by xi, still
#   taken from Diersch Eqs. (51)/(38). xi does NOT affect the steady-state
#   resistances, only where the grout heat capacity sits, so the transient
#   behaviour the TRCM was built for is preserved.
#
# WHAT WAS DELIBERATELY *NOT* CHANGED
#   The TRCM itself. The grout topology, the grout capacities, Eqs. (113)-(120)
#   mapping to R^Delta_1 / R^Delta_12, and the whole analytical solution
#   downstream are untouched -- only the source of the resistances differs.
#
# NOTE ON NEGATIVE RESISTANCES -- these are expected, not a bug:
#   * R_gg (and R_gg2) can come out negative from the calibration. The 4-node
#     grout topology genuinely cannot represent every (Rb, Ra) pair with
#     positive elements. `trcm_params_*` checks that the grout conductance
#     matrix stays positive definite, so the network is still well-posed and
#     reproduces Rb and Ra exactly.
#   * R^Delta_12 is negative whenever Ra > 4*Rb, i.e. whenever the two channels
#     are more isolated from each other than the two fluid-to-wall paths alone
#     imply. That happens for widely spaced pipes in a poorly conducting grout.
#     The Delta network is only a reparametrisation, so this is legitimate.
#     BHEAnalyticalSolution stays well-posed: gamma^2 is proportional to
#     1/R^Delta_1 + 2/R^Delta_12, which equals 2/Ra_delta > 0 for any physical
#     Ra, so gamma is always real and delta stays positive.
#
# NOTE ON Eq. (39)/(52): optigeos MULTIPLIES the arcosh term by the correction
#   polynomial. That matches Bauer et al. (2011) Eqs. (31)/(32), where the
#   polynomial is separated by an explicit multiplication sign. Diersch's
#   re-typesetting places it in the denominator, which is a typo -- dividing
#   makes R_g about 2.2x too small. The old optigeos code was right on this
#   point; it is noted here because the audit notes (FINDINGS.md E1) claim the
#   opposite, having been written from the Diersch typesetting alone.
# ===========================================================================

class BHE_1U(BHEBase):
    def calculate(self):
        # 1. Basic Geometry
        do = self.b['outer_diameter_pipe_in']
        di = do - 2 * self.b['pipe_wall_thickness_in']
        w = self.b['pipe_distance']

        # 2. Network Resistances
        # Unchanged: advective film (Eq. 47) and pipe wall (Eq. 49).
        vel = self.Q / (np.pi * (di/2)**2)
        r_adv = self.calc_r_adv(vel, di)
        r_con_a = self.calc_r_con_a(do/2, di/2)

        # CHANGED: R_fig / R_gs / R_gg from the multipole method instead of
        # Diersch Eqs. (50)-(55). `w` is the pipe centre-to-centre distance, so
        # the pipes sit at +/- w/2 from the borehole axis.
        p = trcm_params_1U(x_p=w/2, r_p=do/2, r_b=self.D/2,
                           k_s=self.get_lam_soil(), k_g=self.lam_g,
                           R_p=r_adv + r_con_a)
        R_fig, R_gs, R_gg = p['R_fig'], p['R_gs'], p['R_gg']

        # 3. Mapping to Analytical Resistances (Eq. 117 & 114) -- UNCHANGED
        u1 = 1/R_fig + 1/R_gs + 1/R_gg # Eq 114
        
        # Eq 117
        RD1 = R_fig + R_gs
        RD2 = RD1 # Symmetrical
        RD12 = ((u1 * R_fig * R_gg)**2 - R_fig**2) / R_gg

        # 4. Heat Transfer Coefficients (Eq. 87)
        Si, So, Sg1, Sgs = np.pi*do, np.pi*do, self.D, 0.25*np.pi*self.D
        
        return {
            "analytical": {
                "RD1": RD1, #.to_base_units(),#.magnitude,
                "RD2": RD2,#.to_base_units(),#.magnitude,
                "RD12": RD12,#.to_base_units(),#.magnitude
            },
            "coefficients": {
                "phi_fig": 1 / (R_fig * Si),#.to_base_units(),#.magnitude,
                "phi_gs":  1 / (R_gs * Sgs),#.to_base_units(),#.magnitude,
                "phi_gg":  1 / (R_gg * Sg1)#.to_base_units(),#.magnitude
            }
        }

class BHE_2U(BHEBase):
    def calculate(self):
        do = self.b['outer_diameter_pipe_in']
        di = do - 2 * self.b['pipe_wall_thickness_in']
        w = self.b['pipe_distance']
        # `pipe_distance` is the ADJACENT pipe spacing w; s = w*sqrt(2) is the
        # DIAGONAL spacing (Diersch Fig. 2), so the borehole centre -> pipe
        # centre distance is r_c = s/2. Unchanged, and confirmed against the
        # shipped parameter file (w = 53 mm annotated "s = 75 mm").
        s = w * np.sqrt(2)

        # 1. Network Resistances
        # Unchanged: advective film (Eq. 35, parallel discharge) and pipe wall.
        vel = (self.Q / 2) / (np.pi * (di/2)**2)
        r_adv = self.calc_r_adv(vel, di)
        r_con_a = self.calc_r_con_a(do/2, di/2)

        # CHANGED: R_fig / R_gs / R_gg1 / R_gg2 from the multipole method
        # instead of Diersch Eqs. (37)-(44). The calibration matches BOTH
        # multipole internal resistances (diagonal and adjacent inlets) at once,
        # so the flow configuration is selected further down, at `v`.
        p = trcm_params_2U(r_c=s/2, r_p=do/2, r_b=self.D/2,
                           k_s=self.get_lam_soil(), k_g=self.lam_g,
                           R_p=r_adv + r_con_a)
        R_fig, R_gs = p['R_fig'], p['R_gs']
        R_gg1, R_gg2 = p['R_gg1'], p['R_gg2']

        # 2. Mapping to Analytical Resistances (Eq. 118 & 116)
        # `v` is the resistance between the two grout-node GROUPS (the two
        # inlet zones vs the two outlet zones), and it is the one place where
        # the flow configuration enters:
        #   adjacent inlets -> the groups are linked by 2 diagonal + 2 adjacent
        #                      pairs, 1/v = 2/R_gg1 + 2/R_gg2. This is Eq. (116)
        #                      exactly as published, and it is what EED and
        #                      GLHEPro assume.
        #   diagonal inlets -> the two R_gg2 links sit INSIDE a group and carry
        #                      no current; the groups are linked by 4 adjacent
        #                      pairs, so v = R_gg1/4. This is the wiring drawn
        #                      in Diersch Fig. 2 and used by Eqs. (14)-(17).
        # Diersch is internally inconsistent here: the numerical TRCM (Eqs.
        # 14-17) wires the inlets diagonally, while the analytical reduction
        # (Eqs. 115/116) groups them as adjacent. Both are supported; both
        # reproduce the corresponding multipole Ra to machine precision.
        # Ra differs by ~50 % between them, so it is made explicit rather than
        # silently fixed. Default follows Eq. (116) as printed.
        flow_config = self.b.get('flow_configuration_2U', 'adjacent')
        if flow_config == 'adjacent':
            v = (R_gg1 * R_gg2) / (2 * (R_gg1 + R_gg2))   # Eq 116 as published
        elif flow_config == 'diagonal':
            v = R_gg1 / 4.0                               # Eqs. (14)-(17) wiring
        else:
            raise ValueError(
                f"flow_configuration_2U must be 'adjacent' or 'diagonal', "
                f"got {flow_config!r}")
        u2 = 2/R_fig + 2/R_gs + 1/v                  # Eq 116

        # Eq 118
        # CHANGED (transcription fix, independent of the resistance rewrite):
        # both lines below previously copied the 1U form of Eq. (117).
        #   RD1  was  `R_fig + R_gs`          -> Eq. (118) has (R_fig + R_gs)/2.
        #             A 2U channel is two pipes in parallel, so it is half the
        #             1U value; the old code overstated R^Delta_1 by exactly 2x
        #             (verified numerically against the TRCM network).
        #   RD12 was  `(R_fig**2/4)*(u2*v - 1/v)` -> Eq. (118) squares u2.
        #             With the square it is the exact 2U analogue of Eq. (117),
        #             (R_fig^2/v)*(u2^2 v^2 - 1)/4, and it round-trips back to
        #             the multipole Ra; without it, it does not.
        RD1 = (R_fig + R_gs) / 2
        RD2 = RD1
        RD12 = (R_fig**2 / 4) * (u2**2 * v - 1/v)

        # NOTE: unlike BHE_1U this returns no "coefficients" block. The 2U heat
        # transfer coefficients (Eq. 86) need the exchange surfaces Sg1 and Sg2
        # from the paper's Table 1, which is a graphic and could not be read
        # from the PDF, so they are left out rather than guessed. Nothing
        # downstream consumes them -- BHEAnalyticalSolution reads "analytical"
        # only -- so this matches the previous behaviour.
        return {
            "analytical": {
                "RD1": RD1,#.magnitude,
                "RD2": RD2,#.magnitude,
                "RD12": RD12,#.magnitude
            }
        }

# ===========================================================================
# COAXIAL (CXA / CXC)
# ===========================================================================
# NOTE ON THE MULTIPOLE METHOD: it is neither used nor needed here. The
# multipole method exists to handle pipes placed ECCENTRICALLY in the grout,
# where the borehole-wall temperature is not uniform and the grout/soil
# conductivity contrast matters. A coaxial BHE is a single CENTRED pipe, so the
# problem is radially symmetric and the grout resistance is exactly
#     R_g = ln(D / d_o) / (2 pi lambda_g)          (Diersch Eq. 69)
# with no soil-conductivity dependence. That is what Diersch already uses, so
# the grout term needed no correction -- the errors in this class were in the
# advective terms, which were simply missing.
# ===========================================================================

class _BHE_Coaxial(BHEBase):
    """
    ADDED: shared implementation of Diersch et al. (2011) Sections 5.3 / 5.4.

    Both coaxial layouts have the same two resistances; only which stream is
    the inlet differs:
      * R_ff  -- between the two fluid streams: centre-pipe film + annulus film
                 on the centre-pipe side + centre-pipe wall.  (Eqs. 56 / 71)
      * R_fg  -- from the ANNULUS to the grout node: annulus film on the
                 outer-pipe side + outer-pipe wall + R_conb.  (Eqs. 57 / 72)

    Parameter mapping (unchanged from the previous code):
      outer_diameter_pipe_in  / pipe_wall_thickness_in  -> the OUTER pipe
      outer_diameter_pipe_out / pipe_wall_thickness_out -> the CENTRE pipe
    """

    def _coaxial_resistances(self):
        do_outer = self.b['outer_diameter_pipe_in']
        di_outer = do_outer - 2 * self.b['pipe_wall_thickness_in']
        do_inner = self.b['outer_diameter_pipe_out']
        di_inner = do_inner - 2 * self.b['pipe_wall_thickness_out']

        if di_outer <= do_inner:
            raise ValueError(
                "coaxial geometry: the centre pipe (outer_diameter_pipe_out) "
                "does not fit inside the outer pipe (outer_diameter_pipe_in).")

        # --- hydraulic quantities of the annulus, Eqs. (63)-(65) ---
        d_h = di_outer - do_inner                 # hydraulic diameter, Eq. (64)
        a = do_inner / di_outer                   # annulus diameter ratio
        area_centre = np.pi * (di_inner/2)**2
        area_annulus = np.pi * ((di_outer/2)**2 - (do_inner/2)**2)

        pr = ThermalPhysics.get_prandtl(self.mu, self.cp, self.lam_f)
        # The full circuit flow passes through BOTH the centre pipe and the
        # annulus in series (same convention as BHE_1U, which sends self.Q
        # through one leg).
        re_centre = ThermalPhysics.get_reynolds(self.rho, self.Q/area_centre,
                                                di_inner, self.mu)
        re_annulus = ThermalPhysics.get_reynolds(self.rho, self.Q/area_annulus,
                                                 d_h, self.mu)

        nu_centre = ThermalPhysics.get_nusselt(re_centre, pr, di_inner, self.L)
        nu_annulus = ThermalPhysics.get_nusselt_annulus(re_annulus, pr, a,
                                                        d_h, self.L)

        # --- advective film resistances, Eqs. (58)-(60) ---
        # CHANGED: these were missing entirely. R_fig previously contained only
        # the pipe wall and R_conb, and R_ff only the centre-pipe wall, so both
        # were substantially under-predicted.
        r_adv_centre = 1.0 / (nu_centre * self.lam_f * np.pi)                                # Eq. 58
        r_adv_ann_centre_side = (1.0 / (nu_annulus * self.lam_f * np.pi)) * (d_h/do_inner)    # Eq. 59
        r_adv_ann_outer_side = (1.0 / (nu_annulus * self.lam_f * np.pi)) * (d_h/di_outer)     # Eq. 60

        # --- pipe wall resistances, Eq. (66) ---
        lam_p_outer = self.b['thermal_conductivity_walls_in']
        lam_p_inner = self.b['thermal_conductivity_walls_out']
        r_con_outer = np.log(do_outer/di_outer) / (2*np.pi*lam_p_outer)
        r_con_inner = np.log(do_inner/di_inner) / (2*np.pi*lam_p_inner)

        # --- grout, Eqs. (67)-(70): exact for a centred pipe, unchanged ---
        xCXA = np.log(np.sqrt(self.D**2 + do_outer**2) / (np.sqrt(2) * do_outer)) / np.log(self.D / do_outer)
        Rg = np.log(self.D / do_outer) / (2 * np.pi * self.lam_g)
        R_gs = (1 - xCXA) * Rg

        R_ff = r_adv_centre + r_adv_ann_centre_side + r_con_inner      # Eq. 56 / 71
        R_fg = r_adv_ann_outer_side + r_con_outer + xCXA * Rg          # Eq. 57 / 72

        return R_ff, R_fg, R_gs


class BHE_CXA(_BHE_Coaxial):
    """Coaxial with ANNULAR inlet. Diersch Eq. (119)."""

    def calculate(self):
        R_ff, R_fig, R_gs = self._coaxial_resistances()
        # Eq. (119). Section 8.3: for CXA the OUTLET (centre pipe) has no direct
        # grout coupling, so R^Delta_2 = infinity -> beta2 = 0 downstream.
        # CHANGED: RD2 was not returned at all, which raised a KeyError in
        # BHEAnalyticalSolution. Also dropped the `.to(...).magnitude` calls:
        # load_parameters() already returns plain SI floats, so those raised
        # AttributeError and made this class unusable.
        return {
            "analytical": {
                "RD1": R_fig + R_gs,
                "RD2": np.inf,
                "RD12": R_ff,
            }
        }


class BHE_CXC(_BHE_Coaxial):
    """
    ADDED: coaxial with CENTRED inlet. Diersch Eq. (120).

    Section 8.3 states R^Delta_1 = infinity for CXC (the centred INLET does not
    touch the grout) and the annulus -- here the outlet -- carries the grout
    coupling. Eq. (120) as printed labels that term R^Delta_1, which contradicts
    Section 8.3; Section 8.3 is followed here because it is the unambiguous
    statement of which channel is decoupled.
    """

    def calculate(self):
        R_ff, R_fog, R_gs = self._coaxial_resistances()
        return {
            "analytical": {
                "RD1": np.inf,
                "RD2": R_fog + R_gs,
                "RD12": R_ff,
            }
        }


#### Analytical BHE solution

def per_borehole_params(FLS_params: dict, nb=None) -> dict:
    """Copy of `FLS_params` with `flow_rate_fluid` = the mass flow through ONE borehole.

    Flow convention (planning tool, 2026-11-10): in the field parameters
    `FLS_params["flow_rate_fluid"]` is the TOTAL field flow [kg/s], shared
    equally by the `nb` boreholes (default `FLS_params["number_of_boreholes"]`).
    The borehole resistances (`BHE_*`) and the analytical BHE solution
    (`BHEAnalyticalSolution`) describe ONE borehole, so both get this copy.
    `BHEFieldSolver` keeps the total flow (`m_dot_total_times_cp`, for the
    inlet) and splits it itself for the fluid term (`m_dot_bhe_times_cp`).
    """
    nb = FLS_params["number_of_boreholes"] if nb is None else nb
    out = dict(FLS_params)
    out["flow_rate_fluid"] = FLS_params["flow_rate_fluid"] / nb
    return out


class BHEAnalyticalSolution:
    """
    Implements the analytical local BHE solution based on Eskilson and Claesson (1988)
    as described in Diersch et al. (2011), Section 8.2 (Eq. 108 & 109).
    """

    def __init__(self, FLS_params: dict, resistances: dict):
        """
        Parameters:
            FLS_params["flow_rate_fluid"]: mass flow through ONE borehole [kg/s]
                (a field's total flow divided by its borehole count, see
                `per_borehole_params`); the same flow the `resistances` were
                computed with.  beta = 1/(R^Delta m_dot c_p) is a property of
                one borehole: with the total field flow every beta came out
                N_b times too small (before 2026-11-10).
            FLS_params["specific_heat_capacity_fluid"]: c_p [J/kg/K]
            resistances: `BHE_*(...).calculate()` of that borehole
        """
        flow_rate = FLS_params["flow_rate_fluid"] # kg/s, ONE borehole
        specific_heat_capacity_fluid = FLS_params["specific_heat_capacity_fluid"] # J/kg/K = m^2/s^2/K
        C_f = flow_rate * specific_heat_capacity_fluid # W/K = kg/s * m^2/s^2/K
        # Calculate parameters from Equation (109)
        self.beta1 = 1 / (resistances["analytical"]["RD1"] * C_f) # 1 / (K*s^3/kg/m * m^2/s^2/K) = 1 / m
        self.beta2 = 1 / (resistances["analytical"]["RD2"] * C_f)
        self.beta12 = 1 / (resistances["analytical"]["RD12"] * C_f)

        self.beta = (self.beta2 - self.beta1) / 2
        
        # Eq. (109)
        self.gamma = np.sqrt(
            ((self.beta1 + self.beta2) / 2)**2 + 
            self.beta12 * (self.beta1 + self.beta2)
        )
        
        # Avoid division by zero if gamma is 0
        if self.gamma != 0:
            self.delta = (1 / self.gamma) * (self.beta12 + (self.beta1 + self.beta2) / 2)
        else:
            self.delta = 0

    def f1(self, z: np.ndarray)->np.ndarray:
        """ f1[z_] := Exp[beta*z]*(Cosh[gamma*z] - delta*Sinh[gamma*z]) """
        beta=self.beta
        gamma=self.gamma
        delta=self.delta
        return np.exp(beta * z) * (np.cosh(gamma * z) - delta * np.sinh(gamma * z))
    
    def Df1(self, z: np.ndarray)->np.ndarray:
        beta=self.beta
        gamma=self.gamma
        delta=self.delta
        return np.exp(beta * z) * ((beta - delta * gamma) * np.cosh(gamma * z) + (-beta * delta + gamma) * np.sinh(gamma * z))
    
    def DDf1(self, z):
        beta = self.beta
        delta = self.delta
        gamma = self.gamma
        return np.exp(beta*z)*((beta**2 - 2*beta*delta*gamma + gamma**2)*np.cosh(gamma*z) - (beta**2*delta - 2*beta*gamma + delta*gamma**2)*np.sinh(gamma*z))

    def f2(self, z: np.ndarray)->np.ndarray:
        "f2[z_] := Exp[beta*z]*beta12/gamma*Sinh[gamma*z]"
        beta=self.beta
        beta12=self.beta12
        gamma=self.gamma
        return np.exp(beta*z)*beta12/gamma*np.sinh(gamma*z)
    
    def Df2(self, z: np.ndarray)->np.ndarray:
        beta=self.beta
        beta12=self.beta12
        gamma=self.gamma
        return (beta12 * np.exp(beta * z) * (gamma * np.cosh(gamma * z) + beta * np.sinh(gamma * z))) / gamma
    
    def DDf2(self, z):
        beta12 = self.beta12
        beta = self.beta
        gamma = self.gamma
        return (beta12*np.exp(beta*z)*(2*beta*gamma*np.cosh(gamma*z) + (beta**2 + gamma**2)*np.sinh(gamma*z)))/gamma
    
    def f3(self, z: np.ndarray)->np.ndarray:
        "f3[z_] := Exp[beta*z]*(Cosh[gamma*z] + delta*Sinh[gamma*z])"
        beta=self.beta
        gamma=self.gamma
        delta=self.delta
        return np.exp(beta*z)*(np.cosh(gamma*z)+delta*np.sinh(gamma*z))
    
    def Df3(self, z: np.ndarray)->np.ndarray:
        beta=self.beta
        gamma=self.gamma
        delta=self.delta
        return np.exp(beta * z) * ((beta + delta * gamma) * np.cosh(gamma * z) + (beta * delta + gamma) * np.sinh(gamma * z))
    
    def DDf3(self, z):
        beta = self.beta
        delta = self.delta
        gamma = self.gamma
        return np.exp(beta*z)*((beta**2 + 2*beta*delta*gamma + gamma**2)*np.cosh(gamma*z) + (beta**2*delta + 2*beta*gamma + delta*gamma**2)*np.sinh(gamma*z))
    
    def f4(self, z: np.ndarray)->np.ndarray:
        beta=self.beta
        beta1=self.beta1
        beta2=self.beta2
        beta12=self.beta12
        gamma=self.gamma
        delta=self.delta
        return np.exp(beta*z)*(beta1*np.cosh(gamma*z)-(delta*beta1+beta2*beta12/gamma)*np.sinh(gamma*z))
    
    def Df4(self, z: np.ndarray)->np.ndarray:
        beta=self.beta
        beta1=self.beta1
        beta2=self.beta2
        beta12=self.beta12
        gamma=self.gamma
        delta=self.delta
        return -((np.exp(beta * z) * (gamma * (-beta * beta1 + beta12 * beta2 + beta1 * delta * gamma) * np.cosh(gamma * z) + 
            (beta * beta12 * beta2 + beta * beta1 * delta * gamma - beta1 * gamma**2) * np.sinh(gamma * z))) / gamma)
    
    def DDf4(self, z):
        beta = self.beta 
        gamma = self.gamma
        beta1 = self.beta1
        beta12 = self.beta12
        beta2 = self.beta2
        delta = self.delta
        return (np.exp(beta*z)*(gamma*(beta**2*beta1 + beta1*gamma**2 - 2*beta*(beta12*beta2 + beta1*delta*gamma))*np.cosh(gamma*z) - (-2*beta*beta1*gamma**2 + beta**2*(beta12*beta2 + beta1*delta*gamma) + gamma**2*(beta12*beta2 + beta1*delta*gamma))*np.sinh(gamma*z)))/gamma

    def f5(self, z: np.ndarray)->np.ndarray:
        beta=self.beta
        beta1=self.beta1
        beta2=self.beta2
        beta12=self.beta12
        gamma=self.gamma
        delta=self.delta
        return np.exp(beta*z)*(beta2*np.cosh(gamma*z)+(delta*beta2+beta1*beta12/gamma)*np.sinh(gamma*z))
    
    def Df5(self, z: np.ndarray)->np.ndarray:
        beta=self.beta
        beta1=self.beta1
        beta2=self.beta2
        beta12=self.beta12
        gamma=self.gamma
        delta=self.delta
        return (np.exp(beta * z) * (gamma * (beta1 * beta12 + beta2 * (beta + delta * gamma)) * np.cosh(gamma * z) + 
                              (beta * beta1 * beta12 + beta * beta2 * delta * gamma + beta2 * gamma**2) * np.sinh(gamma * z))) / gamma
    
    def DDf5(self, z):
        beta = self.beta
        gamma = self.gamma
        beta2 = self.beta2
        beta1 = self.beta1
        beta12 = self.beta12
        delta =self.delta
        return (np.exp(beta*z)*(gamma*(beta**2*beta2 + beta2*gamma**2 + 2*beta*(beta1*beta12 + beta2*delta*gamma))*np.cosh(gamma*z) + (2*beta*beta2*gamma**2 + beta**2*(beta1*beta12 + beta2*delta*gamma) + gamma**2*(beta1*beta12 + beta2*delta*gamma))*np.sinh(gamma*z)))/gamma

    
###### Main solver
class BHEFieldSolver:
    def __init__(self, q_base, FLS_params, eval_xy, bhe_solution: BHEAnalyticalSolution, output_celsius = True):
        """
        Implementation of Diersch et al. (2011) / Section 9.2 BHE Paper II.
        
        Parameters:
        FLS_params (dict): Dictionary containing all necessary parameters for the FLS computation.
            Its "flow_rate_fluid" is the TOTAL field flow [kg/s], shared equally by
            its "number_of_boreholes" boreholes.
        bhe_solution (BHEAnalyticalSolution): Precomputed BHE solution object containing beta, gamma, delta,
            built with the flow of ONE borehole (`per_borehole_params`).
        """
        self.rb = FLS_params["borehole_diameter"] / 2
        self.ks = FLS_params["thermal_conductivity_soil"] #<Quantity(1.9, 'kilogram * meter / second ** 3 / kelvin')>
        self.alpha = FLS_params["thermal_diffusivity_soil"] #<Quantity(9.25925926e-07, 'meter ** 2 / second')>
        self.Tm0 = FLS_params["soil_temperature_boundary"] #<Quantity(283.15, 'kelvin')>
        self.gm = FLS_params["geothermal_gradient"] #<Quantity(273.5, 'kelvin / meter')>
        self.m_dot_total_times_cp = FLS_params["flow_rate_fluid"] * FLS_params["specific_heat_capacity_fluid"] # <Quantity(41556.8378, 'kilogram * meter ** 2 / second ** 3 / kelvin')> : W/K
        self.Nb = FLS_params["number_of_boreholes"]

        self.advection_vector = FLS_params["advection_vector"] # (2,) Advection velocity vector [m/s]

        self.q_base = q_base

        self.eval_xy = eval_xy # (N_eval, 2) Coordinates for the map

        self.T_ground = FLS_params["soil_temperature_boundary"]
        self.geo_gradient = FLS_params["geothermal_gradient"]
        # planning tool (the soil and flow batch): the layered ground temperature,
        # (g_1, z_k, dg_k) of `ground_profile.parse_profile`; None: T0 + g z
        self.geo_profile = parse_profile(FLS_params.get("geothermal_profile"))

        # 1. BHE Internal Constants (Page 10/11)
        self.beta = bhe_solution.beta #[1/m]
        self.beta1 = bhe_solution.beta1 #[1/m]
        self.beta2 = bhe_solution.beta2 #[1/m]
        self.beta12 = bhe_solution.beta12 #[1/m]
        self.gamma = bhe_solution.gamma #[1/m]
        self.delta = bhe_solution.delta # Dimensionless
        self.Omega =  (bhe_solution.beta1 + bhe_solution.beta2) / (2 * self.gamma)

        self.DW = lambda _L: bhe_solution.f3(_L) - bhe_solution.f2(_L) # Dimensionless

        self.f3 = bhe_solution.f3
        self.f2 = bhe_solution.f2

        self.Df3 = bhe_solution.Df3
        self.Df2 = bhe_solution.Df2
        # second derivatives: only the Hessian path uses them (_DDA_vals)
        self.DDf3 = bhe_solution.DDf3
        self.DDf2 = bhe_solution.DDf2

        bracket = self.delta * (self.beta2 - self.beta1) + (self.beta12 / self.gamma) * (self.beta1 - self.beta2)
        
        self.C_A = 0.5 * ((self.beta1 + self.beta2) + bracket)
        self.C_B = 0.5 * ((self.beta1 + self.beta2) - bracket)

        self.output_celsius = output_celsius

        # Memoization for kernels
        self._cache_L_self = None
        self._cache_Psi_self = None
        self._cache_conv_A = None

        self._cache_L_inter = None
        self._cache_pos_inter = None
        self._cache_Psi_inter = None
        self._cache_conv_inter_A = None

    @property
    def m_dot_bhe_times_cp(self):
        """planning tool (2026-11-10): capacity rate of ONE borehole [W/K],
        the total split equally among the Nb boreholes. The fluid term is per
        borehole (load q/Nb over flow m/Nb); the inlet (`calculate_inlet_fluid`)
        keeps the total, q / (m_total c_p), which is the same ratio."""
        return self.m_dot_total_times_cp / self.Nb

    @staticmethod
    def to_celsius(temp_kelvin):
        from pint import UnitRegistry
        ureg = UnitRegistry(autoconvert_offset_to_baseunit=True)
        return (temp_kelvin * ureg.kelvin).to(ureg.degC)

    def _radial_kernel(self, r, t_vec):
        """R(r, t) = 1/t * exp(-r^2/4at)"""
        alpha = self.alpha
        return (1.0 / t_vec) * np.exp(-r**2 / (4 * alpha * t_vec))

    def _decay_kernel(self, t_vec):
        alpha = self.alpha
        v_vector = self.advection_vector
        v_mag_sq = np.dot(v_vector, v_vector)
        return np.exp(-v_mag_sq * t_vec / (4.0 * alpha))

    @staticmethod
    def _W_safe(p, mu):
        """
        Numerically stable evaluation of exp(mu^2 + 2*p*mu) * erf(p + mu).
        Uses erfcx to avoid overflow for large arguments.
        """
        x = p + mu
        # erf(x) = 1 - exp(-x^2)*erfcx(x)
        # exp(mu^2 + 2pmu)*erf(x) = exp(mu^2 + 2pmu) - exp(-p^2)*erfcx(x)
        with np.errstate(invalid='ignore', over='ignore'):
            val_pos = np.exp(mu**2 + 2*p*mu) - np.exp(-p**2) * erfcx(x)           
            val_neg = np.exp(-p**2) * erfcx(-x) - np.exp(mu**2 + 2*p*mu)
        return np.where(x >= 0, val_pos, val_neg)

    def _DpW_safe(self, p, mu):
        """
        Derivative of W(p, mu) with respect to p.
        d/dp [exp(mu^2 + 2pmu) * erf(p + mu)] = 2*mu*W + 2/sqrt(pi)*exp(-p^2)
        """
        W = self._W_safe(p, mu)
        two_over_sqrt_pi = 2 / np.sqrt(np.pi)
        
        # Note: exp(-p^2) is stable for all real p (decays to 0)
        return 2 * mu * W + two_over_sqrt_pi * np.exp(-p**2)

    def _DmuW_safe(self, p, mu):
        """
        Derivative of W(p, mu) with respect to mu.
        d/dmu [exp(mu^2 + 2pmu) * erf(p + mu)] = 2*(p + mu)*W + 2/sqrt(pi)*exp(-p^2)
        """
        W = self._W_safe(p, mu)
        two_over_sqrt_pi = 2 / np.sqrt(np.pi)
        
        return 2 * (p + mu) * W + two_over_sqrt_pi * np.exp(-p**2)

    def _DW_safe(self, p, mu, sqrt_at):
        """
        Derivative of _W_safe w.r.t L.
        p: can be xi, -xi, or 2*xi
        mu: M * sqrt_at
        sqrt_at: sqrt(alpha * tau)
        """
        # Calculate W using the stable function
        W_val = self._W_safe(p, mu)
        
        # dW/dp = 2*mu*W + 2/sqrt(pi) * exp(-p^2)
        dW_dp = 2.0 * mu * W_val + (2.0 / np.sqrt(np.pi)) * np.exp(-p**2)
        
        # Chain rule: dW/dL = dW/dp * dp/dL
        # where dp/dL is 1/(2*sqrt_at) if p=xi, -1/(2*sqrt_at) if p=-xi, etc.
        # To keep it generic, we return dW/dp and handle the factor in the main loop
        return dW_dp / (2.0 * sqrt_at)

    def _AM_vals(self, L):
        DW = self.f3(L) - self.f2(L)
        A_vals = [self.C_A / DW, self.C_B / DW]
        M_vals = [self.beta + self.gamma, self.beta - self.gamma]
        return A_vals, M_vals

    def _DA_vals(self, L):
        f3_val = self.f3(L)
        f2_val = self.f2(L)
        DW = f3_val - f2_val
        
        Df3_val = self.Df3(L)
        Df2_val = self.Df2(L)
        DDW = Df3_val - Df2_val
        
        # d/dL (C / DW) = -C * (dDW/dL) / (DW^2)
        common_denom = DW**2
        DA1_dL = -self.C_A * DDW / common_denom
        DA2_dL = -self.C_B * DDW / common_denom
        
        DA_vals = [DA1_dL, DA2_dL]
        
        return DA_vals

    def _DDA_vals(self, L):
        """d^2/dL^2 of A_m = C_m / DW(L), DW = f3 - f2.

        A'' = C (2 DW'^2 / DW^3 - DW'' / DW^2).  Needed only by the
        second-order (Hessian) path; see `gradients/coupled_hessian.py`.
        """
        DW = self.f3(L) - self.f2(L)
        dDW = self.Df3(L) - self.Df2(L)
        ddDW = self.DDf3(L) - self.DDf2(L)
        return [C * (2.0 * dDW ** 2 / DW ** 3 - ddDW / DW ** 2)
                for C in (self.C_A, self.C_B)]

    def _V_kernel(self, L, tau_vec):
        """
        Computes the integral for an array of tau values.
        """
        # Ensure tau is an array for vectorization
        alpha = self.alpha
        tau = np.atleast_1d(tau_vec)
        sqrt_at = np.sqrt(alpha * tau)
        xi = L / (2 * sqrt_at)   

        A_vals, M_vals = self._AM_vals(L)

        total_I = np.zeros_like(tau, dtype=float)
        
        for A, M in zip(A_vals, M_vals): #only 2 values so for loop ok
            mu = M * sqrt_at
            
            # 1. The 'Static' Error Function terms
            static = erf(2 * xi) - 2 * erf(xi)
            
            # 2. The 'W' terms (not scaled by the external exp(2*xi*mu))
            # From Terms 2, 1, and 3
            kernel_base = 2 * self._W_safe(xi, mu) - self._W_safe(0, mu) - self._W_safe(2 * xi, mu)
            
            # 3. The 'W' terms scaled by exp(2*xi*mu) (which is exp(M*L))
            # From Terms 2, 3, and 1
            kernel_scaled = np.exp(2 * xi * mu) * (self._W_safe(xi, mu) - 2 * self._W_safe(0, mu) + self._W_safe(-xi, mu))
            
            # Combined term for Mi
            term = (A / (2 * M)) * (static + kernel_base + kernel_scaled)
            total_I += term
            
        return total_I 

    def _DV_kernel(self, L, tau_vec):
        """
        Computes the gradient of V with respect to L: dV/dL
        Uses DpW_safe for derivatives of the W function.
        """
        alpha = self.alpha
        tau = np.atleast_1d(tau_vec)
        sqrt_at = np.sqrt(alpha * tau)
        xi = L / (2 * sqrt_at)
        dxi_dL = 1.0 / (2 * sqrt_at)
        
        # Pre-calculate derivatives of coefficients A and values of M w.r.t L
        A_vals, M_vals = self._AM_vals(L)
        DA_vals = self._DA_vals(L) 

        total_DV = np.zeros_like(tau, dtype=float)
        inv_sqrt_pi = 1.0 / np.sqrt(np.pi)

        for i in range(len(M_vals)):
            A = A_vals[i]
            M = M_vals[i]
            DA = DA_vals[i]
            mu = M * sqrt_at
            exp_ML = np.exp(M * L) # equivalent to exp(2*xi*mu)

            # 1. Evaluate W function values
            W_xi   = self._W_safe(xi, mu)
            W_0    = self._W_safe(0, mu)
            W_mxi  = self._W_safe(-xi, mu)
            W_2xi  = self._W_safe(2 * xi, mu)

            # 2. Evaluate W function derivatives w.r.t first argument (p)
            DpW_xi  = self._DpW_safe(xi, mu)
            DpW_mxi = self._DpW_safe(-xi, mu)
            DpW_2xi = self._DpW_safe(2 * xi, mu)
            # Note: DpW_0 is not needed because W(0, mu) is constant w.r.t L

            # 3. Compute U (The term inside the summation)
            static = erf(2 * xi) - 2 * erf(xi)
            # Base: 2*W(xi) - W(0) - W(2*xi)
            kernel_base = 2 * W_xi - W_0 - W_2xi
            # Scaled: exp(ML) * [W(xi) + W(-xi) - 2*W(0)]
            bracket = W_xi + W_mxi - 2 * W_0
            kernel_scaled = exp_ML * bracket
            
            U = static + kernel_base + kernel_scaled

            # 4. Compute dU/dL using chain rule and product rule
            # Derivative of the static part: d/dL [erf(2xi) - 2erf(xi)]
            d_static_dL = 4 * inv_sqrt_pi * (np.exp(-4 * xi**2) - np.exp(-xi**2)) * dxi_dL

            # Derivative of kernel_base: d/dL [2*W(xi) - W(0) - W(2xi)]
            # Chain rule: d/dL W(2xi) = DpW(2xi) * 2 * dxi_dL
            d_kbase_dL = (2 * DpW_xi - 2 * DpW_2xi) * dxi_dL
            
            # Derivative of kernel_scaled: d/dL [exp(ML) * bracket]
            # d/dL [W(xi) + W(-xi) - 2W(0)] = (DpW(xi) - DpW(-xi)) * dxi_dL
            d_bracket_dL = (DpW_xi - DpW_mxi) * dxi_dL
            d_kscaled_dL = M * exp_ML * bracket + exp_ML * d_bracket_dL
            
            dU_dL = d_static_dL + d_kbase_dL + d_kscaled_dL

            # 5. Combine using Product Rule: d/dL [ (A/2M) * U ]
            # Result: (1/2M) * [ (dA/dL * U) + (A * dU/dL) ]
            term = (1.0 / (2 * M)) * (DA * U + A * dU_dL)
            total_DV += term

        return total_DV
    

    def _psi_func(self, L):
        # 1/(1-A)
        Omega = self.Omega
        gamma = self.gamma
        return 1 / (2 * Omega) * 1 / np.tanh(gamma * L) + 1 / 2  #coth = 1 / tanh

    def _Dpsi_func(self, L):
        Omega = self.Omega
        gamma = self.gamma
        
        # -gamma / (2 * Omega * sinh(gamma*L)**2)
        denom = 2.0 * Omega * (np.sinh(gamma * L)**2)
        return -gamma / denom

    def _DDpsi_func(self, L):
        """d^2 psi/dL^2.  psi' = -gamma/(2 Omega sinh^2), so
        psi'' = gamma^2 cosh(gamma L) / (Omega sinh^3(gamma L))."""
        Omega = self.Omega
        gamma = self.gamma
        return (gamma ** 2 * np.cosh(gamma * L)
                / (Omega * np.sinh(gamma * L) ** 3))

    # def _Psi_ground(self, L): #correct version
    #     T_surf = self.T_ground
    #     g_geo = self.geo_gradient
    #     # Calculate T_bot based on the geothermal gradient
    #     T_bot = T_surf + g_geo * L

    #     A, M = self._AM_vals(L)
    #     summation = 0.0
    #     for p in range(2):
    #         Ap = A[p]
    #         Mp = M[p]
            
    #         # [ e^{Mp * L} * (T_surf * Mp + g_geo) - (T_bot * Mp + g_geo) ]
    #         term_numerator = (
    #             np.exp(Mp * L) * (T_surf * Mp + g_geo) - 
    #             (T_bot * Mp + g_geo)
    #         )
            
    #         # Add (Ap / Mp^2) * bracketed term to the sum
    #         summation += (Ap / (Mp**2)) * term_numerator
    #     psi_ground = self._psi_func(L) * summation
        
    #     return psi_ground

    # def _DPsi_ground(self, L):
    #     T_surf = self.T_ground
    #     g_geo = self.geo_gradient
    #     T_bot = T_surf + g_geo * L

    #     A, M = self._AM_vals(L)
    #     DA = self._DA_vals(L) 
        
    #     psi = self._psi_func(L)
    #     Dpsi = self._Dpsi_func(L) 

    #     summation = 0.0
    #     D_summation = 0.0
        
    #     for p in range(2):
    #         Ap = A[p]
    #         DAp = DA[p]
    #         Mp = M[p]
            
    #         # I_p = e^{Mp*L} * (T_surf*Mp + g_geo) - (T_bot*Mp + g_geo)
    #         term_bracket = (
    #             np.exp(Mp * L) * (T_surf * Mp + g_geo) - 
    #             (T_bot * Mp + g_geo)
    #         )
            
    #         # dI_p/dL = Mp * e^{Mp*L} * (T_surf*Mp + g_geo) - (g_geo * Mp)
    #         D_term_bracket = (
    #             Mp * np.exp(Mp * L) * (T_surf * Mp + g_geo) - 
    #             (g_geo * Mp)
    #         )
            
    #         #(Ap / Mp^2) * term_bracket
    #         summation += (Ap / (Mp**2)) * term_bracket
            
    #         #(dAp/dL / Mp^2) * I_p + (Ap / Mp^2) * dI_p/dL
    #         D_summation += (1.0 / (Mp**2)) * (DAp * term_bracket + Ap * D_term_bracket)
            
    #     # d/dL [ psi(L) * summation(L) ] = psi' * summation + psi * summation'
    #     DPsi_ground = Dpsi * summation + psi * D_summation   
    #     return DPsi_ground

    def _phi_functions(self, z):
        """
        Returns phi_1(z) = (exp(z)-1)/z and phi_2(z) = (exp(z)-1-z)/z^2, accurate
        for every real z (relative error < 4e-16) and finite at z = 0, where
        phi_1(0) = 1 and phi_2(0) = 1/2.

        |z| < PHI_TAYLOR_THRESHOLD: Taylor series sum_j z^j/(j+k)! (Horner).
        Otherwise: the closed forms via expm1. Accepts scalars (returns numpy
        scalars) and arrays (returns arrays of the same shape).
        """
        z = np.asarray(z, dtype=float)
        small = np.abs(z) < PHI_TAYLOR_THRESHOLD
        zs = np.where(small, z, 0.0)          # series branch (0 where unused)
        zl = np.where(small, 1.0, z)          # closed-form branch (1 where unused)

        a1 = np.zeros_like(zs)
        a2 = np.zeros_like(zs)
        for c1, c2 in zip(reversed(_PHI1_COEF), reversed(_PHI2_COEF)):
            a1 = a1 * zs + c1
            a2 = a2 * zs + c2

        expm1_z = np.expm1(zl)
        phi1 = np.where(small, a1, expm1_z / zl)
        phi2 = np.where(small, a2, (expm1_z - zl) / (zl ** 2))
        return phi1[()], phi2[()]

    def ground_temperature(self, z):
        """planning tool (the soil and flow batch): the undisturbed ground
        temperature T_g(z) [K] at depth z (scalar or array): T0 + g z, or the
        layered profile of "geothermal_profile" (`ground_profile`)."""
        return ground_temperature(self.T_ground, self.geo_gradient,
                                  getattr(self, "geo_profile", None), z)

    def _ground_moments(self, L, M):
        """(U, U', U'') of the layered ground temperature for mode M
        (`ground_profile.ground_moments`)."""
        return ground_moments(self.T_ground, self.geo_profile, L, M,
                              self._phi_functions)

    def _Psi_ground(self, L):
        # planning tool (the soil and flow batch): the layered ground temperature;
        # without a profile the code below is unchanged (bit for bit)
        if getattr(self, "geo_profile", None) is not None:
            A, M = self._AM_vals(L)
            s = 0.0
            for p in range(2):
                s += A[p] * self._ground_moments(L, M[p])[0]
            return self._psi_func(L) * s
        T_surf = self.T_ground
        g_geo = self.geo_gradient
        A, M = self._AM_vals(L)
        
        summation = 0.0
        for p in range(2):
            Ap, Mp = A[p], M[p]
            z = Mp * L
            phi1, phi2 = self._phi_functions(z)
            
            # Original: (Ap/Mp^2) * [ e^z*(Ts*Mp + g) - (Ts*Mp + g*L*Mp + g) ]
            # Rearranged: Ap * [ Ts * L * phi1(z) + g_geo * L^2 * phi2(z) ]
            term = Ap * (T_surf * L * phi1 + g_geo * (L**2) * phi2)
            summation += term
            
        return self._psi_func(L) * summation

    def _DPsi_ground(self, L):
        # planning tool (the soil and flow batch): Psi' = psi' S + psi S' with
        # S = sum A U of the layered profile; without one the code below
        if getattr(self, "geo_profile", None) is not None:
            A, M = self._AM_vals(L)
            DA = self._DA_vals(L)
            s = ds = 0.0
            for p in range(2):
                U, dU, _ddU = self._ground_moments(L, M[p])
                s += A[p] * U
                ds += DA[p] * U + A[p] * dU
            return self._Dpsi_func(L) * s + self._psi_func(L) * ds
        T_surf = self.T_ground
        g_geo = self.geo_gradient
        A, M = self._AM_vals(L)
        DA = self._DA_vals(L) 
        
        psi = self._psi_func(L)
        Dpsi = self._Dpsi_func(L) 

        summation = 0.0
        D_summation = 0.0
        
        for p in range(2):
            Ap, DAp, Mp = A[p], DA[p], M[p]
            z = Mp * L
            phi1, phi2 = self._phi_functions(z)
            exp_z = np.exp(z)
            
            # Term calculated safely
            term_over_Mp2 = (T_surf * L * phi1 + g_geo * (L**2) * phi2)
            summation += Ap * term_over_Mp2
            
            # Derivative of the bracketed term w.r.t L divided by Mp^2:
            # d/dL [ term_bracket ] / Mp^2 = T_surf*exp(z) + g_geo*L*phi1(z)
            D_term_over_Mp2 = T_surf * exp_z + g_geo * L * phi1
            
            D_summation += (DAp * term_over_Mp2 + Ap * D_term_over_Mp2)
            
        return Dpsi * summation + psi * D_summation

    def _DDPsi_ground(self, L):
        """d^2 Psi_ground / dL^2.

        Psi_g = psi(L) * sum_p A_p(L) U_p(L) with, writing z = M_p L,

            U_p = T_surf (e^z - 1)/M + g_geo (e^z - 1 - z)/M^2
                = T_surf L phi1(z) + g_geo L^2 phi2(z)      (the form above)
            U_p'  = T_surf e^z + g_geo (e^z - 1)/M  = T_surf e^z + g_geo L phi1
            U_p'' = T_surf M e^z + g_geo e^z

        so Psi_g'' = psi'' S + 2 psi' S' + psi S'' with S = sum_p A_p U_p.

        planning tool (the soil and flow batch): with a layered profile the
        same sum with U, U', U'' of `ground_profile.ground_moments`.
        """
        if getattr(self, "geo_profile", None) is not None:
            A, M = self._AM_vals(L)
            dA = self._DA_vals(L)
            ddA = self._DDA_vals(L)
            S = dS = ddS = 0.0
            for p in range(2):
                U, dU, ddU = self._ground_moments(L, M[p])
                S += A[p] * U
                dS += dA[p] * U + A[p] * dU
                ddS += ddA[p] * U + 2.0 * dA[p] * dU + A[p] * ddU
            return (self._DDpsi_func(L) * S + 2.0 * self._Dpsi_func(L) * dS
                    + self._psi_func(L) * ddS)
        T_surf = self.T_ground
        g_geo = self.geo_gradient
        A, M = self._AM_vals(L)
        dA = self._DA_vals(L)
        ddA = self._DDA_vals(L)
        psi, dpsi, ddpsi = (self._psi_func(L), self._Dpsi_func(L),
                            self._DDpsi_func(L))

        S = dS = ddS = 0.0
        for p in range(2):
            Ap, dAp, ddAp, Mp = A[p], dA[p], ddA[p], M[p]
            z = Mp * L
            phi1, phi2 = self._phi_functions(z)
            exp_z = np.exp(z)
            U = T_surf * L * phi1 + g_geo * (L ** 2) * phi2
            dU = T_surf * exp_z + g_geo * L * phi1
            ddU = T_surf * Mp * exp_z + g_geo * exp_z
            S += Ap * U
            dS += dAp * U + Ap * dU
            ddS += ddAp * U + 2.0 * dAp * dU + Ap * ddU

        return ddpsi * S + 2.0 * dpsi * dS + psi * ddS

    # planning tool (2026-11-10): the fluid term of ONE borehole -- its load
    # q_base/Nb over its own capacity rate m_dot_bhe_times_cp. It used the total
    # field capacity rate, which made the term Nb times too small.
    def _Psi_fluid(self, L):
        q_base = self.q_base
        Nb = self.Nb
        psi_coeff = self._psi_func(L)
        m_dot_cp = self.m_dot_bhe_times_cp
        q_bhe = q_base / Nb
        return (psi_coeff - 1) * (q_bhe / m_dot_cp)

    def _DPsi_fluid(self, L):
        q_base = self.q_base
        Nb = self.Nb
        m_dot_cp = self.m_dot_bhe_times_cp
        q_bhe = q_base / Nb
        Dpsi_coeff = self._Dpsi_func(L)
        return Dpsi_coeff * (q_bhe / m_dot_cp)

    def _DDPsi_fluid(self, L):
        """d^2 Psi_fluid/dL^2 -- Psi_fluid is linear in psi, so this is
        psi''(L) times the same constant."""
        q_bhe = self.q_base / self.Nb
        return self._DDpsi_func(L) * (q_bhe / self.m_dot_bhe_times_cp)

    def _g_self(self, L):
        """The self impulse response g(tau) = pref * R(r_b) * D * V(L)."""
        prefactor = 1 / (4.0 * np.pi * self.ks)
        return lambda tau: (prefactor * self._radial_kernel(self.rb, tau)
                            * self._decay_kernel(tau) * self._V_kernel(L, tau))

    def _Dg_self_dL(self, L):
        """d g_self / dL -- same factors, dV/dL in place of V."""
        prefactor = 1 / (4.0 * np.pi * self.ks)
        return lambda tau: (prefactor * self._radial_kernel(self.rb, tau)
                            * self._decay_kernel(tau)
                            * self._DV_kernel(L, tau))

    def _Psi_self(self, L, time_hourly): #working version
        """
        Computes the self-interaction term including advection dissipation D(v, tau).
        """
        Nb = self.Nb
        Nt = len(time_hourly)
        q_prime_bhe = self.q_base / L / Nb

        # CHANGED (Section 8): the kernel is INTEGRATED over each hourly step
        # rather than sampled at its right endpoint. The convolution is
        # unchanged -- same load, one FFT, `* dt` now carried inside K_self.
        K_self = step_kernel(self._g_self(L), time_hourly)

        convolve_self = fftconvolve(q_prime_bhe, K_self, mode='full')[:Nt]

        psi_coeff = self._psi_func(L)
        return psi_coeff * convolve_self

    def _compute_Psi_self_full(self, L, time_hourly):
        """
        Internal shared logic to compute convolutions for self-interaction.
        """
        # Check if we already have the results for this L
        if self._cache_L_self is not None and np.isclose(L, self._cache_L_self):
            return self._cache_Psi_self, self._cache_conv_A

        # --- Standard Forward Calculation ---
        Nb = self.Nb
        Nt = len(time_hourly)
        q_prime_bhe = self.q_base / (L * Nb)

        # CHANGED (Section 8): exactly integrated hourly steps, as _Psi_self.
        K_self = step_kernel(self._g_self(L), time_hourly)

        # This is the expensive part (conv_A)
        conv_A = fftconvolve(q_prime_bhe, K_self, mode='full')[:Nt]
        psi_val = self._psi_func(L)
        psi_self = psi_val * conv_A

        # Update Cache
        self._cache_L_self = L
        self._cache_Psi_self = psi_self
        self._cache_conv_A = conv_A
        
        return psi_self, conv_A

    # def _Psi_self(self, L, time_hourly):
    #     # Wrapper: returns only the temperature
    #     psi_self, _ = self._compute_Psi_self_full(L, time_hourly)
    #     return psi_self

    def _DPsi_self(self, L, time_hourly):
        """
        Optimized Gradient: Reuses conv_A from the cache.
        """
        # Ensure cache is up to date (usually redundant but safe)
        _, conv_A = self._compute_Psi_self_full(L, time_hourly)

        Nt = len(time_hourly)

        # d/dL commutes with the time integral, so the derivative kernel is
        # integrated over the same hourly steps by the same helper.
        dK_self_dL = step_kernel(self._Dg_self_dL(L), time_hourly)

        # Only 1 new convolution instead of 3
        q_prime_bhe = self.q_base / (L * self.Nb)
        conv_B = fftconvolve(q_prime_bhe, dK_self_dL, mode='full')[:Nt]

        psi = self._psi_func(L)
        Dpsi = self._Dpsi_func(L)
        
        # dPsi/dL = Dpsi * conv_A + psi * (conv_B - conv_A / L)
        return Dpsi * conv_A + psi * (conv_B - conv_A / L)

    def _R_sum_neighbors(self, pos, tau):
        """
        (1/Nb) * sum_{k != j} S_kj R(d_kj, tau) D(tau) -- the layout factor of
        the inter-borehole kernel, as a function of lag, WITH the decay D.

        Uses the lower triangle with the symmetric S_kj + S_jk = 2 cosh(.),
        which is the whole double sum.

        planning tool (batch P1): `advection.decayed_pair_sum`, each pair term
        D 2cosh(v.d/2a) R(d) = [exp(-|d - v tau|^2/4a tau) + exp(-|d + v tau|^2/
        4a tau)]/tau in one exponential each (the former 2cosh overflowed for
        |v.d|/2a > 709.78, and inf * 0 gave NaN). The decay is inside: the
        callers no longer multiply by `_decay_kernel`.
        """
        tau = np.atleast_1d(np.asarray(tau, dtype=float))
        return advection.decayed_pair_sum(np.asarray(pos, dtype=float),
                                          self.advection_vector, self.alpha, tau)

    def _coarse_grid(self, time_hourly, hrs_block):
        """`(n_blocks, time_coarse)` for the monthly-lumped inter term
        (planning tool: `hrs_block` here is already in steps, `block_steps`)."""
        Nt = len(time_hourly)
        dt = time_hourly[1] - time_hourly[0]
        n_blocks = int(np.ceil(Nt / hrs_block))
        return n_blocks, np.arange(1, n_blocks + 1) * hrs_block * dt

    def _Psi_inter(self, L, pos, time_hourly, hrs_block: int = 730): #working
        # planning tool: hrs_block is hours; the block in steps of time_hourly
        hrs_block = block_steps(hrs_block, time_hourly)
        Nt = len(time_hourly)
        Nb = pos.shape[0]
        prefactor = 1 / (4.0 * np.pi * self.ks)
        q_prime_bhe = self.q_base / L / Nb

        n_blocks, time_coarse = self._coarse_grid(time_hourly, hrs_block)

        # prefactor * Sum(R*S) * D * V, integrated over each MONTHLY block
        # rather than sampled at its right endpoint (Section 8). The neighbour
        # kernel peaks at t* = d^2/4a -- 112 days at 6 m spacing -- so the
        # first blocks sit on its rising flank, where sampling over-counts.
        # planning tool (batch P1): D is inside `_R_sum_neighbors`
        g_neighbors = lambda tau: (prefactor * self._R_sum_neighbors(pos, tau)
                                   * self._V_kernel(L, tau))
        K_neighbors = step_kernel(g_neighbors, time_coarse)

        loads_padded = np.pad(q_prime_bhe, (0, n_blocks * hrs_block - Nt), 'edge')
        loads_coarse = np.mean(loads_padded.reshape(-1, hrs_block), axis=1)

        convolve_neigh_c = fftconvolve(loads_coarse, K_neighbors, mode='full')[:n_blocks]
        convolve_inter = np.interp(time_hourly, time_coarse, convolve_neigh_c)

        psi_coeff = self._psi_func(L)
        return psi_coeff * convolve_inter

    # def _compute_Psi_inter_full(self, L, pos, time_hourly, hrs_block=730):
    #     # Check cache for both L and positions matrix
    #     if (self._cache_L_inter is not None and np.isclose(L, self._cache_L_inter) and 
    #         self._cache_pos_inter is not None and np.allclose(pos, self._cache_pos_inter)):
    #         return self._cache_Psi_inter, self._cache_conv_inter_A

    #     Nt = len(time_hourly)
    #     Nb = pos.shape[0]
    #     dt = time_hourly[1] - time_hourly[0]
    #     alpha, lam = self.alpha, self.ks
    #     v_vec = self.advection_vector
        
    #     # 1. Spatial setup
    #     dx = pos[:, 0, None] - pos[None, :, 0]
    #     dy = pos[:, 1, None] - pos[None, :, 1]
    #     dot_matrix = dx * v_vec[0] + dy * v_vec[1]
    #     dist_matrix = squareform(pdist(pos))
    #     S_sum_matrix = 2.0 * np.cosh(dot_matrix / (2.0 * alpha))
    #     mask = np.tril(np.ones((Nb, Nb), dtype=bool), k=-1)

    #     # 2. Time setup (Lumping)
    #     n_blocks = int(np.ceil(Nt / hrs_block))
    #     time_coarse = np.arange(1, n_blocks + 1) * hrs_block * dt
        
    #     # 3. Kernels
    #     D_coarse = self._decay_kernel(time_coarse)
    #     V_coarse = self._V_kernel(L, time_coarse)
    #     R_matrix = self._radial_kernel(dist_matrix[None, :, :], time_coarse[:, None, None])
        
    #     # Sum over neighbors: (1/Nb) * sum_{k>j} [ (S_kj + S_jk) * R_kj ]
    #     R_sum_neighbors = (1.0 / Nb) * np.sum(R_matrix * S_sum_matrix[None, :, :] * mask[None, :, :], axis=(1, 2))
        
    #     # Impulse Response
    #     g_inter = (1 / (4 * np.pi * lam)) * R_sum_neighbors * D_coarse * V_coarse
        
    #     # 4. Convolution
    #     loads_coarse = np.mean(np.pad(self.q_base/(L*Nb), (0, n_blocks*hrs_block-Nt), 'edge').reshape(-1, hrs_block), axis=1)
    #     conv_A_coarse = fftconvolve(loads_coarse, g_inter, mode='full')[:n_blocks] * (hrs_block * dt)
    #     conv_A = np.interp(time_hourly, time_coarse, conv_A_coarse)
        
    #     psi_inter = self._psi_func(L) * conv_A

    #     # Update Cache
    #     self._cache_L_inter = L
    #     self._cache_pos_inter = np.copy(pos)
    #     self._cache_Psi_inter = psi_inter
    #     self._cache_conv_inter_A = conv_A
    #     return psi_inter, conv_A

    # def _Psi_inter(self, L, pos, time_hourly, hrs_block = 730):
    #     # Wrapper: returns only the temperature
    #     psi_inter, _ = self._compute_Psi_inter_full(L, pos, time_hourly, hrs_block)
    #     return psi_inter

    def _DPsi_inter(self, L, pos, time_hourly, hrs_block=730):
        """
        Computes Jacobian [dPsi/dL, dPsi/dpx1, dPsi/dpy1, ...]
        """
        psi_inter = self._Psi_inter(L, pos, time_hourly, hrs_block)
        # planning tool: hrs_block is hours; the block in steps of time_hourly
        hrs_block = block_steps(hrs_block, time_hourly)
        
        Nt = len(time_hourly)
        Nb = pos.shape[0]
        alpha, lam = self.alpha, self.ks
        v_vec = self.advection_vector
        q_prime_bhe = self.q_base / (L * Nb)

        n_blocks, time_coarse = self._coarse_grid(time_hourly, hrs_block)
        loads_coarse = np.mean(np.pad(q_prime_bhe, (0, n_blocks*hrs_block-Nt), 'edge').reshape(-1, hrs_block), axis=1)

        # --- Gradient w.r.t L ---
        # DV_coarse = self._DV_kernel(L, time_coarse)
        # dist_matrix = squareform(pdist(pos))
        # S_sum_matrix = 2.0 * np.cosh((pos[:,0,None]-pos[None,:,0])*v_vec[0] + (pos[:,1,None]-pos[None,:,1])*v_vec[1]) / (2.0*alpha) # actually inside cosh
        # mask = np.tril(np.ones((Nb, Nb), dtype=bool), k=-1)
        # R_matrix= self._radial_kernel(dist_matrix[None, :, :], time_coarse[:, None, None])
        # R_sum_neighbors = (1.0 / Nb) * np.sum(R_matrix * S_sum_matrix[None, :, :] * mask[None, :, :], axis=(1, 2))
        
        # # dg/dL uses DV
        # dg_dL = (1/(4*np.pi*lam)) * R_sum_neighbors * self._decay_kernel(time_coarse) * DV_coarse
        # conv_B_coarse = fftconvolve(loads_coarse, dg_dL, mode='full')[:n_blocks] * (hrs_block * dt)
        # conv_B = np.interp(time_hourly, time_coarse, conv_B_coarse)
        
        # dPsi_dL = self._Dpsi_func(L) * conv_A + self._psi_func(L) * (conv_B - conv_A / L)
        
        # 3. Calculate the new Gradient Kernel: [ (1/L)*dV/dL - V/L^2 ]
        # This corresponds to the bracketed term in your footnote formula
        # times the same layout factor _Psi_inter uses. Integrated over each
        # monthly block (Section 8), as the value it differentiates.
        pref = 1.0 / (4.0 * np.pi * lam)
        # planning tool (batch P1): D is inside `_R_sum_neighbors`
        g_grad = lambda tau: (pref * self._R_sum_neighbors(pos, tau)
                              * ((1.0 / L) * self._DV_kernel(L, tau)
                                 - self._V_kernel(L, tau) / (L**2)))
        K_grad = step_kernel(g_grad, time_coarse)

        q_sys_over_N_coarse = np.mean(np.pad(self.q_base/Nb, (0, n_blocks*hrs_block-Nt), 'edge').reshape(-1, hrs_block), axis=1)

        conv_DI_dL_coarse = fftconvolve(q_sys_over_N_coarse, K_grad, mode='full')[:n_blocks]
        conv_DI_dL = np.interp(time_hourly, time_coarse, conv_DI_dL_coarse)
        
        # dPsi/dL = (psi'/psi) * Psi_inter + psi * (1 / (4*pi*lambda*N)) * sum(S * dI/dL)
        psi_val = self._psi_func(L)
        Dpsi_val = self._Dpsi_func(L)
        
        dPsi_dL = (Dpsi_val / psi_val) * psi_inter + psi_val * conv_DI_dL

        # --- PART 2: Gradient w.r.t Positions p (Vectorized) ---
        # planning tool (2026-11-11): borehole k is in the pair sum of _Psi_inter twice:
        # as observer of j (S_kj = exp(<p_k-p_j,v>/2a)) and as source seen by j (S_jk);
        # the value sums both (2 cosh, _R_sum_neighbors). Before, only S_kj was
        # differentiated: half the derivative without flow, a wrong direction with it.
        # d/dp_k: advection (v/2a)(S_kj - S_jk) = 2 sinh, diffusion (S_kj + S_jk) = 2 cosh
        # (as gradients/coupled_gradient.py, _dRn_table).
        # planning tool (batch P1): with the decay inside, per pair d = p_k - p_j
        #   D d/dp_k [2cosh(v.d/2a) R(d)] = -E+ (d - v tau)/(2a tau) - E- (d + v tau)/(2a tau),
        #   E+- = exp(-|d -+ v tau|^2/4a tau)/tau,
        # `advection.pair_gradient` (+ for k, - for j, divided by Nb): the former
        # 2sinh / 2cosh sums times D, without their overflow.
        prefactor = 1.0 / (4.0 * np.pi * lam)

        def g_jac(tau):
            """
            dg_inter/dp, as (2*Nb, n_tau) -- the lag axis LAST, which is what
            `step_kernel` integrates over.

            Part 1: advection sensitivity  (v/2a)  * Sum_j [ (S_kj - S_jk) * R_kj ]
            Part 2: diffusion sensitivity  (1/2a)  * Sum_j [ (S_kj + S_jk) * (R_kj/tau)
                                                             * (p_j - p_k) ]
            both times D/Nb, in one exponential per pair (planning tool, batch P1:
            `advection.pair_gradient`).
            """
            tau = np.atleast_1d(np.asarray(tau, dtype=float))
            dR = advection.pair_gradient(pos, v_vec, alpha, tau)     # (n_tau, Nb, 2)
            # (n_tau, Nb, 2) -> (2*Nb, n_tau), column order [px1, py1, px2, ...]
            out = prefactor * dR * self._V_kernel(L, tau)[:, np.newaxis, np.newaxis]
            return out.reshape(tau.size, 2 * Nb).T

        # (2*Nb, n_blocks) -> (n_blocks, 2*Nb), all coordinates at once
        K_jac_flat = step_kernel(g_jac, time_coarse).T

        q_prime_bhe = self.q_base / (L * Nb)
        loads_padded = np.pad(q_prime_bhe, (0, n_blocks * hrs_block - Nt), 'edge')
        loads_coarse = np.mean(loads_padded.reshape(-1, hrs_block), axis=1)

        conv_p_coarse = fftconvolve(
            loads_coarse[:, np.newaxis],
            K_jac_flat,
            mode='full',
            axes=0
        )[:n_blocks]

        # 7. Interpolate back to hourly and apply psi(L)
        psi_val = self._psi_func(L)
        jac_p_hourly = np.zeros((Nt, 2 * Nb))
        for col in range(2 * Nb):
            jac_p_hourly[:, col] = np.interp(time_hourly, time_coarse, conv_p_coarse[:, col])
        
        jac_p = psi_val * jac_p_hourly

        return np.hstack([dPsi_dL[:, np.newaxis], jac_p])

    def calculate_avg_outlet_fluid(self, L, pos, time_hourly, hrs_block = 730):
        Psi_ground = self._Psi_ground(L)
        Psi_self = self._Psi_self(L, time_hourly) #(psi_coeff + 1) * convolve_self
        Psi_inter = self._Psi_inter(L, pos, time_hourly, hrs_block) #(psi_coeff + 1) * convolve_inter
        Psi_fluid = self._Psi_fluid(L) #psi_coeff * (q_bhe / m_dot_cp)

        T_out = Psi_ground - Psi_self - Psi_inter - Psi_fluid
        if self.output_celsius:
            return self.to_celsius(T_out)
        else:
            return T_out

    def calculate_avg_outlet_fluid_jacobian(self, L, pos, time_hourly, hrs_block=730):
        """
        Computes the Jacobian of the outlet temperature w.r.t. [L, px1, py1, ... pxN, pyN].
        Shape: (Nt, 1 + 2*Nb)
        """
        # These are all vectors of shape (Nt,)
        dPsi_ground_dL = self._DPsi_ground(L)                   # Scalar or (Nt,)
        dPsi_self_dL   = self._DPsi_self(L, time_hourly)        # (Nt,)
        dPsi_inter_all = self._DPsi_inter(L, pos, time_hourly, hrs_block) # (Nt, 1 + 2*Nb)
        dPsi_fluid_dL = self._DPsi_fluid(L)        # (Nt,)
        
        # Extract the L-component from the inter-Jacobian
        dPsi_inter_dL = dPsi_inter_all[:, 0]
        
        # Summing the L-column: dT_out/dL
        dT_out_dL = dPsi_ground_dL - dPsi_self_dL - dPsi_inter_dL - dPsi_fluid_dL

        # --- 2. Derivatives w.r.t. Positions (p) ---        
        dT_out_dp = - dPsi_inter_all[:, 1:]

        # --- 3. Assemble Full Jacobian ---
        # Combine L-column and p-columns
        jacobian = np.hstack([dT_out_dL[:, np.newaxis], dT_out_dp])        
        return jacobian

    def calculate_avg_outlet_fluid_with_grad(self, L, pos, time_hourly, hrs_block=730, grad = True):
        """
        Wrapper for the solver that returns both value and Jacobian.
        Ideal for NonlinearConstraint or minimize(jac=...).
        """
        val = self.calculate_avg_outlet_fluid(L, pos, time_hourly, hrs_block)
        if grad:
            jac = self.calculate_avg_outlet_fluid_jacobian(L, pos, time_hourly, hrs_block)
            return val, jac
        else:
            return val
        
    def calculate_inlet_fluid(self, L, pos, time_hourly, hrs_block = 730):
        outlet_fluid_temperature = self.calculate_avg_outlet_fluid(L, pos, time_hourly, hrs_block).magnitude
        # total load over total flow (= per-borehole load over per-borehole flow)
        return outlet_fluid_temperature - self.q_base / (self.m_dot_total_times_cp)

    def _mathcal_Z(self, z_eval, L, time_hourly):
        alpha = self.alpha
        
        denom_2sqrt = 2.0 * np.sqrt(alpha * time_hourly)
        # Z-kernel for depth z_eval and length L
        term1 = erf((L - z_eval) / denom_2sqrt)
        term2 = 2.0 * erf(z_eval / denom_2sqrt)
        term3 = erf((z_eval + L) / denom_2sqrt)
        return 0.5 * (term1 + term2 - term3) # Shape (Nt,)

    def _mathcal_Z_mid(self, L, time_hourly):
        return self._mathcal_Z(L/2, L, time_hourly)

    def _DL_mathcal_Z_mid(self, L, time_hourly):
        alpha = self.alpha
        denominator = 4.0 * np.sqrt(np.pi * alpha * time_hourly)
        arg_1 = (L**2) / (16.0 * alpha * time_hourly)
        arg_2 = (9.0 * L**2) / (16.0 * alpha * time_hourly)
        dZ_dL = (3.0 / denominator) * (np.exp(-arg_1) - np.exp(-arg_2))
        
        return dZ_dL


    # def precompute_mfls_lookup_table(self, L_grid, r_grid, time_hourly, t_eval_idx=-1):
    #     #TODO vectorize this with L_grid and r_grid?
    #     """
    #     Pre-computes a 2D lookup table for T_response(L, r) to accelerate optimization.
    #     This method should be called ONCE before starting the optimization loop.

    #     L_grid: 1D array of borehole lengths to sample (e.g., np.linspace(L_min, L_max, 20))
    #     r_grid: 1D array of radial distances to sample
    #     time_hourly: Full time series array in seconds
    #     t_eval_idx: The specific time index for the environmental constraint
    #     """
    #     print("Starting pre-computation of the MFLS 2D lookup table...")
        
    #     Nt = len(time_hourly)
    #     Nb = self.Nb
    #     dt = time_hourly[1] - time_hourly[0]
    #     q_base = self.q_base
    #     alpha = self.alpha
    #     lam = self.ks
        
    #     # Store grids for later interpolation
    #     self._lookup_L_grid = L_grid
    #     self._lookup_r_grid = r_grid
        
    #     # Initialize the 2D table: rows are L, columns are r
    #     self._mfls_lookup_table = np.zeros((len(L_grid), len(r_grid)))
        
    #     # Pre-calculate temporal kernels that are independent of L and r
    #     decay_term = self._decay_kernel(time_hourly)
    #     prefactor_base = 1.0 / (4.0 * np.pi * lam)
    #     n_fft = 2 * Nt

    #     # --- Main pre-computation loop ---
    #     for j, L in enumerate(L_grid):
    #         q_prime_bhe = q_base / L / Nb
    #         Q_fft = -np.fft.fft(q_prime_bhe, n=n_fft)
            
    #         # Vertical kernel depends on L
    #         Z_tau = self._mathcal_Z_mid(L, time_hourly)
            
    #         for i, r in enumerate(r_grid):
    #             # Radial kernel depends on r
    #             radial_term = (1.0 / time_hourly) * np.exp(-r**2 / (4.0 * alpha * time_hourly))
                
    #             # Combine for the full impulse response g(tau)
    #             g_tau = prefactor_base * radial_term * decay_term * Z_tau
                
    #             G_fft = np.fft.fft(g_tau, n=n_fft)
    #             conv_result = np.fft.ifft(Q_fft * G_fft)
                
    #             T_full_history = np.real(conv_result[:Nt]) * dt
                
    #             # Store the result for the specific evaluation time
    #             self._mfls_lookup_table[j, i] = T_full_history[t_eval_idx]
                
    #     # --- Create an interpolator for the L-axis ---
    #     # This will be used to quickly get the 1D response for any L.
    #     # 'axis=0' means we interpolate along the L-dimension.
    #     # 'bounds_error=False' and 'fill_value="extrapolate"' allows small floating point
    #     # deviations outside the L_grid during optimization.
    #     self._L_interpolator = interp1d(
    #         self._lookup_L_grid,
    #         self._mfls_lookup_table,
    #         axis=0,
    #         bounds_error=False,
    #         fill_value="extrapolate" 
    #     )
        
    #     print("MFLS lookup table pre-computation complete.")

    def calculate_DeltaT_soil_temperature(    
            self,
            L,            
            pos,          # (Nb, 2)
            time_hourly,  
            t_eval_idx=-1,
            hrs_block: int = 730, 
            gradient: bool = False
        ):
        Nb = self.Nb
        q_base = self.q_base
        q_prime_bhe = q_base / L / Nb

        Nt = len(q_base)
        v_vector = self.advection_vector
        alpha = self.alpha
        lam = self.ks
        eval_xy = self.eval_xy

        # planning tool: hrs_block is hours; the block in steps of time_hourly
        hrs_block = block_steps(hrs_block, time_hourly)
        n_blocks, time_coarse = self._coarse_grid(time_hourly, hrs_block)

        # planning tool: read the lumped response at the time of step t_eval_idx itself,
        # interpolated between the block ends as _Psi_inter does (np.interp); the end of
        # the padded last block lies after the horizon when the blocks do not divide it
        idx = Nt - 1 if (t_eval_idx == -1 or t_eval_idx >= Nt) else int(t_eval_idx)
        t_star = float(np.asarray(time_hourly, dtype=float)[idx])
        tc = np.asarray(time_coarse, dtype=float)
        if t_star >= tc[-1]:
            j0, j1, w = n_blocks - 1, n_blocks - 1, 1.0
        elif t_star <= tc[0]:
            j0, j1, w = 0, 0, 1.0
        else:
            j1 = int(np.searchsorted(tc, t_star))
            j0 = j1 - 1
            w = 1.0 if tc[j1] == t_star else (t_star - tc[j0]) / (tc[j1] - tc[j0])

        def _at(conv):
            # w == 1: the block end itself (bit-identical to before on the hourly grid)
            return conv[:, j1] if w == 1.0 else (1.0 - w) * conv[:, j0] + w * conv[:, j1]

        diff = eval_xy[:, np.newaxis, :] - pos[np.newaxis, :, :] # (N_eval, Nb, 2)
        dist_matrix = np.linalg.norm(diff, axis=2)               # (N_eval, Nb)
        
        unique_r, inverse_indices = np.unique(dist_matrix, return_inverse=True)

        # planning tool (batch P1): the shift factor exp((v.d - |v| r)/2a) <= 1;
        # exp(|v| r/2a) and the decay are inside the radial kernel of g_soil
        # (the former exp(v.d/2a) overflowed for v.d/2a > 709.78)
        S_matrix = advection.shift_factor(diff, dist_matrix, v_vector, alpha)

        loads_padded = np.pad(q_prime_bhe, (0, n_blocks * hrs_block - Nt), 'edge')
        loads_coarse = np.mean(loads_padded.reshape(-1, hrs_block), axis=1)

        prefactor_base = 1.0 / (4.0 * np.pi * lam)
        r_col = unique_r[:, np.newaxis]

        def g_soil(tau, dL_kernel=False, over_tau=False):
            """
            (n_unique, n_tau) soil kernel: pref * R(r_u) * D * Z(L/2), or its
            d/dL, or the extra 1/tau the position gradient carries.

            planning tool (batch P1): R(r_u) D times exp(|v| r_u/2a) in one
            exponential, exp(-(r_u - |v| tau)^2/4a tau)/tau
            (`advection.decayed_radial`); times S_matrix (the shift factor) it
            is the former S R D. The decay is not applied again.
            """
            tau = np.atleast_1d(np.asarray(tau, dtype=float))
            radial = advection.decayed_radial(r_col, v_vector, alpha, tau[np.newaxis, :])
            if over_tau:
                radial = radial / tau[np.newaxis, :]
            Z = (self._DL_mathcal_Z_mid(L, tau) if dL_kernel
                 else self._mathcal_Z_mid(L, tau))
            return prefactor_base * radial * Z

        # CHANGED (Section 8): each monthly block of the kernel is integrated
        # exactly rather than sampled at its right endpoint. `* (hrs_block*dt)`
        # is now carried inside K_matrix.
        K_matrix = step_kernel(g_soil, time_coarse)

        # K_matrix: (n_unique, n_blocks), loads_coarse: (n_blocks,)
        # Result: (n_unique, 2*n_blocks - 1)
        conv_result = fftconvolve(
            K_matrix,
            loads_coarse[np.newaxis, :],
            mode='full',
            axes=1
        )[:, :n_blocks]

        unique_responses = _at(conv_result)

        T_matrix = unique_responses[inverse_indices].reshape(dist_matrix.shape)
        deltaT_temp_field = np.sum(T_matrix * S_matrix, axis=1)

        if gradient:
            # --- Derivative w.r.t. L ---
            K_matrix_grad_L = step_kernel(
                lambda tau: g_soil(tau, dL_kernel=True), time_coarse)

            DL_conv_result = fftconvolve(
                K_matrix_grad_L,
                loads_coarse[np.newaxis, :],
                mode='full',
                axes=1
            )[:, :n_blocks]

            DL_unique_responses = _at(DL_conv_result)
            DL_T_matrix = DL_unique_responses[inverse_indices].reshape(dist_matrix.shape)
            
            # Remember that the gradient w.r.t L includes the q' term as well
            DL_deltaT_temp_field = np.sum(S_matrix * (DL_T_matrix - T_matrix / L), axis=1)

            # --- Derivative w.r.t. p ---
            # The distance gradient carries an extra 1/tau on the radial part.
            K_matrix_grad_p = step_kernel(
                lambda tau: g_soil(tau, over_tau=True), time_coarse)

            Dp_conv_result = fftconvolve(
                K_matrix_grad_p,
                loads_coarse[np.newaxis, :],
                mode='full',
                axes=1
            )[:, :n_blocks]

            Dp_unique_responses = _at(Dp_conv_result)
            # (N_eval, Nb) matrix of the integral part
            Dp_T_matrix = Dp_unique_responses[inverse_indices].reshape(dist_matrix.shape)
            
            # To return the Jacobian format [du/dL, du/dpx1, du/dpy1, ...]:
            # Each borehole k has its own gradient: 
            # du/dp_k = S_k * [ -(v/2a)*T_k + ((x-pk)/2at)*T_k ]
            # (batch P1: with the shift factor and the scaled tables, S_k T_k and
            # S_k Tt_k are the former products term by term, so the formula holds)
            jacobian_p = (S_matrix[:, :, np.newaxis] * (
                -(v_vector / (2.0 * alpha)) * T_matrix[:, :, np.newaxis] + 
                (diff / (2.0 * alpha)) * (Dp_T_matrix[:, :, np.newaxis])
            )) # Shape (N_eval, Nb, 2)
            
            # Reshape to (N_eval, 2*Nb) to match [px1, py1, px2, py2...]
            jacobian_p = jacobian_p.reshape(eval_xy.shape[0], 2 * Nb)
            
            # Combine into final Jacobian [N_eval, 1 + 2*Nb]
            full_jacobian = np.hstack([DL_deltaT_temp_field[:, np.newaxis], jacobian_p])

            return deltaT_temp_field, full_jacobian

        return deltaT_temp_field

    # #TODO check if this does the same as above?
    # def calculate_DeltaT_soil_temperature(    
    #         self,
    #         L,            
    #         pos,          # (Nb, 2)
    #         # The following args are no longer needed here as they were used in pre-computation
    #         # time_hourly,  
    #         # t_eval_idx=-1,
    #         # n_rad_bins=50
    #     ):
    #     """
    #     Calculates the soil temperature field using the pre-computed MFLS lookup table.
    #     This is the FAST version to be used inside the optimization loop.
    #     'precompute_mfls_lookup_table' must be called first.
    #     """
    #     if not hasattr(self, '_mfls_lookup_table'):
    #         raise RuntimeError("The MFLS lookup table has not been pre-computed. "
    #                         "Please call `precompute_mfls_lookup_table` before optimization.")

    #     alpha = self.alpha
    #     v_vector = self.advection_vector 
    #     eval_xy = self.eval_xy # (N_eval, 2)

    #     # --- 1. Fast Spatial Calculations (unchanged) ---
    #     # Shape: (N_eval, Nb, 2)
    #     diff = eval_xy[:, np.newaxis, :] - pos[np.newaxis, :, :]
    #     # dist_matrix: (N_eval, Nb)
    #     dist_matrix = np.linalg.norm(diff, axis=2)
    #     # S_matrix (advection shift): (N_eval, Nb)
    #     dot_product = diff[:, :, 0] * v_vector[0] + diff[:, :, 1] * v_vector[1]
    #     S_matrix = np.exp(dot_product / (2.0 * alpha))
        
    #     # --- 2. Fast 2D Interpolation (replaces the expensive loop) ---
    #     # a) Interpolate the 2D table along the L-axis to get the 1D response for this specific L.
    #     # The result is a 1D array of temperature responses vs. r.
    #     T_response_lookup_for_L = self._L_interpolator(L)
        
    #     # b) Interpolate this 1D response curve for all distances in dist_matrix.
    #     temp_contributions = np.interp(dist_matrix, self._lookup_r_grid, T_response_lookup_for_L, right=0.0)
        
    #     # --- 3. Final Combination (unchanged) ---
    #     # u = Sum_k [ S_k * Lookup(dist_k) ]
    #     deltaT_temp_field = np.sum(temp_contributions * S_matrix, axis=1)

    #     return deltaT_temp_field

    def _radial_soil_response(self, r, tau, zeta):
        """
        planning tool (2026-11-14): the radial lookup of the soil maps,

            out[i, ...] = sum_l pref R(r_i, tau_l) D(tau_l) zeta[l, ...],

        pref = 1/(4 pi lambda), for every radius r_i: the radial factor of the
        soil kernel on the quadrature nodes `tau` contracted with time weights
        `zeta` that do not depend on r (the depth factor, the step
        integration, the load convolution and the read-out time, see
        `step_kernel.step_kernel_weights`). One matrix product per block of
        radii; a block of the radial factor holds at most MAP_BLOCK_BYTES.

        planning tool (batch P1; V-26, NF-EN-01): the SCALED radial table

            out[i, ...] = sum_l pref exp(-(r_i - |v| tau_l)^2/4 alpha tau_l)/tau_l zeta[l, ...]
                        = exp(|v| r_i/2 alpha) * (the former sum_l pref R D zeta)

        (`advection.decayed_radial`, the decay inside). Its reader multiplies it
        by the shift factor exp((v.d - |v| r)/2 alpha) <= 1 (`map_field`), which
        gives the former exp(v.d/2 alpha) * sum pref R D zeta without the
        overflow of exp(v.d/2 alpha); and the table is smooth in r at every v,
        so the maps' linear interpolation between the radii stays accurate
        (about 3e-5 relative; the former table times exp(v.d/2 alpha) was off by
        0.57 K at 3e-6 m/s).
        """
        r = np.asarray(r, dtype=float)
        zeta = np.asarray(zeta, dtype=float)
        tau = np.asarray(tau, dtype=float)
        pref = 1.0 / (4.0 * np.pi * self.ks)
        out = np.empty((r.size,) + zeta.shape[1:])
        block = max(1, int(MAP_BLOCK_BYTES // (8 * max(tau.size, 1))))
        for a in range(0, r.size, block):
            cancel.check()                # planning tool (T3): a cancel point
            base = advection.decayed_radial(r[a:a + block, np.newaxis], self.advection_vector,
                                            self.alpha, tau[np.newaxis, :])
            base *= pref
            out[a:a + block] = base @ zeta
        return out

    def calculate_DeltaT_soil_temperature_on_meshgrid(    
            self,
            mesh_xy,
            L,            
            pos,          # (Nb, 2)
            time_hourly,  
            #v_vector,     # (2,) Velocity vector [m/s] (e.g., np.array([vx, vy]))
            t_eval_idx=-1,
            n_rad_bins=50,
            radii=None
        ):
        """Use this for visualization of the temperature field at a specific time step. For optimization, use lumped version.

        planning tool (2026-11-14): `radii` (see `map_radii`): None tabulates
        the radial response at `n_rad_bins` log-spaced radii and interpolates
        linearly in r (a map); "exact" evaluates it at every distinct
        point-borehole distance, without interpolation (boundary sensors).
        The response at radius r is the hourly convolution read at step
        `t_eval_idx`,

            T(r) = -sum_{n <= j*} q'[j* - n] K_r[n],   K_r = step_kernel(pref R(r) D Z(L/2)),

        evaluated as sum_l pref R(r, tau_l) D(tau_l) Z(L/2, tau_l) Omega[l]
        with Omega = step_kernel_weights(time, -q'[j* - n]): the same finite sum
        as the former FFT per radius, in another order (round-off only), and
        one matrix product for all radii.

        planning tool (T3): the point x borehole part runs in chunks of points
        (`map_point_chunks`, `map_radii_chunked`, `map_field`), bit for bit the
        numbers of the whole-map form, with a cancel point per chunk.

        planning tool (batch P1; V-26, NF-EN-01): the table is the scaled
        radial response (`_radial_soil_response`: exp(|v| r/2 alpha) T(r), the
        decay inside) and `map_field` multiplies its reading by the shift factor
        exp((v.d - |v| r)/2 alpha) <= 1: no overflow at any velocity, and the
        interpolated map is accurate under flow (S1 rings at 40-100 m: 1e-4 K
        at 3e-6 m/s instead of 0.57 K).
        """
        Nb = self.Nb
        q_base = self.q_base
        q_prime_bhe = q_base / L / Nb

        Nt = len(q_base)

        v_vector = self.advection_vector

        alpha = self.alpha
        #eval_xy = self.eval_xy # (N_eval, 2)

        mesh_xy = np.asarray(mesh_xy, dtype=float)
        pos = np.asarray(pos, dtype=float)
        chunks = map_point_chunks(len(mesh_xy), pos.shape[0])
        # the radii of the table, and the exact distances (radii="exact")
        r_nodes, exact = map_radii_chunked(mesh_xy, pos, n_rad_bins, radii, chunks)

        print(f"Pre-computing MFLS radial responses for {r_nodes.size} radii...")

        # Integral[ q(t-tau) * R(r, tau) * D(v, tau) * Z(z, tau) ] at step j*:
        # weight -q'[j* - n] on the step kernel's K[n] (n <= j*)
        j_star = int(np.arange(Nt)[t_eval_idx])
        load_w = np.zeros(len(time_hourly))
        load_w[:j_star + 1] = -q_prime_bhe[j_star::-1]
        tau, omega = step_kernel_weights(time_hourly, load_w)
        T_response_lookup = self._radial_soil_response(
            r_nodes, tau, self._mathcal_Z_mid(L, tau) * omega)

        # temp_contributions (N_eval, Nb) per chunk of points
        if exact is not None:   # exact distances: read, no interpolation
            def read(dist_matrix):
                return T_response_lookup[np.searchsorted(exact, np.round(dist_matrix, 9))]
        else:
            def read(dist_matrix):
                return np.interp(dist_matrix, r_nodes, T_response_lookup, right=0.0)

        # u = Sum_k [ S_k * Lookup(dist_k) ],  S_k = exp((<x - p_k, v> - |v| r) / (2 alpha))
        # (batch P1: the shift factor; the lookup is the scaled radial table)
        return map_field(mesh_xy, pos, v_vector, alpha, chunks, read)

    def calculate_soil_temperature_on_meshgrid(
            self,
            mesh_xy,         # (N_eval, 2) Coordinates for the map
            L,            
            pos,          # (Nb, 2)
            time_hourly,  
            #v_vector,     # (2,) Velocity vector [m/s] (e.g., np.array([vx, vy]))
            t_eval_idx=-1,
            n_rad_bins=50
        ):
        z_eval = L / 2
        # planning tool (the soil and flow batch): T_g of the layered profile
        T_ground_mid = self.ground_temperature(z_eval)
        total_deltaT_field = self.calculate_DeltaT_soil_temperature_on_meshgrid(mesh_xy, L, pos, time_hourly, t_eval_idx, n_rad_bins)
        total_temp_field = total_deltaT_field + T_ground_mid

        if self.output_celsius:
            total_temp_field = self.to_celsius(total_temp_field).magnitude    
        return total_temp_field
