# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed transport objects for the OptiGeoS service layer."""
from __future__ import annotations

from .config import (
    HOURS_IN_YEAR,
    SECONDS_PER_HOUR,
    OptimizationConfig,
    SimulationConfig,
    SolverOptions,
)
from .results import OptimizationResult, SimulationResult, SoilField

__all__ = [
    "HOURS_IN_YEAR",
    "SECONDS_PER_HOUR",
    "SolverOptions",
    "SimulationConfig",
    "OptimizationConfig",
    "SimulationResult",
    "OptimizationResult",
    "SoilField",
]
