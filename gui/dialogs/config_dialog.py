# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
import copy
import json
import logging
import math
import os
import tempfile
import threading
import folium
from branca.element import MacroElement
from folium.elements import JSCSSMixin
from folium.template import Template
import geopandas as gpd
from shapely.geometry import Point, shape
from shapely.ops import unary_union

from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
    QHeaderView,
    QFileDialog,
    QMessageBox,
    QTabWidget,
    QSizePolicy,
)
from PySide6.QtCore import (
    Qt,
    QCoreApplication,
    QEvent,
    QSize,
    QUrl,
    QTimer,
    Signal,
    QObject,
    Slot,
    QFile,
    QIODevice,
)
from PySide6.QtGui import QBrush, QColor

from gui.core.i18n import bind
from gui.core.i18n import normalize as normalize_language
from gui.core import settings
from gui.widgets.controls import classify_number, field_note, mark_input
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings
from PySide6.QtWebChannel import QWebChannel

from gui.core import paths
from gui.core import crs, geo
from gui.core import gui_adapter, plausibility, system_colors
from gui.core import web_assets, web_profile
from gui.core.flow_direction import azimuth_of_math, math_of_azimuth
from gui.core.groundwater import GROUNDWATER_INFO_KEYS
from gui.core.numbers import JS_NUMBER_REGEX
from gui.core.gui_adapter import (
    PILOT_FLAG,
    SENSOR_SPACING,
    SENSOR_SPREAD,
    is_pilot_row,
    max_bhe_layout,
    place_sensor_points,
    sensor_status,
    snap_sensor_points,
    warm_up_max_layout,
)
from gui.widgets import run_log_ui
from gui.core.layout import (
    QT_MAX,
    available_width,
    clear_grid,
    header_mode,
    layout_mode,
)
from gui.style import apply_style, fit_px, scale_px
from gui.widgets.status_button import style_button
from gui.widgets.controls import make_vscroll
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip, with_info
from gui.widgets.page_chrome import (
    add_back_row,
    add_title_details_row,
    open_project_details,
)
from gui.widgets.dialog_footer import add_dialog_footer
from gui.widgets.leave_guard import GuardedForm
from gui.dialogs.table_popup import DeletableTableWidget, _TablePopup
from gui.core import ui_utils
from gui.widgets.project_header import arrange_project_header

_log = logging.getLogger(__name__)

# Width of the left column (buttons and distances) at the font sizes of the style files;
# shown wider with the text (scale_px), and wider still when a button text needs it
# (_left_width): no button text is cut.  It scrolls on its own when it is taller than the
# page (the map and the table keep the window's height).
_LEFT_W = 236
# the left column shows at least this much before it scrolls
_LEFT_MIN_H = 160
# action buttons, at the default text size (fit_px); 34 (was 40) and the tighter spacing of
# the column keep the page from scrolling on a 1366 × 768 screen (batch T3)
_BTN_H = 34
_INPUT_W = 64  # distance and depth inputs, at the default text size (fit_px)
_INPUT_H = 32
_TABLE_MIN = 240
# Exact (lat, lon) of a BHE behind the X/Y text that the table shows rounded to cm.
_EXACT_ROLE = Qt.ItemDataRole.UserRole + 1

# Styles for the map add-ons below (BHE markers, grid, edit tools, messages).  The tool
# buttons' rule names ".leaflet-touch .leaflet-bar a.og-tool": more specific than
# leaflet.css (".leaflet-touch .leaflet-bar a { width: 30px }"), which folium writes after
# this style; the buttons grow with their text and never wrap (batch P1, PE-19 / B-01).
_MAP_CSS = """
<style>
.og-grid { position: absolute; left: 0; top: 0; pointer-events: none; }
.og-bhe { background: #FF0000; border: 1px solid #000; border-radius: 50%; box-sizing: border-box; }
.og-bhe.og-pilot { background: #7C3AED; }
.og-bhe.og-out { background: #F59E0B; border: 2px solid #B91C1C; }
.og-pilot-editing .og-bhe { cursor: pointer; }
.og-bhe.og-sel { box-shadow: 0 0 0 3px #2563EB; }
.og-basemap { background: #FFFFFF; padding: 6px 10px; font: 600 12px sans-serif; color: #0F172A;
    cursor: pointer; display: flex; align-items: center; gap: 6px; margin: 0; }
.leaflet-touch .leaflet-bar a.og-tool, .leaflet-bar a.og-tool { width: auto; min-width: 150px;
    height: auto; min-height: 30px; padding: 0 10px; white-space: nowrap; text-align: left;
    font: 600 12px/30px "Segoe UI", Arial, sans-serif; }
/* the text colour less specific, so the active and the "Finish" button keep theirs */
.og-tools a.og-tool { color: #0F172A; }
.og-layers { background: #FFFFFF; padding: 6px 10px; font: 600 12px sans-serif; color: #0F172A;
    margin: 0; }
.og-layer-row { display: flex; align-items: center; gap: 6px; margin: 0; cursor: pointer; }
.og-layer-row + .og-layer-row { margin-top: 4px; }
.og-tools a.og-active { background: #E8F1DD; color: #3E6313; }
.og-tools a.og-done, .og-tools a.og-done:hover { background: #3E6313; color: #FFFFFF; }
.og-info { position: absolute; left: 50%; bottom: 28px; transform: translateX(-50%); z-index: 1000;
    background: rgba(255, 255, 255, 0.95); border: 1px solid #CBD5E1; border-radius: 8px;
    padding: 6px 12px; font: 12px sans-serif; color: #0F172A; display: none; pointer-events: none;
    max-width: 80%; text-align: center; }
.og-warn { color: #B91C1C; font-weight: 600; }
.og-tpl-hint.og-warn { color: #B91C1C; }
.og-toast { position: absolute; left: 50%; top: 12px; transform: translateX(-50%); z-index: 1000;
    background: #B91C1C; color: #FFFFFF; border-radius: 8px; padding: 6px 12px;
    font: 600 12px sans-serif; display: none; pointer-events: none; }
.leaflet-container.og-adding { cursor: crosshair; }
.leaflet-container.og-area-editing .leaflet-marker-icon.og-bhe { pointer-events: none; }
.og-bhe.og-ghost { opacity: 0.3; }
.og-tpl { background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 8px; padding: 10px;
    width: 252px; box-sizing: border-box; font: 12px sans-serif; color: #0F172A; overflow-y: auto;
    box-shadow: 0 1px 4px rgba(15, 23, 42, 0.15); }
.og-tpl-title { font-weight: 700; font-size: 13px; margin: 0 0 8px; }
.og-tpl-kinds { display: grid; grid-template-columns: repeat(4, 1fr);
    gap: 4px; margin-bottom: 8px; }
.og-tpl-kind { border: 1px solid #CBD5E1; border-radius: 6px; background: #FFFFFF;
    padding: 4px 1px 3px;
    text-align: center; cursor: pointer; font-size: 10px; line-height: 12px; color: #475569; }
.og-tpl-kind svg { display: block; margin: 0 auto 2px; }
.og-tpl-kind:hover { background: #F1F5F9; }
.og-tpl-kind.og-active { background: #E8F1DD; border-color: #3E6313;
    color: #3E6313; font-weight: 600; }
.og-tpl-row { display: flex; align-items: center; justify-content: space-between;
    gap: 8px; margin: 5px 0; }
.og-tpl-row input[type=text] { width: 66px; height: 26px; box-sizing: border-box;
    border: 1px solid #CBD5E1;
    border-radius: 6px; padding: 0 6px; text-align: right; font: 12px sans-serif; color: #0F172A; }
.og-tpl-row input[type=text]:focus { outline: none; border-color: #3E6313; }
.og-tpl-row input.og-bad { border-color: #DC2626; background: #FFCDD2; }
.og-tpl-check { justify-content: flex-start; cursor: pointer; }
.og-tpl-check.og-off { color: #94A3B8; cursor: default; }
.og-tpl-sep { border-top: 1px solid #E2E8F0; margin: 8px 0; }
.og-tpl-btn { display: block; width: 100%; height: 30px; margin-top: 6px; border: 1px solid #CBD5E1;
    border-radius: 6px; background: #FFFFFF; font: 600 12px sans-serif;
    color: #0F172A; cursor: pointer; }
.og-tpl-btn:hover { background: #F1F5F9; }
.og-tpl-btn.og-primary, .og-tpl-btn.og-primary:hover { background: #3E6313;
    border-color: #3E6313; color: #FFFFFF; }
.og-tpl-btn:disabled, .og-tpl-btn:disabled:hover { background: #F1F5F9;
    color: #94A3B8; cursor: default; }
.og-tpl-kind.og-wide { grid-column: span 4; display: flex; align-items: center;
    justify-content: center;
    gap: 8px; font-size: 11px; padding: 3px 6px; }
.og-tpl-kind.og-wide svg { margin: 0; }
.og-tpl-hint { color: #64748B; font-size: 11px; margin: 4px 0 2px; }
.og-toast.og-note { background: #0F172A; }
.og-sensor { background: #374151; border: 1px solid #FFFFFF; box-sizing: border-box; }
.og-sensor.og-sel { box-shadow: 0 0 0 3px #2563EB; }
.leaflet-container.og-sensor-editing .leaflet-marker-icon.og-bhe { pointer-events: none; }
.og-set-flow.og-off { color: #94A3B8; }
.og-cells.og-off { color: #94A3B8; }
.og-sl-mode { margin: 3px 0; }
.og-sl-mode input { margin: 0 2px 0 0; }
.og-tpl-row input.og-sl-long { width: 92px; }
.og-tpl-row input[type=text]:disabled { background: #F1F5F9; color: #94A3B8; }
.og-bhe.og-near { border: 2px solid #FACC15; }
.og-tpl-dist { color: #0F172A; font-size: 11px; margin: 4px 0 2px; }
.og-bhe.og-close { box-shadow: 0 0 0 3px #DC2626; }
.og-bhe.og-close.og-sel { box-shadow: 0 0 0 3px #2563EB, 0 0 0 5px #DC2626; }
.og-toast { white-space: pre-line; }
.og-i-row { display: flex; align-items: center; gap: 4px; }
.og-i { flex: none; width: 16px; height: 16px; padding: 0; border: 1px solid #3E6313;
    border-radius: 50%; background: #FFFFFF; color: #3E6313;
    font: italic 700 11px/14px Georgia, serif; text-align: center; cursor: pointer; }
.og-i:hover, .og-i:focus, .og-i.og-active { background: #F3F6EC; outline: none; }
.og-i-note { display: none; }
.og-i-note.og-open { display: block; }
</style>
"""

# Map add-ons, run inside the folium page with the config object ``C``:
# the layer box (background map or the metric grid, overlays), the project location and
# the other BHE systems (context), BHE markers with the distance marks and the BHE layout
# editor, the soil sensors with their panel and editor, the groundwater flow arrow, and the
# initial layout of the optimization (its regions with their switch, its panel and preview).
# Directions on the page are azimuths (0° = north, clockwise; Python converts them).
# The page reports back to Python through the Qt web channel object ``pyBridge``.
_MAP_JS = r"""
var map = window[C.mapName], T = C.text;
var container = map.getContainer();
var bridge = null;
if (window.qt && qt.webChannelTransport && window.QWebChannel) {
    new QWebChannel(qt.webChannelTransport, function (ch) { bridge = ch.objects.pyBridge; });
}

// ---- the background map: OpenStreetMap (the "Map" tick of the layer box) ----------
var tiles = window[C.tileName] || L.layerGroup();

// The one number parser of the page (gui.core.numbers.parse_number): a decimal comma or
// point and an exponent are read ("1,5"); letters, units, inner spaces and a second
// separator ("1a", "0, 0") are not a number (null: the field turns red).
var NUMBER_RE = new RegExp(C.numberRegex);
function parseNum(raw) {
    var s = String(raw === null || raw === undefined ? "" : raw).replace(/−/g, "-").trim();
    if (!NUMBER_RE.test(s)) return null;
    var v = parseFloat(s.replace(",", "."));
    return isFinite(v) ? v : null;
}

// Local metric frame, same formula as gui.core.geo (x = east, y = north).
var MLAT = 111320.0, MLON = 111320.0 * Math.cos(C.ref[0] * Math.PI / 180);
function toXY(ll) { return [(ll.lng - C.ref[1]) * MLON, (ll.lat - C.ref[0]) * MLAT]; }
function toLL(x, y) { return L.latLng(C.ref[0] + y / MLAT, C.ref[1] + x / MLON); }

function inRing(p, x, y) {
    var inn = false;
    for (var i = 0, j = p.length - 1; i < p.length; j = i++) {
        var xi = p[i][1], yi = p[i][0], xj = p[j][1], yj = p[j][0];
        if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inn = !inn;
    }
    return inn;
}
// C.area: parts, each [outer ring, hole rings...] of [lat, lon]; no area = no limit.
function inside(ll) {
    if (!C.area || !C.area.length) return true;
    return C.area.some(function (part) {
        if (!inRing(part[0], ll.lng, ll.lat)) return false;
        for (var h = 1; h < part.length; h++) if (inRing(part[h], ll.lng, ll.lat)) return false;
        return true;
    });
}
function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
        return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
}
// Tolerance [m] of the distance checks, as gui.core.geo.distance_tol: the table frame
// reads distances up to ~0.2 % short, the solver and the initial layout keep them in UTM.
function tolOf(d) { return Math.max(1e-3, 0.005 * (Number(d) || 0)); }
// A row of a map panel with an "i" after it (the twin of the window's InfoTip): hover
// shows the note as a tooltip, a click opens / closes it below the row (bindInfo).
function infoRow(rowHtml, note) {
    return '<div class="og-i-row">' + rowHtml + '<button type="button" class="og-i" title="'
        + esc(note) + '" aria-label="' + esc(T.info) + '">i</button></div>'
        + '<div class="og-tpl-hint og-i-note">' + esc(note) + "</div>";
}
function bindInfo(box) {
    box.querySelectorAll(".og-i").forEach(function (btn) {
        var note = btn.parentNode.nextElementSibling;
        btn.addEventListener("click", function (e) {
            e.preventDefault(); e.stopPropagation();
            var open = !note.classList.contains("og-open");
            note.classList.toggle("og-open", open);
            btn.classList.toggle("og-active", open);
        });
    });
}

// ---- the project location and the other BHE systems (C.context) -----------------
// Drawn for orientation only: not editable, never snapped to, not part of any fit.
var CTX = L.extend({ pin: null, systems: [] }, C.context || {});
var ctxLayer = L.layerGroup().addTo(map);
(CTX.systems || []).forEach(function (s) {
    (s.parts || []).forEach(function (part) {
        if (!part || !part.length || !part[0] || part[0].length < 3) return;
        L.polygon(part, { interactive: false, pmIgnore: true, snapIgnore: true,
                          color: s.line || "#475569", weight: 1.5, dashArray: "5 4",
                          fillColor: s.fill || "#CBD5E1", fillOpacity: 0.2 }).addTo(ctxLayer);
    });
    (s.bhes || []).forEach(function (q) {
        L.circleMarker(q, { interactive: false, pmIgnore: true, snapIgnore: true, radius: 3,
                            weight: 1, color: "#475569", fillColor: "#94A3B8",
                            fillOpacity: 1 }).addTo(ctxLayer);
    });
});
var ctxPin = null;
if (CTX.pin && CTX.pin.length === 2) {
    // a click on the pin reaches the map (adding a BHE there works as anywhere else)
    ctxPin = L.marker(CTX.pin, { title: T.pinTitle, alt: T.pinTitle, opacity: 0.85,
                                 keyboard: false, bubblingMouseEvents: true,
                                 pmIgnore: true, snapIgnore: true }).addTo(ctxLayer);
}

// ---- metric grid ("Grid" tick, also while the BHE layout, the pilot boreholes or a
// template are edited: batch P1, PE-18): lines over the map, or on white while the map is off
var basemapOn = true, gridOn = false, editing = false, mode = "move", selected = null,
    dirty = false;
// its own pane: above the tiles (250) while it is lines over the map; white below the
// tiles' pane (150) while the map is off, so overlays stay visible on the grid
map.createPane("ogGrid");
var gridPane = map.getPane("ogGrid");
gridPane.style.zIndex = 250;
gridPane.style.pointerEvents = "none";
var grid = L.DomUtil.create("canvas", "og-grid", gridPane);
var GRID_EDITORS = { bhe: true, pilot: true, template: true };

function niceStep(raw) {
    var p = Math.pow(10, Math.floor(Math.log10(raw))), n = raw / p;
    return (n < 1.5 ? 1 : n < 3.5 ? 2 : n < 7.5 ? 5 : 10) * p;
}
function fmt(v) {
    var r = Math.round(v * 100) / 100;
    return (Math.abs(r) < 1e-9 ? 0 : r) + " m";
}
function label(g, text, x, y, align) {
    g.textAlign = align;
    g.lineWidth = 3; g.strokeStyle = "#FFFFFF"; g.strokeText(text, x, y);
    g.fillStyle = "#475569"; g.fillText(text, x, y);
}
function gridShown() { return gridOn || !!GRID_EDITORS[editing]; }
function drawGrid() {
    if (basemapOn && !gridShown()) { grid.style.display = "none"; return; }
    var filled = !basemapOn;
    gridPane.style.zIndex = filled ? 150 : 250;
    var size = map.getSize(), dpr = window.devicePixelRatio || 1;
    grid.style.display = "block";
    // the pane moves with the map: the canvas stays at the container's top left
    L.DomUtil.setPosition(grid, map.containerPointToLayerPoint([0, 0]));
    grid.width = size.x * dpr; grid.height = size.y * dpr;
    grid.style.width = size.x + "px"; grid.style.height = size.y + "px";
    var g = grid.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    if (filled) { g.fillStyle = "#FFFFFF"; g.fillRect(0, 0, size.x, size.y); }
    else g.clearRect(0, 0, size.x, size.y);
    if (!gridShown()) return;  // the map and the grid off: white only
    // on white: light lines; over the map: semi-transparent slate lines
    var axis = filled ? "#64748B" : "rgba(51, 65, 85, 0.8)",
        major = filled ? "#CBD5E1" : "rgba(71, 85, 105, 0.6)",
        minor = filled ? "#EEF2F6" : "rgba(71, 85, 105, 0.3)";
    var a = toXY(map.containerPointToLatLng([0, 0]));
    var b = toXY(map.containerPointToLatLng([size.x, size.y]));
    var step = niceStep((b[0] - a[0]) / size.x * 40);
    var xs = [], ys = [], k;
    g.lineWidth = 1;
    for (k = Math.ceil(a[0] / step); k * step <= b[0]; k++) {
        var px = Math.round(map.latLngToContainerPoint(toLL(k * step, 0)).x) + 0.5;
        g.strokeStyle = k === 0 ? axis : (k % 5 === 0 ? major : minor);
        g.beginPath(); g.moveTo(px, 0); g.lineTo(px, size.y); g.stroke();
        if (k % 5 === 0) xs.push([px, k * step]);
    }
    for (k = Math.ceil(b[1] / step); k * step <= a[1]; k++) {
        var py = Math.round(map.latLngToContainerPoint(toLL(0, k * step)).y) + 0.5;
        g.strokeStyle = k === 0 ? axis : (k % 5 === 0 ? major : minor);
        g.beginPath(); g.moveTo(0, py); g.lineTo(size.x, py); g.stroke();
        if (k % 5 === 0) ys.push([py, k * step]);
    }
    g.font = "11px sans-serif"; g.textBaseline = "middle";
    xs.forEach(function (t) {
        if (t[0] > 130) label(g, "x " + fmt(t[1]), t[0] + 3, size.y - 10, "left");
    });
    ys.forEach(function (t) {
        if (t[0] > 50) label(g, "y " + fmt(t[1]), size.x - 6, t[0] - 8, "right");
    });
}
map.on("move zoom resize viewreset", drawGrid);

// ---- layer box (top right): one small box with three ticks, "Map" (OpenStreetMap),
// "Grid" (the metric grid, over the map when both are on) and "Regions" (the start
// regions, only when there are any: the regions section below); kept for the user
var BaseCtl = L.Control.extend({
    options: { position: "topright" },
    onAdd: function () {
        var box = L.DomUtil.create("div", "leaflet-bar og-layers");
        box.innerHTML = '<label class="og-layer-row"><input type="checkbox" data-k="map"> '
            + esc(T.basemap) + '</label><label class="og-layer-row"><input type="checkbox" '
            + 'data-k="grid"> ' + esc(T.grid) + '</label><label class="og-layer-row og-cells" '
            + 'style="display: none"><input type="checkbox" data-k="cells"> ' + esc(T.regions)
            + "</label>";
        L.DomEvent.disableClickPropagation(box);
        L.DomEvent.disableScrollPropagation(box);
        var cb = this.cb = box.querySelector('input[data-k="map"]');
        cb.addEventListener("change", function () {
            setBasemap(cb.checked);
            if (bridge) bridge.basemapToggled(cb.checked);
        });
        var gcb = this.gridCb = box.querySelector('input[data-k="grid"]');
        gcb.addEventListener("change", function () {
            setGrid(gcb.checked);
            if (bridge) bridge.gridToggled(gcb.checked);
        });
        this.cellsRow = box.querySelector(".og-cells");
        this.cellsCb = box.querySelector('input[data-k="cells"]');
        return box;
    }
});
var baseCtl = new BaseCtl().addTo(map);
// The background map on or off; the area editor turns it on without keeping that as the
// user's choice.
function setBasemap(on) {
    basemapOn = !!on;
    if (basemapOn) { if (!map.hasLayer(tiles)) map.addLayer(tiles); }
    else if (map.hasLayer(tiles)) map.removeLayer(tiles);
    baseCtl.cb.checked = basemapOn;
    drawGrid();
}
// The metric grid on or off.
function setGrid(on) {
    gridOn = !!on;
    baseCtl.gridCb.checked = gridOn;
    drawGrid();
}

// ---- available area --------------------------------------------------------
// Only layers with pmIgnore:false take part in Geoman editing (BHE markers stay out).
var hasPM = !!(window.L && L.PM && map.pm);
// the area in the system's colour (gui.core.system_colors, its "area" shade)
var AREA_FILL = C.areaFill || "#A2E4B8";
var AREA_STYLE = { color: "#000000", weight: 1, fillColor: AREA_FILL, fillOpacity: 0.6 };
var DRAW_STYLE = { color: "#3E6313", weight: 2, fillColor: AREA_FILL, fillOpacity: 0.5 };
if (hasPM) {
    L.PM.setOptIn(true);
    map.pm.setLang(C.lang === "de" ? "de" : "en");
}
var areaGroup = L.featureGroup().addTo(map);
if (hasPM) map.pm.setGlobalOptions({ layerGroup: areaGroup, pathOptions: DRAW_STYLE });
function addShape(layer) {
    layer.options.pmIgnore = false;
    if (hasPM) L.PM.reInitLayer(layer);
    layer.on("pm:edit pm:dragend", function () { dirty = true; });
    if (!areaGroup.hasLayer(layer)) areaGroup.addLayer(layer);
    return layer;
}
(C.area || []).forEach(function (part) {
    addShape(L.polygon(part, L.extend({ pmIgnore: false }, AREA_STYLE)));
});

// ---- the property boundary: the band closer than the boundary distance ------------
// The drawn area is the property; boreholes keep DIST.edge [m] from its boundary (the
// exterior and the edges of cut-out parts).  The band closer than that (computed in
// Python, C.near.band: parts [outer ring, holes...] of [lat, lon]) is shaded in a pane of
// its own above the area; BHEs inside it are marked (og-near).
// overlap: the borehole diameter [m]; two BHEs closer than it overlap (never placed so)
var DIST = L.extend({ dmin: 6, dneigh: null, edge: 3, overlap: 0.152 }, C.dist || {});
var NEAR = L.extend({ d: 0, band: [] }, C.near || {});
map.createPane("ogBand").style.zIndex = 420;
map.getPane("ogBand").style.pointerEvents = "none";
var bandLayer = L.layerGroup().addTo(map);
var BAND_STYLE = { pane: "ogBand", interactive: false, color: "#475569", weight: 1,
                   dashArray: "3 3", fillColor: "#475569", fillOpacity: 0.3 };
function drawBand() {
    bandLayer.clearLayers();
    (NEAR.band || []).forEach(function (part) {
        if (part && part.length && part[0].length >= 3) {
            L.polygon(part, BAND_STYLE).addTo(bandLayer);
        }
    });
}
drawBand();
// every ring of the area (exteriors and holes) in metres: the property boundary
var edgeXY = [];
(C.area || []).forEach(function (part) {
    part.forEach(function (ring) {
        edgeXY.push(ring.map(function (q) { return toXY(L.latLng(q[0], q[1])); }));
    });
});
function edgeDistance(ll) {
    var p = toXY(ll), best = Infinity;
    edgeXY.forEach(function (ring) {
        for (var i = 0; i < ring.length; i++) {
            var a = ring[i], b = ring[(i + 1) % ring.length], dx = b[0] - a[0], dy = b[1] - a[1];
            var l2 = dx * dx + dy * dy;
            var t = l2 > 0 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2 : 0;
            t = Math.max(0, Math.min(1, t));
            var x = a[0] + t * dx - p[0], y = a[1] + t * dy - p[1];
            best = Math.min(best, Math.sqrt(x * x + y * y));
        }
    });
    return best;
}
// inside the property, but closer to its boundary than the boundary distance (tolOf)
function nearEdge(ll) {
    return NEAR.d > 0 && edgeXY.length > 0 && inside(ll)
        && edgeDistance(ll) < NEAR.d - tolOf(NEAR.d);
}
function nearText() {
    return T.nearOne.replace("%1", fmtNum(NEAR.d));
}
function fmtNum(v) { return String(Math.round(Number(v) * 1000) / 1000); }

// ---- the BHE distance: pairs of BHEs closer than DIST.dmin --------------------------
// [[i, j, s], ...] of the points lls ([L.latLng]) closer than d [m] in the table frame
// (toXY, as gui.core.geo.close_pairs), i < j: a hash grid of cell size d.
function closePairs(lls, d) {
    d = Number(d);
    var limit = d - tolOf(d), out = [];
    if (!(d > 0) || !(limit > 0) || !lls || lls.length < 2) return out;
    var xy = lls.map(function (ll) { return toXY(L.latLng(ll)); }), cells = {};
    xy.forEach(function (p, i) {
        var key = Math.floor(p[0] / d) + ":" + Math.floor(p[1] / d);
        (cells[key] = cells[key] || []).push(i);
    });
    xy.forEach(function (p, i) {
        var cx = Math.floor(p[0] / d), cy = Math.floor(p[1] / d);
        for (var gx = cx - 1; gx <= cx + 1; gx++) {
            for (var gy = cy - 1; gy <= cy + 1; gy++) {
                (cells[gx + ":" + gy] || []).forEach(function (j) {
                    if (j <= i) return;
                    var s = Math.sqrt(Math.pow(xy[j][0] - p[0], 2) + Math.pow(xy[j][1] - p[1], 2));
                    if (s < limit) out.push([i, j, s]);
                });
            }
        }
    });
    out.sort(function (a, b) { return a[2] - b[2] || a[0] - b[0] || a[1] - b[1]; });
    return out;
}
// The nearest offending partner of each point: {i: [j, s]} (at the shown cm the first in
// input order, as the table's tooltip of gui.core.geo pairs).
function closePartners(pairs) {
    var best = {};
    function keep(i, j, s) {
        var old = best[i], r = Math.round(s * 100), o = old ? Math.round(old[1] * 100) : 0;
        if (!old || r < o || (r === o && j < old[0])) best[i] = [j, s];
    }
    pairs.forEach(function (p) { keep(p[0], p[1], p[2]); keep(p[1], p[0], p[2]); });
    return best;
}
function closeText(n, s) {
    return T.closeCount.replace("%1", n).replace("%2", fmtNum(DIST.dmin))
        .replace("%3", Number(s).toFixed(2));
}

// ---- BHE markers ---------------------------------------------------------
var bhes = C.bhes.map(function (b) {
    return { name: b.name, ll: L.latLng(b.lat, b.lon), row: b.row, pilot: !!b.pilot,
             close: null };
});
var layer = L.layerGroup().addTo(map);
// the dashed red lines between too-close BHEs: part of the markers' layer, so they hide
// with it (template and initial-layout previews)
map.createPane("ogClose").style.zIndex = 580;
map.getPane("ogClose").style.pointerEvents = "none";
var closeLines = L.layerGroup().addTo(layer), closeList = [];
var CLOSE_LINES_MAX = 1000;
var CLOSE_STYLE = { pane: "ogClose", color: "#DC2626", weight: 2, dashArray: "4 3",
                    interactive: false };

function tip(b) {
    return esc(b.name) + (b.pilot ? "<br>" + esc(T.pilot) : "")
        + (inside(b.ll) ? "" : "<br>" + esc(T.outside))
        + (b.close ? "<br>" + esc(T.closeOne.replace("%1", fmtNum(DIST.dmin))
            .replace("%2", b.close.name).replace("%3", b.close.d.toFixed(2))) : "")
        + (nearEdge(b.ll) ? "<br>" + esc(nearText()) : "");
}
function restyle(b) {
    var el = b.marker.getElement();
    if (el) {
        el.classList.toggle("og-out", !inside(b.ll));
        el.classList.toggle("og-near", nearEdge(b.ll));
        el.classList.toggle("og-close", !!b.close);
        el.classList.toggle("og-sel", b === selected);
        el.classList.toggle("og-pilot", !!b.pilot);
    }
    b.marker.setTooltipContent(tip(b));
}
// Mark the BHEs closer than the BHE distance to another one (red ring, tooltip) and draw a
// line between each such pair; only markers whose mark changed are restyled (all: every).
function markClose(every) {
    closeList = closePairs(bhes.map(function (b) { return b.ll; }), DIST.dmin);
    var partner = closePartners(closeList);
    bhes.forEach(function (b, i) {
        var p = partner[i], next = p ? { name: bhes[p[0]].name, d: p[1] } : null;
        var was = b.close ? b.close.name + "|" + b.close.d.toFixed(2) : "";
        var now = next ? next.name + "|" + next.d.toFixed(2) : "";
        b.close = next;
        if (b.marker && (every || was !== now)) restyle(b);
    });
    closeLines.clearLayers();
    closeList.slice(0, CLOSE_LINES_MAX).forEach(function (p) {
        L.polyline([bhes[p[0]].ll, bhes[p[1]].ll], CLOSE_STYLE).addTo(closeLines);
    });
}
function closeNames() {
    return bhes.filter(function (b) { return !!b.close; })
        .map(function (b) { return b.name; }).sort();
}

// ---- overlapping BHEs: closer than the borehole diameter (DIST.overlap) ---------------
// The nearest BHE (other than ``skip``) closer than the borehole diameter to ``ll`` (with
// the tolerance of tolOf, as gui.core.input_rules.overlap_pairs): {b, d} or null.
function overlapAt(ll, skip) {
    var o = Number(DIST.overlap) || 0, limit = o - tolOf(o);
    if (!(limit > 0)) return null;
    var p = toXY(L.latLng(ll)), best = null;
    bhes.forEach(function (b) {
        if (b === skip) return;
        var q = toXY(b.ll), d = Math.sqrt(Math.pow(q[0] - p[0], 2) + Math.pow(q[1] - p[1], 2));
        if (d < limit && (!best || d < best.d)) best = { b: b, d: d };
    });
    return best;
}
function overlapText(hit) {
    return T.overlapRefused.replace("%1", hit.b.name).replace("%2", hit.d.toFixed(2))
        .replace("%3", Number(DIST.overlap).toFixed(2));
}
// how many of the points ``lls`` overlap another one (0: none)
function overlapCount(lls) {
    var seen = {};
    closePairs(lls, DIST.overlap).forEach(function (p) { seen[p[0]] = true; seen[p[1]] = true; });
    return Object.keys(seen).length;
}
function overlapNames() {
    var seen = {};
    closePairs(bhes.map(function (b) { return b.ll; }), DIST.overlap).forEach(function (p) {
        seen[bhes[p[0]].name] = true; seen[bhes[p[1]].name] = true;
    });
    return Object.keys(seen).sort();
}
function addMarker(b) {
    var m = L.marker(b.ll, {
        icon: L.divIcon({ className: "og-bhe", iconSize: [14, 14], iconAnchor: [7, 7] }),
        draggable: editing === "bhe" && mode === "move", keyboard: false, autoPan: true
    });
    m.bindTooltip(tip(b), { direction: "top", offset: [0, -8] });
    m.on("click", function () {
        if (editing === "bhe") select(b);
        else if (editing === "pilot") {
            b.pilot = !b.pilot; dirty = true; restyle(b); updateInfo();
        }
    });
    m.on("dragstart", function () { b.from = L.latLng(b.ll.lat, b.ll.lng); select(b); });
    m.on("drag", function (e) {
        b.ll = e.target.getLatLng(); markClose(); restyle(b); updateInfo();
    });
    m.on("dragend", function (e) {
        // dropped onto another BHE: back to where the drag started
        var hit = overlapAt(e.target.getLatLng(), b);
        if (hit && b.from) {
            b.ll = b.from; e.target.setLatLng(b.ll);
            markClose(); restyle(b); updateInfo();
            showToast(overlapText(hit));
            return;
        }
        b.ll = e.target.getLatLng(); dirty = true; markClose(); restyle(b); warnIfOutside(b);
        updateInfo();
    });
    b.marker = m;
    layer.addLayer(m);
    restyle(b);
}
bhes.forEach(addMarker);
markClose();

// ---- edit mode -----------------------------------------------------------
var info = L.DomUtil.create("div", "og-info", container);
var toast = L.DomUtil.create("div", "og-toast", container), toastTimer = null;
// A short message at the top of the map: a warning (red), or a note (dark) with ``note``.
function showToast(msg, note) {
    toast.textContent = msg; toast.style.display = "block";
    toast.classList.toggle("og-note", !!note);
    clearTimeout(toastTimer);
    // a long message (several lines) stays longer
    toastTimer = setTimeout(function () { toast.style.display = "none"; },
                            String(msg).length > 80 ? 6000 : 3500);
}
function warnIfOutside(b) { if (!inside(b.ll)) showToast(T.outsideOne.replace("%1", b.name)); }

function updateInfo() {
    if (editing === "startlayout") { updateStartInfo(); return; }
    if (editing === "area") { updateAreaInfo(); return; }
    if (editing === "sensor") { updateSensorInfo(); return; }
    if (editing === "sensorset") { updateSensorSetInfo(); return; }
    if (editing === "template") { updateTemplateInfo(); return; }
    if (editing === "pilot") {
        var n = bhes.filter(function (b) { return b.pilot; }).length;
        info.innerHTML = "<div>" + esc(T.hintPilot) + "</div><div>"
            + esc(T.pilotCount.replace("%1", n)) + "</div>";
        info.style.display = "block";
        return;
    }
    if (editing !== "bhe") { info.style.display = "none"; return; }
    var html = "<div>" + esc(mode === "add" ? T.hintAdd : T.hintMove) + "</div>";
    if (selected) {
        var xy = toXY(selected.ll);
        html += "<div><b>" + esc(selected.name) + "</b> &nbsp; X " + xy[0].toFixed(2)
            + " m &nbsp; Y " + xy[1].toFixed(2) + " m</div>";
    }
    var out = bhes.filter(function (b) { return !inside(b.ll); }).length;
    if (out) html += '<div class="og-warn">' + esc(T.outsideCount.replace("%1", out)) + "</div>";
    var over = overlapNames().length;
    if (over) html += '<div class="og-warn">' + esc(T.overlapCount.replace("%1", over)) + "</div>";
    if (closeList.length) {
        html += '<div class="og-warn">' + esc(closeText(closeList.length, closeList[0][2]))
            + "</div>";
    }
    var near = bhes.filter(function (b) { return nearEdge(b.ll); }).length;
    if (near) {
        html += '<div class="og-warn">' + esc(T.nearCount.replace("%1", near)
            .replace("%2", fmtNum(NEAR.d))) + "</div>";
    }
    info.innerHTML = html;
    info.style.display = "block";
}
function select(b) {
    var old = selected;
    selected = b;
    if (old) restyle(old);
    if (b) restyle(b);
    updateInfo();
}
function nextName() {
    var n = 0;
    bhes.forEach(function (b) {
        var m = /(\d+)\s*$/.exec(b.name);
        if (m) n = Math.max(n, parseInt(m[1], 10));
    });
    return "BHE-" + (n + 1);
}
function deleteSelected() {
    if (editing !== "bhe" || !selected) return;
    layer.removeLayer(selected.marker);
    bhes.splice(bhes.indexOf(selected), 1);
    selected = null; dirty = true; markClose(); updateInfo();
}

// A hidden toolbar (top left, under the zoom buttons): [[key, label, handler], ...].
function toolbar(items) {
    var Bar = L.Control.extend({
        options: { position: "topleft" },
        onAdd: function () {
            var box = L.DomUtil.create("div", "leaflet-bar og-tools");
            L.DomEvent.disableClickPropagation(box);
            L.DomEvent.disableScrollPropagation(box);
            var self = this;
            items.forEach(function (it) {
                var a = L.DomUtil.create("a", "og-tool og-" + it[0], box);
                a.href = "#"; a.textContent = it[1]; a.title = it[1];
                L.DomEvent.on(a, "click", function (e) { L.DomEvent.preventDefault(e); it[2](); });
                self[it[0]] = a;
            });
            box.style.display = "none";
            return box;
        }
    });
    return new Bar().addTo(map);
}
var tools = toolbar([
    ["move", T.move, function () { setMode("move"); }],
    ["add", T.add, function () { setMode("add"); }],
    ["del", T.del, deleteSelected],
    ["done", T.done, finish]
]);

function setMode(m) {
    mode = m;
    tools.move.classList.toggle("og-active", m === "move");
    tools.add.classList.toggle("og-active", m === "add");
    container.classList.toggle("og-adding", m === "add");
    bhes.forEach(function (b) {
        if (m === "move") b.marker.dragging.enable(); else b.marker.dragging.disable();
    });
    updateInfo();
}
function fitToBhes() {
    if (bhes.length === 1) map.setView(bhes[0].ll, 20);
    else if (bhes.length) map.fitBounds(L.latLngBounds(bhes.map(function (b) { return b.ll; })),
        { padding: [60, 60], maxZoom: 20 });
    else if (areaGroup.getLayers().length) map.fitBounds(areaGroup.getBounds(),
        { padding: [40, 40] });
}
function enterEdit() {
    if (editing) return false;
    editing = "bhe"; dirty = false;
    drawGrid();  // the background map stays as chosen, the grid comes over it
    tools.getContainer().style.display = "block";
    setMode("move");
    fitToBhes();
    return true;
}
function finish() {
    var payload = {
        changed: dirty,
        bhes: bhes.map(function (b) {
            return { name: b.name, lat: b.ll.lat, lon: b.ll.lng, pilot: b.pilot };
        })
    };
    if (bridge) bridge.editFinished(JSON.stringify(payload));
}

// ---- pilot boreholes: click BHEs to mark / unmark them -------------------
var pilotTools = toolbar([["done", T.done, finishPilots]]);
function enterPilotEdit() {
    if (editing) return false;
    editing = "pilot"; dirty = false;
    drawGrid();  // the background map stays as chosen, the grid comes over it
    container.classList.add("og-pilot-editing");
    pilotTools.getContainer().style.display = "block";
    fitToBhes();
    updateInfo();
    return true;
}
function finishPilots() {
    var rows = bhes.filter(function (b) { return b.pilot; }).map(function (b) { return b.row; });
    if (bridge) bridge.pilotFinished(JSON.stringify({ changed: dirty, rows: rows }));
}

// ---- available-area editor (Geoman) ------------------------------------------
var areaMode = null;
var AREA_MODES = {
    polygon: [T.drawPolygon, T.hintPolygon],
    rect: [T.drawRect, T.hintRect],
    circle: [T.drawCircle, T.hintCircle],
    edit: [T.editShapes, T.hintEdit],
    drag: [T.moveShapes, T.hintMoveShapes],
    cut: [T.cutShapes, T.hintCut],
    remove: [T.delShapes, T.hintDelShapes]
};
var areaTools = toolbar(Object.keys(AREA_MODES).map(function (k) {
    return [k, AREA_MODES[k][0], function () { setAreaMode(k); }];
}).concat([["done", T.done, finishArea]]));

function shapeCount() {
    return areaGroup.getLayers().filter(function (l) { return map.hasLayer(l); }).length;
}
function updateAreaInfo() {
    var html = "<div>" + esc(areaMode ? AREA_MODES[areaMode][1] : T.hintArea) + "</div>"
        + "<div>" + esc(T.shapeCount.replace("%1", shapeCount())) + "</div>";
    info.innerHTML = html;
    info.style.display = "block";
}
function setAreaMode(m) {
    var next = (m && areaMode === m) ? null : m;  // clicking the active tool switches it off
    areaMode = null;
    map.pm.disableDraw();
    if (map.pm.globalEditModeEnabled()) map.pm.disableGlobalEditMode();
    if (map.pm.globalDragModeEnabled()) map.pm.disableGlobalDragMode();
    if (map.pm.globalRemovalModeEnabled()) map.pm.disableGlobalRemovalMode();
    if (map.pm.globalCutModeEnabled()) map.pm.disableGlobalCutMode();
    areaMode = next;
    var opts = { pathOptions: DRAW_STYLE, templineStyle: DRAW_STYLE, hintlineStyle: DRAW_STYLE,
                 snappable: true, allowSelfIntersection: false, layerGroup: areaGroup };
    if (next === "polygon") map.pm.enableDraw("Polygon", opts);
    else if (next === "rect") map.pm.enableDraw("Rectangle", opts);
    else if (next === "circle") map.pm.enableDraw("Circle", opts);
    else if (next === "edit") map.pm.enableGlobalEditMode({ allowSelfIntersection: false });
    else if (next === "drag") map.pm.enableGlobalDragMode();
    else if (next === "cut") map.pm.enableGlobalCutMode({ allowSelfIntersection: false });
    else if (next === "remove") map.pm.enableGlobalRemovalMode();
    Object.keys(AREA_MODES).forEach(function (k) {
        areaTools[k].classList.toggle("og-active", k === next);
    });
    updateAreaInfo();
}
if (hasPM) {
    map.on("pm:create", function (e) { addShape(e.layer); dirty = true; updateAreaInfo(); });
    map.on("pm:remove", function (e) {
        areaGroup.removeLayer(e.layer); dirty = true; updateAreaInfo();
    });
    map.on("pm:cut", function (e) {
        areaGroup.removeLayer(e.originalLayer);
        addShape(e.layer); dirty = true; updateAreaInfo();
    });
    // A finished drawing ends its tool; the user picks the next one.
    map.on("pm:drawend", function () {
        if (areaMode === "polygon" || areaMode === "rect" || areaMode === "circle"
                || areaMode === "cut") {
            setAreaMode(null);
        }
    });
}
function enterAreaEdit() {
    if (editing || !hasPM) return false;
    editing = "area"; dirty = false;
    setBasemap(true);  // drawing the property needs the map (not kept as the user's choice)
    container.classList.add("og-area-editing");
    areaTools.getContainer().style.display = "block";
    if (areaGroup.getLayers().length) map.fitBounds(areaGroup.getBounds(), { padding: [40, 40] });
    else map.setZoom(Math.max(map.getZoom(), 18));
    setAreaMode(null);
    return true;
}
function circleGeometry(c) {
    var xy = toXY(c.getLatLng()), r = c.getRadius(), ring = [];
    for (var i = 0; i < 64; i++) {
        var a = 2 * Math.PI * i / 64, ll = toLL(xy[0] + r * Math.cos(a), xy[1] + r * Math.sin(a));
        ring.push([ll.lng, ll.lat]);
    }
    ring.push(ring[0]);
    return { type: "Polygon", coordinates: [ring] };
}
function finishArea() {
    setAreaMode(null);
    var shapes = areaGroup.getLayers().filter(function (l) {
        return map.hasLayer(l);
    }).map(function (l) {
        return l instanceof L.Circle ? circleGeometry(l) : l.toGeoJSON().geometry;
    });
    if (bridge) bridge.areaFinished(JSON.stringify({ changed: dirty, shapes: shapes }));
}

// ---- BHE layout templates: a parametric layout placed with the mouse ------
// Fields per template; "bx:fSpacing" = value bx shown with the label T.fSpacing.
var TPL_KINDS = ["single", "line", "rect", "box", "l", "u", "stagger", "circle", "max"];
var TPL_FIELDS = {
    single: [],
    line: ["n", "bx:fSpacing"],
    rect: ["nx", "ny", "bx", "by"],
    box: ["nx", "ny", "bx", "by", "t"],
    l: ["nx", "ny", "bx", "by", "t"],
    u: ["nx", "ny", "bx", "by", "t"],
    stagger: ["nx", "ny", "bx", "by", "last"],
    circle: ["n", "d", "centre"],
    // computed in Python: most BHEs that fit the area, with the system's BHE distance and
    // property distance (Borehole field; shown in the panel, not entered there)
    max: ["keep"]
};
// key: [label key, type, arrow-key step, minimum]
var TPL_INPUT = {
    nx: ["fNx", "int", 1, 1], ny: ["fNy", "int", 1, 1],
    n: ["fN", "int", 1, 1], t: ["fT", "int", 1, 1],
    bx: ["fBx", "num", 0.5, 0.1], by: ["fBy", "num", 0.5, 0.1], d: ["fD", "num", 1, 0.1],
    rot: ["fRot", "num", 5, null], last: ["fLast", "bool"], centre: ["fCentre", "bool"],
    clip: ["fClip", "bool"], dist: ["fDist", "num", 0.5, 0.5], margin: ["fMargin", "num", 0.5, 0],
    keep: ["fKeep", "bool"]
};
var TPL_MAX = 2000;
var P = L.extend({ kind: "rect", nx: 4, ny: 3, bx: 6, by: 6, t: 1, n: 6, d: 20,
                   last: true, centre: false, rot: 0, clip: false,
                   dist: 6, margin: 0, keep: true }, C.template || {});
// "Maximum in area" keeps the system's distances (they are saved with the template)
P.dist = DIST.dmin; P.margin = DIST.edge;
var hasArea = !!(C.area && C.area.length),
    hasPilots = C.bhes.some(function (b) { return b.pilot; });
// "Maximum in area": result of the last calculation (BHEs as {name, lat, lon, pilot}).
var maxPts = null, maxStale = false, maxBusy = false, maxReq = 0, maxInfo = null;
if (TPL_KINDS.indexOf(P.kind) < 0) P.kind = "rect";
var tplAnchor = null, tplRel = [], tplMarkers = [];
var tplLayer = L.layerGroup();

// Template positions (metres, before rotation): row by row from the lower left.
function tplGen(kind, p) {
    var pts = [], i, j;
    if (kind === "single") return [[0, 0]];
    if (kind === "line") { for (i = 0; i < p.n; i++) pts.push([i * p.bx, 0]); return pts; }
    if (kind === "circle") {
        for (i = 0; i < p.n; i++) {
            var a = 2 * Math.PI * i / p.n - Math.PI / 2;
            pts.push([p.d / 2 * Math.cos(a), p.d / 2 * Math.sin(a)]);
        }
        if (p.centre) pts.push([0, 0]);
        return pts;
    }
    var t = Math.max(1, p.t);
    for (j = 0; j < p.ny; j++) {
        if (kind === "stagger") {
            var odd = j % 2 === 1, cnt = odd && !p.last ? p.nx - 1 : p.nx;
            for (i = 0; i < cnt; i++) pts.push([(odd ? p.bx / 2 : 0) + i * p.bx, j * p.by]);
            continue;
        }
        for (i = 0; i < p.nx; i++) {
            var left = i < t, right = i >= p.nx - t, bottom = j < t, top = j >= p.ny - t;
            if (kind === "box" && !(left || right || bottom || top)) continue;
            if (kind === "l" && !(left || bottom)) continue;
            if (kind === "u" && !(left || right || bottom)) continue;
            pts.push([i * p.bx, j * p.by]);
        }
    }
    return pts;
}
function tplCount(kind, p) {
    if (kind === "max") return 0;  // computed in Python, no size limit here
    if (kind === "single") return 1;
    if (kind === "line") return p.n;
    if (kind === "circle") return p.n + (p.centre ? 1 : 0);
    return p.nx * p.ny;  // upper bound, enough for the size limit
}
function extent(pts) {
    if (!pts.length) return [0, 0, 0, 0];
    var xs = pts.map(function (q) { return q[0]; }), ys = pts.map(function (q) { return q[1]; });
    return [Math.min.apply(null, xs), Math.min.apply(null, ys),
        Math.max.apply(null, xs), Math.max.apply(null, ys)];
}
// Offsets from the anchor: centred on the field, then rotated (counter-clockwise).
function tplOffsets() {
    var pts = tplGen(P.kind, P);
    var e = extent(pts), cx = (e[0] + e[2]) / 2, cy = (e[1] + e[3]) / 2;
    var a = P.rot * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);
    return pts.map(function (q) {
        var x = q[0] - cx, y = q[1] - cy;
        return [x * c - y * s, x * s + y * c];
    });
}
function tplThumb(kind) {
    if (kind === "max") {
        // Irregular outline filled with a dense layout.
        var svgm = '<svg width="40" height="26" viewBox="0 0 40 26">'
            + '<path d="M3 22 L6 4 L22 2 L37 9 L34 24 Z" '
            + 'fill="none" stroke="currentColor" stroke-width="1"/>';
        [[9, 7], [15, 6], [21, 6], [12, 12], [18, 12], [24, 12], [30, 12],
         [9, 18], [15, 18], [21, 18],
         [27, 18], [33, 19]].forEach(function (q) {
            svgm += '<circle cx="' + q[0] + '" cy="' + q[1] + '" r="2" fill="currentColor"/>';
        });
        return svgm + "</svg>";
    }
    var pts = tplGen(kind, { nx: 4, ny: 3, bx: 1, by: 1, t: 1, n: kind === "line" ? 5 : 8, d: 2,
                             last: false, centre: false });
    var e = extent(pts), w = Math.max(e[2] - e[0], 1e-9), h = Math.max(e[3] - e[1], 1e-9);
    var k = pts.length > 1 ? Math.min(32 / w, 18 / h) : 0;
    var svg = '<svg width="40" height="26" viewBox="0 0 40 26">';
    pts.forEach(function (q) {
        var x = 20 + (q[0] - (e[0] + e[2]) / 2) * k, y = 13 - (q[1] - (e[1] + e[3]) / 2) * k;
        svg += '<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1)
            + '" r="2.3" fill="currentColor"/>';
    });
    return svg + "</svg>";
}

var TplCtl = L.Control.extend({
    options: { position: "topleft" },
    onAdd: function () {
        var box = L.DomUtil.create("div", "og-tpl");
        L.DomEvent.disableClickPropagation(box);
        L.DomEvent.disableScrollPropagation(box);
        L.DomEvent.on(box, "keydown keyup keypress", L.DomEvent.stopPropagation);
        var html = '<div class="og-tpl-title">' + esc(T.tplTitle)
            + '</div><div class="og-tpl-kinds">';
        TPL_KINDS.forEach(function (k) {
            html += '<div class="og-tpl-kind' + (k === "max" ? " og-wide" : "")
                + '" data-kind="' + k
                + '" title="' + esc(T["tpl_" + k]) + '">' + tplThumb(k)
                + "<span>" + esc(T["tpl_" + k])
                + "</span></div>";
        });
        html += '</div><div class="og-tpl-form"></div>'
            + '<div class="og-tpl-dist og-tpl-maxdist"></div>'
            + '<div class="og-tpl-hint og-tpl-maxhint"></div>'
            + '<button type="button" class="og-tpl-btn og-tpl-calc">' + esc(T.maxCalc) + "</button>"
            + '<div class="og-tpl-sep"></div><div class="og-tpl-common"></div>'
            + '<button type="button" class="og-tpl-btn og-tpl-centre"></button>'
            + '<button type="button" class="og-tpl-btn og-primary og-tpl-done">'
            + esc(T.done) + "</button>";
        box.innerHTML = html;
        box.querySelectorAll(".og-tpl-kind").forEach(function (el) {
            el.addEventListener("click", function () {
                setTemplate(el.getAttribute("data-kind"));
            });
        });
        var centre = box.querySelector(".og-tpl-centre");
        centre.textContent = C.area && C.area.length ? T.tplCentreArea : T.tplCentreView;
        centre.addEventListener("click", function () { tplCentre(); tplFit(); });
        box.querySelector(".og-tpl-done").addEventListener("click", finishTemplate);
        box.querySelector(".og-tpl-calc").addEventListener("click", maxCompute);
        box.style.display = "none";
        return box;
    }
});
var tplCtl = new TplCtl().addTo(map);
var tplBox = tplCtl.getContainer();

function tplParse(key, raw) {
    var spec = TPL_INPUT[key], v = parseNum(raw);
    if (v === null) return null;
    if (spec[1] === "int" && v !== Math.round(v)) return null;
    if (spec[3] !== null && v < spec[3]) return null;
    return v;
}
function tplField(holder, field) {
    var parts = field.split(":"), key = parts[0], spec = TPL_INPUT[key];
    var text = T[parts[1] || spec[0]];
    var row = L.DomUtil.create("label", "og-tpl-row", holder);
    if (spec[1] === "bool") {
        row.className = "og-tpl-row og-tpl-check";
        row.innerHTML = '<input type="checkbox"> <span>' + esc(text) + "</span>";
        var cb = row.querySelector("input");
        var off = (key === "clip" && !hasArea) || (key === "keep" && !hasPilots);
        cb.checked = !!P[key] && !off;
        cb.disabled = off;
        row.classList.toggle("og-off", off);
        cb.addEventListener("change", function () { P[key] = cb.checked; tplChanged(); });
        return;
    }
    row.innerHTML = "<span>" + esc(text) + '</span><input type="text" inputmode="decimal">';
    var inp = row.querySelector("input");
    inp.setAttribute("data-key", key);
    inp.value = String(P[key]);
    function apply() {
        var v = tplParse(key, inp.value);
        inp.classList.toggle("og-bad", v === null);
        if (v === null) return;
        var old = P[key];
        P[key] = v;
        if (tplCount(P.kind, P) > TPL_MAX) { P[key] = old; inp.classList.add("og-bad"); return; }
        tplChanged();
    }
    inp.addEventListener("input", apply);
    inp.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
        e.preventDefault();
        var v = tplParse(key, inp.value);
        if (v === null) v = P[key];
        v += (e.key === "ArrowUp" ? 1 : -1) * spec[2] * (e.shiftKey ? 5 : 1);
        if (spec[3] !== null) v = Math.max(spec[3], v);
        inp.value = String(Math.round(v * 1000) / 1000);
        apply();
    });
}
function tplChanged() {
    if (P.kind !== "max") { tplBuild(); return; }
    if (maxPts) maxStale = true;  // keep showing the old result until the next calculation
    updateInfo();
}
function tplRenderForm() {
    var form = tplBox.querySelector(".og-tpl-form"),
        common = tplBox.querySelector(".og-tpl-common");
    var isMax = P.kind === "max";
    form.innerHTML = ""; common.innerHTML = "";
    TPL_FIELDS[P.kind].forEach(function (f) { tplField(form, f); });
    if (!isMax) {
        tplField(common, "rot");
        tplField(common, "clip");
    }
    // The maximum layout follows the area: no rotation, clipping, centring or dragging.
    tplBox.querySelector(".og-tpl-calc").style.display = isMax ? "block" : "none";
    tplBox.querySelector(".og-tpl-centre").style.display = isMax ? "none" : "block";
    var hint = tplBox.querySelector(".og-tpl-maxhint");
    hint.style.display = isMax ? "block" : "none";
    hint.textContent = hasArea ? T.maxHint : T.maxNoArea;
    var dist = tplBox.querySelector(".og-tpl-maxdist");
    dist.style.display = isMax ? "block" : "none";
    dist.textContent = distText();
    common.style.display = isMax ? "none" : "block";
    tplCalcButton();
    tplBox.querySelectorAll(".og-tpl-kind").forEach(function (el) {
        el.classList.toggle("og-active", el.getAttribute("data-kind") === P.kind);
    });
}
function setTemplate(kind) {
    if (TPL_KINDS.indexOf(kind) < 0) return;
    P.kind = kind;
    tplRenderForm();
    tplBuild();
    if (kind === "max" && !maxPts && !maxBusy && hasArea) maxCompute();
}
function tplCalcButton() {
    var btn = tplBox.querySelector(".og-tpl-calc");
    btn.disabled = maxBusy || !hasArea;
    btn.textContent = maxBusy ? T.maxBusy : T.maxCalc;
}
function maxCompute() {
    if (maxBusy || !hasArea || !bridge) return;
    var bad = tplBox.querySelectorAll(".og-tpl-form input.og-bad").length;
    if (bad) { showToast(T.maxBadInput); return; }
    maxBusy = true; maxReq += 1;
    P.dist = DIST.dmin; P.margin = DIST.edge;
    tplCalcButton(); updateInfo();
    bridge.computeMaxLayout(JSON.stringify({ req: maxReq, d: P.dist, margin: P.margin,
                                             keep: P.keep && hasPilots }));
}
// "BHE distance 6 m, property distance 3 m (half the BHE distance)": the Borehole field's
function distText() {
    var edge = DIST.dneigh === null || DIST.dneigh === undefined
        ? T.distHalf.replace("%1", fmtNum(DIST.edge)) : fmtNum(DIST.edge) + " m";
    return T.distLine.replace("%1", fmtNum(DIST.dmin)).replace("%2", edge);
}
// Called by Python when the calculation is done: {req, bhes, seconds, error}.
function maxResult(res) {
    if (!res || res.req !== maxReq) return;
    maxBusy = false;
    if (res.error) { showToast(res.error); tplCalcButton(); updateInfo(); return; }
    maxPts = res.bhes; maxStale = false; maxInfo = res;
    tplCalcButton();
    if (editing === "template" && P.kind === "max") { tplBuild(); tplFit(); }
}
function tplClipOn() { return P.clip && !!(C.area && C.area.length); }
// the pairs of the template's kept BHEs closer than the BHE distance, and closer than the
// borehole diameter (overlapping: such a layout is never placed) (tplRestyle)
var tplClose = [], tplOverlap = [];
function tplRestyle() {
    var clip = tplClipOn();
    var kept = tplMarkers.filter(function (m) { return !clip || inside(m.getLatLng()); });
    tplClose = closePairs(kept.map(function (m) { return m.getLatLng(); }), DIST.dmin);
    tplOverlap = closePairs(kept.map(function (m) { return m.getLatLng(); }), DIST.overlap);
    var closeSet = new Set();
    tplClose.forEach(function (p) { closeSet.add(kept[p[0]]); closeSet.add(kept[p[1]]); });
    tplMarkers.forEach(function (m) {
        var el = m.getElement(), out = !inside(m.getLatLng());
        if (!el) return;
        el.classList.toggle("og-out", out && !clip);
        el.classList.toggle("og-ghost", out && clip);
        el.classList.toggle("og-near", nearEdge(m.getLatLng()));
        el.classList.toggle("og-close", closeSet.has(m));
    });
}
function tplOverlapText() {
    return T.tplOverlap.replace("%1", Number(DIST.overlap).toFixed(2));
}
function tplCloseHtml() {
    var html = tplOverlap.length ? '<div class="og-warn">' + esc(tplOverlapText()) + "</div>" : "";
    if (!tplClose.length) return html;
    return html + '<div class="og-warn">' + esc(closeText(tplClose.length, tplClose[0][2]))
        + "</div>";
}
""" r"""function tplBuildMax() {
    tplRel = [];
    tplMarkers = (maxPts || []).map(function (b) {
        var m = L.marker(L.latLng(b.lat, b.lon), {
            icon: L.divIcon({ className: "og-bhe" + (b.pilot ? " og-pilot" : ""),
                              iconSize: [14, 14],
                              iconAnchor: [7, 7] }),
            keyboard: false
        });
        m.bindTooltip(esc(b.name) + (b.pilot ? "<br>" + esc(T.pilot) : ""),
            { direction: "top", offset: [0, -8] });
        tplLayer.addLayer(m);
        return m;
    });
    tplRestyle();
    updateInfo();
}
function tplBuild() {
    tplLayer.clearLayers();
    if (P.kind === "max") { tplBuildMax(); return; }
    tplRel = tplOffsets();
    tplMarkers = tplRel.map(function (r, i) {
        var m = L.marker(toLL(tplAnchor[0] + r[0], tplAnchor[1] + r[1]), {
            icon: L.divIcon({ className: "og-bhe", iconSize: [14, 14], iconAnchor: [7, 7] }),
            draggable: true, keyboard: false, autoPan: true
        });
        m.bindTooltip("BHE-" + (i + 1), { direction: "top", offset: [0, -8] });
        // Dragging any BHE moves the whole layout.
        m.on("drag", function (e) {
            var xy = toXY(e.target.getLatLng());
            tplAnchor = [xy[0] - r[0], xy[1] - r[1]];
            tplMarkers.forEach(function (o, j) {
                if (j !== i) o.setLatLng(toLL(tplAnchor[0] + tplRel[j][0],
                    tplAnchor[1] + tplRel[j][1]));
            });
        });
        m.on("dragend", function () { tplRestyle(); updateInfo(); });
        tplLayer.addLayer(m);
        return m;
    });
    tplRestyle();
    updateInfo();
}
function tplCentre() {
    var c = areaGroup.getLayers().length ? areaGroup.getBounds().getCenter() : map.getCenter();
    tplAnchor = toXY(c);
    tplBuild();
}
function tplFit() {
    var opts = { paddingTopLeft: [290, 50], paddingBottomRight: [50, 70], maxZoom: 20 };
    if (tplMarkers.length > 1) {
        map.fitBounds(L.latLngBounds(tplMarkers.map(function (m) { return m.getLatLng(); })), opts);
    } else if (tplMarkers.length) map.setView(tplMarkers[0].getLatLng(), 20);
}
function tplSizeBox() { tplBox.style.maxHeight = Math.max(160, map.getSize().y - 90) + "px"; }
map.on("resize", tplSizeBox);
function tplKept() {
    var clip = tplClipOn();
    return tplMarkers.map(function (m) { return m.getLatLng(); })
        .filter(function (ll) { return !clip || inside(ll); });
}
function updateMaxInfo() {
    var html;
    if (!hasArea) html = "<div>" + esc(T.maxNoArea) + "</div>";
    else if (maxBusy) html = "<div>" + esc(T.maxBusy) + "</div>";
    else if (!maxPts) html = "<div>" + esc(T.maxHint) + "</div>";
    else {
        html = "<div><b>" + esc(T.maxCount.replace("%1", maxPts.length)
            .replace("%2", maxInfo.d)) + "</b></div>";
        if (maxInfo.margin > 0) html += "<div>" + esc(T.maxMarginInfo.replace("%1",
            maxInfo.margin)) + "</div>";
        if (maxInfo.pilots) html += "<div>" + esc(T.maxPilotsInfo.replace("%1",
            maxInfo.pilots)) + "</div>";
        html += tplCloseHtml();
        if (maxStale) html += '<div class="og-warn">' + esc(T.maxStale) + "</div>";
    }
    info.innerHTML = html;
    info.style.display = "block";
}
function updateTemplateInfo() {
    if (P.kind === "max") { updateMaxInfo(); return; }
    var e = extent(tplGen(P.kind, P));
    var out = tplMarkers.filter(function (m) { return !inside(m.getLatLng()); }).length;
    var html = "<div>" + esc(T.hintTpl) + "</div><div>"
        + esc(T.tplCount.replace("%1", tplKept().length).replace("%2", (e[2] - e[0]).toFixed(1))
              .replace("%3", (e[3] - e[1]).toFixed(1))) + "</div>";
    if (out && tplClipOn()) html += "<div>" + esc(T.tplClipped.replace("%1", out)) + "</div>";
    else if (out) html += '<div class="og-warn">' + esc(T.outsideCount.replace("%1",
        out)) + "</div>";
    html += tplCloseHtml();
    info.innerHTML = html;
    info.style.display = "block";
}
function enterTemplateEdit() {
    if (editing) return false;
    editing = "template";
    drawGrid();  // the background map stays as chosen, the grid comes over it
    map.removeLayer(layer);  // the template replaces the current layout
    if (C.template && C.template.anchor) {
        tplAnchor = toXY(L.latLng(C.template.anchor[0], C.template.anchor[1]));
    } else if (bhes.length) {
        tplAnchor = toXY(L.latLngBounds(bhes.map(function (b) { return b.ll; })).getCenter());
    } else {
        tplAnchor = toXY(areaGroup.getLayers().length
            ? areaGroup.getBounds().getCenter() : map.getCenter());
    }
    tplLayer.addTo(map);
    tplBox.style.display = "block";
    tplSizeBox();
    tplRenderForm();
    tplBuild();
    tplFit();
    return true;
}
function finishTemplate() {
    // a layout with overlapping BHEs (closer than the borehole diameter) is never placed
    if (tplOverlap.length && !(P.kind === "max" && (maxBusy || !maxPts || maxStale))) {
        showToast(tplOverlapText());
        return;
    }
    if (P.kind === "max") {
        if (maxBusy) { showToast(T.maxBusy); return; }
        if (!maxPts || maxStale) { showToast(T.maxFirst); return; }
        if (bridge) bridge.templateFinished(JSON.stringify({
            changed: true, bhes: maxPts, template: P }));
        return;
    }
    var a = toLL(tplAnchor[0], tplAnchor[1]);
    var payload = {
        changed: true,
        bhes: tplKept().map(function (ll, i) {
            return { name: "BHE-" + (i + 1), lat: ll.lat, lon: ll.lng, pilot: false };
        }),
        template: L.extend({}, P, { anchor: [a.lat, a.lng] })
    };
    if (bridge) bridge.templateFinished(JSON.stringify(payload));
}

// ---- groundwater flow: an arrow from the centre of the area ---------------
// deg: the azimuth the water flows to (0° = north, 90° = east, clockwise; batch P1, PE-08);
// with a spread the edges of the downstream cones (one per area part, from its centre) as
// dashed rays.
var flowLayer = L.layerGroup().addTo(map);
function areaSize() {  // the diagonal of the area's extent [m]
    var b = areaGroup.getBounds(), a = toXY(b.getSouthWest()), c = toXY(b.getNorthEast());
    return Math.sqrt(Math.pow(c[0] - a[0], 2) + Math.pow(c[1] - a[1], 2));
}
function drawFlow(on, deg, spread) {
    flowLayer.clearLayers();
    if (!on || !C.flow.centre || !areaGroup.getLayers().length) return;
    var a = (90 - deg) * Math.PI / 180, size = areaSize();  // the angle from east, anticlockwise
    var line = { color: "#2563EB", weight: 3, interactive: false };
    var o = toXY(L.latLng(C.flow.centre[0], C.flow.centre[1]));
    var len = Math.max(10, 0.35 * size), head = 0.25 * len;
    var tip = [o[0] + len * Math.cos(a), o[1] + len * Math.sin(a)];
    L.polyline([toLL(o[0], o[1]), toLL(tip[0], tip[1])], line).addTo(flowLayer);
    [a + 0.85 * Math.PI, a - 0.85 * Math.PI].forEach(function (b) {
        L.polyline([toLL(tip[0], tip[1]),
            toLL(tip[0] + head * Math.cos(b), tip[1] + head * Math.sin(b))], line).addTo(flowLayer);
    });
    if (spread === null) return;
    var ray = { color: "#2563EB", weight: 1.5, dashArray: "6 5", interactive: false };
    C.flow.apexes.forEach(function (p) {
        var q = toXY(L.latLng(p[0], p[1]));
        [-1, 1].forEach(function (side) {
            var b = a + side * spread * Math.PI / 180;
            L.polyline([toLL(q[0], q[1]),
                toLL(q[0] + size * Math.cos(b), q[1] + size * Math.sin(b))], ray).addTo(flowLayer);
        });
    });
}
drawFlow(C.flow.on, C.flow.deg, null);

// ---- soil sensors on the property boundary (exterior of the area) ----------
// Small squares in a pane of their own below the BHE markers; they take mouse
// events only in the sensor editor.
map.createPane("ogSensors").style.zIndex = 590;
function sensorList(points) {
    return (points || []).map(function (p) { return { ll: L.latLng(p[0], p[1]) }; });
}
var sensors = sensorList(C.sensors), sensorLayer = L.layerGroup().addTo(map);
var sensorMode = "move", sensorSel = null;
// the exterior rings in metres: an added or moved sensor snaps to the nearest point on them
var borderXY = (C.area || []).map(function (part) {
    return part[0].map(function (q) { return toXY(L.latLng(q[0], q[1])); });
});
function snapLL(ll) {
    var p = toXY(ll), best = null, bestD = Infinity;
    borderXY.forEach(function (ring) {
        for (var i = 0; i < ring.length; i++) {
            var a = ring[i], b = ring[(i + 1) % ring.length], dx = b[0] - a[0], dy = b[1] - a[1];
            var l2 = dx * dx + dy * dy;
            var t = l2 > 0 ? ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2 : 0;
            t = Math.max(0, Math.min(1, t));
            var x = a[0] + t * dx, y = a[1] + t * dy;
            var d = (p[0] - x) * (p[0] - x) + (p[1] - y) * (p[1] - y);
            if (d < bestD) { bestD = d; best = [x, y]; }
        }
    });
    return best ? toLL(best[0], best[1]) : ll;
}
function addSensor(s) {
    var live = editing === "sensor";
    var m = L.marker(s.ll, {
        pane: "ogSensors", interactive: live, keyboard: false,
        draggable: live && sensorMode === "move",
        icon: L.divIcon({ className: "og-sensor", iconSize: [8, 8], iconAnchor: [4, 4] })
    });
    if (live) {
        m.on("click", function () { selectSensor(s); });
        m.on("dragstart", function () { selectSensor(s); });
        m.on("drag", function (e) {
            s.ll = snapLL(e.target.getLatLng()); e.target.setLatLng(s.ll); updateInfo();
        });
        m.on("dragend", function () { m.setLatLng(s.ll); dirty = true; updateInfo(); });
    }
    s.marker = m;
    sensorLayer.addLayer(m);
}
function drawSensors() { sensorLayer.clearLayers(); sensors.forEach(addSensor); }
drawSensors();

// ---- sensor editor: select / move, add, delete --------------------------------
var sensorTools = toolbar([
    ["move", T.move, function () { setSensorMode("move"); }],
    ["add", T.addSensor, function () { setSensorMode("add"); }],
    ["del", T.delSensor, deleteSensor],
    ["done", T.done, finishSensors]
]);
function setSensorMode(m) {
    sensorMode = m;
    sensorTools.move.classList.toggle("og-active", m === "move");
    sensorTools.add.classList.toggle("og-active", m === "add");
    container.classList.toggle("og-adding", m === "add");
    sensors.forEach(function (s) {
        if (m === "move") s.marker.dragging.enable(); else s.marker.dragging.disable();
    });
    updateInfo();
}
function selectSensor(s) {
    var old = sensorSel;
    sensorSel = s;
    [old, s].forEach(function (x) {
        var el = x && x.marker.getElement();
        if (el) el.classList.toggle("og-sel", x === sensorSel);
    });
    updateInfo();
}
function deleteSensor() {
    if (editing !== "sensor" || !sensorSel) return;
    sensorLayer.removeLayer(sensorSel.marker);
    sensors.splice(sensors.indexOf(sensorSel), 1);
    sensorSel = null; dirty = true; updateInfo();
}
function updateSensorInfo() {
    var html = "<div>" + esc(sensorMode === "add" ? T.hintSensorAdd : T.hintSensorMove) + "</div>"
        + "<div>" + esc(T.sensorCount.replace("%1", sensors.length)) + "</div>";
    if (sensorSel) {
        var xy = toXY(sensorSel.ll);
        html += "<div>X " + xy[0].toFixed(2) + " m &nbsp; Y " + xy[1].toFixed(2) + " m</div>";
    }
    info.innerHTML = html;
    info.style.display = "block";
}
// start: the sensors to begin with ([[lat, lon], ...]; null: the saved ones)
function enterSensorEdit(start) {
    if (editing) return false;
    editing = "sensor"; dirty = false; sensorSel = null;
    if (start) sensors = sensorList(start);
    container.classList.add("og-sensor-editing");
    drawSensors();
    sensorTools.getContainer().style.display = "block";
    setSensorMode("move");
    if (areaGroup.getLayers().length) map.fitBounds(areaGroup.getBounds(), { padding: [40, 40] });
    return true;
}
function finishSensors() {
    var payload = {
        changed: dirty,
        points: sensors.map(function (s) { return [s.ll.lat, s.ll.lng]; })
    };
    if (bridge) bridge.sensorsFinished(JSON.stringify(payload));
}
map.on("click", function (e) {
    if (editing !== "sensor") return;
    if (sensorMode !== "add") { selectSensor(null); return; }
    var s = { ll: snapLL(e.latlng) };
    sensors.push(s); addSensor(s); dirty = true;
    selectSensor(s);
});
document.addEventListener("keydown", function (e) {
    if (editing !== "sensor") return;
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deleteSensor(); }
    else if (e.key === "Escape") { setSensorMode("move"); selectSensor(null); }
});

// ---- sensor panel: placed every spacing m, with groundwater only downstream ----
var SP = L.extend({ spacing: 10, groundwater: false, direction: 0, spread: 15 }, C.sensorSet);
// key: [label key, arrow-key step, minimum, maximum] (null: no bound)
var SET_INPUT = { spacing: ["fSpacing", 1, 1, null], direction: ["fFlowDir", 5, null, null],
                  spread: ["fSpread", 1, 0, 90] };
var setReq = 0, setPts = null, setResMode = null, setStale = false;
var SetCtl = L.Control.extend({
    options: { position: "topleft" },
    onAdd: function () {
        var box = L.DomUtil.create("div", "og-tpl");
        L.DomEvent.disableClickPropagation(box);
        L.DomEvent.disableScrollPropagation(box);
        L.DomEvent.on(box, "keydown keyup keypress", L.DomEvent.stopPropagation);
        // the groundwater texts behind the "i" of its row; only the missing subsurface
        // stays visible
        box.innerHTML = '<div class="og-tpl-title">' + esc(T.sensorTitle) + "</div>"
            + '<div class="og-set-spacing"></div><div class="og-tpl-sep"></div>'
            + infoRow('<label class="og-tpl-row og-tpl-check">'
                + '<input type="checkbox" class="og-set-gw"> <span>'
                + esc(T.fGroundwater) + "</span></label>",
                T.flowConvention + (SP.shared ? " " + T.flowShared : ""))
            + '<div class="og-set-flow"></div>'
            + (SP.shared ? "" : '<div class="og-tpl-hint">' + esc(T.flowLocal) + "</div>")
            + '<button type="button" class="og-tpl-btn og-set-preview">' + esc(T.preview)
            + "</button>"
            + '<button type="button" class="og-tpl-btn og-primary og-set-save">' + esc(T.save)
            + "</button>"
            + '<button type="button" class="og-tpl-btn og-set-cancel">' + esc(T.cancel)
            + "</button>";
        setField(box.querySelector(".og-set-spacing"), "spacing");
        setField(box.querySelector(".og-set-flow"), "direction");
        setField(box.querySelector(".og-set-flow"), "spread");
        bindInfo(box);
        var gw = box.querySelector(".og-set-gw");
        gw.checked = !!SP.groundwater;
        gw.addEventListener("change", function () { SP.groundwater = gw.checked; setChanged(); });
        box.querySelector(".og-set-preview").addEventListener("click", sensorPreview);
        box.querySelector(".og-set-save").addEventListener("click", function () {
            finishSensorSet(true);
        });
        box.querySelector(".og-set-cancel").addEventListener("click", function () {
            finishSensorSet(false);
        });
        box.style.display = "none";
        return box;
    }
});
function setParse(key, raw) {
    var spec = SET_INPUT[key], v = parseNum(raw);
    if (v === null) return null;
    if ((spec[2] !== null && v < spec[2]) || (spec[3] !== null && v > spec[3])) return null;
    return v;
}
function setField(holder, key) {
    var spec = SET_INPUT[key], row = L.DomUtil.create("label", "og-tpl-row", holder);
    row.innerHTML = "<span>" + esc(T[spec[0]]) + '</span><input type="text" inputmode="decimal">';
    var inp = row.querySelector("input");
    inp.value = String(SP[key]);
    function apply() {
        var v = setParse(key, inp.value);
        inp.classList.toggle("og-bad", v === null);
        if (v === null) return;
        SP[key] = v;
        setChanged();
    }
    inp.addEventListener("input", apply);
    inp.addEventListener("keydown", function (e) {
        if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
        e.preventDefault();
        var v = setParse(key, inp.value);
        if (v === null) v = SP[key];
        v += (e.key === "ArrowUp" ? 1 : -1) * spec[1] * (e.shiftKey ? 5 : 1);
        if (spec[2] !== null) v = Math.max(spec[2], v);
        if (spec[3] !== null) v = Math.min(spec[3], v);
        inp.value = String(Math.round(v * 1000) / 1000);
        apply();
    });
}
var setBox = new SetCtl().addTo(map).getContainer();
// Direction and spread count only with groundwater flow.
function setFlowFields() {
    var flow = setBox.querySelector(".og-set-flow");
    flow.classList.toggle("og-off", !SP.groundwater);
    flow.querySelectorAll("input").forEach(function (inp) { inp.disabled = !SP.groundwater; });
}
function setBad() {
    return setBox.querySelectorAll("input.og-bad:not(:disabled)").length > 0;
}
function setChanged() {
    if (setPts) setStale = true;  // keep showing the last preview until the next one
    setFlowFields();
    drawFlow(SP.groundwater, SP.direction, SP.spread);
    updateInfo();
}
function sensorPreview() {
    if (!bridge) return;
    if (setBad()) { showToast(T.maxBadInput); return; }
    setReq += 1;
    bridge.computeSensors(JSON.stringify(L.extend({ req: setReq }, SP)));
}
// Called by Python with the preview: {req, points, mode} or {req, error}.
function sensorResult(res) {
    if (!res || res.req !== setReq || editing !== "sensorset") return;
    if (res.error) { showToast(res.error); return; }
    setPts = res.points; setResMode = res.mode; setStale = false;
    sensors = sensorList(setPts);
    drawSensors();
    updateInfo();
}
function updateSensorSetInfo() {
    var html = "<div>" + esc(T.hintSensorSet) + "</div>";
    if (setPts) {
        html += "<div><b>" + esc(T.sensorCount.replace("%1", setPts.length)) + "</b></div>";
        if (SP.groundwater && setResMode !== "downstream") {
            html += '<div class="og-warn">' + esc(T.sensorNoCone) + "</div>";
        }
        if (setStale) html += '<div class="og-warn">' + esc(T.sensorStale) + "</div>";
    }
    info.innerHTML = html;
    info.style.display = "block";
}
function enterSensorSet() {
    if (editing) return false;
    editing = "sensorset";
    setBox.style.display = "block";
    setFlowFields();
    drawFlow(SP.groundwater, SP.direction, SP.spread);
    if (areaGroup.getLayers().length) map.fitBounds(areaGroup.getBounds(),
        { paddingTopLeft: [290, 50], paddingBottomRight: [50, 70] });
    updateInfo();
    sensorPreview();
    return true;
}
function finishSensorSet(save) {
    if (save && setBad()) { showToast(T.maxBadInput); return; }
    if (bridge) bridge.sensorsSet(JSON.stringify(L.extend({ save: save }, SP)));
}

// ---- initial layout of the optimization: its regions, panel and preview ----------
// The regions (one convex cell per BHE) the optimization moves the BHEs in, in a pane of
// their own above the area and below the sensors and BHEs.  The "Regions" switch (top
// right) shows / hides them; grey while the saved initial layout is outdated.
map.createPane("ogCells").style.zIndex = 450;
map.getPane("ogCells").style.pointerEvents = "none";
var CELLS = L.extend({ polys: [], stale: false, show: true }, C.cells || {});
var cellLayer = L.layerGroup(), slLayer = L.layerGroup().addTo(map);
function cellDraw(group, rings, stale) {
    var col = stale ? "#94A3B8" : "#0F766E";
    (rings || []).forEach(function (r) {
        if (!r || r.length < 3) return;
        L.polygon(r, { pane: "ogCells", interactive: false, color: col, weight: 1.5,
                       dashArray: "4 3", fillColor: col, fillOpacity: 0.06 }).addTo(group);
    });
}
cellDraw(cellLayer, CELLS.polys, CELLS.stale);
// the "Regions" tick of the layer box, shown only when there are regions
var cellCtl = CELLS.polys.length ? { row: baseCtl.cellsRow, cb: baseCtl.cellsCb } : null;
if (cellCtl) {
    cellCtl.row.style.display = "";
    cellCtl.row.classList.toggle("og-off", !!CELLS.stale);
    cellCtl.row.title = CELLS.stale ? T.regionsStale : T.regionsTip;
    cellCtl.cb.checked = !!CELLS.show;
    cellCtl.cb.addEventListener("change", function () {
        cellShow(cellCtl.cb.checked);
        if (bridge) bridge.cellsToggled(cellCtl.cb.checked);
    });
}
// The saved regions step back while the start-layout panel shows its preview.
function cellShow(on) {
    CELLS.show = !!on;
    if (cellCtl) cellCtl.cb.checked = CELLS.show;
    var vis = CELLS.show && editing !== "startlayout";
    if (vis && !map.hasLayer(cellLayer)) map.addLayer(cellLayer);
    else if (!vis && map.hasLayer(cellLayer)) map.removeLayer(cellLayer);
}
cellShow(CELLS.show);

// Panel: the start positions and their regions, calculated in Python (a worker thread:
// the flow-biased CVT can take a while) and previewed here; Save keeps them.
// d_min and the distance to the property boundary are the Borehole field's (DIST): shown in
// the panel, sent with its values
var SL = L.extend({ mode: "random", n: 9, nTable: 0, nPilots: 0, groundwater: false,
                    velocity: 0, direction: 0, shared: false }, C.startSet || {});
var SL_MODES = ["random", "table", "cells"];
// key: [label key, whole number, arrow-key step (null: none)]
var SL_INPUT = { n: ["fSlN", true, 1],
                 velocity: ["fSlVelocity", false, null], direction: ["fFlowDir", false, 5] };
var slReq = 0, slBusy = false, slRes = null, slStale = false;
// the values (JSON) of the running calculation and of the result shown: the preview is
// stale while the inputs differ from those it was calculated for, also when they change
// during a calculation
var slSentVals = null, slResVals = null;
if (SL_MODES.indexOf(SL.mode) < 0) SL.mode = "random";
function slParse(key, raw) {
    var v = parseNum(raw);
    if (v === null) return null;
    if (SL_INPUT[key][1] && v !== Math.round(v)) return null;
    if (key === "n" && v < Math.max(1, SL.nPilots)) return null;
    // the velocity is 0 or more: the flow's direction is the azimuth (batch P1, PE-10)
    if (key === "velocity" && v < 0) return null;
    return v;
}
function slField(holder, key) {
    var spec = SL_INPUT[key], row = L.DomUtil.create("label", "og-tpl-row", holder);
    row.innerHTML = "<span>" + esc(T[spec[0]]) + '</span><input type="text" inputmode="decimal">';
    var inp = row.querySelector("input");
    inp.setAttribute("data-key", key);
    if (key === "velocity") inp.classList.add("og-sl-long");
    inp.value = String(SL[key]);
    function apply() {
        var v = slParse(key, inp.value);
        inp.classList.toggle("og-bad", v === null);
        if (key === "velocity") {
            // a typed negative velocity: the line under the field says what to do instead
            var typed = parseNum(inp.value), neg = typed !== null && typed < 0;
            var line = holder.querySelector(".og-sl-vneg");
            if (line) line.style.display = neg ? "block" : "none";
            inp.title = neg ? T.velNegative : "";
        }
        if (v === null) return;
        SL[key] = v;
        slChanged();
    }
    inp.addEventListener("input", apply);
    inp.addEventListener("keydown", function (e) {
        if ((e.key !== "ArrowUp" && e.key !== "ArrowDown") || spec[2] === null) return;
        e.preventDefault();
        var v = slParse(key, inp.value);
        if (v === null) v = SL[key];
        v += (e.key === "ArrowUp" ? 1 : -1) * spec[2] * (e.shiftKey ? 5 : 1);
        if (key === "n") v = Math.max(1, SL.nPilots, v);
        inp.value = String(Math.round(v * 1000) / 1000);
        apply();
    });
}
var SlCtl = L.Control.extend({
    options: { position: "topleft" },
    onAdd: function () {
        var box = L.DomUtil.create("div", "og-tpl og-sl");
        L.DomEvent.disableClickPropagation(box);
        L.DomEvent.disableScrollPropagation(box);
        L.DomEvent.on(box, "keydown keyup keypress", L.DomEvent.stopPropagation);
        var html = '<div class="og-tpl-title">' + esc(T.slTitle) + "</div>";
        SL_MODES.forEach(function (m) {
            html += '<label class="og-tpl-row og-tpl-check og-sl-mode">'
                + '<input type="radio" name="og-sl-mode" value="' + m + '"> <span>'
                + esc(T["slMode_" + m]) + "</span></label>";
        });
        // what the distances and the groundwater row mean is behind their "i"; only the
        // missing subsurface stays visible
        html += '<div class="og-tpl-hint og-sl-modehint"></div>'
            + '<div class="og-sl-fields"></div>'
            + infoRow('<div class="og-tpl-dist og-sl-dist"></div>', T.slDminHint)
            + '<div class="og-tpl-sep"></div>'
            + infoRow('<label class="og-tpl-row og-tpl-check">'
                + '<input type="checkbox" class="og-sl-gw"> <span>' + esc(T.fGroundwater)
                + "</span></label>", T.slFlowHint + (SL.shared ? " " + T.slFlowShared : ""))
            + '<div class="og-set-flow og-sl-flow"></div>'
            + (SL.shared ? "" : '<div class="og-tpl-hint">' + esc(T.slFlowLocal) + "</div>")
            + '<button type="button" class="og-tpl-btn og-sl-calc">' + esc(T.maxCalc)
            + "</button>"
            + '<button type="button" class="og-tpl-btn og-primary og-sl-save">' + esc(T.save)
            + "</button>"
            + '<button type="button" class="og-tpl-btn og-sl-cancel">' + esc(T.cancel)
            + "</button>";
        box.innerHTML = html;
        box.querySelectorAll('input[name="og-sl-mode"]').forEach(function (rb) {
            rb.checked = rb.value === SL.mode;
            rb.addEventListener("change", function () {
                if (rb.checked) { SL.mode = rb.value; slChanged(); }
            });
        });
        var fields = box.querySelector(".og-sl-fields"), flow = box.querySelector(".og-sl-flow");
        slField(fields, "n");
        slField(flow, "velocity");
        var vneg = L.DomUtil.create("div", "og-tpl-hint og-warn og-sl-vneg", flow);
        vneg.textContent = T.velNegative;
        vneg.style.display = "none";
        slField(flow, "direction");
        bindInfo(box);
        var gw = box.querySelector(".og-sl-gw");
        gw.checked = !!SL.groundwater;
        gw.addEventListener("change", function () { SL.groundwater = gw.checked; slChanged(); });
        box.querySelector(".og-sl-calc").addEventListener("click", slCompute);
        box.querySelector(".og-sl-save").addEventListener("click", function () {
            finishStartLayout(true);
        });
        box.querySelector(".og-sl-cancel").addEventListener("click", function () {
            finishStartLayout(false);
        });
        box.style.display = "none";
        return box;
    }
});
var slBox = new SlCtl().addTo(map).getContainer();
function slSizeBox() { slBox.style.maxHeight = Math.max(160, map.getSize().y - 90) + "px"; }
map.on("resize", slSizeBox);
// The count is the table's in the modes that start from it; direction and velocity count
// only with groundwater flow.
function slSync() {
    var nInp = slBox.querySelector('input[data-key="n"]'), fixed = SL.mode !== "random";
    if (fixed) { nInp.value = String(SL.nTable); nInp.classList.remove("og-bad"); }
    else if (nInp.disabled) nInp.value = String(SL.n);
    nInp.disabled = fixed;
    var flow = slBox.querySelector(".og-sl-flow");
    flow.classList.toggle("og-off", !SL.groundwater);
    flow.querySelectorAll("input").forEach(function (inp) { inp.disabled = !SL.groundwater; });
    slBox.querySelector(".og-sl-modehint").textContent = T["slHint_" + SL.mode];
    slBox.querySelector(".og-sl-dist").textContent = distText();
    var calc = slBox.querySelector(".og-sl-calc");
    calc.disabled = slBusy || !hasArea;
    calc.textContent = slBusy ? T.maxBusy : T.maxCalc;
}
function slBad() {
    return slBox.querySelectorAll("input.og-bad:not(:disabled)").length > 0;
}
function slValues() {
    return { mode: SL.mode, n: SL.mode === "random" ? SL.n : SL.nTable, dmin: DIST.dmin,
             dneigh: DIST.dneigh === undefined ? null : DIST.dneigh,
             groundwater: !!SL.groundwater, velocity: SL.velocity, direction: SL.direction };
}
function slChanged() {
    // keep showing the last result until the next calculation, marked stale
    if (slRes) slStale = JSON.stringify(slValues()) !== slResVals;
    slSync();
    drawFlow(SL.groundwater, SL.velocity < 0 ? SL.direction + 180 : SL.direction, null);
    updateInfo();
}
function slCompute() {
    if (slBusy || !bridge) return;
    if (!hasArea) { showToast(T.maxNoArea); return; }
    if (slBad()) { showToast(T.maxBadInput); return; }
    if (SL.mode !== "random" && SL.nTable < 1) { showToast(T.slNoTable); return; }
    slBusy = true; slReq += 1;
    slSentVals = JSON.stringify(slValues());
    slSync(); updateInfo();
    bridge.computeStartLayout(JSON.stringify(L.extend({ req: slReq }, slValues())));
}
// The preview replaces the BHE markers: positions (pilots purple) and their regions.
function slShow() {
    slLayer.clearLayers();
    if (!slRes) { if (!map.hasLayer(layer)) map.addLayer(layer); return; }
    if (map.hasLayer(layer)) map.removeLayer(layer);
    cellDraw(slLayer, slRes.cells, false);
    (slRes.bhes || []).forEach(function (b) {
        var m = L.marker(L.latLng(b.lat, b.lon), {
            icon: L.divIcon({ className: "og-bhe" + (b.pilot ? " og-pilot" : ""),
                              iconSize: [14, 14], iconAnchor: [7, 7] }),
            keyboard: false
        });
        m.bindTooltip(esc(b.name) + (b.pilot ? "<br>" + esc(T.pilot) : ""),
            { direction: "top", offset: [0, -8] });
        slLayer.addLayer(m);
    });
}
// Called by Python when the calculation is done: {req, bhes, cells, beta, notes, warning,
// seconds} or {req, error}.
function startResult(res) {
    if (!res || res.req !== slReq || editing !== "startlayout") return;
    slBusy = false;
    if (res.error) { slSync(); updateInfo(); showToast(res.error); return; }
    slRes = res; slResVals = slSentVals;
    slStale = JSON.stringify(slValues()) !== slResVals;
    slShow();
    slSync();
    updateInfo();
}
function updateStartInfo() {
    var html;
    if (!hasArea) html = "<div>" + esc(T.maxNoArea) + "</div>";
    else if (slBusy) html = "<div>" + esc(T.slBusy) + "</div>";
    else if (!slRes) html = "<div>" + esc(T.slHint) + "</div>";
    else {
        html = "<div><b>" + esc(T.slCount.replace("%1", (slRes.bhes || []).length)) + "</b>";
        if (typeof slRes.beta === "number" && isFinite(slRes.beta)) {
            html += " &nbsp; β = " + esc(Number(slRes.beta).toPrecision(3)) + " 1/m";
        }
        if (typeof slRes.seconds === "number") html += " &nbsp; (" + slRes.seconds.toFixed(1) + " s)";
        html += "</div>";
        (slRes.notes || []).forEach(function (n) { html += "<div>" + esc(n) + "</div>"; });
        if (slRes.warning) html += '<div class="og-warn">' + esc(slRes.warning) + "</div>";
        if (slStale) html += '<div class="og-warn">' + esc(T.maxStale) + "</div>";
    }
    info.innerHTML = html;
    info.style.display = "block";
}
function enterStartLayout() {
    if (editing) return false;
    editing = "startlayout";
    cellShow(CELLS.show);
    slBox.style.display = "block";
    slSizeBox();
    slSync();
    drawFlow(SL.groundwater, SL.velocity < 0 ? SL.direction + 180 : SL.direction, null);
    if (areaGroup.getLayers().length) map.fitBounds(areaGroup.getBounds(),
        { paddingTopLeft: [290, 50], paddingBottomRight: [50, 70] });
    updateInfo();
    return true;
}
function finishStartLayout(save) {
    if (save) {
        if (slBusy) { showToast(T.maxBusy); return; }
        if (!slRes || slStale) { showToast(T.maxFirst); return; }
        if (slBad()) { showToast(T.maxBadInput); return; }
    }
    if (bridge) bridge.startLayoutSet(JSON.stringify({ save: !!save, req: slRes ? slRes.req : null,
                                                       values: slValues() }));
}
// Called by Python when the BHE distance or the property distance changed (Borehole
// field): {dist: {dmin, dneigh, edge}, near: {d, band}, cellsStale, notice}.  The band, the
// marks of the BHEs (property and BHE distance) and the panels follow; a result of
// "Maximum in area" becomes stale.
function setDistances(data) {
    if (!data) return;
    DIST = L.extend(DIST, data.dist || {});
    NEAR = L.extend(NEAR, data.near || {});
    if (data.notice) showToast(data.notice);
    drawBand();
    markClose(true);
    tplRestyle();
    if (maxPts) maxStale = true;
    if (editing === "template") tplRenderForm();
    if (typeof data.cellsStale === "boolean" && data.cellsStale !== !!CELLS.stale) {
        CELLS.stale = data.cellsStale;
        cellLayer.clearLayers();
        cellDraw(cellLayer, CELLS.polys, CELLS.stale);
        if (cellCtl) {
            cellCtl.row.classList.toggle("og-off", !!CELLS.stale);
            cellCtl.row.title = CELLS.stale ? T.regionsStale : T.regionsTip;
        }
    }
    updateInfo();
}
if (C.notice) showToast(C.notice.text, !C.notice.warn);

map.on("click", function (e) {
    if (editing !== "bhe") return;
    if (mode !== "add") { select(null); return; }
    // closer than the borehole diameter to a BHE: not added (batch P1, ROB-06)
    var hit = overlapAt(e.latlng, null);
    if (hit) { showToast(overlapText(hit)); return; }
    var b = { name: nextName(), ll: e.latlng, close: null };
    bhes.push(b); addMarker(b); dirty = true;
    markClose();
    select(b); warnIfOutside(b);
});
document.addEventListener("keydown", function (e) {
    if (editing === "area") { if (e.key === "Escape") setAreaMode(null); return; }
    if (editing !== "bhe") return;
    if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); deleteSelected(); }
    else if (e.key === "Escape") { setMode("move"); select(null); }
});
map.on("moveend", function () {
    if (!bridge) return;
    var c = map.getCenter();
    bridge.viewChanged(c.lat, c.lng, map.getZoom());
});

gridOn = !!C.grid;
baseCtl.gridCb.checked = gridOn;
setBasemap(C.basemap);
window.OG = { enterEdit: enterEdit, finish: finish, setMode: setMode, select: select,
              deleteSelected: deleteSelected, bhes: bhes, map: map,
              enterAreaEdit: enterAreaEdit, finishArea: finishArea, setAreaMode: setAreaMode,
              areaGroup: areaGroup, enterPilotEdit: enterPilotEdit, finishPilots: finishPilots,
              enterTemplateEdit: enterTemplateEdit, finishTemplate: finishTemplate,
              setTemplate: setTemplate, template: P,
              templateMarkers: function () { return tplMarkers; },
              maxCompute: maxCompute, maxResult: maxResult,
              enterSensorSet: enterSensorSet, finishSensorSet: finishSensorSet,
              sensorPreview: sensorPreview, sensorResult: sensorResult,
              enterSensorEdit: enterSensorEdit, finishSensors: finishSensors,
              setSensorMode: setSensorMode, selectSensor: selectSensor,
              deleteSensor: deleteSensor, sensors: function () { return sensors; },
              enterStartLayout: enterStartLayout, finishStartLayout: finishStartLayout,
              slCompute: slCompute, startResult: startResult, startSet: SL,
              startPreview: function () { return slRes; }, cellShow: cellShow,
              cellsShown: function () { return map.hasLayer(cellLayer); },
              setDistances: setDistances, nearEdge: nearEdge,
              distances: function () { return { dist: DIST, near: NEAR }; },
              bandCount: function () { return bandLayer.getLayers().length; },
              nearNames: function () {
                  return bhes.filter(function (b) { return nearEdge(b.ll); })
                      .map(function (b) { return b.name; });
              },
              closePairs: closePairs, closeNames: closeNames,
              overlapAt: overlapAt, overlapNames: overlapNames, overlapCount: overlapCount,
              templateOverlapCount: function () { return tplOverlap.length; },
              basemapOn: function () { return basemapOn; }, setGrid: setGrid,
              setBasemap: setBasemap, tiles: function () { return tiles; },
              gridShown: gridShown, grid: grid, editing: function () {
                  return editing;
              },
              toastText: function () {
                  return toast.style.display === "block" ? toast.textContent : "";
              },
              parseNum: parseNum,
              closeLineCount: function () { return closeLines.getLayers().length; },
              templateCloseCount: function () { return tplClose.length; },
              context: CTX, contextCount: function () { return ctxLayer.getLayers().length; },
              pinShown: function () { return !!ctxPin; } };
"""

_GEOMAN_URL = "https://unpkg.com/@geoman-io/leaflet-geoman-free@2.17.0/dist/leaflet-geoman"


class _GeomanAssets(JSCSSMixin, MacroElement):
    """Loads Leaflet-Geoman (drawing and editing shapes) after Leaflet itself: the files
    bundled with the app (``gui/resources/web``, :mod:`gui.core.web_assets`), so the map
    works offline; the CDN only when a bundled file is missing (batch T3)."""

    _template = Template("")
    default_js = [("leaflet_geoman_js", web_assets.url(web_assets.GEOMAN_JS, _GEOMAN_URL + ".js"))]
    default_css = [
        ("leaflet_geoman_css", web_assets.url(web_assets.GEOMAN_CSS, _GEOMAN_URL + ".css"))
    ]


_QWEBCHANNEL_JS = None


def _qwebchannel_js():
    """Return Qt's qwebchannel.js so the map page can talk to Python."""
    global _QWEBCHANNEL_JS
    if _QWEBCHANNEL_JS is None:
        f = QFile(":/qtwebchannel/qwebchannel.js")
        _QWEBCHANNEL_JS = ""
        if f.open(QIODevice.OpenModeFlag.ReadOnly):
            _QWEBCHANNEL_JS = bytes(f.readAll()).decode("utf-8")
            f.close()
    return _QWEBCHANNEL_JS


class _MapBridge(QObject):
    """Receives map events from the web page (Qt web channel)."""

    def __init__(self, dialog):
        super().__init__(dialog)
        self._dialog = dialog

    @Slot(bool)
    def basemapToggled(self, on):
        self._dialog._on_basemap_toggled(on)

    @Slot(bool)
    def gridToggled(self, on):
        self._dialog._on_grid_toggled(on)  # pylint: disable=protected-access

    @Slot(float, float, float)
    def viewChanged(self, lat, lon, zoom):
        self._dialog._map_view = ([lat, lon], zoom)

    @Slot(str)
    def editFinished(self, payload):
        # Leave the web channel call before a modal question opens.
        QTimer.singleShot(0, lambda: self._dialog._on_edit_finished(payload))

    @Slot(str)
    def areaFinished(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._on_area_finished(payload))

    @Slot(str)
    def pilotFinished(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._on_pilot_finished(payload))

    @Slot(str)
    def templateFinished(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._on_template_finished(payload))

    @Slot(str)
    def computeMaxLayout(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._compute_max_layout(payload))

    @Slot(str)
    def computeSensors(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._compute_sensors(payload))

    @Slot(str)
    def sensorsSet(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._on_sensors_set(payload))

    @Slot(str)
    def sensorsFinished(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._on_sensors_finished(payload))

    @Slot(str)
    def computeStartLayout(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._compute_start_layout(payload))

    @Slot(str)
    def startLayoutSet(self, payload):
        QTimer.singleShot(0, lambda: self._dialog._on_start_layout_set(payload))

    @Slot(bool)
    def cellsToggled(self, on):
        self._dialog._on_cells_toggled(on)


def _degrees(value) -> float:
    """A direction [°] from saved text; blank or not a number is 0 (east), as in the run."""
    try:
        angle = float(str(value).replace(",", ".").strip())
    except ValueError:
        return 0.0
    return angle if math.isfinite(angle) else 0.0


def _nonnegative(value):
    """A number >= 0 from saved text (a flow velocity [m/s], a distance [m], β [1/m]); None
    when blank, not a number or below 0."""
    try:
        number = float(str(value).replace(",", ".").strip())
    except ValueError:
        return None
    return number if math.isfinite(number) and number >= 0.0 else None


def _positive(value):
    """A number > 0 from text (a distance [m]); None when blank, not a number or not above 0."""
    number = _nonnegative(value)
    return number if number is not None and number > 0.0 else None


def _finite_number(value):
    """A finite number from saved text (a flow velocity [m/s]: a negative one reverses the
    flow, as in ``gui_adapter.build_parameters``); None when blank or not a number."""
    try:
        number = float(str(value).replace(",", ".").strip())
    except ValueError:
        return None
    return number if math.isfinite(number) else None


# app setting: the regions of the saved start layout shown on the map (not a run input)
_SHOW_REGIONS_KEY = "config_show_start_regions"
# user settings: the "Map" and "Grid" ticks of the layer box (OpenStreetMap on and the grid
# off by default), kept for the next System configuration (batch P1, PE-18; P3)
_BASEMAP_KEY = "layout_map_background"
_GRID_KEY = "layout_map_grid"
# the borehole diameter [m] when limits["overlap"] is not given (as
# gui.core.input_rules.DEFAULT_BOREHOLE_DIAMETER_M): BHEs closer than it overlap
_OVERLAP_DEFAULT = 0.152


def _json_default(value):
    """JSON for numpy values in a worker result (arrays and numbers as lists / numbers)."""
    if hasattr(value, "tolist"):
        return value.tolist()
    raise TypeError(f"{type(value).__name__} is not JSON serializable")


class _Caption(QLabel):
    """A caption of the left column that wraps only where its line does not fit.

    A word-wrapped QLabel asks for about 20 characters a line, so next to its info icon
    (``with_info``, which leaves the rest of the row empty) a short caption broke into
    three lines; this one asks for its whole line and wraps when the column is narrower.
    """

    def __init__(self):
        super().__init__()
        self.setWordWrap(True)

    def sizeHint(self):
        self.ensurePolished()
        margins = self.contentsMargins()
        width = (
            self.fontMetrics().horizontalAdvance(self.text())
            + margins.left()
            + margins.right()
            + 2 * self.margin()
            + 2
        )
        return QSize(width, self.heightForWidth(width))


class _LeftScroll(QScrollArea):
    """The left column: as tall as its content where there is room, else it scrolls.

    Its size hint is the content's height at the column's width (wrapped labels); its
    minimum is low, so the column never makes the page taller than the window (the map
    and the table keep the page's height), as the settings column of the calculation page.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("configSideScroll")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)

    def _content_height(self):
        content = self.widget()
        if content is None:
            return 0
        width = max(1, self.width() - 2 * self.frameWidth())
        height = content.heightForWidth(width) if content.hasHeightForWidth() else -1
        return height if height >= 0 else content.sizeHint().height()

    def sizeHint(self):
        """The content's height at this width."""
        return QSize(super().sizeHint().width(), self._content_height() + 2 * self.frameWidth())

    def minimumSizeHint(self):
        """A few lines of the content; the rest scrolls."""
        height = min(self.sizeHint().height(), fit_px(_LEFT_MIN_H))
        return QSize(super().minimumSizeHint().width(), height)

    def viewportEvent(self, event):
        """The content's layout changed (a warning shown or hidden): ask for a new size."""
        if event.type() == QEvent.Type.LayoutRequest:
            self.updateGeometry()
        return super().viewportEvent(event)


class ConfigDialog(GuardedForm, QDialog):
    """The System configuration of a BHE system (area, BHE layout, distances, sensor
    locations, initial layout).  Back, Cancel and Esc ask before unsaved changes are lost
    (:class:`~gui.widgets.leave_guard.GuardedForm`; :meth:`form_state`)."""

    # Custom signal carrying our data dictionary back to the parent
    data_saved = Signal(dict)
    # Result of the "Maximum in area" calculation (JSON), sent from its worker thread.
    _max_layout_ready = Signal(str)
    # Result of the start-layout calculation (JSON), sent from its worker thread.
    _start_layout_ready = Signal(str)

    def __init__(
        self,
        parent=None,
        initial_data=None,
        groundwater=None,
        limits=None,
        neighbours=None,
        start_needed=False,
        saved_count=None,
        map_context=None,
    ):
        """``groundwater``: the subsurface's ``gw_enabled``, ``adv_direction_deg``,
        ``adv_velocity`` and ``adv_darcy_velocity`` (None while no subsurface is saved); see
        :meth:`groundwater_changes`.

        ``limits``: ``{"d_min": [m], "source": "boundary" | "default"}``, the min. distance
        of the Optimization parameters (``gui_adapter.plant_limits(states, "opt")``); the
        start layout's own value goes back there (:meth:`limit_changes`); ``"overlap"``:
        the borehole diameter [m] (``input_rules.borehole_diameter_m``, default 0.152 m):
        the map never places a BHE closer than it to another one, and the table marks such
        pairs (batch P1, ROB-06).  ``neighbours``:
        the fixed BHEs of the other active plants (``[{"lat", "lon", "d_min"}]``, see
        ``ProjectWindow.start_layout_neighbours``) a start layout keeps off.
        ``start_needed``: the plant is optimized with the system design, whose run needs the
        start layout (warnings while it is missing or outdated).  ``saved_count``: the
        borehole count saved in the Optimization parameters (a system design used it before
        batch 7), the panel's default count when there is neither a table nor a layout.
        ``map_context``: the project location and the other BHE systems
        (``ProjectWindow.map_context(exclude=<this system>)``, ``{"pin", "systems"}``):
        where the map opens (:meth:`_start_view`) and what it shows around this system;
        None: the configured project location and no other systems."""
        super().__init__(parent)
        # the plant dashboard: the system's number and (through its window) its colour
        self._colour_host = parent
        bind(self, self, "OptiGeoS - System configuration", how="window")
        self.setObjectName("configDialog")
        self.resize(1400, 800)
        apply_style(self, "config.qss")

        self.freiflaeche_coords = []
        self.area_parts = []
        self.current_map_path_2d = None
        self.current_map_path_3d = None
        self._responsive_mode = None
        self._layout_ready = False
        # the background map and the metric grid, as the user left them (batch P1, PE-18)
        self._show_basemap = self._basemap_setting()
        self._show_grid = self._basemap_setting(_GRID_KEY, False)
        self._map_view = None  # ([lat, lon], zoom) of the last map view, kept across redraws
        self._editing = False
        self._template = None  # last saved BHE layout template (kind + parameters)
        # the saved sensor locations with their settings (gui_adapter, "sensors"); None: the
        # runs place them themselves
        self._sensors = None
        self._subsurface_gw = dict(groundwater) if groundwater else None
        self._gw = None  # (on, direction [°]) set in a map panel; None: not changed here
        self._map_notice = None  # (text, warning) shown on the map once it is drawn again
        self._map_context = map_context if isinstance(map_context, dict) else None
        # the distance checks of the Borehole field (_mark_distance_rows): BHE pairs closer
        # than the BHE distance, BHEs closer than the property distance to the boundary
        self._close_count = 0
        self._near_count = 0
        self._close_text = ""
        self._near_text = ""
        self._overlap_text = ""  # "2 BHEs overlap: …" (closer than the borehole diameter)
        self._max_layout_ready.connect(self._on_max_layout_ready)
        # the start layout of the optimization: the saved one (config["start_layout"],
        # gui_adapter), the last calculation of the panel (with its values), its job token
        self._start_layout = None
        self._start_preview = None
        self._start_token = 0
        self._start_status_now = None  # gui_adapter.start_layout_status of the dialog state
        self._limits = dict(limits) if limits else None
        self._neighbours = list(neighbours) if neighbours is not None else None
        self._start_needed = bool(start_needed)
        try:
            self._saved_count = max(0, int(float(saved_count))) if saved_count else 0
        except (TypeError, ValueError):
            self._saved_count = 0
        # d_min [m] as the Optimization parameters keep it (boundary), None while the plant
        # has none: a new plant starts with gui_adapter.NEW_PLANT_D_MIN (Borehole field)
        stored = (self._limits or {}).get("d_min")
        self._stored_dmin = (
            _positive(stored) if (self._limits or {}).get("source") == "boundary" else None
        )
        # the shaded band and the marks follow an edit of the distances (after a short pause)
        self._distance_timer = QTimer(self)
        self._distance_timer.setSingleShot(True)
        self._distance_timer.setInterval(300)
        self._distance_timer.timeout.connect(self._push_distances)
        self._gw_velocity = None  # flow velocity [m/s] set in the panel; None: unchanged
        try:
            self._show_cells = settings.get(_SHOW_REGIONS_KEY, True) is not False
        except Exception:  # no settings database: shown
            self._show_cells = True
        self._start_layout_ready.connect(self._on_start_layout_ready)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 16, 12, 16)
        main_layout.setSpacing(8)

        self.setup_header(main_layout)

        self.content_scroll = make_vscroll()
        self.content_scroll.setObjectName("configBody")

        self.content_container = QWidget()
        self.content_container.setObjectName("configBody")
        self.content_container.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self.content_grid = QGridLayout(self.content_container)
        self.content_grid.setContentsMargins(0, 0, 0, 0)
        self.content_grid.setHorizontalSpacing(12)
        self.content_grid.setVerticalSpacing(14)

        self.setup_col1_controls()
        self.setup_col2_map()
        self.setup_col3_table()

        self.content_scroll.setWidget(self.content_container)
        main_layout.addWidget(self.content_scroll, 1)
        self.setup_footer(main_layout)

        # Load initial saved data if passed from the dashboard
        if initial_data:
            self.load_state(initial_data)
        self._mark_distances()  # an unusual value is marked from the start (plausibility)
        # BHEs closer than the distances: marked and counted from the first paint
        self._mark_distance_rows()
        # a saved start layout that no longer fits (changed in another window): say so once
        self._start_status_now = self._start_status()
        if self._start_warns(self._start_status_now):
            self._map_notice = (self._start_outdated_text(self._start_status_now), True)
        # a project location far from this system or the others: said once on the map
        if self._map_notice is None:
            self._map_notice = self._far_pin_notice(self._start_view())

        ui_utils.setup_dialog(self, scrollable=False, min_w=480, min_h=560)

        self._update_responsive_layout()
        QTimer.singleShot(200, self.update_maps)

    def setup_header(self, parent_layout):
        """Build the page header."""
        self._header_frame = None
        self.btn_back = add_back_row(parent_layout, self.reject)
        _, _, _, self.btn_details = add_title_details_row(
            parent_layout,
            "",
            subtitle="",
            on_details=self.open_project_details,
            margins=(12, 4, 12, 8),
            heading_name="configBody",
        )
        title_lbl = self.findChild(QLabel, "pageTitle")
        if title_lbl is not None:
            bind(self, title_lbl, "System configuration")
        subtitle_lbl = self.findChild(QLabel, "pageSubtitle")
        if subtitle_lbl is not None:
            # the subtitle of its card on the system page (ArrayDashboardDialog)
            bind(self, subtitle_lbl, "Define the available area and the BHE layout.")

    def open_project_details(self):
        """Open the project details dialog."""
        open_project_details(self)

    def setup_col1_controls(self):
        """Build the available-area, borehole-field (with the depth) and sensor controls.

        Below the buttons only what depends on the state is shown (the saved start layout
        and sensor locations, warnings); what the buttons and fields do is in their info
        icons."""
        col_layout = QVBoxLayout()
        col_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        # tight (6 between the buttons, 8 between the groups): the column fits a 1366 × 768
        # screen better (batch T3)
        col_layout.setSpacing(6)

        def group_title(text, note=None):
            lbl = _Caption()
            bind(self, lbl, text)
            lbl.setObjectName("groupTitle")
            col_layout.addWidget(lbl if note is None else with_info(lbl, InfoTip(note)))

        def action(text, slot):
            btn = QPushButton()
            bind(self, btn, text)
            self._size_action_btn(btn, "neutralButton")
            btn.clicked.connect(slot)
            # as wide as the column, which is at least as wide as the longest button text
            col_layout.addWidget(btn)
            return btn

        group_title(
            "Property (available area)",
            lambda: QCoreApplication.translate("ConfigDialog", "Draw or import the whole property (the plot of land), not only the part where drilling is allowed: the soil sensors sit on its boundary, and the soil limit is checked there. The BHEs keep the property distance set below. Areas where no borehole may be drilled (buildings, trees) can be cut out with “Cut out”. They keep the property distance and are not property lines for the ground temperature limit. A separate drilling-area polygon is planned."),
        )
        action("Import area polygon", self.import_polygon_shapefile)
        action("Draw/Edit area", self.start_area_edit)
        col_layout.addSpacing(8)

        group_title("Borehole field")
        action("Import BHE layout", self.import_points_shapefile)
        action("BHE layout templates", self.start_template_edit)
        action("Edit BHE layout", self.start_layout_edit)
        action("Set pilot boreholes", self.start_pilot_edit)
        action("Initial layout for optimization", self.start_start_layout)
        # the saved start layout and its warnings (_update_start_summary); hidden when empty
        self.lbl_start = self._state_label(col_layout)
        col_layout.addSpacing(4)

        # depth, BHE distance and property distance: aligned rows of one grid (label, info
        # icon, input, unit), each followed by its field note; the two distances by their
        # state line (BHEs closer than the distance, _mark_distance_rows)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(4, 1)
        self.inp_depth, self.tip_depth = self._distance_row(
            grid,
            0,
            "Borehole depth",
            "100",
            lambda: self.tr(
                "The length of the boreholes, in m. A simulation uses it. An optimization "
                "starts from it (within the min. and max. depth of the optimization parameters) "
                "and averages the soil values down to it, unless a reference depth is entered "
                "in the subsurface window."
            ),
            on_edit=self._mark_depth,
        )

        # the distances the optimization, "Maximum in area" and the start layout keep
        dmin = self._stored_dmin if self._stored_dmin is not None else gui_adapter.NEW_PLANT_D_MIN
        self.inp_dmin, self.tip_dmin = self._distance_row(
            grid,
            2,
            "BHE distance",
            f"{dmin:g}",
            lambda: QCoreApplication.translate("ConfigDialog", "The minimum distance between two BHEs (d_min), in m; a new BHE system starts with 6 m. The optimization, “Maximum in area” and the initial layout keep it. BHEs of the table that are closer together are marked on the map (red ring and line) and in the table; what a calculation does with them is set in the Settings (warn only, ask before calculating, do not calculate): a simulation and a length optimization keep their positions, a system design keeps the distance for the BHEs it places (pilot boreholes stay where they are). BHEs closer than the borehole diameter overlap: the map does not place them so, the table marks them red, and they are never calculated. Move them with “Edit BHE layout” or place the layout again."),
        )
        # a warning while BHE pairs are closer than the BHE distance (_mark_distance_rows)
        self.lbl_close = self._state_label(grid, 4)
        self.inp_edge, self.tip_edge = self._distance_row(
            grid,
            5,
            "Property distance",
            "",
            lambda: QCoreApplication.translate("ConfigDialog", "The minimum distance of the BHEs to the property boundary, in m; blank means half the BHE distance. The optimization, “Maximum in area” and the initial layout keep it; the band closer to the boundary is shaded on the map. BHEs closer to the boundary are marked on the map (yellow ring) and in the table and noted in the Summary; that does not block the calculation."),
        )
        # a warning while BHEs are closer to the property boundary (_mark_distance_rows)
        self.lbl_edge = self._state_label(grid, 7)
        col_layout.addLayout(grid)
        col_layout.addSpacing(8)

        group_title(
            "Sensor locations",
            lambda: self.tr(
                "The points on the property boundary where the soil limit is read. Without "
                "saved locations the calculation uses a point every %1 m along the whole "
                "boundary. “Set sensor locations” places them at a spacing you choose, with "
                "groundwater flow also downstream only."
            ).replace("%1", f"{SENSOR_SPACING:g}"),
        )
        action("Set sensor locations", self.start_sensor_set)
        action("Edit sensor locations", self.start_sensor_edit)
        # the saved sensor locations and their warnings (_update_sensor_summary)
        self.lbl_sensors = self._state_label(col_layout)
        col_layout.addStretch()

        holder = QWidget()
        holder.setLayout(col_layout)
        holder.setObjectName("configBody")
        self.left_panel = holder
        # the column scrolls on its own next to the map; stacked on a narrow page it sits
        # in the page directly (_place_left_panel)
        self.left_scroll = _LeftScroll()
        self._place_left_panel(scrolled=True)

    @staticmethod
    def _state_label(layout, row=None):
        """A muted line of the left column for the state (warnings in their colour),
        hidden while it has no text (:meth:`_show_state`); in a grid ``layout`` it spans
        row ``row``."""
        label = QLabel()
        label.setObjectName("hintLabel")
        label.setWordWrap(True)
        label.hide()
        if row is None:
            layout.addWidget(label)
        else:
            layout.addWidget(label, row, 0, 1, 5)
        return label

    @staticmethod
    def _show_state(label, text, warn=False):
        """Show ``text`` in a state line of the left column (hidden when it is empty)."""
        label.setText(text)
        label.setVisible(bool(text))
        label.setProperty("state", "warn" if warn else "")
        label.style().unpolish(label)
        label.style().polish(label)

    def _distance_row(self, grid, row, text, value, note, on_edit=None):
        """A length [m] of the Borehole field in row ``row`` of ``grid``: its caption, an
        info icon showing ``note``, the input and its unit; its field note in the next row.
        ``on_edit``: called on every edit (default: the distances' :meth:`_on_distance_edited`).
        Returns ``(input, info icon)``."""
        caption = QLabel()
        bind(self, caption, text)
        caption.setObjectName("depthLabel")
        grid.addWidget(caption, row, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        tip = InfoTip(note)
        grid.addWidget(tip, row, 1, Qt.AlignmentFlag.AlignVCenter)
        edit = QLineEdit(value)
        edit.setObjectName("formInput")
        edit.setFixedSize(fit_px(_INPUT_W), fit_px(_INPUT_H))
        grid.addWidget(edit, row, 2, Qt.AlignmentFlag.AlignLeft)
        unit = QLabel("m")
        unit.setObjectName("unitLabel")
        grid.addWidget(unit, row, 3, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(field_note(edit), row + 1, 0, 1, 5)
        edit.textChanged.connect(on_edit or self._on_distance_edited)
        return edit, tip

    def setup_col2_map(self):
        """Build the map column."""
        col_layout = QVBoxLayout()
        col_layout.setContentsMargins(0, 0, 0, 0)
        self.map_tabs = QTabWidget()
        self.map_tabs.setObjectName("mapTabs")
        self.map_tabs.setUsesScrollButtons(True)
        # Only one map for now, so the tab bar stays hidden until a second tab exists.
        self.map_tabs.setTabBarAutoHide(True)
        self.map_tabs.setMinimumWidth(0)
        # 300 / 320 (was 360 / 380): the page does not scroll at 1366 × 768 (batch T3)
        self.map_tabs.setMinimumHeight(300)
        self.map_tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

        self.map_view_2d = QWebEngineView()
        # the persistent map profile (tile cache for offline use) before the settings and
        # the channel, which belong to the page (gui.core.web_profile)
        web_profile.use_map_profile(self.map_view_2d)
        self.map_view_2d.setMinimumWidth(0)
        self.map_view_2d.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.map_view_2d.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
        )
        self.map_view_2d.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )
        self._map_bridge = _MapBridge(self)
        self._map_channel = QWebChannel(self.map_view_2d.page())
        self._map_channel.registerObject("pyBridge", self._map_bridge)
        self.map_view_2d.page().setWebChannel(self._map_channel)
        self.map_tabs.addTab(self.map_view_2d, self.tr("2D map"))

        col_layout.addWidget(self.map_tabs)
        holder = QWidget()
        holder.setLayout(col_layout)
        holder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        holder.setObjectName("configBody")
        holder.setMinimumHeight(320)
        self.center_panel = holder

    def setup_col3_table(self):
        """Build the borehole coordinate table."""
        col_layout = QVBoxLayout()
        col_layout.setContentsMargins(0, 0, 0, 0)
        toolbar = QHBoxLayout()
        btn_table = self.btn_table = QPushButton()
        bind(self, btn_table, "Table")
        btn_table.setObjectName("outlineButton")
        btn_table.setIcon(icon("table", "#3E6313", 16))
        btn_table.setIconSize(QSize(16, 16))
        btn_table.setFixedHeight(fit_px(32))
        btn_table.clicked.connect(self.open_table_popup)
        toolbar.addWidget(btn_table, 0, Qt.AlignmentFlag.AlignLeft)
        toolbar.addStretch()
        col_layout.addLayout(toolbar)

        # the Delete key removes the selected rows (S083), as in the pop-out table
        self.table = DeletableTableWidget(0, 3)
        self.table.delete_handler = self._delete_table_rows
        self._apply_table_headers()
        self._apply_table_scroll()
        self.table.setMinimumWidth(0)
        self.table.setMinimumHeight(180)
        self.table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.table.setObjectName("configTable")
        self.table.itemChanged.connect(self.update_maps)

        col_layout.addWidget(self.table)
        holder = QWidget()
        holder.setLayout(col_layout)
        holder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        holder.setObjectName("configBody")
        holder.setMinimumHeight(200)
        self.right_panel = holder

    def _apply_table_headers(self):
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("Name"),
                self.tr("X [m]"),
                self.tr("Y [m]"),
            ]
        )

    def retranslateUi(self):
        """Update the map tab and the table headers."""
        if hasattr(self, "map_tabs"):
            self.map_tabs.setTabText(0, self.tr("2D map"))
            # If 3D tab gets re-added later, handle its index safely
        if hasattr(self, "table"):
            self._apply_table_headers()
        if hasattr(self, "lbl_sensors"):
            self._update_sensor_summary()
        if hasattr(self, "lbl_start"):
            self._update_start_summary()
        if hasattr(self, "lbl_edge"):
            self._update_edge_hint()
            self._mark_distances()
            self._mark_distance_rows()
        if getattr(self, "_layout_ready", False):
            # the button texts in the new language: the left column's width follows
            self._apply_left_width()
            self._constrain_to_viewport()

    @staticmethod
    def _size_action_btn(btn, name):
        """An action button of the left column: as wide as the column (at least its text,
        :meth:`_left_width`), as high as the text size needs."""
        style_button(btn, name, height=fit_px(_BTN_H))
        btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)

    # ------------------------------------------------------------- responsive
    def _available_width(self):
        return available_width(self, self.content_scroll, margin=40)

    def _left_width(self):
        """Width of the left column: its design width at the text size, or what its content
        needs when that is more (the longest button text in the language shown), and room
        for its scroll bar."""
        base = scale_px(_LEFT_W)
        layout = self.left_panel.layout()
        if layout is not None:
            layout.activate()
        need = self.left_panel.minimumSizeHint().width()
        bar = self.left_scroll.verticalScrollBar().sizeHint().width()
        return max(base, need) + bar

    def _place_left_panel(self, scrolled):
        """The left column in its own scroll area (``scrolled``), or taken out of it for the
        stacked page, which scrolls as a whole."""
        panel = self.left_panel
        if scrolled:
            if self.left_scroll.widget() is not panel:
                self.left_scroll.setWidget(panel)
        elif self.left_scroll.widget() is panel:
            self.left_scroll.takeWidget()

    def _left_item(self):
        """What the page grid holds for the left column: its scroll area, or the column
        alone (stacked page)."""
        return self.left_panel if self._responsive_mode == "mobile" else self.left_scroll

    def _apply_left_width(self):
        """Fix the width of the left column's scroll area (side by side with the map)."""
        if self._responsive_mode in ("desktop", "tablet"):
            self.left_scroll.setFixedWidth(self._left_width())

    def _layout_mode(self, width):
        return layout_mode(width)

    def _table_height_for_rows(self, rows=10):
        header_h = max(self.table.horizontalHeader().sizeHint().height(), 28)
        row_h = max(self.table.verticalHeader().defaultSectionSize(), 24)
        frame = self.table.frameWidth() * 2
        return header_h + rows * row_h + frame + 4

    def _table_fit_width(self):
        """Width that shows every table column in full, with no empty space after Y."""
        t = self.table
        t.resizeColumnsToContents()
        width = (
            t.verticalHeader().sizeHint().width()
            + t.horizontalHeader().length()
            + t.verticalScrollBar().sizeHint().width()
            + 2 * t.frameWidth()
            + 2
        )
        return max(_TABLE_MIN, width)

    def _refit_table(self):
        """Re-fit the table column after its content changed (desktop layout only)."""
        if self._responsive_mode == "desktop":
            self.right_panel.setFixedWidth(self._table_fit_width())
            self._constrain_to_viewport()

    def _apply_table_scroll(self):
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setMinimumSectionSize(72)
        header.setStretchLastSection(False)

    def _apply_panel_policies(self, mode):
        compact = mode in ("tablet", "mobile")
        table_h = self._table_height_for_rows(10)
        self._apply_table_scroll()
        if compact:
            self.table.setMinimumHeight(table_h)
            self.right_panel.setMinimumHeight(table_h + 40)
        else:
            self.table.setMinimumHeight(180)
            self.right_panel.setMinimumHeight(200)
        if mode in ("desktop", "tablet"):
            self.left_panel.setSizePolicy(
                QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
            )
            self._apply_left_width()
        if mode == "desktop":
            self.right_panel.setFixedWidth(self._table_fit_width())
            self.right_panel.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        elif mode == "tablet":
            self.right_panel.setMinimumWidth(0)
            self.right_panel.setMaximumWidth(QT_MAX)
            self.right_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
        else:
            self.left_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            self.right_panel.setMinimumWidth(0)
            self.right_panel.setMaximumWidth(QT_MAX)
            self.right_panel.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )

    def _set_desktop_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self._left_item(), 0, 0)
        self.content_grid.addWidget(self.center_panel, 0, 1)
        self.content_grid.addWidget(self.right_panel, 0, 2)
        self.content_grid.setColumnStretch(0, 0)
        self.content_grid.setColumnStretch(1, 1)
        self.content_grid.setColumnStretch(2, 0)
        self.content_grid.setRowStretch(0, 1)

    def _set_tablet_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self._left_item(), 0, 0)
        self.content_grid.addWidget(self.center_panel, 0, 1)
        self.content_grid.addWidget(self.right_panel, 1, 0, 1, 2)
        self.content_grid.setColumnStretch(0, 0)
        self.content_grid.setColumnStretch(1, 1)
        self.content_grid.setRowStretch(0, 1)
        self.content_grid.setRowStretch(1, 0)

    def _set_mobile_layout(self):
        clear_grid(self.content_grid)
        self.content_grid.addWidget(self._left_item(), 0, 0)
        self.content_grid.addWidget(self.center_panel, 1, 0)
        self.content_grid.addWidget(self.right_panel, 2, 0)
        self.content_grid.setColumnStretch(0, 1)
        self.content_grid.setRowStretch(0, 0)
        self.content_grid.setRowStretch(1, 1)
        self.content_grid.setRowStretch(2, 0)

    def _constrain_to_viewport(self):
        vw = self._available_width()
        if vw <= 0:
            return
        self.content_container.setMinimumWidth(0)
        self.content_container.setMaximumWidth(vw)
        spacing = self.content_grid.horizontalSpacing() or 16
        mode = self._responsive_mode
        if mode == "desktop":
            left_w = self._left_width()
            # The table is exactly as wide as its columns; the map takes the rest.
            map_w = max(180, vw - left_w - 2 * spacing - self._table_fit_width())
        elif mode == "tablet":
            map_w = max(180, vw - self._left_width() - spacing)
        else:
            map_w = max(160, vw)
        self.center_panel.setMinimumWidth(0)
        self.center_panel.setMaximumWidth(map_w)

    def _arrange_header(self, mode):

        header = getattr(self, "_header_frame", None)
        if header is None:
            return
        header_mode_name = header_mode(mode)
        arrange_project_header(header, mode=header_mode_name)

    def _update_responsive_layout(self):
        mode = self._layout_mode(self._available_width())
        if mode != self._responsive_mode:
            self._responsive_mode = mode
            self._place_left_panel(scrolled=mode != "mobile")
            self._apply_panel_policies(mode)
            self._arrange_header(mode)
            if mode == "desktop":
                self._set_desktop_layout()
            elif mode == "tablet":
                self._set_tablet_layout()
            else:
                self._set_mobile_layout()
            self._left_item().show()
            self.left_panel.show()
            self.center_panel.show()
            self.right_panel.show()
        # again once the page is shown: its buttons have their style sheet's font only then
        self._apply_left_width()
        self._constrain_to_viewport()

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

    # ==========================================
    # DATA SAVING & LOADING
    # ==========================================

    def _xy_text(self, lat, lon):
        x, y = geo.latlon_to_metres(lat, lon)
        return f"{x:.2f}", f"{y:.2f}"

    def _cell_xy_to_latlon(self, x_text, y_text):
        x = float(str(x_text).replace(",", "."))
        y = float(str(y_text).replace(",", "."))
        lon, lat = geo.metres_to_lonlat([[x, y]])[0]
        return float(lat), float(lon)

    def _set_row_position(self, row, lat, lon):
        """Show a BHE position as X/Y (cm) and keep the exact position behind the text."""
        x_txt, y_txt = self._xy_text(lat, lon)
        item_x = QTableWidgetItem(x_txt)
        item_x.setData(_EXACT_ROLE, [float(lat), float(lon)])
        self.table.setItem(row, 1, item_x)
        self.table.setItem(row, 2, QTableWidgetItem(y_txt))

    def _row_latlon(self, row):
        """``(lat, lon)`` of a table row: exact while X/Y are unchanged, else from the text.

        Raises ``ValueError`` when the row has no valid X/Y.
        """
        item_x, item_y = self.table.item(row, 1), self.table.item(row, 2)
        if not (item_x and item_y):
            raise ValueError("no position")
        exact = item_x.data(_EXACT_ROLE)
        if exact and (item_x.text(), item_y.text()) == self._xy_text(*exact):
            return float(exact[0]), float(exact[1])
        return self._cell_xy_to_latlon(item_x.text(), item_y.text())

    def load_state(self, data):
        """Populates the UI based on previously saved dictionary data."""
        self.inp_depth.setText(data.get("depth", "100"))
        edge = data.get("boundary_distance")
        self.inp_edge.setText("" if edge is None else str(edge).strip())
        self._template = data.get("layout_template")
        self._sensors = copy.deepcopy(data.get("sensors")) or None
        self._start_layout = copy.deepcopy(data.get("start_layout")) or None

        self._set_area(geo.area_parts(data))

        table_data = data.get("table_data", [])
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r_idx, row_data in enumerate(table_data):
            cells = list(row_data)
            if len(cells) >= 6:
                cells = cells[:3] + cells[4:]
            self.table.insertRow(r_idx)
            for c_idx, cell_value in enumerate(cells[: self.table.columnCount()]):
                self.table.setItem(r_idx, c_idx, QTableWidgetItem(str(cell_value)))
            if len(cells) >= 3:
                try:
                    lat = float(str(cells[1]).replace(",", "."))
                    lon = float(str(cells[2]).replace(",", "."))
                    self._set_row_position(r_idx, lat, lon)
                except ValueError:
                    pass
            self._set_pilot(r_idx, is_pilot_row(cells))
        self.table.blockSignals(False)

    def _is_pilot(self, row):
        item = self.table.item(row, 0)
        return bool(item and item.data(Qt.ItemDataRole.UserRole) == PILOT_FLAG)

    def _set_pilot(self, row, pilot):
        """Mark a table row as pilot borehole (purple, bold name) or as a normal one."""
        item = self.table.item(row, 0)
        if item is None:
            item = QTableWidgetItem("")
            self.table.setItem(row, 0, item)
        item.setData(Qt.ItemDataRole.UserRole, PILOT_FLAG if pilot else None)
        font = item.font()
        font.setBold(bool(pilot))
        item.setFont(font)
        item.setForeground(QColor("#7C3AED") if pilot else QBrush())
        item.setToolTip(self.tr("Pilot borehole") if pilot else "")

    def collect_state(self):
        """Extract the borehole table, the depth field, the area, the min. distance to the
        property boundary (``"boundary_distance"``, only when entered: blank is d_min/2), the
        saved sensors and the saved start layout of the optimization.  d_min goes to the
        Optimization parameters (:meth:`limit_changes`)."""
        table_data = []
        for r in range(self.table.rowCount()):
            row = []
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                row.append(item.text() if item else "")
            if len(row) >= 3 and row[1] and row[2]:
                try:
                    # 9 decimals (~0.1 mm) so saved BHEs keep their exact spacing.
                    lat, lon = self._row_latlon(r)
                    row[1] = f"{lat:.9f}"
                    row[2] = f"{lon:.9f}"
                except ValueError:
                    pass
            if self._is_pilot(r):
                row.append(PILOT_FLAG)
            table_data.append(row)
        state = {
            "depth": self.inp_depth.text(),
            "layout_template": self._template,
            "freiflaeche_coords": self.freiflaeche_coords,
            "area_polygons": self.area_parts,
            "table_data": table_data,
        }
        # only once set or edited: older plants keep their data (and run inputs) unchanged
        edge = self.inp_edge.text().strip()
        if edge:
            state["boundary_distance"] = edge
        if self._sensors:
            state["sensors"] = self._sensors
        if self._start_layout:
            state["start_layout"] = self._start_layout
        return state

    def groundwater_changes(self) -> dict:
        """The groundwater switch / flow direction changed in the sensor or start-layout
        panel, and the flow velocity changed in the start-layout panel, as the subsurface's
        keys (``gw_enabled``, ``adv_direction_deg``, ``adv_velocity``) for the dashboard to
        save for all plants; {} when nothing changed or no subsurface is saved.  A changed
        velocity clears a stored Darcy velocity, k_f and hydraulic gradient
        (``GROUNDWATER_INFO_KEYS`` = "", blank counts as none): v no longer follows from
        them, as when v is typed in the Subsurface window (batch T3, batch P1 V-25).  The
        direction is stored in the internal convention (0° = east, counter-clockwise); the
        map panels show and take azimuths (:mod:`gui.core.flow_direction`)."""
        if self._subsurface_gw is None:
            return {}
        changes = {}
        if self._gw is not None:
            on, deg = self._gw
            if on != bool(self._subsurface_gw.get("gw_enabled")):
                changes["gw_enabled"] = on
            # the map panels take azimuths (rounded to 1e-9° on the way back): a direction
            # within 1e-6° of the stored one is no change
            stored = _degrees(self._subsurface_gw.get("adv_direction_deg"))
            if abs((float(deg) - stored + 180.0) % 360.0 - 180.0) > 1e-6:
                changes["adv_direction_deg"] = f"{deg:.12g}"
        if self._gw_velocity is not None:
            if self._gw_velocity != _finite_number(self._subsurface_gw.get("adv_velocity")):
                changes["adv_velocity"] = f"{self._gw_velocity:.12g}"
                for key in GROUNDWATER_INFO_KEYS:
                    if str(self._subsurface_gw.get(key) or "").strip():
                        changes[key] = ""
        return changes

    def limit_changes(self) -> dict:
        """d_min of the Borehole field when the plant has none yet (a new plant) or another
        one, as ``array_states["boundary"]``'s key (``{"d_min": text}``) for the dashboard to
        save (the Optimization parameters show it, the runs read it there); {} otherwise."""
        value = _positive(self.inp_dmin.text())
        if value is None:
            return {}  # not valid: Save is blocked (save_and_close)
        if self._stored_dmin is not None and abs(self._stored_dmin - value) <= 1e-9:
            return {}
        return {"d_min": f"{value:.12g}"}

    # --- the distances of the Borehole field (d_min, to the property boundary) -------------
    def _current_dmin(self) -> float:
        """d_min [m] of the Borehole field; while it is not valid, the plant's saved one (else
        the new-plant default)."""
        value = _positive(self.inp_dmin.text())
        if value is not None:
            return value
        if self._stored_dmin is not None:
            return self._stored_dmin
        return float(gui_adapter.NEW_PLANT_D_MIN)

    def _edge_entered(self):
        """The min. distance to the property boundary entered [m] (>= 0), None when blank or
        not valid (d_min/2 then)."""
        return _nonnegative(self.inp_edge.text()) if self.inp_edge.text().strip() else None

    def _edge_in_use(self) -> float:
        """The min. distance to the property boundary the runs keep [m]: entered, else d_min/2."""
        edge = self._edge_entered()
        return edge if edge is not None else self._current_dmin() / 2.0

    def _mark_distances(self) -> bool:
        """Mark the distance fields; True when both are valid (d_min > 0, the boundary
        distance blank or >= 0)."""
        ok = True
        level = classify_number(self.inp_dmin.text())
        if level == "empty":
            mark_input(self.inp_dmin, level, self.tr("Value is missing"))
            ok = False
        elif level == "invalid":
            mark_input(self.inp_dmin, level, self.tr("Value must be greater than 0"))
            ok = False
        else:
            # a valid value outside its typical range: yellow with a note, never blocking
            plausibility.mark_field(self.inp_dmin, "d_min")
        raw = self.inp_edge.text().strip()
        if raw and _nonnegative(raw) is None:
            mark_input(self.inp_edge, "invalid", self.tr("Enter a number of 0 or more"))
            ok = False
        elif raw:
            plausibility.mark_field(self.inp_edge, "boundary_distance")
        else:
            mark_input(self.inp_edge, "", "")  # blank: d_min/2 (d_min is checked)
        return ok

    def _update_edge_hint(self):
        """The boundary distance in use in its field: a blank field shows d_min/2 as its
        placeholder (updated with d_min) and says so in its tooltip; what the distance does
        is in the field's info icon."""
        half = self._current_dmin() / 2.0
        self.inp_edge.setPlaceholderText(self.tr("%1 m").replace("%1", f"{half:g}"))
        edge = self._edge_entered()
        if edge is None:
            text = self.tr("In use: %1 m (blank: half the BHE distance).")
            text = text.replace("%1", f"{half:g}")
        else:
            text = self.tr("In use: %1 m.").replace("%1", f"{edge:g}")
        self.inp_edge.setToolTip(text)

    def _on_distance_edited(self, *_):
        self._mark_distances()
        self._update_edge_hint()
        self._distance_timer.start()

    def _near_rows(self) -> set:
        """Rows of the BHE table inside the property but closer to its boundary than the
        property distance in use (tolerance ``geo.distance_tol``)."""
        points = [(b["row"], b["lat"], b["lon"]) for b in self._table_bhes()]
        return set(geo.points_near_boundary(points, self.area_parts, self._edge_in_use()))

    def _overlap_distance(self) -> float:
        """The borehole diameter [m] (``limits["overlap"]``; 0.152 m when not given): two
        BHEs closer than it overlap."""
        value = _positive((self._limits or {}).get("overlap"))
        return value if value is not None else _OVERLAP_DEFAULT

    def _overlap_pairs_now(self) -> list:
        """``[(row_a, row_b, metres)]``: the pairs of BHE table rows closer than the borehole
        diameter (overlapping, ``geo.close_pairs`` as :meth:`_close_pairs_now`)."""
        points = [(b["row"], b["lat"], b["lon"]) for b in self._table_bhes()]
        return [
            (int(a), int(b), float(s))
            for a, b, s in geo.close_pairs(points, self._overlap_distance())
        ]

    def _overlap_count_text(self, count) -> str:
        """``"2 BHEs overlap: move or delete one"``."""
        return self.tr("%1 BHEs overlap: move or delete one").replace("%1", str(count))

    def _close_pairs_now(self) -> list:
        """``[(row_a, row_b, metres)]``: the pairs of BHE table rows closer than the BHE
        distance in use (``geo.close_pairs`` in the table's frame, closest first; pilot
        boreholes count too)."""
        points = [(b["row"], b["lat"], b["lon"]) for b in self._table_bhes()]
        return [
            (int(a), int(b), float(s))
            for a, b, s in geo.close_pairs(points, self._current_dmin())
        ]

    @staticmethod
    def _close_partners(pairs) -> dict:
        """``{row: (partner row, metres)}``: the nearest partner of each row of ``pairs``
        (equal at the shown cm: the first in table order)."""
        best = {}
        for a, b, s in pairs:
            for row, other in ((a, b), (b, a)):
                key = (round(s, 2), other)
                if row not in best or key < (round(best[row][1], 2), best[row][0]):
                    best[row] = (other, s)
        return best

    def _close_count_text(self, count, smallest) -> str:
        """``"17 BHE pair(s) closer than 8 m (smallest distance 6.00 m)"`` (BHE distance)."""
        return (
            self.tr("%1 BHE pair(s) closer than %2 m (smallest distance %3 m)")
            .replace("%1", str(count))
            .replace("%2", f"{self._current_dmin():g}")
            .replace("%3", f"{smallest:.2f}")
        )

    def _near_count_text(self, count) -> str:
        """``"1 BHE(s) closer than 4 m to the property boundary"`` (property distance)."""
        return (
            self.tr("%1 BHE(s) closer than %2 m to the property boundary")
            .replace("%2", f"{self._edge_in_use():g}")
            .replace("%1", str(count))
        )

    def _mark_distance_rows(self):
        """The distance checks of the BHE table: rows in a pair closer than the BHE distance
        are tinted rose (their tooltip names the nearest such partner), rows of a pair closer
        than the borehole diameter (overlapping, batch P1 ROB-06) red with "Overlaps BHE-3
        (0.00 m apart)", rows closer than the property distance to the boundary yellow (red,
        then rose win); the left column warns under each distance while there are any
        ("2 BHEs overlap: move or delete one" first).  Keeps the counts and texts for the
        notices (``_close_count``, ``_near_count``, ``_close_text``, ``_near_text``)."""
        if not hasattr(self, "table") or not hasattr(self, "lbl_close"):
            return
        pairs = self._close_pairs_now()
        partners = self._close_partners(pairs)
        overlaps = self._close_partners(self._overlap_pairs_now())
        near = self._near_rows()
        self._close_count, self._near_count = len(pairs), len(near)
        self._close_text = self._close_count_text(len(pairs), pairs[0][2]) if pairs else ""
        self._near_text = self._near_count_text(len(near)) if near else ""
        self._overlap_text = self._overlap_count_text(len(overlaps)) if overlaps else ""
        lines = [text for text in (self._overlap_text, self._close_text) if text]
        self._show_state(self.lbl_close, "\n".join(lines), warn=True)
        self._show_state(self.lbl_edge, self._near_text, warn=True)
        names = {}
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            names[r] = item.text() if item is not None and item.text() else f"BHE-{r + 1}"
        red = QBrush(QColor("#FECACA"))
        rose, yellow = QBrush(QColor("#FEE2E2")), QBrush(QColor("#FEF9C3"))
        dmin = f"{self._current_dmin():g}"
        near_note = self.tr("Closer than %1 m to the property boundary").replace(
            "%1", f"{self._edge_in_use():g}"
        )
        self.table.blockSignals(True)
        for r in range(self.table.rowCount()):
            tint = (
                red
                if r in overlaps
                else rose if r in partners else yellow if r in near else QBrush()
            )
            for c in range(self.table.columnCount()):
                item = self.table.item(r, c)
                if item is not None:
                    item.setBackground(tint)
            item = self.table.item(r, 0)
            if item is not None:
                tips = [self.tr("Pilot borehole")] if self._is_pilot(r) else []
                if r in overlaps:
                    other, metres = overlaps[r]
                    tips.append(
                        self.tr("Overlaps %1 (%2 m apart)")
                        .replace("%2", f"{metres:.2f}")
                        .replace("%1", names.get(other, ""))
                    )
                if r in partners:
                    other, metres = partners[r]
                    tips.append(
                        self.tr("Closer than %1 m to %2 (%3 m)")
                        .replace("%1", dmin)
                        .replace("%3", f"{metres:.2f}")
                        .replace("%2", names.get(other, ""))
                    )
                if r in near:
                    tips.append(near_note)
                item.setToolTip("\n".join(tips))
        self.table.blockSignals(False)

    def _distance_issue_lines(self, bhes, parts=None, pairs=True) -> list:
        """The distance warnings of a layout about to replace the table (``bhes``: dicts
        with ``name``, ``lat``, ``lon``), for the Save / Discard question: the pairs closer
        than the BHE distance (unless ``pairs`` is False) and the BHEs closer than the
        property distance to the boundary of ``parts`` (None: the current area)."""
        points = []
        for b in bhes or []:
            try:
                points.append((str(b["name"]), float(b["lat"]), float(b["lon"])))
            except (KeyError, TypeError, ValueError):
                continue
        lines = []
        if pairs:
            over = {n for a, b, _s in geo.close_pairs(points, self._overlap_distance())
                    for n in (a, b)}
            if over:
                lines.append(self._overlap_count_text(len(over)))
            close = geo.close_pairs(points, self._current_dmin())
            if close:
                lines.append(self._close_count_text(len(close), close[0][2]))
        area = self.area_parts if parts is None else parts
        near = geo.points_near_boundary(points, area, self._edge_in_use())
        if near:
            lines.append(self._near_count_text(len(near)))
        return lines

    def _distances_for_map(self) -> dict:
        """The distances and the shaded band as the map page takes them (``OG.setDistances``)."""
        edge = self._edge_in_use()
        return {
            "dist": {
                "dmin": self._current_dmin(),
                "dneigh": self._edge_entered(),
                "edge": edge,
                "overlap": self._overlap_distance(),
            },
            "near": {"d": edge, "band": geo.boundary_band(self.area_parts, edge)},
        }

    def _push_distances(self):
        """After an edit of the distances: the start layout's status, the table marks and the
        map (band, marked BHEs, panels) follow, without drawing the map again.  A toast on
        the map says when the edit made more BHE pairs too close or more BHEs too close to
        the boundary, and when it made the saved initial layout outdated."""
        before = (self._start_status_now or {}).get("state")
        close_before, near_before = self._close_count, self._near_count
        self._start_status_now = self._start_status()
        self._update_start_summary()
        self._mark_distance_rows()
        data = self._distances_for_map()
        data["cellsStale"] = (self._start_status_now or {}).get("state") == "outdated"
        notice = []
        if self._close_count > close_before:
            notice.append(self._close_text)
        if self._near_count > near_before:
            notice.append(self._near_text)
        if before == "fresh" and self._start_warns(self._start_status_now):
            notice.append(self._start_outdated_text(self._start_status_now))
        if notice:
            data["notice"] = "\n".join(notice)
        script = json.dumps(data).replace("</", "<\\/")
        self.map_view_2d.page().runJavaScript(
            f"window.OG && OG.setDistances({script}); 0"
        )

    def _system_color(self):
        """The colour of this plant's system (:mod:`gui.core.system_colors`; the default of
        system 1 outside a project window)."""
        host = self._colour_host
        index = getattr(host, "array_index", None) or 1
        project = system_colors.project_of(host) or system_colors.project_of(self)
        return system_colors.color_of(project, index)

    def _set_area(self, parts):
        """Store the available area (list of parts, largest first) and its legacy outer ring."""
        self.area_parts = parts or []
        self.freiflaeche_coords = self.area_parts[0][0] if self.area_parts else []

    def _mark_depth(self, *_):
        level = classify_number(self.inp_depth.text())
        message = ""
        if level == "empty":
            message = self.tr("Value is missing")
        elif level == "invalid":
            message = self.tr("Value must be greater than 0")
        if level:
            mark_input(self.inp_depth, level, message)
        else:
            # a valid depth outside its typical range: yellow with a note, never blocking
            plausibility.mark_field(self.inp_depth, "borehole_depth")
        return level

    def save_and_close(self):
        """Keep the dialog open while the depth is empty or not a positive number, d_min is
        not above 0 or the distance to the property boundary is not blank or >= 0."""
        if self._editing:
            QMessageBox.information(
                self, self.tr("System configuration"), self.tr("Finish editing first.")
            )
            return
        depth_bad = self._mark_depth()
        if depth_bad or not self._mark_distances():
            return
        state = self.collect_state()
        self.data_saved.emit(state)
        self._form_snapshot = state
        self.accept()

    def _distance_texts(self) -> tuple:
        """The texts of the d_min and boundary distance fields (Borehole field)."""
        return self.inp_dmin.text().strip(), self.inp_edge.text().strip()

    def form_state(self):
        """What a close compares (``GuardedForm``): the saved state, the two distances
        (d_min is saved through :meth:`limit_changes`, not :meth:`collect_state`) and the
        groundwater changed in a map panel (saved through :meth:`groundwater_changes`)."""
        return self.collect_state(), self._distance_texts(), self.groundwater_changes()

    def setup_footer(self, parent_layout):
        """Add the cancel and save buttons."""
        add_dialog_footer(parent_layout, self.reject, self.save_and_close)

    # ==========================================
    # GIS IMPORT LOGIC
    # ==========================================
    def import_polygon_shapefile(self):
        """Load a free-area polygon from a GIS file."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import area polygon"),
            paths.data_dir(),
            "GIS Files (*.shp *.gpkg *.geojson)",
        )
        if not file_path:
            return
        try:
            read = self._read_gis_file(file_path)
            if read is None:
                return  # the CRS question was cancelled
            gdf, used = read
            polys = [
                g if g.is_valid else g.buffer(0)
                for g in gdf.geometry
                if g is not None and g.geom_type in ("Polygon", "MultiPolygon")
            ]
            parts = geo.geometry_to_parts(unary_union(polys)) if polys else []
            if not parts:
                raise ValueError(self.tr("The file contains no polygon."))
            self._set_area(parts)
            self._sensors_follow_area()
            self._map_view = None
            self.update_maps()
        except Exception as e:
            QMessageBox.warning(
                self, self.tr("Import Error"), f"{self.tr('Could not import polygon:')}\n{str(e)}"
            )
            return
        self._tell_import_crs(used)

    def _read_gis_file(self, file_path):
        """``(gdf in lat/lon, used)`` of an area / BHE file (``geo.reproject_gdf_with_crs``).
        A file without a CRS whose values are metres asks for its CRS first (the local
        choice places it at the project location, as before); None when that is cancelled."""
        gdf = gpd.read_file(file_path)
        assume = None
        if geo.needs_crs_choice(gdf):
            assume = crs.choose_import_crs(self)
            if assume is None:
                return None
        return geo.reproject_gdf_with_crs(gdf, assume_crs=assume or None)

    def _tell_import_crs(self, used):
        """Say in which coordinate reference system the imported file was read."""
        QMessageBox.information(
            self,
            self.tr("Import"),
            self.tr("The coordinates were read as: %1").replace("%1", crs.describe_import(used)),
        )

    def import_points_shapefile(self):
        """Load borehole positions from a GIS file into the table."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import BHE layout"),
            paths.data_dir(),
            "GIS Files (*.shp *.gpkg *.geojson)",
        )
        if not file_path:
            return
        try:
            read = self._read_gis_file(file_path)
            if read is None:
                return  # the CRS question was cancelled
            gdf, used = read
            self.table.blockSignals(True)
            self.table.setRowCount(0)
            for idx, row in gdf.iterrows():
                geom = row.geometry
                if isinstance(geom, Point):
                    lat, lon = geom.y, geom.x
                    # "name": the position export (gui.core.position_export)
                    name = str(
                        row.get("Name", row.get("name", row.get("id", f"BHE-{idx+1}")))
                    )
                    r = self.table.rowCount()
                    self.table.insertRow(r)
                    self.table.setItem(r, 0, QTableWidgetItem(name))
                    self._set_row_position(r, lat, lon)
            self.table.blockSignals(False)
            self._map_view = None
            self.update_maps()
        except Exception as e:
            QMessageBox.warning(
                self,
                self.tr("Import Error"),
                f"{self.tr('Could not import BHE points:')}\n{str(e)}",
            )
            return
        self._tell_import_crs(used)

    # ==========================================
    # MAP EDITING (BHE layout and available area)
    # ==========================================
    def start_layout_edit(self):
        """Switch the map into the BHE layout editor (edit tools).  The background map stays
        as chosen in the layer box (the user's choice is remembered); the metric grid is drawn
        over it while you edit (batch P1, PE-18)."""
        self._start_edit("bhe", "!!(window.OG && OG.enterEdit());")

    def start_area_edit(self):
        """Switch the map into the available-area editor (map background, drawing tools)."""
        self._start_edit("area", "!!(window.OG && OG.enterAreaEdit());")

    def start_pilot_edit(self):
        """Switch the map into pilot selection: clicking a BHE marks or unmarks it."""
        self._start_edit("pilot", "!!(window.OG && OG.enterPilotEdit());")

    def start_template_edit(self):
        """Switch the map into the template editor: pick a layout, set its values, place it."""
        # Have the "Maximum in area" solver ready by the time it is picked.
        threading.Thread(target=warm_up_max_layout, daemon=True).start()
        self._start_edit("template", "!!(window.OG && OG.enterTemplateEdit());")

    def _start_edit(self, kind, script):
        if self._editing:
            return
        self._editing = kind
        self.left_panel.setEnabled(False)
        self.btn_table.setEnabled(False)
        self._table_triggers = self.table.editTriggers()
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.map_view_2d.page().runJavaScript(script, 0, self._on_edit_started)

    def _on_edit_started(self, ok):
        if ok or not self._editing:
            return
        self._exit_layout_edit()
        QMessageBox.warning(
            self,
            self.tr("System configuration"),
            self.tr("The map editing tools could not be loaded. Check the internet connection."),
        )

    def _exit_layout_edit(self):
        self._editing = False
        self.left_panel.setEnabled(True)
        self.btn_table.setEnabled(True)
        self.table.setEditTriggers(self._table_triggers)
        self.update_maps()

    @staticmethod
    def _basemap_setting(key=_BASEMAP_KEY, default=True) -> bool:
        """A tick of the layer box as the user left it: the user setting ``key``
        (``layout_map_background``: the background map, on by default; ``layout_map_grid``:
        the metric grid, off by default)."""
        try:
            value = settings.get(key, default)
        except Exception:  # pylint: disable=broad-exception-caught  # no settings store: the default
            return default
        if isinstance(value, str):
            return value.strip().lower() not in ("0", "false", "no", "off")
        return default if value is None else bool(value)

    def _save_tick(self, key, on):
        """Keep a tick of the layer box for the next System configuration."""
        try:
            settings.save({key: bool(on)})
        except Exception:  # pylint: disable=broad-exception-caught  # read-only settings: kept for this dialog
            _log.warning("the map setting %s could not be saved", key, exc_info=True)

    def _on_basemap_toggled(self, on):
        """The layer box: the "Map" tick (OpenStreetMap), chosen by the user, also while
        editing; kept for the next System configuration (setting ``layout_map_background``,
        batch P1, PE-18).  The area editor's forced map is not a choice and does not come
        here."""
        self._show_basemap = bool(on)
        self._save_tick(_BASEMAP_KEY, self._show_basemap)

    def _on_grid_toggled(self, on):
        """The layer box: the "Grid" tick (the metric grid, over the map when both are on);
        kept for the next System configuration (setting ``layout_map_grid``)."""
        self._show_grid = bool(on)
        self._save_tick(_GRID_KEY, self._show_grid)

    def _on_edit_finished(self, payload):
        """Ask whether to keep the edited layout once the user finishes editing."""
        if self._editing != "bhe":
            return
        data = json.loads(payload)
        if not data.get("changed"):
            self._exit_layout_edit()
            return
        bhes = data.get("bhes") or []
        outside = geo.points_outside_area(
            [(b["name"], b["lat"], b["lon"]) for b in bhes], geo.parts_to_geometry(self.area_parts)
        )
        choice = self._ask_save(
            self.tr("Edit BHE layout"),
            self.tr("Save the changes to the BHE layout?"),
            outside,
            bhes=bhes,
        )
        if choice == "save":
            self._apply_layout(bhes)
            self._exit_layout_edit()
        elif choice == "discard":
            self._exit_layout_edit()

    def _on_area_finished(self, payload):
        """Merge the drawn shapes into one available area and ask whether to keep it."""
        if self._editing != "area":
            return
        data = json.loads(payload)
        if not data.get("changed"):
            self._exit_layout_edit()
            return
        shapes = []
        for geometry in data.get("shapes") or []:
            try:
                g = shape(geometry)
            except (ValueError, TypeError, KeyError):
                continue
            g = g if g.is_valid else g.buffer(0)
            if not g.is_empty and g.geom_type in ("Polygon", "MultiPolygon"):
                shapes.append(g)
        parts = geo.geometry_to_parts(unary_union(shapes)) if shapes else []
        table = self._table_bhes()
        outside = geo.points_outside_area(
            [(b["name"], b["lat"], b["lon"]) for b in table],
            geo.parts_to_geometry(parts),
        )
        # the BHEs stay where they are: only the property distance can change here
        choice = self._ask_save(
            self.tr("Draw/Edit area"),
            self.tr("Save the changes to the available area?"),
            outside,
            bhes=table,
            parts=parts,
            pairs=False,
        )
        if choice == "save":
            self._set_area(parts)
            self._sensors_follow_area()
            self._exit_layout_edit()
        elif choice == "discard":
            self._exit_layout_edit()

    def _on_pilot_finished(self, payload):
        """Ask whether to keep the pilot selection, then mark the table rows."""
        if self._editing != "pilot":
            return
        data = json.loads(payload)
        if not data.get("changed"):
            self._exit_layout_edit()
            return
        choice = self._ask_save(
            self.tr("Set pilot boreholes"), self.tr("Save the pilot boreholes?"), []
        )
        if choice == "save":
            rows = {int(r) for r in data.get("rows") or []}
            self.table.blockSignals(True)
            for r in range(self.table.rowCount()):
                self._set_pilot(r, r in rows)
            self.table.blockSignals(False)
            self._exit_layout_edit()
        elif choice == "discard":
            self._exit_layout_edit()

    def _on_template_finished(self, payload):
        """Ask whether the template replaces the BHE layout."""
        if self._editing != "template":
            return
        data = json.loads(payload)
        bhes = data.get("bhes") or []
        title = self.tr("BHE layout templates")
        if not bhes:
            QMessageBox.information(
                self, title, self.tr("The template has no BHEs inside the available area.")
            )
            return
        question = self.tr("Replace the BHE layout with this template (%1 BHEs)?").replace(
            "%1", str(len(bhes))
        )
        had_pilots = any(self._is_pilot(r) for r in range(self.table.rowCount()))
        if had_pilots and not any(b.get("pilot") for b in bhes):
            question += "\n" + self.tr("The pilot boreholes are reset.")
        outside = geo.points_outside_area(
            [(b["name"], b["lat"], b["lon"]) for b in bhes], geo.parts_to_geometry(self.area_parts)
        )
        choice = self._ask_save(title, question, outside, bhes=bhes)
        if choice == "save":
            self._apply_layout(bhes)
            self._template = data.get("template")
            self._map_view = None
            self._exit_layout_edit()
        elif choice == "discard":
            self._exit_layout_edit()

    def _compute_max_layout(self, payload):
        """Start the "Maximum in area" calculation in a worker thread."""
        if self._editing != "template":
            return
        data = json.loads(payload)
        pilots = [b for b in self._table_bhes() if b["pilot"]] if data.get("keep") else []
        job = {
            "req": data.get("req"),
            "parts": self.area_parts,
            # the plant's d_min and distance to the property boundary (Borehole field)
            "d": float(data.get("d") or self._current_dmin()),
            "margin": float(data.get("margin") or 0.0),
            "pilots": pilots,
            "error_text": self.tr("The layout could not be calculated: %1"),
        }
        job["log"] = run_log_ui.start_layout_log(
            self,
            {
                "d": job["d"],
                "margin": job["margin"],
                "pilots": pilots,
                "area_parts": self.area_parts,
            },
        )
        threading.Thread(target=self._run_max_layout, args=(job,), daemon=True).start()

    def _run_max_layout(self, job):
        """Worker thread: compute the layout, then hand the result to the GUI thread."""
        log = job.get("log")
        status = "error"
        try:
            with run_log_ui.capture(log):
                result = max_bhe_layout(job["parts"], job["d"], job["margin"], job["pilots"])
            result["req"] = job["req"]
            status = "done"
            if log is not None:
                log.event(
                    f"{len(result.get('bhes', []))} BHE ({result.get('pilots')} pilots) "
                    f"in {result.get('seconds')} s"
                )
        except Exception as exc:  # shown in the map, never crashes the dialog
            if log is not None:
                log.error(exc)
            result = {"req": job["req"], "error": job["error_text"].replace("%1", str(exc))}
        finally:
            if log is not None:
                log.close(status)
        try:
            self._max_layout_ready.emit(json.dumps(result))
        except RuntimeError:  # the dialog was closed meanwhile
            pass

    def _on_max_layout_ready(self, payload):
        if self._editing == "template":
            self.map_view_2d.page().runJavaScript(f"window.OG && OG.maxResult({payload}); 0")

    # ==========================================
    # SENSOR LOCATIONS (soil limit at the boundary)
    # ==========================================
    def start_sensor_set(self):
        """Open the sensor panel on the map: spacing, groundwater flow direction and spread."""
        if self._sensor_area_missing():
            return
        self._start_edit("sensorset", "!!(window.OG && OG.enterSensorSet());")

    def start_sensor_edit(self):
        """Switch the map into the sensor editor; without saved sensors it starts from the
        automatic ones (every 10 m on the boundary)."""
        if self._sensor_area_missing():
            return
        start = None
        if not self._sensors:
            try:
                start = place_sensor_points(self._sensor_config())[0]
            except ValueError as exc:
                QMessageBox.warning(self, self.tr("Sensor locations"), str(exc))
                return
        self._start_edit("sensor", f"!!(window.OG && OG.enterSensorEdit({json.dumps(start)}));")

    def _sensor_area_missing(self):
        """Tell the user and return True when there is no available area for the sensors."""
        if geo.has_area(self._sensor_config()):
            return False
        QMessageBox.information(
            self, self.tr("Sensor locations"), self.tr("Draw or import the available area first.")
        )
        return True

    def _sensor_config(self):
        """The current area and sensor locations as a plant configuration (for gui_adapter)."""
        return {"area_polygons": self.area_parts, "sensors": self._sensors}

    def _groundwater(self):
        """``(on, direction [°])`` of the groundwater flow: as set in the sensor panel, else
        as the subsurface has it, else as the saved sensors were placed with."""
        if self._gw is not None:
            return self._gw
        if self._subsurface_gw is not None:
            return (
                bool(self._subsurface_gw.get("gw_enabled")),
                _degrees(self._subsurface_gw.get("adv_direction_deg")),
            )
        status = sensor_status(self._sensor_config())
        if status is None:
            return False, 0.0
        return status["groundwater"], status["direction_deg"]

    def _flow_shown(self):
        """``(on, direction [°])`` the water flows to, as the map and the sensor panel show it
        and the sensors are placed for: :meth:`_groundwater`, reversed for a negative flow
        velocity (the calculation reverses the flow then, ``gui_adapter.build_parameters``)."""
        on, deg = self._groundwater()
        if self._groundwater_velocity() < 0.0:
            deg = (float(deg) + 180.0) % 360.0
        return on, deg

    def _stored_direction(self, shown_deg):
        """The subsurface's direction [°] for a direction shown in the sensor panel (the
        inverse of :meth:`_flow_shown`), so a save keeps the flow the calculation has."""
        if self._groundwater_velocity() < 0.0:
            return (float(shown_deg) - 180.0) % 360.0
        return float(shown_deg)

    def _groundwater_velocity(self) -> float:
        """The flow velocity [m/s]: as set in the start-layout panel, else as the subsurface
        has it (blank: 0, as in the run; negative: the flow reversed, as in the run), else
        as the saved start layout was computed with."""
        if self._gw_velocity is not None:
            return self._gw_velocity
        if self._subsurface_gw is not None:
            return _finite_number(self._subsurface_gw.get("adv_velocity")) or 0.0
        return _finite_number((self._start_layout or {}).get("velocity")) or 0.0

    def _flow_in_calculation(self):
        """False when the calculation has no groundwater flow at all: no subsurface saved,
        or a saved flow velocity of 0 or not a number (``gui_adapter.build_parameters``; a
        negative velocity is a reversed flow)."""
        if self._subsurface_gw is None:
            return False
        if self._gw_velocity is not None:  # set in the start-layout panel, saved with the page
            return self._gw_velocity != 0.0
        if "adv_velocity" not in self._subsurface_gw:
            return True  # not passed: not judged here
        try:
            velocity = float(str(self._subsurface_gw.get("adv_velocity")).replace(",", ".").strip())
        except ValueError:
            return False
        return math.isfinite(velocity) and velocity != 0.0

    def _place_sensors(self, values):
        """``(points, mode)`` for the values of the sensor panel."""
        return place_sensor_points(
            self._sensor_config(),
            float(values["spacing"]),
            bool(values["groundwater"]),
            float(values["direction"]),
            float(values["spread"]),
        )

    def _compute_sensors(self, payload):
        """Preview of the sensor panel (a quick calculation, done at once)."""
        if self._editing != "sensorset":
            return
        data = json.loads(payload)
        result = {"req": data.get("req")}
        try:
            # the panel's direction is an azimuth (batch P1, PE-08)
            data["direction"] = math_of_azimuth(float(data["direction"]))
            result["points"], result["mode"] = self._place_sensors(data)
        except Exception as exc:  # shown in the map, never crashes the dialog
            result["error"] = self.tr("The sensor locations could not be placed: %1").replace(
                "%1", str(exc)
            )
        self.map_view_2d.page().runJavaScript(
            f"window.OG && OG.sensorResult({json.dumps(result)}); 0"
        )

    def _on_sensors_set(self, payload):
        """Keep the sensor locations of the panel's values (Save), or leave the panel."""
        if self._editing != "sensorset":
            return
        data = json.loads(payload)
        if data.get("save"):
            try:
                # the panel's direction is an azimuth (batch P1, PE-08)
                data["direction"] = math_of_azimuth(float(data["direction"]))
                points, mode = self._place_sensors(data)
            except Exception as exc:  # shown to the user, never crashes the dialog
                QMessageBox.warning(
                    self,
                    self.tr("Sensor locations"),
                    self.tr("The sensor locations could not be placed: %1").replace("%1", str(exc)),
                )
                return
            groundwater = bool(data["groundwater"])
            # the panel shows where the water flows to; the subsurface keeps its own sign
            self._gw = (groundwater, self._stored_direction(data["direction"]))
            self._sensors = {
                "mode": mode,
                "spacing": float(data["spacing"]),
                "groundwater": groundwater,
                "direction_deg": float(data["direction"]),
                "spread_deg": float(data["spread"]),
                "area_key": geo.area_key(self.area_parts),
                "points": points,
            }
            if groundwater and mode != "downstream":
                self._map_notice = (
                    self.tr(
                        "The flow cone meets no boundary: the sensors are placed all along "
                        "the boundary."
                    ),
                    True,
                )
        self._exit_layout_edit()

    def _on_sensors_finished(self, payload):
        """Ask whether to keep the edited sensor locations (kept on the area's exterior)."""
        if self._editing != "sensor":
            return
        data = json.loads(payload)
        if not data.get("changed"):
            self._exit_layout_edit()
            return
        choice = self._ask_save(
            self.tr("Edit sensor locations"),
            self.tr("Save the changes to the sensor locations?"),
            [],
        )
        if choice == "save":
            points = data.get("points") or []
            if points:
                on, deg = self._flow_shown()
                base = self._sensors or {
                    "spacing": SENSOR_SPACING,
                    "groundwater": on,
                    "direction_deg": deg,
                    "spread_deg": SENSOR_SPREAD,
                }
                self._sensors = {
                    **base,
                    "mode": "manual",
                    "area_key": geo.area_key(self.area_parts),
                    "points": snap_sensor_points(self._sensor_config(), points),
                }
            else:
                self._sensors = None
                self._map_notice = (
                    self.tr(
                        "No sensor locations left: the automatic ones (every %1 m on the "
                        "boundary) are used."
                    ).replace("%1", f"{SENSOR_SPACING:g}"),
                    False,
                )
            self._exit_layout_edit()
        elif choice == "discard":
            self._exit_layout_edit()

    def _sensors_follow_area(self):
        """After an area edit: uniform / downstream sensors are placed again for the new
        area (a note on the map); sensors placed by hand stay, with a warning.  Without an
        area left, all are kept (settings and points) for an area drawn again; the runs
        do not use them meanwhile."""
        status = sensor_status(self._sensor_config())
        if status is None or not status["stale"]:
            return
        if not geo.has_area(self._sensor_config()):
            self._map_notice = (
                self.tr(
                    "The available area was removed: the saved sensor locations are not "
                    "used until an area is drawn again."
                ),
                True,
            )
            return
        if status["mode"] in ("uniform", "downstream"):
            try:
                points, mode = place_sensor_points(
                    self._sensor_config(),
                    status["spacing"],
                    status["groundwater"],
                    status["direction_deg"],
                    status["spread_deg"],
                )
            except ValueError:
                points = None
            if points:
                self._sensors = {
                    **self._sensors,
                    "mode": mode,
                    "area_key": geo.area_key(self.area_parts),
                    "points": points,
                }
                self._map_notice = (
                    self.tr("The sensor locations were placed again for the changed area."),
                    False,
                )
                return
        self._map_notice = (
            self.tr(
                "The sensor locations were placed for an earlier area: check them with "
                "“Edit sensor locations”."
            ),
            True,
        )

    def _update_sensor_summary(self):
        """The line under the sensor buttons: the saved sensor locations (without an area and
        saved sensors: the soil limit is not checked at all; warnings: saved sensors not used
        without an area, placed for another area or another groundwater flow; a muted note
        while the calculation has no groundwater flow at all).  None for the automatic
        points: the info icon of "Sensor locations" says where they are."""
        status = sensor_status(self._sensor_config())
        has_area = geo.has_area(self._sensor_config())
        warnings = []
        notes = []
        if status is None and not has_area:
            # no run places or checks boundary sensors without an area
            text = self.tr(
                "No available area: the soil limit at the property boundary is not checked."
            )
        elif status is None:
            text = ""  # the automatic points (info icon)
        else:
            if status["mode"] == "downstream":
                text = (
                    self.tr("%1 sensors downstream (%2° ± %3°), every %4 m.")
                    .replace("%2", f"{azimuth_of_math(status['direction_deg']):g}")
                    .replace("%3", f"{status['spread_deg']:g}")
                    .replace("%4", f"{status['spacing']:g}")
                )
                on, deg = self._flow_shown()
                if not has_area:
                    pass  # not used at all: the warning below
                elif not on or abs((deg - status["direction_deg"] + 180.0) % 360.0 - 180.0) > 1e-6:
                    warnings.append(
                        self.tr(
                            "The groundwater flow has changed since: set the sensor locations "
                            "again."
                        )
                    )
                elif not self._flow_in_calculation():
                    notes.append(
                        self.tr(
                            "No groundwater flow in the calculation yet (flow velocity in the "
                            "Subsurface window): only the downstream boundary is checked."
                        )
                    )
            elif status["mode"] == "uniform":
                text = self.tr("%1 sensors, every %2 m on the property boundary.").replace(
                    "%2", f"{status['spacing']:g}"
                )
            else:
                text = self.tr("%1 sensors, placed by hand.")
            text = text.replace("%1", str(status["count"]))
            if not has_area:
                warnings.append(self.tr("Not used: no available area."))
            elif status["stale"]:
                warnings.append(self.tr("Placed for an earlier available area: check them."))
        lines = [line for line in [text] + notes + warnings if line]
        self._show_state(self.lbl_sensors, "\n".join(lines), warn=bool(warnings))

    # ==========================================
    # START LAYOUT OF THE OPTIMIZATION (positions and their regions)
    # ==========================================
    def start_start_layout(self):
        """Open the start-layout panel on the map: mode, number of BHEs, min. distance and
        groundwater flow; Calculate previews the positions and their regions, Save keeps
        them (``config["start_layout"]``, the positions also in the table)."""
        if not geo.has_area(self._sensor_config()):
            QMessageBox.information(
                self,
                self.tr("Initial layout for optimization"),
                self.tr("Draw or import the available area first."),
            )
            return
        self._start_preview = None
        self._start_token += 1  # a calculation still running belongs to an earlier panel
        self._start_edit("startlayout", "!!(window.OG && OG.enterStartLayout());")

    def _start_groundwater_state(self) -> dict:
        """The subsurface's groundwater keys the run has once this page is saved (the values
        set in the map panels included); {} without a saved subsurface (no flow then)."""
        if self._subsurface_gw is None:
            return {}
        state = dict(self._subsurface_gw)
        state.update(self.groundwater_changes())
        return state

    def _start_status(self):
        """``gui_adapter.start_layout_status`` of the dialog's state: its table and area, the
        min. distance and groundwater the run will have, the other plants' fixed BHEs; None
        without a saved start layout (or when it cannot be judged)."""
        if not self._start_layout:
            return None
        d_min = self._current_dmin()
        states = {
            "config": self.collect_state(),
            "subsurface": self._start_groundwater_state(),
            "boundary": {"d_min": f"{d_min:.12g}"},
        }
        try:
            return gui_adapter.start_layout_status(
                states, d_min=d_min, neighbours=self._neighbours
            )
        except Exception:  # never stops the dialog; the run checks it again
            _log.exception("start layout status")
            return None

    def _start_mode_text(self, mode):
        if mode == "random":
            return self.tr("random start + CVT")
        if mode == "table":
            return self.tr("table positions as the CVT start")
        if mode == "cells":
            return self.tr("table positions kept, regions only")
        return str(mode or "?")

    def _start_outdated_text(self, status):
        reasons = "; ".join(str(r) for r in (status or {}).get("reasons") or [] if r)
        text = self.tr("The initial layout is outdated (%1): the optimization starts from the table positions with new regions. Compute it again with “Initial layout for optimization”.")
        if not reasons:
            return text.replace(" (%1)", "")
        return text.replace("%1", reasons)

    def _all_pilots(self):
        """Every BHE of the table is a pilot borehole: the run needs no start layout."""
        if not hasattr(self, "table"):
            return False
        bhes = self._table_bhes()
        return bool(bhes) and all(b["pilot"] for b in bhes)

    def _start_warns(self, status) -> bool:
        """An outdated start layout is a warning only where a run uses it: a system design
        (``start_needed``) whose BHEs are not all pilots; elsewhere a neutral note."""
        return (
            (status or {}).get("state") == "outdated"
            and self._start_needed
            and not self._all_pilots()
        )

    def _start_unused_text(self, status):
        """An outdated start layout of a plant whose run does not use it."""
        reasons = "; ".join(str(r) for r in (status or {}).get("reasons") or [] if r)
        text = self.tr("The initial layout no longer matches the inputs (%1); only a system design uses it.")
        if not reasons:
            return text.replace(" (%1)", "")
        return text.replace("%1", reasons)

    def _update_start_summary(self):
        """The line under the start-layout button: count, mode, min. distance and β of the
        saved start layout; notes on values that go to other windows with this page;
        warnings when it is outdated, or missing for a system design.  Nothing while a BHE
        system that does not need one has none (the map's "Regions" switch shows whether
        its regions are drawn)."""
        saved = self._start_layout
        status = self._start_status_now
        lines, notes, warnings = [], [], []
        if not saved:
            if self._start_needed and not self._all_pilots():
                lines.append(self.tr("No initial layout yet."))
                warnings.append(
                    self.tr("The system design needs one: compute it before the optimization.")
                )
        else:
            count = len(saved.get("points") or []) or saved.get("n") or 0
            text = (
                self.tr("%1 BHEs (%2), BHE distance %3 m")
                .replace("%1", str(count))
                .replace("%2", self._start_mode_text(saved.get("mode")))
                .replace("%3", f"{_nonnegative(saved.get('d_min')) or 0.0:g}")
            )
            beta = _nonnegative(saved.get("beta"))
            if beta is not None:
                text += ", β = " + f"{beta:.3g}" + " 1/m"
            lines.append(text)
            if self._start_warns(status):
                warnings.append(self._start_outdated_text(status))
            elif (status or {}).get("state") == "outdated":
                notes.append(self._start_unused_text(status))
        if self.groundwater_changes():
            notes.append(self.tr("The groundwater flow set here is saved to the Subsurface window (all BHE systems) with this page."))
        self._show_state(self.lbl_start, "\n".join(lines + notes + warnings), bool(warnings))

    def _compute_start_layout(self, payload):
        """Start the calculation of the panel's values in a worker thread (the CVT can take
        a while); its prints go to a layout log."""
        if self._editing != "startlayout":
            return
        data = json.loads(payload)
        # d_min and the boundary distance (None: blank) are the Borehole field's
        keys = ("mode", "n", "dmin", "dneigh", "groundwater", "velocity", "direction")
        values = {k: data.get(k) for k in keys}
        # the panel's direction is an azimuth; the calculation takes the internal angle
        values["direction"] = self._math_direction(values.get("direction"))
        # the rows as the table saves them (9 decimals): "regions only" keeps these positions,
        # so its stored fingerprint is the saved table's
        rows = [
            {
                "name": b["name"],
                "lat": float(f"{b['lat']:.9f}"),
                "lon": float(f"{b['lon']:.9f}"),
                "pilot": b["pilot"],
            }
            for b in self._table_bhes()
        ]
        self._start_token += 1
        job = {
            "token": self._start_token,
            "req": data.get("req"),
            "values": values,
            "config": self.collect_state(),
            "rows": rows,
            "neighbours": self._neighbours,
            "error_text": self.tr("The initial layout could not be calculated: %1"),
        }
        job["log"] = run_log_ui.start_layout_log(
            self,
            {
                **values,
                "rows": rows,
                "neighbours": len(self._neighbours or []),
                "area_parts": self.area_parts,
            },
            kind="layout_start",
        )
        threading.Thread(target=self._run_start_layout, args=(job,), daemon=True).start()

    def _run_start_layout(self, job):
        """Worker thread: compute the start layout, then hand the result to the GUI thread."""
        log = job.get("log")
        values = job["values"]
        status = "error"
        try:
            with run_log_ui.capture(log):
                out = gui_adapter.compute_start_layout_for_config(
                    job["config"],
                    int(values["n"]),
                    float(values["dmin"]),
                    groundwater=bool(values["groundwater"]),
                    velocity=float(values["velocity"]),
                    direction_deg=float(values["direction"]),
                    mode=str(values["mode"]),
                    rows=job["rows"],
                    neighbours=job["neighbours"],
                    d_neigh=None if values.get("dneigh") is None else float(values["dneigh"]),
                )
            result = dict(out)
            status = "done"
            if log is not None:
                log.event(
                    f"{len(result.get('bhes') or [])} BHE, mode {values['mode']}, "
                    f"in {result.get('seconds')} s"
                )
        except Exception as exc:  # shown in the map, never crashes the dialog
            if log is not None:
                log.error(exc)
            result = {"error": job["error_text"].replace("%1", str(exc))}
        finally:
            if log is not None:
                log.close(status)
        result.update(req=job["req"], token=job["token"], values=values)
        try:
            payload = json.dumps(result, default=_json_default)
        except Exception as exc:  # not JSON: reported like a failed calculation
            payload = json.dumps(
                {
                    "req": job["req"],
                    "token": job["token"],
                    "values": values,
                    "error": job["error_text"].replace("%1", str(exc)),
                }
            )
        try:
            self._start_layout_ready.emit(payload)
        except RuntimeError:  # the dialog was closed meanwhile
            pass

    def _on_start_layout_ready(self, payload):
        """GUI thread: keep the result of the panel's latest calculation and preview it."""
        result = json.loads(payload)
        if result.get("token") != self._start_token or self._editing != "startlayout":
            return
        self._start_preview = result
        preview = {"req": result.get("req")}
        if result.get("error"):
            preview["error"] = result["error"]
        else:
            layout = result.get("start_layout") or {}
            preview.update(
                bhes=result.get("bhes") or [],
                cells=layout.get("cells") or [],
                beta=layout.get("beta"),
                notes=[str(n) for n in result.get("notes") or []],
                warning=str(result.get("warning") or ""),
                seconds=result.get("seconds"),
            )
        script = json.dumps(preview).replace("</", "<\\/")
        self.map_view_2d.page().runJavaScript(f"window.OG && OG.startResult({script}); 0")

    def _on_start_layout_set(self, payload):
        """Save (the last calculation of the same values) or leave the start-layout panel.

        Random start and table start replace the BHE table (asked first); "regions only"
        keeps it.  The min. distance and the groundwater flow used go to the Optimization
        parameters / the Subsurface window with this page (:meth:`limit_changes`,
        :meth:`groundwater_changes`)."""
        if self._editing != "startlayout":
            return
        data = json.loads(payload)
        if isinstance(data.get("values"), dict):
            # the panel's direction is an azimuth (as converted for the calculation)
            data["values"]["direction"] = self._math_direction(data["values"].get("direction"))
        if not data.get("save"):
            self._start_preview = None
            self._exit_layout_edit()
            return
        title = self.tr("Initial layout for optimization")
        preview = self._start_preview
        if (
            not preview
            or preview.get("error")
            or not preview.get("start_layout")
            or preview.get("req") != data.get("req")
            or preview.get("values") != data.get("values")
        ):
            QMessageBox.information(self, title, self.tr("Press Calculate first."))
            return
        values = preview["values"]
        bhes = preview.get("bhes") or []
        warning = str(preview.get("warning") or "")
        replace = values.get("mode") in ("random", "table")
        if replace or warning:
            if replace:
                question = self.tr("Replace the BHE layout with this initial layout (%1 BHEs)?")
                question = question.replace("%1", str(len(bhes)))
            else:
                question = self.tr("Keep these regions as the initial layout?")
            if warning:
                question += "\n\n" + warning
            outside = []
            if replace:
                outside = geo.points_outside_area(
                    [(b["name"], b["lat"], b["lon"]) for b in bhes],
                    geo.parts_to_geometry(self.area_parts),
                )
            choice = self._ask_save(title, question, outside, bhes=bhes if replace else None)
            if choice == "continue":
                return
            if choice == "discard":
                self._start_preview = None
                self._exit_layout_edit()
                return
        if replace:
            self._apply_layout(bhes)
        self._start_layout = copy.deepcopy(preview["start_layout"])
        self._start_preview = None
        # the groundwater used goes to the Subsurface window with this page (only real
        # changes); d_min and the boundary distance are the Borehole field's.  The panel
        # shows the flow as it runs (velocity >= 0, direction towards; a negative stored
        # velocity is shown turned by 180°): a change keeps both, so a stored negative
        # velocity becomes the same flow with a positive one.
        on, deg = bool(values["groundwater"]), float(values["direction"])
        velocity = float(values["velocity"])
        shown_on, shown_deg = self._flow_shown()
        turned = abs((deg - float(shown_deg) + 180.0) % 360.0 - 180.0) > 1e-6
        if on != bool(shown_on) or turned or velocity != abs(self._groundwater_velocity()):
            self._gw = (on, deg)
            self._gw_velocity = velocity
        moved = []
        if self.groundwater_changes():
            moved.append(self.tr("the groundwater flow to the Subsurface window (all BHE systems)"))
        if moved:
            self._map_notice = (
                self.tr("Saved with this page: %1.").replace("%1", "; ".join(moved)),
                False,
            )
        elif self._subsurface_gw is None and on and velocity != 0.0:
            self._map_notice = (
                self.tr(
                    "No subsurface data saved yet: the optimization has no groundwater flow "
                    "until it is set in the Subsurface window."
                ),
                True,
            )
        self._exit_layout_edit()

    @staticmethod
    def _math_direction(azimuth):
        """The internal angle [°] (0° = east, counter-clockwise) of an azimuth from a map
        panel (:func:`gui.core.flow_direction.math_of_azimuth`); the value itself when it is
        not a number."""
        try:
            return math_of_azimuth(float(azimuth))
        except (TypeError, ValueError):
            return azimuth

    def _on_cells_toggled(self, on):
        """The "Regions" switch on the map: an app setting (not part of the plant's data)."""
        self._show_cells = bool(on)
        try:
            settings.save({_SHOW_REGIONS_KEY: self._show_cells})
        except Exception:  # read-only settings: kept for this session
            _log.exception("regions setting not saved")
        self._update_start_summary()

    def _start_cells(self):
        """The saved start layout's regions as ``[[[lat, lon], ...], ...]`` for the map."""
        rings = []
        for ring in (self._start_layout or {}).get("cells") or []:
            try:
                pts = [[float(p[0]), float(p[1])] for p in ring]
            except (TypeError, ValueError, IndexError):
                continue
            if len(pts) >= 3 and all(math.isfinite(v) for p in pts for v in p):
                rings.append(pts)
        return rings

    def _ask_save(self, title, question, outside, bhes=None, parts=None, pairs=True):
        """Return ``save``, ``discard`` or ``continue``.

        ``outside``: names of BHEs outside the available area.  ``bhes``: the layout to be
        saved (dicts with ``name``, ``lat``, ``lon``): its BHE pairs closer than the BHE
        distance (unless ``pairs`` is False) and its BHEs closer than the property distance
        to the boundary of ``parts`` (None: the current area) are listed too
        (:meth:`_distance_issue_lines`); they never block the save."""
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setText(question)
        lines = []
        if outside:
            text = self.tr("These BHEs are outside the available area: %1\nIf you save, the System configuration is marked as an error.")
            lines.append(text.replace("%1", ", ".join(outside)))
        if bhes is not None:
            lines.extend(self._distance_issue_lines(bhes, parts, pairs=pairs))
        if lines:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setInformativeText("\n".join(lines))
        else:
            box.setIcon(QMessageBox.Icon.Question)
        btn_save = box.addButton(self.tr("Save"), QMessageBox.ButtonRole.AcceptRole)
        btn_discard = box.addButton(
            self.tr("Discard changes"), QMessageBox.ButtonRole.DestructiveRole
        )
        box.addButton(self.tr("Continue editing"), QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_save)
        box.exec()
        if box.clickedButton() is btn_save:
            return "save"
        if box.clickedButton() is btn_discard:
            return "discard"
        return "continue"

    def _apply_layout(self, bhes):
        """Write the edited BHE positions back into the table."""
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r, b in enumerate(bhes):
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(str(b["name"])))
            self._set_row_position(r, b["lat"], b["lon"])
            self._set_pilot(r, bool(b.get("pilot")))
        self.table.blockSignals(False)

    def open_table_popup(self):
        """Open the BHE positions in the editable pop-out table."""
        rows = [
            [self.table.item(r, c).text() if self.table.item(r, c) else "" for c in range(3)]
            for r in range(self.table.rowCount())
        ]
        headers = [self.tr("Name"), self.tr("X [m]"), self.tr("Y [m]")]
        _TablePopup(
            self, self.tr("BHE positions"), headers, rows, on_save=self._apply_table_rows
        ).exec()

    def _delete_table_rows(self):
        """The Delete key in the BHE table: remove the selected rows, then draw the map
        again (S083)."""
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        if not rows:
            return
        self.table.blockSignals(True)
        try:
            for row in rows:
                self.table.removeRow(row)
        finally:
            self.table.blockSignals(False)
        self.update_maps()

    def _apply_table_rows(self, rows):
        """Replace the table with the rows saved in the pop-out table (pilots kept by name)."""
        pilots = {
            self.table.item(r, 0).text() for r in range(self.table.rowCount()) if self._is_pilot(r)
        }
        # Rows whose X/Y text was not edited keep their exact position.
        exact = {}
        for r in range(self.table.rowCount()):
            item_x, item_y = self.table.item(r, 1), self.table.item(r, 2)
            if item_x and item_y and item_x.data(_EXACT_ROLE):
                exact[(item_x.text(), item_y.text())] = item_x.data(_EXACT_ROLE)
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for r, row in enumerate(rows):
            name, x_txt, y_txt = (list(row) + ["", "", ""])[:3]
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(name or f"BHE-{r + 1}"))
            if (x_txt, y_txt) in exact:
                self._set_row_position(r, *exact[(x_txt, y_txt)])
            else:
                self.table.setItem(r, 1, QTableWidgetItem(x_txt))
                self.table.setItem(r, 2, QTableWidgetItem(y_txt))
            self._set_pilot(r, name in pilots)
        self.table.blockSignals(False)
        self.update_maps()

    def _table_bhes(self):
        """BHEs in the table as ``{name, lat, lon, row, pilot}`` dicts.

        Rows without a valid X/Y are skipped.
        """
        bhes = []
        for row in range(self.table.rowCount()):
            item_name = self.table.item(row, 0)
            try:
                lat, lon = self._row_latlon(row)
            except ValueError:
                continue
            name = item_name.text() if item_name else f"BHE-{row + 1}"
            bhes.append(
                {"name": name, "lat": lat, "lon": lon, "row": row, "pilot": self._is_pilot(row)}
            )
        return bhes

    # ==========================================
    # MAP RENDERING
    # ==========================================
    def _own_points(self):
        """``[[lat, lon], ...]`` of this system as the page holds it: the outer-ring vertices
        of every area part and the BHE table rows (``geo.config_points``)."""
        rows = [[b["name"], b["lat"], b["lon"]] for b in self._table_bhes()]
        return geo.config_points({"area_polygons": self.area_parts, "table_data": rows})

    def _context_pin(self):
        """The project location ``[lat, lon]``: the map context's pin (None when the project
        has none or it is not a valid latitude / longitude), else the configured project
        location."""
        if self._map_context is not None:
            pin = self._map_context.get("pin")
        else:
            pin = settings.project_ref_latlon()
        try:
            lat, lon = float(pin[0]), float(pin[1])
        except (TypeError, ValueError, IndexError, KeyError):
            return None
        if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90 or abs(lon) > 180:
            return None
        return [lat, lon]

    def _start_view(self) -> dict:
        """Where the map opens (``geo.map_start_view``): this system's area and BHEs,
        fitted; else the project location (other systems within ``geo.NEAR_KM`` fitted in);
        else, or when the location is more than ``geo.FAR_KM`` from them, the other BHE
        systems; else the configured project location."""
        return geo.map_start_view(self._own_points(), self._context_pin(), self._map_context)

    def _far_pin_notice(self, view):
        """The map notice ``(text, warning)`` for a project location more than
        ``geo.FAR_KM`` from this system (own geometry) or from the other systems (the map
        opens at them); None otherwise."""
        km = (view or {}).get("pin_km")
        if km is None or km <= geo.FAR_KM:
            return None
        shown = f"{km:.0f}"
        if view.get("source") == "own":
            text = self.tr("The project location is %1 km from this BHE system. Set it in the project details.")
        elif view.get("source") == "others":
            text = self.tr("The project location is %1 km from the other BHE systems: the map opens at their areas. Set the location in the project details.")
        else:
            return None
        return text.replace("%1", shown), True

    def _page_context(self):
        """The map context for the page (``C.context``): the project location
        (:meth:`_context_pin`) and the other systems, each with its BHEs apart from its
        area vertices (``bhes``)."""

        def key(point):
            try:
                return round(float(point[0]), 9), round(float(point[1]), 9)
            except (TypeError, ValueError, IndexError, KeyError):
                return None

        systems = []
        for system in (self._map_context or {}).get("systems") or []:
            if not isinstance(system, dict):
                continue
            parts = system.get("parts") or []
            vertices = {key(p) for part in parts for ring in part or [] for p in ring or []}
            bhes = []
            for point in system.get("points") or []:
                k = key(point)
                if k is not None and k not in vertices:
                    bhes.append([k[0], k[1]])
            systems.append({**system, "parts": parts, "bhes": bhes})
        return {"pin": self._context_pin(), "systems": systems}

    def get_center_coords(self):
        """Return the latitude and longitude the map opens at (:meth:`_start_view`)."""
        lat, lon = self._start_view()["centre"]
        return lat, lon

    def update_maps(self, item=None):
        """Redraw the map around the current boreholes and polygon."""
        self._refit_table()
        self._update_sensor_summary()
        # the saved start layout against the current table, area, d_min and groundwater; a
        # change here that makes it outdated is said once on the map
        before = (self._start_status_now or {}).get("state")
        self._start_status_now = self._start_status()
        if (
            before == "fresh"
            and self._start_warns(self._start_status_now)
            and self._map_notice is None
        ):
            self._map_notice = (self._start_outdated_text(self._start_status_now), True)
        self._update_start_summary()
        self._update_edge_hint()
        self._mark_distance_rows()
        if self._map_view:
            (center_lat, center_lon), zoom = self._map_view
            self.render_2d_map(center_lat, center_lon, zoom)
            return
        # no view yet (or a new layout): this system, else the project location, else the
        # other systems (_start_view)
        view = self._start_view()
        (center_lat, center_lon), zoom = view["centre"], view["zoom"] or 18
        self.render_2d_map(center_lat, center_lon, zoom, bounds=view["bounds"])

    def render_2d_map(self, center_lat, center_lon, zoom=18, bounds=None):
        """Draw the map view for the given centre; with ``bounds``
        (``[[south, west], [north, east]]``) the map opens fitted to them.  The map's
        libraries come from the app (offline too: :mod:`gui.core.web_assets`).  The page's
        layer box ticks the OpenStreetMap background (``C.basemap``) and the metric grid
        (``C.grid``).  Directions go to the page as azimuths (0° = north, clockwise; batch P1,
        PE-08)."""
        web_assets.use_local_folium_assets()
        m = folium.Map(
            location=[center_lat, center_lon],
            zoom_start=zoom,
            control_scale=True,
            tiles=None,
            max_zoom=22,
        )
        tiles = folium.TileLayer("OpenStreetMap", max_zoom=22, max_native_zoom=19)
        tiles.add_to(m)
        if bounds:
            m.fit_bounds(bounds, padding=(40, 40), max_zoom=19)
        map_name = m.get_name()

        # Area, BHE markers, grid background and both editors run in the page (_MAP_JS).
        ref_lon, ref_lat = geo.metres_to_lonlat([[0.0, 0.0]])[0]
        gw_on, _stored_deg = self._groundwater()
        # where the water flows to (reversed for a negative velocity): the arrow, the sensors
        _on, flow_deg = self._flow_shown()
        centre, apexes = geo.filled_centroids(self.area_parts)
        saved = sensor_status(self._sensor_config())
        notice, self._map_notice = self._map_notice, None
        bhes = self._table_bhes()
        start = self._start_layout or {}
        n_pilots = sum(1 for b in bhes if b["pilot"])
        dmin_hint = self.tr("The BHE distance and the property distance are set on the left of this page; the optimization keeps them as well.")
        distances = self._distances_for_map()
        # azimuths for the page (the flow and the panels; the payloads come back as azimuths)
        flow_az = azimuth_of_math(flow_deg)
        config = {
            "mapName": map_name,
            "tileName": tiles.get_name(),
            # the one number parser of the GUI (gui.core.numbers), for the panels' fields
            "numberRegex": JS_NUMBER_REGEX,
            "ref": [float(ref_lat), float(ref_lon)],
            "area": self.area_parts,
            "bhes": bhes,
            "template": self._template,
            "basemap": self._show_basemap,
            "grid": self._show_grid,
            # the area in the system's colour (the "area" shade of its palette colour)
            "areaFill": self._system_color().area,
            "lang": normalize_language(settings.get("language")),
            "sensors": (self._sensors or {}).get("points") or [],
            # the sensor panel starts with the saved settings and the current groundwater
            "sensorSet": {
                "spacing": saved["spacing"] if saved else SENSOR_SPACING,
                "spread": saved["spread_deg"] if saved else SENSOR_SPREAD,
                "groundwater": gw_on,
                "direction": flow_az,
                "shared": self._subsurface_gw is not None,
            },
            "flow": {"on": gw_on, "deg": flow_az, "centre": centre, "apexes": apexes},
            "notice": {"text": notice[0], "warn": notice[1]} if notice else None,
            # the saved start layout's regions (grey while outdated) and the switch's state
            "cells": {
                "polys": self._start_cells(),
                "stale": (self._start_status_now or {}).get("state") == "outdated",
                "show": self._show_cells,
            },
            # the start-layout panel starts with the saved mode, the table's count, the
            # min. distance and groundwater the run has
            "startSet": {
                "mode": start.get("mode") if start.get("mode") in ("table", "cells") else "random",
                "n": max(len(bhes), n_pilots)
                or int(_nonnegative(start.get("n")) or 0)
                or self._saved_count
                or 9,
                "nTable": len(bhes),
                "nPilots": n_pilots,
                "groundwater": gw_on,
                # the flow as it runs: a negative stored velocity turned by 180° (the same
                # flow; the panel takes 0 or more)
                "velocity": abs(self._groundwater_velocity()),
                "direction": flow_az,
                "shared": self._subsurface_gw is not None,
            },
            # d_min and the distance to the property boundary (Borehole field) and the band
            # closer than that, shaded (OG.setDistances updates them)
            "dist": distances["dist"],
            "near": distances["near"],
            # the project location and the other BHE systems, drawn for orientation
            "context": self._page_context(),
            "text": {
                "drawPolygon": self.tr("Draw polygon"),
                "drawRect": self.tr("Draw rectangle"),
                "drawCircle": self.tr("Draw circle"),
                "editShapes": self.tr("Edit corners"),
                "moveShapes": self.tr("Move shapes"),
                "cutShapes": self.tr("Cut out"),
                "delShapes": self.tr("Delete shape"),
                "hintArea": self.tr("Choose a tool. Overlapping shapes are merged when you save."),
                "hintPolygon": self.tr(
                    "Click to set corners. Click the first corner to close the shape."
                ),
                "hintRect": self.tr("Click two opposite corners."),
                "hintCircle": self.tr("Click the centre, then click to set the radius."),
                "hintEdit": self.tr(
                    "Drag a corner to move it, drag a middle point to add a corner, "
                    "right-click a corner to remove it."
                ),
                "hintMoveShapes": self.tr("Drag a shape to move it."),
                "hintCut": self.tr("Draw a polygon to cut it out of the area."),
                "hintDelShapes": self.tr("Click a shape to delete it."),
                "shapeCount": self.tr("%1 shape(s)"),
                # the layer box's ticks (OpenStreetMap, the metric grid; "regions" below)
                "basemap": self.tr("Map"),
                "grid": self.tr("Grid"),
                "overlapRefused": self.tr("A BHE cannot be placed on %1 (%2 m apart; the borehole diameter is %3 m)."),
                "overlapCount": self.tr("%1 BHEs overlap: move or delete one"),
                "tplOverlap": self.tr("BHEs of this layout overlap (closer than the borehole diameter, %1 m): increase the spacing."),
                "move": self.tr("Select / move"),
                "add": self.tr("Add BHE"),
                "del": self.tr("Delete BHE"),
                "done": self.tr("Finish editing"),
                "hintMove": self.tr("Drag a BHE to move it. Click a BHE to select it."),
                "hintAdd": self.tr("Click on the map to place a new BHE."),
                "pilot": self.tr("Pilot borehole"),
                "hintPilot": self.tr("Click a BHE to mark or unmark it as a pilot borehole."),
                "pilotCount": self.tr("%1 pilot borehole(s)"),
                "outside": self.tr("Outside the available area"),
                "outsideOne": self.tr("%1 is outside the available area"),
                "outsideCount": self.tr("%1 BHE(s) outside the available area"),
                "nearOne": self.tr("Closer than %1 m to the property boundary"),
                "nearCount": self.tr("%1 BHE(s) closer than %2 m to the property boundary"),
                "closeOne": self.tr("Closer than %1 m to %2 (%3 m)"),
                "closeCount": self.tr("%1 BHE pair(s) closer than %2 m (smallest distance %3 m)"),
                "info": self.tr("Information"),
                "pinTitle": self.tr("Project location"),
                "distLine": self.tr("BHE distance %1 m, property distance %2"),
                "distHalf": self.tr("%1 m (half the BHE distance)"),
                "tplTitle": self.tr("BHE layout template"),
                "tpl_single": self.tr("Single"),
                "tpl_line": self.tr("Line"),
                "tpl_rect": self.tr("Rectangle"),
                "tpl_box": self.tr("Open rectangle"),
                "tpl_l": self.tr("L-shape"),
                "tpl_u": self.tr("U-shape"),
                "tpl_stagger": self.tr("Staggered"),
                "tpl_circle": self.tr("Circle"),
                "fNx": self.tr("Columns"),
                "fNy": self.tr("Rows"),
                "fN": self.tr("Number of BHEs"),
                "fBx": self.tr("Spacing X [m]"),
                "fBy": self.tr("Spacing Y [m]"),
                "fSpacing": self.tr("Spacing [m]"),
                "fT": self.tr("Frame width (rows)"),
                "fD": self.tr("Diameter [m]"),
                "fLast": self.tr("Full offset rows"),
                "fCentre": self.tr("BHE in the centre"),
                "fRot": self.tr("Rotation [°]"),
                "fClip": self.tr("Only BHEs inside the available area"),
                "tplCentreArea": self.tr("Centre on the area"),
                "tplCentreView": self.tr("Centre in the view"),
                "hintTpl": self.tr("Drag a BHE to move the whole layout."),
                "tplCount": self.tr("%1 BHE(s), field %2 m × %3 m"),
                "tplClipped": self.tr("%1 BHE(s) outside the area are left out"),
                "tpl_max": self.tr("Maximum in area"),
                "fKeep": self.tr("Keep pilot boreholes"),
                "maxCalc": self.tr("Calculate"),
                "maxBusy": self.tr("Calculating…"),
                "maxHint": self.tr("Places as many BHEs as fit into the available area."),
                "maxNoArea": self.tr("Draw or import the available area first."),
                "maxCount": self.tr("%1 BHEs with at least %2 m distance"),
                "maxMarginInfo": self.tr("At least %1 m from the property boundary"),
                "maxPilotsInfo": self.tr("Includes %1 pilot borehole(s)"),
                "maxStale": self.tr("Values changed: press Calculate"),
                "maxFirst": self.tr("Press Calculate first."),
                "maxBadInput": self.tr("Check the highlighted values."),
                "sensorTitle": self.tr("Sensor locations"),
                "fGroundwater": self.tr("Consider groundwater flow"),
                "fFlowDir": self.tr("Flow direction [° (azimuth)]"),
                "fSpread": self.tr("Spread ± [°]"),
                "flowConvention": self.tr(
                    "Azimuth of the direction the water flows to: 0° = north, 90° = east. "
                    "With groundwater flow only the boundary downstream, within the spread "
                    "around the flow direction, gets sensors."
                ),
                "flowShared": self.tr("Groundwater flow and direction come from the Subsurface window; a change here is saved there for all BHE systems. Only the direction matters here; the flow velocity is set in the Subsurface window."),
                "flowLocal": self.tr(
                    "No subsurface data saved yet: the direction is used for the sensor "
                    "locations only. Set the groundwater flow and its velocity in the "
                    "Subsurface window."
                ),
                "preview": self.tr("Preview"),
                "save": self.tr("Save"),
                "cancel": self.tr("Cancel"),
                "hintSensorSet": self.tr("Set the values and press Preview."),
                "sensorCount": self.tr("%1 sensor location(s)"),
                "sensorNoCone": self.tr(
                    "The flow cone meets no boundary: sensors all along the boundary."
                ),
                "sensorStale": self.tr("Values changed: press Preview"),
                "addSensor": self.tr("Add sensor"),
                "delSensor": self.tr("Delete sensor"),
                "hintSensorMove": self.tr(
                    "Drag a sensor along the boundary. Click a sensor to select it."
                ),
                "hintSensorAdd": self.tr("Click near the boundary to add a sensor."),
                "regions": self.tr("Regions"),
                "regionsTip": self.tr("The regions of the initial layout: the optimization moves each BHE inside its own region."),
                "regionsStale": self.tr("The initial layout is outdated: the optimization does not use these regions."),
                "slTitle": self.tr("Initial layout for optimization"),
                "slMode_random": self.tr("Random start + CVT"),
                "slMode_table": self.tr("Table positions as the CVT start"),
                "slMode_cells": self.tr("Keep the table positions (regions only)"),
                "slHint_random": self.tr(
                    "A random start in the available area, moved to a flow-biased "
                    "centroidal Voronoi layout (CVT). Pilot boreholes stay where they are."
                ),
                "slHint_table": self.tr(
                    "The BHE table's positions start the CVT; their number is the table's. "
                    "Pilot boreholes stay where they are."
                ),
                "slHint_cells": self.tr(
                    "The BHE table's positions stay; only their regions (Voronoi cells in "
                    "each convex part of the area) are calculated."
                ),
                "fSlN": self.tr("Number of BHEs"),
                "slDminHint": dmin_hint,
                "fSlVelocity": self.tr("Flow velocity [m/s]"),
                "slFlowHint": self.tr(
                    "Azimuth of the direction the water flows to: 0° = north, 90° = east. "
                    "The flow biases the layout along its direction; any velocity above 0 "
                    "counts, its value does not change the layout."
                ),
                "velNegative": self.tr(
                    "The velocity must be 0 or positive. For flow in the opposite direction, "
                    "add 180° to the direction."
                ),
                "slFlowShared": self.tr("Groundwater flow, velocity and direction come from the Subsurface window; a change here is saved there for all BHE systems with this page. The velocity is the heat-transport velocity v; the Subsurface window converts a Darcy velocity."),
                "slFlowLocal": self.tr("No subsurface data saved yet: the optimization has no groundwater flow. Set it in the Subsurface window; a flow set here only shapes this initial layout (it is then outdated)."),
                "slHint": self.tr("Set the values and press Calculate."),
                "slBusy": self.tr("Calculating… (the CVT can take a minute)"),
                "slCount": self.tr("%1 BHEs"),
                "slNoTable": self.tr("The BHE table has no positions."),
            },
        }
        config_js = json.dumps(config).replace("</", "<\\/")
        _GeomanAssets().add_to(m)
        m.get_root().header.add_child(folium.Element(_MAP_CSS))
        m.get_root().header.add_child(folium.Element(f"<script>{_qwebchannel_js()}</script>"))
        m.get_root().script.add_child(
            folium.Element(f"setTimeout(function () {{\nvar C = {config_js};\n{_MAP_JS}\n}}, 0);")
        )

        if self.current_map_path_2d and os.path.exists(self.current_map_path_2d):
            try:
                os.remove(self.current_map_path_2d)
            except Exception:
                pass

        with tempfile.NamedTemporaryFile(
            delete=False, suffix="_2d.html", mode="w", encoding="utf-8"
        ) as temp_file:
            self.current_map_path_2d = temp_file.name
            m.save(self.current_map_path_2d)

        with open(self.current_map_path_2d, "r", encoding="utf-8") as f:
            html_data = f.read()
        self.map_view_2d.setHtml(html_data, QUrl.fromLocalFile(self.current_map_path_2d))
