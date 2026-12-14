# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The run a project window shows (``ProjectWindow._last_result``), without Qt.

The cache holds exactly one run: the most recent finished run with a result
(one plant's simulation or optimization, or a joint run with one entry per
plant), or the run of a scenario that was loaded.  Every finished run
replaces the whole dict (:func:`new_run`); nothing is carried over.

Keys (:func:`empty`):

- ``sim``, ``opt``: the results shown (an optimization's ``sim`` is the
  simulation of its final layout, None while that runs); ``array_index``,
  ``array_name``, ``array_states`` (the plant's inputs the run used);
  ``plants``: ``{index: {"sim", "opt", "name", "array_name", "array_states",
  "violations", "limits"}}`` of a joint run ({} otherwise; the flat keys then
  hold its first optimized plant); ``sim_log_path`` / ``opt_log_path`` and
  ``sim_notes`` / ``opt_notes`` (an optimization's are both its own; a
  simulation has no ``opt_*``).
- ``run_id`` (unique across sessions), ``job_id`` (this session only),
  ``kind`` ("simulation", "optimization", "multi_simulation",
  "multi_optimization"), ``finished_utc`` (ISO, UTC).
- ``inputs``: ``{"arrays", "site", "timeline"}`` as the run started (a copy;
  None when not known) and ``inputs_key`` (:func:`inputs_key`).
- ``source``: None for a run of this session, ``{"version_id", "name",
  "created_utc"}`` for one loaded from a scenario.
- ``record``: the stored form (:func:`encode_run`) the run came from or was
  last saved as; None when it changed since (the final simulation arrived).

A version keeps a run as a record (``version["run"]``, ``backend.io.result_record``
format): the results without the inputs (the version's snapshot is the inputs).  Its
set-up and run notes are stored as texts (``"notes"``, read by every build) and, since
batch T3, as their messages (``"notes_msg"``, ``backend.i18n.encode_note``), so a stored
run shows its notes in the current language; a record without them (saved before T3)
keeps the language it was calculated in.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import uuid
from datetime import datetime, timezone

from backend.i18n import decode_note, encode_note
from backend.io import result_record as rr
from backend.io.run_store import plain

_log = logging.getLogger(__name__)

KINDS = ("simulation", "optimization", "multi_simulation", "multi_optimization")
_PENDING, _CANCELLED = "pending", "cancelled"  # optimization_service.SIM_PENDING / SIM_CANCELLED
_FAILED = "failed"  # optimization_service.SIM_FAILED


def empty() -> dict:
    """The cache of a window that shows no run."""
    return {
        "sim": None,
        "opt": None,
        "array_index": None,
        "array_name": None,
        "array_states": None,
        "plants": {},
        "sim_log_path": None,  # log files of the cached results
        "opt_log_path": None,
        "sim_notes": None,  # set-up and run notes of the cached results (run_notes_ui)
        "opt_notes": None,
        "run_id": None,
        "job_id": None,
        "kind": None,
        "finished_utc": None,
        "inputs": None,
        "inputs_key": None,
        "source": None,
        "record": None,
    }


def new_run(kind: str, job_id=None, inputs=None, key=None) -> dict:
    """An empty cache for a run of ``kind`` that just finished (``inputs``: as it started;
    ``key``: their :func:`inputs_key` made when it started, else made now)."""
    run = empty()
    run.update(
        run_id=uuid.uuid4().hex,
        job_id=job_id,
        kind=kind,
        finished_utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )
    run["inputs"] = inputs
    if key is None or inputs is None:
        try:
            key = inputs_key(inputs)
        except Exception:  # not known: the run never counts as changed
            _log.exception("the inputs key of the run could not be made")
            key = None
    run["inputs_key"] = key
    return run


def copy_inputs(project: dict) -> dict:
    """``{"arrays", "site", "timeline"}`` of ``project`` (its state now), as a copy."""
    data = {
        "arrays": project.get("arrays") or {},
        "site": project.get("site") or {},
        "timeline": project.get("timeline") or {},
    }
    try:  # plain JSON data, as a project file keeps it
        return json.loads(json.dumps(data, ensure_ascii=False))
    except (TypeError, ValueError):
        return copy.deepcopy(data)


def _with_subsurface_copies(state):
    """``state`` with copies of its ``subsurface`` dict and ``layers`` list (the
    parts :func:`_layer_values_filled` replaces); everything else is shared."""
    if not isinstance(state, dict):
        return state
    state = dict(state)
    sub = state.get("subsurface")
    if isinstance(sub, dict):
        sub = dict(sub)
        if isinstance(sub.get("layers"), (list, tuple)):  # a list, as a JSON copy has it
            sub["layers"] = list(sub["layers"])
        state["subsurface"] = sub
    return state


def _layer_values_filled(data: dict) -> dict:
    """``data`` (``{"arrays", "site", "timeline"}``, not changed) with the λ / cᵥ
    each layer takes from the material library written into its row, as saving
    the project stores them (``gui_adapter.fill_project_layer_values``).

    So a run whose layers had no stored values has the key of the same inputs
    with the values stored: the first project save after it does not count as
    a change, while another library value (a changed own material) does.
    """
    filled = {
        "arrays": {k: _with_subsurface_copies(v) for k, v in data["arrays"].items()},
        "site": _with_subsurface_copies(data["site"]),
        "timeline": data["timeline"],
    }
    try:
        from gui.core import gui_adapter  # here: gui_adapter is heavy to import

        gui_adapter.fill_project_layer_values(filled)
    except Exception:  # the library cannot be read: the layers as they are
        _log.warning("the layer values could not be filled for the inputs key", exc_info=True)
        return data
    return filled


# Demand-window keys that do not change a run: the resolution option (the run reads the
# profile's length), the template's name, fields not used by the calculation yet, and the
# record of the last import (batch T2, ``demand_model.IMPORT_KEY``: what the data is, for
# display).  They were added after earlier runs were keyed, so leaving them out keeps those
# keys.  ``limit_temperature`` (the free-cooling temperature) stays here in batch P1: the
# free-cooling check of a run (V-23) reports a share and a warning but does not change the
# ground load, and the results show the limit the run used.
_DEMAND_DISPLAY_KEYS = frozenset(
    {
        "resolution",
        "hp_technology",
        "cooling",
        "limit_temperature",
        "template_name",
        "import",
    }
)
# Demand keys that change a run only while switched on (batch 12): domestic hot water (on /
# off, total, COP; ``gui_adapter.DHW_KEYS``) and the option "Repeat the last year"
# (``gui_adapter.REPEAT_LAST_YEAR_KEY``).  Off they are left out, so the key of a project
# saved before batch 12 (loaded with hot water off, ``project.migrate_legacy_defaults``)
# stays the same.
_DHW_KEYS = ("dhw", "dhw_total", "dhw_cop")
_REPEAT_KEY = "repeat_last_year"
# The peak loads of the monthly table (batch 13, ``monthly_table.PEAKS_KEY``): written only
# when a peak is set; an empty value (null, {}) is left out, as if the key were missing.
_PEAKS_KEY = "monthly_peaks"
# The conversion keys of batch T2 (``gui.core.demand_model``): each counts only where it
# changes the ground load of the run, so a key at its legacy-equivalent value (or written for
# a ground load, or for an option that is off) leaves the key of a project saved before T2
# the same.  The demand window writes them sparsely as well.
#   cooling_mode         a building load, "none", "passive" or "mixed" ("active" or absent:
#                        before T2; "none" = No cooling, batch P1 V-10a, which no project saved
#                        before has)
#   free_cooling_share   with "mixed" only
#   cop_mode, cop_monthly, eer_monthly   a building load with "monthly" only
#   dhw_source, profile_dhw              hot water on and "profile" only (absent: the total)
_SOURCE_KEY = "source"
_COOLING_MODE_KEY = "cooling_mode"
_COUNTED_COOLING_MODES = ("none", "passive", "mixed")
_FREE_SHARE_KEY = "free_cooling_share"
_COP_MODE_KEY = "cop_mode"
_MONTHLY_KEYS = ("cop_monthly", "eer_monthly")
_DHW_SOURCE_KEY = "dhw_source"
_DHW_PROFILE_KEY = "profile_dhw"
# The Darcy velocity q of the Subsurface window (batch T3, gui.core.groundwater.
# GROUNDWATER_DARCY_KEY; a literal: gui modules are imported lazily here): information only,
# never read by a run (it fills in v, which counts), so it is left out of the key.
_DARCY_KEY = "adv_darcy_velocity"
# Batch P1 (V-25): with k_f and the hydraulic gradient i (gui.core.groundwater.KF_KEY /
# GRADIENT_KEY), the information keys of the groundwater (GROUNDWATER_INFO_KEYS), all left out
_GROUNDWATER_INFO_KEYS = (_DARCY_KEY, "adv_kf", "adv_hydraulic_gradient")
# Batch P3: the ground-temperature input keys a batch P1 build stored ("geo_input",
# "gradient_k100"); no run reads them any more (heat flux only), so they are always left out
# and the key of a project saved before batch P1 stays the same.
_GEO_KEYS = ("geo_input", "gradient_k100")
# Batch P1 (V-05b): the heating peaks of the monthly table include the hot water (the heat
# pump's capacity, as in EED; ``demand_model``'s key, written only when True or loaded).  It
# changes the run only when it is True, hot water is on and a heating peak exists; otherwise it
# is left out, so the key of a demand without it stays the same.
_PEAK_DHW_KEY = "peak_dhw_included"
# Batch P1 (OW-01): where the fluid limits of a plant apply (``gui_adapter.FLUID_LIMITS_KEY``):
# left out at the value of before (the BHE outlet), so stored results stay current; otherwise
# it counts in a normalised form (the reference; the base-load keys of batch P1 are ignored).
_FLUID_LIMITS_KEY = "fluid_limits"
_FLUID_REFERENCES = ("outlet", "inlet", "mean")  # gui_adapter.FLUID_REFERENCES


def _has_heating_peak(demand: dict) -> bool:
    """``demand`` has at least one heating peak in the monthly table
    (``monthly_table.read_peaks``); True when that cannot be read (the key then counts)."""
    try:
        from gui.core import monthly_table  # pylint: disable=import-outside-toplevel  # here: gui modules are imported lazily

        return bool(monthly_table.read_peaks(demand)["heat"])
    except Exception:  # pylint: disable=broad-exception-caught  # count rather than drop
        _log.warning("the heating peaks could not be read for the inputs key", exc_info=True)
        return True


def _fluid_limits_inputs(entry):
    """A plant's fluid-limit entry as it counts for :func:`inputs_key`: None (left out) at
    the value of before batch P1, else ``{"reference"}``."""
    entry = entry if isinstance(entry, dict) else {}
    ref = entry.get("reference")
    ref = ref if ref in _FLUID_REFERENCES else "outlet"
    if ref == "outlet":
        return None
    return {"reference": ref}


def _conversion_drops(demand: dict) -> set:
    """The T2 conversion keys of ``demand`` that do not change its run (see above)."""
    drop = set()
    building = demand.get(_SOURCE_KEY) == "building"
    mode = demand.get(_COOLING_MODE_KEY)
    if not building or mode not in _COUNTED_COOLING_MODES:
        drop.update((_COOLING_MODE_KEY, _FREE_SHARE_KEY))
    elif mode != "mixed":
        drop.add(_FREE_SHARE_KEY)
    if not building or demand.get(_COP_MODE_KEY) != "monthly":
        drop.update((_COP_MODE_KEY, *_MONTHLY_KEYS))
    if not demand.get("dhw") or demand.get(_DHW_SOURCE_KEY) != "profile":
        drop.update((_DHW_SOURCE_KEY, _DHW_PROFILE_KEY))
    else:  # hot water from the file: the annual total is not used
        drop.add("dhw_total")
    return drop


def _demand_inputs(demand: dict) -> dict:
    """The demand keys that count for :func:`inputs_key` (``demand`` is not changed)."""
    drop = set(_DEMAND_DISPLAY_KEYS) | _conversion_drops(demand)
    if not demand.get("dhw"):
        drop.update(_DHW_KEYS)
    if not demand.get(_REPEAT_KEY):
        drop.add(_REPEAT_KEY)
    if not demand.get(_PEAKS_KEY):
        drop.add(_PEAKS_KEY)
    if _PEAK_DHW_KEY in demand and not (
        demand.get(_PEAK_DHW_KEY) is True and demand.get("dhw") and _has_heating_peak(demand)
    ):
        drop.add(_PEAK_DHW_KEY)
    if drop.isdisjoint(demand):
        return demand
    return {k: v for k, v in demand.items() if k not in drop}


# The fluid's freezing point in the borehole window (gui_adapter.FREEZING_POINT_FIELD, batch
# 11): the calculation does not use it.  A blank one is left out, so a project saved before
# it had the field keeps its key when the borehole window is saved again; a value counts
# (the results warn with the run's value).
_FREEZING_POINT_FIELD = "Gefrierpunkt"
# The flow keys of the borehole window added by the soil and flow batch
# (``gui_adapter.SPREAD_COOL_KEY``, ``VARIABLE_FLOW_KEY``, ``MIN_FLOW_KEY`` in
# ``ews["thermo"]``): at their defaults (the cooling spread blank = the heating spread, the
# variable flow off, the minimum flow blank or 10 %) they are left out, so the key of a
# project saved before them stays the same and its stored results stay current.
_SPREAD_COOL_KEY = "spreizung_kuehlen"
_VARIABLE_FLOW_KEY = "variabler_volumenstrom"
_MIN_FLOW_KEY = "min_volumenstrom"
_DEFAULT_MIN_FLOW_PERCENT = 10.0  # backend.models.flow.DEFAULT_MIN_FLOW_PERCENT
# how the pipe distance of the borehole window is measured (``gui.core.pipe_spacing.KEY``)
_PIPE_DEFINITION_KEY = "pipe_distance_definition"


def _blank(value) -> bool:
    return value is None or not str(value).strip()


def _flow_default(key, value) -> bool:
    """``value`` of the thermo key ``key`` is its default (left out of the key)."""
    if key == _VARIABLE_FLOW_KEY:
        if isinstance(value, str):
            return value.strip().lower() in ("", "0", "false", "no", "off")
        return not value
    if _blank(value):
        return True
    if key == _MIN_FLOW_KEY:
        try:
            return float(str(value).strip().replace(",", ".")) == _DEFAULT_MIN_FLOW_PERCENT
        except ValueError:
            return False
    return False


def _thermo_inputs(thermo: dict) -> dict:
    """The thermo keys that count for :func:`inputs_key` (``thermo`` is not changed)."""
    drop = {
        key
        for key in (_SPREAD_COOL_KEY, _VARIABLE_FLOW_KEY, _MIN_FLOW_KEY)
        if key in thermo and _flow_default(key, thermo[key])
    }
    if not drop:
        return thermo
    return {k: v for k, v in thermo.items() if k not in drop}


def _subsurface_inputs(sub):
    """A subsurface state as it counts for :func:`inputs_key`: without the information keys
    of the groundwater (the Darcy velocity q, k_f and i, ``_GROUNDWATER_INFO_KEYS``), which no
    run reads, and without the ground-temperature input keys of batch P1 (``_GEO_KEYS``;
    not changed; a copy only when it has one of them)."""
    if not isinstance(sub, dict):
        return sub
    drop = [key for key in _GROUNDWATER_INFO_KEYS + _GEO_KEYS if key in sub]
    if drop:
        return {k: v for k, v in sub.items() if k not in drop}
    return sub


def _plant_inputs(states) -> dict:
    """A plant's states as they count for :func:`inputs_key` (not changed)."""
    out = {k: v for k, v in (states or {}).items() if k != "options"}
    if _FLUID_LIMITS_KEY in out:  # batch P1: left out at the values of before
        counted = _fluid_limits_inputs(out[_FLUID_LIMITS_KEY])
        if counted is None:
            del out[_FLUID_LIMITS_KEY]
        else:
            out[_FLUID_LIMITS_KEY] = counted
    if isinstance(out.get("subsurface"), dict):
        out["subsurface"] = _subsurface_inputs(out["subsurface"])
    demand = out.get("demand")
    if isinstance(demand, dict):
        out["demand"] = _demand_inputs(demand)
    ews = out.get("ews")
    fluid = ews.get("fluid") if isinstance(ews, dict) else None
    if (
        isinstance(fluid, dict)
        and _FREEZING_POINT_FIELD in fluid
        and not str(fluid.get(_FREEZING_POINT_FIELD) or "").strip()
    ):
        fluid = {k: v for k, v in fluid.items() if k != _FREEZING_POINT_FIELD}
        out["ews"] = ews = {**ews, "fluid": fluid}
    thermo = ews.get("thermo") if isinstance(ews, dict) else None
    if isinstance(thermo, dict):
        kept = _thermo_inputs(thermo)
        if kept is not thermo:
            out["ews"] = ews = {**ews, "thermo": kept}
    # the definition of the pipe distance (batch T2): its pre-T2 meaning is left out, so an
    # old project's key stays the same; any other definition counts (a relabel with the same
    # geometry too: conservative)
    if isinstance(ews, dict) and _PIPE_DEFINITION_KEY in ews:
        from gui.core import gui_adapter  # here: gui_adapter is heavy to import

        if gui_adapter.pipe_distance_definition_is_legacy(ews):
            out["ews"] = {k: v for k, v in ews.items() if k != _PIPE_DEFINITION_KEY}
    return out


def inputs_key(inputs) -> str | None:
    """A key of ``inputs`` for comparisons (None when not known).

    Each plant's ``options`` (the Active / Simulation / Optimization ticks) are
    left out: ticking another calculation does not change a plant's inputs.  So
    are the demand keys that do not change a run (``_DEMAND_DISPLAY_KEYS``; domestic
    hot water and "Repeat the last year" while they are off, an empty value of the peak
    loads, the conversion keys of batch T2 at their legacy-equivalent values,
    :func:`_demand_inputs`), a blank freezing point of the fluid
    (``_FREEZING_POINT_FIELD``), the flow keys of the soil and flow batch at their
    defaults (a blank cooling spread, the variable flow off, a blank or 10 % minimum
    flow, :func:`_thermo_inputs`), the definition of the pipe distance when it is the
    meaning of before T2 (``gui_adapter.pipe_distance_definition_is_legacy``) and the
    Darcy velocity q of the subsurface (``_DARCY_KEY``, batch T3: no run reads it; batch P1
    also k_f and i, ``_GROUNDWATER_INFO_KEYS``) in the site's and every plant's subsurface.
    Batch P1: a plant's fluid-limit entry at the value of before (the BHE outlet,
    :func:`_fluid_limits_inputs`) and the demand key "peak_dhw_included"
    unless it is True with hot water on and a heating peak are left out too, and so are the
    subsurface keys "geo_input" / "gradient_k100" (``_GEO_KEYS``, not read since batch P3).
    Layer λ / cᵥ that are not stored count with their library values
    (:func:`_layer_values_filled`).  ``inputs`` may be a project dict itself
    (no copy is needed: nothing in it is changed).
    """
    if not inputs:
        return None
    arrays = {str(k): _plant_inputs(v) for k, v in (inputs.get("arrays") or {}).items()}
    site = inputs.get("site") or {}
    if isinstance(site, dict) and isinstance(site.get("subsurface"), dict):
        site = {**site, "subsurface": _subsurface_inputs(site["subsurface"])}
    data = _layer_values_filled(
        {
            "arrays": arrays,
            "site": site,
            "timeline": inputs.get("timeline") or {},
        }
    )
    dump = dict(sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    try:
        text = json.dumps(data, **dump)
    except TypeError:  # keys of mixed types cannot be sorted: as a JSON copy has them (str)
        text = json.dumps(json.loads(json.dumps(data, ensure_ascii=False, default=str)), **dump)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def active_systems(inputs) -> tuple:
    """The numbers (str) of the plants of ``inputs`` whose Active is ticked, sorted."""
    arrays = (inputs or {}).get("arrays") if isinstance(inputs, dict) else None
    return tuple(
        sorted(
            str(index)
            for index, states in (arrays or {}).items()
            if isinstance(states, dict) and (states.get("options") or {}).get("aktiv")
        )
    )


def same_inputs(run, key, inputs=None) -> bool:
    """The run started with the inputs of ``key`` (False when either is not known).

    With ``inputs`` (those of ``key``) the set of active systems counts too (batch P3,
    decision 8: every active system takes part in every calculation, so another set makes
    the results outdated); the ticks stay out of :func:`inputs_key` itself."""
    mine = (run or {}).get("inputs_key")
    if not (bool(mine) and bool(key) and mine == key):
        return False
    started = (run or {}).get("inputs")
    if inputs is not None and isinstance(started, dict):
        return active_systems(started) == active_systems(inputs)
    return True


def set_inputs(run: dict, inputs) -> dict:
    """Give ``run`` its ``inputs`` (and key); each plant's states then come from them."""
    run["inputs"] = inputs
    run["inputs_key"] = inputs_key(inputs)
    for index, entry in (run.get("plants") or {}).items():
        states = plant_states(run, index)
        if states is not None:
            entry["array_states"] = states
    if run.get("array_index") is not None:
        states = plant_states(run, run["array_index"])
        if states is not None:
            run["array_states"] = states
    return run


def plant_states(run, index):
    """Plant ``index``'s inputs (states) the run used, None when not known."""
    arrays = ((run or {}).get("inputs") or {}).get("arrays") or {}
    return arrays.get(str(index))


def plant_years(run, index):
    """Plant ``index``'s years (end - start) on the run's timeline, None when not known."""
    entry = (((run or {}).get("inputs") or {}).get("timeline") or {}).get(str(index))
    if not entry:
        return None
    try:
        start = int(entry.get("start") or 0)
        end = int(entry.get("end") or 0)
    except (AttributeError, TypeError, ValueError):
        return None
    return end - start if 0 <= start < end else None


def has_opt(run) -> bool:
    """The run has an optimization result (flat, or a plant of a joint run)."""
    run = run or {}
    if run.get("opt") is not None:
        return True
    return any(e.get("opt") is not None for e in (run.get("plants") or {}).values())


def has_results(run) -> bool:
    """The cache holds a run with a result."""
    run = run or {}
    return run.get("sim") is not None or run.get("opt") is not None or bool(run.get("plants"))


# ---------------------------------------------------------------------------
# stored form
# ---------------------------------------------------------------------------
def encode_run(run: dict) -> dict:
    """The run as a record for a scenario (a copy; built once, kept in "record")."""
    if run.get("record") is None:
        run["record"] = _build_record(run)
    return copy.deepcopy(run["record"])


def _build_record(run: dict) -> dict:
    soil = rr.SoilFieldTable()

    def sim_of(sim):
        if sim is None:
            return None
        return rr.encode_simulation(sim, soil.index_of(getattr(sim, "soil_field", None)))

    def opt_of(opt):
        if opt is None:
            return None
        return rr.encode_optimization(opt, soil.index_of(getattr(opt, "final_soil_field", None)))

    notes = run.get("opt_notes") or run.get("sim_notes") or {}
    groups = {group: list(notes.get(group) or []) for group in _NOTE_GROUPS}
    record = {
        "format": rr.FORMAT,
        "run_id": run.get("run_id"),
        "kind": run.get("kind"),
        "finished_utc": run.get("finished_utc"),
        "array_index": run.get("array_index"),
        "array_name": run.get("array_name"),
        "log_path": run.get("opt_log_path") or run.get("sim_log_path"),
        "notes": {group: [_note_text(n) for n in items] for group, items in groups.items()},
        "sim": None,
        "opt": None,
    }
    if any(isinstance(encode_note(n), dict) for items in groups.values() for n in items):
        # the notes' messages (batch T3): shown again in the language of the moment
        record["notes_msg"] = {group: [encode_note(n) for n in items]
                               for group, items in groups.items()}
    plants = run.get("plants") or {}
    if plants:
        main = run.get("array_index")
        record["main_plant"] = main if main in plants else next(iter(sorted(plants)))
        record["plants"] = {
            str(index): {
                "name": entry.get("name"),
                "array_name": entry.get("array_name"),
                "violations": plain(list(entry.get("violations") or [])),
                "limits": plain(entry.get("limits")),
                "sim": sim_of(entry.get("sim")),
                "opt": opt_of(entry.get("opt")),
            }
            for index, entry in sorted(plants.items())
        }
    else:
        record["sim"] = sim_of(run.get("sim"))
        record["opt"] = opt_of(run.get("opt"))
    record["soil_fields"] = soil.encoded
    return record


_NOTE_GROUPS = ("setup", "run")


def _note_text(note) -> str:
    """A note as the text of a record (the text shown when it was made)."""
    return str.__str__(note) if isinstance(note, str) else str(note)


def _decoded_notes(record: dict) -> dict:
    """``{"setup", "run"}`` of a record in the app language: each note made again from its
    message (``"notes_msg"``, :func:`backend.i18n.decode_note`) when the record has one per
    text, else the texts as stored (a record saved before T3 keeps its language)."""
    stored = record.get("notes") or {}
    messages = record.get("notes_msg")
    messages = messages if isinstance(messages, dict) else {}
    out = {}
    for group in _NOTE_GROUPS:
        texts = list(stored.get(group) or [])
        coded = messages.get(group)
        if isinstance(coded, list) and len(coded) == len(texts):
            texts = [decode_note(m, t) for m, t in zip(coded, texts)]
        out[group] = texts
    return out


def _decode_pair(sim_enc, opt_enc, soil_fields):
    sim = rr.decode_simulation(sim_enc, soil_fields)
    opt = rr.decode_optimization(opt_enc, soil_fields, simulation=sim)
    if opt is not None and opt.metadata.get("simulation_status") == _PENDING:
        # not this session's run: its final layout is not being simulated any more
        opt.metadata["simulation_status"] = _CANCELLED
    return sim, opt


def decode_run(record: dict) -> dict:
    """The cache of a stored run (``inputs`` not set: the caller gives the version's).

    Raises ValueError for a record of an unknown format.
    """
    rr.check_format(record)
    soil_fields = rr.decode_soil_fields(record.get("soil_fields"))
    kind = record.get("kind")
    run = empty()
    run.update(
        run_id=record.get("run_id"),
        kind=kind,
        finished_utc=record.get("finished_utc"),
        array_index=record.get("array_index"),
        array_name=record.get("array_name"),
        record=copy.deepcopy(record),
    )
    log_path = record.get("log_path")
    log_path = log_path if log_path and os.path.isfile(log_path) else None
    notes = _decoded_notes(record)
    plants = {}
    for key, entry in (record.get("plants") or {}).items():
        sim, opt = _decode_pair(entry.get("sim"), entry.get("opt"), soil_fields)
        plants[int(key)] = {
            "sim": sim,
            "opt": opt,
            "name": entry.get("name"),
            "array_name": entry.get("array_name"),
            "array_states": None,
            "violations": list(entry.get("violations") or []),
            "limits": entry.get("limits"),
        }
    if plants:
        main = _main_plant(record)
        entry = plants[main]
        run.update(
            plants=plants,
            sim=entry["sim"],
            opt=entry["opt"],
            array_index=main,
            array_name=entry.get("array_name") or record.get("array_name"),
        )
    else:
        sim, opt = _decode_pair(record.get("sim"), record.get("opt"), soil_fields)
        run.update(sim=sim, opt=opt)
    run.update(sim_log_path=log_path, sim_notes=notes)
    if kind != "simulation":
        run.update(opt_log_path=log_path, opt_notes=copy.deepcopy(notes))
    return run


def _main_plant(record: dict):
    """The main plant (int) of a joint run's record: its ``main_plant`` when that
    is one of its plants, else the plant with the lowest number (None: no plants)."""
    numbers = sorted(int(k) for k in (record.get("plants") or {}))
    if not numbers:
        return None
    try:
        main = int(record.get("main_plant"))
    except (TypeError, ValueError):
        return numbers[0]
    return main if main in numbers else numbers[0]


def _peak_series(enc) -> dict | None:
    """The temperatures at the peak loads of a stored simulation as arrays, as
    ``gui.core.plots.peak_series`` gives them (None: the run had no peaks)."""
    peaks = rr.decode_peaks(enc)
    if peaks is None or not len(peaks):
        return None
    return {
        "t": peaks.time_years,
        "kind": peaks.kind,
        "month": peaks.month,
        "year": peaks.year,
        "hours": peaks.hours,
        "load_w": peaks.load_w,
        "outlet": peaks.outlet,
        "inlet": peaks.inlet,
    }


def series_of(record: dict, plant_index=None) -> dict:
    """``{"t", "inlet", "outlet", "mean", "years"}`` of a stored run's fluid series ({}: none),
    ``"peaks"`` (the temperatures at the peak loads) when the run had peaks, and ``"flow"``
    (the total mass flow of the kept samples [kg/s], 0 = pump off) when it had a variable
    flow (the soil and flow batch), and ``"reference"``: where the run checked the fluid
    limits ("outlet", "inlet" or "mean"; batch P1, ``rr.series_reference``: "outlet" for a
    record written before it), so a chart knows which curve the limits refer to.

    Plant ``plant_index`` of a joint run ({} when that plant has none: another
    plant's curves are not shown in its place), else the run's own series (a
    joint run's main plant, :func:`_main_plant`, when no plant is given).
    """
    record = record or {}
    plants = record.get("plants") or {}
    if plants:
        key = _main_plant(record) if plant_index is None else plant_index
        enc = (plants.get(str(key)) or {}).get("sim")
    else:
        enc = record.get("sim")
    if enc is None:
        return {}
    t, inlet, outlet = rr.decode_series(enc["series"])
    out = {
        "t": t,
        "inlet": inlet,
        "outlet": outlet,
        "mean": (inlet + outlet) / 2.0,
        "years": enc.get("years"),
        "reference": rr.series_reference(enc["series"]),
    }
    peaks = _peak_series(enc.get("peaks"))
    if peaks is not None:
        out["peaks"] = peaks
    flow = rr.decode_series_flow(enc["series"])
    if flow is not None:
        out["flow"] = flow
    return out


def _opt_state(opt, violations) -> str:
    meta = getattr(opt, "metadata", None) or {}
    if meta.get("simulation_status") == _PENDING and meta.get("simulation") is None:
        return "pending"
    if meta.get("cancelled"):
        return "cancelled"
    if violations:
        return "limits"
    return "converged" if getattr(opt, "success", False) else "not converged"


def summary(run) -> dict:
    """Key figures of the run for the Summary column of the scenario list."""
    run = run or {}
    sim, opt = run.get("sim"), run.get("opt")
    out = {"kind": run.get("kind")}
    plants = run.get("plants") or {}
    if plants:
        out["plants"] = len(plants)
    try:
        if opt is not None:
            out["n_boreholes"] = int(opt.n_boreholes)
            out["length_m"] = round(float(opt.optimal_length), 2)
        elif sim is not None:
            out["n_boreholes"] = int(sim.n_boreholes)
            out["length_m"] = round(float(sim.length), 2)
        if sim is not None:
            # with peak loads: the design values (series and peaks), then the series alone
            out["t_out_min"] = round(float(sim.min_mean_fluid_temperature), 2)
            out["t_out_max"] = round(float(sim.max_mean_fluid_temperature), 2)
            if getattr(sim, "peaks", None) is not None:
                out["t_out_series_min"] = round(float(sim.min_outlet_series), 2)
                out["t_out_series_max"] = round(float(sim.max_outlet_series), 2)
        if opt is not None:
            entry = plants.get(run.get("array_index")) if plants else None
            violations = (
                entry.get("violations")
                if entry is not None
                else (opt.metadata or {}).get("violations")
            )
            out["optimization"] = _opt_state(opt, violations)
            meta = opt.metadata or {}
            status = meta.get("simulation_status")
            if meta.get("simulation") is None and status in (_CANCELLED, _FAILED):
                # the final layout was not simulated: no fluid temperatures
                out["final_simulation"] = status
    except (TypeError, ValueError, AttributeError):
        pass
    return plain(out)  # a value that is not finite as None


def settle_loaded_versions(project) -> None:
    """Summaries of the versions in a project file that was just read.

    A version saved while its final layout was still being simulated keeps
    "optimization=pending" in the file when the project was saved before the
    simulation arrived.  Nothing runs for a project that was just read
    (:func:`decode_run` reads such a run as cancelled), so the Summary is made
    again from the stored run.
    """
    for version in (project or {}).get("versions") or []:
        if not isinstance(version, dict) or not version.get("run"):
            continue
        summ = version.get("summary")
        if not isinstance(summ, dict) or summ.get("optimization") != _PENDING:
            continue
        try:
            version["summary"] = summary(decode_run(version["run"]))
        except Exception:
            _log.warning(
                "the summary of scenario %s could not be made again",
                version.get("id"),
                exc_info=True,
            )
