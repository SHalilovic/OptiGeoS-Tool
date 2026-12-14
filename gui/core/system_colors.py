# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The colour of each BHE system (in the code: plant / array / Anlage).

Each system of a project has one colour of :data:`PALETTE`, chosen in the project
window (the colour button on the system's panel).  The choice is stored in the project
as the palette key per system number::

    project["system_colors"] = {"1": "green", "2": "teal"}

It sits at the top level of the project, outside ``arrays``, ``site`` and
``timeline``, so it is no calculation input: :func:`gui.core.run_cache.inputs_key`
does not see it, a scenario does not store it (loading one keeps the
colours) and a run's inputs do not hold it.  A system without a stored colour (every
system of a project saved before batch 10) has its default (:data:`DEFAULT_KEYS`):
the colours systems 1-3 had before, so such a project looks as it did.

Each colour has the shades the windows use:

* ``bar``: the strong colour: timeline bar, the colour button, a line in a chart
* ``fill``: the light background of the system's panel
* ``border``: the border of that panel
* ``area``: the system's area on a map (project map, live optimization layout, results)
* ``line``: a dark shade of the hue: outlines, labels and lines drawn over ``area``

Other windows read a system's colour with :func:`color_of` (from the project dict) or
:func:`color_for` (from a widget inside the project window).  No colour is red or
amber: those are the warning colours.
"""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QCoreApplication, QT_TRANSLATE_NOOP

#: where a project stores its system colours (``{"1": key, ...}``)
PROJECT_KEY = "system_colors"
_CONTEXT = "SystemColors"


@dataclass(frozen=True)
class SystemColor:
    """One colour of :data:`PALETTE` with its shades (see the module doc)."""

    key: str
    name: str  # English; shown through :meth:`label`
    bar: str
    fill: str
    border: str
    area: str
    line: str

    def label(self) -> str:
        """The colour's name in the current language."""
        return QCoreApplication.translate(_CONTEXT, self.name)


#: the colours a system can have; the first three are the defaults of systems 1-3
#: (fields: key, name, bar, fill, border, area, line)
# fmt: off
PALETTE = (
    SystemColor(
        "green", QT_TRANSLATE_NOOP("SystemColors", "Green"),
        "#3E6313", "#C8E6C9", "#3E6313", "#A2E4B8", "#2E7D32",
    ),
    SystemColor(
        "yellow", QT_TRANSLATE_NOOP("SystemColors", "Yellow"),
        "#FFF176", "#FFF9C4", "#E6C200", "#FFF9C4", "#B26A00",
    ),
    SystemColor(
        "gray", QT_TRANSLATE_NOOP("SystemColors", "Gray"),
        "#9E9E9E", "#BDBDBD", "#424242", "#BDBDBD", "#424242",
    ),
    SystemColor(
        "blue", QT_TRANSLATE_NOOP("SystemColors", "Blue"),
        "#1E88E5", "#BBDEFB", "#1565C0", "#90CAF9", "#1565C0",
    ),
    SystemColor(
        "teal", QT_TRANSLATE_NOOP("SystemColors", "Teal"),
        "#00897B", "#B2DFDB", "#00796B", "#80CBC4", "#00695C",
    ),
    SystemColor(
        "purple", QT_TRANSLATE_NOOP("SystemColors", "Purple"),
        "#8E24AA", "#E1BEE7", "#7B1FA2", "#CE93D8", "#6A1B9A",
    ),
    SystemColor(
        "indigo", QT_TRANSLATE_NOOP("SystemColors", "Indigo"),
        "#3949AB", "#C5CAE9", "#303F9F", "#9FA8DA", "#283593",
    ),
    SystemColor(
        "brown", QT_TRANSLATE_NOOP("SystemColors", "Brown"),
        "#8D6E63", "#D7CCC8", "#6D4C41", "#BCAAA4", "#5D4037",
    ),
)
# fmt: on

_BY_KEY = {color.key: color for color in PALETTE}

#: the colour of a system without a stored one (the colours before batch 10)
DEFAULT_KEYS = {1: "green", 2: "yellow", 3: "gray"}


def _number(index) -> int:
    """The system number of ``index`` (1, 2, ... ; "2" is 2); 1 when it is none."""
    try:
        number = int(str(index).strip())
    except (TypeError, ValueError):
        return 1
    return number if number >= 1 else 1


def by_key(key) -> SystemColor | None:
    """The palette colour ``key`` ("teal"), None for an unknown key."""
    return _BY_KEY.get(str(key)) if key is not None else None


def default_key(index) -> str:
    """The key of system ``index``'s default colour (further systems go round the palette)."""
    number = _number(index)
    if number in DEFAULT_KEYS:
        return DEFAULT_KEYS[number]
    return PALETTE[(number - 1) % len(PALETTE)].key


def default_color(index) -> SystemColor:
    """System ``index``'s default colour."""
    return _BY_KEY[default_key(index)]


def stored_key(project, index) -> str | None:
    """The colour key ``project`` stores for system ``index``; None when it stores none
    (or one the palette does not have)."""
    stored = (project or {}).get(PROJECT_KEY) if isinstance(project, dict) else None
    if not isinstance(stored, dict):
        return None
    key = stored.get(str(_number(index)))
    return key if by_key(key) is not None else None


def color_key(project, index) -> str:
    """The key of system ``index``'s colour in ``project`` (stored, else the default)."""
    return stored_key(project, index) or default_key(index)


def color_of(project, index) -> SystemColor:
    """System ``index``'s colour in ``project`` (a project dict; None: the default)."""
    return _BY_KEY[color_key(project, index)]


def colors_of(project, indices=(1, 2, 3)) -> dict:
    """``{index: SystemColor}`` for the systems ``indices`` of ``project``."""
    return {_number(index): color_of(project, index) for index in indices}


def set_color(project: dict, index, key: str) -> bool:
    """Store ``key`` as system ``index``'s colour in ``project``; True when it changed.

    Raises ``ValueError`` for a key the palette does not have.  The colour is not a
    calculation input (see the module doc).
    """
    if by_key(key) is None:
        raise ValueError(f"unknown system colour: {key!r}")
    stored = project.get(PROJECT_KEY)
    if not isinstance(stored, dict):
        stored = {}
    number = str(_number(index))
    changed = color_key(project, index) != key
    stored[number] = key
    project[PROJECT_KEY] = stored
    return changed


def project_of(widget):
    """The project dict of the window ``widget`` is in (the project window's
    ``project``), None when there is none."""
    seen = 0
    while widget is not None and seen < 30:
        project = getattr(widget, "project", None)
        if isinstance(project, dict):
            return project
        widget = widget.parent() if hasattr(widget, "parent") else None
        seen += 1
    return None


def color_for(widget, index) -> SystemColor:
    """System ``index``'s colour in the project of the window ``widget`` is in (the
    default when ``widget`` is in no project window)."""
    return color_of(project_of(widget), index)
