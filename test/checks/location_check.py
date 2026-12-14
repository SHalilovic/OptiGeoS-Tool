# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks of the project location (T2, T3): geo functions, place search, the Project
location window and New project / Project details (offscreen, about 35 s, no internet),
and the native runs of the T3 freeze fix and of the offline maps.

    python -B test/checks/location_check.py                                # offscreen
    python -B test/checks/location_check.py --native [--png DIR]           # real screen
    python -B test/checks/location_check.py --native --offline [--png DIR]

- ``gui.core.geo``: ``distance_km`` (Berlin - Garching against pyproj's geodesic),
  ``map_start_view`` (own / pin / others / default, the owner's Berlin pin with a Garching
  system), ``format_latlon``, ``config_points`` / ``context_points`` / ``bbox``; the
  distance checks of the System configuration: ``distance_tol``, ``close_pairs`` on a 4×3
  grid at 6 m read back from 9 decimals (0 pairs at 6 m, 17 at 8 m, smallest 6.00 m,
  ascending), edge cases, ``bhes_too_close``, ``points_near_boundary`` on system 1 of
  ``test/stage_checks/S4_opt2.optigeos`` ([] with the default tolerance, BHE-3 and BHE-5
  with 1e-6 m).
- ``gui.core.geocoder``: ``build_url`` (only q, format, limit, accept-language; the base
  follows the settings), ``parse_reply`` (equal names 35 m apart are one place, bounds,
  ``[]``, bad JSON), ``Geocoder`` against a closed local port (``failed("offline")``, the
  User-Agent, the throttle of 1.1 s between requests) and against a small local HTTP
  server (found, the session cache, HTTP 429 = "refused", a bad answer = "error").
- ``LocationDialog`` with the map page replaced by a failed load (no network): the
  offline label, the projected coordinates line (EPSG:25832 at Garching, E/N as
  ``crs.from_lonlat`` within 0.1 m), pin moves, typed coordinates, "To the BHE systems",
  the status texts, "Use this location"; the page HTML (pin, systems, web channel).
- ``NewProjectDialog``: "Choose on map…", the far line (489 km with a Berlin location and a
  Garching system, hidden when near), the window's result in the fields, ``_accept``
  rounds to 6 decimals; ``DegreeValidator`` takes a comma; settings defaults;
  ``summary_export`` location row; ``main.identify_web_maps`` adds the app token.
- T3 ``web_assets``: every bundled file there with its SHA-256
  (``scripts/fetch_web_assets.py``), ``NOTICE.txt`` names every folder, every ``url()`` of
  the bundled CSS resolves, a folium page without CDN addresses (Leaflet from disk); the
  System configuration's Geoman from disk (``config_dialog._GeomanAssets``).
- T3 ``web_profile``: the map profile (persistent, disk cache of 100 MiB in the data
  folder, no persistent cookies, the app token once, the same token as ``main.py``), the
  location map on it with its web channel; ``ensure_native_window``; the location window
  has its native window before its first page.
- T3 ``places``: ``fold``, loading, suggestions (English and German names, umlauts written
  out, "St." / "Sankt", postal codes), the address search (postal code, one town, the
  clear best of several, two towns), a file of another version counts as missing.
- T3 ``LocationDialog``: the offline-list fallback (one town, two towns with a menu, none:
  the "no town" sentence; the list still loading: answer later, give up after the wait),
  suggestions while typing, Enter with the suggestions open (none chosen: the search
  service; one chosen: that town), the line about missing tiles and the page's tile
  counters; ``NewProjectDialog`` waits for the start-up pre-warm; ``basemap`` shows a cached
  tile at most 7 days after its expiry (also its loader with the tile server unreachable).
- ``--native`` (real screen, internet; no QT_QPA_PLATFORM): start page, New project,
  Choose on map, a click on the map, Use this location: the form stays with the same
  native window and holds the pin, Create project, the app window is enabled; the same
  through Project details and Save.  ``--native --offline`` (the web pages through a
  closed proxy, the search service at a closed port; run after ``--native`` with the same
  ``OPTIGEOS_DATA_DIR``): the tiles seen in the online run come from the disk cache, an
  unseen area shows the line about missing tiles, suggestions while typing, the fallback
  search with one and with two towns.  ``--png DIR`` keeps pictures of the location
  window (only the app's own windows are grabbed).

Exit code 1 on a failed check.
"""


from __future__ import annotations

import ast
import http.server
import importlib.util
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
# line by line: a crash at the teardown cannot swallow the lines already checked
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)
    except (AttributeError, ValueError):
        pass
NATIVE = "--native" in sys.argv[1:]
OFFLINE = NATIVE and "--offline" in sys.argv[1:]


def _closed_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# an own data folder: the check never reads or changes the user's settings
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(tempfile.gettempdir(), "optigeos_checks"))
if NATIVE:
    # the real screen: Windows' own platform plugin, Direct3D and the real fonts
    os.environ.pop("QT_QPA_PLATFORM", None)
else:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if OFFLINE:
    # no internet for the web pages: every request goes to a closed local port
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"--proxy-server=http://127.0.0.1:{_closed_port()}"

import numpy as np  # noqa: E402
from pyproj import Geod  # noqa: E402

# QtWebEngine before the QApplication
from gui.dialogs import location_dialog  # noqa: E402
from gui.widgets import location_map  # noqa: E402
from PySide6.QtCore import (  # noqa: E402
    QByteArray,
    QCoreApplication,
    QDateTime,
    QEvent,
    QPoint,
    Qt,
    QTimer,
    QUrl,
    QUrlQuery,
)
from PySide6.QtGui import QKeyEvent, QValidator  # noqa: E402
from PySide6.QtNetwork import QNetworkCacheMetaData, QNetworkDiskCache, QNetworkRequest  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QWidget  # noqa: E402

from gui.core import (  # noqa: E402
    basemap,
    crs,
    geo,
    geocoder,
    places,
    settings,
    summary_export,
    web_assets,
    web_profile,
)
from gui.dialogs.new_project_dialog import DegreeValidator, NewProjectDialog  # noqa: E402
from gui.style import fit_px  # noqa: E402

FAILED = []

BERLIN = [52.52, 13.405]
GARCHING = [48.262, 11.668]


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


def wait_for(predicate, timeout_s):
    """Process Qt events until ``predicate()`` is true or ``timeout_s`` passed."""
    end = time.monotonic() + timeout_s
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.005)
    QCoreApplication.processEvents()
    return bool(predicate())


def ring_around(centre, half_m):
    """A square ring ``[lat, lon]`` of ``2·half_m`` metres around ``centre``."""
    xy = np.array([[-half_m, -half_m], [half_m, -half_m], [half_m, half_m], [-half_m, half_m]])
    return [[lat, lon] for lon, lat in geo.metres_to_lonlat(xy, tuple(centre))]


def system(number, centre, half_m=20.0, bhes=()):
    ring = ring_around(centre, half_m)
    config = {"area_polygons": [[ring]], "table_data": [list(b) for b in bhes]}
    return {
        "number": number,
        "name": f"BHE system {number}",
        "line": "#2F6B4F",
        "fill": "#A2E4B8",
        "parts": geo.area_parts(config),
        "points": geo.config_points(config),
    }


# -- geo: location ---------------------------------------------------------------------
def check_geo_location():
    _az, _baz, metres = Geod(ellps="WGS84").inv(BERLIN[1], BERLIN[0], GARCHING[1], GARCHING[0])
    km = geo.distance_km(BERLIN, GARCHING)
    check(abs(km - metres / 1000.0) < 1.0, f"distance_km Berlin-Garching {km:.1f} km "
          f"(geodesic {metres / 1000:.1f} km)")
    check(geo.FAR_KM == 10.0 and geo.NEAR_KM == 0.5, "FAR_KM 10, NEAR_KM 0.5")

    check(geo.format_latlon(48.262, 11.668) == "48.262000° N, 11.668000° E",
          f"format_latlon(48.262, 11.668) = {geo.format_latlon(48.262, 11.668)!r}")
    check(geo.format_latlon(-33.9, -70.6) == "33.900000° S, 70.600000° W",
          f"format_latlon(-33.9, -70.6) = {geo.format_latlon(-33.9, -70.6)!r}")
    check(geo.format_latlon(48.262, 11.668, digits=2) == "48.26° N, 11.67° E",
          "format_latlon with 2 digits")

    check(geo.bbox([]) is None and geo.bbox([[1, 2], [3, -4], ["x", 5]]) == [[1, -4], [3, 2]],
          "bbox: None without points, invalid points left out")
    bhes = [["BHE-1", "48,262", "11.668"], ["BHE-2", "", "11.7"]]
    config = {"area_polygons": [[ring_around(GARCHING, 20.0)]], "table_data": bhes}
    pts = geo.config_points(config)
    check(len(pts) == 5 and pts[-1] == [48.262, 11.668],
          f"config_points: 4 outer vertices + 1 numeric BHE row, got {len(pts)}")
    ctx = {"pin": BERLIN, "systems": [system(1, GARCHING), system(2, [48.27, 11.67])]}
    check(len(geo.context_points(ctx)) == 16 and geo.context_points(None) == [],
          "context_points: points + area vertices of every system; [] without context")
    check(geo.distance_to_points_km(None, pts) is None
          and geo.distance_to_points_km(GARCHING, []) is None,
          "distance_to_points_km: None without pin or points")

    # map_start_view
    own = geo.config_points({"area_polygons": [[ring_around(GARCHING, 20.0)]]})
    view = geo.map_start_view(own, GARCHING, ctx)
    check(view["source"] == "own" and view["bounds"] == geo.bbox(own) and view["zoom"] == 19,
          f"start view: own area -> own, its bbox, zoom 19 ({view['source']})")
    view = geo.map_start_view([[48.2621, 11.6681]], BERLIN, [])
    check(view["source"] == "own" and view["bounds"] is None
          and view["centre"] == [48.2621, 11.6681] and view["zoom"] == 19
          and abs(view["pin_km"] - geo.distance_km(BERLIN, [48.2621, 11.6681])) < 1e-9,
          "start view: one own BHE -> its place at zoom 19, pin_km to it")
    sys1 = system(1, [48.2635, 11.6690], half_m=30.0)  # ~0.2 km from the pin
    view = geo.map_start_view([], GARCHING, {"systems": [sys1]})
    box = view["bounds"]
    inside = box is not None and all(
        box[0][0] <= p[0] <= box[1][0] and box[0][1] <= p[1] <= box[1][1]
        for p in sys1["points"] + [GARCHING]
    )
    check(view["source"] == "pin" and view["centre"] == GARCHING and view["zoom"] == 18
          and inside, "start view: no own, pin with system 1 within 0.5 km -> pin, bounds "
          "include system 1 and the pin")
    far3 = system(2, [48.289, 11.668])  # 3 km north
    view = geo.map_start_view([], GARCHING, [far3["points"]])
    check(view["source"] == "pin" and view["centre"] == GARCHING and view["bounds"] is None
          and 2.5 < view["pin_km"] < 3.5,
          f"start view: others 3 km away -> pin, centre = pin, no bounds ({view['pin_km']:.2f} km)")
    ctx_berlin = {"pin": BERLIN, "systems": [system(1, GARCHING)]}
    view = geo.map_start_view([], BERLIN, ctx_berlin)
    check(view["source"] == "others" and abs(view["pin_km"] - 489.0) < 3.0
          and view["bounds"] is not None and abs(view["centre"][0] - 52.52) > 1.0,
          f"owner's case: empty system, Berlin pin, system in Garching -> others, "
          f"pin_km {view['pin_km']:.0f} km, no Berlin centre")
    view = geo.map_start_view([], None, geo.context_points(ctx_berlin))
    check(view["source"] == "others" and view["pin_km"] is None,
          "start view: no pin, other systems -> others (flat point list)")
    view = geo.map_start_view([], None, [])
    check(view["source"] == "default"
          and tuple(view["centre"]) == tuple(settings.project_ref_latlon())
          and view["zoom"] == 18, "start view: nothing -> default = settings.project_ref_latlon()")
    view = geo.map_start_view([], None, [], default=GARCHING)
    check(view["source"] == "default" and view["centre"] == GARCHING, "start view: default given")


# -- geo: distance checks (config.md §6 item 1 with C24) -------------------------------
def check_geo_distances():
    check(geo.DISTANCE_TOL == 1e-3 and geo.DISTANCE_REL_TOL == 0.005,
          "DISTANCE_TOL 1e-3, DISTANCE_REL_TOL 0.005")
    check(geo.distance_tol(6) == 0.03 and geo.distance_tol(0.1) == 1e-3,
          f"distance_tol(6) = {geo.distance_tol(6)}, distance_tol(0.1) = {geo.distance_tol(0.1)}")

    ref = tuple(GARCHING)
    xy = np.array([[6.0 * i, 6.0 * j] for j in range(3) for i in range(4)])
    grid = [
        (f"BHE-{k + 1}", round(float(lat), 9), round(float(lon), 9))
        for k, (lon, lat) in enumerate(geo.metres_to_lonlat(xy, ref))
    ]
    at6 = geo.close_pairs(grid, 6.0, ref)
    at8 = geo.close_pairs(grid, 8.0, ref)
    gaps = [g for _a, _b, g in at8]
    order = {name: k for k, (name, _lat, _lon) in enumerate(grid)}
    check(at6 == [], f"4×3 grid at 6 m (9 decimals): 0 pairs at 6 m, got {len(at6)}")
    check(len(at8) == 17, f"4×3 grid at 6 m: 17 pairs closer than 8 m, got {len(at8)}")
    check(bool(gaps) and abs(gaps[0] - 6.0) <= 1e-3 and gaps == sorted(gaps),
          f"smallest distance {gaps[0] if gaps else None!r} = 6.00 ± 1e-3, ascending")
    check(all(order[a] < order[b] for a, b, _g in at8), "pairs in input order (a before b)")
    check(geo.close_pairs(grid[:1], 8.0, ref) == [] and geo.close_pairs(grid, 0, ref) == []
          and geo.close_pairs(grid, None, ref) == [] and geo.close_pairs(grid, "x", ref) == []
          and geo.close_pairs([], 8.0, ref) == [],
          "close_pairs: one point, distance 0 / None / text, no points -> []")
    # exactly equal distances around (0, 0): C-B and A-B 1.1132 m, C-A 2.2264 m
    tied = geo.close_pairs([("C", 0.0, 1e-5), ("A", 0.0, -1e-5), ("B", 0.0, 0.0)], 3.0,
                           (0.0, 0.0))
    check([(a, b) for a, b, _g in tied] == [("C", "B"), ("A", "B"), ("C", "A")]
          and tied[0][2] == tied[1][2], f"close_pairs: equal distances in input order {tied}")
    config = {"table_data": [[n, f"{lat:.9f}".replace(".", ","), f"{lon:.9f}"]
                             for n, lat, lon in grid]}
    check(len(geo.bhes_too_close(config, "8", ref)) == 17 and geo.bhes_too_close(config, 6, ref)
          == [], "bhes_too_close on a config dict (comma decimals): 17 at 8 m, 0 at 6 m")

    path = os.path.join(ROOT, "test", "stage_checks", "S4_opt2.optigeos")
    with open(path, encoding="utf-8") as handle:
        project = json.load(handle)
    sys1 = project["arrays"]["1"]["config"]
    pin = (project["meta"]["lat"], project["meta"]["lon"])
    points = geo._table_points(sys1)  # pylint: disable=protected-access
    parts = geo.area_parts(sys1)
    default = geo.points_near_boundary(points, parts, 4.0, pin)
    strict = geo.points_near_boundary(points, parts, 4.0, pin, tol=1e-6)
    check(default == [], f"S4_opt2 system 1: no BHE near the boundary (4 m, default tol), "
          f"got {default}")
    check(strict == ["BHE-3", "BHE-5"], f"S4_opt2 system 1 with tol 1e-6: BHE-3, BHE-5, got {strict}")


# -- geocoder ----------------------------------------------------------------------------
MARIENPLATZ = [
    {"place_id": 1, "licence": "Data © OpenStreetMap contributors, ODbL 1.0.",
     "osm_type": "node", "osm_id": 1, "lat": "48.1371436", "lon": "11.5753989",
     "category": "railway", "type": "station", "place_rank": 30, "importance": 0.5,
     "addresstype": "railway", "name": "Marienplatz",
     "display_name": "Marienplatz, Altstadt-Lehel, München, Bayern, 80331, Deutschland",
     "boundingbox": ["48.1321436", "48.1421436", "11.5703989", "11.5803989"]},
    {"place_id": 2, "licence": "Data © OpenStreetMap contributors, ODbL 1.0.",
     "osm_type": "way", "osm_id": 2, "lat": "48.1374552", "lon": "11.5755350",
     "category": "highway", "type": "pedestrian", "place_rank": 26, "importance": 0.4,
     "addresstype": "road", "name": "Marienplatz",
     "display_name": "Marienplatz, Altstadt-Lehel, München, Bayern, 80331, Deutschland",
     "boundingbox": ["48.1369968", "48.1378420", "11.5748215", "11.5762601"]},
    {"place_id": 3, "licence": "Data © OpenStreetMap contributors, ODbL 1.0.",
     "osm_type": "node", "osm_id": 3, "lat": "48.1373932", "lon": "11.5754485",
     "category": "railway", "type": "subway_entrance", "place_rank": 30, "importance": 0.3,
     "addresstype": "railway", "name": "Marienplatz",
     "display_name": "Marienplatz, Kaufingerstraße, Altstadt-Lehel, München, Bayern, 80331, "
                     "Deutschland",
     "boundingbox": ["48.1373432", "48.1374432", "11.5753985", "11.5754985"]},
]

ITEMS = ["q", "format", "limit", "accept-language"]


def query_items(url):
    return QUrlQuery(url).queryItems(QUrl.ComponentFormattingOption.FullyDecoded)


def check_geocoder_pure():
    check(geocoder.GEOCODER_URL == "https://nominatim.openstreetmap.org/search"
          and geocoder.USER_AGENT == "OptiGeoS-BHE-Planning-Tool/1.0 (desktop application)"
          and geocoder.MIN_INTERVAL_S == 1.1 and geocoder.TIMEOUT_MS == 10_000
          and geocoder.MAX_RESULTS == 5 and geocoder.SAME_PLACE_M == 200.0,
          "geocoder constants")
    url = geocoder.build_url("Marienplatz, München", "de")
    items = query_items(url)
    check(items == [("q", "Marienplatz, München"), ("format", "jsonv2"), ("limit", "5"),
                    ("accept-language", "de")],
          f"build_url: exactly q, format=jsonv2, limit=5, accept-language=de ({items})")
    check(url.toString(QUrl.ComponentFormattingOption.FullyEncoded).startswith(
        geocoder.GEOCODER_URL + "?"), "build_url: default base is Nominatim")
    plus = query_items(geocoder.build_url("A+B & C", "en"))
    check(plus[0] == ("q", "A+B & C"), f"build_url: '+' and '&' stay in the query ({plus[0]})")
    settings.save({"geocoder_url": "https://geo.example.invalid/search"})
    try:
        moved = geocoder.build_url("x", "en")
        check(moved.host() == "geo.example.invalid" and geocoder.base_url()
              == "https://geo.example.invalid/search", "build_url: the base follows the settings")
    finally:
        settings.save({"geocoder_url": geocoder.GEOCODER_URL})

    places = geocoder.parse_reply(json.dumps(MARIENPLATZ).encode("utf-8"))
    check(len(places) == 2, f"parse_reply: 3 hits, equal names 35 m apart merged -> 2, "
          f"got {len(places)}")
    first = places[0] if places else None
    check(first is not None and isinstance(first.lat, float) and isinstance(first.lon, float)
          and first.bounds == (48.1321436, 11.5703989, 48.1421436, 11.5803989),
          f"parse_reply: floats, bounds (s, w, n, e) = {first.bounds if first else None}")
    check(geocoder.parse_reply(b"[]") == [], "parse_reply(b'[]') = []")
    for bad in (b"not json", b'{"error": "x"}'):
        try:
            geocoder.parse_reply(bad)
            ok = False
        except ValueError:
            ok = True
        check(ok, f"parse_reply({bad!r}) raises ValueError")


class _Handler(http.server.BaseHTTPRequestHandler):
    """A local stand-in of the search service (no internet)."""

    requests = []

    def do_GET(self):  # noqa: N802
        query = dict(QUrlQuery(QUrl("http://x" + self.path)).queryItems(
            QUrl.ComponentFormattingOption.FullyDecoded))
        _Handler.requests.append((self.path, self.headers.get("User-Agent")))
        text = query.get("q", "")
        if text == "busy":
            self.send_response(429)
            self.end_headers()
            return
        body = b"not json" if text == "broken" else json.dumps(
            MARIENPLATZ if "Marienplatz" in text else []).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def check_geocoder_network():
    port = 9
    with socket.socket() as probe:
        probe.settimeout(0.5)
        if probe.connect_ex(("127.0.0.1", 9)) == 0:  # something listens on 9: another port
            port = _closed_port()
    settings.save({"geocoder_url": f"http://127.0.0.1:{port}/search"})
    coder = geocoder.Geocoder()
    found, failed = [], []
    coder.found.connect(found.append)
    coder.failed.connect(failed.append)
    try:
        geocoder._last_sent = None  # pylint: disable=protected-access
        started = time.monotonic()
        check(coder.search("Marienplatz, München", "de") and coder.busy(),
              "search on a closed local port starts")
        check(not coder.search("again", "de") and not coder.search("   ", "de"),
              "search: False while busy and for an empty query")
        wait_for(lambda: failed or found, 6.0)
        took = time.monotonic() - started
        # Windows retries a refused local connection (~2 s per attempt): the code must
        # come well before the transfer timeout, as "offline", not "timeout"
        check(failed == ["offline"] and not found and took < geocoder.TIMEOUT_MS / 2000.0,
              f"closed port -> failed('offline') in {took:.2f} s (< 5 s): {failed}")
        request = coder.last_request
        agent = request.header(QNetworkRequest.KnownHeaders.UserAgentHeader) if request else None
        check(agent == geocoder.USER_AGENT, f"request User-Agent = USER_AGENT ({agent!r})")
        names = [k for k, _v in query_items(request.url())] if request else []
        check(names == ITEMS, f"request query has only {ITEMS}: {names}")
        first_sent = geocoder._last_sent  # pylint: disable=protected-access
        check(coder.search("Marienplatz, München", "de"), "second search right after the first")
        wait_for(lambda: len(failed) >= 2, 6.0)
        second_sent = geocoder._last_sent  # pylint: disable=protected-access
        gap = (second_sent or 0) - (first_sent or 0)
        check(len(failed) == 2 and gap >= geocoder.MIN_INTERVAL_S,
              f"second request sent {gap:.2f} s after the first (>= 1.1 s)")
        check(bool(coder.error_text()), f"error_text after a failure: {coder.error_text()!r}")
    finally:
        coder.abort()

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        settings.save({"geocoder_url": f"http://127.0.0.1:{server.server_address[1]}/search"})
        found.clear()
        failed.clear()
        check(coder.search("Marienplatz München local", "de"), "search against a local server")
        wait_for(lambda: found or failed, 6.0)
        places = found[0] if found else []
        check(len(places) == 2 and len(_Handler.requests) == 1
              and _Handler.requests[0][1] == geocoder.USER_AGENT,
              f"local server: 2 places found, User-Agent sent ({len(places)}, "
              f"{len(_Handler.requests)} request)")
        found.clear()
        started = time.monotonic()
        check(coder.search("  marienplatz münchen LOCAL ", "de"), "same query again (other case)")
        wait_for(lambda: found or failed, 3.0)
        took = time.monotonic() - started
        check(len(found) == 1 and len(found[0]) == 2 and len(_Handler.requests) == 1
              and took < 0.5, f"answer from the session cache, no request ({took:.2f} s)")
        for query, code in (("busy", "refused"), ("broken", "error")):
            failed.clear()
            coder.search(query, "en")
            wait_for(lambda: failed or False, 6.0)
            check(failed == [code], f"local server {query!r} -> failed({code!r}): {failed}")
        coder.search("Marienplatz abort", "de")
        coder.abort()
        found.clear()
        failed.clear()
        wait_for(lambda: False, 1.5)
        check(not coder.busy() and not found and not failed,
              "abort: no signal after an aborted search")
    finally:
        server.shutdown()
        server.server_close()
        settings.save({"geocoder_url": geocoder.GEOCODER_URL})


# -- LocationDialog ------------------------------------------------------------------------
PAGES = []


NATIVE_BEFORE_PAGE = []


def fake_set_html(view, html, base=None):
    """Replaces ``LocationMap.setHtml``: keeps the page, reports a failed load (offline);
    records whether the view's window had its native window before the page (T3 freeze)."""
    PAGES.append((html, base))
    NATIVE_BEFORE_PAGE.append(
        view.window().testAttribute(Qt.WidgetAttribute.WA_WState_Created)
        if view.window() is not view else None
    )
    # with the view as context: no call once the view is gone
    QTimer.singleShot(0, view, lambda: view.loadFinished.emit(False))


def check_location_dialog():
    original = location_map.LocationMap.setHtml
    location_map.LocationMap.setHtml = fake_set_html
    try:
        ctx = {"pin": GARCHING, "systems": [
            system(1, [48.2625, 11.6685], bhes=[("BHE-1", "48.26252", "11.66852")]),
            system(2, [48.2640, 11.6700])]}
        dlg = location_dialog.LocationDialog(None, 48.262, 11.668, search_text="Garching",
                                             context=ctx)
        wait_for(lambda: dlg.map.is_ready() is not None, 5.0)
        check(dlg.map.is_ready() is False and dlg.map_stack.currentWidget() is dlg.lbl_map_missing
              and "could not be loaded" in dlg.lbl_map_missing.text(),
              "failed page -> the map area shows the offline label")
        check(dlg.windowTitle() == "OptiGeoS - Project location"
              and dlg.btn_use.text() == "Use this location" and dlg.btn_use.isDefault(),
              "window title and default button 'Use this location'")
        check(dlg.inp_search.text() == "Garching" and not dlg.lbl_status.isVisible()
              and dlg._geocoder.busy() is False,  # pylint: disable=protected-access
              "search field holds the address; nothing sent at opening")
        html, base = PAGES[-1]
        check("OGPin" in html and "pinBridge" in html and "QWebChannel" in html
              and "48.262" in html and "#2F6B4F" in html and "48.26252" in html
              and base.isLocalFile(), "page: pin, web channel, systems and their BHE")
        leaflet_url = web_assets.url("leaflet-1.9.3/leaflet.js")
        check("OGTiles" in html and leaflet_url and leaflet_url in html
              and "cdn.jsdelivr.net" not in html and "code.jquery.com" not in html,
              "page: Leaflet and the other libraries from disk, tile counters")
        check(NATIVE_BEFORE_PAGE[-1] is True,
              "LocationDialog(None, …): its window has a native window before the first page")
        check(dlg.map.page().profile() is web_profile.map_profile()
              and dlg.map.page().webChannel() is not None,
              "the location map uses the map profile, its page keeps the web channel")
        page_cfg = json.loads(re.search(r"var C = (\{.*?\});\n", html).group(1))
        check(page_cfg["bounds"] is not None and len(page_cfg["systems"]) == 2
              and page_cfg["systems"][0]["bhes"] == [[48.26252, 11.66852]]
              and page_cfg["systems"][1]["bhes"] == [],
              "page config: fitted to pin + systems, BHE dots without the area vertices")

        line = dlg.lbl_xy.text()
        east, north = crs.from_lonlat([[11.668, 48.262]], 25832)[0]
        numbers = [float(v) for v in re.findall(r"(?<![\d:])(\d+\.\d)(?= m)", line)]
        check("EPSG:25832" in line and len(numbers) == 2 and abs(numbers[0] - east) <= 0.1
              and abs(numbers[1] - north) <= 0.1,
              f"projected line names EPSG:25832, E/N as crs.from_lonlat: {line!r}")
        check(dlg.btn_systems.isVisibleTo(dlg) and not dlg.lbl_far.isVisibleTo(dlg),
              "'To the BHE systems' shown with context; far line hidden when near")

        dlg.map.pinMoved.emit(48.27, 11.70)
        check(dlg.inp_lat.text() == "48.270000" and dlg.inp_lon.text() == "11.700000"
              and dlg.position() == (48.27, 11.70), "pin moved on the map -> fields follow")
        dlg.inp_lat.setText("52,52")
        dlg.inp_lon.setText("13.405")
        dlg._on_coords_edited()  # pylint: disable=protected-access
        check(dlg.position() == (52.52, 13.405) and dlg.lbl_far.isVisibleTo(dlg)
              and "489 km" in dlg.lbl_far.text(),
              f"typed Berlin -> pin there, far line: {dlg.lbl_far.text()!r}")
        check("EPSG:25833" in dlg.lbl_xy.text(), "projected line follows the pin (zone 33N)")
        dlg._to_systems()  # pylint: disable=protected-access
        box = geo.bbox(geo.context_points(ctx))
        centre = ((box[0][0] + box[1][0]) / 2, (box[0][1] + box[1][1]) / 2)
        check(abs(dlg.position()[0] - centre[0]) < 1e-12 and not dlg.lbl_far.isVisibleTo(dlg),
              "'To the BHE systems' puts the pin in the middle of their areas")
        dlg._query = "xyzzy"  # pylint: disable=protected-access
        no_town = "The offline list has no town for “xyzzy”."
        for code, part in (("offline", "internet connection"), ("refused", "refused"),
                           ("timeout", "did not answer"), ("error", "failed (x)")):
            dlg._geocoder._error_text = "x"  # pylint: disable=protected-access
            dlg._on_failed(code)  # pylint: disable=protected-access
            check(part in dlg.status_text() and dlg.status_text().endswith(no_town)
                  and dlg.lbl_status.isVisibleTo(dlg)
                  and dlg.btn_search.isEnabled(), f"status for {code!r}: {dlg.status_text()!r}")
        place = geocoder.Place("Somewhere", 48.1, 11.5, (48.0, 11.4, 48.2, 11.6))
        dlg._on_found([place])  # pylint: disable=protected-access
        check(dlg.position() == (48.1, 11.5) and dlg.status_text() == "Found: Somewhere",
              "one place found -> pin there, 'Found: …'")
        other = geocoder.Place("Elsewhere, a very long name of a place", 48.3, 11.7, None)
        dlg._on_found([place, other])  # pylint: disable=protected-access
        menu = dlg._menu  # pylint: disable=protected-access
        check(menu is not None and len(menu.actions()) == 2
              and menu.actions()[1].toolTip() == other.name
              and dlg.status_text() == "2 places found: choose one.",
              "several places -> menu under the search field, status")
        menu.actions()[1].trigger()
        check(dlg.position() == (48.3, 11.7), "choosing a place from the menu sets the pin")
        dlg._on_found([])  # pylint: disable=protected-access
        check(dlg.status_text().startswith("No place found"), "no place -> 'No place found …'")
        dlg.inp_lat.setText("48.2620004")
        dlg.inp_lon.setText("11.6680004")
        dlg._use()  # pylint: disable=protected-access
        check(dlg.result_latlon == (48.262, 11.668) and dlg.map._path is None,  # pylint: disable=protected-access
              f"'Use this location' -> rounded (lat, lon) {dlg.result_latlon}, temp page deleted")
        cancel = location_dialog.LocationDialog(None, "x", None)
        ref = settings.project_ref_latlon()
        check(cancel.position() == tuple(ref) and not cancel.btn_systems.isVisibleTo(cancel),
              "invalid start values -> the configured location; no systems button")
        cancel.reject()
        check(cancel.result_latlon is None, "Cancel -> result None")
    finally:
        location_map.LocationMap.setHtml = original


# -- NewProjectDialog ----------------------------------------------------------------------
def check_new_project_dialog():
    validator = DegreeValidator(90.0)
    state, text, _pos = validator.validate("48,5", 0)
    check(state == QValidator.State.Acceptable and text == "48.5",
          "DegreeValidator: a typed comma becomes a point")
    check(validator.validate("91", 0)[0] != QValidator.State.Acceptable,
          "DegreeValidator: out of range is not acceptable")

    far_ctx = {"pin": BERLIN, "systems": [system(1, GARCHING)]}
    meta = {"name": "T", "customer": "", "address": "Lichtenbergstraße 4, Garching",
            "project_number": "", "lat": BERLIN[0], "lon": BERLIN[1], "description": ""}
    dlg = NewProjectDialog(None, title="Project details", meta=meta, context=far_ctx)
    check(dlg.btn_map is not None and dlg.btn_map.text() == "Choose on map…",
          "NewProjectDialog has 'Choose on map…'")
    check(dlg.lbl_far.isVisibleTo(dlg) and "489 km" in dlg.lbl_far.text(),
          f"far line shown for a Berlin location with a Garching system: {dlg.lbl_far.text()!r}")
    hints = [w.text() for w in dlg.findChildren(type(dlg.lbl_far))]
    check(not any("anchors the project geometry" in t for t in hints),
          "the grey location hint is gone (moved into the (i))")
    check("Choose it on the map" in dlg.location_tip.note(), "(i) of the location section")

    calls = []

    def fake_exec(window):
        calls.append((window.position(), window.inp_search.text()))
        window.result_latlon = (48.2620001, 11.6680001)
        window.map.cleanup()  # what closing does: the temporary page goes
        return 1

    original_exec = location_dialog.LocationDialog.exec
    original_html = location_map.LocationMap.setHtml
    location_dialog.LocationDialog.exec = fake_exec
    location_map.LocationMap.setHtml = fake_set_html
    try:
        dlg.btn_map.click()
    finally:
        location_dialog.LocationDialog.exec = original_exec
        location_map.LocationMap.setHtml = original_html
    check(calls == [((52.52, 13.405), "Lichtenbergstraße 4, Garching")],
          f"the window opens at the typed location with the address: {calls}")
    check(dlg.inp_lat.text() == "48.262000" and dlg.inp_lon.text() == "11.668000"
          and not dlg.lbl_far.isVisibleTo(dlg),
          "the window's location goes into the fields (6 decimals); far line hidden")
    dlg.inp_lat.setText("48.26212345678")
    dlg._accept()  # pylint: disable=protected-access
    check(dlg.meta is not None and dlg.meta["lat"] == 48.262123 and dlg.meta["lon"] == 11.668,
          f"_accept keeps lat/lon rounded to 6 decimals: {dlg.meta and (dlg.meta['lat'], dlg.meta['lon'])}")

    near = NewProjectDialog(None, title="Project details",
                            meta={**meta, "lat": GARCHING[0], "lon": GARCHING[1]},
                            context=far_ctx)
    check(not near.lbl_far.isVisibleTo(near), "far line hidden for a near context")
    check(near.inp_description.maximumHeight() == fit_px(78),
          "description box height follows the text size (fit_px(78))")
    plain = NewProjectDialog(None)
    check(not plain.lbl_far.isVisibleTo(plain) and plain.btn_map.isVisibleTo(plain),
          "New project without context: map button, no far line")


# -- T3: bundled web libraries ---------------------------------------------------------------
CDN_HOSTS = ("cdn.jsdelivr.net", "code.jquery.com", "cdnjs.cloudflare.com",
             "netdna.bootstrapcdn.com", "unpkg.com")


def _fetch_script():
    """``scripts/fetch_web_assets.py`` as a module (its manifest holds the SHA-256)."""
    path = os.path.join(ROOT, "scripts", "fetch_web_assets.py")
    spec = importlib.util.spec_from_file_location("fetch_web_assets", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_web_assets():
    check(web_assets.missing() == [], f"web_assets.missing() == [] ({web_assets.missing()[:3]})")
    fetch = _fetch_script()
    problems = fetch.check_folder(web_assets.ASSET_DIR)
    check(len(fetch.MANIFEST) == 35 and problems == [],
          f"35 bundled files, each with its SHA-256 (fetch_web_assets --check): {problems[:3]}")
    with open(os.path.join(web_assets.ASSET_DIR, "NOTICE.txt"), encoding="utf-8") as handle:
        notice = handle.read()
    folders = sorted(name for name in os.listdir(web_assets.ASSET_DIR)
                     if os.path.isdir(os.path.join(web_assets.ASSET_DIR, name)))
    check(len(folders) == 7 and all(f"{name}/" in notice for name in folders),
          f"NOTICE.txt names every library folder ({len(folders)}: {folders})")
    broken, refs = [], 0
    for folder, _dirs, files in os.walk(web_assets.ASSET_DIR):
        for name in files:
            if not name.endswith(".css"):
                continue
            with open(os.path.join(folder, name), encoding="utf-8") as handle:
                text = handle.read()
            for ref in re.findall(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", text):
                if ref.startswith(("data:", "#", "%23")):  # %23: a fragment inside an SVG
                    continue
                refs += 1
                target = os.path.normpath(os.path.join(folder, ref.split("?")[0].split("#")[0]))
                if not os.path.isfile(target):
                    broken.append(f"{name}: {ref}")
    check(refs >= 14 and not broken,
          f"every url() of the bundled CSS points to a bundled file ({refs} refs): {broken[:3]}")

    import folium  # pylint: disable=import-outside-toplevel

    first = web_assets.use_local_folium_assets()
    lists = (list(folium.Map.default_js), list(folium.Map.default_css))
    second = web_assets.use_local_folium_assets()
    same = lists == (list(folium.Map.default_js), list(folium.Map.default_css))
    html = folium.Map(location=GARCHING, zoom_start=16, tiles=None).get_root().render()
    hosts = [host for host in CDN_HOSTS if host in html]
    js_url = web_assets.url("leaflet-1.9.3/leaflet.js")
    css_url = web_assets.url("leaflet-1.9.3/leaflet.css")
    check(first and second and same, "use_local_folium_assets: True (Leaflet local), twice the same")
    check(not hosts and js_url in html and css_url in html and js_url.startswith("file:")
          and "bootstrap-glyphicons" not in html,
          f"a folium page: no CDN address ({hosts}), leaflet.js / leaflet.css as file URLs, "
          "no glyphicons")
    rebuilt = web_assets._rebuilt([("leaflet", "https://x/leaflet.js"),  # pylint: disable=protected-access
                                   ("glyphicons_css", "https://x/g.css"),
                                   ("folium_later", "https://x/new.js")])
    check(rebuilt == [("leaflet", js_url), ("folium_later", "https://x/new.js")],
          "names: bundled -> file URL, glyphicons dropped, an unknown later name keeps its CDN")
    check(web_assets.url("no-such-lib/x.js", "https://cdn/x.js") == "https://cdn/x.js",
          "a missing bundled file keeps its CDN address")

    from gui.dialogs import config_dialog  # pylint: disable=import-outside-toplevel

    geoman = str(config_dialog._GeomanAssets.default_js[0][1])  # pylint: disable=protected-access
    check(geoman.startswith("file:"),
          f"System configuration: Geoman from disk ({geoman[:60]}…; expected to fail until "
          "the forms agent changed config_dialog in wave 2)")


# -- T3: the map profile -----------------------------------------------------------------------
def _main_token():
    path = os.path.join(ROOT, "main.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
                getattr(t, "id", "") == "WEB_USER_AGENT_TOKEN" for t in node.targets):
            return ast.literal_eval(node.value)
    return None


def check_web_profile():
    from database.connection import data_directory  # pylint: disable=import-outside-toplevel
    from PySide6.QtWebEngineCore import (  # pylint: disable=import-outside-toplevel
        QWebEngineProfile,
        QWebEngineSettings,
    )

    profile = web_profile.map_profile()
    data = os.path.normcase(os.path.normpath(str(data_directory())))
    check(profile is web_profile.map_profile() and profile.storageName() == "OptiGeoS-maps"
          and not profile.isOffTheRecord(), "map profile: one, named OptiGeoS-maps, persistent")
    check(profile.httpCacheType() == QWebEngineProfile.HttpCacheType.DiskHttpCache
          and profile.httpCacheMaximumSize() == 100 * 1024 * 1024,
          f"map profile: disk HTTP cache of 100 MiB ({profile.httpCacheMaximumSize()})")
    cache = os.path.normcase(os.path.normpath(profile.cachePath()))
    store = os.path.normcase(os.path.normpath(profile.persistentStoragePath()))
    check(cache.startswith(data) and store.startswith(data) and "web_cache" in cache
          and "web_profile" in store, f"map profile folders in OPTIGEOS_DATA_DIR: {cache}")
    check(profile.persistentCookiesPolicy()
          == QWebEngineProfile.PersistentCookiesPolicy.NoPersistentCookies,
          "map profile: no persistent cookies")
    agent = profile.httpUserAgent()
    token = web_profile.USER_AGENT_TOKEN
    check(agent.endswith(token) and agent.count(token.strip()) == 1 and token == _main_token(),
          f"map profile User-Agent ends with the app token once, as main.py's: …{agent[-40:]!r}")
    view = location_map.LocationMap()
    page = view.page()
    attrs = QWebEngineSettings.WebAttribute
    check(page.profile() is profile and page.webChannel() is not None
          and page.settings().testAttribute(attrs.LocalContentCanAccessRemoteUrls)
          and page.settings().testAttribute(attrs.LocalContentCanAccessFileUrls),
          "LocationMap: page on the map profile, web channel kept, local page may load "
          "files and tiles")
    view.deleteLater()

    parent = QDialog()
    parent_id = int(parent.winId())  # the form under the location window has its own
    child = QDialog(parent)
    inner = QWidget(child)
    created = Qt.WidgetAttribute.WA_WState_Created
    before = child.testAttribute(created)
    web_profile.ensure_native_window(inner)
    check(not before and child.testAttribute(created) and int(parent.winId()) == parent_id,
          "ensure_native_window: the widget's own window gets its native window, the parent "
          "keeps its own")
    top = QWidget()
    web_profile.ensure_native_window(top)
    check(not top.testAttribute(created), "ensure_native_window: nothing for a window itself")
    parent.deleteLater()
    top.deleteLater()


# -- T3: the offline list of places -------------------------------------------------------------
def _write_gz(path, text):
    import gzip  # pylint: disable=import-outside-toplevel

    with open(path, "wb") as handle:
        handle.write(gzip.compress(text.encode("utf-8"), mtime=0))


def check_places():
    check(places.fold("Straße Ä-Ö") == "strasse a o", f"fold('Straße Ä-Ö') = {places.fold('Straße Ä-Ö')!r}")
    check(places.available(), "data/places: both files there, format version 1")
    started = time.monotonic()
    places.preload()
    ready = wait_for(places.ready, 5.0)
    check(ready, f"preload: the list is ready after {time.monotonic() - started:.2f} s (< 5 s)")
    if not ready:
        return

    def first(text, language="en"):
        found = places.suggest(text, language)
        return found[0].name if found else ""

    timings = []
    for text in ("Garching", "Munich", "Koeln", "St. Gallen", "garching alz", "Neustadt"):
        tic = time.perf_counter()
        places.suggest(text, "en")
        timings.append((time.perf_counter() - tic) * 1000.0)
    check(first("Garching") == "Garching bei München, Bayern (DE)",
          f"suggest('Garching')[0] = {first('Garching')!r}")
    check(first("Munich", "en") == "Munich, Bayern (DE)"
          and first("Muenchen", "de") == "München, Bayern (DE)",
          f"Munich (en) / Muenchen (de): {first('Munich', 'en')!r} / {first('Muenchen', 'de')!r}")
    check(first("Koeln", "de").startswith("Köln, ") and first("Cologne", "en").startswith("Cologne, "),
          f"Koeln (de) -> {first('Koeln', 'de')!r}, Cologne (en) -> {first('Cologne', 'en')!r}")
    check(first("Zurich", "de").startswith("Zürich, ") and first("Zurich", "en").startswith("Zürich, "),
          f"Zurich -> {first('Zurich', 'de')!r} (no English shortening of the German name)")
    check(first("Geneva", "en").startswith("Geneva, ") and first("Genève", "de").startswith("Genf, "),
          f"Geneva (en) / Genève (de): {first('Geneva', 'en')!r} / {first('Genève', 'de')!r}")
    check(first("St. Gallen", "de").startswith("St. Gallen, ")
          and first("Sankt Gallen", "de").startswith("St. Gallen, "),
          f"'St. Gallen' and 'Sankt Gallen' -> {first('Sankt Gallen', 'de')!r}")
    check(first("garching alz", "de") == "Garching an der Alz, Bayern (DE)",
          f"word prefixes: 'garching alz' -> {first('garching alz', 'de')!r}")
    postal = places.suggest("8574", "de")
    check(any(t.name.startswith("85748 Garching") and t.kind == "postal" and t.zoom == 14
              for t in postal) and all(t.name.split()[0].startswith("8574") for t in postal),
          f"suggest('8574'): postal codes, with 85748 Garching ({[t.name for t in postal][:5]})")
    check(first("85748 garch", "de").startswith("85748 Garching"),
          f"code and place: {first('85748 garch', 'de')!r}")
    check(places.suggest("g") == [] and places.suggest("") == [] and places.suggest("xyzzy") == [],
          "suggest: nothing for one letter, empty text or an unknown name")
    check(max(timings) < 100.0, f"a suggestion takes {max(timings):.1f} ms at most (< 100 ms)")
    garching = places.suggest("Garching")[0]
    check(garching.zoom == 13 and garching.bounds is None and garching.population > 10_000,
          f"a town of 17,000 people opens at zoom 13 ({garching.zoom})")

    addr = places.search_address("Boltzmannstraße 15, 85748 Garching bei München")
    km = geo.distance_km([addr[0].lat, addr[0].lon], [48.25, 11.65]) if addr else None
    check(km is not None and km < 5.0, f"search_address with a postal code: {addr[0].name if addr else None} "
          f"({km if km is None else round(km, 2)} km from 48.25 / 11.65)")
    check(places.search_address("xyzzy") == [], "search_address('xyzzy') = []")
    one = places.search_address("Muenchen", "de")
    check(len(one) == 1 and one[0].name == "München, Bayern (DE)" and one[0].zoom == 12,
          f"search_address('Muenchen'): only the city (the clear best): {[t.name for t in one]}")
    two = places.search_address("Garching", "de")
    check([t.name for t in two] == ["Garching bei München, Bayern (DE)",
                                    "Garching an der Alz, Bayern (DE)"],
          f"search_address('Garching'): both towns of that name: {[t.name for t in two]}")
    full = places.search_address("Lichtenbergstraße 4, Garching bei München", "de")
    check(len(full) == 1 and full[0].name.startswith("Garching bei München"),
          f"search_address: the last comma part names the town: {[t.name for t in full]}")

    folder = tempfile.mkdtemp(prefix="places_", dir=os.environ["OPTIGEOS_DATA_DIR"])
    _write_gz(os.path.join(folder, places.PLACES_FILE), "#OptiGeoS places 2\tx\n")
    _write_gz(os.path.join(folder, places.POSTAL_FILE), "#OptiGeoS postal codes 1\tx\n")
    saved = places.DATA_DIR
    places.DATA_DIR = folder
    try:
        check(not places.available(), "a places file of another version counts as missing")
    finally:
        places.DATA_DIR = saved


# -- T3: the location window offline --------------------------------------------------------
def _return_key():
    return QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)


def check_location_offline():
    original = location_map.LocationMap.setHtml
    location_map.LocationMap.setHtml = fake_set_html
    language = settings.get("language")
    settings.save({"language": "en"})
    real_ready, real_wait = places.ready, location_dialog._LIST_WAIT_S  # pylint: disable=protected-access
    try:
        dlg = location_dialog.LocationDialog(None, BERLIN[0], BERLIN[1])
        wait_for(lambda: dlg.map.is_ready() is not None, 5.0)
        check(dlg.inp_search.placeholderText() == "Search for a place, postal code or address"
              and "GeoNames" in dlg.info_tip.note() and "Nominatim" in dlg.info_tip.note(),
              "search placeholder and (i) name the postal code and the offline list")

        dlg._query = "Garching bei München"  # pylint: disable=protected-access
        dlg._on_failed("offline")  # pylint: disable=protected-access
        km = geo.distance_km(dlg.position(), GARCHING)
        check(km < 3.0 and dlg.status_text() == "The search service is not available. From the "
              "offline list: Garching bei München, Bayern (DE)",
              f"service offline, one town: pin {km:.2f} km from Garching, {dlg.status_text()!r}")

        dlg._set_position(*BERLIN)  # pylint: disable=protected-access
        dlg._query = "Garching"  # pylint: disable=protected-access
        dlg._on_failed("timeout")  # pylint: disable=protected-access
        menu = dlg._menu  # pylint: disable=protected-access
        check(dlg.status_text() == "The search service is not available. 2 places in the offline "
              "list: choose one." and menu is not None and len(menu.actions()) == 2
              and dlg.position() == tuple(BERLIN),
              f"two towns: a menu, the pin stays: {dlg.status_text()!r}")
        if menu is not None and len(menu.actions()) == 2:
            menu.actions()[1].trigger()
            km = geo.distance_km(dlg.position(), [48.135, 12.582])
            check(km < 3.0 and dlg.status_text().endswith("From the offline list: Garching an "
                                                          "der Alz, Bayern (DE)"),
                  f"the second town chosen: pin {km:.2f} km from Garching an der Alz")
            menu.close()

        # the list still loading: the answer follows once it is there
        calls = {"n": 0}

        def slow_ready():
            calls["n"] += 1
            return calls["n"] > 3

        places.ready = slow_ready
        dlg._set_position(*BERLIN)  # pylint: disable=protected-access
        dlg._query = "Garching bei München"  # pylint: disable=protected-access
        dlg._on_failed("offline")  # pylint: disable=protected-access
        waiting = dlg._pending_fallback is not None and dlg.status_text().startswith(  # pylint: disable=protected-access
            "The search needs an internet connection")
        wait_for(lambda: dlg._pending_fallback is None, 2.0)  # pylint: disable=protected-access
        km = geo.distance_km(dlg.position(), GARCHING)
        check(waiting and km < 3.0 and "From the offline list" in dlg.status_text(),
              f"list still loading: the failure shows, then the town ({km:.2f} km), nothing blocks")
        places.ready = lambda: False
        location_dialog._LIST_WAIT_S = 0.5  # pylint: disable=protected-access
        dlg._set_position(*BERLIN)  # pylint: disable=protected-access
        dlg._on_failed("offline")  # pylint: disable=protected-access
        wait_for(lambda: dlg._pending_fallback is None, 2.0)  # pylint: disable=protected-access
        check(dlg.position() == tuple(BERLIN) and not dlg._fallback_timer.isActive()  # pylint: disable=protected-access
              and dlg.status_text().startswith("The search needs an internet connection"),
              "list not ready within the wait: the failure status stays, the polling stops")
        places.ready = real_ready
        location_dialog._LIST_WAIT_S = real_wait  # pylint: disable=protected-access

        # suggestions while typing
        model = dlg.completer.model()
        popup = dlg.completer.popup()
        dlg.inp_search.setText("Garch")
        dlg.inp_search.textEdited.emit("Garch")
        shown = wait_for(lambda: model.rowCount() > 0 and popup.isVisible(), 2.0)
        labels = model.stringList()
        check(shown and labels[:2] == ["Garching bei München, Bayern (DE)",
                                       "Garching an der Alz, Bayern (DE)"]
              and not popup.currentIndex().isValid(),
              f"typing 'Garch': suggestions without a request, none chosen in advance: {labels[:2]}")
        searched = []
        dlg._geocoder.search = lambda text, lang: searched.append(text) or False  # pylint: disable=protected-access
        QCoreApplication.sendEvent(popup, _return_key())
        check(searched == ["Garch"] and not popup.isVisible(),
              f"Enter with the suggestions open, none chosen: the search service is asked {searched}")
        dlg.completer.activated[str].emit(labels[0])
        km = geo.distance_km(dlg.position(), GARCHING)
        check(km < 3.0 and dlg.status_text() == f"From the offline list: {labels[0]}"
              and dlg.inp_search.text() == labels[0],
              f"a suggestion chosen: pin {km:.2f} km from Garching, {dlg.status_text()!r}")
        dlg._set_position(*BERLIN)  # pylint: disable=protected-access
        dlg.inp_search.setText("Garch")
        dlg.inp_search.textEdited.emit("Garch")
        wait_for(lambda: model.rowCount() > 1 and popup.isVisible(), 2.0)
        popup.setCurrentIndex(popup.model().index(1, 0))
        QCoreApplication.sendEvent(popup, _return_key())
        wait_for(lambda: dlg.status_text().startswith("From the offline list"), 1.0)
        km = geo.distance_km(dlg.position(), [48.135, 12.582])
        check(km < 3.0 and searched == ["Garch"],
              f"Enter on the second suggestion takes it, no request ({km:.2f} km)")

        # the line about missing tiles
        dlg.map.tilesMissing.emit(True)
        shown = dlg.lbl_tiles.isVisibleTo(dlg) and "No background map" in dlg.lbl_tiles.text()
        dlg.map.tilesMissing.emit(False)
        check(shown and not dlg.lbl_tiles.isVisibleTo(dlg), "tilesMissing(True/False) shows / hides the tiles line")
        serial = dlg.map._serial  # pylint: disable=protected-access
        dlg.map._on_tiles(serial, '{"loaded": 0, "failed": 4}')  # pylint: disable=protected-access
        missing = dlg.map.tiles_missing() and dlg.lbl_tiles.isVisibleTo(dlg)
        dlg.map._tiles_timer.start()  # pylint: disable=protected-access
        dlg.map._on_tiles(serial - 1, '{"loaded": 2, "failed": 4}')  # pylint: disable=protected-access
        stale = dlg.map.tiles_missing()
        dlg.map._on_tiles(serial, "")  # pylint: disable=protected-access
        dlg.map._on_tiles(serial, '{"loaded": 2, "failed": 4}')  # pylint: disable=protected-access
        check(missing and stale and not dlg.map.tiles_missing() and not dlg.lbl_tiles.isVisibleTo(dlg)
              and not dlg.map._tiles_timer.isActive(),  # pylint: disable=protected-access
              "tile counters: failed and none loaded -> missing; an old page or no answer is "
              "ignored; a loaded tile -> not missing, reading stops")
        dlg.reject()
        dlg.deleteLater()
    finally:
        places.ready = real_ready
        location_dialog._LIST_WAIT_S = real_wait  # pylint: disable=protected-access
        location_map.LocationMap.setHtml = original
        settings.save({"language": language})


# -- T3: New project waits for the pre-warm --------------------------------------------------
class _PrewarmHost(QWidget):
    """Stands in for the app window: counts the waits for the start-up pre-warm."""

    def __init__(self):
        super().__init__()
        self.waits = []  # map_only of each wait

    def wait_for_prewarm(self, map_only=False):
        self.waits.append(map_only)


def check_prewarm_wait():
    host = _PrewarmHost()
    dlg = NewProjectDialog(host)
    original_exec = location_dialog.LocationDialog.exec
    original_html = location_map.LocationMap.setHtml
    location_dialog.LocationDialog.exec = lambda window: 0
    location_map.LocationMap.setHtml = fake_set_html
    try:
        dlg.btn_map.click()
    finally:
        location_dialog.LocationDialog.exec = original_exec
        location_map.LocationMap.setHtml = original_html
    check(host.waits == [True], f"Choose on map… waits for the pre-warm's map packages only ({host.waits})")
    dlg.deleteLater()
    host.deleteLater()


# -- T3: basemap, offline use capped at stale-if-error -----------------------------------------
def _put_tile(cache, url, expired_days, data=b"tile"):
    meta = QNetworkCacheMetaData()
    meta.setUrl(url)
    meta.setSaveToDisk(True)
    if expired_days is not None:
        meta.setExpirationDate(QDateTime.currentDateTimeUtc().addDays(-expired_days))
    meta.setRawHeaders([(QByteArray(b"Content-Type"), QByteArray(b"image/png"))])
    meta.setAttributes({QNetworkRequest.Attribute.HttpStatusCodeAttribute: 200})
    device = cache.prepare(meta)
    device.write(data)
    cache.insert(device)


def _png_tile():
    from PySide6.QtCore import QBuffer, QIODevice  # pylint: disable=import-outside-toplevel
    from PySide6.QtGui import QColor, QImage  # pylint: disable=import-outside-toplevel

    image = QImage(256, 256, QImage.Format.Format_RGBA8888)
    image.fill(QColor(180, 180, 180))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


class _OneTilePlan:
    """Stands in for ``basemap._plan``: a view of one tile."""

    def keys(self):
        return [(18, 139568, 90839)]


def _loader_offline(cache, expired_days):
    """A BasemapLoader request of one cached tile, the tile server unreachable: the images
    it emits (``_assemble`` replaced by the tiles it got)."""
    key = _OneTilePlan().keys()[0]
    _put_tile(cache, basemap.tile_url(*key), expired_days, _png_tile())
    loader = basemap.BasemapLoader()
    got, done = [], []
    loader.ready.connect(lambda image: got.append(image))
    loader.finished.connect(lambda: done.append(True))
    loader.request((0, 1, 0, 1), None, 100)
    immediate = list(got)
    wait_for(lambda: bool(done), 15.0)
    loader.deleteLater()
    return immediate, got


def check_basemap_stale():
    cache = QNetworkDiskCache()
    cache.setCacheDirectory(tempfile.mkdtemp(prefix="tiles_", dir=os.environ["OPTIGEOS_DATA_DIR"]))
    urls = {name: QUrl(f"https://tile.example.invalid/{name}.png")
            for name in ("six", "eight", "open", "absent")}
    _put_tile(cache, urls["six"], 6)
    _put_tile(cache, urls["eight"], 8)
    _put_tile(cache, urls["open"], None)
    usable = {name: basemap._stale_usable(cache, url)  # pylint: disable=protected-access
              for name, url in urls.items()}
    check(basemap.STALE_IF_ERROR_S == 7 * 24 * 3600
          and usable == {"six": True, "eight": False, "open": True, "absent": False}
          and not basemap._stale_usable(None, urls["six"]),  # pylint: disable=protected-access
          f"basemap: a cached tile is shown offline up to 7 days after its expiry {usable}")

    # the loader: an old tile is not shown before the server answered, nor after it failed
    saved = (basemap.TILE_URL, basemap._plan, basemap._assemble)  # pylint: disable=protected-access
    basemap.TILE_URL = f"http://127.0.0.1:{_closed_port()}/{{z}}/{{x}}/{{y}}.png"
    basemap._plan = lambda *args, **kwargs: _OneTilePlan()  # pylint: disable=protected-access
    basemap._assemble = lambda plan, tiles: dict(tiles)  # pylint: disable=protected-access
    try:
        for days in (3, 10):
            tiles = QNetworkDiskCache(basemap.network())
            folder = tempfile.mkdtemp(prefix="tiles_", dir=os.environ["OPTIGEOS_DATA_DIR"])
            tiles.setCacheDirectory(folder)
            basemap.network().setCache(tiles)
            immediate, got = _loader_offline(tiles, days)
            shown = [image for image in got if image and all(v is not None for v in image.values())]
            if days == 3:
                check(len(immediate) == 1 and len(shown) == 1,
                      f"loader, tile expired 3 days, server unreachable: shown at once "
                      f"({len(got)} image)")
            else:
                check(not immediate and got and not shown,
                      f"loader, tile expired 10 days, server unreachable: not shown ({got})")
    finally:
        # the test caches stay (setCache deletes the cache it replaces)
        basemap.TILE_URL, basemap._plan, basemap._assemble = saved  # pylint: disable=protected-access


# -- settings, summary export, main --------------------------------------------------------
def check_other_files():
    check(settings.DEFAULTS.get("geocoder_url") == geocoder.GEOCODER_URL
          and settings.DEFAULTS.get("soil_map_background") is True,
          "settings defaults: geocoder_url, soil_map_background")
    rows = dict(summary_export._project_rows(  # pylint: disable=protected-access
        {"meta": {"name": "T", "lat": 48.262, "lon": 11.668}}))
    check("48.262000° N, 11.668000° E" in rows.values(),
          f"summary export location row via format_latlon: {rows}")

    path = os.path.join(ROOT, "main.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name ==
            "identify_web_maps") or (isinstance(n, ast.Assign) and any(
                getattr(t, "id", "") == "WEB_USER_AGENT_TOKEN" for t in n.targets))]
    main_fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
    calls = [n for n in ast.walk(main_fn) if isinstance(n, ast.Call)]
    order = [getattr(c.func, "id", getattr(c.func, "attr", "")) for c in calls]
    check(len(keep) == 2 and "identify_web_maps" in order
          and order.index("QApplication") < order.index("identify_web_maps"),
          "main.py: identify_web_maps() after QApplication")
    space = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), path, "exec"), space)  # noqa: S102
    space["identify_web_maps"]()
    space["identify_web_maps"]()
    from PySide6.QtWebEngineCore import QWebEngineProfile  # pylint: disable=import-outside-toplevel

    agent = QWebEngineProfile.defaultProfile().httpUserAgent()
    check(agent.endswith(" OptiGeoS-BHE-Planning-Tool/1.0")
          and agent.count("OptiGeoS-BHE-Planning-Tool/1.0") == 1,
          f"web maps' User-Agent carries the app token once: …{agent[-48:]!r}")


# -- native runs (real screen) ---------------------------------------------------------------
PNG_DIR = None
ONLINE_RECORD = "location_check_online.json"
# which leaflet.js the page runs, and its version
_LEAFLET_JS = (
    "(function () {"
    " var src = Array.prototype.map.call(document.querySelectorAll('script[src]'),"
    " function (s) { return s.src; });"
    " return JSON.stringify({version: window.L ? L.version : null,"
    " leaflet: src.filter(function (u) { return u.indexOf('leaflet.js') >= 0; })});"
    "})()"
)


def _png(widget, name):
    """A picture of one of the app's own windows (never the whole screen)."""
    if PNG_DIR is None or widget is None:
        return
    # the web view composes its frame on its own: let a resize or new tiles reach it first
    wait_for(lambda: False, 1.0)
    os.makedirs(PNG_DIR, exist_ok=True)
    path = os.path.join(PNG_DIR, name)
    widget.grab().save(path)
    print(f"      picture {path}")


def _run_js(view, script, timeout_s=8.0):
    box = []
    view.page().runJavaScript(script, 0, box.append)
    wait_for(lambda: bool(box), timeout_s)
    return box[0] if box else None


def _check_leaflet(view, where):
    try:
        info = json.loads(_run_js(view, _LEAFLET_JS) or "null") or {}
    except ValueError:
        info = {}
    sources = info.get("leaflet") or []
    check(info.get("version") == "1.9.3" and bool(sources)
          and all(src.startswith("file:") for src in sources),
          f"{where}: Leaflet {info.get('version')} from {sources[:1]}")


def _window_enabled(widget):
    import ctypes  # pylint: disable=import-outside-toplevel

    return bool(ctypes.windll.user32.IsWindowEnabled(int(widget.winId())))


def _visible(cls, other_than=None):
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, cls) and widget.isVisible() and widget is not other_than:
            return widget
    return None


def _app_setup():
    """The QApplication as ``main.main`` sets it up (English, the user's text size)."""
    from gui.core.i18n import apply_language  # pylint: disable=import-outside-toplevel
    from gui.core.ui_utils import configure_high_dpi  # pylint: disable=import-outside-toplevel
    from gui.style import load_style, scale_app_font, set_text_size  # pylint: disable=import-outside-toplevel

    configure_high_dpi()
    app = QApplication.instance() or QApplication(sys.argv)
    path = os.path.join(ROOT, "main.py")
    with open(path, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())
    keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name ==
            "identify_web_maps") or (isinstance(n, ast.Assign) and any(
                getattr(t, "id", "") == "WEB_USER_AGENT_TOKEN" for t in n.targets))]
    space = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), path, "exec"), space)  # noqa: S102
    space["identify_web_maps"]()
    from database import initialize  # pylint: disable=import-outside-toplevel

    initialize()
    settings.load()
    settings.save({"language": "en"})
    apply_language()
    app.setStyle("Fusion")
    set_text_size(settings.text_size())
    scale_app_font(app)
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))
    return app


class _Steps:
    """Runs named steps from a 100 ms timer, so that a step may open a modal window (its
    exec() keeps the timer running).  A step returns True when it is done; after its time
    limit, or when it raises, the run jumps to the last step (closing)."""

    def __init__(self, steps):
        self.steps = list(steps)
        self.index = 0
        self.since = time.monotonic()
        self.busy = False
        self.timer = QTimer()
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.since = time.monotonic()
        self.timer.start(100)

    def elapsed(self):
        return time.monotonic() - self.since

    def _advance(self, index):
        self.index = index
        self.since = time.monotonic()

    def _tick(self):
        if self.busy or self.index >= len(self.steps):
            return
        self.busy = True
        name, step, limit = self.steps[self.index]
        try:
            done = step()
        except Exception as exc:  # a broken step must not leave windows open
            check(False, f"{name}: {exc!r}")
            done = None
        finally:
            self.busy = False
        last = len(self.steps) - 1
        if done:
            self._advance(self.index + 1)
        elif done is None or self.elapsed() > limit:
            if done is not None:
                check(False, f"{name}: not done within {limit} s")
            self._advance(last if self.index < last else last + 1)
        if self.index >= len(self.steps):
            self.timer.stop()


def native_online():
    """Start page -> New project -> Choose on map -> click -> Use this location -> Create
    project, then Project details -> Choose on map -> click -> Use -> Save (T2 freeze)."""
    import functools  # pylint: disable=import-outside-toplevel

    from PySide6.QtTest import QTest  # pylint: disable=import-outside-toplevel

    from database.connection import data_directory  # pylint: disable=import-outside-toplevel
    from gui.core.compute_bridge import ComputeBridge  # pylint: disable=import-outside-toplevel

    app = _app_setup()
    import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel
    from gui.windows.app_shell import AppShell  # pylint: disable=import-outside-toplevel

    run_dir = tempfile.mkdtemp(prefix="runs_", dir=os.environ["OPTIGEOS_DATA_DIR"])
    project_window.ComputeBridge = functools.partial(ComputeBridge, run_dir=run_dir)
    shell = AppShell()
    shell.show()
    st = {"pins": [], "start": None}

    def later(func, ms=0):
        QTimer.singleShot(ms, func)

    def open_new_project():
        if steps.elapsed() < 3.0:  # the start page first, as a user sees it
            return False
        later(shell.start_page._new_project)  # pylint: disable=protected-access
        return True

    def form_shown(key):
        def step():
            form = _visible(NewProjectDialog, other_than=st.get("form_old"))
            if form is None:
                return False
            st[key] = form
            st[key + "_hwnd"] = int(form.winId())
            if key == "form":
                form.inp_name.setText("Location check")
            return True
        return step

    def choose_on_map(key):
        def step():
            if steps.elapsed() < 0.8:
                return False
            st["clicked"] = time.monotonic()
            st["pins"] = []
            later(lambda: QTest.mouseClick(st[key].btn_map, Qt.MouseButton.LeftButton))
            return True
        return step

    def map_ready(where):
        def step():
            loc = _visible(location_dialog.LocationDialog)
            if loc is None or loc.map.is_ready() is None:
                return False
            st["loc"] = loc
            if st["start"] is None:  # the first window's view (the offline run opens it again)
                st["start"] = loc.position()
            took = time.monotonic() - st["clicked"]
            check(loc.map.is_ready() is True, f"{where}: the map is ready {took:.1f} s after the click")
            loc.map.pinMoved.connect(lambda a, b: st["pins"].append((a, b)))
            _check_leaflet(loc.map, where)
            return True
        return step

    def click_map(dx, dy):
        def step():
            if steps.elapsed() < 1.5:  # the tiles and the pin first
                return False
            view = st["loc"].map
            proxy = view.focusProxy() or view
            point = QPoint(view.width() // 2 + dx, view.height() // 2 + dy)
            QTest.mouseClick(proxy, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            return True
        return step

    def pin_moved(where, picture):
        def step():
            if not st["pins"]:
                return False
            lat, lon = st["pins"][-1]
            loc = st["loc"]
            check(loc.inp_lat.text() == f"{lat:.6f}" and loc.inp_lon.text() == f"{lon:.6f}",
                  f"{where}: the click moved the pin to {lat:.6f} / {lon:.6f}, the fields follow")
            _png(loc, picture)
            later(lambda: QTest.mouseClick(loc.btn_use, Qt.MouseButton.LeftButton))
            return True
        return step

    def form_kept(key, where):
        def step():
            if _visible(location_dialog.LocationDialog) is not None:
                return False
            form = st[key]
            lat, lon = st["pins"][-1]
            check(form.isVisible() and int(form.winId()) == st[key + "_hwnd"],
                  f"{where}: after 'Use this location' the form is still open, same native window")
            check(form.inp_lat.text() == f"{round(lat, 6):.6f}"
                  and form.inp_lon.text() == f"{round(lon, 6):.6f}",
                  f"{where}: the form holds the pin ({form.inp_lat.text()}, {form.inp_lon.text()})")
            later(lambda: QTest.mouseClick(form.btn_primary, Qt.MouseButton.LeftButton))
            return True
        return step

    def project_open():
        page = shell.project_page
        if page is None or not page.isVisible():
            return False
        lat, lon = st["pins"][-1]
        meta = page.project.get("meta", {})
        check(_window_enabled(shell), "Create project: the project opens, the app window is enabled")
        check(meta.get("lat") == round(lat, 6) and meta.get("lon") == round(lon, 6),
              f"the new project has the pin ({meta.get('lat')}, {meta.get('lon')})")
        st["form_old"] = st["form"]
        later(page.open_project_details)
        return True

    def details_saved():
        if _visible(NewProjectDialog) is not None:
            return False
        lat, lon = st["pins"][-1]
        meta = shell.project_page.project.get("meta", {})
        check(meta.get("lat") == round(lat, 6) and meta.get("lon") == round(lon, 6)
              and _window_enabled(shell),
              f"Project details saved with the new pin ({meta.get('lat')}, {meta.get('lon')}), "
              "the app window is enabled")
        return True

    def close():
        start = st.get("start")
        if start is not None:
            with open(os.path.join(str(data_directory()), ONLINE_RECORD), "w", encoding="utf-8") as handle:
                json.dump({"lat": start[0], "lon": start[1]}, handle)
        for widget in QApplication.topLevelWidgets():
            if isinstance(widget, QDialog) and widget.isVisible():
                widget.reject()
        page = shell.project_page
        if page is not None:
            page._closing_confirmed = True  # pylint: disable=protected-access
        shell.close()
        later(app.quit, 500)
        return True

    steps = _Steps([
        ("open New project", open_new_project, 10),
        ("New project form", form_shown("form"), 15),
        ("Choose on map…", choose_on_map("form"), 5),
        ("New project: location window", map_ready("New project"), 40),
        ("New project: click on the map", click_map(60, 40), 5),
        ("New project: pin", pin_moved("New project", "location_online.png"), 6),
        ("New project: back in the form", form_kept("form", "New project"), 10),
        ("Create project", project_open, 30),
        ("Project details form", form_shown("details"), 15),
        ("Choose on map… (details)", choose_on_map("details"), 5),
        ("Project details: location window", map_ready("Project details"), 40),
        ("Project details: click on the map", click_map(-80, -30), 5),
        ("Project details: pin", pin_moved("Project details", "location_details.png"), 6),
        ("Project details: back in the form", form_kept("details", "Project details"), 10),
        ("Project details: saved", details_saved, 10),
        ("close", close, 5),
    ])
    steps.start()
    QTimer.singleShot(240_000, lambda: (check(False, "native run: global time limit"), app.quit()))
    app.exec()


def native_offline():
    """The location window without internet: cached tiles, the tiles line, suggestions and
    the fallback search (one town, two towns)."""
    from PySide6.QtTest import QTest  # pylint: disable=import-outside-toplevel

    from database.connection import data_directory  # pylint: disable=import-outside-toplevel

    app = _app_setup()
    settings.save({"geocoder_url": f"http://127.0.0.1:{_closed_port()}/search"})
    try:
        record = os.path.join(str(data_directory()), ONLINE_RECORD)
        if os.path.isfile(record):
            with open(record, encoding="utf-8") as handle:
                start = json.load(handle)
            dlg = location_dialog.LocationDialog(None, start["lat"], start["lon"])
            dlg.show()
            wait_for(lambda: dlg.map.is_ready() is not None, 40.0)
            counts = {}

            def tiles():
                try:
                    counts.update(json.loads(_run_js(dlg.map, "JSON.stringify(window.OGTiles || null)") or "{}") or {})
                except ValueError:
                    pass
                return counts.get("loaded", 0) > 0

            wait_for(tiles, 10.0)
            check(dlg.map.is_ready() is True and counts.get("loaded", 0) > 0
                  and not dlg.lbl_tiles.isVisible(),
                  f"offline, the view of the online run: tiles from the disk cache {counts}")
            _png(dlg, "location_offline_cached.png")
            dlg.reject()
            dlg.deleteLater()
        else:
            print("      (no online run in this OPTIGEOS_DATA_DIR: the cache step is left out)")

        dlg = location_dialog.LocationDialog(None, 47.3769, 8.5417)  # Zürich, never seen
        dlg.show()
        started = time.monotonic()
        wait_for(lambda: dlg.map.is_ready() is not None, 40.0)
        check(dlg.map.is_ready() is True,
              f"offline: the map page works ({time.monotonic() - started:.1f} s)")
        _check_leaflet(dlg.map, "offline")
        started = time.monotonic()
        shown = wait_for(dlg.lbl_tiles.isVisible, 8.0)
        check(shown and time.monotonic() - started <= 5.0,
              f"offline, an unseen area: the tiles line after {time.monotonic() - started:.1f} s")
        _png(dlg, "location_offline.png")

        dlg.activateWindow()
        dlg.inp_search.setFocus()
        QTest.keyClicks(dlg.inp_search, "Garch")
        popup = dlg.completer.popup()
        model = dlg.completer.model()
        shown = wait_for(lambda: popup.isVisible() and model.rowCount() > 0, 4.0)
        check(shown and model.stringList()[:1] == ["Garching bei München, Bayern (DE)"],
              f"typing 'Garch' offline: suggestions {model.stringList()[:2]}")
        _png(popup, "location_offline_suggestions.png")
        popup.hide()

        dlg.inp_search.setText("Garching bei München")
        QTest.keyClick(dlg.inp_search, Qt.Key.Key_Return)
        wait_for(lambda: dlg.status_text().startswith("The search service is not available"), 12.0)
        km = geo.distance_km(dlg.position(), GARCHING)
        check(km < 3.0 and dlg.status_text().startswith(
            "The search service is not available. From the offline list"),
            f"Enter offline on 'Garching bei München': pin {km:.2f} km from Garching, "
            f"{dlg.status_text()!r}")
        _png(dlg, "location_offline_fallback.png")

        dlg.inp_search.setText("Garching")
        QTest.keyClick(dlg.inp_search, Qt.Key.Key_Return)
        wait_for(lambda: dlg.status_text().startswith("The search service is not available. 2"), 12.0)
        menu = dlg._menu  # pylint: disable=protected-access
        check(menu is not None and menu.isVisible() and len(menu.actions()) == 2,
              f"Enter offline on 'Garching': a menu of two towns ({dlg.status_text()!r})")
        if menu is not None and menu.actions():
            menu.actions()[0].trigger()
            menu.close()
            km = geo.distance_km(dlg.position(), GARCHING)
            check(km < 3.0, f"the first town chosen: pin {km:.2f} km from Garching")
        dlg.reject()
        dlg.deleteLater()
    finally:
        settings.save({"geocoder_url": geocoder.GEOCODER_URL})
    QCoreApplication.sendPostedEvents()
    app.processEvents()


def main():
    global PNG_DIR
    if "--png" in sys.argv[1:]:
        PNG_DIR = os.path.abspath(sys.argv[sys.argv.index("--png") + 1])
    if NATIVE:
        started = time.monotonic()
        (native_offline if OFFLINE else native_online)()
        print(f"      native run: {time.monotonic() - started:.0f} s")
        print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed")
        sys.stdout.flush()
        # Qt WebEngine's teardown at interpreter exit can stall: leave at once
        os._exit(1 if FAILED else 0)

    app = QApplication.instance() or QApplication(sys.argv)
    from database import initialize  # pylint: disable=import-outside-toplevel

    initialize()
    settings.reload()
    check_geo_location()
    check_geo_distances()
    check_geocoder_pure()
    check_geocoder_network()
    check_places()
    check_location_dialog()
    check_location_offline()
    check_new_project_dialog()
    check_prewarm_wait()
    check_web_assets()
    check_web_profile()
    check_basemap_stale()
    check_other_files()
    # the windows and their pages go before the application (and the map profile)
    for widget in QApplication.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
    del app
    print(f"\n{len(FAILED)} failed" if FAILED else "\nall checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
