# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Input loading and result writing."""
from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
from shapely import get_coordinates

from optigeos_v2.config import DT, HOURS_IN_YEAR, RunConfig

# anything inside this box is plausible lon/lat, not metres
_LONLAT = (-180.0, -90.0, 180.0, 90.0)

# hours per calendar month of a fixed non-leap year, summing to HOURS_IN_YEAR --
# how a 12-row (monthly) demand csv is expanded onto the hourly grid every
# kernel actually convolves against (see step_kernel.py).
_HOURS_PER_MONTH = np.array([31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]) * 24


def load_demand(path: str | Path, years: int) -> np.ndarray:
    """Loads [W] for one year, tiled over `years`.

    Accepts either HOURS_IN_YEAR hourly values (the peak-load convention) or
    12 monthly values, which are expanded onto the same hourly grid by a
    fixed non-leap calendar -- every kernel is a piecewise-constant hourly
    convolution, so a coarser series such as a ground-load demand still has
    to arrive on that grid, just piecewise-constant over a whole month."""
    q = np.loadtxt(str(path), delimiter=",", skiprows=0)
    if q.ndim != 1:
        raise ValueError(f"{path}: expected a single column, got shape {q.shape}")
    if q.size == HOURS_IN_YEAR:
        pass
    elif q.size == 12:
        q = np.repeat(q, _HOURS_PER_MONTH)
    else:
        raise ValueError(f"{path}: expected {HOURS_IN_YEAR} hourly or 12 monthly "
                         f"values, got {q.size}")
    return np.tile(q, years)


def load_positions(path: str | Path) -> np.ndarray:
    """Borehole positions as an (Nb, 2) array of metres."""
    gdf = gpd.read_file(str(path))
    pos = np.asarray(get_coordinates(gdf.geometry), float)
    if pos.ndim != 2 or pos.shape[1] != 2 or len(pos) == 0:
        raise ValueError(f"{path}: expected point geometries, got shape {pos.shape}")
    x0, y0, x1, y1 = _LONLAT
    if len(pos) > 1 and ((pos[:, 0] >= x0) & (pos[:, 0] <= x1)
                         & (pos[:, 1] >= y0) & (pos[:, 1] <= y1)).all():
        span = pos.max(axis=0) - pos.min(axis=0)
        if (span < 1.0).all():
            raise ValueError(
                f"{path}: coordinates look like degrees, not metres "
                f"(extent {span[0]:.4g} x {span[1]:.4g}). optigeos works in a "
                f"local metric frame -- reproject before use.")
    return pos


def load_polygon(path: str | Path):
    """The property boundary as a shapely polygon."""
    return gpd.read_file(str(path)).geometry.iloc[0]


def time_vector(years: int) -> np.ndarray:
    return np.arange(1, years * HOURS_IN_YEAR + 1) * DT


def save_series(cfg: RunConfig, name: str, values: np.ndarray, header: str = "") -> Path:
    path = cfg.out(name, "csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savetxt(str(path), np.asarray(values), delimiter=",",
               header=header, comments="")
    return path


def save_table(cfg: RunConfig, name: str, columns, header: str) -> Path:
    path = cfg.out(name, "csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    np.savetxt(str(path), np.column_stack(columns), delimiter=",",
               header=header, comments="", fmt="%.6f")
    return path


def save_layout(cfg: RunConfig, coords: np.ndarray, name: str = "bhe_layout") -> Path:
    """Optimised borehole positions. No CRS: the coordinates are local metres."""
    import pandas as pd
    from shapely.geometry import Point

    path = cfg.out(name, "geojson")
    path.parent.mkdir(parents=True, exist_ok=True)
    gdf = gpd.GeoDataFrame(pd.DataFrame(coords, columns=["X", "Y"]),
                           geometry=[Point(x, y) for x, y in coords])
    gdf.to_file(str(path), driver="GeoJSON")
    return path
