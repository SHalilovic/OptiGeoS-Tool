# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import sqlite3

def _pair(value):
    if value is None:
        return None, None
    if isinstance(value, tuple):
        return float(value[0]), float(value[1])
    number = float(value)
    return number, number


def _midpoint(low, high):
    if low is None or high is None:
        return None
    if low == high:
        # a single value as given: rounding to 2 decimals made the cᵥ of
        # "Luft" 0.0 before batch 11 (the other single values have 2 decimals at most)
        return low
    return round((low + high) / 2, 2)


def _material(group, name, density, conductivity_range, conductivity, heat_capacity):
    density_min, density_max = _pair(density)
    conductivity_min, conductivity_max = _pair(conductivity_range)
    heat_min, heat_max = _pair(heat_capacity)
    return (
        name,
        group,
        density_min,
        density_max,
        conductivity_min,
        conductivity_max,
        float(conductivity),
        heat_min,
        heat_max,
        _midpoint(heat_min, heat_max),
    )

_MAG = "Magmatische Gesteine"
_MET = "Metamorphe Gesteine"
_SED = "Sedimentgesteine"
_LOC = "Lockergesteine"
_AND = "Andere Stoffe"

MATERIALS = [
    _material(_MAG, "Basalt", (2.6, 3.2), (1.3, 2.3), 1.7, (2.3, 2.6)),
    _material(_MAG, "Diorit", (2.9, 3.0), (2.0, 2.9), 2.6, 2.9),
    _material(_MAG, "Gabbro", (2.8, 3.1), (1.7, 2.5), 1.9, 2.6),
    _material(_MAG, "Granit", (2.4, 3.0), (2.1, 4.1), 3.4, (2.1, 3.0)),
    _material(_MAG, "Peridotit", 3, (3.8, 5.3), 4, 2.7),
    _material(_MAG, "Rhyolit", 2.6, (3.1, 3.4), 3.3, 2.1),
    _material(_MET, "Gneis", (2.4, 2.7), (1.9, 4.0), 2.9, (1.8, 2.4)),
    _material(_MET, "Marmor", (2.5, 2.8), (1.3, 3.1), 2.1, 2),
    _material(_MET, "Metaquarzit", 2.7, 5.8, 5.8, 2.1),
    _material(_MET, "Glimmerschiefer", 2.6, (1.5, 3.1), 2, 2.2),
    _material(_MET, "Tonschiefer", 2.7, (1.5, 2.6), 2.1, (2.2, 2.5)),
    _material(_SED, "Kalkstein", (2.6, 2.7), (2.5, 4.0), 2.8, (2.1, 2.4)),
    _material(_SED, "Mergel", (2.5, 2.6), (1.5, 3.5), 2.1, (2.2, 2.3)),
    _material(_SED, "Quarzit", 2.7, (3.6, 6.6), 6, (2.1, 2.2)),
    _material(_SED, "Salz", (2.1, 2.2), (5.3, 6.4), 5.4, 1.2),
    _material(_SED, "Sandstein", (2.2, 2.7), (1.3, 5.1), 2.3, (1.6, 2.8)),
    _material(_SED, "Steinkohle", None, (0.3, 0.6), 0.3, (1.3, 1.8)),
    _material(_SED, "Ton-/Schluffstein", (2.5, 2.6), (1.1, 3.5), 2.2, (2.1, 2.4)),
    _material(_LOC, "Kies, trocken", (2.7, 2.8), (0.4, 0.5), 0.4, (1.4, 1.6)),
    _material(_LOC, "Kies, wassergesättigt", 2.7, 1.8, 1.8, 2.4),
    _material(_LOC, "Moräne", None, (1.0, 2.5), 2, (1.5, 2.5)),
    _material(_LOC, "Sand, trocken", (2.6, 2.7), (0.3, 0.8), 0.4, (1.3, 1.6)),
    _material(_LOC, "Sand, wassergesättigt", (2.6, 2.7), (1.7, 5.0), 2.4, (2.2, 2.9)),
    _material(_LOC, "Ton/Schluff, trocken", None, (0.4, 1.0), 0.5, (1.5, 1.6)),
    _material(_LOC, "Ton/Schluff, wassergesättigt", None, (0.9, 2.3), 1.7, (1.6, 3.4)),
    _material(_LOC, "Torf", None, (0.2, 0.7), 0.4, (0.5, 3.8)),
    _material(_AND, "Bentonit", None, (0.5, 0.8), 0.6, 3.9),
    _material(_AND, "Beton", 2.0, (0.9, 2.0), 1.6, 1.8),
    _material(_AND, "Eis (-10 °C)", 0.919, 2.32, 2.32, 1.87),
    # VDI 4640 Blatt 1 gives λ = 0.39 W/(m·K) and no cᵥ for PE.  cᵥ (batch 11): ρ·c of a PE 100
    # pipe material, 0.96 g/cm³ (DIN EN ISO 1183-1) × 1.90 kJ/(kg·K) (DIN 52612) = 1.8 MJ/(m³·K)
    # (Röchling, technical data sheet Polystone G B 100, 590982); λ stays VDI's.
    _material(_AND, "Kunststoff (PE)", None, 0.39, 0.39, 1.8),
    # VDI 4640 Blatt 1: λ = 0.02 W/(m·K), cᵥ = 0.0012 MJ/(m³·K) (ρ 1.2 kg/m³ × c 1.0 kJ/(kg·K));
    # the library had cᵥ 0.0 until batch 11 (see _midpoint)
    _material(_AND, "Luft (0–20 °C, trocken)", 0.0012, 0.02, 0.02, 0.0012),
    _material(_AND, "Stahl", 7.8, 60, 60, 3.12),
    _material(_AND, "Wasser (+10 °C)", 0.999, 0.59, 0.59, 4.15),
]

PERMEABILITY = [
    ("Reiner Kies", "über 10⁻²", "sehr stark durchlässig"),
    ("Sandiger Kies, Mittel-/Grobsand", "über 10⁻⁴ bis 10⁻²", "stark durchlässig"),
    ("Feinsand, schluffiger Sand", "über 10⁻⁶ bis 10⁻⁴", "durchlässig"),
    ("Schluff, toniger Schluff", "10⁻⁸ bis 10⁻⁶", "schwach durchlässig"),
    ("Ton, schluffiger Ton", "unter 10⁻⁸", "sehr schwach durchlässig"),
]


def seed(connection: sqlite3.Connection) -> None:
    """Insert the VDI rows once. Names already stored are left unchanged."""
    connection.executemany(
        """
        INSERT OR IGNORE INTO materials (
            name, material_group, density_min, density_max,
            conductivity_min, conductivity_max, conductivity,
            heat_capacity_min, heat_capacity_max, volumetric_heat_capacity
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        MATERIALS,
    )
    connection.executemany(
        """
        INSERT OR IGNORE INTO permeability (name, kf_m_s, rating)
        VALUES (?, ?, ?)
        """,
        PERMEABILITY,
    )
