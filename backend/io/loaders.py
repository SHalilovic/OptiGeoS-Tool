# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading and writing the file formats the backend exchanges.

The formats (the files of a run folder):
- demand: single-column CSV of thermal load in Watts
- boreholes: GeoJSON of Point features (coordinates in metres)
- property area: GeoJSON with a single (Multi)Polygon feature
- start layout of a system design: GeoJSON of its start Points and their cells (Polygons)
- peak loads of a monthly profile (batch 13): CSV with a header, one row per month of the
  run (:func:`write_peaks_csv`), and the fluid temperatures at the peaks, one row per
  peak event (:func:`write_peak_temperatures_csv`)

Writers are used by :mod:`backend.io.run_store` to persist a reproducible copy
of every run's inputs.  The readers (``load_*``) read such files back; the GUI
does not use them (its inputs come from the project).

Positional GeoJSON carries its CRS (batch T3).  A run computes in a local metric frame;
its georeference ``{"crs": "EPSG:326zz", "offset": [ox, oy]}`` (``metadata["georef"]``,
``gui_adapter._georef``) says that a frame point (x, y) is (x + ox, y + oy) in that
projected CRS.  With a georeference the writers put the geometry in that CRS (frame +
offset) and add the legacy ``crs`` member (``urn:ogc:def:crs:EPSG::<n>``, read by GDAL,
QGIS and geopandas) and the member ``optigeos_frame`` (:func:`frame_member`: the CRS,
``offset_m``, the units and a note); point properties ``x`` / ``y`` keep the exact frame
metres.  Without one (scripts) the coordinates stay local metres, without ``crs``, and
``optigeos_frame.crs`` is null.  The readers subtract ``offset_m`` when the member is
there, so they return frame metres either way.
"""
from __future__ import annotations

import csv
import json
import os
import re
from typing import Any, Optional

import numpy as np


def load_demand_csv(path: str) -> np.ndarray:
    """Load a single-column demand series [W]."""
    return np.loadtxt(path, delimiter=",", skiprows=0).ravel()


def write_demand_csv(demand_w: np.ndarray, path: str) -> None:
    np.savetxt(path, np.asarray(demand_w, dtype=float).ravel(), delimiter=",")


def _number(value) -> str:
    """A float as CSV text: exact (``repr``), "nan" for NaN."""
    return repr(float(value))


#: the columns of :func:`write_peaks_csv`
PEAKS_CSV_COLUMNS = ("month", "heat_dp_w", "heat_hours", "heat_end_h", "heat_load_w",
                     "cool_dp_w", "cool_hours", "cool_end_h", "cool_load_w")
#: the columns of :func:`write_peak_temperatures_csv`
PEAK_TEMPERATURES_CSV_COLUMNS = ("time_years", "kind", "month", "year", "hours", "load_w",
                                 "outlet_C", "inlet_C", "shift_h")


def write_peaks_csv(path: str, peaks) -> None:
    """Write peak loads (``backend.models.peaks.PeakLoads``, ground side [W]) as CSV.

    One row per entry: ``month`` is the running number of the month from the start of
    the series (1 = its first month), then per load type the change of the ground load
    during the peak, its duration [h], the end of its window after the month start [h]
    and the ground load during the peak (hours and end 0 and the load "nan" in a month
    without a peak of that type).
    """
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(PEAKS_CSV_COLUMNS)
        for i in range(len(peaks)):
            writer.writerow([
                i + 1,
                _number(peaks.heat_dp[i]), int(peaks.heat_hours[i]), int(peaks.heat_end_h[i]),
                _number(peaks.heat_load_w[i]),
                _number(peaks.cool_dp[i]), int(peaks.cool_hours[i]), int(peaks.cool_end_h[i]),
                _number(peaks.cool_load_w[i]),
            ])


def write_peak_temperatures_csv(path: str, peaks) -> None:
    """Write the fluid temperatures at the peak loads (``backend.models.results.PeakResult``)
    as CSV, one row per peak event: the end of its window [years], ``kind`` ("heating" or
    "cooling"), calendar month (1..12) and operating year, duration [h], ground load [W],
    outlet and inlet [°C] and the shift on a joint run's common step [h]."""
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(PEAK_TEMPERATURES_CSV_COLUMNS)
        for k in range(len(peaks)):
            writer.writerow([
                _number(peaks.time_years[k]),
                "heating" if int(peaks.kind[k]) > 0 else "cooling",
                int(peaks.month[k]), int(peaks.year[k]), int(peaks.hours[k]),
                _number(peaks.load_w[k]), _number(peaks.outlet[k]), _number(peaks.inlet[k]),
                _number(peaks.shift_h[k]),
            ])


# --- positional GeoJSON with its CRS (batch T3) -----------------------------------------
_EPSG = re.compile(r"^\s*EPSG\s*:\s*(\d+)\s*$", re.IGNORECASE)
_FRAME_NOTE = "geometry = run frame + offset_m; properties x/y = run frame"
_LOCAL_NOTE = "local metres without a georeference"


def _georef_epsg(crs) -> Optional[int]:
    """The EPSG code of a georeference's ``crs`` text ("EPSG:32632" -> 32632; another
    CRS text through pyproj), None when it has none."""
    if not crs:
        return None
    match = _EPSG.match(str(crs))
    if match:
        return int(match.group(1))
    try:
        from pyproj import CRS

        return CRS.from_user_input(str(crs)).to_epsg()
    except Exception:  # noqa: BLE001 - an unknown CRS text: no crs member
        return None


def frame_member(georef: Optional[dict]) -> dict:
    """The ``optigeos_frame`` member of a run-folder GeoJSON: ``{"crs", "offset_m", "units",
    "note"}``.  With a georeference ``{"crs", "offset"}`` the geometry is the run frame plus
    ``offset_m`` in ``crs``; without one (or without its CRS) ``crs`` is None and the
    offset (0, 0)."""
    if not georef or not georef.get("crs"):
        return {"crs": None, "offset_m": [0.0, 0.0], "units": "m", "note": _LOCAL_NOTE}
    ox, oy = (georef.get("offset") or (0.0, 0.0))[:2]
    return {"crs": str(georef["crs"]), "offset_m": [float(ox), float(oy)], "units": "m",
            "note": _FRAME_NOTE}


def _offset(georef: Optional[dict]) -> tuple:
    """``(ox, oy)`` [m] the writers add: the georeference's offset ((0, 0) without one)."""
    ox, oy = frame_member(georef)["offset_m"]
    return ox, oy


def _collection(features: list, path: str, georef: Optional[dict]) -> dict:
    """A FeatureCollection named after the file, with the ``crs`` member (when the
    georeference has an EPSG code) and ``optigeos_frame``."""
    fc = {"type": "FeatureCollection", "name": os.path.splitext(os.path.basename(path))[0]}
    member = frame_member(georef)
    epsg = _georef_epsg(member["crs"])
    if epsg is not None:
        fc["crs"] = {"type": "name", "properties": {"name": f"urn:ogc:def:crs:EPSG::{epsg}"}}
    fc["optigeos_frame"] = member
    fc["features"] = features
    return fc


def _shifted(geometry: Any, georef: Optional[dict]) -> Any:
    """A shapely geometry of the run frame in the georeference's CRS (frame + offset)."""
    from shapely.affinity import translate

    ox, oy = _offset(georef)
    return translate(geometry, ox, oy) if (ox or oy) else geometry


def _file_offset(path: str) -> tuple:
    """``optigeos_frame.offset_m`` of a GeoJSON file ((0, 0) without the member)."""
    try:
        with open(path, encoding="utf-8") as f:
            member = json.load(f).get("optigeos_frame") or {}
        ox, oy = (member.get("offset_m") or (0.0, 0.0))[:2]
        return float(ox), float(oy)
    except (OSError, ValueError, TypeError, AttributeError):
        return 0.0, 0.0


def load_positions_geojson(path: str) -> np.ndarray:
    """Load borehole positions as an ``(Nb, 2)`` array from a GeoJSON of Points, in the run's
    frame (``optigeos_frame.offset_m`` subtracted when the file has it)."""
    import geopandas as gpd
    from shapely import get_coordinates

    gdf = gpd.read_file(path)
    xy = np.asarray(get_coordinates(gdf.geometry), dtype=float).reshape(-1, 2)
    ox, oy = _file_offset(path)
    return xy - [ox, oy] if (ox or oy) else xy


def write_positions_geojson(positions: np.ndarray, path: str,
                            georef: Optional[dict] = None) -> None:
    """Write an ``(Nb, 2)`` array of run-frame metres as a GeoJSON Point FeatureCollection
    (``georef``: the run's georeference, see the module notes)."""
    positions = np.asarray(positions, dtype=float).reshape(-1, 2)
    ox, oy = _offset(georef)
    features = [
        {
            "type": "Feature",
            "properties": {"id": i, "x": float(x), "y": float(y)},
            "geometry": {"type": "Point", "coordinates": [float(x) + ox, float(y) + oy]},
        }
        for i, (x, y) in enumerate(positions)
    ]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_collection(features, path, georef), f)


def write_start_layout_geojson(layout: dict, path: str, georef: Optional[dict] = None) -> None:
    """Write a start layout ``{"positions": (N, 2), "cells": [Polygon] or None, "n_pilots",
    "names"}``: one Point feature per borehole (``"kind": "start"``, its number, name and
    pilot flag, ``x`` / ``y`` in metres of the run's frame) and one Polygon feature per cell
    (``"kind": "cell"``, the same number); ``georef``: the run's georeference (the module
    notes)."""
    from shapely import to_geojson

    positions = np.asarray(layout["positions"], dtype=float).reshape(-1, 2)
    cells = layout.get("cells")
    n_pilots = int(layout.get("n_pilots") or 0)
    names = list(layout.get("names") or [])
    ox, oy = _offset(georef)
    features = []
    for i, (x, y) in enumerate(positions):
        props = {"kind": "start", "id": i, "x": float(x), "y": float(y), "pilot": i < n_pilots}
        if i < len(names):
            props["name"] = str(names[i])
        features.append({"type": "Feature", "properties": props,
                         "geometry": {"type": "Point",
                                      "coordinates": [float(x) + ox, float(y) + oy]}})
    for i, cell in enumerate(cells or []):
        features.append({"type": "Feature", "properties": {"kind": "cell", "id": i},
                         "geometry": json.loads(to_geojson(_shifted(cell, georef)))})
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_collection(features, path, georef), f)


def load_polygon_geojson(path: str) -> Any:
    """Load the first geometry from a GeoJSON as a shapely geometry, in the run's frame
    (``optigeos_frame.offset_m`` subtracted when the file has it)."""
    import geopandas as gpd
    from shapely.affinity import translate

    geometry = gpd.read_file(path).geometry.iloc[0]
    ox, oy = _file_offset(path)
    return translate(geometry, -ox, -oy) if (ox or oy) else geometry


def write_polygon_geojson(polygon: Any, path: str, georef: Optional[dict] = None) -> None:
    """Write a single shapely geometry of the run's frame as a GeoJSON FeatureCollection
    (``georef``: the run's georeference, see the module notes)."""
    from shapely import to_geojson

    geom = json.loads(to_geojson(_shifted(polygon, georef)))
    features = [{"type": "Feature", "properties": {}, "geometry": geom}]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(_collection(features, path, georef), f)
