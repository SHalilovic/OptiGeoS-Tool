# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The name of each BHE system (in the code: plant / array / Anlage), batch P1 (V-18).

A system is called "BHE system 1", "BHE system 2", ... (:func:`default_name`, in the
language of the program) unless the user gave it a name of its own.  Own names are
stored in the project per system number, like the system colours
(:mod:`gui.core.system_colors`)::

    project["system_names"] = {"1": "Haus A"}

The key sits at the top level of the project, outside ``arrays``, ``site`` and
``timeline``: a name is display only.  It is no calculation input
(:func:`gui.core.run_cache.inputs_key` does not see it), a scenario does not store it
(loading one keeps the names) and a run's inputs do not hold it.  A project without the
key (every project saved before batch P1) shows the default names.  The key is written
sparsely: a system with its default name has no entry, a project without own names has
no key.

The names of a calculation's jobs stay "BHE system N" (the project window reads the
system's number from the job name); the windows show :func:`display_name`.  A system is
renamed on the project overview: "Rename…" in the system's menu (⋯) or a double-click on
its name (``ProjectWindow.rename_system``).  The results and the report use
:func:`display_name` for their titles.

Qt-free apart from the translation of the default name.
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication

#: where a project stores the own names of its systems (``{"1": "Haus A", ...}``)
PROJECT_KEY = "system_names"
#: the longest name a system can have (characters; a longer one is cut)
MAX_LENGTH = 40
_CONTEXT = "SystemNames"
_SOURCE = "BHE system %1"


def _number(index) -> int:
    """The system number of ``index`` (1, 2, ... ; "2" is 2); 1 when it is none."""
    try:
        number = int(str(index).strip())
    except (TypeError, ValueError):
        return 1
    return number if number >= 1 else 1


def _clean(name) -> str:
    """``name`` as stored: blanks at both ends removed, line breaks and tabs as spaces,
    at most :data:`MAX_LENGTH` characters."""
    text = " ".join(str(name or "").replace("\t", " ").splitlines()).strip()
    return text[:MAX_LENGTH].rstrip()


def default_name(index) -> str:
    """System ``index``'s default name ("BHE system 2"), in the language of the program."""
    text = QCoreApplication.translate("SystemNames", "BHE system %1")
    if text == _SOURCE:
        # no translation in this context yet: the one the project window used so far
        text = QCoreApplication.translate("ProjectWindow", "BHE system %1")
    return text.replace("%1", str(_number(index)))


def stored_name(project, index) -> str | None:
    """The own name ``project`` stores for system ``index``; None when it stores none (or
    an empty one)."""
    stored = (project or {}).get(PROJECT_KEY) if isinstance(project, dict) else None
    if not isinstance(stored, dict):
        return None
    name = _clean(stored.get(str(_number(index))))
    return name or None


def display_name(project, index) -> str:
    """The name system ``index`` is shown with: its own name in ``project``, else its
    default name (``project`` None: the default)."""
    return stored_name(project, index) or default_name(index)


def set_name(project: dict, index, name) -> bool:
    """Give system ``index`` of ``project`` the own name ``name`` (blanks at both ends
    removed, at most :data:`MAX_LENGTH` characters); an empty name gives it its default
    name back (its entry is removed, and the key when no entry is left).  True when the
    shown name changed.  The name is no calculation input (see the module doc)."""
    before = display_name(project, index)
    text = _clean(name)
    number = str(_number(index))
    stored = project.get(PROJECT_KEY)
    stored = dict(stored) if isinstance(stored, dict) else {}
    if text:
        stored[number] = text
    else:
        stored.pop(number, None)
    if stored:
        project[PROJECT_KEY] = stored
    else:
        project.pop(PROJECT_KEY, None)
    return display_name(project, index) != before


def names(project, indices=(1, 2, 3)) -> dict:
    """``{index: shown name}`` for the systems ``indices`` of ``project``."""
    return {_number(index): display_name(project, index) for index in indices}


def own_names(project) -> dict:
    """``{index: own name}`` of the systems of ``project`` that have one."""
    stored = (project or {}).get(PROJECT_KEY) if isinstance(project, dict) else None
    if not isinstance(stored, dict):
        return {}
    out = {}
    for key in stored:
        name = stored_name(project, key)
        if name:
            out[_number(key)] = name
    return out


def name_for(widget, index) -> str:
    """System ``index``'s shown name in the project of the window ``widget`` is in (the
    default name when ``widget`` is in no project window)."""
    # pylint: disable-next=import-outside-toplevel  # the colours' helper finds the project
    from gui.core.system_colors import project_of

    return display_name(project_of(widget), index)


__all__ = [
    "MAX_LENGTH",
    "PROJECT_KEY",
    "default_name",
    "display_name",
    "name_for",
    "names",
    "own_names",
    "set_name",
    "stored_name",
]
