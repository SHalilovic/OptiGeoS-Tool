# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Ergebnisse — summarized results of the last simulation / optimization: the page of the
Results card, titled "Results and borehole layout", for a run with an optimization
"Optimization results" (decision 14, WF-06e: the page that opens right after a simulation,
:mod:`gui.dialogs.results_dialog`, is "Simulation results").

Visualization tabs (lazily rendered) fill the large central area:
- Sondenanordnung: borehole positions on an OpenStreetMap background (a folium page with
  the bundled web libraries, ``gui.core.web_assets``, in the persistent map profile,
  ``gui.core.web_profile``: it works offline, the tiles seen in the last days cached);
- Fluidtemperatur: full-period + last-year-zoom fluid temperatures (drawn by
  :func:`gui.core.plots.draw_fluid`, as in the report; each chart with the chart toolbar
  of gui.core.chart_toolbar: pan, zoom, reset, wheel zoom, crop, save).  Several systems
  of a joint run share one chart, each in its system colour;
- Thermisches Modell: the ground temperature map in the map panel the simulation results
  window has too (:class:`~gui.dialogs.results_dialog.SoilMapPanel`, batch T2): drawn
  with Matplotlib over a muted OpenStreetMap background placed in the run frame (switch
  "Background map"), the available areas as outlines, a colour bar, the depth of its
  horizontal section and a depth and extent input that recomputes only the map.

The summary card scrolls on its own beside the tabs, which are as tall as the visible
area.  The borehole markers of both maps scale with the zoom; a click highlights one.  The
header holds the switch of a joint run (:class:`~gui.dialogs.results_dialog.SystemSwitch`:
all its systems together, or one of them; the summary card, both maps and the fluid charts
follow it) and the run shown: the current results or the stored run of a scenario (its
inputs are not loaded).  A right-hand box summarizes the Sondenfeldkonfiguration from the
real result: with the soil and flow batch also the length correction of an optimization
(with a "Re-optimize fully" button that the project window runs: ``can_reoptimize`` /
``reoptimize``), each system's soil averaging, a variable flow (the inlet and outlet over
the hours the pump runs), the laminar-flow warning and the warning of peaks read only
approximately on a joint run's coarse common step (``backend.services.peak_notes``).
"""

from __future__ import annotations

import os
import tempfile

import numpy as np
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QPushButton,
    QFrame,
    QWidget,
    QTabWidget,
    QMessageBox,
    QSizePolicy,
    QToolTip,
)
from PySide6.QtCore import QCoreApplication, Qt, QUrl, QTimer, QSize
from PySide6.QtGui import QCursor
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings

from branca.element import MacroElement
from jinja2 import Template
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure

from backend.models import fluid_reference
from backend.models.peaks import month_name, peak_kind_text
from backend.services.peak_notes import peak_step_warning
from gui.core import plots
from gui.core import web_assets, web_profile
from gui.core.chart_toolbar import chart_toolbar
from gui.core.i18n import bind, note_text
from gui.core.layout import BP_STACK, QT_MAX, available_width, clear_grid, is_stacked
from gui.style import C, apply_style, chart_pt, fit_height, fit_px
from gui.widgets.controls import make_vscroll
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets import limit_report, run_notes_ui, run_source_ui
from gui.core import ui_utils
import folium
from gui.core import gui_adapter, position_export, run_cache, system_colors
from gui.dialogs.results_dialog import (
    FluidChoice,
    SoilMapContent,
    SoilMapPanel,
    SystemSwitch,
    can_save_results,
    current_free_cooling_limit,
    curve_order,
    fluid_coord,
    fluid_extremes,
    fluid_label,
    fluid_monthly_label,
    fluid_range_label,
    free_cooling_figure,
    invalid_keys,
    invalid_text,
    last_year,
    limit_note,
    load_rows,
    nan_keys,
    number_text,
    outlet_line,
    pair_text,
    plant_load_figures,
    reference_of,
    save_results,
    shown_name,
    system_chip_pixmap,
    year_end,
)
from gui.dialogs.scenarios_dialog import VersionRunCombo

_BP_FLUID = 720
_RIGHT_W = 300  # the summary card at the default text (_right_w)
# the marker classes the zoom script of a map looks for (_BoreholeMarkers)
_MARKER_CLASS = "ogs-bhe"
# the length corrections the summary card shows (the soil and flow batch): the length moved,
# or no length up to L_max keeps every limit
_CORRECTION_SHOWN = ("lengthened", "shortened", "at_max")


def _right_w() -> int:
    """The width of the summary card: :data:`_RIGHT_W` at the default text, wider with a
    larger text size (its rows, chips and buttons keep their words)."""
    return fit_px(_RIGHT_W)


def _correction_of(opt):
    """The length correction of ``opt`` in the form of a single run's
    (``metadata["length_correction"]``; a system of a joint run: its own entry,
    ``gui_adapter._plant_correction``); None when the run has none."""
    meta = getattr(opt, "metadata", None) or {}
    # pylint: disable-next=protected-access
    return gui_adapter._plant_correction(meta.get("length_correction"), meta.get("index"))


def _length_m(value) -> str:
    """A length for the card: "71", "70.7", "61.12" (without the unit)."""
    return f"{round(float(value), 2):g}"


def _correction_shown(correction) -> bool:
    """The summary card shows ``correction``: it moved the length, or no length up to L_max
    keeps every limit."""
    return bool(correction) and correction.get("status") in _CORRECTION_SHOWN \
        and correction.get("to") is not None


def _length_corrected(correction) -> bool:
    """``correction`` changed the optimizer's length."""
    if not _correction_shown(correction) or correction.get("from") is None:
        return False
    return abs(float(correction["to"]) - float(correction["from"])) > 1e-6


def _correction_value(correction) -> str:
    """"62 → 71 m" (the length kept at L_max: "150 m")."""
    to = _length_m(correction["to"])
    if _length_corrected(correction):
        return f"{_length_m(correction['from'])} → {to} m"
    return f"{to} m"


def _correction_note(correction) -> str:
    """The run note of ``correction`` (``backend.services.final_check``), in the app language;
    a system of a joint run: the notes of its own entry."""
    from backend.services.final_check import joint_correction_notes, length_correction_notes

    if "run_status" in correction:  # a system of a joint run (gui_adapter._plant_correction)
        notes = joint_correction_notes(
            {
                "status": correction.get("run_status"),
                "basis": correction.get("basis"),
                "systems": [correction],
                "joint": correction.get("joint"),
                "evaluations": correction.get("joint_evaluations"),
                "optimizer_converged": correction.get("optimizer_converged"),
            }
        )
    else:
        notes = length_correction_notes(correction)
    return "\n\n".join(notes)


def results_page_name(run) -> str:
    """The title of this page for ``run``, in the app language (decision 14, WF-06e): a run
    with an optimization "Optimization results", else "Results and borehole layout".  The
    page that opens right after a simulation is another page, "Simulation results"
    (:class:`~gui.dialogs.results_dialog.ResultsDialog`).  The project window names the page
    in the tool tip of Results (``ProjectWindow._sync_results_tip``)."""
    if run_cache.has_opt(run):
        return QCoreApplication.translate("OptResultsDialog", "Optimization results")
    return QCoreApplication.translate("OptResultsDialog", "Results and borehole layout")


def _warning_texts(value) -> list:
    """The texts of a ``final_check_warning``: a text (a single run, a system of a joint
    run, a joint run stored before the soil and flow batch), a list of "{name}: …" texts
    (a joint run) or a dict by system; each text once."""
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    items = value.values() if isinstance(value, dict) else value
    out = []
    for item in items:
        text = item.get("text") if isinstance(item, dict) else item
        if text and str(text) not in out:
            out.append(str(text))
    return out


class _BoreholeMarkers(MacroElement):
    """Leaflet script of a results map: the borehole markers (``className`` starting with
    ``ogs-bhe``) scale with the zoom, from a size that keeps neighbours apart at the
    first view (between 2 and 14 px), and a click highlights one (ring and tooltip); a
    click on the map, or on it again, clears it.  Added to the map after its markers and
    its fitted bounds."""

    _template = Template(
        """
{% macro script(this, kwargs) %}
(function () {
    var map = {{ this._parent.get_name() }};
    var markers = [];
    map.eachLayer(function (layer) {
        if (layer instanceof L.CircleMarker
                && String(layer.options.className || "").indexOf("ogs-bhe") === 0) {
            markers.push(layer);
        }
    });
    if (!markers.length) { return; }
    var zoom0 = map.getZoom();
    var points = markers.map(function (m) { return map.latLngToLayerPoint(m.getLatLng()); });
    var nearest = Infinity;
    for (var i = 0; i < points.length; i++) {
        for (var j = i + 1; j < points.length; j++) {
            var d = points[i].distanceTo(points[j]);
            if (d > 0 && d < nearest) { nearest = d; }
        }
    }
    var base = isFinite(nearest) ? Math.max(2.5, Math.min(7, 0.35 * nearest)) : 6;
    markers.forEach(function (m) {
        m._ogsScale = m.options.radius / 6.0;
        m._ogsStyle = {color: m.options.color, weight: m.options.weight,
                       fillOpacity: m.options.fillOpacity};
    });
    var selected = null;
    function radius(m) {
        var r = base * m._ogsScale * Math.pow(2, map.getZoom() - zoom0);
        return Math.max(2, Math.min(14, r));
    }
    function restyle() {
        markers.forEach(function (m) {
            if (m === selected) {
                m.setRadius(radius(m) + 3);
                m.setStyle({color: {{ this.highlight|tojson }}, weight: 3, fillOpacity: 0.95});
                m.bringToFront();
            } else {
                m.setRadius(radius(m));
                m.setStyle(m._ogsStyle);
            }
        });
    }
    markers.forEach(function (m) {
        m.on("click", function (e) {
            selected = (selected === m) ? null : m;
            restyle();
            if (selected) { m.openTooltip(); }
            L.DomEvent.stopPropagation(e);
        });
    });
    map.on("zoomend", restyle);
    map.on("click", function () { selected = null; restyle(); });
    restyle();
})();
{% endmacro %}
"""
    )

    def __init__(self):
        super().__init__()
        self._name = "BoreholeMarkers"
        self.highlight = plots.HIGHLIGHT_COLOR


class OptResultsDialog(QDialog):
    def __init__(self, parent=None, run=None):
        super().__init__(parent)
        self._host = parent  # the project window (parent() changes once this is a page)
        # the load figures of each system shown (the profile is read once; batch P1)
        self._load_cache = {}
        # the window title follows the run shown, as the page title (_apply_title)
        self.setObjectName("optResultsDialog")
        self.resize(1400, 820)
        apply_style(self, "opt_results.qss")

        # the run shown (gui.core.run_cache): by default the project window's shown run
        if run is None:
            run = getattr(parent, "_last_result", None) or {}
        self._set_run(run)
        self._rendered = set()
        self._tmp_files = []
        self._responsive_mode = None
        self._layout_ready = False
        self._fluid_canvas_1 = None
        self._fluid_canvas_2 = None
        self._fluid_panels = None  # each fluid chart with its toolbar
        self.fluid_bars = []
        self._fluid_grid = None
        self._fluid_mode = None
        # maps recomputed at another depth or extent (display only): (run id, plant) -> field
        self._map_overrides = {}
        # the temperatures of the fluid charts (kept while the tab is drawn again; the
        # systems drawn follow the switch in the header)
        self.fluid_choice = FluidChoice(horizontal=True)
        self.fluid_choice.changed.connect(self._draw_fluid_charts)
        # the ground temperature map (kept while the tab is drawn again); another depth or
        # extent of the map: only the map is calculated
        self.soil_panel = SoilMapPanel()
        self.soil_panel.fieldReady.connect(self._on_map_recomputed)
        self.soil_panel.resetRequested.connect(self._on_map_reset)
        self.soil_controls = self.soil_panel.controls

        main = QVBoxLayout(self)
        main.setContentsMargins(20, 16, 20, 16)
        main.setSpacing(12)
        self._setup_header(main)

        self.content_scroll = make_vscroll()

        self.content_container = QWidget()
        self.content_container.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.content_grid = QGridLayout(self.content_container)
        self.content_grid.setContentsMargins(0, 0, 0, 0)
        self.content_grid.setHorizontalSpacing(16)
        self.content_grid.setVerticalSpacing(16)

        self._setup_center()
        self.right_panel = self._summary_panel()

        self.content_scroll.setWidget(self.content_container)
        main.addWidget(self.content_scroll, 1)

        self._setup_footer(main)

        ui_utils.setup_dialog(self, scrollable=False, min_w=480, min_h=560)

        self._update_responsive_layout()
        self._render_current(0)  # render the first tab

    def _set_run(self, run, shown=None):
        """Read the run to show (``gui.core.run_cache``): its plants, results and notes.

        ``shown``: the system of a joint run to show (None, or one the run does not have:
        all its systems)."""
        self._run = run or {}
        last = self._run
        # a joint run of several plants: one entry per plant, the switch shows all or one
        self._plants = dict(last.get("plants") or {})
        self._shown = shown if len(self._plants) > 1 and shown in self._plants else None
        self._view_shown()
        # notes of that run (set-up and run); the same for every plant of a joint run
        self._notes = (last.get("opt_notes") if last.get("opt") is not None else None) or last.get(
            "sim_notes"
        )

    def _view_shown(self):
        """The result the summary card, the maps and the export read: the system the switch
        shows, else the run's own (a joint run: its first optimized system, else its first;
        it stands for the run when all systems are shown)."""
        last = self._run
        entry = self._plants.get(self._shown) if self._shown is not None else None
        if entry is None:
            self._sim, self._opt = last.get("sim"), last.get("opt")
            self._array_index = last.get("array_index") or 1
            self._array_states = last.get("array_states")
            name = last.get("array_name")
        else:
            self._sim, self._opt = entry.get("sim"), entry.get("opt")
            self._array_index = self._shown
            self._array_states = entry.get("array_states")
            name = entry.get("array_name") or entry.get("name")
        # the name the project shows (batch P1, V-18; the job name stays "BHE system n")
        self._array_name = shown_name(self._project(), self._array_index, name)

    def _project(self):
        """The project dict of the project window (None: not known)."""
        return system_colors.project_of(getattr(self, "_host", None)) or system_colors.project_of(
            self
        )

    def _joint(self):
        """The run shown is a joint run of several systems."""
        return len(self._plants) > 1

    def _showing_all(self):
        """The switch of a joint run shows all its systems together."""
        return self._joint() and self._shown is None

    def _entry_name(self, index):
        """The name of system ``index`` of the joint run shown (as the project shows it)."""
        entry = self._plants.get(index) or {}
        return shown_name(
            self._project(), index, entry.get("array_name") or entry.get("name") or index
        )

    # ------------------------------------------------------------------ UI
    def _setup_header(self, parent_layout):
        self.btn_back = add_back_row(parent_layout, self.reject)
        _, self._title_lbl, _, self.btn_details = add_title_details_row(
            parent_layout,
            "",
            on_details=self.open_project_details,
            margins=(0, 4, 0, 4),
            heading_name="pageHeading",
            translucent=True,
            wrap=True,
        )
        self._apply_title()
        row = QHBoxLayout()
        row.setSpacing(8)
        # a joint run: all its systems or one of them (hidden for one system)
        self.system_switch = SystemSwitch()
        self.system_switch.changed.connect(self._on_system_switched)
        row.addWidget(self.system_switch)
        # the gap after the switch (hidden with it: no indent before "Results of")
        self._switch_gap = QWidget()
        self._switch_gap.setFixedWidth(16)
        row.addWidget(self._switch_gap)
        # the run shown: the current results or a scenario's stored run
        lbl_version = QLabel()
        bind(self, lbl_version, "Results of")
        lbl_version.setObjectName("fieldLabel")
        project = getattr(self._host, "project", None)
        self.cmb_version = VersionRunCombo(
            lambda: getattr(self._host, "project", None) or project or {}, self._run
        )
        self.cmb_version.setToolTip(
            self.tr(
                "Show the results saved with a scenario; its inputs are not loaded "
                "into the project."
            )
        )
        self.cmb_version.runChosen.connect(self.show_run)
        self.cmb_version.readFailed.connect(self._version_read_failed)
        row.addWidget(lbl_version)
        row.addWidget(self.cmb_version)
        row.addStretch()
        parent_layout.addLayout(row)
        self._fill_system_switch()

    def _apply_title(self):
        """The page and window title by the run shown (decision 14, WF-06e; the same rule
        as :func:`results_page_name`): "Optimization results" for a run with an
        optimization, else "Results and borehole layout", never "Simulation results" (the
        title of the page that opens right after a simulation, ResultsDialog)."""
        if run_cache.has_opt(self._run):
            bind(self, self._title_lbl, "Optimization results")
            bind(self, self, "OptiGeoS - Optimization results", how="window")
        else:
            bind(self, self._title_lbl, "Results and borehole layout")
            bind(self, self, "OptiGeoS - Results and borehole layout", how="window")

    def _fill_system_switch(self):
        """The systems of a joint run in the switch (hidden for one system)."""
        systems = (
            [(idx, self._entry_name(idx), self._system_color(idx)) for idx in sorted(self._plants)]
            if self._joint()
            else []
        )
        self.system_switch.set_systems(systems, current=self._shown)
        self._switch_gap.setVisible(self._joint())

    def _system_color(self, index):
        """The colour of system ``index`` in the project (:mod:`gui.core.system_colors`)."""
        project = system_colors.project_of(self._host) or system_colors.project_of(self)
        return system_colors.color_of(project, index)

    def refresh_system_colors(self):
        """A system colour changed in the project window: the switch, the summary card, the
        maps and the charts."""
        self.system_switch.set_colors({idx: self._system_color(idx) for idx in self._plants})
        if self._joint():
            self._rebuild_summary()
            self._update_responsive_layout()
        self._rendered.discard("layout")
        self._rendered.discard("thermal")
        if self.tabs.currentIndex() in (0, 2):
            self._render_current(self.tabs.currentIndex())
        if self._fluid_canvas_1 is not None:
            self._draw_fluid_charts()

    def refresh_system_names(self):
        """A system was renamed in the project window (batch P1, V-18): the switch, the
        summary card, the maps and the charts show the new names."""
        self._view_shown()
        self._fill_system_switch()
        self._rebuild_summary()
        self._update_responsive_layout()
        self._rendered.clear()
        self._render_current(self.tabs.currentIndex())

    def _on_system_switched(self, index):
        """The switch of a joint run: all systems (None) or system ``index``."""
        self._shown = index if index in self._plants else None
        self._view_shown()
        self._rebuild_summary()
        self._fluid_mode = None
        self._update_responsive_layout()
        self._rendered.clear()
        self._render_current(self.tabs.currentIndex())

    def show_run(self, run):
        """Show ``run`` (a results cache: the current results or a scenario's
        stored run, :class:`VersionRunCombo`); the project and its inputs stay as they are.
        The switch keeps the system shown when the run has it (else: all systems)."""
        if run is self._run:
            return
        self._set_run(run, shown=self._shown)
        self._apply_title()
        self._fill_system_switch()
        self._rebuild_summary()
        self._fluid_canvas_1 = self._fluid_canvas_2 = self._fluid_grid = None
        self._fluid_panels = None
        self._fluid_mode = None
        self._update_responsive_layout()
        self.btn_save.setEnabled(can_save_results(self._host, self._run))
        self._rendered.clear()
        self._render_current(self.tabs.currentIndex())

    def _version_read_failed(self, name):
        QMessageBox.warning(
            self,
            self.tr("Scenarios"),
            self.tr("The results saved with %1 could not be read.").replace("%1", name),
        )

    def _rebuild_summary(self):
        """Build the summary card again (another plant, another language)."""
        old = self.right_panel
        self.right_panel = self._summary_panel()
        old.setParent(None)
        old.deleteLater()
        self._responsive_mode = None

    def _summary_panel(self):
        """The summary card (:meth:`_build_summary`) in its own vertical scroll: beside the
        tabs it is as tall as they are and scrolls when it is longer (a joint run)."""
        card = self._build_summary()
        self._summary_card = card
        scroll = make_vscroll()
        scroll.setObjectName("summaryScroll")
        scroll.setWidget(card)
        return scroll

    def _summary_width(self) -> int:
        """The width of the summary column beside the tabs: the card and a scroll bar."""
        bar = self.right_panel.verticalScrollBar().sizeHint().width() if self.right_panel else 0
        return _right_w() + max(0, int(bar))

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def _setup_footer(self, parent_layout):
        self.btn_export = QPushButton()
        bind(self, self.btn_export, "Export")
        self.btn_export.setObjectName("exportButton")
        self.btn_export.setIcon(icon("document", "#3E6313", 16))
        self.btn_export.setIconSize(QSize(16, 16))
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        fit_height(self.btn_export, 36)
        self.btn_export.clicked.connect(self._export)
        # Save: the run shown with the inputs it was calculated with, as a new scenario or over
        # a saved one
        _cancel, self.btn_save = add_dialog_footer(
            parent_layout,
            self.reject,
            self._save_results,
            spacing=8,
            extra_leading=((self.btn_export, Qt.AlignmentFlag.AlignLeft),),
        )
        self.btn_save.setEnabled(can_save_results(self._host, self._run))
        self.btn_save.setToolTip(self._save_tooltip())

    def _save_tooltip(self):
        return self.tr(
            "Save the results shown as a scenario: a new one, or over a saved one."
        )

    def _save_results(self):
        """Save: the run shown as a new scenario or over a saved one
        (``results_dialog.save_results`` asks which)."""
        save_results(self, self._host, self._run)

    def _source_text(self):
        """Which run is shown, and whether the inputs changed since ("" for no run)."""
        host = self._host
        changed = False
        # a scenario chosen above: its run is not the project's (no comparison)
        chosen = getattr(self, "cmb_version", None)
        stored = chosen is not None and chosen.chosen_version_id() is not None
        if host is not None and hasattr(host, "inputs_changed") and not stored:
            try:
                changed = bool(host.inputs_changed(self._run))
            except Exception:
                changed = False
        return run_source_ui.run_source_text(self._run, changed)

    def _setup_center(self):
        self.tabs = QTabWidget()
        self.tabs.setObjectName("resultsTabs")
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setMinimumWidth(0)
        self.tabs.setMinimumHeight(280)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self._tab_widgets = {}
        for key, caption in (
            ("layout", self.tr("Borehole layout")),
            ("fluid", self.tr("Fluid temperature")),
            ("thermal", self.tr("Thermal model")),
            # ("view3d", self.tr("3D view")),
        ):
            w = QWidget()
            QVBoxLayout(w)
            self.tabs.addTab(w, caption)
            self._tab_widgets[key] = w
        self.tabs.currentChanged.connect(self._render_current)
        self.center_panel = self.tabs

    def retranslateUi(self):
        """Update the optimization-result tab titles."""
        if getattr(self, "btn_save", None) is not None:
            self.btn_save.setToolTip(self._save_tooltip())
        if getattr(self, "cmb_version", None) is not None:
            self.cmb_version.retranslateUi()
            self.cmb_version.setToolTip(
                self.tr(
                    "Show the results saved with a scenario; its inputs are not "
                    "loaded into the project."
                )
            )
        if (
            getattr(self, "right_panel", None) is not None
            and getattr(self, "tabs", None) is not None
        ):
            # the summary rows, the status and the broken limits in the new language
            self._rebuild_summary()
            self._update_responsive_layout()
        if getattr(self, "tabs", None) is None:
            return
        # in the order of _setup_center
        captions = (
            self.tr("Borehole layout"),
            self.tr("Fluid temperature"),
            self.tr("Thermal model"),
            # self.tr("3D view"),
        )
        for i, caption in enumerate(captions[: self.tabs.count()]):
            self.tabs.setTabText(i, caption)
        # the chart texts and the hints in the new language
        self._rendered.discard("fluid")
        self._rendered.discard("thermal")
        if self.tabs.currentIndex() in (1, 2):
            self._render_current(self.tabs.currentIndex())

    def show_final_simulation(self, opt, notes=None):
        """The background simulation of ``opt``'s final layout ended: show it here.

        The project window calls it once the simulation (done, cancelled or
        failed) is applied to ``opt``; ``notes`` are the run's notes with the
        simulation's.  The shown run's fluid data is always ``opt``'s own
        simulation.  The fluid and thermal tabs are drawn again (the open one
        now, the others when opened).  False when this window shows another result.
        """
        if opt is None or opt is not self._opt:
            return False
        self._sim = (getattr(opt, "metadata", None) or {}).get("simulation")
        if notes is not None:
            self._notes = notes
        # the status rows, the broken limits and the notes button of the summary card
        self._rebuild_summary()
        self._update_responsive_layout()
        self._fluid_canvas_1 = self._fluid_canvas_2 = self._fluid_grid = None
        self._fluid_panels = None
        self._fluid_mode = None
        self._rendered.discard("fluid")
        self._rendered.discard("thermal")
        self._render_current(self.tabs.currentIndex())
        return True

    def _simulation_status(self):
        """How the simulation of the shown optimization's final layout went (None: no such run)."""
        return (getattr(self._opt, "metadata", None) or {}).get("simulation_status")

    def _sim_pending(self):
        """The final layout of the shown optimization is being simulated in the background."""
        return self._sim is None and self._simulation_status() == "pending"

    def _build_summary(self):
        self.btn_reoptimize = None  # "Re-optimize fully" (only after a length correction)
        self.btn_adopt = None  # "Adopt into the project" (a run with an optimization)
        frame = QFrame()
        frame.setObjectName("summaryCard")
        frame.setFixedWidth(_right_w())
        vl = QVBoxLayout(frame)
        vl.setContentsMargins(16, 16, 16, 16)
        vl.setSpacing(10)
        vl.setAlignment(Qt.AlignmentFlag.AlignTop)
        t = QLabel()
        bind(self, t, "Borehole field configuration")
        t.setObjectName("cardTitle")
        vl.addWidget(t)
        if self._showing_all():
            self._add_all_systems(vl)
        else:
            if self._joint():
                vl.addWidget(self._system_heading(self._array_index))
            self._add_one_system(vl)

        # which run is shown (the last calculation or a scenario), made anew
        # with the summary so it follows the language and the inputs
        source = self._source_text()
        if source:
            info = QFrame()
            info.setObjectName("infoChip")
            info_l = QHBoxLayout(info)
            info_l.setContentsMargins(10, 8, 10, 8)
            info_l.setSpacing(8)
            ico = QLabel()
            ico.setPixmap(icon("info", "#3E6313", 16).pixmap(16, 16))
            info_l.addWidget(ico, 0, Qt.AlignmentFlag.AlignTop)
            self.lbl_source = QLabel(source)
            self.lbl_source.setObjectName("hintLabel")
            self.lbl_source.setTextFormat(Qt.TextFormat.PlainText)  # version names are user text
            self.lbl_source.setWordWrap(True)
            info_l.addWidget(self.lbl_source, 1)
            vl.addWidget(info)
        # set-up notes, then run notes in a small window (the notes of the whole run)
        # (opt_results.qss has no outlineButton: the outlined footer style of chrome.qss)
        self.btn_notes = run_notes_ui.make_notes_button(lambda: self._notes, "dialogCancel")
        vl.addWidget(self.btn_notes)
        vl.addStretch()
        if self._sim is None and self._opt is None:
            note = QLabel()
            bind(self, note, "No simulation or optimization has been run yet.")
            note.setObjectName("hintLabel")
            note.setWordWrap(True)
            vl.addWidget(note)
        return frame

    @staticmethod
    def _length_text(length):
        """A borehole length: whole metres when rounded, else the decimals (a length rounded
        down is wrong); "–" when not known."""
        if not length:
            return "–"
        return f"{length:.0f} m" if abs(length - round(length)) < 1e-6 else f"{length:.2f} m"

    def _add_one_system(self, vl):
        """The summary of the result shown: one system (of a joint run, or the run's)."""
        n = self._n()
        length = self._length()
        rows = [
            (
                self.tr("Number of boreholes"),
                self.tr("%1 pcs.").replace("%1", str(n)) if n else "–",
                "",
            ),
            (self.tr("Borehole depth"), self._length_text(length), ""),
        ]
        # extraction and injection apart, their peaks (with the peak loads of a monthly
        # table) and the values per drilled metre (batch P1, WF-06b)
        figures = self._load_figures(self._array_index, self._array_states, self._sim, self._opt)
        rows += load_rows(figures)
        for name, val, tip in rows:
            vl.addWidget(self._kpi_box(name, val, tip=tip))
        self._add_outlet_rows(vl)
        self._add_flow_rows(vl, self._flow_source(self._sim, self._opt))
        self._add_checks(vl, self._sim, self._opt, self._array_index)
        self._add_rounding(vl, self._opt)
        self._add_correction(vl, self._opt)
        self._add_reoptimize(vl)
        self._add_adopt(vl)
        self._add_soil_text(vl, self._opt, self._sim)
        status = self._opt_status()
        if status is not None:
            vl.addWidget(self._status_box(status))
        if self._sim_pending():
            # the check above is the optimizer's; the simulation can still add a broken limit
            pending = QLabel(self.tr("Simulating the final layout…"))
            pending.setObjectName("hintLabel")
            pending.setWordWrap(True)
            vl.addWidget(pending)
        lines = limit_report.violation_lines(self._shown_violations(), self._array_name)
        if lines:
            vl.addWidget(self._limits_chip(lines))
        # a limit only the final check broke (a result stored before the soil and flow
        # batch: the soil averaged down to the final length; else the variable flow)
        for warning in _warning_texts(
            (getattr(self._opt, "metadata", None) or {}).get("final_check_warning")
        ):
            vl.addWidget(self._chip(note_text(warning), error=True))
        # the lowest fluid temperature against the fluid's freezing point (display only)
        level, text = gui_adapter.freezing_warning(self._sim, self._array_states)
        if level is not None:
            vl.addWidget(self._chip(text, error=level == "below"))
        # laminar flow in the borehole pipes (every flow mode; display only)
        level, text = gui_adapter.laminar_warning(self._flow_source(self._sim, self._opt))
        if level is not None:
            vl.addWidget(self._laminar_chip(text))
        # peaks at a month start read approximately on a joint run's coarse common step
        level, text = self._peak_step_warning(self._sim, self._opt)
        if level is not None:
            vl.addWidget(self._chip(text, warning=True))

    def _add_all_systems(self, vl):
        """The summary of a joint run with all its systems shown: a block per system (with
        its soil averaging and its flow), a block of the joint values, then what holds for
        the whole run (the optimization status, every broken limit, the warnings)."""
        violations = self._all_violations()
        for idx in sorted(self._plants):
            vl.addWidget(self._system_block(idx, violations))
        vl.addWidget(self._joint_block(violations))
        self._add_reoptimize(vl)
        self._add_adopt(vl)
        status = self._run_status(violations)
        if status is not None:
            vl.addWidget(self._status_box(status))
        lines = limit_report.violation_lines(violations)
        if lines:
            vl.addWidget(self._limits_chip(lines))
        # the final check's warnings: each system's own (they start with its name; a run
        # stored before the soil and flow batch has one for the whole run)
        warnings = []
        for idx in sorted(self._plants):
            meta = getattr(self._plants[idx].get("opt"), "metadata", None) or {}
            for text in _warning_texts(meta.get("final_check_warning")):
                if text not in warnings:
                    warnings.append(text)
        for text in warnings:
            vl.addWidget(self._chip(note_text(text), error=True))
        for idx in sorted(self._plants):
            entry = self._plants[idx]
            level, text = gui_adapter.freezing_warning(
                entry.get("sim"), entry.get("array_states")
            )
            if level is not None:
                vl.addWidget(
                    self._chip(f"{self._entry_name(idx)}: {text}", error=level == "below")
                )
        for idx in sorted(self._plants):
            entry = self._plants[idx]
            level, text = gui_adapter.laminar_warning(
                self._flow_source(entry.get("sim"), entry.get("opt"))
            )
            if level is not None:
                vl.addWidget(self._laminar_chip(text, self._entry_name(idx)))
        for idx in sorted(self._plants):
            entry = self._plants[idx]
            level, text = self._peak_step_warning(entry.get("sim"), entry.get("opt"))
            if level is not None:
                vl.addWidget(self._chip(f"{self._entry_name(idx)}: {text}", warning=True))

    @staticmethod
    def _peak_step_warning(sim, opt):
        """``(level, text)`` of peaks at a month start that a joint run read approximately on
        its coarse common step (``metadata["peak_step"]``: the simulation shown, else the
        optimization's final state; :func:`backend.services.peak_notes.peak_step_warning`)."""
        for result in (sim, opt):
            level, text = peak_step_warning(result)
            if level is not None:
                return level, text
        return None, ""

    def _system_heading(self, index, role=""):
        """The colour chip and the name of system ``index`` of a joint run; ``role``: how it
        was calculated, at the right ("": not shown)."""
        row = QWidget()
        row.setObjectName("systemHeading")
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        chip = QLabel()
        chip.setFixedSize(12, 12)
        chip.setPixmap(system_chip_pixmap(self._system_color(index)))
        chip.setToolTip(self._system_color(index).label())
        name = QLabel(self._entry_name(index))
        name.setObjectName("systemName")
        name.setTextFormat(Qt.TextFormat.PlainText)  # system names are user text
        name.setWordWrap(True)
        line.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addWidget(name, 1)
        if role:
            kind = QLabel(role)
            kind.setObjectName("blockLabel")
            line.addWidget(kind, 0, Qt.AlignmentFlag.AlignVCenter)
        return row

    def _system_block(self, index, violations):
        """The block of system ``index`` of a joint run with all systems shown: its
        boreholes, ground load and energy, its outlet's min / max (with a variable flow
        also the inlet's, over the hours the pump runs) and its boundary reading (red when
        it breaks its limit), how much its final length was rounded up and corrected, the
        depths its soil values were averaged down to and its variable flow."""
        entry = self._plants.get(index) or {}
        sim, opt, states = entry.get("sim"), entry.get("opt"), entry.get("array_states")
        block = QFrame()
        block.setObjectName("systemBlock")
        block.setStyleSheet(
            f"QFrame#systemBlock {{ border-left: 4px solid {self._system_color(index).line}; }}"
        )
        lay = QVBoxLayout(block)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)
        role = self.tr("optimized") if opt is not None else self.tr("simulated")
        lay.addWidget(self._system_heading(index, role))
        broken = {v.get("kind") for v in violations if v.get("index") == index}
        pos = self._positions_of(sim, opt)
        n = 0 if pos is None else int(pos.shape[0])
        length = self._length_of(sim, opt)
        lay.addWidget(
            self._pair(
                self.tr("Boreholes"),
                f"{n} × {self._length_text(length)}" if n and length else "–",
            )
        )
        # extraction and injection apart and their peaks (WF-06b)
        for name, value, tip in load_rows(self._load_figures(index, states, sim, opt)):
            lay.addWidget(self._pair(name, value, tip=tip))
        flow = self._flow_source(sim, opt)
        variable = bool(gui_adapter.flow_text(flow))
        if sim is not None:
            # the fluid temperature the system's limits apply to (batch P1, OW-01); a
            # reading that is not a number is never "met" (V-26a)
            limits = gui_adapter.run_limits(sim, opt) or {}
            ref = reference_of(limits)
            ext = fluid_extremes(sim, ref)
            invalid = self._invalid_of(index, violations, sim, opt) | nan_keys(ext, limits)
            tips = [
                self._peak_event_text(ext["min_event"]),
                self._peak_event_text(ext["max_event"]),
                self._limits_tip(limits),
            ]
            if variable:
                tips.append(self._pump_tip())
            fluid_invalid = bool(invalid & {"t_out_min", "t_out_max"})
            lay.addWidget(
                self._pair(
                    fluid_range_label(ref, ext["peaks"]),
                    pair_text(ext["min"], ext["max"], "°C"),
                    error=bool(broken & {"T_min", "T_max"}) or fluid_invalid,
                    tip="\n".join(t for t in tips if t),
                    stacked=True,
                )
            )
            notes = []
            if ref != fluid_reference.DEFAULT:
                notes.append(outlet_line(ext["outlet_min"], ext["outlet_max"]))
            if fluid_invalid:
                notes.append(invalid_text())
            for text in notes:
                note = QLabel(text)
                note.setObjectName("blockLabel")
                note.setWordWrap(True)
                lay.addWidget(note)
            inlet = self._inlet_range(sim) if variable and ref != "inlet" else None
            if inlet is not None:
                lay.addWidget(
                    self._pair(
                        self.tr("Borehole inlet min. / max. (pump running)"),
                        pair_text(inlet[0], inlet[1], "°C"),
                        tip=self._pump_tip(),
                    )
                )
            dt = (getattr(sim, "metadata", None) or {}).get("boundary_dt")
            soil_invalid = "soil_dt" in invalid
            lay.addWidget(
                self._pair(
                    self.tr("ΔT at the property boundary"),
                    number_text(dt, "K", 2),
                    error="soil" in broken or soil_invalid,
                    tip=invalid_text(soil=True) if soil_invalid else "",
                )
            )
            for row in self._check_rows(sim, opt, index):
                lay.addWidget(
                    self._pair(row["name"], row["value"], error=row["error"], tip=row["tip"])
                )
        correction = _correction_of(opt)
        rounding = (getattr(opt, "metadata", None) or {}).get("length_rounding")
        if rounding and rounding.get("step"):
            lay.addWidget(
                self._pair(
                    self._rounding_label(correction),
                    f"+{float(rounding.get('max_up') or 0.0):.2f} m",
                )
            )
        if _correction_shown(correction):
            lay.addWidget(
                self._pair(
                    self.tr("Length correction"),
                    _correction_value(correction),
                    error=correction.get("status") == "at_max",
                    tip=_correction_note(correction),
                )
            )
        for text in (self._soil_text(opt, sim), gui_adapter.flow_text(flow)):
            if text:
                note = QLabel(text)
                note.setObjectName("blockLabel")
                note.setWordWrap(True)
                lay.addWidget(note)
        return block

    def _joint_block(self, violations):
        """The block of the joint values of a joint run: its boreholes and drilled metres
        over all systems, and the soil on the hull of all areas (red when it breaks the
        limit; a note when the run did not check it)."""
        block = QFrame()
        block.setObjectName("systemBlock")
        lay = QVBoxLayout(block)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)
        head = QLabel(self.tr("All systems together"))
        head.setObjectName("systemName")
        head.setWordWrap(True)
        lay.addWidget(head)
        count, drilled = 0, 0.0
        hull = None
        for entry in self._plants.values():
            sim, opt = entry.get("sim"), entry.get("opt")
            pos = self._positions_of(sim, opt)
            length = self._length_of(sim, opt)
            if pos is not None and length:
                count += int(pos.shape[0])
                drilled += int(pos.shape[0]) * float(length)
            if hull is None:
                hull = (getattr(sim, "metadata", None) or {}).get("hull_dt")
        lay.addWidget(
            self._pair(
                self.tr("Boreholes, all systems"),
                self.tr("%1 pcs.").replace("%1", str(count)) if count else "–",
            )
        )
        lay.addWidget(
            self._pair(
                self.tr("Drilled length, all systems"), f"{drilled:.0f} m" if drilled else "–"
            )
        )
        lay.addWidget(
            self._pair(
                self.tr("Soil ΔT on the hull of all areas"),
                "–" if hull is None else f"{float(hull):.2f} K",
                error=any(v.get("kind") == "hull" for v in violations),
            )
        )
        # the hull is judged only by an optimization with a soil limit
        checked = any(
            (getattr(e.get("opt"), "metadata", None) or {}).get("soil_constraint")
            for e in self._plants.values()
        )
        if hull is not None and not checked:
            note = QLabel(
                self.tr("not checked in a simulation")
                if self._plain_simulation()
                else self.tr("not checked (no soil limit)")
            )
            note.setObjectName("blockLabel")
            note.setWordWrap(True)
            lay.addWidget(note)
        return block

    def _pair(self, name, value, error=False, tip="", stacked=False):
        """One line of a system block: a name and its value (red with ``error``); ``tip``:
        its tooltip ("": none); ``stacked``: the value under the name (a long name is never
        cut, batch P3)."""
        row = QWidget()
        row.setObjectName("blockRow")
        if tip:
            row.setToolTip(tip)
        line = QVBoxLayout(row) if stacked else QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(2 if stacked else 8)
        nlab = QLabel(name)
        nlab.setObjectName("blockLabel")
        nlab.setWordWrap(True)
        line.addWidget(nlab, 0 if stacked else 1)
        vlab = QLabel(value)
        vlab.setObjectName("blockValue")
        if error:
            vlab.setProperty("state", "error")
        line.addWidget(vlab, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        return row

    def _outlet_range(self, sim):
        """``(min, max, tip)`` of a simulation's outlet: with peak loads of a monthly table
        including the peaks (the peaks in the tooltip), else the series'."""
        extremes = plots.outlet_extremes(sim)
        if extremes is None:
            return (
                float(sim.min_mean_fluid_temperature),
                float(sim.max_mean_fluid_temperature),
                "",
            )
        tips = [
            self._peak_event_text(extremes["min_event"]),
            self._peak_event_text(extremes["max_event"]),
        ]
        return extremes["min"], extremes["max"], "\n".join(t for t in tips if t)

    def _status_box(self, status):
        """The optimization status row ("ok", "partial", "cancelled", "limits")."""
        texts = {
            "ok": self.tr("converged"),
            "partial": self.tr("not converged"),
            "cancelled": self.tr("cancelled"),
        }
        return self._kpi_box(
            self.tr("Optimization status"),
            texts.get(status) or self.tr("limits exceeded"),
            error=status == "limits",
        )

    def _limits_chip(self, lines):
        """The red note of the broken limits (one line each)."""
        chip = QFrame()
        chip.setObjectName("infoChip")
        chip.setProperty("state", "error")
        chip_l = QVBoxLayout(chip)
        chip_l.setContentsMargins(10, 8, 10, 8)
        chip_l.setSpacing(4)
        head = QLabel(
            self.tr("The simulation breaks the limits:")
            if self._plain_simulation()
            else self.tr("This layout breaks the limits:")
        )
        head.setObjectName("fieldLabel")
        head.setWordWrap(True)
        chip_l.addWidget(head)
        body = QLabel("\n".join("• " + line for line in lines))
        body.setObjectName("hintLabel")
        body.setProperty("state", "error")
        body.setTextFormat(Qt.TextFormat.PlainText)  # plant names are user text
        body.setWordWrap(True)
        chip_l.addWidget(body)
        return chip

    def _limits_tip(self, limits) -> str:
        """"Limits: T_min -3.0 °C, T_max 40.0 °C (BHE outlet (heat pump inlet))" ("" without
        fluid limits)."""
        parts = []
        if (limits or {}).get("t_min") is not None:
            parts.append("T_min " + number_text(limits["t_min"], "°C"))
        if (limits or {}).get("t_max") is not None:
            parts.append("T_max " + number_text(limits["t_max"], "°C"))
        if not parts:
            return ""
        point = str(fluid_reference.point(reference_of(limits)))
        return self.tr("Limits: %1 (%2)").replace("%1", ", ".join(parts)).replace("%2", point)

    def _invalid_of(self, index, violations, sim, opt) -> set:
        """The readings of system ``index`` that are not numbers (the "invalid" entries of
        ``violations`` and of its results' metadata; batch P1, V-26a)."""
        keys = invalid_keys({"violations": [v for v in violations or [] if isinstance(v, dict)
                                            and v.get("index") in (None, index)]})
        for result in (sim, opt):
            keys |= invalid_keys(getattr(result, "metadata", None) or {})
        return keys

    def _add_outlet_rows(self, vl):
        """Rows of the summary card for the fluid temperature the limits apply to (the final
        layout's simulation, or a simulation's; batch P1, WF-06a / OW-01): without peak loads
        its min / max in one row, with peak loads of a monthly table its min and its max
        including the peaks (the peak in the tooltip) and the series' own (the monthly mean
        loads).  Red when a limit is broken or the value is not a number, the limits in the
        tooltip, the BHE outlet's values as a second line when the limits apply elsewhere;
        then the ΔT at the property boundary.  No rows without a simulation."""
        sim = self._sim
        if sim is None:
            return
        limits = gui_adapter.run_limits(sim, self._opt) or {}
        ref = reference_of(limits)
        ext = fluid_extremes(sim, ref)
        violations = self._shown_violations()
        broken = {
            v.get("kind")
            for v in violations
            if isinstance(v, dict) and v.get("index") in (None, self._array_index)
        }
        invalid = self._invalid_of(self._array_index, violations, sim, self._opt)
        invalid |= nan_keys(ext, limits)
        variable = bool(gui_adapter.flow_text(self._flow_source(sim, self._opt)))
        tips = [self._limits_tip(limits), self._pump_tip() if variable else ""]
        elsewhere = ref != fluid_reference.DEFAULT
        if not ext["peaks"]:
            bad = bool(invalid & {"t_out_min", "t_out_max"})
            subs = [outlet_line(ext["outlet_min"], ext["outlet_max"]) if elsewhere else ""]
            if bad:
                subs.append(invalid_text())
            vl.addWidget(
                self._kpi_box(
                    fluid_range_label(ref),
                    pair_text(ext["min"], ext["max"], "°C"),
                    error=bad or bool(broken & {"T_min", "T_max"}),
                    tip="\n".join(t for t in tips if t),
                    sub="\n".join(s for s in subs if s),
                    stacked=True,
                )
            )
        else:
            for kind, key in (("min", "T_min"), ("max", "T_max")):
                bad = f"t_out_{kind}" in invalid
                subs = [outlet_line(ext[f"outlet_{kind}"]) if elsewhere else ""]
                if bad:
                    subs.append(invalid_text())
                tip = [self._peak_event_text(ext[f"{kind}_event"])] + tips
                vl.addWidget(
                    self._kpi_box(
                        fluid_label(ref, kind, True),
                        number_text(ext[kind], "°C"),
                        error=bad or key in broken,
                        tip="\n".join(t for t in tip if t),
                        sub="\n".join(s for s in subs if s),
                        stacked=True,
                    )
                )
            vl.addWidget(
                self._kpi_box(
                    fluid_monthly_label(ref),
                    pair_text(ext["series_min"], ext["series_max"], "°C"),
                    stacked=True,
                )
            )
        dt = (getattr(sim, "metadata", None) or {}).get("boundary_dt")
        soil_invalid = "soil_dt" in invalid
        if dt is not None or soil_invalid:
            limit = limits.get("dt_max")
            tip = ""
            if limit is not None:
                tip = self.tr("Limit: %1").replace("%1", number_text(limit, "K"))
            vl.addWidget(
                self._kpi_box(
                    self.tr("ΔT at the property boundary"),
                    number_text(dt, "K", 2),
                    error=soil_invalid or "soil" in broken,
                    tip=tip,
                    sub=invalid_text(soil=True) if soil_invalid else "",
                )
            )

    def _check_rows(self, sim, opt, index) -> list:
        """The free-cooling (V-23) check of a result when its run made it: ``[{"name",
        "value", "error", "tip", "note"}]`` (plain texts)."""
        meta = {}
        for result in (opt, sim):  # the final simulation's own over the optimization's
            meta.update(
                {
                    k: v
                    for k, v in ((getattr(result, "metadata", None) or {}).items())
                    if k == "free_cooling"
                }
            )
        rows = []
        free = free_cooling_figure(meta, current_free_cooling_limit(self._host, index))
        if free is not None:
            rows.append(
                {
                    "name": free["name"],
                    "value": free["share"],
                    "error": False,
                    "tip": "\n".join(t for t in (free["plain"], free["tip"]) if t),
                    "note": free["note"],
                }
            )
        return rows

    def _add_checks(self, vl, sim, opt, index):
        """Rows of the summary card: the free-cooling check (batch P1)."""
        for row in self._check_rows(sim, opt, index):
            vl.addWidget(
                self._kpi_box(
                    row["name"], row["value"], error=row["error"], tip=row["tip"], sub=row["note"]
                )
            )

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

    def _rounding_label(self, correction):
        """The name of the rounding row: the optimizer's length when the length correction
        changed it afterwards."""
        if _length_corrected(correction):
            return self.tr("Rounded up (optimizer's length)")
        return self.tr("Rounded up (final length)")

    def _add_rounding(self, vl, opt):
        """A row of the summary card: how much the final length of ``opt`` was rounded up."""
        rounding = (getattr(opt, "metadata", None) or {}).get("length_rounding")
        if rounding and rounding.get("step"):
            vl.addWidget(
                self._kpi_box(
                    self._rounding_label(_correction_of(opt)),
                    f"+{float(rounding.get('max_up') or 0.0):.2f} m",
                )
            )

    def _add_correction(self, vl, opt):
        """A row of the summary card: the length correction of ``opt`` ("62 → 71 m"; red when
        no length up to L_max keeps every limit), its run note as the tooltip.  None when
        the correction kept the length."""
        correction = _correction_of(opt)
        if _correction_shown(correction):
            vl.addWidget(
                self._kpi_box(
                    self.tr("Length correction"),
                    _correction_value(correction),
                    error=correction.get("status") == "at_max",
                    tip=_correction_note(correction),
                )
            )

    # ------------------------------------------------------------- re-optimize fully
    def _rerun_lengths(self):
        """The corrected lengths a re-optimization starts from ("71"; a joint run: those of
        its optimized systems, "106 / 85"); "" when no length correction of the run shown
        changed a length or hit L_max (no button then)."""
        if self._joint():
            opts = [self._plants[i].get("opt") for i in sorted(self._plants)]
        else:
            opts = [self._opt]
        opts = [opt for opt in opts if opt is not None]
        if not any(_correction_shown(_correction_of(opt)) for opt in opts):
            return ""
        return " / ".join(_length_m(opt.optimal_length) for opt in opts)

    def _can_reoptimize(self):
        """``(ok, reason)`` of the project window (``can_reoptimize``): the run shown can be
        optimized again; ``(False, "")`` without a project window that can."""
        check = getattr(self._host, "can_reoptimize", None)
        if not callable(check):
            return False, ""
        try:
            answer = check(self._run)
        except Exception:  # pylint: disable=broad-except
            return False, ""
        if isinstance(answer, tuple):
            return bool(answer[0]), str(answer[1] or "") if len(answer) > 1 else ""
        return bool(answer), ""

    def _add_reoptimize(self, vl):
        """The "Re-optimize fully" button: the run shown again with its corrected length as
        the reference depth of the soil values, from its layout (only after a length
        correction changed a length or hit L_max; disabled with the reason as the tooltip
        when the project window cannot run it)."""
        lengths = self._rerun_lengths()
        if not lengths:
            return
        btn = QPushButton(self.tr("Re-optimize fully"))
        btn.setObjectName("dialogCancel")  # outlined (chrome.qss)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok, reason = self._can_reoptimize()
        btn.setEnabled(ok)
        tip = self.tr(
            "Optimize again with %1 m as the reference depth for the soil values, starting "
            "from this layout. The subsurface form is not changed; the new result replaces the "
            "results shown."
        ).replace("%1", lengths)
        btn.setToolTip(reason if not ok and reason else tip)
        btn.clicked.connect(lambda _checked=False, text=lengths: self._reoptimize(text))
        self.btn_reoptimize = btn
        vl.addWidget(btn)

    def _reoptimize(self, lengths):
        """Ask, then let the project window optimize the run shown again and close."""
        title = self.tr("Re-optimize fully")
        ok, reason = self._can_reoptimize()
        if not ok:
            if reason:
                QMessageBox.information(self, title, reason)
            return
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Question)
        box.setText(
            self.tr(
                "Optimize again with %1 m as the reference depth, starting from this layout?"
                "\n\nThe subsurface form stays as it is. The new result replaces the results "
                "shown; save them as a scenario first to keep them."
            ).replace("%1", lengths)
        )
        btn_go = box.addButton(self.tr("Re-optimize"), QMessageBox.ButtonRole.AcceptRole)
        box.addButton(self.tr("Cancel"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_go)
        box.exec()
        if box.clickedButton() is not btn_go:
            return
        if self._host.reoptimize(self._run) is not False:
            self.reject()

    # ------------------------------------------------------------- adopt (batch P1, V-04)
    def _can_adopt(self):
        """``(ok, reason)`` of the project window (``can_adopt``): the optimized design of
        the run shown can be taken into the project's inputs; ``(False, "")`` without a
        project window that can (it is asked only when it has ``can_adopt``)."""
        host = self._host
        if not hasattr(host, "can_adopt"):
            return False, ""
        try:
            answer = host.can_adopt(self._run)
        except Exception:  # pylint: disable=broad-except
            return False, ""
        if isinstance(answer, tuple):
            return bool(answer[0]), str(answer[1] or "") if len(answer) > 1 else ""
        return bool(answer), ""

    def _add_adopt(self, vl):
        """The button "Adopt into the project" (outlined, below "Re-optimize fully"): the
        optimized borehole layout and length become the inputs of the system(s), and the
        calculation choice Simulation (the project window asks first: ``adopt``).  Shown for
        a run with an optimization; disabled with the reason as the tooltip when the
        project window cannot take it."""
        self.btn_adopt = None
        if not run_cache.has_opt(self._run):
            return
        btn = QPushButton(self.tr("Adopt into the project"))
        btn.setObjectName("dialogCancel")  # outlined (chrome.qss)
        btn.setAccessibleName(self.tr("Adopt into the project"))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok, reason = self._can_adopt()
        btn.setEnabled(ok)
        tip = self.tr(
            "Take the optimized borehole layout and length into the inputs of the system; its "
            "calculation choice becomes Simulation. You are asked first, and nothing is saved "
            "until you save the project."
        )
        btn.setToolTip(reason if not ok and reason else tip)
        btn.clicked.connect(self._adopt)
        self.btn_adopt = btn
        vl.addWidget(btn)

    def _adopt(self, _checked=False):
        """Let the project window take the optimized design into the project (it asks), then
        show the card again (the inputs have changed)."""
        ok, reason = self._can_adopt()
        if not ok:
            if reason:
                QMessageBox.information(self, self.tr("Adopt into the project"), reason)
            return
        adopt = getattr(self._host, "adopt", None)
        if not callable(adopt):
            return
        adopt(self._run)
        try:  # the project window may have closed this page meanwhile
            self._rebuild_summary()
            self._update_responsive_layout()
        except RuntimeError:
            pass

    # ------------------------------------------------------------- soil and flow
    def _soil_text(self, opt, sim):
        """"Soil values averaged down to: …": the depths of ``opt``'s optimization and final
        check (a system of a joint run: its own), else ``sim``'s borehole length (its own
        in a joint run); "" when not known."""
        meta = getattr(opt, "metadata", None) or {}
        # pylint: disable-next=protected-access
        averaging = gui_adapter._plant_soil_averaging(meta.get("soil_averaging"), meta.get("index"))
        depths = gui_adapter.soil_depths_text(averaging)
        if not depths and opt is None:
            average = (getattr(sim, "metadata", None) or {}).get("soil_average") or {}
            if average.get("depth") is not None:
                depths = self.tr("%1 m (borehole length)").replace(
                    "%1", f"{float(average['depth']):g}"
                )
        if not depths:
            return ""
        return self.tr("Soil values averaged down to: %1").replace("%1", depths)

    def _add_soil_text(self, vl, opt, sim):
        """A line of the summary card: the depths the soil values were averaged down to
        (``opt``'s optimization and final check, else ``sim``'s borehole length)."""
        text = self._soil_text(opt, sim)
        if text:
            label = QLabel(text)
            label.setObjectName("hintLabel")
            label.setWordWrap(True)
            vl.addWidget(label)

    @staticmethod
    def _flow_source(sim, opt):
        """The result whose ``metadata["flow"]`` the card reads: the simulation shown (an
        optimization's final layout), else the optimization (while that runs)."""
        return sim if sim is not None else opt

    def _pump_tip(self):
        return self.tr("Hours with the pump running only.")

    @staticmethod
    def _inlet_range(sim):
        """``(min, max)`` of ``sim``'s inlet over the hours the pump runs (None: not known)."""
        try:
            low, high = float(sim.min_inlet_series), float(sim.max_inlet_series)
        except (AttributeError, TypeError, ValueError):
            return None
        if not (np.isfinite(low) and np.isfinite(high)):
            return None
        return low, high

    def _add_flow_rows(self, vl, result):
        """Rows of the summary card for a variable flow (``result``'s, ``gui_adapter.flow_text``):
        the outlet's and the inlet's min / max over the hours the pump runs, and the flow
        per borehole with the share of the hours the pump is off.  Nothing for a constant
        flow."""
        text = gui_adapter.flow_text(result)
        if not text:
            return
        sim = self._sim
        # (the fluid temperature the limits apply to is a row of its own, _add_outlet_rows,
        # with the pump's hours in its tooltip; batch P1)
        ref = reference_of(gui_adapter.run_limits(sim, self._opt) or {})
        if sim is not None and ref != "inlet":
            inlet = self._inlet_range(sim)
            if inlet is not None:
                vl.addWidget(
                    self._kpi_box(
                        self.tr("Borehole inlet min. / max. (pump running)"),
                        pair_text(inlet[0], inlet[1], "°C"),
                        tip=self._pump_tip(),
                    )
                )
        label = QLabel(text)
        label.setObjectName("hintLabel")
        label.setWordWrap(True)
        vl.addWidget(label)

    def _chip(self, text, error=False, warning=False):
        """A framed note of the summary card (red with ``error``, amber with ``warning``);
        ``text`` as plain text."""
        chip = QFrame()
        chip.setObjectName("infoChip")
        if error:
            chip.setProperty("state", "error")
        elif warning:
            # amber, as the warnings of the results window (opt_results.qss has no such state)
            chip.setStyleSheet(
                f"QFrame#infoChip {{ background: {C['warn-pale']}; "
                f"border: 1px solid {C['warn-gold']}; }}"
                f"QLabel#hintLabel {{ color: {C['warn-brown']}; }}"
            )
        chip_l = QVBoxLayout(chip)
        chip_l.setContentsMargins(10, 8, 10, 8)
        body = QLabel(text)
        body.setObjectName("hintLabel")
        if error:
            body.setProperty("state", "error")
        body.setTextFormat(Qt.TextFormat.PlainText)
        body.setWordWrap(True)
        chip_l.addWidget(body)
        return chip

    def _laminar_chip(self, text, name=""):
        """The amber chip of laminar flow (batch P3, WF-06a): only "Laminar flow" (with the
        system's ``name`` in a joint run), the details ``text`` behind an (i)."""
        short = self.tr("Laminar flow")
        chip = self._chip(f"{name}: {short}" if name else short, warning=True)
        body = chip.findChild(QLabel, "hintLabel")
        body.setWordWrap(False)
        chip.layout().removeWidget(body)
        chip.layout().addWidget(with_info(body, InfoTip(str(text))))
        return chip

    def _kpi_box(self, name, val, error=False, tip="", sub="", stacked=False):
        """One row of the summary card: a name and its value (red with ``error``);
        ``tip``: its tooltip ("": none); ``sub``: a small line under them (the BHE outlet's
        values when the limits apply elsewhere, a note; batch P1); ``stacked``: the value
        under the name, so a long name (the fluid temperature's) is never cut (batch P3,
        S080 / S091)."""
        box = QFrame()
        box.setObjectName("kpiRow")
        if tip:
            box.setToolTip(tip)
        outer = QVBoxLayout(box)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(2)
        nlab = QLabel(name)
        nlab.setWordWrap(True)
        nlab.setObjectName("fieldLabel")
        vlab = QLabel(val)
        vlab.setObjectName("kpiValue")
        if error:
            vlab.setProperty("state", "error")
        if stacked:
            outer.addWidget(nlab)
            outer.addWidget(vlab, 0, Qt.AlignmentFlag.AlignRight)
        else:
            bl = QHBoxLayout()
            bl.setContentsMargins(0, 0, 0, 0)
            outer.addLayout(bl)
            bl.addWidget(nlab, 1)
            bl.addWidget(vlab, 0, Qt.AlignmentFlag.AlignRight)
        if sub:
            line = QLabel(sub)
            line.setObjectName("hintLabel")
            line.setTextFormat(Qt.TextFormat.PlainText)
            line.setWordWrap(True)
            outer.addWidget(line)
        return box

    def _shown_violations(self):
        """Limits the shown design breaks (joint run: the plant's own and the hull's first, then
        the other plants': the joint design as a whole breaks them).  Without an
        optimization: the limits the simulation checked."""
        entry = self._plants.get(self._array_index) if self._plants else None
        if entry is not None:
            return list(entry.get("violations") or [])
        if self._opt is not None:
            return list(((getattr(self._opt, "metadata", None) or {}).get("violations")) or [])
        return list(((getattr(self._sim, "metadata", None) or {}).get("violations")) or [])

    def _plain_simulation(self):
        """The shown result is a simulation (one plant, or a joint simulation)."""
        if self._opt is not None:
            return False
        return not any(e.get("opt") is not None for e in (self._plants or {}).values())

    def _opt_status(self):
        """How the shown optimization ended: "ok", "partial", "cancelled", "limits" (None: none)."""
        if self._opt is None:
            return None
        if (getattr(self._opt, "metadata", None) or {}).get("cancelled"):
            return "cancelled"
        if self._shown_violations():
            return "limits"
        return "ok" if self._opt.success else "partial"

    def _all_violations(self):
        """Every limit a joint run breaks: the hull first, then by system."""
        found = []
        for entry in self._plants.values():
            for violation in entry.get("violations") or []:
                if violation not in found:
                    found.append(violation)
        return sorted(
            found, key=lambda v: (v.get("kind") != "hull", v.get("index") or 0)
        )

    def _run_status(self, violations):
        """How a joint optimization ended (all systems shown; None: a joint simulation)."""
        opt = self._run.get("opt")
        if opt is None:
            return None
        if (getattr(opt, "metadata", None) or {}).get("cancelled"):
            return "cancelled"
        if violations:
            return "limits"
        return "ok" if opt.success else "partial"

    # ------------------------------------------------------------- responsive layout
    def _available_width(self):
        return available_width(self, self.content_scroll, margin=32)

    def _apply_panel_policies(self, stacked):
        card = self._summary_card
        if stacked:
            card.setMinimumWidth(0)
            card.setMaximumWidth(QT_MAX)
            self.right_panel.setMinimumWidth(0)
            self.right_panel.setMaximumWidth(QT_MAX)
            self.right_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
        else:
            card.setFixedWidth(_right_w())
            self.right_panel.setFixedWidth(self._summary_width())
            self.right_panel.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def _set_wide_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self.center_panel, 0, 0)
        self.content_grid.addWidget(self.right_panel, 0, 1)
        self.content_grid.setColumnStretch(0, 1)
        self.content_grid.setColumnStretch(1, 0)
        self.content_grid.setRowStretch(0, 1)

    def _set_stacked_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self.center_panel, 0, 0)
        self.content_grid.addWidget(self.right_panel, 1, 0)
        self.content_grid.setColumnStretch(0, 1)
        self.content_grid.setRowStretch(0, 1)
        self.content_grid.setRowStretch(1, 0)

    def _constrain_to_viewport(self):
        vw = self._available_width()
        if vw <= 0:
            return
        self.content_container.setMinimumWidth(0)
        self.content_container.setMaximumWidth(vw)
        spacing = self.content_grid.horizontalSpacing() or 14
        if self._responsive_mode == "stacked":
            chart_w = max(160, vw)
        else:
            chart_w = max(160, vw - self._summary_width() - spacing)
        self.center_panel.setMinimumWidth(0)
        self.center_panel.setMaximumWidth(chart_w)
        self._constrain_heights()

    def _constrain_heights(self):
        """The tabs are as tall as the visible area (a map or chart ends above its lower
        edge); beside them the summary card scrolls in its own column.  Stacked: the card
        keeps its full height below the tabs and the page scrolls as a whole."""
        view_h = self.content_scroll.viewport().height()
        if view_h <= 0:
            return
        height = max(view_h, 280, self.center_panel.minimumSizeHint().height())
        self.center_panel.setMinimumHeight(height)
        self.center_panel.setMaximumHeight(height)
        if self._responsive_mode == "stacked":
            self.right_panel.setMinimumHeight(self._summary_card.sizeHint().height())
            self.right_panel.setMaximumHeight(QT_MAX)
        else:
            self.right_panel.setMinimumHeight(0)
            self.right_panel.setMaximumHeight(height)

    def _update_responsive_layout(self):
        stacked = is_stacked(self._available_width(), BP_STACK)
        mode = "stacked" if stacked else "wide"
        if mode != self._responsive_mode:
            self._responsive_mode = mode
            self._apply_panel_policies(stacked)
            if stacked:
                self._set_stacked_layout()
            else:
                self._set_wide_layout()
            self.center_panel.show()
            self.right_panel.show()
        self._constrain_to_viewport()
        self._arrange_fluid_charts()

    def _arrange_fluid_charts(self):
        if self._fluid_grid is None or not self._fluid_panels:
            return
        width = self.center_panel.maximumWidth()
        if width <= 0 or width > 100000:
            width = self._available_width()
        mode = "stacked" if width < _BP_FLUID else "wide"
        if mode == self._fluid_mode and self._fluid_grid.count():
            return
        self._fluid_mode = mode
        clear_grid(self._fluid_grid)
        first, second = self._fluid_panels
        if mode == "stacked":
            self._fluid_grid.addWidget(first, 0, 0)
            self._fluid_grid.addWidget(second, 1, 0)
            self._fluid_grid.setRowStretch(0, 1)
            self._fluid_grid.setRowStretch(1, 1)
            self._fluid_grid.setColumnStretch(0, 1)
        else:
            self._fluid_grid.addWidget(first, 0, 0)
            self._fluid_grid.addWidget(second, 0, 1)
            self._fluid_grid.setColumnStretch(0, 1)
            self._fluid_grid.setColumnStretch(1, 1)
            self._fluid_grid.setRowStretch(0, 1)
        first.show()
        second.show()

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

    # ------------------------------------------------------------- data
    @staticmethod
    def _positions_of(sim, opt):
        """The positions [m] of a result: the optimized layout, else the simulated one."""
        if opt is not None:
            return np.asarray(opt.optimal_positions, dtype=float)
        if sim is not None:
            return np.asarray(sim.positions, dtype=float)
        return None

    @staticmethod
    def _length_of(sim, opt):
        """The borehole length [m] of a result (None: no result)."""
        if opt is not None:
            return float(opt.optimal_length)
        if sim is not None:
            return float(sim.length)
        return None

    def _positions_metric(self):
        return self._positions_of(self._sim, self._opt)

    def _length(self):
        return self._length_of(self._sim, self._opt)

    def _n(self):
        p = self._positions_metric()
        return int(p.shape[0]) if p is not None else 0

    def _load_figures(self, index, states, sim, opt):
        """The load figures of system ``index`` (its inputs ``states``, its results ``sim`` /
        ``opt``; :func:`gui.dialogs.results_dialog.plant_load_figures`: the first year of
        its ground load as the run read it, extraction and injection apart, and per drilled
        metre; batch P1, WF-06b); None when not known.  Kept per run and system."""
        cache = self._load_cache
        key = (self._run.get("run_id"), index, id(sim), id(opt))
        if key not in cache:
            cache[key] = plant_load_figures(self._run, self._host, index, states, sim, opt)
        return cache[key]

    # ------------------------------------------------------------- render
    def _clear_tab(self, name):
        w = self._tab_widgets[name]
        lay = w.layout()
        # the widgets kept across redraws are taken out, never deleted
        kept = (getattr(self, "soil_panel", None), getattr(self, "fluid_choice", None))
        while lay.count():
            it = lay.takeAt(0)
            wd = it.widget()
            if wd is None:
                continue
            if any(wd is widget for widget in kept if widget is not None):
                wd.setParent(None)
                continue
            wd.deleteLater()
        return lay

    def _render_current(self, index):
        name = ("layout", "fluid", "thermal", "view3d")[index]
        if name in self._rendered:
            return
        self._rendered.add(name)
        try:
            if name == "layout":
                self._render_positions()
            elif name == "fluid":
                self._render_fluid()
            elif name == "thermal":
                self._render_thermal()
            # elif name == "view3d":
            #     self._render_3d()
        except Exception as exc:
            lay = self._clear_tab(name)
            lay.addWidget(QLabel(self.tr("Display is not available:\n%1").replace("%1", str(exc))))

    def _no_data_label(self, lay, text=""):
        lbl = QLabel(text or self.tr("No results yet."))
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setObjectName("hintLabel")
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

    def _pilots(self):
        """Pilot flags of the shown positions (see :func:`gui_adapter.pilot_flags`)."""
        return gui_adapter.pilot_flags(self._n(), opt=self._opt, array_states=self._array_states)

    def _add_bhe_markers(self, m, lonlat, radius, color, *, pilots=None, name="", faded=False):
        """BHE markers (semi-transparent; they scale with the zoom and a click highlights one,
        :class:`_BoreholeMarkers`); pilot boreholes in purple with their own tooltip.

        ``pilots``: their flags (None: those of the result shown); ``name``: the system
        before each tooltip ("": none); ``faded``: paler, without pilots (the other systems
        of a joint run).  Returns the number of pilot boreholes drawn (for the legend)."""
        if pilots is None:
            pilots = self._pilots()
        flags = [False] * len(lonlat) if faded else [bool(p) for p in pilots][: len(lonlat)]
        flags += [False] * (len(lonlat) - len(flags))
        pilot_text = self.tr("Pilot borehole")
        for i, (lon, lat) in enumerate(lonlat):
            tip = f"BHE-{i + 1}" + (f" · {pilot_text}" if flags[i] else "")
            folium.CircleMarker(
                [lat, lon],
                radius=radius,
                color="black",
                weight=0.8,
                opacity=0.5 if faded else 1.0,
                fill=True,
                fill_color=gui_adapter.PILOT_COLOR if flags[i] else color,
                fill_opacity=0.33 if faded else 0.65,
                class_name=_MARKER_CLASS + "-other" if faded else _MARKER_CLASS,
                tooltip=f"{name} · {tip}" if name else tip,
            ).add_to(m)
        return sum(flags)

    def _pilot_legend(self, m, count):
        """The legend of the pilot boreholes on a map (none without)."""
        if count:
            label = f"{self.tr('Pilot boreholes')} ({count})"
            m.get_root().html.add_child(folium.Element(gui_adapter.pilot_legend_html(label)))

    def _positions_lonlat(self):
        """Shown positions in lon/lat, placed with the frame of the run that made them."""
        pos = self._positions_metric()
        if pos is None or pos.shape[0] == 0:
            return None
        source = self._opt if self._opt is not None else self._sim
        return gui_adapter.result_lonlat(source, pos)  # (N,2) lon,lat

    def _system_layers(self):
        """The systems of a joint run on a map: ``[(index, name, lonlat, pilots)]`` in
        system order (a system without positions is left out)."""
        layers = []
        for idx, entry in sorted(self._plants.items()):
            sim, opt = entry.get("sim"), entry.get("opt")
            pos = self._positions_of(sim, opt)
            if pos is None or not len(pos):
                continue
            pos = pos.reshape(-1, 2)
            source = opt if opt is not None else sim
            pilots = gui_adapter.pilot_flags(
                len(pos), opt=opt, array_states=entry.get("array_states")
            )
            lonlat = gui_adapter.result_lonlat(source, pos)
            layers.append((idx, self._entry_name(idx), lonlat, pilots))
        return layers

    @staticmethod
    def _new_map(lonlat):
        """An OpenStreetMap map around ``lonlat`` (its web libraries bundled with the app)."""
        clat = float(np.mean(lonlat[:, 1]))
        clon = float(np.mean(lonlat[:, 0]))
        web_assets.use_local_folium_assets()
        return folium.Map(
            location=[clat, clon], zoom_start=19, tiles="OpenStreetMap", control_scale=True
        )

    @staticmethod
    def _fit(m, lonlat):
        """Fit the map's view to ``lonlat`` (more than one point)."""
        if lonlat.shape[0] > 1:
            m.fit_bounds(
                [
                    [float(lonlat[:, 1].min()), float(lonlat[:, 0].min())],
                    [float(lonlat[:, 1].max()), float(lonlat[:, 0].max())],
                ]
            )

    def _render_positions(self):

        lay = self._clear_tab("layout")
        if self._showing_all():
            # every system of a joint run in its colour (the dark shade), pilots in purple
            layers = self._system_layers()
            if not layers:
                self._no_data_label(lay)
                return
            every = np.vstack([lonlat for _idx, _name, lonlat, _pilots in layers])
            m = self._new_map(every)
            pilots = 0
            for idx, name, lonlat, flags in layers:
                color = self._system_color(idx).line
                pilots += self._add_bhe_markers(m, lonlat, 6, color, pilots=flags, name=name)
            self._pilot_legend(m, pilots)
            self._fit(m, every)
            m.add_child(_BoreholeMarkers())  # after the markers and the fitted view
            lay.addWidget(self._web_from_folium(m))
            return
        lonlat = self._positions_lonlat()
        if lonlat is None:
            self._no_data_label(lay)
            return
        m = self._new_map(lonlat)
        # the other plants of a joint run, in their system colours (the "area" shade)
        bounds = [lonlat]
        for idx, name, other, _flags in self._system_layers() if self._joint() else []:
            if idx == self._array_index:
                continue
            for number, (lon, lat) in enumerate(other, start=1):
                folium.CircleMarker(
                    [lat, lon],
                    radius=5,
                    color="black",
                    weight=0.8,
                    fill=True,
                    fill_color=self._system_color(idx).area,
                    fill_opacity=0.6,
                    class_name=_MARKER_CLASS + "-other",
                    tooltip=f"{name} · BHE-{number}",
                ).add_to(m)
            bounds.append(other)
        self._pilot_legend(m, self._add_bhe_markers(m, lonlat, 6, "#FF0000"))
        self._fit(m, np.vstack(bounds))
        m.add_child(_BoreholeMarkers())  # after the markers and the fitted view
        lay.addWidget(self._web_from_folium(m))

    def _map_key(self):
        """The key of a recomputed map: the run and its plant (a joint run: one shared map)."""
        plant = None if self._plants else self._array_index
        return (self._run.get("run_id"), plant)

    def _map_sim(self):
        """The simulation whose ground temperature map is shown: a joint run's shared map
        (every system's simulation carries it), else the result shown's."""
        if not self._joint():
            return self._sim
        if self._run.get("sim") is not None:
            return self._run["sim"]
        return next(
            (e["sim"] for _i, e in sorted(self._plants.items()) if e.get("sim") is not None),
            None,
        )

    def _map_target(self):
        """``(plant, states)`` whose map settings the map input starts from: a joint run's
        shared map is the run's (buffer and mesh of its first optimized system, else its
        first: ``gui_adapter.build_multi_system_config``), whatever system is shown."""
        if self._joint():
            return self._run.get("array_index") or 1, self._run.get("array_states")
        return self._array_index, self._array_states

    def _shown_field(self):
        """``(field, recomputed)``: the ground temperature map shown (one recomputed at
        another depth or extent, else the simulation's own)."""
        override = self._map_overrides.get(self._map_key())
        if override is not None:
            return override, True
        return getattr(self._map_sim(), "soil_field", None), False

    def _on_map_recomputed(self, field):
        """A map at another depth or extent (display only) replaces the one shown."""
        self._map_overrides[self._map_key()] = field
        self._rendered.discard("thermal")
        self._render_current(self.tabs.currentIndex())

    def _on_map_reset(self):
        """Show the run's own map again."""
        self._map_overrides.pop(self._map_key(), None)
        self._rendered.discard("thermal")
        self._render_current(self.tabs.currentIndex())

    def _map_areas(self, georef):
        """The available areas on the map: the system shown ("Available area"), or every
        system of a joint run in its colour (the others faded while one is shown)."""
        if self._joint():
            systems = [
                (
                    entry.get("array_states"),
                    self._system_color(idx).line,
                    self._entry_name(idx),
                    self._shown is not None and idx != self._shown,
                )
                for idx, entry in sorted(self._plants.items())
            ]
        else:
            systems = [
                (self._array_states, self._system_color(self._array_index).line, None, False)
            ]
        return self.soil_panel.make_areas(georef, systems)

    def _map_boreholes(self, n):
        """``(pilots, own, names)`` over the ``n`` boreholes of the map: the pilot flags,
        a joint run's mask of the system shown (None: all shown) and the names; Nones
        when the counts do not match the map."""
        if not self._joint():
            if self._n() != n:
                return None, None, None
            return self._pilots(), None, [f"BHE-{i + 1}" for i in range(n)]
        pilots, own, names = [], [], []
        for idx, entry in sorted(self._plants.items()):
            sim, opt = entry.get("sim"), entry.get("opt")
            pos = self._positions_of(sim, opt)
            count = 0 if pos is None else len(pos.reshape(-1, 2))
            pilots += list(
                gui_adapter.pilot_flags(count, opt=opt, array_states=entry.get("array_states"))
            )
            own += [idx == self._shown] * count
            name = self._entry_name(idx)
            names += [f"{name} · BHE-{i + 1}" for i in range(count)]
        if len(names) != n:
            return None, None, None
        return pilots, (own if self._shown is not None else None), names

    def _render_thermal(self):
        """The ground temperature map (:class:`SoilMapPanel`, kept across redraws)."""
        self._detach(self.soil_panel, "thermal")
        lay = self._clear_tab("thermal")
        sf, recomputed = self._shown_field()
        map_sim = self._map_sim()
        pending = (
            sf is None
            and self._sim_pending()
            and (getattr(self._opt, "metadata", None) or {}).get("soil_map", True)
        )
        if pending:
            # the soil map comes from the simulation of the final layout, still running
            hint = QLabel(
                self.tr(
                    "Simulating the final layout… The soil temperature map appears here when it "
                    "is done."
                )
            )
            hint.setObjectName("hintLabel")
            hint.setWordWrap(True)
            lay.addWidget(hint)
        if map_sim is None:
            if not pending:
                self._no_data_label(
                    lay, self.tr("No ground temperature field (only after a simulation).")
                )
            else:
                lay.addStretch(1)
            return
        # another depth or extent of the map: only the map is calculated again
        plant, states = self._map_target()
        georef = (getattr(map_sim, "metadata", None) or {}).get("georef")
        content = SoilMapContent(
            field=sf,
            georef=georef,
            areas=[],
            run=self._run,
            plant=plant,
            states=states,
            recomputed=recomputed,
        )
        if sf is not None:
            n = len(np.asarray(sf.positions, dtype=float).reshape(-1, 2))
            content.areas = self._map_areas(georef)
            content.pilots, content.own, content.names = self._map_boreholes(n)
        lay.addWidget(self.soil_panel, 1)
        self.soil_panel.show()
        self.soil_panel.set_content(content)

    def _no_simulation_text(self):
        """Why the shown result has no fluid temperatures."""
        status = self._simulation_status()
        if status == "pending":
            return self.tr(
                "Simulating the final layout… The fluid temperatures appear here when it is done."
            )
        if status == "run_cancelled":
            return self.tr(
                "The optimization was cancelled, so its last layout was not simulated "
                "and there are no fluid temperatures."
            )
        if status == "cancelled":
            return self.tr(
                "The simulation of the final layout was cancelled, so there are no fluid "
                "temperatures."
            )
        if status == "failed":
            return self.tr(
                "The simulation of the final layout failed, so there are no fluid "
                "temperatures. See the notes for the reason."
            )
        return self.tr("Fluid temperatures are available only after a simulation.")

    def _detach(self, widget, tab):
        """Take ``widget`` (kept across redraws) out of ``tab`` before the tab is cleared."""
        layout = self._tab_widgets[tab].layout()
        if layout.indexOf(widget) >= 0:
            layout.removeWidget(widget)
        widget.setParent(None)

    def _fluid_entries(self):
        """The systems the fluid charts draw: ``[(index, name, simulation, limits)]``.

        A joint run: the systems the switch shows (all, or one) that have a simulation;
        else the result shown."""
        if self._joint():
            shown = sorted(self._plants) if self._shown is None else [self._shown]
            out = []
            for idx in shown:
                entry = self._plants.get(idx) or {}
                sim = entry.get("sim")
                if sim is None:
                    continue
                limits = gui_adapter.run_limits(sim, entry.get("opt")) or {}
                out.append((idx, self._entry_name(idx), sim, limits))
            return out
        if self._sim is None:
            return []
        limits = gui_adapter.run_limits(self._sim, self._opt) or {}
        return [(self._array_index, str(self._array_name or ""), self._sim, limits)]

    def _render_fluid(self):
        self._detach(self.fluid_choice, "fluid")
        lay = self._clear_tab("fluid")
        if not self._fluid_entries():
            self._no_data_label(lay, self._no_simulation_text())
            return
        lay.addWidget(self.fluid_choice)

        fig1 = Figure(figsize=(6.0, 3.4), dpi=100)
        fig2 = Figure(figsize=(6.0, 3.4), dpi=100)
        self._fluid_canvas_1 = FigureCanvas(fig1)
        self._fluid_canvas_2 = FigureCanvas(fig2)
        for canvas in (self._fluid_canvas_1, self._fluid_canvas_2):
            canvas.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            canvas.setMinimumSize(0, 200)

        host = QWidget()
        host.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self._fluid_grid = QGridLayout(host)
        self._fluid_grid.setContentsMargins(0, 0, 0, 0)
        self._fluid_grid.setHorizontalSpacing(8)
        self._fluid_grid.setVerticalSpacing(10)
        self._fluid_mode = None

        # each chart with the chart toolbar of the other results windows (pan, zoom,
        # reset, crop, save; wheel zoom and double-click reset on the chart)
        panels, self.fluid_bars = [], []
        for canvas in (self._fluid_canvas_1, self._fluid_canvas_2):
            panel = QWidget()
            panel.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            column = QVBoxLayout(panel)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(2)
            bar = chart_toolbar(canvas, panel, coordinates=False)
            column.addWidget(bar)
            column.addWidget(canvas, 1)
            self._bind_chart_hover(canvas)
            panels.append(panel)
            self.fluid_bars.append(bar)
        self._fluid_panels = tuple(panels)
        lay.addWidget(host, 1)
        self._draw_fluid_charts()
        self._arrange_fluid_charts()

    def _draw_fluid_charts(self):
        """Draw both fluid charts (:func:`gui.core.plots.draw_fluid`): the entire period and
        the last year with values; one system by temperature colours, several each in its
        system colour."""
        if self._fluid_canvas_1 is None or self._fluid_canvas_2 is None:
            return
        entries = self._fluid_entries()
        many = len(entries) > 1
        self.fluid_choice.set_many(many)
        curves, limits = [], []
        for idx, name, sim, lim in entries:
            color = self._system_color(idx).line if many else None
            curves.append(plots.FluidCurves(plots.fluid_series(sim), name if many else "", color))
            limits.append(lim)
        # where the limits apply (batch P1, OW-01): named at the limit lines, that curve
        # drawn on top (systems with different points: neither)
        refs = {reference_of(lim) for lim in limits}
        ref = refs.pop() if len(refs) == 1 else None
        texts = {
            "inlet": self.tr("Borehole inlet"),
            "outlet": self.tr("Borehole outlet"),
            "mean": self.tr("Mean temperature"),
            "time": self.tr("Time [a]"),
            "temperature": self.tr("Temperature [°C]"),
            # the markers at the peak loads of a monthly table
            "outlet_peak": self.tr("Outlet at peak load"),
            "inlet_peak": self.tr("Inlet at peak load"),
        }
        kinds = self.fluid_choice.kinds()
        fig1 = self._fluid_canvas_1.figure
        fig2 = self._fluid_canvas_2.figure
        fig1.clear()
        fig2.clear()
        # both charts as the report draws them (batch P1, V-09): the y label on both, the
        # legend below the plot (never over the curves), the last year by month; a saved
        # chart has all of it
        for fig in (fig1, fig2):
            fig.set_layout_engine("constrained")
            plots.keep_frame_on_zoom(fig)  # zooming keeps the frame fixed
        ax1 = fig1.add_subplot(111)
        ax2 = fig2.add_subplot(111)
        options = {
            "texts": texts,
            "kinds": kinds,
            "limits": limits,
            "legend": False,
            "labels": True,
            "order": curve_order(ref) if ref is not None else plots.FLUID_KINDS,
            "limit_note": limit_note(ref) if ref is not None else None,
        }
        plots.draw_fluid(ax1, curves, title=self.tr("Entire simulation period"), **options)
        # the last year with values (a plant of a joint run may stop earlier)
        ends = [plots.valid_span(c.series)[1] for c in curves]
        t_end = max(ends) if ends else 0.0
        year = last_year(t_end)
        plots.draw_fluid(
            ax2,
            curves,
            span=(t_end - 1, t_end),
            widths=(0.8, 1.0),
            title=self.tr("Zoom: last year (year %1)").replace("%1", str(year)),
            **options,
        )
        plots.month_axis(
            ax2, year_end(t_end), self.tr("Month of year %1").replace("%1", str(year))
        )
        for fig, ax in ((fig1, ax1), (fig2, ax2)):
            self._legend_below(fig, ax)
            # the cursor text (the tooltip of the chart): one line (B-02)
            ax.format_coord = fluid_coord
        self._fluid_canvas_1.draw_idle()
        self._fluid_canvas_2.draw_idle()

    @staticmethod
    def _legend_below(fig, ax):
        """The legend of ``ax`` below the plot, in the figure's own space (constrained
        layout), so it never covers a curve; none without named lines."""
        handles, labels = ax.get_legend_handles_labels()
        if not handles:
            return
        fig.legend(
            handles,
            labels,
            loc="outside lower center",
            ncols=min(3, len(handles)),
            fontsize=chart_pt(7),
            frameon=False,
        )

    def _bind_chart_hover(self, canvas):
        def _on_move(event):
            if event.inaxes and event.xdata is not None and event.ydata is not None:
                QToolTip.showText(
                    QCursor.pos(), event.inaxes.format_coord(event.xdata, event.ydata), canvas
                )
            else:
                QToolTip.hideText()

        canvas.mpl_connect("motion_notify_event", _on_move)

    # Kept for a later 3D view (the "view3d" tab is commented out above); no caller.
    # def _render_3d(self):
    #     import plotly.graph_objects as go
    #     lay = self._clear_tab("view3d")
    #     pos = self._positions_metric()
    #     if pos is None or pos.shape[0] == 0:
    #         self._no_data_label(lay)
    #         return
    #     length = self._length() or 100.0
    #     fig = go.Figure()
    #     for i, (x, y) in enumerate(pos):
    #         fig.add_trace(go.Scatter3d(
    #             x=[x, x], y=[y, y], z=[0, -length], mode="lines+markers",
    #             line=dict(color="#D32F2F", width=6), marker=dict(size=[4, 0]),
    #             name=f"BHE-{i + 1}",
    #             hovertemplate=f"BHE-{i+1}<br>Tiefe %{{z:.0f}} m<extra></extra>",
    #         ))
    #     fig.update_layout(margin=dict(l=0, r=0, t=0, b=0), showlegend=False,
    #                       scene=dict(aspectmode="data", xaxis_title="x [m]",
    #                                  yaxis_title="y [m]", zaxis_title="Tiefe [m]"))
    #     path = tempfile.NamedTemporaryFile(delete=False, suffix="_3d.html").name
    #     self._tmp_files.append(path)
    #     fig.write_html(path, include_plotlyjs="cdn")
    #     view = self._make_web_view()
    #     view.load(QUrl.fromLocalFile(path))
    #     lay.addWidget(view)

    @staticmethod
    def _make_web_view():
        """A web view of the map profile (persistent tile cache, ``gui.core.web_profile``)
        whose local page may load the bundled libraries and fetch the OSM tiles, as the
        project panel and the System configuration maps."""
        view = QWebEngineView()
        # before view.settings(): these settings belong to the page
        web_profile.use_map_profile(view)
        s = view.settings()
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
        s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        view.setMinimumWidth(0)
        view.setMinimumHeight(260)
        view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        return view

    def _web_from_folium(self, m):
        path = tempfile.NamedTemporaryFile(delete=False, suffix="_map.html").name
        self._tmp_files.append(path)
        m.save(path)
        view = self._make_web_view()
        view.load(QUrl.fromLocalFile(path))
        return view

    # ------------------------------------------------------------- export
    def _system_name(self, index, name=None):
        """The name of system ``index`` in the export: as the project shows it (batch P1,
        V-18), else its own name, else "BHE system N"."""
        fallback = name or self.tr("BHE system %1").replace("%1", str(index))
        return shown_name(self._project(), index, fallback)

    def _export_systems(self):
        """The systems whose boreholes the export writes: the shown one, and for a joint run
        every other system of the run (in system order), each with its length and pilots."""
        systems = []
        lonlat = self._positions_lonlat()
        if lonlat is not None:
            systems.append(
                (
                    self._array_index,
                    position_export.SystemPositions(
                        self._system_name(self._array_index, self._array_name),
                        lonlat,
                        length=self._length(),
                        pilots=self._pilots(),
                    ),
                )
            )
        for idx, entry in sorted(self._plants.items()):
            src = entry.get("opt") or entry.get("sim")
            if idx == self._array_index or src is None:
                continue
            pos = getattr(src, "optimal_positions", None)
            if pos is None:
                pos = getattr(src, "positions", None)
            if pos is None or not len(pos):
                continue
            pos = np.asarray(pos, dtype=float).reshape(-1, 2)
            length = getattr(src, "optimal_length", None)
            if length is None:
                length = getattr(src, "length", None)
            pilots = gui_adapter.pilot_flags(
                len(pos), opt=entry.get("opt"), array_states=entry.get("array_states")
            )
            name = self._system_name(idx, entry.get("array_name") or entry.get("name"))
            systems.append(
                (
                    idx,
                    position_export.SystemPositions(
                        name,
                        gui_adapter.result_lonlat(src, pos),
                        length=None if length is None else float(length),
                        pilots=pilots,
                    ),
                )
            )
        return [system for _, system in sorted(systems, key=lambda item: item[0])]

    def _export(self):
        """Export the borehole positions (every system of a joint run) in a chosen CRS
        (:func:`gui.core.position_export.export_positions`: CRS, file, message)."""
        systems = self._export_systems()
        if not systems:
            QMessageBox.information(self, self.tr("Export"), self.tr("No borehole positions."))
            return
        position_export.export_positions(self, systems, base_name="sonden", directory=os.getcwd())

    def done(self, result):
        """Stop the background map, wait for a map being recomputed and delete temporary
        map files, then close (Back, Close and Esc end here)."""
        self.soil_panel.wait_done()
        for p in self._tmp_files:
            try:
                os.unlink(p)
            except OSError:
                pass
        super().done(result)
