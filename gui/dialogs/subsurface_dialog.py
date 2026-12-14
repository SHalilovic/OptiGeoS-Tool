# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Untergrund (subsurface) — interactive geological profile.

Layout follows the V0.1 mockup:

* header  — back, title, T-Log Tabelle/Importieren, Schichten-Tabelle,
            Grundwasser toggle, Projekt Details;
* left    — searchable material library (no colour swatches);
* centre  — interactive profile: depths, material drop-downs, groundwater
            circles, the measured T-Log curve and, dashed, the temperature
            profile the calculation uses (T0, rising with qGEO / λ of each layer;
            the soil and flow batch: piecewise linear, bends at the layer bottoms);
* below   — T0, qGEO and the resulting temperature gradient of each layer.

Nothing is a static picture: every element writes back into the same layer model
(:class:`GeologyProfileWidget.layers`), so the table, the drop-downs, the drag
handles and the plot always show the same data.

Groundwater (batch T3): the calculation uses the heat-transport velocity ``v``
(``adv_velocity``).  The optional **Darcy q** below it (``adv_darcy_velocity``, kept as
typed, information only: :mod:`gui.core.groundwater`) fills in ``v = q · ρc of water / ρc
of the ground`` when it is typed, with ρc of the ground of the "Effective values" line
(this BHE system's layers down to its averaging depth); a line below shows the factor in
use.  Nothing recomputes ``v`` later (opening, loading, another layer), and typing ``v``
clears ``q``.  Back, Cancel and Esc ask before unsaved changes are lost
(:class:`~gui.widgets.leave_guard.GuardedForm`).

Batch P1 (partner tests):

* flow direction (PE-08 / V-24): the field shows and takes the azimuth (0° = north,
  clockwise, where the water flows to) with a small compass; ``adv_direction_deg`` keeps
  the mathematical convention (0° = east, counter-clockwise, :mod:`gui.core.flow_direction`)
  and an unedited field writes the loaded text back unchanged.  While groundwater is ticked
  a blank or non-numeric direction is red and blocks Save;
* "Include groundwater flow" is a clearly visible box under the heading "Groundwater", with
  a muted line while it is off (PE-17);
* layers (V-02, V-13, WF-02, ROB-12): "+ Layer" and "Layer table" in the profile card, a
  right-click menu on the profile (split, delete, add below, aquifer mark, material), a
  schematic depth axis for thin layers, the layer table pop-up refuses equal or not
  increasing depths (nothing is applied); a typed or dragged depth never reaches a
  neighbouring boundary;
* the user's own library materials are marked "own" and can be edited or deleted (V-21);
* the ground-temperature and groundwater fields are checked while typing by the rules of
  :mod:`gui.core.input_rules` (PE-03, PE-05, PE-07, ROB-14): red for a value that is not a
  number, missing or outside the hard limits (qGEO typed in mW/m², T0 in Kelvin: a hint),
  which blocks Save; yellow for an unusual value.  Under the velocity a line names its class
  (``backend.validation.groundwater_plausibility``: model limits, the Darcy velocity in m/day
  with a unit hint, or refused above 0.01 m/s; PE-03b, V-26b).  A typed negative velocity is
  red ("add 180° to the direction"); a negative velocity stored by an older project is shown
  as its magnitude with the direction turned by 180° (the same flow), with a note, and the
  form counts as changed (PE-10);
* optional k_f and i above Darcy q (V-25): both typed fill in q = k_f · i and v from q;
  typing q clears k_f and i, typing v clears q, k_f and i (keys ``adv_kf``,
  ``adv_hydraulic_gradient``: information only, like q);
* the profile column "Aquifer" marks the water-bearing layers; groundwater acts only in them
  (batch P2, decision 6): the calculation uses v_eff = v · h_aq / L, and a note under the
  groundwater block says so when the marked layers do not cover the averaging depth
  (``gui_adapter.aquifer_note``, the same text as the run set-up); with no layer marked it
  shows in red that the calculation is blocked (``gui.core.input_rules.aquifer_text``).
"""

from __future__ import annotations

import math
import os

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QFrame,
    QWidget,
    QSizePolicy,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QMenu,
    QMessageBox,
    QToolTip,
)
from PySide6.QtCore import Qt, QEvent, QPoint, QPointF, QRect, QSize, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)

from database.connection import STORE_ERRORS
from database.materials_store import (
    MATERIAL_LIMITS,
    delete_material,
    is_shipped,
    save_materials,
)
from gui.core import paths
from gui.core import table_import
from gui.core.table_import import RowError, fill
from gui.core.i18n import bind
from gui.core.layout import layout_mode
from gui.core import flow_direction, groundwater, input_rules
from gui.core.numbers import EMPTY, INVALID, parse_number
from gui.style import apply_style, fit_px, text_scale
from gui.widgets.controls import classify_number, field_note, mark_input
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.leave_guard import GuardedForm
from gui.widgets import run_log_ui
from gui.widgets.wrap_check import wrap_check_row
from gui.widgets.page_chrome import make_back_pill, make_details_button, open_project_details
from gui.widgets.dialog_footer import add_dialog_footer
from gui.dialogs.table_popup import _TablePopup
from backend.models.soil_profile import geothermal_profile
from gui.core import gui_adapter, plausibility
from gui.core import ui_utils
from PySide6.QtWidgets import QScrollArea

# Stratigraphy table columns.  Only depth + material drive the solver; the
# thermal columns are optional per-layer overrides of the material library.
_STRAT_UNITS = ["λ [W/(m·K)]", "cᵥ [MJ/(m³·K)]"]

_DEFAULT_LAYERS = [(32.0, "Ton/Schluff, wassergesättigt"), (65.0, "Sandstein"), (100.0, "Granit")]


def _default_layer_model():
    """The layers of a new subsurface, with λ / cᵥ from the material library."""
    model = []
    for depth, material in _DEFAULT_LAYERS:
        lam, cv = gui_adapter.material_defaults(material)
        model.append({"depth": depth, "material": material, "lam": lam, "cv": cv, "gw": False})
    return model


def _num(text, default=None):
    """A number of a field or cell (:func:`gui.core.numbers.parse_number`: a decimal comma
    is read); ``default`` when it is blank or not one finite number."""
    number, status = parse_number(text)
    return default if status else number


def _finite(text):
    """A finite number of a field (a decimal comma accepted); None otherwise."""
    number = _num(text)
    return number if number is not None and math.isfinite(number) else None


def _fmt(value):
    """Compact number formatting: 32.0 -> '32', 32.5 -> '32.5'."""
    if value is None:
        return ""
    return f"{value:g}"


def _sci(value, digits):
    """``value`` in scientific notation with ``digits`` decimals and a short exponent:
    2e-7 -> '2.0e-7' (1 decimal), 3.456e-7 -> '3.46e-7' (2)."""
    mantissa, exponent = f"{float(value):.{int(digits)}e}".split("e")
    return f"{mantissa}e{int(exponent)}"


def _magnitude_text(value):
    """The text of a NEGATIVE number ``value`` without its minus sign (the stored text kept
    where it can be), else None."""
    number = _finite(value)
    if number is None or not number < 0.0:
        return None
    text = str(value).strip()
    if text[:1] in ("-", "−") and _finite(text[1:]) == -number:
        return text[1:].strip()
    return f"{abs(number):.12g}"


def _positive_flow(velocity, direction):
    """``(velocity text, direction text)`` of a NEGATIVE velocity stored by an older project
    (PE-10), as the same flow with a positive velocity: the magnitude (the stored text without
    its minus sign) and the stored direction turned by 180° (the mathematical convention of
    the key); None when the velocity is not a negative number or the direction is not a
    number (the field then shows the stored values and the rules mark them)."""
    magnitude = _magnitude_text(velocity)
    turned = _finite(direction)
    if magnitude is None or turned is None:
        return None
    return magnitude, f"{(turned + 180.0) % 360.0:.12g}"


def _schematic_heights(thicknesses, height, minimum):
    """Pixel heights of layers ``thicknesses`` [m] on a plot ``height`` px high: every layer
    at least ``minimum`` px, the rest of the height shared in proportion to the thickness
    (the layers below ``minimum`` are fixed at it, the others share again until none is
    below); equal shares when even that does not fit.  ``(heights, proportional)``."""
    n = len(thicknesses)
    if n == 0:
        return [], True
    if n * minimum >= height:
        return [height / n] * n, False
    fixed = [False] * n
    while True:
        free_height = height - minimum * sum(fixed)
        free_depth = sum(t for t, f in zip(thicknesses, fixed) if not f)
        if free_depth <= 0.0:
            # only layers without thickness are left: they share the rest equally
            count = n - sum(fixed)
            share = free_height / count if count else 0.0
            return [minimum if f else share for f in fixed], False
        changed = False
        for i, (t, f) in enumerate(zip(thicknesses, fixed)):
            if not f and t / free_depth * free_height < minimum - 1e-9:
                fixed[i] = True
                changed = True
        if not changed:
            heights = [
                minimum if f else t / free_depth * free_height
                for t, f in zip(thicknesses, fixed)
            ]
            return heights, not any(fixed)


class _CompassWidget(QWidget):
    """A small compass beside the flow direction field: an arrow towards the azimuth
    (0° = up = north, clockwise), nothing while the field holds no number."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("flowCompass")
        self.setFixedSize(24, 24)
        self.azimuth = None

    def set_azimuth(self, azimuth):
        """Point the arrow to ``azimuth`` [°] (None: no arrow)."""
        self.azimuth = None if azimuth is None else float(azimuth) % 360.0
        self.update()

    def paintEvent(self, _event):
        """A circle with a north tick and the arrow."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor("#94A3B8"), 1))
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.drawEllipse(rect)
        centre = QPointF(rect.center())
        painter.translate(centre)
        # north tick
        painter.setPen(QPen(QColor("#94A3B8"), 1.5))
        painter.drawLine(QPointF(0, -rect.height() / 2 + 1), QPointF(0, -rect.height() / 2 + 4))
        if self.azimuth is None:
            painter.end()
            return
        painter.rotate(self.azimuth)  # clockwise on the screen: an azimuth
        painter.setPen(QPen(QColor("#3E6313"), 2))
        painter.drawLine(QPointF(0, 7), QPointF(0, -4))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#3E6313")))
        painter.drawPolygon(QPolygonF([QPointF(0, -9), QPointF(-4.5, -2), QPointF(4.5, -2)]))
        painter.end()


class GeologyProfileWidget(QWidget):
    """Interactive geological profile: layers, groundwater, T-Log.

    The layer model is a list of dicts ``{depth, material, lam, cv, gw}`` where
    ``depth`` is the *bottom* depth of the layer in metres (cumulative, ordered).
    Depth boxes and material drop-downs are real child widgets positioned over
    the painted profile, so typing and picking work exactly like anywhere else in
    the app; the boundary handles are painted and dragged.

    Batch P1 (V-02, WF-02b, ROB-12): the depth axis is schematic, piecewise linear: every
    layer gets at least ``_MIN_LAYER_PX`` px, the rest of the height in proportion to the
    thickness (:meth:`_y_of` / :meth:`_depth_at` are the only mapping; frozen while a
    boundary is dragged); the widget grows with the number of layers.  A right-click menu
    splits, deletes, adds, marks and assigns layers; a double-click splits a layer (on a
    handle: removes that boundary).  A boundary never reaches its neighbour (dragged: kept
    0.5 m away; typed: refused).
    """

    layersChanged = Signal()
    materialAssigned = Signal(str)

    # painting geometry
    _TOP = 54
    _BOTTOM = 28
    _AXIS_X = 104
    _GW_X = 316
    _TLOG_X0 = 372
    # the schematic depth axis: every layer at least this high
    _MIN_LAYER_PX = 30
    # the gap between two boundaries a drag keeps [m]
    _GAP_M = 0.5
    # the thickness of a layer added below the deepest one [m]
    _ADD_STEP_M = 10.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self._base_min = (620, 380)
        self.setMinimumSize(*self._base_min)
        self.setObjectName("profileCanvas")
        self.setMouseTracking(True)
        self._frozen_map = None  # the depth axis while a boundary is dragged
        self._tlog_left = self._TLOG_X0  # left edge of the T-log column (from the headers)

        self.layers = _default_layer_model()
        self.tlog = []  # [(depth, temperature), ...]
        # the profile the calculation uses: T0 [°C] and the gradient qGEO / λ [K/m], one
        # number (a straight line) or per layer [[bottom m, K/m], ...] (None: not complete,
        # no line is drawn)
        self.used_t0 = None
        self.used_gradient = None
        self.gw_enabled = False
        self.materials = []  # names offered in the per-layer drop-down

        self._depth_edits = []
        self._mat_combos = []
        self._marked_layers = set()  # layers without λ / cᵥ: their drop-down is red
        # layers with an unusual λ or cᵥ (gui.core.plausibility): yellow, never blocking
        self._warned_layers = set()
        self._drag_index = None
        self._hover_index = None
        self.last_refusal = ""  # the last typed depth that was refused (its message)
        # Set by the library panel: the next click on a layer band assigns it.
        self.armed_material = None

        self._rebuild_widgets()

    # ------------------------------------------------------------------ model
    def total_depth(self) -> float:
        """Return the deepest layer boundary, in metres."""
        return max((layer["depth"] for layer in self.layers), default=100.0) or 100.0

    def set_materials(self, names):
        """Replace the material names that can be assigned to layers."""
        self.materials = list(names)
        self._rebuild_widgets()

    def set_layers(self, layers, gw_flags=None):
        """Replace the layer model. ``layers`` rows may be 2- or 4-element."""
        model = []
        for i, row in enumerate(layers or []):
            depth = _num(row[0]) if len(row) > 0 else None
            if depth is None:
                continue
            material = str(row[1]).strip() if len(row) > 1 else ""
            lam = _num(row[2]) if len(row) > 2 else None
            cv = _num(row[3]) if len(row) > 3 else None
            if material and (lam is None or cv is None):
                # each blank value from the library, as the calculation takes it
                lib_lam, lib_cv = gui_adapter.material_defaults(material)
                lam = lam if lam is not None else lib_lam
                cv = cv if cv is not None else lib_cv
            gw = bool(gw_flags[i]) if gw_flags and i < len(gw_flags) else False
            model.append({"depth": depth, "material": material, "lam": lam, "cv": cv, "gw": gw})
        model.sort(key=lambda layer: layer["depth"])
        self.layers = model or _default_layer_model()
        self._rebuild_widgets()
        self.layersChanged.emit()

    def set_layer_marks(self, indices):
        """Mark the material drop-downs of the layers ``indices`` red (no λ / cᵥ)."""
        self._marked_layers = set(indices or ())
        self._apply_layer_marks()

    def set_layer_warnings(self, indices):
        """Mark the material drop-downs of the layers ``indices`` yellow (an unusual λ or
        cᵥ); a red mark (:meth:`set_layer_marks`) wins."""
        self._warned_layers = set(indices or ())
        self._apply_layer_marks()

    def _apply_layer_marks(self):
        for i, combo in enumerate(self._mat_combos):
            state = "error" if i in self._marked_layers else ""
            if not state and i in self._warned_layers:
                state = "warn"
            if (combo.property("state") or "") != state:
                combo.setProperty("state", state)
                combo.style().unpolish(combo)
                combo.style().polish(combo)

    def set_tlog(self, rows):
        """Replace the measured depth and temperature rows."""
        clean = []
        for row in rows or []:
            d, t = _num(row[0] if len(row) > 0 else None), _num(row[1] if len(row) > 1 else None)
            if d is not None and t is not None:
                clean.append((d, t))
        clean.sort(key=lambda r: r[0])
        self.tlog = clean
        self.update()

    def set_used_profile(self, t0, rows):
        """Store the profile the calculation uses, drawn beside the measured log.

        ``rows``: the gradient per layer ``[[bottom m, qGEO / λ K/m], ...]`` in depth order
        (``backend.models.soil_profile.geothermal_profile``; the line bends at each layer
        bottom, below the table it keeps the deepest layer's gradient), or one gradient
        [K/m] (a straight line T0 + gradient · z).  ``None`` for either value: no line
        (the inputs are not complete).
        """
        self.used_t0 = None if t0 is None else float(t0)
        if rows is None:
            self.used_gradient = None
        elif isinstance(rows, (list, tuple)):
            self.used_gradient = [(float(bottom), float(g)) for bottom, g in rows] or None
        else:
            self.used_gradient = float(rows)
        self.update()

    def set_gw_enabled(self, enabled: bool):
        """Show or hide groundwater on the profile."""
        self.gw_enabled = bool(enabled)
        if not self.gw_enabled:
            for layer in self.layers:
                layer["gw"] = False
        self.update()
        self.layersChanged.emit()

    def assign_material(self, index: int, name: str):
        """Assign a library material and pre-fill λ / cᵥ from the database."""
        if 0 <= index < len(self.layers):

            lam, cv = gui_adapter.material_defaults(name)
            self.layers[index]["material"] = name
            self.layers[index]["lam"] = lam
            self.layers[index]["cv"] = cv
            combo = self._mat_combos[index]
            combo.blockSignals(True)
            if name and combo.findText(name) < 0:
                combo.addItem(name)
            combo.setCurrentText(name)
            combo.blockSignals(False)
            self.update()
            self.layersChanged.emit()

    def layer_top(self, index) -> float:
        """The top depth [m] of layer ``index`` (the bottom of the layer above, else 0)."""
        return float(self.layers[index - 1]["depth"]) if index > 0 else 0.0

    def split_layer(self, index, depth) -> bool:
        """Split layer ``index`` at ``depth`` [m, rounded to 0.1 m]: the new upper part copies
        the material, λ, cᵥ and the aquifer mark.  Refused (False) unless the depth lies
        inside the layer."""
        if not 0 <= index < len(self.layers):
            return False
        depth = round(float(depth), 1)
        if not self.layer_top(index) < depth < float(self.layers[index]["depth"]):
            return False
        layer = self.layers[index]
        self.layers.insert(index, {**layer, "depth": depth})
        self._rebuild_widgets()
        self.layersChanged.emit()
        return True

    def delete_layer(self, index) -> bool:
        """Delete layer ``index``; the layer below moves up to its top (the deepest layer:
        the layer above becomes the deepest).  Refused (False) for the only layer."""
        if len(self.layers) <= 1 or not 0 <= index < len(self.layers):
            return False
        self.layers.pop(index)
        self._rebuild_widgets()
        self.layersChanged.emit()
        return True

    def add_layer_below(self, thickness=None) -> int:
        """Add a layer ``thickness`` m (default 10 m) below the deepest one, without a
        material (its drop-down asks for one); returns its index."""
        step = self._ADD_STEP_M if thickness is None else float(thickness)
        bottom = max((float(layer["depth"]) for layer in self.layers), default=0.0)
        self.layers.append(
            {"depth": round(bottom + step, 1), "material": "", "lam": None, "cv": None,
             "gw": False}
        )
        self._rebuild_widgets()
        self.layersChanged.emit()
        return len(self.layers) - 1

    def toggle_aquifer(self, index) -> bool:
        """Mark or unmark layer ``index`` as an aquifer (only while groundwater is on);
        returns the new mark."""
        if not self.gw_enabled or not 0 <= index < len(self.layers):
            return False
        self.layers[index]["gw"] = not self.layers[index]["gw"]
        self.update()
        self.layersChanged.emit()
        return self.layers[index]["gw"]

    # ------------------------------------------------------- child widgets
    def set_base_minimum(self, width, height):
        """The smallest size of the canvas for the window layout; it grows when the layers
        need more height (every layer at least ``_MIN_LAYER_PX`` px)."""
        self._base_min = (int(width), int(height))
        self._apply_minimum()

    def _needed_height(self) -> int:
        return self._TOP + self._BOTTOM + self.min_layer_px() * len(self.layers) + 2

    def _editor_heights(self):
        """``(depth box, drop-down)`` heights [px] as their style draws them (at least 26)."""
        edit_h = combo_h = 26
        if self._depth_edits:
            edit = self._depth_edits[0]
            edit_h = max(edit_h, edit.sizeHint().height(), edit.minimumHeight())
        if self._mat_combos:
            combo = self._mat_combos[0]
            combo_h = max(combo_h, combo.sizeHint().height(), combo.minimumHeight())
        return edit_h, combo_h

    def min_layer_px(self) -> int:
        """The smallest height of a layer on the depth axis: ``_MIN_LAYER_PX``, more when a
        depth box or a drop-down is higher (larger text), so two never overlap."""
        return max(self._MIN_LAYER_PX, max(self._editor_heights()) + 2)

    def _apply_minimum(self):
        width, height = self._base_min
        self.setMinimumSize(width, max(height, self._needed_height()))

    def _rebuild_widgets(self):
        # setParent(None) detaches immediately; deleteLater alone would leave the
        # old editors painted until the event loop processes deferred deletes.
        for w in self._depth_edits + self._mat_combos:
            w.setParent(None)
            w.deleteLater()
        self._depth_edits, self._mat_combos = [], []

        for i, layer in enumerate(self.layers):
            edit = QLineEdit(_fmt(layer["depth"]), self)
            edit.setObjectName("formInput")
            edit.setAlignment(Qt.AlignmentFlag.AlignRight)
            bind(self, edit, "Layer base depth — type a number or drag the handle", how="tooltip")
            edit.editingFinished.connect(lambda idx=i: self._depth_typed(idx))
            edit.show()
            self._depth_edits.append(edit)

            combo = QComboBox(self)
            combo.setObjectName("formSelect")
            combo.addItems([""] + self.materials)
            combo.setEditable(False)
            bind(self, combo, "Material of this layer", how="tooltip")
            if layer["material"] and combo.findText(layer["material"]) < 0:
                combo.addItem(layer["material"])
            combo.setCurrentText(layer["material"])
            combo.currentTextChanged.connect(lambda text, idx=i: self._material_picked(idx, text))
            combo.show()
            self._mat_combos.append(combo)

        self._apply_layer_marks()
        self._apply_minimum()
        self._relayout()
        self.update()

    def _depth_typed(self, index):
        """A typed bottom depth: refused (the old value comes back, a tooltip says why) when
        it is not a number or does not lie between the layers above and below."""
        if not (0 <= index < len(self.layers)):
            return
        edit = self._depth_edits[index]
        value = _num(edit.text())
        upper = self.layer_top(index)
        lower = self.layers[index + 1]["depth"] if index + 1 < len(self.layers) else None
        if value is not None and value > upper and (lower is None or value < lower):
            self._set_depth(index, value)
            if index < len(self._depth_edits):
                # the depth kept: rounded to 0.1 m, or the old one when it rounds to it or
                # the neighbours leave no room (_set_depth changes nothing then)
                self._depth_edits[index].setText(_fmt(self.layers[index]["depth"]))
            return
        current = self.layers[index]["depth"]
        edit.setText(_fmt(current))
        if value is None or abs(value - current) < 1e-9:
            return
        if lower is None:
            text = fill(
                self.tr("Layer %1 must end below %2 m (the end of the layer above)."),
                index + 1,
                _fmt(upper),
            )
        else:
            text = fill(
                self.tr(
                    "Layer %1 must end between %2 m and %3 m (the ends of the layers above "
                    "and below). To change the order, use the layer table."
                ),
                index + 1,
                _fmt(upper),
                _fmt(lower),
            )
        self.last_refusal = text  # for check scripts
        if edit.isVisible():
            QToolTip.showText(edit.mapToGlobal(QPoint(0, edit.height())), text, edit)

    def _material_picked(self, index, text):
        if 0 <= index < len(self.layers):

            lam, cv = gui_adapter.material_defaults(text) if text else (None, None)
            self.layers[index]["material"] = text
            self.layers[index]["lam"] = lam
            self.layers[index]["cv"] = cv
            self.update()
            self.layersChanged.emit()

    def _set_depth(self, index, value):
        """Move a boundary to ``value`` [m, rounded to 0.1 m], kept ``_GAP_M`` away from its
        neighbours (a boundary dragged onto another one stops before it: no two layers end
        at the same depth); nothing changes when the neighbours leave no room."""
        upper = self.layer_top(index)
        lower = self.layers[index + 1]["depth"] if index + 1 < len(self.layers) else None
        value = max(float(value), upper + self._GAP_M)
        if lower is not None:
            value = min(value, lower - self._GAP_M)
        value = round(value, 1)
        if value <= upper or (lower is not None and value >= lower):
            return
        if abs(value - float(self.layers[index]["depth"])) < 1e-9:
            return
        self.layers[index]["depth"] = value
        self._depth_edits[index].setText(_fmt(self.layers[index]["depth"]))
        self._relayout()
        self.update()
        self.layersChanged.emit()

    # ------------------------------------------------------------- geometry
    def _plot_height(self):
        return max(40, self.height() - self._TOP - self._BOTTOM)

    def _compute_axis(self):
        """``(knots, proportional)``: the depth axis as ``[(depth m, y px), ...]`` from the
        surface (0 m at ``_TOP``) to the deepest boundary (the bottom of the plot), piecewise
        linear with a knot at every layer bottom (:func:`_schematic_heights`: every layer at
        least ``_MIN_LAYER_PX`` px); ``proportional`` when no layer needed the minimum."""
        bottoms = [float(layer["depth"]) for layer in self.layers]
        if not bottoms:
            return [(0.0, float(self._TOP)), (100.0, float(self._TOP + self._plot_height()))], True
        tops = [0.0] + bottoms[:-1]
        thicknesses = [max(0.0, bottom - top) for top, bottom in zip(tops, bottoms)]
        heights, proportional = _schematic_heights(
            thicknesses, float(self._plot_height()), float(self.min_layer_px())
        )
        knots = [(0.0, float(self._TOP))]
        y = float(self._TOP)
        for bottom, height in zip(bottoms, heights):
            y += height
            knots.append((bottom, y))
        return knots, proportional

    def _axis(self):
        """The depth axis in use: frozen while a boundary is dragged (the handle stays under
        the pointer), else :meth:`_compute_axis`."""
        if self._frozen_map is not None:
            return self._frozen_map
        return self._compute_axis()

    def is_schematic(self) -> bool:
        """True when the depth axis is not proportional (a thin layer got the minimum height;
        the caption "schematic depth scale" is shown)."""
        return not self._axis()[1]

    def _y_of(self, depth):
        """The height [px] of ``depth`` [m] on the depth axis (one of the two mapping
        functions, with :meth:`_depth_at`; beyond the ends the end segments are extended)."""
        knots = self._axis()[0]
        depth = float(depth)
        for (d0, y0), (d1, y1) in zip(knots, knots[1:]):
            if depth <= d1 or (d1, y1) == knots[-1]:
                if d1 - d0 <= 0.0:
                    return y1
                return y0 + (depth - d0) / (d1 - d0) * (y1 - y0)
        return knots[-1][1]

    def _depth_at(self, y):
        """The depth [m] at the height ``y`` [px] (the inverse of :meth:`_y_of`, never above
        0 m)."""
        knots = self._axis()[0]
        y = float(y)
        for (d0, y0), (d1, y1) in zip(knots, knots[1:]):
            if y <= y1 or (d1, y1) == knots[-1]:
                if y1 - y0 <= 0.0:
                    return max(0.0, d1)
                return max(0.0, d0 + (y - y0) / (y1 - y0) * (d1 - d0))
        return max(0.0, knots[-1][0])

    def _with_knots(self, samples):
        """``samples`` ``[(depth, value), ...]`` (sorted by depth) with a point added at every
        knot of the depth axis between two samples (interpolated linearly in depth): a line
        that is straight in depth bends at the layer bottoms like the axis."""
        if len(samples) < 2:
            return list(samples)
        knots = [d for d, _y in self._axis()[0][1:-1]]
        out = [samples[0]]
        for (d0, v0), (d1, v1) in zip(samples, samples[1:]):
            for knot in knots:
                if d0 < knot < d1:
                    out.append((knot, v0 + (knot - d0) / (d1 - d0) * (v1 - v0)))
            out.append((d1, v1))
        return out

    def _handle_rect(self, index):
        y = int(self._y_of(self.layers[index]["depth"]))
        return QRect(self._AXIS_X + 2, y - 10, 26, 20)

    def _circle_rect(self, index):
        top = self._y_of(self.layers[index - 1]["depth"]) if index > 0 else self._TOP
        mid = int((top + self._y_of(self.layers[index]["depth"])) / 2)
        return QRect(self._GW_X, mid - 9, 18, 18)

    def _in_profile_band(self, pos) -> bool:
        return self._AXIS_X - 60 <= pos.x() <= self._GW_X - 10

    def _layer_at(self, pos):
        """Index of the layer band under ``pos``, or None if outside the profile."""
        if not self._in_profile_band(pos):
            return None
        return self.layer_index_at(pos.y())

    def layer_index_at(self, y):
        """Index of the layer whose band holds the height ``y`` [px] (None above the surface
        or below the deepest boundary)."""
        for i in range(len(self.layers)):
            top = self._y_of(self.layers[i - 1]["depth"]) if i > 0 else self._TOP
            if top <= y <= self._y_of(self.layers[i]["depth"]):
                return i
        return None

    def _relayout(self):
        """Place the depth boxes on their boundaries and the drop-downs in the middle of
        their layers (centred, at the height their style draws them)."""
        edit_h, combo_h = self._editor_heights()
        for i, layer in enumerate(self.layers):
            if i >= len(self._depth_edits):
                break
            y = int(round(self._y_of(layer["depth"])))
            self._depth_edits[i].setGeometry(8, y - edit_h // 2, 66, edit_h)

            top = self._y_of(self.layers[i - 1]["depth"]) if i > 0 else self._TOP
            mid = int(round((top + y) / 2))
            self._mat_combos[i].setGeometry(self._AXIS_X + 34, mid - combo_h // 2, 150, combo_h)

    def resizeEvent(self, event):
        """Apply the layout that fits the new width."""
        super().resizeEvent(event)
        self._relayout()

    # ---------------------------------------------------------- interaction
    def mousePressEvent(self, event):
        """Start dragging a layer boundary (the depth axis is frozen until the release), or
        select a layer."""
        pos = event.position().toPoint()
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        for i in range(len(self.layers)):
            if self._handle_rect(i).contains(pos):
                self._drag_index = i
                self._frozen_map = self._compute_axis()
                self.setCursor(Qt.CursorShape.SizeVerCursor)
                return
        # A material armed in the library is dropped onto the clicked layer.
        if self.armed_material:
            index = self._layer_at(pos)
            if index is not None:
                name = self.armed_material
                self.armed_material = None
                self.assign_material(index, name)
                self.materialAssigned.emit(name)
                return
        if self.gw_enabled:
            for i in range(len(self.layers)):
                if self._circle_rect(i).contains(pos):
                    self.layers[i]["gw"] = not self.layers[i]["gw"]
                    self.update()
                    self.layersChanged.emit()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        """Move the dragged layer boundary with the pointer."""
        pos = event.position().toPoint()
        if self._drag_index is not None:
            self._set_depth(self._drag_index, self._depth_at(pos.y()))
            return
        hover = None
        for i in range(len(self.layers)):
            if self._handle_rect(i).contains(pos):
                hover = i
                break
        if hover != self._hover_index:
            self._hover_index = hover
            self.setCursor(
                Qt.CursorShape.SizeVerCursor if hover is not None else Qt.CursorShape.ArrowCursor
            )
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        """Stop dragging a layer boundary; the depth axis follows the new depths again."""
        dragged = self._drag_index is not None
        self._drag_index = None
        self._frozen_map = None
        self.setCursor(Qt.CursorShape.ArrowCursor)
        if dragged:
            self._relayout()
            self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        """Double-click a handle to remove that boundary (:meth:`delete_layer`), a layer to
        split it there (:meth:`split_layer`: both parts keep its material)."""
        pos = event.position().toPoint()
        self._drag_index = None
        self._frozen_map = None
        for i in range(len(self.layers)):
            if self._handle_rect(i).contains(pos):
                self.delete_layer(i)
                return
        index = self._layer_at(pos)
        if index is not None:
            self.split_layer(index, self._depth_at(pos.y()))

    # ------------------------------------------------------------ menu
    def context_menu(self, pos) -> QMenu:
        """The right-click menu at ``pos`` (widget coordinates), not shown yet: split the
        layer there, delete it, add a layer below the deepest one, mark it as an aquifer
        (while groundwater is on) and assign a library material."""
        menu = QMenu(self)
        index = self.layer_index_at(pos.y())
        if index is not None:
            depth = round(self._depth_at(pos.y()), 1)
            split = menu.addAction(fill(self.tr("Split layer here (at %1 m)"), _fmt(depth)))
            split.setObjectName("splitLayer")
            split.setEnabled(self.layer_top(index) < depth < float(self.layers[index]["depth"]))
            split.triggered.connect(lambda _checked=False: self.split_layer(index, depth))
            material = self.layers[index]["material"] or self.tr("no material")
            delete = menu.addAction(fill(self.tr("Delete layer %1 (%2)"), index + 1, material))
            delete.setObjectName("deleteLayer")
            # the only layer stays (delete_layer refuses it)
            delete.setEnabled(len(self.layers) > 1)
            delete.triggered.connect(lambda _checked=False: self.delete_layer(index))
        add = menu.addAction(self.tr("Add layer below (+10 m)"))
        add.setObjectName("addLayer")
        add.triggered.connect(lambda _checked=False: self.add_layer_below())
        if index is not None and self.gw_enabled:
            if self.layers[index]["gw"]:
                text = self.tr("Unmark as aquifer")
            else:
                text = self.tr("Mark as aquifer")
            aquifer = menu.addAction(text)
            aquifer.setObjectName("toggleAquifer")
            aquifer.triggered.connect(lambda _checked=False: self.toggle_aquifer(index))
        if index is not None and self.materials:
            assign = menu.addMenu(self.tr("Assign material"))
            assign.setObjectName("assignMaterial")
            current = self.layers[index]["material"]
            for name in self.materials:
                action = assign.addAction(name)
                action.setCheckable(True)
                action.setChecked(name == current)
                action.triggered.connect(
                    lambda _checked=False, n=name: self.assign_material(index, n)
                )
        return menu

    def contextMenuEvent(self, event):
        """Show :meth:`context_menu` at the pointer."""
        self._drag_index = None
        self._frozen_map = None
        self.context_menu(event.pos()).exec(event.globalPos())

    # ------------------------------------------------------- aquifer column
    def aquifer_tip(self) -> str:
        """The tooltip of the "Aquifer" column (its header and circles; batch P2, decision 6)."""
        return self.tr("Mark the water-bearing (permeable) layers. Groundwater acts only in the marked layers: the calculation uses v_eff = v · h_aq / L (h_aq: the marked thickness down to the averaging depth L; below the layer table the deepest layer counts).")

    def in_aquifer_column(self, pos) -> bool:
        """``pos`` (widget coordinates) lies on the "Aquifer" column: its header or the
        circles, from the header's left edge to the temperature column."""
        return self._GW_X - 34 <= pos.x() < max(self._tlog_left, self._GW_X + 28)

    def event(self, event):
        """The tooltip of the "Aquifer" column (:meth:`aquifer_tip`); none elsewhere."""
        if event.type() == QEvent.Type.ToolTip:
            if self.in_aquifer_column(event.pos()):
                QToolTip.showText(event.globalPos(), self.aquifer_tip(), self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)

    # -------------------------------------------------------------- painting
    def paintEvent(self, event):
        """Paint this widget."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#FFFFFF"))

        self._paint_headers(painter, w)
        self._paint_layers(painter, w)
        self._paint_groundwater(painter, w)
        self._paint_tlog(painter, w, h)

        painter.end()

    def _paint_headers(self, painter, w):
        painter.setPen(QPen(QColor("#0F172A"), 1))
        font = painter.font()
        font.setPointSizeF(9 * text_scale())
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(8, 20, self.tr("Geological profile"))
        # the circles mark the water-bearing layers (aquifers); the tooltip of the column
        # (aquifer_tip) says that groundwater acts only in them (batch P2: v_eff = v · h_aq / L)
        gw_text = self.tr("Aquifer")
        gw_x = self._GW_X - 34
        painter.drawText(gw_x, 20, gw_text)
        # the temperature column starts after the aquifer header (German, larger text:
        # the two headers never run together)
        gap = int(16 * text_scale())
        self._tlog_left = max(
            self._TLOG_X0, gw_x + QFontMetrics(font).horizontalAdvance(gw_text) + gap
        )
        painter.drawText(self._tlog_left, 20, self.tr("Temperature (°C)"))
        font.setBold(False)
        painter.setFont(font)

        # surface line + 0 m label
        y0 = self._TOP
        painter.setPen(QPen(QColor("#0F172A"), 2))
        painter.drawLine(self._AXIS_X - 26, y0, self._GW_X - 24, y0)
        painter.setPen(QPen(QColor("#64748B"), 1))
        zero = "0 m"
        painter.drawText(12, y0 - 6, zero)
        if self.is_schematic():
            # thin layers got a minimum height: the depths are not to scale.  The caption
            # sits on the line of "0 m", right of it (above it, it touched "0 m" at 130 %
            # text; batch P1, review of U9)
            caption = QFont(font)
            caption.setPointSizeF(7.5 * text_scale())
            caption.setItalic(True)
            painter.setFont(caption)
            x = 12 + QFontMetrics(font).horizontalAdvance(zero) + int(10 * text_scale())
            painter.drawText(x, y0 - 6, self.tr("schematic depth scale"))
            painter.setFont(font)

    def _paint_layers(self, painter, w):
        for i, layer in enumerate(self.layers):
            y = int(self._y_of(layer["depth"]))

            painter.setPen(QPen(QColor("#CBD5E1"), 2))
            painter.drawLine(self._AXIS_X - 26, y, self._GW_X - 24, y)

            # drag handle (blue triangle), brighter while hovered/dragged
            active = (i == self._hover_index) or (i == self._drag_index)
            painter.setBrush(QBrush(QColor("#325010" if active else "#3E6313")))
            painter.setPen(Qt.PenStyle.NoPen)
            tri = QPolygonF(
                [
                    QPointF(self._AXIS_X + 26, y - 9),
                    QPointF(self._AXIS_X + 26, y + 9),
                    QPointF(self._AXIS_X + 6, y),
                ]
            )
            painter.drawPolygon(tri)

    def _paint_groundwater(self, painter, w):
        first_gw_top = None
        for i, layer in enumerate(self.layers):
            rect = self._circle_rect(i)
            if self.gw_enabled and layer["gw"]:
                painter.setPen(QPen(QColor("#0F172A"), 2))
                painter.setBrush(QBrush(QColor("#0F172A")))
                if first_gw_top is None:
                    first_gw_top = self._y_of(self.layers[i - 1]["depth"]) if i > 0 else self._TOP
            else:
                painter.setPen(QPen(QColor("#94A3B8" if not self.gw_enabled else "#0F172A"), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(rect)

        if first_gw_top is not None:
            painter.setPen(QPen(QColor("#0F172A"), 2, Qt.PenStyle.DashLine))
            painter.drawLine(self._GW_X - 24, int(first_gw_top), w - 12, int(first_gw_top))
            painter.setPen(QPen(QColor("#64748B"), 1))
            # the top of the first marked layer; right-aligned (a longer German text stays in)
            text = self.tr("aquifer (top)")
            metrics = QFontMetrics(painter.font())
            width = metrics.horizontalAdvance(text)
            y = int(first_gw_top) - 6
            if first_gw_top <= self._TOP:
                # at the surface the temperature axis values sit above the line: draw it below
                y = int(first_gw_top) + metrics.ascent() + 4
            painter.drawText(max(self._GW_X, w - 12 - width), y, text)

    def _used_samples(self):
        """The profile the calculation uses, from the surface to the plotted depth:
        T(z) = T0 + ∫ qGEO / λ(z) dz, piecewise linear with a point at each layer bottom
        (one straight segment for a single gradient).

        ``[]`` while T0 or the gradient is missing.
        """
        if self.used_t0 is None or self.used_gradient is None:
            return []
        depth = self.total_depth()
        if not isinstance(self.used_gradient, list):
            return [
                (0.0, self.used_t0),
                (depth, self.used_t0 + self.used_gradient * depth),
            ]
        out = [(0.0, self.used_t0)]
        top, temp = 0.0, self.used_t0
        gradient = self.used_gradient[0][1]
        for bottom, gradient in self.used_gradient:
            if bottom >= depth:
                break
            if bottom > top:
                temp += gradient * (bottom - top)
                top = bottom
                out.append((top, temp))
        if depth > top:
            # the layer reaching the plotted depth (below the table: the deepest one)
            out.append((depth, temp + gradient * (depth - top)))
        return out

    def _tlog_samples(self):
        """The measured points within the plotted depth (0 … total depth).

        A log that goes deeper ends at the plotted depth with a value
        interpolated there.
        """
        bottom = self.total_depth()
        out = []
        previous = None
        for depth, temp in self.tlog:
            if depth > bottom:
                if previous is not None and previous[0] < bottom:
                    share = (bottom - previous[0]) / (depth - previous[0])
                    out.append((bottom, previous[1] + share * (temp - previous[1])))
                break
            previous = (depth, temp)
            if depth >= 0.0:
                out.append((depth, temp))
        return out

    def _paint_tlog(self, painter, w, h):
        x0, x1 = self._tlog_left, w - 16
        if x1 - x0 < 40:
            return
        # on the same (schematic) depth axis as the layers: a point at every layer bottom
        measured = self._with_knots(self._tlog_samples())
        used = self._with_knots(self._used_samples())
        if not measured and not used:
            painter.setPen(QPen(QColor("#64748B"), 1))
            painter.drawText(
                QRect(x0, self._TOP + 20, x1 - x0, 40),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop,
                self.tr("No T-log data\n(open the table or import a file)"),
            )
            return

        temps = [t for _, t in measured]
        temps.extend(t for _, t in used)
        tmin, tmax = min(temps), max(temps)
        if tmax - tmin < 1e-6:
            tmin, tmax = tmin - 1.0, tmax + 1.0
        pad = (tmax - tmin) * 0.12
        tmin, tmax = tmin - pad, tmax + pad

        def x_of(t):
            """Map a temperature onto the profile's horizontal axis."""
            return x0 + (t - tmin) / (tmax - tmin) * (x1 - x0)

        painter.setPen(QPen(QColor("#E2E8F0"), 1))
        painter.drawLine(x0, self._TOP, x1, self._TOP)
        painter.setPen(QPen(QColor("#64748B"), 1))
        painter.drawText(x0, self._TOP - 6, f"{tmin:.1f}")
        painter.drawText(x1 - 28, self._TOP - 6, f"{tmax:.1f}")

        if measured:
            painter.setPen(QPen(QColor("#D32F2F"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            if len(measured) == 1:
                d, t = measured[0]
                painter.setBrush(QBrush(QColor("#D32F2F")))
                painter.drawEllipse(QPointF(x_of(t), self._y_of(d)), 3, 3)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                path = QPainterPath()
                for k, (d, t) in enumerate(measured):
                    point = QPointF(x_of(t), self._y_of(d))
                    path.moveTo(point) if k == 0 else path.lineTo(point)
                painter.drawPath(path)

        if used:
            path = QPainterPath()
            for k, (d, t) in enumerate(used):
                point = QPointF(x_of(t), self._y_of(d))
                path.moveTo(point) if k == 0 else path.lineTo(point)
            painter.setPen(QPen(QColor("#1565C0"), 2, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)

        self._paint_tlog_legend(painter, x0, x1, h, bool(measured), bool(used))

    def _paint_tlog_legend(self, painter, x0, x1, h, measured, used):
        """Name the curves on screen: the measured T-log and the profile the calculation uses.

        Both entries on one line when they fit, otherwise one per line.
        """
        font = painter.font()
        font.setPointSizeF(8 * text_scale())
        font.setBold(False)
        painter.setFont(font)
        metrics = QFontMetrics(font)
        entries = []
        if measured:
            entries.append((self.tr("T-log (measured)"), Qt.PenStyle.SolidLine, "#D32F2F"))
        if used:
            entries.append((self.tr("Used by the calculation"), Qt.PenStyle.DashLine, "#1565C0"))
        if not entries:
            return
        widths = [18 + metrics.horizontalAdvance(text) for text, _style, _color in entries]
        one_line = x0 + sum(widths) + 16 * (len(entries) - 1) <= x1
        if one_line:
            spots = []
            x = x0
            for width in widths:
                spots.append((x, h - 6))
                x += width + 16
        else:
            spots = [(x0, h - 6)] if len(entries) == 1 else [(x0, h - 18), (x0, h - 6)]
        for (text, style, color), (x, y) in zip(entries, spots):
            painter.setPen(QPen(QColor(color), 2, style))
            painter.drawLine(x, y - 4, x + 14, y - 4)
            painter.setPen(QPen(QColor("#64748B"), 1))
            painter.drawText(x + 18, y, text)


class _LibraryScroll(QScrollArea):
    """Vertical list for the material library. The hint stays short so the column scrolls."""

    def sizeHint(self):
        """Prefer a short list; the card can still grow with the window."""
        hint = super().sizeHint()
        return QSize(hint.width(), 240)

    def minimumSizeHint(self):
        """Keep a usable strip of names when the window is short."""
        return QSize(0, 120)


class SubsurfaceDialog(GuardedForm, QDialog):
    """The subsurface form (see the module text)."""

    data_saved = Signal(dict)

    def __init__(self, parent=None, initial_data=None, shared=False, joint_depth=None):
        """``joint_depth``: the deepest averaging depth [m] of the other BHE systems this
        one is calculated together with (``gui_adapter.plant_soil_depth``; None when it is
        calculated alone); the form then notes that this system keeps its own soil values
        in the joint calculation (the soil and flow batch).  The form notes which depth a
        simulation and an optimization average the soil down to, and a deepest layer
        extended below the table."""
        super().__init__(parent)
        self._shared = bool(shared)
        self._joint_depth = _num(joint_depth)
        # the plant's states (borehole length, optimization settings, Optimization tick):
        # the depth its calculation averages the soil down to
        self._plant_states = getattr(parent, "array_states", None) or {}
        self.setObjectName("subsurfaceDialog")
        bind(self, self, "OptiGeoS - Subsurface", how="window")
        apply_style(self, "subsurface.qss")

        self._tlog_path = None
        self._layout_mode = None
        # (velocity, direction) as stored when a negative velocity was converted on load
        # (PE-10; None: none): the form counts as changed until it is saved
        self._negative_stored = None

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(12)

        self.setup_header(main)

        self._content_host = QWidget()
        self._content_grid = QGridLayout(self._content_host)
        self._content_grid.setContentsMargins(0, 0, 0, 0)
        self._content_grid.setHorizontalSpacing(16)
        self._content_grid.setVerticalSpacing(16)
        self._setup_library()
        self._setup_profile()
        self._setup_side()
        main.addWidget(self._content_host, 1)

        self._setup_footer(main)

        self.profile.set_materials(sorted(gui_adapter.load_materials().keys()))
        # a blank reference depth stays blank (batch 11): an optimization then averages
        # down to its start length, a simulation always over the borehole length
        self.profile.layersChanged.connect(self._update_effective)
        self.profile.materialAssigned.connect(self._on_material_assigned)

        if initial_data:
            self.load_state(initial_data)
        self._sync_gw_controls()
        self._update_effective()
        self._update_tlog_label()
        self._apply_layout("desktop")

        self.resize(1180, 760)

        ui_utils.setup_dialog(self, scrollable=True, min_w=760, min_h=560)

        scroll = self.findChild(QScrollArea)
        if scroll is not None:
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def resizeEvent(self, event):
        """Apply the layout that fits the new width."""
        super().resizeEvent(event)
        self._apply_layout(layout_mode(self.width()))

    def _apply_layout(self, mode):
        if self._layout_mode == mode:
            return
        self._layout_mode = mode
        self._place_header(mode)
        self._content_grid.setColumnStretch(0, 0)
        self._content_grid.setColumnStretch(1, 0)
        self._content_grid.setColumnStretch(2, 0)
        self._content_grid.setRowStretch(0, 0)
        self._content_grid.setRowStretch(1, 0)
        self._content_grid.setRowStretch(2, 0)
        if mode == "mobile":
            self._side_card.setMaximumWidth(16777215)
            self._lib_card.setMaximumWidth(16777215)
            self.profile.set_base_minimum(280, 320)
            self._content_grid.addWidget(self._lib_card, 0, 0)
            self._content_grid.addWidget(self._profile_card, 1, 0)
            self._content_grid.addWidget(self._side_card, 2, 0)
            self._content_grid.setColumnStretch(0, 1)
            self._content_grid.setRowStretch(1, 1)
            if not getattr(self, "_ui_scrollable", False):

                ui_utils.make_scrollable(self)
        elif mode == "tablet":
            self._side_card.setMaximumWidth(230)
            self._lib_card.setMaximumWidth(200)
            self.profile.set_base_minimum(360, 340)
            self._content_grid.addWidget(self._lib_card, 0, 0)
            self._content_grid.addWidget(self._profile_card, 0, 1)
            self._content_grid.addWidget(self._side_card, 0, 2)
            self._content_grid.setColumnStretch(1, 1)
            self._content_grid.setRowStretch(0, 1)
        else:
            self._side_card.setMaximumWidth(280)
            self._lib_card.setMaximumWidth(240)
            self.profile.set_base_minimum(480, 380)
            self._content_grid.addWidget(self._lib_card, 0, 0)
            self._content_grid.addWidget(self._profile_card, 0, 1)
            self._content_grid.addWidget(self._side_card, 0, 2)
            self._content_grid.setColumnStretch(1, 1)
            self._content_grid.setRowStretch(0, 1)

    def _place_header(self, mode):
        compact = mode in ("tablet", "mobile")
        self.lbl_subtitle.setWordWrap(compact)
        self.lbl_tlog.setWordWrap(compact)
        if compact:
            self._header_grid.addWidget(self._heading, 0, 0, 1, 2)
            self._header_grid.addWidget(self._actions_bar, 1, 0, 1, 2)
            self._header_grid.setColumnStretch(0, 1)
            self._header_grid.setColumnStretch(1, 0)
            for i, widget in enumerate(self._action_widgets):
                self._actions_grid.addWidget(widget, i // 2, i % 2)
        else:
            self._header_grid.addWidget(self._heading, 0, 0)
            self._header_grid.addWidget(
                self._actions_bar, 0, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self._header_grid.setColumnStretch(0, 1)
            self._header_grid.setColumnStretch(1, 0)
            for i, widget in enumerate(self._action_widgets):
                self._actions_grid.addWidget(widget, 0, i)

    # ------------------------------------------------------------------ UI
    def setup_header(self, parent_layout):
        """Build the page header."""
        self.btn_back = make_back_pill(self.reject)
        parent_layout.addWidget(self.btn_back, 0, Qt.AlignmentFlag.AlignLeft)

        self._header_grid = QGridLayout()
        self._header_grid.setContentsMargins(0, 0, 0, 0)
        self._header_grid.setHorizontalSpacing(12)
        self._header_grid.setVerticalSpacing(8)

        self._heading = QWidget()
        column = QVBoxLayout(self._heading)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(2)
        title = QLabel()
        title.setObjectName("pageTitle")
        bind(self, title, "Subsurface")
        self.lbl_subtitle = QLabel()
        bind(self, self.lbl_subtitle, "Manage geological layers and subsurface parameters.")
        self.lbl_subtitle.setObjectName("pageSubtitle")
        column.addWidget(title)
        column.addWidget(self.lbl_subtitle)
        self._heading.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

        self.btn_tlog_table = QPushButton()
        bind(self, self.btn_tlog_table, "Table")
        self.btn_tlog_table.setObjectName("outlineButton")
        self.btn_tlog_table.setIcon(icon("table", "#3E6313", 16))
        self.btn_tlog_table.setIconSize(QSize(16, 16))
        self.btn_tlog_table.setCursor(Qt.CursorShape.PointingHandCursor)
        bind(self, self.btn_tlog_table, "Open / edit / import the T-log table", how="tooltip")
        self.btn_tlog_table.clicked.connect(self._open_tlog_table)

        self.btn_tlog_import = QPushButton()
        bind(self, self.btn_tlog_import, "Import")
        self.btn_tlog_import.setObjectName("outlineButton")
        self.btn_tlog_import.setIcon(icon("document", "#3E6313", 16))
        self.btn_tlog_import.setIconSize(QSize(16, 16))
        self.btn_tlog_import.setCursor(Qt.CursorShape.PointingHandCursor)
        bind(self, self.btn_tlog_import, "Import a T-log from a file", how="tooltip")
        self.btn_tlog_import.clicked.connect(self._import_tlog_file)

        self.lbl_tlog = QLabel()
        bind(self, self.lbl_tlog, "No T-log data.")
        self.lbl_tlog.setObjectName("mutedHint")
        self.lbl_tlog.setWordWrap(False)
        self.lbl_tlog.hide()

        self.btn_strat_table = QPushButton()
        bind(self, self.btn_strat_table, "Layer table")
        self.btn_strat_table.setObjectName("outlineButton")
        self.btn_strat_table.setIcon(icon("table", "#3E6313", 16))
        self.btn_strat_table.setIconSize(QSize(16, 16))
        self.btn_strat_table.setCursor(Qt.CursorShape.PointingHandCursor)
        bind(self, self.btn_strat_table, "Open / edit the layer table", how="tooltip")
        self.btn_strat_table.clicked.connect(self._open_strat_table)

        # PE-17: a clearly visible box (subsurface.qss "gwCheck"); its text wraps in the side
        # card (wrap_check_row in _setup_side); a muted line says what "off" means
        self.chk_gw = QCheckBox()
        bind(self, self.chk_gw, "Include groundwater flow")
        self.chk_gw.setObjectName("gwCheck")
        self.chk_gw.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_gw.toggled.connect(self._on_gw_toggled)
        self.lbl_gw_off = QLabel()
        bind(self, self.lbl_gw_off, "Off: the calculation runs without groundwater flow.")
        self.lbl_gw_off.setObjectName("mutedHint")
        self.lbl_gw_off.setWordWrap(True)

        self.gw_flow = QWidget()
        self.gw_flow.setObjectName("gwFlow")
        self.gw_flow.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        flow = QVBoxLayout(self.gw_flow)
        flow.setContentsMargins(0, 0, 0, 0)
        flow.setSpacing(8)
        # v (what the calculation uses), the optional k_f and i (V-25) and the optional Darcy
        # velocity q, one grid: label, (i), field, unit (batch T3); under each field its
        # note (v: the class of the velocity, PE-03b / V-26b), then the lines of q = k_f · i
        # and of the factor v / q.  Batch P1: the fields are as wide as "9.998e-08" needs
        # (the padding does not grow with the text) and the columns 4 px apart, so the
        # grid fits the side card at 130 % text in German too
        self.gw_grid = QGridLayout()
        self.gw_grid.setContentsMargins(0, 0, 0, 0)
        self.gw_grid.setHorizontalSpacing(4)
        self.gw_grid.setVerticalSpacing(6)
        field_px = fit_px(70) + 26
        v_lbl = QLabel("v")
        v_lbl.setObjectName("fieldLabel")
        self.tip_velocity = InfoTip(
            lambda: self.tr("Heat-transport velocity of the groundwater flow in m/s, used while Groundwater is ticked: the speed at which the flow carries heat through the ground (moving line source), in the layers marked as aquifer (the calculation uses v_eff = v · h_aq / L) and for all BHE systems. It is not the Darcy velocity: type that in Darcy q below, or convert it: v = q · ρc of water / ρc of the ground.")
        )
        self.inp_adv_v = QLineEdit("0")
        self.inp_adv_v.setObjectName("formInput")
        # "9.998e-08" fits at 130 % text too
        self.inp_adv_v.setFixedWidth(field_px)
        self.inp_adv_v.textEdited.connect(self._on_velocity_edited)
        self.inp_adv_v.textChanged.connect(self._update_effective)
        v_unit = QLabel("m/s")
        v_unit.setObjectName("unitLabel")
        kf_lbl = QLabel("k_f")
        kf_lbl.setObjectName("fieldLabel")
        self.tip_kf = InfoTip(
            lambda: self.tr("Optional: the hydraulic conductivity k_f of the water-bearing layer in m/s. With the hydraulic gradient i it fills in the Darcy velocity q = k_f · i and from it v. k_f and i are kept for information and the report; the calculation uses v.")
        )
        self.inp_kf = QLineEdit()
        self.inp_kf.setObjectName("formInput")
        self.inp_kf.setFixedWidth(field_px)
        bind(self, self.inp_kf, "optional", how="placeholder")
        self.inp_kf.textEdited.connect(self._on_kf_edited)
        self.inp_kf.textChanged.connect(self._update_effective)
        kf_unit = QLabel("m/s")
        kf_unit.setObjectName("unitLabel")
        i_lbl = QLabel("i")
        i_lbl.setObjectName("fieldLabel")
        self.tip_i = InfoTip(
            lambda: self.tr("Optional: the hydraulic gradient i of the groundwater, dimensionless (e.g. 0.002 = 2 ‰ = 2 m per km). With k_f it fills in the Darcy velocity q = k_f · i and from it v.")
        )
        self.inp_i = QLineEdit()
        self.inp_i.setObjectName("formInput")
        self.inp_i.setFixedWidth(field_px)
        bind(self, self.inp_i, "optional", how="placeholder")
        self.inp_i.setToolTip(self._i_tip())
        self.inp_i.textEdited.connect(self._on_kf_edited)
        self.inp_i.textChanged.connect(self._update_effective)
        i_unit = QLabel("–")
        i_unit.setObjectName("unitLabel")
        q_lbl = QLabel()
        bind(self, q_lbl, "Darcy q")
        q_lbl.setObjectName("fieldLabel")
        self.tip_darcy = InfoTip(
            lambda: self.tr("Optional: the Darcy velocity (specific discharge) q in m/s, e.g. k_f · i (hydraulic conductivity times hydraulic gradient, or type k_f and i above). Typing q fills in v = q · ρc of water / ρc of the ground, with ρc of water 4.18 MJ/(m³·K) and ρc of the ground averaged from the layers like α (this BHE system, down to its averaging depth). q is kept for information and the report; the calculation uses v. Typing q clears k_f and i; typing v clears q, k_f and i.")
        )
        self.inp_darcy = QLineEdit()
        self.inp_darcy.setObjectName("formInput")
        self.inp_darcy.setFixedWidth(field_px)
        bind(self, self.inp_darcy, "optional", how="placeholder")
        self.inp_darcy.textEdited.connect(self._on_darcy_edited)
        self.inp_darcy.textChanged.connect(self._update_effective)
        q_unit = QLabel("m/s")
        q_unit.setObjectName("unitLabel")
        rows = (
            (v_lbl, self.tip_velocity, self.inp_adv_v, v_unit),
            (kf_lbl, self.tip_kf, self.inp_kf, kf_unit),
            (i_lbl, self.tip_i, self.inp_i, i_unit),
            (q_lbl, self.tip_darcy, self.inp_darcy, q_unit),
        )
        for index, cells in enumerate(rows):
            for column, widget in enumerate(cells):
                self.gw_grid.addWidget(widget, 2 * index, column, Qt.AlignmentFlag.AlignVCenter)
            # the field's note on its own row under it, across the grid (hidden: no space)
            self.gw_grid.addWidget(field_note(cells[2]), 2 * index + 1, 0, 1, 4)
        # the unit column takes the rest of the width (no fifth column: no extra spacing)
        self.gw_grid.setColumnStretch(3, 1)
        flow.addLayout(self.gw_grid)
        # q = k_f · i and the v it gives; hidden unless both are numbers (_update_kf_note)
        self.lbl_kf = QLabel()
        self.lbl_kf.setObjectName("mutedHint")
        self.lbl_kf.setWordWrap(True)
        self.lbl_kf.hide()
        flow.addWidget(self.lbl_kf)
        # v = factor · q with the heat capacities; hidden while q is blank (_update_darcy_note)
        self.lbl_darcy = QLabel()
        self.lbl_darcy.setObjectName("mutedHint")
        self.lbl_darcy.setWordWrap(True)
        self.lbl_darcy.hide()
        flow.addWidget(self.lbl_darcy)
        # PE-08 / V-24: the flow direction as an azimuth (0° = north, clockwise, where the
        # water flows to); stored as before in the mathematical convention (0° = east,
        # counter-clockwise; gui.core.flow_direction): the caption row, then the field row
        # with the unit, a small compass and the compass point
        dir_head = QHBoxLayout()
        dir_head.setSpacing(6)
        dir_lbl = QLabel()
        bind(self, dir_lbl, "Flow direction")
        dir_lbl.setObjectName("fieldLabel")
        dir_head.addWidget(dir_lbl)
        self.btn_dir_info = InfoTip(
            lambda: self.tr("Azimuth of the direction the groundwater flows towards, in degrees clockwise from north: 0° = north, 90° = east, 180° = south, 270° = west. It applies to all BHE systems of the project; the sensor locations and the initial layout in the System configuration follow it.")
        )
        dir_head.addWidget(self.btn_dir_info)
        dir_head.addStretch()
        flow.addLayout(dir_head)
        dir_row = QHBoxLayout()
        dir_row.setSpacing(6)
        # (the stored text, the azimuth text shown for it): an unedited field writes the
        # stored text back unchanged (run_cache.inputs_key); a new form: the stored "0"
        self._dir_loaded = ("0", flow_direction.azimuth_text("0"))
        self.inp_adv_dir = QLineEdit(self._dir_loaded[1])
        self.inp_adv_dir.setObjectName("formInput")
        self.inp_adv_dir.setFixedWidth(fit_px(64))
        self.inp_adv_dir.textChanged.connect(self._on_direction_changed)
        dir_row.addWidget(self.inp_adv_dir)
        dir_unit = QLabel()
        bind(self, dir_unit, "° (azimuth)")
        dir_unit.setObjectName("unitLabel")
        dir_row.addWidget(dir_unit)
        self.compass = _CompassWidget()
        dir_row.addWidget(self.compass)
        self.lbl_compass = QLabel()
        self.lbl_compass.setObjectName("compassLabel")
        dir_row.addWidget(self.lbl_compass)
        dir_row.addStretch()
        flow.addLayout(dir_row)
        flow.addWidget(field_note(self.inp_adv_dir))
        self._update_compass()
        # batch P2 (decision 6): groundwater acts only in the aquifer layers; a plain note with
        # v_eff when they do not cover the averaging depth (the run set-up's text), red when
        # no layer is marked (the calculation is blocked; _update_aquifer_note)
        self.lbl_aquifer = QLabel()
        self.lbl_aquifer.setObjectName("fieldNote")
        self.lbl_aquifer.setProperty("state", "")
        self.lbl_aquifer.setWordWrap(True)
        self.lbl_aquifer.hide()
        flow.addWidget(self.lbl_aquifer)

        self.btn_details = make_details_button(self.open_project_details)

        self._actions_bar = QWidget()
        self._actions_grid = QGridLayout(self._actions_bar)
        self._actions_grid.setContentsMargins(0, 0, 0, 0)
        self._actions_grid.setHorizontalSpacing(8)
        self._actions_grid.setVerticalSpacing(8)
        # the layer table opens from the profile card (V-02: "+ Layer" and "Layer table")
        self._action_widgets = [
            self.btn_details,
        ]
        for i, widget in enumerate(self._action_widgets):
            self._actions_grid.addWidget(widget, 0, i)

        self._header_grid.addWidget(self._heading, 0, 0)
        self._header_grid.addWidget(
            self._actions_bar, 0, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self._header_grid.setColumnStretch(0, 1)
        parent_layout.addLayout(self._header_grid)

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _setup_library(self):
        self._lib_card = QFrame()
        self._lib_card.setObjectName("hpCard")
        self._lib_card.setMinimumWidth(200)
        self._lib_card.setMaximumWidth(260)
        self._lib_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        col = QVBoxLayout(self._lib_card)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(8)

        title = QLabel()
        bind(self, title, "Library")
        title.setObjectName("cardTitle")
        col.addWidget(title)

        self.inp_search = QLineEdit()
        self.inp_search.setObjectName("libSearch")
        bind(self, self.inp_search, "Search materials…", how="placeholder")
        self.inp_search.textChanged.connect(self._filter_library)
        col.addWidget(self.inp_search)

        self._lib_list = QWidget()
        self._lib_list.setObjectName("libList")
        self._lib_list_layout = QVBoxLayout(self._lib_list)
        self._lib_list_layout.setContentsMargins(0, 0, 4, 0)
        self._lib_list_layout.setSpacing(4)
        scroll = _LibraryScroll()
        scroll.setObjectName("libScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        scroll.setWidget(self._lib_list)
        col.addWidget(scroll, 1)
        self._lib_buttons = []
        self._rebuild_library_buttons()

        b_add = QPushButton()
        bind(self, b_add, "+ Material")
        b_add.setObjectName("outlineButton")
        b_add.setCursor(Qt.CursorShape.PointingHandCursor)
        b_add.clicked.connect(self._add_material)
        self.btn_import_materials = QPushButton()
        bind(self, self.btn_import_materials, "Import")
        # the text is bound; the tooltip is set here and in retranslateUi (one bind per widget)
        self.btn_import_materials.setToolTip(self._materials_import_tip())
        self.btn_import_materials.setObjectName("outlineButton")
        self.btn_import_materials.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_import_materials.clicked.connect(self._import_materials)
        # V-21: the user's own material that is selected (armed) can be edited or deleted
        self.btn_edit_material = QPushButton()
        bind(self, self.btn_edit_material, "Edit…")
        self.btn_edit_material.setObjectName("outlineButton")
        self.btn_edit_material.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_edit_material.clicked.connect(self._edit_armed_material)
        self.btn_delete_material = QPushButton()
        bind(self, self.btn_delete_material, "Delete")
        self.btn_delete_material.setObjectName("outlineButton")
        self.btn_delete_material.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_delete_material.clicked.connect(self._delete_armed_material)
        actions = QGridLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setHorizontalSpacing(8)
        actions.setVerticalSpacing(8)
        actions.addWidget(b_add, 0, 0)
        actions.addWidget(self.btn_import_materials, 0, 1)
        actions.addWidget(self.btn_edit_material, 1, 0)
        actions.addWidget(self.btn_delete_material, 1, 1)
        col.addLayout(actions)
        self._update_material_buttons()

        self.lbl_armed = QLabel(self._arm_hint())
        self.lbl_armed.setObjectName("mutedHint")
        self.lbl_armed.setWordWrap(True)
        col.addWidget(self.lbl_armed)

    def _setup_profile(self):
        self._profile_card = QFrame()
        self._profile_card.setObjectName("hpCard")
        wrap = QVBoxLayout(self._profile_card)
        wrap.setContentsMargins(8, 8, 8, 8)
        self.profile = GeologyProfileWidget()
        self.profile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        wrap.addWidget(self.profile, 1)
        # V-02: how to edit the layers in the graphic, and the two buttons
        self.lbl_profile_hint = QLabel()
        bind(self, self.lbl_profile_hint, "Drag ▶ to change a depth · double-click to split a layer · right-click for more")
        self.lbl_profile_hint.setObjectName("mutedHint")
        self.lbl_profile_hint.setWordWrap(True)
        self.btn_add_layer = QPushButton()
        bind(self, self.btn_add_layer, "+ Layer")
        self.btn_add_layer.setObjectName("outlineButton")
        self.btn_add_layer.setCursor(Qt.CursorShape.PointingHandCursor)
        # one bind per widget (the text); the tooltip follows in retranslateUi
        self.btn_add_layer.setToolTip(self._add_layer_tip())
        self.btn_add_layer.clicked.connect(lambda _checked=False: self.profile.add_layer_below())
        actions = QHBoxLayout()
        actions.setContentsMargins(8, 0, 8, 0)
        actions.setSpacing(8)
        actions.addWidget(self.btn_add_layer, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(self.btn_strat_table, 0, Qt.AlignmentFlag.AlignTop)
        actions.addWidget(self.lbl_profile_hint, 1)
        wrap.addLayout(actions)

    def _side_heading(self, text):
        label = QLabel()
        bind(self, label, text)
        label.setObjectName("cardTitle")
        return label

    def _setup_side(self):
        """T-log actions, groundwater, and the temperature card — left column."""
        self._side_card = QFrame()
        self._side_card.setObjectName("hpCard")
        self._side_card.setMinimumWidth(220)
        self._side_card.setMaximumWidth(280)
        self._side_card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        col = QVBoxLayout(self._side_card)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(8)

        # what the dashed line and the T-log are: the (i) of the heading (batch T2)
        self.tip_tlog = InfoTip(
            lambda: self.tr("The dashed line is the temperature the calculation uses: T0 plus the geothermal gradient of each layer. The T-log is shown for comparison only.")
        )
        col.addWidget(with_info(self._side_heading("T-Log"), self.tip_tlog))
        tlog_row = QHBoxLayout()
        tlog_row.setSpacing(8)
        tlog_row.addWidget(self.btn_tlog_table)
        tlog_row.addWidget(self.btn_tlog_import)
        col.addLayout(tlog_row)
        col.addWidget(self.lbl_tlog)

        # PE-17: the groundwater block has its own heading; the box text wraps
        col.addWidget(self._side_heading("Groundwater"))
        col.addWidget(wrap_check_row(self.chk_gw))
        col.addWidget(self.lbl_gw_off)
        col.addWidget(self.gw_flow)
        # PE-10: a negative velocity stored by an older project, shown converted (also while
        # groundwater is off: the stored values change when the form is saved)
        self.lbl_negative = QLabel()
        self.lbl_negative.setObjectName("fieldNote")
        self.lbl_negative.setProperty("state", "warn")
        self.lbl_negative.setWordWrap(True)
        self.lbl_negative.hide()
        col.addWidget(self.lbl_negative)

        # T0, qGEO and the reference depth (WF-02b)
        col.addWidget(self._side_heading("Geothermal gradient"))
        ref_row = QHBoxLayout()
        ref_row.setSpacing(6)
        ref_lbl = QLabel()
        bind(self, ref_lbl, "Reference depth (optimization)")
        ref_lbl.setObjectName("fieldLabel")
        ref_lbl.setWordWrap(True)
        ref_row.addWidget(ref_lbl)
        self.tip_ref_depth = InfoTip(
            lambda: self.tr("Only for an optimization: the optimal length is not known beforehand, so the soil values are averaged down to this depth. Blank: the start length (the borehole depth of the System configuration, within the min. and max. depth). The final check averages again at the optimized length; a simulation always averages over the borehole length.")
        )
        ref_row.addWidget(self.tip_ref_depth)
        self.inp_ref_depth = QLineEdit()
        self.inp_ref_depth.setObjectName("formInput")
        bind(self, self.inp_ref_depth, "start length", how="placeholder")
        self._fit_ref_depth()
        bind(
            self,
            self.inp_ref_depth,
            "The depth the soil values are averaged down to while the system is optimized "
            "(the optimal length is not known before). Blank: the start length. The final check "
            "averages again at the optimized length. A simulation always averages over the "
            "borehole length.",
            "tooltip",
        )
        self.inp_ref_depth.textChanged.connect(self._update_effective)
        ref_row.addStretch()
        col.addLayout(ref_row)
        # S028: the field (as wide as its placeholder) on its own line below the label, so
        # the row fits the side card at 130 % text in German and English
        ref_field_row = QHBoxLayout()
        ref_field_row.setSpacing(6)
        ref_field_row.addWidget(self.inp_ref_depth)
        ref_unit = QLabel("m")
        ref_unit.setObjectName("unitLabel")
        ref_field_row.addWidget(ref_unit)
        ref_field_row.addStretch()
        col.addLayout(ref_field_row)
        col.addWidget(field_note(self.inp_ref_depth))

        t0_row = QHBoxLayout()
        t0_row.setSpacing(6)
        t0 = QLabel("T0")
        t0.setObjectName("fieldLabel")
        t0_row.addWidget(t0)
        # the T-log is explained once, at the T-Log heading (batch T2)
        self.btn_t0_info = InfoTip(
            lambda: self.tr("The undisturbed ground temperature at the surface, in °C. The calculation starts the temperature profile at T0; in every layer it rises with qGEO / λ of that layer (below the table with that of the deepest layer); the dashed line in the profile shows it.")
        )
        t0_row.addWidget(self.btn_t0_info)
        self.inp_t0 = QLineEdit("10")
        self.inp_t0.setObjectName("formInput")
        self.inp_t0.setFixedWidth(72)
        self.inp_t0.textChanged.connect(self._update_effective)
        t0_row.addWidget(self.inp_t0)
        t0_unit = QLabel("°C")
        t0_unit.setObjectName("unitLabel")
        t0_row.addWidget(t0_unit)
        t0_row.addStretch()
        col.addLayout(t0_row)
        col.addWidget(field_note(self.inp_t0))

        q_row = QHBoxLayout()
        q_row.setSpacing(6)
        qgeo = QLabel("qGEO")
        qgeo.setObjectName("fieldLabel")
        q_row.addWidget(qgeo)
        self.tip_qgeo = InfoTip(
            lambda: self.tr("The geothermal heat flux from below, in W/m² (= mW/m² ÷ 1000: 65 mW/m² are 0.065 W/m²). In every layer the temperature rises by qGEO / λ of that layer per metre, so the undisturbed temperature follows the layers. 0 gives the same temperature T0 at every depth.")
        )
        q_row.addWidget(self.tip_qgeo)
        self.inp_qgeo = QLineEdit("0.06")
        self.inp_qgeo.setObjectName("formInput")
        self.inp_qgeo.setFixedWidth(72)
        self.inp_qgeo.textChanged.connect(self._update_effective)
        q_row.addWidget(self.inp_qgeo)
        q_unit = QLabel("W/m²")
        q_unit.setObjectName("unitLabel")
        q_row.addWidget(q_unit)
        q_row.addStretch()
        col.addLayout(q_row)
        col.addWidget(field_note(self.inp_qgeo))

        self.lbl_gradient = QLabel()
        bind(self, self.lbl_gradient, "Temperature gradient: –")
        self.lbl_gradient.setObjectName("gradientLabel")
        self.lbl_gradient.setWordWrap(True)
        col.addWidget(self.lbl_gradient)

        # a layer without λ / cᵥ (none stored, none in the library): the form is not saved
        self.lbl_layer_issue = QLabel()
        self.lbl_layer_issue.setObjectName("fieldNote")
        self.lbl_layer_issue.setProperty("state", "error")
        self.lbl_layer_issue.setWordWrap(True)
        self.lbl_layer_issue.hide()
        col.addWidget(self.lbl_layer_issue)
        # layers with an unusual λ or cᵥ (gui.core.plausibility): a note, the form is saved
        self.lbl_plausibility = QLabel()
        self.lbl_plausibility.setObjectName("fieldNote")
        self.lbl_plausibility.setProperty("state", "warn")
        self.lbl_plausibility.setWordWrap(True)
        self.lbl_plausibility.hide()
        col.addWidget(self.lbl_plausibility)

        self.lbl_effective = QLabel()
        bind(self, self.lbl_effective, "Effective values: –")
        self.lbl_effective.setObjectName("effectiveLabel")
        self.lbl_effective.setWordWrap(True)
        # the note says which depth a simulation and an optimization average the soil down
        # to, with the numbers of this form (built each time it is read, batch T2)
        self._depth_note_values = None
        self.tip_effective = InfoTip(self._effective_note)
        effective_row = QHBoxLayout()
        effective_row.setSpacing(4)
        effective_row.addWidget(self.lbl_effective, 1)
        effective_row.addWidget(self.tip_effective, 0, Qt.AlignmentFlag.AlignTop)
        col.addLayout(effective_row)

        # the deepest layer extended below the table (a note on the state)
        self.lbl_extended = QLabel()
        self.lbl_extended.setObjectName("fieldNote")
        self.lbl_extended.setProperty("state", "warn")
        self.lbl_extended.setWordWrap(True)
        self.lbl_extended.hide()
        col.addWidget(self.lbl_extended)

        # joint calculation: each BHE system keeps its own soil values; between two systems
        # the layers down to the shallower depth (the soil and flow batch)
        self.lbl_joint = QLabel()
        self.lbl_joint.setObjectName("mutedHint")
        self.lbl_joint.setWordWrap(True)
        self.lbl_joint.hide()
        col.addWidget(self.lbl_joint)
        col.addStretch()

    def _setup_footer(self, parent_layout):
        if getattr(self, "_shared", False):
            hint = QLabel()
            bind(
                self,
                hint,
                "These values apply to all systems of the project. "
                "Only the reference depth of the optimization is set per system. "
                "When several systems are calculated together, λ and α are averaged "
                "down to the deepest system.",
            )
            hint.setObjectName("mutedHint")
            hint.setWordWrap(True)
            parent_layout.addWidget(hint)
        add_dialog_footer(parent_layout, self.reject, self.save_and_close, margins=(0, 4, 0, 0))

    # ------------------------------------------------------------ behaviour
    def _rebuild_library_buttons(self):

        while self._lib_list_layout.count():
            item = self._lib_list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self._lib_buttons = []
        library = gui_adapter.load_materials()
        names = sorted(library.keys())
        for name in names:
            btn = QPushButton(name)
            btn.setObjectName("libItem")
            btn.setToolTip(self._library_tip(library[name]))
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            label = QLabel(name)
            label.setWordWrap(True)
            label.setObjectName("libItemText")
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row = QHBoxLayout(btn)
            row.setContentsMargins(10, 4, 10, 4)
            row.addWidget(label, 1)
            if not library[name].get("shipped"):
                # V-21: the user's own material: italic with a small "own" tag, and a
                # right-click menu to edit or delete it
                btn.setProperty("own", "true")
                tag = QLabel()
                bind(self, tag, "own")
                tag.setObjectName("libOwnTag")
                tag.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                row.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
                btn.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                btn.customContextMenuRequested.connect(
                    lambda pos, n=name, b=btn: self._show_library_menu(n, b, pos)
                )
            btn.clicked.connect(lambda _checked, n=name: self._arm_material(n))
            self._lib_list_layout.addWidget(btn)
            self._lib_buttons.append(btn)
        self._lib_list_layout.addStretch(1)
        profile = getattr(self, "profile", None)
        if profile is not None:
            if profile.armed_material and profile.armed_material not in library:
                # the armed material is gone (deleted): nothing is armed any more
                profile.armed_material = None
                if hasattr(self, "lbl_armed"):
                    self.lbl_armed.setText(self._arm_hint())
            for btn in self._lib_buttons:
                armed = profile.armed_material
                btn.setChecked(bool(armed) and btn.text() == armed)
            profile.set_materials(names)
        if hasattr(self, "inp_search"):
            self._filter_library(self.inp_search.text())
        self._update_material_buttons()

    def _own_material(self, name) -> bool:
        """True when ``name`` is one of the user's own library materials (not supplied)."""
        row = gui_adapter.load_materials().get(name) if name else None
        return row is not None and not row.get("shipped")

    def _update_material_buttons(self):
        """"Edit…" and "Delete" of the library only while an own material is selected."""
        if not hasattr(self, "btn_delete_material"):
            return
        profile = getattr(self, "profile", None)
        armed = getattr(profile, "armed_material", None) if profile is not None else None
        own = self._own_material(armed)
        self.btn_edit_material.setEnabled(own)
        self.btn_delete_material.setEnabled(own)
        if own:
            tip = fill(self.tr("Delete your material “%1” from the library"), armed)
        else:
            tip = self.tr("Select one of your own materials (marked “own”) to edit or delete it")
        self.btn_delete_material.setToolTip(tip)
        self.btn_edit_material.setToolTip("" if own else tip)

    def library_menu(self, name):
        """The right-click menu of the library material ``name`` (not shown yet): "Edit…"
        and "Delete…" for the user's own material; None for a material supplied with the
        program (it cannot be changed here)."""
        if not self._own_material(name):
            return None
        menu = QMenu(self)
        edit = menu.addAction(self.tr("Edit…"))
        edit.setObjectName("editMaterial")
        edit.triggered.connect(lambda _checked=False, n=name: self._edit_material(n))
        delete = menu.addAction(self.tr("Delete…"))
        delete.setObjectName("deleteMaterial")
        delete.triggered.connect(lambda _checked=False, n=name: self.delete_own_material(n))
        return menu

    def _show_library_menu(self, name, button, pos):
        menu = self.library_menu(name)
        if menu is not None:
            menu.exec(button.mapToGlobal(pos))

    def _edit_armed_material(self):
        name = getattr(self.profile, "armed_material", None)
        if self._own_material(name):
            self._edit_material(name)

    def _delete_armed_material(self):
        name = getattr(self.profile, "armed_material", None)
        if self._own_material(name):
            self.delete_own_material(name)

    def _edit_material(self, name):
        """"Edit…": the "+ Material" form with the stored values of ``name``."""
        self._material_form(name).exec()

    def delete_own_material(self, name) -> bool:
        """Delete the user's own material ``name`` from the library after a question (the
        store function of the Library window); layers that use it keep their name and their
        stored λ / cᵥ.  True when it was deleted."""
        if not self._own_material(name):
            return False
        title = self.tr("Delete material")
        answer = QMessageBox.question(
            self,
            title,
            fill(
                self.tr("Delete your material “%1” from the library? Layers that use it keep their stored λ and cᵥ."),
                name,
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        try:
            delete_material(name)
        except STORE_ERRORS + (ValueError,) as exc:
            # plain text; the technical reason only under "Show details"
            run_log_ui.show_failure(
                self,
                title,
                fill(
                    self.tr("Your material “%1” could not be deleted from the library. Please check that the data folder can be written and that no other program has the library open, then try again."),
                    name,
                ),
                details=str(exc),
                warning=True,
            )
            return False
        self._rebuild_library_buttons()
        return True

    def _library_tip(self, row):
        """Tooltip of a library button: supplied with the program or the user's own, λ, cᵥ."""

        def number(value):
            """A library value for the tooltip ("–" when there is none)."""
            return "–" if value is None else f"{float(value):g}"

        if row.get("shipped"):
            text = self.tr("Supplied with the program: λ %1 W/(m·K), cᵥ %2 MJ/(m³·K)")
        else:
            text = self.tr("Your own material (this computer only): λ %1 W/(m·K), cᵥ %2 MJ/(m³·K)")
        lam, cv = row.get("conductivity"), row.get("volumetric_heat_capacity")
        return fill(text, number(lam), number(cv))

    def _update_library_tips(self):
        """Tooltips of the library buttons in the current language."""
        library = gui_adapter.load_materials()
        for btn in getattr(self, "_lib_buttons", []):
            row = library.get(btn.text())
            if row is not None:
                btn.setToolTip(self._library_tip(row))

    def _add_material(self):
        """"+ Material": name, λ and cᵥ of an own material in one form (from PR #7)."""
        self._material_form().exec()

    def _material_form(self, editing=None) -> QDialog:
        """The form of "+ Material" (not shown yet): name, λ and cᵥ together.

        A name of the library fills in its stored values (kept within MATERIAL_LIMITS)
        until λ or cᵥ is typed in.  Save checks the name (not a material supplied with
        the program) and the values (MATERIAL_LIMITS, a decimal comma accepted), marking
        a wrong field with a note under it, asks before it replaces a material of the
        user's own, saves the material and closes the form; Cancel / Esc close it.

        ``editing`` (V-21, "Edit…"): the name of one of the user's own materials; the form
        shows its stored values, the name cannot be changed and Save replaces the values
        without a question.
        """
        title = self.tr("Edit material") if editing else self.tr("New material")
        limits = {
            "lam": MATERIAL_LIMITS["conductivity"],
            "cv": MATERIAL_LIMITS["volumetric_heat_capacity"],
        }
        defaults = {"lam": 1.5, "cv": 2.3}

        form = QDialog(self)
        form.setObjectName("subsurfaceDialog")
        form.setWindowTitle(title)
        apply_style(form, "subsurface.qss")
        main = QVBoxLayout(form)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(12)
        # the form grows when the notes under wrong fields appear
        main.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(1, 1)
        edits = {"name": QLineEdit(), "lam": QLineEdit(), "cv": QLineEdit()}
        labels = {"name": self.tr("Name"), "lam": "λ [W/(m·K)]", "cv": "cᵥ [MJ/(m³·K)]"}
        for row, key in enumerate(("name", "lam", "cv")):
            label = QLabel(labels[key])
            label.setObjectName("fieldLabel")
            edit = edits[key]
            edit.setObjectName("formInput")
            if key in limits:
                low, high = limits[key]
                edit.setPlaceholderText(f"{low:g} – {high:g}")
                edit.setText(_fmt(defaults[key]))
            grid.addWidget(label, 2 * row, 0)
            grid.addWidget(edit, 2 * row, 1)
            grid.addWidget(field_note(edit), 2 * row + 1, 1)
        main.addLayout(grid)
        main.addStretch(1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        btn_cancel = QPushButton(self.tr("Cancel"))
        btn_cancel.setObjectName("dialogCancel")
        btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_cancel.setAutoDefault(False)
        btn_cancel.clicked.connect(form.reject)
        btn_save = QPushButton(self.tr("Save"))
        btn_save.setObjectName("dialogPrimary")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.setDefault(True)
        buttons.addWidget(btn_cancel)
        buttons.addWidget(btn_save)
        main.addLayout(buttons)

        typed = {"lam": False, "cv": False}
        if editing:
            stored = gui_adapter.load_materials().get(editing) or {}
            edits["name"].setText(editing)
            edits["name"].setReadOnly(True)
            for key, column in (("lam", "conductivity"), ("cv", "volumetric_heat_capacity")):
                value = stored.get(column)
                if value is not None:
                    edits[key].setText(_fmt(float(value)))
                    typed[key] = True

        def on_edited(key):
            if key in typed:
                typed[key] = True
            mark_input(edits[key], "")

        for key in edits:
            edits[key].textEdited.connect(lambda _text, key=key: on_edited(key))

        def shipped_note(name):
            return fill(
                self.tr(
                    "“%1” is a material supplied with the program. Save your values under "
                    "another name."
                ),
                name,
            )

        def prefill():
            """A name of the library starts from its stored λ and cᵥ (boxes not typed in)."""
            name = edits["name"].text().strip()
            known = gui_adapter.load_materials().get(name) if name else None
            stored = {}
            if known is not None:
                stored = {
                    "lam": known.get("conductivity"),
                    "cv": known.get("volumetric_heat_capacity"),
                }
            for key in ("lam", "cv"):
                if typed[key]:
                    continue
                value = stored.get(key)
                if value is None:
                    value = defaults[key]
                low, high = limits[key]
                edits[key].setText(_fmt(round(min(max(float(value), low), high), 4)))
            if name and is_shipped(name):
                mark_input(edits["name"], "empty", shipped_note(name))

        edits["name"].editingFinished.connect(prefill)

        def save():
            name = edits["name"].text().strip()
            wrong = []
            if not name:
                mark_input(edits["name"], "invalid", self.tr("Enter a name."))
                wrong.append("name")
            elif is_shipped(name):
                mark_input(edits["name"], "invalid", shipped_note(name))
                wrong.append("name")
            else:
                mark_input(edits["name"], "")
            values = {}
            for key, symbol, unit in (("lam", "λ", "W/(m·K)"), ("cv", "cᵥ", "MJ/(m³·K)")):
                text = edits[key].text().strip()
                value = _finite(text)
                low, high = limits[key]
                if value is None:
                    mark_input(edits[key], "invalid", self.tr("Enter a number."))
                    wrong.append(key)
                elif not low <= value <= high:
                    note = fill(
                        self.tr("%1 = %2 is not between %3 and %4 %5"),
                        symbol,
                        text,
                        f"{low:g}",
                        f"{high:g}",
                        unit,
                    )
                    mark_input(edits[key], "invalid", note)
                    wrong.append(key)
                else:
                    mark_input(edits[key], "")
                    values[key] = value
            if wrong:
                edits[wrong[0]].setFocus()
                edits[wrong[0]].selectAll()
                return
            if name != editing and gui_adapter.load_materials().get(name) is not None:
                answer = QMessageBox.question(
                    form,
                    title,
                    fill(
                        self.tr(
                            "Your library already has a material named “%1”. "
                            "Replace its values?"
                        ),
                        name,
                    ),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    return
            try:
                gui_adapter.save_material(name, values["lam"], values["cv"])
            except STORE_ERRORS + (ValueError,) as exc:
                QMessageBox.warning(
                    form, title, fill(self.tr("The materials could not be saved:\n%1"), exc)
                )
                return
            form.accept()
            self._rebuild_library_buttons()

        btn_save.clicked.connect(save)
        # the parts a check script fills in
        form.inp_name, form.inp_lam, form.inp_cv = edits["name"], edits["lam"], edits["cv"]
        form.btn_save, form.btn_cancel = btn_save, btn_cancel
        edits["lam" if editing else "name"].setFocus()
        form.resize(fit_px(440), form.sizeHint().height())
        # centred over the app window, inside the screen; also once it is shown
        ui_utils.setup_popup(form, min_w=fit_px(380), min_h=200)
        return form

    def _materials_import_tip(self):
        return (
            self.tr(
                "Import materials from a CSV or text file. One material per line: name, "
                "λ [W/(m·K)], cᵥ [MJ/(m³·K)], e.g. Sandstein;2,3;2,2. A header line is allowed. "
                "Separators: semicolon, tab, comma or spaces. Lines with λ outside 0.01–20 "
                "or cᵥ outside 0.01–10 are skipped."
            )
            + " "
            + self.tr("Materials supplied with the program cannot be replaced.")
        )

    def _material_row(self, cells):
        """``(name, λ, cᵥ)`` of one line of a material file; RowError with the reason otherwise.

        A name of several words in a file separated by spaces is everything
        before the last two numbers.
        """
        number = table_import.number
        if (
            len(cells) > 3
            and number(cells[1]) is None
            and number(cells[-2]) is not None
            and number(cells[-1]) is not None
        ):
            name, lam_text, cv_text = " ".join(cells[:-2]), cells[-2], cells[-1]
        elif len(cells) < 3:
            raise RowError(self.tr("fewer than 3 values"))
        else:
            name, lam_text, cv_text = cells[0], cells[1], cells[2]
        name = name.strip().strip('"').strip()
        if not name:
            raise RowError(self.tr("no name"))
        lam, cv = number(lam_text), number(cv_text)
        if lam is None or cv is None:
            raise RowError(self.tr("not a number"))
        for symbol, text, value, key, unit in (
            ("λ", lam_text, lam, "conductivity", "W/(m·K)"),
            ("cᵥ", cv_text, cv, "volumetric_heat_capacity", "MJ/(m³·K)"),
        ):
            low, high = MATERIAL_LIMITS[key]
            if not low <= value <= high:
                raise RowError(
                    fill(
                        self.tr("%1 = %2 is not between %3 and %4 %5"),
                        symbol,
                        text,
                        f"{low:g}",
                        f"{high:g}",
                        unit,
                    )
                )
        return name, lam, cv

    @staticmethod
    def _same_material(stored, lam, cv):
        """True when the library row ``stored`` already holds ``lam`` and ``cv``."""

        def same(a, b):
            """Equal within rounding."""
            return a is not None and abs(float(a) - b) <= 1e-9 * max(1.0, abs(b))

        return same(stored.get("conductivity"), lam) and same(
            stored.get("volumetric_heat_capacity"), cv
        )

    def _skipped_text(self, skipped):
        """The skipped lines for a message ("" when none)."""
        return table_import.skipped_report(
            sorted(skipped),
            self.tr("Skipped lines (%1):"),
            self.tr("Line %1: %2"),
            self.tr("… and %1 more."),
        )

    def _import_material_file(self, path):
        """Import the materials in ``path``: check every line, ask before replacing
        library values, save all in one go and report. Returns the number saved."""
        title = self.tr("Import")
        try:
            table = table_import.read_rows(path, self._material_row)
        except table_import.READ_ERRORS as exc:
            QMessageBox.warning(self, title, fill(self.tr("Could not read the file:\n%1"), exc))
            return 0
        skipped = list(table.skipped)
        chosen = {}  # name -> (line, λ, cᵥ); a name listed again: the later line wins
        for line, (name, lam, cv) in table.rows:
            if name in chosen:
                skipped.append((chosen[name][0], fill(self.tr("listed again in line %1"), line)))
            chosen[name] = (line, lam, cv)
        if not chosen:
            text = self.tr("No material values found in the file.")
            report = self._skipped_text(skipped)
            QMessageBox.warning(self, title, text + ("\n\n" + report if report else ""))
            return 0

        single = len(chosen) == 1  # the file holds one material
        for name in [n for n in chosen if is_shipped(n)]:
            skipped.append(
                (chosen.pop(name)[0], fill(self.tr("“%1” is supplied with the program"), name))
            )
        library = gui_adapter.load_materials()
        changed = [
            name
            for name, (_line, lam, cv) in chosen.items()
            if name in library and not self._same_material(library[name], lam, cv)
        ]
        if changed:
            names = ", ".join(changed[:3]) + (", …" if len(changed) > 3 else "")
            if single:
                question = fill(
                    self.tr(
                        "This material is already in your library with other values (%1). "
                        "Replace it?"
                    ),
                    names,
                )
            elif len(changed) == 1:
                question = fill(
                    self.tr(
                        "One of these materials is already in your library with other values "
                        "(%1). Replace it?"
                    ),
                    names,
                )
            else:
                question = fill(
                    self.tr(
                        "%1 of these materials are already in your library with other values "
                        "(%2). Replace them?"
                    ),
                    len(changed),
                    names,
                )
            answer = QMessageBox.question(
                self,
                title,
                question,
                QMessageBox.StandardButton.Yes
                | QMessageBox.StandardButton.No
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.No,
            )
            if answer == QMessageBox.StandardButton.No:
                for name in changed:
                    skipped.append((chosen.pop(name)[0], self.tr("kept the library values")))
            elif answer != QMessageBox.StandardButton.Yes:
                return 0

        rows = [(name, lam, cv) for name, (_line, lam, cv) in chosen.items()]
        if rows:
            try:
                save_materials(rows)
            except STORE_ERRORS + (ValueError,) as exc:
                QMessageBox.warning(
                    self, title, fill(self.tr("The materials could not be saved:\n%1"), exc)
                )
                return 0
            self._rebuild_library_buttons()
        if len(rows) == 1:
            text = self.tr("Imported 1 material.")
        else:
            text = fill(self.tr("Imported %1 materials."), len(rows))
        report = self._skipped_text(skipped)
        QMessageBox.information(self, title, text + ("\n\n" + report if report else ""))
        return len(rows)

    def _import_materials(self):
        """Load a table of materials from a CSV or text file."""
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import materials"),
            paths.data_dir(),
            self.tr("CSV/Text (*.csv *.txt);;All files (*)"),
        )
        if not path:
            return
        self._import_material_file(path)

    def _filter_library(self, text):
        needle = text.strip().lower()
        for btn in self._lib_buttons:
            btn.setVisible(needle in btn.text().lower())

    def retranslateUi(self):
        """Update the effective-soil text (the info icons follow by themselves)."""
        self._update_effective()
        if hasattr(self, "lbl_tlog"):
            self._update_tlog_label()
        if hasattr(self, "btn_import_materials"):
            self.btn_import_materials.setToolTip(self._materials_import_tip())
        self._update_library_tips()
        if getattr(self.profile, "armed_material", None):
            self._arm_material(self.profile.armed_material)
        elif hasattr(self, "lbl_armed"):
            self.lbl_armed.setText(self._arm_hint())
        if hasattr(self, "btn_add_layer"):
            self.btn_add_layer.setToolTip(self._add_layer_tip())
        if hasattr(self, "lbl_compass"):
            self._update_compass()
            self._mark_direction()
        if hasattr(self, "inp_i"):
            self.inp_i.setToolTip(self._i_tip())
        if hasattr(self, "inp_ref_depth"):
            self._fit_ref_depth()
        if hasattr(self, "lbl_negative"):
            self._show_negative_note()
        self._update_material_buttons()

    def _fit_ref_depth(self):
        """S028: the reference-depth field at least as wide as its placeholder ("start
        length", in the current language) at the chosen text size: the field's 13 px text,
        10 px padding on each side, the border and the line edit's own margins (the font
        family of the style sheet: polished first)."""
        self.inp_ref_depth.ensurePolished()
        font = QFont(self.inp_ref_depth.font())
        font.setPixelSize(max(1, round(13 * text_scale())))
        need = QFontMetrics(font).horizontalAdvance(self.tr("start length")) + 2 * 10 + 2 + 8
        self.inp_ref_depth.setFixedWidth(max(72, need))

    def _add_layer_tip(self):
        return self.tr("Add a layer 10 m thick below the deepest layer")

    def _i_tip(self):
        """The tooltip of the field i (V-25)."""
        return self.tr("e.g. 0.002 = 2 ‰ = 2 m per km")

    def _arm_hint(self):
        return self.tr("Choose a material, then click a layer.")

    def _arm_material(self, name):
        """Arm a library material; the next click on a layer band assigns it."""
        for btn in self._lib_buttons:
            btn.setChecked(btn.text() == name)
        self.profile.armed_material = name
        self.lbl_armed.setText(
            self.tr("“%1” selected — now click a layer in the profile.").replace("%1", name)
        )
        self._update_material_buttons()

    def _on_material_assigned(self, _name):
        for btn in self._lib_buttons:
            btn.setChecked(False)
        self.lbl_armed.setText(self._arm_hint())
        self._update_material_buttons()

    def _on_gw_toggled(self, checked):
        self.profile.set_gw_enabled(checked)
        self._sync_gw_controls()
        # the groundwater fields are checked only while it is ticked; the aquifer note
        self._update_effective()

    def _sync_gw_controls(self):
        enabled = self.chk_gw.isChecked()
        self.gw_flow.setVisible(enabled)
        self.lbl_gw_off.setVisible(not enabled)
        self._mark_direction()

    # --- groundwater: the flow direction as an azimuth (PE-08 / V-24) ---
    def _on_direction_changed(self, _text):
        """The compass follows the typed azimuth; the field is marked at once."""
        self._update_compass()
        self._mark_direction()

    def _update_compass(self):
        """The arrow and the compass point ("N", "NNE", ...) of the typed azimuth; none while
        the field holds no number."""
        number, status = parse_number(self.inp_adv_dir.text())
        if status:
            self.compass.set_azimuth(None)
            self.lbl_compass.setText("")
            return
        self.compass.set_azimuth(number)
        self.lbl_compass.setText(flow_direction.compass(number))

    def _mark_direction(self) -> str:
        """While groundwater is ticked a blank or non-numeric flow direction is red and
        blocks Save ("invalid"); "" otherwise (unticked: never marked)."""
        if not hasattr(self, "inp_adv_dir"):
            return ""
        if self.chk_gw.isChecked() and parse_number(self.inp_adv_dir.text())[1]:
            mark_input(
                self.inp_adv_dir,
                "invalid",
                self.tr("Enter the flow direction as an azimuth, 0–360°"),
            )
            return "invalid"
        mark_input(self.inp_adv_dir, "")
        return ""

    def _direction_text(self) -> str:
        """The text to store for the direction field: the stored text it was loaded from
        while the field still shows its azimuth (bit-identical, so ``run_cache.inputs_key``
        and a second save keep it), else the typed azimuth in the stored (mathematical)
        convention (:func:`gui.core.flow_direction.stored_text`); a blank or non-numeric
        text as it is."""
        stored, shown = self._dir_loaded
        text = self.inp_adv_dir.text()
        if text.strip() == str(shown).strip():
            return stored
        converted = flow_direction.stored_text(text)
        return converted if converted is not None else text.strip()

    # --- pop-out tables ---
    def _open_strat_table(self):
        self.layer_table_popup().exec()

    def layer_table_problems(self, rows) -> list:
        """Why the layer table ``rows`` (``[final depth, material, λ, cᵥ]`` as typed, in table
        order) cannot be applied (ROB-12 / B-08; the pop-up applies nothing then): a row
        without a final depth or with one that is not a number above 0, two rows with the
        same final depth, a final depth that does not increase, a λ / cᵥ that is not a
        number or outside its limits (:func:`input_rules.check_field`; a value equal to the
        library's for the row's material is accepted, as in the run checks)."""
        problems = []
        previous = None  # (row number, depth) of the deepest readable depth so far
        for number, row in enumerate(rows or [], start=1):
            cells = [str(cell or "").strip() for cell in list(row) + ["", "", "", ""]][:4]
            depth, status = parse_number(cells[0])
            if status == EMPTY:
                problems.append(fill(self.tr("Row %1: the final depth is missing."), number))
            elif status == INVALID:
                problems.append(
                    fill(self.tr("Row %1: the final depth “%2” is not a number."), number, cells[0])
                )
            elif depth <= 0.0:
                problems.append(
                    fill(self.tr("Row %1: the final depth must be greater than 0 m."), number)
                )
            else:
                if previous is not None and depth == previous[1]:
                    problems.append(
                        fill(
                            self.tr("Rows %1 and %2 have the same final depth %3 m."),
                            previous[0],
                            number,
                            _fmt(depth),
                        )
                    )
                elif previous is not None and depth < previous[1]:
                    problems.append(
                        fill(
                            self.tr("Row %1 ends at %2 m, above row %3 (%4 m): the final depths must increase from top to bottom."),
                            number,
                            _fmt(depth),
                            previous[0],
                            _fmt(previous[1]),
                        )
                    )
                if previous is None or depth > previous[1]:
                    previous = (number, depth)
            for position, key, symbol in ((2, "layer.lambda", "λ"), (3, "layer.cv", "cᵥ")):
                if not cells[position]:
                    continue  # blank: the library's value
                found = input_rules.check_field(key, cells[position])
                if found is None or not found.is_error:
                    continue
                library_value = input_rules._library_value  # pylint: disable=protected-access
                if found.kind == "range" and library_value(cells, position):
                    continue  # the library's own value (e.g. air, steel)
                if found.kind == "invalid":
                    text = fill(self.tr("Row %1 – %2: %3 (“%4”)"), number, symbol, found.text, cells[position])
                else:
                    text = fill(self.tr("Row %1 – %2: %3"), number, symbol, found.text)
                problems.append(text)
        return problems

    def layer_table_popup(self) -> _TablePopup:
        """The layer table in its pop-up (not shown yet): one row per layer and one empty row,
        the material column with the library names, Save refused while
        :meth:`layer_table_problems` finds a problem."""
        old = list(self.profile.layers)
        rows = [
            [
                _fmt(layer["depth"]),
                layer["material"],
                gui_adapter.layer_value_text(layer["lam"]),
                gui_adapter.layer_value_text(layer["cv"]),
            ]
            for layer in old
        ]

        def on_save(new_rows, tags):
            """Replace the layer table with the rows edited in the popup.

            Each row keeps the groundwater mark of the layer it was opened as (``tags``:
            its index in ``old``), also when rows are deleted or the layers are sorted
            by depth again.  A row added or imported in the popup takes the mark of an
            opened layer with the same depth that no kept row has, else none.
            """
            layers, origins = [], []
            for r, tag in zip(new_rows, tags):
                if _num(r[0]) is None:
                    continue
                layers.append(
                    [
                        r[0],
                        r[1] if len(r) > 1 else "",
                        r[2] if len(r) > 2 else "",
                        r[3] if len(r) > 3 else "",
                    ]
                )
                origins.append(tag if isinstance(tag, int) and 0 <= tag < len(old) else None)
            taken = {origin for origin in origins if origin is not None}
            gw = []
            for row, origin in zip(layers, origins):
                if origin is None:
                    depth = _num(row[0])
                    origin = next(
                        (
                            i
                            for i, layer in enumerate(old)
                            if i not in taken and abs(layer["depth"] - depth) < 1e-9
                        ),
                        None,
                    )
                    if origin is not None:
                        taken.add(origin)
                gw.append(origin is not None and bool(old[origin]["gw"]))
            self.profile.set_layers(layers, gw)
            self._update_effective()

        return _TablePopup(
            self,
            self.tr("Layers — subsurface"),
            self._strat_headers(),
            rows,
            on_save=on_save,
            row_tags=list(range(len(rows))),
            column_choices={1: list(self.profile.materials)},
            validate=self.layer_table_problems,
        )

    def _open_tlog_table(self):
        self.tlog_table_popup().exec()

    def tlog_table_popup(self) -> _TablePopup:
        """The T-log in its pop-up (not shown yet)."""
        rows = [[_fmt(d), _fmt(t)] for d, t in self.profile.tlog]

        def on_save(new_rows):
            """Replace the measured temperature profile with the rows edited in the popup."""
            self.profile.set_tlog(new_rows)
            self._update_tlog_label()

        return _TablePopup(
            self,
            self.tr("T-log — measured temperature profile"),
            self._tlog_headers(),
            rows,
            on_save=on_save,
        )

    def _strat_headers(self):
        return [self.tr("Final depth (m)"), self.tr("Material"), *_STRAT_UNITS]

    def _tlog_headers(self):
        return [self.tr("Depth (m)"), self.tr("Temperature (°C)")]

    def _tlog_row(self, cells):
        """``(depth, temperature)`` of one line of a T-log file; RowError otherwise."""
        if len(cells) < 2:
            raise RowError(self.tr("fewer than 2 values"))
        depth, temp = table_import.number(cells[0]), table_import.number(cells[1])
        if depth is None or temp is None:
            raise RowError(self.tr("not a number"))
        return depth, temp

    def _import_tlog_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import T-log"),
            paths.data_dir(),
            self.tr("CSV/Text (*.csv *.txt);;All files (*)"),
        )
        if not path:
            return
        self._import_tlog_path(path)

    def _import_tlog_path(self, path):
        """Read the depth / temperature pairs in ``path`` into the T-log (shown only)."""
        try:
            table = table_import.read_rows(path, self._tlog_row)
        except table_import.READ_ERRORS as exc:
            QMessageBox.warning(
                self, self.tr("Import"), fill(self.tr("Could not read the file:\n%1"), exc)
            )
            return
        report = self._skipped_text(table.skipped)
        if not table.rows:
            text = self.tr("No valid depth/temperature pairs found.")
            QMessageBox.warning(self, self.tr("Import"), text + ("\n\n" + report if report else ""))
            return
        self.profile.set_tlog([value for _line, value in table.rows])
        self._tlog_path = path
        self._update_tlog_label()
        if report:
            QMessageBox.warning(self, self.tr("Import"), report)

    def _update_tlog_label(self):
        n = len(self.profile.tlog)
        if not n:
            self.lbl_tlog.setText(self.tr("No T-log data."))
            self.lbl_tlog.hide()
            return
        src = os.path.basename(self._tlog_path) if self._tlog_path else self.tr("manual")
        temps = [t for _, t in self.profile.tlog]
        self.lbl_tlog.setText(
            self.tr("%1 points (%2)  %3 … %4 °C")
            .replace("%1", str(n))
            .replace("%2", src)
            .replace("%3", f"{min(temps):.1f}")
            .replace("%4", f"{max(temps):.1f}")
        )
        self.lbl_tlog.show()

    # --- effective properties preview ---
    def _collect_layers(self):
        """Rows as ``[depth, material, λ, cᵥ]``; λ / cᵥ are stored with the project
        (every digit kept, :func:`gui_adapter.layer_value_text`)."""
        out = []
        for layer in self.profile.layers:
            if layer["depth"] is None:
                continue
            out.append(
                [
                    _fmt(layer["depth"]),
                    layer["material"],
                    gui_adapter.layer_value_text(layer["lam"]),
                    gui_adapter.layer_value_text(layer["cv"]),
                ]
            )
        return out

    def _show_layer_issue(self, missing, depth_problems=()):
        """Mark the layers ``missing`` (:class:`gui_adapter.SoilLayer` without λ or cᵥ)
        and name the first one above the effective values; ``depth_problems`` (two layers
        ending at the same depth, a depth that does not increase: a stored state, ROB-12)
        come first."""
        self.profile.set_layer_marks(layer.row for layer in missing)
        label = getattr(self, "lbl_layer_issue", None)
        if label is None:
            return
        if depth_problems:
            text = depth_problems[0]
            if len(depth_problems) > 1:
                text += fill(self.tr(" (and %1 more)"), len(depth_problems) - 1)
            label.setText(text)
            label.show()
            return
        if not missing:
            label.setText("")
            label.hide()
            return
        first = missing[0]
        top, bottom = _fmt(first.top), _fmt(first.bottom)
        if not first.material:
            text = fill(
                self.tr("Layer %1 (%2–%3 m): choose a material."), first.number, top, bottom
            )
        elif first.lam is None and first.cv is None:
            text = fill(
                self.tr(
                    "Layer %1 (%2–%3 m): no λ / cᵥ for “%4”. Choose a library material or "
                    "enter the values in the layer table."
                ),
                first.number,
                top,
                bottom,
                first.material,
            )
        else:
            text = fill(
                self.tr("Layer %1 (%2–%3 m): %4 is missing for “%5”. Enter it in the layer table."),
                first.number,
                top,
                bottom,
                first.missing,
                first.material,
            )
        if len(missing) > 1:
            text += fill(self.tr(" (and %1 more)"), len(missing) - 1)
        label.setText(text)
        label.show()

    def _mark_rule(self, edit, key, *, soil=None) -> str:
        """Mark ``edit`` with the rule ``key`` of :mod:`gui.core.input_rules`
        (``check_field``): red with the message for an error (not a number, missing, outside
        the hard limits, a unit hint, a typed negative velocity, a velocity above 0.01 m/s):
        "invalid" (Save is refused); yellow with the note for a warning (an unusual value, the
        class of a groundwater velocity): "" (saved); no mark: ""."""
        found = input_rules.check_field(key, edit.text(), soil=soil)
        if found is None:
            mark_input(edit, "")
            return ""
        if found.is_error:
            mark_input(edit, "invalid", found.text)
            return "invalid"
        mark_input(edit, "empty", found.text)  # the yellow "warn" state, never blocking
        return ""

    def _soil_context(self) -> dict:
        """``{"cv_ground" [J/(m³·K)], "alpha" [m²/s], "rb" [m]}`` for the class of the
        velocity (its Darcy velocity and Péclet number): the layers of this form averaged
        down to this BHE system's averaging depth, its borehole radius."""
        eff = gui_adapter.effective_soil_properties(
            self._collect_layers(), max_depth=self._own_depth()
        )
        return {
            "cv_ground": eff[2] if eff else None,
            "alpha": eff[1] if eff else None,
            "rb": input_rules.borehole_diameter_m(self._plant_states) / 2.0,
        }

    def _mark_subsurface_fields(self):
        """Mark the fields (batch P1: the rules of :mod:`gui.core.input_rules`; PE-03, PE-05,
        PE-07, ROB-14): red for a value that is not a number, missing or outside the hard
        limits, and for a layer without a material or without λ / cᵥ (the form is not saved
        then); yellow for an unusual value or the class of the groundwater velocity (saved).
        T0 and the heat flux qGEO always; the groundwater
        fields (v required, k_f, i, Darcy q, the direction required) only while Groundwater is
        ticked.  Returns the levels; the first is the reference depth's."""
        levels = []
        # the reference depth: blank (the start length) or a number above 0
        level = classify_number(self.inp_ref_depth.text(), positive=True)
        if level == "empty":
            level = ""  # blank: an optimization averages down to its start length
        mark_input(self.inp_ref_depth, level, self.tr("Not a valid number") if level else "")
        levels.append(level)
        levels.append(self._mark_rule(self.inp_t0, "subsurface.t0"))
        levels.append(self._mark_rule(self.inp_qgeo, "subsurface.qgeo"))
        # the groundwater fields: checked while groundwater is ticked (hidden otherwise)
        ticked = self.chk_gw.isChecked()
        soil = self._soil_context() if ticked else None
        for edit, key in (
            (self.inp_adv_v, "subsurface.adv_velocity"),
            (self.inp_kf, "subsurface.adv_kf"),
            (self.inp_i, "subsurface.adv_hydraulic_gradient"),
            (self.inp_darcy, "subsurface.adv_darcy_velocity"),
        ):
            if not ticked:
                mark_input(edit, "")
                continue
            level = self._mark_rule(
                edit, key, soil=soil if edit is self.inp_adv_v else None
            )
            if level:
                levels.append(level)
        # the flow direction: required while groundwater is ticked (PE-07 / PE-08)
        direction = self._mark_direction()
        if direction:
            levels.append(direction)

        if levels[0] == "" and not gui_adapter.effective_soil_properties(
            self._collect_layers(), max_depth=self._own_depth()
        ):
            mark_input(self.inp_ref_depth, "invalid", self.tr("Assign a material to each layer"))
            levels[0] = "invalid"
        missing = [
            layer for layer in gui_adapter.resolve_layers(self._collect_layers()) if layer.missing
        ]
        # equal or not increasing depths (a stored state; the table and the graphic refuse
        # them): named and not saved, as the run refuses them
        depth_problems = input_rules.layer_depth_problems(self._collect_layers())
        self._show_layer_issue(missing, depth_problems)
        self._show_plausibility()
        if missing or depth_problems:
            levels.append("invalid")
        return levels

    def _show_plausibility(self):
        """Mark the layers whose λ or cᵥ lies outside its typical range yellow and list them
        (:mod:`gui.core.plausibility`); this never blocks saving."""
        found = plausibility.layer_findings(self._collect_layers())
        self.profile.set_layer_warnings(layer.row for layer, *_rest in found)
        label = getattr(self, "lbl_plausibility", None)
        if label is None:
            return
        lines = [
            f"{plausibility.layer_label(layer)}: {plausibility.layer_value(key, value)} – {note}"
            for layer, key, value, note in found
        ]
        label.setText("\n".join(lines))
        label.setVisible(bool(lines))

    def _form_states(self):
        """The plant's states with the reference depth as typed in this form."""
        states = dict(self._plant_states)
        sub = dict(states.get("subsurface") or {})
        sub["ref_depth"] = self.inp_ref_depth.text() if hasattr(self, "inp_ref_depth") else ""
        states["subsurface"] = sub
        return states

    def _role(self):
        """"opt" when the plant is ticked for an optimization, else "sim"."""
        options = self._plant_states.get("options") or {}
        return "opt" if options.get("optimierung") else "sim"

    def _own_depth(self):
        """The depth [m] this plant's calculation averages the soil down to
        (``gui_adapter.soil_averaging_depth``): a simulation over the borehole length, an
        optimization down to the reference depth typed here, else its start length."""
        return gui_adapter.soil_averaging_depth(self._form_states(), self._role())

    def _effective_note(self):
        """The note of the effective values: how the layers are averaged, then the depths a
        simulation and an optimization average the soil down to (the numbers of this form,
        in the current language; left out until they are known)."""
        note = self.tr("The calculation models the ground as one homogeneous medium: λ and cᵥ of the layers are averaged, weighted by their thickness, down to the averaging depth; α = λ / cᵥ. Below the end of the layer table the deepest layer is extended.")
        values = getattr(self, "_depth_note_values", None)
        if values is None:
            return note
        sim_depth, opt_depth, source = values
        sim_text = fill(
            self.tr("Simulation: soil values averaged over the borehole length (%1 m)."),
            f"{sim_depth:g}",
        )
        if source == "reference":
            opt_text = self.tr("Optimization: down to the reference depth (%1 m); the final check averages again at the optimized length.")
        else:
            opt_text = self.tr("Optimization: down to the start length (%1 m); the final check averages again at the optimized length.")
        return note + "\n" + sim_text + "\n" + fill(opt_text, f"{opt_depth:g}")

    def _update_depth_note(self, layers, own_depth):
        """Which depth a simulation and an optimization average the soil down to (the note
        of the effective values, batch T2), and the deepest layer extended below the table
        (the form's note, batch 11)."""
        if not hasattr(self, "tip_effective"):
            return
        states = self._form_states()
        sim_depth = gui_adapter.simulation_soil_depth(states)
        opt_depth, source = gui_adapter.optimization_soil_depth(states)
        self._depth_note_values = (sim_depth, opt_depth, source)
        self.tip_effective.refresh()
        # a joint calculation too averages this system's soil down to its own depth only
        found = gui_adapter.deepest_layer_extension(layers, own_depth)
        if found is None:
            self.lbl_extended.setText("")
            self.lbl_extended.hide()
            return
        bottom, depth, material = found
        self.lbl_extended.setText(
            fill(
                self.tr(
                    "The layer table ends at %1 m: the calculation extends the deepest layer "
                    "(%2) down to %3 m."
                ),
                f"{bottom:g}",
                material or "–",
                f"{depth:g}",
            )
        )
        self.lbl_extended.show()

    def _update_effective(self, *_):
        if not hasattr(self, "lbl_effective"):
            return
        if hasattr(self, "inp_ref_depth"):
            self._mark_subsurface_fields()

        own_depth = self._own_depth()
        layers = self._collect_layers()
        eff = gui_adapter.effective_soil_properties(layers, max_depth=own_depth)
        q = _num(self.inp_qgeo.text())
        # the profile the calculation uses: T0, rising with qGEO / λ of each layer
        # (soil_profile.geothermal_profile, as gui_adapter passes it to the run); one λ (or
        # qGEO 0): the straight line T0 + qGEO / λ · z.  No line while T0, qGEO or a
        # material is missing
        rows = self._layer_gradients(layers, q)
        gradient = rows
        if rows is None and eff and q is not None and eff[0] > 0:
            gradient = q / eff[0]
        self.profile.set_used_profile(_num(self.inp_t0.text()), gradient)
        self._update_joint_note(own_depth, q)
        self._update_depth_note(layers, own_depth)
        self._update_darcy_note()
        self._update_kf_note()
        self._update_aquifer_note()
        self.lbl_gradient.setText(self._gradient_line(eff, q, rows))
        if not eff:
            self.lbl_effective.setText(self.tr("Effective values: – (assign a material)"))
            return
        lam, alpha, _ = eff
        txt = fill(
            self.tr("Effective values (solver, averaged down to %2 m): λ = %1 W/mK"),
            f"{lam:.2f}",
            f"{own_depth:g}",
        )
        if alpha:
            txt += f", α = {alpha * 1e6:.3f}·10⁻⁶ m²/s"
        self.lbl_effective.setText(txt)

    def _gradient_line(self, eff, q, rows) -> str:
        """The line under the ground temperature, in mK/m (as before batch P1): the gradient
        of each layer (qGEO / λ), or of the averaged ground for one λ; "–" while a value or a
        material is missing."""
        lam = eff[0] if eff else None
        if rows is not None:
            return fill(
                self.tr("Temperature gradient (qGEO / λ per layer): %1 mK/m"),
                " / ".join(f"{g * 1000:.1f}" for _bottom, g in rows),
            )
        if q is not None and lam is not None and lam > 0:
            return self.tr("Temperature gradient: %1 mK/m").replace("%1", f"{q / lam * 1000:.1f}")
        return self.tr("Temperature gradient: –")

    @staticmethod
    def _layer_gradients(layers, q):
        """``[[bottom m, qGEO / λ K/m], ...]`` of the layers (``geothermal_profile``, as the
        run takes them); None with one λ, no layers, or a heat flux of 0 or blank."""
        if q is None:
            return None
        resolved = gui_adapter.resolve_layers(layers)
        return geothermal_profile([[layer.bottom, layer.lam, layer.cv] for layer in resolved], q)

    def _update_joint_note(self, own_depth, q):
        """In a joint calculation (``joint_depth`` given): this BHE system keeps its own soil
        values, averaged down to its own depth; between two systems the layers down to the
        shallower depth are used (the soil and flow batch).  ``q`` is not used any more.
        Batch P2: while groundwater is on with v not 0, the joint run's one velocity (the
        smallest effective velocity of the systems) is named as well."""
        if not hasattr(self, "lbl_joint"):
            return
        if self._joint_depth is None or own_depth is None:
            self.lbl_joint.setText("")
            self.lbl_joint.hide()
            return
        text = fill(
            self.tr(
                "Joint calculation with the other active BHE systems: this BHE system "
                "keeps its own soil values (averaged down to %1 m); between two BHE "
                "systems the layers down to the shallower depth are used."
            ),
            f"{own_depth:g}",
        )
        velocity = _finite(self.inp_adv_v.text()) if hasattr(self, "inp_adv_v") else None
        if hasattr(self, "chk_gw") and self.chk_gw.isChecked() and velocity:
            text += " " + self.tr(
                "With groundwater, the joint calculation has one velocity for all BHE systems: "
                "the smallest of their effective velocities."
            )
        self.lbl_joint.setText(text)
        self.lbl_joint.show()

    # --- groundwater: the Darcy helper (batch T3) ---
    def _heat_capacity(self):
        """ρc of the ground [J/(m³·K)] of the "Effective values" line (this BHE system's
        layers averaged down to its averaging depth, as α), or None while a layer has no
        material."""
        eff = gui_adapter.effective_soil_properties(
            self._collect_layers(), max_depth=self._own_depth()
        )
        return eff[2] if eff else None

    def _fill_velocity(self, darcy_text):
        """v = q · ρc of water / ρc of the ground from the Darcy velocity ``darcy_text`` (as
        typed or filled in): nothing while q is not a number, negative (a typed negative q is
        red, PE-10) or the layers give no ρc."""
        number = _finite(darcy_text)
        if number is None or number < 0.0:
            return
        velocity = groundwater.velocity_from_darcy(darcy_text, self._heat_capacity())
        if velocity is not None:
            self.inp_adv_v.setText(groundwater.velocity_text(velocity))

    def _on_darcy_edited(self, text):
        """A typed q fills in v once and clears k_f and i (q no longer comes from them);
        q, k_f, i and v never disagree."""
        for edit in (self.inp_kf, self.inp_i):
            if edit.text():
                edit.clear()
        self._fill_velocity(text)
        self._update_darcy_note()

    def _on_kf_edited(self, _text):
        """k_f or i typed (V-25): with both valid, q = k_f · i is filled in (four digits, as
        v) and v from q, as a typed q does; otherwise q and v stay as they are."""
        darcy = groundwater.darcy_from_kf(self.inp_kf.text(), self.inp_i.text())
        if darcy is not None and not self._kf_error():
            text = groundwater.velocity_text(darcy)
            self.inp_darcy.setText(text)  # setText: no textEdited, k_f and i stay
            self._fill_velocity(text)
        self._update_darcy_note()

    def _on_velocity_edited(self, _text):
        """A v typed by hand clears q, k_f and i: they never disagree with v."""
        for edit in (self.inp_darcy, self.inp_kf, self.inp_i):
            if edit.text():
                edit.clear()
        self._update_darcy_note()

    def _kf_error(self) -> bool:
        """k_f or i has an error by the rules (not a number, outside 0 … 1)."""
        for edit, key in (
            (self.inp_kf, "subsurface.adv_kf"),
            (self.inp_i, "subsurface.adv_hydraulic_gradient"),
        ):
            found = input_rules.check_field(key, edit.text())
            if found is not None and found.is_error:
                return True
        return False

    def _darcy_level(self) -> str:
        """"invalid" when the Darcy velocity has an error by the rules (not a number, a
        typed negative value, above 0.01 m/s), else "" (blank too); no mark is set here."""
        found = input_rules.check_field("subsurface.adv_darcy_velocity", self.inp_darcy.text())
        return "invalid" if found is not None and found.is_error else ""

    def _update_kf_note(self):
        """The line of q = k_f · i (V-25), e.g. "q = k_f · i = 1e-4 · 0.002 = 2.0e-7 m/s
        (0.017 m/d) → v = 1.73 · q = 3.46e-7 m/s" (the factor of the layers); without ρc of
        the ground the q part only; hidden unless k_f and i are both valid numbers."""
        if not hasattr(self, "lbl_kf"):
            return
        kf_text, i_text = self.inp_kf.text().strip(), self.inp_i.text().strip()
        darcy = groundwater.darcy_from_kf(kf_text, i_text)
        if darcy is None or self._kf_error():
            self.lbl_kf.clear()
            self.lbl_kf.hide()
            return
        per_day = f"{darcy * 86400.0:.2g}"
        factor = groundwater.darcy_factor(self._heat_capacity())
        if factor is None:
            line = fill(
                self.tr("q = k_f · i = %1 · %2 = %3 m/s (%4 m/d)"),
                kf_text,
                i_text,
                _sci(darcy, 1),
                per_day,
            )
        else:
            line = fill(
                self.tr("q = k_f · i = %1 · %2 = %3 m/s (%4 m/d) → v = %5 · q = %6 m/s"),
                kf_text,
                i_text,
                _sci(darcy, 1),
                per_day,
                f"{factor:.3g}",
                _sci(darcy * factor, 2),
            )
        self.lbl_kf.setText(line)
        self.lbl_kf.show()

    def _update_aquifer_note(self):
        """The note under the groundwater block (batch P2, decision 6): red while groundwater
        is on with v not 0 and no layer is marked as aquifer (the calculation is blocked,
        ``input_rules.aquifer_text``; Save still works); a plain note with v_eff while the
        marked layers cover only part of the ground down to the averaging depth (the text of
        the run set-up, ``gui_adapter.aquifer_note``); hidden otherwise."""
        if not hasattr(self, "lbl_aquifer"):
            return
        state = {
            "gw_enabled": self.chk_gw.isChecked(),
            "adv_velocity": self.inp_adv_v.text(),
            "layers": self._collect_layers(),
            "layer_gw": [bool(layer["gw"]) for layer in self.profile.layers],
        }
        if gui_adapter.aquifer_blocked(state):
            text, look = str(input_rules.aquifer_text()), "error"
        else:
            text, look = str(gui_adapter.aquifer_note(state, self._own_depth()) or ""), ""
        if (self.lbl_aquifer.property("state") or "") != look:
            self.lbl_aquifer.setProperty("state", look)
            self.lbl_aquifer.style().unpolish(self.lbl_aquifer)
            self.lbl_aquifer.style().polish(self.lbl_aquifer)
        self.lbl_aquifer.setText(text)
        self.lbl_aquifer.setVisible(bool(text))

    def _show_negative_note(self):
        """The note of a negative velocity converted on load (PE-10), until it is saved."""
        if self._negative_stored is None:
            self.lbl_negative.clear()
            self.lbl_negative.hide()
            return
        self.lbl_negative.setText(
            self.tr("This project stored a negative velocity. It is shown as a positive value with the direction turned by 180° (the same flow). Saving stores it this way.")
        )
        self.lbl_negative.show()

    def _update_darcy_note(self):
        """The line under Darcy q: the factor v / q in use with the heat capacities behind
        it, plus a hint when the layers now give another factor (more than 0.5 % apart, or
        v does not follow q at all); the "cannot" text while the layers give no ρc; hidden
        while q is blank or has an error."""
        if not hasattr(self, "lbl_darcy"):
            return
        text = self.inp_darcy.text().strip()
        if not text or self._darcy_level():
            self.lbl_darcy.clear()
            self.lbl_darcy.hide()
            return
        factor = groundwater.darcy_factor(self._heat_capacity())
        if factor is None:
            self.lbl_darcy.setText(self.tr("v cannot be calculated from q yet: assign a material to each layer."))
            self.lbl_darcy.show()
            return
        darcy = _finite(text)
        velocity = _finite(self.inp_adv_v.text())
        used = None
        if velocity is not None and darcy:
            used = velocity / darcy
        if used is not None and used > 0:
            shown, stale = used, abs(used / factor - 1.0) > 0.005
        else:
            # q = 0 with v = 0 agree; otherwise v does not follow q
            shown, stale = factor, not (darcy == 0.0 and velocity == 0.0)
        water = groundwater.WATER_HEAT_CAPACITY / 1e6
        line = fill(
            self.tr("v = %1 · q (ρc of water %2, of the ground %3 MJ/(m³·K))"),
            f"{shown:.3g}",
            f"{water:.2f}",
            f"{water / shown:.2f}",
        )
        if stale:
            line += " " + fill(self.tr("The layers now give %1 · q: type q again to update v."), f"{factor:.3g}")
        self.lbl_darcy.setText(line)
        self.lbl_darcy.show()

    # ------------------------------------------------------------------ state
    def collect_state(self):
        """Return the values currently entered in the form (the Darcy velocity only when
        it is not blank, a blank reference depth only when the loaded state had the key: a
        project without them keeps its keys)."""
        state = {
            "layers": self._collect_layers(),
            "layer_gw": [bool(layer["gw"]) for layer in self.profile.layers],
            "t0": self.inp_t0.text(),
            "qgeo": self.inp_qgeo.text(),
            "ref_depth": self.inp_ref_depth.text(),
            "gw_enabled": self.chk_gw.isChecked(),
            "adv_velocity": self.inp_adv_v.text(),
            # stored as before (mathematical convention); the field shows the azimuth
            "adv_direction_deg": self._direction_text(),
            "tlog": [[_fmt(d), _fmt(t)] for d, t in self.profile.tlog],
            "tlog_path": self._tlog_path,
        }
        # the information keys of the groundwater (q, k_f, i) only when not blank
        for key, edit in (
            (groundwater.GROUNDWATER_DARCY_KEY, self.inp_darcy),
            (groundwater.KF_KEY, self.inp_kf),
            (groundwater.GRADIENT_KEY, self.inp_i),
        ):
            text = edit.text().strip()
            if text:
                state[key] = text
        if not state["ref_depth"].strip() and not getattr(self, "_ref_depth_loaded", False):
            # a blank reference depth the loaded state did not have stays absent (the same
            # meaning; a form saved without an edit keeps run_cache.inputs_key)
            del state["ref_depth"]
        return state

    def take_snapshot(self) -> None:
        """The state a close compares with (``GuardedForm``).  After a negative velocity was
        converted on load (PE-10) it holds the stored velocity and direction, so the form
        counts as changed until it is saved (Back asks)."""
        super().take_snapshot()
        snapshot = getattr(self, "_guard_snapshot", None)
        if self._negative_stored is not None and isinstance(snapshot, dict):
            velocity, direction = self._negative_stored
            self._guard_snapshot = {
                **snapshot, "adv_velocity": velocity, "adv_direction_deg": direction
            }

    def load_state(self, data):
        """Fill the form from a previously saved state."""
        self.chk_gw.blockSignals(True)
        self.chk_gw.setChecked(bool(data.get("gw_enabled", False)))
        self.chk_gw.blockSignals(False)
        self.profile.gw_enabled = self.chk_gw.isChecked()

        # PE-10: a negative velocity of an older project is shown as the same flow with a
        # positive velocity and the direction turned by 180° (a note; saved this way)
        converted = _positive_flow(data.get("adv_velocity"), data.get("adv_direction_deg"))
        self._negative_stored = None
        if converted is not None:
            self._negative_stored = (data.get("adv_velocity"), data.get("adv_direction_deg"))
        if data.get("adv_velocity") is not None:
            self.inp_adv_v.setText(converted[0] if converted else str(data["adv_velocity"]))
        if data.get("adv_direction_deg") is not None:
            # the field shows the azimuth of the stored direction; the stored text is kept
            # and written back unchanged while the field is not edited
            stored = converted[1] if converted else str(data["adv_direction_deg"])
            self._dir_loaded = (stored, flow_direction.azimuth_text(stored))
            self.inp_adv_dir.setText(self._dir_loaded[1])
        self._show_negative_note()
        # q, k_f and i as typed; v is never computed from them here (setText emits no
        # textEdited).  PE-10: with a converted velocity a negative q (batch T3 allowed one,
        # "the flow reversed") is shown as its magnitude too: the same flow, and it is not
        # red with the hint to turn the direction again
        for key, edit in (
            (groundwater.GROUNDWATER_DARCY_KEY, self.inp_darcy),
            (groundwater.KF_KEY, self.inp_kf),
            (groundwater.GRADIENT_KEY, self.inp_i),
        ):
            value = data.get(key)
            text = "" if value is None else str(value).strip()
            if converted is not None and key == groundwater.GROUNDWATER_DARCY_KEY:
                text = _magnitude_text(text) or text
            edit.setText(text)
        layers = data.get("layers") or []
        if layers:
            self.profile.set_layers(layers, data.get("layer_gw"))

        if data.get("t0") is not None:
            self.inp_t0.setText(str(data["t0"]))
        if data.get("qgeo") is not None:
            self.inp_qgeo.setText(str(data["qgeo"]))
        if data.get("ref_depth") is not None:
            self.inp_ref_depth.setText(str(data["ref_depth"]))
        self._ref_depth_loaded = "ref_depth" in data

        self.profile.set_tlog(data.get("tlog") or [])
        self._tlog_path = data.get("tlog_path")
        self._update_tlog_label()
        # "tlog_mode" and "season_depth" (saved by an earlier build) are not read: the
        # T-log is shown only, the calculation uses T0 and the gradient
        self._sync_gw_controls()
        self._update_effective()

    def save_and_close(self):
        """Save the subsurface when the depth and the layer numbers are valid."""
        if any(self._mark_subsurface_fields()):
            return
        state = self.collect_state()
        self.data_saved.emit(state)
        self._form_snapshot = state
        self._negative_stored = None  # a converted negative velocity is stored now (PE-10)
        self._show_negative_note()
        self.take_snapshot()  # what is shown is saved now
        self.accept()
