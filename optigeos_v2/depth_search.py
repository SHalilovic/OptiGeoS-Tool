# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
r"""
depth_search.py -- the worst-depth ("argmax") search of the soil constraints.

planning tool (batch T3, speed-up d).  Both soil constraints with per-sensor
depths (`gradients/coupled_soil.CoupledSoilConstraint`, coupled 1-D, and
`multipop/multipop_soil.MultiPopSoilConstraint`, joint runs and coupled 2-D)
look for each sensor's depth z*_e that maximises |DeltaT_soil| there:

  1. a coarse scan of the field at ``n_grid`` depths on [1e-3, z_max], z_max
     starting at ``z0`` (1.5 x the longest borehole) and DOUBLING for a sensor
     whose discrete maximum of |G| lies on the top of its grid;
  2. a ``brentq`` refine of dG/dz = 0 inside the grid interval around the
     discrete maximum, with the end-point tests and the grid fallback.

Before T3 the doubling widened the range of ALL sensors as soon as one sensor
needed it, so a sensor's depth could depend on the other sensors (and
`multipop_optimization.soil_by_time` had to read all rows at every read time
in this mode).  Here each sensor keeps the first grid on which its maximum is
interior: level 0 scans all rows, level k only the rows still pending on the
range doubled k times.  Where no sensor needs a wider range (every measured
run), the result is bit for bit the former one; where some do, the others keep
their own, finer grid (forced widening: the depths agree within 6.3e-13 m
wherever the field is not zero).  A sensor's depth now depends on its own row
only, so the rows can be evaluated per read time.
"""
import numpy as np
from scipy.optimize import brentq

__all__ = ["argmax_depths"]


def argmax_depths(Ne, z0, scan, dgdz_of, n_grid=25, max_doublings=6, what=""):
    """
    ``(z_star (Ne,), branch (Ne,) object, level (Ne,) int)``.

    ``scan(z_grid, rows)`` returns the field G at the depths ``z_grid`` for the
    sensor rows ``rows`` (an int array; None: all Ne rows), shape
    ``(len(rows), len(z_grid))``; ``dgdz_of(e)`` returns dG/dz of sensor e as a
    function of z.  ``level[e]`` is how often sensor e's range was doubled from
    ``z0``; ``branch[e]`` how its depth was found: "brentq", "fallback" (the
    grid optimum: no sign change of dG/dz in the bracket), "lo" / "hi" (dG/dz
    exactly zero at a bracket end).  RuntimeError when a sensor's maximum is
    still on the top of its grid after ``max_doublings`` scans; ``what`` names
    the constraint and how ``z0`` was set, e.g. "CoupledSoilConstraint (start
    range 1.5*L)".
    """
    Ne = int(Ne)
    rows = np.arange(Ne)
    grids = [None] * Ne
    index = np.zeros(Ne, dtype=int)
    level = np.zeros(Ne, dtype=int)
    z_max = float(z0)
    for k in range(max_doublings):
        z_grid = np.linspace(1e-3, z_max, n_grid)
        vals = scan(z_grid, None) if k == 0 else scan(z_grid, rows)
        idx = np.argmax(np.abs(vals), axis=1)
        ok = idx < n_grid - 1
        for r, i in zip(rows[ok], idx[ok]):
            grids[r], index[r], level[r] = z_grid, int(i), k
        rows = rows[~ok]
        if rows.size == 0:
            break
        z_max *= 2.0
    else:
        raise RuntimeError(
            f"{what or 'depth search'}: no interior argmax depth found for "
            f"{rows.size} sensor(s) up to z={z_max:.3g} m (doubled "
            f"{max_doublings} times from z={float(z0):.3g} m). Widen the search "
            f"(raise z_max_mult/max_doublings) or check the design/sensor "
            f"geometry.")

    z_star = np.empty(Ne)
    branch = np.empty(Ne, dtype=object)
    for e in range(Ne):
        z_grid, i = grids[e], int(index[e])
        lo = z_grid[max(i - 1, 0)]
        hi = z_grid[min(i + 1, n_grid - 1)]
        dGdz = dgdz_of(e)
        f_lo, f_hi = dGdz(lo), dGdz(hi)
        if f_lo == 0.0:
            z_star[e], branch[e] = lo, "lo"
        elif f_hi == 0.0:
            z_star[e], branch[e] = hi, "hi"
        elif f_lo * f_hi < 0.0:
            z_star[e], branch[e] = brentq(dGdz, lo, hi), "brentq"
        else:
            # grid too coarse to bracket a sign change here; fall back to the
            # discrete grid optimum (correct to grid resolution)
            z_star[e], branch[e] = z_grid[i], "fallback"
    return z_star, branch, level
