# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Project location window: search a place, set the pin on the map, or type the
latitude and longitude.

Opened by "Choose on map…" of New project / Project details
(:class:`gui.dialogs.new_project_dialog.NewProjectDialog`).  A normal, resizable window
over the card: a search field (:mod:`gui.core.geocoder`, sent only on Enter or Search), the
map with the pin (:class:`gui.widgets.location_map.LocationMap`) and the other BHE systems
of the project as context, the latitude and longitude fields (they follow the pin and move
it), the projected coordinates of the pin, a line when the BHE systems are far from the
pin, and "To the BHE systems".  "Use this location" gives :attr:`LocationDialog.result_latlon`
(rounded to 6 decimals, ~0.1 m); the project keeps it as ``meta.lat`` / ``meta.lon``.

Without internet (batch T3): the map, the pin and the systems still work (the libraries
come from disk); the background tiles show where they were seen in the last days, else a
line under the map says that they are missing (:attr:`LocationDialog.lbl_tiles`).  While
typing, suggestions come from the offline list of towns and postal codes of Germany,
Austria and Switzerland (:mod:`gui.core.places`, no network request); when the search
service cannot be reached, the search uses that list as well (status "From the offline
list").  The typed coordinates always work.
"""

from __future__ import annotations

import math

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QModelIndex,
    QPoint,
    QSize,
    QStringListModel,
    Qt,
    QTimer,
)
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (
    QCompleter,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from gui.core import crs, geo, places, settings
from gui.core.geocoder import Geocoder
from gui.core.ui_utils import fit_to_screen
from gui.dialogs.new_project_dialog import DegreeValidator, parse_degrees
from gui.style import C, apply_style
from gui.widgets.controls import form_input
from gui.widgets.icons import icon
from gui.widgets.info_tip import InfoTip
from gui.widgets.location_map import LocationMap

_SIZE = (980, 720)
_MIN_SIZE = (640, 520)
#: zoom of a found place without a bounding box, and of the window without context nearby
_PLACE_ZOOM = 17
_START_ZOOM = 16
#: the suggestions follow the typing after this pause [ms]
_SUGGEST_DELAY_MS = 150
#: while the offline list loads: how often to try again [ms] and for how long at most [s]
_LIST_RETRY_MS = 200
_FALLBACK_POLL_MS = 100
_LIST_WAIT_S = 3.0
_SUGGESTIONS = 8

# rules of this window only (the card objects come from new_project.qss)
_LOCAL_CSS = f"""
QDialog#locationDialog {{ background: {C['surface']}; }}
QWidget#dialogFooter {{ border-bottom-left-radius: 0; border-bottom-right-radius: 0; }}
QLabel#locationMapMissing {{
    background: {C['canvas']};
    color: {C['muted']};
    border: 1px dashed {C['line-hover']};
    border-radius: 8px;
    padding: 24px;
}}
"""


class LocationDialog(QDialog):
    """The Project location window (see the module text)."""

    def __init__(self, parent, lat, lon, *, search_text="", context=None):
        super().__init__(parent)
        self.setObjectName("locationDialog")
        self.setModal(True)
        self.setSizeGripEnabled(True)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        apply_style(self, "new_project.qss")
        self.setStyleSheet(self.styleSheet() + _LOCAL_CSS)

        #: ``(lat, lon)`` chosen with "Use this location", None otherwise
        self.result_latlon = None
        self._context = context if isinstance(context, dict) else None
        self._systems = geo.context_points(self._context)
        ref_lat, ref_lon = settings.project_ref_latlon()
        start_lat = parse_degrees(lat, 90.0)
        start_lon = parse_degrees(lon, 180.0)
        self._lat = ref_lat if start_lat is None else start_lat
        self._lon = ref_lon if start_lon is None else start_lon
        self._status = ("", None)  # (code, argument): the status line, see _status_text
        self._far_km = None
        self._menu = None
        self._query = ""
        #: the query the offline list found no town for (appended to a failure status)
        self._no_town = None
        #: the towns of the last suggestion list (their labels are the completer's rows)
        self._suggestions = []
        self._suggest_waited = 0.0
        #: a failed search waiting for the offline list ({code, argument, query, waited})
        self._pending_fallback = None
        # the offline list loads in the background (about 0.6 s)
        places.preload()

        self._geocoder = Geocoder(self)
        self._geocoder.found.connect(self._on_found)
        self._geocoder.failed.connect(self._on_failed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_body(str(search_text or "")), 1)
        outer.addWidget(self._build_footer())

        self.resize(*_SIZE)
        fit_to_screen(self, min_w=_MIN_SIZE[0], min_h=_MIN_SIZE[1], over=parent)
        self._show_fields()
        self.retranslateUi()
        self._open_map()

    # -- layout -------------------------------------------------------------------
    def _build_body(self, search_text: str) -> QWidget:
        body = QWidget()
        body.setObjectName("dialogBody")
        layout = QVBoxLayout(body)
        layout.setContentsMargins(20, 14, 20, 10)
        layout.setSpacing(10)

        search_row = QHBoxLayout()
        search_row.setSpacing(10)
        self.inp_search = form_input("")
        self.inp_search.setText(search_text)
        self.inp_search.installEventFilter(self)
        # suggestions from the offline list while typing (no network request)
        self.completer = QCompleter(QStringListModel(self), self)
        self.completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setMaxVisibleItems(_SUGGESTIONS)
        self.completer.activated[str].connect(self._on_suggestion)
        # not setCompleter: the list changes only when the suggestions are ready
        self.completer.setWidget(self.inp_search)
        self.completer.popup().installEventFilter(self)
        self._suggest_timer = QTimer(self)
        self._suggest_timer.setSingleShot(True)
        self._suggest_timer.timeout.connect(self._suggest)
        self._fallback_timer = QTimer(self)
        self._fallback_timer.setInterval(_FALLBACK_POLL_MS)
        self._fallback_timer.timeout.connect(self._poll_fallback)
        self.inp_search.textEdited.connect(self._on_search_edited)
        self.btn_search = QPushButton()
        self.btn_search.setObjectName("dialogCancel")
        self.btn_search.setIcon(icon("search", C["brand"], 16))
        self.btn_search.setIconSize(QSize(16, 16))
        self.btn_search.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_search.setAutoDefault(False)
        self.btn_search.clicked.connect(self._search)
        search_row.addWidget(self.inp_search, 1)
        search_row.addWidget(self.btn_search)
        layout.addLayout(search_row)

        self.lbl_status = QLabel()
        self.lbl_status.setObjectName("sectionHint")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_status.hide()
        layout.addWidget(self.lbl_status)

        self.map = LocationMap()
        self.map.setMinimumHeight(240)
        self.map.pinMoved.connect(self._on_pin_moved)
        self.map.ready.connect(self._on_map_ready)
        self.lbl_map_missing = QLabel()
        self.lbl_map_missing.setObjectName("locationMapMissing")
        self.lbl_map_missing.setWordWrap(True)
        self.lbl_map_missing.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.map_stack = QStackedWidget()
        self.map_stack.addWidget(self.map)
        self.map_stack.addWidget(self.lbl_map_missing)
        layout.addWidget(self.map_stack, 1)
        # a line under the map while no background tile could be loaded (offline)
        self.lbl_tiles = QLabel()
        self.lbl_tiles.setObjectName("sectionHint")
        self.lbl_tiles.setWordWrap(True)
        self.lbl_tiles.setStyleSheet(f"color: {C['muted']}; background: transparent;")
        self.lbl_tiles.hide()
        self.map.tilesMissing.connect(self.lbl_tiles.setVisible)
        layout.addWidget(self.lbl_tiles)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self.cap_lat = QLabel()
        self.cap_lat.setObjectName("fieldLabel")
        self.cap_lon = QLabel()
        self.cap_lon.setObjectName("fieldLabel")
        self.inp_lat = form_input("")
        self.inp_lon = form_input("")
        for edit, limit in ((self.inp_lat, 90.0), (self.inp_lon, 180.0)):
            edit.setValidator(DegreeValidator(limit, self))
            edit.setFixedWidth(170)
            edit.editingFinished.connect(self._on_coords_edited)
            edit.installEventFilter(self)
        self.lbl_far = QLabel()
        self.lbl_far.setObjectName("sectionHint")
        self.lbl_far.setWordWrap(True)
        self.lbl_far.setStyleSheet(f"color: {C['warn-text']}; background: transparent;")
        self.lbl_far.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.lbl_far.hide()
        self.btn_systems = QPushButton()
        self.btn_systems.setObjectName("dialogCancel")
        self.btn_systems.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_systems.setAutoDefault(False)
        self.btn_systems.clicked.connect(self._to_systems)
        self.btn_systems.setVisible(bool(self._systems))
        self.info_tip = InfoTip(lambda: QCoreApplication.translate("LocationDialog", "Search for a place, a postal code or an address (Enter or Search), or pick a suggestion while you type; then click on the map or drag the pin to the exact spot. Latitude and longitude follow the pin; you can also type them. The maps of the BHE systems open here, and the X / Y coordinates of the System configuration are measured from here; moving the pin does not move any area or BHE. Search: Nominatim (online). Suggestions and the search without internet: offline list of the towns and postal codes of Germany, Austria and Switzerland (GeoNames, CC BY 4.0). Map data © OpenStreetMap contributors."))
        self.lbl_xy = QLabel()
        self.lbl_xy.setObjectName("sectionHint")
        self.lbl_xy.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        grid.addWidget(self.cap_lat, 0, 0)
        grid.addWidget(self.cap_lon, 0, 1)
        grid.addWidget(self.inp_lat, 1, 0)
        grid.addWidget(self.inp_lon, 1, 1)
        grid.addWidget(self.lbl_far, 1, 2)
        grid.addWidget(self.btn_systems, 1, 3)
        grid.addWidget(self.info_tip, 1, 4, Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(self.lbl_xy, 2, 0, 1, 5)
        grid.setColumnStretch(2, 1)
        layout.addLayout(grid)
        return body

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        footer.setObjectName("dialogFooter")
        footer.setFixedHeight(64)
        row = QHBoxLayout(footer)
        row.setContentsMargins(20, 0, 20, 0)
        row.setSpacing(10)
        self.btn_cancel = QPushButton()
        self.btn_cancel.setObjectName("dialogCancel")
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.setAutoDefault(False)
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_use = QPushButton()
        self.btn_use.setObjectName("dialogPrimary")
        self.btn_use.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_use.setIcon(icon("pin", "#FFFFFF", 16))
        self.btn_use.setIconSize(QSize(16, 16))
        self.btn_use.setDefault(True)
        self.btn_use.clicked.connect(self._use)
        row.addWidget(self.btn_cancel)
        row.addStretch()
        row.addWidget(self.btn_use)
        return footer

    def retranslateUi(self):  # pylint: disable=invalid-name
        """Set the texts in the current language."""
        self.setWindowTitle(self.tr("OptiGeoS - Project location"))
        self.inp_search.setPlaceholderText(self.tr("Search for a place, postal code or address"))
        busy = self._geocoder.busy()
        self.btn_search.setText(self.tr("Searching…") if busy else self.tr("Search"))
        self.cap_lat.setText(self.tr("Latitude"))
        self.cap_lon.setText(self.tr("Longitude"))
        self.btn_systems.setText(self.tr("To the BHE systems"))
        self.btn_systems.setToolTip(self.tr("Puts the pin in the middle of the BHE systems' areas."))
        self.btn_cancel.setText(self.tr("Cancel"))
        self.btn_use.setText(self.tr("Use this location"))
        self.lbl_map_missing.setText(self.tr("The map could not be loaded. Type the latitude and longitude below."))
        self.lbl_tiles.setText(self.tr("No background map: the map tiles need an internet connection (tiles seen in the last days are kept). The pin, the BHE systems and the coordinates work without it."))
        self.info_tip.refresh()
        self._show_status()
        self._show_far()
        self._show_projected()

    # -- map ----------------------------------------------------------------------
    def _open_map(self) -> None:
        """Build the map page: the pin, fitted together with BHE systems within FAR_KM."""
        pin = [self._lat, self._lon]
        km = geo.distance_to_points_km(pin, self._systems)
        bounds = geo.bbox([pin] + self._systems) if km is not None and km <= geo.FAR_KM else None
        self.map.show_location(
            self._lat, self._lon, zoom=_START_ZOOM, bounds=bounds, context=self._context
        )

    def _on_map_ready(self, ok: bool) -> None:
        self.map_stack.setCurrentWidget(self.map if ok else self.lbl_map_missing)

    def _on_pin_moved(self, lat: float, lon: float) -> None:
        """The user clicked on the map or dragged the pin."""
        self._set_position(lat, lon)
        self._set_status("")

    # -- position -----------------------------------------------------------------
    def position(self) -> tuple:
        """The pin's ``(lat, lon)``."""
        return self._lat, self._lon

    def _set_position(self, lat, lon, *, move_pin=False, zoom=None) -> None:
        self._pending_fallback = None
        self._lat, self._lon = float(lat), float(lon)
        self._show_fields()
        self._show_far()
        self._show_projected()
        if move_pin:
            self.map.set_pin(self._lat, self._lon, zoom)

    def _show_fields(self) -> None:
        self.inp_lat.setText(f"{self._lat:.6f}")
        self.inp_lon.setText(f"{self._lon:.6f}")

    def _typed(self):
        """``(lat, lon)`` of the fields, or None when one is not a valid number."""
        lat = parse_degrees(self.inp_lat.text(), 90.0)
        lon = parse_degrees(self.inp_lon.text(), 180.0)
        return None if lat is None or lon is None else (lat, lon)

    def _on_coords_edited(self) -> None:
        """Typed coordinates: the pin moves there (the map pans, the zoom stays)."""
        typed = self._typed()
        if typed is None:
            return
        if (round(typed[0], 6), round(typed[1], 6)) == (round(self._lat, 6), round(self._lon, 6)):
            return
        self._set_position(*typed, move_pin=True)
        self._set_status("")

    def _show_far(self) -> None:
        """The line when the BHE systems' areas are more than FAR_KM from the pin."""
        km = geo.distance_to_points_km([self._lat, self._lon], self._systems)
        far = km is not None and km > geo.FAR_KM
        self._far_km = km if far else None
        if far:
            self.lbl_far.setText(self.tr("The BHE systems' areas are %1 km from this location.").replace("%1", f"{km:.0f}"))
        self.lbl_far.setVisible(far)

    def projected_text(self) -> str:
        """The pin in the projected CRS the export suggests for it (UTM zone 32N / 33N), or
        "" when it cannot be given there."""
        try:
            epsg = crs.suggested_epsg(self._lon)
            east, north = crs.from_lonlat([[self._lon, self._lat]], epsg)[0]
            name = crs.describe(epsg)
        except (ValueError, RuntimeError, TypeError):
            return ""
        if not (math.isfinite(east) and math.isfinite(north)):
            return ""
        text = self.tr("%1: E %2 m, N %3 m")
        return text.replace("%1", name).replace("%2", f"{east:.1f}").replace("%3", f"{north:.1f}")

    def _show_projected(self) -> None:
        text = self.projected_text()
        self.lbl_xy.setText(text)
        self.lbl_xy.setVisible(bool(text))

    def _to_systems(self) -> None:
        """Put the pin in the middle of the BHE systems' areas and show them."""
        box = geo.bbox(self._systems)
        if box is None:
            return
        (south, west), (north, east) = box
        self._set_position((south + north) / 2.0, (west + east) / 2.0, move_pin=True)
        self.map.fit(box, 18)
        self._set_status("")

    # -- search -------------------------------------------------------------------
    @staticmethod
    def _language() -> str:
        return settings.normalize_language(settings.get("language"))

    def _search(self) -> None:
        text = self.inp_search.text().strip()
        if not text or self._geocoder.busy():
            return
        self._suggest_timer.stop()
        self.completer.popup().hide()
        if self._geocoder.search(text, self._language()):
            self._query = text
            self._pending_fallback = None
            self._fallback_timer.stop()
            self._set_busy(True)

    # -- suggestions (offline list) ---------------------------------------------------
    def _on_search_edited(self, _text: str) -> None:
        self._suggest_waited = 0.0
        self._suggest_timer.start(_SUGGEST_DELAY_MS)

    def _suggest(self) -> None:
        """Offer the towns of the offline list that match the typed text (2 characters or
        more); while the list is still loading, try again (at most 3 s)."""
        text = self.inp_search.text().strip()
        model = self.completer.model()
        if len(text) < 2:
            self._suggestions = []
            model.setStringList([])
            self.completer.popup().hide()
            return
        if not places.ready():
            if places.available() and self._suggest_waited < _LIST_WAIT_S:
                self._suggest_waited += _LIST_RETRY_MS / 1000.0
                self._suggest_timer.start(_LIST_RETRY_MS)
            return
        self._suggestions = places.suggest(text, self._language(), _SUGGESTIONS)
        model.setStringList([town.name for town in self._suggestions])
        if self._suggestions:
            self.completer.complete()
            # no row chosen in advance: Enter still searches (the service first), the
            # arrow keys or a click take a suggestion
            self.completer.popup().setCurrentIndex(QModelIndex())
        else:
            self.completer.popup().hide()

    def _on_suggestion(self, label: str) -> None:
        """A suggestion was chosen: the pin goes there."""
        town = next((t for t in self._suggestions if t.name == label), None)
        if town is None:
            return
        self._suggest_timer.stop()
        self.completer.popup().hide()
        self.inp_search.setText(label)
        self._go_to(town, "local")

    def _set_busy(self, busy: bool) -> None:
        self.btn_search.setEnabled(not busy)
        self.btn_search.setText(self.tr("Searching…") if busy else self.tr("Search"))

    def _on_found(self, found: list) -> None:
        self._set_busy(False)
        if not found:
            self._set_status("none", self._query)
            return
        if len(found) == 1:
            self._go_to(found[0])
            return
        self._set_status("several", len(found))
        self._choose_place(found)

    def _choose_place(self, found: list, code: str = "found") -> None:
        """A menu of the found places under the search field; a chosen one gets the
        status ``code``."""
        if self._menu is not None:
            self._menu.close()
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        width = max(160, self.inp_search.width() - 24)
        metrics = QFontMetrics(menu.font())
        for place in found:
            action = menu.addAction(
                metrics.elidedText(place.name, Qt.TextElideMode.ElideRight, width)
            )
            action.setToolTip(place.name)
            action.triggered.connect(lambda _checked=False, p=place: self._go_to(p, code))
        self._menu = menu
        menu.popup(self.inp_search.mapToGlobal(QPoint(0, self.inp_search.height())))

    def _go_to(self, place, code: str = "found") -> None:
        """Pin to a found place; the map shows its extent (a town of the offline list: its
        zoom).  The status line says ``code`` with the place's name."""
        if place.bounds is not None:
            self._set_position(place.lat, place.lon, move_pin=True)
            south, west, north, east = place.bounds
            self.map.fit([[south, west], [north, east]], 18)
        else:
            zoom = getattr(place, "zoom", None) or _PLACE_ZOOM
            self._set_position(place.lat, place.lon, move_pin=True, zoom=zoom)
        self._set_status(code, place.name)

    def _on_failed(self, code: str) -> None:
        """The search service failed: the offline list answers instead (when it has the
        files; while it loads, the answer follows within 3 s)."""
        self._set_busy(False)
        argument = self._geocoder.error_text()
        self._set_status(code, argument)
        if not places.available():
            return
        self._pending_fallback = {"code": code, "argument": argument, "query": self._query,
                                  "waited": 0.0}
        if places.ready():
            self._poll_fallback()
        else:
            self._fallback_timer.start()

    def _poll_fallback(self) -> None:
        """Answer a failed search from the offline list once it is loaded; give up after
        3 s (the failure status stays)."""
        pending = self._pending_fallback
        if pending is None:
            self._fallback_timer.stop()
            return
        if not places.ready():
            pending["waited"] += _FALLBACK_POLL_MS / 1000.0
            if pending["waited"] >= _LIST_WAIT_S:
                self._pending_fallback = None
                self._fallback_timer.stop()
            return
        self._pending_fallback = None
        self._fallback_timer.stop()
        towns = places.search_address(pending["query"], self._language())
        if len(towns) == 1:
            self._go_to(towns[0], "fallback")
        elif towns:
            self._set_status("fallback_several", len(towns))
            self._choose_place(towns, "fallback")
        else:
            self._set_status(pending["code"], pending["argument"], no_town=pending["query"])

    # -- status line ----------------------------------------------------------------
    def _set_status(self, code: str, argument=None, *, no_town=None) -> None:
        self._status = (code, argument)
        self._no_town = no_town
        self._show_status()

    def _status_text(self) -> tuple:
        """``(text, warning)`` of the status line in the current language."""
        code, argument = self._status
        text, warning = self._code_text(code, argument)
        if text and self._no_town:
            text += " " + self.tr("The offline list has no town for “%1”.").replace("%1", str(self._no_town))
        return text, warning

    def _code_text(self, code: str, argument) -> tuple:
        if code == "found":
            return self.tr("Found: %1").replace("%1", str(argument)), False
        if code == "local":
            return self.tr("From the offline list: %1").replace("%1", str(argument)), False
        if code == "fallback":
            return self.tr("The search service is not available. From the offline list: %1").replace("%1", str(argument)), True
        if code == "fallback_several":
            return self.tr("The search service is not available. %1 places in the offline list: choose one.").replace("%1", str(argument)), True
        if code == "several":
            return self.tr("%1 places found: choose one.").replace("%1", str(argument)), False
        if code == "none":
            return self.tr("No place found for “%1”.").replace("%1", str(argument)), False
        if code == "offline":
            return self.tr("The search needs an internet connection. You can still click on the map or type the latitude and longitude."), True
        if code == "refused":
            return self.tr("The search service refused the request. Wait a moment and try again."), True
        if code == "timeout":
            return self.tr("The search service did not answer. Try again later."), True
        if code == "error":
            return self.tr("The search failed (%1). Try again later.").replace("%1", str(argument or "?")), True
        return "", False

    def status_text(self) -> str:
        """The status line as shown ("" when hidden)."""
        return self._status_text()[0]

    def _show_status(self) -> None:
        text, warning = self._status_text()
        colour = C["warn-text"] if warning else C["muted"]
        self.lbl_status.setStyleSheet(f"color: {colour}; background: transparent;")
        self.lbl_status.setText(text)
        self.lbl_status.setVisible(bool(text))

    # -- keys, result, closing ------------------------------------------------------
    def eventFilter(self, watched, event):  # pylint: disable=invalid-name
        """Enter in the search field searches, in a coordinate field moves the pin; it does
        not close the window (the default button stays for the other places).  With the
        suggestions open, Enter on a chosen suggestion takes it, otherwise it searches."""
        if event.type() == QEvent.Type.KeyPress and event.key() in (
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            if watched is self.completer.popup():
                if self.completer.popup().currentIndex().isValid():
                    return False  # the completer takes the suggestion
                self.completer.popup().hide()
                self._search()
                return True
            if watched is self.inp_search:
                self._search()
                return True
            if watched in (self.inp_lat, self.inp_lon):
                self._on_coords_edited()
                return True
        return super().eventFilter(watched, event)

    def _use(self) -> None:
        """Use this location: typed coordinates count, then the pin."""
        typed = self._typed()
        if typed is not None:
            self._lat, self._lon = typed
        self.result_latlon = (round(self._lat, 6), round(self._lon, 6))
        self.accept()

    def done(self, result):  # pylint: disable=invalid-name
        """Closing stops a running search and deletes the temporary map page."""
        self._geocoder.abort()
        self._suggest_timer.stop()
        self._fallback_timer.stop()
        self._pending_fallback = None
        self.completer.popup().hide()
        if self._menu is not None:
            self._menu.close()
        self.map.cleanup()
        super().done(result)


__all__ = ["LocationDialog"]
