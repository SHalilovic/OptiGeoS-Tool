# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The groundwater flow direction as the GUI shows it (batch P1, PE-08 / V-24).

Storage stays as it is: the subsurface key ``adv_direction_deg`` holds the direction in the
mathematical convention, 0° = east, counted counter-clockwise (90° = north), the direction
the water flows towards.  The core, the run set-up (``gui_adapter``), the run key
(``run_cache.inputs_key``) and every stored project keep it.

Only the GUI shows and takes the azimuth: 0° = north, counted clockwise (90° = east,
180° = south, 270° = west), also the direction the water flows towards.  The two are
converted by :func:`azimuth_of_math` and :func:`math_of_azimuth` (the same formula both
ways, ``(90 - angle) mod 360``); :func:`azimuth_text` turns a stored text into the text a
field shows, :func:`stored_text` a typed azimuth into the text to store, and
:func:`compass` names an azimuth with one of 16 compass points (N, NNE, ... in English;
N, NNO, ... in German).

Qt-free apart from the translation of the compass points (context "FlowDirection").
Used by the Subsurface window (U9), the System configuration (U11) and the summary and
report (U14).
"""

from __future__ import annotations

import math
from typing import Optional

from PySide6.QtCore import QT_TRANSLATE_NOOP, QCoreApplication

from gui.core.numbers import parse_number

#: the 16 compass points from north clockwise (English source texts)
COMPASS_EN = (
    QT_TRANSLATE_NOOP("FlowDirection", "N"),
    QT_TRANSLATE_NOOP("FlowDirection", "NNE"),
    QT_TRANSLATE_NOOP("FlowDirection", "NE"),
    QT_TRANSLATE_NOOP("FlowDirection", "ENE"),
    QT_TRANSLATE_NOOP("FlowDirection", "E"),
    QT_TRANSLATE_NOOP("FlowDirection", "ESE"),
    QT_TRANSLATE_NOOP("FlowDirection", "SE"),
    QT_TRANSLATE_NOOP("FlowDirection", "SSE"),
    QT_TRANSLATE_NOOP("FlowDirection", "S"),
    QT_TRANSLATE_NOOP("FlowDirection", "SSW"),
    QT_TRANSLATE_NOOP("FlowDirection", "SW"),
    QT_TRANSLATE_NOOP("FlowDirection", "WSW"),
    QT_TRANSLATE_NOOP("FlowDirection", "W"),
    QT_TRANSLATE_NOOP("FlowDirection", "WNW"),
    QT_TRANSLATE_NOOP("FlowDirection", "NW"),
    QT_TRANSLATE_NOOP("FlowDirection", "NNW"),
)
#: the same in German (O = Ost): the report and a German screen without the translation file
COMPASS_DE = (
    "N", "NNO", "NO", "ONO", "O", "OSO", "SO", "SSO",
    "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW",
)


def _turn(angle: float) -> float:
    """``(90 - angle) mod 360`` in [0, 360), never -0.0 (and never 360.0 from round-off);
    rounded to 1e-9° so a stored 89.99999999999999 shows as 0, not 1.42108547152e-14."""
    value = round((90.0 - float(angle)) % 360.0, 9)
    if value >= 360.0:
        value -= 360.0
    return value + 0.0  # -0.0 -> 0.0


def azimuth_of_math(deg) -> float:
    """The azimuth [°, 0 = north, clockwise] of a direction in the mathematical convention
    ``deg`` [°, 0 = east, counter-clockwise]; both point to where the water flows."""
    return _turn(deg)


def math_of_azimuth(az) -> float:
    """The stored mathematical direction [°, 0 = east, counter-clockwise] of an azimuth
    ``az`` [°, 0 = north, clockwise]."""
    return _turn(az)


def azimuth_text(stored) -> str:
    """The text a direction field shows for the stored text ``stored`` (mathematical
    convention): its azimuth with up to 12 significant digits ("" when it is blank or not a
    number; a decimal comma is read)."""
    number, status = parse_number(stored)
    if status:
        return ""
    return f"{azimuth_of_math(number):.12g}"


def stored_text(az_text) -> Optional[str]:
    """The text to store (mathematical convention, up to 12 significant digits) for a typed
    azimuth ``az_text`` (a decimal comma is accepted); None when it is blank or not one finite
    number."""
    number, status = parse_number(az_text)
    if status:
        return None
    return f"{math_of_azimuth(number):.12g}"


def compass_index(az) -> int:
    """The index (0 = N, 4 = E, 8 = S, 12 = W) of the compass point nearest to the azimuth
    ``az`` [°]; sectors of 22.5° centred on the points."""
    value = float(az) % 360.0
    return int(math.floor(value / 22.5 + 0.5)) % 16


def compass(az, lang: Optional[str] = None) -> str:
    """The compass point of the azimuth ``az`` [°]: "NNE", "SW", ... for ``lang`` "en",
    "NNO", "SW", ... for "de", in the app language when ``lang`` is None (context
    "FlowDirection"); "" when ``az`` is not a finite number."""
    number, status = parse_number(az)
    if status:
        return ""
    index = compass_index(number)
    if lang is not None and str(lang).lower().startswith("de"):
        return COMPASS_DE[index]
    if lang is not None:
        return COMPASS_EN[index]
    return QCoreApplication.translate("FlowDirection", COMPASS_EN[index])


__all__ = [
    "COMPASS_DE",
    "COMPASS_EN",
    "azimuth_of_math",
    "azimuth_text",
    "compass",
    "compass_index",
    "math_of_azimuth",
    "stored_text",
]
