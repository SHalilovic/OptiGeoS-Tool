# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Definition of the pipe distance of a borehole heat exchanger (batch T2).

The BHE window stores the pipe distance as typed (``ews["ews"]["Mittenabstand U-Rohr"]``)
together with how it is measured (``ews["pipe_distance_definition"]``, :data:`KEY`):
between the pipe centres or between the outer pipe walls (clear distance), of two
opposite or two adjacent pipes.  EED gives a Double-U value as the centre distance of
opposite pipes.

Geometry (lengths in mm): ``r_c`` is the distance from the borehole axis to a pipe
centre, ``d_p`` the outside pipe diameter.  Single-U: two pipes opposite each other,
centres ``2·r_c`` apart.  Double-U: four pipes on the corners of a square, opposite
centres ``2·r_c`` apart, adjacent centres ``√2·r_c`` apart.  A clear distance is the
centre distance minus ``d_p``.

The calculation (``optigeos_v2``) is not changed: its ``bhe["pipe_distance"]`` is the
centre distance of the two pipes for a Single-U and the centre distance of ADJACENT
pipes for a Double-U (:data:`LEGACY`, the meaning of every value saved before T2; a
missing key keeps it).  :func:`internal_distance` converts an entered value to it with
direct formulas and passes a value of the legacy definition through unchanged, so old
projects compute bit-identically.

Qt-free apart from QtCore; never imports ``gui_adapter`` (the BHE type, "1U" / "2U",
comes from ``gui_adapter.bhe_type_from_name`` in the caller).
"""

from __future__ import annotations

import math

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

CENTRE_OPPOSITE = "centre_opposite"
CENTRE_ADJACENT = "centre_adjacent"
CLEAR_OPPOSITE = "clear_opposite"
CLEAR_ADJACENT = "clear_adjacent"
#: every definition, in the order the BHE window lists them
DEFINITIONS = (CENTRE_OPPOSITE, CENTRE_ADJACENT, CLEAR_OPPOSITE, CLEAR_ADJACENT)

#: the key of the definition in a BHE window state and in a library entry
KEY = "pipe_distance_definition"
#: the meaning of a value without a definition (saved before T2): the calculation's own
LEGACY = {"1U": CENTRE_OPPOSITE, "2U": CENTRE_ADJACENT}
#: the definition of a pipe distance typed into a new BHE window (EED's)
DEFAULT_NEW = CENTRE_OPPOSITE

#: tolerance of the geometry check [mm]: looser than the core's, so a geometry the
#: calculation accepts is never rejected here
TOL_MM = 1e-9

_SQRT2 = math.sqrt(2.0)

# the items of the BHE window and the Library window (context "PipeSpacing")
_LABELS = {
    CENTRE_OPPOSITE: QT_TRANSLATE_NOOP("PipeSpacing", "Centre distance of opposite pipes"),
    CENTRE_ADJACENT: QT_TRANSLATE_NOOP("PipeSpacing", "Centre distance of adjacent pipes"),
    CLEAR_OPPOSITE: QT_TRANSLATE_NOOP("PipeSpacing", "Clear distance of opposite pipes"),
    CLEAR_ADJACENT: QT_TRANSLATE_NOOP("PipeSpacing", "Clear distance of adjacent pipes"),
}

# the same inside a sentence ("70 mm (centre distance of opposite pipes)"); the German
# nouns keep their capital, so these are separate texts, not a lowercased label
_IN_TEXT = {
    CENTRE_OPPOSITE: QT_TRANSLATE_NOOP("PipeSpacing", "centre distance of opposite pipes"),
    CENTRE_ADJACENT: QT_TRANSLATE_NOOP("PipeSpacing", "centre distance of adjacent pipes"),
    CLEAR_OPPOSITE: QT_TRANSLATE_NOOP("PipeSpacing", "clear distance of opposite pipes"),
    CLEAR_ADJACENT: QT_TRANSLATE_NOOP("PipeSpacing", "clear distance of adjacent pipes"),
}

#: the in-sentence texts of the German report (whatever the language of the program)
REPORT_DE = {
    CENTRE_OPPOSITE: "Mittelpunktabstand gegenüberliegender Rohre",
    CENTRE_ADJACENT: "Mittelpunktabstand benachbarter Rohre",
    CLEAR_OPPOSITE: "lichter Abstand gegenüberliegender Rohre",
    CLEAR_ADJACENT: "lichter Abstand benachbarter Rohre",
}


def _single(bhe_type) -> bool:
    return bhe_type == "1U"


def definitions_for(bhe_type) -> tuple:
    """The definitions a ``bhe_type`` offers: a Single-U the two "opposite" ones (adjacent
    and opposite coincide for two pipes), a Double-U all four."""
    if _single(bhe_type):
        return (CENTRE_OPPOSITE, CLEAR_OPPOSITE)
    return DEFINITIONS


def normalize(definition, bhe_type) -> str:
    """The definition code that applies to ``bhe_type``.

    Missing or unknown: :data:`LEGACY` of the type.  A Single-U reads an ``*_adjacent``
    code as the matching ``*_opposite`` code.
    """
    code = str(definition or "").strip().lower()
    if code not in DEFINITIONS:
        return LEGACY["1U" if _single(bhe_type) else "2U"]
    if _single(bhe_type):
        return CLEAR_OPPOSITE if code.startswith("clear") else CENTRE_OPPOSITE
    return code


def definition_of(ews: dict, bhe_type: str) -> str:
    """The definition of the pipe distance of a BHE window state ``ews`` (its stored
    :data:`KEY`, normalized for ``bhe_type``; without one :data:`LEGACY` of the type)."""
    return normalize((ews or {}).get(KEY), bhe_type)


def centre_radius(value, definition, d_p, bhe_type) -> float:
    """``r_c`` [mm]: the distance from the borehole axis to a pipe centre."""
    code = normalize(definition, bhe_type)
    centre = value + d_p if code.startswith("clear") else value
    if code.endswith("opposite"):
        return centre / 2.0
    return centre / _SQRT2


def internal_distance(value, definition, d_p, bhe_type) -> float:
    """The calculation's ``pipe_distance`` [mm] for an entered ``value``.

    Single-U: the centre distance of the two pipes; Double-U: the centre distance of
    adjacent pipes.  Direct formulas, no round trip through ``r_c``; a value of the
    legacy definition is returned unchanged (the same number).
    """
    code = normalize(definition, bhe_type)
    if code == LEGACY["1U" if _single(bhe_type) else "2U"]:
        return value
    if _single(bhe_type):
        return value + d_p  # clear distance of the two pipes
    if code == CENTRE_OPPOSITE:
        return value / _SQRT2
    if code == CLEAR_OPPOSITE:
        return (value + d_p) / _SQRT2
    return value + d_p  # clear distance of adjacent pipes


def value_for(r_c, definition, d_p, bhe_type) -> float:
    """The pipe distance [mm] of ``definition`` for pipe centres ``r_c`` from the axis."""
    code = normalize(definition, bhe_type)
    centre = 2.0 * r_c if code.endswith("opposite") else _SQRT2 * r_c
    return centre - d_p if code.startswith("clear") else centre


def equivalents(value, definition, d_p, bhe_type) -> dict:
    """The same geometry in every definition of ``bhe_type`` (code -> value [mm]) and
    ``"axis"``: the distance of the pipe centres from the borehole axis."""
    r_c = centre_radius(value, definition, d_p, bhe_type)
    out = {code: value_for(r_c, code, d_p, bhe_type) for code in definitions_for(bhe_type)}
    out["axis"] = r_c
    return out


def _nearest_centres(r_c, bhe_type) -> float:
    """The smallest distance between two pipe centres [mm]."""
    return 2.0 * r_c if _single(bhe_type) else _SQRT2 * r_c


def geometry_problems(value, definition, d_p, d_b, bhe_type) -> list:
    """``[]`` or a subset of ``["overlap", "outside"]``: the pipes overlap (the nearest
    centres are less than ``d_p`` apart) or reach outside the borehole
    (``r_c + d_p/2 > d_b/2``)."""
    r_c = centre_radius(value, definition, d_p, bhe_type)
    problems = []
    if _nearest_centres(r_c, bhe_type) < d_p - TOL_MM:
        problems.append("overlap")
    if r_c + d_p / 2.0 > d_b / 2.0 + TOL_MM:
        problems.append("outside")
    return problems


def min_value(definition, d_p, bhe_type) -> float:
    """The smallest pipe distance [mm] of ``definition`` at which the pipes do not
    overlap (neighbouring pipes touch)."""
    r_c = d_p / 2.0 if _single(bhe_type) else d_p / _SQRT2
    return value_for(r_c, definition, d_p, bhe_type)


def max_value(definition, d_p, d_b, bhe_type) -> float:
    """The largest pipe distance [mm] of ``definition`` at which the pipes stay inside
    a borehole of diameter ``d_b`` (they touch its wall)."""
    return value_for((d_b - d_p) / 2.0, definition, d_p, bhe_type)


def min_borehole_diameter(value, definition, d_p, bhe_type) -> float:
    """The smallest borehole diameter [mm] that holds the pipes: ``2·r_c + d_p``."""
    return 2.0 * centre_radius(value, definition, d_p, bhe_type) + d_p


#: what :func:`round_up` / :func:`round_down` treat as already on the step [steps]: float
#: noise only, well inside :data:`TOL_MM`, so a shown bound is always accepted
_ON_STEP = 1e-9


def round_up(value, step=0.1) -> float:
    """``value`` rounded up to ``step`` (for the smallest allowed value of a message; a
    value already on the step stays)."""
    if not math.isfinite(value):
        return value
    return round(math.ceil(value / step - _ON_STEP) * step, 9)


def round_down(value, step=0.1) -> float:
    """``value`` rounded down to ``step`` (for the largest allowed value of a message; a
    value already on the step stays)."""
    if not math.isfinite(value):
        return value
    return round(math.floor(value / step + _ON_STEP) * step, 9)


def label(definition) -> str:
    """The item text of ``definition`` in the current language ("" for an unknown code)."""
    text = _LABELS.get(str(definition or ""))
    return QCoreApplication.translate("PipeSpacing", text) if text else ""


def in_text(definition) -> str:
    """``definition`` inside a sentence, in the current language ("" for an unknown
    code)."""
    text = _IN_TEXT.get(str(definition or ""))
    return QCoreApplication.translate("PipeSpacing", text) if text else ""


def _number(value_text):
    """The number of an entered value (a comma is accepted), None when blank or not a
    finite number."""
    if value_text is None or isinstance(value_text, bool):
        return None
    try:
        number = float(str(value_text).strip().replace(",", "."))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def describe(value_text, definition, *, german=False, lang=None) -> str | None:
    """The pipe distance with its definition: ``"70 mm (centre distance of opposite
    pipes)"`` in the current language, or with ``german=True`` the report's German
    ``"70 mm (Mittelpunktabstand gegenüberliegender Rohre)"`` (decimal comma).  ``lang``
    (the report's language, batch T3) wins over ``german``: "de" the German text, "en"
    the English one (untranslated, decimal point).

    ``value_text`` is the value as entered (a comma is accepted; shown with ``:g``).
    None when it is blank or not a number.  An unknown ``definition`` gives the value
    alone (the caller resolves the code, :func:`definition_of`).
    """
    number = _number(value_text)
    if number is None:
        return None
    shown = f"{number:g}"
    code = str(definition or "")
    if lang is not None:
        if str(lang).lower().startswith("en"):
            text = _IN_TEXT.get(code, "")
            return f"{shown} mm ({text})" if text else f"{shown} mm"
        german = True
    if german:
        shown = shown.replace(".", ",")
        text = REPORT_DE.get(code, "")
    else:
        text = in_text(code)
    return f"{shown} mm ({text})" if text else f"{shown} mm"


__all__ = [
    "CENTRE_ADJACENT",
    "CENTRE_OPPOSITE",
    "CLEAR_ADJACENT",
    "CLEAR_OPPOSITE",
    "DEFAULT_NEW",
    "DEFINITIONS",
    "KEY",
    "LEGACY",
    "REPORT_DE",
    "TOL_MM",
    "centre_radius",
    "definition_of",
    "definitions_for",
    "describe",
    "equivalents",
    "geometry_problems",
    "in_text",
    "internal_distance",
    "label",
    "max_value",
    "min_borehole_diameter",
    "min_value",
    "normalize",
    "round_down",
    "round_up",
    "value_for",
]
