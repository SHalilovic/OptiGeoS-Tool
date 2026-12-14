# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Groundwater velocity: the Darcy helper of the Subsurface window (batch T3).

The calculation uses the heat-transport velocity ``v`` of the moving line source
(subsurface key ``adv_velocity``, m/s): the speed at which the flow carries heat
through the ground.  A hydrogeologist usually gives the Darcy velocity (specific
discharge) ``q = k_f · i`` instead.  They differ by the heat capacities (paper
2611.30496v1, Sec. 2.2)::

    v = q · (ρc)_water / (ρc)_ground

with (ρc)_water = :data:`WATER_HEAT_CAPACITY` and (ρc)_ground the volumetric heat
capacity of the ground averaged from the layers like the thermal diffusivity
(``gui_adapter.effective_soil_properties``, third value).

A typed ``q`` is kept as text under :data:`GROUNDWATER_DARCY_KEY` in the shared
subsurface (for information and the report); a blank or missing value means no q.
It is no calculation input: ``v`` stays the stored value the run reads, and typing
``v`` clears ``q``.  Qt-free; the numbers are read like the app reads its fields
(:func:`gui.core.numbers.parse_number`: a decimal comma is accepted).

Batch P1 (V-25): the hydraulic conductivity k_f [m/s] (:data:`KF_KEY`) and the hydraulic
gradient i [-] (:data:`GRADIENT_KEY`) may be kept beside q (q = k_f · i, unit U15).  Like q
they are information only: :data:`GROUNDWATER_INFO_KEYS` is left out of the run key
(``run_cache``) and goes with the groundwater to the System configuration.  The Subsurface
window fills in q = :func:`darcy_from_kf` when both are typed, and v from q as before;
typing q clears k_f and i, typing v clears all three (they never disagree with v).
"""
from __future__ import annotations

from typing import Optional

# volumetric heat capacity of water (ρc)_w [J/(m³·K)], as in the paper: one constant with
# the backend's groundwater checks (batch P1, unit U17)
from backend.validation import WATER_HEAT_CAPACITY
from gui.core.numbers import parse_number

#: shared subsurface key of the Darcy velocity q as typed [m/s] (text; blank = none)
GROUNDWATER_DARCY_KEY = "adv_darcy_velocity"
#: shared subsurface key of the hydraulic conductivity k_f as typed [m/s] (information only)
KF_KEY = "adv_kf"
#: shared subsurface key of the hydraulic gradient i as typed [-] (information only)
GRADIENT_KEY = "adv_hydraulic_gradient"
#: the groundwater keys no run reads (information and the report)
GROUNDWATER_INFO_KEYS = (GROUNDWATER_DARCY_KEY, KF_KEY, GRADIENT_KEY)


def _number(value) -> Optional[float]:
    """A finite number of a field value (text with a point or a comma, or a number)."""
    return parse_number(value)[0]


def darcy_factor(c_ground) -> Optional[float]:
    """``v / q`` = (ρc)_water / (ρc)_ground for the ground's volumetric heat capacity
    ``c_ground`` [J/(m³·K)]; None when it is not a finite positive number."""
    c = _number(c_ground)
    if c is None or c <= 0.0:
        return None
    return WATER_HEAT_CAPACITY / c


def velocity_from_darcy(q, c_ground) -> Optional[float]:
    """The heat-transport velocity ``v`` [m/s] of the Darcy velocity ``q`` [m/s] in a
    ground of volumetric heat capacity ``c_ground`` [J/(m³·K)]; None when either is not
    a finite number (or the heat capacity is not positive).  A negative ``q`` gives a
    negative ``v`` (batch P1, PE-10: the Subsurface window refuses a typed negative q and
    does not fill v from it)."""
    factor = darcy_factor(c_ground)
    darcy = _number(q)
    if factor is None or darcy is None:
        return None
    return darcy * factor


def velocity_text(v) -> str:
    """``v`` as the velocity field shows it (four significant digits, e.g. "9.998e-08");
    "" for no number."""
    number = _number(v)
    return "" if number is None else f"{number:.4g}"


def darcy_of(subsurface) -> Optional[float]:
    """The Darcy velocity q [m/s] stored in a subsurface state, or None (no key, a blank
    value or text that is not a finite number)."""
    if not isinstance(subsurface, dict):
        return None
    return _number(subsurface.get(GROUNDWATER_DARCY_KEY))


def darcy_from_kf(kf, i) -> Optional[float]:
    """The Darcy velocity q = k_f · i [m/s] of the hydraulic conductivity ``kf`` [m/s] and the
    hydraulic gradient ``i`` [-] (V-25); None when either is not a finite number or is
    negative (the Subsurface window marks such a value red)."""
    conductivity, gradient = _number(kf), _number(i)
    if conductivity is None or gradient is None or conductivity < 0.0 or gradient < 0.0:
        return None
    return conductivity * gradient


def kf_of(subsurface) -> Optional[float]:
    """The hydraulic conductivity k_f [m/s] stored in a subsurface state (:data:`KF_KEY`), or
    None (no key, a blank value or text that is not a finite number)."""
    if not isinstance(subsurface, dict):
        return None
    return _number(subsurface.get(KF_KEY))


def gradient_of(subsurface) -> Optional[float]:
    """The hydraulic gradient i [-] stored in a subsurface state (:data:`GRADIENT_KEY`), or
    None (no key, a blank value or text that is not a finite number)."""
    if not isinstance(subsurface, dict):
        return None
    return _number(subsurface.get(GRADIENT_KEY))


__all__ = [
    "GRADIENT_KEY",
    "GROUNDWATER_DARCY_KEY",
    "GROUNDWATER_INFO_KEYS",
    "KF_KEY",
    "WATER_HEAT_CAPACITY",
    "darcy_factor",
    "darcy_from_kf",
    "darcy_of",
    "gradient_of",
    "kf_of",
    "velocity_from_darcy",
    "velocity_text",
]
