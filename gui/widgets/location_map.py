# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The map of the Project location window: OpenStreetMap with one draggable pin.

A small folium page (Leaflet and the OpenStreetMap tile layer, as the System
configuration's map) in a ``QWebEngineView``.  A click on the map or a drag of the pin
moves the pin; the page reports it through a ``QWebChannel`` (``pinMoved``).  The other
BHE systems of the project (a map context, ``ProjectWindow.map_context``) are drawn
dashed in their colours with their BHEs as grey dots, not editable.

The view uses the map profile (:func:`gui.core.web_profile.use_map_profile`: a disk cache
keeps the tiles seen in the last days) and the page loads Leaflet from disk
(:func:`gui.core.web_assets.use_local_folium_assets`), so the map, the pin and the
systems work without internet; only the background tiles need it.  The page counts the
tiles that loaded and failed: ``tilesMissing(True)`` says that tiles failed and none
loaded (no background map), ``tilesMissing(False)`` that they came after all.
``ready(False)`` says that the page could not be loaded at all; the window then offers
the typed coordinates only.  Calls of :meth:`LocationMap.set_pin` and
:meth:`LocationMap.fit` before the page is ready are kept and run when it is.

:meth:`LocationMap.show_location` gives the view's window its native window first
(:func:`gui.core.web_profile.ensure_native_window`, the fix of the T2 freeze): call it
before that window is shown.
"""

from __future__ import annotations

import json
import math
import os
import tempfile

import folium
from PySide6.QtCore import QFile, QIODevice, QObject, QTimer, QUrl, Signal, Slot
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineWidgets import QWebEngineView

from gui.core.web_assets import use_local_folium_assets
from gui.core.web_profile import ensure_native_window, use_map_profile

# how often and how long to wait after loadFinished for Leaflet and the page script
_READY_TRIES = 6
_READY_STEP_MS = 400
# how often the tile counters of the page are read, until the first tile loaded
_TILES_STEP_MS = 1500

_PAGE_JS = r"""
var map = window[C.mapName];
var bridge = null;
if (window.qt && qt.webChannelTransport && window.QWebChannel) {
    new QWebChannel(qt.webChannelTransport, function (ch) { bridge = ch.objects.pinBridge; });
}
var pin = L.marker(C.pin, { draggable: true, title: C.text.pin, autoPan: true }).addTo(map);
function report() {
    var p = pin.getLatLng();
    if (bridge) { bridge.pinMoved(p.lat, p.lng); }
}
pin.on("dragend", report);
map.on("click", function (e) { pin.setLatLng(e.latlng); report(); });
window.OGTiles = { loaded: 0, failed: 0 };
map.eachLayer(function (layer) {
    if (layer instanceof L.TileLayer) {
        layer.on("tileload", function () { window.OGTiles.loaded += 1; });
        layer.on("tileerror", function () { window.OGTiles.failed += 1; });
    }
});
var ctx = L.featureGroup().addTo(map);
(C.systems || []).forEach(function (s) {
    (s.parts || []).forEach(function (part) {
        L.polygon(part, { color: s.line, weight: 2, dashArray: "4 4", fillColor: s.fill,
                          fillOpacity: 0.25, interactive: false }).addTo(ctx);
    });
    (s.bhes || []).forEach(function (ll) {
        L.circleMarker(ll, { radius: 3, color: "#64748B", weight: 1, fillColor: "#94A3B8",
                             fillOpacity: 0.9, interactive: false }).addTo(ctx);
    });
});
function fit(s, w, n, e, maxZoom) {
    map.fitBounds([[s, w], [n, e]], { padding: [40, 40], maxZoom: maxZoom || 18 });
}
if (C.bounds) {
    fit(C.bounds[0][0], C.bounds[0][1], C.bounds[1][0], C.bounds[1][1], C.maxZoom);
}
window.OGPin = {
    set: function (lat, lon, zoom) {
        pin.setLatLng([lat, lon]);
        if (zoom) { map.setView([lat, lon], zoom); } else { map.panTo([lat, lon]); }
    },
    fit: fit,
    pin: function () { var p = pin.getLatLng(); return [p.lat, p.lng]; },
    zoom: function () { return map.getZoom(); }
};
"""

_QWEBCHANNEL_JS = {}  # "text": the file, read once


def qwebchannel_js() -> str:
    """Qt's ``qwebchannel.js`` (inlined into a page so it can talk to Python)."""
    if "text" not in _QWEBCHANNEL_JS:
        source = QFile(":/qtwebchannel/qwebchannel.js")
        text = ""
        if source.open(QIODevice.OpenModeFlag.ReadOnly):
            text = bytes(source.readAll()).decode("utf-8")
            source.close()
        _QWEBCHANNEL_JS["text"] = text
    return _QWEBCHANNEL_JS["text"]


def _key(point):
    """``(lat, lon)`` rounded to 9 decimals, or None for a point that is not one."""
    try:
        lat, lon = float(point[0]), float(point[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    return (round(lat, 9), round(lon, 9))


def page_systems(context) -> list:
    """The systems of a map context for the page: ``[{"parts", "line", "fill", "bhes"}]``
    (``bhes``: the system's points that are not vertices of its area)."""
    systems = []
    raw = context.get("systems") if isinstance(context, dict) else None
    for system in raw or []:
        if not isinstance(system, dict):
            continue
        parts = system.get("parts") or []
        vertices = {_key(p) for part in parts for ring in part or [] for p in ring or []}
        bhes = []
        for point in system.get("points") or []:
            key = _key(point)
            if key is not None and key not in vertices:
                bhes.append([key[0], key[1]])
        systems.append(
            {
                "parts": parts,
                "line": str(system.get("line") or "#475569"),
                "fill": str(system.get("fill") or "#CBD5E1"),
                "bhes": bhes,
            }
        )
    return systems


class _PinBridge(QObject):
    """Receives the pin position from the page (web channel object ``pinBridge``)."""

    moved = Signal(float, float)

    @Slot(float, float)
    def pinMoved(self, lat, lon):  # pylint: disable=invalid-name
        self.moved.emit(float(lat), float(lon))


class LocationMap(QWebEngineView):
    """OpenStreetMap with the project pin (see the module text)."""

    pinMoved = Signal(float, float)
    ready = Signal(bool)
    #: True: tiles failed and none loaded (no background map); False: tiles came after all
    tilesMissing = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        # the map profile first: it replaces the page and with it the page's settings
        use_map_profile(self)
        self._bridge = _PinBridge(self)
        self._bridge.moved.connect(self.pinMoved)
        self._channel = QWebChannel(self.page())
        self._channel.registerObject("pinBridge", self._bridge)
        self.page().setWebChannel(self._channel)
        self._path = None
        self._ready = None  # None: loading, True / False: the page answered
        self._queue: list = []
        self._tries = 0
        self._serial = 0  # the page a ready test belongs to (a newer page ends an older test)
        self._tiles_missing = False
        self._tiles_timer = QTimer(self)
        self._tiles_timer.setInterval(_TILES_STEP_MS)
        self._tiles_timer.timeout.connect(self._read_tiles)
        self.loadFinished.connect(self._on_load_finished)

    # -- page -------------------------------------------------------------------
    def is_ready(self):
        """True when the map works, False when it could not be loaded, None while loading."""
        return self._ready

    def page_html(self, lat, lon, *, zoom=16, bounds=None, context=None) -> str:
        """The folium page of :meth:`show_location` (HTML text; the libraries from disk)."""
        lat, lon = float(lat), float(lon)
        use_local_folium_assets()
        m = folium.Map(
            location=[lat, lon], zoom_start=int(zoom), tiles=None, control_scale=True, max_zoom=22
        )
        folium.TileLayer("OpenStreetMap", max_zoom=22, max_native_zoom=19).add_to(m)
        config = {
            "mapName": m.get_name(),
            "pin": [lat, lon],
            "zoom": int(zoom),
            "bounds": bounds,
            "maxZoom": 18,
            "systems": page_systems(context),
            "text": {"pin": self.tr("Project location")},
        }
        config_js = json.dumps(config).replace("</", "<\\/")
        m.get_root().header.add_child(folium.Element(f"<script>{qwebchannel_js()}</script>"))
        m.get_root().script.add_child(
            folium.Element(f"setTimeout(function () {{\nvar C = {config_js};\n{_PAGE_JS}\n}}, 0);")
        )
        return m.get_root().render()

    def show_location(self, lat, lon, *, zoom=16, bounds=None, context=None):
        """Build the page: the pin at ``lat`` / ``lon``, the map at ``zoom`` or fitted to
        ``bounds`` (``[[s, w], [n, e]]``, padding 40 px, at most zoom 18); ``context``: a map
        context whose systems are drawn as neighbours.  Call it before the view's window is
        shown: it gives that window its native window first (see the module text)."""
        ensure_native_window(self)
        html = self.page_html(lat, lon, zoom=zoom, bounds=bounds, context=context)
        self.cleanup()
        with tempfile.NamedTemporaryFile(
            delete=False, suffix="_location.html", mode="w", encoding="utf-8"
        ) as handle:
            handle.write(html)
            self._path = handle.name
        self._ready = None
        self._queue = []
        self._serial += 1
        self._set_tiles_missing(False)
        self.setHtml(html, QUrl.fromLocalFile(self._path))

    def cleanup(self) -> None:
        """Delete the page's temporary file and stop reading its tile counters (when the
        window closes)."""
        self._tiles_timer.stop()
        path, self._path = self._path, None
        if path and os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass

    def _on_load_finished(self, ok) -> None:
        if not ok:
            self._set_ready(False)
            return
        self._tries = 0
        self._probe(self._serial)

    def _probe(self, serial) -> None:
        if serial != self._serial or self._ready is not None:
            return
        self._tries += 1
        self.page().runJavaScript(
            "!!(window.L && window.OGPin)", 0, lambda ok: self._on_probe(serial, ok)
        )

    def _on_probe(self, serial, ok) -> None:
        if serial != self._serial or self._ready is not None:
            return
        if ok:
            self._set_ready(True)
        elif self._tries < _READY_TRIES:
            QTimer.singleShot(_READY_STEP_MS, lambda: self._probe(serial))
        else:
            self._set_ready(False)

    def _set_ready(self, ok: bool) -> None:
        self._ready = bool(ok)
        queue, self._queue = self._queue, []
        if ok:
            for script in queue:
                self.page().runJavaScript(script)
            self._tiles_timer.start()
        self.ready.emit(bool(ok))

    # -- tiles ----------------------------------------------------------------------
    def tiles_missing(self) -> bool:
        """True while tiles failed and none loaded (as last read from the page)."""
        return self._tiles_missing

    def _read_tiles(self) -> None:
        serial = self._serial
        # JSON text: PySide 6.10 hands JavaScript objects and arrays over as ""
        self.page().runJavaScript(
            "JSON.stringify(window.OGTiles || null)", 0, lambda text: self._on_tiles(serial, text)
        )

    def _on_tiles(self, serial, text) -> None:
        if serial != self._serial:
            return
        try:
            counts = json.loads(text) if isinstance(text, str) and text else None
            loaded, failed = int(counts["loaded"]), int(counts["failed"])
        except (ValueError, TypeError, KeyError):
            return
        if loaded > 0:
            self._tiles_timer.stop()
        self._set_tiles_missing(failed > 0 and loaded == 0)

    def _set_tiles_missing(self, missing: bool) -> None:
        if bool(missing) != self._tiles_missing:
            self._tiles_missing = bool(missing)
            self.tilesMissing.emit(self._tiles_missing)

    def _run(self, script: str) -> None:
        if self._ready:
            self.page().runJavaScript(script)
        elif self._ready is None:
            self._queue.append(script)

    # -- pin and view -------------------------------------------------------------
    def set_pin(self, lat, lon, zoom=None) -> None:
        """Move the pin to ``lat`` / ``lon``; the map pans there (to ``zoom`` when given)."""
        zoom_js = "null" if zoom is None else str(int(zoom))
        self._run(f"OGPin.set({float(lat)!r}, {float(lon)!r}, {zoom_js}); 0")

    def fit(self, bounds, max_zoom=18) -> None:
        """Fit the map to ``bounds`` (``[[s, w], [n, e]]``), at most ``max_zoom``."""
        if not bounds:
            return
        (south, west), (north, east) = bounds
        values = ", ".join(repr(float(v)) for v in (south, west, north, east))
        self._run(f"OGPin.fit({values}, {int(max_zoom)}); 0")


__all__ = ["LocationMap", "page_systems", "qwebchannel_js"]
