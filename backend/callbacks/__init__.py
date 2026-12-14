# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Progress-reporting objects and adapters (UI-agnostic)."""
from __future__ import annotations

from .progress import (
    OptimizationCallback,
    OptimizationProgress,
    OptimizationSink,
    SimulationProgress,
    SimulationSink,
)

__all__ = [
    "SimulationProgress",
    "OptimizationProgress",
    "SimulationSink",
    "OptimizationSink",
    "OptimizationCallback",
]
