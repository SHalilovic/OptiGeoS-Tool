# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Coordinate helpers: keep the GUI's web maps in true lat/lon (EPSG:4326).

The solver works in a *local metric* frame (metres), and several data files use
local metric coordinates that are either untagged or **mislabelled** as
geographic (e.g. a ``CRS84`` tag on values that are clearly metres).  Trusting
such tags puts a 100 m borehole field at ~40° across the Atlantic.

These helpers decide geographic-vs-metric by the coordinate *range* (not the CRS
tag) and anchor local metric geometry to a project reference location so it
renders at the right place on OpenStreetMap.
"""

from __future__ import annotations

import hashlib
import json
import math

import numpy as np

from gui.core import settings
from shapely import get_coordinates
from shapely.geometry import Point, Polygon
from shapely.ops import transform, unary_union

# Fallback project location (lat, lon): Garching, the default of the settings. The *effective*
# anchor comes from the user's settings via settings.project_ref_latlon().
PROJECT_REF_LATLON = (settings.DEFAULTS["project_lat"], settings.DEFAULTS["project_lon"])

_M_PER_DEG_LAT = 111320.0


def _resolve_ref(ref):
    """Use the explicit ref if given, else the configured project location."""
    if ref is not None:
        return ref
    try:
        return settings.project_ref_latlon()
    except Exception:
        return PROJECT_REF_LATLON


def _m_per_deg_lon(lat_deg: float) -> float:
    return 111320.0 * math.cos(math.radians(lat_deg))


def coords_look_metric(coords: np.ndarray) -> bool:
    """True if coordinates are clearly metres, not lat/lon degrees.

    Heuristic: any value outside the lat/lon range, or a spatial extent larger
    than one degree (a real shallow-geothermal site spans far less).
    """
    coords = np.asarray(coords, dtype=float).reshape(-1, 2)
    if coords.shape[0] == 0:
        return False
    xs, ys = coords[:, 0], coords[:, 1]
    if (np.abs(xs) > 180).any() or (np.abs(ys) > 90).any():
        return True
    return (xs.max() - xs.min()) > 1.0 or (ys.max() - ys.min()) > 1.0


def metres_to_lonlat(xy_m: np.ndarray, ref=None) -> np.ndarray:
    """Convert local metric offsets (x=east, y=north) to ``(lon, lat)`` around ref."""
    lat0, lon0 = _resolve_ref(ref)
    xy_m = np.asarray(xy_m, dtype=float).reshape(-1, 2)
    lon = lon0 + xy_m[:, 0] / _m_per_deg_lon(lat0)
    lat = lat0 + xy_m[:, 1] / _M_PER_DEG_LAT
    return np.column_stack([lon, lat])


def latlon_to_metres(lat, lon, ref=None):
    """X is east from longitude, Y is north from latitude, both in metres."""
    lat0, lon0 = _resolve_ref(ref)
    x = (float(lon) - lon0) * _m_per_deg_lon(lat0)
    y = (float(lat) - lat0) * _M_PER_DEG_LAT
    return float(x), float(y)


def metres_to_latlon_pairs(xy_m: np.ndarray, ref=None):
    """Like :func:`metres_to_lonlat` but returns a list of ``[lat, lon]`` (folium order)."""
    lonlat = metres_to_lonlat(xy_m, ref)
    return [[float(lat), float(lon)] for lon, lat in lonlat]


# ---------------------------------------------------------------------------
# The project location (the pin: ``meta.lat`` / ``meta.lon`` of the project) and where the
# maps of the BHE systems open.  Points are ``[lat, lon]`` in degrees (WGS 84); distances
# are great-circle distances on a sphere of the mean earth radius (haversine).
# ---------------------------------------------------------------------------
#: a pin farther than this [km] from the BHE systems is treated as "not really set" (a
#: leftover default): the maps open at the systems and say so.  At 10 km the extra distance
#: error of the pin frame (about 0.018 % per km) reaches the frame's own error (~0.2 %).
FAR_KM = 10.0
#: other BHE systems this close [km] to the pin are fitted into the first view of a map
NEAR_KM = 0.5
_EARTH_RADIUS_KM = 6371.0088


def _latlon(point):
    """``[lat, lon]`` as floats, or None (missing, not a number, out of range)."""
    try:
        lat, lon = float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if abs(lat) > 90.0 or abs(lon) > 180.0:
        return None
    return [lat, lon]


def _latlon_list(points):
    """The valid ``[lat, lon]`` of ``points`` (others are left out)."""
    out = []
    for point in points or []:
        latlon = _latlon(point)
        if latlon is not None:
            out.append(latlon)
    return out


def _distances_km(pin, points) -> np.ndarray:
    """Great-circle distances [km] from ``pin`` to each of ``points`` (valid ``[lat, lon]``)."""
    lat1, lon1 = math.radians(pin[0]), math.radians(pin[1])
    pts = np.radians(np.asarray(points, dtype=float).reshape(-1, 2))
    lat2, lon2 = pts[:, 0], pts[:, 1]
    h = (
        np.sin((lat2 - lat1) / 2.0) ** 2
        + math.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2.0) ** 2
    )
    return 2.0 * _EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(h, 0.0, 1.0)))


def distance_km(a, b) -> float:
    """Great-circle distance [km] between ``a`` and ``b`` (``[lat, lon]`` each)."""
    pa, pb = _latlon(a), _latlon(b)
    if pa is None or pb is None:
        raise ValueError(f"not a latitude / longitude: {a!r}, {b!r}")
    return float(_distances_km(pa, [pb])[0])


def bbox(points):
    """``[[south, west], [north, east]]`` of the valid ``[lat, lon]`` points, or None."""
    pts = _latlon_list(points)
    if not pts:
        return None
    lats = [p[0] for p in pts]
    lons = [p[1] for p in pts]
    return [[min(lats), min(lons)], [max(lats), max(lons)]]


def config_points(config):
    """``[[lat, lon], ...]`` of a BHE system (its saved configuration state): the outer-ring
    vertices of every area part and the BHE table rows with numeric coordinates."""
    points = []
    for part in area_parts(config):
        if part and len(part[0]) >= 3:
            points.extend(_latlon_list(part[0]))
    points.extend(_latlon_list([(lat, lon) for _name, lat, lon in _table_points(config)]))
    return points


def _context_systems(context):
    """The system dicts of a map context (``ProjectWindow.map_context``)."""
    if not isinstance(context, dict):
        return []
    return [s for s in context.get("systems") or [] if isinstance(s, dict)]


def _system_points(system):
    """``[[lat, lon], ...]`` of one system of a map context: its points and area vertices."""
    points = _latlon_list(system.get("points"))
    for part in system.get("parts") or []:
        for ring in part or []:
            points.extend(_latlon_list(ring))
    return points


def context_points(context):
    """``[[lat, lon], ...]`` of all systems of a map context (``{"pin", "systems"}``): their
    ``points`` and the vertices of their area parts."""
    points = []
    for system in _context_systems(context):
        points.extend(_system_points(system))
    return points


def distance_to_points_km(pin, points):
    """Distance [km] from ``pin`` to the nearest of ``points``; None without a pin or points."""
    pin = _latlon(pin) if pin is not None else None
    pts = _latlon_list(points)
    if pin is None or not pts:
        return None
    return float(_distances_km(pin, pts).min())


def _point_groups(others):
    """``others`` of :func:`map_start_view` as a list of point groups: a map context gives
    one group per system, a list of groups stays, a flat list of points gives one group per
    point."""
    if isinstance(others, dict):
        groups = [_system_points(s) for s in _context_systems(others)]
        return [g for g in groups if g]
    groups = []
    for item in others or []:
        latlon = _latlon(item)
        if latlon is not None:
            groups.append([latlon])
            continue
        try:
            group = _latlon_list(item)
        except TypeError:
            group = []
        if group:
            groups.append(group)
    return groups


def _fitted_view(points, source, zoom):
    """The view that fits ``points``: their bounds, or their one place at ``zoom``."""
    box = bbox(points)
    (south, west), (north, east) = box
    centre = [(south + north) / 2.0, (west + east) / 2.0]
    bounds = None if (south == north and west == east) else box
    return {"source": source, "bounds": bounds, "centre": centre, "zoom": zoom}


def map_start_view(own, pin, others, default=None) -> dict:
    """Where a map of a BHE system opens.

    ``own``: ``[[lat, lon], ...]`` of this system (:func:`config_points`); ``pin``: the
    project location ``[lat, lon]`` or None; ``others``: the other BHE systems, as a map
    context (``{"systems": [...]}``), a list of point lists (one per system) or a flat list
    of points; ``default``: ``[lat, lon]`` for a map with nothing at all (the configured
    project location when None).

    Rule: (1) the system's own area and BHEs, fitted (one point: zoom 19); (2) else the pin
    at zoom 18, with the other systems within :data:`NEAR_KM` fitted in; (3) else, or when
    the pin is more than :data:`FAR_KM` from the other systems, their areas and BHEs,
    fitted; (4) else ``default`` at zoom 18.  ``pin_km`` is the distance from the pin to
    the own points (case 1) or to the other systems (else), None without one of them.

    Returns ``{"source": "own" | "pin" | "others" | "default", "bounds": [[s, w], [n, e]]
    | None, "centre": [lat, lon] | None, "zoom": int | None, "pin_km": float | None}``.
    """
    own_pts = _latlon_list(own)
    pin = _latlon(pin) if pin is not None else None
    groups = _point_groups(others)
    other_pts = [p for group in groups for p in group]
    if own_pts:
        view = _fitted_view(own_pts, "own", 19)
        view["pin_km"] = distance_to_points_km(pin, own_pts)
        return view
    pin_km = distance_to_points_km(pin, other_pts)
    if pin is not None and (pin_km is None or pin_km <= FAR_KM):
        near = []
        for group in groups:
            km = distance_to_points_km(pin, group)
            if km is not None and km <= NEAR_KM:
                near.extend(group)
        bounds = _fitted_view([pin] + near, "pin", 18)["bounds"] if near else None
        return {"source": "pin", "bounds": bounds, "centre": pin, "zoom": 18, "pin_km": pin_km}
    if other_pts:
        view = _fitted_view(other_pts, "others", 19)
        view["pin_km"] = pin_km
        return view
    centre = _latlon(default) if default is not None else None
    if centre is None:
        centre = _latlon(_resolve_ref(None)) or list(PROJECT_REF_LATLON)
    return {"source": "default", "bounds": None, "centre": centre, "zoom": 18, "pin_km": None}


def format_latlon(lat, lon, digits=6) -> str:
    """``"48.262000° N, 11.668000° E"`` (S / W for negative values)."""
    digits = max(0, int(digits))

    def part(value, positive, negative):
        text = f"{abs(float(value)):.{digits}f}"
        side = negative if float(value) < 0.0 and float(text) != 0.0 else positive
        return f"{text}° {side}"

    return f"{part(lat, 'N', 'S')}, {part(lon, 'E', 'W')}"


# ---------------------------------------------------------------------------
# Available area ("Freifläche")
#
# The plant configuration stores the area as ``area_polygons``: a list of parts,
# each part a list of rings (outer ring first, then holes), each ring a list of
# ``[lat, lon]``.  ``freiflaeche_coords`` keeps the outer ring of the largest
# part for code that only understands a single polygon.
# ---------------------------------------------------------------------------
def area_parts(config):
    """The saved area as a list of parts (see above); older saves have one part."""
    config = config or {}
    parts = config.get("area_polygons")
    if parts:
        return parts
    ring = config.get("freiflaeche_coords") or []
    return [[ring]] if len(ring) >= 3 else []


def parts_to_geometry(parts):
    """Shapely (Multi)Polygon in (lon, lat) from area parts, or ``None``."""
    polys = []
    for part in parts or []:
        rings = [[(float(lon), float(lat)) for lat, lon in ring] for ring in part if len(ring) >= 3]
        if not rings:
            continue
        poly = Polygon(rings[0], rings[1:])
        polys.append(poly if poly.is_valid else poly.buffer(0))
    if not polys:
        return None
    return unary_union(polys)


def geometry_to_parts(geom):
    """Area parts from a shapely (Multi)Polygon in (lon, lat); largest part first."""
    if geom is None or geom.is_empty:
        return []
    polys = [
        g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty
    ]
    polys.sort(key=lambda p: p.area, reverse=True)

    def ring(r):
        return [[float(y), float(x)] for x, y in r.coords]

    return [[ring(p.exterior)] + [ring(h) for h in p.interiors] for p in polys]


def area_geometry(config):
    """The saved available area as a shapely (Multi)Polygon in (lon, lat), or ``None``."""
    return parts_to_geometry(area_parts(config))


def area_key(parts) -> str:
    """A short fingerprint of area parts: saved sensor locations remember the area they
    were placed for, so a later change of the area shows."""
    rounded = [
        [[[round(float(v), 9) for v in point] for point in ring] for ring in part]
        for part in parts or []
    ]
    return hashlib.sha1(json.dumps(rounded, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def filled_centroids(parts):
    """``(centre, apexes)`` as ``[lat, lon]``: the centroid of the whole area and of each of
    its parts, holes filled (where the map draws the groundwater arrow and the downstream
    sensor cones start); ``(None, [])`` without an area."""
    geom = parts_to_geometry(parts)
    if geom is None or geom.is_empty:
        return None, []
    filled = [
        Polygon(p.exterior) for p in getattr(geom, "geoms", [geom]) if p.geom_type == "Polygon"
    ]
    if not filled:
        return None, []

    def latlon(point):
        return [float(point.y), float(point.x)]

    return latlon(unary_union(filled).centroid), [latlon(p.centroid) for p in filled]


def has_area(config) -> bool:
    """True when the plant configuration has an available area the calculation can use."""
    try:
        area = area_geometry(config)
    except (ValueError, IndexError, TypeError):
        return False
    return area is not None and not area.is_empty


def points_outside_area(points, area):
    """Names of ``(name, lat, lon)`` points outside ``area`` (shapely geometry in lon/lat)."""
    if area is None or area.is_empty:
        return []
    return [name for name, lat, lon in points if not area.covers(Point(lon, lat))]


def _table_points(config):
    """``[(name, lat, lon)]`` of the saved BHE table rows with numeric coordinates."""
    points = []
    for row in (config or {}).get("table_data") or []:
        try:
            lat = float(str(row[1]).replace(",", "."))
            lon = float(str(row[2]).replace(",", "."))
        except (ValueError, IndexError, TypeError):
            continue
        points.append((str(row[0]), lat, lon))
    return points


def bhes_outside_area(config):
    """Names of the saved BHEs (plant configuration state) outside its available area."""
    return points_outside_area(_table_points(config), area_geometry(config))


# ---------------------------------------------------------------------------
# The property boundary: the drawn area is the property; boreholes keep a minimum
# distance to its boundary (its exterior and the edges of cut-out parts), the band
# closer than that is not available for boreholes.  Computed in the plant
# configuration's metric frame (:func:`latlon_to_metres`, the X/Y of its table).
# ---------------------------------------------------------------------------
def metric_area(parts, ref=None):
    """The area parts as one shapely geometry in metres (x east, y north), or ``None``."""
    ref = _resolve_ref(ref)
    polys = []
    for part in parts or []:
        rings = [
            [latlon_to_metres(lat, lon, ref) for lat, lon in ring]
            for ring in part
            if len(ring) >= 3
        ]
        if not rings:
            continue
        poly = Polygon(rings[0], rings[1:])
        polys.append(poly if poly.is_valid else poly.buffer(0))
    if not polys:
        return None
    area = unary_union(polys)
    return None if area.is_empty else area


def _metric_to_parts(geom, ref=None):
    """Area parts (``[[ring [lat, lon], ...], ...]``) of a metric (Multi)Polygon."""
    if geom is None or geom.is_empty:
        return []
    polys = [
        g for g in getattr(geom, "geoms", [geom]) if g.geom_type == "Polygon" and not g.is_empty
    ]

    def ring(r):
        return metres_to_latlon_pairs(np.asarray(r.coords, dtype=float), ref)

    return [[ring(p.exterior)] + [ring(h) for h in p.interiors] for p in polys]


def _distance(value):
    """A distance [m] > 0 from ``value``, else None."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0.0 else None


def boundary_band(parts, distance, ref=None):
    """The part of the area closer than ``distance`` [m] to its boundary, as area parts in
    ``[lat, lon]`` (the band not available for boreholes); ``[]`` without an area or for a
    distance of 0 or less."""
    distance = _distance(distance)
    ref = _resolve_ref(ref)
    area = metric_area(parts, ref) if distance is not None else None
    if area is None:
        return []
    return _metric_to_parts(area.difference(area.buffer(-distance)), ref)


#: tolerance [m] of the distance checks of the System configuration (BHE distance, property
#: distance): positions are saved with 9 decimals (~0.1 mm), and the table frame (project
#: location, 111 320 m per degree) reads distances up to ~0.2 % short while the solver and
#: the initial layout keep the distances in UTM.  A shortfall below
#: :func:`distance_tol` is not reported.
DISTANCE_TOL = 1e-3
DISTANCE_REL_TOL = 0.005


def distance_tol(distance) -> float:
    """The tolerance [m] of a distance check: ``max(DISTANCE_TOL, DISTANCE_REL_TOL · d)``."""
    distance = _distance(distance)
    if distance is None:
        return DISTANCE_TOL
    return max(DISTANCE_TOL, DISTANCE_REL_TOL * distance)


def close_pairs(points, distance, ref=None, tol=None):
    """Pairs of ``(name, lat, lon)`` points closer than ``distance`` [m] in the table's
    metric frame (:func:`latlon_to_metres` around ``ref``): ``[(name_a, name_b, metres)]``,
    closest first (ties in input order, ``name_a`` before ``name_b`` in the input); ``[]``
    for fewer than two points or a distance that is not > 0.  A pair counts when its
    distance is below ``distance - tol`` (``tol`` None: :func:`distance_tol`)."""
    distance = _distance(distance)
    if distance is None:
        return []
    names, lats, lons = [], [], []
    for name, lat, lon in points or []:
        try:
            lat, lon = float(lat), float(lon)
        except (TypeError, ValueError):
            continue
        if math.isfinite(lat) and math.isfinite(lon):
            names.append(str(name))
            lats.append(lat)
            lons.append(lon)
    if len(names) < 2:
        return []
    limit = distance - (distance_tol(distance) if tol is None else float(tol))
    if not limit > 0.0:
        return []
    lat0, lon0 = _resolve_ref(ref)
    # the formula of latlon_to_metres (the table's X / Y), for all points at once
    xy = np.column_stack(
        [
            (np.asarray(lons) - lon0) * _m_per_deg_lon(lat0),
            (np.asarray(lats) - lat0) * _M_PER_DEG_LAT,
        ]
    )
    from scipy.spatial import cKDTree  # pylint: disable=import-outside-toplevel

    pairs = cKDTree(xy).query_pairs(limit, output_type="ndarray")
    if len(pairs) == 0:
        return []
    first, second = pairs[:, 0], pairs[:, 1]
    gaps = np.hypot(xy[first, 0] - xy[second, 0], xy[first, 1] - xy[second, 1])
    keep = gaps < limit
    first, second, gaps = first[keep], second[keep], gaps[keep]
    order = np.lexsort((second, first, gaps))
    return [(names[first[k]], names[second[k]], float(gaps[k])) for k in order]


def bhes_too_close(config, distance, ref=None):
    """Pairs of the saved BHEs (System configuration state) closer than ``distance`` [m]:
    :func:`close_pairs` of its table rows."""
    return close_pairs(_table_points(config), distance, ref)


def points_near_boundary(points, parts, distance, ref=None, tol=None):
    """Names of ``(name, lat, lon)`` points inside the area but closer than ``distance`` [m]
    to its boundary (points outside are not listed here: :func:`points_outside_area`); a
    point counts when it is closer than ``distance - tol`` (``tol`` None:
    :func:`distance_tol`)."""
    distance = _distance(distance)
    ref = _resolve_ref(ref)
    area = metric_area(parts, ref) if distance is not None else None
    if area is None:
        return []
    tol = distance_tol(distance) if tol is None else float(tol)
    edge = area.boundary
    out = []
    for name, lat, lon in points:
        p = Point(*latlon_to_metres(lat, lon, ref))
        if area.covers(p) and edge.distance(p) < distance - tol:
            out.append(name)
    return out


def bhes_near_boundary(config, distance, ref=None):
    """Names of the saved BHEs (plant configuration state) inside the area but closer than
    ``distance`` [m] to the property boundary."""
    return points_near_boundary(_table_points(config), area_parts(config), distance, ref)


def needs_crs_choice(gdf) -> bool:
    """True when an import file's coordinates look metric but it has no usable CRS: no
    tag, or a geographic one (a GeoJSON without a ``crs`` member reads as WGS 84).  The
    import then asks for the CRS (:func:`gui.core.crs.choose_import_crs`); without an
    answer the file is placed at the project location as before."""
    if not coords_look_metric(get_coordinates(gdf.geometry)):
        return False
    return not (gdf.crs is not None and getattr(gdf.crs, "is_projected", False))


def _file_crs(gdf) -> dict:
    """``{"crs": "EPSG:…" or "", "name": …}`` of the CRS a file carries."""
    try:
        epsg = gdf.crs.to_epsg()
    except (AttributeError, ValueError, TypeError):
        epsg = None
    return {"crs": f"EPSG:{epsg}" if epsg else "", "name": str(getattr(gdf.crs, "name", ""))}


def reproject_gdf_with_crs(gdf, ref=None, assume_crs=None):
    """``(gdf in EPSG:4326, used)``, robust to wrong/missing CRS tags.

    - Coordinates that look geographic are kept (tagging 4326 if untagged).
    - A genuine *projected* CRS with metric coordinates is reprojected properly
      (preserves the true world location).
    - Metric coordinates that are untagged or falsely tagged geographic are read in
      ``assume_crs`` (an EPSG code the user chose, :func:`needs_crs_choice`); without
      one they are recentred and anchored to ``ref`` so they map to the project location.

    ``used`` says how the file was read, for the message to the user
    (:func:`gui.core.crs.describe_import`): ``{"mode": "geographic" | "file" | "chosen" |
    "local", "epsg", "crs", "name"}``.
    """

    coords = get_coordinates(gdf.geometry)
    if not coords_look_metric(coords):
        # Plausibly geographic already.
        used = {"mode": "geographic", "epsg": 4326, "crs": "EPSG:4326", "name": ""}
        if gdf.crs is None:
            return gdf.set_crs(4326, allow_override=True), used
        try:
            return gdf.to_crs(4326), used
        except Exception:
            return gdf.set_crs(4326, allow_override=True), used

    # Coordinates look metric.
    if gdf.crs is not None and getattr(gdf.crs, "is_projected", False):
        # A real projected CRS (e.g. UTM) -> proper reprojection keeps location.
        try:
            return gdf.to_crs(4326), {"mode": "file", "epsg": None, **_file_crs(gdf)}
        except Exception:
            pass

    if assume_crs:
        # untagged metres in the CRS the user chose
        placed = gdf.set_crs(int(assume_crs), allow_override=True).to_crs(4326)
        code = f"EPSG:{int(assume_crs)}"
        return placed, {"mode": "chosen", "epsg": int(assume_crs), "crs": code, "name": ""}
    return _recentre(gdf, coords, ref), {"mode": "local", "epsg": None, "crs": "", "name": ""}


def reproject_gdf_to_latlon(gdf, ref=None, assume_crs=None):
    """The GeoDataFrame in EPSG:4326 (:func:`reproject_gdf_with_crs` without ``used``)."""
    return reproject_gdf_with_crs(gdf, ref, assume_crs)[0]


def _recentre(gdf, coords, ref=None):
    """Local metric coordinates without a usable georeference, placed at ``ref``."""
    # Local metric with no usable georeference -> recentre + anchor to ref.
    # Use the bounding-box centre (robust to duplicated/closing vertices, which
    # would bias a plain coordinate mean).
    cx = float((coords[:, 0].min() + coords[:, 0].max()) / 2)
    cy = float((coords[:, 1].min() + coords[:, 1].max()) / 2)
    lat0, lon0 = _resolve_ref(ref)
    m_lon = _m_per_deg_lon(lat0)

    def _fn(x, y, z=None):
        lon = lon0 + (np.asarray(x) - cx) / m_lon
        lat = lat0 + (np.asarray(y) - cy) / _M_PER_DEG_LAT
        return (lon, lat)

    new_geoms = [transform(_fn, g) for g in gdf.geometry]
    out = gdf.copy()
    out = out.set_geometry(new_geoms)
    return out.set_crs(4326, allow_override=True)
