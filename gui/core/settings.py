# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Global application settings persisted in the local SQLite database.

On the very first start (an empty settings table) the settings are seeded from
``data/settings.json``, a copy of some of the :data:`DEFAULTS` that a deployment may
edit; the repository's copy holds the defaults (``test/checks/data_hygiene_check.py``
keeps them equal).  Later starts read only the database.
"""

from __future__ import annotations

import json
import os

from database import settings_store
from gui.style.loader import normalize_text_size

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_LEGACY_JSON_PATH = os.path.join(_PROJECT_ROOT, "data", "settings.json")

#: the one unit system and the one theme the app has: there is no choice, and a value an
#: older settings store holds (for example "Imperial" or "dark") is not used
UNITS = "SI"
THEME = "light"
_FIXED = {"units": UNITS, "theme": THEME}

DEFAULTS = {
    # the map location of a new project (Garching, the location of the test projects)
    "project_lat": 48.262,
    "project_lon": 11.668,
    "weather_enabled": False,
    "units": UNITS,
    # the language of the program (English, the source language; the settings window
    # switches it)
    "language": "en",
    "theme": THEME,
    "recent_projects": [],
    # size of the text in % of the default text (gui.style.loader.TEXT_SIZES); read at start
    "text_size": 100,
    # the place search of the Project location window (gui.core.geocoder.GEOCODER_URL): a
    # Nominatim-compatible service; not in the settings window, changed here if needed
    "geocoder_url": "https://nominatim.openstreetmap.org/search",
    # the OpenStreetMap background of the ground temperature maps (gui.core.basemap)
    "soil_map_background": True,
    # batch P1 (per user; not in data/settings.json, a fresh data folder takes these):
    # BHEs closer than the BHE distance d_min (gui.core.input_rules.CLOSE_BHE_POLICIES):
    # "warn" only, "confirm" (ask before calculating) or "block" (do not calculate);
    # overlapping BHEs are never calculated
    "close_bhe_policy": "confirm",
    # the "Map" and "Grid" ticks of the System configuration's map (unit U11; batch P3)
    "layout_map_background": True,
    "layout_map_grid": False,
    # what the ground temperature maps show: the temperature or its change ΔT (unit U13)
    "soil_map_quantity": "temperature",
}

_SETTINGS = None

#: the languages the app has (German and English; English is the source language)
LANGUAGES = ("en", "de")


def normalize_language(code) -> str:
    """Map a settings value to a language of :data:`LANGUAGES`.

    An empty value is the default language (``DEFAULTS["language"]``, English);
    "de..." is German; any other code is English, the source language.
    """
    text = str(code or "").strip().lower().replace("_", "-")
    if not text:
        return DEFAULTS["language"]
    return "de" if text.startswith("de") else "en"


def _supported_language(values: dict) -> dict:
    """``{"language": code}`` when the stored language is not one of :data:`LANGUAGES`
    (it is set in ``values``); ``{}`` otherwise.  An empty value stays as it is."""
    raw = values.get("language")
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    code = normalize_language(raw)
    if raw == code:
        return {}
    values["language"] = code
    return {"language": code}


def _fixed_display(values: dict) -> dict:
    """Set the fixed units and theme (:data:`UNITS`, :data:`THEME`) in ``values``;
    returns those that differed (for example "Imperial" or "dark" of an older store)."""
    changed = {key: value for key, value in _FIXED.items() if values.get(key) != value}
    values.update(_FIXED)
    return changed


def load() -> dict:
    """Return settings loaded from SQLite and cached for this app session.

    A stored language the app does not have (for example an older "cs") is
    saved once as the language the app runs in for it (English).  The units are
    always SI and the theme always light, whatever an older store holds.
    """
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = dict(DEFAULTS)
        stored = settings_store.load_all()
        if stored:
            _SETTINGS.update(stored)
            changed = _supported_language(_SETTINGS)
            changed.update(_fixed_display(_SETTINGS))
            if changed:
                try:
                    settings_store.save_many(changed)
                except Exception:  # read-only database: the value in use is right anyway
                    pass
            return _SETTINGS

        # One-time migration for existing installations.
        try:
            with open(_LEGACY_JSON_PATH, "r", encoding="utf-8") as f:
                _SETTINGS.update(json.load(f))
        except (OSError, ValueError):
            pass
        _supported_language(_SETTINGS)
        _fixed_display(_SETTINGS)
        settings_store.save_many(_SETTINGS)
    return _SETTINGS


def reload() -> dict:
    """Drop the cached settings so the next read loads them again."""
    global _SETTINGS
    _SETTINGS = None
    return load()


def save(new_values: dict | None = None) -> dict:
    """Merge values into the cache and persist ONLY changed elements to SQLite.

    The units and the theme cannot be changed (:data:`UNITS`, :data:`THEME`)."""
    s = load()
    if new_values:
        new_values = {**new_values, **{k: v for k, v in _FIXED.items() if k in new_values}}
        s.update(new_values)
        # IMPROVEMENT: Pass ONLY new_values to save_many to fix timestamp corruption
        settings_store.save_many(new_values)
    return s


def get(key, default=None):
    """Return one settings value, or the given default."""
    return load().get(key, default)


def text_size() -> int:
    """The stored text size in % of the default text, one of
    :data:`gui.style.loader.TEXT_SIZES` (applied at start, ``main.py``)."""
    return normalize_text_size(load().get("text_size", DEFAULTS["text_size"]))


def project_ref_latlon() -> tuple[float, float]:
    """Return the project reference latitude and longitude."""
    s = load()
    try:
        return (
            float(s.get("project_lat", DEFAULTS["project_lat"])),
            float(s.get("project_lon", DEFAULTS["project_lon"])),
        )
    except (TypeError, ValueError):
        return (DEFAULTS["project_lat"], DEFAULTS["project_lon"])
