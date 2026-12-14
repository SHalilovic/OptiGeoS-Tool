# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build backend configs from the GUI's per-array state.

Values the user actually enters in the input dialogs drive the run.  Where a
field has not been captured yet, the project default template fills the gap.

Sources, in priority order:

* **parameters** - the default template (``data/default_parameters.yaml``),
  overridden field-by-field with values from the **BHE dialog**
  (``array_states['ews']`` -> bhe/grout/fluid) and the **configuration dialog**
  (``array_states['config']['depth']`` -> borehole length);
* **positions**  - the configuration dialog's borehole table (lat/lon) only,
  reprojected to a local metric frame (the solver works in metres).  A
  simulation without rows stops with a set-up message;
* **polygon**    - the configuration dialog's free-area polygon only.  A length
  optimization without one runs without the soil limit at the boundary (with a
  note); a system design without one stops with a set-up message;
* **sensors**    - the soil limit at the boundary is checked at the sensor locations
  saved in the configuration dialog (``config["sensors"]``), else every 10 m on
  the exterior of the area;
* **start layout** - a system design starts from the start layout computed in the
  configuration dialog (``config["start_layout"]``,
  :func:`compute_start_layout_for_config`) while it is fresh, from the table positions
  with new cells when it is outdated (:func:`start_layout_status`), and stops with a
  set-up message without one;
* **demand**     - the profile imported in the demand dialog (8760 hourly, 365
  daily or 12 monthly values per year; a leap year's 8784 / 366 values lose
  29 February, with a note) only; a template that heats and cools in the same
  month keeps both (``profile_heat`` / ``profile_cool``, :func:`profile_split`).
  A building load is converted by :mod:`gui.core.demand_model` (batch T2: free cooling,
  chiller or both, monthly COP / EER; without those keys exactly as before).
  Domestic hot water (``dhw`` on, off by default) adds a constant ground load
  (:func:`dhw_load`: the annual total spread over all hours, × (1 − 1/COP_DHW)), or with
  ``dhw_source`` "profile" a column of the imported file per value, also to a profile
  entered as ground load; with "Repeat the last year"
  (``repeat_last_year``) a profile of 2 to N − 1 whole years is extended to the N
  operating years (:func:`extended_profile` for displays).
  The monthly table of the demand window writes its energies as a monthly profile
  (the same keys); its peak loads (``monthly_peaks``, :func:`plant_peaks`) are added
  to the monthly steps as short pulses, the monthly energy kept.  Without a profile
  the run stops with a set-up message;
* **time step**  - the plant's one time step (``simparams["dt"]`` [s], the
  optimization settings keep a copy), see :func:`time_step_setting`; a coarser
  load profile sets a coarser calculation step (:mod:`backend.models.timestep`);
* **soil**       - the subsurface layers averaged down to the averaging depth
  (:func:`effective_soil_properties`; the deepest layer is extended below the table):
  a simulation over the plant's borehole length, an optimization down to the
  reference depth of the subsurface form, else its start length (the final check
  averages again at the optimized length, :func:`soil_averaging_depth`).  In a joint
  run each BHE system keeps its own averaging depth (:func:`plant_soil_depth`,
  ``SystemSpec.soil_depth``).  The undisturbed ground temperature follows the layers
  (``soil["geothermal_profile"]``, :func:`backend.models.soil_profile.geothermal_profile`);
  groundwater acts only in the layers marked as aquifer (batch P2, decision 6):
  the calculation uses v_eff = v · h_aq / L at the averaging depth L, again at the final
  length in the final check (:func:`groundwater_record`, :func:`aquifer_note`; a joint run
  has one velocity, v · the smallest aquifer share of its systems), and groundwater on with
  v not 0 and no layer marked blocks the calculation (``gui.core.input_rules``);
  "Re-optimize fully" (:func:`rerun_spec`) takes the corrected length of a result as the
  reference depth of one run and starts from its positions;
* **flow**       - the BHE window's volume flow, or a fixed temperature spread (heating and
  cooling, :func:`flow_rate_from_state`), optionally as a variable flow that holds the
  spread every hour (:func:`flow_control_from_state`).

Every source decision is recorded in ``notes`` so the UI can show the user which
inputs are their own data and which are still defaults.  Notes and set-up
messages are in the app language (:func:`_tr`, English without a translator) and
language-neutral (batch T3): each note is a ``backend.i18n.UiText`` that remembers its
English source and values, so a stored run shows its notes in the current language,
the report in its own and the run folder in English.  A BHE system's name goes in front
with :func:`_named` and notes are joined with ``ui_join`` (an f-string or ``str.join``
would keep only the text).

Batch P1: every run builder first checks the inputs (:func:`check_inputs`, the rules of
:mod:`gui.core.input_rules`, the same the forms, the project summary and the cards use) and
stops with one set-up message listing every problem; a value that is not blank but not a
number is never replaced by the template's (a blank optional field still is, with a note).
Numbers are read by :func:`gui.core.numbers.parse_number` (:func:`safe_float`).

The groundwater helpers of the Subsurface window (``GROUNDWATER_DARCY_KEY``,
``WATER_HEAT_CAPACITY``, ``darcy_factor``, ``velocity_from_darcy``, ``velocity_text``) are
re-exported from :mod:`gui.core.groundwater`; the Darcy velocity q is no calculation input
(:func:`parameters_from_state` reads only v).
"""

from __future__ import annotations

import copy
import os
from typing import Optional

import numpy as np
from PySide6.QtCore import QCoreApplication
from backend.adapters import params_builder
import geopandas as gpd
from shapely import get_coordinates
from shapely.affinity import translate
from shapely.ops import transform as shp_transform
import logging
from dataclasses import dataclass
from database.connection import STORE_ERRORS
from database.materials_store import load_materials as load_material_rows
from database.materials_store import save_material as save_material_row
from database.materials_store import shipped_materials
from gui.core import demand_model
from gui.core import flow_direction
from gui.core import geo
from gui.core import monthly_table
from gui.core import pipe_spacing
from gui.core.numbers import EMPTY as _EMPTY, INVALID as _INVALID, parse_number
from shapely.geometry import Point
from backend.models.config import SimulationConfig
from backend.models.config import OptimizationConfig, SolverOptions
from backend.models import timestep
from backend.models.flow import DEFAULT_MIN_FLOW_PERCENT, FlowControl
from backend.models.peaks import PeakLoads, design_loads_w
from backend.models.soil_profile import average_layers, average_summary, geothermal_profile
from backend.models.soil_profile import aquifer_share, groundwater_at, joint_share
from backend.i18n import as_ui_text, decode_note, encode_note, in_english, ui_join
# the Darcy helper of the Subsurface window (batch T3), re-exported for the GUI
from gui.core.groundwater import (  # pylint: disable=unused-import  # noqa: F401 (re-exports)
    GROUNDWATER_DARCY_KEY,
    WATER_HEAT_CAPACITY,
    darcy_factor,
    velocity_from_darcy,
    velocity_text,
)
import pandas as pd
import math

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_DEFAULT_PARAMS = os.path.join(_PROJECT_ROOT, "data", "default_parameters.yaml")

# Borehole count the template flow rate (``flow_rate_fluid`` in
# data/default_parameters.yaml) is set for.
_REFERENCE_BOREHOLES = 25


def _tr(text: str) -> str:
    """``text`` in the app language: set-up messages and notes (a template is filled in after).

    A ``backend.i18n.UiText``: the same string, which also remembers its English source and
    the context "GuiAdapter", so a note made from it can be shown again in another language
    (batch T3)."""
    return as_ui_text(QCoreApplication.translate("GuiAdapter", text), text, "GuiAdapter")


def _named(name, note) -> str:
    """``"{name}: {note}"``: a BHE system's note with its name in front, both kept as they
    were made (``backend.i18n.ui_join``; an f-string would keep only the text)."""
    return ui_join(": ", [str(name), str(note)])


def default_parameters() -> dict:
    """Load the default parameter template from YAML."""
    return params_builder.load_nested_yaml(_DEFAULT_PARAMS)


# ----------------------------------------------------------------------
# Small helpers
# ----------------------------------------------------------------------
def safe_float(text) -> Optional[float]:
    """A finite number from GUI text (a decimal comma too); None if blank or not one finite
    number (batch P1: :func:`gui.core.numbers.parse_number`, so "nan", "inf" and "1_000" are
    None as well)."""
    return parse_number(text)[0]


_safe_float = safe_float  # the name used in this module and by older callers


def solver_maxiter(opt: Optional[dict]) -> int:
    """The iteration limit of the optimization settings ``opt``.

    Empty, 0 or not a number: the default of the computation core
    (``optigeos_v2.nlp.DEFAULT_OPTIONS["scipy"]["maxiter"]``, 150; held in
    ``backend.models.config.CORE_DEFAULT_MAXITER`` so that scipy is not imported here).
    """
    from backend.models.config import CORE_DEFAULT_MAXITER

    value = _safe_float((opt or {}).get("maxiter"))
    if value is not None and math.isfinite(value) and value >= 1:
        return int(value)
    return int(CORE_DEFAULT_MAXITER)


def stop_thresholds(opt: Optional[dict]) -> tuple:
    """``(length, position)`` [m]: the convergence thresholds of the optimization settings ``opt``.

    ``opt["stop_length"]`` / ``opt["stop_position"]``; blank, missing (a project saved
    before the fields), negative or not a number: the default
    (``backend.models.config.DEFAULT_STOP_LENGTH`` 0.5 m / ``DEFAULT_STOP_POSITION``
    0.1 m).  0 switches the early stop off (it needs both above 0).
    """
    from backend.models.config import DEFAULT_STOP_LENGTH, DEFAULT_STOP_POSITION

    out = []
    for key, default in (("stop_length", DEFAULT_STOP_LENGTH),
                         ("stop_position", DEFAULT_STOP_POSITION)):
        value = _safe_float((opt or {}).get(key))
        ok = value is not None and math.isfinite(value) and value >= 0.0
        out.append(float(value) if ok else float(default))
    return tuple(out)


def time_step_setting(array_states) -> dict:
    """The plant's one time step: ``{"seconds", "hours", "stored"}``.

    Read from ``simparams["dt"]`` [s], else the copy in the optimization settings,
    else the default 1 h.  A stored value that is not an allowed step
    (:data:`backend.models.timestep.STEP_HOURS`) gives the nearest one;
    ``stored`` then holds the stored hours (for a note), otherwise None.
    """
    states = array_states or {}
    value = None
    for key in ("simparams", "optimization"):
        value = _safe_float((states.get(key) or {}).get("dt"))
        if value is not None:
            break
    if value is None:
        hours = timestep.DEFAULT_STEP_HOURS
        return {"seconds": hours * timestep.SECONDS_PER_HOUR, "hours": hours, "stored": None}
    stored = value / timestep.SECONDS_PER_HOUR
    if timestep.is_step(stored):
        hours = int(round(stored))
        return {"seconds": hours * timestep.SECONDS_PER_HOUR, "hours": hours, "stored": None}
    hours = timestep.nearest_step(stored) or timestep.DEFAULT_STEP_HOURS
    return {"seconds": hours * timestep.SECONDS_PER_HOUR, "hours": hours, "stored": stored}


def time_step_seconds_text(hours) -> str:
    """``simparams["dt"]`` of a step in hours: whole seconds as text ("3600")."""
    return str(int(round(float(hours) * timestep.SECONDS_PER_HOUR)))


def set_time_step(array_states, dt) -> None:
    """Write the plant's time step ``dt`` [s, text] into each of its saved forms.

    The simulation parameters and the optimization settings show the same step;
    a form that was never saved is not created.
    """
    for key in ("simparams", "optimization"):
        state = (array_states or {}).get(key)
        if state:
            state["dt"] = str(dt)


def soil_map_setting(array_states, role: str = "sim") -> tuple:
    """``(compute_soil_field, plot_coarsity [m], plot_pad [m])``: the ground temperature
    map of a plant's run.

    ``role`` "opt": the map of the final layout, set in the optimization settings; a
    value they do not hold (older projects) comes from the simulation parameters.
    ``role`` "sim": the simulation parameters.  Else the defaults: the map on, a 2 m
    mesh, a 30 m buffer.
    """
    states = array_states or {}
    forms = [states.get("simparams") or {}]
    if role == "opt":
        forms.insert(0, states.get("optimization") or {})
    compute = next(
        (bool(form["compute_soil_field"]) for form in forms if "compute_soil_field" in form), True
    )

    def number(key, default):  # the first form that holds a number (not 0) wins
        return next((v for v in (_safe_float(form.get(key)) for form in forms) if v), default)

    return compute, number("plot_coarsity", 2.0), number("plot_pad", 30.0)


def _stored_step_note(setting) -> str:
    """Set-up note for a stored time step that is not allowed ("" otherwise)."""
    if setting.get("stored") is None:
        return ""
    allowed = ", ".join(str(h) for h in timestep.STEP_HOURS[:-1])
    return _tr(
        "Time step: the saved value {stored:g} h is not possible, {step} is used "
        "(possible: {allowed} h and 1 month)."
    ).format(stored=setting["stored"], step=timestep.step_label(setting["hours"]), allowed=allowed)


def _profile_step_notes(setting_h, profile_h, step_h, peaks=False) -> list:
    """Set-up notes on the step a plant is calculated at (none for 1 h with hourly values).

    ``peaks``: the monthly profile has peak loads of the monthly table (:func:`plant_peaks`);
    they are added to the monthly steps as short pulses, so they are not smoothed."""
    notes = []
    step, resolution = timestep.step_label(step_h), timestep.resolution_label(profile_h)
    if profile_h > setting_h:
        if peaks and profile_h == timestep.MONTH_HOURS:
            text = _tr(
                "Time step {step}: the load profile has {resolution} (setting {setting}); "
                "the peaks of the monthly table are added as short pulses."
            )
        else:
            text = _tr("Time step {step}: the load profile has {resolution} (setting {setting}).")
        notes.append(
            text.format(step=step, resolution=resolution, setting=timestep.step_label(setting_h))
        )
    if step_h > profile_h:
        notes.append(
            _tr(
                "Time step {step}: the load ({resolution}) is averaged over each step, the "
                "energy is kept; short load peaks and the extreme fluid temperatures are "
                "smoothed."
            ).format(step=step, resolution=resolution)
        )
    return notes


def time_step_notes(cfg, setting) -> list:
    """Set-up notes on the time step of a single-plant config.

    ``setting`` is :func:`time_step_setting`.
    """
    notes = [n for n in (_stored_step_note(setting),) if n]
    return notes + _profile_step_notes(
        cfg.setting_hours,
        cfg.profile_resolution()[0],
        cfg.step_hours,
        peaks=getattr(cfg, "peaks", None) is not None,
    )


def _multi_step_notes(cfg) -> list:
    """Set-up notes on the common time axis of a joint run."""
    common = int(cfg.step_hours)
    label = timestep.step_label(common)
    notes = []
    for s in cfg.systems:
        profile_h = s.profile_resolution()[0]
        if s.setting_hours > common:
            notes.append(
                _named(
                    s.name,
                    _tr(
                        "Time step {setting}, the joint calculation uses {common} "
                        "(the smallest time step of the BHE systems)."
                    ).format(setting=timestep.step_label(s.setting_hours), common=label),
                )
            )
        if profile_h > common:
            if profile_h == 24:
                text = _tr(
                    "the load profile has {resolution}; on the common time step {common} the "
                    "load stays constant over each day."
                )
            elif getattr(s, "peaks", None) is not None:
                text = _tr(
                    "the load profile has {resolution}; on the common time step {common} the "
                    "load stays constant over each month, and the peaks of the monthly table "
                    "are added as short pulses."
                )
            else:
                text = _tr(
                    "the load profile has {resolution}; on the common time step {common} the "
                    "load stays constant over each month."
                )
            notes.append(
                _named(
                    s.name,
                    text.format(resolution=timestep.resolution_label(profile_h), common=label),
                )
            )
        elif common > profile_h:
            notes += [_named(s.name, n) for n in _profile_step_notes(common, profile_h, common)]
    return notes


def _reproject_lonlat(coords: np.ndarray) -> np.ndarray:
    """Reproject an (N, 2) lon/lat array to a local metric frame, recentred."""
    return _lonlat_frame(coords)[0]


def _georef(crs, offset):
    """How a local metric frame maps back to lon/lat: ``{"crs", "offset"}`` (or None).

    A frame point ``(x, y)`` is ``(x + offset_x, y + offset_y)`` in ``crs``.  Runs
    keep it in their metadata so results are drawn where the solver placed them.
    """
    if crs is None:
        return None
    return {"crs": crs.to_string(), "offset": [float(offset[0]), float(offset[1])]}


def metric_to_lonlat(xy, georef=None) -> np.ndarray:
    """(N, 2) metric positions of a run's frame to (N, 2) lon/lat.

    Without a ``georef`` (older results) the positions are taken as
    metres around the project reference point.
    """
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    if not georef:
        return geo.metres_to_lonlat(xy)
    ox, oy = georef["offset"]
    pts = gpd.GeoSeries(gpd.points_from_xy(xy[:, 0] + ox, xy[:, 1] + oy), crs=georef["crs"])
    return np.asarray(get_coordinates(pts.to_crs("EPSG:4326")), dtype=float).reshape(-1, 2)


def result_lonlat(result, xy=None) -> np.ndarray:
    """Positions of a simulation/optimization ``result`` (or ``xy`` of its frame) in lon/lat."""
    if xy is None:
        xy = getattr(result, "optimal_positions", None)
        if xy is None:
            xy = result.positions
    georef = (getattr(result, "metadata", None) or {}).get("georef")
    return metric_to_lonlat(xy, georef)


def _lonlat_frame(coords: np.ndarray):
    """``(metric_coords, to_metric, georef)`` for an (N, 2) lon/lat array.

    ``to_metric`` maps further (M, 2) lon/lat arrays into the same frame (same UTM
    zone, same recentring), so other geometry lines up with these points.
    """
    gdf = gpd.GeoDataFrame(geometry=gpd.points_from_xy(coords[:, 0], coords[:, 1]), crs="EPSG:4326")
    try:
        crs = gdf.estimate_utm_crs()
        gdf = gdf.to_crs(crs)
    except Exception:
        crs = None
    c = np.asarray(get_coordinates(gdf.geometry), dtype=float).reshape(-1, 2)
    mean = c.mean(axis=0)

    def to_metric(lonlat):
        lonlat = np.asarray(lonlat, dtype=float).reshape(-1, 2)
        pts = gpd.GeoSeries(gpd.points_from_xy(lonlat[:, 0], lonlat[:, 1]), crs="EPSG:4326")
        if crs is not None:
            pts = pts.to_crs(crs)
        return np.asarray(get_coordinates(pts), dtype=float).reshape(-1, 2) - mean

    return c - mean, to_metric, _georef(crs, mean)


def _table_rows_lonlat(array_states):
    """``(row, [lon, lat])`` for every configured BHE row with numeric coordinates."""
    config = (array_states or {}).get("config", {}) or {}
    out = []
    for row in config.get("table_data", []) or []:
        try:
            lat = float(str(row[1]).replace(",", "."))
            lon = float(str(row[2]).replace(",", "."))
        except (ValueError, IndexError, TypeError):
            continue
        out.append((row, [lon, lat]))
    return out


def _table_lonlat(array_states):
    """Configured BHE positions as ``[[lon, lat], ...]`` (rows without numbers skipped)."""
    return [ll for _row, ll in _table_rows_lonlat(array_states)]


# A saved BHE row ``[name, lat, lon, "pilot"]`` marks a pilot borehole: its position
# is fixed when the optimizer places the borehole field.
PILOT_FLAG = "pilot"


def is_pilot_row(row) -> bool:
    return len(row) > 3 and str(row[3]) == PILOT_FLAG


def pilot_mask(array_states):
    """Pilot flags in the order of the positions from :func:`positions_from_state`."""
    return [is_pilot_row(row) for row, _ll in _table_rows_lonlat(array_states)]


# Colour of pilot boreholes in every map and chart (the plant configuration uses it too).
PILOT_COLOR = "#7C3AED"


def max_bhe_layout(area_parts, d, margin=0.0, pilots=(), time_limit=None):
    """Most BHEs that fit into the available area (see :mod:`backend.layout.max_packing`).

    ``area_parts`` is the configuration's ``area_polygons`` (lat/lon), ``pilots`` a list
    of ``{name, lat, lon}`` kept where they are.  The layout is computed in the plant
    configuration's metric frame (the X/Y of its table and grid), so the distances shown
    there are the ones enforced.  Returns ``{bhes: [{name, lat, lon, pilot}], d, margin,
    pilots, seconds}``; pilot boreholes come first and keep their names.
    """
    import time

    from backend.layout import max_packing

    t0 = time.perf_counter()
    area_ll = geo.parts_to_geometry(area_parts)
    if area_ll is None or area_ll.is_empty:
        raise ValueError("no available area")

    def to_xy(lon, lat):
        xy = [
            geo.latlon_to_metres(la, lo) for lo, la in zip(np.atleast_1d(lon), np.atleast_1d(lat))
        ]
        xs, ys = zip(*xy) if xy else ((), ())
        return np.asarray(xs), np.asarray(ys)

    area_xy = shp_transform(to_xy, area_ll)
    fixed = np.asarray([geo.latlon_to_metres(p["lat"], p["lon"]) for p in pilots], dtype=float)
    xy = max_packing.max_layout(
        area_xy, float(d), margin=float(margin), fixed=fixed.reshape(-1, 2), time_limit=time_limit
    )
    lonlat = geo.metres_to_lonlat(xy) if len(xy) else np.zeros((0, 2))
    k = len(fixed)
    names = [str(p["name"]) for p in pilots]
    used, n = set(names), 0
    bhes = []
    for i, (lon, lat) in enumerate(lonlat):
        if i < k:
            name = names[i]
        else:
            n += 1
            while f"BHE-{n}" in used:
                n += 1
            name = f"BHE-{n}"
        bhes.append({"name": name, "lat": float(lat), "lon": float(lon), "pilot": i < k})
    return {
        "bhes": bhes,
        "d": float(d),
        "margin": float(margin),
        "pilots": k,
        "seconds": round(time.perf_counter() - t0, 2),
    }


def warm_up_max_layout():
    """Load the compiled kernels of :func:`max_bhe_layout` (call in a worker thread).

    The very first use on a machine compiles them (~15 s); later starts load them
    from the disk cache in about a second.
    """
    from backend.layout import max_packing

    max_packing.warmup()


def pilot_legend_html(label):
    """Small legend box (bottom left) for the pilot boreholes on a folium map."""
    return (
        '<div style="position:absolute;left:12px;bottom:28px;z-index:1000;background:#FFFFFF;'
        'border:1px solid #CBD5E1;border-radius:8px;padding:4px 10px;font:12px sans-serif;">'
        '<span style="display:inline-block;width:10px;height:10px;border-radius:50%;'
        f'background:{PILOT_COLOR};border:1px solid #000;margin-right:6px;"></span>{label}</div>'
    )


def pilot_flags(n, *, opt=None, cfg=None, array_states=None):
    """Pilot flags for ``n`` result positions.

    An optimization result (``opt``) or config (``cfg``) puts its pilots first;
    otherwise the positions are the configured table rows (simulation, length-only
    optimization), so the table's pilot marks apply when the counts match.
    """
    k = None
    if opt is not None:
        k = (getattr(opt, "metadata", None) or {}).get("n_pilots")
    if k is None and cfg is not None and getattr(cfg, "pilot_positions", None) is not None:
        k = len(cfg.pilot_positions)
    if k is not None:
        return [i < int(k) for i in range(n)]
    mask = pilot_mask(array_states) if array_states else []
    return mask if len(mask) == n else [False] * n


def area_rings_in_positions_frame(array_states):
    """Rings of every available-area part in the frame of :func:`positions_from_state`.

    Only possible when the positions come from the configuration table; returns
    ``None`` otherwise (the caller then has no common frame for area and BHEs).
    """
    config = (array_states or {}).get("config", {}) or {}
    coords_ll = _table_lonlat(array_states)
    parts = geo.area_parts(config)
    if not coords_ll or not parts:
        return None
    _, to_metric, _ = _lonlat_frame(np.asarray(coords_ll, dtype=float))
    return [to_metric([[lon, lat] for lat, lon in ring]) for part in parts for ring in part]


def _polygon_frame(geom):
    """``(metric_polygon, to_metric, georef)`` of a shapely polygon.

    The polygon is reprojected to a local metric frame (UTM when it is
    geographic) and recentred on its centroid.  ``to_metric`` maps (N, 2)
    lon/lat points into the same frame as the polygon; it and ``georef`` are
    ``None`` when the polygon is not geographic.
    """
    minx, miny, maxx, maxy = geom.bounds
    crs = None
    if (maxx - minx) < 1.0 and (maxy - miny) < 1.0:  # geographic
        gdf = gpd.GeoDataFrame(geometry=[geom], crs="EPSG:4326")
        try:
            crs = gdf.estimate_utm_crs()
            geom = gdf.to_crs(crs).geometry.iloc[0]
        except Exception:
            crs = None
    c = geom.centroid
    metric = translate(geom, xoff=-c.x, yoff=-c.y)
    if crs is None:
        return metric, None, None

    def to_metric(lonlat):
        lonlat = np.asarray(lonlat, dtype=float).reshape(-1, 2)
        pts = gpd.GeoSeries(gpd.points_from_xy(lonlat[:, 0], lonlat[:, 1]), crs="EPSG:4326")
        xy = np.asarray(get_coordinates(pts.to_crs(crs)), dtype=float).reshape(-1, 2)
        return xy - [c.x, c.y]

    return metric, to_metric, _georef(crs, (c.x, c.y))


# ----------------------------------------------------------------------
# GUI state  ->  parameters.yaml (default template overridden per field)
# ----------------------------------------------------------------------
# BHE-dialog field label -> (list of bhe keys, Pint unit)
_EWS_GEOMETRY_MAP = {
    "Außendurchmesser": (["outer_diameter_pipe_in", "outer_diameter_pipe_out"], "mm"),
    "Wandstärke": (["pipe_wall_thickness_in", "pipe_wall_thickness_out"], "mm"),
    "Mittenabstand U-Rohr": (["pipe_distance"], "mm"),
    "Wärmeleitfähigkeit": (
        ["thermal_conductivity_walls_in", "thermal_conductivity_walls_out"],
        "W/(m*K)",
    ),
    "Bohrlochdurchmesser": (["borehole_diameter"], "mm"),
}
_FLUID_MAP = {
    "Wärmeleitfähigkeit": ("thermal_conductivity_fluid", "W/(m*K)"),
    "Wärmekapazität": ("specific_heat_capacity_fluid", "J/kg/K"),
    "Dichte": ("density_fluid", "kg/m**3"),
    "Viskosität": ("viscosity_fluid", "mPa*s"),  # the BHE window enters mPa.s
}
# The freezing point of the fluid [°C] (BHE window, key of ``ews["fluid"]``; the library
# entries' "gefrierpunkt"): for the warnings only, never a value of the calculation (it is
# not in _FLUID_MAP).  Blank: unknown.
FREEZING_POINT_FIELD = "Gefrierpunkt"
FREEZING_POINT_KEY = "gefrierpunkt"
# a lowest fluid temperature less than this above the freezing point is warned too [K]
FREEZING_MARGIN_K = 1.0


def parameters_from_state(
    array_states: Optional[dict], *, soil_depth: Optional[float] = None, strict: bool = False
):
    """Return ``(nested_parameters, notes)`` from the default template overridden
    with any values captured in the GUI (BHE dialog + configuration depth).

    ``soil_depth`` [m]: average the layers down to this depth (an optimization: the
    reference depth or its start length; a plant of a joint run: its own depth,
    :func:`plant_soil_depth`); None: the plant's borehole length, as a simulation does
    (:func:`simulation_soil_depth`).  With layers of more than one λ and a heat flow the
    soil section also gets ``geothermal_profile`` (the undisturbed ground temperature
    follows the layers, with a set-up note).
    ``strict`` (the run builders): ``ValueError`` with the set-up messages of
    :func:`soil_layer_problems` when a subsurface layer has no λ or cᵥ, with
    :func:`pipe_geometry_message` when the pipes overlap or reach outside the borehole, and
    with :func:`empty_field_lines` when a grout c / ρ or fluid field of a saved BHE window
    is blank (decision 17a); the displays leave it False (they take the template's value).

    The pipe distance of the BHE window is passed on as the calculation's
    ``bhe["pipe_distance"]`` (Single-U: the centre distance of the two pipes; Double-U:
    the centre distance of adjacent pipes): a value of another definition is converted
    (:func:`pipe_distance_internal_mm`, the outside diameter of the window, else the
    template's), a value of that meaning (every value saved before T2) is passed unchanged.
    """
    params, notes, _used = _parameters(array_states, soil_depth, strict)
    return params, notes


def _parameters(array_states, soil_depth=None, strict=False):
    """``(params, notes, used)`` of :func:`parameters_from_state`; ``used`` is the note
    naming the inputs taken from the windows ("" when there are none)."""
    params = copy.deepcopy(default_parameters())
    notes: list[str] = []
    array_states = array_states or {}
    ews = array_states.get("ews", {}) or {}
    config = array_states.get("config", {}) or {}

    overridden = []
    # batch P1 (PE-05, ROB-16): a value that is not blank and not a number is never replaced
    # by the template's value silently.  ``strict`` (the run builders) stops with a set-up
    # message naming it (the builders' input check, :func:`check_inputs`, names it first);
    # the displays keep the template's value.  Keys of ``gui.core.input_rules.RULES``.
    unreadable = []

    def read(value, key):
        number, status = parse_number(value)
        if status == _INVALID and key not in unreadable:
            unreadable.append(key)
        return number

    # --- BHE geometry + pipe/grout ---
    geom = ews.get("ews", {}) or {}
    template_bhe = dict(params["bhe"])  # before the window's values replace them
    for label, (keys, unit) in _EWS_GEOMETRY_MAP.items():
        v = read(geom.get(label), "ews.ews." + label)
        if v is not None:
            if label == PIPE_DISTANCE_FIELD:
                # the definition of the entered value -> the calculation's meaning (a value
                # of that meaning, every value saved before T2, is the same float)
                v = pipe_distance_internal_mm(
                    ews, d_p_default=_length_mm(template_bhe.get("outer_diameter_pipe_in"))
                )
            for k in keys:
                params["bhe"][k] = f"{v} {unit}"
            overridden.append(_tr("BHE geometry"))
    if strict:
        problem = _pipe_geometry_message(ews, template_bhe)
        if problem:
            raise ValueError(problem)
    # Double-U: which two pipes carry the flow down. Written for every 2U plant
    # ("adjacent" too, so the run inputs record it); Single-U has no such choice.
    if _bhe_model_type(array_states) == "2U":
        params["bhe"]["flow_configuration_2U"] = flow_configuration_2U(ews)

    grout = ews.get("grout", {}) or {}
    gcond = read(grout.get("Wärmeleitfähigkeit"), "ews.grout.Wärmeleitfähigkeit")
    if gcond is not None:
        params["bhe"]["conductivity_grout"] = f"{gcond} W/(m*K)"
        overridden.append(_tr("Grout"))
    gcap = read(grout.get("Wärmekapazität"), "ews.grout.Wärmekapazität")
    gden = read(grout.get("Dichte"), "ews.grout.Dichte")
    if gcap is not None and gden is not None:
        params["bhe"]["volumetric_heat_capacity_grout"] = f"{gcap * gden} J/m**3/K"
        overridden.append(_tr("Grout"))

    # --- Fluid ---
    fluid = ews.get("fluid", {}) or {}
    for label, (key, unit) in _FLUID_MAP.items():
        v = read(fluid.get(label), "ews.fluid." + label)
        if v is not None:
            if label == "Viskosität" and 0 < v < 0.1:
                # a value from the fluid library in Pa.s (0.001 .. 0.004): no heat
                # carrier is thinner than 0.1 mPa.s, so this is Pa.s, not mPa.s
                v *= 1000.0
            params["fluid"][key] = f"{v} {unit}"
            overridden.append(_tr("Fluid"))
    # batch P1, decision 17a (ROB-14): a blank grout c / ρ or fluid field of a saved BHE
    # window is an error ("… is empty. Please enter a value (template value: …).",
    # gui.core.input_rules); the run builders stop at their input check (check_inputs) and
    # ``strict`` here as well, so no run takes the template's value for it.  The displays
    # keep the template's value.
    if strict:
        empty = empty_field_lines(array_states)
        if empty:
            raise ValueError(ui_join("\n", empty))

    # --- Borehole length from the configuration dialog ---
    depth = _safe_float(config.get("depth"))
    if depth is not None:
        params["bhe"]["length"] = f"{depth} m"
        overridden.append(_tr("Borehole depth"))

    # --- Optimization constraints (array_states["boundary"]) -> permit constraints ---
    boundary = array_states.get("boundary", {}) or {}
    _bmap = {
        "d_min": ("d_min", "m"),
        "T_min": ("T_min", "degC"),
        "T_max": ("T_max", "degC"),
        "dt_max": ("Delta_T_max_border", "K"),
    }
    boundary_set = False
    for src, (key, unit) in _bmap.items():
        v = _finite(boundary.get(src))  # "nan" / "inf" are ignored, as in plant_limits
        if v is not None:
            params["constraints"][key] = f"{v} {unit}"
            boundary_set = True
    if boundary_set:
        overridden.append(_tr("Optimization constraints"))
    # the min. distance of the boreholes to the property boundary (plant configuration); a
    # blank field passes nothing, so the optimizer keeps d_min/2 as before (d_neigh None)
    edge = boundary_distance_entered(config)
    if edge is not None:
        params["constraints"]["d_neigh"] = f"{edge} m"
        overridden.append(_tr("Property distance"))

    # --- Subsurface (Untergrund) -> homogeneous soil parameters ---
    # Only solver-consumed values are set: conductivity, diffusivity (from the
    # layer materials), boundary temperature (T0) and geothermal gradient (qGEO).
    sub = array_states.get("subsurface", {}) or {}
    subsurface_set = False
    if sub:
        if strict:
            problems = soil_layer_problems(sub.get("layers"))
            if problems:
                raise ValueError("\n".join(problems))
        # λ / cᵥ not stored in the project: taken from the library (with a note)
        notes += soil_library_notes(sub.get("layers"))
        # a simulation averages over the borehole length (a reference depth is not used);
        # an optimization and a joint run pass their depth (soil_averaging_depth)
        depth = simulation_soil_depth(array_states) if soil_depth is None else float(soil_depth)
        eff = effective_soil_properties(sub.get("layers"), max_depth=depth)
        extended = deepest_layer_note(sub.get("layers"), depth)
        if extended:
            notes.append(extended)
        if eff:
            lam, alpha, _ = eff
            params["soil"]["thermal_conductivity_soil"] = f"{lam} W/(m*K)"
            if alpha:
                params["soil"]["thermal_diffusivity_soil"] = f"{alpha} m**2/s"
            q = read(sub.get("qgeo"), "subsurface.qgeo")
            if q is not None and lam > 0:
                params["soil"]["geothermal_gradient"] = f"{q / lam} K/m"
            # the undisturbed ground temperature follows the layers (qGEO / λ of each layer;
            # None for one λ or no heat flow: the linear profile above is then exact)
            rows = _geothermal_rows(sub)
            if rows is not None:
                params["soil"]["geothermal_profile"] = rows
                notes.append(geothermal_profile_note(rows))
            subsurface_set = True
        t0 = read(sub.get("t0"), "subsurface.t0")
        if t0 is not None:
            params["soil"]["soil_temperature_boundary"] = f"{t0} degC"
            subsurface_set = True
        # Groundwater flow (advection) -> soil.advection (velocity + direction).
        # Switching groundwater OFF must *actively* zero the velocity: leaving the
        # key untouched would silently keep the template's default flow and the
        # soil field would still drift downstream.
        if sub.get("gw_enabled"):
            v = read(sub.get("adv_velocity"), "subsurface.adv_velocity")
            # batch P1 (PE-07): a blank or unreadable direction is no longer east (the old
            # "or 0.0"); with a velocity it stops a run (strict), a display keeps no flow
            ang = read(sub.get("adv_direction_deg"), "subsurface.adv_direction_deg")
            if v is not None and ang is None and "subsurface.adv_direction_deg" not in unreadable:
                unreadable.append("subsurface.adv_direction_deg")
            if v is not None and ang is not None:
                # batch P2 (decision 6): no layer marked as aquifer blocks the run (the input
                # check names it first; this is the second guard)
                if strict and aquifer_blocked(sub):
                    raise ValueError(aquifer_block_text())
                # a negative v (an older project) stays as it is: the core reverses the flow
                dx = math.cos(math.radians(ang))
                dy = math.sin(math.radians(ang))
                # batch P2: the flow acts only in the aquifer layers, v_eff = v · h_aq / L at
                # the averaging depth (every layer marked: v, as before)
                record = groundwater_record(sub, depth)
                v_eff = record["gw_effective"] if record is not None else v
                params["soil"]["advection"] = {
                    "velocity": f"{v_eff} m/s",
                    "direction": [round(dx, 6), round(dy, 6)],
                }
                subsurface_set = True
        else:
            params["soil"]["advection"] = {"velocity": "0 m/s", "direction": [1, 0]}
            subsurface_set = True
        # batch P2: a note while the aquifer layers cover only part of the ground down to the
        # averaging depth (v_eff < v)
        aquifer = aquifer_note(sub, depth)
        if aquifer:
            notes.append(aquifer)
        if subsurface_set:
            overridden.append(_tr("Subsurface"))

    if strict and unreadable:
        # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
        from gui.core import input_rules

        raise ValueError(
            _tr(
                "These inputs cannot be read (not a number, or missing): {fields}. Please "
                "correct them; the summary lists them."
            ).format(fields=ui_join(", ", [input_rules.rule_label(key) for key in unreadable]))
        )

    used = ""
    if overridden:
        # sorted by the English source: the same order in every language (the note can be
        # shown again in another one)
        uniq = sorted(set(overridden), key=in_english)
        used = _tr("Your inputs are used for: {items}.").format(items=ui_join(", ", uniq))
        notes.append(used)
    else:
        notes.append(_tr("Physical parameters from the default template (no inputs entered)."))
    if not boundary_set:
        notes.append(_tr("Optimization constraints: default template (not entered)."))
    if not subsurface_set:
        notes.append(_tr("Subsurface: default template (not entered)."))
    return params, notes, used


def configured_borehole_count(array_states, array_index: int) -> int:
    """Number of boreholes in the plant configuration's table (0 if none).

    ``array_index`` is not used (kept for the callers).
    """
    config = (array_states or {}).get("config", {}) or {}
    table = config.get("table_data", []) or []
    n = 0
    for row in table:
        try:
            float(str(row[1]).replace(",", "."))
            float(str(row[2]).replace(",", "."))
            n += 1
        except (ValueError, IndexError, TypeError):
            continue
    return n


def is_length_goal(opt: Optional[dict]) -> bool:
    """True when the optimization settings ``opt`` choose "Länge (nur Tiefe)".

    Every other goal (and no saved goal) is the system design (positions + length).
    """
    return str((opt or {}).get("goal") or "").strip().lower().startswith("länge")


# The final lengths of an optimization are rounded up to whole metres before the simulation
# of the final layout and the report (batch 11); the optimization settings switch it off
# (``"round_lengths": False``, written only when off).
ROUND_LENGTH_STEP = 1.0


def round_lengths_on(opt: Optional[dict]) -> bool:
    """The optimization settings ``opt`` round the final length up (on unless saved False)."""
    return (opt or {}).get("round_lengths", True) is not False


def round_length_step(opt: Optional[dict]) -> Optional[float]:
    """The step [m] the final length is rounded up to (None: not rounded)."""
    return ROUND_LENGTH_STEP if round_lengths_on(opt) else None


# Goals offered in the optimization parameters without a calculation behind them yet (the
# stored keys are German).  A plant saved with one is shown, but its run does not start.
UNAVAILABLE_GOALS = ("max. Deckungsgrad", "Kosten")


def unavailable_goal(opt: Optional[dict]) -> Optional[str]:
    """The saved goal of ``opt`` when it is one of :data:`UNAVAILABLE_GOALS`, else None."""
    goal = str((opt or {}).get("goal") or "").strip()
    return goal if goal in UNAVAILABLE_GOALS else None


def goal_caption(key) -> str:
    """The caption of a stored optimization goal in the app language."""
    if key == "Länge (nur Tiefe)":
        return _tr("Length (depth only)")
    if key in ("Systemdesign (Lage + Tiefe)", "Reservoir (Lage, Tiefe)"):
        return _tr("System design (position + depth)")
    if key == "max. Deckungsgrad":
        return _tr("Max. coverage")
    if key == "Kosten":
        return _tr("Cost")
    return str(key or "")


def unavailable_goal_message(goal) -> str:
    """The set-up message of a goal that has no calculation yet."""
    return _tr(
        "the optimization goal “{goal}” is not available yet: choose “System design” or "
        "“Length” in the optimization parameters."
    ).format(goal=goal_caption(goal))


# The depth the soil limit of an optimization is read at, when the optimization parameters
# hold none: the worst depth at each sensor (batch 9); the uniform model supports L/2 only.
# Plants saved before batch 9 keep the rule they computed with: the project load writes it
# into ``array_states["legacy_defaults"]["soil_depth_mode"]`` (gui.core.project).
DEFAULT_SOIL_DEPTH_MODE = "argmax"
LEGACY_SOIL_DEPTH_MODE = "moving"


def soil_depth_rule(array_states, model=None) -> tuple:
    """``(mode, source)``: the depth rule of the plant's soil limit in an optimization.

    ``source`` "saved" (the optimization parameters), "legacy" (a plant of a project saved
    before batch 9: the default then, L/2) or "default" (:data:`DEFAULT_SOIL_DEPTH_MODE`,
    L/2 for the uniform model).  ``model``: the computation model (None: the saved one).
    """
    states = array_states or {}
    opt = states.get("optimization") or {}
    saved = str(opt.get("soil_depth_mode") or "")
    if saved:
        return saved, "saved"
    legacy = str((states.get("legacy_defaults") or {}).get("soil_depth_mode") or "")
    if legacy:
        return legacy, "legacy"
    model = model or opt.get("model") or "coupled1d"
    if model == "uniform":
        return LEGACY_SOIL_DEPTH_MODE, "default"
    return DEFAULT_SOIL_DEPTH_MODE, "default"


# d_min [m] a new plant starts with in the plant configuration (batch 9).  A blank d_min
# still means the template's (8 m); plants saved before batch 9 without one get it written
# in when the project is loaded (gui.core.project).
NEW_PLANT_D_MIN = 6.0


def boundary_distance_entered(states_or_config) -> Optional[float]:
    """The min. distance [m] of the boreholes to the property boundary entered in the plant
    configuration (``config["boundary_distance"]``), None when blank or not a number >= 0
    (then d_min/2 applies, :func:`plant_limits`)."""
    config = _config_of(states_or_config)
    value = _finite(config.get("boundary_distance"))
    return value if value is not None and value >= 0.0 else None


def _bhe_model_type(array_states) -> str:
    """1U or 2U from the BHE window type name. Double-U is the default."""
    ews = (array_states or {}).get("ews") or {}
    return bhe_type_from_name(ews.get("ews_type_name"))


# Double-U inlet wiring (same values as optigeos_v2.config.FLOW_CONFIGS_2U).
FLOW_CONFIGS_2U = ("adjacent", "diagonal")
DEFAULT_FLOW_CONFIGURATION_2U = "adjacent"


def bhe_type_from_name(name) -> str:
    """``"1U"`` or ``"2U"`` from a BHE type name (the BHE window's drawing uses it too).

    A name with "1u", "einfach", "single-u" or "singleu" (any case, spaces
    ignored) is Single-U; every other name, an empty one included, is Double-U.
    """
    key = str(name or "").lower().replace(" ", "")
    if "1u" in key or "einfach" in key or "single-u" in key or "singleu" in key:
        return "1U"
    return "2U"


def flow_configuration_2U(ews: Optional[dict]) -> str:
    """The Double-U inlet wiring of a plant's BHE window state ``ews``.

    ``"adjacent"`` (the two inlets next to each other) or ``"diagonal"`` (the
    two inlets opposite each other), from ``ews["flow_configuration_2U"]``.  A
    missing or unknown value means adjacent, so older projects compute the
    same as before.  The key ``"u2_arrangement"`` of PR builds is deliberately
    not read: its "diagonal" was only the preselected drawing and the core
    always computed adjacent for it.
    """
    value = str((ews or {}).get("flow_configuration_2U") or "").strip().lower()
    return value if value in FLOW_CONFIGS_2U else DEFAULT_FLOW_CONFIGURATION_2U


# ----------------------------------------------------------------------
# Pipe distance and its definition (batch T2, :mod:`gui.core.pipe_spacing`)
# ----------------------------------------------------------------------
# The BHE window stores the pipe distance as typed (``ews["ews"][PIPE_DISTANCE_FIELD]``, mm)
# and, only when it is not the meaning of the calculation, how it is measured
# (``ews[pipe_spacing.KEY]``: centre or clear distance of opposite or adjacent pipes).  The
# calculation's ``bhe["pipe_distance"]`` keeps its meaning (``pipe_spacing.LEGACY``:
# Single-U the centres of the two pipes, Double-U the centres of adjacent pipes): the value
# is converted here, once, in :func:`_parameters`.
#: the BHE window's field of the pipe distance [mm]
PIPE_DISTANCE_FIELD = "Mittenabstand U-Rohr"
_OUTER_DIAMETER_FIELD = "Außendurchmesser"
_BOREHOLE_DIAMETER_FIELD = "Bohrlochdurchmesser"
_LENGTH_TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0}


def _length_mm(text) -> Optional[float]:
    """A template length such as ``"33.4 mm"`` in mm; None when it cannot be read."""
    parts = str(text or "").split()
    try:
        value = float(parts[0])
    except (IndexError, ValueError):
        return None
    factor = _LENGTH_TO_MM.get(parts[1] if len(parts) > 1 else "mm")
    if factor is None or not math.isfinite(value):
        return None
    return value * factor


def _ews_type(ews) -> str:
    """"1U" / "2U" of a BHE window state ``ews`` (its type name, :func:`bhe_type_from_name`)."""
    return bhe_type_from_name((ews or {}).get("ews_type_name"))


def pipe_distance_definition(ews) -> str:
    """How the pipe distance of the BHE window state ``ews`` is measured, never None: its
    stored ``pipe_spacing.KEY`` normalized for its BHE type, without one the meaning of
    every value saved before T2 (``pipe_spacing.LEGACY``)."""
    return pipe_spacing.definition_of(ews or {}, _ews_type(ews))


def pipe_distance_definition_is_legacy(ews) -> bool:
    """The pipe distance of ``ews`` has the calculation's own meaning (the meaning of every
    value saved before T2): it is passed on unchanged, and its definition key does not
    change the inputs of a run (``run_cache.inputs_key``)."""
    bhe_type = _ews_type(ews)
    return pipe_spacing.definition_of(ews or {}, bhe_type) == pipe_spacing.LEGACY[bhe_type]


def pipe_distance_internal_mm(ews, d_p_default=None) -> Optional[float]:
    """The calculation's ``bhe["pipe_distance"]`` [mm] of the BHE window state ``ews``: the
    entered value converted from its definition (``pipe_spacing.internal_distance``); a
    value of the legacy meaning is returned unchanged (the same number).  None when the
    field is blank or not a number.  The outside pipe diameter a clear distance needs: the
    window's, else ``d_p_default`` [mm], else the template's."""
    geom = (ews or {}).get("ews") or {}
    value = _safe_float(geom.get(PIPE_DISTANCE_FIELD))
    if value is None:
        return None
    bhe_type = _ews_type(ews)
    code = pipe_spacing.definition_of(ews or {}, bhe_type)
    if code == pipe_spacing.LEGACY[bhe_type]:
        return value
    d_p = _safe_float(geom.get(_OUTER_DIAMETER_FIELD))
    if d_p is None:
        d_p = d_p_default
    if d_p is None:
        d_p = _length_mm((default_parameters().get("bhe") or {}).get("outer_diameter_pipe_in"))
    return pipe_spacing.internal_distance(value, code, float(d_p or 0.0), bhe_type)


def pipe_distance_text(ews, *, german=False) -> Optional[str]:
    """The pipe distance of ``ews`` with its definition, "70 mm (centre distance of opposite
    pipes)" in the app language, or for the German report (``german``) "70 mm
    (Mittelpunktabstand gegenüberliegender Rohre)"; None when the field is blank or not a
    number (``pipe_spacing.describe``)."""
    geom = (ews or {}).get("ews") or {}
    return pipe_spacing.describe(
        geom.get(PIPE_DISTANCE_FIELD), pipe_distance_definition(ews), german=german
    )


def _pipe_geometry_message(ews, template_bhe) -> str:
    """:func:`pipe_geometry_message` of the BHE window state ``ews``; ``template_bhe``: the
    template's ``bhe`` section (unit strings)."""
    geom = (ews or {}).get("ews") or {}
    bhe_type = _ews_type(ews)

    def entered(field):
        """``(number, typed)``: the window's value (None when blank)."""
        value = _safe_float(geom.get(field))
        return value, value is not None

    d_p, typed = entered(_OUTER_DIAMETER_FIELD)
    if not typed:
        d_p = _length_mm(template_bhe.get("outer_diameter_pipe_in"))
    d_b, typed = entered(_BOREHOLE_DIAMETER_FIELD)
    if not typed:
        d_b = _length_mm(template_bhe.get("borehole_diameter"))
    value, typed = entered(PIPE_DISTANCE_FIELD)
    if typed:
        code = pipe_spacing.definition_of(ews or {}, bhe_type)
    else:  # the template's value has the calculation's meaning
        value, code = _length_mm(template_bhe.get("pipe_distance")), pipe_spacing.LEGACY[bhe_type]
    numbers = (value, d_p, d_b)
    if any(v is None or not math.isfinite(v) for v in numbers) or d_p <= 0 or d_b <= 0:
        return ""  # not known here: the calculation reports what it cannot use
    problems = pipe_spacing.geometry_problems(value, code, d_p, d_b, bhe_type)
    if not problems:
        return ""
    reasons = {
        "overlap": _tr("the pipes overlap"),
        "outside": _tr("the pipes extend outside the borehole"),
    }
    return _tr(
        "The BHE geometry is not possible: {problem} (pipe distance {value:g} mm, "
        "{definition}; outside diameter {d_p:g} mm; borehole diameter {d_b:g} mm). Correct "
        "it in the BHE window."
    ).format(
        problem=ui_join("; ", [reasons[p] for p in problems]),
        value=value,
        definition=pipe_spacing.in_text(code),
        d_p=d_p,
        d_b=d_b,
    )


def pipe_geometry_message(array_states) -> str:
    """The set-up message when the BHE geometry the calculation would get is not possible
    (the pipes overlap or reach outside the borehole, ``pipe_spacing.geometry_problems``
    with the pipe distance's definition; tolerance 1e-9 mm, so a geometry the calculation
    accepts is never refused here), else "".  The values are the BHE window's, else the
    template's (a blank pipe distance: the template's, in the calculation's meaning).  The
    run builders raise it (:func:`parameters_from_state` with ``strict``)."""
    ews = (array_states or {}).get("ews") or {}
    return _pipe_geometry_message(ews, default_parameters().get("bhe") or {})


def configured_depth(array_states) -> Optional[float]:
    """Configured borehole depth [m] from the Anlagenkonfiguration dialog."""
    return _safe_float(((array_states or {}).get("config", {}) or {}).get("depth"))


# ----------------------------------------------------------------------
# Subsurface (Untergrund) -> homogeneous soil parameters
# ----------------------------------------------------------------------
_log = logging.getLogger(__name__)


def load_materials() -> dict:
    """The material library: the materials supplied with the program, then the
    user's own (``{name: row}``, each row with a ``"shipped"`` flag).

    When the per-user file cannot be read (locked, a newer schema), only the
    supplied materials (logged), so displays and runs still work.
    """
    try:
        return load_material_rows()
    except STORE_ERRORS as exc:
        _log.warning("Could not read the user's materials: %s", exc)
        return shipped_materials()


def _library_entry(name, library):
    """``(row, source)`` of material ``name``: supplied with the program first, then
    the user's own; exact name before any case.  ``({}, "")`` when there is none."""
    name = str(name if name is not None else "").strip()
    if not name:
        return {}, ""
    key = name.casefold()
    for source, shipped in (("shipped", True), ("user", False)):
        rows = {n: r for n, r in library.items() if bool(r.get("shipped")) == shipped}
        if name in rows:
            return rows[name], source
        for other, row in rows.items():
            if other.strip().casefold() == key:
                return row, source
    return {}, ""


def material_defaults(name):
    """Library λ [W/mK] and cᵥ [MJ/(m³·K)] for ``name``, or ``(None, None)``.

    The material supplied with the program first, then the user's own; the exact
    name before another case.
    """
    row, _source = _library_entry(name, load_materials())
    return row.get("conductivity"), row.get("volumetric_heat_capacity")


def save_material(name, conductivity, volumetric_heat_capacity):
    """Add or update one of the user's own materials. Density and ranges already
    stored are kept.  ValueError for a name supplied with the program."""

    return save_material_row(name, conductivity, volumetric_heat_capacity)


@dataclass(frozen=True)
class SoilLayer:
    """One subsurface layer as the calculation reads it (:func:`resolve_layers`).

    ``lam`` [W/(m·K)] and ``cv`` [MJ/(m³·K)] are None when there is no value;
    ``lam_from`` / ``cv_from`` say where a value comes from: ``"project"`` (stored
    in the layer row), ``"shipped"`` (the material supplied with the program),
    ``"user"`` (the user's own library on this computer) or ``""`` (none).
    """

    number: int  # 1-based, in depth order
    top: float  # [m]
    bottom: float  # [m]
    material: str
    lam: Optional[float]
    cv: Optional[float]
    lam_from: str = ""
    cv_from: str = ""
    row: int = -1  # index of the row in the layer list it was read from

    @property
    def missing(self) -> str:
        """``"λ and cᵥ"``, ``"λ"``, ``"cᵥ"`` or ``""``: the values the layer has none of."""
        if self.lam is None and self.cv is None:
            return "λ and cᵥ"
        if self.lam is None:
            return "λ"
        if self.cv is None:
            return "cᵥ"
        return ""


def resolve_layers(layers) -> list:
    """The subsurface layers ``[depth, material, λ, cᵥ]`` as :class:`SoilLayer`, by depth.

    Rows may have 2 or 4 entries; a depth may have a decimal comma; a row whose
    depth is not a number is left out.  A value stored in the row wins; a blank
    (or unreadable) one comes from the library (:func:`material_defaults`).  A
    layer that still has no value stays in the list with ``missing`` set.
    """
    rows = []
    for index, entry in enumerate(layers or []):
        try:
            depth = float(str(entry[0]).replace(",", "."))
        except (ValueError, IndexError, TypeError):
            continue
        try:
            material = str(entry[1]).strip()
        except (IndexError, TypeError):
            material = ""
        lam = _safe_float(entry[2]) if len(entry) > 2 else None
        cv = _safe_float(entry[3]) if len(entry) > 3 else None
        rows.append((depth, index, material, lam, cv))
    rows.sort(key=lambda r: r[0])

    library = None  # read only when a value is not stored
    out, prev = [], 0.0
    for number, (depth, index, material, lam, cv) in enumerate(rows, start=1):
        lam_from = "project" if lam is not None else ""
        cv_from = "project" if cv is not None else ""
        if material and (lam is None or cv is None):
            if library is None:
                library = load_materials()
            entry, source = _library_entry(material, library)
            if lam is None and entry.get("conductivity") is not None:
                lam, lam_from = float(entry["conductivity"]), source
            if cv is None and entry.get("volumetric_heat_capacity") is not None:
                cv, cv_from = float(entry["volumetric_heat_capacity"]), source
        out.append(SoilLayer(number, prev, depth, material, lam, cv, lam_from, cv_from, index))
        prev = depth
    return out


def _layer_place(layer) -> dict:
    return {"n": layer.number, "top": layer.top, "bottom": layer.bottom}


def soil_layer_problems(layers) -> list:
    """Set-up messages of the layer table: bottom depths that are missing, not numbers, not
    above 0, equal or not increasing in table order (batch P1, ROB-12:
    ``gui.core.input_rules.layer_depth_problems``; :func:`resolve_layers` would sort them or
    keep a layer of no thickness without a word), then the layers without λ or cᵥ
    (:func:`layer_value_problems`); [] when the table is fine."""
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
    from gui.core import input_rules

    return input_rules.layer_depth_problems(layers) + layer_value_problems(layers)


def layer_value_problems(layers) -> list:
    """Set-up messages for the layers without λ or cᵥ (every layer, not only those
    above the averaging depth); [] when every layer has both values."""
    problems = []
    for layer in resolve_layers(layers):
        if not layer.missing:
            continue
        if layer.lam is None and layer.cv is None and layer.material:
            text = _tr(
                "Subsurface, layer {n} ({top:g}–{bottom:g} m): “{material}” is not in the "
                "material library and the layer has no λ / cᵥ. Enter the values in the layer "
                "table of the subsurface form or choose a library material."
            )
        elif layer.lam is None and layer.cv is None:
            text = _tr(
                "Subsurface, layer {n} ({top:g}–{bottom:g} m): no material and no λ / cᵥ. "
                "Choose a material in the subsurface form."
            )
        elif not layer.material:  # one value typed, no material: no library lookup
            text = _tr(
                "Subsurface, layer {n} ({top:g}–{bottom:g} m): no material and {value} is "
                "missing. Choose a material in the subsurface form or enter {value} in the "
                "layer table."
            )
        else:
            text = _tr(
                "Subsurface, layer {n} ({top:g}–{bottom:g} m, “{material}”): {value} is missing "
                "(the material library has none). Enter it in the layer table of the "
                "subsurface form."
            )
        problems.append(
            text.format(material=layer.material, value=layer.missing, **_layer_place(layer))
        )
    return problems


def soil_library_notes(layers) -> list:
    """Run notes for the layers whose λ / cᵥ are not stored in the project: one for
    values supplied with the program, one for the user's own library."""
    found = {"shipped": [], "user": []}
    for layer in resolve_layers(layers):
        text = ui_join(
            "",
            [
                str(layer.material or _tr("no material")),
                " ({top:g}–{bottom:g} m)".format(**_layer_place(layer)),
            ],
        )
        for source, names in found.items():
            if source in (layer.lam_from, layer.cv_from):
                names.append(text)
    notes = []
    if found["shipped"]:
        notes.append(
            _tr(
                "Subsurface: λ / cᵥ of {layers} are not stored in the project; the values "
                "supplied with the program were used. Saving the project stores them."
            ).format(layers=ui_join(", ", found["shipped"]))
        )
    if found["user"]:
        notes.append(
            _tr(
                "Subsurface: λ / cᵥ of {layers} are not stored in the project; your own "
                "material library on this computer was used. Saving the project stores them."
            ).format(layers=ui_join(", ", found["user"]))
        )
    return notes


def layer_value_text(value) -> str:
    """The text a layer row stores for λ / cᵥ ``value`` ("" for None): the short
    form when it reads back as the same number, else every digit."""
    if value is None:
        return ""
    value = float(value)
    text = f"{value:g}"
    return text if float(text) == value else repr(value)


def fill_layer_values(layers):
    """``(rows, filled)``: ``layers`` as ``[depth, material, λ, cᵥ]`` rows with every
    λ / cᵥ that is not stored (blank or not a number) filled from the library
    (:func:`resolve_layers`); stored values are kept as they are.  A row whose
    depth is not a number is copied unchanged.  ``filled``: the layers that got
    a value (:class:`SoilLayer`)."""
    resolved = {layer.row: layer for layer in resolve_layers(layers)}
    rows, filled = [], []
    for index, entry in enumerate(layers or []):
        layer = resolved.get(index)
        if layer is None:
            rows.append(list(entry) if isinstance(entry, (list, tuple)) else entry)
            continue
        lam_text = entry[2] if len(entry) > 2 else ""
        cv_text = entry[3] if len(entry) > 3 else ""
        library = ("shipped", "user")
        if layer.lam_from in library:
            lam_text = layer_value_text(layer.lam)
        if layer.cv_from in library:
            cv_text = layer_value_text(layer.cv)
        if layer.lam_from in library or layer.cv_from in library:
            filled.append(layer)
        rows.append([entry[0], entry[1] if len(entry) > 1 else "", lam_text, cv_text])
    return rows, filled


def fill_project_layer_values(project) -> list:
    """Store the library λ / cᵥ in every layer list of ``project`` that lacks them
    (in place: the shared subsurface, each plant's, and those of the scenario
    versions).  Returns the distinct material names whose layers got their values
    and now have both stored; a layer that still lacks one (the library has none, e.g.
    an own material without cᵥ) is left out: its set-up message names it."""
    from gui.core import project as project_mod

    names, incomplete = [], set()
    for layers in project_mod.subsurface_layer_lists(project):
        rows, filled = fill_layer_values(layers)
        for i, row in enumerate(rows):
            layers[i] = row
        for layer in filled:
            if layer.material not in names:
                names.append(layer.material)
        # every layer that still lacks a value, filled now or not
        incomplete.update(layer.material for layer in resolve_layers(layers) if layer.missing)
    # a material with a layer that still lacks a value is not named at all
    return [name for name in names if name not in incomplete]


def effective_soil_properties(layers, max_depth=None):
    """Depth-weighted homogeneous soil properties from stratigraphy layers.

    ``layers`` is a list of rows whose first two entries are
    ``(bottom_depth_m, material_name)`` (cumulative depths).  Rows may carry two
    optional extra entries — ``lambda [W/(m*K)]`` and ``volumetric heat capacity
    [MJ/(m**3*K)]`` — stored with the project; a blank one comes from the
    material library (:func:`resolve_layers`).  Returns
    ``(lambda_eff [W/mK], alpha_eff [m^2/s], heat_capacity_eff [J/m^3K])`` or ``None``.
    A layer without λ or cᵥ is left out here (the displays); a run refuses it
    (:func:`soil_layer_problems`).

    The solver models the ground as a single homogeneous medium, so multiple
    layers are averaged (depth-weighted) down to ``max_depth`` [m] (None: the whole
    table); below the deepest layer of the table that layer is extended down to
    ``max_depth`` (:func:`deepest_layer_note`).  One function for the calculation,
    the subsurface form, the project summary and the report
    (``backend.models.soil_profile.average_layers``).  Note the solver uses
    *diffusivity* directly; volumetric heat capacity only enters via
    alpha = lambda / heat_capacity.
    """
    avg = soil_average(layers, max_depth)
    return None if avg is None else avg.as_tuple()


def soil_average(layers, depth=None):
    """The :class:`~backend.models.soil_profile.SoilAverage` of ``layers`` down to ``depth``
    [m] (None: nothing to average); see :func:`effective_soil_properties`."""
    resolved = resolve_layers(layers)
    if not resolved:
        return None
    return average_layers([(layer.bottom, layer.lam, layer.cv) for layer in resolved],
                          _safe_float(depth))


def soil_profile_of(states) -> Optional[dict]:
    """The plant's layered ground as plain data for the backend
    (``backend.models.soil_profile``): ``{"layers": [[bottom, λ, cᵥ], ...], "heat_flow"}``,
    None without layers.  The final check of an optimization averages it again.  Batch P2:
    ``"aquifer"`` and ``"velocity"`` as well while groundwater acts only in part of the
    ground (:func:`_aquifer_keys`)."""
    sub = (states or {}).get("subsurface") or {}
    resolved = resolve_layers(sub.get("layers"))
    if not resolved:
        return None
    layers = [[layer.bottom, layer.lam, layer.cv] for layer in resolved]
    return {
        "layers": layers,
        "heat_flow": _safe_float(sub.get("qgeo")),
        **_aquifer_keys(sub, resolved),
    }


# ----------------------------------------------------------------------
# Groundwater only in the layers marked as aquifer (batch P2, decision 6; batch P1 PE-12a)
# ----------------------------------------------------------------------
def _marks_of(resolved, layer_gw) -> list:
    """The aquifer marks of the resolved layers in depth order (``layer_gw`` is one tick per
    table row, :attr:`SoilLayer.row`)."""
    marks = list(layer_gw or [])
    return [bool(layer.row < len(marks) and _truthy(marks[layer.row])) for layer in resolved]


def aquifer_fraction(layers, layer_gw, depth) -> Optional[tuple]:
    """``(marked [m], depth [m])``: the thickness of the layers marked as water-bearing
    (``layer_gw``, one tick per row of ``layers``, the Subsurface window's "Aquifer" column)
    from the surface down to ``depth``, with the same layers as λ (:func:`resolve_layers`,
    the deepest layer extended down to ``depth``; ``backend.models.soil_profile.
    aquifer_share``).  None without layers or a depth."""
    resolved = resolve_layers(layers)
    limit = _safe_float(depth)
    if not resolved or limit is None or limit <= 0.0:
        return None
    profile = {"layers": [[layer.bottom, layer.lam, layer.cv] for layer in resolved],
               "aquifer": _marks_of(resolved, layer_gw), "velocity": 1.0}
    found = aquifer_share(profile, limit)
    if found is None:
        return None
    return float(found[0]), float(limit)


def _aquifer_keys(sub, resolved) -> dict:
    """The profile keys of groundwater in the aquifer layers (batch P2,
    ``backend.models.soil_profile``): ``{"aquifer": [bool per layer, depth order],
    "velocity": v}`` while groundwater is on, v is a number other than 0 and at least one
    layer is not marked; {} otherwise (every layer marked: v acts on the whole length, the
    calculation is exactly the one before batch P2)."""
    sub = sub if isinstance(sub, dict) else {}
    if not _truthy(sub.get("gw_enabled")) or not resolved:
        return {}
    velocity = _finite(sub.get("adv_velocity"))
    if velocity is None or velocity == 0.0:
        return {}
    marks = _marks_of(resolved, sub.get("layer_gw"))
    if all(marks):
        return {}
    return {"aquifer": marks, "velocity": float(velocity)}


def groundwater_record(sub, depth) -> Optional[dict]:
    """The groundwater of the subsurface state ``sub`` at the averaging ``depth`` [m] (batch
    P2): ``{"gw_velocity": v, "gw_effective": v_eff, "gw_aquifer": h_aq, "gw_depth": depth}``
    (``backend.models.soil_profile.groundwater_at``), or None when v acts on the whole length
    (groundwater off, v 0 or not a number, every layer marked) or without layers or a depth.
    One computation for the run set-up, the form, the summary and the report."""
    sub = sub if isinstance(sub, dict) else {}
    resolved = resolve_layers(sub.get("layers"))
    keys = _aquifer_keys(sub, resolved)
    limit = _safe_float(depth)
    if not keys or limit is None or limit <= 0.0:
        return None
    profile = {"layers": [[layer.bottom, layer.lam, layer.cv] for layer in resolved], **keys}
    return groundwater_at(profile, limit)


def record_share(record) -> Optional[float]:
    """The aquifer share h_aq / L of a :func:`groundwater_record` (1.0 when v_eff = v)."""
    if not record:
        return None
    v, v_eff = float(record["gw_velocity"]), float(record["gw_effective"])
    return 1.0 if v_eff == v else (v_eff / v if v else 0.0)


def _metres(value) -> str:
    """A depth or thickness [m] as the notes show it (0.1 m, no trailing zeros)."""
    return f"{round(float(value), 1):g}"


def effective_velocity_text(value) -> str:
    """An effective velocity [m/s] as the notes show it (three digits, "7.5e-08")."""
    return f"{float(value):.3g}"


def aquifer_note(sub, depth) -> str:
    """The note on groundwater in the aquifer layers (batch P2, decision 6) while groundwater
    is on with a velocity other than 0 and the layers marked as aquifer cover only part of
    the ground down to the averaging ``depth`` [m]: the calculation uses v_eff = v · h_aq / L
    (or no flow when no marked layer lies above ``depth``); "" otherwise (every layer marked
    down to ``depth``: v)."""
    record = groundwater_record(sub, depth)
    if record is None:
        return ""
    marked, total = record["gw_aquifer"], record["gw_depth"]
    if record_share(record) >= 1.0:
        return ""
    if record_share(record) <= 0.0:
        return _tr(
            "Groundwater: no layer marked as aquifer lies above the averaging depth ({depth} m); "
            "the calculation uses no groundwater flow (v_eff = 0 m/s)."
        ).format(depth=_metres(total))
    return _tr(
        "Groundwater: v = {velocity} m/s acts only in the layers marked as aquifer, {marked} of "
        "{depth} m down to the averaging depth; the calculation uses v_eff = v · "
        "{marked}/{depth} = {effective} m/s."
    ).format(velocity=f"{record['gw_velocity']:g}", marked=_metres(marked),
             depth=_metres(total), effective=effective_velocity_text(record["gw_effective"]))


def aquifer_block_text() -> str:
    """The message of groundwater on with v not 0 and no layer marked as aquifer (batch P2:
    it blocks the calculation; the text of ``gui.core.input_rules.aquifer_finding``)."""
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
    from gui.core import input_rules

    return input_rules.aquifer_text()


def aquifer_blocked(sub) -> bool:
    """Groundwater is on with a velocity other than 0 (a number) and the layers resolve, but
    none of them is marked as aquifer (batch P2: the calculation is blocked)."""
    sub = sub if isinstance(sub, dict) else {}
    if not _truthy(sub.get("gw_enabled")):
        return False
    velocity = _finite(sub.get("adv_velocity"))
    if velocity is None or velocity == 0.0:
        return False
    resolved = resolve_layers(sub.get("layers"))
    return bool(resolved) and not any(_marks_of(resolved, sub.get("layer_gw")))


def _joint_groundwater_note(profile, plants, depths, velocity) -> str:
    """The set-up note of a joint run whose one groundwater velocity ``velocity`` [m/s] is
    the smallest effective velocity of its BHE systems (batch P2), each system with its
    aquifer thickness down to its own depth (``depths`` [m], in the order of ``plants``)."""
    items = []
    for p, depth in zip(plants, depths):
        record = groundwater_at(profile, depth)
        if record is None:
            continue
        items.append(
            _tr("{name}: aquifer {marked} of {depth} m").format(
                name=_plant_label(p.get("name"), int(p["index"])),
                marked=_metres(record["gw_aquifer"]),
                depth=_metres(record["gw_depth"]),
            )
        )
    return _tr(
        "Groundwater: the joint calculation has one velocity for all BHE systems, the smallest "
        "of their effective velocities: v_eff = {effective} m/s ({items}). No BHE system gets "
        "more flow than in a calculation of its own."
    ).format(effective=effective_velocity_text(velocity), items=ui_join(", ", items))


def _geothermal_rows(sub) -> Optional[list]:
    """The rows ``[[bottom m, qGEO / λ K/m], ...]`` of the layered ground temperature of the
    subsurface state ``sub`` (:func:`backend.models.soil_profile.geothermal_profile` of the
    resolved layers, as :func:`soil_profile_of` gives them); None for one λ or no heat flow."""
    resolved = resolve_layers((sub or {}).get("layers"))
    if not resolved:
        return None
    return geothermal_profile(
        [[layer.bottom, layer.lam, layer.cv] for layer in resolved], _safe_float(sub.get("qgeo"))
    )


def layer_gradients_text(rows) -> str:
    """The gradients qGEO / λ of the layers in mK/m from the top layer down ("38.2 / 28.3 /
    19.1"); ``rows`` as :func:`backend.models.soil_profile.geothermal_profile` gives them."""
    return " / ".join(f"{float(row[1]) * 1000.0:.1f}" for row in rows or [])


def geothermal_profile_note(rows) -> str:
    """The set-up note of a layered ground temperature (``rows`` of
    :func:`backend.models.soil_profile.geothermal_profile`)."""
    return _tr(
        "Subsurface: the undisturbed ground temperature follows the layers, T(z) = T0 + "
        "qGEO·∫dz/λ(z): {grads} mK/m from the top layer down (below the table that of the "
        "deepest layer)."
    ).format(grads=layer_gradients_text(rows))


def deepest_layer_extension(layers, depth):
    """``(bottom of the table [m], depth [m], material)`` when ``depth`` lies below the
    deepest layer (that layer is then extended down to it), else None."""
    avg = soil_average(layers, depth)
    if avg is None or not avg.extended_by > 0.0:
        return None
    resolved = resolve_layers(layers)
    return avg.profile_bottom, float(avg.depth), resolved[-1].material


def deepest_layer_note(layers, depth) -> str:
    """The note of :func:`deepest_layer_extension` ("" when the table reaches ``depth``)."""
    found = deepest_layer_extension(layers, depth)
    if found is None:
        return ""
    bottom, depth, material = found
    return _tr(
        "Subsurface: the layer table ends at {bottom:g} m; the deepest layer ({material}) is "
        "extended down to {depth:g} m."
    ).format(bottom=bottom, depth=depth, material=material or _tr("no material"))


def _template_length() -> float:
    """The borehole length of the default template [m] (a plant without a depth runs with it)."""
    text = str((default_parameters().get("bhe") or {}).get("length") or "100 m")
    return float(_safe_float(text.split()[0]) or 100.0)


def simulation_soil_depth(states) -> float:
    """The depth [m] a simulation averages the soil down to: the plant's borehole length
    (plant configuration; the template's without one).  A reference depth in the
    subsurface form is not used by a simulation."""
    depth = configured_depth(states)
    return float(depth) if depth is not None else _template_length()


def reference_depth(states) -> Optional[float]:
    """The reference depth [m] entered in the subsurface form (None: blank)."""
    value = _safe_float(((states or {}).get("subsurface") or {}).get("ref_depth"))
    return value if value is not None and value > 0 else None


def optimization_start_length(states, lo=None, hi=None) -> float:
    """The start length [m] of the plant's optimization: its borehole depth (90 m without
    one), within ``[lo, hi]`` (L_min / L_max) as the optimizer starts on the bound."""
    length = float(configured_depth(states) or 90.0)
    if lo is None or hi is None:
        lo, hi = optimization_length_bounds(states)
    return min(max(length, float(lo)), float(hi))


def optimization_length_bounds(states) -> tuple:
    """``(L_min, L_max)`` [m] of the plant's optimization (its settings, else the template)."""
    opt = (states or {}).get("optimization") or {}
    con = default_parameters().get("constraints") or {}
    lo = _safe_float(opt.get("l_min"))
    hi = _safe_float(opt.get("l_max"))
    if lo is None:
        lo = _safe_float(str(con.get("L_min", "50 m")).split()[0]) or 50.0
    if hi is None:
        hi = _safe_float(str(con.get("L_max", "150 m")).split()[0]) or 150.0
    return float(lo), float(hi)


def optimization_soil_depth(states, lo=None, hi=None) -> tuple:
    """``(depth [m], source)``: the depth an optimization averages the soil down to, the
    reference depth of the subsurface form (``source`` "reference"), else the start length
    (``source`` "start").  The final check averages again at the optimized length."""
    ref = reference_depth(states)
    if ref is not None:
        return ref, "reference"
    return optimization_start_length(states, lo, hi), "start"


def soil_averaging_depth(states, role=None) -> float:
    """The depth [m] the plant averages the soil down to in a run of ``role`` ("sim" or
    "opt"; None: the plant's Optimization tick decides): :func:`simulation_soil_depth` or
    :func:`optimization_soil_depth`."""
    if role is None:
        role = "opt" if ((states or {}).get("options") or {}).get("optimierung") else "sim"
    if role == "opt":
        return optimization_soil_depth(states)[0]
    return simulation_soil_depth(states)


def soil_depth_note(depth, source) -> str:
    """The set-up note naming the averaging depth (``source`` "length", "reference", "start"
    or "rerun": the corrected length of the previous run, "Re-optimize fully"; "" for
    another source)."""
    text = {
        "length": _tr("Subsurface: soil values averaged over the borehole length ({depth:g} m)."),
        "reference": _tr(
            "Subsurface: soil values averaged down to the reference depth ({depth:g} m) during "
            "the optimization; the final check averages them at the optimized length."
        ),
        "start": _tr(
            "Subsurface: soil values averaged down to the start length ({depth:g} m) during "
            "the optimization; the final check averages them at the optimized length."
        ),
        "rerun": _tr(
            "Subsurface: soil values averaged down to {depth:g} m during the optimization (the "
            "corrected length of the previous run, as reference depth for this run only); the "
            "final check averages them at the optimized length."
        ),
    }.get(source)
    return "" if text is None else text.format(depth=float(depth))


# ----------------------------------------------------------------------
# Demand (thermal load) from the GUI
# ----------------------------------------------------------------------
def load_profile_file(path: str) -> np.ndarray:
    """Load an hourly load profile [W] from CSV/Excel (first numeric column)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xls"):

        df = pd.read_excel(path)
        num = df.select_dtypes(include="number")
        if num.shape[1] == 0:
            raise ValueError(_tr("No numeric column found in the Excel file."))
        return num.iloc[:, 0].to_numpy(dtype=float).ravel()
    # CSV / text
    arr = np.loadtxt(path, delimiter=",")
    arr = np.asarray(arr, dtype=float)
    if arr.ndim > 1:
        arr = arr[:, 0]
    return arr.ravel()


def building_to_ground(load_w: np.ndarray, cop: float, eer: float) -> np.ndarray:
    """Convert a building load to a ground load using COP/EER.

    Heating (positive) draws less from the ground than the building needs:
    q_ground = q_building * (1 - 1/COP).  Cooling (negative) injects more:
    q_ground = q_building * (1 + 1/EER).
    """
    out = np.array(load_w, dtype=float)
    heating = out > 0
    cooling = out < 0
    if cop and cop > 0:
        out[heating] = out[heating] * (1.0 - 1.0 / cop)
    if eer and eer > 0:
        out[cooling] = out[cooling] * (1.0 + 1.0 / eer)
    return out


_building_to_ground = building_to_ground  # the name used by older callers


def split_building_to_ground(heat_w, cool_w, cop: float, eer: float) -> np.ndarray:
    """The ground load of a building that is heated and cooled in the same step.

    ``heat_w`` and ``cool_w`` are the building's heating and cooling [W], both zero or
    greater.  Each is converted on its own (:func:`building_to_ground`), and the ground
    load is their difference: q_ground = heat * (1 - 1/COP) - cool * (1 + 1/EER).
    """
    heat = np.array(heat_w, dtype=float)
    cool = np.array(cool_w, dtype=float)
    if cop and cop > 0:
        heat = heat * (1.0 - 1.0 / cop)
    if eer and eer > 0:
        cool = cool * (1.0 + 1.0 / eer)
    return heat - cool


#: the demand keys of domestic hot water: on / off, annual total [MWh/a], COP
DHW_KEYS = ("dhw", "dhw_total", "dhw_cop")
#: the demand key of the option "Repeat the last year" (True: on)
REPEAT_LAST_YEAR_KEY = "repeat_last_year"


@dataclass(frozen=True)
class DhwLoad:
    """Domestic hot water of a plant (demand window, ``demand["dhw"]`` on).

    ``total_mwh`` [MWh/a] is the building's hot-water energy and ``cop`` the COP of the
    heat pump that makes it.  The total is spread as constant power over all hours of the
    year: ``building_w`` [W]; the ground gives ``ground_w`` = ``building_w`` × (1 − 1/COP)
    (``ground_mwh`` [MWh/a]).  It is added to every value of the ground load, also to a
    profile entered as ground load.
    """

    total_mwh: float
    cop: float
    building_w: float
    ground_w: float
    ground_mwh: float


def dhw_on(demand: Optional[dict]) -> bool:
    """Domestic hot water is switched on in the demand ``demand`` (off by default)."""
    return bool((demand or {}).get("dhw"))


def repeat_last_year_on(demand: Optional[dict]) -> bool:
    """The demand's option "Repeat the last year" is on (off by default)."""
    return bool((demand or {}).get(REPEAT_LAST_YEAR_KEY))


def _dhw_values(demand):
    """``(total [MWh/a], COP)`` as entered, each None when blank or not a finite number."""
    demand = demand or {}
    return _finite(demand.get("dhw_total")), _finite(demand.get("dhw_cop"))


def _dhw_from_file(demand: Optional[dict]) -> bool:
    """Hot water is on and comes from a column of the imported file (``dhw_source``
    "profile", ``profile_dhw`` [W per value]; batch T2) instead of the annual total."""
    return dhw_on(demand) and demand_model.dhw_source_of(demand) == "profile"


def _profile_size(demand) -> Optional[int]:
    """The number of stored profile values (None without a list of them)."""
    values = (demand or {}).get("profile_values")
    return len(values) if isinstance(values, (list, tuple, np.ndarray)) else None


def dhw_problem(demand: Optional[dict]) -> str:
    """What is wrong with the hot-water inputs while hot water is on ("" when it is off or
    valid), in the app language.  Annual total (``dhw_source`` "total" or absent): the total
    must be 0 or more; from the file (``dhw_source`` "profile"): ``profile_dhw`` must have
    one finite value of 0 or more per value of the load profile (no total is needed); both:
    the COP must be 1 or more."""
    if not dhw_on(demand):
        return ""
    total, cop = _dhw_values(demand)
    if _dhw_from_file(demand):
        if cop is not None and cop >= 1 and (
            demand_model.dhw_building_w(demand, _profile_size(demand)) is None
        ):
            return _tr(
                "Domestic hot water from the file is switched on, but the project has no "
                "hot-water values that fit the load profile: please import the file again in "
                "the heating / cooling demand window."
            )
    elif total is None or total < 0:
        return _tr(
            "Domestic hot water is switched on, but its annual total is missing or not "
            "valid: please enter it (MWh/a, 0 or more) in the heating / cooling demand window."
        )
    if cop is None or cop < 1:
        return _tr(
            "Domestic hot water is switched on, but its COP is missing or not valid: "
            "please enter a COP of 1 or more in the heating / cooling demand window."
        )
    return ""


def dhw_load(demand: Optional[dict]) -> Optional[DhwLoad]:
    """:class:`DhwLoad` of the demand ``demand`` (the annual total); None when hot water is
    off, its inputs are not valid (:func:`dhw_problem` says why) or it comes from a file
    column (the constant model does not apply: :func:`gui.core.demand_model.summary` gives
    its energies)."""
    if not dhw_on(demand) or _dhw_from_file(demand) or dhw_problem(demand):
        return None
    total, cop = _dhw_values(demand)
    building_w = total * 1e6 / timestep.HOURS_PER_YEAR
    ground_w = building_w * (1.0 - 1.0 / cop)
    return DhwLoad(
        total_mwh=total,
        cop=cop,
        building_w=building_w,
        ground_w=ground_w,
        ground_mwh=ground_w * timestep.HOURS_PER_YEAR / 1e6,
    )


def _dhw_file_mwh(demand, years=None) -> float:
    """The building's hot water [MWh] of a file column in year 1 (as the run reads the
    profile for the operating ``years``, :func:`gui.core.demand_model.summary`); the mean of
    all values over 8760 h when the profile's length gives no years."""
    try:
        building = demand_model.summary(demand, years).annual.get("dhw")
    except (TypeError, ValueError):
        building = None
    if building is None:
        values = np.asarray((demand or {}).get(demand_model.DHW_PROFILE_KEY), dtype=float)
        building = float(np.mean(values)) * timestep.HOURS_PER_YEAR / 1e6
    return float(building)


def _dhw_file_ground_mwh(demand, cop: float, years=None) -> float:
    """The ground part [MWh] of the hot water of a file column in year 1
    (:func:`_dhw_file_mwh` × (1 − 1/COP))."""
    return _dhw_file_mwh(demand, years) * (1.0 - 1.0 / cop)


def dhw_note(demand: Optional[dict], years=None) -> str:
    """The set-up note on the hot water added to the ground load ("" when it is off or not
    valid): the annual total as a constant, or a column of the load file per time step
    (its year 1 read for the operating ``years``, None: from the profile's length)."""
    if _dhw_from_file(demand):
        if dhw_problem(demand):
            return ""
        cop = _dhw_values(demand)[1]
        return _tr(
            "Domestic hot water: from the load file ({energy:.1f} MWh/a from the ground in "
            "year 1, COP {cop:g}), added to the ground load per time step."
        ).format(energy=_dhw_file_ground_mwh(demand, cop, years), cop=cop)
    load = dhw_load(demand)
    if load is None:
        return ""
    return _tr(
        "Domestic hot water: {total:g} MWh/a with COP {cop:g}, a constant {power:.2f} kW "
        "({energy:.1f} MWh/a) from the ground added to every value of the ground load."
    ).format(
        total=load.total_mwh,
        cop=load.cop,
        power=load.ground_w / 1e3,
        energy=load.ground_mwh,
    )


def profile_split(demand: Optional[dict], size: int):
    """``(heat_w, cool_w)`` of a demand that keeps heating and cooling apart, else None.

    A load template may heat and cool in the same month: the demand window then saves
    ``profile_heat`` and ``profile_cool`` (both zero or greater) next to
    ``profile_values`` (their difference).  They count only when both have ``size``
    values, the length of the profile.
    """
    demand = demand or {}
    heat, cool = demand.get("profile_heat"), demand.get("profile_cool")
    if heat is None or cool is None:
        return None
    heat = np.asarray(heat, dtype=float).ravel()
    cool = np.asarray(cool, dtype=float).ravel()
    if heat.size != int(size) or cool.size != int(size):
        return None
    return heat, cool


# The set-up message when a plant has no load profile: the monthly energies of the monthly
# table are its profile.  An older project may hold values in the old monthly table
# (``table_data``, without units), which is not used.
_NO_PROFILE = (
    "no load profile. Enter the monthly energies in the monthly table of the heating / "
    "cooling demand window, or import a load profile there."
)
_TABLE_ONLY = (
    "no load profile. The old monthly table of this project (without units) is not used: "
    "enter the monthly energies in the monthly table of the heating / cooling demand "
    "window, or import a load profile."
)
# batch P1 (ROB-08): a profile of zeros only (no heating, cooling or hot water, no peak) is
# no load: the run stops with this message (gui.core.input_rules.load_is_zero)
_ZERO_PROFILE = (
    "the load profile has only zeros (no heating, cooling or hot water). Enter the monthly "
    "energies in the monthly table of the heating / cooling demand window, or import a load "
    "profile there."
)


def missing_profile_text(demand: Optional[dict]) -> str:
    """The set-up message of a demand without a load (the text after the plant's name, in
    the app language; "" when it has one): without ``profile_values`` :data:`_TABLE_ONLY`
    when the old monthly table holds values, else :data:`_NO_PROFILE`; with values that are
    all zero (``gui.core.input_rules.load_is_zero``, batch P1) :data:`_ZERO_PROFILE`."""
    demand = demand or {}
    if demand.get("profile_values"):
        # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
        from gui.core import input_rules

        return _tr(_ZERO_PROFILE) if input_rules.load_is_zero(demand) else ""
    if demand_table_has_values(demand):
        return _tr(_TABLE_ONLY)
    return _tr(_NO_PROFILE)


def plant_peaks(array_states, demand_w, plant: str) -> tuple:
    """``(PeakLoads or None, notes)``: the peak loads of the plant's monthly table on the
    ground side, one entry per value of the run's monthly load ``demand_w``
    (:func:`gui.core.monthly_table.peak_loads`; the factors of :func:`ground_load_profile`
    per month, :func:`gui.core.demand_model.peak_factors`: COP / EER, defaults 4.0 / 5.0,
    the cooling type, monthly values, and the hot water's ground load when it is on; a
    demand without the T2 keys gives the numbers of before).

    None and no note without peaks; None and a note when the profile is not monthly
    (hourly data contains its peaks).  A peak that breaks a rule of the monthly table
    raises a ``ValueError`` with the plant's name in front (``plant``), like
    :func:`dhw_problem`."""
    d = (array_states or {}).get("demand") or {}
    if not monthly_table.has_peaks(d):
        return None, []
    if not monthly_table.is_monthly(d):
        return None, [
            _tr(
                "Peak loads of the monthly table are not used: the load profile is not "
                "monthly (hourly data contains its peaks)."
            )
        ]
    problem = monthly_table.peak_problem(d)
    if problem:
        raise ValueError(f"{plant}: {problem}")
    n_values = int(np.asarray(demand_w).size)
    g_heat, g_cool, dhw_w = demand_model.peak_factors(d, n_values)
    try:
        peaks = monthly_table.peak_loads(
            d,
            n_values,
            cop=_safe_float(d.get("cop")) or demand_model.FALLBACK_COP,
            eer=_safe_float(d.get("eer")) or demand_model.FALLBACK_EER,
            dhw_w=dhw_w,
            factors=(g_heat, g_cool),
        )
    except ValueError as exc:
        raise ValueError(f"{plant}: {exc}") from exc
    n_heat, n_cool = monthly_table.peak_counts(d)
    note = _tr(
        "Peak loads (monthly table): heating peaks in {nh} months, cooling peaks in {nc} "
        "months, added to the monthly steps as short pulses; the monthly energy is kept."
    ).format(nh=n_heat, nc=n_cool)
    return peaks, [note]


def demand_table_has_values(demand: Optional[dict]) -> bool:
    """True when the demand window's monthly table (``demand["table_data"]``) holds a number."""
    for row in (demand or {}).get("table_data") or []:
        cells = row if isinstance(row, (list, tuple)) else [row]
        if any(_safe_float(cell) is not None for cell in cells):
            return True
    return False


def demand_from_state(array_states, years: Optional[int] = None):
    """Return ``(demand_w, note)``: the load profile imported in the demand window.

    The profile imported in the Wärme-/Kältebedarf dialog is used as-is (converted
    building->ground if the user marked it a building load), with the domestic hot
    water's constant ground load added when it is on (:func:`dhw_load`); a leap-year
    profile loses 29 February (``timestep.drop_leap_day`` with the operating ``years``,
    or whole years when they are not given), the note then says so too.  With the
    option "Repeat the last year" a profile of 2 to ``years`` - 1 whole years gets its
    last year repeated up to ``years`` (``timestep.repeat_last_year``).  Without a
    profile (the monthly energies of the monthly table are one), or when an older
    project's profile file cannot be read, a ``ValueError`` with a set-up message is
    raised.  The builders put the plant's name in front of the message.  The peak loads of
    the monthly table come from :func:`plant_peaks`.
    """
    arr, notes = _demand_notes(array_states, years)
    return arr, ui_join(" ", notes)


def _demand_notes(array_states, years=None):
    """``(demand_w, notes)`` of :func:`demand_from_state`: the import note, the hot-water
    note, then notes on a dropped 29 February and on a repeated last year."""
    arr, note = _imported_demand(array_states, years)
    demand = (array_states or {}).get("demand") or {}
    notes = [note, dhw_note(demand, years)]
    arr, step_notes = _demand_steps(arr, demand, years)
    notes += step_notes
    return arr, [text for text in notes if text]


def _demand_steps(arr, demand, years=None):
    """``(series, notes)``: ``arr`` (a series of the stored profile's length) with the steps
    the run applies to the load (:func:`_demand_notes`): 29 February dropped (with the
    operating ``years``, or whole years when they are not given) and, with the option "Repeat
    the last year", the last year repeated up to ``years``; ``notes`` on both."""
    partial = timestep.partial_years(arr.size, years) if repeat_last_year_on(demand) else None
    if partial is not None:
        # the years the profile covers lose 29 February, then the last year is repeated
        arr, leap = timestep.drop_leap_day(arr, partial[1])
        arr, repeated = timestep.repeat_last_year(arr, years)
        return arr, [leap, repeated]
    arr, leap = timestep.drop_leap_day(arr, years)
    return arr, [leap]


def free_cooling_input(array_states, years=None, n_values=None) -> Optional[dict]:
    """The input of the free-cooling check of a run (batch P1, V-23; the check itself is the
    backend's, it does not change the ground load): ``{"limit_c", "mode", "share_entered",
    "cooling_w"}`` when the plant's demand is a building load with free cooling ("passive"
    or "mixed", :data:`FREE_COOLING_CHECK_MODES`) and its free-cooling temperature
    (``limit_temperature``) is a number; None otherwise.

    ``cooling_w``: the building's cooling power [W] per value, >= 0
    (:func:`gui.core.demand_model.building_parts` of the stored profile, or of the profile
    file), with the steps of the run's load (:func:`_demand_steps` with the operating
    ``years``), so it lines up with the load; ``share_entered``: the free-cooling share [%]
    of "mixed" as entered (0-100), None when it is blank or the type is "passive".
    ``n_values``: the length of the run's load; a series of another length gives None (the
    check is left out rather than misaligned).
    """
    d = (array_states or {}).get("demand") or {}
    mode = d.get(demand_model.COOLING_MODE_KEY)
    if demand_model.kind_of(d) != demand_model.KIND_BUILDING:
        return None
    if mode not in FREE_COOLING_CHECK_MODES:
        return None
    limit = _finite(d.get("limit_temperature"))
    if limit is None:
        return None
    values = d.get("profile_values")
    try:
        if values:
            arr = np.asarray(values, dtype=float).ravel()
        elif d.get("profile_path"):
            arr = load_profile_file(d.get("profile_path"))
        else:
            return None
        split = profile_split(d, arr.size) if values else None
        cooling = np.asarray(demand_model.building_parts(d, arr, split).cool_w, dtype=float)
    except (OSError, ValueError, TypeError):  # the load was read before: no check, no failure
        _log.warning(
            "the cooling series of the free-cooling check could not be read", exc_info=True
        )
        return None
    cooling = np.where(np.isfinite(cooling) & (cooling > 0.0), cooling, 0.0)
    cooling = np.asarray(_demand_steps(cooling, d, years)[0], dtype=float)
    if n_values is not None and cooling.size != int(n_values):
        _log.warning(
            "free-cooling check left out: %d cooling values for a load of %d",
            cooling.size,
            int(n_values),
        )
        return None
    share = None
    if mode == "mixed":
        entered = _finite(d.get(demand_model.FREE_SHARE_KEY))
        share = None if entered is None else min(max(entered, 0.0), 100.0)
    return {
        "limit_c": float(limit),
        "mode": str(mode),
        "share_entered": share,
        "cooling_w": cooling,
    }


def extended_profile(values, demand: Optional[dict], years) -> tuple:
    """``(values, covered)`` for displays: ``values`` (a series of the stored profile's
    length) with the last year repeated up to the operating ``years`` when the option
    "Repeat the last year" of ``demand`` is on and the profile covers 2 to ``years`` - 1
    whole years (``covered``: the years it covers, else None and ``values`` as they are).
    A leap-year profile keeps its 29 February here (the run drops it first)."""
    values = np.asarray(values, dtype=float).ravel()
    partial = timestep.partial_years(values.size, years) if repeat_last_year_on(demand) else None
    if partial is None:
        return values, None
    covered = int(partial[1])
    per_year = values.size // covered
    rest = int(years) - covered
    return np.concatenate([values, np.tile(values[-per_year:], rest)]), covered


def _imported_demand(array_states, years=None):
    """``(demand_w, note)``: the imported profile as it was saved (no leap day dropped, no
    year repeated) as ground load, with the hot water's ground load when it is on; its
    length read for the operating ``years`` (the month blocks of monthly COP / EER,
    :func:`ground_load_profile`; None: from the length alone)."""
    d = (array_states or {}).get("demand", {}) or {}
    values = d.get("profile_values")
    path = d.get("profile_path")

    if values:
        arr = np.asarray(values, dtype=float).ravel()
    elif path:
        name = os.path.basename(str(path))
        again = _tr("Please import the load profile again in the heating / cooling demand window.")
        if not os.path.isfile(path):
            raise ValueError(
                _tr("Load profile file {name} not found. {again}").format(name=name, again=again)
            )
        try:
            arr = load_profile_file(path)
        except Exception as exc:
            raise ValueError(
                _tr("Load profile file {name} cannot be read ({error}). {again}").format(
                    name=name, error=exc, again=again
                )
            ) from exc
        if not arr.size:
            raise ValueError(
                _tr("Load profile file {name} has no values. {again}").format(
                    name=name, again=again
                )
            )
    elif demand_table_has_values(d):
        raise ValueError(_tr(_TABLE_ONLY))
    else:
        raise ValueError(_tr(_NO_PROFILE))

    # heating and cooling in the same step (a load template): each converted on its own
    split = profile_split(d, arr.size) if values else None
    parts = [arr] if split is None else [arr, *split]
    if not all(np.all(np.isfinite(part)) for part in parts):
        raise ValueError(
            _tr(
                "The load profile has values that are not numbers (NaN or infinite). "
                "Please import the load profile again in the heating / cooling demand window."
            )
        )
    problem = dhw_problem(d)
    if problem:
        raise ValueError(problem)
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
    from gui.core import input_rules

    # batch P1 (ROB-08): zeros only (no heating, cooling or hot water, no peak) is no load
    if input_rules.load_is_zero(d, None if values else arr):
        raise ValueError(_tr(_ZERO_PROFILE))
    arr = ground_load_profile(d, arr, split, years=years)
    if d.get("source") == "building":
        note = _tr(
            "Load profile: imported (building load → ground load: {conversion}, {n} values)."
        ).format(conversion=demand_model.conversion_text(d), n=arr.size)
    else:
        note = _tr("Load profile: imported (ground load, {n} values).").format(n=arr.size)
    return arr, note


def ground_load_profile(demand: Optional[dict], values=None, split=None, *,
                        years=None) -> np.ndarray:
    """The ground load [W] the run uses for the profile of the demand window, for displays
    (no leap day dropped, no year repeated): ``values`` (default ``demand["profile_values"]``)
    or a template's ``split`` ``(heating, cooling)``, converted for a building load (COP,
    the cooling type, monthly COP / EER in the month blocks of the length read for the
    operating ``years``), plus the hot water's ground load when it is on (the annual total
    or a file column).  :func:`gui.core.demand_model.ground_load`: a demand without the T2
    keys gives the numbers of before, bit for bit (COP / EER, cooling with the EER,
    defaults 4.0 / 5.0)."""
    return demand_model.ground_load(demand, values, split, years=years)


def _plant_label(name, array_index) -> str:
    """The plant's name in set-up messages."""
    return name or _tr("BHE system {n}").format(n=array_index)


def _plant_demand(array_states, plant: str, years: int):
    """``(demand_w, notes)`` (:func:`demand_from_state`, ``years``: the operating years)
    with the plant's name in front of a set-up message."""
    try:
        return _demand_notes(array_states, years)
    except ValueError as exc:
        raise ValueError(f"{plant}: {exc}") from exc


def positions_from_state(array_states: Optional[dict], array_index: int):
    """Return ``(positions_metric, note)`` from the GUI config table (``None`` without rows)."""
    positions, note, _ = _positions_frame(array_states, array_index)
    return positions, note


def _positions_frame(array_states, array_index):
    """``(positions_metric, note, georef)`` of the config table.

    ``(None, note, None)`` when the table has no rows.
    """
    coords_ll = _table_lonlat(array_states)
    if coords_ll:
        arr, _to_metric, georef = _lonlat_frame(np.asarray(coords_ll, dtype=float))
        note = _tr("Borehole positions from the system configuration ({n} boreholes).").format(
            n=arr.shape[0]
        )
        return arr, note, georef
    return None, _tr("No borehole positions in the system configuration."), None


def _area_metric(array_states, array_index):
    """``(polygon_metric, note, to_metric, georef)``; ``to_metric`` maps lon/lat into that frame.

    All but the note are ``None`` when the configuration has no area.
    """
    config = (array_states or {}).get("config", {}) or {}
    try:
        area_ll = geo.area_geometry(config)  # (lon, lat)
    except (ValueError, IndexError, TypeError):
        area_ll = None
    if area_ll is not None and not area_ll.is_empty:
        parts = list(getattr(area_ll, "geoms", [area_ll]))
        if len(parts) == 1:
            polygon, to_metric, georef = _polygon_frame(parts[0])
            return polygon, _tr("Open area from the system configuration."), to_metric, georef
        # every part: the optimizer splits the area into convex parts
        polygon, to_metric, georef = _polygon_frame(area_ll)
        return (
            polygon,
            _tr("Open area from the system configuration: {n} parts.").format(n=len(parts)),
            to_metric,
            georef,
        )
    return None, _tr("No open area in the system configuration."), None, None


def _pilots_in_area(array_states, polygon, to_metric):
    """``(xy, names, inside)`` of the configured pilot BHEs in the optimizer frame."""
    pilots = [(row, ll) for row, ll in _table_rows_lonlat(array_states) if is_pilot_row(row)]
    if not pilots or to_metric is None:
        return None, [str(row[0]) for row, _ll in pilots], None
    xy = to_metric([ll for _row, ll in pilots])
    inside = np.array([polygon.covers(Point(float(x), float(y))) for x, y in xy], dtype=bool)
    return xy, [str(row[0]) for row, _ll in pilots], inside


def pilot_positions_for_area(array_states, polygon, to_metric):
    """``(positions, note)``: pilot BHEs in the optimizer frame, only those inside ``polygon``."""
    xy, names, inside = _pilots_in_area(array_states, polygon, to_metric)
    if not names:
        return None, ""
    # xy and inside are missing together: no metric frame, so no pilot array.
    if xy is None or inside is None:
        return None, _tr("Pilot boreholes are ignored: no open area in the system configuration.")
    note = _tr("{n} pilot borehole(s) with a fixed position.").format(n=int(inside.sum()))
    if not inside.all():
        # inside is a boolean array here. Pylint still treats it as missing.
        note += " " + _tr("{n} outside the optimization area are ignored.").format(
            n=int((~inside).sum())  # pylint: disable=invalid-unary-operand-type
        )
    return (xy[inside] if inside.any() else None), note


# ----------------------------------------------------------------------
# Soil sensors at the property boundary
# ----------------------------------------------------------------------
# The plant configuration keeps the sensor locations the user set or edited as
# ``config["sensors"]``: {"mode": "uniform" | "downstream" | "manual", "spacing" [m],
# "groundwater", "direction_deg", "spread_deg" [°], "area_key" (geo.area_key of the
# area they were placed for), "points": [[lat, lon], ...]}.  Without it a run places
# its sensors itself: every SENSOR_SPACING m on the exterior of the available area.
# "direction_deg" is in the internal (mathematical) convention, like the subsurface key
# ``adv_direction_deg``: 0° = east, counter-clockwise, where the water flows to; the windows
# show and take the azimuth (0° = north, clockwise; :mod:`gui.core.flow_direction`).
SENSOR_SPACING = 10.0
SENSOR_SPREAD = 15.0  # default half-angle of the downstream cone [°]


def _config_of(states_or_config) -> dict:
    """The plant configuration of ``array_states``, or ``states_or_config`` itself."""
    data = states_or_config or {}
    return (data.get("config") or {}) if "config" in data else data


def _latlon_points(lonlat) -> list:
    """``[[lat, lon], ...]`` (9 decimals, as the BHE table) of an (N, 2) lon/lat array."""
    return [
        [round(float(lat), 9), round(float(lon), 9)]
        for lon, lat in np.asarray(lonlat, dtype=float).reshape(-1, 2)
    ]


def _sensor_frame(config):
    """``(polygon, to_metric, georef)``: the available area in the optimization's frame
    (:func:`_area_metric`); ``ValueError`` without a geographic area."""
    polygon, _note, to_metric, georef = _area_metric({"config": config}, 0)
    if polygon is None or to_metric is None:
        raise ValueError(_tr("Draw or import the available area first."))
    return polygon, to_metric, georef


_STATUS_FRAMES: dict = {}   # geo.area_key -> (polygon, to_metric), see _status_frame


def _status_frame(config):
    """``(polygon, to_metric)`` of :func:`_sensor_frame`, kept for the last 8 areas
    (``geo.area_key``): :func:`start_layout_status` runs on every summary, card and page
    refresh, and the reprojection takes about 0.1 s."""
    key = geo.area_key(geo.area_parts(config))
    hit = _STATUS_FRAMES.get(key)
    if hit is None:
        polygon, to_metric, _georef = _sensor_frame(config)
        while len(_STATUS_FRAMES) >= 8:
            _STATUS_FRAMES.pop(next(iter(_STATUS_FRAMES)))
        hit = _STATUS_FRAMES[key] = (polygon, to_metric)
    return hit


def place_sensor_points(
    states_or_config,
    spacing=SENSOR_SPACING,
    groundwater=False,
    direction_deg=0.0,
    spread_deg=SENSOR_SPREAD,
):
    """``(points, mode)``: sensor locations on the border of the plant's available area.

    ``points`` is ``[[lat, lon], ...]``.  ``mode`` "uniform": every ``spacing`` m on
    the exterior of every part (with 10 m the sensors a run places itself);
    "downstream" (``groundwater``): only the border in the cone of ±``spread_deg``
    around the flow direction ``direction_deg`` [° from east, counter-clockwise, where
    the water flows to: the internal convention; the windows convert the azimuth they
    show with :mod:`gui.core.flow_direction`], see :mod:`backend.layout.sensors`.  A cone
    that meets no border gives the uniform points.  Computed in the optimization's frame, so the
    uniform points are the run's own.  ``ValueError`` without an area.
    """
    from backend.layout import sensors

    polygon, _to_metric, georef = _sensor_frame(_config_of(states_or_config))
    if groundwater:
        angle = math.radians(float(direction_deg))
        xy = sensors.downstream_sensors(
            polygon, float(spacing), (math.cos(angle), math.sin(angle)), float(spread_deg)
        )
        if len(xy):
            return _latlon_points(metric_to_lonlat(xy, georef)), "downstream"
    xy = sensors.uniform_sensors(polygon, float(spacing))
    return _latlon_points(metric_to_lonlat(xy, georef)), "uniform"


def snap_sensor_points(states_or_config, points) -> list:
    """``points`` (``[[lat, lon], ...]``) moved onto the nearest exterior of the available
    area, in the optimization's frame; ``ValueError`` without an area."""
    from backend.layout import sensors

    polygon, to_metric, georef = _sensor_frame(_config_of(states_or_config))
    xy = to_metric([[float(lon), float(lat)] for lat, lon in points])
    return _latlon_points(metric_to_lonlat(sensors.snap_to_border(xy, polygon), georef))


def sensor_lonlat(states_or_config) -> Optional[np.ndarray]:
    """The saved sensor locations as an (N, 2) ``[lon, lat]`` array; None when none are saved."""
    rows = []
    for point in (_config_of(states_or_config).get("sensors") or {}).get("points") or []:
        try:
            lat, lon = float(point[0]), float(point[1])
        except (ValueError, IndexError, TypeError):
            continue
        if math.isfinite(lat) and math.isfinite(lon):
            rows.append([lon, lat])
    return np.asarray(rows, dtype=float) if rows else None


def sensor_status(states_or_config) -> Optional[dict]:
    """The saved sensor locations in short, None when none are saved: ``{"mode", "count",
    "spacing", "groundwater", "direction_deg", "spread_deg", "stale"}``; ``stale``: placed
    for another available area than the current one."""
    config = _config_of(states_or_config)
    lonlat = sensor_lonlat(config)
    if lonlat is None:
        return None
    saved = config.get("sensors") or {}

    def number(key, default):
        value = _finite(saved.get(key))
        return default if value is None else value

    return {
        "mode": str(saved.get("mode") or "manual"),
        "count": int(len(lonlat)),
        "spacing": number("spacing", SENSOR_SPACING),
        "groundwater": bool(saved.get("groundwater")),
        "direction_deg": number("direction_deg", 0.0),
        "spread_deg": number("spread_deg", SENSOR_SPREAD),
        "stale": saved.get("area_key") != geo.area_key(geo.area_parts(config)),
    }


def sensor_flow_mismatch(status, subsurface) -> bool:
    """True when sensors placed downstream (``status``: :func:`sensor_status`) assume a
    groundwater flow the calculation does not have.

    The calculation's flow is that of ``subsurface`` (the plant's merged subsurface, as
    :func:`build_parameters` reads it): on only with "Groundwater" ticked and a flow
    velocity other than 0 (no subsurface: no flow); a negative velocity reverses the
    direction, as in the calculation (:func:`_flow_angle`).  A mismatch: no flow, or a
    flow in another direction than the sensors were placed for (angles compared modulo
    360°).
    """
    if not status or status.get("mode") != "downstream":
        return False
    sub = subsurface or {}
    velocity = _safe_float(sub.get("adv_velocity"))
    if not sub.get("gw_enabled") or velocity is None or velocity == 0.0:
        return True
    angle = _flow_angle(True, velocity, sub.get("adv_direction_deg"))
    return abs((angle - float(status["direction_deg"]) + 180.0) % 360.0 - 180.0) > 1e-6


def _saved_sensors(array_states, to_metric):
    """``(xy, notes)``: the plant's saved sensor locations in a run's frame (``to_metric``)
    and the set-up notes on them; ``(None, [])`` when none are saved (the run places them
    every 10 m on the area boundary).  For a run that checks the soil limit."""
    status = sensor_status(array_states)
    if status is None or to_metric is None:
        return None, []
    notes = [
        _tr("Soil limit checked at {n} saved sensor locations.").format(n=status["count"])
    ]
    if status["stale"]:
        notes.append(
            _tr(
                "The saved sensor locations were placed for an earlier available area: "
                "check them in the system configuration."
            )
        )
    if sensor_flow_mismatch(status, array_states.get("subsurface")):
        notes.append(
            _tr(
                "The saved sensor locations were placed downstream of a groundwater flow "
                "this calculation does not have (switched off or another direction): only "
                "part of the boundary is checked; set them again in the system configuration."
            )
        )
    return np.asarray(to_metric(sensor_lonlat(array_states)), dtype=float), notes


# ----------------------------------------------------------------------
# Start layout of a system design (plant configuration, Borehole field)
# ----------------------------------------------------------------------
# A system design starts from a layout made beforehand in the plant configuration
# (:func:`compute_start_layout_for_config`, see :mod:`backend.layout.start_layout`): its
# positions go into the BHE table, and the plant keeps ``config["start_layout"]``:
# {"version": 1, "mode": "random" | "table" | "cells", "n", "n_pilots", "d_min" [m],
#  "seed" (mode "random", else None), "groundwater" (a groundwater flow in the
#  calculation), "velocity" [m/s], "direction_deg" [° from east, counter-clockwise, where
#  the water flows to: the internal convention, not the azimuth the windows show
#  (gui.core.flow_direction)], "beta" [1/m] (None: no CVT), "area_key" (geo.area_key of the area),
#  "positions_key" (the BHE table rows it wrote, :func:`_positions_key`), "neighbours_key"
#  (the neighbouring plants' boreholes that cut the area, mode "random"; None: not used),
#  "points": [[lat, lon], ...] (full precision, the pilots first), "names": [...],
#  "cells": [[[lat, lon], ...], ...] (one ring per point, full precision), "notes": [...],
#  "computed": ISO time}.  The layout is computed in the optimization's frame
# (:func:`_sensor_frame`), so mode "random" gives the start layout the optimizer made
# itself until batch 6.  A run uses it while it is fresh (:func:`start_layout_status`);
# an outdated one: the table positions with new cells, with a note; none: a system
# design is blocked (unless every BHE is a pilot).
START_SEED = 42
START_LAYOUT_VERSION = 1
START_MODES = ("random", "table", "cells")


def _start_rows(config, rows=None) -> list:
    """``[{name, lat, lon, pilot}]``: ``rows`` (dicts with name/lat/lon/pilot, or saved
    table rows ``[name, lat, lon, ("pilot")]``), else the configuration's BHE table; rows
    without numeric coordinates are skipped."""
    out = []
    if rows is None:
        for row, (lon, lat) in _table_rows_lonlat({"config": config}):
            name = str(row[0]) if len(row) else ""
            pilot = is_pilot_row(row)
            out.append({"name": name, "lat": float(lat), "lon": float(lon), "pilot": pilot})
        return out
    for r in rows:
        try:
            if isinstance(r, dict):
                lat = float(str(r["lat"]).replace(",", "."))
                lon = float(str(r["lon"]).replace(",", "."))
                name, pilot = str(r.get("name") or ""), bool(r.get("pilot"))
            else:
                lat = float(str(r[1]).replace(",", "."))
                lon = float(str(r[2]).replace(",", "."))
                name, pilot = str(r[0]), is_pilot_row(r)
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        out.append({"name": name, "lat": lat, "lon": lon, "pilot": pilot})
    return out


def _positions_key(rows) -> str:
    """Fingerprint of BHE rows ``[{name, lat, lon, pilot}]`` as the plant configuration
    saves them (lat/lon with 9 decimals); the order of the rows does not matter."""
    import hashlib
    import json

    items = sorted(
        [str(r["name"]), f"{float(r['lat']):.9f}", f"{float(r['lon']):.9f}", bool(r["pilot"])]
        for r in rows
    )
    return hashlib.sha1(json.dumps(items, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def _start_flow(groundwater, velocity, direction_deg):
    """``(on, vector)``: the groundwater flow vector [m/s] a calculation with these inputs
    uses, built as :func:`parameters_from_state` and ``optigeos_v2.src.helpers`` build it
    (the direction rounded to 6 decimals, then normalised), so the start layout's CVT
    gets the run's numbers.  ``on``: a flow at all (ticked and a velocity other than 0)."""
    v = _finite(velocity) if groundwater else None
    if v is None or v == 0.0:
        return False, np.zeros(2)
    ang = _safe_float(direction_deg) or 0.0
    direction = np.array(
        [round(math.cos(math.radians(ang)), 6), round(math.sin(math.radians(ang)), 6)],
        dtype=np.float64,
    )
    norm = np.linalg.norm(direction)
    unit = np.divide(direction, norm, out=np.zeros_like(direction), where=norm > 1e-12)
    vector = v * unit
    return bool(np.linalg.norm(vector) > 1e-12), vector


def _flow_angle(on, velocity, direction_deg):
    """The direction [°, 0..360) the water flows to, None without a flow (a negative
    velocity reverses it)."""
    if not on:
        return None
    ang = _safe_float(direction_deg) or 0.0
    v = _safe_float(velocity)
    # Legacy safety (batch P1, PE-10): a negative velocity can no longer be typed (the input
    # rules refuse it and the Subsurface form converts a stored one to |v| and the direction
    # + 180°, unit U15), but a project that was not converted keeps it; the core reverses
    # the flow for it, so the direction shown here is reversed too.
    if v is not None and v < 0:
        ang += 180.0
    return ang % 360.0


def _groundwater_inputs(groundwater):
    """``(on, velocity, direction_deg)`` of a groundwater description: the subsurface's keys
    (``gw_enabled``, ``adv_velocity``, ``adv_direction_deg``), the start layout's
    (``groundwater``, ``velocity``, ``direction_deg``) or a tuple of the three; the flow
    as the calculation has it (:func:`_start_flow`)."""
    if isinstance(groundwater, dict):
        if "gw_enabled" in groundwater or "adv_velocity" in groundwater:
            enabled = groundwater.get("gw_enabled")
            velocity = groundwater.get("adv_velocity")
            deg = groundwater.get("adv_direction_deg")
        else:
            enabled = groundwater.get("groundwater")
            velocity = groundwater.get("velocity")
            deg = groundwater.get("direction_deg")
    else:
        enabled, velocity, deg = (list(groundwater or ()) + [None, None, None])[:3]
    on, _vector = _start_flow(bool(enabled), velocity, deg)
    return on, velocity, deg


def _near_neighbours(polygon, to_metric, neighbours, d_min) -> list:
    """``[(lat, lon, d, xy)]``: the neighbouring plants' boreholes (``[{"lat", "lon",
    "d_min"}]``) closer to the area than d, the larger of ``d_min`` and theirs."""
    rows = []
    for nb in neighbours or []:
        try:
            lat, lon = float(nb["lat"]), float(nb["lon"])
            d = max(float(d_min or 0.0), float(nb.get("d_min") or 0.0))
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(lat) and math.isfinite(lon) and d > 0:
            rows.append((lat, lon, d))
    if not rows or polygon is None or to_metric is None:
        return []
    xy = np.asarray(to_metric([[lon, lat] for lat, lon, _d in rows]), dtype=float).reshape(-1, 2)
    return [
        (lat, lon, d, p)
        for (lat, lon, d), p in zip(rows, xy)
        if polygon.distance(Point(float(p[0]), float(p[1]))) < d
    ]


def _neighbours_key(near) -> str:
    """Fingerprint of the neighbouring boreholes that cut the area ("" for none)."""
    import hashlib
    import json

    if not near:
        return ""
    items = sorted([f"{lat:.9f}", f"{lon:.9f}", f"{d:g}"] for lat, lon, d, _xy in near)
    return hashlib.sha1(json.dumps(items, separators=(",", ":")).encode("utf-8")).hexdigest()[:16]


def start_layout_neighbours(plants, index) -> list:
    """``[{"lat", "lon", "d_min"}]``: the fixed boreholes a start layout of plant ``index``
    keeps off in a joint run of ``plants`` (as :func:`build_multi_system_config` takes
    them): every BHE table row of the other plants that are simulated or optimize their
    length only, with that plant's d_min (Optimization parameters, else the template)."""
    out = []
    for p in plants or []:
        if int(p.get("index", 0)) == int(index):
            continue
        states = p.get("states") or {}
        role = p.get("role")
        if role == "sim" or (role == "opt" and is_length_goal(states.get("optimization"))):
            d = plant_limits(states, "opt")["d_min"]
            for _row, (lon, lat) in _table_rows_lonlat(states):
                out.append({"lat": float(lat), "lon": float(lon), "d_min": d})
    return out


def _lonlat_rings(rings_xy, georef) -> list:
    """``[[[lat, lon], ...], ...]`` (full precision) of metric rings, one transform for all."""
    rings = [np.asarray(r, dtype=float).reshape(-1, 2) for r in rings_xy]
    if not rings:
        return []
    lonlat = metric_to_lonlat(np.vstack(rings), georef)
    out, i = [], 0
    for r in rings:
        out.append([[float(lat), float(lon)] for lon, lat in lonlat[i : i + len(r)]])
        i += len(r)
    return out


def compute_start_layout_for_config(
    config,
    n,
    d_min,
    *,
    groundwater,
    velocity,
    direction_deg,
    mode,
    rows=None,
    neighbours=None,
    seed=START_SEED,
    d_neigh=None,
) -> dict:
    """The start layout of the plant's system design (call it in a worker thread: the CVT
    takes seconds).

    ``config``: the plant configuration (or ``array_states``) with its available area.
    ``n``: the number of BHEs, pilots included (mode "random"; the other modes take the
    table's).  ``d_min`` [m]; ``d_neigh``: the min. distance to the property boundary [m]
    (None: blank, d_min/2; the CVT keeps ``start_clearance`` to the cell edges, stored as
    ``"d_neigh"`` only when given); ``groundwater`` (ticked), ``velocity`` [m/s] and
    ``direction_deg`` [° from east, counter-clockwise, where the water flows to: the
    internal convention of the subsurface key ``adv_direction_deg``, not the azimuth the
    windows show] as the subsurface has them (only a flow at all and its direction
    matter).  ``mode``:
    "random" (random start + flow-biased CVT, seed ``seed``), "table" (the CVT started
    from the table positions) or "cells" (the table positions kept, only their cells).
    ``rows``: the BHE table (``[{name, lat, lon, pilot}]`` or saved rows; None: the
    configuration's); its pilot rows are kept (mode "random": those inside the area).
    ``neighbours``: the fixed BHEs of the other plants of a joint run
    (:func:`start_layout_neighbours`); in mode "random" the surroundings of those closer
    to the area than the larger d_min are cut out of it.

    Computed in the optimization's frame (:func:`_sensor_frame`); no global random state
    is used.  Returns ``{"bhes": [{name, lat, lon, pilot}]`` (the table rows to write,
    pilots first; mode "random": the pilots keep their names, the others are BHE-n;
    else the table names), ``"start_layout"`` (the dict to store as
    ``config["start_layout"]``), ``"notes"``, ``"warning"`` (str or None: the layout does
    not keep d_min), ``"seconds"``}.  ``ValueError`` (in the app language) without an
    area, for an invalid d_min or count, or positions outside the area / at one place.
    """
    import datetime
    import time

    from backend.layout.start_layout import compute_start_layout, geometry_from_layout
    from backend.services.optimization_service import cells_message

    t0 = time.perf_counter()
    config = _config_of(config)
    if mode not in START_MODES:
        raise ValueError(f"mode must be one of {START_MODES}, got {mode!r}")
    d = _finite(d_min)
    if d is None or not d > 0.0:
        raise ValueError(_tr("The BHE distance must be greater than 0."))
    edge = None if d_neigh is None else _finite(d_neigh)
    if d_neigh is not None and (edge is None or edge < 0.0):
        raise ValueError(_tr("The property distance must be a number of 0 or more."))
    polygon, to_metric, georef = _sensor_frame(config)
    table = _start_rows(config, rows)
    pilots = [r for r in table if r["pilot"]]
    free = [r for r in table if not r["pilot"]]
    notes = []

    def xy_of(rs):
        if not rs:
            return np.zeros((0, 2))
        return np.asarray(to_metric([[r["lon"], r["lat"]] for r in rs]), dtype=float).reshape(-1, 2)

    p_xy = xy_of(pilots)
    if mode == "random":
        inside = np.array([polygon.covers(Point(float(x), float(y))) for x, y in p_xy], dtype=bool)
        if len(inside) and not inside.all():
            notes.append(
                _tr("Pilot boreholes outside the available area are not kept: {names}.").format(
                    names=", ".join(r["name"] for r, ok in zip(pilots, inside) if not ok)
                )
            )
            pilots = [r for r, ok in zip(pilots, inside) if ok]
            p_xy = p_xy[inside]
        free = []
        count = _finite(n)
        if count is None or count < 1:
            raise ValueError(_tr("The number of boreholes must be at least 1."))
        n_req = max(int(count), len(pilots))
    else:
        if not pilots and not free:
            raise ValueError(_tr("The BHE table is empty: place the boreholes first."))
        n_req = len(pilots) + len(free)
    k = len(pilots)
    on, vector = _start_flow(groundwater, velocity, direction_deg)
    near = _near_neighbours(polygon, to_metric, neighbours, d) if mode == "random" else []
    names_in = [r["name"] for r in pilots] + [r["name"] for r in free]
    layout = compute_start_layout(
        polygon,
        n_req,
        pilots=p_xy if k else None,
        advection=vector,
        d_min=d,
        mode=mode,
        table_points=xy_of(free) if mode != "random" else None,
        exclude=np.array([p for _la, _lo, _d, p in near]) if near else None,
        d_exclude=np.array([dd for _la, _lo, dd, _p in near]) if near else 0.0,
        seed=int(seed),
        names=names_in,
        d_neigh=edge,
    )
    notes += [note for note in layout.notes if note not in notes]
    if mode == "random":
        names, used, j = list(names_in), set(names_in), 0
        while len(names) < len(layout.positions):
            j += 1
            if f"BHE-{j}" not in used:
                names.append(f"BHE-{j}")
    else:
        names = names_in
    lonlat = metric_to_lonlat(layout.positions, georef)
    bhes = [
        {"name": str(name), "lat": float(lat), "lon": float(lon), "pilot": i < k}
        for i, (name, (lon, lat)) in enumerate(zip(names, lonlat))
    ]
    cells = _lonlat_rings([np.asarray(c.exterior.coords) for c in layout.regions], georef)
    # d_min: every cell keeps a place after the buffer, and the free BHEs are far enough apart
    warning = None
    if len(layout.positions) > k:
        try:
            geo_check = geometry_from_layout(polygon, layout.positions, layout.regions, n_fixed=k)
            geo_check.get_spatial_constraints(d, edge, has_length_var=False)
        except ValueError as exc:
            warning = cells_message(exc, d, given=mode != "random")
    pos = layout.positions
    if warning is None and len(pos) > 1:
        dist = np.linalg.norm(pos[:, None, :] - pos[None, :, :], axis=2)
        dist[:k, :k] = np.inf  # two pilots: placed by the user
        np.fill_diagonal(dist, np.inf)
        if float(dist.min()) < d - 1e-6:
            warning = _tr(
                "Two BHEs of the initial layout are {dist:.2f} m apart, "
                "less than the BHE distance {d:g} m."
            ).format(dist=float(dist.min()), d=d)
    stored = {
        "version": START_LAYOUT_VERSION,
        "mode": mode,
        "n": int(len(pos)),
        "n_pilots": int(k),
        "d_min": float(d),
        "seed": layout.seed,
        "groundwater": bool(on),
        "velocity": float(_finite(velocity) or 0.0),
        "direction_deg": float(_safe_float(direction_deg) or 0.0),
        "beta": layout.beta,
        "area_key": geo.area_key(geo.area_parts(config)),
        "positions_key": _positions_key(bhes),
        "neighbours_key": _neighbours_key(near) if mode == "random" else None,
        "points": [[b["lat"], b["lon"]] for b in bhes],
        "names": [b["name"] for b in bhes],
        "cells": cells,
        "notes": list(notes),
        "computed": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    if edge is not None:  # blank: no key, as the layouts stored before batch 9
        stored["d_neigh"] = float(edge)
    if any(isinstance(encode_note(n), dict) for n in notes):
        # the notes' messages (batch T3): a run shows them in its own language
        stored["notes_msg"] = [encode_note(n) for n in notes]
    return {
        "bhes": bhes,
        "start_layout": stored,
        "notes": list(notes),
        "warning": warning,
        "seconds": round(time.perf_counter() - t0, 2),
    }


def _saved_start_layout(config):
    """The stored start layout when it is usable (points, one cell each), else None."""
    saved = config.get("start_layout")
    if not isinstance(saved, dict):
        return None
    points, cells = saved.get("points"), saved.get("cells")
    if not isinstance(points, list) or not points or not isinstance(cells, list):
        return None
    if len(cells) != len(points):
        return None
    try:
        for p in points:
            if len(p) != 2 or not all(math.isfinite(float(v)) for v in p):
                return None
        for ring in cells:
            if len(ring) < 4:
                return None
        k = int(saved.get("n_pilots") or 0)
    except (TypeError, ValueError):
        return None
    if not 0 <= k <= len(points):
        return None
    return saved


_NOT_GIVEN = object()


def _edge_text(edge) -> str:
    """A min. distance to the property boundary for a message: "4 m", or blank (d_min/2)."""
    return _tr("blank (half the BHE distance)") if edge is None else f"{float(edge):g} m"


def start_layout_status(
    states_or_config, *, d_min=None, groundwater=None, neighbours=None, d_neigh=_NOT_GIVEN
) -> dict:
    """Is the plant's stored start layout usable?  ``{"state": "missing" | "fresh" |
    "outdated", "reasons": [str], "count", "mode", "beta", "n_pilots", "d_min",
    "groundwater", "direction_deg", "computed"}``.

    Outdated (the reasons in the app language) when, since it was computed: the available
    area changed, the BHE table changed (positions, names, pilots, count: 9 decimals, as
    saved), d_min changed (``d_min``; with ``array_states``: the Optimization parameters',
    else the template's), the margin the CVT kept to the property boundary changed
    (``d_neigh`` [m] or None for blank; not given: the plant configuration's, see
    :func:`boundary_distance_entered`; not for mode "cells"), the groundwater flow was
    switched on or off or its direction
    changed (``groundwater``: a dict with the subsurface's or the start layout's keys, or
    ``(on, velocity, direction_deg)``; with ``array_states``: its subsurface; the speed
    does not matter; not for mode "cells", which does not use the flow), or -- for a
    layout of mode "random" -- the neighbouring boreholes
    that cut the area changed (``neighbours``: :func:`start_layout_neighbours`).  A value
    not given (a configuration without the plant's other states) is not compared.
    """
    data = states_or_config or {}
    states = data if "config" in data else None
    config = _config_of(data)
    out = {
        "state": "missing",
        "reasons": [],
        "count": 0,
        "mode": None,
        "beta": None,
        "n_pilots": 0,
        "d_min": None,
        "groundwater": None,
        "direction_deg": None,
        "computed": None,
    }
    saved = _saved_start_layout(config)
    if saved is None:
        return out
    out.update(
        count=len(saved["points"]),
        mode=saved.get("mode"),
        beta=saved.get("beta"),
        n_pilots=int(saved.get("n_pilots") or 0),
        d_min=_finite(saved.get("d_min")),
        groundwater=bool(saved.get("groundwater")),
        direction_deg=_finite(saved.get("direction_deg")),
        computed=saved.get("computed"),
    )
    reasons = []
    if saved.get("version") != START_LAYOUT_VERSION:
        reasons.append(_tr("saved by another version of the program"))
    if saved.get("area_key") != geo.area_key(geo.area_parts(config)):
        reasons.append(_tr("the available area changed"))
    if saved.get("positions_key") != _positions_key(_start_rows(config)):
        reasons.append(_tr("the BHE table changed"))
    if d_min is None and states is not None:
        d_min = plant_limits(states, "opt")["d_min"]
    d_now, d_old = _finite(d_min), out["d_min"]
    if d_now is not None and (d_old is None or abs(d_now - d_old) > 1e-9):
        reasons.append(
            _tr("the BHE distance changed from {old} m to {new:g} m").format(
                old="—" if d_old is None else f"{d_old:g}", new=d_now
            )
        )
    elif d_now is not None and saved.get("mode") != "cells":
        # the distance to the property boundary: the margin the CVT kept (mode "cells" makes
        # no CVT); a layout stored before batch 9 has none (blank, d_min/2)
        from backend.layout.start_layout import start_clearance

        edge_now = boundary_distance_entered(config) if d_neigh is _NOT_GIVEN else d_neigh
        edge_old = _finite(saved.get("d_neigh"))
        if abs(start_clearance(d_now, edge_now) - start_clearance(d_now, edge_old)) > 1e-9:
            reasons.append(
                _tr("the property distance changed from {old} to {new}").format(
                    old=_edge_text(edge_old), new=_edge_text(edge_now)
                )
            )
    if groundwater is None and states is not None:
        groundwater = states.get("subsurface") or {}
    # mode "cells" keeps the table positions and makes their plain Voronoi cells: the flow
    # does not enter it, so a change of the groundwater leaves it fresh
    if groundwater is not None and saved.get("mode") != "cells":
        on_now, v_now, deg_now = _groundwater_inputs(groundwater)
        on_old = bool(saved.get("groundwater"))
        if on_now != on_old:
            reasons.append(
                _tr("the groundwater flow was switched on")
                if on_now
                else _tr("the groundwater flow was switched off")
            )
        elif on_now:
            a_now = _flow_angle(True, v_now, deg_now)
            a_old = _flow_angle(True, saved.get("velocity"), saved.get("direction_deg"))
            if abs((a_now - a_old + 180.0) % 360.0 - 180.0) > 1e-6:
                # batch P1 (PE-08): shown as azimuths (0° = north, clockwise), as the windows
                # show the direction; the angles here are in the internal convention
                reasons.append(
                    _tr("the groundwater direction changed from {old:g}° to {new:g}°").format(
                        old=flow_direction.azimuth_of_math(a_old),
                        new=flow_direction.azimuth_of_math(a_now),
                    )
                )
    if neighbours is not None and saved.get("neighbours_key") is not None:
        polygon = to_metric = None
        if neighbours:  # none: the key is "" and needs no frame
            try:
                polygon, to_metric = _status_frame(config)
            except ValueError:
                pass
        d_cut = d_now if d_now is not None else (d_old or 0.0)
        if _neighbours_key(_near_neighbours(polygon, to_metric, neighbours, d_cut)) != str(
            saved.get("neighbours_key") or ""
        ):
            reasons.append(_tr("the boreholes of the neighbouring BHE systems changed"))
    out["reasons"] = reasons
    out["state"] = "outdated" if reasons else "fresh"
    return out


def _start_layout_for_run(states, polygon, to_metric, *, plant, neighbours=None):
    """The start layout a system design of the plant starts from, in a run's frame.

    ``to_metric``: lon/lat -> the run's frame (``polygon`` is the area in it).  Fresh
    (:func:`start_layout_status`): the stored points (full precision) and cells.
    Outdated: the table positions (the pilots first) and no cells (the run makes
    their Voronoi cells), with a note.  Missing: ``ValueError``.  Every BHE of the table
    a pilot inside the area: None whatever is stored (the length is optimized for them).
    Returns ``{"positions" (N, 2), "regions" (N Polygons or None), "names", "n_pilots",
    "info" (OptimizationConfig.start_info), "notes" (set-up notes), "cells" (rings
    [[x, y], ...] of the cells in the run's frame for the live page, None when they
    cannot be made), "status"}``.
    """
    from shapely.geometry import Polygon

    from backend.layout.start_layout import cells_for_positions

    config = _config_of(states)
    status = start_layout_status(states, neighbours=neighbours)
    rows = _start_rows(config)
    xy_rows = (
        np.asarray(to_metric([[r["lon"], r["lat"]] for r in rows]), dtype=float).reshape(-1, 2)
        if rows
        else np.zeros((0, 2))
    )
    inside = [polygon.covers(Point(float(x), float(y))) for x, y in xy_rows]
    if rows and all(r["pilot"] for r in rows) and all(inside):
        # every BHE a pilot inside the area: only the length is optimized, so a stored
        # layout (fresh or outdated) is not used either
        return None
    if status["state"] == "missing":
        raise ValueError(
            f"{plant}: "
            + _tr(
                "the system design has no initial layout yet: compute the initial layout in "
                "the system configuration (Borehole field) first."
            )
        )
    if status["state"] == "fresh":
        saved = config["start_layout"]
        pts_ll = np.array([[float(lon), float(lat)] for lat, lon in saved["points"]], dtype=float)
        rings_ll = [
            np.array([[float(lon), float(lat)] for lat, lon in ring], dtype=float)
            for ring in saved["cells"]
        ]
        allxy = np.asarray(to_metric(np.vstack([pts_ll] + rings_ll)), dtype=float).reshape(-1, 2)
        xy = allxy[: len(pts_ll)]
        regions, i = [], len(pts_ll)
        for ring in rings_ll:
            regions.append(Polygon(allxy[i : i + len(ring)]))
            i += len(ring)
        k = int(saved.get("n_pilots") or 0)
        names = [str(n) for n in (saved.get("names") or [])][: len(xy)]
        info = {
            "source": "stored",
            "mode": saved.get("mode"),
            "beta": saved.get("beta"),
            "seed": saved.get("seed"),
            "computed": saved.get("computed"),
            "notes": _stored_layout_notes(saved),
        }
        notes = [
            _tr("Initial layout from the system configuration: {n} boreholes ({mode}).").format(
                n=len(xy), mode=_start_mode_text(saved.get("mode"))
            )
        ]
    else:
        if not rows:
            raise ValueError(
                f"{plant}: "
                + _tr(
                    "the initial layout is outdated and the BHE table is empty: compute the "
                    "initial layout again in the system configuration (Borehole field)."
                )
            )
        outside = [r["name"] for r, ok in zip(rows, inside) if not ok]
        if outside:
            raise ValueError(
                f"{plant}: "
                + _tr(
                    "the initial layout is outdated and BHE(s) lie outside the available area "
                    "({names}): move them into the area or compute the initial layout again in "
                    "the system configuration (Borehole field)."
                ).format(names=", ".join(outside))
            )
        order = [i for i, r in enumerate(rows) if r["pilot"]]
        k = len(order)
        order += [i for i, r in enumerate(rows) if not r["pilot"]]
        xy = xy_rows[order]
        names = [rows[i]["name"] for i in order]
        regions = None
        note = _tr(
            "The initial layout is outdated ({reasons}): the optimization starts from the "
            "table positions with new cells."
        ).format(reasons=ui_join("; ", [str(r) for r in status["reasons"]]))
        info = {
            "source": "table, outdated",
            "mode": status["mode"],
            "beta": None,
            "seed": None,
            "computed": status["computed"],
            "notes": [],
            "note": note,
            "reasons": list(status["reasons"]),
        }
        notes = [note]
    cells = regions
    if cells is None:
        try:
            cells = cells_for_positions(polygon, xy, k, names)
        except ValueError:
            cells = None  # the run says why
    rings = (
        None
        if cells is None
        else [np.asarray(c.exterior.coords, dtype=float).tolist() for c in cells]
    )
    return {
        "positions": xy,
        "regions": regions,
        "names": names,
        "n_pilots": k,
        "info": info,
        "notes": notes,
        "cells": rings,
        "status": status,
    }


def _stored_layout_notes(saved) -> list:
    """The notes of a stored start layout (``saved["notes"]``, the texts) in the app
    language: with ``saved["notes_msg"]`` (one message per note, batch T3) each one is made
    again from its message, else (a layout stored before T3) the texts as stored."""
    texts = list(saved.get("notes") or [])
    msgs = saved.get("notes_msg")
    if isinstance(msgs, list) and len(msgs) == len(texts):
        texts = [decode_note(m, t) for m, t in zip(msgs, texts)]
    return [str(n) for n in texts if n]


def _start_mode_text(mode) -> str:
    """The caption of a start layout mode (run notes)."""
    if mode == "table":
        return _tr("CVT from the table positions")
    if mode == "cells":
        return _tr("table positions, cells only")
    return _tr("random start and CVT")


def _rerun_start(start, rerun, polygon, to_metric, *, plant) -> dict:
    """``start`` (:func:`_start_layout_for_run`, changed in place and returned) for
    "Re-optimize fully" (:func:`rerun_spec`): the positions of the previous result
    (``rerun["positions_lonlat"]``, in the run's frame by ``to_metric``) in the cells of
    the start layout the first run used (its stored cells, else the Voronoi cells of its
    start positions, as the run makes them).  The count must be that of the start layout
    and the pilots (the first ``n_pilots``) must lie within ``FIXED_TOL`` of theirs (they
    are then set exactly), else ``ValueError`` naming the plant."""
    from backend.layout.start_layout import FIXED_TOL, cells_for_positions

    old = np.asarray(start["positions"], dtype=float).reshape(-1, 2)
    k = int(start["n_pilots"])
    given = (rerun or {}).get("positions_lonlat")
    lonlat = np.asarray([] if given is None else given, dtype=float).reshape(-1, 2)
    new = (
        np.asarray(to_metric(lonlat), dtype=float).reshape(-1, 2) if len(lonlat) else np.zeros((0, 2))
    )
    moved = k and not bool(np.all(np.linalg.norm(new[:k] - old[:k], axis=1) <= FIXED_TOL))
    if len(new) != len(old) or moved:
        raise ValueError(
            f"{plant}: " + _tr("the layout of the result no longer matches the initial layout")
        )
    if k:
        new[:k] = old[:k]  # the pilots exactly where they are
    names = start.get("names")
    cells = start["regions"]
    if cells is None:  # the cells the first run made of its start positions
        try:
            cells = cells_for_positions(polygon, old, k, names)
        except ValueError:
            cells = None  # the run makes the cells of the new positions (and says why)
    shown = cells
    if shown is None:
        try:
            shown = cells_for_positions(polygon, new, k, names)
        except ValueError:
            shown = None
    note = _tr(
        "Initial layout: the {n} positions of the previous result, in the cells of the "
        "initial layout of the system configuration."
    ).format(n=len(new))
    info = {key: value for key, value in (start.get("info") or {}).items() if key != "reasons"}
    info.update(source="previous result", note=note)
    start.update(
        positions=new,
        regions=None if cells is None else list(cells),
        info=info,
        notes=[note],
        cells=(
            None
            if shown is None
            else [np.asarray(c.exterior.coords, dtype=float).tolist() for c in shown]
        ),
    )
    return start


# ----------------------------------------------------------------------
# Config builders used by the GUI
# ----------------------------------------------------------------------
# Limits of a plant.  The optimization keeps its constraints (Optimization
# settings: array_states["boundary"], else the template); the simulation
# checks its own optional limits (array_states["simparams"]), a blank field using
# the optimization's value.  (result key, state key, template constraint key)
_LIMIT_KEYS = (
    ("t_min", "T_min", "T_min"),
    ("t_max", "T_max", "T_max"),
    ("dt_max", "dt_max", "Delta_T_max_border"),
    ("d_min", "d_min", "d_min"),
)


def _finite(value) -> Optional[float]:
    """A number from GUI text; None when blank, not a number, or not finite
    (:func:`gui.core.numbers.parse_number`)."""
    return parse_number(value)[0]


# ----------------------------------------------------------------------
# Where the fluid limits apply (batch P1: OW-01, V-03)
# ----------------------------------------------------------------------
#: the key of a plant's state that both limit forms (Simulation parameters and Optimization
#: parameters) edit: ``{"reference": "outlet" | "inlet" | "mean"}``.  Written sparsely: only
#: when the reference is not the BHE outlet, or when the plant was loaded with the key;
#: absent = the BHE outlet (as before batch P1).  The base-load keys "t_min_base" /
#: "t_max_base" of batch P1 projects are ignored (batch P3: the base-load limits were removed).
FLUID_LIMITS_KEY = "fluid_limits"
#: where the fluid limits T_min / T_max apply (``backend.models.config.FLUID_REFERENCES``):
#: the BHE outlet (heat pump inlet; the default), the BHE inlet (heat pump outlet) or the mean
#: fluid temperature
FLUID_REFERENCES = ("outlet", "inlet", "mean")
DEFAULT_FLUID_REFERENCE = "outlet"
#: the cooling types whose free-cooling temperature the runs check (V-23)
FREE_COOLING_CHECK_MODES = ("passive", "mixed")


def fluid_limits_entry(array_states) -> dict:
    """The plant's fluid-limit entry (:data:`FLUID_LIMITS_KEY`), normalised:
    ``{"reference"}``; a missing or unknown reference is the BHE outlet (other keys are
    ignored).  ``array_states`` is not changed."""
    raw = (array_states or {}).get(FLUID_LIMITS_KEY)
    raw = raw if isinstance(raw, dict) else {}
    ref = raw.get("reference")
    return {"reference": ref if ref in FLUID_REFERENCES else DEFAULT_FLUID_REFERENCE}


def fluid_limits_default(entry) -> bool:
    """``entry`` (a stored or normalised fluid-limit entry, or None) means the behaviour of
    before batch P1: the limits at the BHE outlet."""
    norm = fluid_limits_entry({FLUID_LIMITS_KEY: entry})
    return norm["reference"] == DEFAULT_FLUID_REFERENCE


def fluid_reference_note(reference) -> str:
    """The set-up note of an optimization (or of an optimized system of a joint run) whose
    fluid limits do not apply at the BHE outlet; "" for the outlet (the notes of before)."""
    if reference == "inlet":
        return _tr("Fluid limits T_min / T_max apply to the BHE inlet (heat pump outlet).")
    if reference == "mean":
        return _tr("Fluid limits T_min / T_max apply to the mean fluid temperature.")
    return ""


def plant_limits(array_states, role: str = "sim") -> dict:
    """The limits a run of the plant uses: ``{"t_min", "t_max" [°C], "dt_max" [K],
    "d_min" [m], "d_neigh", "boundary_distance" [m], "soil", "source", "reference"}``.

    ``role`` "opt": the optimization constraints, else the template; ``soil``: the
    optimization's soil limit switch (``optimization["soil_limit"]``, on unless
    False).  ``role`` "sim": a value entered in the simulation parameters, else as
    for "opt" (``d_min`` is not a simulation limit); ``soil``: the boundary check of
    the simulation parameters is ticked (``simparams["soil_limit"]``; since batch 9 it
    does not need the ground temperature map; projects saved before keep their
    behaviour, see gui.core.project).  ``source[key]`` is "simulation", "boundary" or
    "default".  ``soil`` says nothing about the area (see
    :func:`simulation_limit_context`).

    ``d_neigh``: the min. distance to the property boundary entered in the plant
    configuration (None: blank); ``boundary_distance``: the one in use, ``d_neigh`` or
    else ``d_min / 2`` (``source["d_neigh"]`` "config" or "half_d_min").

    Batch P1 (both roles, the plant's one entry :data:`FLUID_LIMITS_KEY`): ``reference``
    where T_min / T_max apply ("outlet", "inlet" or "mean"; absent: "outlet").

    Batch P2 (decision 17a extended): a T_min / T_max of source "default" is blank in every
    form; the run set-up refuses it (``gui.core.input_rules.limit_findings``, as it refuses
    a T_min / T_max that is not a number), so only displays and hints read the template
    value here.
    """
    states = array_states or {}
    sp = states.get("simparams") or {}
    boundary = states.get("boundary") or {}
    template = default_parameters().get("constraints") or {}
    out: dict = {"source": {}}
    for key, state_key, con_key in _LIMIT_KEYS:
        value = _finite(sp.get(state_key)) if role == "sim" and key != "d_min" else None
        source = "simulation"
        if value is None:
            value, source = _finite(boundary.get(state_key)), "boundary"
        if value is None:
            try:  # template strings like "0 degC", "5 K"
                value = float(str(template.get(con_key)).split()[0])
            except (ValueError, IndexError):
                value = None
            source = "default"
        out[key] = value
        out["source"][key] = source
    edge = boundary_distance_entered(states.get("config") or {})
    out["d_neigh"] = edge
    if edge is not None:
        out["boundary_distance"], out["source"]["d_neigh"] = edge, "config"
    else:
        half = None if out["d_min"] is None else out["d_min"] / 2.0
        out["boundary_distance"], out["source"]["d_neigh"] = half, "half_d_min"
    if role == "opt":
        out["soil"] = (states.get("optimization") or {}).get("soil_limit", True) is not False
    else:
        out["soil"] = bool(sp.get("soil_limit", False))
    out["reference"] = fluid_limits_entry(states)["reference"]
    return out


def simulation_limit_context(array_states) -> dict:
    """What the simulation parameters show about the limits: ``{"fallback", "area"}``.

    ``fallback`` is :func:`plant_limits` for "opt" (the value of a blank field and
    its source); ``area`` is "ok", "no_area" (no open area in the plant
    configuration) or "outside" (a borehole lies outside it): the soil limit at the
    boundary can be checked only with "ok".
    """
    states = array_states or {}
    config = states.get("config") or {}
    if not geo.has_area(config):
        area = "no_area"
    elif geo.bhes_outside_area(config):
        area = "outside"
    else:
        area = "ok"
    return {"fallback": plant_limits(states, "opt"), "area": area}


def optimization_soil_area(array_states) -> str:
    """Whether an optimization of the plant can keep its soil limit at the boundary.

    "ok", or for a length optimization of the configured boreholes "no_area" (no open
    area) or "outside" (a borehole lies outside it): that run has no soil limit
    (:func:`build_optimization_config_for_array`).
    """
    states = array_states or {}
    if not is_length_goal(states.get("optimization")) or not _table_rows_lonlat(states):
        return "ok"
    return simulation_limit_context(states)["area"]


def _area_positions_frame(array_states):
    """The plant's open area in the frame of :func:`_positions_frame`; None without an area."""
    area = _area_lonlat(array_states)
    if area is None:
        return None
    _xy, to_metric, _georef = _lonlat_frame(np.asarray(_table_lonlat(array_states), dtype=float))
    return _to_frame(area, to_metric)


def _area_in_positions_frame(array_states, positions):
    """``(polygon, note)``: the plant's open area in the frame of :func:`_positions_frame`.

    The frame is exactly that of the positions (they are not moved: the soil
    kernels' radial grid depends on the absolute coordinates).  ``(None, note)``
    when there is no area or a borehole lies outside it (the rule of the length
    optimization); the note says that the soil limit is not checked.
    """
    polygon = _area_positions_frame(array_states)
    if polygon is None:
        return None, _tr(
            "Soil limit at the property boundary not checked: no open area in the system "
            "configuration."
        )
    xy = np.asarray(positions, dtype=float).reshape(-1, 2)
    if not all(polygon.covers(Point(float(x), float(y))) for x, y in xy):
        return None, _tr(
            "Soil limit at the property boundary not checked: not all boreholes lie in the "
            "open area."
        )
    return polygon, ""


def _limits_checked_note(lim, soil_text) -> str:
    """The set-up note on the limits a simulation checks (``lim``: :func:`plant_limits`).

    T_min not below T_max: the run does not check the fluid limits, and the note says so.
    The note names where the fluid limits apply (``lim["reference"]``, batch P1; the BHE
    outlet keeps the note of before).
    """
    reference = lim.get("reference", DEFAULT_FLUID_REFERENCE)
    if lim["t_min"] < lim["t_max"] and reference == "inlet":
        text = _tr(
            "Limits checked: BHE inlet (heat pump outlet) {t_min:g} … {t_max:g} °C, soil at the "
            "property boundary {soil}."
        )
    elif lim["t_min"] < lim["t_max"] and reference == "mean":
        text = _tr(
            "Limits checked: mean fluid temperature {t_min:g} … {t_max:g} °C, soil at the "
            "property boundary {soil}."
        )
    elif lim["t_min"] < lim["t_max"]:
        text = _tr("Limits checked: borehole outlet {t_min:g} … {t_max:g} °C, soil at the property "
            "boundary {soil}.")
    else:
        text = _tr(
            "Limits checked: soil at the property boundary {soil}; fluid not checked: T_min "
            "({t_min:g} °C) is not below T_max ({t_max:g} °C)."
        )
    return text.format(t_min=lim["t_min"], t_max=lim["t_max"], soil=soil_text)


def run_limits(sim=None, opt=None) -> Optional[dict]:
    """The limits a result was judged with (``metadata["limits"]``), None when unknown.

    A simulation of its own has its limits; the simulation of an optimization's
    final layout has none, so the optimization's are used.
    """
    for result in (sim, opt):
        limits = (getattr(result, "metadata", None) or {}).get("limits")
        if limits:
            return dict(limits)
    return None


def empty_field_lines(array_states) -> list:
    """The lines of the blank grout c / ρ and fluid λ / c / ρ / η fields of a saved BHE
    window ("BHE window – Fluid density is empty. Please enter a value (template value:
    1026 kg/m³).", ``gui.core.input_rules``, kind "empty"): batch P1, decision 17a, the
    calculation no longer takes the template's value for them.  [] for a BHE window that
    was never saved (the run set-up refuses such a window first, :func:`check_inputs`;
    batch P2).  A blank volume flow stops :func:`flow_rate_from_state`."""
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
    from gui.core import input_rules

    return [
        found.line()
        for found in input_rules.ews_findings(array_states, soft=False)
        if found.kind == "empty" and not found.field.startswith("ews.thermo")
    ]


def _problem_lines(findings, name=None) -> list:
    """The lines of the input check: "– BHE window – Grout heat capacity: Not a number
    (“sgsdf”)", with the BHE system's ``name`` in front for a joint run."""
    lines = []
    for found in findings:
        line = found.line()
        lines.append("– " + (_named(name, line) if name else line))
    return lines


def input_problems(array_states, role: str = "sim", *, policy=None) -> list:
    """The findings of the plant's inputs that stop a run of ``role`` ("sim" / "opt";
    ``gui.core.input_rules.check_plant``, without the typical ranges): every field rule, the
    overlapping BHEs, BHEs closer than d_min under the setting "do not calculate", a load of
    zeros, the layer depths; since batch P2 also a Subsurface or BHE window that was never
    saved, Optimization parameters never saved (``role`` "opt") and fluid limits T_min /
    T_max without a value or not a number.  [] when the inputs can be calculated."""
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
    from gui.core import input_rules

    return input_rules.errors_of(
        input_rules.check_plant(array_states or {}, role=role, policy=policy, soft=False)
    )


def check_inputs(array_states, role: str, plant: str, *, policy=None) -> None:
    """The strict input check at the start of every run set-up (batch P1): ``ValueError``
    whose message lists every problem of :func:`input_problems` on its own line (the box
    "The simulation could not be prepared" shows it), so no unreadable or impossible input is
    replaced by a template value or calculated silently; nor, since batch P2, a window that
    was never saved or a blank T_min / T_max.  ``plant``: the system's name."""
    problems = input_problems(array_states, role, policy=policy)
    if problems:
        raise ValueError(
            _tr("{name}: please correct these inputs before the calculation:\n{problems}").format(
                name=plant, problems=ui_join("\n", _problem_lines(problems))
            )
        )


def build_simulation_config_for_array(
    array_index: int,
    array_states: Optional[dict] = None,
    *,
    years: int = 20,
    start: int = 0,
    operate_years: int | None = None,
    plant_years=None,
    name: str = "",
    compute_soil_field: bool = True,
):
    """Return ``(SimulationConfig, notes)`` built from the array's GUI state.

    Raises ``ValueError`` with a set-up message when the plant has no borehole
    positions or no load profile, and first when an input breaks a rule
    (:func:`check_inputs`, batch P1).
    """

    array_states = array_states or {}
    plant = _plant_label(name, array_index)
    check_inputs(array_states, "sim", plant)
    params, notes = parameters_from_state(array_states, strict=True)
    positions, pos_note, georef = _positions_frame(array_states, array_index)
    if positions is None:
        raise ValueError(
            f"{plant}: " + _tr("the simulation needs borehole positions (system configuration).")
        )
    notes.append(pos_note)
    # the soil over the borehole length (a reference depth is for optimizations only)
    soil_depth = simulation_soil_depth(array_states)
    layers = (array_states.get("subsurface") or {}).get("layers")
    soil_avg = soil_average(layers, soil_depth) if layers else None
    if soil_avg is not None:
        notes.append(soil_depth_note(soil_depth, "length"))

    nb = positions.shape[0]
    # The timeline is the duration (the forms write a changed duration to it), so
    # ``years`` from the project window wins over simparams["years"].
    # ``start`` is passed through unchanged.
    sp = array_states.get("simparams", {}) or {}
    years_final = int(years)
    operate_final = years_final if operate_years is None else int(operate_years)
    if plant_years:
        latest_end = max(int(p["end"]) for p in plant_years)
        years_final = max(years_final, latest_end - int(start))
        mine = next((p for p in plant_years if p.get("index") == array_index), None)
        if mine is not None:
            operate_final = int(mine["operate"])

    # a profile over the whole run covers the operating years (SimulationConfig)
    demand, dnotes = _plant_demand(array_states, plant, max(1, min(operate_final, years_final)))
    notes += dnotes
    # the peak loads of the monthly table (added to the monthly steps as short pulses)
    peaks, pnotes = plant_peaks(array_states, demand, plant)
    notes += pnotes
    flow, fnote = flow_rate_from_state(array_states, nb, demand, params, peaks=peaks)
    params["fluid"]["flow_rate_fluid"] = f"{flow} kg/s"
    notes.append(fnote)

    bhe_type = _bhe_model_type(array_states)
    step = time_step_setting(array_states)
    compute_soil = bool(sp.get("compute_soil_field", compute_soil_field))
    coarsity = _safe_float(sp.get("plot_coarsity")) or 2.0
    pad = _safe_float(sp.get("plot_pad")) or 30.0
    if operate_final < years_final:
        notes.append(
            _tr("Timeline: operation {operate} a, common period {years} a.").format(
                operate=operate_final, years=years_final
            )
        )
    elif sp:
        notes.append(
            _tr(
                "Simulation parameters from your inputs ({bhe_type}), duration from the timeline "
                "{years} a."
            ).format(bhe_type=bhe_type, years=years_final)
        )

    # the simulation's limits (checked, not kept): an entered value replaces the
    # optimization constraint / template in the constraints; the soil at the area boundary
    # only with its check ticked and every borehole in the area
    lim = plant_limits(array_states, "sim")
    for key, con_key, unit in (("t_min", "T_min", "degC"), ("t_max", "T_max", "degC")):
        if lim["source"][key] == "simulation":
            params["constraints"][con_key] = f"{lim[key]} {unit}"
    polygon, soil_text = None, _tr("not checked")
    sensor_xy, sensor_notes = None, []
    # the soil check reads its sensors itself (a step of its own): it needs no map
    if lim["soil"]:
        if lim["source"]["dt_max"] == "simulation":
            params["constraints"]["Delta_T_max_border"] = f"{lim['dt_max']} K"
        polygon, area_note = _area_in_positions_frame(array_states, positions)
        if polygon is None:
            notes.append(area_note)
        else:
            soil_text = f"{lim['dt_max']:g} K"
            # saved sensors in the frame of the positions (and of the polygon)
            to_metric = _lonlat_frame(np.asarray(_table_lonlat(array_states), dtype=float))[1]
            sensor_xy, sensor_notes = _saved_sensors(array_states, to_metric)
    notes.append(_limits_checked_note(lim, soil_text))
    notes += sensor_notes
    # the free-cooling check (V-23): the building's cooling series, aligned with the load
    free_cooling = free_cooling_input(
        array_states, max(1, min(operate_final, years_final)), np.asarray(demand).size
    )

    cfg = SimulationConfig(
        parameters=params,
        positions=positions,
        demand_w=demand,
        years=years_final,
        operate_years=operate_final,
        start_year=int(start),
        bhe_type=bhe_type,
        model=str(sp.get("model") or "coupled1d"),
        dt_seconds=step["seconds"],
        compute_soil_field=compute_soil,
        plot_coarsity=coarsity,
        plot_pad=pad,
        # the map covers the open area whatever the soil limit and wherever the boreholes lie
        map_area=_area_positions_frame(array_states) if compute_soil else None,
        name=plant,
        # the set-up notes travel with the job (the notes window of the results); the soil
        # averaging and the fluid (its freezing point) reach the result's metadata
        metadata={
            "plant_years": list(plant_years or []),
            "georef": georef,
            "notes": notes,
            # batch P2: with the effective groundwater velocity (aquifer layers) when v_eff
            # is not simply v
            "soil_average": average_summary(
                soil_avg, groundwater_record(array_states.get("subsurface"), soil_depth)
            ),
            "fluid": fluid_info(array_states),
        },
        check_limits=True,
        boundary_polygon=polygon,
        sensor_xy=sensor_xy,
        peaks=peaks,
        # a fixed spread (heating / cooling) and the variable flow (None: the constant flow)
        flow_control=flow_control_from_state(array_states),
        # batch P1: where T_min / T_max apply, the free-cooling check
        fluid_reference=lim["reference"],
        free_cooling=free_cooling,
    )
    notes += time_step_notes(cfg, step)  # also metadata["notes"] (the same list)
    return cfg, notes


def build_optimization_config_for_array(
    array_index: int,
    array_states: Optional[dict] = None,
    *,
    n_boreholes: Optional[int] = None,
    years: Optional[int] = None,
    maxiter: Optional[int] = None,
    l_min: Optional[float] = None,
    l_max: Optional[float] = None,
    initial_length: Optional[float] = None,
    name: str = "",
    rerun: Optional[dict] = None,
):
    """Return ``(OptimizationConfig, notes)`` built from the array's GUI state.

    Solver settings are taken from the optimization settings the user saved in the
    'Bearbeiten' -> Optimierung dialog (``array_states['optimization']``); explicit
    keyword arguments override them.  The optimized field uses the array's
    configured inputs: free-area polygon, permit constraints (the optimization constraints),
    borehole count, min. and max. depth (``L_min`` / ``L_max``) and an initial length
    seeded from the configured ``Sondentiefe``.  ``ValueError`` naming the plant
    unless 0 < L_min < L_max.

    A system design starts from the plant's start layout (:func:`start_layout_status`):
    fresh, its stored positions and cells (``cfg.start_positions``, ``start_regions``;
    the count is theirs, ``n_boreholes`` is not used); outdated, the table positions
    with new cells and a note; missing, ``ValueError`` (compute it in the plant
    configuration) unless every BHE of the table is a pilot.  ``cfg.metadata
    ["start_cells"]``: the cells as rings ``[[x, y], ...]`` in the run's frame (the live
    page).  A length optimization needs the table positions.

    ``rerun`` ("Re-optimize fully", :func:`rerun_spec`): the soil is averaged down to
    ``rerun["reference_depth"]`` (the corrected length of the previous result) for this run
    only, the start length is ``rerun["initial_length"]`` (unless ``initial_length`` is
    given), and a system design starts from the previous result's positions in the cells of
    its start layout (:func:`_rerun_start`; ``ValueError`` when they no longer match).  The
    subsurface form is not changed.  The flow: the fixed spread and the variable flow of the
    BHE window (``cfg.flow_control``, :func:`flow_control_from_state`; the optimizer keeps
    the constant design flow).
    """

    array_states = array_states or {}
    opt = array_states.get("optimization", {}) or {}
    blocked = unavailable_goal(opt)
    if blocked:
        raise ValueError(
            f"{_plant_label(name, array_index)}: " + unavailable_goal_message(blocked)
        )
    # batch P1: no unreadable or impossible input is calculated (every problem listed)
    check_inputs(array_states, "opt", _plant_label(name, array_index))
    # where T_min / T_max apply
    reference = fluid_limits_entry(array_states)["reference"]

    # Fill unspecified settings from the saved optimization settings (or defaults).
    if n_boreholes is None:
        n_boreholes = int(
            _safe_float(opt.get("n_boreholes"))
            or configured_borehole_count(array_states, array_index)
            or 9
        )
    if years is None:
        years = int(_safe_float(opt.get("years")) or 10)
    if maxiter is None:
        maxiter = solver_maxiter(opt)
    if l_min is None:
        l_min = _safe_float(opt.get("l_min"))
    if l_max is None:
        l_max = _safe_float(opt.get("l_max"))

    plant = _plant_label(name, array_index)
    if initial_length is None and rerun:
        initial_length = float(rerun["initial_length"])
    if initial_length is None:
        initial_length = configured_depth(array_states) or 90.0
    # the soil of the optimization: averaged down to the reference depth of the subsurface
    # form, else the start length (on L_min / L_max as the optimizer starts there); the final
    # check averages the layers again at the optimized length (cfg.soil_profile).  "Re-optimize
    # fully": the corrected length of the previous result, for this run only
    soil_depth, soil_source = reference_depth(array_states), "reference"
    if rerun:
        soil_depth, soil_source = float(rerun["reference_depth"]), "rerun"
    if soil_depth is None:
        soil_depth, soil_source = float(initial_length), "start"
        try:
            lo, hi, _n = _length_bounds(
                {"constraints": dict(default_parameters().get("constraints") or {})},
                plant,
                l_min,
                l_max,
            )
            soil_depth = min(max(soil_depth, lo), hi)
        except ValueError:
            pass  # the bounds below stop the run with the message

    params, notes = parameters_from_state(array_states, soil_depth=soil_depth, strict=True)

    length_lo, length_hi, depth_notes = _length_bounds(params, plant, l_min, l_max)
    notes += depth_notes
    soil_profile = soil_profile_of(array_states)
    if soil_profile is not None and soil_average(
        (array_states.get("subsurface") or {}).get("layers"), soil_depth
    ):
        notes.append(soil_depth_note(soil_depth, soil_source))
    else:
        soil_profile = None  # no layers to average again: the soil stays as it is
    polygon, poly_note, to_metric, georef = _area_metric(array_states, array_index)
    area_georef = georef  # frame of ``polygon``; length mode moves results to the BHE frame

    # Optimization goal -> mode.  "Länge (nur Tiefe)" optimizes the borehole
    # length only, keeping the configured positions fixed; everything else uses
    # the coupled system-design (positions + length) optimizer.
    mode = "length" if is_length_goal(opt) else "systemdesign"
    fixed_positions = None
    start = None  # the start layout of a system design (_start_layout_for_run)
    if mode == "length":
        fixed_positions, pos_note, pos_georef = _positions_frame(array_states, array_index)
        if fixed_positions is None:
            # the positions are the table's (since batch 7 the run makes no layout of its own)
            raise ValueError(
                f"{plant}: "
                + _tr(
                    "the length optimization needs borehole positions: place the boreholes "
                    "or compute an initial layout in the system configuration (Borehole "
                    "field)."
                )
            )
    elif polygon is None:
        raise ValueError(
            f"{plant}: " + _tr("the system design needs an open area (system configuration).")
        )
    else:
        # a single-plant run has no neighbouring plants: a layout cut around another
        # plant's boreholes is outdated here, as the project summary shows it
        start = _start_layout_for_run(array_states, polygon, to_metric, plant=plant,
                                      neighbours=[])
        if start is not None and rerun:
            # "Re-optimize fully": the previous result's positions in the first run's cells
            start = _rerun_start(start, rerun, polygon, to_metric, plant=plant)
    if polygon is not None:
        notes.append(poly_note)
    if start is not None:
        notes += start["notes"]

    demand, dnotes = _plant_demand(array_states, plant, int(years))
    notes += dnotes
    # the peak loads of the monthly table (added to the monthly steps as short pulses)
    peaks, pnotes = plant_peaks(array_states, demand, plant)
    notes += pnotes

    start_note = _start_length_note(float(initial_length), length_lo, length_hi)
    if start_note:
        notes.append(start_note)

    # Names of the first result positions (the rest are numbered BHE-n by the GUI).
    bhe_names = []
    # The soil constraint at the area boundary: always in the system design; with a
    # fixed layout only when every borehole lies in the configured area.  The switch
    # of the optimization settings turns it off (on unless saved False).
    soil_switch = opt.get("soil_limit", True) is not False
    soil_constraint = True
    if mode == "length":
        if fixed_positions is not None and len(fixed_positions):
            georef = pos_georef  # the fixed positions define the result frame
            soil_constraint = False
            if polygon is None and soil_switch:
                notes.append(
                    _tr(
                        "No soil limit at the property boundary: no open area in the system "
                        "configuration (the length is optimized without the soil limit at "
                        "the edge of the area)."
                    )
                )
            if pos_georef is not None:  # positions are the configured table rows
                bhe_names = [str(row[0]) for row, _ll in _table_rows_lonlat(array_states)]
                if to_metric is not None:
                    # same frame as the area, so the boundary sensors see the field
                    in_area = np.asarray(to_metric(_table_lonlat(array_states)), dtype=float)
                    inside = all(polygon.covers(Point(float(x), float(y))) for x, y in in_area)
                    if inside:
                        fixed_positions, georef, soil_constraint = in_area, area_georef, True
                    elif soil_switch:
                        notes.append(
                            _tr(
                                "No soil limit at the property boundary: "
                                "not all boreholes lie in the open area."
                            )
                        )
            n_boreholes = int(len(fixed_positions))
            notes.append(
                _tr(
                    "Length-only optimization – {n} fixed borehole positions from the BHE "
                    "configuration ({source})."
                ).format(n=n_boreholes, source=pos_note.rstrip("."))
            )
    if not soil_switch:
        soil_constraint = False
        notes.append(
            _tr(
                "No soil limit at the property boundary: switched off in the optimization "
                "parameters."
            )
        )
    # the saved sensor locations, in the frame of the area
    sensor_xy = None
    if soil_constraint and polygon is not None:
        sensor_xy, sensor_notes = _saved_sensors(array_states, to_metric)
        notes += sensor_notes

    # Pilot boreholes keep their position while the optimizer places the others.
    pilot_positions = None
    start_positions = start_regions = start_info = None
    start_cells = None
    if mode == "systemdesign" and start is not None:
        # the start layout: its positions (the pilots first), cells, names and count
        start_positions, start_regions, start_info = (
            start["positions"],
            start["regions"],
            start["info"],
        )
        start_cells = start["cells"]
        k = int(start["n_pilots"])
        pilot_positions = np.array(start_positions[:k], dtype=float) if k else None
        if k:
            notes.append(_tr("{n} pilot borehole(s) with a fixed position.").format(n=k))
        bhe_names = list(start["names"])
        n_boreholes = int(len(start_positions))
    elif mode == "systemdesign":
        # no start layout: every BHE of the table is a pilot (the length is optimized)
        pilot_positions, pilot_note = pilot_positions_for_area(array_states, polygon, to_metric)
        if pilot_note:
            notes.append(pilot_note)
        _xy, pilot_names, inside = _pilots_in_area(array_states, polygon, to_metric)
        if inside is not None:
            bhe_names = [n for n, ok in zip(pilot_names, inside) if ok]
        n_boreholes = int(len(pilot_positions)) if pilot_positions is not None else int(n_boreholes)

    n_flow = len(fixed_positions) if fixed_positions is not None else int(n_boreholes)
    flow, fnote = flow_rate_from_state(array_states, n_flow, demand, params, peaks=peaks)
    params["fluid"]["flow_rate_fluid"] = f"{flow} kg/s"
    notes.append(fnote)
    # batch P1: where the fluid limits apply (a note only when not at the BHE outlet)
    notes += [note for note in (fluid_reference_note(reference),) if note]
    flow_control = flow_control_from_state(array_states)
    step = time_step_setting(array_states)
    # the soil map of the final design's simulation (the optimization settings)
    compute_soil, coarsity, pad = soil_map_setting(array_states, "opt")

    cfg = OptimizationConfig(
        parameters=params,
        polygon=polygon,
        demand_w=demand,
        n_boreholes=int(n_boreholes),
        years=int(years),
        start_year=1,
        dt_seconds=step["seconds"],
        bhe_type=_bhe_model_type(array_states),
        model=str(opt.get("model") or "coupled1d"),
        # saved, else the rule of a plant saved before batch 9, else the worst depth
        soil_depth_mode=str(soil_depth_rule(array_states)[0]),
        # 0 or a negative depth reaches the optimizer, which rejects it
        soil_depth=(
            50.0
            if _safe_float(opt.get("soil_depth")) is None
            else float(_safe_float(opt.get("soil_depth")))
        ),
        initial_length=float(initial_length),
        solver_options=SolverOptions(verbose=1, maxiter=int(maxiter),
                                     stop_length=stop_thresholds(opt)[0],
                                     stop_position=stop_thresholds(opt)[1]),
        plot_every=0,
        compute_soil_field=compute_soil,
        plot_coarsity=coarsity,
        plot_pad=pad,
        seed=42,
        mode=mode,
        fixed_positions=fixed_positions,
        pilot_positions=pilot_positions,
        start_positions=start_positions,
        start_regions=start_regions,
        start_info=start_info,
        sensor_xy=sensor_xy,
        # the layers and the depth the soil above was averaged down to (the final check
        # averages again at the optimized length), and the final length rounded up
        soil_profile=soil_profile,
        soil_average_depth=float(soil_depth) if soil_profile is not None else None,
        round_length=round_length_step(opt),
        name=plant,
        metadata={
            "georef": georef,
            "area_georef": area_georef,
            "bhe_names": bhe_names,
            "soil_constraint": soil_constraint,
            # the fluid (its freezing point): the results and the report warn with it
            "fluid": fluid_info(array_states),
            # the cells of the start layout, rings [[x, y], ...] in the run's frame (the live
            # page draws them with the start positions before the first iteration)
            "start_cells": start_cells,
            # the set-up notes travel with the job (the same list as returned)
            "notes": notes,
        },
        peaks=peaks,
        # the final check and the length correction use the variable flow (the optimizer
        # keeps the constant design flow above)
        flow_control=flow_control,
        # batch P1: where T_min / T_max apply
        fluid_reference=reference,
    )
    # the free-cooling check of the final simulation (V-23): OptimizationConfig has no field
    # for it, so it is an attribute (None: no check); the backend reads it with getattr
    cfg.free_cooling = free_cooling_input(array_states, int(years), np.asarray(demand).size)
    if rerun:
        # "Re-optimize fully": what the run started from (the positions are the start layout)
        cfg.metadata["rerun"] = {
            "reference_depth": float(rerun["reference_depth"]),
            "initial_length": float(cfg.initial_length),
            "source": str(rerun.get("source") or ""),
        }
    if flow_control is not None and flow_control.applies(
        cfg.step_hours, cfg.profile_resolution()[0]
    ):
        notes.append(variable_flow_optimizer_note(flow))
    # a fixed soil depth the optimized length can fall below: warned before the run
    from backend.services.optimization_service import shallow_depth_risk_notes, soil_depth_risk

    cfg.metadata["soil_depth_risk"] = soil_depth_risk(cfg)
    notes[:0] = shallow_depth_risk_notes(cfg.metadata["soil_depth_risk"])
    notes += time_step_notes(cfg, step)  # also metadata["notes"] (the same list)
    return cfg, notes


def _length_bounds(params, plant, l_min=None, l_max=None):
    """``(L_min, L_max, notes)``: the bounds [m] of an optimized length.

    ``l_min`` / ``l_max`` (the optimization settings; None: the template's) are
    written into ``params["constraints"]``.  ``ValueError`` naming the plant unless
    0 < L_min < L_max (the core would stop the run).
    """
    con = params["constraints"]
    if l_min is not None:
        con["L_min"] = f"{float(l_min)} m"
    if l_max is not None:
        con["L_max"] = f"{float(l_max)} m"
    lo, hi = (float(str(con[key]).split()[0]) for key in ("L_min", "L_max"))  # "50.0 m"
    if not 0.0 < lo < hi:
        raise ValueError(
            f"{plant}: "
            + _tr(
                "the minimum depth {l_min:g} m must be greater than 0 and smaller than the "
                "maximum depth {l_max:g} m (Optimization parameters)."
            ).format(l_min=lo, l_max=hi)
        )
    notes = [_tr("Min. depth (L_min): {l_min:g} m.").format(l_min=lo)]
    if l_max is not None:
        notes.append(_tr("Max. allowed depth (L_max): {l_max:g} m.").format(l_max=hi))
    return lo, hi, notes


def _start_length_note(start, lo, hi) -> str:
    """Set-up note for a start length outside [L_min, L_max] (the run starts on the bound)."""
    if start < lo:
        return _tr(
            "Start length {start:g} m is below the minimum depth: the optimization starts at "
            "L_min = {l_min:g} m."
        ).format(start=start, l_min=lo)
    if start > hi:
        return _tr(
            "Start length {start:g} m is above the maximum depth: the optimization starts at "
            "L_max = {l_max:g} m."
        ).format(start=start, l_max=hi)
    return ""


# ----------------------------------------------------------------------
# Flow rate from the BHE window
# ----------------------------------------------------------------------
# keys of ``ews["thermo"]`` (the soil and flow batch): the cooling spread (blank: the
# heating spread ``spreizung``), the variable flow (False when absent) and its minimum
# flow in % of the design flow (blank: DEFAULT_MIN_FLOW_PERCENT).  The BHE window writes
# them only when they differ from these defaults, and ``run_cache.inputs_key`` leaves them
# out at their defaults, so stored results of older projects stay current.
SPREAD_COOL_KEY = "spreizung_kuehlen"
VARIABLE_FLOW_KEY = "variabler_volumenstrom"
MIN_FLOW_KEY = "min_volumenstrom"


def _truthy(value) -> bool:
    """A tick of a form as the project file keeps it (a bool; "true" / "1" as text)."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "ja", "on")
    return bool(value)


#: :func:`_truthy` for other modules (``gui.core.input_rules``: the variable flow's tick)
flag_on = _truthy


def flow_control_from_state(array_states) -> Optional[FlowControl]:
    """The fixed spreads and the variable flow of the BHE window as a
    :class:`backend.models.flow.FlowControl` (``SimulationConfig`` / ``OptimizationConfig`` /
    ``SystemSpec.flow_control``).

    None unless the flow is set by a fixed temperature spread (``flow_option``
    "fest_spreizung") with a heating spread > 0.  A blank or non-positive cooling spread is
    the heating spread; a blank or invalid minimum flow (not in (0, 100] %) is
    :data:`~backend.models.flow.DEFAULT_MIN_FLOW_PERCENT`.  A project saved before the soil
    and flow batch gives ``FlowControl(spread, spread, False, 0.1)``.
    """
    thermo = ((array_states or {}).get("ews") or {}).get("thermo") or {}
    if str(thermo.get("flow_option") or "pro_sonde") != "fest_spreizung":
        return None
    heat = _finite(thermo.get("spreizung"))
    if heat is None or not heat > 0:
        return None
    cool = _finite(thermo.get(SPREAD_COOL_KEY))
    if cool is None or not cool > 0:
        cool = heat
    percent = _finite(thermo.get(MIN_FLOW_KEY))
    if percent is None or not 0.0 < percent <= 100.0:
        percent = DEFAULT_MIN_FLOW_PERCENT
    return FlowControl(
        spread_heat_k=heat,
        spread_cool_k=cool,
        variable=_truthy(thermo.get(VARIABLE_FLOW_KEY)),
        min_fraction=percent / 100.0,
    )


def variable_flow_optimizer_note(flow) -> str:
    """The set-up note of an optimization with the variable flow (the optimizer keeps the
    constant design flow ``flow`` [kg/s])."""
    return _tr(
        "The optimizer uses the constant design flow of {flow:.3f} kg/s; the simulation of the "
        "final layout and the length correction use the variable flow."
    ).format(flow=float(flow))


def flow_rate_from_state(
    array_states, nb: int, demand_w=None, params=None, peaks: Optional[PeakLoads] = None
):
    """``(total flow [kg/s], note)`` of a plant with ``nb`` boreholes.

    From the BHE window (heat carrier - thermodynamics): a volume flow per
    borehole or per borehole field [m³/h], or a fixed temperature spread [K] at
    the peak ground load.  A BHE window that was never saved (``array_states["ews"]``
    missing or empty): the template's flow per borehole (the hint of a blank volume flow,
    ``input_rules.flow_template_m3h``, plausibility and the report; since batch P2 a run
    never gets here: the set-up refuses such a window first, :func:`check_inputs`).
    With ``peaks`` (the peak loads of the monthly table, :func:`plant_peaks`) the peak
    ground loads include them (``backend.models.peaks.design_loads_w``); without them the
    value and the note are as before.

    A fixed spread sizes the design flow at the larger of the heating and the cooling
    value, ``max(Q_h / (c ΔT_h), Q_c / (c ΔT_c))`` (``spreizung`` the heating spread,
    ``spreizung_kuehlen`` the cooling spread; blank: the heating one, and then the flow and
    the note are those of one spread as before, plus the spread at the other peak when the
    plant both heats and cools and the flow is constant).  The variable flow
    (:func:`flow_control_from_state`) takes this flow as its design flow.

    Batch P1 (PE-06): a volume flow that is not blank but not a number or not above 0, and
    a fixed spread that is blank, not a number or not above 0, raise ``ValueError`` (a set-up
    message; the builders' input check, :func:`check_inputs`, names them first) instead of
    falling back to the template.  Decision 17a (5 Dec 2026): so does a blank volume flow of
    a saved BHE window ("Volume flow is empty. Please enter a value (template value: …).");
    before, it took the template's flow with a note.
    """
    flat = params_builder.flatten_parameters(params or default_parameters())
    rho = float(flat["density_fluid"])
    cp = float(flat["specific_heat_capacity_fluid"])
    nb = max(int(nb), 1)
    # a saved BHE window (input_rules.ews_findings checks the same windows)
    ews_saved = isinstance((array_states or {}).get("ews"), dict) and bool(array_states["ews"])
    thermo = ((array_states or {}).get("ews") or {}).get("thermo") or {}
    option = str(thermo.get("flow_option") or "pro_sonde")
    raw_volume = thermo.get("volumenstrom")
    volume, volume_status = parse_number(raw_volume)
    if option == "fest_spreizung":
        raw_spread = thermo.get("spreizung")
        spread, spread_status = parse_number(raw_spread)
        if spread_status == _EMPTY:
            raise ValueError(
                _tr(
                    "The flow is set by a fixed temperature spread, but no spread is given: "
                    "please enter it in the BHE window (heat carrier fluid – thermodynamics)."
                )
            )
        if spread_status or spread <= 0:
            raise ValueError(
                _tr(
                    "The temperature spread “{value}” is not a number greater than 0 K: please "
                    "correct it in the BHE window (heat carrier fluid – thermodynamics)."
                ).format(value=str(raw_spread).strip())
            )
        with_peaks = peaks is not None and peaks.any()
        heat_w, cool_w = design_loads_w(
            demand_w if demand_w is not None and len(demand_w) else None,
            peaks if with_peaks else None,
        )
        peak = max(heat_w, cool_w)  # max |ground load|, as before
        cool_spread = _finite(thermo.get(SPREAD_COOL_KEY))
        two_spreads = cool_spread is not None and cool_spread > 0
        if spread and spread > 0 and peak > 0 and two_spreads:
            flow_heat, flow_cool = heat_w / (cp * spread), cool_w / (cp * cool_spread)
            flow = max(flow_heat, flow_cool)
            return flow, _tr(
                "Flow rate from a fixed temperature spread (heating {h:g} K at {qh:.1f} kW, "
                "cooling {c:g} K at {qc:.1f} kW): {flow:.3f} kg/s, sized at the {kind} peak."
            ).format(
                h=spread,
                qh=heat_w / 1000,
                c=cool_spread,
                qc=cool_w / 1000,
                flow=flow,
                kind=_tr("heating") if flow_heat >= flow_cool else _tr("cooling"),
            )
        if spread and spread > 0 and peak > 0:
            flow = peak / (cp * spread)
            if with_peaks:
                note = _tr(
                    "Flow rate from a fixed temperature spread of {spread:g} K at {peak:.1f} kW "
                    "peak load (including the peaks of the monthly table): {flow:.3f} kg/s."
                ).format(spread=spread, peak=peak / 1000, flow=flow)
            else:
                note = _tr(
                    "Flow rate from a fixed temperature spread of {spread:g} K at {peak:.1f} kW "
                    "peak load: {flow:.3f} kg/s."
                ).format(spread=spread, peak=peak / 1000, flow=flow)
            variable = _truthy(thermo.get(VARIABLE_FLOW_KEY))
            if heat_w > 0 and cool_w > 0 and not variable:
                # one constant flow: at the smaller of the two peaks the spread is smaller
                other, other_w = (
                    (_tr("cooling"), cool_w) if heat_w >= cool_w else (_tr("heating"), heat_w)
                )
                note += " " + _tr(
                    "At the {other} peak ({q:.1f} kW) the spread is {s:.1f} K."
                ).format(other=other, q=other_w / 1000, s=other_w / (flow * cp))
            return flow, note
    elif volume_status == _INVALID or (volume is not None and volume <= 0):
        raise ValueError(
            _tr(
                "The volume flow “{value}” is not a number greater than 0 m³/h: please correct "
                "it in the BHE window (heat carrier fluid – thermodynamics)."
            ).format(value=str(raw_volume).strip())
        )
    elif volume is not None:
        if option == "pro_anlage":
            flow = volume / 3600.0 * rho
            return flow, _tr(
                "Volume flow {volume:g} m³/h for the borehole field ({flow:.3f} kg/s)."
            ).format(volume=volume, flow=flow)
        flow = volume / 3600.0 * rho * nb
        return flow, _tr(
            "Volume flow {volume:g} m³/h per borehole, {n} boreholes ({flow:.3f} kg/s)."
        ).format(volume=volume, n=nb, flow=flow)
    template_flat = params_builder.flatten_parameters(default_parameters())
    template = template_flat["flow_rate_fluid"]
    flow = float(template) / _REFERENCE_BOREHOLES * nb
    if option == "fest_spreizung":
        # a valid spread without a peak ground load (nothing to size it at): as before
        return flow, _tr(
            "Volume flow not given: template {per:.3f} kg/s per borehole ({flow:.3f} kg/s)."
        ).format(per=float(template) / _REFERENCE_BOREHOLES, flow=flow)
    if ews_saved:
        # decision 17a (ROB-14): a blank volume flow of a saved BHE window is an error that
        # names the template value (the text of the input rules: form, summary, card)
        # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
        from gui.core import input_rules

        raise ValueError(input_rules.flow_empty_message())
    # a BHE window that was never saved: the template's flow, and the note says so (in
    # m³/h, the unit of the BHE window, at the template's density)
    per_m3h = float(template) / _REFERENCE_BOREHOLES / float(template_flat["density_fluid"]) * 3600
    return flow, _tr(
        "No volume flow given – the calculation uses the template value {per:.2f} m³/h per "
        "borehole ({flow:.3f} kg/s)."
    ).format(per=per_m3h, flow=flow)


# ----------------------------------------------------------------------
# Freezing point of the fluid (warnings only; the calculation does not use it)
# ----------------------------------------------------------------------
def fluid_freezing_point(states) -> Optional[float]:
    """The freezing point [°C] of the plant's fluid (BHE window), None when blank."""
    fluid = ((states or {}).get("ews") or {}).get("fluid") or {}
    return _finite(fluid.get(FREEZING_POINT_FIELD))


def fluid_info(states) -> dict:
    """``{"name", "freezing_point"}`` of the plant's fluid: travels with a run's results
    (``metadata["fluid"]``), so the warnings and the report use the run's value."""
    ews = (states or {}).get("ews") or {}
    return {
        "name": str(ews.get("fluid_name") or ""),
        "freezing_point": fluid_freezing_point(states),
    }


def library_freezing_point(name) -> Optional[float]:
    """The freezing point [°C] of the library fluid ``name`` (supplied or own; None: none)."""
    from gui.core import db_manager  # here: the library reads the per-user file

    key = str(name or "").strip().casefold()
    if not key:
        return None
    for item in db_manager.load_database().get("fluids") or []:
        if str(item.get("name") or "").strip().casefold() == key:
            return _finite(item.get(FREEZING_POINT_KEY))
    return None


def min_fluid_temperature(result) -> Optional[float]:
    """The lowest fluid temperature [°C] of a simulation result: the colder of the borehole
    inlet and outlet series (values outside a plant's years, NaN, are left out) and, with
    peak loads of the monthly table (``result.peaks``), of the inlet and outlet at the
    peaks."""
    if result is None:
        return None
    lows = []
    for key in ("inlet_temperature", "outlet_temperature"):
        series = np.asarray(getattr(result, key, None) if hasattr(result, key) else [], float)
        series = series.ravel()[np.isfinite(series.ravel())]
        if series.size:
            lows.append(float(series.min()))
    peaks = getattr(result, "peaks", None)
    if peaks is not None:
        for key in ("inlet", "outlet"):
            values = np.asarray(getattr(peaks, key, None), dtype=float).ravel()
            values = values[np.isfinite(values)]
            if values.size:
                lows.append(float(values.min()))
    return min(lows) if lows else None


def result_freezing_point(result, states=None) -> Optional[float]:
    """The freezing point [°C] a result is judged with: the one its run kept
    (``metadata["fluid"]``), else the plant's (``states``; a joint run, an older result)."""
    fluid = (getattr(result, "metadata", None) or {}).get("fluid") if result is not None else None
    if isinstance(fluid, dict) and "freezing_point" in fluid:
        return _finite(fluid.get("freezing_point"))
    return fluid_freezing_point(states)


def freezing_level(t_min, freezing_point) -> Optional[str]:
    """``"below"`` (``t_min`` [°C] under the freezing point), ``"near"`` (less than
    :data:`FREEZING_MARGIN_K` above it) or None (enough distance, or not known)."""
    t_min, freezing_point = _finite(t_min), _finite(freezing_point)
    if t_min is None or freezing_point is None:
        return None
    if t_min < freezing_point:
        return "below"
    if t_min < freezing_point + FREEZING_MARGIN_K:
        return "near"
    return None


def freezing_warning(result, states=None) -> tuple:
    """``(level, text)`` of a result's lowest fluid temperature against the fluid's freezing
    point (:func:`freezing_level`); ``(None, "")`` when there is nothing to warn about."""
    t_min = min_fluid_temperature(result)
    freezing_point = result_freezing_point(result, states)
    level = freezing_level(t_min, freezing_point)
    if level == "below":
        text = _tr(
            "The lowest fluid temperature ({t:.1f} °C) is below the freezing point of the fluid "
            "({fp:g} °C). Raise the min. fluid temperature (T_min) or choose a fluid with a "
            "lower freezing point."
        )
    elif level == "near":
        text = _tr(
            "The lowest fluid temperature ({t:.1f} °C) is less than {margin:g} K above the "
            "freezing point of the fluid ({fp:g} °C)."
        )
    else:
        return None, ""
    return level, text.format(t=t_min, fp=freezing_point, margin=FREEZING_MARGIN_K)


# ----------------------------------------------------------------------
# The flow of a result (the soil and flow batch)
# ----------------------------------------------------------------------
def result_flow_info(result) -> Optional[dict]:
    """``metadata["flow"]`` of a result (``backend.services.flow_control.flow_info``): an
    optimization's simulation of the final layout first (``metadata["simulation"]``), else
    the result's own (a simulation; an optimization: the optimizer's constant design flow;
    a system of a joint run: its final state).  None when not known (older results)."""
    if result is None:
        return None
    meta = getattr(result, "metadata", None) or {}
    for source in (meta.get("simulation"), result):
        info = (getattr(source, "metadata", None) or {}).get("flow") if source is not None else None
        if isinstance(info, dict) and info:
            return info
    return None


def laminar_warning(result) -> tuple:
    """``("laminar", text)`` when the borehole pipes see laminar flow (Re per pipe < 2300: at
    the design flow of a constant flow, in pump-on hours of a variable flow), else
    ``(None, "")``; read from :func:`result_flow_info` (every flow mode)."""
    from backend.services.flow_control import laminar_note

    text = laminar_note(result_flow_info(result))
    return ("laminar", text) if text else (None, "")


def peak_step_warning(result) -> tuple:
    """``("approx", text)`` when a joint run's peak loads on its common step are approximate
    (``result.metadata["peak_step"]["count"]`` > 0; the text in the app language), else
    ``(None, "")``: :func:`backend.services.peak_notes.peak_step_warning` (batch T3)."""
    # pylint: disable-next=import-outside-toplevel  # deferred: backend.services loads every service
    from backend.services.peak_notes import peak_step_warning as warning

    return warning(result)


def flow_text(result) -> str:
    """The results' line of a variable flow (the flow per borehole between the minimum and
    the design flow, the share of the hours with the pump off); "" for a constant flow or a
    variable flow that was not used."""
    info = result_flow_info(result)
    if not info or info.get("mode") != "variable":
        return ""
    per = _finite(info.get("per_borehole_kg_s"))
    fraction = _finite(info.get("min_fraction"))
    heat = _finite(info.get("spread_heat_k"))
    if per is None or fraction is None or heat is None:
        return ""
    cool = _finite(info.get("spread_cool_k"))
    on = _finite(info.get("pump_on_share"))
    return _tr(
        "Flow: variable at a fixed spread (heating {h:g} K, cooling {c:g} K), {min:.3f} to "
        "{max:.3f} kg/s per borehole; pump off in {off:.0%} of the hours (not checked against "
        "the limits)."
    ).format(
        h=heat,
        c=heat if cool is None else cool,
        min=fraction * per,
        max=per,
        off=1.0 - (1.0 if on is None else on),
    )


# ----------------------------------------------------------------------
# What an optimization result says about its final length and its soil
# ----------------------------------------------------------------------
def length_rounding_text(info) -> str:
    """The results' line of ``metadata["length_rounding"]`` ("" when not rounded)."""
    if not info or not info.get("step"):
        return ""
    return _tr("rounded up to the next {step:g} m (+{up:.2f} m)").format(
        step=float(info["step"]), up=float(info.get("max_up") or 0.0)
    )


def soil_depths_text(info) -> str:
    """The results' line of ``metadata["soil_averaging"]``: both averaging depths ("" without)."""
    if not info:
        return ""
    used, final = info.get("optimization") or {}, info.get("final") or {}
    if used.get("depth") is None or final.get("depth") is None:
        return ""
    return _tr("{opt:g} m (optimization), {final:g} m (final check)").format(
        opt=float(used["depth"]), final=float(final["depth"])
    )


# ----------------------------------------------------------------------
# Several plants in one run (shared ground)
# ----------------------------------------------------------------------
def _area_lonlat(array_states):
    config = (array_states or {}).get("config", {}) or {}
    try:
        area = geo.area_geometry(config)
    except (ValueError, IndexError, TypeError):
        return None
    return None if area is None or area.is_empty else area


def _common_frame(plants):
    """``(to_metric, georef)`` of one metric frame around every plant's boreholes and area."""
    pts = []
    for p in plants:
        pts += _table_lonlat(p["states"])
        area = _area_lonlat(p["states"])
        if area is not None:
            pts += [
                list(c) for part in getattr(area, "geoms", [area]) for c in part.exterior.coords
            ]
    if not pts:
        raise ValueError(_tr("No borehole positions or areas: the BHE systems cannot be placed."))
    _xy, to_metric, georef = _lonlat_frame(np.asarray(pts, dtype=float))
    return to_metric, georef


def _to_frame(geom, to_metric):
    import shapely

    return shapely.transform(geom, lambda xy: to_metric(xy))


HULL_KEYS = ("hull_limit", "hull_dt_max")  # shared by all plants' optimization parameters


def hull_setting(states) -> tuple:
    """``(on, limit [K] or None)`` of the convex hull of all areas in a joint optimization,
    from a plant's optimization parameters (batch P4; the same for every plant):
    ``hull_limit`` (missing: on) and ``hull_dt_max`` (blank or not valid: None, i.e. the
    smallest ΔT_max of the plants, as before)."""
    opt = (states or {}).get("optimization") or {}
    value = _safe_float(opt.get("hull_dt_max"))
    on = opt.get("hull_limit", True) is not False
    return on, (value if value is not None and value > 0 else None)


def plant_soil_depth(states, role=None, rerun=None) -> float:
    """The depth [m] a plant averages the soil down to in a run of ``role`` ("sim", "opt";
    None: its Optimization tick decides), :func:`soil_averaging_depth`: a simulated plant
    its borehole length, an optimized one its reference depth, else its start length;
    ``rerun`` ("Re-optimize fully", :func:`rerun_spec`): its ``"reference_depth"``.  In a
    joint run each BHE system keeps its own depth (``SystemSpec.soil_depth``); between
    two BHE systems the layers down to the shallower depth are used."""
    if rerun:
        return float(rerun["reference_depth"])
    return soil_averaging_depth(states, role)


def _plant_soil_source(states, role=None, rerun=None) -> str:
    """What :func:`plant_soil_depth` is, in the app language (note N2 of a joint run)."""
    if rerun:
        return _tr("corrected length of the previous run")
    if role is None:
        role = "opt" if ((states or {}).get("options") or {}).get("optimierung") else "sim"
    if role != "opt":
        return _tr("borehole length")
    return _tr("reference depth") if reference_depth(states) is not None else _tr("start length")


def rerun_spec(opt_result, source=None) -> dict:
    """What "Re-optimize fully" passes to the builders (``rerun`` of
    :func:`build_optimization_config_for_array`, a plant's ``"rerun"`` of
    :func:`build_multi_system_config`): ``{"reference_depth", "initial_length",
    "positions_lonlat", "source"}`` with the result's length (after the length correction)
    as both depths and its positions in lon/lat (:func:`result_lonlat`).  ``source``: when
    the result was calculated (the run's ``finished_utc``; None: the result's
    ``metadata["finished_utc"]``, else its run folder's manifest, else "")."""
    length = float(opt_result.optimal_length)
    meta = getattr(opt_result, "metadata", None) or {}
    if source is None:
        source = meta.get("finished_utc")
    if source is None and getattr(opt_result, "run_dir", None):
        try:
            from backend.io.run_store import read_manifest

            source = read_manifest(opt_result.run_dir).get("finished_utc")
        except Exception:  # no readable manifest: not known
            source = None
    return {
        "reference_depth": length,
        "initial_length": length,
        "positions_lonlat": np.asarray(result_lonlat(opt_result), dtype=float).tolist(),
        "source": str(source or ""),
    }


def _check_joint_inputs(plants, *, policy=None) -> None:
    """:func:`check_inputs` of a joint run: the problems of every plant (its role) and of the
    BHEs of different plants (``gui.core.input_rules.joint_findings``) in one ``ValueError``,
    each line with the plant's name."""
    # pylint: disable-next=import-outside-toplevel,cyclic-import  # input_rules imports us
    from gui.core import input_rules

    lines = []
    names = [_plant_label(p.get("name"), int(p["index"])) for p in plants]
    for p, pname in zip(plants, names):
        lines += _problem_lines(input_problems(p["states"], p["role"], policy=policy), pname)
    joint = input_rules.errors_of(input_rules.joint_findings(plants, policy=policy, names=names))
    lines += _problem_lines(joint)
    if lines:
        raise ValueError(
            _tr("Please correct these inputs before the calculation:\n{problems}").format(
                problems=ui_join("\n", lines)
            )
        )


def build_multi_system_config(plants, *, name: Optional[str] = None):
    """``(MultiSystemConfig, notes)`` for several plants of one project.

    ``plants``: dicts ``{index, name, states, start, operate, role}`` with role
    "sim" or "opt" (the plant's Simulation / Optimization choice), an optimized one also
    ``"rerun"`` ("Re-optimize fully", :func:`rerun_spec`: its reference depth, start length
    and start positions; optional).  Every position and area is put into one common metric
    frame.  The site is shared (the layers, T0, qGEO, the groundwater; ``cfg.soil``, its λ
    and α averaged down to the deepest plant only as the fallback): each BHE system keeps
    the soil averaged down to its own depth (:func:`plant_soil_depth`,
    ``SystemSpec.soil_depth``), as in a calculation of that system alone, and between two
    BHE systems the layers down to the shallower depth are used (``cfg.soil_profile``, set
    whenever the layers can be averaged).  ``name``: the run's name ("Joint calculation" in
    the app language when not given).

    A plant's system design starts from its start layout as in
    :func:`build_optimization_config_for_array` (``SystemSpec.positions`` /
    ``start_regions``; outdated also when the boreholes of the other plants that cut its
    area changed, :func:`start_layout_neighbours`); the live page's entry of the plant
    (``metadata["systems"]``) has its start ``"positions"`` and ``"start_cells"``.
    """
    from backend.models.multi import MultiSystemConfig, SystemSpec
    from backend.services.flow_control import applicability

    if name is None:
        name = _tr("Joint calculation")
    if not plants:
        raise ValueError("no BHE system")
    # batch P1: the input check of every plant (as in a run of the plant alone) and of the
    # BHEs of different plants (overlapping, closer than d_min), every problem listed
    _check_joint_inputs(plants)
    # an impossible BHE geometry stops the run with the plant's name (the strict check of a
    # single run; the plants' own parameters below are read without it)
    for p in plants:
        problem = pipe_geometry_message(p["states"])
        if problem:
            raise ValueError(f"{_plant_label(p.get('name'), int(p['index']))}: {problem}")
    to_metric, georef = _common_frame(plants)
    # each plant's own depth: a simulated plant its borehole length, an optimized one its
    # reference depth, else its start length (the final state averages each again at its
    # final length); the deepest only for the fallback soil of cfg.soil
    reruns = [p.get("rerun") if p["role"] == "opt" else None for p in plants]
    owns = [
        float(plant_soil_depth(p["states"], p["role"], rerun)) for p, rerun in zip(plants, reruns)
    ]
    deepest = max(owns)
    soil_params, _soil_notes = parameters_from_state(
        plants[0]["states"], soil_depth=deepest, strict=True
    )
    shared_sub = (plants[0]["states"] or {}).get("subsurface") or {}
    shared_layers = shared_sub.get("layers")
    notes = []
    # the layered ground: every system averages it down to its own depth (simulations too)
    soil_profile = None
    if soil_average(shared_layers, deepest):
        soil_profile = soil_profile_of(plants[0]["states"])
    if soil_profile is not None:
        notes.append(
            _tr(
                "Subsurface: each BHE system uses the soil values averaged down to its own "
                "depth, as in a calculation of that BHE system alone; between two BHE systems "
                "the layers down to the shallower of the two depths are used."
            )
        )
        for p, rerun, own in zip(plants, reruns, owns):
            pname = _plant_label(p.get("name"), int(p["index"]))
            avg = soil_average(shared_layers, own)
            if avg is not None:
                notes.append(
                    _tr(
                        "{name}: soil values averaged down to {depth:g} m ({source}): λ = "
                        "{lam:.3f} W/(m·K), α = {alpha:.3f}·10⁻⁶ m²/s."
                    ).format(
                        name=pname,
                        depth=own,
                        source=_plant_soil_source(p["states"], p["role"], rerun),
                        lam=float(avg.conductivity),
                        alpha=float(avg.diffusivity or 0.0) * 1e6,
                    )
                )
            extended = deepest_layer_note(shared_layers, own)
            if extended:
                notes.append(_named(pname, extended))
    # the undisturbed ground temperature follows the layers (once, for the shared site)
    gradient_rows = _geothermal_rows(shared_sub)
    if gradient_rows is not None and soil_params["soil"].get("geothermal_profile") is not None:
        notes.append(geothermal_profile_note(gradient_rows))
    # batch P2 (decision 6): groundwater acts only in the aquifer layers; the joint core has
    # one velocity, v · the smallest aquifer share over the systems' own depths (no system
    # gets more flow than alone; multi_system_service computes the same at each state)
    joint_v = None
    if soil_profile is not None:
        share = joint_share(soil_profile, owns)
        if share is not None:
            joint_v = 0.0 if share == 0.0 else float(soil_profile["velocity"]) * share
    if joint_v is not None:
        advection = soil_params["soil"].get("advection")
        if isinstance(advection, dict):
            soil_params["soil"]["advection"] = {**advection, "velocity": f"{joint_v} m/s"}
        if joint_v != float(soil_profile["velocity"]):
            notes.append(_joint_groundwater_note(soil_profile, plants, owns, joint_v))
    # the plants' own notes are not kept below: the library note once, for the shared layers
    notes += soil_library_notes(shared_layers)
    design_flows = {}  # [kg/s] per plant index (note N7 of an optimized plant)
    systems, dialog = [], []
    first_opt = None
    # limits: an optimized plant keeps its constraints (its soil limit unless
    # switched off); a simulated plant uses its simulation limits (checked in a joint
    # simulation; in a joint optimization (batch P4) neither its fluid limits nor its soil
    # limit are constraints: they are only evaluated; it counts in the hull)
    any_opt = any(p["role"] == "opt" for p in plants)
    soil_switches = []  # the optimized plants' soil limit switches (the hull follows them)
    # the hull's ΔT limit: the smallest optimization limit (its constraints, else the
    # template) of the simulated plants and of the optimized plants that keep a soil limit
    hull_dts = []
    for p, rerun, own in zip(plants, reruns, owns):
        states, idx, role = p["states"], int(p["index"]), p["role"]
        pname = _plant_label(p.get("name"), idx)
        # the plant's own soil (its own depth), as in a calculation of the plant alone
        params, _pnotes, used = _parameters(states, soil_depth=own)
        # batch P2: but the joint run's one groundwater velocity (the run folder records it)
        advection = params["soil"].get("advection")
        if joint_v is not None and isinstance(advection, dict):
            params["soil"]["advection"] = {**advection, "velocity": f"{joint_v} m/s"}
        if used:  # the inputs taken from the windows (the soil note above covers the rest)
            notes.append(_named(pname, used))
        # a blank grout / fluid field of a saved BHE window stopped the input check above
        # (_check_joint_inputs; batch P1, decision 17a): no template value is taken for it
        rows = _table_rows_lonlat(states)
        pos_all = to_metric([ll for _r, ll in rows]) if rows else None
        names_all = [str(r[0]) for r, _ll in rows]
        pilot_all = np.array([is_pilot_row(r) for r, _ll in rows], dtype=bool)
        area = _area_lonlat(states)
        polygon = _to_frame(area, to_metric) if area is not None else None
        opt = states.get("optimization", {}) or {}
        depth = configured_depth(states)
        goal, positions, names, pilots, soil_on = (
            "systemdesign",
            pos_all,
            names_all,
            None,
            polygon is not None,
        )
        start_regions = start_info = start_cells = None  # a system design's start layout
        if role == "opt":
            blocked = unavailable_goal(opt)
            if blocked:
                raise ValueError(f"{pname}: " + unavailable_goal_message(blocked))
            first_opt = first_opt or states
            goal = "length" if is_length_goal(opt) else "systemdesign"
            lo, hi, depth_notes = _length_bounds(
                params, pname, _safe_float(opt.get("l_min")), _safe_float(opt.get("l_max"))
            )
            # "Re-optimize fully": the corrected length of the previous result
            length = float(rerun["initial_length"]) if rerun else float(depth or 90.0)
            start_note = _start_length_note(length, lo, hi)
            notes += [_named(pname, note) for note in depth_notes + [start_note] if note]
            if goal == "length":
                if pos_all is None:
                    raise ValueError(
                        f"{pname}: " + _tr("the length optimization needs borehole positions.")
                    )
                n = len(pos_all)
                soil_on = polygon is not None and all(
                    polygon.covers(Point(x, y))
                    for x, y in pos_all  # pylint: disable=not-an-iterable
                )
            else:
                if polygon is None:
                    raise ValueError(f"{pname}: " + _tr("the system design needs an open area."))
                # the start layout of the plant configuration, in the common frame (outdated
                # also when the boreholes of the other plants that cut its area changed)
                start = _start_layout_for_run(
                    states,
                    polygon,
                    to_metric,
                    plant=pname,
                    neighbours=start_layout_neighbours(plants, idx),
                )
                if start is not None and rerun:
                    # the previous result's positions in the cells of the first run
                    start = _rerun_start(start, rerun, polygon, to_metric, plant=pname)
                if start is None:
                    # every BHE of the table is a pilot in the area: only the length is optimized
                    positions = None
                    pilots = pos_all
                    names = list(names_all)
                    n = len(names)
                else:
                    positions = start["positions"]
                    k = int(start["n_pilots"])
                    pilots = np.array(positions[:k], dtype=float) if k else None
                    names = list(start["names"])
                    n = len(positions)
                    start_regions, start_info = start["regions"], start["info"]
                    start_cells = start["cells"]
                    notes += [_named(pname, note) for note in start["notes"]]
            switch = opt.get("soil_limit", True) is not False
            soil_switches.append(switch)
            soil_on = soil_on and switch
            if switch:
                hull_dts.append(plant_limits(states, "opt")["dt_max"])
            else:
                notes.append(
                    _named(
                        pname,
                        _tr(
                            "No soil limit at the property boundary: switched off in the "
                            "optimization parameters."
                        ),
                    )
                )
        else:
            if pos_all is None:
                raise ValueError(f"{pname}: " + _tr("the simulation needs borehole positions."))
            n = len(pos_all)
            length = float(depth or 100.0)
            # the simulation limits, as in a simulation of the plant alone
            lim = plant_limits(states, "sim")
            for key, con_key, unit in (("t_min", "T_min", "degC"), ("t_max", "T_max", "degC")):
                if lim["source"][key] == "simulation":
                    params["constraints"][con_key] = f"{lim[key]} {unit}"
            hull_dts.append(plant_limits(states, "opt")["dt_max"])
            soil_on, soil_text = False, _tr("not checked")
            if lim["soil"] and any_opt:
                # its simulation ΔT is neither checked nor a constraint (the hull keeps
                # the optimization limits)
                notes.append(
                    _tr(
                        "{name}: in a joint optimization the soil limit of a simulated BHE system "
                        "is not checked."
                    ).format(name=pname)
                )
            elif lim["soil"]:
                if lim["source"]["dt_max"] == "simulation":
                    params["constraints"]["Delta_T_max_border"] = f"{lim['dt_max']} K"
                soil_on = polygon is not None and all(
                    polygon.covers(Point(x, y))
                    for x, y in pos_all  # pylint: disable=not-an-iterable
                )
                if polygon is None:
                    notes.append(
                        _named(
                            pname,
                            _tr(
                                "Soil limit at the property boundary not checked: no open area in "
                                "the system configuration."
                            ),
                        )
                    )
                elif not soil_on:
                    notes.append(
                        _named(
                            pname,
                            _tr(
                                "Soil limit at the property boundary not checked: not all "
                                "boreholes lie in the open area."
                            ),
                        )
                    )
                else:
                    soil_text = f"{lim['dt_max']:g} K"
            if not any_opt:
                notes.append(_named(pname, _limits_checked_note(lim, soil_text)))
        # the saved sensor locations in the common frame (the hull keeps its own sensors);
        # only while the plant's soil limit is checked, like the single-plant runs (else
        # its boundary reading uses the automatic sensors)
        sensor_xy, sensor_notes = (
            _saved_sensors(states, to_metric) if polygon is not None and soil_on else (None, [])
        )
        notes += [_named(pname, note) for note in sensor_notes]
        operate = max(1, int(p.get("operate", 10)))
        demand, dnotes = _plant_demand(states, pname, operate)
        # the peak loads of the monthly table (added to the monthly steps as short pulses)
        peaks, pnotes = plant_peaks(states, demand, pname)
        flow, fnote = flow_rate_from_state(states, n, demand, params, peaks=peaks)
        params["fluid"]["flow_rate_fluid"] = f"{flow} kg/s"
        design_flows[idx] = flow
        notes += [_named(pname, note) for note in dnotes + pnotes] + [_named(pname, fnote)]
        step = time_step_setting(states)
        stored_note = _stored_step_note(step)
        if stored_note:
            notes.append(_named(pname, stored_note))
        # batch P1: where this system's fluid limits apply (the limits note of a joint
        # simulation names it already) and its free-cooling check
        reference = fluid_limits_entry(states)["reference"]
        extra = []
        if role == "opt" or any_opt:
            extra.insert(0, fluid_reference_note(reference))
        notes += [_named(pname, note) for note in extra if note]
        free_cooling = free_cooling_input(states, operate, np.asarray(demand).size)
        systems.append(
            SystemSpec(
                index=idx,
                name=pname,
                role=role,
                parameters=params,
                demand_w=demand,
                bhe_type=_bhe_model_type(states),
                goal=goal,
                start_year=int(p.get("start", 0)),
                operate_years=operate,
                positions=positions,
                names=names,
                pilot_positions=pilots,
                start_regions=start_regions,
                start_info=start_info,
                polygon=polygon,
                n_boreholes=n,
                length=length,
                soil_constraint=bool(soil_on),
                sensor_xy=sensor_xy,
                dt_seconds=step["seconds"],
                # an optimized plant's final length rounded up (its optimization settings)
                round_length=round_length_step(opt) if role == "opt" else None,
                peaks=peaks,
                # its own averaging depth of the layered ground (None: no layers)
                soil_depth=own if soil_profile is not None else None,
                # a fixed spread (heating / cooling) and the variable flow (None: constant)
                flow_control=flow_control_from_state(states),
                # batch P1: where T_min / T_max apply, free cooling
                fluid_reference=reference,
                free_cooling=free_cooling,
            )
        )
        if goal == "systemdesign" and role == "opt":
            k = 0 if pilots is None else len(pilots)
            pilot_marks = [True] * k + [False] * (n - k)  # the pilots come first
        else:
            pilot_marks = pilot_all.tolist() if pos_all is not None else None
        dialog.append(
            {
                "name": pname,
                "index": idx,
                "mode": role,
                "polygon": polygon,
                "positions": positions,
                "length": length if role == "sim" else None,
                "pilots": pilot_marks,
                "names": names,
                # a system design's start cells, rings [[x, y], ...] in the common frame (the
                # live page draws them with "positions", the start layout, from the start)
                "start_cells": start_cells,
            }
        )
    chosen = {
        str(
            (
                (
                    p["states"].get("optimization", {})
                    if p["role"] == "opt"
                    else p["states"].get("simparams", {})
                )
                or {}
            ).get("model")
            or "coupled1d"
        )
        for p in plants
    }
    if chosen - {"coupled1d"}:
        notes.append(
            _tr(
                "Joint calculation of several BHE systems: always with the coupled 1D model "
                "(chosen: {models})."
            ).format(models=", ".join(sorted(chosen)))
        )
    ref = first_opt or plants[0]["states"]
    opt = (ref.get("optimization", {}) or {}) if first_opt is not None else {}
    # the map: the first optimized plant's (a joint optimization), else the first plant's
    compute_soil, coarsity, pad = soil_map_setting(ref, "opt" if first_opt is not None else "sim")
    # the first optimized plant's depth rule (always the coupled 1D model here); a joint
    # simulation reads at the mean L/2 as before
    mode = str(soil_depth_rule(first_opt, "coupled1d")[0]) if first_opt is not None else "moving"
    hull_dts = [d for d in hull_dts if d is not None]
    # the hull of all areas (batch P4): its switch and limit are shared by the optimized
    # plants (Optimization parameters, :func:`hull_setting`); it needs a soil limit of an
    # optimized plant; a blank limit is the smallest ΔT_max as before
    hull_on, hull_dt = hull_setting(first_opt)
    hull_on = hull_on and any(soil_switches)
    if hull_dt is None:
        hull_dt = min(hull_dts) if hull_dts else None
    cfg = MultiSystemConfig(
        systems=systems,
        soil=soil_params["soil"],
        georef=georef,
        model="coupled1d",
        soil_depth_mode=mode,
        soil_depth=(
            50.0
            if _safe_float(opt.get("soil_depth")) is None
            else float(_safe_float(opt.get("soil_depth")))
        ),
        # iteration limit and convergence thresholds: the first optimized plant's
        solver_options=SolverOptions(verbose=0, maxiter=solver_maxiter(opt),
                                     stop_length=stop_thresholds(opt)[0],
                                     stop_position=stop_thresholds(opt)[1]),
        # the hull of all areas: in a joint simulation always checked; in a joint
        # optimization as set in the optimization parameters (off with every soil limit off)
        hull_constraint=not soil_switches or hull_on,
        hull_dt_max=hull_dt if hull_on else None,
        compute_soil_field=compute_soil,
        plot_pad=pad,
        plot_coarsity=coarsity,
        # the layered ground (each system at its own SystemSpec.soil_depth); the deepest
        # plant's depth is the legacy common depth of a system without one
        soil_profile=soil_profile,
        soil_average_depth=float(deepest) if soil_profile is not None else None,
        name=name,
        metadata={
            "georef": georef,
            "systems": dialog,
            "notes": notes,
            "soil_constraint": any(s.role == "opt" and s.soil_constraint for s in systems),
        },
    )
    # an optimized plant with the variable flow: the optimizer keeps the constant design
    # flow, the final state and the length correction use the variable flow
    for s in systems:
        fc = s.flow_control
        if s.role == "opt" and fc is not None and fc.variable and applicability(
            fc, cfg.step_hours, s.profile_resolution()[0], cfg.flow_convention
        ) is None:
            notes.append(_named(s.name, variable_flow_optimizer_note(design_flows[s.index])))
    # a fixed soil depth an optimized length can fall below: warned before the run
    from backend.services.multi_system_service import soil_depth_risk
    from backend.services.optimization_service import shallow_depth_risk_notes

    cfg.metadata["soil_depth_risk"] = soil_depth_risk(cfg)
    notes[:0] = shallow_depth_risk_notes(cfg.metadata["soil_depth_risk"])  # also metadata["notes"]
    notes += _multi_step_notes(cfg)
    return cfg, notes


def _plant_rounding(info, index) -> Optional[dict]:
    """Plant ``index``'s entry of a joint run's ``metadata["length_rounding"]`` in the form
    of a single run (``{"step", "raw", "rounded", "max_up"}``), None when not rounded."""
    for plant in (info or {}).get("plants") or []:
        if int(plant.get("index", -1)) == int(index):
            return {
                "step": plant["step"],
                "raw": plant["raw"],
                "rounded": plant["rounded"],
                "max_up": max(0.0, plant["rounded"] - plant["raw"]),
            }
    return None


def _same_index(entry, index) -> bool:
    try:
        return int(entry.get("index", -1)) == int(index)
    except (AttributeError, TypeError, ValueError):
        return False


def _plant_correction(info, index) -> Optional[dict]:
    """System ``index``'s entry of a joint run's ``metadata["length_correction"]`` in the
    form of a single run's (``{"status", "basis", "from", "to", "raw", "step", "binds",
    "below", "readings", ...}``), None when the run has none or the system has no entry (a
    simulated system).

    "status" is the system's ("lengthened", "shortened", "kept", "at_max"), "cancelled" when
    the whole correction was cancelled; "reason" ("own": its own limits, "joint": the hull
    or a simulated system's fluid limits, None) and "joint" (the joint limits' entry, None)
    tell why; "run_status" is the joint correction's status.  "raw" is the system's entry
    when it has one, else None (the joint rounding has it, :func:`_plant_rounding`);
    "evaluations" is a list as in a single run (empty: a joint run counts its states, in
    "joint_evaluations").  Every other key of the system's entry is kept.  A single run's
    dict (no "systems") is returned as a copy."""
    if not info:
        return None
    rows = info.get("systems")
    if rows is None:
        return dict(info) if "from" in info else None
    for row in rows:
        if not _same_index(row, index):
            continue
        out = dict(row)
        if info.get("status") == "cancelled":
            out["status"] = "cancelled"
        out["basis"] = list(info.get("basis") or [])
        out["run_status"] = info.get("status")
        out["joint"] = info.get("joint")
        out["joint_evaluations"] = info.get("evaluations")
        out["runtime_seconds"] = info.get("runtime_seconds")
        out["readings"] = dict(row.get("readings") or {})
        out["evaluations"] = list(row.get("evaluations") or [])
        for key in ("raw", "step", "binds", "below", "reason"):
            out.setdefault(key, None)
        return out
    return None


def _plant_soil_averaging(info, index) -> Optional[dict]:
    """System ``index``'s ``{"optimization", "final"}`` of a joint run's
    ``metadata["soil_averaging"]``: the new shape ``{"systems": [{"index", "name",
    "optimization", "final"}]}`` (each optimized system its own depths), or a result stored
    before the soil and flow batch (one shared ``{"optimization", "final"}``, the same for
    every system).  None without one."""
    if not info:
        return None
    rows = info.get("systems")
    if rows is None:
        return dict(info) if info.get("optimization") and info.get("final") else None
    for row in rows:
        if _same_index(row, index):
            used, final = row.get("optimization"), row.get("final")
            return {"optimization": used, "final": final} if used and final else None
    return None


def _plant_check_warning(warning, index, name) -> Optional[str]:
    """System ``index``'s part of a joint run's ``metadata["final_check_warning"]``: a text
    (a result stored before the soil and flow batch: one warning for the whole run), a dict
    by system index, or a list (texts starting with "{name}: ", or ``{"index", "text"}``
    entries).  None without one."""
    if not warning:
        return None
    if isinstance(warning, str):
        return warning
    if isinstance(warning, dict):
        text = warning.get(str(index), warning.get(index))
        return str(text) if text else None
    texts = []
    for item in warning:
        if isinstance(item, dict):
            if _same_index(item, index) and item.get("text"):
                texts.append(str(item["text"]))
        elif item and name and str(item).startswith(f"{name}: "):
            texts.append(str(item))
    return ui_join(" ", texts) or None


def split_multi_result(result):
    """``{plant index: {"sim", "opt", "name", "violations"}}`` of a multi-system run's result.

    "sim" is the plant's own outlet/inlet series (with the shared soil map);
    "opt" an :class:`OptimizationResult` of that plant when it was optimized;
    "violations" the limits the final design breaks: the plant's own and the hull's
    first, then those of the other plants.  A joint run is one design, so a plant
    within its own limits still shows that the run as a whole broke one (the lines
    carry the plant names).  A joint simulation checks its plants the same way; an
    optimization's entries also have "limits" (the plant's limits the run kept).  The
    "opt" of a plant has its own entries of the run's length rounding, length correction
    (:func:`_plant_correction`), soil averaging (:func:`_plant_soil_averaging`, old and new
    shape), final check warning and ``metadata["flow"]`` (its final state).
    """
    from backend.models.multi import MultiSimulationResult
    from backend.models.results import OptimizationResult

    out = {}
    if isinstance(result, MultiSimulationResult):
        # a joint simulation checks every plant's limits: the plant's own broken ones first
        checked = list((result.metadata or {}).get("violations") or [])
        for idx, name, sim in zip(result.indices, result.names, result.systems):
            own = [v for v in checked if v.get("index") in (int(idx), None)]
            mine = own + [v for v in checked if v not in own]
            out[int(idx)] = {"sim": sim, "opt": None, "name": name, "violations": mine}
        return out
    meta = getattr(result, "metadata", None) or {}
    simulation = meta.get("simulation")
    violations = list(meta.get("violations") or [])
    for d in meta.get("systems") or []:
        idx = int(d["index"])
        sim = simulation.system(idx) if simulation is not None else None
        # the plant's own broken limits (the hull, index None, belongs to every plant) first,
        # then the other plants': the joint design as a whole breaks them
        own = [v for v in violations if v.get("index") in (idx, None)]
        mine = own + [v for v in violations if v not in own]
        opt = None
        if d.get("mode") == "opt":
            opt = OptimizationResult(
                optimal_length=float(d["length"]),
                optimal_positions=np.asarray(d["positions"], dtype=float),
                success=bool(result.success),
                message=str(result.message),
                n_iterations=int(result.n_iterations),
                n_boreholes=int(d["n_boreholes"]),
                run_dir=getattr(result, "run_dir", None),  # the joint run's folder
                metadata={
                    "georef": meta.get("georef"),
                    "mode": d.get("goal"),
                    "cancelled": meta.get("cancelled"),
                    "violations": mine,
                    "index": idx,
                    "soil_constraint": meta.get("soil_constraint"),
                    # the plant's values checked against its limits (the report)
                    "final_readings": {
                        k: float(d[k])
                        for k in ("t_out_min", "t_out_max", "soil_dt")
                        if d.get(k) is not None
                    },
                    # length goal: the table rows, their pilot marks apply
                    "n_pilots": int(d.get("n_pilots") or 0) if d.get("goal") != "length" else None,
                    # the BHE names (a system design: those of its start layout, pilots first)
                    "bhe_names": list(d.get("names") or []),
                    # the limits the run kept for this plant (None: not a constraint)
                    "limits": dict(d["limits"]) if d.get("limits") else None,
                    # the joint run's convergence thresholds and how they ended it
                    "convergence_thresholds": meta.get("convergence_thresholds"),
                    "early_stop": meta.get("early_stop"),
                    # this plant's final length rounded up and corrected, its soil of the
                    # optimization and of the final state (a result stored before the soil
                    # and flow batch: the shared one), the final check's warning, and the flow
                    # of its final state (metadata["flow"] of its result)
                    "length_rounding": _plant_rounding(meta.get("length_rounding"), idx),
                    "length_correction": _plant_correction(meta.get("length_correction"), idx),
                    "soil_averaging": _plant_soil_averaging(meta.get("soil_averaging"), idx),
                    "final_check_warning": _plant_check_warning(
                        meta.get("final_check_warning"), idx, d.get("name")
                    ),
                    "flow": (getattr(sim, "metadata", None) or {}).get("flow")
                    if sim is not None
                    else None,
                },
            )
            correction = opt.metadata["length_correction"]
            if correction is not None and correction.get("raw") is None:
                # the optimizer's own length: before rounding, else the corrected-from length
                rounding = opt.metadata["length_rounding"]
                correction["raw"] = rounding["raw"] if rounding else correction.get("from")
        out[idx] = {
            "sim": sim,
            "opt": opt,
            "name": d.get("name"),
            "violations": mine,
            "limits": dict(d["limits"]) if d.get("limits") else None,
        }
    return out
