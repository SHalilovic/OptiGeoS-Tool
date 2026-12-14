# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Which run a display shows: the source line of the results windows and the report.

The texts are made when they are shown (context "RunSource"), so they follow a
language switch.  ``run`` is a project window's results cache
(:mod:`gui.core.run_cache`); a version's stored run is ``version["run"]``.
"""

from __future__ import annotations

from datetime import datetime, timezone

from PySide6.QtCore import QCoreApplication


def kind_label(kind) -> str:
    """The name of a run kind ("simulation", "optimization", "multi_*")."""
    if kind == "simulation":
        return QCoreApplication.translate("RunSource", "Simulation")
    if kind == "optimization":
        return QCoreApplication.translate("RunSource", "Optimization")
    if kind == "multi_simulation":
        return QCoreApplication.translate("RunSource", "Joint simulation")
    if kind == "multi_optimization":
        return QCoreApplication.translate("RunSource", "Joint optimization")
    return str(kind or "–")


def local_time(iso_utc) -> str:
    """An ISO time (UTC) as local "dd.mm.yyyy HH:MM" ("–" when not known)."""
    if not iso_utc:
        return "–"
    try:
        moment = datetime.fromisoformat(str(iso_utc))
    except ValueError:
        return str(iso_utc)[:16].replace("T", " ")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%d.%m.%Y %H:%M")


def run_source_text(run, inputs_changed: bool = False, sep: str = "\n") -> str:
    """The run shown: "Last calculation: …" or the scenario it was loaded from,
    and whether the inputs changed since ("" when the cache holds no run)."""
    run = run or {}
    kind = run.get("kind")
    if not kind:
        return ""
    when = local_time(run.get("finished_utc"))
    source = run.get("source") or {}
    if source:
        text = (
            QCoreApplication.translate("RunSource", "Scenario “%1”: %2, calculated %3")
            .replace("%3", when)
            .replace("%2", kind_label(kind))
            .replace("%1", str(source.get("name") or source.get("version_id") or ""))
        )
    else:
        text = (
            QCoreApplication.translate("RunSource", "Last calculation: %1, %2")
            .replace("%2", when)
            .replace("%1", kind_label(kind))
        )
    parts = [text]
    if inputs_changed:
        parts.append(
            QCoreApplication.translate(
                "RunSource", "The inputs were changed after this calculation."
            )
        )
    return sep.join(parts)


def record_label(version) -> str:
    """The Results column of the scenario list: the run a version keeps."""
    version = version or {}
    record = version.get("run")
    if record:
        return f"{kind_label(record.get('kind'))}, {local_time(record.get('finished_utc'))}"
    if version.get("result"):
        return QCoreApplication.translate("RunSource", "Curves only")
    return "–"
