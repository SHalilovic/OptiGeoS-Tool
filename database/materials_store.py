# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read and update the material library.

Two parts: the materials supplied with the program (``materials_seed.MATERIALS``,
read only, the same on every computer) and the user's own materials in the
per-user SQLite file.  A user material cannot take a supplied name (any case).
The SQLite table still holds a copy of the supplied rows (the seed, for older
builds that share the file); those rows are not read.
"""

from __future__ import annotations

import logging
from pathlib import Path

from database.connection import initialize, transaction
from database.materials_seed import MATERIALS

_log = logging.getLogger(__name__)

# accepted values: λ [W/(m·K)] and cᵥ [MJ/(m³·K)] (the bounds of "+ Material")
MATERIAL_LIMITS = {
    "conductivity": (0.01, 20.0),
    "volumetric_heat_capacity": (0.01, 10.0),
}

_COLUMNS = (
    "material_group",
    "density_min",
    "density_max",
    "conductivity_min",
    "conductivity_max",
    "conductivity",
    "heat_capacity_min",
    "heat_capacity_max",
    "volumetric_heat_capacity",
)


_SHIPPED: dict = {}  # name -> row of the supplied materials (built once)
_WARNED: set = set()  # stored supplied names already logged as ignored


def _key(name) -> str:
    return str(name or "").strip().casefold()


def _shipped_rows() -> dict:
    if not _SHIPPED:
        for row in MATERIALS:
            _SHIPPED[row[0]] = dict(zip(_COLUMNS, row[1:]))
    return _SHIPPED


def shipped_materials() -> dict:
    """The materials supplied with the program: ``{name: row}``, each with ``"shipped": True``.

    The values are the seed's floats, so they are the same on every computer.
    """
    return {name: {**row, "shipped": True} for name, row in _shipped_rows().items()}


def is_shipped(name) -> bool:
    """True when ``name`` (stripped, any case) is a material supplied with the program."""
    key = _key(name)
    return any(_key(shipped) == key for shipped in _shipped_rows())


def user_materials(path: str | Path | None = None) -> dict:
    """The user's own materials in the SQLite file: ``{name: row}`` with ``"shipped": False``.

    Rows with a supplied name (any case) are left out: they are the seed's copies.
    One that holds other λ / cᵥ (replaced by an older build) or another case is
    logged once; the supplied values apply.
    """
    initialize(path)
    with transaction(path) as connection:
        rows = connection.execute("SELECT * FROM materials ORDER BY name").fetchall()
    shipped = _shipped_rows()
    supplied = {_key(name): name for name in shipped}
    materials, ignored = {}, []
    for row in rows:
        name = row["name"]
        values = {column: row[column] for column in _COLUMNS}
        same_name = supplied.get(_key(name))
        if same_name is None:
            materials[name] = {**values, "shipped": False}
            continue
        reference = shipped[same_name]
        if name != same_name or any(
            values[column] != reference[column]
            for column in ("conductivity", "volumetric_heat_capacity")
        ):
            ignored.append(name)
    new = [name for name in ignored if name not in _WARNED]
    if new:
        _WARNED.update(new)
        _log.warning(
            "materials %s: stored values ignored, the shipped values apply", ", ".join(new)
        )
    return materials


def load_materials(path: str | Path | None = None) -> dict:
    """The material library by name: the supplied materials, then the user's own
    (a supplied name wins).  Each row has a ``"shipped"`` flag.

    Raises one of ``STORE_ERRORS`` when the per-user file cannot be read.
    """
    materials = {**shipped_materials(), **user_materials(path)}
    return dict(sorted(materials.items()))


def save_material(
    name, conductivity, volumetric_heat_capacity, path: str | Path | None = None
) -> dict:
    """Update λ and cᵥ for one material. Other stored columns stay in place."""
    return save_materials([(name, conductivity, volumetric_heat_capacity)], path)


def _checked_row(name, conductivity, volumetric_heat_capacity):
    """``(name, λ, cᵥ)`` cleaned; ValueError for no name, a name supplied with the
    program (any case) or a value outside MATERIAL_LIMITS."""
    name = str(name).strip()
    if not name:
        raise ValueError("material name is empty")
    if is_shipped(name):
        raise ValueError(f"{name}: supplied with the program")
    conductivity = float(conductivity)
    heat = None if volumetric_heat_capacity is None else float(volumetric_heat_capacity)
    for key, value in (("conductivity", conductivity), ("volumetric_heat_capacity", heat)):
        low, high = MATERIAL_LIMITS[key]
        if value is not None and not low <= value <= high:
            raise ValueError(f"{name}: {key} {value:g} is not between {low:g} and {high:g}")
    return name, conductivity, heat


def save_materials(rows, path: str | Path | None = None) -> dict:
    """Add or update the user's own ``rows`` of ``(name, λ, cᵥ)`` in one transaction.

    Other stored columns stay in place.  Every row is checked first (ValueError,
    also for a name supplied with the program: nothing is saved).
    """
    checked = [_checked_row(*row) for row in rows]
    initialize(path)
    with transaction(path) as connection:
        for name, conductivity, heat in checked:
            existing = connection.execute(
                "SELECT name FROM materials WHERE name = ?", (name,)
            ).fetchone()
            if existing is None:
                connection.execute(
                    """
                    INSERT INTO materials (name, conductivity, volumetric_heat_capacity)
                    VALUES (?, ?, ?)
                    """,
                    (name, conductivity, heat),
                )
            else:
                connection.execute(
                    """
                    UPDATE materials
                    SET conductivity = ?, volumetric_heat_capacity = ?
                    WHERE name = ?
                    """,
                    (conductivity, heat, name),
                )
    return load_materials(path)


def delete_material(name, path: str | Path | None = None) -> None:
    """Remove one of the user's own materials. A supplied name is refused."""
    name = str(name or "").strip()
    if not name:
        raise ValueError("material name is empty")
    if is_shipped(name):
        raise ValueError(f"{name}: supplied with the program")
    initialize(path)
    with transaction(path) as connection:
        connection.execute("DELETE FROM materials WHERE name = ?", (name,))
