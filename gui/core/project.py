# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Project persistence — save/load an OptiGeoS project to a ``.optigeos`` file.

A project bundles its metadata (name, customer, address, project number,
location), the per-array configuration state (Anlage 1..3), the data the
plants share (``site``: the subsurface of the common ground) and the start and
end year of each plant on the timeline (``timeline``), so a saved project fully
restores on reload.  The timeline is a plant's duration: the simulation
parameters and the optimization settings show it and write a change back to it.
The colour of each system (``system_colors``: ``{"1": "teal", ...}``, see
:mod:`gui.core.system_colors`) is display only: it is no calculation input, a
scenario does not store it, and a project without it shows the default
colours.  The same holds for the photos and plans of each system (``photos``, see
:mod:`gui.core.photos`; stored inside the file) and the report's settings (``report``:
the document, its chosen parts, the recommended variant and the report details,
:func:`report_settings`, :mod:`gui.core.report_details`).  The file is plain JSON.

File paths in a project (a load profile, a T-log: :data:`PATH_KEYS`) are absolute in
memory.  On disk (batch T3) a file in the project's folder or below is written relative
to it with "/" (``01_Simulation/tlog.csv``), so a project folder can be moved or copied
with its data; a file elsewhere (another folder, drive or share) stays absolute.  Older
files with absolute paths load unchanged.

Damaged and foreign files (batch P1, ROB-20): :func:`load_project` reads UTF-8 with or
without a byte order mark and raises :class:`ProjectFileError` (a kind and a plain
message) for a file that is missing, may not be read, is no JSON, is no OptiGeoS project
or has a part of the wrong type (:func:`check_structure`; a wrong optional key is
repaired with a log line).  :func:`version_note` says when a newer version saved the
file.  Saving (ROB-21) never destroys the file on disk: :func:`save_project` writes the
whole text to ``<file>.saving`` first and only then replaces the file;
:func:`describe_save_error` turns a failed save into a plain message.  Both functions add
the file to the recent projects unless called with ``recent=False`` (the recovery copies
of :mod:`gui.core.recovery`, batch P2).
"""

from __future__ import annotations

import copy
import errno
import json
import logging
import math
import os
import re
from datetime import datetime, timezone
from typing import Iterator

from PySide6.QtCore import QCoreApplication, QStandardPaths

from gui.core import paths, settings

_log = logging.getLogger(__name__)

PROJECT_EXT = ".optigeos"
# "0.2" (batch 9): new defaults (d_min 6 m, worst-depth soil check, 50 years, a soil
# check without the map); "0.3" (batch 12): domestic hot water enters the calculation
# (off by default).  A project of an earlier version gets the values it computed with
# written in when it is loaded (:func:`migrate_legacy_defaults`)
PROJECT_VERSION = "0.3"
LEGACY_VERSION = "0.1"
# the version that brought the batch-9 defaults (:func:`migrate_plant_states` below it)
BATCH9_VERSION = "0.2"

# start and end year of each plant on the project window's timeline, until set: 50 years
# from year 0 for every system (owner's test, 23 Nov 2026; system 1 had 20 -> 70 before,
# a saved project keeps the timeline it stores)
TIMELINE_DEFAULTS = {"1": ("0", "50"), "2": ("0", "50"), "3": ("0", "50")}
# the defaults up to batch 8, for projects saved then without a timeline
LEGACY_TIMELINE_DEFAULTS = {"1": ("20", "70"), "2": ("0", "70"), "3": ("0", "50")}
# the min. distance between boreholes [m] a blank field meant up to batch 8 (the template's
# ``constraints.d_min``), written into older plants that have none
LEGACY_D_MIN = "8"
# the depth rule of an optimization's soil limit up to batch 8 when none was saved
LEGACY_SOIL_DEPTH_MODE = "moving"
# where the fluid temperature limits apply in the plants of a NEW project (owner decision 1,
# 5 Dec 2026: the BHE inlet = heat pump outlet); a plant saved without the entry keeps the
# BHE outlet, so stored projects compute as before
NEW_PROJECT_FLUID_REFERENCE = "inlet"


def default_meta(name: str = "Neues Projekt") -> dict:
    """Return empty project metadata, using the configured map location."""
    lat, lon = settings.project_ref_latlon()
    return {
        "name": name,
        "customer": "",
        "address": "",
        "project_number": "",
        "lat": lat,
        "lon": lon,
    }


def new_plant_states() -> dict:
    """The inputs of a plant of a new project: only where the fluid limits apply
    (:data:`NEW_PROJECT_FLUID_REFERENCE`); everything else is set in the forms."""
    return {"fluid_limits": {"reference": NEW_PROJECT_FLUID_REFERENCE}}


def new_project(meta: dict | None = None) -> dict:
    """Return a new project with three plant arrays, empty but for where the fluid limits
    apply (:func:`new_plant_states`)."""
    return {
        "version": PROJECT_VERSION,
        "meta": meta or default_meta(),
        "arrays": {key: new_plant_states() for key in ("1", "2", "3")},
        "versions": [],
        "_version_counter": 0,
    }


# ============================================================================
# Damaged and foreign files (batch P1: ROB-20, ROB-21)
# ============================================================================
#: the sections of a plant's state (each a dict when present)
PLANT_SECTIONS = (
    "config",
    "demand",
    "wp",
    "subsurface",
    "ews",
    "options",
    "boundary",
    "optimization",
    "simparams",
    "fluid_limits",
)
#: optional lists inside a plant's sections: ``(section, key)``; a wrong value is removed
_PLANT_LISTS = (("config", "table_data"), ("subsurface", "layers"), ("demand", "profile_values"))
#: the GeoJSON types that mark a file as GeoJSON (a plot area or BHE positions)
_GEOJSON_TYPES = ("FeatureCollection", "Feature")
#: the temporary file a save writes first (``<file>.saving`` in the same folder)
SAVING_SUFFIX = ".saving"
#: characters Windows does not allow in a file name (:func:`safe_file_name`)
_UNSAFE_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
# Windows' "disk full" errors (ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL)
_DISK_FULL_WINERRORS = (39, 112)


def _tr(text: str) -> str:
    return QCoreApplication.translate("ProjectFile", text)


def _fill(text: str, *values) -> str:
    """``text`` with ``%1``, ``%2``, … replaced by ``values`` in one pass (a value that
    holds "%2" itself stays as it is)."""

    def value(match):
        index = int(match.group(1)) - 1
        return str(values[index]) if 0 <= index < len(values) else match.group(0)

    return re.sub(r"%(\d)", value, text)


def _shown_path(path) -> str:
    """``path`` as the messages show it (the system's separators)."""
    return os.path.normpath(str(path)) if path else ""


def _section_name(key: str) -> str:
    """The name the program shows for a plant's section ``key`` (the key itself in quotes
    for one it does not name)."""
    names = {
        "config": QCoreApplication.translate("ProjectFile", "System configuration"),
        "demand": QCoreApplication.translate("ProjectFile", "Heating / cooling demand"),
        "wp": QCoreApplication.translate("ProjectFile", "Heat pump"),
        "subsurface": QCoreApplication.translate("ProjectFile", "Subsurface"),
        "ews": QCoreApplication.translate("ProjectFile", "BHE"),
        "options": QCoreApplication.translate("ProjectFile", "Active / Simulation / Optimization"),
        "boundary": QCoreApplication.translate("ProjectFile", "Optimization parameters"),
        "optimization": QCoreApplication.translate("ProjectFile", "Optimization parameters"),
        "simparams": QCoreApplication.translate("ProjectFile", "Simulation parameters"),
        "fluid_limits": QCoreApplication.translate("ProjectFile", "Fluid temperature limits"),
    }
    return names.get(key, f'"{key}"')


def _part_text(part) -> str:
    """The part of a project named in the "damaged" message: ``part`` is the key path
    (``("arrays", "1", "config")`` -> "BHE system 1: System configuration")."""
    part = tuple(str(key) for key in (part or ()))
    if not part:
        return QCoreApplication.translate("ProjectFile", "the file's structure")
    head = part[0]
    if head == "meta":
        return QCoreApplication.translate("ProjectFile", "Project details")
    if head == "versions":
        return QCoreApplication.translate("ProjectFile", "Scenarios")
    if head == "arrays":
        if len(part) == 1:
            return QCoreApplication.translate("ProjectFile", "BHE systems")
        system = _fill(QCoreApplication.translate("ProjectFile", "BHE system %1"), part[1])
        return system if len(part) == 2 else f"{system}: {_section_name(part[2])}"
    return '"' + ".".join(part) + '"'


class ProjectFileError(Exception):
    """A project file that cannot be opened: ``kind`` (one of :data:`KINDS`), ``path``,
    ``detail`` (technical: the JSON error with its line, the system's error text; for the
    log and "Show details", never in :meth:`message`), ``part`` (``damaged``: the key path
    of the part that cannot be read) and ``geojson`` (``not_project``: the file is GeoJSON).
    ``str(error)`` is :meth:`message`, so a caller that shows ``str(exc)`` shows the plain
    text."""

    KINDS = ("not_found", "no_access", "unreadable", "not_project", "damaged")

    def __init__(self, kind, path, detail="", *, part=(), geojson=False):
        self.kind = kind if kind in self.KINDS else "unreadable"
        self.path = path
        self.detail = str(detail or "")
        self.part = tuple(part or ())
        self.geojson = bool(geojson)
        super().__init__(self.kind, path, self.detail)

    def technical(self) -> str:
        """The kind, the path and the detail (for the log and "Show details")."""
        part = f" [{'.'.join(str(key) for key in self.part)}]" if self.part else ""
        return f"{self.kind}{part}: {self.path}: {self.detail}".rstrip(": ")

    def message(self) -> str:
        """The plain message for the user, in the language of the program."""
        shown = _shown_path(self.path)
        if self.kind == "not_found":
            text = QCoreApplication.translate(
                "ProjectFile",
                '"%1" no longer exists (moved, renamed, or on a drive that is not connected).',
            )
        elif self.kind == "no_access":
            text = QCoreApplication.translate(
                "ProjectFile",
                'OptiGeoS may not read "%1". Copy the file to a folder of your own and open '
                "it there.",
            )
        elif self.kind == "not_project" and self.geojson:
            text = QCoreApplication.translate(
                "ProjectFile",
                '"%1" is a GeoJSON file, not an OptiGeoS project. To use it, open a project '
                "and import the file in the System configuration.",
            )
        elif self.kind == "not_project":
            text = QCoreApplication.translate("ProjectFile", '"%1" is not an OptiGeoS project file.')
        elif self.kind == "damaged":
            text = QCoreApplication.translate(
                "ProjectFile",
                '"%1" is an OptiGeoS project, but part of it cannot be read (%2). The file '
                "may have been changed outside OptiGeoS.",
            )
            return _fill(text, shown, _part_text(self.part))
        else:  # unreadable
            text = QCoreApplication.translate(
                "ProjectFile",
                '"%1" cannot be read: the file is damaged or is not an OptiGeoS project file. '
                "It may have been cut off while it was copied or saved.",
            )
        return _fill(text, shown)

    def __str__(self) -> str:
        return self.message()


def _is_geojson(data) -> bool:
    return isinstance(data, dict) and data.get("type") in _GEOJSON_TYPES


def check_structure(data, path="") -> list:
    """Check that ``data`` (a project file as read) has the structure the program needs,
    in place; returns the key paths of the optional parts repaired (``[]``: nothing).

    * The top level is a dict with ``arrays`` or ``meta`` (GeoJSON or other JSON:
      :class:`ProjectFileError` ``not_project``).
    * ``meta`` is a dict; ``arrays`` a dict of plants with digit keys, each a dict whose
      sections (:data:`PLANT_SECTIONS`) are dicts; ``versions`` a list.  A wrong one is
      ``damaged``, naming the part (``null`` at a plant's section counts as absent: it is
      removed; ``versions`` ``null`` becomes no scenarios).
    * Optional: ``config.table_data``, ``subsurface.layers`` and
      ``demand.profile_values`` lists, ``timeline`` and ``site`` (and their entries,
      ``site.subsurface``) dicts, the scenario entries dicts, ``_version_counter`` a whole
      number.  A wrong one is removed (the counter: the number of scenarios) with a log
      line, so the project opens as if it had never been there.
    """
    if not isinstance(data, dict) or _is_geojson(data) or not ("arrays" in data or "meta" in data):
        kind = type(data).__name__
        raise ProjectFileError(
            "not_project", path, f"top level: {kind} without arrays / meta",
            geojson=_is_geojson(data),
        )
    repaired = []

    def damaged(part, value):
        raise ProjectFileError(
            "damaged", path, f"{'.'.join(map(str, part))} is a {type(value).__name__}", part=part
        )

    def drop(holder, key, where, value):
        holder.pop(key, None)
        repaired.append(where)
        _log.warning(
            "project file %s: %s is a %s, not as expected; removed",
            path, where, type(value).__name__,
        )

    if "meta" in data and not isinstance(data["meta"], dict):
        damaged(("meta",), data["meta"])
    arrays = data.get("arrays")
    if "arrays" in data and not isinstance(arrays, dict):
        damaged(("arrays",), arrays)
    for key, plant in list((arrays or {}).items()):
        if not str(key).isdigit() or not isinstance(plant, dict):
            damaged(("arrays", key), plant)
        for section in PLANT_SECTIONS:
            if section not in plant:
                continue
            value = plant[section]
            if value is None:
                drop(plant, section, f"arrays.{key}.{section}", value)
            elif not isinstance(value, dict):
                damaged(("arrays", key, section), value)
        for section, name in _PLANT_LISTS:
            holder = plant.get(section)
            if isinstance(holder, dict) and name in holder and not isinstance(holder[name], list):
                drop(holder, name, f"arrays.{key}.{section}.{name}", holder[name])
    versions = data.get("versions")
    if "versions" in data and versions is None:  # null: no scenarios
        data["versions"] = versions = []
        repaired.append("versions")
        _log.warning("project file %s: versions is null; no scenarios", path)
    elif "versions" in data and not isinstance(versions, list):
        damaged(("versions",), versions)
    if isinstance(versions, list):
        for index in range(len(versions) - 1, -1, -1):
            if not isinstance(versions[index], dict):
                repaired.append(f"versions[{index}]")
                _log.warning(
                    "project file %s: scenario entry %d is a %s; removed",
                    path, index, type(versions[index]).__name__,
                )
                del versions[index]
    counter = data.get("_version_counter")
    if "_version_counter" in data and (isinstance(counter, bool) or not isinstance(counter, int)):
        # at least the highest "v<n>" id: the next scenario must not repeat an id
        numbers = [len(versions) if isinstance(versions, list) else 0]
        for entry in versions if isinstance(versions, list) else ():
            found = re.fullmatch(r"v(\d+)", str(entry.get("id", "")))
            if found:
                numbers.append(int(found.group(1)))
        data["_version_counter"] = max(numbers)
        repaired.append("_version_counter")
        _log.warning("project file %s: _version_counter %r replaced", path, counter)
    for top in ("timeline", "site"):
        if top in data and not isinstance(data[top], dict):
            drop(data, top, top, data[top])
    for key, entry in list((data.get("timeline") or {}).items()):
        if not isinstance(entry, dict):
            drop(data["timeline"], key, f"timeline.{key}", entry)
    site = data.get("site") or {}
    if "subsurface" in site and site["subsurface"] is not None:
        shared = site["subsurface"]
        if not isinstance(shared, dict):
            drop(site, "subsurface", "site.subsurface", shared)
        elif "layers" in shared and not isinstance(shared["layers"], list):
            drop(shared, "layers", "site.subsurface.layers", shared["layers"])
    return repaired


def version_note(project, path=None):
    """The note for a project saved by a newer version of OptiGeoS (its ``version`` above
    :data:`PROJECT_VERSION`), naming ``path`` (else the project's name); None for any
    other project.  The callers show it when the project opens."""
    stored = (project or {}).get("version") if isinstance(project, dict) else None
    if stored is None or _version_tuple(stored) <= _version_tuple(PROJECT_VERSION):
        return None
    name = _shown_path(path) if path else ((project.get("meta") or {}).get("name") or "")
    text = QCoreApplication.translate(
        "ProjectFile",
        '"%1" was saved by a newer version of OptiGeoS (%2; this version reads up to %3). '
        "Inputs this version does not know are not shown and are lost if you save the "
        "project here.",
    )
    return _fill(text, name, stored, PROJECT_VERSION)


def _disk_full(exc) -> bool:
    return getattr(exc, "errno", None) == errno.ENOSPC or (
        getattr(exc, "winerror", None) in _DISK_FULL_WINERRORS
    )


def _value_reason(exc) -> str:
    """The value json could not write, short ("type set"), else the error's text."""
    found = re.search(r"Object of type (\w+) is not JSON serializable", str(exc))
    if found:
        return _fill(QCoreApplication.translate("ProjectFile", "type %1"), found.group(1))
    return str(exc)[:200]


def describe_save_error(exc, path):
    """``(kind, text, offer_save_as)`` for a save of ``path`` that raised ``exc``: the kind
    ("no_access", "no_folder", "disk_full", "io_error", "bad_value", "error"), the plain
    message, and whether to offer saving in another folder.  :func:`save_project` leaves
    the file on disk unchanged in each case."""
    shown = _shown_path(path)
    if isinstance(exc, PermissionError):
        text = QCoreApplication.translate(
            "ProjectFile",
            'OptiGeoS may not write to "%1": the file is write-protected or open in another '
            "program, or you have no write permission in this folder. Save the project in "
            "another folder?",
        )
        return "no_access", _fill(text, shown), True
    if isinstance(exc, FileNotFoundError):
        text = QCoreApplication.translate(
            "ProjectFile",
            'The folder of "%1" no longer exists (a moved folder or a drive that is not '
            "connected). Save the project in another folder?",
        )
        return "no_folder", _fill(text, shown), True
    if isinstance(exc, OSError) and _disk_full(exc):
        text = QCoreApplication.translate(
            "ProjectFile",
            'The disk of "%1" is full. Free some space or save the project in another folder.',
        )
        return "disk_full", _fill(text, shown), True
    if isinstance(exc, OSError):
        text = QCoreApplication.translate(
            "ProjectFile", "The project could not be saved (%2). The file on disk was not changed."
        )
        return "io_error", _fill(text, shown, exc.strerror or str(exc)), False
    if isinstance(exc, (TypeError, ValueError)):
        text = QCoreApplication.translate(
            "ProjectFile",
            "The project could not be saved: it holds a value that cannot be stored (%2). "
            "The file on disk was not changed. Please send the log file to the developers.",
        )
        return "bad_value", _fill(text, shown, _value_reason(exc)), False
    text = QCoreApplication.translate(
        "ProjectFile", "The project could not be saved (%2). The file on disk was not changed."
    )
    # never the exception's class name (an empty text, e.g. MemoryError): the log has it
    reason = str(exc)[:200] or QCoreApplication.translate("ProjectFile", "an unexpected error")
    return "error", _fill(text, shown, reason), False


def _usable_folder(folder) -> bool:
    """``folder`` exists and is not the program folder (or a folder in it)."""
    if not folder or not os.path.isdir(folder):
        return False
    program = os.path.normcase(os.path.abspath(paths.project_root()))
    here = os.path.normcase(os.path.abspath(folder))
    return here != program and not here.startswith(program.rstrip(os.sep) + os.sep)


def default_project_folder(current_path=None) -> str:
    """The folder a file dialog for projects starts in: the folder of ``current_path`` (the
    project open), else that of the newest project of the recent list, else the user's
    Documents folder (the home folder without one); never the program folder or a folder
    in it (it may be write-protected)."""
    candidates = []
    if current_path:
        candidates.append(os.path.dirname(os.path.abspath(str(current_path))))
    try:
        recent_list = list(settings.get("recent_projects", []) or [])
    except Exception:  # pylint: disable=broad-except  # no settings: the next candidate
        _log.warning("the recent projects could not be read", exc_info=True)
        recent_list = []
    for recent in recent_list:
        if isinstance(recent, str) and recent:
            candidates.append(os.path.dirname(os.path.abspath(recent)))
    for folder in candidates:
        if _usable_folder(folder):
            return folder
    documents = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
    if _usable_folder(documents):
        return os.path.normpath(documents)
    return os.path.expanduser("~")


def safe_file_name(name) -> str:
    """``name`` as a file name: each character Windows does not allow (``\\ / : * ? " < >
    |`` and control characters) becomes "_"."""
    return _UNSAFE_NAME.sub("_", str(name or ""))


# ============================================================================
# File paths in a project (relative to the project file on disk)
# ============================================================================
#: ``(section, key)`` of every file path a plant state or the site holds: the load
#: profile of the demand window and the T-log of the subsurface
PATH_KEYS = (("demand", "profile_path"), ("subsurface", "tlog_path"))
# a Windows drive ("C:", "C:\\x") or a path starting at a root or a share ("\\x", "/x",
# "\\\\server"): never joined to a folder, on any system
_ROOTED = re.compile(r"^(?:[A-Za-z]:|[\\/])")


def path_slots(project) -> Iterator[tuple[dict, str]]:
    """Every file path of ``project`` as ``(container, key)`` (``container[key]`` is a
    non-empty text): the plants' and the site's sections of :data:`PATH_KEYS`, also those
    of every scenario version's snapshot."""

    def slots_of(state):
        if not isinstance(state, dict):
            return
        holders = []
        if isinstance(state.get("arrays"), dict):
            holders += [plant for plant in state["arrays"].values() if isinstance(plant, dict)]
        if isinstance(state.get("site"), dict):
            holders.append(state["site"])
        for holder in holders:
            for section, key in PATH_KEYS:
                part = holder.get(section)
                if isinstance(part, dict) and isinstance(part.get(key), str) and part[key]:
                    yield part, key

    if not isinstance(project, dict):
        return
    yield from slots_of(project)
    for version in project.get("versions") or []:
        if isinstance(version, dict):
            yield from slots_of(version.get("snapshot"))


def _rooted(path: str) -> bool:
    return bool(_ROOTED.match(path)) or os.path.isabs(path)


def relative_path(path: str, folder: str) -> str:
    """``path`` relative to ``folder`` with "/" when the file is in ``folder`` or below
    (``"a/b.csv"``); any other path (another folder, drive or share, an empty text, an
    already relative path) is returned unchanged."""
    if not isinstance(path, str) or not path or not folder or not _rooted(path):
        return path
    try:
        rel = os.path.relpath(os.path.normpath(path), os.path.normpath(folder))
    except ValueError:  # another drive (Windows)
        return path
    if rel in (os.curdir, os.pardir) or _rooted(rel) or rel.startswith(os.pardir + os.sep):
        return path
    return rel.replace(os.sep, "/")


def absolute_path(path: str, folder: str) -> str:
    """``path`` read from a project file in ``folder``: a relative path joined to the
    folder (normalised); an absolute path, a drive ("X:\\…") or a share is unchanged."""
    if not isinstance(path, str) or not path or not folder or _rooted(path):
        return path
    return os.path.normpath(os.path.join(folder, path))


def _project_folder(path: str) -> str:
    return os.path.dirname(os.path.abspath(path))


def _write_replacing(path: str, text: str) -> None:
    """Write ``text`` to ``path`` so that a failure leaves the file on disk as it was: the
    whole text goes to ``<path>.saving`` in the same folder (flushed to the disk), which
    then replaces ``path``.  On any error the temporary file is removed and the error
    raised again."""
    temporary = path + SAVING_SUFFIX
    created = False
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            created = True
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        if created:
            try:
                os.remove(temporary)
            except OSError:
                _log.warning("the temporary file %s could not be removed", temporary, exc_info=True)
        raise


def save_project(path: str, project: dict, *, recent: bool = True) -> str:
    """Write the project to a JSON file.  File paths in its folder or below are written
    relative to it (:func:`relative_path`); the project in memory keeps them absolute.

    The text is made first and written to ``<file>.saving``, which then replaces the file
    (batch P1, ROB-21): a value that cannot be written, a full disk or a write-protected
    file raise, and the file on disk stays unchanged (:func:`describe_save_error`).
    ``recent=False``: the file does not enter the recent projects (a recovery copy)."""
    if not path.lower().endswith(PROJECT_EXT):
        path += PROJECT_EXT
    folder = _project_folder(path)
    kept = []
    try:
        # the relative forms only while writing (no copy of a project of several MB)
        for container, key in list(path_slots(project)):
            relative = relative_path(container[key], folder)
            if relative != container[key]:
                kept.append((container, key, container[key]))
                container[key] = relative
        text = json.dumps(project, indent=2, ensure_ascii=False)
    finally:
        for container, key, value in kept:
            container[key] = value
    _write_replacing(path, text)
    if recent:
        add_recent(path)
    return path


def _read_project_file(path: str):
    """The JSON of ``path`` (UTF-8, with or without a byte order mark), or
    :class:`ProjectFileError` (not found, no access, unreadable)."""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            text = f.read()
    except FileNotFoundError as exc:
        raise ProjectFileError("not_found", path, exc.strerror or str(exc)) from exc
    except PermissionError as exc:
        raise ProjectFileError("no_access", path, exc.strerror or str(exc)) from exc
    except UnicodeDecodeError as exc:
        detail = f"not UTF-8 text (byte {exc.start}: {exc.reason})"
        raise ProjectFileError("unreadable", path, detail) from exc
    except OSError as exc:
        raise ProjectFileError("unreadable", path, exc.strerror or str(exc)) from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        detail = f"line {exc.lineno}, column {exc.colno}: {exc.msg}"
        raise ProjectFileError("unreadable", path, detail) from exc
    except (ValueError, RecursionError) as exc:
        raise ProjectFileError("unreadable", path, str(exc)) from exc


def load_project(path: str, *, recent: bool = True) -> dict:
    """Read a project from a JSON file (a project of an earlier version gets the values
    it computed with written in, :func:`migrate_legacy_defaults`).  Relative file paths
    become absolute (:func:`absolute_path`).

    A file that cannot be opened as a project raises :class:`ProjectFileError`; wrong
    optional parts are repaired (:func:`check_structure`).  A project of a newer version
    loads (:func:`version_note`).  ``recent=False``: the file does not enter the recent
    projects (a recovery copy)."""
    project = _read_project_file(path)
    repaired = check_structure(project, path)
    if repaired:
        _log.warning("project file %s: repaired %s", path, ", ".join(repaired))
    if isinstance(project, dict):
        folder = _project_folder(path)
        for container, key in list(path_slots(project)):
            container[key] = absolute_path(container[key], folder)
    # a file without a version is older than the version key
    project.setdefault("version", LEGACY_VERSION)
    migrate_legacy_defaults(project)
    project.setdefault("meta", default_meta())
    project.setdefault("arrays", {"1": {}, "2": {}, "3": {}})
    project.setdefault("versions", [])
    project.setdefault("_version_counter", len(project.get("versions", [])))
    # versions saved while a final layout was still being simulated: nothing runs now
    from gui.core import run_cache

    run_cache.settle_loaded_versions(project)
    if recent:
        add_recent(path)
    return project


def stored_years(states: dict):
    """The duration [a] saved in a plant's forms, or None.

    The optimization settings come first when the plant is set to Optimization,
    otherwise the simulation parameters.
    """
    states = states or {}
    options = states.get("options") or {}
    order = (
        ("optimization", "simparams")
        if options.get("optimierung")
        else ("simparams", "optimization")
    )
    for key in order:
        value = (states.get(key) or {}).get("years")
        try:
            years = int(float(str(value).replace(",", ".")))
        except (TypeError, ValueError):
            continue
        if years >= 1:
            return years
    return None


def timeline(project: dict, defaults: dict | None = None) -> dict:
    """``{"1": (start, end), ...}``: each plant's timeline years as typed (text).

    A project saved before the timeline was stored gets the default start and,
    as its end, start plus the duration saved in the plant's forms (the
    defaults when there is none; ``defaults``: :data:`TIMELINE_DEFAULTS` when not
    given; a project of an earlier version has its timeline written in when it is
    loaded, with :data:`LEGACY_TIMELINE_DEFAULTS`).
    """
    saved = project.get("timeline") or {}
    arrays = project.get("arrays") or {}
    out = {}
    for key, (start, end) in (defaults or TIMELINE_DEFAULTS).items():
        entry = saved.get(key)
        if entry:
            out[key] = (str(entry.get("start", start)), str(entry.get("end", end)))
            continue
        years = stored_years(arrays.get(key) or {})
        out[key] = (start, str(int(start) + years) if years else end)
    return out


# --- defaults of an earlier version -------------------------------------------------------
def _version_tuple(text) -> tuple:
    try:
        return tuple(int(part) for part in str(text).split("."))
    except ValueError:
        return (0,)


def _finite_number(value):
    try:
        number = float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _plant_has_data(states: dict) -> bool:
    """The plant has inputs a run (or a neighbour's start layout) can use."""
    return any(states.get(key) for key in ("config", "boundary", "optimization"))


def migrate_plant_states(states: dict) -> list:
    """Write the values a plant saved before batch 9 computed with into its ``states`` (in
    place, only where they are missing), so its results stay the same under the batch-9
    defaults.  Returns the keys written (for the log).

    * ``boundary["d_min"]``: :data:`LEGACY_D_MIN` when blank (or not a number) in a plant
      with data (the new default is 6 m);
    * ``legacy_defaults["soil_depth_mode"]``: :data:`LEGACY_SOIL_DEPTH_MODE` when the
      optimization parameters hold no depth rule (the new default is the worst depth);
    * ``simparams["soil_limit"]`` removed when the ground temperature map was off: the
      check needed the map then (no check), since batch 9 it runs without it.
    """
    written = []
    if not isinstance(states, dict):
        return written
    if _plant_has_data(states):
        boundary = states.get("boundary")
        if not isinstance(boundary, dict):
            boundary = {}
        if _finite_number(boundary.get("d_min")) is None:
            states["boundary"] = {**boundary, "d_min": LEGACY_D_MIN}
            written.append("boundary.d_min")
        opt = states.get("optimization") or {}
        if not opt.get("soil_depth_mode"):
            legacy = dict(states.get("legacy_defaults") or {})
            legacy["soil_depth_mode"] = LEGACY_SOIL_DEPTH_MODE
            states["legacy_defaults"] = legacy
            written.append("legacy_defaults.soil_depth_mode")
    sim = states.get("simparams")
    if isinstance(sim, dict) and sim.get("compute_soil_field") is False and sim.get("soil_limit"):
        sim.pop("soil_limit")
        written.append("simparams.soil_limit")
    return written


def migrate_plant_dhw(states: dict) -> list:
    """Switch domestic hot water off in a plant saved before batch 12 (in place): it was not
    calculated then, and its window had it on by default.  The total and COP stay as
    entered.  Returns the keys written (for the log)."""
    demand = states.get("demand") if isinstance(states, dict) else None
    if isinstance(demand, dict) and demand.get("dhw"):
        demand["dhw"] = False
        return ["demand.dhw"]
    return []


def migrate_legacy_defaults(project: dict) -> list:
    """Bring a project of an earlier version (``project["version"]`` below
    :data:`PROJECT_VERSION`) to the current defaults without changing what it computes:
    every plant, also those of its scenario versions, gets the old values written in.
    Below :data:`BATCH9_VERSION` the batch-9 ones (:func:`migrate_plant_states`; the
    timeline the old defaults when it has none), below 0.3 domestic hot water off
    (:func:`migrate_plant_dhw`).  The version is set to :data:`PROJECT_VERSION`.  Returns
    ``["arrays.1.boundary.d_min", ...]`` (nothing for a current project)."""
    version = _version_tuple(project.get("version"))
    if version >= _version_tuple(PROJECT_VERSION):
        return []
    before_batch9 = version < _version_tuple(BATCH9_VERSION)
    steps = ([migrate_plant_states] if before_batch9 else []) + [migrate_plant_dhw]
    written = []

    def plants(prefix, state):
        arrays = state.get("arrays") if isinstance(state, dict) else None
        if not isinstance(arrays, dict):
            return
        for key, states in arrays.items():
            for step in steps:
                written.extend(f"{prefix}arrays.{key}.{w}" for w in step(states))

    plants("", project)
    for version_entry in project.get("versions") or []:
        if isinstance(version_entry, dict):
            plants(f"versions.{version_entry.get('id')}.", version_entry.get("snapshot"))
    saved = project.get("timeline") or {}
    if before_batch9 and not all(saved.get(key) for key in LEGACY_TIMELINE_DEFAULTS):
        years = timeline(project, LEGACY_TIMELINE_DEFAULTS)
        project["timeline"] = {
            key: dict(saved.get(key) or {"start": start, "end": end})
            for key, (start, end) in years.items()
        }
        written.append("timeline")
    project["version"] = PROJECT_VERSION
    return written


# --- recent projects (stored in global settings) ----------------------------
def add_recent(path: str) -> None:
    """Put a project path at the front of the recent-file list."""
    path = os.path.abspath(path)
    recent = [p for p in settings.get("recent_projects", []) if p != path]
    recent.insert(0, path)
    settings.save({"recent_projects": recent[:10]})


def recent_projects() -> list[str]:
    """Return recent project paths that still exist."""
    return [p for p in settings.get("recent_projects", []) if os.path.isfile(p)]


def last_project_path() -> str | None:
    """Return the newest recent project path, if one exists."""
    r = recent_projects()
    return r[0] if r else None


# ============================================================================
# Versioning (Szenarien) — named snapshots of the project state
# ============================================================================
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def snapshot_of(project: dict) -> dict:
    """A deep copy of the versionable project state (meta, per-array config, shared site,
    and the timeline when the project has one)."""
    snap = {
        "meta": copy.deepcopy(project.get("meta", {})),
        "arrays": copy.deepcopy(project.get("arrays", {})),
        "site": copy.deepcopy(project.get("site", {})),
    }
    if project.get("timeline"):
        snap["timeline"] = copy.deepcopy(project["timeline"])
    return snap


def save_version(
    project: dict,
    name: str | None = None,
    summary: dict | None = None,
    result: dict | None = None,
    *,
    run: dict | None = None,
    snapshot: dict | None = None,
) -> dict:
    """Append a snapshot of the current project state as a new version.

    ``snapshot``: the inputs to keep (default: the current state, :func:`snapshot_of`).
    ``run``: the results of a calculation with exactly these inputs, as a record
    (``gui.core.run_cache.encode_run``); loading the version shows them again.
    ``result``: downsampled curves of older versions (no longer written).
    """
    versions = project.setdefault("versions", [])
    n = int(project.get("_version_counter", 0)) + 1
    project["_version_counter"] = n
    version = {
        "id": f"v{n}",
        "name": name or f"Scenario {n}",
        "created_utc": _now_iso(),
        "baseline": False,
        "snapshot": copy.deepcopy(snapshot) if snapshot is not None else snapshot_of(project),
        "summary": summary or {},
        "result": result,
    }
    if run is not None:
        version["run"] = run
    versions.append(version)
    return version


def list_versions(project: dict) -> list:
    """Return the saved scenario versions of a project."""
    return project.get("versions", [])


def get_version(project: dict, vid: str) -> dict | None:
    """Return one scenario version by id."""
    return next((v for v in project.get("versions", []) if v["id"] == vid), None)


def rename_version(project: dict, vid: str, name: str) -> dict | None:
    """Rename a scenario version."""
    v = get_version(project, vid)
    if v:
        v["name"] = name
    return v


def delete_version(project: dict, vid: str) -> None:
    """Remove a scenario version."""
    project["versions"] = [v for v in project.get("versions", []) if v["id"] != vid]


def set_baseline(project: dict, vid: str) -> None:
    """Mark one scenario version as the baseline."""
    for v in project.get("versions", []):
        v["baseline"] = v["id"] == vid


def clone_version(project: dict, vid: str) -> dict | None:
    """Copy a scenario version into a new version."""
    src = get_version(project, vid)
    if not src:
        return None
    n = int(project.get("_version_counter", 0)) + 1
    project["_version_counter"] = n
    new = {
        "id": f"v{n}",
        "name": f"{src['name']} (Kopie)",
        "created_utc": _now_iso(),
        "baseline": False,
        "snapshot": copy.deepcopy(src["snapshot"]),
        "summary": copy.deepcopy(src.get("summary", {})),
        "result": copy.deepcopy(src.get("result")),
    }
    if src.get("run") is not None:
        new["run"] = copy.deepcopy(src["run"])
    project.setdefault("versions", []).append(new)
    return new


def apply_version(project: dict, vid: str) -> bool:
    """Restore a version's snapshot into the live project (meta + arrays + site, and the
    timeline when the version has one)."""
    v = get_version(project, vid)
    if not v:
        return False
    snap = v.get("snapshot", {})
    project["meta"] = copy.deepcopy(snap.get("meta", {}))
    project["arrays"] = copy.deepcopy(snap.get("arrays", {}))
    # Versions saved before the shared subsurface have no site: the plants'
    # own subsurface data is merged again when the version is loaded.
    project["site"] = copy.deepcopy(snap.get("site", {}))
    # versions saved before the timeline was kept leave the current timeline as it is
    if snap.get("timeline"):
        project["timeline"] = copy.deepcopy(snap["timeline"])
    return True


# ============================================================================
# Report settings (document, chosen parts, recommended variant)
# ============================================================================
# Like the system colours they sit at the top level of the project: no calculation
# input, not in a scenario, not in a run's inputs.  ``project["report"]`` holds (batch
# T2) ``document`` ("bericht" / "kurzbericht"), ``parts`` ({document: [key, ...]}, the
# ticked parts of each document, gui.core.report_outline), ``recommended`` (the id of the
# scenario whose results the report recommends; None: the current results) and
# ``details`` (gui.core.report_details); batch T3 adds ``language`` ("de" / "en"; absent:
# the report follows the language of the program) and ``systems`` (the sorted numbers of
# the BHE systems a joint run's report shows; absent: the default rule of
# gui.core.report_facts).  Each writer updates its own keys and keeps the
# others; the ``template`` / ``sections`` of earlier versions stay in the file, unused.
# A project saved before the report window stored them has none (the window then shows
# the default document and parts); older builds ignore the newer keys.
REPORT_KEY = "report"
REPORT_DOCUMENTS = ("bericht", "kurzbericht")
#: the languages a report can be written in (gui.core.report_lang.LANGUAGES)
REPORT_LANGUAGES = ("de", "en")
_UNCHANGED = object()


def _report_dict(project) -> dict:
    stored = (project or {}).get(REPORT_KEY) if isinstance(project, dict) else None
    return stored if isinstance(stored, dict) else {}


def _report_language(value):
    """A stored or chosen report language: "de" / "en", else None."""
    if not isinstance(value, str):
        return None
    code = value.strip().lower()
    return code if code in REPORT_LANGUAGES else None


def _report_systems(value):
    """A stored or chosen list of system numbers: sorted, unique ints >= 1; None for no
    list or no valid number (the default rule)."""
    if not isinstance(value, (list, tuple)):
        return None
    numbers = set()
    for item in value:
        if isinstance(item, bool):
            continue
        try:
            number = int(item)
        except (TypeError, ValueError, OverflowError):
            continue
        if number >= 1:
            numbers.add(number)
    return sorted(numbers) or None


def _set_or_drop(stored: dict, key: str, value) -> None:
    if value is None:
        stored.pop(key, None)
    else:
        stored[key] = value


def report_settings(project) -> dict:
    """``{"document", "parts", "recommended", "language", "systems"}`` the report window
    last used in ``project``:
    ``document`` "bericht" (also when not stored) or "kurzbericht"; ``parts``
    ``{"bericht": [key, ...] or None, "kurzbericht": ...}`` (None: the document's default
    parts; the keys as stored, the outline drops unknown ones); ``recommended`` a version
    id or None (the current results); ``language`` "de" / "en" or None (follow the
    language of the program); ``systems`` the sorted system numbers of a joint run's
    report or None (the default rule).  Invalid values read as None.  The ``template`` /
    ``sections`` of earlier versions are ignored."""
    stored = _report_dict(project)
    document = stored.get("document")
    if document not in REPORT_DOCUMENTS:
        document = REPORT_DOCUMENTS[0]
    saved = stored.get("parts")
    saved = saved if isinstance(saved, dict) else {}
    parts = {}
    for name in REPORT_DOCUMENTS:
        keys = saved.get(name)
        parts[name] = [str(key) for key in keys] if isinstance(keys, (list, tuple)) else None
    recommended = stored.get("recommended")
    return {
        "document": document,
        "parts": parts,
        "recommended": recommended if isinstance(recommended, str) and recommended else None,
        "language": _report_language(stored.get("language")),
        "systems": _report_systems(stored.get("systems")),
    }


def set_report_settings(
    project: dict,
    *,
    document=None,
    parts=None,
    recommended=_UNCHANGED,
    language=_UNCHANGED,
    systems=_UNCHANGED,
) -> bool:
    """Store the report window's choices in ``project["report"]`` and keep every other key
    there (the report details, the keys of earlier versions).  ``document``: "bericht" or
    "kurzbericht" (None: unchanged); ``parts``: ``{document: [key, ...]}`` of the documents
    to update (the others keep theirs); ``recommended``: a version id or None (the current
    results; left out: unchanged); ``language``: "de" / "en", or None to follow the
    language of the program (an unknown code too; left out: unchanged); ``systems``: the
    numbers of the BHE systems in the report (sorted and made unique), or None for the
    default rule (left out: unchanged).  A None language or system list removes its key.
    True when something changed."""
    old = _report_dict(project)
    new = copy.deepcopy(old)
    if document is not None:
        new["document"] = document if document in REPORT_DOCUMENTS else REPORT_DOCUMENTS[0]
    if parts:
        merged = dict(new.get("parts")) if isinstance(new.get("parts"), dict) else {}
        for name, keys in parts.items():
            if name in REPORT_DOCUMENTS:
                merged[name] = None if keys is None else [str(key) for key in keys]
        new["parts"] = merged
    if recommended is not _UNCHANGED:
        new["recommended"] = str(recommended) if recommended else None
    if language is not _UNCHANGED:
        _set_or_drop(new, "language", _report_language(language))
    if systems is not _UNCHANGED:
        _set_or_drop(new, "systems", _report_systems(systems))
    if new == old:
        return False
    project[REPORT_KEY] = new
    return True


# ============================================================================
# Shared subsurface
# ============================================================================
# Neighbouring plants share the ground, so the subsurface (layers, groundwater,
# T0, qGEO, T-log) is stored once per project in ``project["site"]``.  Each
# plant's ``subsurface`` state is the shared part plus its own keys below (the
# reference depth of the effective soil properties depends on its boreholes).
SUBSURFACE_OWN_KEYS = ("ref_depth",)


def split_subsurface(state: dict | None) -> tuple[dict, dict]:
    """``(shared, own)`` parts of a plant's subsurface state."""
    state = state or {}
    shared = {k: v for k, v in state.items() if k not in SUBSURFACE_OWN_KEYS}
    own = {k: state[k] for k in SUBSURFACE_OWN_KEYS if k in state}
    return shared, own


def shared_subsurface(project: dict) -> dict:
    """The project's shared subsurface ({} while none was saved)."""
    return ((project or {}).get("site") or {}).get("subsurface") or {}


def subsurface_source(project: dict):
    """Number of the plant the shared subsurface was last saved in (None if unknown)."""
    return ((project or {}).get("site") or {}).get("subsurface_plant")


def set_shared_subsurface(project: dict, state: dict, plant=None) -> dict:
    """Store the shared part of ``state`` (saved in plant ``plant``) for all plants.

    ``plant`` is remembered as the plant the subsurface was last edited in only
    when the shared values change (not for a plant's own reference depth).
    """
    shared, _own = split_subsurface(state)
    site = project.setdefault("site", {})
    changed = _comparable(shared) != _comparable(site.get("subsurface") or {})
    site["subsurface"] = copy.deepcopy(shared)
    if changed or "subsurface_plant" not in site:
        site["subsurface_plant"] = int(plant) if plant is not None else None
    return site["subsurface"]


def plant_subsurface(shared: dict, plant_state: dict | None) -> dict:
    """A plant's subsurface state: the shared values plus its own reference depth."""
    _shared, own = split_subsurface(plant_state)
    return {**copy.deepcopy(shared), **own}


def _comparable(shared: dict) -> dict:
    # an empty value is the same as a missing one (older forms left keys out)
    return {k: v for k, v in shared.items() if v not in (None, "", [], {})}


def subsurface_layer_lists(project: dict):
    """Every subsurface ``layers`` list of ``project`` (the list objects, so they can
    be changed in place): the shared one, each plant's, and those of every scenario
    version (its shared one and its plants'; older versions have only the latter)."""

    def layers_of(state):
        subs = []
        if isinstance(state.get("site"), dict):
            subs.append(state["site"].get("subsurface"))
        if isinstance(state.get("arrays"), dict):
            subs += [a.get("subsurface") for a in state["arrays"].values() if isinstance(a, dict)]
        for sub in subs:
            if isinstance(sub, dict) and isinstance(sub.get("layers"), list):
                yield sub["layers"]

    project = project or {}
    yield from layers_of(project)
    for version in project.get("versions") or []:
        snapshot = version.get("snapshot") if isinstance(version, dict) else None
        if isinstance(snapshot, dict):
            yield from layers_of(snapshot)


def subsurface_candidates(arrays: dict, order=None) -> list:
    """Distinct subsurface data of the plants of an older project: ``[(plant key, shared)]``.

    Plants without subsurface data and plants with the same data as an earlier
    plant (in ``order``, default by key) are left out, so one entry means there
    is nothing to choose.
    """
    out = []
    keys = [k for k in (order or sorted(arrays or {}, key=str)) if k in (arrays or {})]
    for key in keys:
        shared, _own = split_subsurface(((arrays or {}).get(key) or {}).get("subsurface"))
        if not _comparable(shared):
            continue
        if not any(_comparable(shared) == _comparable(s) for _k, s in out):
            out.append((key, shared))
    return out


def _start_layout_row(layout) -> str:
    """One compare value for a stored start layout (``config.start_layout``): its points and
    cells would otherwise give one row per coordinate for fields of up to 24 BHEs."""
    n = len(layout.get("points") or [])
    d_min = layout.get("d_min")
    d_text = f"{d_min:g} m" if isinstance(d_min, (int, float)) else str(d_min)
    return f"{layout.get('mode')}, {n} BHE, d_min {d_text}, {layout.get('computed')}"


def _flatten(prefix: str, obj, out: dict, maxlen: int = 24) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            path = f"{prefix}.{k}" if prefix else str(k)
            if k == "start_layout" and isinstance(v, dict):
                out[path] = _start_layout_row(v)
                continue
            _flatten(path, v, out, maxlen)
    elif isinstance(obj, list):
        if len(obj) > maxlen:
            out[prefix] = f"<Liste, {len(obj)} Werte>"
        else:
            for i, v in enumerate(obj):
                _flatten(f"{prefix}[{i}]", v, out, maxlen)
    else:
        out[prefix] = obj


def diff_snapshots(a: dict, b: dict) -> list:
    """Return input differences between two snapshots as {path, a, b} rows.

    The shared ``site`` is left out: every plant's subsurface holds the shared
    values, so a change shows there (and versions from before the shared
    subsurface compare without false differences).  The ``timeline`` is
    compared only when both snapshots have one (older versions have none).
    """
    skip = {"site"} if a.get("timeline") and b.get("timeline") else {"site", "timeline"}
    fa, fb = {}, {}
    _flatten("", {k: v for k, v in a.items() if k not in skip}, fa)
    _flatten("", {k: v for k, v in b.items() if k not in skip}, fb)
    diffs = []
    for k in sorted(set(fa) | set(fb)):
        va, vb = fa.get(k), fb.get(k)
        if va != vb:
            diffs.append({"path": k, "a": va, "b": vb})
    return diffs


def diff_versions(project: dict, vid_a: str, vid_b: str) -> list:
    """Return the input differences between two scenario versions."""
    a, b = get_version(project, vid_a), get_version(project, vid_b)
    if not a or not b:
        return []
    return diff_snapshots(a["snapshot"], b["snapshot"])
