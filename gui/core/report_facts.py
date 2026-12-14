# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The facts of the report (batch T2): every number of both documents, computed once.

:func:`collect` reads the project, the reported system's inputs and the run the report
recommends (the current results or a scenario's stored run) and returns a dict of plain
values (ready to be written; None when not known).  :mod:`gui.core.report_document` writes
the "Bericht" and the "Kurzbericht" from the same facts, so both state the same numbers
(the project partner: one data and calculation basis).

Batch T3: the texts of the facts are in the report's language (:mod:`gui.core.report_lang`,
pairs ``T("Deutsch", "English")``; :func:`de` is ``report_lang.num``).  The keys ending in
``_de`` keep their names; their values are in the report's language.  A joint run is
reported for the BHE systems the user chose: :func:`run_view` gives one system's view of a
run (its results as the run's flat keys), :func:`collect_report` the facts of every
reported system (:class:`ReportSystem`) and a row of key data for every other system of
the project (a neighbouring system of the joint run, or one calculated on its own).  The
variant table reads each variant through :func:`run_view`, so a scenario's row shows the
reported system's numbers (not the first optimized system's), and a variant without that
system is left out.  The state of an optimization is a text of the report's language
(:func:`gui.core.report_lang.opt_state_text`), never the stored key.

Nothing here changes a calculation: it reads ``gui_adapter`` (limits, flow information,
positions), ``geo`` / ``crs`` (location, distances), ``demand_model.summary`` (loads),
``pipe_spacing`` (the pipe distance and its definition), ``basemap`` (the run frame),
``run_cache`` (stored variants), ``groundwater`` (the Darcy velocity as entered) and
``run_log.environment`` (software versions).

Batch P1: the facts name where the fluid limits apply (``"reference"``, the run's
``metadata["limits"]["fluid_reference"]``, else the system's choice; the result's fluid
temperatures are those at that point), the run's free-cooling check
(``loads["free_cooling"]``), the groundwater direction as an azimuth
(``ground["gw_azimuth"]``, ``gui.core.flow_direction``), k_f and i as entered, the layers marked as
water-bearing, and the systems' own names (``report_lang.system_name(index, project)``).
Every key is read with a default: a project or run without it gives the report of before.
"""

from __future__ import annotations

import datetime as _dt
import logging
import math
from typing import NamedTuple, Optional

import numpy as np

from gui.core import crs, demand_model, flow_direction, geo, groundwater, gui_adapter
from gui.core import monthly_table, pipe_spacing, plots
from gui.core import project as project_mod
from gui.core import report_builder as rb
from gui.core import report_lang, run_cache, system_colors
from gui.core.report_lang import T

_log = logging.getLogger(__name__)

#: the name of the current results in the variant table (German; English:
#: :data:`CURRENT_NAME_EN`)
CURRENT_NAME = "Aktuelle Ergebnisse"
CURRENT_NAME_EN = "Current results"
#: at most this many stored variant runs are read (their flow regime, the geometry)
MAX_DECODED = 6
#: the computation models in the report's words
MODEL_DE = {
    "coupled1d": "gekoppeltes 1D-Modell (tiefenabhängige Last, ein Profil für alle Sonden)",
    "coupled2d": "gekoppeltes 2D-Modell (tiefen- und sondenabhängige Last)",
    "uniform": "gleichmäßige Wärmestromdichte (früheres Modell, zum Vergleich)",
}
MODEL_EN = {
    "coupled1d": "coupled 1D model (depth-dependent load, one profile for all BHEs)",
    "coupled2d": "coupled 2D model (load depending on the depth and the BHE)",
    "uniform": "uniform heat flux density (earlier model, for comparison)",
}
MODEL_SHORT_DE = {
    "coupled1d": "Coupled 1D",
    "coupled2d": "Coupled 2D",
    "uniform": "gleichmäßige Wärmestromdichte",
}
MODEL_SHORT_EN = {
    "coupled1d": "Coupled 1D",
    "coupled2d": "Coupled 2D",
    "uniform": "uniform heat flux density",
}
RESOLUTION_DE = {1: "Stundenwerte", 24: "Tageswerte", 730: "Monatswerte"}
RESOLUTION_EN = {1: "hourly values", 24: "daily values", 730: "monthly values"}
LAMINAR_RE = 2300.0
#: the BHE window's field of the pipe distance (``ews["ews"]``)
PIPE_FIELD = "Mittenabstand U-Rohr"


class ReportSystem(NamedTuple):
    """A BHE system the report covers in full: its number, its inputs as the run read
    them (``states``) and its operating years (None: not known; the load profile is read
    for them, as in the run)."""

    index: int
    states: dict
    years: Optional[int] = None


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------
#: ``value`` in the report's language: the decimal sign of the active language (a comma
#: in German, a point in English), ``digits`` decimals (None: as short as ``:g``), the
#: ``unit`` after a space; "–" for None or a value that is not finite; a small value (a
#: groundwater velocity) as "1·10⁻⁷" (:func:`gui.core.report_lang.num`)
de = report_lang.num


def _f(value):
    return rb._f(value)  # pylint: disable=protected-access


def _finite(value):
    number = _f(value)
    return number if number is not None and math.isfinite(number) else None


def _date_de(iso) -> str | None:
    """An ISO date or time as a date of the report's language ("TT.MM.JJJJ" /
    "YYYY-MM-DD"; None when not readable)."""
    if not iso:
        return None
    return report_lang.date(str(iso)[:10])


def _month_year(t_years, start=0) -> str:
    """The operating year and month of a time ``t_years`` of a series (each value at the
    end of its step), e.g. "Februar, Jahr 3" / "February, year 3" (batch P3, S087: the
    month first, as the other times of the report)."""
    t = float(t_years) - float(start)
    year = max(1, int(math.ceil(t - 1e-9)))
    month = int(min(11, max(0, math.floor((t - (year - 1)) * 12.0 - 1e-6))))
    name = report_lang.month(month + 1)
    return T(f"{name}, Jahr {year}", f"{name}, year {year}")


def _index(value):
    """``value`` as a system number (None when it is none)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# the parts of the facts
# ---------------------------------------------------------------------------
def planned_limits(states, sim=None, opt=None) -> dict:
    """The limits the shown run was judged with; before a run those it would use (as the
    report did before T2)."""
    limits = gui_adapter.run_limits(sim, opt)
    if limits is not None:
        return limits
    states = states or {}
    role = "opt" if opt is not None or (states.get("options") or {}).get("optimierung") else "sim"
    planned = gui_adapter.plant_limits(states, role)
    area = (
        gui_adapter.optimization_soil_area(states)
        if role == "opt"
        else gui_adapter.simulation_limit_context(states)["area"]
    )
    soil = planned["soil"] and area == "ok"
    out = {
        "t_min": planned["t_min"],
        "t_max": planned["t_max"],
        "dt_max": planned["dt_max"] if soil else None,
    }
    # batch P1 (OW-01): where they would apply, only when not at the outlet (as a run's
    # metadata["limits"] has it)
    reference = planned.get("reference") or "outlet"
    if reference != "outlet":
        out["fluid_reference"] = reference
    return out


def fluid_reference_of(states, sim=None, opt=None) -> str:
    """Where the fluid limits of the reported result apply (batch P1, OW-01): the run's
    (``metadata["limits"]["fluid_reference"]``, ``report_builder._result_reference``),
    else, before a run, the system's choice (``gui_adapter.fluid_limits_entry``); "outlet"
    for a project or run without it."""
    if sim is not None or opt is not None:
        return rb._result_reference(sim, opt)  # pylint: disable=protected-access
    return report_lang.fluid_reference_of(gui_adapter.fluid_limits_entry(states)["reference"])


def _meta(project) -> dict:
    meta = (project or {}).get("meta") or {}
    lat, lon = _finite(meta.get("lat")), _finite(meta.get("lon"))
    out = {
        "name": str(meta.get("name") or "").strip() or None,
        "customer": str(meta.get("customer") or "").strip() or None,
        "address": str(meta.get("address") or "").strip() or None,
        "number": str(meta.get("project_number") or "").strip() or None,
        "lat": lat,
        "lon": lon,
        "location": None,
        "crs": None,
        "epsg": None,
        "east": None,
        "north": None,
    }
    if lat is None or lon is None:
        return out
    out["location"] = geo.format_latlon(lat, lon)
    try:
        epsg = crs.suggested_epsg(lon)
        east, north = crs.from_lonlat([[lon, lat]], epsg)[0]
        out.update(epsg=epsg, crs=crs.describe(epsg), east=float(east), north=float(north))
    except Exception:  # pragma: no cover - a CRS the library cannot build
        _log.warning("the project coordinates could not be projected", exc_info=True)
    return out


def _used_parameters(states) -> dict:
    """The flat SI parameters a run of ``states`` uses (the form's values, else the
    template's); {} when they cannot be made."""
    try:
        from backend.adapters import params_builder

        params, _notes = gui_adapter.parameters_from_state(states)
        return dict(params_builder.flatten_parameters(params))
    except Exception:
        _log.warning("the parameters of the report could not be made", exc_info=True)
        return {}


def _source(name, value_text) -> str:
    """Where a BHE window value comes from: the library entry, the project, the template."""
    if value_text is None or not str(value_text).strip():
        return T("Standardwert (Vorlage)", "default value (template)")
    if str(name or "").strip():
        return T(f"Bibliothek: {name}", f"library: {name}")
    return T("Projektangabe", "project input")


def _bhe(states, used) -> dict:
    """The BHE, its grout and its fluid as the run uses them."""
    ews = (states or {}).get("ews") or {}
    geom = ews.get("ews") or {}
    grout = ews.get("grout") or {}
    fluid = ews.get("fluid") or {}
    type_name = str(ews.get("ews_type_name") or "").strip()
    bhe_type = gui_adapter.bhe_type_from_name(type_name)
    lang = report_lang.code()

    def mm(field, key):
        value = _finite(geom.get(field))
        if value is None and used.get(key) is not None:
            value = float(used[key]) * 1000.0
        return value

    value_text = geom.get(PIPE_FIELD)
    definition = pipe_spacing.definition_of(ews, bhe_type)
    pipe = pipe_spacing.describe(value_text, definition, lang=lang)
    value_used, definition_used = _finite(value_text), definition
    if pipe is None and used.get("pipe_distance") is not None:
        # a blank value: the template's, which has the legacy meaning of the type
        value_used = float(used["pipe_distance"]) * 1000.0
        definition_used = pipe_spacing.LEGACY[bhe_type]
        pipe = pipe_spacing.describe(value_used, definition_used, lang=lang)
        if pipe:
            pipe += T(" (Vorlage)", " (template)")
    grout_lambda = _finite(grout.get("Wärmeleitfähigkeit"))
    if grout_lambda is None:
        grout_lambda = _finite(used.get("conductivity_grout"))
    grout_cv = None
    cap, den = _finite(grout.get("Wärmekapazität")), _finite(grout.get("Dichte"))
    if cap is not None and den is not None:
        grout_cv = cap * den / 1e6
    elif used.get("volumetric_heat_capacity_grout") is not None:
        grout_cv = float(used["volumetric_heat_capacity_grout"]) / 1e6
    rho = _finite(fluid.get("Dichte")) or _finite(used.get("density_fluid"))
    freezing = _finite(fluid.get(gui_adapter.FREEZING_POINT_FIELD))
    layout = "1U" if bhe_type == "1U" else "2U-" + gui_adapter.flow_configuration_2U(ews)
    if bhe_type == "1U":
        flow_config = None
    elif gui_adapter.flow_configuration_2U(ews) == "diagonal":
        flow_config = T("diagonal", "diagonal")
    else:
        flow_config = T("nebeneinander", "side by side")
    return {
        "type_name": type_name or None,
        "type": bhe_type,
        "type_de": T("Einfach-U", "single-U") if bhe_type == "1U" else T("Doppel-U", "double-U"),
        "layout": layout,
        "flow_config_de": flow_config,
        "d_a_mm": mm("Außendurchmesser", "outer_diameter_pipe_in"),
        "s_mm": mm("Wandstärke", "pipe_wall_thickness_in"),
        "pipe_lambda": _finite(geom.get("Wärmeleitfähigkeit"))
        or _finite(used.get("thermal_conductivity_walls_in")),
        "d_b_mm": mm("Bohrlochdurchmesser", "borehole_diameter"),
        "pipe_value": _finite(value_text),
        "pipe_definition": definition,
        "pipe_value_used": value_used,
        "pipe_definition_used": definition_used,
        "pipe": pipe,
        "grout_name": str(ews.get("grout_name") or "").strip() or None,
        "grout_lambda": grout_lambda,
        "grout_cv": grout_cv,
        "fluid_name": str(ews.get("fluid_name") or "").strip() or None,
        "fluid_lambda": _finite(fluid.get("Wärmeleitfähigkeit"))
        or _finite(used.get("thermal_conductivity_fluid")),
        "fluid_cp": _finite(fluid.get("Wärmekapazität"))
        or _finite(used.get("specific_heat_capacity_fluid")),
        "fluid_rho": rho,
        "freezing": freezing,
        "geometry_valid": ews.get("geometry_valid"),
        "sources": {
            "bhe": _source(type_name, geom.get("Außendurchmesser")),
            "grout": _source(ews.get("grout_name"), grout.get("Wärmeleitfähigkeit")),
            "fluid": _source(ews.get("fluid_name"), fluid.get("Dichte")),
        },
    }


def _regime(re):
    return None if re is None else ("laminar" if re < LAMINAR_RE else "turbulent")


def regime_text(flow) -> str | None:
    """The flow regime of :func:`_flow` ``flow`` with its Reynolds number per pipe, in the
    report's language: "turbulent (Re 3650)" at the design flow; a variable flow with its
    lowest flow when the pump runs (``re_min``) too, "laminar beim Mindestvolumenstrom (Re
    1095), turbulent bei Auslegung (Re 3650)", or "turbulent (Re 2650 beim
    Mindestvolumenstrom, 4100 bei Auslegung)" when both are the same; None when not
    known."""
    if flow["regime"] is None:
        return None
    if flow.get("regime_min") is None:
        return f"{flow['regime']} (Re {de(flow['re'], 0)})"
    low, high = de(flow["re_min"], 0), de(flow["re"], 0)
    if flow["regime_min"] == flow["regime"]:
        return T(
            f"{flow['regime']} (Re {low} beim Mindestvolumenstrom, {high} bei Auslegung)",
            f"{flow['regime']} (Re {low} at the minimum flow rate, {high} at the design flow "
            "rate)",
        )
    return T(
        f"{flow['regime_min']} beim Mindestvolumenstrom (Re {low}), {flow['regime']} bei "
        f"Auslegung (Re {high})",
        f"{flow['regime_min']} at the minimum flow rate (Re {low}), {flow['regime']} at the "
        f"design flow rate (Re {high})",
    )


def _flow(result, states, n_bhe, rho) -> dict:
    """The flow of the run (``gui_adapter.result_flow_info``), else as entered.  ``re`` /
    ``regime``: at the design flow; ``re_min`` / ``regime_min``: a variable flow's at its
    lowest flow when the pump runs (None otherwise; ``flow_control.flow_info``);
    ``regime_de``: both in words (:func:`regime_text`)."""
    info = gui_adapter.result_flow_info(result) or {}
    variable = info.get("mode") == "variable"
    out = {
        "mode": info.get("mode"),
        "per_kg_s": None,
        "total_kg_s": None,
        "per_m3h": None,
        "total_m3h": None,
        "min_kg_s": None,
        "min_m3h": None,
        "min_total_m3h": None,
        "re": _finite(info.get("re_design")),
        "regime": None,
        "re_min": _finite(info.get("re_min")) if variable else None,
        "regime_min": None,
        "regime_de": None,
        "rb": _finite(info.get("rb_design")),
        "spread_heat_k": None,
        "spread_cool_k": None,
        "entered": rb._flow_text((states or {}).get("ews")),  # pylint: disable=protected-access
    }
    n = max(1, int(n_bhe or 1))

    def m3h(kg_s):
        return None if kg_s is None or not rho else kg_s * 3600.0 / rho

    per = _finite(info.get("per_borehole_kg_s"))
    if per is not None:
        out["per_kg_s"] = per
        out["total_kg_s"] = _finite(info.get("design_kg_s")) or per * n
        minimum = per
        if info.get("mode") == "variable":
            total_min = _finite(info.get("min_kg_s"))
            minimum = total_min / n if total_min is not None else per
        out["min_kg_s"] = minimum
    else:
        thermo = ((states or {}).get("ews") or {}).get("thermo") or {}
        volume = _finite(thermo.get("volumenstrom"))
        option = str(thermo.get("flow_option") or "pro_sonde")
        if volume is not None and option != "fest_spreizung" and rho:
            per_m3h = volume / n if option == "pro_anlage" else volume
            out["per_kg_s"] = per_m3h * rho / 3600.0
            out["total_kg_s"] = out["per_kg_s"] * n
            out["min_kg_s"] = out["per_kg_s"]
    out["per_m3h"] = m3h(out["per_kg_s"])
    out["total_m3h"] = m3h(out["total_kg_s"])
    out["min_m3h"] = m3h(out["min_kg_s"])
    out["min_total_m3h"] = None if out["min_m3h"] is None else out["min_m3h"] * n
    out["regime"] = _regime(out["re"])
    out["regime_min"] = _regime(out["re_min"]) if out["regime"] is not None else None
    out["regime_de"] = regime_text(out)
    for key in ("heat", "cool"):
        value = _finite(info.get(f"spread_at_{key}_peak_k"))
        if value is None:
            value = _finite(info.get(f"spread_{key}_k"))
        out[f"spread_{key}_k"] = value
    # pylint: disable-next=protected-access
    out["laminar_text"] = rb._laminar_text(result) if result is not None else ""
    return out


def _frame_of(sim, opt):
    """``(positions, georef, source)`` of the run's result in its frame (None, None, None
    without one)."""
    if sim is not None:
        return (
            np.asarray(sim.positions, dtype=float).reshape(-1, 2),
            (getattr(sim, "metadata", None) or {}).get("georef"),
            "result",
        )
    if opt is not None and getattr(opt, "optimal_positions", None) is not None:
        return (
            np.asarray(opt.optimal_positions, dtype=float).reshape(-1, 2),
            (getattr(opt, "metadata", None) or {}).get("georef"),
            "result",
        )
    return None, None, None


def _table_rows(states) -> list:
    """``[(name, lat, lon)]`` of the System configuration's BHE table."""
    out = []
    for row in ((states or {}).get("config") or {}).get("table_data") or []:
        try:
            lat = float(str(row[1]).replace(",", "."))
            lon = float(str(row[2]).replace(",", "."))
        except (TypeError, ValueError, IndexError):
            continue
        out.append((str(row[0]), lat, lon))
    return out


def _positions(states, sim, opt, array_index, epsg) -> dict:
    """The BHEs of the recommended variant: names, run-frame x/y, lat/lon, E/N, depth; the
    area in the same frame and its size."""
    from gui.core import basemap

    xy, georef, source = _frame_of(sim, opt)
    table = _table_rows(states)
    names = None
    if xy is None:
        try:
            # pylint: disable-next=protected-access
            xy, _note, georef = gui_adapter._positions_frame(states, array_index)
        except Exception:
            xy, georef = None, None
        source = "table" if xy is not None else None
        if xy is not None:
            names = [name for name, _lat, _lon in table][: len(xy)]
    out = {"names": [], "xy": np.zeros((0, 2)), "lonlat": np.zeros((0, 2)), "en": None,
           "georef": georef, "source": source, "rings": [], "area_m2": None,
           "from_table": False}
    if xy is None or not len(xy):
        return out
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    if names is None:
        names = [f"EWS-{i + 1}" for i in range(len(xy))]
        if table and len(table) == len(xy):
            try:
                t_xy = basemap.lonlat_to_metric([[lon, lat] for _n, lat, lon in table], georef)
                dist = np.hypot(*(xy[:, None, :] - t_xy[None, :, :]).transpose(2, 0, 1))
                nearest = dist.argmin(axis=1)
                if dist[np.arange(len(xy)), nearest].max() < 0.01 and len(set(nearest)) == len(xy):
                    names = [table[k][0] for k in nearest]
                    out["from_table"] = True
            except Exception:
                _log.warning("the BHE names of the table could not be matched", exc_info=True)
    else:
        out["from_table"] = True
    try:
        lonlat = np.asarray(gui_adapter.metric_to_lonlat(xy, georef), dtype=float).reshape(-1, 2)
    except Exception:
        lonlat = np.full((len(xy), 2), np.nan)
    en = None
    if epsg is not None and np.all(np.isfinite(lonlat)):
        try:
            en = crs.from_lonlat(lonlat, epsg)
        except Exception:
            en = None
    rings, area = [], None
    try:
        rings = basemap.area_rings_in_frame(states, georef)
        area = _area_m2(states, georef)
    except Exception:
        _log.warning("the area could not be placed in the run frame", exc_info=True)
    out.update(names=names, xy=xy, lonlat=lonlat, en=en, rings=rings, area_m2=area)
    return out


def _area_m2(states, georef):
    """The size of the available area [m²] (every part, holes taken out)."""
    from shapely.geometry import Polygon

    from gui.core import basemap

    total = 0.0
    found = False
    for part in geo.area_parts((states or {}).get("config")) or []:
        rings = []
        for ring in part or []:
            try:
                lonlat = [[float(p[1]), float(p[0])] for p in ring]
            except (TypeError, ValueError, IndexError):
                continue
            if len(lonlat) >= 3:
                rings.append(basemap.lonlat_to_metric(lonlat, georef))
        if not rings:
            continue
        try:
            total += Polygon(rings[0], [r for r in rings[1:]]).area
            found = True
        except Exception:
            continue
    return total if found else None


#: the German names of the load templates supplied with the program (the report's language,
#: not the app's; as gui/core/template_names.py in the German app; batch P3, S087)
_TEMPLATE_NAMES_DE = {
    "residential building": "Wohngebäude",
    "office building": "Bürogebäude",
    "school": "Schule",
}


def _template_name(name):
    """A supplied load template's name in the report's language (an own name as stored)."""
    if not name:
        return name
    return T(_TEMPLATE_NAMES_DE.get(str(name).strip().casefold(), name), name)


def _loads(states, years) -> dict:
    demand = (states or {}).get("demand") or {}
    lang = report_lang.code()
    try:
        summary = demand_model.summary(demand, years)
    except Exception:
        _log.warning("the demand summary of the report could not be made", exc_info=True)
        summary = None
    record = demand.get(demand_model.IMPORT_KEY)
    record = record if isinstance(record, dict) else {}
    origin = summary.origin if summary is not None else "none"
    name = summary.source_name if summary is not None else None
    date = _date_de(record.get("date"))
    if origin == "file":
        origin_de = T("Datei", "file") + (f" {report_lang.quote(name)}" if name else "")
    elif origin == "template":
        name = _template_name(name)
        origin_de = T("Vorlage", "template") + (f" {report_lang.quote(name)}" if name else "")
    else:
        origin_de = {
            "table": T("Monatstabelle, eingegebene Werte", "monthly table, values as entered"),
            "saved": T("gespeichertes Lastprofil", "saved load profile"),
            "none": T("kein Lastprofil", "no load profile"),
        }.get(origin, origin)
    if date and origin in ("file", "template"):
        origin_de += T(f", übernommen am {date}", f", imported on {date}")
    kind = summary.kind if summary is not None else demand_model.kind_of(demand)
    resolutions = T(RESOLUTION_DE, RESOLUTION_EN)
    return {
        "summary": summary,
        "demand": demand,
        "kind": kind,
        "kind_de": (T("Gebäudelast", "building load") if kind == demand_model.KIND_BUILDING
                    else T("Erdlast", "ground load")),
        "origin": origin,
        "origin_de": origin_de,
        "date": date,
        "resolution_de": resolutions.get(summary.hours_per_value) if summary else None,
        "conversion_de": demand_model.conversion_text(demand, lang=lang) or None,
        "cooling_de": demand_model.cooling_text(demand, lang=lang) or None,
        # pylint: disable-next=protected-access
        "dhw_de": rb._dhw_text(demand, years) if demand else None,
        # batch P1 (V-10): no free-cooling temperature without cooling
        "free_cooling_limit": None if _no_cooling(demand) else _finite(
            demand.get("limit_temperature")),
        # batch P1 (V-05a): what a heating peak of the monthly table means (None: no
        # heating peak or no hot water)
        "heat_peak_dhw": _heat_peak_dhw(demand),
        # the run's free-cooling check (collect: metadata["free_cooling"])
        "free_cooling": None,
    }


def _no_cooling(demand) -> bool:
    """A building load without cooling: the cooling type "No cooling", or load data without
    cooling (batch P1, V-10a / V-10b; ``demand_model.no_cooling_in_data``)."""
    demand = demand or {}
    if demand_model.kind_of(demand) != demand_model.KIND_BUILDING:
        return False
    if demand.get(demand_model.COOLING_MODE_KEY) == demand_model.NO_COOLING:
        return True
    try:
        return bool(demand_model.no_cooling_in_data(demand))
    except Exception:  # pylint: disable=broad-exception-caught  # a text must never break
        return False


def _heat_peak_dhw(demand):
    """What the heating peaks of the monthly table mean while hot water is on (batch P1,
    V-05): "included" (the heat pump's capacity including the hot water,
    ``peak_dhw_included``), "added" (the building's heating load, the hot water added);
    None without hot water or without a heating peak."""
    demand = demand or {}
    try:
        if not demand_model.dhw_on(demand) or not monthly_table.used_peaks(demand)["heat"]:
            return None
    except Exception:  # pylint: disable=broad-exception-caught  # unreadable peaks: no text
        return None
    return "included" if demand_model.peak_dhw_included(demand) else "added"


def free_cooling_of(sim, opt=None):
    """The run's free-cooling check (batch P1, V-23): ``metadata["free_cooling"]`` of the
    simulation or of the optimization (``{"limit_c", "share_covered", "hours_above",
    "max_outlet_in_cooling", "mode", "share_entered"}``), None without one."""
    for item in (sim, opt):
        found = (getattr(item, "metadata", None) or {}).get("free_cooling")
        if isinstance(found, dict):
            return found
    return None


def free_cooling_share(found):
    """The share of the cooling energy that free cooling covered [%] of a free-cooling check
    (``share_covered`` is stored as a fraction 0 ... 1, ``simulation_service``
    ``free_cooling_entry``; None without cooling)."""
    share = _finite((found or {}).get("share_covered"))
    return None if share is None else 100.0 * share


def _ground(states, sim, opt, rb_value) -> dict:
    sub = (states or {}).get("subsurface") or {}
    depth, depth_rows = rb._soil_depth_rows(states, sim, opt)  # pylint: disable=protected-access
    layers = []
    top = 0.0
    try:
        resolved = gui_adapter.resolve_layers(sub.get("layers") or [])
    except Exception:
        resolved = []
    gw_flags = sub.get("layer_gw") or []
    for layer in resolved:
        layers.append({
            "top": float(layer.top) if layer.top is not None else top,
            "bottom": float(layer.bottom),
            "material": layer.material or "–",
            "lam": layer.lam,
            "cv": layer.cv,
            "lam_from": layer.lam_from,
            "cv_from": layer.cv_from,
            "gw": bool(layer.row < len(gw_flags) and gw_flags[layer.row]),
        })
        top = float(layer.bottom)
    average = None
    meta = getattr(sim, "metadata", None) or {}
    if meta.get("soil_average") and meta["soil_average"].get("conductivity") is not None:
        average = meta["soil_average"]
    lam = cv = alpha = None
    if average is not None:
        lam = _finite(average.get("conductivity"))
        cv = _finite(average.get("heat_capacity"))
        alpha = _finite(average.get("diffusivity"))
        depth = _finite(average.get("depth")) or depth
    else:
        eff = gui_adapter.effective_soil_properties(sub.get("layers") or [], max_depth=depth)
        if eff:
            lam, alpha, cv = eff
    t0, q = _finite(sub.get("t0")), _finite(sub.get("qgeo"))
    library = any(layer["lam_from"] != "project" or layer["cv_from"] != "project"
                  for layer in layers)
    profile = None
    if t0 is not None and layers:
        bottom = max(layers[-1]["bottom"], depth or 0.0)
        depths, temps = [0.0], [t0]
        temp = t0
        if q:
            # pylint: disable-next=protected-access
            rows = gui_adapter._geothermal_rows(sub)
            if rows:
                last = 0.0
                for row_bottom, gradient in rows:
                    temp += float(gradient) * (float(row_bottom) - last)
                    depths.append(float(row_bottom))
                    temps.append(temp)
                    last = float(row_bottom)
                if bottom > last:
                    temp += float(rows[-1][1]) * (bottom - last)
                    depths.append(bottom)
                    temps.append(temp)
            elif lam:
                depths.append(bottom)
                temps.append(t0 + q / lam * bottom)
        if len(depths) == 1:
            depths.append(bottom)
            temps.append(t0)
        profile = (depths, temps)
    tlog = []
    for row in sub.get("tlog") or []:
        try:
            z = float(str(row[0]).replace(",", "."))
            tlog.append((z, float(str(row[1]).replace(",", "."))))
        except (TypeError, ValueError, IndexError):
            continue
    gw_on = bool(sub.get("gw_enabled"))
    velocity = _finite(sub.get("adv_velocity")) if gw_on else None
    # the Darcy velocity q as entered (the Subsurface window filled v from it; typing v
    # clears it, so a stored q always made the stored v)
    darcy = groundwater.darcy_of(sub) if gw_on else None
    factor = None
    if velocity is not None and darcy is not None and darcy != 0.0:
        factor = velocity / darcy
    direction = _finite(sub.get("adv_direction_deg")) if gw_on else None
    # batch P1 (PE-08 / V-24): the direction as an azimuth (0° = north, clockwise; stored:
    # 0° = east, counter-clockwise), with its compass point in the report's language
    azimuth = None if direction is None else flow_direction.azimuth_of_math(direction)
    # batch P2 (decision 6): groundwater acts only in the aquifer layers (v_eff = v · h_aq / L)
    scope = _groundwater_scope(sub, meta.get("soil_average") if sim is not None else None,
                               depth, sim is not None) if gw_on else {}
    project_input = T("Projektangabe", "project input")
    return {
        "t0": t0,
        "qgeo": q,
        "lam": lam,
        "cv_mj": None if cv is None else cv / 1e6,
        "alpha": alpha,
        "depth": depth,
        "depth_rows": depth_rows,
        "layers": layers,
        "rb": rb_value,
        "gradients": rb._layer_gradients(sub),  # pylint: disable=protected-access
        "gw_on": gw_on,
        "gw_velocity": velocity,
        "gw_direction": direction,
        "gw_azimuth": azimuth,
        "gw_compass": (None if azimuth is None
                       else flow_direction.compass(azimuth, report_lang.code())),
        "gw_darcy": darcy,
        "gw_factor": factor,
        # batch P1 (V-25): k_f and i as entered (information; q = k_f · i)
        "gw_kf": _finite(sub.get(groundwater.KF_KEY)) if gw_on else None,
        "gw_gradient": _finite(sub.get(groundwater.GRADIENT_KEY)) if gw_on else None,
        # batch P2: the metres marked as aquifer down to the averaging depth (the inputs; None
        # while v acts on the whole length) and what the calculation used (_groundwater_scope)
        "gw_marked_m": scope.get("marked"),
        "gw_scope": scope.get("scope"),
        "gw_effective": scope.get("effective"),
        "gw_aquifer_m": scope.get("aquifer"),
        "gw_aquifer_depth": scope.get("depth"),
        "gw_joint": bool(scope.get("joint")),
        "gw_now": scope.get("now"),
        "profile": profile,
        "tlog": tlog,
        "tlog_file": sub.get("tlog_path") or None,
        "extension": gui_adapter.deepest_layer_extension(sub.get("layers") or [], depth),
        "sources": {
            "t0": project_input if t0 is not None else None,
            "qgeo": project_input if q is not None else None,
            "lam": T("berechnet (Schichtmittel", "calculated (layer mean")
            + (T(", λ aus der Bibliothek)", ", λ from the library)") if library else ")"),
            "cv": T("berechnet (Schichtmittel", "calculated (layer mean")
            + (T(", cᵥ aus der Bibliothek)", ", cᵥ from the library)") if library else ")"),
            "rb": T("berechnet (Rechenkern)", "calculated (computation core)"),
            "gw": project_input,
        },
    }


def _groundwater_scope(sub, average, depth, has_result) -> dict:
    """How the calculation applies the groundwater flow (batch P2, decision 6), for the
    report: ``{"scope", "marked", "effective", "aquifer", "depth", "joint", "now"}``.

    ``scope``: "aquifer" (v_eff = v · h_aq / L < v: the result's ``soil_average`` has
    ``gw_effective``, or without a result the inputs give it, ``gui_adapter.
    groundwater_record``), "whole" (v over the whole length: every result stored before batch
    P2, and every ground whose layers are all marked down to the depth) or "blocked" (no
    result, no layer marked: the calculation is blocked).  ``effective`` [m/s], ``aquifer`` /
    ``depth`` [m] and ``joint`` (one velocity for all systems of a joint run) belong to
    "aquifer"; ``now``: the inputs' record when a stored result used v over the whole length
    but a new calculation would use v_eff < v; ``marked``: the inputs' aquifer metres down
    to ``depth`` (None while v acts on the whole length)."""
    record = gui_adapter.groundwater_record(sub, depth) if depth else None
    out = {"scope": "whole", "marked": None if record is None else record["gw_aquifer"]}
    used = average if isinstance(average, dict) and "gw_effective" in average else None
    if not has_result:
        if gui_adapter.aquifer_blocked(sub):
            out["scope"] = "blocked"
            return out
        used = record
    if used is not None:
        velocity = _finite(used.get("gw_velocity"))
        effective = _finite(used.get("gw_effective"))
        if effective is not None and effective != velocity:
            out.update(scope="aquifer", effective=effective,
                       aquifer=_finite(used.get("gw_aquifer")),
                       depth=_finite(used.get("gw_depth")) or depth,
                       joint=bool(used.get("gw_joint")))
        return out
    share = gui_adapter.record_share(record)
    if has_result and share is not None and share < 1.0 and not gui_adapter.aquifer_blocked(sub):
        out["now"] = record
    return out


def _heat_pump(states):
    state = (states or {}).get("wp")
    if not isinstance(state, dict) or not state.get("saved"):
        return None
    tech = state.get("tech") or {}
    hyd = state.get("hyd") or {}
    econ = state.get("econ") or {}
    modulating = state.get("pump_mode") == "modulating"
    return {
        "type": str(state.get("hp_type_name") or "").strip() or None,
        "cooling_kw": _finite(tech.get("Kälteleistung")),
        "flow_max": _finite(tech.get("Sole-Durchfluss max.")),
        "flow_opt": _finite(tech.get("Sole-Durchfluss opt.")),
        "scop": _finite(tech.get("SCOP")),
        "seer": _finite(tech.get("SEER")),
        "head_kpa": _finite(hyd.get("Restförderhöhe der Sole-Umwälzpumpe")),
        "compressor_kw": _finite(econ.get("Leistungsaufnahme Verdichter")),
        "full_load_hours": _finite(econ.get("Vollbenutzungsstunden")),
        "pump_mode_de": T("modulierend", "modulating") if modulating else T("fest", "fixed"),
    }


def _model_key(states, sim, opt) -> str:
    for result in (sim, opt):
        core = str((getattr(result, "metadata", None) or {}).get("core") or "")
        if core:
            return core.split()[-1]
    states = states or {}
    optimized = (states.get("options") or {}).get("optimierung")
    form = (states.get("optimization") if optimized else states.get("simparams")) or {}
    return str(form.get("model") or "coupled1d")


def _method(states, sim, opt, limits, years) -> dict:
    states = states or {}
    meta = getattr(sim if sim is not None else opt, "metadata", None) or {}
    step = meta.get("time_step") or {}
    optimized = opt is not None or bool((states.get("options") or {}).get("optimierung"))
    form = states.get("optimization") or {}
    model = _model_key(states, sim, opt)
    simparams = states.get("simparams") or {}
    plant = gui_adapter.plant_limits(states, "opt" if optimized else "sim")
    goal = str(form.get("goal") or "").strip()
    return {
        "model": model,
        "model_de": T(MODEL_DE, MODEL_EN).get(model, model),
        "model_short": T(MODEL_SHORT_DE, MODEL_SHORT_EN).get(model, model),
        "step_h": _finite(step.get("step_h")),
        "profile_h": _finite(step.get("profile_h")),
        "years": int(sim.years) if sim is not None else years,
        "optimized": optimized,
        "goal": report_lang.goal_text(goal) if goal else None,
        "l_min": _finite(form.get("l_min")),
        "l_max": _finite(form.get("l_max")),
        "maxiter": _finite(form.get("maxiter")),
        # pylint: disable-next=protected-access
        "thresholds": rb._opt_thresholds(opt) if opt is not None else None,
        "map": bool(simparams.get("compute_soil_field", True)),
        "map_pad": _finite(simparams.get("plot_pad")),
        "limits": limits,
        "limit_sources": plant.get("source") or {},
        "d_min": plant.get("d_min"),
        "boundary_distance": plant.get("boundary_distance"),
        "boundary_source": (plant.get("source") or {}).get("d_neigh"),
        # pylint: disable-next=protected-access
        "soil_depth_text": rb._soil_depth_text(states, "opt" if optimized else "sim"),
    }


def _series_trend(sim, ref="outlet"):
    """``[(year, min, max)]`` of the fluid temperature the limits apply to (the outlet;
    batch P1: ``ref`` "inlet" / "mean") per operating year (the system's own years)."""
    if sim is None:
        return []
    series = plots.fluid_series(sim)
    t = np.asarray(series.get("t", []), dtype=float)
    out = np.asarray(series.get(report_lang.fluid_reference_of(ref), []), dtype=float)
    if t.size != out.size or not t.size:
        return []
    valid = np.isfinite(out)
    if not valid.any():
        return []
    start = math.floor(float(t[valid][0]) - 1e-6)
    rows = []
    year = 1
    while True:
        lo, hi = start + year - 1, start + year
        mask = valid & (t > lo + 1e-9) & (t <= hi + 1e-9)
        if not mask.any():
            if lo >= float(t[valid][-1]):
                break
            year += 1
            continue
        rows.append((year, float(out[mask].min()), float(out[mask].max())))
        year += 1
        if year > 500:
            break
    return rows


def _critical(sim, ref="outlet") -> dict:
    """When the extremes of the fluid temperature the limits apply to (the outlet; batch P1:
    ``ref`` "inlet" / "mean") occur and what causes them."""
    if sim is None:
        return {}
    ref = report_lang.fluid_reference_of(ref)
    extremes = rb.fluid_extremes(sim, ref)
    t = np.asarray(sim.time_years, dtype=float)
    out = np.asarray(plots.fluid_series(sim)[ref], dtype=float)
    meta = getattr(sim, "metadata", None) or {}
    start = int(meta.get("start_year") or 0)
    result = {}
    for key, pick in (("min", np.nanargmin), ("max", np.nanargmax)):
        event = (extremes or {}).get(f"{key}_event")
        if event:
            result[key] = rb._peak_event_de(event)  # pylint: disable=protected-access
            continue
        if out.size and np.isfinite(out).any() and out.size == t.size:
            k = int(pick(out))
            result[key] = _month_year(t[k], start)
    return result


def _verdict(rows, overall) -> str:
    if overall is True:
        return T("alle Kriterien eingehalten", "all criteria met")
    if overall is False:
        broken = [row["short"] for row in rows if row.get("ok") is False]
        if broken:
            names = ", ".join(broken)
            return T(f"Kriterium {names} nicht eingehalten", f"criterion {names} not met")
        return T("mindestens ein Kriterium nicht eingehalten", "at least one criterion not met")
    return T("nicht geprüft", "not checked")


def _outlet_range(sim, opt, pending):
    """``(t_min, t_max)`` of the fluid temperature the limits apply to (the outlet; batch P1:
    the BHE inlet or the mean, ``report_builder._result_reference``) as the report states
    them: the design values (with peak loads the peaks too), while the final layout is
    simulated the optimization's readings; (None, None) without a result."""
    if sim is not None:
        # pylint: disable-next=protected-access
        return rb.checked_range(sim, rb._result_reference(sim, opt))
    if pending:
        readings = (getattr(opt, "metadata", None) or {}).get("final_readings") or {}
        return _finite(readings.get("t_out_min")), _finite(readings.get("t_out_max"))
    return None, None


def _result(states, sim, opt, pending, bhe, positions, flow, limits, years, array_index, ref):
    states = states or {}
    cfg = states.get("config") or {}
    if sim is not None:
        n, length = int(sim.n_boreholes), float(sim.length)
    elif opt is not None:
        n, length = int(opt.n_boreholes), float(opt.optimal_length)
        correction = rb._length_correction(opt)  # pylint: disable=protected-access
        if rb._length_corrected(correction):  # pylint: disable=protected-access
            length = float(correction["to"])
    else:
        n = gui_adapter.configured_borehole_count(states, array_index)
        length = _finite(cfg.get("depth"))
    optimized = opt is not None or bool((states.get("options") or {}).get("optimierung"))
    plant = gui_adapter.plant_limits(states, "opt" if optimized else "sim")
    d_min = plant.get("d_min")
    pair = plots.closest_pair(positions["xy"]) if len(positions["xy"]) >= 2 else None
    close = 0
    if d_min is not None and pair is not None and positions["source"] == "result":
        diff = positions["xy"][:, None, :] - positions["xy"][None, :, :]
        dist = np.hypot(diff[..., 0], diff[..., 1])
        limit = d_min - geo.distance_tol(d_min)
        close = int(np.sum(np.triu(dist < limit, k=1)))
    elif d_min is not None:
        close = len(geo.bhes_too_close(cfg, d_min, ref))
    edge = plots.nearest_edge(positions["xy"], positions["rings"]) if len(positions["xy"]) else None
    criteria, overall = rb._criteria_rows(sim, limits, opt)  # pylint: disable=protected-access
    t_min, t_max = _outlet_range(sim, opt, pending)
    period = None
    if sim is not None:
        period = rb._operation(sim)[1]  # pylint: disable=protected-access
    elif years:
        period = int(years)
    total = None if not n or length is None else n * length
    return {
        "n_bhe": n or None,
        "length": length,
        "lengths": [length] * n if n and length is not None else [],
        "total_m": total,
        "d_min": d_min,
        "d_min_source": (plant.get("source") or {}).get("d_min"),
        "boundary_distance": plant.get("boundary_distance"),
        "boundary_source": (plant.get("source") or {}).get("d_neigh"),
        "smallest_m": pair[2] if pair else None,
        "smallest_pair": (
            (positions["names"][pair[0]], positions["names"][pair[1]]) if pair else None
        ),
        "edge_m": edge[2] if edge else None,
        "edge_bhe": positions["names"][edge[0]] if edge else None,
        "close_pairs": close,
        "bhe_name": bhe["type_name"],
        "pipe": bhe["pipe"],
        "fluid": bhe["fluid_name"],
        "flow": flow,
        "re": flow["re"],
        "regime": flow["regime"],
        "rb": flow["rb"],
        "period": period,
        "t_min": t_min,
        "t_max": t_max,
        "limits": limits,
        "criteria": criteria,
        "overall": overall,
        "verdict": _verdict(criteria, overall),
        "has_result": sim is not None or pending,
        "pending": pending,
    }


def _neighbours(project, run, array_index) -> dict:
    """The other systems of the project (``others``: active ones, with their configured
    size), those calculated together with this one (``joint``: the names of the run's
    other systems) and the number of active systems.  Every system is named by its own
    name, else by its number in the report's language (``report_lang.system_name``)."""
    others = []
    arrays = (project or {}).get("arrays") or {}
    for key, other in sorted(arrays.items(), key=lambda kv: str(kv[0])):
        if str(key) == str(array_index) or not other:
            continue
        if not (other.get("options") or {}).get("aktiv"):
            continue
        others.append({
            "name": report_lang.system_name(key, project),
            "n": gui_adapter.configured_borehole_count(other, int(key)) or None,
            "depth": _finite((other.get("config") or {}).get("depth")),
            "area": bool((other.get("config") or {}).get("freiflaeche_coords")
                         or (other.get("config") or {}).get("area_polygons")),
        })
    joint = []
    for key in sorted(_plants(run)):
        if str(key) == str(array_index):
            continue
        joint.append(report_lang.system_name(key, project))
    systems = sum(1 for other in ((project or {}).get("arrays") or {}).values()
                  if other and (other.get("options") or {}).get("aktiv"))
    return {"others": others, "joint": joint, "systems": max(systems, 1)}


def _variant_row(name, recommended, run, snapshot, index, limits_fallback, decode_ok=True):
    """One row of the variant table (a run in memory or a stored one already decoded),
    read through the reported system's view of the run (:func:`run_view`); None when the
    run has no results of that system (the variant is left out)."""
    view = None
    if run:
        view = run_view(run, index)
        if view is None:
            return None
    states = ((snapshot or {}).get("arrays") or {}).get(str(index)) or {}
    summary = run_cache.summary(view) if view else {}
    sim, opt = (view or {}).get("sim"), (view or {}).get("opt")
    n = summary.get("n_boreholes")
    length = summary.get("length_m")
    flow = gui_adapter.result_flow_info(sim if sim is not None else opt) if decode_ok else None
    re = _finite((flow or {}).get("re_design"))
    per = _finite((flow or {}).get("per_borehole_kg_s"))
    try:
        plant = gui_adapter.plant_limits(states, "opt" if opt is not None else "sim")
    except Exception:
        plant = {}
    demand = states.get("demand") or {}
    try:
        dsum = demand_model.summary(demand)
    except Exception:
        dsum = None
    status = "–"
    if decode_ok and (sim is not None or opt is not None):
        try:
            limits = gui_adapter.run_limits(sim, opt) or limits_fallback
            _rows, overall = rb._criteria_rows(sim, limits, opt)  # pylint: disable=protected-access
            status = {
                True: T("eingehalten", "met"),
                False: T("nicht eingehalten", "not met"),
            }.get(overall, T("nicht geprüft", "not checked"))
        except Exception:
            status = "–"
    if summary.get("optimization"):
        state = report_lang.opt_state_text(summary["optimization"])
        status = f"{status} ({state})" if status != "–" else state
    cooling = demand_model.cooling_text(demand, lang=report_lang.code()) if demand else ""
    return {
        "name": name,
        "recommended": recommended,
        "n": n,
        "length": length,
        "total": None if n is None or length is None else n * length,
        "d_min": plant.get("d_min"),
        "flow_kg_s": per,
        "regime": _regime(re),
        "re": re,
        "cop": None if dsum is None else dsum.cop,
        "eer": None if dsum is None else dsum.eer,
        "kind": None if dsum is None else dsum.kind,
        "cooling": cooling or (T("Erdlast vorgegeben", "ground load given") if demand else None),
        "t_min": summary.get("t_out_min"),
        "t_max": summary.get("t_out_max"),
        "status": status,
        "states": states,
        "snapshot": snapshot,
        "run": view if decode_ok else None,
        "diff": [],
    }


def _inputs_snapshot(run, project):
    inputs = (run or {}).get("inputs")
    if isinstance(inputs, dict) and inputs.get("arrays"):
        return {"arrays": inputs.get("arrays") or {}, "timeline": inputs.get("timeline") or {}}
    return {"arrays": (project or {}).get("arrays") or {},
            "timeline": (project or {}).get("timeline") or {}}


def _stored_summary(version, index):
    """The summary of a scenario whose run could not be read, when it describes system
    ``index`` (a run of that system alone, or the main system of a joint run); None when
    the run has no results of that system ({} when its numbers are not known)."""
    record = version.get("run") if isinstance(version.get("run"), dict) else {}
    plants = record.get("plants") or {}
    if plants:
        numbers = {_index(key) for key in plants}
        if index not in numbers:
            return None
        main = _index(record.get("main_plant"))
        if main is None or main not in numbers:
            main = min(n for n in numbers if n is not None)
        return (version.get("summary") or {}) if main == index else {}
    own = _index(record.get("array_index"))
    if own is not None and own != index:
        return None
    return version.get("summary") or {}


def _variants(project, run, current, recommended_id, array_index, limits) -> list:
    """The variant table: the current results and every scenario with a stored run (each
    read for the reported system; a variant without it is left out)."""
    rows = []
    versions = [v for v in (project or {}).get("versions") or []
                if isinstance(v, dict) and v.get("run") and v.get("id")]
    current_run = run if recommended_id is None else current
    current_view = run_view(current_run, array_index) if current_run else None
    if current_view and (current_view.get("sim") is not None
                         or current_view.get("opt") is not None):
        row = _variant_row(T(CURRENT_NAME, CURRENT_NAME_EN), recommended_id is None, current_run,
                           _inputs_snapshot(current_run, project), array_index, limits)
        if row is not None:
            rows.append(row)
    decoded = 0
    for version in versions:
        vid = version.get("id")
        name = str(version.get("name") or vid)
        snapshot = version.get("snapshot") or {}
        snap = {"arrays": snapshot.get("arrays") or {}, "timeline": snapshot.get("timeline") or {}}
        if vid == recommended_id:
            row = _variant_row(name, True, run, snap, array_index, limits)
            if row is not None:
                rows.append(row)
            continue
        stored = None
        if decoded < MAX_DECODED:
            decoded += 1
            try:
                stored = run_cache.decode_run(version["run"])
            except Exception:
                _log.warning("the run of scenario %s could not be read", vid, exc_info=True)
                stored = None
        if stored is None:
            summary = _stored_summary(version, array_index)
            if summary is None:
                continue
            row = _variant_row(name, False, None, snap, array_index, limits, decode_ok=False)
            state = summary.get("optimization")
            row.update(n=summary.get("n_boreholes"), length=summary.get("length_m"),
                       t_min=summary.get("t_out_min"), t_max=summary.get("t_out_max"),
                       status=report_lang.opt_state_text(state) if state else "–")
            if row["n"] is not None and row["length"] is not None:
                row["total"] = row["n"] * row["length"]
            rows.append(row)
            continue
        row = _variant_row(name, False, stored, snap, array_index, limits)
        if row is not None:
            rows.append(row)
    reference = next((row for row in rows if row["recommended"]), None)
    for row in rows:
        if row is reference or reference is None:
            continue
        try:
            diffs = project_mod.diff_snapshots(reference["snapshot"] or {}, row["snapshot"] or {})
        except Exception:
            diffs = []
        prefix = f"arrays.{array_index}."
        shown = []
        for entry in diffs:
            path = str(entry.get("path") or "")
            if path.startswith("arrays.") and not path.startswith(prefix):
                continue
            shown.append({"path": path[len(prefix):] if path.startswith(prefix) else path,
                          "a": entry.get("a"), "b": entry.get("b")})
            if len(shown) >= 5:
                break
        row["diff"] = shown
        row["diff_count"] = len(diffs)
    return rows


def _validity(result, bhe, loads, ground, method, flow, neighbours, heat_pump) -> list:
    """The automatic validity conditions of the result (the report's language)."""
    items = []
    n = result["n_bhe"]
    if flow["min_kg_s"] is not None:
        fluid = bhe["fluid_name"] or T("dem angesetzten Wärmeträger", "the heat carrier used")
        total = ""
        if flow["min_total_m3h"]:
            total = T(f"; gesamt {de(flow['min_total_m3h'], 1, 'm³/h')}",
                      f"; total {de(flow['min_total_m3h'], 1, 'm³/h')}")
        rate, mass = de(flow["min_m3h"], 2, "m³/h"), de(flow["min_kg_s"], 3, "kg/s")
        text = T(f"Volumenstrom mindestens {rate} je Sonde ({mass}{total}) mit {fluid}",
                 f"Flow rate of at least {rate} per BHE ({mass}{total}) with {fluid}")
        if flow["regime_de"]:
            text += T(f"; Strömung {flow['regime_de']}", f"; flow {flow['regime_de']}")
        items.append(text + ".")
    summary = loads["summary"]
    if summary is not None and summary.annual.get("extraction") is not None:
        extraction = de(summary.annual["extraction"], 1, "MWh/a")
        injection = de(summary.annual["injection"], 1, "MWh/a")
        text = T(f"Erdreichlasten wie angesetzt (Jahr 1): Wärmeentzug {extraction}, Wärmeeintrag "
                 f"{injection}",
                 f"Ground loads as assumed (year 1): heat extraction {extraction}, heat injection "
                 f"{injection}")
        names = T({"extraction": "Entzug", "injection": "Eintrag"},
                  {"extraction": "extraction", "injection": "injection"})
        shown = [f"{de(summary.peak_w[key] / 1e3, 1, 'kW')} {name}"
                 for key, name in names.items() if summary.peak_w.get(key) is not None]
        missing = [name for key, name in names.items() if summary.peak_w.get(key) is None]
        if shown:
            text += (T("; Spitzen ", "; peaks ") if len(shown) > 1
                     else T("; Spitze ", "; peak ")) + " / ".join(shown)
        if missing and summary.hours_per_value == demand_model.MONTH_HOURS:
            # monthly data has a peak only from the monthly table (demand_model.summary)
            if shown:
                text += T(f" ({missing[0]}: Monatsmittelwerte ohne Lastspitze)",
                          f" ({missing[0]}: monthly means without a load peak)")
            else:
                text += T("; ohne Lastspitzen (Monatsmittelwerte, keine Spitzenlasten in der "
                          "Monatstabelle)",
                          "; without load peaks (monthly means, no peak loads in the monthly "
                          "table)")
        items.append(text + ".")
    if loads["kind"] == demand_model.KIND_BUILDING:
        text = T("Betrieb der Wärmepumpe wie angesetzt: ", "Heat pump operation as assumed: ") + (
            loads["conversion_de"] or "–")
        if loads["dhw_de"] and loads["dhw_de"] != T("nicht berücksichtigt", "not considered"):
            text += T(f"; Warmwasser {loads['dhw_de']}", f"; domestic hot water {loads['dhw_de']}")
        if heat_pump and heat_pump.get("type"):
            text += T(f"; Wärmepumpe {heat_pump['type']}", f"; heat pump {heat_pump['type']}")
        items.append(text + ".")
    else:
        items.append(T("Die Erdlast ist direkt vorgegeben; Betriebsweise und Arbeitszahlen der "
                       "Wärmepumpe sind darin enthalten und müssen ihr entsprechen.",
                       "The ground load is given directly; the operating mode and the performance "
                       "factors of the heat pump are included in it and must match it."))
    parts = []
    if ground["t0"] is not None:
        parts.append(f"T0 {de(ground['t0'], None, '°C')}")
    if ground["lam"] is not None:
        parts.append(f"λ {de(ground['lam'], 2, 'W/(m·K)')}")
    if ground["qgeo"] is not None:
        parts.append(f"qGEO {de(ground['qgeo'], None, 'W/m²')}")
    if parts:
        items.append(T("Untergrundparameter wie angesetzt: ", "Ground parameters as assumed: ")
                     + ", ".join(parts) + ".")
    if n and result["length"] is not None:
        size = de(result["length"], None, "m")
        text = T(f"Sondenkonfiguration {n} × {size}", f"BHE configuration {n} × {size}")
        if bhe["type_name"]:
            text += f", {bhe['type_name']}"
        if bhe["pipe"]:
            text += T(f", Rohrabstand {bhe['pipe']}", f", pipe distance {bhe['pipe']}")
        if bhe["grout_lambda"]:
            grout = de(bhe["grout_lambda"], 2, "W/(m·K)")
            text += T(f", Verfüllung λ {grout}", f", grout λ {grout}")
        if result["d_min"] is not None:
            distance = de(result["d_min"], None, "m")
            text += T(f", Sondenabstand mindestens {distance}",
                      f", BHE distance at least {distance}")
        text += "."
        if result["close_pairs"]:
            pairs = result["close_pairs"]
            text += T(f" Achtung: {pairs} Sondenpaar(e) unterschreiten den Sondenabstand.",
                      f" Caution: {pairs} BHE pair(s) are closer than the BHE distance.")
        items.append(text)
    if result["period"]:
        items.append(T(f"Betriebszeitraum {result['period']} Jahre.",
                       f"Operating period {result['period']} years."))
    if neighbours["joint"]:
        items.append(T("Nachbaranlagen wie gemeinsam berechnet: ",
                       "Neighbouring systems as calculated together: ")
                     + ", ".join(neighbours["joint"]) + ".")
    found = loads.get("free_cooling")
    share = free_cooling_share(found)
    if share is not None and _finite(found.get("limit_c")) is not None:
        # batch P1 (V-23): the run's estimate replaces the planning assumption
        items.append(free_cooling_sentence(found))
    elif loads["free_cooling_limit"] is not None and loads["kind"] == demand_model.KIND_BUILDING:
        limit = de(loads["free_cooling_limit"], None, "°C")
        items.append(T(f"Freie Kühlung bis zu einer Fluidtemperatur von {limit} "
                       "(Planungsannahme).",
                       f"Free cooling up to a fluid temperature of {limit} (planning "
                       "assumption)."))
    return items


def free_cooling_sentence(found) -> str:
    """The sentence of the run's free-cooling check (batch P1, V-23): "Passive cooling covers
    about 16 % of the cooling energy (fluid from the boreholes at or below 16 °C; estimate)."
    ("" when the share or the temperature is not known)."""
    share, limit = free_cooling_share(found), _finite((found or {}).get("limit_c"))
    if share is None or limit is None:
        return ""
    share_text, limit_text = de(share, 0), de(limit)
    return T(f"Die passive Kühlung deckt etwa {share_text} % der Kühlenergie (Fluid aus den "
             f"Sonden bei höchstens {limit_text} °C; Abschätzung).",
             f"Passive cooling covers about {share_text} % of the cooling energy (fluid from "
             f"the boreholes at or below {limit_text} °C; estimate).")


def _inputs_status(project_meta, loads, bhe, ground, heat_pump) -> list:
    rows = [
        (T("Lastdaten", "Load data"), f"{loads['origin_de']} ({loads['kind_de']})",
         loads["date"] or "–"),
    ]
    library = [layer for layer in ground["layers"]
               if layer["lam_from"] != "project" or layer["cv_from"] != "project"]
    ground_name = T("Untergrund", "Ground")
    if ground["layers"]:
        count = len(ground["layers"])
        text = T(f"Projektangabe, {count} Schichten", f"project input, {count} layers")
        if library:
            text += T("; λ / cᵥ teils aus der Bibliothek", "; λ / cᵥ partly from the library")
        rows.append((ground_name, text, "–"))
    else:
        rows.append((ground_name, T("keine Schichten erfasst", "no layers entered"), "–"))
    rows.append((T("Sonde", "BHE"), bhe["sources"]["bhe"], "–"))
    rows.append((T("Verfüllung", "Grout"), bhe["sources"]["grout"], "–"))
    rows.append((T("Wärmeträgerfluid", "Heat carrier fluid"), bhe["sources"]["fluid"], "–"))
    rows.append((T("Standort", "Location"),
                 project_meta["location"] or T("nicht angegeben", "not given"), "–"))
    if heat_pump and heat_pump.get("type"):
        pump = T(f"Projektangabe ({heat_pump['type']})", f"project input ({heat_pump['type']})")
    else:
        pump = (T("Projektangabe", "project input") if heat_pump
                else T("nicht erfasst", "not entered"))
    rows.append((T("Wärmepumpe", "Heat pump"), pump, "–"))
    return rows


# ---------------------------------------------------------------------------
# the facts
# ---------------------------------------------------------------------------
def collect(
    project,
    states,
    run,
    *,
    array_index=1,
    array_name="EWS-Anlage 1",
    years=None,
    recommended_id=None,
    current=None,
    lang=None,
) -> dict:
    """Every number of the report from one data basis (see the module text).

    ``states``: the reported system's inputs (as the run read them); ``run``: the run the
    report recommends (the current results, or with ``recommended_id`` a scenario's
    stored run), a joint run as the reported system's view (:func:`run_view`); ``years``:
    the system's operating years (the load profile is read for them); ``current``: the
    project window's current results (a row of the variant table when a scenario is
    recommended); ``lang``: the report's language ("de" / "en"; None: the active one,
    :func:`gui.core.report_lang.code`)."""
    if lang is not None:
        with report_lang.use(lang):
            return collect(project, states, run, array_index=array_index,
                           array_name=array_name, years=years, recommended_id=recommended_id,
                           current=current)
    project = project or {}
    states = states or {}
    run = run or {}
    sim, opt = run.get("sim"), run.get("opt")
    pending = rb._final_pending(sim, opt)  # pylint: disable=protected-access
    meta = _meta(project)
    limits = planned_limits(states, sim, opt)
    used = _used_parameters(states)
    bhe = _bhe(states, used)
    positions = _positions(states, sim, opt, array_index, meta["epsg"])
    n_bhe = (
        int(sim.n_boreholes) if sim is not None
        else int(opt.n_boreholes) if opt is not None
        else gui_adapter.configured_borehole_count(states, array_index)
    )
    flow = _flow(sim if sim is not None else opt, states, n_bhe, bhe["fluid_rho"])
    ref = None
    if meta["lat"] is not None and meta["lon"] is not None:
        ref = (meta["lat"], meta["lon"])
    result = _result(
        states, sim, opt, pending, bhe, positions, flow, limits, years, array_index, ref
    )
    loads = _loads(states, years)
    loads["free_cooling"] = free_cooling_of(sim, opt)
    ground = _ground(states, sim, opt, flow["rb"])
    heat_pump = _heat_pump(states)
    method = _method(states, sim, opt, limits, years)
    neighbours = _neighbours(project, run, array_index)
    # batch P1 (OW-01): the fluid temperature the limits apply to
    reference = fluid_reference_of(states, sim, opt)
    trend = _series_trend(sim, reference)
    critical = _critical(sim, reference)
    reserves = {
        "t_min": (None if result["t_min"] is None or limits.get("t_min") is None
                  else result["t_min"] - limits["t_min"]),
        "t_max": (None if result["t_max"] is None or limits.get("t_max") is None
                  else limits["t_max"] - result["t_max"]),
        "soil": None,
    }
    for row in result["criteria"]:
        if row["kind"] == "soil" and row["value"] is not None and row["limit"] is not None:
            reserves["soil"] = row["limit"] - row["value"]
    variants = _variants(project, run, current, recommended_id, array_index, limits)
    if recommended_id:
        version = project_mod.get_version(project, recommended_id)
        variant_name = str((version or {}).get("name") or recommended_id)
    else:
        variant_name = T(CURRENT_NAME, CURRENT_NAME_EN)
    software = {"app": None, "core": None}
    try:
        from backend.io import run_log

        env = run_log.environment()
        app = str(env.get("app") or "")
        software = {
            "app": None if not app or app.startswith("no git") else app,
            "core": env.get("core"),
        }
    except Exception:
        _log.warning("the software versions could not be read", exc_info=True)
    try:
        color = system_colors.color_of(project, array_index).line
    except Exception:
        color = None
    facts = {
        "project": project,
        "states": states,
        "run": run,
        "sim": sim,
        "opt": opt,
        "pending": pending,
        "array_index": array_index,
        "array_name": array_name,
        "color": color,
        "years": years,
        "meta": meta,
        "software": software,
        "calculated": rb._local_time(run.get("finished_utc")),  # pylint: disable=protected-access
        "created": report_lang.datetime_text(_dt.datetime.now()),
        "today": report_lang.date(_dt.date.today()),
        "recommended_id": recommended_id,
        "variant_name": variant_name,
        "limits": limits,
        "reference": reference,
        "bhe": bhe,
        "flow": flow,
        "result": result,
        "positions": positions,
        "loads": loads,
        "ground": ground,
        "heat_pump": heat_pump,
        "method": method,
        "neighbours": neighbours,
        "trend": trend,
        "critical": critical,
        "reserves": reserves,
        "variants": variants,
    }
    facts["validity"] = _validity(result, bhe, loads, ground, method, flow, neighbours, heat_pump)
    facts["inputs_status"] = _inputs_status(meta, loads, bhe, ground, heat_pump)
    return facts


# ---------------------------------------------------------------------------
# the BHE systems of a run (batch T3)
# ---------------------------------------------------------------------------
def _plants(run) -> dict:
    """``{system number: entry}`` of a joint run's systems ({} for a run of one system)."""
    out = {}
    for key, entry in ((run or {}).get("plants") or {}).items():
        index = _index(key)
        if index is not None:
            out[index] = entry or {}
    return out


def run_view(run, index):
    """System ``index``'s view of ``run``: a joint run with that system's results as the
    flat keys (``sim``, ``opt``, ``array_index``, ``array_name``, ``array_states``; the
    other keys, ``plants`` too, as they are), None when the run has no such system; a run
    of one system as it is when its ``array_index`` is None or ``index``, else None."""
    if run is None:
        return None
    index = _index(index)
    if index is None:
        return None
    plants = _plants(run)
    if plants:
        entry = plants.get(index)
        if entry is None:
            return None
        view = dict(run)
        states = entry.get("array_states")
        if states is None:
            states = run_cache.plant_states(run, index)
        view.update(
            sim=entry.get("sim"),
            opt=entry.get("opt"),
            array_index=index,
            array_name=entry.get("array_name") or entry.get("name"),
            array_states=states,
        )
        return view
    own = run.get("array_index")
    if own is None or _index(own) == index:
        return run
    return None


def run_systems(run) -> list:
    """``[(number, "opt" | "sim")]`` of the systems with results in ``run``, by number
    ("opt": optimized, "sim": simulated); [] for a run without results."""
    plants = _plants(run)
    if plants:
        return [
            (index, "opt" if entry.get("opt") is not None else "sim")
            for index, entry in sorted(plants.items())
            if entry.get("sim") is not None or entry.get("opt") is not None
        ]
    run = run or {}
    if run.get("sim") is None and run.get("opt") is None:
        return []
    index = _index(run.get("array_index")) or 1
    return [(index, "opt" if run.get("opt") is not None else "sim")]


def default_systems(run) -> list:
    """The systems a report covers when the user chose none: every optimized system of
    ``run``; in a joint simulation every system ([] for a run without results)."""
    systems = run_systems(run)
    optimized = [index for index, role in systems if role == "opt"]
    return optimized or [index for index, _role in systems]


def resolve_systems(run, stored) -> list:
    """The systems a report covers: the ``stored`` choice (``report.systems``) that are
    systems of ``run``, sorted; the default (:func:`default_systems`) when none is
    left or nothing is stored."""
    known = {index for index, _role in run_systems(run)}
    chosen = set()
    for value in stored or []:
        index = _index(value)
        if index is not None and index in known:
            chosen.add(index)
    return sorted(chosen) or default_systems(run)


def _timeline_years(project, run, index):
    """``(start, years)`` of system ``index`` on the run's timeline, else the project's
    (None, None when not known)."""
    entry = (((run or {}).get("inputs") or {}).get("timeline") or {}).get(str(index))
    if entry:
        start, end = _index(entry.get("start")), _index(entry.get("end"))
    else:
        try:
            start_text, end_text = project_mod.timeline(project or {}).get(str(index), (None, None))
        except Exception:
            start_text, end_text = None, None
        start, end = _index(start_text), _index(end_text)
    if start is None or end is None or end <= start:
        return None, None
    return start, end - start


def _system_states(project, run, index, entry=None):
    """System ``index``'s inputs: as the run read them, else the project's."""
    states = (entry or {}).get("array_states")
    if states is None and run:
        states = run_cache.plant_states(run, index)
    if states is None:
        states = ((project or {}).get("arrays") or {}).get(str(index))
    return states or {}


def _system_row(project, run, index, reported, joint):
    """The key data of system ``index`` (see :func:`collect_report`)."""
    from gui.core import basemap

    plants = _plants(run)
    entry = plants.get(index)
    view = None
    if run and index in {number for number, _role in run_systems(run)}:
        view = run_view(run, index)
    in_run = view is not None and (view.get("sim") is not None or view.get("opt") is not None)
    states = _system_states(project, run, index, entry)
    row = {
        "index": index,
        "name": report_lang.system_name(index, project),
        "reference": "outlet",
        "reported": index in reported,
        "in_run": in_run,
        "joint": bool(joint and entry is not None),
        "role": None,
        "n": None,
        "length": None,
        "total": None,
        "start": None,
        "years": None,
        "t_min": None,
        "t_max": None,
        "overall": None,
        "verdict": None,
        "color": None,
        "xy": None,
        "rings": [],
    }
    try:
        row["color"] = system_colors.color_of(project, index).line
    except Exception:
        row["color"] = None
    if in_run:
        sim, opt = view.get("sim"), view.get("opt")
        pending = rb._final_pending(sim, opt)  # pylint: disable=protected-access
        row["role"] = "opt" if opt is not None else "sim"
        if sim is not None:
            row["n"], row["length"] = int(sim.n_boreholes), float(sim.length)
            row["start"], row["years"] = rb._operation(sim)  # pylint: disable=protected-access
        else:
            row["n"], row["length"] = int(opt.n_boreholes), float(opt.optimal_length)
            correction = rb._length_correction(opt)  # pylint: disable=protected-access
            if rb._length_corrected(correction):  # pylint: disable=protected-access
                row["length"] = float(correction["to"])
        row["t_min"], row["t_max"] = _outlet_range(sim, opt, pending)
        row["reference"] = rb._result_reference(sim, opt)  # pylint: disable=protected-access
        if sim is not None or pending:
            limits = planned_limits(states, sim, opt)
            # pylint: disable-next=protected-access
            criteria, overall = rb._criteria_rows(sim, limits, opt)
            row["overall"], row["verdict"] = overall, _verdict(criteria, overall)
        xy, georef, _source_kind = _frame_of(sim, opt)
        if xy is not None and len(xy):
            row["xy"] = xy
            try:
                row["rings"] = basemap.area_rings_in_frame(states, georef)
            except Exception:
                row["rings"] = []
    else:
        row["n"] = gui_adapter.configured_borehole_count(states, index) or None
        row["length"] = _finite((states.get("config") or {}).get("depth"))
    if row["years"] is None:
        row["start"], row["years"] = _timeline_years(project, run, index)
    if row["n"] and row["length"] is not None:
        row["total"] = row["n"] * row["length"]
    return row


def _system_rows(project, run, reported) -> list:
    """A row of key data for every system of the report: the active systems of the
    project and the systems of the run, by number."""
    plants = _plants(run)
    indices = set(plants) | set(reported)
    if not plants:
        indices |= {index for index, _role in run_systems(run)}
    for key, other in ((project or {}).get("arrays") or {}).items():
        index = _index(key)
        if index is not None and other and (other.get("options") or {}).get("aktiv"):
            indices.add(index)
    joint = len(plants) >= 2
    return [_system_row(project, run, index, set(reported), joint) for index in sorted(indices)]


def collect_report(project, run, systems, *, recommended_id=None, current=None, lang="de") -> dict:
    """The facts of a report on the BHE ``systems`` (:class:`ReportSystem` s, or
    ``(index, states, years)``) of ``run``, in the language ``lang``.

    Returns ``{"lang", "systems": [facts of each system (:func:`collect` on its view of
    the run, :func:`run_view`)], "primary": the first system's facts, "reported": [their
    numbers], "joint": the run holds two or more systems, "plants": how many, "rows": the
    key data of every system (the active systems of the project and those of the run),
    "neighbours": the rows of the systems not reported}``.  A row is ``{index, name,
    reported, in_run, joint, role ("opt" / "sim" / None), n, length, total, start, years,
    t_min, t_max, overall, verdict, color, xy, rings}``: from the system's results in the
    run, else from its configuration (``xy`` / ``rings``: its BHEs and area in the run's
    frame, None / [] when not in the run)."""
    with report_lang.use(lang):
        run = run or {}
        chosen, seen = [], set()
        for system in systems or []:
            if not isinstance(system, ReportSystem):
                system = ReportSystem(*system)
            index = _index(system.index)
            if index is None or index in seen:
                continue
            seen.add(index)
            chosen.append(ReportSystem(index, system.states or {}, system.years))
        if not chosen:
            index = _index(run.get("array_index")) or 1
            chosen = [ReportSystem(index, run.get("array_states") or {}, None)]
        facts = []
        for system in chosen:
            view = run_view(run, system.index)
            facts.append(collect(
                project,
                system.states,
                view if view is not None else {},
                array_index=system.index,
                array_name=report_lang.system_name(system.index, project),
                years=system.years,
                recommended_id=recommended_id,
                current=current,
            ))
        reported = [system.index for system in chosen]
        plants = _plants(run)
        rows = _system_rows(project, run, reported)
        return {
            "lang": report_lang.code(),
            "systems": facts,
            "primary": facts[0],
            "reported": reported,
            "joint": len(plants) >= 2,
            "plants": len(plants),
            "rows": rows,
            "neighbours": [row for row in rows if not row["reported"]],
        }


__all__ = [
    "CURRENT_NAME",
    "CURRENT_NAME_EN",
    "MAX_DECODED",
    "MODEL_DE",
    "MODEL_EN",
    "ReportSystem",
    "de",
    "planned_limits",
    "collect",
    "collect_report",
    "run_view",
    "run_systems",
    "default_systems",
    "resolve_systems",
]
