# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Place search for the Project location window: Nominatim (OpenStreetMap) over QtNetwork.

The search runs asynchronously in the GUI thread (``QNetworkAccessManager``, the system
proxy as Qt uses it by default) and keeps the Nominatim usage policy: an identifying
User-Agent (:data:`USER_AGENT`), at most one request per second for the whole app
(:data:`MIN_INTERVAL_S`), a search only when the user asks for it (no search-as-you-type),
and a session cache of identical queries.  The service is a settings key
(``geocoder_url``, :func:`base_url`), so a Nominatim-compatible server can be used without
a new version of the program.

Privacy: a request carries only the typed query, ``format=jsonv2``, ``limit`` and
``accept-language`` (the app language) - no project data, no map position.

Errors are reported as one of four codes (``Geocoder.failed``): ``"offline"`` (no
connection to the service), ``"refused"`` (HTTP 403 / 429), ``"timeout"`` (no answer in
:data:`TIMEOUT_MS`) and ``"error"`` (anything else; :meth:`Geocoder.error_text` has Qt's
text).  The window says what each one means.
"""

from __future__ import annotations

import json
import math
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote, urlencode

from PySide6.QtCore import QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from gui.core import settings

GEOCODER_URL = "https://nominatim.openstreetmap.org/search"
#: the one User-Agent of the app's own network requests (also gui.core.basemap)
USER_AGENT = "OptiGeoS-BHE-Planning-Tool/1.0 (desktop application)"
MIN_INTERVAL_S = 1.1  # Nominatim: at most 1 request per second
TIMEOUT_MS = 10_000
MAX_RESULTS = 5
SAME_PLACE_M = 200.0  # results with the same name closer than this are one place

_CACHE_SIZE = 50
_EARTH_RADIUS_M = 6371008.8

# for the whole app: when the last request was sent (time.monotonic), and the answers of
# this session by (service, query, language)
_last_sent: Optional[float] = None
_cache: "OrderedDict[tuple, list]" = OrderedDict()

_NE = QNetworkReply.NetworkError
_OFFLINE = {
    _NE.HostNotFoundError,
    _NE.ConnectionRefusedError,
    _NE.TemporaryNetworkFailureError,
    _NE.NetworkSessionFailedError,
    _NE.UnknownNetworkError,
    _NE.ProxyConnectionRefusedError,
    _NE.ProxyConnectionClosedError,
    _NE.ProxyNotFoundError,
    _NE.ProxyTimeoutError,
    _NE.ProxyAuthenticationRequiredError,
    _NE.UnknownProxyError,
}
_TIMEOUT = {_NE.OperationCanceledError, _NE.TimeoutError}


@dataclass(frozen=True)
class Place:
    """One search result."""

    name: str  # display_name of the service
    lat: float
    lon: float
    bounds: Optional[tuple]  # (south, west, north, east) or None


def base_url() -> str:
    """The search service: the settings value ``geocoder_url``, else :data:`GEOCODER_URL`."""
    try:
        value = settings.get("geocoder_url", GEOCODER_URL)
    except Exception:  # pylint: disable=broad-exception-caught  # no settings store: default
        value = None
    value = str(value or "").strip()
    return value or GEOCODER_URL


def build_url(query: str, language: str, base: Optional[str] = None) -> QUrl:
    """The request URL: ``base`` (:func:`base_url` when None) with the items ``q``,
    ``format=jsonv2``, ``limit`` and ``accept-language`` (query items the configured
    service URL itself has are kept)."""
    url = QUrl(base or base_url())
    items = urlencode(
        (
            ("q", str(query or "").strip()),
            ("format", "jsonv2"),
            ("limit", str(MAX_RESULTS)),
            ("accept-language", str(language or "en")),
        ),
        quote_via=quote,
    )
    own = url.query(QUrl.ComponentFormattingOption.FullyEncoded)
    url.setQuery(f"{own}&{items}" if own else items, QUrl.ParsingMode.StrictMode)
    return url


def _metres(a: Place, b: Place) -> float:
    """Great-circle distance [m] between two places."""
    p1, p2 = math.radians(a.lat), math.radians(b.lat)
    dp, dl = p2 - p1, math.radians(b.lon - a.lon)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, h)))


def _bounds(box) -> Optional[tuple]:
    """Nominatim's ``boundingbox`` ``[south, north, west, east]`` (texts) as
    ``(south, west, north, east)`` floats, or None."""
    try:
        south, north, west, east = (float(v) for v in box)
    except (TypeError, ValueError):
        return None
    values = (south, west, north, east)
    if not all(math.isfinite(v) for v in values):
        return None
    return values


def parse_reply(data: bytes) -> list:
    """The places of a ``format=jsonv2`` answer, at most :data:`MAX_RESULTS`; results with
    the same name within :data:`SAME_PLACE_M` are one place (the first).  ValueError when
    the answer is not such a list."""
    text = bytes(data).decode("utf-8")
    items = json.loads(text)
    if not isinstance(items, list):
        raise ValueError("the answer is not a list of places")
    places: list = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            lat, lon = float(item.get("lat")), float(item.get("lon"))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90 or abs(lon) > 180:
            continue
        name = str(item.get("display_name") or item.get("name") or "").strip()
        if not name:
            name = f"{lat:.6f}, {lon:.6f}"
        place = Place(name, lat, lon, _bounds(item.get("boundingbox")))
        if any(p.name == place.name and _metres(p, place) <= SAME_PLACE_M for p in places):
            continue
        places.append(place)
        if len(places) >= MAX_RESULTS:
            break
    return places


def _remember(key: tuple, places: list) -> None:
    _cache[key] = list(places)
    _cache.move_to_end(key)
    while len(_cache) > _CACHE_SIZE:
        _cache.popitem(last=False)


class Geocoder(QObject):
    """One search at a time: :meth:`search`, then ``found`` or ``failed``."""

    found = Signal(list)  # list[Place], may be empty
    failed = Signal(str)  # "offline" | "refused" | "timeout" | "error"

    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self._manager = QNetworkAccessManager(self)
        self._reply: Optional[QNetworkReply] = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._send)
        self._pending: Optional[tuple] = None  # (key, url) waiting for the throttle or cache
        self._cached: Optional[list] = None
        self._error_text = ""
        #: the request last sent (for checks: its URL and User-Agent)
        self.last_request: Optional[QNetworkRequest] = None

    # -- state ------------------------------------------------------------------
    def busy(self) -> bool:
        """True while a search waits, runs or is about to answer from the cache."""
        return self._pending is not None or self._reply is not None

    def error_text(self) -> str:
        """Qt's text of the last failure ("" after a success)."""
        return self._error_text

    # -- search -----------------------------------------------------------------
    def search(self, query: str, language: str) -> bool:
        """Search ``query`` in ``language``; False (nothing done) for an empty query or
        while another search runs.  The answer comes as ``found`` or ``failed``."""
        text = str(query or "").strip()
        if not text or self.busy():
            return False
        base = base_url()
        key = (base, text.casefold(), str(language or ""))
        self._error_text = ""
        self._pending = (key, build_url(text, language, base))
        if key in _cache:
            self._cached = list(_cache[key])
            self._timer.start(0)
            return True
        self._cached = None
        wait = 0.0 if _last_sent is None else MIN_INTERVAL_S - (time.monotonic() - _last_sent)
        self._timer.start(max(0, int(math.ceil(wait * 1000.0))))
        return True

    def abort(self) -> None:
        """Stop a waiting or running search; neither ``found`` nor ``failed`` follows."""
        self._timer.stop()
        self._pending = None
        self._cached = None
        reply, self._reply = self._reply, None
        if reply is not None:
            reply.finished.disconnect(self._on_finished)
            reply.abort()
            reply.deleteLater()

    def _send(self) -> None:
        global _last_sent
        if self._pending is None:
            return
        if self._cached is not None:
            places, self._cached, self._pending = self._cached, None, None
            self.found.emit(places)
            return
        # another window may have sent a request meanwhile: keep the interval app-wide
        if _last_sent is not None:
            wait = MIN_INTERVAL_S - (time.monotonic() - _last_sent)
            if wait > 0:
                self._timer.start(int(math.ceil(wait * 1000.0)))
                return
        _key, url = self._pending
        request = QNetworkRequest(url)
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, USER_AGENT)
        request.setRawHeader(b"Accept", b"application/json")
        request.setTransferTimeout(TIMEOUT_MS)
        self.last_request = QNetworkRequest(request)
        _last_sent = time.monotonic()
        self._reply = self._manager.get(request)
        self._reply.finished.connect(self._on_finished)

    def _on_finished(self) -> None:
        reply, self._reply = self._reply, None
        pending, self._pending = self._pending, None
        if reply is None or pending is None:
            return
        key = pending[0]
        try:
            error = reply.error()
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            try:
                status = int(status) if status is not None else None
            except (TypeError, ValueError):
                status = None
            if status in (403, 429):
                self._error_text = f"HTTP {status}"
                self.failed.emit("refused")
                return
            if error != _NE.NoError:
                self._error_text = reply.errorString()
                if error in _OFFLINE:
                    self.failed.emit("offline")
                elif error in _TIMEOUT:
                    self.failed.emit("timeout")
                else:
                    self.failed.emit("error")
                return
            try:
                places = parse_reply(bytes(reply.readAll()))
            except ValueError as exc:  # also a reply that is not UTF-8
                self._error_text = str(exc)
                self.failed.emit("error")
                return
            _remember(key, places)
            self.found.emit(places)
        finally:
            reply.deleteLater()


__all__ = [
    "GEOCODER_URL",
    "USER_AGENT",
    "MIN_INTERVAL_S",
    "TIMEOUT_MS",
    "MAX_RESULTS",
    "SAME_PLACE_M",
    "Place",
    "base_url",
    "build_url",
    "parse_reply",
    "Geocoder",
]
