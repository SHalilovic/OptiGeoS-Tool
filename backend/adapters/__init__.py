# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Adapters between the GUI data model and the scientific core's schema."""
from __future__ import annotations

from .params_builder import (
    BHE_KEYS,
    CONSTRAINT_KEYS,
    FLUID_KEYS,
    SOIL_KEYS,
    build_parameters,
    flatten_parameters,
    load_nested_yaml,
    write_parameters_yaml,
)

__all__ = [
    "FLUID_KEYS",
    "BHE_KEYS",
    "SOIL_KEYS",
    "CONSTRAINT_KEYS",
    "build_parameters",
    "flatten_parameters",
    "write_parameters_yaml",
    "load_nested_yaml",
]
