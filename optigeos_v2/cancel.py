# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
cancel.py -- cooperative cancel points of the core (planning tool, T3).

A calculation that may take seconds (a soil map, the march of a coupled kernel,
the multipole resistances) calls :func:`check` once per block of its long
Python loops.  Outside a cancelling scope that is one attribute read on a
thread-local and nothing else: no core signature changes, no numerical
statement changes, and the optimizer's own core calls (which run without a
scope) are unaffected.

The caller that can be cancelled -- the simulation service and the joint
simulation -- runs its core calls inside ``with scope(should_cancel):``.  From
then on every :func:`check` on that thread asks ``should_cancel()`` and raises
:class:`Cancelled` when it answers True; the caller turns that into its own
cancel exception (``SimulationCancelled``) or result (None).

    from optigeos_v2 import cancel

    with cancel.scope(job_cancel_event.is_set):
        field = solver.calculate_DeltaT_soil_temperature_on_meshgrid(...)
    # -> cancel.Cancelled at the next check after the event is set

Scopes are per thread, nest, and restore the previous one on exit (also on an
exception).  ``scope(None)`` makes the block inert: :func:`check` never raises
inside it, even within an outer cancelling scope.

Not interruptible: a single numpy/BLAS call between two checks and the first
numba compilation (up to about 0.6 s per block and 2 s once).

Where the checks are (one per iteration of the named loop):

* ``src/FLS_classes.BHEFieldSolver._radial_soil_response`` -- per block of radii;
* ``src/FLS_classes`` map helpers (``map_radii_chunked``, ``_map_field``) -- per
  chunk of map points;
* ``soil_map_axial._lag_load_weights`` -- per lag; the segment kernels of
  ``AxialSoilMapMixin.calculate_DeltaT_soil_temperature_on_meshgrid`` -- per
  segment;
* ``axial_imposed/axial_kernel.AxialFieldKernel.step_response`` /
  ``impulse_response``, ``coupled_1d/coupled_kernel.CoupledAxialFieldKernel.
  step_response``, ``coupled_2d/coupled_kernel_2d.CoupledFieldKernel2D._build`` /
  ``step_response`` / ``impulse_response`` -- per level p / increment m (and per
  distance / borehole / segment of the 2-D build);
* ``src/bhe_resistances._fluid_temperatures`` -- per multipole iteration;
* ``multipop/multipop_kernel.MultiPopCoupledModel`` -- ``build`` (per population
  of the radial, depth and BHE tables, per level of the lag table) and
  ``march`` (per level).

Any new long Python loop in the core calls :func:`check` once per block.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager

__all__ = ["Cancelled", "active", "check", "scope"]

_local = threading.local()


class Cancelled(Exception):
    """Raised by :func:`check` inside a cancelling scope whose ``should_cancel()``
    answered True."""


def active() -> bool:
    """True when a scope with a ``should_cancel`` callable is set on this thread."""
    return getattr(_local, "should_cancel", None) is not None


def check() -> None:
    """A cancel point: a no-op outside a scope (or in ``scope(None)``); inside a
    cancelling scope it raises :class:`Cancelled` when ``should_cancel()`` is True."""
    should_cancel = getattr(_local, "should_cancel", None)
    if should_cancel is not None and should_cancel():
        raise Cancelled()


@contextmanager
def scope(should_cancel):
    """Run the block with ``should_cancel`` (a callable without arguments, or None
    for an inert block) as this thread's cancel test; nests and restores the
    previous one on exit."""
    previous = getattr(_local, "should_cancel", None)
    _local.should_cancel = should_cancel
    try:
        yield
    finally:
        _local.should_cancel = previous
