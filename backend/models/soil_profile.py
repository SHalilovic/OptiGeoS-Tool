# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The layered ground of a plant as the one homogeneous soil of the computation core.

The core models the ground as one homogeneous medium, so the layers of the
subsurface table are averaged, weighted by their thickness, down to a depth (the
averaging depth).  When that depth lies below the deepest layer of the table, the
deepest layer is extended down to it (batch 11).  The same function serves the
app's calculation, forms, summary and report (``gui.core.gui_adapter.
effective_soil_properties``) and the backend's averaging again at the final length
of an optimization (:func:`soil_section_at`, the simulation of the final design).

A profile is plain data, so it can travel with a configuration and into a run
folder: ``{"layers": [[bottom m, λ W/(m·K), cᵥ MJ/(m³·K)], ...], "heat_flow": qGEO
W/m² or None}``, the layers in depth order (the top of a layer is the bottom of the
one above, the first starts at 0 m); a λ or cᵥ of None leaves that layer out.

The undisturbed ground temperature follows the layers (the soil and flow batch): in
every layer it rises by qGEO / λ of that layer per metre, below the table with that of
the deepest layer, T(z) = T0 + qGEO ∫ dz / λ(z).  :func:`geothermal_profile` gives the
rows ``[[bottom m, qGEO / λ K/m], ...]`` the computation core reads from the soil key
``geothermal_profile`` (``optigeos_v2.ground_profile``); the averaged soil keeps its
``geothermal_gradient`` (qGEO / averaged λ) for everything else.

Batch P1 (PE-03-GRAD): the ground temperature may be entered as a gradient instead of a
heat flux (the Subsurface window's switch, subsurface key ``geo_input`` = "gradient").  The
profile then carries ``"heat_flow": None, "gradient": G K/m``: the entered gradient holds at
every depth, independent of λ (:func:`soil_section_at` and :func:`soil_flat_at` write it
unchanged and no ``geothermal_profile``).  A profile without the key ``gradient`` (every
profile before batch P1) is read as before.

Batch P2 (decision 6): groundwater acts only in the layers marked as aquifer.  The profile
then carries ``"aquifer": [bool per layer, depth order]`` and ``"velocity": v m/s`` (the
entered velocity), and the soil section of a depth L gets the effective velocity
v_eff = v · h_aq / L (:func:`aquifer_share`, :func:`groundwater_at`; h_aq: the marked
thickness down to L, the deepest layer extended like λ).  The keys are written only while
groundwater is on, v is not 0 and at least one layer is not marked; without them (every
profile before batch P2, and a ground whose layers are all marked) the soil section's
advection is kept as written.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class SoilAverage:
    """The averaged soil of a layer table down to ``depth``."""

    conductivity: float              # λ [W/(m·K)]
    heat_capacity: float             # C [J/(m³·K)]
    diffusivity: Optional[float]     # α = λ / C [m²/s], None when C is 0
    depth: Optional[float]           # averaged down to [m]; None: the whole table
    profile_bottom: float            # bottom of the deepest layer of the table [m]
    extended_by: float = 0.0         # [m] the deepest layer was extended by this much

    def as_tuple(self) -> tuple:
        """``(λ, α, C)``, as ``gui_adapter.effective_soil_properties`` returns them."""
        return self.conductivity, self.diffusivity, self.heat_capacity


def _number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number else None   # NaN: no value


def average_layers(layers, depth=None) -> Optional[SoilAverage]:
    """Thickness-weighted λ and C of ``layers`` down to ``depth`` [m] (None: the whole table).

    ``layers``: rows ``(bottom [m], λ, cᵥ [MJ/(m³·K)])`` in depth order.  A layer without
    λ or cᵥ is left out (the run refuses such a table before it gets here).  Below the
    deepest layer the table is extended with that layer down to ``depth``.  None when
    nothing is left to average (no layer with values above ``depth``).
    """
    rows = [(float(row[0]), _number(row[1]), _number(row[2])) for row in layers or []]
    if not rows:
        return None
    limit = _number(depth)
    last = len(rows) - 1
    prev = 0.0
    num_lambda = num_heat_capacity = total_t = 0.0
    for i, (bottom, lam, cv) in enumerate(rows):
        if limit is not None and prev >= limit:
            break
        # the deepest layer reaches down to the averaging depth (also when it is deeper)
        if limit is not None and (bottom > limit or i == last):
            bottom = limit
        t = bottom - prev
        prev = bottom
        if t <= 0:
            continue
        if lam is None or cv is None:
            continue
        heat_capacity = cv * 1e6  # MJ -> J per m³ K
        num_lambda += t * lam
        num_heat_capacity += t * heat_capacity
        total_t += t
        if limit is not None and prev >= limit:
            break
    if total_t <= 0:
        return None
    lam_eff = num_lambda / total_t
    heat_capacity_eff = num_heat_capacity / total_t
    alpha_eff = lam_eff / heat_capacity_eff if heat_capacity_eff > 0 else None
    bottom = rows[-1][0]
    extended = max(0.0, limit - bottom) if limit is not None else 0.0
    return SoilAverage(lam_eff, heat_capacity_eff, alpha_eff, limit, bottom, extended)


def geothermal_profile(layers, heat_flow) -> Optional[list]:
    """The rows ``[[bottom m, qGEO / λ_i K/m], ...]`` of the layered ground temperature.

    ``layers``: rows ``(bottom [m], λ, cᵥ)`` in depth order; ``heat_flow``: qGEO [W/m²].
    Plain Python floats in depth order (they go into ``parameters.yaml``).  A layer
    without a positive λ is left out (the next layer then starts at the bottom of the
    one above it).  None for a heat flow of None or 0, no layer with a positive λ, or a
    single distinct λ (the linear profile T0 + qGEO / λ · z is then exact).
    """
    q = _number(heat_flow)
    if q is None or q == 0.0:
        return None
    rows = []
    for row in layers or []:
        try:
            bottom = float(row[0])
        except (TypeError, ValueError, IndexError):
            continue
        lam = _number(row[1]) if len(row) > 1 else None
        if lam is None or not lam > 0.0 or bottom != bottom:
            continue
        rows.append([bottom, q / lam, lam])
    if len({lam for _bottom, _g, lam in rows}) < 2:
        return None
    return [[float(bottom), float(g)] for bottom, g, _lam in rows]


def is_homogeneous(profile: Optional[dict]) -> bool:
    """True when the layers of ``profile`` that have values have one λ and one cᵥ (or there
    are none): averaging down to any depth then gives the same soil.  Batch P2: False as
    well when the profile has a velocity other than 0 and both marked and unmarked layers
    (the effective velocity then depends on the depth, :func:`aquifer_share`)."""
    lams, cvs = set(), set()
    for row in (profile or {}).get("layers") or []:
        lam = _number(row[1]) if len(row) > 1 else None
        cv = _number(row[2]) if len(row) > 2 else None
        if lam is None or cv is None:
            continue
        lams.add(lam)
        cvs.add(cv)
    if _velocity(profile) and len({bool(m) for m in _marks(profile)}) > 1:
        return False
    return len(lams) <= 1 and len(cvs) <= 1


# ---------------------------------------------------------------------------
# groundwater only in the aquifer layers (batch P2, decision 6)
# ---------------------------------------------------------------------------
def _marks(profile: Optional[dict]) -> list:
    """The profile's aquifer marks (one per layer, depth order); [] without the key."""
    marks = (profile or {}).get("aquifer") if isinstance(profile, dict) else None
    return list(marks) if isinstance(marks, (list, tuple)) else []


def _velocity(profile: Optional[dict]) -> Optional[float]:
    """The entered velocity v [m/s] of the profile (key ``velocity``); None without it."""
    return _number((profile or {}).get("velocity")) if isinstance(profile, dict) else None


def aquifer_share(profile: Optional[dict], depth) -> Optional[tuple]:
    """``(h_aq [m], share)``: the thickness of the layers marked as aquifer from the surface
    down to ``depth`` [m] and its share of ``depth``, with the layers of
    :func:`average_layers` (a layer reaching below ``depth``, and the deepest layer, end at
    ``depth``: the extension of a marked deepest layer counts).  ``share`` is 1.0 exactly
    when no unmarked layer lies above ``depth`` and 0.0 exactly when no marked one does, else
    h_aq / depth.  None without the profile keys ``aquifer`` / ``velocity`` or a depth."""
    if _velocity(profile) is None or "aquifer" not in (profile or {}):
        return None
    limit = _number(depth)
    if limit is None or not limit > 0.0:
        return None
    marks = _marks(profile)
    rows = []
    for row in profile.get("layers") or []:
        try:
            rows.append(float(row[0]))
        except (TypeError, ValueError, IndexError):
            rows.append(None)
    last = len(rows) - 1
    prev = 0.0
    marked = 0.0
    seen_marked = seen_unmarked = False
    for i, bottom in enumerate(rows):
        if bottom is None:
            continue
        if prev >= limit:
            break
        if bottom > limit or i == last:
            bottom = limit
        t = bottom - prev
        prev = bottom
        if t <= 0:
            continue
        if i < len(marks) and bool(marks[i]):
            marked += t
            seen_marked = True
        else:
            seen_unmarked = True
        if prev >= limit:
            break
    if not seen_unmarked:
        return marked, 1.0
    if not seen_marked:
        return 0.0, 0.0
    return marked, marked / limit


def groundwater_at(profile: Optional[dict], depth, velocity=None) -> Optional[dict]:
    """The groundwater of ``profile`` at the averaging depth ``depth`` [m]:
    ``{"gw_velocity": v, "gw_effective": v_eff, "gw_aquifer": h_aq, "gw_depth": depth}``
    (v_eff = v · :func:`aquifer_share`; v_eff keeps the sign of v).  ``velocity``: an explicit
    v_eff (the joint run's, :func:`joint_share`) instead.  None without the profile keys."""
    found = aquifer_share(profile, depth)
    if found is None:
        return None
    marked, share = found
    v = float(_velocity(profile))
    if velocity is not None:
        effective = float(velocity)
    else:
        effective = 0.0 if share == 0.0 else v * share
    return {"gw_velocity": v, "gw_effective": effective, "gw_aquifer": float(marked),
            "gw_depth": float(depth)}


def effective_velocity(profile: Optional[dict], depth) -> Optional[float]:
    """v_eff [m/s] of ``profile`` at ``depth`` (:func:`groundwater_at`); None without the keys."""
    found = groundwater_at(profile, depth)
    return None if found is None else found["gw_effective"]


def joint_share(profile: Optional[dict], depths) -> Optional[float]:
    """The share of a joint run: the smallest :func:`aquifer_share` over ``depths`` [m] (the
    BHE systems' averaging depths; None entries are left out), so no system gets more flow
    than in a calculation of its own.  None without the keys or a depth."""
    shares = []
    for depth in depths or []:
        found = aquifer_share(profile, depth)
        if found is not None:
            shares.append(found[1])
    return min(shares) if shares else None


def joint_velocity(profile: Optional[dict], depths) -> Optional[float]:
    """v_eff [m/s] of a joint run: v · :func:`joint_share` (0.0 for a share of 0); None
    without the keys."""
    share = joint_share(profile, depths)
    if share is None:
        return None
    return 0.0 if share == 0.0 else float(_velocity(profile)) * share


def _with_velocity(out: dict, velocity) -> None:
    """Write ``velocity`` [m/s] into the soil section's advection (a dict), as the app writes
    it (``gui_adapter._parameters``)."""
    adv = out.get("advection")
    if isinstance(adv, dict):
        out["advection"] = {**adv, "velocity": f"{velocity} m/s"}


def soil_flat_at(profile: Optional[dict], depth) -> Optional[dict]:
    """The soil of ``profile`` averaged down to ``depth`` [m] as flat SI floats:
    ``{"thermal_conductivity_soil": λ W/(m·K), "thermal_diffusivity_soil": α m²/s,
    "geothermal_gradient": qGEO / λ K/m}`` -- the values :func:`soil_section_at` writes
    (the unit strings give back these floats exactly).  α is left out when the heat
    capacity is 0 and the gradient without a heat flow (the soil section keeps its own
    values then).  An entered gradient (the profile key ``gradient`` [K/m], batch P1) is
    kept as it is, independent of λ.  None without a profile or nothing to average."""
    if not profile:
        return None
    avg = average_layers(profile.get("layers"), depth)
    if avg is None:
        return None
    lam = float(avg.conductivity)
    out = {"thermal_conductivity_soil": lam}
    if avg.diffusivity:
        out["thermal_diffusivity_soil"] = float(avg.diffusivity)
    entered = entered_gradient(profile)
    q = _number(profile.get("heat_flow"))
    if entered is not None:
        out["geothermal_gradient"] = entered
    elif q is not None and lam > 0:
        out["geothermal_gradient"] = q / lam
    return out


def entered_gradient(profile: Optional[dict]) -> Optional[float]:
    """The gradient [K/m] entered in the Subsurface window (the profile key ``gradient``,
    batch P1, PE-03-GRAD); None for a heat flux profile (no key, or no number)."""
    return _number((profile or {}).get("gradient"))


def soil_section_at(soil: Optional[dict], profile: Optional[dict], depth, velocity=None):
    """``(soil section, SoilAverage or None)``: a copy of the nested ``soil`` section with
    λ, α and the geothermal gradient (qGEO / λ) of ``profile`` averaged down to ``depth``,
    and the layered ground temperature ``geothermal_profile`` (:func:`geothermal_profile`,
    the same at every depth) when the layers have more than one λ and a heat flow.  An
    entered gradient (:func:`entered_gradient`, batch P1) is written unchanged at every
    depth, independent of λ, and no ``geothermal_profile`` (the temperature rises
    linearly).  Batch P2: with the profile keys ``aquifer`` / ``velocity`` the advection's
    velocity becomes v_eff at ``depth`` (:func:`groundwater_at`), or ``velocity`` [m/s] when
    given (the joint run's, :func:`joint_velocity`); without them it is kept.

    The values are written as the app writes them (``gui_adapter._parameters``), so the
    same depth gives the same section.  Without a profile, or nothing to average, the
    section is returned unchanged (a copy) with None.  Every other key is kept.
    """
    out = dict(soil or {})
    if not profile:
        return out, None
    avg = average_layers(profile.get("layers"), depth)
    if avg is None:
        return out, None
    lam = avg.conductivity
    out["thermal_conductivity_soil"] = f"{lam} W/(m*K)"
    if avg.diffusivity:
        out["thermal_diffusivity_soil"] = f"{avg.diffusivity} m**2/s"
    groundwater = groundwater_at(profile, depth, velocity)
    if groundwater is not None:
        _with_velocity(out, groundwater["gw_effective"])
    entered = entered_gradient(profile)
    if entered is not None:
        # the gradient as entered: the same at every depth, no layered profile
        out["geothermal_gradient"] = f"{entered} K/m"
        out.pop("geothermal_profile", None)
        return out, avg
    q = _number(profile.get("heat_flow"))
    if q is not None and lam > 0:
        out["geothermal_gradient"] = f"{q / lam} K/m"
    rows = geothermal_profile(profile.get("layers"), profile.get("heat_flow"))
    if rows is not None:
        out["geothermal_profile"] = rows
    return out, avg


def average_summary(avg: Optional[SoilAverage], groundwater: Optional[dict] = None) -> Optional[dict]:
    """Plain data of ``avg`` for the result metadata and the run folder (None for None).
    ``groundwater``: the record of :func:`groundwater_at` (keys ``gw_*``, batch P2), merged in
    when given."""
    if avg is None:
        return None
    out = {"depth": avg.depth, "conductivity": avg.conductivity,
           "heat_capacity": avg.heat_capacity, "diffusivity": avg.diffusivity,
           "profile_bottom": avg.profile_bottom, "extended_by": avg.extended_by}
    if groundwater:
        out.update(groundwater)
    return out


__all__ = ["SoilAverage", "aquifer_share", "average_layers", "average_summary",
           "effective_velocity", "entered_gradient", "geothermal_profile", "groundwater_at",
           "is_homogeneous", "joint_share", "joint_velocity", "soil_flat_at", "soil_section_at"]
