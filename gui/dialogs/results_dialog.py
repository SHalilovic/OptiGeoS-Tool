# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Simulations-Ergebnisse — interactive results window.

A large central chart with:
- a joint run: one switch above the columns (:class:`SystemSwitch`) shows all its systems
  together or one of them; it drives the key figures, the permit test, the curves and the
  scenario overlays (the ground temperature map is the run's shared map);
- compact KPI panel (left) + a permission-criteria button coloured by the result
  (green = passed, red = failed); with a fixed-spread variable flow the outlet and inlet
  figures count the hours the pump runs, and a laminar flow in the borehole pipes is
  warned about in every flow mode;
- the period control (Zeitraum) next to the chart toolbar (on a row of its own when the
  chart column is narrower than :data:`_CTRL_WIDE` at the text size);
- a right-hand panel: the temperatures drawn (mean, borehole inlet and outlet), and the
  scenarios whose curves are compared.  Its tick boxes wrap their texts
  (:mod:`gui.widgets.wrap_check`) and its width follows the text size and its content
  (:meth:`ResultsDialog._right_max_w`), so nothing in it is cut (batch T3);
- a peak load on a joint run's coarse common step that is only approximate: a warning
  line under the system's key figures (``backend.services.peak_notes``);
- the ground temperature tab: the map with the depth of its horizontal section, and a
  depth and extent input that recomputes only the map (:class:`SoilMapControls`), in the
  map panel both results windows share (:class:`SoilMapPanel`, batch T2: the map centred
  and filling the tab, the available areas as outlines, a muted OpenStreetMap background
  behind the switch "Background map").

The KPI column scrolls on its own, and the chart column is as tall as the visible area, so
the charts are never cut at the bottom.  The charts are drawn by :mod:`gui.core.plots`
(the report draws the same plots).

Batch P1 (unit U13):

- the key figures are two-line blocks ("Key figures"): the name above, the value with its
  verdict chip ("✓ met" / "✗ not met" / "✗ not valid") and the limit as a grey suffix
  below; number and unit never break apart; warnings are amber chips (B-07a);
- every label of the fluid temperature checked against the limits names where the limits
  apply (``backend.models.fluid_reference.label``, ``metadata["limits"]
  ["fluid_reference"]``), with the outlet's values as a second line when that is not the
  BHE outlet; the limit lines of the charts name the point, and its curve is drawn on top
  (B-07b / OW-01);
- a value that is not a number is never "met" (V-26a, the backend's "invalid" entries);
- the load figures per direction (:mod:`gui.core.load_figures`,
  WF-06b), the free-cooling check when the run has it (V-23);
- the permit button says "met" / "not met" / "no limits" (WF-06c);
- the ground temperature map shows the temperature or its change ΔT (the user setting
  ``soil_map_quantity``, shared by both windows: :func:`set_map_quantity`; V-08), and the
  cursor text is one line with the value under the mouse (B-02);
- system names are the project's (:func:`gui.core.system_names.display_name`, V-18).
"""

from __future__ import annotations

import copy
import dataclasses
import html
import logging
from datetime import datetime, timezone
from typing import Optional

import numpy as np
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QCheckBox,
    QFrame,
    QRadioButton,
    QTabWidget,
    QWidget,
    QComboBox,
    QDoubleSpinBox,
    QScrollArea,
    QMessageBox,
    QLineEdit,
    QSizePolicy,
)
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QObject,
    QRectF,
    QSize,
    QThread,
    Qt,
    QTimer,
    QT_TRANSLATE_NOOP,
    Signal,
)
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPainter, QPen, QPixmap

from backend.models import fluid_reference
from backend.models.peaks import PeakLoads, month_name, peak_kind_text
from backend.services.optimization_service import violation_templates
from backend.services.peak_notes import peak_step_warning
from gui.core import basemap
from gui.core import load_figures
from gui.core import plots
from gui.core import project as project_mod
from gui.core import system_names
from gui.core.chart_toolbar import chart_toolbar
from gui.core.i18n import bind, retranslate_tree
from gui.core.layout import QT_MAX, available_width, clear_grid, layout_mode
from gui.style import C, apply_style, chart_pt, fit_px, scale_px
from gui.widgets.status_button import set_style_state, style_button
from gui.widgets.controls import make_vscroll
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.wrap_check import wrap_check
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets import run_notes_ui, run_source_ui
from gui.core import demand_model, gui_adapter, run_cache, system_colors, ui_utils

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.collections import EllipseCollection
from matplotlib.figure import Figure

_log = logging.getLogger(__name__)

# the colours of the scenarios compared in the fluid chart
_VERSION_COLORS = ["#1565C0", "#6A1B9A", "#EF6C00", "#00838F", "#AD1457", "#558B2F"]

# Viewport breakpoints: switch layout before columns start clipping.
_CHART_MIN_H = 220
# the chart column's width from which the period control and the chart tools share a row
# (at the default text; fit_px at the text size in use)
_CTRL_WIDE = 720
# the key figures' column (at the default text; fit_px at the text size in use, batch P1)
_LEFT_MIN_W = 200
_LEFT_MAX_W = 340
# beside the chart the key figures take at most this share of the page's width (between
# the two widths above), so a laptop screen keeps room for the chart and its map input
_LEFT_SHARE = 0.21
# the right panel beside the chart (at the default text; fit_px): its minimum and design
# width; it grows to its content (a long word, a German text) up to _RIGHT_GROW times the
# design width, plus its scroll bar (_right_max_w)
_RIGHT_MIN_W = 200
_RIGHT_MAX_W = 280
_RIGHT_GROW = 1.4
# the gap between "Select all" and "Clear selection" side by side
_SELECTION_GAP = 12


class _FitCanvas(FigureCanvas):
    """Matplotlib canvas that can shrink with its parent instead of locking 640px."""

    def sizeHint(self):
        """Prefer a small chart size so the dialog can shrink."""
        return QSize(120, 160)

    def minimumSizeHint(self):
        """Allow the chart canvas to shrink below the Matplotlib default."""
        return QSize(80, 120)


class _ChartViewport(QScrollArea):
    """Chart scroller that does not push a wide size-hint out into the dialog."""

    def minimumSizeHint(self):
        """Allow the chart scroller to shrink with the dialog."""
        return QSize(80, 160)

    def sizeHint(self):
        """Prefer a compact chart area."""
        return QSize(120, 200)


class _LineSample(QLabel):
    """The line style of a temperature in a chart of several systems ("———", "– – –",
    "·······"): as wide as the widest of ``samples`` in the label's font, so the texts
    after the samples start at one place and no sample is cut (also at a larger text)."""

    def __init__(self, text, samples, parent=None):
        super().__init__(text, parent)
        self._samples = tuple(samples) or (text,)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

    def sizeHint(self):  # noqa: N802 (Qt API)
        """The widest sample on one line."""
        hint = super().sizeHint()
        metrics = self.fontMetrics()
        margins = self.contentsMargins()
        width = (
            max(metrics.horizontalAdvance(sample) for sample in self._samples)
            + margins.left()
            + margins.right()
            + 2 * self.margin()
            + 2
        )
        return QSize(max(width, hint.width()), hint.height())

    def minimumSizeHint(self):  # noqa: N802 (Qt API)
        """Never narrower than the widest sample."""
        return self.sizeHint()


class FluidChoice(QWidget):
    """The temperatures a fluid temperature chart shows (mean, borehole inlet and outlet;
    the heat pump's outlet is the borehole inlet and its inlet the borehole outlet).
    ``changed`` follows every toggle.  Both results windows use it; the systems of a joint
    run drawn follow the window's :class:`SystemSwitch`.

    Each row is a tick box, the line sample of several systems and the text, which wraps
    (:func:`gui.widgets.wrap_check.wrap_check`; a click on it toggles the box), so a long
    text never sets the width of the panel.  ``_kind_checks`` holds the boxes.
    """

    changed = Signal()

    # key, label (shown translated), the line style in multi-system charts (plots.KIND_DASHES)
    _KINDS = (
        ("mean", QT_TRANSLATE_NOOP("FluidChoice", "Mean fluid temperature"), "———"),
        (
            "inlet",
            QT_TRANSLATE_NOOP("FluidChoice", "Borehole inlet (heat pump outlet)"),
            "– – –",
        ),
        (
            "outlet",
            QT_TRANSLATE_NOOP("FluidChoice", "Borehole outlet (heat pump inlet)"),
            "·······",
        ),
    )

    def __init__(self, parent=None, horizontal=False):
        super().__init__(parent)
        self.setObjectName("fluidChoice")
        outer = QHBoxLayout(self) if horizontal else QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12 if horizontal else 6)
        kinds_host = QWidget()
        kinds = QVBoxLayout(kinds_host)
        kinds.setContentsMargins(0, 0, 0, 0)
        kinds.setSpacing(2)
        kinds_title = QLabel()
        bind(self, kinds_title, "Temperatures")
        kinds_title.setObjectName("fieldLabel")
        kinds.addWidget(kinds_title)
        self._kind_checks = {}
        self._kind_dashes = {}
        self._kind_texts = {}
        for key, label, dash in self._KINDS:
            # box, sample, text (bind: the text follows the language, and with it the
            # box's accessible name)
            row, check, text = wrap_check(self, label)
            # the text at 13 px like the field labels around it (results.qss:
            # QCheckBox#fluidKindCheck; the wrapped text takes the box's font)
            check.setObjectName("fluidKindCheck")
            check.setChecked(True)
            check.toggled.connect(lambda *_: self.changed.emit())
            sample = _LineSample(dash, [d for _k, _l, d in self._KINDS])
            sample.setObjectName("hintLabel")
            row.layout().insertWidget(1, sample, 0, Qt.AlignmentFlag.AlignTop)
            # a row as tall as its text (batch P1, WF-06d: a row was 79 px for one line)
            row.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
            kinds.addWidget(row)
            self._kind_checks[key] = check
            self._kind_dashes[key] = sample
            self._kind_texts[key] = text
        kinds_host.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        outer.addWidget(kinds_host)
        # the space left goes below the rows (not between them)
        outer.addStretch()
        if not horizontal:
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.set_many(False)

    def kinds(self):
        """The ticked temperatures, in :data:`gui.core.plots.FLUID_KINDS` order."""
        return tuple(k for k in plots.FLUID_KINDS if self._kind_checks[k].isChecked())

    def set_many(self, many):
        """Several systems in one chart: the temperatures differ by line style (shown next
        to them), else by colour (their text in that colour)."""
        for key, text in self._kind_texts.items():
            sheet = "" if many else f"color: {plots.KIND_COLORS[key]};"
            if text.styleSheet() != sheet:  # every redraw asks: style only a change
                text.setStyleSheet(sheet)
            self._kind_dashes[key].setVisible(bool(many))


class _SelectionRow(QWidget):
    """"Select all" and "Clear selection" of the scenarios: side by side when both fit the
    row's width (with :data:`_SELECTION_GAP` between them), else one under the other.

    Its minimum width is that of the wider button, so the pair never sets the width of
    the right panel; it arranges itself whenever its width changes (:meth:`arrange`).
    """

    def __init__(self, buttons, parent=None):
        super().__init__(parent)
        self.setObjectName("selectionRow")
        self._buttons = list(buttons)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(_SELECTION_GAP)
        self._grid.setVerticalSpacing(4)
        self._side = None
        self.arrange()

    def side_by_side(self) -> bool:
        """The buttons are in one row."""
        return bool(self._side)

    def _fits(self, width) -> bool:
        need = sum(b.sizeHint().width() for b in self._buttons)
        return need + _SELECTION_GAP * (len(self._buttons) - 1) <= width

    def arrange(self) -> None:
        """Place the buttons for the width the row has now (before its first layout: side
        by side); their height follows the text size."""
        for button in self._buttons:
            button.setMinimumSize(0, fit_px(36))
        width = self.width() if self.testAttribute(Qt.WidgetAttribute.WA_Resized) else 0
        side = width <= 0 or self._fits(width)
        if side == self._side and self._grid.count():
            return
        self._side = side
        clear_grid(self._grid)
        for i, button in enumerate(self._buttons):
            if side:
                self._grid.addWidget(button, 0, i)
            else:
                self._grid.addWidget(button, i, 0)
            button.show()
        count = len(self._buttons)
        for column in range(count + 1):
            self._grid.setColumnStretch(column, 0)
        # what is left of the row's width stays empty on the right
        self._grid.setColumnStretch(count if side else 1, 1)

    def minimumSizeHint(self):  # noqa: N802 (Qt API)
        """As wide as the wider button (the buttons stack below that), as high as now."""
        hint = super().minimumSizeHint()
        width = max((b.minimumSizeHint().width() for b in self._buttons), default=0)
        return QSize(width, hint.height())

    def resizeEvent(self, event):  # noqa: N802 (Qt API)
        """Arrange the buttons for the new width."""
        super().resizeEvent(event)
        self.arrange()


def system_chip_pixmap(color, size=12) -> QPixmap:
    """A small square in a system's colour (a ``SystemColor``: filled with ``bar``,
    outlined in ``line``), like the colour chips of the project window."""
    app = QGuiApplication.instance()
    ratio = max(1.0, float(app.devicePixelRatio()) if app is not None else 1.0)
    pixmap = QPixmap(int(round(size * ratio)), int(round(size * ratio)))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(color.line), 1.0))
    painter.setBrush(QColor(color.bar))
    painter.drawRoundedRect(QRectF(0.5, 0.5, size - 1.0, size - 1.0), 3.0, 3.0)
    painter.end()
    return pixmap


# --------------------------------------------------------------------------- key figures
# (batch P1, unit U13: both results windows use these)

#: a verdict that is neither "met" nor "not met": the value is not a number (V-26a; the
#: backend's "invalid" violation entries)
INVALID = "invalid"
#: between a number and its unit, and inside a verdict chip: never broken apart
NBSP = "\u00a0"
_CONTEXT = "ResultsDialog"
_MONTH_HOURS = 730


def number_text(value, unit, digits=1, sign=False) -> str:
    """``value`` with ``unit`` ("9.6 °C" with a no-break space; "–" when it is not a
    number)."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return "–"
    if not np.isfinite(value):
        return "–"
    number = f"{value:+.{digits}f}" if sign else f"{value:.{digits}f}"
    return f"{number}{NBSP}{unit}" if unit else number


def pair_text(low, high, unit, digits=1) -> str:
    """"9.6 / 21.2 °C" (number and unit kept together; "–" for a value that is not a number)."""
    return f"{number_text(low, '', digits)} / {number_text(high, unit, digits)}"


def reference_of(limits) -> str:
    """Where the fluid limits of a result apply: ``limits["fluid_reference"]`` (its
    ``metadata["limits"]``; absent: the BHE outlet)."""
    if not isinstance(limits, dict):
        return fluid_reference.DEFAULT
    return fluid_reference.normalise(limits.get("fluid_reference"))


def _as_reference(result, ref):
    """``result`` whose checked temperature is the one at ``ref`` (the result itself when it
    was checked there; else a shallow copy with that reference)."""
    if getattr(result, "reference", fluid_reference.DEFAULT) == ref:
        return result
    try:
        return dataclasses.replace(result, fluid_reference=ref)
    except (TypeError, ValueError):  # not a SimulationResult: its own values
        return result


def _finite(value) -> Optional[float]:
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) else None


def fluid_extremes(result, ref=fluid_reference.DEFAULT) -> dict:
    """The key figures of the fluid temperature the limits apply to (``ref``) of a
    simulation ``result``.

    ``{"min", "max"}``: the design values (the series and every peak; NaN when not known);
    ``{"series_min", "series_max"}``: the series alone (the monthly mean loads);
    ``{"min_event", "max_event"}``: the peak a design value is reached at
    (``PeakResult.event``), None when the series reaches it; ``"peaks"``: the result has
    peak loads; ``{"outlet_min", "outlet_max"}``: the BHE outlet's design values (the
    second line when ``ref`` is not the outlet)."""
    ref = fluid_reference.normalise(ref)
    shown = _as_reference(result, ref)

    def value(name, fallback):
        try:
            return float(getattr(shown, name))
        except (AttributeError, TypeError, ValueError):
            try:
                return float(getattr(result, fallback))
            except (AttributeError, TypeError, ValueError):
                return float("nan")

    lo = value("min_checked_temperature", "min_mean_fluid_temperature")
    hi = value("max_checked_temperature", "max_mean_fluid_temperature")
    s_lo = value("min_checked_series", "min_outlet_series")
    s_hi = value("max_checked_series", "max_outlet_series")
    peaks = getattr(result, "peaks", None)
    has_peaks = peaks is not None and len(peaks) > 0
    out = {
        "min": lo,
        "max": hi,
        "series_min": s_lo,
        "series_max": s_hi,
        "min_event": None,
        "max_event": None,
        "peaks": has_peaks,
        "outlet_min": value("min_mean_fluid_temperature", "min_mean_fluid_temperature"),
        "outlet_max": value("max_mean_fluid_temperature", "max_mean_fluid_temperature"),
    }
    if has_peaks:
        try:
            values = np.asarray(peaks.checked(ref), dtype=float)
        except (AttributeError, TypeError, ValueError):
            values = np.asarray(getattr(peaks, "outlet", []), dtype=float)
        finite = np.isfinite(values)
        if finite.any():
            if np.isfinite(lo) and np.isfinite(s_lo) and lo < s_lo:
                k = int(np.flatnonzero(finite)[np.argmin(values[finite])])
                out["min_event"] = peaks.event(k)
            if np.isfinite(hi) and np.isfinite(s_hi) and hi > s_hi:
                k = int(np.flatnonzero(finite)[np.argmax(values[finite])])
                out["max_event"] = peaks.event(k)
    return out


def fluid_label(ref, kind, peaks=False) -> str:
    """The label of the checked fluid temperature (``fluid_reference.label``): ``kind``
    "min" / "max" / "plain"; ``peaks``: the value includes the peak loads."""
    return str(fluid_reference.label(ref, kind, peaks))


def fluid_range_label(ref, peaks=False) -> str:
    """"Fluid temperature at the BHE outlet (heat pump inlet): min. / max." (``peaks``:
    "… (incl. peak loads): min. / max.")."""
    text = QCoreApplication.translate("ResultsDialog", "%1: min. / max.")
    return text.replace("%1", fluid_label(ref, "plain", peaks))


def fluid_monthly_label(ref) -> str:
    """The label of the checked temperature's series without the peaks (with peak loads of a
    monthly table: the monthly mean loads)."""
    text = QCoreApplication.translate("ResultsDialog", "%1, monthly mean load: min. / max.")
    return text.replace("%1", fluid_label(ref, "plain"))


def outlet_line(low=None, high=None) -> str:
    """The second line of a key figure whose limits do not apply at the BHE outlet:
    "BHE outlet: 9.6 °C" (one value) or "BHE outlet: 9.6 / 21.2 °C"."""
    name = str(fluid_reference.short(fluid_reference.DEFAULT))
    if high is None:
        return f"{name}: {number_text(low, '°C')}"
    if low is None:
        return f"{name}: {number_text(high, '°C')}"
    return f"{name}: {pair_text(low, high, '°C')}"


def limit_note(ref) -> str:
    """The note after "T_min" / "T_max" of a chart's limit lines: " (BHE inlet)"."""
    return f" ({fluid_reference.short(ref)})"


def curve_order(ref) -> tuple:
    """The drawing order of the fluid curves: the one the limits refer to on top."""
    ref = fluid_reference.normalise(ref)
    return tuple(k for k in plots.FLUID_KINDS if k != ref) + (ref,)


def invalid_keys(meta) -> set:
    """The readings of a result that are not numbers (the backend's "invalid" violation
    entries, ``"key"``: "t_out_min", "t_out_max", "soil_dt")."""
    return {
        str(v.get("key"))
        for v in (meta or {}).get("violations") or []
        if isinstance(v, dict) and v.get("kind") == INVALID
    }


def nan_keys(extremes, limits) -> set:
    """The fluid readings of :func:`fluid_extremes` that are checked against a limit but are
    not numbers ("t_out_min", "t_out_max"; a result without the backend's "invalid"
    entries, e.g. stored before batch P1)."""
    keys = set()
    for kind, limit_key in (("min", "t_min"), ("max", "t_max")):
        if (limits or {}).get(limit_key) is not None and _finite(extremes.get(kind)) is None:
            keys.add(f"t_out_{kind}")
    return keys


def invalid_text(soil=False) -> str:
    """The text of an "invalid" entry (the backend's, in the app language)."""
    return str(violation_templates()["invalid_soil" if soil else "invalid"])


def verdict_chip(ok) -> str:
    """The verdict of a key figure as rich text: "✓ met" (green), "✗ not met" (red),
    "✗ not valid" (red, :data:`INVALID`); "" when it is not checked.  The words stay
    together (no-break spaces)."""
    if ok is None:
        return ""
    if ok is INVALID or ok == INVALID:
        word = QCoreApplication.translate("ResultsDialog", "not valid")
        text, color, fill = "✗ " + word, C["danger-dark"], C["danger-bg"]
    elif ok:
        word = QCoreApplication.translate("ResultsDialog", "met")
        text, color, fill = "✓ " + word, C["ok-text"], C["ok-fill"]
    else:
        word = QCoreApplication.translate("ResultsDialog", "not met")
        text, color, fill = "✗ " + word, C["danger-dark"], C["danger-bg"]
    text = html.escape(text).replace(" ", NBSP)
    return (
        f"<span style='color:{color}; background-color:{fill}; font-weight:600'>"
        f"{NBSP}{text}{NBSP}</span>"
    )


def limit_suffix(value, unit, digits=1) -> str:
    """"limit -3.0 °C" (the limit after a key figure; "" without a limit)."""
    if _finite(value) is None:
        return ""
    text = QCoreApplication.translate("ResultsDialog", "limit %1")
    return text.replace("%1", number_text(value, unit, digits)).replace(" ", NBSP)


def _share_percent(value) -> Optional[float]:
    """A share as a percentage: a fraction 0..1 (``share_covered`` as the backend stores it)
    times 100; a value above 1 is taken as a percentage already."""
    value = _finite(value)
    if value is None:
        return None
    return value * 100.0 if value <= 1.0 else value


def free_cooling_figure(meta, current_limit=None) -> Optional[dict]:
    """The free-cooling check of a result (``metadata["free_cooling"]``, V-23): ``{"name",
    "value", "plain", "share", "warn", "tip", "note"}``; None when the run did not check it.
    ``value`` is rich text, ``plain`` the same as plain text, ``share`` the share alone
    ("16 %").  ``current_limit``: the free-cooling temperature the demand has now [°C]; when
    it differs from the one the run checked, ``note`` says so ("" otherwise)."""
    info = (meta or {}).get("free_cooling")
    if not isinstance(info, dict):
        return None
    share = _share_percent(info.get("share_covered"))
    limit = _finite(info.get("limit_c"))
    entered = _finite(info.get("share_entered"))
    hours = _finite(info.get("hours_above"))
    value = QCoreApplication.translate(
        "ResultsDialog", "%1 of the cooling energy covered (limit %2, estimate)"
    )
    value = html.escape(value)
    value = value.replace(
        "%1",
        f"<span style='font-weight:700'>{html.escape(number_text(share, '%', 0))}</span>",
    ).replace("%2", html.escape(number_text(limit, "°C")))
    warn = bool(
        (info.get("mode") == "passive" and hours)
        or (entered is not None and share is not None and share < entered - 1e-9)
    )
    tips = []
    if hours is not None:
        text = QCoreApplication.translate(
            "ResultsDialog",
            "Hours with building cooling and the fluid from the boreholes warmer than the "
            "limit: %1 h",
        )
        tips.append(text.replace("%1", f"{hours:.0f}"))
    warmest = _finite(info.get("max_outlet_in_cooling"))
    if warmest is not None:
        text = QCoreApplication.translate(
            "ResultsDialog", "Warmest fluid from the boreholes while cooling: %1"
        )
        tips.append(text.replace("%1", number_text(warmest, "°C")))
    if entered is not None:
        text = QCoreApplication.translate("ResultsDialog", "Free-cooling share entered: %1")
        tips.append(text.replace("%1", number_text(entered, "%", 0)))
    tips.append(
        QCoreApplication.translate(
            "ResultsDialog",
            "An estimate from one simulation: the ground load is not changed by the check.",
        )
    )
    note = ""
    current = _finite(current_limit)
    if current is not None and limit is not None and abs(current - limit) > 1e-9:
        note = (
            QCoreApplication.translate(
                "ResultsDialog", "Checked with %1; calculate again to check with %2."
            )
            .replace("%1", number_text(limit, "°C"))
            .replace("%2", number_text(current, "°C"))
        )
    plain = QCoreApplication.translate(
        "ResultsDialog", "%1 of the cooling energy covered (limit %2, estimate)"
    )
    plain = plain.replace("%1", number_text(share, "%", 0)).replace("%2", number_text(limit, "°C"))
    return {
        "name": QCoreApplication.translate("ResultsDialog", "Free cooling"),
        "value": value,
        "plain": plain,
        "share": number_text(share, "%", 0),
        "warn": warn,
        "tip": "\n".join(tips),
        "note": note,
    }


def current_free_cooling_limit(host, index) -> Optional[float]:
    """The free-cooling temperature system ``index``'s demand has now in the project window
    ``host`` [°C] (None: not known, or no free cooling checked)."""
    try:
        panel = getattr(host, f"array{int(index)}", None) if index is not None else None
    except (TypeError, ValueError):
        return None
    states = getattr(panel, "array_states", None)
    if not isinstance(states, dict):
        return None
    demand = states.get("demand") or {}
    if demand.get(demand_model.COOLING_MODE_KEY) not in gui_adapter.FREE_COOLING_CHECK_MODES:
        return None
    return _finite(demand.get("limit_temperature"))


def plant_load_figures(run, host, index, states, sim=None, opt=None):
    """The :class:`gui.core.load_figures.LoadFigures` of system ``index`` (its inputs
    ``states``, its results ``sim`` / ``opt``): the first year of its ground load read as the
    run read it, with the peak loads of a monthly table, and its drilled length; None when
    not known."""
    if not states:
        return None
    try:
        from backend.models.timestep import drop_leap_day, guess_resolution  # pylint: disable=import-outside-toplevel
        from gui.core.report_builder import profile_size, profile_years  # pylint: disable=import-outside-toplevel

        def years_of(n_values=None):
            timeline = run_cache.plant_years(run, index)
            if timeline is None and host is not None and hasattr(host, "plant_years"):
                try:
                    timeline = host.plant_years(index)
                except Exception:  # pylint: disable=broad-except
                    timeline = None
            if n_values is None:
                n_values = profile_size(states)
            return profile_years(timeline, sim, opt, n_values)

        # read as the run read it (732 values of a 2-year run: 2 leap years of daily
        # values, also the month blocks of monthly COP / EER); a profile kept only as a
        # file (an older project) gives its length once it is read
        years = years_of()
        # pylint: disable-next=protected-access
        raw, _ = gui_adapter._imported_demand(states, years)
        if profile_size(states) is None:
            fitted = years_of(raw.size)
            if fitted != years:
                years = fitted
                # pylint: disable-next=protected-access
                raw, _ = gui_adapter._imported_demand(states, years)
        demand, _ = drop_leap_day(raw, years)
        # 8760 hourly, 365 daily or 12 monthly values per year: each the mean power
        found = guess_resolution(demand.size, years)
        hours = 1 if found is None else int(found[0])
        year = demand[: 8760 // hours] if demand.size >= 8760 // hours else demand
        peaks = _first_year_peaks(year, states, demand) if hours == _MONTH_HOURS else None
        if opt is not None:
            n, length = len(np.asarray(opt.optimal_positions).reshape(-1, 2)), opt.optimal_length
        elif sim is not None:
            n, length = len(np.asarray(sim.positions).reshape(-1, 2)), sim.length
        else:
            n, length = 0, None
        return load_figures.figures(
            year, hours, peaks=peaks, drilled_m=load_figures.drilled_length(n, length)
        )
    except Exception:  # pylint: disable=broad-except  # a display: no figures, no failure
        _log.debug("the load figures of system %s could not be read", index, exc_info=True)
        return None


def _first_year_peaks(year, states, demand):
    """The peak loads of the plant's monthly table in the first year of the run load
    ``demand`` (``gui_adapter.plant_peaks``); None without peaks or with peaks that break a
    rule of the monthly table (the run refuses them)."""
    try:
        peaks, _notes = gui_adapter.plant_peaks(states, demand, "")
    except ValueError:
        return None
    if peaks is None:
        return None
    return PeakLoads(**{f.name: getattr(peaks, f.name)[: len(year)]
                        for f in dataclasses.fields(peaks)})


def load_rows(figures) -> list:
    """``[(name, value, tip)]`` of the load figures (WF-06b): extraction / injection
    energy and their peaks; [] without figures."""
    if figures is None:
        return []
    rows = [
        (
            QCoreApplication.translate("ResultsDialog", "Extraction / injection"),
            pair_text(figures.extraction_mwh, figures.injection_mwh, "MWh/a"),
            QCoreApplication.translate(
                "ResultsDialog",
                "Heat taken from the ground / put into the ground in the first year.",
            ),
        ),
        (
            QCoreApplication.translate("ResultsDialog", "Peak extraction / injection"),
            pair_text(figures.peak_extraction_kw, figures.peak_injection_kw, "kW"),
            QCoreApplication.translate(
                "ResultsDialog",
                "The largest ground load of each direction (with the peak loads of the "
                "monthly table).",
            ),
        ),
    ]
    # no values per drilled metre (batch P3, 6.1: the owner does not want them)
    return rows


def project_of(widget):
    """The project dict of the window ``widget`` is in (None: not known)."""
    return system_colors.project_of(widget)


def shown_name(project, index, fallback="") -> str:
    """System ``index``'s name as the project shows it (V-18: its own name, else "BHE system
    n"); ``fallback`` without a project or an index."""
    if isinstance(project, dict) and index is not None:
        try:
            return system_names.display_name(project, int(index))
        except (TypeError, ValueError):
            pass
    return str(fallback or "")


def year_end(t_end) -> float:
    """The end of the last simulation year for a month axis: ``t_end`` [years] rounded to
    the whole year when it is that year's last step (a series of hourly or daily values
    that starts at 0 ends one step before the whole year); else ``t_end`` itself."""
    whole = float(round(float(t_end)))
    return whole if abs(float(t_end) - whole) < 0.01 else float(t_end)


def last_year(t_end) -> int:
    """The number of the year a chart's last year is on the time axis (the year that ends
    at :func:`year_end`; a timeline that starts later counts from the project's year 0, as
    the axis): 29.0 … 30.0 is year 30 (batch P3, V-09)."""
    return max(1, int(np.ceil(year_end(t_end) - 1e-6)))


def fluid_coord(x, y) -> str:
    """The cursor text of a fluid temperature chart (one line, B-02)."""
    return f"t = {x:.2f} a   T = {y:.1f} °C"


# --------------------------------------------------------------------------- map quantity
#: the user setting of what the ground temperature maps show (both results windows)
QUANTITY_KEY = "soil_map_quantity"
_QUANTITY_NOTIFIER = None


class _QuantityNotifier(QObject):
    """``changed(quantity)``: the map quantity was chosen (in any window)."""

    changed = Signal(str)


def quantity_notifier() -> QObject:
    """The object whose ``changed(str)`` tells every open map the quantity chosen."""
    global _QUANTITY_NOTIFIER  # pylint: disable=global-statement  # one per process
    if _QUANTITY_NOTIFIER is None:
        _QUANTITY_NOTIFIER = _QuantityNotifier()
    return _QUANTITY_NOTIFIER


def map_quantity() -> str:
    """What the ground temperature maps show: :data:`gui.core.plots.TEMPERATURE` (default)
    or :data:`gui.core.plots.CHANGE` (the setting ``soil_map_quantity``)."""
    try:
        from gui.core import settings  # pylint: disable=import-outside-toplevel

        value = settings.get(QUANTITY_KEY, plots.TEMPERATURE)
    except Exception:  # pylint: disable=broad-except  # no settings store: the default
        return plots.TEMPERATURE
    return value if value in plots.MAP_QUANTITIES else plots.TEMPERATURE


def set_map_quantity(quantity) -> None:
    """Save the map quantity for this user and tell every open map."""
    quantity = quantity if quantity in plots.MAP_QUANTITIES else plots.TEMPERATURE
    try:
        from gui.core import settings  # pylint: disable=import-outside-toplevel

        settings.save({QUANTITY_KEY: quantity})
    except Exception:  # pylint: disable=broad-except  # it still applies for this session
        _log.warning("the map quantity could not be saved", exc_info=True)
    quantity_notifier().changed.emit(quantity)


class SystemSwitch(QWidget):
    """What a results window shows of a joint run: all its BHE systems together, or one
    of them.  One framed row of exclusive buttons ("All systems", then each system with
    its colour chip; a long name is shortened, the full name in the tooltip) that wraps
    onto more rows when the window is narrow.  Hidden for a run of one system.

    ``changed(index)`` follows a click: None for all systems, else the system's number.
    Both results windows use it.
    """

    changed = Signal(object)

    _NAME_PX = 160  # a longer system name is shortened (at text size 100)
    _FRAME = 6  # the frame's border and margins around the buttons, both sides together

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("systemSwitchRow")
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._label = QLabel()
        bind(self, self._label, "Show")
        self._label.setObjectName("fieldLabel")
        row.addWidget(self._label, 0, Qt.AlignmentFlag.AlignVCenter)
        self._frame = QFrame()
        self._frame.setObjectName("systemSwitch")
        self._grid = QGridLayout(self._frame)
        self._grid.setContentsMargins(2, 2, 2, 2)
        self._grid.setSpacing(2)
        row.addWidget(self._frame, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch(1)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._group.idClicked.connect(self._on_clicked)
        self._buttons = []  # [(index or None, button)] in the order shown
        self._columns = 0
        self._current = None
        self.hide()

    def set_systems(self, systems, current=None):
        """``systems``: ``[(index, name, SystemColor)]`` of the run shown (fewer than two:
        the switch is hidden).  ``current``: the system shown (None, or one not in the
        list: all systems).  No ``changed`` signal."""
        for _index, button in self._buttons:
            self._group.removeButton(button)
            self._grid.removeWidget(button)
            button.hide()
            button.deleteLater()
        self._buttons = []
        self._columns = 0
        if len(systems) < 2:
            self._current = None
            self.hide()
            return
        every = self._add_button(None)
        bind(self, every, "All systems")
        for index, name, color in systems:
            button = self._add_button(int(index))
            name = str(name)
            button.ensurePolished()  # the font of the stylesheet, for the shortened name
            button.setText(
                button.fontMetrics().elidedText(
                    name, Qt.TextElideMode.ElideRight, scale_px(self._NAME_PX)
                )
            )
            button.setToolTip(name)
            button.setIconSize(QSize(12, 12))
            button.setIcon(QIcon(system_chip_pixmap(color)))
        known = {int(index) for index, _name, _color in systems}
        self._current = int(current) if current is not None and int(current) in known else None
        self._check_current()
        self.show()
        self._arrange(self.width())
        self.updateGeometry()

    def _add_button(self, index):
        button = QPushButton()
        button.setObjectName("systemSegment")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._group.addButton(button, 0 if index is None else index)
        # one row until _arrange knows the width
        self._grid.addWidget(button, 0, len(self._buttons))
        self._buttons.append((index, button))
        return button

    def set_colors(self, colors):
        """``{index: SystemColor}``: a system colour changed in the project window."""
        for index, button in self._buttons:
            if index is not None and index in colors:
                button.setIcon(QIcon(system_chip_pixmap(colors[index])))

    def current(self):
        """The system shown: its number, None for all systems (and for a single system)."""
        return self._current

    def set_current(self, index):
        """Show ``index`` (None: all systems) without a ``changed`` signal."""
        known = {i for i, _button in self._buttons if i is not None}
        self._current = index if index in known else None
        self._check_current()

    def _check_current(self):
        button = self._group.button(0 if self._current is None else int(self._current))
        if button is not None:
            button.setChecked(True)

    def _on_clicked(self, button_id):
        index = None if button_id == 0 else int(button_id)
        if index == self._current:
            return
        self._current = index
        self.changed.emit(index)

    # ------------------------------------------------------------- wrapping
    def _lead(self):
        """The width before the buttons: the label, the spacing and the frame."""
        return self._label.sizeHint().width() + self.layout().spacing() + self._FRAME

    def _grid_width(self, columns):
        """The width of the buttons laid out in ``columns`` columns."""
        hints = [button.sizeHint().width() for _index, button in self._buttons]
        widths = [max(hints[j::columns]) for j in range(columns)]
        return sum(widths) + self._grid.spacing() * (columns - 1)

    def _arrange(self, width):
        """Lay the buttons out in as many columns as fit ``width``."""
        if not self._buttons:
            return
        columns = len(self._buttons)
        while columns > 1 and self._lead() + self._grid_width(columns) > width:
            columns -= 1
        if columns == self._columns:
            return
        self._columns = columns
        for _index, button in self._buttons:
            self._grid.removeWidget(button)
        for n, (_index, button) in enumerate(self._buttons):
            self._grid.addWidget(button, n // columns, n % columns)
        self.updateGeometry()

    def sizeHint(self):
        """All buttons in one row (the height of the rows they are in now)."""
        hint = super().sizeHint()
        if self._buttons:
            hint.setWidth(self._lead() + self._grid_width(len(self._buttons)))
        return hint

    def minimumSizeHint(self):
        """One button per row: the switch never makes the window wider."""
        hint = super().minimumSizeHint()
        if self._buttons:
            hint.setWidth(self._lead() + self._grid_width(1))
        return hint

    def resizeEvent(self, event):
        """Wrap the buttons to the new width."""
        super().resizeEvent(event)
        self._arrange(event.size().width())


# --------------------------------------------------------------------------- map again
_KELVIN = 273.15


def _input_states(inputs, index):
    """Plant ``index``'s states as its run read them: its inputs with the shared subsurface
    (as the project window gives them to a run); None when the inputs do not have it."""
    states = ((inputs or {}).get("arrays") or {}).get(str(index))
    if not isinstance(states, dict):
        return None
    states = dict(states)
    shared = project_mod.shared_subsurface(inputs)
    if shared:
        states["subsurface"] = project_mod.plant_subsurface(shared, states.get("subsurface"))
    return states


def _input_timeline(inputs, index):
    """``(start, years, operate, plants)`` of plant ``index`` on the run's timeline, by the
    rules of the project window (``_array_years`` / ``_timeline_period``): the active
    plants' timeline boxes; a plant's run reaches the latest end year."""
    plants = []
    arrays = (inputs or {}).get("arrays") or {}
    for key, (start_text, end_text) in project_mod.timeline(inputs).items():
        options = (arrays.get(key) or {}).get("options") or {}
        if not options.get("aktiv", key == "1"):
            continue
        try:
            start, end = int(start_text or 0), int(end_text or 0)
            operate = max(1, end - start)
        except ValueError:
            start, operate = 0, 50
        plants.append(
            {"index": int(key), "start": start, "end": start + operate, "operate": operate}
        )
    mine = next((p for p in plants if p["index"] == int(index)), None)
    if mine is None:
        raise ValueError(
            QCoreApplication.translate(
                "SoilMapControls", "The system is not active in the inputs of this run."
            )
        )
    total = max(mine["operate"], max(p["end"] for p in plants) - mine["start"])
    return mine["start"], total, mine["operate"], plants


def _inputs_not_matching():
    return ValueError(
        QCoreApplication.translate(
            "SoilMapControls",
            "The map cannot be recomputed: the inputs kept with this run do not match its "
            "results.",
        )
    )


def recompute_soil_map(run, plant_index, depth, pad, mesh):
    """The ground temperature map of the run shown, again, at the depth ``depth`` [m] over
    the region with the buffer ``pad`` [m] on a ``mesh`` [m] grid (display only: the run is
    not changed); a :class:`backend.models.results.SoilField`.

    Only the map is calculated: the model of the run's final state is built again from the
    inputs kept with the run (``run["inputs"]``) and the result's positions and lengths, and
    the ground is evaluated on the map's grid (no fluid temperatures); the undisturbed
    ground at ``depth`` follows the layers (``optigeos_v2.ground_profile``).  A joint run
    gives the shared map of all its systems
    (``multi_system_service.joint_soil_map``).  Raises ValueError with a message for the
    window.
    """
    inputs = (run or {}).get("inputs")
    if not inputs:
        raise ValueError(
            QCoreApplication.translate(
                "SoilMapControls",
                "The map cannot be recomputed: the inputs of this run are not known.",
            )
        )
    if not depth or depth <= 0 or pad < 0 or not mesh or mesh <= 0:
        raise ValueError(
            QCoreApplication.translate(
                "SoilMapControls", "The depth and the mesh size must be positive."
            )
        )
    if run.get("plants"):
        return _joint_map(run, inputs, float(depth), float(pad), float(mesh))
    return _single_map(run, inputs, plant_index, float(depth), float(pad), float(mesh))


def _single_map(run, inputs, plant_index, depth, pad, mesh):
    """:func:`recompute_soil_map` of one plant's simulation (or an optimization's final layout)."""
    from backend.adapters import params_builder
    from backend.services import simulation_service
    from backend.services.optimization_service import final_simulation_config
    from optigeos_v2.ground_profile import ground_temperature

    sim, opt = run.get("sim"), run.get("opt")
    if sim is None:
        raise ValueError(
            QCoreApplication.translate("SoilMapControls", "The run has no simulation to map.")
        )
    index = run.get("array_index") or plant_index or 1
    states = _input_states(inputs, index)
    if states is None:
        raise _inputs_not_matching()
    start, years, operate, plants = _input_timeline(inputs, index)
    if opt is not None:
        opt_cfg, _notes = gui_adapter.build_optimization_config_for_array(
            index, states, years=operate
        )
        cfg = final_simulation_config(opt_cfg, float(sim.length), sim.positions)
    else:
        cfg, _notes = gui_adapter.build_simulation_config_for_array(
            index,
            states,
            years=years,
            start=start,
            operate_years=operate,
            plant_years=plants,
            name=str(run.get("array_name") or ""),
        )
    # batch P2: a result made with v over the whole length (before groundwater acted only in
    # the aquifer layers) is not drawn again with v_eff
    if _used_whole_velocity(
        [getattr(sim, "metadata", None)], [(cfg.metadata or {}).get("soil_average")]
    ):
        raise _inputs_not_matching()
    flat = params_builder.flatten_parameters(cfg.parameters)
    demand = cfg.build_full_demand()
    time_sec = cfg.build_time_seconds(len(demand))
    positions = np.asarray(sim.positions, dtype=float).reshape(-1, 2)
    length = float(sim.length)
    if len(time_sec) != len(sim.time_years) or abs(float(flat["length"]) - length) > 1e-6:
        raise _inputs_not_matching()
    if cfg.model == "uniform" and abs(depth - length / 2.0) > 1e-6:
        raise ValueError(
            QCoreApplication.translate(
                "SoilMapControls",
                "The uniform model shows the ground at half the borehole length only "
                "(%1 m).",
            ).replace("%1", f"{length / 2.0:g}")
        )
    flat["number_of_boreholes"] = int(len(positions))
    solver, _resistances = simulation_service.build_solver(
        flat, positions, demand, cfg.bhe_type, cfg.model, t_max=float(time_sec[-1])
    )
    region = simulation_service.map_region(positions, [cfg.map_area], pad)
    # the run's kind of map (batch P2): rings around the boreholes and a grid between them
    inner = np.full(len(positions), simulation_service.map_inner_radius(flat))
    points = simulation_service.map_points(region, positions, inner, mesh, cfg.max_map_points)
    kwargs = {} if cfg.model == "uniform" else {"z_eval": depth}
    raw = solver.calculate_soil_temperature_on_meshgrid(
        points.xy,
        length,
        positions,
        time_sec,
        t_eval_idx=-1,
        n_rad_bins=simulation_service.MAP_RADIAL_BINS,
        **kwargs,
    )
    values = np.asarray(getattr(raw, "magnitude", raw), dtype=float).ravel() - _KELVIN
    t_surface = float(flat["soil_temperature_boundary"]) - _KELVIN
    gradient = float(flat["geothermal_gradient"])
    depth_model = {
        "length": length,
        "z": depth,
        "geo_gradient": gradient,
        "t_surface": t_surface,
        "t_eval_seconds": float(time_sec[-1]),
    }
    profile = flat.get("geothermal_profile")
    if profile is not None:
        # the ground temperature of the layers (rows [bottom m, gradient K/m]), as the run's map
        depth_model["geothermal_profile"] = [[float(b), float(g)] for b, g in profile]
    return simulation_service.soil_field_of(
        points,
        values,
        positions=positions,
        # the undisturbed ground at the map's depth (it follows the layers when the soil
        # section has a geothermal_profile; else T0 + gradient * depth)
        t_soil_base=float(ground_temperature(t_surface, gradient, profile, depth)),
        depth_model=depth_model,
    )


def _joint_map(run, inputs, depth, pad, mesh):
    """:func:`recompute_soil_map` of a joint run: the shared map of all its systems, as the
    run made it (``multi_system_service.joint_soil_map``: a simulation at its lengths; an
    optimization with its final state, each system's soil down to its own final length)."""
    from backend.models import timestep
    from backend.services import multi_system_service as joint

    entries = sorted((run.get("plants") or {}).items())
    plants = []
    for index, entry in entries:
        states = _input_states(inputs, index)
        if states is None or entry.get("sim") is None:
            raise _inputs_not_matching()
        start, _years, operate, _all = _input_timeline(inputs, index)
        plants.append(
            {
                "index": int(index),
                "name": str(entry.get("array_name") or entry.get("name") or index),
                "states": states,
                "start": start,
                "operate": operate,
                "role": "opt" if entry.get("opt") is not None else "sim",
            }
        )
    cfg, _notes = gui_adapter.build_multi_system_config(plants)
    cfg = copy.copy(cfg)
    cfg.plot_pad, cfg.plot_coarsity = pad, mesh
    by_index = dict(entries)
    sims = [by_index[s.index]["sim"] for s in cfg.systems]
    positions = [np.asarray(sim.positions, dtype=float).reshape(-1, 2) for sim in sims]
    lengths = [float(sim.length) for sim in sims]
    # the joint run's time axis (multi_system_service._Setup: its years on the common step)
    steps = int(cfg.years) * timestep.steps_per_year(int(cfg.step_hours))
    if any(steps != len(sim.time_years) for sim in sims):
        raise _inputs_not_matching()
    optimized = any(p["role"] == "opt" for p in plants)
    # batch P2: a result made with v over the whole length is not drawn again with the joint
    # run's v_eff (the velocity of the state the map shows)
    depths = joint.final_soil_depths(cfg, lengths) if optimized else joint.run_soil_depths(cfg)
    v_joint = joint.joint_groundwater_velocity(cfg, depths)
    if v_joint is not None and _used_whole_velocity(
        [getattr(sim, "metadata", None) for sim in sims],
        [{"gw_velocity": (cfg.soil_profile or {}).get("velocity"), "gw_effective": v_joint}],
    ):
        raise _inputs_not_matching()
    return joint.joint_soil_map(cfg, positions, lengths, depth, optimized=optimized)


def _used_whole_velocity(stored_metas, rebuilt_averages) -> bool:
    """The stored result used v over the whole borehole length (no ``soil_average`` of its
    ``stored_metas`` has ``gw_effective``: made before batch P2) while the rebuilt inputs
    (``rebuilt_averages``, records with ``gw_velocity`` / ``gw_effective``) would use v_eff
    other than v: the map would not be the run's (batch P2, decision 6)."""
    for meta in stored_metas or []:
        average = (meta or {}).get("soil_average") if isinstance(meta, dict) else None
        if isinstance(average, dict) and "gw_effective" in average:
            return False
    for average in rebuilt_averages or []:
        if not isinstance(average, dict) or "gw_effective" not in average:
            continue
        try:
            if float(average["gw_effective"]) != float(average["gw_velocity"]):
                return True
        except (TypeError, ValueError):
            continue
    return False


class _MapWorker(QThread):
    """:func:`recompute_soil_map` in the background: ``done(field)`` or ``failed(text)``."""

    done = Signal(object)
    failed = Signal(str)

    # what a calculation can raise for a request it cannot do (shown, not raised further)
    _ERRORS = (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        ArithmeticError,
        MemoryError,
        RuntimeError,
        OSError,
    )

    def __init__(self, job, parent=None):
        super().__init__(parent)
        self._job = job

    def run(self):
        """Calculate the map (in the worker thread)."""
        try:
            field = recompute_soil_map(**self._job)
        except self._ERRORS as exc:
            _log.warning("the ground temperature map could not be recomputed", exc_info=True)
            self.failed.emit(str(exc) or type(exc).__name__)
            return
        self.done.emit(field)


class SoilMapControls(QWidget):
    """The depth and extent of the ground temperature map shown, and a button that
    recomputes only the map for the run shown (:func:`recompute_soil_map`, in the
    background; the run and its stored map are not changed).

    ``fieldReady(field)``: the recomputed map; ``resetRequested()``: show the run's own
    map again.
    """

    fieldReady = Signal(object)
    resetRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("soilMapControls")
        self._run = None
        self._plant = None
        self._worker = None
        self._got_result = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)

        def spin(low, high, step, decimals=1):
            box = QDoubleSpinBox()
            box.setRange(low, high)
            box.setSingleStep(step)
            box.setDecimals(decimals)
            box.setSuffix(" m")
            box.setMaximumWidth(96)
            return box

        self._lbl_depth = QLabel()
        bind(self, self._lbl_depth, "Section depth z")
        self.sp_depth = spin(0.5, 1000.0, 5.0)
        self._lbl_pad = QLabel()
        bind(self, self._lbl_pad, "Buffer")
        self.sp_pad = spin(0.0, 1000.0, 5.0, 0)
        self._lbl_mesh = QLabel()
        bind(self, self._lbl_mesh, "Mesh")
        self.sp_mesh = spin(0.5, 100.0, 0.5)
        for label, box in (
            (self._lbl_depth, self.sp_depth),
            (self._lbl_pad, self.sp_pad),
            (self._lbl_mesh, self.sp_mesh),
        ):
            label.setObjectName("fieldLabel")
            row.addWidget(label)
            row.addWidget(box)
        self.btn_recompute = QPushButton()
        bind(self, self.btn_recompute, "Recompute map")
        self.btn_recompute.setObjectName("mapButton")
        self.btn_recompute.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_recompute.clicked.connect(self._recompute)
        self.btn_reset = QPushButton()
        bind(self, self.btn_reset, "Map of the run")
        self.btn_reset.setObjectName("mapButton")
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.clicked.connect(self._reset)
        self.btn_reset.hide()
        row.addWidget(self.btn_recompute)
        row.addWidget(self.btn_reset)
        row.addStretch()
        outer.addLayout(row)
        self.lbl_status = QLabel()
        self.lbl_status.setObjectName("hintLabel")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.hide()
        outer.addWidget(self.lbl_status)

    def set_target(self, run, plant, field, states=None, overridden=False):
        """The run and plant whose map is shown, and the map (its depth fills the depth
        box; the buffer and mesh boxes take the run's map settings from ``states``)."""
        self._run, self._plant = run, plant
        depth = plots.soil_map_depth(field) if field is not None else None
        if depth is not None:
            self.sp_depth.setValue(depth)
        if not overridden:
            role = "opt" if run_cache.has_opt(run) else "sim"
            _on, coarsity, pad = gui_adapter.soil_map_setting(states, role)
            self.sp_pad.setValue(float(pad))
            self.sp_mesh.setValue(float(coarsity))
        self.btn_reset.setVisible(bool(overridden))
        known = bool((run or {}).get("inputs")) and run_cache.has_results(run)
        busy = self._worker is not None
        self.btn_recompute.setEnabled(known and not busy)
        self.btn_recompute.setToolTip(
            ""
            if known
            else self.tr("Only for a run whose inputs are known (a calculation of this session "
                         "or a saved scenario).")
        )

    def busy(self) -> bool:
        """A map is being recomputed."""
        return self._worker is not None

    def _status(self, text, error=False):
        self.lbl_status.setText(text)
        self.lbl_status.setStyleSheet("color: #C62828;" if error else "")
        self.lbl_status.setVisible(bool(text))

    def _recompute(self):
        if self._worker is not None or self._run is None:
            return
        job = {
            "run": self._run,
            "plant_index": self._plant,
            "depth": self.sp_depth.value(),
            "pad": self.sp_pad.value(),
            "mesh": self.sp_mesh.value(),
        }
        self._got_result = False
        self._worker = _MapWorker(job, self)
        self._worker.done.connect(self._on_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._on_finished)
        self.btn_recompute.setEnabled(False)
        self._status(self.tr("Recomputing the map…"))
        self._worker.start()

    def _on_done(self, field):
        self._got_result = True
        depth = plots.soil_map_depth(field)
        self._status(
            self.tr(
                "Map recomputed at z = %1 m (display only: the run and its saved map are not "
                "changed)."
            ).replace("%1", f"{depth:g}" if depth is not None else "?")
        )
        self.btn_reset.show()
        self.fieldReady.emit(field)

    def _on_failed(self, text):
        self._got_result = True
        self._status(text, error=True)

    def _on_finished(self):
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.deleteLater()
        if not self._got_result:
            self._status(self.tr("The map could not be recomputed."), error=True)
        self.btn_recompute.setEnabled(bool((self._run or {}).get("inputs")))

    def _reset(self):
        self.btn_reset.hide()
        self._status("")
        self.resetRequested.emit()

    def wait_done(self, msecs=60000):
        """Wait for a running recompute (the window closes); True when none runs."""
        worker = self._worker
        return worker is None or worker.wait(msecs)


@dataclasses.dataclass
class SoilMapContent:
    """What a :class:`SoilMapPanel` shows.

    ``field``: the ``SoilField`` (None: none, a centred note); ``georef``: the run frame
    (``metadata["georef"]`` of the run's results; None: an older result, placed around
    the project location); ``areas``: :class:`gui.core.plots.MapArea` s
    (:meth:`SoilMapPanel.make_areas`); ``pilots``: the pilot flags over the map's
    boreholes; ``own``: a mask of the boreholes of the system shown (a joint run: the
    others pale); ``names``: the boreholes' names for the picker; ``run``, ``plant``,
    ``states``, ``recomputed``: the target of the map input
    (:meth:`SoilMapControls.set_target`).
    """

    field: object
    georef: Optional[dict]
    areas: list
    pilots: object = None
    own: object = None
    names: Optional[list] = None
    run: Optional[dict] = None
    plant: Optional[int] = None
    states: Optional[dict] = None
    recomputed: bool = False


class SoilMapPanel(QWidget):
    """The ground temperature map of both results windows (batch T2): the chart toolbar
    with the switch "Background map" at its right end, the map input
    (:class:`SoilMapControls`, its signals forwarded) and the map.

    The map (:func:`gui.core.plots.draw_soil_map`) is centred and fills the canvas
    (:func:`gui.core.plots.fit_map_view`, again 150 ms after a resize while the view is
    the drawn one; a zoomed view keeps its centre and scale), with the available areas as
    outlines.  With the switch on, the heat map lies over a muted OpenStreetMap map
    (:mod:`gui.core.basemap`): drawn at once from the disk cache, else after the tiles
    arrive, with a note while it loads or when it is missing; 300 ms after the view was
    moved or zoomed the map of the new view is loaded (the old one stays meanwhile).  The
    switch is the user setting ``basemap.SETTING_KEY``: a change in one window redraws
    every open map.  The panel owns every text of the map (context "SoilMapPanel"), so
    both windows read the same.
    """

    fieldReady = Signal(object)
    resetRequested = Signal()

    _RESIZE_MS = 150
    _NAVIGATE_MS = 300

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("soilMapPanel")
        self._content = None
        self._ax = None
        self._contours = None
        self._background = basemap.background_on()
        # the last background drawn and the frame it belongs to (kept while it fits)
        self._image = None
        self._image_georef = None
        self._home_view = None  # the view as drawn (fit_map_view)
        self._requested = None  # the view whose background was asked for last
        self._layout_px = None  # the axes box (px) the view was set for
        self._request_due = False  # a background to ask for once the map is visible
        self._quiet = False  # the panel sets the view itself (no new background)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        self.figure = Figure(figsize=(5.0, 3.2), dpi=100)
        self.canvas = _FitCanvas(self.figure)
        self.canvas.setMinimumSize(0, 0)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        # the cursor text (x, y and the map's value) on a line of its own under the toolbar
        # row: inside the toolbar it fell into the "››" overflow on narrower windows (S077)
        self.lbl_cursor = QLabel()
        self.lbl_cursor.setObjectName("soilMapCursor")
        self.lbl_cursor.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lbl_cursor.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.lbl_cursor.setMinimumHeight(self.lbl_cursor.fontMetrics().height())
        self.toolbar = chart_toolbar(self.canvas, self, message_label=self.lbl_cursor)
        # a click on a borehole highlights it (gui.core.plots.BoreholePicker)
        self.picker = plots.BoreholePicker(self.canvas, self.toolbar)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        top.addWidget(self.toolbar, 1)
        # what the map shows: the temperature or its change ΔT (batch P1, V-08; the user
        # setting soil_map_quantity, shared by both windows)
        self._quantity = map_quantity()
        self.cmb_quantity = QComboBox()
        self.cmb_quantity.setObjectName("soilMapQuantity")
        self.cmb_quantity.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cmb_quantity.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self._fill_quantity_combo()
        self.cmb_quantity.currentIndexChanged.connect(self._on_quantity_chosen)
        top.addWidget(self.cmb_quantity, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addSpacing(6)
        self.chk_background = QCheckBox()
        self.chk_background.setObjectName("backgroundMapCheck")
        bind(self, self.chk_background, "Background map")
        self.chk_background.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chk_background.setChecked(self._background)
        self.chk_background.toggled.connect(self._on_toggled)
        top.addWidget(self.chk_background, 0, Qt.AlignmentFlag.AlignVCenter)
        self.tip_background = InfoTip(lambda: self.tr("Show an OpenStreetMap map under the ground temperature map. Map tiles are downloaded when needed and kept on this computer, so maps seen before also show without an internet connection."))
        top.addWidget(self.tip_background, 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(top)
        outer.addWidget(self.lbl_cursor)

        # another depth or extent: only the map is calculated again (display only)
        self.controls = SoilMapControls()
        self.controls.fieldReady.connect(self.fieldReady)
        self.controls.resetRequested.connect(self.resetRequested)
        outer.addWidget(self.controls)

        frame = QFrame()
        frame.setObjectName("soilMapFrame")
        frame.setStyleSheet("QFrame#soilMapFrame { border: 1px solid #CBD5E1; background: #FFFFFF; }")
        frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        frame.setMinimumHeight(120)
        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(1, 1, 1, 1)
        frame_layout.addWidget(self.canvas)
        outer.addWidget(frame, 1)

        self.loader = basemap.BasemapLoader(self)
        self.loader.ready.connect(self._on_basemap)
        basemap.notifier().changed.connect(self._on_background_changed)
        quantity_notifier().changed.connect(self._on_quantity_changed)
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.setInterval(self._RESIZE_MS)
        self._resize_timer.timeout.connect(self._on_layout_changed)
        self._navigate_timer = QTimer(self)
        self._navigate_timer.setSingleShot(True)
        self._navigate_timer.setInterval(self._NAVIGATE_MS)
        self._navigate_timer.timeout.connect(self._on_navigated)
        self.canvas.mpl_connect("resize_event", lambda _event: self._resize_timer.start())

    # ------------------------------------------------------------------ content
    def content(self):
        """The :class:`SoilMapContent` shown (None: none yet)."""
        return self._content

    def background_shown(self) -> bool:
        """The switch "Background map" is on in this panel."""
        return self._background

    def area_label(self, name=None) -> str:
        """The legend entry of an available area: "Available area" (one system) or
        "<name>: available area" (a system of a joint run)."""
        if name is None:
            return self.tr("Available area")
        return self.tr("%1: available area").replace("%1", str(name))

    def make_areas(self, georef, systems) -> list:
        """:class:`gui.core.plots.MapArea` s in the frame ``georef``: ``systems`` is a list
        of ``(states, color, name, faded)`` (``name`` None: the one system of the map);
        a system without an available area (or inputs) is left out."""
        areas = []
        for states, color, name, faded in systems or []:
            if not states:
                continue
            try:
                rings = basemap.area_rings_in_frame(states, georef)
            except Exception:  # an area that cannot be placed: the map without it
                _log.warning("the available area could not be placed on the map", exc_info=True)
                continue
            if rings:
                areas.append(plots.MapArea(rings, color, self.area_label(name), bool(faded)))
        return areas

    def set_content(self, content: SoilMapContent) -> None:
        """Show ``content``: the map input takes its target, the map is drawn now and its
        background is requested (once the map is visible)."""
        previous = self._content
        self._content = content
        if previous is not None and previous.georef != content.georef:
            self._image = self._image_georef = None
        self.controls.set_target(
            content.run, content.plant, content.field, content.states, content.recomputed
        )
        self.redraw()

    # ------------------------------------------------------------------ quantity
    def _fill_quantity_combo(self):
        """The choices "Temperature [°C]" / "Change ΔT [K]" in the language shown."""
        combo = self.cmb_quantity
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(self.tr("Temperature [°C]"), plots.TEMPERATURE)
        combo.addItem(self.tr("Change ΔT [K]"), plots.CHANGE)
        combo.setCurrentIndex(max(0, combo.findData(self._quantity)))
        combo.setToolTip(
            self.tr(
                "Show the ground temperature, or its change ΔT from the undisturbed ground at "
                "the depth of the map."
            )
        )
        combo.blockSignals(False)

    def quantity(self) -> str:
        """What the map shows (:data:`gui.core.plots.TEMPERATURE` or ``CHANGE``; the setting)."""
        return self._quantity

    def _shown_quantity(self, field) -> str:
        """The quantity drawn for ``field``: the change only when the undisturbed ground at
        the map's depth is known (``t_soil_base``), else the temperature."""
        known = _finite(getattr(field, "t_soil_base", None)) is not None
        if self._quantity == plots.CHANGE and known:
            return plots.CHANGE
        return plots.TEMPERATURE

    def _on_quantity_chosen(self, _index):
        """The combo was set here: save the choice, every open map follows."""
        quantity = self.cmb_quantity.currentData()
        if quantity in plots.MAP_QUANTITIES:
            set_map_quantity(quantity)

    def _on_quantity_changed(self, quantity):
        """The quantity changed (here or in another window): draw the map again, the view
        kept."""
        quantity = quantity if quantity in plots.MAP_QUANTITIES else plots.TEMPERATURE
        if self.cmb_quantity.currentData() != quantity:
            self.cmb_quantity.blockSignals(True)
            self.cmb_quantity.setCurrentIndex(max(0, self.cmb_quantity.findData(quantity)))
            self.cmb_quantity.blockSignals(False)
        if quantity == self._quantity:
            return
        self._quantity = quantity
        if self._content is not None:
            self.redraw(keep_view=True)

    # ------------------------------------------------------------------ drawing
    def _attribution(self, image=None) -> str:
        """The source note of the background map (OpenStreetMap)."""
        del image  # one background map: OpenStreetMap
        return self.tr("© OpenStreetMap contributors")

    def _texts(self, image=None):
        return {
            "temperature": self.tr("Temperature [°C]"),
            "boreholes": self.tr("Boreholes"),
            "pilots": self.tr("Pilot boreholes"),
            "attribution": self._attribution(image),
            "basemap_note": self.tr("Loading the background map…"),
        }

    def _title(self, field, quantity=plots.TEMPERATURE):
        depth = plots.soil_map_depth(field)
        if quantity == plots.CHANGE:
            if depth is None:
                return self.tr("Ground temperature change ΔT [K]")
            return self.tr("Ground temperature change ΔT [K], section at z = %1 m").replace(
                "%1", f"{depth:g}"
            )
        if depth is None:
            return self.tr("Ground temperature [°C]")
        return self.tr("Ground temperature [°C], section at z = %1 m").replace("%1", f"{depth:g}")

    @staticmethod
    def _value_text(value, quantity) -> str:
        """The map value under the cursor or at a borehole: "T = 12.34 °C" / "ΔT = +0.84 K"."""
        if quantity == plots.CHANGE:
            return f"ΔT = {value:+.2f} K"
        return f"T = {value:.2f} °C"

    def _format_coord(self, field, quantity):
        """The cursor text over the map (one line; batch P1, B-02): "x = … m   y = … m" and
        the map's value there (none outside the map)."""

        def text(x, y):
            line = f"x = {x:.1f} m   y = {y:.1f} m"
            value = plots.map_value_at(field, x, y, quantity=quantity)
            if value is None:
                return line
            return f"{line}   {self._value_text(value, quantity)}"

        return text

    def redraw(self, keep_view=False) -> None:
        """Draw the map again (another content, language or switch); ``keep_view``: a
        moved or zoomed view stays as it is."""
        kept = None
        if keep_view and self._ax is not None and self._home_view is not None and not self._at_home():
            kept = (*self._ax.get_xlim(), *self._ax.get_ylim())
        self.loader.cancel()
        self._navigate_timer.stop()
        self._requested = None
        self._home_view = None
        self._contours = None
        self.figure.clear()
        ax = self.figure.add_subplot(111)
        self._ax = ax
        content = self._content
        field = getattr(content, "field", None)
        if field is None:
            ax.text(
                0.5,
                0.5,
                self.tr("No ground temperature field"),
                ha="center",
                va="center",
                transform=ax.transAxes,
                fontsize=chart_pt(10),
                color="#64748B",
            )
            ax.axis("off")
            self.picker.attach(ax, np.zeros((0, 2)))
            self._layout_px = None
            self.canvas.draw_idle()
            return
        on = self._background
        image = None
        if on and self._image is not None and self._image_georef == content.georef:
            image = self._image  # placed correctly in this frame; the new view follows
        positions = np.asarray(field.positions, dtype=float).reshape(-1, 2)
        pilots = np.asarray(content.pilots if content.pilots is not None else [], dtype=bool)
        # the change ΔT only where the undisturbed ground is known (else the temperature)
        quantity = self._shown_quantity(field)
        index = self.cmb_quantity.findData(plots.CHANGE)
        known = _finite(getattr(field, "t_soil_base", None)) is not None
        item = self.cmb_quantity.model().item(index) if index >= 0 else None
        if item is not None:
            item.setEnabled(known)
        self._quiet = True
        try:
            self._contours = plots.draw_soil_map(
                self.figure,
                ax,
                field,
                texts=self._texts(image),
                pilots=pilots if pilots.shape == (len(positions),) else None,
                title=self._title(field, quantity),
                areas=list(content.areas or []),
                overlay=on,
                basemap=image,
                quantity=quantity,
                cbar_label=self.tr("ΔT [K]") if quantity == plots.CHANGE else None,
            )
            own = np.asarray(content.own if content.own is not None else [], dtype=bool)
            if own.shape == (len(positions),):
                # one system of a joint run shown: the other systems' boreholes pale
                self._pale_boreholes(ax, positions, own)

            def describe(i):
                value = plots.map_value_at(field, *positions[i], quantity=quantity)
                if value is None:
                    return ""
                if quantity == plots.CHANGE:
                    return f"ΔT = {value:+.2f} K"
                return f"{value:.2f} °C"

            self.picker.attach(ax, positions, content.names, describe)
            # the toolbar's cursor text: one line with the map's value (B-02)
            ax.format_coord = self._format_coord(field, quantity)
            self.figure.tight_layout()
            self._home_view = plots.fit_map_view(ax, field)
        finally:
            self._quiet = False
        self._layout_px = (ax.bbox.width, ax.bbox.height)
        ax.callbacks.connect("xlim_changed", self._on_limits)
        ax.callbacks.connect("ylim_changed", self._on_limits)
        self.toolbar.update()  # Reset view goes back to this drawing
        if kept is not None:
            # the view history starts at the whole map as drawn (Reset view, Back), the
            # kept view is its current entry
            self.toolbar.push_current()
            self._quiet = True
            try:
                ax.set_xlim(kept[0], kept[1], auto=False)
                ax.set_ylim(kept[2], kept[3], auto=False)
            finally:
                self._quiet = False
            self.toolbar.push_current()
        self.canvas.draw_idle()
        if on:
            self._request_background()

    @staticmethod
    def _pale_boreholes(ax, positions, mask):
        """Pale the boreholes outside ``mask`` (the other systems of a joint run)."""
        others = positions[~mask]
        if not len(others):
            return
        size = plots.borehole_diameter(positions)
        n = len(others)
        ax.add_collection(
            EllipseCollection(
                np.full(n, size),
                np.full(n, size),
                np.zeros(n),
                units="xy",
                offsets=others,
                offset_transform=ax.transData,
                facecolors="#FFFFFF",
                edgecolors="none",
                alpha=0.6,
                zorder=5,
            )
        )

    def _view(self):
        ax = self._ax
        return (*ax.get_xlim(), *ax.get_ylim())

    @staticmethod
    def _same_view(a, b, loose=False) -> bool:
        """``a`` and ``b`` (``(x0, x1, y0, y1)``) are the same view; ``loose``: also when
        only Matplotlib's equal aspect changed one of them (the same centre and width, or
        the same centre and height: a resize before the view is fitted again)."""
        if a is None or b is None:
            return False
        a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
        tol = 1e-6 * max(abs(a[1] - a[0]), abs(a[3] - a[2]), 1e-9)
        if np.all(np.abs(a - b) <= tol):
            return True
        if not loose:
            return False
        centre = abs((a[0] + a[1]) - (b[0] + b[1])) <= 2 * tol and abs(
            (a[2] + a[3]) - (b[2] + b[3])
        ) <= 2 * tol
        width = abs((a[1] - a[0]) - (b[1] - b[0])) <= 2 * tol
        height = abs((a[3] - a[2]) - (b[3] - b[2])) <= 2 * tol
        return bool(centre and (width or height))

    def _at_home(self) -> bool:
        """The view is the one drawn (not moved or zoomed by the user)."""
        return self._ax is not None and self._same_view(self._view(), self._home_view, loose=True)

    # ------------------------------------------------------------------ background
    def _request_background(self, view=None):
        """Ask for the background of ``view`` (default: the view shown); once the map is
        visible (a hidden tab asks when it is shown)."""
        content = self._content
        if not self._background or self._ax is None or getattr(content, "field", None) is None:
            return
        if not self.canvas.isVisible():
            self._request_due = True
            return
        self._request_due = False
        if view is None:
            view = self._view()
        self._requested = tuple(float(v) for v in view)
        self.loader.request(self._requested, content.georef, max(1.0, self._ax.bbox.width), 1.0)

    def _on_basemap(self, image):
        """A background arrived (None: none available)."""
        ax, content = self._ax, self._content
        if ax is None or getattr(content, "field", None) is None or not self._background:
            return
        if image is None:
            if not plots.has_basemap(ax):
                plots.set_basemap_note(ax, self.tr("Background map not available (no internet connection?)"))
                self.canvas.draw_idle()
            return
        self._image, self._image_georef = image, content.georef
        plots.clear_basemap(ax)
        # the source of the tiles in the corner (an own background layer: its note)
        plots.draw_basemap(ax, image, self._attribution(image))
        if not image.complete:
            plots.set_basemap_note(ax, self.tr("Background map incomplete (no internet connection?)"), beside_attribution=True)
        self.canvas.draw_idle()

    def _on_toggled(self, checked):
        """The switch was clicked here: save it, every open map follows."""
        basemap.set_background_on(bool(checked))

    def _on_background_changed(self, on):
        """The switch changed (here or in another window)."""
        on = bool(on)
        if self.chk_background.isChecked() != on:
            self.chk_background.blockSignals(True)
            self.chk_background.setChecked(on)
            self.chk_background.blockSignals(False)
        if on == self._background:
            return
        self._background = on
        if not on:
            self.loader.cancel()
        if self._content is not None:
            self.redraw(keep_view=True)

    # ------------------------------------------------------------------ view changes
    def _on_limits(self, _ax):
        """The view moved (toolbar, wheel): the background of the new view follows."""
        if not self._quiet and self._background:
            self._navigate_timer.start()

    def _on_navigated(self):
        ax = self._ax
        if ax is None or not ax.get_visible():
            return
        self._quiet = True
        try:
            ax.apply_aspect()
        finally:
            self._quiet = False
        view = self._view()
        # Matplotlib's equal aspect alone (a resize): the layout timer fits the view again
        if not self._same_view(view, self._requested, loose=True):
            self._request_background(view)

    def _on_layout_changed(self):
        """The canvas changed size (or the panel was shown): the layout again; the drawn
        view is fitted again, a moved or zoomed one keeps its centre and scale."""
        ax, content = self._ax, self._content
        field = getattr(content, "field", None)
        if ax is None or field is None or ax not in self.figure.axes:
            return
        at_home = self._at_home()
        before = self._layout_px
        x0, x1, y0, y1 = self._view()
        self._quiet = True
        try:
            self.figure.tight_layout()
            if at_home or not before or before[0] < 1:
                self._home_view = plots.fit_map_view(ax, field)
                self.toolbar.update()
            else:
                metres_per_px = (x1 - x0) / before[0]
                cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
                half_w = metres_per_px * ax.bbox.width / 2.0
                half_h = metres_per_px * ax.bbox.height / 2.0
                ax.set_xlim(cx - half_w, cx + half_w, auto=False)
                ax.set_ylim(cy - half_h, cy + half_h, auto=False)
        finally:
            self._quiet = False
        self._layout_px = (ax.bbox.width, ax.bbox.height)
        self.canvas.draw_idle()
        if self._background and (self._request_due or not self._same_view(self._view(), self._requested)):
            self._request_background()

    def showEvent(self, event):
        """Shown (its tab opened): the layout for the size it has, then its background."""
        super().showEvent(event)
        self._resize_timer.start()

    def changeEvent(self, event):
        """Another language: the switch and the map input (the windows draw the map
        again); also while the panel is not in a window."""
        if event.type() == QEvent.Type.LanguageChange:
            retranslate_tree(self)
            if getattr(self, "cmb_quantity", None) is not None:
                self._fill_quantity_combo()
        super().changeEvent(event)

    def wait_done(self, msecs=60000) -> bool:
        """The window closes: no more background requests; wait for a map being
        recomputed (True when none runs)."""
        self.loader.cancel()
        self._resize_timer.stop()
        self._navigate_timer.stop()
        return self.controls.wait_done(msecs)


def can_save_results(host, run) -> bool:
    """True when ``run`` has results and ``host`` (the project window) holds a project."""
    return isinstance(getattr(host, "project", None), dict) and run_cache.has_results(run)


def save_results(widget, host, run):
    """The Save button of both results windows: ask whether to save ``run`` as a new
    scenario or over a saved one, and save it in ``host``'s project.

    ``widget``: the results window that asks.  Returns the version saved, or None.
    """
    if not can_save_results(host, run):
        return None
    dialog = SaveResultsDialog(widget, host, run)
    dialog.exec()
    return dialog.saved


class SaveResultsDialog(QDialog):
    """How to save the results shown: as a new scenario, or over a saved one.

    Either way the version keeps the results with the inputs they were calculated
    with (``run["inputs"]``; not known: the current inputs), as
    ``ProjectWindow.save_run_as_version`` stores them.  Overwriting keeps the
    version's id, name and baseline mark and replaces its inputs and results.
    """

    def __init__(self, parent, host, run):
        super().__init__(parent)
        self.setObjectName("saveResultsDialog")
        bind(self, self, "Save results", how="window")
        apply_style(self, "results.qss")
        self._host = host
        self._run = run
        self.saved = None  # the version saved (None: nothing saved)
        versions = list(host.project.get("versions") or [])
        number = int(host.project.get("_version_counter", 0)) + 1
        self._default_name = self.tr("Scenario %1").replace("%1", str(number))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        intro = QLabel()
        bind(self, intro, "Save the results shown with the inputs they were calculated with.")
        intro.setWordWrap(True)
        layout.addWidget(intro)

        self.rad_new = QRadioButton()
        self.rad_new.setObjectName("hpRadio")
        bind(self, self.rad_new, "As a new scenario")
        self.inp_name = QLineEdit(self._default_name)
        self.inp_name.setObjectName("versionName")
        self.rad_overwrite = QRadioButton()
        self.rad_overwrite.setObjectName("hpRadio")
        bind(self, self.rad_overwrite, "Overwrite a saved scenario")
        self.cmb_version = QComboBox()
        self.cmb_version.setObjectName("versionSelect")
        for version in versions:
            self.cmb_version.addItem(
                str(version.get("name") or version.get("id") or "?"), version.get("id")
            )
        current = self.cmb_version.findData(_current_version_id(versions, run))
        self.cmb_version.setCurrentIndex(max(0, current))
        note = QLabel()
        bind(
            self,
            note,
            "Its inputs and results are replaced by those of the calculation shown; "
            "its name stays.",
        )
        note.setObjectName("hintLabel")
        note.setWordWrap(True)
        self._overwrite_note = note

        group = QButtonGroup(self)
        group.addButton(self.rad_new)
        group.addButton(self.rad_overwrite)
        self.rad_new.setChecked(True)
        self.rad_overwrite.setEnabled(bool(versions))
        if not versions:
            self.rad_overwrite.setToolTip(self.tr("No scenario saved yet."))
        group.buttonToggled.connect(lambda *_: self._sync())

        layout.addWidget(self.rad_new)
        layout.addWidget(self.inp_name)
        layout.addWidget(self.rad_overwrite)
        layout.addWidget(self.cmb_version)
        layout.addWidget(note)
        layout.addStretch()
        add_dialog_footer(layout, self.reject, self._save)
        self._sync()
        # at least 420 px wide from the first show; centred over the app window and inside
        # the screen once shown
        self.setMinimumWidth(420)
        ui_utils.setup_popup(self, min_w=420, min_h=0)

    def _sync(self):
        """Only the choice that is ticked can be edited."""
        new = self.rad_new.isChecked()
        self.inp_name.setEnabled(new)
        self.cmb_version.setEnabled(not new)
        self._overwrite_note.setEnabled(not new)

    def _save(self):
        """Save the results as chosen; the dialog closes when they were saved."""
        if self.rad_new.isChecked():
            version = self._store(self.inp_name.text().strip() or self._default_name, None)
        else:
            vid = self.cmb_version.currentData()
            if vid is None:
                return
            version = self._store(None, vid)
        if version is None:
            return
        self.saved = version
        name = version.get("name") or version.get("id") or ""
        if self.rad_new.isChecked():
            text = self.tr(
                "%1 was saved with the inputs and results of the calculation shown."
            ).replace("%1", name)
        else:
            text = self.tr(
                "%1 was overwritten with the inputs and results of the calculation shown."
            ).replace("%1", name)
        pending = getattr(self._host, "final_layout_pending_note", None)
        note = pending(self._run, name) if callable(pending) else None
        if note:
            text += "\n\n" + note
        self.accept()
        QMessageBox.information(self.parentWidget(), self.tr("Scenario saved"), text)

    def _store(self, name, vid):
        """Store the run as the new version ``name`` (``vid`` None) or over the version
        ``vid``; the version, or None after a message when it could not be stored."""
        host, run = self._host, self._run
        collect = getattr(host, "_collect_project", None)
        project = collect() if callable(collect) else None
        if not isinstance(project, dict):
            project = host.project
        try:
            record = run_cache.encode_run(run)
            summary = run_cache.summary(run)
        # the results' encoders (numpy, the record format) raise many kinds: all are shown
        except Exception as exc:  # pylint: disable=broad-exception-caught
            _log.exception("the results of the run could not be stored")
            QMessageBox.warning(
                self,
                self.tr("Scenarios"),
                self.tr("The results could not be saved:\n%1").replace("%1", str(exc)),
            )
            return None
        inputs = run.get("inputs")
        # the inputs the run was calculated with (not known: the current ones)
        snapshot = {"meta": project.get("meta", {}), **inputs} if inputs else None
        if vid is None:
            version = project_mod.save_version(
                project, name=name, summary=summary, run=record, snapshot=snapshot
            )
        else:
            version = project_mod.get_version(project, vid)
            if version is None:
                return None
            version["snapshot"] = (
                copy.deepcopy(snapshot)
                if snapshot is not None
                else project_mod.snapshot_of(project)
            )
            version["summary"] = summary
            version["result"] = None  # curves of older versions: the run replaces them
            version["run"] = record
            version["updated_utc"] = datetime.now(timezone.utc).isoformat()
        refresh = getattr(host, "_refresh_scenario_views", None)
        if callable(refresh):
            refresh(self.parentWidget())
        return version


def _current_version_id(versions, run):
    """The version to offer for overwriting: the one ``run`` was loaded from, else one
    that keeps ``run``, else the last saved (None: no versions)."""
    ids = [version.get("id") for version in versions]
    source = (run or {}).get("source") or {}
    if source.get("version_id") in ids:
        return source["version_id"]
    run_id = (run or {}).get("run_id")
    for version in reversed(versions):
        if run_id and (version.get("run") or {}).get("run_id") == run_id:
            return version.get("id")
    return ids[-1] if ids else None


class ResultsDialog(QDialog):
    def __init__(self, parent=None, array_name=None, run=None):
        super().__init__(parent)
        self._array_name = array_name or ""
        # the name of the run (a joint run: its systems), in the title when all are shown
        self._run_name = self._array_name
        self.setObjectName("resultsDialog")
        self.resize(1500, 820)
        apply_style(self, "results.qss")

        self._result = None
        self._pilots = None
        self._limits = None
        self._entries = []  # several plants of one joint run (set_results)
        # the system shown (the switch of a joint run; None: all systems of a joint run,
        # or the run's own result)
        self._shown_index = None
        self._notes = None  # set-up and run notes of the run shown (set_notes)
        # the project window's cache of the run shown (gui.core.run_cache; None: unknown)
        self._run = run
        # the project window (its project keeps the scenarios)
        self._project_window = (
            parent if isinstance(getattr(parent, "project", None), dict) else None
        )
        # the system's name as the project shows it (batch P1, V-18; a run's job name
        # stays "BHE system n")
        index = (run or {}).get("array_index")
        if index is not None and not (run or {}).get("plants"):
            self._array_name = shown_name(self._project(), index, self._array_name)
            self._run_name = self._array_name
        self._version_checks = []  # list of (version_id, QCheckBox)
        self._version_rows = []  # list of (version_id, row widget, search text)
        self._version_curves = {}  # (version id, plant) -> (stored run, its curves)
        # maps recomputed at another depth or extent (display only): (run id, plant) -> field
        self._map_overrides = {}
        # the load figures of each system shown (the profile is read once)
        self._load_cache = {}
        self._permit_state = "idle"

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(12)
        self._setup_header(main)

        self.content_scroll = make_vscroll()

        self.content_container = QWidget()
        self.content_container.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Preferred,
        )
        self.content_grid = QGridLayout(self.content_container)
        self.content_grid.setContentsMargins(0, 0, 0, 0)
        self.content_grid.setHorizontalSpacing(16)
        self.content_grid.setVerticalSpacing(16)

        self._setup_left(self.content_grid)
        self._setup_center(self.content_grid)
        self._setup_right(self.content_grid)

        self.content_scroll.setWidget(self.content_container)
        main.addWidget(self.content_scroll, 1)

        # Footer intentionally unchanged.
        self._setup_footer(main)

        self._responsive_mode = None
        self._ctrl_mode = None
        self._layout_ready = False

        ui_utils.setup_dialog(self, scrollable=False, min_w=480, min_h=560)
        self._update_responsive_layout()
        self.retranslateUi()

    def _setup_header(self, parent_layout):
        self.btn_back = add_back_row(parent_layout, self.reject)
        _, self._page_title, self._page_subtitle, self.btn_details = add_title_details_row(
            parent_layout,
            "",
            subtitle="",
            on_details=self.open_project_details,
            margins=(0, 4, 0, 4),
            heading_name="pageHeading",
            translucent=True,
            wrap=True,
        )
        # a joint run: all its systems or one of them (hidden for one system)
        self.system_switch = SystemSwitch()
        self.system_switch.changed.connect(self._on_system_switched)
        parent_layout.addWidget(self.system_switch)

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _param_label(self, key):
        if key == "mean":
            return self.tr("Mean fluid temperature")
        if key == "inlet":
            return self.tr("Borehole inlet")
        return self.tr("Borehole outlet")

    def _fill_period_combo(self):
        index = self.cb_zeitraum.currentIndex() if self.cb_zeitraum.count() else 0
        self.cb_zeitraum.blockSignals(True)
        self.cb_zeitraum.clear()
        self.cb_zeitraum.addItem(self.tr("Entire period"))
        self.cb_zeitraum.addItem(self.tr("Last simulation year"))
        self.cb_zeitraum.addItem(self.tr("Defined period"))
        self.cb_zeitraum.setCurrentIndex(index if index >= 0 else 0)
        self.cb_zeitraum.blockSignals(False)

    def _apply_title(self):
        """The window title, with the name of what is shown (a system, or the run's)."""
        name = self._array_name
        title = self.tr("OptiGeoS - Simulation results")
        if name:
            title = self.tr("OptiGeoS - Simulation results (%1)").replace("%1", name)
        self.setWindowTitle(title)

    def retranslateUi(self):
        """Update the simulation-results title and labels."""
        self._apply_title()
        if getattr(self, "btn_save", None) is not None:
            self.btn_save.setToolTip(
                self.tr(
                    "Save the results shown as a scenario: "
                    "a new one, or over a saved one."
                )
            )
        if getattr(self, "btn_notes", None) is not None:
            run_notes_ui.update_notes_button(self.btn_notes, self._notes)
        if getattr(self, "_page_title", None) is not None:
            self._page_title.setText(self.tr("Simulation results"))
        if getattr(self, "_page_subtitle", None) is not None:
            self._page_subtitle.setText(
                self.tr("Key figures, curves, and saved scenarios.")
            )
        if getattr(self, "_lbl_period", None) is not None:
            self._lbl_period.setText(self.tr("Period:"))
            self._lbl_from.setText(self.tr("from"))
            self._lbl_to.setText(self.tr("to"))
        if getattr(self, "cb_zeitraum", None) is not None:
            self._fill_period_combo()
        if getattr(self, "tabs", None) is not None and self.tabs.count() >= 2:
            self.tabs.setTabText(0, self.tr("Fluid temperature"))
            self.tabs.setTabText(1, self.tr("Ground temperature"))
        if getattr(self, "ax", None) is not None:
            self.redraw()
        if getattr(self, "fig_soil", None) is not None:
            self._draw_soil()
        if getattr(self, "_kpi_box", None) is not None:
            self._render_kpis()  # the key figures and their verdicts in the new language
        if getattr(self, "btn_permit", None) is not None:
            self._run_permission_test()  # its text and tooltip in the new language
        self._update_source()
        self._fit_permit_label()
        if getattr(self, "_responsive_mode", None) is not None:
            # the texts of another language need other widths (the right panel, the period
            # choice): once the new texts have their sizes
            QTimer.singleShot(0, self, self._relayout)

    def _update_source(self):
        """The line that names the run shown (and whether the inputs changed since)."""
        label = getattr(self, "_lbl_source", None)
        if label is None:
            return
        changed = False
        pw = self._project_window
        if pw is not None and hasattr(pw, "inputs_changed"):
            try:
                changed = bool(pw.inputs_changed(self._run))
            except Exception:
                changed = False
        text = run_source_ui.run_source_text(self._run, changed)
        label.setText(text)
        label.setVisible(bool(text))

    def _setup_left(self, parent_layout):
        col = QVBoxLayout()
        col.setAlignment(Qt.AlignmentFlag.AlignTop)
        col.setSpacing(10)
        title = QLabel()
        # (the page title says "Simulation results" already; batch P1, B-07a)
        bind(self, title, "Key figures")
        title.setObjectName("sectionTitle")
        title.setWordWrap(True)
        col.addWidget(title)
        self._lbl_source = QLabel()
        self._lbl_source.setObjectName("hintLabel")
        self._lbl_source.setTextFormat(Qt.TextFormat.PlainText)  # version names are user text
        self._lbl_source.setWordWrap(True)
        self._lbl_source.hide()
        col.addWidget(self._lbl_source)

        # the key figures of what the switch of a joint run shows (all systems, or one)
        self._kpi_box = QVBoxLayout()
        col.addLayout(self._kpi_box)
        self._render_kpis()
        # set-up notes, then run notes in a small window
        self.btn_notes = run_notes_ui.make_notes_button(lambda: self._notes)
        col.addWidget(self.btn_notes)

        col.addStretch()
        # its text says the verdict: met / not met / no limits (batch P1, WF-06c;
        # _permit_text, _fit_permit_label)
        self.btn_permit = QPushButton(self._permit_text())
        style_button(self.btn_permit, "permitButton")
        self.btn_permit.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_permit.setMinimumHeight(60)
        set_style_state(self.btn_permit, "state", "idle")
        self.btn_permit.clicked.connect(self._run_permission_test)
        col.addWidget(self.btn_permit)

        holder = QWidget()
        holder.setLayout(col)
        holder.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Expanding,
        )
        self._left_holder = holder
        # the key figures scroll on their own: a long column (warnings, several systems)
        # no longer makes the row, and with it the chart, taller than the window
        scroll = make_vscroll()
        scroll.setObjectName("kpiScroll")
        scroll.setWidget(holder)
        scroll.setMinimumWidth(fit_px(_LEFT_MIN_W))
        scroll.setMaximumWidth(fit_px(_LEFT_MAX_W))
        scroll.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Expanding,
        )
        self.left_panel = scroll

    def _setup_center(self, parent_layout):
        self.tabs = QTabWidget()
        self.tabs.setObjectName("resultsTabs")
        self.tabs.setUsesScrollButtons(True)
        # --- Tab 1: interactive fluid temperature ---
        fluid = QWidget()
        fl = QVBoxLayout(fluid)
        fl.setContentsMargins(4, 4, 4, 4)
        fl.setSpacing(2)

        self._ctrl_time = QWidget()
        time_l = QHBoxLayout(self._ctrl_time)
        time_l.setContentsMargins(0, 0, 0, 0)
        time_l.setSpacing(8)
        self._lbl_period = QLabel()
        time_l.addWidget(self._lbl_period)
        self.cb_zeitraum = QComboBox()
        self.cb_zeitraum.setObjectName("zeitraumCombo")
        self._fill_period_combo()
        self.cb_zeitraum.setMinimumWidth(0)
        # as wide as its longest choice in the language and text size shown ("Gesamter
        # Zeitraum" was cut beside the chart tools; batch T3)
        self.cb_zeitraum.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cb_zeitraum.setMinimumContentsLength(12)
        self.cb_zeitraum.currentIndexChanged.connect(self._on_zeitraum_changed)
        time_l.addWidget(self.cb_zeitraum)
        self._lbl_from = QLabel()
        time_l.addWidget(self._lbl_from)
        self.sp_from = QDoubleSpinBox()
        self.sp_from.setRange(0, 200)
        self.sp_from.setEnabled(False)
        self.sp_from.setMaximumWidth(90)
        self.sp_from.valueChanged.connect(lambda *_: self.redraw())
        time_l.addWidget(self.sp_from)
        self._lbl_to = QLabel()
        time_l.addWidget(self._lbl_to)
        self.sp_to = QDoubleSpinBox()
        self.sp_to.setRange(0, 200)
        self.sp_to.setEnabled(False)
        self.sp_to.setMaximumWidth(90)
        self.sp_to.valueChanged.connect(lambda *_: self.redraw())
        time_l.addWidget(self.sp_to)

        self._ctrl_host = QWidget()
        self._ctrl_host.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Fixed,
        )
        self._ctrl_grid = QGridLayout(self._ctrl_host)
        self._ctrl_grid.setContentsMargins(0, 0, 0, 0)
        self._ctrl_grid.setHorizontalSpacing(16)
        self._ctrl_grid.setVerticalSpacing(6)
        fl.addWidget(self._ctrl_host)

        self._ctrl_time.setMinimumWidth(0)
        self._ctrl_host.setMinimumWidth(0)

        self.figure = Figure(figsize=(5.0, 3.2), dpi=100)
        self.canvas = _FitCanvas(self.figure)
        self.ax = self.figure.add_subplot(111)
        self._chart_scroll = self._wrap_chart(self.canvas)
        # the chart tools next to the period control (_arrange_controls)
        self.chart_bar = chart_toolbar(self.canvas, self)
        fl.addWidget(self._chart_scroll, 1)
        self.tabs.addTab(fluid, "")

        # --- Tab 2: subsurface temperature heatmap (the map panel of both windows) ---
        soil = QWidget()
        sl = QVBoxLayout(soil)
        sl.setContentsMargins(4, 4, 4, 4)
        sl.setSpacing(4)
        self.soil_panel = SoilMapPanel()
        # another depth or extent: only the map is calculated again (display only)
        self.soil_panel.fieldReady.connect(self._on_map_recomputed)
        self.soil_panel.resetRequested.connect(self._on_map_reset)
        sl.addWidget(self.soil_panel, 1)
        # the names of before (the panel's parts)
        self.fig_soil = self.soil_panel.figure
        self.canvas_soil = self.soil_panel.canvas
        self.soil_bar = self.soil_panel.toolbar
        self.soil_picker = self.soil_panel.picker
        self.soil_controls = self.soil_panel.controls
        self.tabs.addTab(soil, "")

        self.tabs.setMinimumWidth(0)
        self.tabs.setMinimumHeight(_CHART_MIN_H + 88)
        self.tabs.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Expanding,
        )
        self.center_panel = self.tabs

    def _setup_right(self, parent_layout):
        frame = QFrame()
        frame.setObjectName("versionsCard")
        vl = QVBoxLayout(frame)
        vl.setContentsMargins(16, 16, 16, 16)
        vl.setSpacing(10)
        vl.setAlignment(Qt.AlignmentFlag.AlignTop)
        # the temperatures the fluid chart shows (its systems follow the switch above)
        chart_title = QLabel()
        bind(self, chart_title, "Fluid temperature chart")
        chart_title.setObjectName("cardTitle")
        chart_title.setWordWrap(True)
        vl.addWidget(chart_title)
        self.fluid_choice = FluidChoice()
        self.fluid_choice.changed.connect(self.redraw)
        vl.addWidget(self.fluid_choice)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setObjectName("versionsRule")
        vl.addWidget(rule)
        title = QLabel()
        bind(self, title, "Scenarios")
        title.setObjectName("cardTitle")
        title.setWordWrap(True)
        vl.addWidget(title)
        hint = QLabel()
        bind(self, hint, "Select scenarios to compare their curves.")
        hint.setObjectName("hintLabel")
        hint.setWordWrap(True)
        vl.addWidget(hint)

        self._version_search = QLineEdit()
        self._version_search.setObjectName("versionSearch")
        bind(self, self._version_search, "Search scenarios...", how="placeholder")
        self._version_search.addAction(
            icon("search", "#64748B", 16), QLineEdit.ActionPosition.TrailingPosition
        )
        self._version_search.textChanged.connect(self._filter_versions)
        vl.addWidget(self._version_search)

        # the names start where the version rows' texts start (box 16 px + 6 px), and share
        # the row 2 : 1 with the dates as the rows do
        head = QHBoxLayout()
        head.setContentsMargins(22, 0, 0, 0)
        name_h = QLabel()
        bind(self, name_h, "Name")
        name_h.setObjectName("fieldLabel")
        date_h = QLabel()
        bind(self, date_h, "Created")
        date_h.setObjectName("fieldLabel")
        date_h.setAlignment(Qt.AlignmentFlag.AlignRight)
        head.addWidget(name_h, 2)
        head.addWidget(date_h, 1)
        vl.addLayout(head)

        self._versions_box = QVBoxLayout()
        vl.addLayout(self._versions_box)
        self._populate_versions()
        vl.addStretch()

        b_all = QPushButton()
        bind(self, b_all, "Select all")
        b_all.setFlat(True)
        b_all.setObjectName("softGreenButton")
        b_all.setCursor(Qt.CursorShape.PointingHandCursor)
        b_all.clicked.connect(lambda: self._set_all_versions(True))
        b_none = QPushButton()
        bind(self, b_none, "Clear selection")
        b_none.setFlat(True)
        b_none.setObjectName("softGreenButton")
        b_none.setCursor(Qt.CursorShape.PointingHandCursor)
        b_none.clicked.connect(lambda: self._set_all_versions(False))
        # side by side when both fit the card, else one under the other
        self._selection = _SelectionRow((b_all, b_none))
        vl.addWidget(self._selection)

        holder = QScrollArea()
        holder.setWidgetResizable(True)
        holder.setFrameShape(QFrame.Shape.NoFrame)
        holder.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        holder.setMinimumWidth(fit_px(_RIGHT_MIN_W))
        holder.setMaximumWidth(fit_px(_RIGHT_MAX_W))
        holder.setSizePolicy(
            QSizePolicy.Policy.Preferred,
            QSizePolicy.Policy.Expanding,
        )
        holder.setWidget(frame)
        self._versions_card = frame
        self.right_panel = holder

    def _right_max_w(self) -> int:
        """The right panel's width beside the chart: its design width at the text size, or
        what its card needs when that is more (a long word, a German text; at most
        :data:`_RIGHT_GROW` times the design width), and room for its scroll bar.  A
        resizable scroll area never makes its card narrower than the card's minimum, so a
        narrower panel would cut the card on the right."""
        base = fit_px(_RIGHT_MAX_W)
        card = getattr(self, "_versions_card", None)
        need = card.minimumSizeHint().width() if card is not None else 0
        bar = self.right_panel.verticalScrollBar().sizeHint().width()
        return min(max(base, need), round(_RIGHT_GROW * base)) + bar

    def _fit_right_panel(self) -> None:
        """Beside the chart (desktop): the right panel is :meth:`_right_max_w` wide, at the
        text size and for its content now (the scenarios listed, the language).  The
        width is set, not left to the grid: the grid would keep the panel at its first,
        smaller size (the chart column is sized from the panel's width)."""
        if getattr(self, "right_panel", None) is None or self._responsive_mode != "desktop":
            return
        width = self._right_max_w()
        if self.right_panel.minimumWidth() != width or self.right_panel.maximumWidth() != width:
            self.right_panel.setMinimumWidth(width)
            self.right_panel.setMaximumWidth(width)

    def _refit_right_panel(self) -> None:
        """The scenarios were listed again: fit the right panel now, and the columns once
        more when the new rows have their style (their fonts set their minimum widths)."""
        self._fit_right_panel()
        QTimer.singleShot(0, self, self._relayout)

    def _relayout(self) -> None:
        """Fit the columns again after a change of their content (another language, the
        text size, the scenarios listed): first the layout requests still pending, so the
        rows' minimum widths are those of the new texts (a nested row reports its new
        minimum to the card one event-loop turn after the other), then the panels, the
        period control and the chart tools (arranged anew), and the selection buttons."""
        if not hasattr(self, "_ctrl_mode"):  # still being built
            return
        QCoreApplication.sendPostedEvents(None, QEvent.Type.LayoutRequest)
        self._ctrl_mode = None
        self._update_responsive_layout()

    def _arrange_selection_buttons(self) -> None:
        """"Select all" and "Clear selection" side by side when both fit the card, else one
        under the other (:class:`_SelectionRow`; it also follows its own width)."""
        selection = getattr(self, "_selection", None)
        if selection is not None:
            selection.arrange()

    def text_size_changed(self):
        """Follow a live text size change (``gui.style.live``): the panels' widths follow
        the text size and the content (the right panel's above all), the period control
        and the chart tools are arranged again, and so are the selection buttons; the key
        figures are made again (their values' size is in their text)."""
        self._responsive_mode = None
        self._ctrl_mode = None
        if getattr(self, "_kpi_box", None) is not None:
            self._render_kpis()
        self._update_responsive_layout()
        # once more when the new fonts have reached every row (their minimum widths)
        QTimer.singleShot(0, self, self._relayout)

    def _setup_footer(self, parent_layout):
        self._log_path = getattr(self, "_log_path", None)
        # Save: the run shown with the inputs it was calculated with, as a new scenario or over
        # a saved one (only when the run is known)
        _cancel, self.btn_save = add_dialog_footer(
            parent_layout, self.reject, self._save_results, spacing=8
        )
        self.btn_save.setEnabled(can_save_results(self._project_window, self._run))

    def set_notes(self, notes):
        """The notes of the run shown here (run_notes_ui.notes_of), behind a Notes (n) button."""
        self._notes = notes
        if getattr(self, "btn_notes", None) is not None:
            run_notes_ui.update_notes_button(self.btn_notes, notes)

    def set_log_path(self, path):
        """The log file of the run shown here.  Kept for the caller: the log files are still
        written (``backend.io.run_log``), the window no longer offers to open them."""
        self._log_path = path

    # ------------------------------------------------------------- responsive layout
    @staticmethod
    def _wrap_chart(canvas):
        """Chart fills the cell; inner scroll only if the cell is extremely small."""
        canvas.setMinimumSize(0, 0)
        canvas.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Ignored,
        )
        scroll = _ChartViewport()
        scroll.setWidgetResizable(True)
        scroll.setWidget(canvas)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setMinimumHeight(_CHART_MIN_H)
        scroll.setMinimumWidth(0)
        scroll.setSizePolicy(
            QSizePolicy.Policy.Ignored,
            QSizePolicy.Policy.Expanding,
        )
        scroll.setStyleSheet("QScrollArea { border: 1px solid #CBD5E1; background: #FFFFFF; }")
        return scroll

    def _available_width(self):
        return available_width(self, self.content_scroll, margin=32)

    def _layout_mode(self, width):
        return layout_mode(width)

    def _apply_panel_policies(self, mode):
        if mode == "desktop":
            self.left_panel.setMinimumWidth(fit_px(_LEFT_MIN_W))
            self.left_panel.setMaximumWidth(fit_px(_LEFT_MAX_W))
            self.left_panel.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
            )
            # as wide as its card needs at the text size (_fit_right_panel)
            width = self._right_max_w()
            self.right_panel.setMinimumWidth(width)
            self.right_panel.setMaximumWidth(width)
            self.right_panel.setMinimumHeight(0)
            self.right_panel.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
            )
        elif mode == "tablet":
            self.left_panel.setMinimumWidth(fit_px(_LEFT_MIN_W))
            self.left_panel.setMaximumWidth(fit_px(_LEFT_MAX_W))
            self.left_panel.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding
            )
            self.right_panel.setMinimumWidth(0)
            self.right_panel.setMaximumWidth(QT_MAX)
            self.right_panel.setMinimumHeight(150)
            self.right_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
        else:
            self.left_panel.setMinimumWidth(0)
            self.left_panel.setMaximumWidth(QT_MAX)
            self.left_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            self.right_panel.setMinimumWidth(0)
            self.right_panel.setMaximumWidth(QT_MAX)
            self.right_panel.setMinimumHeight(150)
            self.right_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )

    def _chart_column_width(self, mode, viewport_w):
        spacing = self.content_grid.horizontalSpacing() or 14
        left_w = self.left_panel.width()
        if left_w < 20:
            left_w = fit_px(_LEFT_MIN_W)
        left_limit = fit_px(_LEFT_MAX_W)
        panel_max = self.left_panel.maximumWidth()
        if 20 < panel_max < QT_MAX:
            left_limit = max(left_limit, panel_max)
        left_w = min(left_w, left_limit)
        # beside the chart the right panel has its set width (_fit_right_panel)
        right_w = self._right_max_w()
        if mode == "desktop":
            return max(160, viewport_w - left_w - right_w - 2 * spacing)
        if mode == "tablet":
            return max(160, viewport_w - left_w - spacing)
        return max(160, viewport_w)

    def _constrain_to_viewport(self):
        """Hard-stop every column at the visible window edge."""
        vw = self._available_width()
        if vw <= 0:
            return
        self.content_container.setMinimumWidth(0)
        self.content_container.setMaximumWidth(vw)
        mode = self._responsive_mode or self._layout_mode(vw)
        if mode in ("desktop", "tablet"):
            # the key figures' column: its share of the page, between its two widths
            left_max = max(
                fit_px(_LEFT_MIN_W), min(fit_px(_LEFT_MAX_W), round(_LEFT_SHARE * vw))
            )
            permit = (self.btn_permit.minimumWidth() + self._left_extra()
                      if hasattr(self, "btn_permit") else 0)
            left_max = max(left_max, permit)
            if self.left_panel.maximumWidth() != left_max:
                self.left_panel.setMaximumWidth(left_max)
        chart_w = self._chart_column_width(mode, vw)
        self.center_panel.setMinimumWidth(0)
        self.center_panel.setMaximumWidth(chart_w)
        if hasattr(self, "_chart_scroll"):
            self._chart_scroll.setMaximumWidth(max(120, chart_w - 8))
        self._constrain_heights(mode)

    def _constrain_heights(self, mode):
        """The chart column is as tall as the visible area (the charts end above its lower
        edge); the key figures scroll in their own column beside it.  Narrow (one column):
        the key figures keep their full height and the page scrolls as a whole."""
        view_h = self.content_scroll.viewport().height()
        if view_h <= 0:
            return
        height = max(
            view_h, _CHART_MIN_H + 88, self.center_panel.minimumSizeHint().height()
        )
        self.center_panel.setMinimumHeight(height)
        self.center_panel.setMaximumHeight(height)
        if mode in ("desktop", "tablet"):
            self.left_panel.setMinimumHeight(0)
            self.left_panel.setMaximumHeight(height)
        else:
            self.left_panel.setMinimumHeight(self._left_holder.sizeHint().height())
            self.left_panel.setMaximumHeight(QT_MAX)

    def _update_responsive_layout(self):
        mode = self._layout_mode(self._available_width())
        if mode != self._responsive_mode:
            self._responsive_mode = mode
            self._apply_panel_policies(mode)
            if mode == "desktop":
                self._set_desktop_layout()
            elif mode == "tablet":
                self._set_tablet_layout()
            else:
                self._set_mobile_layout()
            self.left_panel.show()
            self.center_panel.show()
            self.right_panel.show()
        else:
            # the right panel's content may need another width (scenarios, language)
            self._fit_right_panel()

        # the permit button first: the column's width follows its minimum width
        self._fit_permit_label()
        self._constrain_to_viewport()
        self._arrange_controls()
        self._arrange_selection_buttons()

    def _set_desktop_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self.left_panel, 0, 0)
        self.content_grid.addWidget(self.center_panel, 0, 1)
        self.content_grid.addWidget(self.right_panel, 0, 2)
        self.content_grid.setColumnStretch(0, 0)
        self.content_grid.setColumnStretch(1, 1)
        self.content_grid.setColumnStretch(2, 0)
        self.content_grid.setRowStretch(0, 1)

    def _set_tablet_layout(self):
        """Laptop / tablet: keep KPI + chart side by side, versions full width below."""
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self.left_panel, 0, 0)
        self.content_grid.addWidget(self.center_panel, 0, 1)
        self.content_grid.addWidget(self.right_panel, 1, 0, 1, 2)
        self.content_grid.setColumnStretch(0, 0)
        self.content_grid.setColumnStretch(1, 1)
        self.content_grid.setRowStretch(0, 1)
        self.content_grid.setRowStretch(1, 0)

    def _set_mobile_layout(self):
        """Narrow: one column, three rows — KPI, chart, versions."""
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self.left_panel, 0, 0)
        self.content_grid.addWidget(self.center_panel, 1, 0)
        self.content_grid.addWidget(self.right_panel, 2, 0)
        self.content_grid.setColumnStretch(0, 1)
        self.content_grid.setRowStretch(0, 0)
        self.content_grid.setRowStretch(1, 1)
        self.content_grid.setRowStretch(2, 0)

    def _arrange_controls(self):
        """The period control and the chart toolbar: one row when they fit (the width made
        for the default text, at the text size), else two."""
        width = self.center_panel.maximumWidth()
        if width <= 0 or width > 100000:
            width = self._available_width()
        mode = "wide" if width >= fit_px(_CTRL_WIDE) else "stacked"
        if mode == self._ctrl_mode and self._ctrl_grid.count():
            return
        self._ctrl_mode = mode
        clear_grid(self._ctrl_grid)
        if mode == "wide":
            self._ctrl_grid.addWidget(self._ctrl_time, 0, 0)
            self._ctrl_grid.addWidget(self.chart_bar, 0, 1)
            self._ctrl_grid.setColumnStretch(0, 0)
            self._ctrl_grid.setColumnStretch(1, 1)
        else:
            self._ctrl_grid.addWidget(self._ctrl_time, 0, 0)
            self._ctrl_grid.addWidget(self.chart_bar, 1, 0)
            self._ctrl_grid.setColumnStretch(0, 1)
            self._ctrl_grid.setColumnStretch(1, 0)
        self._ctrl_time.show()
        self.chart_bar.show()
        self._ctrl_host.updateGeometry()

    def showEvent(self, event):
        """Apply the responsive layout after the window is shown."""
        super().showEvent(event)
        if not getattr(self, "_layout_ready", False):
            self._layout_ready = True
            QTimer.singleShot(0, self._update_responsive_layout)

    def resizeEvent(self, event):
        """Apply the layout that fits the new width."""
        super().resizeEvent(event)
        if getattr(self, "_layout_ready", False):
            self._update_responsive_layout()

    def done(self, result):
        """Stop the background map and wait for a map being recomputed, then close (Back,
        Close and Esc end here)."""
        panel = getattr(self, "soil_panel", None)
        if panel is not None:
            panel.wait_done()
        super().done(result)

    def _permit_room(self):
        """The width the key figures' column gives the permit button: the column's share
        of the page (as _constrain_to_viewport) less the holder's margins and the scroll
        bar, so a longer text (German) wraps instead of widening the column beyond its
        viewport."""
        holder = getattr(self, "_left_holder", None)
        width = self._available_width() if holder is not None else 0
        if width <= 0 or getattr(self, "_responsive_mode", None) not in ("desktop", "tablet"):
            return fit_px(_LEFT_MAX_W)
        share = max(fit_px(_LEFT_MIN_W), min(fit_px(_LEFT_MAX_W), round(_LEFT_SHARE * width)))
        return share - self._left_extra()

    def _left_extra(self):
        """The key figures' column less its content: the holder's margins and the scroll bar."""
        margins = self._left_holder.layout().contentsMargins()
        bar = self.left_panel.verticalScrollBar().sizeHint().width()
        return margins.left() + margins.right() + bar

    def _fit_permit_label(self):
        """Keep the permit label on one line, and wrap it only when the line would be cut."""
        button = getattr(self, "btn_permit", None)
        if button is None:
            return
        text = " ".join(self._permit_text().split())
        words = text.split()
        if not words:
            return
        metrics = button.fontMetrics()
        pad = 28
        full = metrics.horizontalAdvance(text)
        longest = max(metrics.horizontalAdvance(word) for word in words)
        one_line = full + pad
        word_line = longest + pad
        room = max(self._permit_room(), word_line)
        target = one_line if one_line <= room else word_line
        button.setMinimumWidth(target)
        panel = getattr(self, "left_panel", None)
        if panel is not None and panel.maximumWidth() < target:
            panel.setMaximumWidth(target)
        available = button.width()
        if available < target:
            available = target
        available = min(available, room)
        content = max(longest, available - pad)
        if full <= content:
            lines = [text]
        else:
            lines = []
            current = ""
            for word in words:
                trial = word if not current else f"{current} {word}"
                if current and metrics.horizontalAdvance(trial) > content:
                    lines.append(current)
                    current = word
                else:
                    current = trial
            if current:
                lines.append(current)
        shown = "\n".join(lines)
        if button.text() != shown:
            button.setText(shown)
        height = max(60, metrics.lineSpacing() * len(lines) + 24)
        if button.minimumHeight() != height or button.maximumHeight() != height:
            button.setMinimumHeight(height)
            button.setMaximumHeight(height)

    # ------------------------------------------------------------- helpers
    def _joint(self):
        """The window shows a joint run of several systems (set_results)."""
        return len(self._entries) > 1

    def _showing_all(self):
        """The switch of a joint run shows all its systems together."""
        return self._joint() and self._shown_index is None

    def _clear_kpis(self):
        while self._kpi_box.count():
            it = self._kpi_box.takeAt(0)
            if it is not None:
                w = it.widget()
                if w is not None:
                    w.hide()  # gone at once, not only when the event loop deletes it
                    w.deleteLater()

    def _add_kpi(self, text, tip=""):
        """One line of notes under the key figures (rich text)."""
        lbl = QLabel()
        lbl.setTextFormat(Qt.TextFormat.RichText)
        lbl.setWordWrap(True)
        lbl.setText(text)
        lbl.setObjectName("kpiLabel")
        if tip:
            lbl.setToolTip(tip)
        self._kpi_box.addWidget(lbl)
        return lbl

    def _add_block(self, name, value, ok=None, limit="", sub="", tip="", rich=False, big=True,
                   warn=False):
        """One key figure as a two-line block (batch P1, B-07a): ``name`` above (12 px), then
        ``value`` (15 px bold; ``rich``: rich text as it is; ``big`` False: the size of the
        text) with its verdict chip (``ok``: True "✓ met", False "✗ not met",
        :data:`INVALID` "✗ not valid", None: not checked) and ``limit`` as a grey suffix;
        ``sub``: a small line under it (the BHE outlet's values, a note); ``warn``: the value
        in amber.  Number and unit, and the words of the chip, never break apart."""
        block = QFrame()
        block.setObjectName("kpiBlock")
        if tip:
            block.setToolTip(tip)
        lay = QVBoxLayout(block)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        head = QLabel(str(name))
        head.setObjectName("kpiName")
        head.setTextFormat(Qt.TextFormat.PlainText)
        head.setWordWrap(True)
        lay.addWidget(head)
        line = QLabel()
        line.setObjectName("kpiValue")
        line.setTextFormat(Qt.TextFormat.RichText)
        line.setWordWrap(True)
        shown = str(value) if rich else html.escape(str(value))
        color = C["warn-text"] if warn else C["ink"]
        if big:
            style = f"font-size:{scale_px(15)}px; font-weight:700; color:{color}"
        else:
            style = f"color:{color}"
        parts = [f"<span style='{style}'>{shown}</span>"]
        chip = verdict_chip(ok)
        if chip:
            parts.append(chip)
        if limit:
            parts.append(f"<span style='color:{C['muted']}'>{html.escape(str(limit))}</span>")
        line.setText(" ".join(parts))
        lay.addWidget(line)
        if sub:
            note = QLabel(str(sub))
            note.setObjectName("kpiSub")
            note.setTextFormat(Qt.TextFormat.PlainText)
            note.setWordWrap(True)
            lay.addWidget(note)
        self._kpi_box.addWidget(block)
        return block

    def _verdict(self, ok):
        """The mark after a key figure checked against its limit ("" when not checked;
        rich text, :func:`verdict_chip`)."""
        return verdict_chip(ok)

    def _system_heading(self, index, name):
        """The colour chip and the name of a system of a joint run, above its key figures."""
        row = QWidget()
        row.setObjectName("systemHeading")
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 4, 0, 2)
        line.setSpacing(6)
        chip = QLabel()
        chip.setFixedSize(12, 12)
        chip.setPixmap(system_chip_pixmap(self._system_color(index)))
        title = QLabel(str(name or ""))
        title.setObjectName("systemName")
        title.setTextFormat(Qt.TextFormat.PlainText)  # system names are user text
        title.setWordWrap(True)
        line.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(title, 1)
        return row

    def _render_kpis(self):
        self._clear_kpis()
        r, lim = self._result, (self._limits or {})
        if r is None:
            empty = QLabel(self.tr("No results."))
            empty.setObjectName("hintLabel")
            empty.setWordWrap(True)
            self._kpi_box.addWidget(empty)
            return
        if self._showing_all():
            self._render_kpis_all()
            return
        if self._joint():
            self._kpi_box.addWidget(self._system_heading(self._shown_index, self._array_name))
        meta = getattr(r, "metadata", None) or {}
        for row in self._result_rows(r, lim):
            self._add_block(**row)
        index = self._shown_plant()
        for row in self._extra_rows(r, index, self._shown_states()):
            self._add_block(**row)
        self._render_soil_and_frost(meta)

    def _fluid_rows(self, r, limits, checks):
        """The key figures of the fluid temperature the limits apply to
        (``limits["fluid_reference"]``, batch P1): its min / max (with peak loads of a
        monthly table including them, the peak in the tooltip; the BHE outlet's value as a
        second line when the limits apply elsewhere), then with peaks the series' own
        min / max (the monthly mean loads), and with a variable flow the inlet's min / max
        over the hours the pump runs (not when the limits apply at the inlet)."""
        ref = reference_of(limits)
        ext = fluid_extremes(r, ref)
        variable = self._variable_flow(r)
        pump_tip = self._pump_tip() if variable else ""
        elsewhere = ref != fluid_reference.DEFAULT
        rows = []
        for kind, key, lim_key in (("min", "T_min", "t_min"), ("max", "T_max", "t_max")):
            ok = checks.get(key)
            tips = [self._peak_event_text(ext[f"{kind}_event"]) if ext["peaks"] else "", pump_tip]
            subs = [outlet_line(ext[f"outlet_{kind}"]) if elsewhere else ""]
            if ok == INVALID:
                subs.append(invalid_text())
            rows.append(
                {
                    "name": fluid_label(ref, kind, ext["peaks"]),
                    "value": number_text(ext[kind], "°C"),
                    "ok": ok,
                    "limit": limit_suffix(limits.get(lim_key), "°C"),
                    "sub": "\n".join(s for s in subs if s),
                    "tip": "\n".join(t for t in tips if t),
                }
            )
        if ext["peaks"]:
            rows.append(
                {
                    "name": fluid_monthly_label(ref),
                    "value": pair_text(ext["series_min"], ext["series_max"], "°C"),
                }
            )
        inlet = self._inlet_range(r) if variable and ref != "inlet" else None
        if inlet is not None:
            rows.append(
                {
                    "name": self.tr("Borehole inlet min. / max. (pump running)"),
                    "value": pair_text(inlet[0], inlet[1], "°C"),
                    "tip": pump_tip,
                }
            )
        return rows

    def _result_rows(self, r, limits):
        """The key figures of result ``r`` (keyword dicts of :meth:`_add_block`): the fluid
        temperature the limits apply to (:meth:`_fluid_rows`) and the reading at the property
        boundary, each with its verdict against ``limits`` (None: not checked; :data:`INVALID`:
        not a number) and the limit as a suffix."""
        checks = dict(self._limit_checks(r, limits))
        meta = getattr(r, "metadata", None) or {}
        rows = self._fluid_rows(r, limits, checks)
        boundary_dt = meta.get("boundary_dt")
        soil_ok = checks.get("soil")
        if boundary_dt is not None or soil_ok == INVALID:
            # the plant's own field on the boundary of its area (judged when checked)
            if limits.get("dt_max") is not None:
                limit = limit_suffix(limits.get("dt_max"), "K")
            elif any(limits.get(k) is not None for k in ("t_min", "t_max")):
                limit = self.tr("not checked")
            else:
                limit = ""
            rows.append(
                {
                    "name": self.tr("Max. ΔT at the property boundary"),
                    "value": number_text(boundary_dt, "K", 2),
                    "ok": soil_ok,
                    "limit": limit,
                    "sub": invalid_text(soil=True) if soil_ok == INVALID else "",
                }
            )
        elif r.soil_field is not None and not self._joint():
            # no boundary reading: the largest change in the map, not judged (a joint run's
            # map is shared: its largest change is no figure of one system)
            sf = r.soil_field
            change = np.abs(np.asarray(sf.temp_grid, dtype=float) - float(sf.t_soil_base))
            dt_map = float(np.nanmax(change)) if np.isfinite(change).any() else float("nan")
            rows.append(
                {
                    "name": self.tr("Max. ΔT in the ground temperature field"),
                    "value": number_text(dt_map, "K", 2),
                    # batch P2: the map's innermost ring lies at the borehole wall
                    "tip": self.tr(
                        "The largest change of the ground temperature on the map, at the "
                        "depth of the map at the end of the simulation period, the borehole "
                        "wall included. For display only: it is not checked against a limit."
                    ),
                }
            )
        else:
            rows.append({"name": self.tr("Max. ΔT at the property boundary"), "value": "–"})
        return rows

    def _extra_rows(self, r, index, states):
        """The key figures after the temperatures (batch P1): the load figures of system
        ``index`` (WF-06b) and the free-cooling check (V-23) when the run made it."""
        meta = getattr(r, "metadata", None) or {}
        rows = [
            {"name": name, "value": value, "tip": tip}
            for name, value, tip in load_rows(self._load_figures(index, states, r))
        ]
        free = free_cooling_figure(meta, current_free_cooling_limit(self._project_window, index))
        if free is not None:
            rows.append(
                {
                    "name": free["name"],
                    "value": free["value"],
                    "rich": True,
                    "big": False,
                    "warn": free["warn"],
                    "tip": free["tip"],
                    "sub": free["note"],
                }
            )
        return rows

    def _load_figures(self, index, states, result):
        """The load figures of system ``index`` (:func:`plant_load_figures`, kept per run and
        system: the profile is read once)."""
        key = ((self._run or {}).get("run_id"), index, id(result))
        cache = self._load_cache
        if key not in cache:
            cache[key] = plant_load_figures(
                self._run, self._project_window, index, states, sim=result
            )
        return cache[key]

    def _render_kpis_all(self):
        """The key figures of every system of a joint run (the min / max of the fluid
        temperature its limits apply to and its boundary reading, each with its verdict;
        with a variable flow the inlet's min / max and the flow; its load figures and
        free-cooling check; its soil averaging; a laminar-flow and a frost warning),
        then the soil on the hull of all areas (read, not judged in a simulation)."""
        inlet_name = self.tr("Borehole inlet min. / max. (pump running)")
        boundary = self.tr("Max. ΔT at the property boundary")
        for entry in self._entries:
            index, result = entry.get("index"), entry["result"]
            self._kpi_box.addWidget(self._system_heading(index, entry.get("name")))
            limits = self._limits_of(entry)
            ref = reference_of(limits)
            checks = dict(self._limit_checks(result, limits))
            ext = fluid_extremes(result, ref)
            tips = [
                self._peak_event_text(ext["min_event"]) if ext["peaks"] else "",
                self._peak_event_text(ext["max_event"]) if ext["peaks"] else "",
            ]
            variable = self._variable_flow(result)
            if variable:
                tips.append(self._pump_tip())
            both = [checks[k] for k in ("T_min", "T_max") if k in checks]
            if any(ok == INVALID for ok in both):
                ok = INVALID
            else:
                ok = all(both) if both else None
            t_min, t_max = limits.get("t_min"), limits.get("t_max")
            limit = ""
            if t_min is not None and t_max is not None:
                limit = self.tr("limits %1").replace("%1", pair_text(t_min, t_max, "°C"))
            subs = [
                outlet_line(ext["outlet_min"], ext["outlet_max"])
                if ref != fluid_reference.DEFAULT
                else "",
                invalid_text() if ok == INVALID else "",
            ]
            self._add_block(
                fluid_range_label(ref, ext["peaks"]),
                pair_text(ext["min"], ext["max"], "°C"),
                ok=ok,
                limit=limit.replace(" ", NBSP),
                sub="\n".join(s for s in subs if s),
                tip="\n".join(t for t in tips if t),
            )
            inlet = self._inlet_range(result) if variable and ref != "inlet" else None
            if inlet is not None:
                self._add_block(
                    inlet_name, pair_text(inlet[0], inlet[1], "°C"), tip=self._pump_tip()
                )
            dt = (getattr(result, "metadata", None) or {}).get("boundary_dt")
            soil_ok = checks.get("soil")
            self._add_block(
                boundary,
                number_text(dt, "K", 2),
                ok=soil_ok,
                limit=limit_suffix(limits.get("dt_max"), "K"),
                sub=invalid_text(soil=True) if soil_ok == INVALID else "",
            )
            for row in self._extra_rows(result, index, self._states_of(index)):
                self._add_block(**row)
            # each system averages the soil down to its own borehole length
            self._add_soil_average(getattr(result, "metadata", None) or {})
            self._add_flow(result)
            self._add_peak_step(result)
            level, text = gui_adapter.freezing_warning(result, self._states_of(index))
            if level is not None:
                self._add_frost(level, text)
        hull = next(
            (
                (getattr(e["result"], "metadata", None) or {}).get("hull_dt")
                for e in self._entries
                if (getattr(e["result"], "metadata", None) or {}).get("hull_dt") is not None
            ),
            None,
        )
        if hull is not None:
            self._kpi_box.addWidget(
                self._system_heading_text(self.tr("All systems together"))
            )
            self._add_block(
                self.tr("Soil ΔT on the hull of all areas"),
                number_text(hull, "K", 2),
                limit=self.tr("not checked in a simulation"),
            )

    def _system_heading_text(self, text):
        """A heading of the key figures without a colour chip (the joint values)."""
        title = QLabel(text)
        title.setObjectName("systemName")
        title.setWordWrap(True)
        title.setContentsMargins(0, 4, 0, 2)
        return title

    def _outlet_range(self, r):
        """``(min, max, tip)`` of result ``r``'s outlet: with peak loads of a monthly table
        including the peaks (the peaks in the tooltip), else the series'."""
        extremes = plots.outlet_extremes(r)
        if extremes is None:
            return float(r.min_mean_fluid_temperature), float(r.max_mean_fluid_temperature), ""
        tips = [
            self._peak_event_text(extremes["min_event"]),
            self._peak_event_text(extremes["max_event"]),
        ]
        return extremes["min"], extremes["max"], "\n".join(t for t in tips if t)

    def _peak_event_text(self, event):
        """"heating peak, February, year 1, 6 h": the peak a key figure is reached at
        (``PeakResult.event``); "" for None (the series reaches it)."""
        if not event:
            return ""
        return (
            self.tr("{kind}, {month}, year {year}, {hours} h")
            .replace("{kind}", peak_kind_text(event["kind"]))
            .replace("{month}", month_name(event["month"]))
            .replace("{year}", str(event["year"]))
            .replace("{hours}", str(event["hours"]))
        )

    def _states_of(self, index):
        """The inputs of system ``index`` in the run shown (None: not known)."""
        if index is None:
            return None
        return run_cache.plant_states(self._run, index)

    def _shown_states(self):
        """The inputs of the plant shown (the run's; a joint run: the selected plant's)."""
        states = self._states_of(getattr(self, "_shown_index", None))
        if states is not None:
            return states
        return (self._run or {}).get("array_states")

    def _add_soil_average(self, meta):
        """The depth the soil values were averaged down to (the borehole length)."""
        average = meta.get("soil_average") or {}
        if average.get("depth") is not None:
            lbl = QLabel(
                self.tr("Soil values averaged over the borehole length: %1 m").replace(
                    "%1", f"{float(average['depth']):g}"
                )
            )
            lbl.setObjectName("kpiLabel")
            lbl.setWordWrap(True)
            self._kpi_box.addWidget(lbl)

    def _add_frost(self, level, text):
        """A warning chip (batch P1, B-07a): amber, red when the fluid freezes
        (``level`` "below")."""
        chip = QLabel("⚠ " + str(text))
        chip.setObjectName("kpiWarning")
        chip.setTextFormat(Qt.TextFormat.PlainText)
        chip.setWordWrap(True)
        if level == "below":
            chip.setProperty("state", "error")
        self._kpi_box.addWidget(chip)
        return chip

    @staticmethod
    def _variable_flow(result) -> bool:
        """``result`` ran with the fixed-spread variable flow (``metadata["flow"]``)."""
        info = gui_adapter.result_flow_info(result)
        return bool(info) and info.get("mode") == "variable"

    def _pump_tip(self):
        return self.tr("Hours with the pump running only.")

    @staticmethod
    def _inlet_range(result):
        """``(min, max)`` of ``result``'s inlet over the hours the pump runs (None: not
        known)."""
        try:
            low, high = float(result.min_inlet_series), float(result.max_inlet_series)
        except (AttributeError, TypeError, ValueError):
            return None
        if not (np.isfinite(low) and np.isfinite(high)):
            return None
        return low, high

    def _add_flow(self, result):
        """KPI lines of ``result``'s flow: a variable flow (per borehole, the share of the
        hours with the pump off) and laminar flow in the borehole pipes (a warning, amber
        as the frost warning; every flow mode)."""
        text = gui_adapter.flow_text(result)
        if text:
            self._add_kpi(html.escape(text))
        level, text = gui_adapter.laminar_warning(result)
        if level is not None:
            # only "Laminar flow" in the amber chip, the details behind an (i) (batch P3,
            # WF-06a)
            chip = QLabel("⚠ " + self.tr("Laminar flow"))
            chip.setObjectName("kpiWarning")
            chip.setTextFormat(Qt.TextFormat.PlainText)
            self._kpi_box.addWidget(with_info(chip, InfoTip(str(text))))

    def _add_peak_step(self, result):
        """A warning chip (amber, as the laminar one) when peaks at the start of a month lie
        on a joint run's coarse common step: their outlet temperature is approximate
        (``result.metadata["peak_step"]``,
        :func:`backend.services.peak_notes.peak_step_warning`)."""
        level, text = peak_step_warning(result)
        if level is not None:
            self._add_frost("near", text)

    def _render_soil_and_frost(self, meta):
        """KPI lines: the depth the soil values were averaged down to (the borehole length),
        the flow (:meth:`_add_flow`), an approximate peak reading (:meth:`_add_peak_step`)
        and the lowest fluid temperature against the fluid's freezing point (a warning)."""
        self._add_soil_average(meta)
        self._add_flow(self._result)
        self._add_peak_step(self._result)
        level, text = gui_adapter.freezing_warning(self._result, self._shown_states())
        if level is not None:
            self._add_frost(level, text)

    def _limit_checks(self, result=None, limits=None):
        """``[(kind, ok)]`` of the limits known for a result ("T_min", "T_max", "soil");
        default: the result shown and its limits.

        The fluid temperature is the one the limits apply to (``limits["fluid_reference"]``).
        A result that was checked (``metadata["final_readings"]`` and ``["violations"]``)
        is judged as its run did; otherwise its values are compared with the limits,
        with the same tolerance (``LIMIT_TOL_K``).  A reading that is not a number (the
        backend's "invalid" entries, or NaN) is :data:`INVALID`, never met (V-26a).
        """
        from backend.services.optimization_service import LIMIT_TOL_K

        r = self._result if result is None else result
        lim = (self._limits or {}) if limits is None else (limits or {})
        if r is None:
            return []
        meta = getattr(r, "metadata", None) or {}
        judged = "final_readings" in meta and meta.get("violations") is not None
        broken = {v.get("kind") for v in meta.get("violations") or [] if isinstance(v, dict)}
        invalid = invalid_keys(meta)
        ext = fluid_extremes(r, reference_of(lim))
        values = (
            ("T_min", "t_out_min", ext["min"], lim.get("t_min"), -1.0),
            ("T_max", "t_out_max", ext["max"], lim.get("t_max"), 1.0),
            ("soil", "soil_dt", meta.get("boundary_dt"), lim.get("dt_max"), 1.0),
        )
        out = []
        for kind, key, value, limit, sign in values:
            if limit is None:
                continue
            if key in invalid:
                out.append((kind, INVALID))
                continue
            if value is None:
                continue
            if _finite(value) is None:
                out.append((kind, INVALID))
            elif judged:
                out.append((kind, kind not in broken))
            else:
                out.append((kind, sign * (float(value) - float(limit)) <= LIMIT_TOL_K))
        return out

    def _all_pass(self):
        """None without limits, else whether what is shown keeps every checked limit (all
        systems of a joint run: each its own); a value that is not a number never passes."""
        if self._result is None:
            return None
        if self._showing_all():
            shown = [(e["result"], self._limits_of(e)) for e in self._entries]
        else:
            shown = [(self._result, self._limits or {})]
        verdicts = []
        for result, lim in shown:
            checks = self._limit_checks(result, lim)
            if checks:
                verdicts.append(all(ok is True for _kind, ok in checks))
        return all(verdicts) if verdicts else None

    def _permit_text(self):
        """The permit button's text for its state (batch P1, WF-06c)."""
        state = getattr(self, "_permit_state", "idle")
        if state == "pass":
            return self.tr("Permit criteria: met")
        if state == "fail":
            return self.tr("Permit criteria: not met")
        return self.tr("Permit criteria: no limits")

    def _run_permission_test(self):
        """The permit button: met (green), not met (red; also a value that is not a
        number), no limits (neutral grey)."""
        ok = self._all_pass()
        if ok is True:
            state = "pass"
        elif ok is False:
            state = "fail"
        else:
            state = "idle"
        self._permit_state = state
        set_style_state(self.btn_permit, "state", state)
        self.btn_permit.setToolTip(
            self.tr(
                "The fluid temperature limits and the ΔT at the property boundary the result "
                "shown was checked against."
            )
        )
        self._fit_permit_label()

    # --- version list ---
    def _project_versions(self):
        if self._project_window is None:
            return []
        return self._project_window.project.get("versions", [])

    def _version_by_id(self, vid):
        return next((v for v in self._project_versions() if v.get("id") == vid), None)

    def _format_version_created(self, version):
        raw = (version.get("created_utc") or "").strip()
        if not raw:
            return "–"
        months = (
            "",
            "Januar",
            "Februar",
            "März",
            "April",
            "Mai",
            "Juni",
            "Juli",
            "August",
            "September",
            "Oktober",
            "November",
            "Dezember",
        )
        try:
            date_part, time_part = raw.replace("T", " ").split(" ", 1)
            y, m, d = date_part.split("-")
            hm = time_part[:5]
            return f"{int(d):02d}. {months[int(m)]} {y}, {hm}"
        except (ValueError, IndexError):
            return raw[:19].replace("T", " ")

    def _populate_versions(self):
        # the scenarios ticked stay ticked (another system shown, another language)
        ticked = {vid for vid, cb in self._version_checks if cb.isChecked()}
        while self._versions_box.count():
            it = self._versions_box.takeAt(0)
            if it is not None:
                w = it.widget()
                if w is not None:
                    w.hide()
                    w.deleteLater()
        self._version_checks = []
        self._version_rows = []
        versions = self._project_versions()
        if not versions:
            empty = QLabel(self.tr("No scenarios."))
            empty.setObjectName("hintLabel")
            empty.setWordWrap(True)
            self._versions_box.addWidget(empty)
            self._refit_right_panel()
            return
        # the systems drawn: a version has curves when it has them for one of these
        drawn = [e.get("index") for e in self._drawn_entries()] or [None]
        for v in versions:
            # the fluid curves of the run a version keeps (older versions: their
            # curves); an optimization whose final layout was not simulated has none
            has_curves = any(self._curves_of(v, index) for index in drawn)
            name = str(v.get("name", v.get("id", "?")))
            created = self._format_version_created(v)
            row = QWidget()
            row_l = QHBoxLayout(row)
            row_l.setContentsMargins(0, 2, 0, 2)
            row_l.setSpacing(8)
            # the name wraps (a long scenario name never sets the panel's width); a click on
            # it ticks the box; greyed with the box when the scenario has no curves
            text = name if has_curves else self.tr("%1 (no curves)").replace("%1", name)
            check_row, cb, _label = wrap_check(text=text)
            cb.setObjectName("versionCheck")
            cb.setEnabled(has_curves)
            cb.setChecked(has_curves and v.get("id") in ticked)
            cb.stateChanged.connect(lambda *_: self.redraw())
            date_lbl = QLabel(created)
            date_lbl.setObjectName("hintLabel")
            date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
            date_lbl.setWordWrap(True)
            row_l.addWidget(check_row, 2)
            row_l.addWidget(date_lbl, 1)
            self._versions_box.addWidget(row)
            self._version_checks.append((v.get("id"), cb))
            hay = f"{name} {created}".lower()
            self._version_rows.append((v.get("id"), row, hay))
        self._filter_versions()
        self._refit_right_panel()

    def _filter_versions(self, *_):
        query = ""
        if hasattr(self, "_version_search"):
            query = self._version_search.text().strip().lower()
        for _vid, row, hay in getattr(self, "_version_rows", []):
            row.setVisible(not query or query in hay)

    def _set_all_versions(self, checked):
        for _vid, cb in self._version_checks:
            if cb.isEnabled():
                cb.setChecked(checked)

    def _shown_plant(self):
        """Number of the plant whose figures are shown (all systems of a joint run: the
        run's own plant; None: not known)."""
        if self._shown_index is not None:
            return self._shown_index
        return (self._run or {}).get("array_index")

    def _project(self):
        """The project dict (its system colours); None when not known."""
        window = self._project_window
        return window.project if window is not None else system_colors.project_of(self)

    def _system_color(self, index=None):
        """The colour of system ``index`` (default: the system shown;
        :mod:`gui.core.system_colors`)."""
        if index is None:
            index = self._shown_plant() or 1
        return system_colors.color_of(self._project(), index)

    def refresh_system_colors(self):
        """A system colour changed in the project window: the switch, the key figures'
        chips and the chart."""
        self.system_switch.set_colors(
            {e.get("index"): self._system_color(e.get("index")) for e in self._entries}
        )
        self._render_kpis()
        self.redraw()
        if self._result is not None:
            self._draw_soil()  # the areas' outlines in the new colours

    def _curves_of(self, version, plant=None):
        """``{"t", "mean", "inlet", "outlet"}`` of a version for the overlay ({}: none).

        A version keeps its run's series (of ``plant``, default the plant shown, else the
        run's own); older versions keep the curves themselves ("result").
        """
        version = version or {}
        stored = version.get("run")
        if not stored:
            return version.get("result") or {}
        key = (version.get("id"), self._shown_plant() if plant is None else plant)
        cached = self._version_curves.get(key)
        if cached is None or cached[0] is not stored:  # stored again since (final simulation)
            try:
                curves = run_cache.series_of(stored, key[1])
            except Exception:
                _log.exception("the curves of scenario %s could not be read", key[0])
                curves = {}
            cached = (stored, curves)
            self._version_curves[key] = cached
        return cached[1]

    # --- data / plotting ---
    def _on_zeitraum_changed(self, *_):
        definiert = self.cb_zeitraum.currentIndex() == 2
        self.sp_from.setEnabled(definiert)
        self.sp_to.setEnabled(definiert)
        if definiert and self._result is not None and self.sp_to.value() == 0:
            t0, t1 = self._time_span()
            self.sp_from.setValue(t0)
            self.sp_to.setValue(t1)
        self.redraw()

    def _time_span(self):
        """First and last year with values of the systems drawn (a plant of a joint run has
        its own years); the shown result's when no system is drawn."""
        results = [e["result"] for e in self._drawn_entries()] or [self._result]
        spans = [
            plots.valid_span(plots.fluid_series(r)) for r in results if r is not None
        ]
        if not spans:
            return 0.0, float(getattr(self._result, "years", 0) or 0)
        return float(np.floor(min(s[0] for s in spans))), max(s[1] for s in spans)

    def _zeitraum_range(self):
        if self._result is None:
            return None
        idx = self.cb_zeitraum.currentIndex()
        if idx == 1:  # Letztes Simulationsjahr
            _t0, t_end = self._time_span()
            return (max(0.0, t_end - 1), t_end)
        if idx == 2:  # Definierter Zeitraum
            lo, hi = self.sp_from.value(), self.sp_to.value()
            if hi > lo:
                return (lo, hi)
        return None  # Gesamter Zeitraum

    def _drawn_entries(self):
        """The systems the fluid chart draws: ``[{"name", "index", "result", "limits"}]``.

        A joint run: the systems the switch shows (all, or one); else the result shown.
        """
        if self._joint():
            if self._shown_index is None:
                return list(self._entries)
            return [e for e in self._entries if e.get("index") == self._shown_index]
        if self._result is None:
            return []
        return [
            {
                "name": self._array_name,
                "index": self._shown_plant(),
                "result": self._result,
                "limits": self._limits,
            }
        ]

    @staticmethod
    def _limits_of(entry):
        """The limits a system's result was judged with (its metadata, else the entry's)."""
        meta = getattr(entry.get("result"), "metadata", None) or {}
        return meta.get("limits") or entry.get("limits") or {}

    def redraw(self):
        """Draw the temperature chart again (:func:`gui.core.plots.draw_fluid`)."""
        if not hasattr(self, "ax") or not hasattr(self, "fluid_choice"):
            return
        self.ax.clear()
        xr = self._zeitraum_range()
        kinds = self.fluid_choice.kinds()
        drawn = self._drawn_entries()
        many = len(drawn) > 1
        self.fluid_choice.set_many(many)
        curves, limits = [], []
        for entry in drawn:
            color = self._system_color(entry.get("index")).line if many else None
            label = str(entry.get("name") or "") if many else ""
            curves.append(plots.FluidCurves(plots.fluid_series(entry["result"]), label, color))
            limits.append(self._limits_of(entry) if many else (self._limits or {}))
        # where the limits apply (batch P1, OW-01): named at the limit lines, and that
        # curve drawn on top (systems with different points: neither)
        refs = {reference_of(lim) for lim in limits}
        ref = refs.pop() if len(refs) == 1 else None
        kind_names = {k: self._param_label(k) for k in plots.FLUID_KINDS}
        # the markers at the peak loads of a monthly table (plots.draw_fluid)
        kind_names.update(
            outlet_peak=self.tr("Outlet at peak load"), inlet_peak=self.tr("Inlet at peak load")
        )
        # one system: its temperatures named "Current · …" (scenarios beside them)
        texts = dict(
            kind_names if many else {
                k: self.tr("Current · %1").replace("%1", name) for k, name in kind_names.items()
            },
            time=self.tr("Time [a]"),
            temperature=self.tr("Temperature [°C]"),
        )
        plots.draw_fluid(
            self.ax,
            curves,
            texts=texts,
            kinds=kinds,
            span=xr,
            limits=limits,
            legend=False,
            labels=True,
            order=curve_order(ref) if ref is not None else plots.FLUID_KINDS,
            limit_note=limit_note(ref) if ref is not None else None,
        )
        # the scenarios ticked, each in its colour, for every system drawn
        versions = []
        for i, (vid, cb) in enumerate(self._version_checks):
            if not cb.isChecked():
                continue
            version = self._version_by_id(vid)
            for entry in drawn:
                series = self._curves_of(version, entry.get("index"))
                if not series:
                    continue
                name = str((version or {}).get("name") or vid)
                if many:
                    name = f"{name} · {entry.get('name')}"
                versions.append(
                    plots.FluidCurves(series, name, _VERSION_COLORS[i % len(_VERSION_COLORS)])
                )
        if versions:
            plots.draw_fluid(
                self.ax,
                versions,
                texts=dict(texts, **kind_names),
                kinds=kinds,
                span=xr,
                widths=(0.6, 0.7),
                legend=False,
                labels=True,
            )
        if len(self._entries) > 1 and len(drawn) == 1:
            # one system of a joint run: its name in its system colour
            self.ax.set_title(
                str(drawn[0].get("name") or ""),
                loc="left",
                fontsize=chart_pt(9),
                color=self._system_color(drawn[0].get("index")).line,
            )
        # the legend below the plot, never over the curves (batch P3, V-09: as the results
        # card page and the report)
        for old in list(self.figure.legends):
            old.remove()
        self.figure.set_layout_engine("constrained")
        plots.keep_frame_on_zoom(self.figure)  # zooming keeps the frame fixed
        handles, labels = self.ax.get_legend_handles_labels()
        if handles:
            self.figure.legend(
                handles,
                labels,
                loc="outside lower center",
                ncols=min(3, len(handles)),
                fontsize=chart_pt(7),
                frameon=False,
            )
        if self.cb_zeitraum.currentIndex() == 1 and xr is not None:
            # the last simulation year by month (batch P1, V-09), named by the year it is on
            # the time axis
            plots.month_axis(
                self.ax,
                year_end(xr[1]),
                self.tr("Month of year %1").replace("%1", str(last_year(xr[1]))),
            )
        # the cursor text of the toolbar: one line (B-02)
        self.ax.format_coord = fluid_coord
        self.canvas.draw()

    # --- ground temperature map ---
    def _map_key(self):
        """The key of a recomputed map: the run and its plant (a joint run: one shared map)."""
        plant = None if self._joint() else self._shown_plant()
        return ((self._run or {}).get("run_id"), plant)

    def _base_entry(self):
        """The entry of a joint run whose result stands for the run: its own plant (the
        run cache's ``array_index``), else the first."""
        index = (self._run or {}).get("array_index")
        return next((e for e in self._entries if e.get("index") == index), self._entries[0])

    def _map_target(self):
        """``(plant, states)`` whose map settings the map input starts from: a joint run's
        shared map is the run's (its buffer and mesh: the run's own plant's, as
        ``gui_adapter.build_multi_system_config`` takes them), whatever system is shown."""
        if self._joint():
            index = self._base_entry().get("index")
            states = self._states_of(index) or (self._run or {}).get("array_states")
            return index, states
        return self._shown_plant(), self._shown_states()

    def _own_boreholes(self, n):
        """A mask over the ``n`` boreholes of a joint run's map: those of the one system
        shown (None: all systems shown, or the counts do not match the map)."""
        if not self._joint() or self._shown_index is None:
            return None
        counts = [int(getattr(e["result"], "n_boreholes", 0) or 0) for e in self._entries]
        if sum(counts) != n:
            return None
        return np.concatenate(
            [
                np.full(count, e.get("index") == self._shown_index, dtype=bool)
                for e, count in zip(self._entries, counts)
            ]
        )

    def _shown_field(self):
        """``(field, recomputed)``: the map shown (a map recomputed at another depth or
        extent, else the result's own)."""
        override = self._map_overrides.get(self._map_key())
        if override is not None:
            return override, True
        return getattr(self._result, "soil_field", None), False

    def _borehole_names(self, field):
        """The names of the map's boreholes: "BHE-n" of each system of a joint run (its
        boreholes come in the order of the systems), else "BHE-n"."""
        n = len(np.asarray(field.positions).reshape(-1, 2))
        if len(self._entries) > 1:
            names = []
            for entry in self._entries:
                count = int(getattr(entry["result"], "n_boreholes", 0) or 0)
                names += [f"{entry.get('name')} · BHE-{i + 1}" for i in range(count)]
            if len(names) == n:
                return names
        return [f"BHE-{i + 1}" for i in range(n)]

    def _map_areas(self, georef):
        """The available areas on the map: the system shown ("Available area"), or every
        system of a joint run in its colour (the others faded while one is shown)."""
        if self._joint():
            systems = [
                (
                    self._states_of(e.get("index")),
                    self._system_color(e.get("index")).line,
                    str(e.get("name") or e.get("index")),
                    self._shown_index is not None and e.get("index") != self._shown_index,
                )
                for e in self._entries
            ]
        else:
            systems = [(self._shown_states(), self._system_color().line, None, False)]
        return self.soil_panel.make_areas(georef, systems)

    def _draw_soil(self):
        """The ground temperature map of the result shown (:class:`SoilMapPanel`)."""
        field, recomputed = self._shown_field()
        plant, states = self._map_target()
        georef = (getattr(self._result, "metadata", None) or {}).get("georef")
        content = SoilMapContent(
            field=field,
            georef=georef,
            areas=[],
            run=self._run,
            plant=plant,
            states=states,
            recomputed=recomputed,
        )
        if field is not None:
            n = len(np.asarray(field.positions, dtype=float).reshape(-1, 2))
            content.areas = self._map_areas(georef)
            content.pilots = self._pilots
            # one system of a joint run shown: the other systems' boreholes pale
            content.own = self._own_boreholes(n)
            content.names = self._borehole_names(field)
        self.soil_panel.set_content(content)

    def _on_map_recomputed(self, field):
        """A map at another depth or extent (display only) replaces the one shown."""
        self._map_overrides[self._map_key()] = field
        self._draw_soil()

    def _on_map_reset(self):
        """Show the run's own map again."""
        self._map_overrides.pop(self._map_key(), None)
        self._draw_soil()

    # ------------------------------------------------------------------ API
    def set_results(self, entries):
        """Several plants of one joint run.

        Each entry is ``{name, index, result, limits, pilots}``.  The switch above the
        columns shows all systems together (the start) or one of them: the key figures,
        the permit test and the curves follow it.
        """
        # each system with the name the project shows (batch P1, V-18)
        project = self._project()
        self._entries = [
            dict(e, name=shown_name(project, e.get("index"), e.get("name")))
            for e in entries
            if e.get("result") is not None
        ]
        joint = self._joint()
        if joint:
            self._run_name = ", ".join(str(e.get("name") or "") for e in self._entries)
        self.system_switch.set_systems(
            [
                (e.get("index"), str(e.get("name") or ""), self._system_color(e.get("index")))
                for e in self._entries
            ]
            if joint
            else [],
            current=None,
        )
        # all systems of a joint run; the one plant of a list of one
        self._shown_index = None if joint or not self._entries else self._entries[0].get("index")
        if self._entries:
            self._show_selection()

    def _on_system_switched(self, index):
        """The switch of a joint run: all systems (None) or system ``index``."""
        known = {e.get("index") for e in self._entries}
        self._shown_index = index if index in known else None
        self._show_selection()

    def refresh_system_names(self):
        """A system was renamed in the project window (batch P1, V-18): the title, the switch,
        the key figures and the charts show the new names."""
        project = self._project()
        if self._entries:
            self._entries = [
                dict(e, name=shown_name(project, e.get("index"), e.get("name")))
                for e in self._entries
            ]
            if self._joint():
                self._run_name = ", ".join(str(e.get("name") or "") for e in self._entries)
                self.system_switch.set_systems(
                    [
                        (
                            e.get("index"),
                            str(e.get("name") or ""),
                            self._system_color(e.get("index")),
                        )
                        for e in self._entries
                    ],
                    current=self._shown_index,
                )
            self._show_selection()
            return
        index = (self._run or {}).get("array_index")
        if index is not None:
            self._array_name = shown_name(project, index, self._array_name)
            self._run_name = self._array_name
        self._apply_title()
        self._render_kpis()
        self.redraw()

    def _show_selection(self):
        """Show what the switch chose: all systems of a joint run (the key figures of each,
        the curves of all; the run's own plant stands for the run), or one system."""
        if self._showing_all():
            entry = self._base_entry()
            self._array_name = self._run_name
            pilots = None
        else:
            entry = next(
                (e for e in self._entries if e.get("index") == self._shown_index),
                self._entries[0],
            )
            self._array_name = str(entry.get("name") or "")
            pilots = entry.get("pilots")
        self._apply_title()
        self.set_result(entry["result"], limits=entry.get("limits"), pilots=pilots)

    def set_result(self, result, limits=None, sim_config=None, pilots=None):
        """Show one finished simulation in the charts and the KPI panel.

        The limits are those the run checked (``result.metadata["limits"]``);
        ``limits`` only for a result without them.  ``pilots`` flags the pilot
        boreholes in the order of the result positions.
        """
        del sim_config  # accepted so existing callers keep working
        self._result = result
        self._pilots = pilots
        self._limits = (getattr(result, "metadata", None) or {}).get("limits") or limits or {}
        self._render_kpis()
        self._run_permission_test()
        self._populate_versions()
        if getattr(self, "btn_save", None) is not None:
            self.btn_save.setEnabled(can_save_results(self._project_window, self._run))
        self.redraw()
        self._draw_soil()

    # --- versioning ---
    def _save_results(self):
        """Save: the run shown, with the inputs it was calculated with, as a new scenario /
        version or over a saved one (:func:`save_results` asks which)."""
        if self._project_window is None:
            QMessageBox.information(
                self,
                self.tr("Scenarios"),
                self.tr("No project is open."),
            )
            return
        if save_results(self, self._project_window, self._run) is not None:
            self._populate_versions()
            self.redraw()
