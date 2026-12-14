# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Texts for the limits a finished optimization breaks (``result.metadata["violations"]``).

The backend checks the final design against every limit the run used (see
``backend.services.optimization_service.limit_violations``); the windows only
format the entries ``{system, index, kind, value, limit}`` in the current
language.  ``kind`` is "T_min" / "T_max" (the fluid temperature where the limits apply,
°C), "soil" (soil ΔT at a plant's boundary, K) or "hull" (soil ΔT of the total field on
the hull of all areas, K).

Batch P1 (unit U13):

* a fluid entry with ``"reference"`` "inlet" / "mean" names that point ("BHE inlet",
  "mean fluid"); an entry without it is the BHE outlet, worded as before (OW-01);
* kind "invalid" (``"key"`` "t_out_min" / "t_out_max" / "soil_dt", value NaN, limit
  None): a reading that is not a number, shown as "– (no valid result)", never left out
  (V-26a).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication


def _fluid_template(kind, reference):
    """The template of a broken fluid limit at ``reference`` (None / "outlet": the BHE
    outlet, the texts of before)."""
    if reference == "inlet":
        if kind == "T_max":
            return QCoreApplication.translate("LimitReport", "%1: BHE inlet %2 °C > T_max %3 °C")
        return QCoreApplication.translate("LimitReport", "%1: BHE inlet %2 °C < T_min %3 °C")
    if reference == "mean":
        if kind == "T_max":
            return QCoreApplication.translate("LimitReport", "%1: mean fluid %2 °C > T_max %3 °C")
        return QCoreApplication.translate("LimitReport", "%1: mean fluid %2 °C < T_min %3 °C")
    if kind == "T_max":
        return QCoreApplication.translate("LimitReport", "%1: outlet %2 °C > T_max %3 °C")
    return QCoreApplication.translate("LimitReport", "%1: outlet %2 °C < T_min %3 °C")


def _invalid_line(v) -> str:
    """The line of an "invalid" entry: the reading is not a number (never "met")."""
    if v.get("key") == "soil_dt":
        return QCoreApplication.translate(
            "LimitReport",
            "%1: soil ΔT at the property boundary – (no valid result): the soil limit cannot "
            "be checked",
        )
    return QCoreApplication.translate(
        "LimitReport",
        "%1: fluid temperature – (no valid result): the fluid limits cannot be checked",
    )


def violation_lines(violations, default_name: str = "") -> list:
    """One line per broken limit; ``default_name`` names the plant of a single-plant run."""
    out = []
    for v in violations or ():
        if not isinstance(v, dict):
            continue
        kind, name = v.get("kind"), str(v.get("system") or default_name or "")
        if kind == "invalid":
            line = _invalid_line(v)
        else:
            try:
                value, limit = f"{float(v['value']):.2f}", f"{float(v['limit']):g}"
            except (KeyError, TypeError, ValueError):
                continue
            if kind == "hull":
                out.append(
                    QCoreApplication.translate(
                        "LimitReport", "Hull of all areas: soil ΔT %1 K > %2 K"
                    )
                    .replace("%1", value)
                    .replace("%2", limit)
                )
                continue
            if kind in ("T_min", "T_max"):
                text = _fluid_template(kind, v.get("reference"))
            elif kind == "soil":
                text = QCoreApplication.translate(
                    "LimitReport", "%1: soil ΔT at the property boundary %2 K > %3 K"
                )
            else:
                continue
            line = text.replace("%2", value).replace("%3", limit)
        # without a plant name the line starts with the limit itself
        out.append(line.replace("%1", name) if name else line.replace("%1: ", "", 1))
    return out
