# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""optigeos v2 -- BHE field sizing and layout optimisation."""
from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parent
#: the v2 tree: holds Daten/, comparison_6m/, configs/, tests/
PROJECT_ROOT = PACKAGE_ROOT.parent

__all__ = ["PACKAGE_ROOT", "PROJECT_ROOT", "config", "io", "pipeline", "report"]
