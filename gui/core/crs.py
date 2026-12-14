# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The coordinate reference systems (CRS) the user can choose, and their transforms.

Used by the export of borehole positions (:mod:`gui.core.position_export`) and by the
import of area / BHE files that carry no CRS (:mod:`gui.core.geo`,
``ConfigDialog.import_polygon_shapefile``).  The list: WGS 84 (EPSG:4326), ETRS89 / UTM
zones 32N and 33N (EPSG:25832, 25833) and DHDN / Gauss-Krüger zones 3 and 4 (EPSG:31467,
31468).  The transforms go through pyproj, always in x/y order (longitude, latitude;
easting, northing).

The DHDN systems lie on another datum: without the BeTA2007 grid file, pyproj shifts it
with a 7-parameter transform, good to about 1 m.  A position written and read back with the
same transform matches to well below a millimetre.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from pyproj import Transformer
from pyproj.enums import TransformDirection
from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication
from PySide6.QtWidgets import QInputDialog

from gui.core import settings

WGS84 = 4326
# the import choice "local metres": the file is placed at the project location (no CRS)
LOCAL = 0


def _tr_crs(text: str) -> str:
    return QCoreApplication.translate("Crs", text)


@dataclass(frozen=True)
class CrsChoice:
    """One CRS of the list: its EPSG code and its name (English source text)."""

    epsg: int
    name: str

    @property
    def code(self) -> str:
        """``"EPSG:25832"``."""
        return f"EPSG:{self.epsg}"

    @property
    def geographic(self) -> bool:
        """True for latitude / longitude (WGS 84), False for metres."""
        return self.epsg == WGS84

    def label(self) -> str:
        """``"ETRS89 / UTM zone 32N (EPSG:25832)"`` in the current language."""
        return f"{_tr_crs(self.name)} ({self.code})"


CHOICES = (
    CrsChoice(WGS84, QT_TRANSLATE_NOOP("Crs", "WGS 84, latitude / longitude")),
    CrsChoice(25832, QT_TRANSLATE_NOOP("Crs", "ETRS89 / UTM zone 32N")),
    CrsChoice(25833, QT_TRANSLATE_NOOP("Crs", "ETRS89 / UTM zone 33N")),
    CrsChoice(31467, QT_TRANSLATE_NOOP("Crs", "DHDN / Gauss-Krüger zone 3")),
    CrsChoice(31468, QT_TRANSLATE_NOOP("Crs", "DHDN / Gauss-Krüger zone 4")),
)
_BY_EPSG = {choice.epsg: choice for choice in CHOICES}


def choice(epsg) -> CrsChoice:
    """The :class:`CrsChoice` of ``epsg`` (ValueError when it is not in the list)."""
    try:
        return _BY_EPSG[int(epsg)]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"CRS not offered: {epsg!r}") from exc


def describe(epsg) -> str:
    """The CRS as the user is told it: ``"ETRS89 / UTM zone 32N (EPSG:25832)"``."""
    return choice(epsg).label()


def suggested_epsg(lon=None) -> int:
    """The UTM zone of a site at longitude ``lon`` (zone 32N west of 12° E, else 33N); the
    configured project location when ``lon`` is None."""
    if lon is None:
        lon = settings.project_ref_latlon()[1]
    try:
        return 25832 if float(lon) < 12.0 else 25833
    except (TypeError, ValueError):
        return 25832


@lru_cache(maxsize=None)
def _transformer(epsg: int) -> Transformer:
    """WGS 84 lon/lat -> ``epsg`` (x/y order); the inverse direction reads back."""
    return Transformer.from_crs(WGS84, int(epsg), always_xy=True)


def from_lonlat(lonlat, epsg) -> np.ndarray:
    """(N, 2) lon/lat (WGS 84) -> (N, 2) x/y in ``epsg`` (lon/lat again for EPSG:4326)."""
    lonlat = np.asarray(lonlat, dtype=float).reshape(-1, 2)
    epsg = choice(epsg).epsg
    if epsg == WGS84 or lonlat.shape[0] == 0:
        return lonlat.copy()
    x, y = _transformer(epsg).transform(lonlat[:, 0], lonlat[:, 1])
    return np.column_stack([np.asarray(x, dtype=float), np.asarray(y, dtype=float)])


def to_lonlat(xy, epsg) -> np.ndarray:
    """(N, 2) x/y in ``epsg`` -> (N, 2) lon/lat (WGS 84); the exact inverse of
    :func:`from_lonlat`."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    epsg = choice(epsg).epsg
    if epsg == WGS84 or xy.shape[0] == 0:
        return xy.copy()
    lon, lat = _transformer(epsg).transform(
        xy[:, 0], xy[:, 1], direction=TransformDirection.INVERSE
    )
    return np.column_stack([np.asarray(lon, dtype=float), np.asarray(lat, dtype=float)])


def describe_import(used: dict) -> str:
    """How an imported file was placed (``geo.reproject_gdf_with_crs``'s ``used``)."""
    mode = (used or {}).get("mode")
    code = (used or {}).get("crs") or ""
    if mode == "chosen":
        return _tr_crs("%1, as chosen").replace("%1", describe(used["epsg"]))
    if mode == "file":
        name = (used or {}).get("name") or code
        if code and code not in name:
            name = f"{name} ({code})"
        return _tr_crs("%1, from the file").replace("%1", name)
    if mode == "geographic":
        return describe(WGS84)
    return _tr_crs("Local metres, placed at the project location (no CRS)")


def choose_crs(parent, title: str, text: str, *, default=None):
    """Ask for one CRS of the list; its EPSG code, or None when the user cancels."""
    labels = [item.label() for item in CHOICES]
    codes = [item.epsg for item in CHOICES]
    start = codes.index(default) if default in codes else 0
    picked, ok = QInputDialog.getItem(parent, title, text, labels, start, False)
    if not ok:
        return None
    return codes[labels.index(picked)]


def choose_import_crs(parent, *, default=LOCAL):
    """Ask the CRS of an import file that has none (its values are metres): one of the
    list, or :data:`LOCAL` (placed at the project location, as before).  None: cancelled."""
    local = _tr_crs("Local metres: place the file at the project location")
    labels = [local] + [item.label() for item in CHOICES if not item.geographic]
    codes = [LOCAL] + [item.epsg for item in CHOICES if not item.geographic]
    start = codes.index(default) if default in codes else 0
    picked, ok = QInputDialog.getItem(
        parent,
        _tr_crs("Coordinate reference system"),
        _tr_crs(
            "The file has no coordinate reference system and its coordinates are in metres. "
            "In which system are they?"
        ),
        labels,
        start,
        False,
    )
    if not ok:
        return None
    return codes[labels.index(picked)]
