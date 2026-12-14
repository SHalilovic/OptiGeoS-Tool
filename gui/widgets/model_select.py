# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Choice of the optigeos_v2 computation model (simulation and optimization settings).

The field models differ in how the heat load of the boreholes is distributed:

* ``coupled1d`` (default): the load varies with depth through the coupling of
  fluid and borehole wall, one depth profile shared by all boreholes;
* ``coupled2d``: the load varies with depth and from borehole to borehole
  (more accurate in dense fields, considerably slower);
* ``uniform``: the same load at every depth and in every borehole (the model of
  the earlier core, kept for comparison).

The soil constraint of the optimization is read at a depth chosen with
:func:`soil_depth_combo`; not every model supports every choice.  The explanation of the
models is the (i) of the model caption (:func:`model_tip`, batch T2); both drop-downs
shorten their shown text in a narrow column (the open list shows the whole texts).
"""

from __future__ import annotations

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QComboBox

from gui.widgets.info_tip import InfoTip

DEFAULT_MODEL = "coupled1d"
MODELS = ("coupled1d", "coupled2d", "uniform")

# the worst depth since batch 9 (gui_adapter.DEFAULT_SOIL_DEPTH_MODE); the other rules
# suit early design phases.  SOIL_DEPTH_MODES keeps the order of the backend's fallback
# (the first rule a model allows replaces one it does not), the drop-down shows
# SOIL_DEPTH_ORDER.
DEFAULT_SOIL_DEPTH = "argmax"
SOIL_DEPTH_MODES = ("moving", "start", "fixed", "argmax")
SOIL_DEPTH_ORDER = ("argmax", "moving", "start", "fixed")
# soil-depth choices each model can optimize with
SOIL_DEPTH_SUPPORT = {
    "coupled1d": {"moving", "start", "fixed", "argmax"},
    "coupled2d": {"start", "fixed", "argmax"},
    "uniform": {"moving"},
}


def _tr(text):
    return QCoreApplication.translate("ModelSelect", text)


def model_label(key):
    return {
        "coupled1d": _tr("Coupled 1D (recommended)"),
        "coupled2d": _tr("Coupled 2D (more accurate in dense fields, slower)"),
        "uniform": _tr("Uniform heat flux (earlier model, for comparison)"),
    }.get(key, key)


_MODEL_HINT = (
    "Coupled 1D: the heat load varies with depth, one profile for all boreholes. "
    "Coupled 2D: the load also varies from borehole to borehole. "
    "Uniform: the same load at every depth and in every borehole."
)


def model_hint():
    """The explanation of the models in the current language."""
    return _tr(_MODEL_HINT)


def model_tip() -> InfoTip:
    """The (i) of the model caption (follows a change of language)."""
    return InfoTip(model_hint)


def soil_depth_label(key):
    return {
        "moving": _tr("Middle of the current length (L/2, follows the length; early phase)"),
        "start": _tr("Middle of the start length (fixed; early phase)"),
        "fixed": _tr("Fixed depth (early phase)"),
        "argmax": _tr("Worst depth: the largest temperature change at each sensor (recommended)"),
    }.get(key, key)


def _combo(keys, label, current, default):
    combo = QComboBox()
    combo.setObjectName("formSelect")
    combo.setMinimumHeight(36)
    # a long item (the worst depth) would set the width of the whole column: the shown text
    # is shortened in a narrow column instead
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(12)
    for key in keys:
        combo.addItem(label(key), key)
    index = combo.findData(current if current in keys else default)
    combo.setCurrentIndex(max(0, index))
    return combo


def model_combo(current=None) -> QComboBox:
    """Drop-down of the computation models; ``currentData()`` is the model key."""
    return _combo(MODELS, model_label, current, DEFAULT_MODEL)


def soil_depth_combo(current=None) -> QComboBox:
    """Drop-down of the soil-constraint depth rules (the worst depth first); ``currentData()``
    is the key; ``current`` None or unknown: :data:`DEFAULT_SOIL_DEPTH`."""
    return _combo(SOIL_DEPTH_ORDER, soil_depth_label, current, DEFAULT_SOIL_DEPTH)


def retranslate_soil_depth(combo: QComboBox) -> None:
    """The rule captions in the current language."""
    for i in range(combo.count()):
        combo.setItemText(i, soil_depth_label(combo.itemData(i)))


def restrict_soil_depth(combo: QComboBox, model: str) -> None:
    """Disable the depth rules the model cannot optimize with (and leave them)."""
    allowed = SOIL_DEPTH_SUPPORT.get(model, set(SOIL_DEPTH_MODES))
    view_model = combo.model()
    for i in range(combo.count()):
        item = view_model.item(i)
        if item is not None:
            item.setEnabled(combo.itemData(i) in allowed)
    if combo.currentData() not in allowed:
        first = next(k for k in SOIL_DEPTH_MODES if k in allowed)
        combo.setCurrentIndex(combo.findData(first))
    combo.setToolTip(
        ""
        if allowed == set(SOIL_DEPTH_MODES)
        else _tr("Some depth rules are not available for this model.")
    )


def _catalog():
    """String literals for lupdate (one call per line). Runtime text goes through ``_tr``."""
    QCoreApplication.translate("ModelSelect", "Coupled 1D (recommended)")
    QCoreApplication.translate("ModelSelect", "Coupled 2D (more accurate in dense fields, slower)")
    QCoreApplication.translate("ModelSelect", "Uniform heat flux (earlier model, for comparison)")
    QCoreApplication.translate("ModelSelect", "Coupled 1D: the heat load varies with depth, one profile for all boreholes. Coupled 2D: the load also varies from borehole to borehole. Uniform: the same load at every depth and in every borehole.")
    QCoreApplication.translate("ModelSelect", "Middle of the current length (L/2, follows the length; early phase)")
    QCoreApplication.translate("ModelSelect", "Middle of the start length (fixed; early phase)")
    QCoreApplication.translate("ModelSelect", "Fixed depth (early phase)")
    QCoreApplication.translate("ModelSelect", "Worst depth: the largest temperature change at each sensor (recommended)")
    QCoreApplication.translate("ModelSelect", "Some depth rules are not available for this model.")


__all__ = [
    "DEFAULT_MODEL",
    "MODELS",
    "DEFAULT_SOIL_DEPTH",
    "SOIL_DEPTH_MODES",
    "SOIL_DEPTH_ORDER",
    "SOIL_DEPTH_SUPPORT",
    "model_combo",
    "model_hint",
    "model_label",
    "model_tip",
    "soil_depth_combo",
    "soil_depth_label",
    "restrict_soil_depth",
    "retranslate_soil_depth",
]
