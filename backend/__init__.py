# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""OptiGeoS backend integration layer.

This package is the *service layer* that connects the OptiGeoS PySide6 GUI to the
compute core ``optigeos_v2``, vendored in the project root (see
``optigeos_v2/VENDORED.md``): the coupled 1D, coupled 2D and uniform borehole
models and the SciPy-based optimizer of the borehole length and layout, for one
plant or for several plants in a shared ground (joint runs).

The GUI must never import ``optigeos_v2`` directly.  It talks to the
``services`` façade, which returns plain NumPy arrays / dataclasses (never
matplotlib figures), so the Qt side is free to render results however it likes.

Layout
------
- ``models``    : typed configs and results (dataclasses), time steps, joint-run configs
- ``adapters``  : GUI-model <-> ``parameters.yaml`` (Pint schema) translation
- ``io``        : file loaders/writers, per-run folder + manifest, run logs
- ``callbacks`` : GUI-agnostic progress objects (fed to Qt signals by the GUI)
- ``layout``    : borehole layouts (max packing, convex parts of an area)
- ``services``  : ``run_simulation`` / ``run_optimization`` / joint-run façades + ``run_manager``
"""
from __future__ import annotations

__all__ = ["models", "adapters", "io", "callbacks", "layout", "services"]
