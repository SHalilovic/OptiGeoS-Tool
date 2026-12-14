# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""The background map under the ground temperature maps (batch T2): OpenStreetMap tiles in
the run's own metric frame.

Both results windows draw the ground temperature map with Matplotlib
(:func:`gui.core.plots.draw_soil_map`); this module gives them the map under it:

* **Tiles** come from :data:`TILE_URL` through one shared ``QNetworkAccessManager``
  (:func:`network`): the system proxy configuration (PAC files included), the
  identifying :data:`USER_AGENT` the OSM tile policy asks for, and a
  ``QNetworkDiskCache`` of :data:`CACHE_MB` in the user data folder
  (``database.connection.data_directory() / "tile_cache"``; it can be deleted at any
  time).  HTTP caching applies (fresh tiles come from the cache, expired ones are
  revalidated); when the network fails, a tile seen before is taken from the cache up to
  :data:`STALE_IF_ERROR_S` (7 days) after it expired, the ``stale-if-error`` time
  tile.openstreetmap.org sends, so maps seen in the last days also show offline (the OSM
  tile policy: honour Cache-Control, no offline use beyond it).
* **Placement**: the mosaic of the tiles is drawn through an affine transform from tile
  pixels to the run frame (:class:`BasemapImage`), fitted on a 5 x 5 grid of the view
  (residual of millimetres to centimetres).  The axes stay the run's x/y in metres, so
  the map is turned by the grid convergence of the run's UTM zone (about 2°).
* **Zoom**: the smallest zoom whose tile pixels are not coarser than the screen's
  (:func:`zoom_for`, between :data:`MIN_ZOOM` and :data:`MAX_ZOOM`), at most
  :data:`MAX_TILES` tiles per view.
* **Switch**: the user setting :data:`SETTING_KEY` (default :data:`DEFAULT_ON`), shared
  by both windows; :func:`set_background_on` saves it and tells every open map
  (:func:`notifier`).  No tile is requested while it is off.

:class:`BasemapLoader` requests a view asynchronously (GUI thread); :func:`load_blocking`
waits for one (the report).  The frame helpers :func:`lonlat_to_metric` (the inverse of
``gui_adapter.metric_to_lonlat``) and :func:`area_rings_in_frame` (the available area of a
system in the run frame) serve the maps and the report.

Everything here runs in the GUI thread: the disk cache is not shared across threads.
"""

from __future__ import annotations

import functools
import logging
import math
import time
from dataclasses import dataclass
from typing import Optional

import numpy as np
from PySide6.QtCore import QCoreApplication, QDateTime, QEventLoop, QObject, QTimer, QUrl, Signal
from PySide6.QtGui import QImage
from PySide6.QtNetwork import (
    QNetworkAccessManager,
    QNetworkDiskCache,
    QNetworkProxyFactory,
    QNetworkReply,
    QNetworkRequest,
)

_log = logging.getLogger(__name__)

#: the user setting of the switch "Background map" (both results windows)
SETTING_KEY = "soil_map_background"
DEFAULT_ON = True
#: where the tiles come from (a module attribute: checks point it at a closed port)
TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
#: the User-Agent of the app's network requests (the same text as ``geocoder.USER_AGENT``)
USER_AGENT = "OptiGeoS-BHE-Planning-Tool/1.0 (desktop application)"
MIN_ZOOM, MAX_ZOOM, MAX_TILES, CACHE_MB = 12, 19, 64, 100
#: a tile request is given up after this long without data [ms]
TIMEOUT_MS = 10_000
#: the folder of the tile cache in the user data folder
CACHE_FOLDER = "tile_cache"
#: how long after its expiry a cached tile may still be shown [s]: the ``stale-if-error``
#: time of tile.openstreetmap.org (7 days)
STALE_IF_ERROR_S = 7 * 24 * 3600

TILE_PX = 256
#: ground resolution at the equator at zoom 0 [m per tile pixel] (Web Mercator)
_EQUATOR_M_PER_PX = 156543.03392
_MAX_LAT = 85.05112878
#: the points of the view the tile range and the affine fit are taken from (n x n)
_FIT_GRID = 5
#: a muted map: this much of the colour stays, then it is lightened (1 - 0.82 (1 - rgb))
_COLOUR_KEPT = 0.3
_LIGHTEN = 0.82

_NETWORK: Optional[QNetworkAccessManager] = None
_NOTIFIER = None


# ---------------------------------------------------------------------------
# the setting
# ---------------------------------------------------------------------------
class _Notifier(QObject):
    """``changed(on)``: the switch "Background map" was set (in any window)."""

    changed = Signal(bool)


def notifier() -> QObject:
    """The object whose ``changed(bool)`` tells every open map that the switch changed."""
    global _NOTIFIER
    if _NOTIFIER is None:
        _NOTIFIER = _Notifier()
    return _NOTIFIER


def background_on() -> bool:
    """The switch "Background map" as the user left it (default :data:`DEFAULT_ON`)."""
    try:
        from gui.core import settings

        value = settings.get(SETTING_KEY, DEFAULT_ON)
    except Exception:  # no settings store (a check, a broken database): the default
        return DEFAULT_ON
    if value is None:
        return DEFAULT_ON
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no", "off")
    return bool(value)


def set_background_on(on: bool) -> None:
    """Save the switch for this user and tell every open map (``notifier().changed``)."""
    on = bool(on)
    try:
        from gui.core import settings

        settings.save({SETTING_KEY: on})
    except Exception:  # the switch still applies for this session
        _log.warning("the background map setting could not be saved", exc_info=True)
    notifier().changed.emit(on)


# ---------------------------------------------------------------------------
# network and cache
# ---------------------------------------------------------------------------
def _cache_directory() -> str:
    from database.connection import data_directory

    folder = data_directory() / CACHE_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder)


def _forget_network(*_args) -> None:
    global _NETWORK
    _NETWORK = None


def network() -> QNetworkAccessManager:
    """The shared network access of the tiles (GUI thread): the system proxy
    configuration, a disk cache of :data:`CACHE_MB` in the user data folder."""
    global _NETWORK
    if _NETWORK is None:
        # Windows: WinHTTP with PAC files and WPAD, as the browser of the user
        QNetworkProxyFactory.setUseSystemConfiguration(True)
        manager = QNetworkAccessManager(QCoreApplication.instance())
        cache = QNetworkDiskCache(manager)
        try:
            cache.setCacheDirectory(_cache_directory())
        except OSError:
            _log.warning("the tile cache folder could not be made", exc_info=True)
        cache.setMaximumCacheSize(CACHE_MB * 1024 * 1024)
        manager.setCache(cache)
        manager.destroyed.connect(_forget_network)
        _NETWORK = manager
    return _NETWORK


def tile_cache():
    """The cache of :func:`network` (a ``QNetworkDiskCache``; None without one)."""
    return network().cache()


def tile_url(z: int, x: int, y: int) -> QUrl:
    """The address of tile (``z``, ``x``, ``y``) (from :data:`TILE_URL` as it is now)."""
    return QUrl(TILE_URL.format(z=int(z), x=int(x), y=int(y)))


def _cached_image(cache, url: QUrl) -> Optional[QImage]:
    """The tile ``url`` from the disk cache (expired or not); None when it is not there."""
    if cache is None:
        return None
    device = cache.data(url)
    if device is None:
        return None
    try:
        data = device.readAll()
    finally:
        device.close()
    return _decoded(data)


def _is_fresh(cache, url: QUrl) -> bool:
    """The cache holds ``url`` and it has not expired yet (no request needed)."""
    if cache is None:
        return False
    meta = cache.metaData(url)
    if not meta.isValid():
        return False
    expires = meta.expirationDate()
    return expires.isValid() and expires > QDateTime.currentDateTimeUtc()


def _stale_usable(cache, url: QUrl) -> bool:
    """The cache holds ``url`` and it may still be shown when the network fails: it has
    no expiry date, or it expired less than :data:`STALE_IF_ERROR_S` ago."""
    if cache is None:
        return False
    meta = cache.metaData(url)
    if not meta.isValid():
        return False
    expires = meta.expirationDate()
    if not expires.isValid():
        return True
    return expires > QDateTime.currentDateTimeUtc().addSecs(-STALE_IF_ERROR_S)


def _decoded(data) -> Optional[QImage]:
    image = QImage()
    if data is None or not image.loadFromData(data) or image.isNull():
        return None
    if image.width() != TILE_PX or image.height() != TILE_PX:
        image = image.scaled(TILE_PX, TILE_PX)
    return image


def _rgba(image: QImage) -> np.ndarray:
    """``(256, 256, 4)`` uint8 of a tile."""
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    width, height = image.width(), image.height()
    line = image.bytesPerLine()
    buffer = np.frombuffer(image.constBits(), dtype=np.uint8, count=line * height)
    return buffer.reshape(height, line)[:, : width * 4].reshape(height, width, 4).copy()


# ---------------------------------------------------------------------------
# tile maths (Web Mercator)
# ---------------------------------------------------------------------------
def lonlat_to_px(lon, lat, z):
    """Global pixel coordinates (``x`` east, ``y`` south) of lon/lat at zoom ``z``."""
    size = TILE_PX * 2.0**z
    lat = np.clip(np.asarray(lat, dtype=float), -_MAX_LAT, _MAX_LAT)
    phi = np.radians(lat)
    x = (np.asarray(lon, dtype=float) + 180.0) / 360.0 * size
    y = (1.0 - np.log(np.tan(phi) + 1.0 / np.cos(phi)) / math.pi) / 2.0 * size
    return x, y


def px_to_lonlat(x, y, z):
    """The inverse of :func:`lonlat_to_px`: ``(lon, lat)`` of global pixel coordinates."""
    size = TILE_PX * 2.0**z
    lon = np.asarray(x, dtype=float) / size * 360.0 - 180.0
    lat = np.degrees(np.arctan(np.sinh(math.pi * (1.0 - 2.0 * np.asarray(y, dtype=float) / size))))
    return lon, lat


def tile_of(lon, lat, z) -> tuple:
    """``(x, y)`` of the tile holding lon/lat at zoom ``z``."""
    x, y = lonlat_to_px(lon, lat, z)
    last = 2**z - 1
    return int(min(max(math.floor(float(x) / TILE_PX), 0), last)), int(
        min(max(math.floor(float(y) / TILE_PX), 0), last)
    )


def ground_resolution(lat, z) -> float:
    """Metres per tile pixel at latitude ``lat`` and zoom ``z``."""
    return _EQUATOR_M_PER_PX * math.cos(math.radians(float(lat))) / 2.0**z


def _tiles_estimate(view, lat, z) -> int:
    """About how many tiles a view (``(x0, x1, y0, y1)`` [m]) needs at zoom ``z`` (each side
    one more for a view that straddles tile edges or is turned a little)."""
    x0, x1, y0, y1 = view
    tile_m = TILE_PX * ground_resolution(lat, z)
    across = math.ceil(abs(x1 - x0) / tile_m) + 1
    down = math.ceil(abs(y1 - y0) / tile_m) + 1
    return across * down


def zoom_for(view, px_width, lat, dpr=1.0) -> int:
    """The zoom for a view ``(x0, x1, y0, y1)`` [m] drawn ``px_width`` pixels wide (times
    ``dpr``): the smallest zoom in [:data:`MIN_ZOOM`, :data:`MAX_ZOOM`] whose ground
    resolution is not coarser than the screen's, one less while the view would need more
    than :data:`MAX_TILES` tiles."""
    x0, x1 = float(view[0]), float(view[1])
    target = abs(x1 - x0) / max(1.0, float(px_width) * float(dpr or 1.0))
    zoom = MAX_ZOOM
    for z in range(MIN_ZOOM, MAX_ZOOM + 1):
        if ground_resolution(lat, z) <= target:
            zoom = z
            break
    while zoom > MIN_ZOOM and _tiles_estimate(view, lat, zoom) > MAX_TILES:
        zoom -= 1
    return zoom


# ---------------------------------------------------------------------------
# frames
# ---------------------------------------------------------------------------
@functools.lru_cache(maxsize=8)
def _from_lonlat(crs: str):
    from pyproj import Transformer

    return Transformer.from_crs("EPSG:4326", crs, always_xy=True)


def lonlat_to_metric(lonlat, georef=None) -> np.ndarray:
    """(N, 2) lon/lat to (N, 2) metres of a run's frame: the inverse of
    ``gui_adapter.metric_to_lonlat``.  ``georef`` (a result's ``metadata["georef"]``):
    ``{"crs", "offset"}``; without it (older results) metres around the project location
    (``geo.latlon_to_metres``), as ``metric_to_lonlat`` places them."""
    ll = np.asarray(lonlat, dtype=float).reshape(-1, 2)
    if not georef:
        from gui.core import geo

        if not len(ll):
            return np.zeros((0, 2))
        return np.array([geo.latlon_to_metres(lat, lon) for lon, lat in ll], dtype=float)
    ox, oy = (float(v) for v in georef["offset"])
    x, y = _from_lonlat(str(georef["crs"])).transform(ll[:, 0], ll[:, 1])
    return np.column_stack([np.asarray(x, dtype=float) - ox, np.asarray(y, dtype=float) - oy])


def _frame_to_lonlat(xy, georef) -> np.ndarray:
    from gui.core import gui_adapter

    return gui_adapter.metric_to_lonlat(xy, georef)


def area_rings_in_frame(array_states, georef) -> list:
    """The available area of a system (``array_states["config"]``) in a run's frame:
    closed (N, 2) rings, the outer rings and the holes of every part
    (``geo.area_parts``); ``[]`` without an area."""
    from gui.core import geo

    config = (array_states or {}).get("config") or {}
    rings = []
    for part in geo.area_parts(config) or []:
        for ring in part or []:
            try:
                lonlat = [[float(point[1]), float(point[0])] for point in ring]
            except (TypeError, ValueError, IndexError):
                continue
            if len(lonlat) < 3:
                continue
            xy = lonlat_to_metric(lonlat, georef)
            if not np.all(np.isfinite(xy)):
                continue
            if not np.allclose(xy[0], xy[-1]):
                xy = np.vstack([xy, xy[:1]])
            rings.append(xy)
    return rings


# ---------------------------------------------------------------------------
# the image
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class BasemapImage:
    """A background map for a view of a run frame.

    ``rgba``: (H, W, 4) float 0..1, already muted (alpha 0 where a tile is missing);
    ``to_frame``: (3, 3) affine, image pixel (col, row, 1) (the corner of pixel (0, 0) at
    (0, 0), Matplotlib's ``extent=(0, W, H, 0)``) to run frame (x, y, 1) [m]; ``zoom``;
    ``view``: ``(x0, x1, y0, y1)`` [m, run frame] it was made for; ``complete``: every
    tile was there; ``residual_m``: the largest error of the affine fit on the view.
    """

    rgba: np.ndarray
    to_frame: np.ndarray
    zoom: int
    view: tuple
    complete: bool
    residual_m: float


@dataclass
class _Plan:
    """The tiles of a view: zoom, tile ranges, and the view's grid in frame and lon/lat."""

    zoom: int
    xs: range
    ys: range
    frame: np.ndarray
    lonlat: np.ndarray
    view: tuple

    def keys(self):
        return [(self.zoom, x, y) for y in self.ys for x in self.xs]


def _plan(view, georef, px_width, dpr=1.0) -> Optional[_Plan]:
    """The tiles of ``view`` (None: the view cannot be placed, or needs too many tiles
    even at :data:`MIN_ZOOM`)."""
    try:
        x0, x1, y0, y1 = (float(v) for v in view)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (x0, x1, y0, y1)) or x1 <= x0 or y1 <= y0:
        return None
    gx, gy = np.meshgrid(np.linspace(x0, x1, _FIT_GRID), np.linspace(y0, y1, _FIT_GRID))
    frame = np.column_stack([gx.ravel(), gy.ravel()])
    try:
        lonlat = np.asarray(_frame_to_lonlat(frame, georef), dtype=float).reshape(-1, 2)
    except Exception:
        _log.warning("the view of the map could not be placed", exc_info=True)
        return None
    if not np.all(np.isfinite(lonlat)):
        return None
    lat = float(np.mean(lonlat[:, 1]))
    zoom = zoom_for((x0, x1, y0, y1), px_width, lat, dpr)
    while True:
        px, py = lonlat_to_px(lonlat[:, 0], lonlat[:, 1], zoom)
        last = 2**zoom - 1
        xs = range(max(0, int(px.min() // TILE_PX)), min(last, int(px.max() // TILE_PX)) + 1)
        ys = range(max(0, int(py.min() // TILE_PX)), min(last, int(py.max() // TILE_PX)) + 1)
        if len(xs) * len(ys) <= MAX_TILES:
            return _Plan(zoom, xs, ys, frame, lonlat, (x0, x1, y0, y1))
        if zoom <= MIN_ZOOM:
            return None
        zoom -= 1


def _muted(rgba: np.ndarray) -> np.ndarray:
    """A quieter map: most of the colour taken out, a little lighter (float32 0..1)."""
    out = rgba.astype(np.float32) / 255.0
    rgb = out[..., :3]
    grey = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2])[..., None]
    rgb = _COLOUR_KEPT * rgb + (1.0 - _COLOUR_KEPT) * grey
    out[..., :3] = 1.0 - _LIGHTEN * (1.0 - rgb)
    return out


def _assemble(plan: _Plan, tiles: dict) -> Optional[BasemapImage]:
    """The image of ``plan`` from ``tiles`` (``{(z, x, y): QImage}``); None without a tile."""
    present = {key: image for key, image in tiles.items() if image is not None}
    if not present:
        return None
    px, py = lonlat_to_px(plan.lonlat[:, 0], plan.lonlat[:, 1], plan.zoom)
    origin_x, origin_y = plan.xs.start * TILE_PX, plan.ys.start * TILE_PX
    width, height = len(plan.xs) * TILE_PX, len(plan.ys) * TILE_PX
    # only the part of the mosaic the view covers (and a pixel more on each side)
    c0 = int(max(0, math.floor(px.min() - origin_x) - 1))
    c1 = int(min(width, math.ceil(px.max() - origin_x) + 1))
    r0 = int(max(0, math.floor(py.min() - origin_y) - 1))
    r1 = int(min(height, math.ceil(py.max() - origin_y) + 1))
    if c1 <= c0 or r1 <= r0:
        return None
    mosaic = np.zeros((r1 - r0, c1 - c0, 4), dtype=np.uint8)
    for (_z, x, y), image in present.items():
        top = (y - plan.ys.start) * TILE_PX - r0
        left = (x - plan.xs.start) * TILE_PX - c0
        rows = slice(max(0, top), min(r1 - r0, top + TILE_PX))
        cols = slice(max(0, left), min(c1 - c0, left + TILE_PX))
        if rows.start >= rows.stop or cols.start >= cols.stop:
            continue
        tile = _rgba(image)
        mosaic[rows, cols] = tile[rows.start - top : rows.stop - top, cols.start - left : cols.stop - left]
    # the affine from image pixels (corner-based) to the run frame, fitted on the view
    design = np.column_stack([px - origin_x - c0, py - origin_y - r0, np.ones(len(px))])
    coef, *_ = np.linalg.lstsq(design, plan.frame, rcond=None)
    residual = float(np.abs(design @ coef - plan.frame).max())
    to_frame = np.array(
        [[coef[0, 0], coef[1, 0], coef[2, 0]], [coef[0, 1], coef[1, 1], coef[2, 1]], [0.0, 0.0, 1.0]]
    )
    complete = all(tiles.get(key) is not None for key in plan.keys())
    return BasemapImage(_muted(mosaic), to_frame, plan.zoom, plan.view, complete, residual)


# ---------------------------------------------------------------------------
# loading
# ---------------------------------------------------------------------------
class _Job:
    """One request of a :class:`BasemapLoader`."""

    def __init__(self, number, plan):
        self.number = number
        self.plan = plan
        self.tiles = {}  # (z, x, y) -> QImage or None
        self.replies = {}  # QNetworkReply -> key
        self.emitted = False  # ready() was emitted for this job
        self.changed = False  # a tile arrived that the emitted image does not have


class BasemapLoader(QObject):
    """Loads the background map of a view (GUI thread).

    :meth:`request` assembles the tiles the disk cache holds at once (all there:
    ``ready(image)`` right away), then asks the network for the missing and expired ones
    (a failed request is repeated once from the cache, even expired); when the last reply
    is in, ``ready`` is emitted again if anything changed, ``ready(None)`` when no tile
    is available at all.  A newer request (or :meth:`cancel`) drops the older one.
    """

    ready = Signal(object)
    #: the current request is done (every reply in, or given up)
    finished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._number = 0
        self._job: Optional[_Job] = None

    def busy(self) -> bool:
        """A request waits for replies."""
        return self._job is not None and bool(self._job.replies)

    def request(self, view, georef, px_width, dpr=1.0) -> None:
        """Load the map of ``view`` (``(x0, x1, y0, y1)`` [m] in the frame ``georef``),
        drawn ``px_width`` pixels wide (times ``dpr``)."""
        self.cancel()
        self._number += 1
        plan = _plan(view, georef, px_width, dpr)
        if plan is None:
            self.ready.emit(None)
            self.finished.emit()
            return
        job = _Job(self._number, plan)
        self._job = job
        cache = tile_cache()
        wanted = []
        for key in plan.keys():
            url = tile_url(*key)
            # a tile expired longer than STALE_IF_ERROR_S is not shown before the server
            # answered (it is revalidated or fetched like a missing one)
            image = _cached_image(cache, url) if _stale_usable(cache, url) else None
            if image is not None:
                job.tiles[key] = image
            if image is None or not _is_fresh(cache, url):
                wanted.append(key)
        if len(job.tiles) == len(plan.keys()):
            job.emitted = True
            self.ready.emit(_assemble(plan, job.tiles))
        if self._job is not job:  # a receiver asked for another view meanwhile
            return
        for key in wanted:
            self._send(job, key, from_cache=False)
        if not job.replies:
            self._finish(job)

    def cancel(self) -> None:
        """Drop the current request (its replies are aborted, nothing more is emitted)."""
        job, self._job = self._job, None
        if job is None:
            return
        for reply in list(job.replies):
            try:
                reply.abort()
            except RuntimeError:  # deleted already
                pass
        job.replies.clear()

    def partial(self) -> Optional[BasemapImage]:
        """The image of the tiles the current request has so far (None: none)."""
        job = self._job
        return None if job is None else _assemble(job.plan, job.tiles)

    def _send(self, job, key, *, from_cache):
        request = QNetworkRequest(tile_url(*key))
        request.setHeader(QNetworkRequest.KnownHeaders.UserAgentHeader, USER_AGENT)
        request.setTransferTimeout(TIMEOUT_MS)
        request.setAttribute(
            QNetworkRequest.Attribute.CacheLoadControlAttribute,
            QNetworkRequest.CacheLoadControl.AlwaysCache
            if from_cache
            else QNetworkRequest.CacheLoadControl.PreferNetwork,
        )
        reply = network().get(request)
        job.replies[reply] = key
        reply.finished.connect(
            functools.partial(self._on_reply, job.number, key, reply, from_cache)
        )

    def _on_reply(self, number, key, reply, from_cache):
        job = self._job
        try:
            if job is None or job.number != number or reply not in job.replies:
                return
            del job.replies[reply]
            image = None
            if reply.error() == QNetworkReply.NetworkError.NoError:
                image = _decoded(reply.readAll())
            if image is None:
                url = tile_url(*key)
                if not from_cache and _stale_usable(tile_cache(), url):
                    # offline (or the server failed): the tile seen before, also when it
                    # expired less than STALE_IF_ERROR_S ago
                    self._send(job, key, from_cache=True)
                    return
                if key not in job.tiles:
                    job.tiles[key] = None
            else:
                fresh = not bool(
                    reply.attribute(QNetworkRequest.Attribute.SourceIsFromCacheAttribute)
                )
                if job.tiles.get(key) is None or fresh:
                    job.changed = True
                job.tiles[key] = image
            if not job.replies:
                self._finish(job)
        finally:
            reply.deleteLater()

    def _finish(self, job):
        if self._job is not job:
            return
        if not job.emitted or job.changed:
            job.emitted = True
            job.changed = False
            self.ready.emit(_assemble(job.plan, job.tiles))
        if self._job is job:
            self.finished.emit()


def load_blocking(view, georef, px_width, *, timeout_s=8.0, dpr=1.0) -> Optional[BasemapImage]:
    """The background map of ``view`` (as :meth:`BasemapLoader.request`), waiting at most
    ``timeout_s`` seconds (GUI thread; user input is not processed meanwhile).  After the
    timeout the tiles that arrived so far; None when no tile is available."""
    loader = BasemapLoader()
    got = {"image": None, "done": False}
    loop = QEventLoop()

    def on_ready(image):
        got["image"] = image

    def on_finished():
        got["done"] = True
        loop.quit()

    loader.ready.connect(on_ready)
    loader.finished.connect(on_finished)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    started = time.perf_counter()
    loader.request(view, georef, px_width, dpr)
    if not got["done"]:
        timer.start(int(max(0.0, float(timeout_s)) * 1000))
        loop.exec(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        timer.stop()
    if not got["done"]:
        partial = loader.partial()
        if partial is not None:
            got["image"] = partial
        _log.info("background map: gave up after %.1f s", time.perf_counter() - started)
    loader.cancel()
    loader.deleteLater()
    return got["image"]
