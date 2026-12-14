# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Export of borehole positions in a chosen coordinate reference system (CRS).

One row per borehole: its name, its system, its length, the local X/Y (metres east and
north of the project location, as the plant configuration table shows them), latitude /
longitude (WGS 84) and the coordinates in the chosen CRS (:mod:`gui.core.crs`).

Formats: GeoJSON (as before; the geometry in the chosen CRS with a ``crs`` member, which
GIS programs read), CSV (as before, with more columns) and Shapefile (with its .prj).  The
CRS is named in the file name (``…_EPSG25832.geojson``), in the file and in the message after
saving.  Positions written and read back with :func:`gui.core.crs.to_lonlat` match to well
below a millimetre.

Called by the optimization results window (``OptResultsDialog._export``)::

    position_export.export_positions(
        self, [SystemPositions(name, lonlat, length=..., pilots=...)], base_name="sonden"
    )
"""

from __future__ import annotations

import csv
import json
import os
from dataclasses import dataclass
from typing import Optional, Sequence, Union

import geopandas as gpd
import numpy as np
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QFileDialog, QMessageBox

from gui.core import crs, geo, paths

# the file formats: extension -> file dialog filter
FORMATS = {
    "geojson": "GeoJSON (*.geojson)",
    "csv": "CSV (*.csv)",
    "shp": "Shapefile (*.shp)",
}


def _tr_pos(text: str) -> str:
    return QCoreApplication.translate("PositionExport", text)


@dataclass
class SystemPositions:
    """The boreholes of one BHE system for the export.

    ``lonlat``: (N, 2) longitude / latitude (WGS 84), e.g. ``gui_adapter.result_lonlat``;
    ``length``: the borehole length [m], one for all or one per borehole (None: unknown);
    ``names``: the borehole names (default ``BHE-1`` …); ``pilots``: pilot flags (a column
    only when given).
    """

    name: str
    lonlat: np.ndarray
    length: Union[float, Sequence[float], None] = None
    names: Optional[Sequence[str]] = None
    pilots: Optional[Sequence[bool]] = None

    def count(self) -> int:
        """The number of boreholes."""
        return int(np.asarray(self.lonlat, dtype=float).reshape(-1, 2).shape[0])

    def length_of(self, i: int) -> Optional[float]:
        """The length [m] of borehole ``i`` (None: unknown)."""
        if self.length is None:
            return None
        if np.ndim(self.length) == 0:
            return float(self.length)
        values = list(self.length)
        return float(values[i]) if i < len(values) and values[i] is not None else None


def _metres(value) -> Optional[float]:
    return None if value is None else round(float(value), 3)


def position_rows(systems: Sequence[SystemPositions], epsg, ref=None) -> list[dict]:
    """One dict per borehole: ``id, name, system, length_m, [pilot], x_local_m, y_local_m,
    lat, lon, x, y`` (``x`` / ``y``: the coordinates in ``epsg``; lon / lat for EPSG:4326).
    ``ref``: the (lat, lon) the local X/Y are measured from (default: the project
    location)."""
    epsg = crs.choice(epsg).epsg
    with_pilots = any(system.pilots is not None for system in systems)
    rows = []
    for system in systems:
        lonlat = np.asarray(system.lonlat, dtype=float).reshape(-1, 2)
        xy = crs.from_lonlat(lonlat, epsg)
        names = list(system.names or [])
        pilots = list(system.pilots or [])
        for i, (lon, lat) in enumerate(lonlat):
            x_local, y_local = geo.latlon_to_metres(lat, lon, ref)
            row = {
                "id": len(rows),
                "name": str(names[i]) if i < len(names) else f"BHE-{i + 1}",
                "system": str(system.name),
                "length_m": _metres(system.length_of(i)),
            }
            if with_pilots:
                row["pilot"] = bool(pilots[i]) if i < len(pilots) else False
            row.update(
                {
                    "x_local_m": _metres(x_local),
                    "y_local_m": _metres(y_local),
                    "lat": round(float(lat), 9),
                    "lon": round(float(lon), 9),
                }
            )
            if epsg == crs.WGS84:
                row["x"], row["y"] = row["lon"], row["lat"]
            else:
                row["x"], row["y"] = _metres(xy[i, 0]), _metres(xy[i, 1])
            rows.append(row)
    return rows


def default_file_name(base: str, epsg, ext: str = "geojson") -> str:
    """``"sonden_EPSG25832.geojson"``: the CRS is part of the name."""
    base = "".join(c for c in str(base or "") if c.isalnum() or c in " _-").strip() or "boreholes"
    return f"{base}_EPSG{crs.choice(epsg).epsg}.{ext}"


def _format_of(path: str) -> str:
    ext = os.path.splitext(path)[1].lower().lstrip(".")
    if ext not in FORMATS:
        raise ValueError(f"Unknown export format: {path}")
    return ext


def _write_geojson(path, rows, epsg) -> None:
    """GeoJSON Points in ``epsg``: the ``crs`` member names it (CRS84 for lon/lat)."""
    if epsg == crs.WGS84:
        name = "urn:ogc:def:crs:OGC:1.3:CRS84"
    else:
        name = f"urn:ogc:def:crs:EPSG::{epsg}"
    features = [
        {
            "type": "Feature",
            "properties": row,
            "geometry": {"type": "Point", "coordinates": [row["x"], row["y"]]},
        }
        for row in rows
    ]
    collection = {
        "type": "FeatureCollection",
        "name": f"boreholes_EPSG{epsg}",
        "crs": {"type": "name", "properties": {"name": name}},
        "features": features,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(collection, f, ensure_ascii=False, indent=1)


def _write_csv(path, rows, epsg) -> None:
    """CSV, comma-separated with a decimal point (as before); the columns of the chosen
    CRS carry its code (``easting_EPSG25832``); lat / lon are WGS 84."""
    columns = [key for key in rows[0] if key not in ("id", "x", "y")] if rows else []
    if epsg != crs.WGS84:
        columns += [f"easting_EPSG{epsg}", f"northing_EPSG{epsg}"]
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        for row in rows:
            values = {**row, f"easting_EPSG{epsg}": row["x"], f"northing_EPSG{epsg}": row["y"]}
            writer.writerow(["" if values[key] is None else values[key] for key in columns])


def _write_shapefile(path, rows, epsg) -> None:
    """A Shapefile (field names of at most 10 characters); its .prj names the CRS."""
    data = {key: [row[key] for row in rows] for key in (rows[0] if rows else {})}
    data.pop("id", None)
    if "pilot" in data:
        data["pilot"] = [int(value) for value in data["pilot"]]
    points = gpd.points_from_xy([row["x"] for row in rows], [row["y"] for row in rows])
    frame = gpd.GeoDataFrame(data, geometry=points, crs=f"EPSG:{epsg}")
    frame.to_file(path, driver="ESRI Shapefile", encoding="utf-8")


def write_positions(path: str, systems: Sequence[SystemPositions], epsg, *, ref=None) -> str:
    """Write the boreholes of ``systems`` to ``path`` (format by its extension:
    .geojson, .csv or .shp) in ``epsg``; returns ``path``.  ``ref``: see
    :func:`position_rows`."""
    epsg = crs.choice(epsg).epsg
    kind = _format_of(path)
    rows = position_rows(systems, epsg, ref)
    if not rows:
        raise ValueError("No borehole positions.")
    {"geojson": _write_geojson, "csv": _write_csv, "shp": _write_shapefile}[kind](
        path, rows, epsg
    )
    return path


def saved_message(path: str, count: int, epsg) -> str:
    """The message after saving: where, how many, and in which CRS."""
    return (
        _tr_pos(
            "%1 borehole positions saved to:\n%2\n\nCoordinates: %3.\n"
            "Local X/Y: metres east and north of the project location."
        )
        .replace("%1", str(count))
        .replace("%2", path)
        .replace("%3", crs.describe(epsg))
    )


def export_positions(
    parent,
    systems: Sequence[SystemPositions],
    *,
    base_name: str = "boreholes",
    directory: Optional[str] = None,
) -> Optional[str]:
    """Ask for the CRS and the file, write the positions and say where and in which CRS.

    Returns the path written, or None (nothing to export, cancelled, or an error the
    user was told about)."""
    systems = [system for system in systems if system.count()]
    title = _tr_pos("Export borehole coordinates")
    if not systems:
        QMessageBox.information(parent, title, _tr_pos("No borehole positions."))
        return None
    lonlat = np.vstack([np.asarray(s.lonlat, dtype=float).reshape(-1, 2) for s in systems])
    epsg = crs.choose_crs(
        parent,
        title,
        _tr_pos("Coordinate reference system of the file:"),
        default=crs.suggested_epsg(float(np.mean(lonlat[:, 0]))),
    )
    if epsg is None:
        return None
    start = os.path.join(directory or paths.data_dir(), default_file_name(base_name, epsg))
    filters = ";;".join(list(FORMATS.values()) + [_tr_pos("All files (*)")])
    path, chosen = QFileDialog.getSaveFileName(parent, title, start, filters)
    if not path:
        return None
    if os.path.splitext(path)[1].lower().lstrip(".") not in FORMATS:
        ext = next((key for key, text in FORMATS.items() if text == chosen), "geojson")
        path += f".{ext}"
    try:
        write_positions(path, systems, epsg)
    except (OSError, ValueError, RuntimeError) as exc:
        QMessageBox.warning(
            parent, title, _tr_pos("The file could not be written:\n%1").replace("%1", str(exc))
        )
        return None
    QMessageBox.information(parent, title, saved_message(path, len(lonlat), epsg))
    return path
