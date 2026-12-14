# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Relative annual load curves for the demand window.

The three curves supplied with the program live here. A company's own curves
are stored in the per-user library, so the program folder is never written.
"""

from __future__ import annotations

from database import library_store
from database.connection import STORE_ERRORS

CATEGORY = "load_templates"

# Share of the annual total, January to December. A curve may heat and cool in
# the same month (a company's own curve, for example): the demand window keeps
# heating and cooling apart, so each annual total stays that total after it is
# spread. The curves supplied here have no such month.
SHIPPED = (
    {
        "name": "Residential building",
        "heat": (0.21, 0.18, 0.16, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.20, 0.25),
        "cool": (0.0, 0.0, 0.0, 0.02, 0.08, 0.18, 0.28, 0.26, 0.12, 0.06, 0.0, 0.0),
    },
    {
        "name": "Office building",
        "heat": (0.25, 0.23, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.25, 0.27),
        "cool": (0.0, 0.0, 0.01, 0.04, 0.10, 0.18, 0.24, 0.24, 0.13, 0.06, 0.0, 0.0),
    },
    {
        "name": "School",
        "heat": (0.24, 0.21, 0.18, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.18, 0.19),
        "cool": (0.0, 0.0, 0.0, 0.02, 0.10, 0.22, 0.18, 0.10, 0.28, 0.10, 0.0, 0.0),
    },
)


def is_shipped(name) -> bool:
    """True when ``name`` is one of the curves supplied with the program."""
    key = str(name or "").strip().casefold()
    return any(item["name"].casefold() == key for item in SHIPPED)


def load_templates(path=None) -> list[dict]:
    """Supplied curves first, then the user's own. A supplied name wins."""
    rows = [
        {
            "name": item["name"],
            "heat": list(item["heat"]),
            "cool": list(item["cool"]),
            "shipped": True,
        }
        for item in SHIPPED
    ]
    names = {item["name"].casefold() for item in rows}
    try:
        stored = library_store.load_entries(CATEGORY, path)
    except STORE_ERRORS:
        return rows
    for entry in stored:
        name = str(entry.get("name") or "").strip()
        if not name or name.casefold() in names:
            continue
        try:
            heat, cool = checked_shares(entry.get("heat"), entry.get("cool"))
        except (TypeError, ValueError):
            continue
        rows.append({"name": name, "heat": heat, "cool": cool, "shipped": False})
        names.add(name.casefold())
    return rows


def checked_shares(heat, cool):
    """Twelve heating shares and twelve cooling shares, each zero or greater.

    A month may have both a heating and a cooling share.
    """
    heat = _twelve(heat)
    cool = _twelve(cool)
    if sum(heat) <= 0 and sum(cool) <= 0:
        raise ValueError("enter a heating or a cooling share")
    return heat, cool


def save_template(name, heat, cool, path=None) -> None:
    """Store one of the user's curves. A supplied name is refused."""
    name = str(name or "").strip()
    if not name:
        raise ValueError("library entry without a name")
    if is_shipped(name):
        raise ValueError(f"{name}: supplied with the program")
    heat, cool = checked_shares(heat, cool)
    library_store.save_entries(CATEGORY, [{"name": name, "heat": heat, "cool": cool}], path)


def delete_template(name, path=None) -> None:
    """Remove one of the user's curves. A supplied name is refused."""
    name = str(name or "").strip()
    if not name:
        raise ValueError("library entry without a name")
    if is_shipped(name):
        raise ValueError(f"{name}: supplied with the program")
    library_store.delete_entry(CATEGORY, name, path)


def _twelve(values):
    if isinstance(values, str) or values is None or len(values) != 12:
        raise ValueError("12 monthly shares")
    out = []
    for value in values:
        number = float(value)
        if number != number or number < 0 or number == float("inf"):
            raise ValueError("share")
        out.append(number)
    return out
