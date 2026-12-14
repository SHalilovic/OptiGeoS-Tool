# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""BHE library: BHE types, grouts and fluids.

Two parts:

* ``data/bhe_database.json``: the entries supplied with the program.  It is
  installed with the program, the same for every user, and the program never
  writes it.
* the user's own grouts, fluids and BHE types (:data:`USER_CATEGORIES`), added in
  the Library window or saved from the borehole window: in the per-user SQLite
  file (:mod:`database.library_store`), on this computer only.

:func:`load_database` gives both, the supplied entries first; an own entry
cannot take a supplied name (any case).  The user's own ground materials
(:mod:`database.materials_store`) and load templates
(:mod:`database.load_templates`) are kept in the same per-user SQLite file.
"""

import json
import logging
import os

from database import library_store
from database.connection import STORE_ERRORS

# The supplied library: <program folder>/data/bhe_database.json (this file is in gui/core/).
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(os.path.dirname(CURRENT_DIR))
DB_PATH = os.path.join(PROJECT_ROOT, "data", "bhe_database.json")

# categories whose user entries live in the per-user store
USER_CATEGORIES = ("grouts", "fluids", "ews_types")

# accepted grout values (key in the library entries: (min, max))
GROUT_LIMITS = {
    "waermeleitfaehigkeit": (0.1, 5.0),  # W/(m·K)
    "waermekapazitaet": (100.0, 5000.0),  # J/(kg·K); catches kJ values
    "dichte": (500.0, 3000.0),  # kg/m³; catches g/cm³ values
}

# accepted fluid values, in the units of the library entries: the viscosity in Pa·s,
# as in data/bhe_database.json (the windows show it in mPa·s)
FLUID_LIMITS = {
    "waermeleitfaehigkeit": (0.2, 1.0),  # W/(m·K)
    "waermekapazitaet": (2000.0, 4500.0),  # J/(kg·K); catches kJ values
    "dichte": (800.0, 1300.0),  # kg/m³; catches g/cm³ values
    "viskositaet": (0.0005, 0.02),  # Pa·s = 0.5–20 mPa·s
}

# The freezing point of a fluid [°C]: optional (blank or missing: unknown), shown in the
# borehole window and the Library and used for the warnings only, never by the
# calculation.  The entries supplied with the program name their source
# ("gefrierpunkt_quelle").
FREEZING_POINT_KEY = "gefrierpunkt"
FREEZING_POINT_LIMITS = (-60.0, 0.0)

_log = logging.getLogger(__name__)


def _key(name) -> str:
    return str(name or "").strip().casefold()


def load_shipped():
    """The library supplied with the program (``data/bhe_database.json``)."""
    if not os.path.exists(DB_PATH):
        _log.error("The supplied library is missing: %s", DB_PATH)
        return {"ews_types": [], "grouts": [], "fluids": []}

    with open(DB_PATH, "r", encoding="utf-8") as file:
        return json.load(file)


def user_entries(category):
    """The user's own entries of ``category`` ([] when the store cannot be read; logged)."""
    try:
        return library_store.load_entries(category)
    except STORE_ERRORS as exc:
        _log.warning("Could not read the user's %s: %s", category, exc)
        return []


def shipped_names(category) -> set:
    """The names of ``category`` supplied with the program (stripped, any case)."""
    return {_key(item.get("name")) for item in load_shipped().get(category) or []}


def load_database():
    """The library: the supplied entries, then the user's own (supplied names win)."""
    db = load_shipped()
    for category in USER_CATEGORIES:
        shipped = list(db.get(category) or [])
        names = {_key(item.get("name")) for item in shipped}
        for entry in user_entries(category):
            if _key(entry.get("name")) not in names:
                shipped.append(entry)
                names.add(_key(entry.get("name")))
        db[category] = shipped
    return db


def is_shipped(category, name) -> bool:
    """True when ``name`` (any case) is an entry of ``category`` supplied with the program."""
    return _key(name) in shipped_names(category)


def user_entry(category, name):
    """The user's own entry named ``name`` (any case), or None."""
    key = _key(name)
    for entry in user_entries(category):
        if _key(entry.get("name")) == key:
            return entry
    return None


def add_entries(category, entries):
    """Save the user's ``entries`` of ``category`` (one of USER_CATEGORIES) in one go.

    Raises ``ValueError`` for a name supplied with the program or an entry
    without a name, one of ``STORE_ERRORS`` when the per-user file cannot be
    written (nothing is saved then).
    """
    if category not in USER_CATEGORIES:
        raise ValueError(f"{category} entries are not kept in the user library")
    shipped = shipped_names(category)
    for entry in entries:
        if _key(entry.get("name")) in shipped:
            raise ValueError(f"{entry.get('name')!r} is supplied with the program")
    library_store.save_entries(category, entries)


def delete_entry(category, name):
    """Remove the user's own entry ``name`` (any case) of ``category``.

    Raises ``ValueError`` for a name supplied with the program, one of
    ``STORE_ERRORS`` when the per-user file cannot be written.
    """
    if category not in USER_CATEGORIES:
        raise ValueError(f"{category} entries are not kept in the user library")
    if is_shipped(category, name):
        raise ValueError(f"{name!r} is supplied with the program")
    library_store.delete_entry(category, name)
