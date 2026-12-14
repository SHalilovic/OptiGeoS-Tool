# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Choice of a BHE system's time step (simulation parameters and optimization settings).

Each BHE system has one time step: the drop-down is in both forms and shows the same
value.  It is stored in seconds (``simparams["dt"]``, the optimization settings
keep a copy in ``optimization["dt"]``); ``gui_adapter.time_step_setting`` reads
it.  The allowed steps and how a coarser load profile sets the calculation step
are in :mod:`backend.models.timestep`.  The explanation of the field is the (i) of its
caption (:func:`time_step_tip`, batch T2); a step longer than 1 h shows a short state
note (:func:`coarse_step_note`).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QComboBox, QLabel

from backend.models.timestep import DEFAULT_STEP_HOURS, MONTH_HOURS, STEP_HOURS
from gui.widgets.info_tip import InfoTip

_HINT = (
    "One time step per BHE system: the same field is in the simulation parameters and in "
    "the optimization parameters. A coarser load profile sets the step: daily values are "
    "calculated in 24-h steps. Monthly values: monthly steps; the peaks of the monthly "
    "table are added as short pulses."
)
_COARSE = (
    "Steps longer than 1 h average the load: short peaks and the extreme fluid "
    "temperatures (T_min, T_max) are smoothed, and the calculation is faster."
)


def _tr(text):
    return QCoreApplication.translate("TimeStepSelect", text)


def step_label(hours) -> str:
    """Drop-down text of a step [h]."""
    hours = int(hours)
    if hours == MONTH_HOURS:
        return _tr("1 month (730 h)")
    if hours == 24:
        return _tr("24 h (1 day)")
    return _tr("%1 h").replace("%1", str(hours))


def time_step_combo(hours=None) -> QComboBox:
    """Drop-down of the allowed steps; ``currentData()`` is the step in hours.  In a narrow
    column the shown text is shortened (the open list shows the whole texts)."""
    combo = QComboBox()
    combo.setObjectName("formSelect")
    combo.setMinimumHeight(36)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(12)
    for h in STEP_HOURS:
        combo.addItem(step_label(h), h)
    select_hours(combo, DEFAULT_STEP_HOURS if hours is None else hours)
    return combo


def select_hours(combo: QComboBox, hours) -> None:
    """Select the step ``hours`` (the default 1 h when it is not in the list)."""
    index = combo.findData(int(hours)) if hours is not None else -1
    combo.setCurrentIndex(index if index >= 0 else max(0, combo.findData(DEFAULT_STEP_HOURS)))


def retranslate_combo(combo: QComboBox) -> None:
    """Item texts in the current language."""
    for i in range(combo.count()):
        combo.setItemText(i, step_label(combo.itemData(i)))


def _hint(text, object_name) -> QLabel:
    label = QLabel()
    label.setObjectName(object_name)
    label.setWordWrap(True)
    # same properties as gui.core.i18n.bind, in this module's context
    label.setProperty("i18n", text)
    label.setProperty("i18nCtx", "TimeStepSelect")
    label.setProperty("i18nHow", "text")
    label.setText(_tr(text))
    return label


def time_step_tip() -> InfoTip:
    """The (i) of the time step's caption: one step per BHE system, a coarser load profile
    sets it (follows a change of language)."""
    return InfoTip(lambda: _tr(_HINT))


def coarse_step_note(object_name="sectionHint") -> QLabel:
    """State note shown for a step longer than 1 h (the load is averaged)."""
    return _hint(_COARSE, object_name)


def not_allowed_text(stored_hours, hours) -> str:
    """Note for a saved step that is not in the list (``hours`` is selected instead)."""
    return (
        _tr("The saved time step of %1 h is not available; %2 is selected.")
        .replace("%1", f"{float(stored_hours):g}")
        .replace("%2", step_label(hours))
    )


def _catalog():
    """String literals for lupdate (one call per line). Runtime text goes through ``_tr``."""
    QCoreApplication.translate("TimeStepSelect", "1 month (730 h)")
    QCoreApplication.translate("TimeStepSelect", "24 h (1 day)")
    QCoreApplication.translate("TimeStepSelect", "%1 h")
    QCoreApplication.translate("TimeStepSelect", "One time step per BHE system: the same field is in the simulation parameters and in the optimization parameters. A coarser load profile sets the step: daily values are calculated in 24-h steps. Monthly values: monthly steps; the peaks of the monthly table are added as short pulses.")
    QCoreApplication.translate("TimeStepSelect", "Steps longer than 1 h average the load: short peaks and the extreme fluid temperatures (T_min, T_max) are smoothed, and the calculation is faster.")
    QCoreApplication.translate("TimeStepSelect", "The saved time step of %1 h is not available; %2 is selected.")


__all__ = [
    "step_label",
    "time_step_combo",
    "select_hours",
    "retranslate_combo",
    "time_step_tip",
    "coarse_step_note",
    "not_allowed_text",
]
