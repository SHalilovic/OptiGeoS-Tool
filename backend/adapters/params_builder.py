# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Translate GUI parameter values <-> the ``parameters.yaml`` schema.

The scientific core consumes a nested YAML with four sections (``fluid``,
``bhe``, ``soil`` and — for optimization — ``constraints``) whose leaf values are
**Pint unit strings** (e.g. ``"38 degC"``, ``"8 m"``).
``optigeos_v2.src.helpers.load_parameters`` then flattens that and converts every
value to SI base units.

To guarantee *identical* unit handling, we never re-implement the conversion:
:func:`flatten_parameters` writes the nested dict to a temp YAML and calls the
real ``load_parameters``.  :func:`build_parameters` assembles/validates a nested
dict from section dicts supplied by the GUI.
"""
from __future__ import annotations

import os
import tempfile
from typing import Any, Optional

import yaml

# Required leaf keys per section (used for validation / GUI form generation).
FLUID_KEYS = (
    "specific_heat_capacity_fluid",
    "density_fluid",
    "flow_rate_fluid",
    "thermal_conductivity_fluid",
    "viscosity_fluid",
)
BHE_KEYS = (
    "length",
    "borehole_diameter",
    "pipe_distance",
    "outer_diameter_pipe_in",
    "outer_diameter_pipe_out",
    "pipe_wall_thickness_in",
    "pipe_wall_thickness_out",
    "volumetric_heat_capacity_grout",
    "conductivity_grout",
    "thermal_conductivity_walls_in",
    "thermal_conductivity_walls_out",
)
SOIL_KEYS = (
    "soil_temperature_boundary",
    "initial_inlet_temperature",
    "thermal_conductivity_soil",
    "thermal_diffusivity_soil",
    "volumetric_heat_capacity_soil",
    "geothermal_gradient",
)
CONSTRAINT_KEYS = (
    "d_min",
    "Delta_T_max_border",
    "T_min",
    "T_max",
    "L_min",
    "L_max",
)


def build_parameters(
    *,
    fluid: dict,
    bhe: dict,
    soil: dict,
    advection: Optional[dict] = None,
    constraints: Optional[dict] = None,
    validate: bool = True,
) -> dict:
    """Assemble a nested ``parameters.yaml`` dict from GUI section dicts.

    Each section dict maps a leaf key to a Pint unit *string* (the GUI is
    responsible for formatting ``value`` + ``unit`` into e.g. ``"38 degC"``).

    ``advection`` (optional) is nested under ``soil`` and has the shape
    ``{"velocity": "1e-7 m/s", "direction": [1, 0]}``.
    """
    params: dict[str, Any] = {
        "fluid": dict(fluid),
        "bhe": dict(bhe),
        "soil": dict(soil),
    }
    if advection is not None:
        params["soil"]["advection"] = {
            "velocity": advection["velocity"],
            "direction": list(advection["direction"]),
        }
    if constraints is not None:
        params["constraints"] = dict(constraints)

    if validate:
        _validate_sections(params, require_constraints=constraints is not None)
    return params


def _validate_sections(params: dict, *, require_constraints: bool) -> None:
    missing: list[str] = []
    for section, keys in (("fluid", FLUID_KEYS), ("bhe", BHE_KEYS), ("soil", SOIL_KEYS)):
        for k in keys:
            if k not in params.get(section, {}):
                missing.append(f"{section}.{k}")
    if require_constraints:
        for k in CONSTRAINT_KEYS:
            if k not in params.get("constraints", {}):
                missing.append(f"constraints.{k}")
    if missing:
        from ..errors import InputError
        from ..i18n import ui_text

        raise InputError(ui_text("Some parameters of the calculation are missing: {keys}.")
                         .format(keys=", ".join(missing)),
                         ui_text("the BHE, Subsurface and optimization settings of this system"))


def _yaml_data(value: Any) -> Any:
    """``value`` with every ``str`` subclass as a plain ``str`` (dicts, lists and tuples
    through), for ``yaml.safe_dump``: its SafeRepresenter rejects a ``str`` subclass such as
    ``backend.i18n.UiText`` (a language-neutral note, batch T3).  The text is the one shown;
    everything else is passed on as it is."""
    if isinstance(value, str):
        return value if type(value) is str else str.__str__(value)
    if type(value) is dict:
        return {_yaml_data(k): _yaml_data(v) for k, v in value.items()}
    if type(value) in (list, tuple):
        return type(value)(_yaml_data(v) for v in value)
    return value


def write_parameters_yaml(nested: dict, path: str) -> str:
    """Persist a nested parameters dict as YAML (used for run inputs/audit).  A text that
    is a ``str`` subclass (a note made with ``backend.i18n``) is written as its text."""
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(_yaml_data(nested), f, sort_keys=False, allow_unicode=True)
    return path


def flatten_parameters(nested: dict) -> dict:
    """Flatten + unit-convert a nested parameters dict via the real loader.

    Returns the SI-base-unit dict exactly as produced by
    ``optigeos_v2.src.helpers.load_parameters`` (temperatures in Kelvin, lengths
    in metres, plus the derived ``advection_vector``).
    """
    from optigeos_v2.src.helpers import load_parameters

    tmp = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8")
    try:
        yaml.safe_dump(_yaml_data(nested), tmp, sort_keys=False, allow_unicode=True)
        tmp.close()
        return load_parameters(tmp.name)
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def load_nested_yaml(path: str) -> dict:
    """Read a nested parameters YAML file into a dict (no unit conversion)."""
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)
