# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the ground temperature map view of both results windows (batch T2):
the map panel, its OpenStreetMap background and the page layout.

    python test/checks/soil_map_view_check.py

It never contacts the internet: the tiles are asked from a closed local port
(``basemap.TILE_URL``), the "Borehole layout" tab of the results window (a web map) is not
drawn, and the tile cache and the settings live in a new folder inside
``OPTIGEOS_DATA_DIR`` (default: the system temp folder).  About 30 s, of which the S1
simulation takes about 10 s.  It asserts:

1. tile maths: the tile of Garching (48.2620 N, 11.6680 E) at zoom 18 is (139568, 90839);
   ``zoom_for`` gives 18 for a 340 m view on 700 px; no view needs more than
   ``MAX_TILES`` tiles;
2. frame round trip: ``lonlat_to_metric(metric_to_lonlat(xy, g), g)`` gives ``xy`` back
   within 1 mm, with S1's georeference and without one;
3. affine: synthetic tiles put into the disk cache as expired, the network unreachable:
   the image is complete, the fit's residual under 0.05 m, and a marked tile pixel lands
   within 0.5 m of its lon/lat in the run frame; with one tile missing the cached tiles
   still arrive (the cache fallback after the network failed) and the image is marked
   incomplete;
4. an empty cache without network: ``ready(None)`` within 12 s;
5. drawing (a Gaussian field in S1's frame, a 900 x 500 px figure): the map axes take at
   least 0.8 of the width beside the colour bar, the view is centred on the map (1 %) and
   has the axes' aspect (0.5 %), the colour bar follows the map axes within 3 % of the
   width, the contour alpha is 0.75 over a background and 1 without, the attribution is
   there only with a background and the note only without, an area is a closed line in
   its colour; in the report style every marker lies above the contours and area lines;
6. the setting: default on, saved off survives ``settings.reload()``, the notifier fires
   once;
7. the windows with S1 simulated once (as the stage checks build it): the simulation
   results window at 1500 x 820 shows the whole map canvas inside its visible area, its
   switch mirrors the setting, and toggling it changes the setting and the contour alpha;
   the results window's "Thermal model" tab holds the same panel and no web view, and its
   switch follows the shared setting; with a background image on the map the toolbar's
   cursor text is one line (batch P1, B-02: the image gives no cursor data; a control
   with the image's cursor data on has the second line);
8. map values (batch P1, B-02 / V-08): ``map_value_at`` is the grid value at a grid point,
   the mean of the four corners in the middle of a cell, the change from ``t_soil_base``
   for ``quantity="change"``, and None outside the grid and outside the map's region;
   ``draw_soil_map(quantity="change")``: the levels span nanmin..nanmax of grid - base,
   cooled and warmed ground "RdBu_r" with the norm centred at 0 K, only warmed "Reds",
   only cooled "Blues_r", the colour bar label is ``cbar_label``.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
# the lines contain °: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# a new folder for the settings and the tile cache: the check never reads or changes the
# user's settings, and starts with an empty cache
_BASE = os.environ.get("OPTIGEOS_DATA_DIR") or os.path.join(tempfile.gettempdir(), "optigeos_checks")
os.makedirs(_BASE, exist_ok=True)
DATA_DIR = tempfile.mkdtemp(prefix="soil_map_view_", dir=_BASE)
os.environ["OPTIGEOS_DATA_DIR"] = DATA_DIR
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402

import run_checks  # noqa: E402  (the project is read and simulated as the stage checks do)

FAILED = []
GARCHING = (48.2620, 11.6680)  # lat, lon
CLOSED_PORT_URL = "http://127.0.0.1:9/{z}/{x}/{y}.png"


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def settle(ms=300):
    from PySide6.QtCore import QCoreApplication

    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def wait_for(loader, timeout_s):
    """Wait until the request started on ``loader`` is done, at most ``timeout_s`` s."""
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    loader.finished.connect(loop.quit)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(int(timeout_s * 1000))
    loop.exec()
    timer.stop()


# ---------------------------------------------------------------------------
# S1, simulated once
# ---------------------------------------------------------------------------
def simulate_s1():
    """``(run, result, states)`` of S1 as the stage checks build it (C28)."""
    from backend.services.simulation_service import run_simulation
    from gui.core import gui_adapter, run_cache

    project = run_checks._load_project(os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    states = run_checks._plant_states(project, "1")
    start, years, operate, plants = run_checks._timeline(project, "1")
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=years, start=start, operate_years=operate, plant_years=plants
    )
    started = time.perf_counter()
    result = run_simulation(cfg)
    print(f"      S1 simulated in {time.perf_counter() - started:.1f} s", flush=True)
    run = run_cache.new_run("simulation", inputs=run_cache.copy_inputs(project))
    run.update(sim=result, array_index=1, array_name="BHE system 1", array_states=states)
    return run, result, states


# ---------------------------------------------------------------------------
# 1 tile maths
# ---------------------------------------------------------------------------
def tile_maths(georef):
    from gui.core import basemap

    lat, lon = GARCHING
    check(basemap.tile_of(lon, lat, 18) == (139568, 90839), "1 the tile of Garching at zoom 18 is (139568, 90839)")
    zoom = basemap.zoom_for((-170.0, 170.0, -100.0, 100.0), 700, lat)
    check(zoom == 18, f"1 zoom_for: a 340 m view on 700 px gives zoom 18 (got {zoom})")
    most, none = 0, 0
    for width in (20.0, 80.0, 340.0, 1500.0, 6000.0, 30000.0):
        for px in (300, 900, 2500, 6000):
            for dpr in (1.0, 2.0):
                plan = basemap._plan((-width / 2, width / 2, -width / 3, width / 3), georef, px, dpr)
                if plan is None:
                    none += 1
                    continue
                most = max(most, len(plan.keys()))
    check(0 < most <= basemap.MAX_TILES, f"1 no view needs more than {basemap.MAX_TILES} tiles (most: {most}, unplaceable: {none})")


# ---------------------------------------------------------------------------
# 2 frame round trip
# ---------------------------------------------------------------------------
def round_trip(georef):
    from gui.core import basemap, gui_adapter

    rng = np.random.default_rng(7)
    xy = rng.uniform(-400.0, 400.0, size=(200, 2))
    back = basemap.lonlat_to_metric(gui_adapter.metric_to_lonlat(xy, georef), georef)
    error = float(np.abs(back - xy).max())
    check(error < 1e-3, f"2 round trip with S1's georeference within 1 mm (max {error:.2e} m)")
    back = basemap.lonlat_to_metric(gui_adapter.metric_to_lonlat(xy, None), None)
    error = float(np.abs(back - xy).max())
    check(error < 1e-3, f"2 round trip without a georeference within 1 mm (max {error:.2e} m)")


# ---------------------------------------------------------------------------
# 3 / 4 tiles from the cache, offline
# ---------------------------------------------------------------------------
def _png(color, mark=None):
    from PySide6.QtCore import QBuffer, QIODevice
    from PySide6.QtGui import QColor, QImage

    image = QImage(256, 256, QImage.Format.Format_RGBA8888)
    image.fill(QColor(*color))
    if mark is not None:
        image.setPixelColor(mark[0], mark[1], QColor(255, 0, 255))
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def _put_expired(cache, url, data):
    from PySide6.QtCore import QByteArray, QDateTime
    from PySide6.QtNetwork import QNetworkCacheMetaData, QNetworkRequest

    meta = QNetworkCacheMetaData()
    meta.setUrl(url)
    meta.setSaveToDisk(True)
    meta.setExpirationDate(QDateTime.currentDateTimeUtc().addDays(-3))
    meta.setLastModified(QDateTime.currentDateTimeUtc().addDays(-40))
    meta.setRawHeaders([(QByteArray(b"Content-Type"), QByteArray(b"image/png")), (QByteArray(b"ETag"), QByteArray(b'"t2"'))])
    meta.setAttributes({QNetworkRequest.Attribute.HttpStatusCodeAttribute: 200})
    device = cache.prepare(meta)
    device.write(data)
    cache.insert(device)


def _fresh_cache():
    from PySide6.QtNetwork import QNetworkDiskCache

    from gui.core import basemap

    cache = QNetworkDiskCache(basemap.network())  # the network owns it (and drops the old one)
    cache.setCacheDirectory(tempfile.mkdtemp(prefix="tiles_", dir=DATA_DIR))
    cache.setMaximumCacheSize(basemap.CACHE_MB * 1024 * 1024)
    basemap.network().setCache(cache)
    return basemap.tile_cache()


def cached_tiles(georef):
    from gui.core import basemap

    view = (-170.0, 170.0, -100.0, 100.0)
    plan = basemap._plan(view, georef, 700)
    keys = plan.keys()
    cache = _fresh_cache()
    # a marked pixel in the tile under the view's centre
    centre_ll = basemap._frame_to_lonlat([[0.0, 0.0]], georef)[0]
    marked = (plan.zoom, *basemap.tile_of(centre_ll[0], centre_ll[1], plan.zoom))
    mark = (101, 157)  # (column, row) in that tile
    for i, key in enumerate(keys):
        shade = 150 + (i % 5) * 20
        _put_expired(cache, basemap.tile_url(*key), _png((shade, shade, shade), mark if key == marked else None))
    loader = basemap.BasemapLoader()
    got = []
    loader.ready.connect(got.append)
    started = time.perf_counter()
    loader.request(view, georef, 700)
    immediate = list(got)
    wait_for(loader, 15)
    print(f"      {len(keys)} tiles at zoom {plan.zoom}; done after {time.perf_counter() - started:.1f} s", flush=True)
    check(len(immediate) == 1 and immediate[0] is not None, "3 every tile in the cache: the image comes at once")
    image = got[-1] if got else None
    check(image is not None and image.complete, "3 expired cached tiles, no network: a complete image")
    check(len(got) == 1, f"3 nothing new after the network failed (images: {len(got)})")
    if image is None:
        return
    check(image.residual_m < 0.05, f"3 affine residual {image.residual_m:.4f} m < 0.05 m")
    rgba = image.rgba
    redness = rgba[..., 0] - rgba[..., 1]
    row, col = np.unravel_index(int(np.argmax(redness)), redness.shape)
    found = image.to_frame @ np.array([col + 0.5, row + 0.5, 1.0])
    px = marked[1] * basemap.TILE_PX + mark[0] + 0.5
    py = marked[2] * basemap.TILE_PX + mark[1] + 0.5
    lon, lat = basemap.px_to_lonlat(px, py, plan.zoom)
    expected = basemap.lonlat_to_metric([[float(lon), float(lat)]], georef)[0]
    distance = float(np.hypot(*(found[:2] - expected)))
    check(redness.max() > 0.1 and distance < 0.5, f"3 the marked pixel lands {distance:.3f} m from its lon/lat (< 0.5 m)")

    # one tile missing: nothing at once; the cached ones come from the cache after the
    # network failed (AlwaysCache), the image is incomplete
    cache = _fresh_cache()
    for i, key in enumerate(keys):
        if key != marked:
            _put_expired(cache, basemap.tile_url(*key), _png((180, 180, 180)))
    got.clear()
    loader.request(view, georef, 700)
    immediate = list(got)
    wait_for(loader, 15)
    image = got[-1] if got else None
    check(not immediate, "3 one tile missing: no image before the network answered")
    opaque = 0.0 if image is None else float((image.rgba[..., 3] > 0.5).mean())
    check(image is not None and not image.complete and opaque > 0.5, f"3 one tile missing: the cached tiles came by the cache fallback, incomplete (opaque {opaque:.0%})")
    loader.deleteLater()


def empty_cache(georef):
    from gui.core import basemap

    _fresh_cache()
    loader = basemap.BasemapLoader()
    got = []
    loader.ready.connect(got.append)
    started = time.perf_counter()
    loader.request((-60.0, 60.0, -40.0, 40.0), georef, 700)
    wait_for(loader, 12)
    seconds = time.perf_counter() - started
    check(got == [None] and seconds < 12.0, f"4 empty cache, no network: ready(None) after {seconds:.1f} s (< 12 s)")
    loader.deleteLater()


# ---------------------------------------------------------------------------
# 5 drawing
# ---------------------------------------------------------------------------
class _Field:
    def __init__(self):
        x = np.linspace(-120.0, 100.0, 89)
        y = np.linspace(-60.0, 90.0, 61)
        self.xv, self.yv = np.meshgrid(x, y)
        self.temp_grid = 12.0 + 2.0 * np.exp(-((self.xv + 10.0) ** 2 + (self.yv - 15.0) ** 2) / 2000.0)
        gx, gy = np.meshgrid(np.linspace(-60.0, 40.0, 4), np.linspace(-20.0, 50.0, 3))
        self.positions = np.column_stack([gx.ravel(), gy.ravel()])
        self.t_soil_base = 12.0
        self.depth_model = {"length": 100.0}


def drawing():
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.colors import same_color
    from matplotlib.figure import Figure

    from gui.core import basemap, plots

    field = _Field()
    ring = np.array([[-80.0, -40.0], [60.0, -40.0], [60.0, 70.0], [-80.0, 70.0]])
    area = plots.MapArea([ring], "#2E7D32", "Available area")
    texts = {"temperature": "Temperature [°C]", "boreholes": "Boreholes", "pilots": "Pilot boreholes", "attribution": "© OpenStreetMap contributors", "basemap_note": "Loading the background map…"}

    def draw(**kwargs):
        fig = Figure(figsize=(9.0, 5.0), dpi=100)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        contours = plots.draw_soil_map(fig, ax, field, texts=texts, title="Ground temperature", areas=[area], **kwargs)
        fig.tight_layout()
        view = plots.fit_map_view(ax, field)
        fig.canvas.draw()
        return fig, ax, contours, view

    fig, ax, contours, view = draw(overlay=True)
    bar = next(a for a in fig.axes if a is not ax)
    width = fig.bbox.width
    check(ax.bbox.width >= 0.8 * (width - bar.bbox.width), f"5 the map axes take {ax.bbox.width / (width - bar.bbox.width):.0%} of the width beside the colour bar (>= 80 %)")
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    cx, cy = (field.xv.min() + field.xv.max()) / 2, (field.yv.min() + field.yv.max()) / 2
    off = max(abs((x0 + x1) / 2 - cx) / (x1 - x0), abs((y0 + y1) / 2 - cy) / (y1 - y0))
    check(off <= 0.01, f"5 the view is centred on the map ({off:.2%} off)")
    aspect = ((x1 - x0) / (y1 - y0)) / (ax.bbox.width / ax.bbox.height)
    check(abs(aspect - 1.0) <= 0.005, f"5 the view has the aspect of the axes box (ratio {aspect:.4f})")
    check(np.allclose(view, (x0, x1, y0, y1)), "5 fit_map_view returns the view it set")
    gap = (bar.bbox.x0 - ax.bbox.x1) / width
    check(0.0 <= gap <= 0.03, f"5 the colour bar follows the map axes ({gap:.1%} of the width)")
    check(abs(contours.get_alpha() - plots.OVERLAY_ALPHA) < 1e-9, "5 contour alpha 0.75 over a background")
    gids = [t.get_gid() for t in ax.texts]
    check(plots.NOTE_GID in gids and plots.ATTRIBUTION_GID not in gids, "5 without a background: the note, no attribution")
    lines = [line for line in ax.lines if same_color(line.get_color(), "#2E7D32")]
    closed = bool(lines) and np.allclose(lines[0].get_xydata()[0], lines[0].get_xydata()[-1])
    check(closed and lines[0].get_label() == "Available area", "5 the area is a closed line in its colour")

    _fig, _ax, contours, _view = draw(overlay=False)
    check(abs((contours.get_alpha() or 1.0) - 1.0) < 1e-9, "5 contour alpha 1 without a background")
    check(not any(t.get_gid() in (plots.NOTE_GID, plots.ATTRIBUTION_GID) for t in _ax.texts), "5 switched off: no note, no attribution")

    # a 10 x 10 px background covering the view: pixel (col, row) -> (x0 + col dx, y1 - row dy)
    dx, dy = (view[1] - view[0]) / 10.0, (view[3] - view[2]) / 10.0
    to_frame = np.array([[dx, 0.0, view[0]], [0.0, -dy, view[3]], [0.0, 0.0, 1.0]])
    image = basemap.BasemapImage(np.ones((10, 10, 4), dtype=np.float32), to_frame, 18, view, True, 0.0)
    _fig, _ax, contours, _view = draw(overlay=True, basemap=image)
    gids = [t.get_gid() for t in _ax.texts]
    check(plots.ATTRIBUTION_GID in gids and plots.NOTE_GID not in gids and plots.has_basemap(_ax), "5 with a background: the attribution, no note")

    # report style with an area: every marker (own crosses, other systems' circles) above the
    # contours and the area lines
    from matplotlib.collections import PathCollection

    own = np.arange(len(field.positions)) < 8
    for mine in (None, own):
        fig = Figure(figsize=(9.0, 5.0), dpi=100)
        FigureCanvasAgg(fig)
        rax = fig.add_subplot(111)
        contours = plots.draw_soil_map(fig, rax, field, texts=dict(texts, own="Own", others="Others"), style=plots.REPORT, areas=[area], own=mine)
        marks = [c.get_zorder() for c in rax.collections if isinstance(c, PathCollection)]
        below = max([contours.get_zorder()] + [line.get_zorder() for line in rax.lines])
        check(len(marks) == (1 if mine is None else 2) and min(marks) > below, f"5 report map with an area{'' if mine is None else ' and other systems'}: markers (zorder {marks}) above contours and area lines ({below})")


# ---------------------------------------------------------------------------
# 6 the setting
# ---------------------------------------------------------------------------
def setting():
    from gui.core import basemap, settings

    settings.reload()
    check(basemap.background_on() is True, "6 the switch is on by default")
    fired = []

    def heard(on):
        fired.append(on)

    basemap.notifier().changed.connect(heard)
    basemap.set_background_on(False)
    settings.reload()
    check(basemap.background_on() is False, "6 switched off, it stays off after settings.reload()")
    check(fired == [False], f"6 the notifier fired once ({fired})")
    basemap.notifier().changed.disconnect(heard)
    basemap.set_background_on(True)


# ---------------------------------------------------------------------------
# 7 the windows
# ---------------------------------------------------------------------------
def windows(run, result, states):
    from PySide6.QtCore import QPoint
    from PySide6.QtWebEngineWidgets import QWebEngineView

    from gui.core import basemap, gui_adapter, plots
    from gui.dialogs import opt_results_dialog
    from gui.dialogs.results_dialog import ResultsDialog, SoilMapPanel

    _fresh_cache()
    dlg = ResultsDialog(None, array_name="BHE system 1", run=run)
    dlg.set_result(result, pilots=gui_adapter.pilot_mask(states))
    dlg.resize(1500, 820)
    dlg.show()
    settle(600)
    dlg.tabs.setCurrentIndex(1)
    settle(900)
    panel = dlg.soil_panel
    viewport = dlg.content_scroll.viewport()
    canvas = panel.canvas
    top = canvas.mapTo(viewport, QPoint(0, 0)).y()
    bottom = canvas.mapTo(viewport, QPoint(0, canvas.height())).y()
    check(canvas.height() > 200 and top >= 0 and bottom <= viewport.height(), f"7 the map canvas ({canvas.width()} x {canvas.height()} px) lies inside the visible area (y {top}..{bottom} of {viewport.height()})")
    ax = panel._ax
    areas = [line for line in ax.lines if str(line.get_label()) == panel.area_label()]
    check(len(areas) == 1, "7 S1's available area is on the map")
    check(basemap.background_on() and panel.chk_background.isChecked(), "7 the switch mirrors the setting (on)")
    check(abs(panel._contours.get_alpha() - plots.OVERLAY_ALPHA) < 1e-9, "7 on: the heat map is drawn at 0.75 over the background")
    cursor_text(panel)

    original = opt_results_dialog.OptResultsDialog._render_positions
    opt_results_dialog.OptResultsDialog._render_positions = lambda self: None  # a web map: not drawn here
    try:
        opt = opt_results_dialog.OptResultsDialog(None, run=run)
        opt.resize(1500, 820)
        opt.show()
        settle(300)
        opt.tabs.setCurrentIndex(2)
        settle(900)
        thermal = opt._tab_widgets["thermal"]
        panels = thermal.findChildren(SoilMapPanel)
        check(len(panels) == 1 and panels[0] is opt.soil_panel, "7 the Thermal model tab holds the map panel")
        check(not thermal.findChildren(QWebEngineView), "7 the Thermal model tab has no web view")
        check(opt.soil_panel.chk_background.isChecked() is True, "7 its switch shows the shared setting (on)")

        panel.chk_background.setChecked(False)
        settle(300)
        check(basemap.background_on() is False, "7 switched off in the simulation results: the setting is off")
        check(abs((panel._contours.get_alpha() or 1.0) - 1.0) < 1e-9, "7 off: the heat map is opaque")
        check(not opt.soil_panel.chk_background.isChecked() and not opt.soil_panel.background_shown(), "7 the results window followed (off)")
        panel.chk_background.setChecked(True)
        settle(300)
        check(basemap.background_on() is True and opt.soil_panel.chk_background.isChecked(), "7 switched on again: both windows on")
        opt.done(0)
    finally:
        opt_results_dialog.OptResultsDialog._render_positions = original
    dlg.done(0)
    settle(200)


def cursor_text(panel):
    """7 (B-02): the toolbar's text over a map with a background image is one line; a
    control with the image's cursor data on (the code before the fix) has two."""
    from matplotlib.backend_bases import MouseEvent

    from gui.core import basemap, plots

    ax = panel._ax
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    dx, dy = (x1 - x0) / 20.0, (y1 - y0) / 20.0
    to_frame = np.array([[dx, 0.0, x0], [0.0, -dy, y1], [0.0, 0.0, 1.0]])
    rgba = np.full((20, 20, 4), 0.9, dtype=np.float32)
    rgba[..., 3] = 1.0
    image = basemap.BasemapImage(rgba, to_frame, 18, (x0, x1, y0, y1), True, 0.0)
    picture = plots.draw_basemap(ax, image, "© OpenStreetMap contributors")
    panel.canvas.draw()
    field = panel.content().field
    middle = (float(np.mean(field.positions[:, 0])), float(np.mean(field.positions[:, 1])))
    px, py = ax.transData.transform(middle)
    message = panel.toolbar._mouse_event_to_message(MouseEvent("motion_notify_event", panel.canvas, px, py))
    check(bool(message) and "\n" not in message, f"7 the cursor text over a map with a background image is one line ({message!r})")
    picture.set_mouseover(True)  # the background image as before the fix
    control = panel.toolbar._mouse_event_to_message(MouseEvent("motion_notify_event", panel.canvas, px, py))
    check("\n" in (control or ""), f"7 control: with the image's cursor data the text has two lines ({control!r})")
    plots.clear_basemap(ax)
    panel.canvas.draw()


# ---------------------------------------------------------------------------
# 8 map values and the change ΔT
# ---------------------------------------------------------------------------
def map_values():
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.colors import TwoSlopeNorm
    from matplotlib.figure import Figure

    from gui.core import plots

    field = _Field()
    grid = field.temp_grid
    i, j = 30, 40
    value = plots.map_value_at(field, field.xv[i, j], field.yv[i, j])
    check(value is not None and abs(value - grid[i, j]) < 1e-9, f"8 map_value_at at a grid point is its value ({value})")
    x = (field.xv[i, j] + field.xv[i, j + 1]) / 2.0
    y = (field.yv[i, j] + field.yv[i + 1, j]) / 2.0
    corners = np.mean([grid[i, j], grid[i, j + 1], grid[i + 1, j], grid[i + 1, j + 1]])
    value = plots.map_value_at(field, x, y)
    check(value is not None and abs(value - corners) < 1e-9, f"8 map_value_at in the middle of a cell is the mean of its corners ({value:.6f} vs {corners:.6f})")
    change = plots.map_value_at(field, x, y, quantity=plots.CHANGE)
    check(change is not None and abs(change - (corners - field.t_soil_base)) < 1e-9, f"8 quantity 'change': the value minus t_soil_base ({change:+.6f} K)")
    outside = [plots.map_value_at(field, *point) for point in ((field.xv.max() + 1.0, 0.0), (0.0, field.yv.min() - 0.5), (1e6, 1e6))]
    check(outside == [None, None, None], f"8 outside the grid: None ({outside})")
    holes = _Field()
    holes.temp_grid = np.where(holes.xv > 50.0, np.nan, holes.temp_grid)
    check(plots.map_value_at(holes, 80.0, 0.0) is None and plots.map_value_at(holes, 20.0, 0.0) is not None, "8 outside the map's region (NaN): None; inside: a value")

    def draw(base):
        mapped = _Field()
        mapped.t_soil_base = base
        fig = Figure(figsize=(9.0, 5.0), dpi=100)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        texts = {"temperature": "Temperature [°C]", "boreholes": "Boreholes", "pilots": "Pilot boreholes"}
        contours = plots.draw_soil_map(fig, ax, mapped, texts=texts, areas=[], quantity=plots.CHANGE, cbar_label="ΔT [K]")
        fig.canvas.draw()
        values = mapped.temp_grid - base
        return fig, ax, contours, float(np.nanmin(values)), float(np.nanmax(values))

    fig, ax, contours, low, high = draw(13.0)  # the grid spans 12 .. 14 °C: both signs
    levels = np.asarray(contours.levels)
    spans = levels[0] <= low < levels[1] and levels[-2] < high <= levels[-1]
    check(spans, f"8 'change' with both signs: the levels {levels[0]:+.3f} .. {levels[-1]:+.3f} span {low:+.3f} .. {high:+.3f} K")
    norm = contours.norm
    check(isinstance(norm, TwoSlopeNorm) and norm.vcenter == 0.0 and abs(float(norm(0.0)) - 0.5) < 1e-9 and contours.get_cmap().name == "RdBu_r", f"8 ... RdBu_r, the norm centred at 0 K ({type(norm).__name__}, {contours.get_cmap().name})")
    bar = next(a for a in fig.axes if a is not ax)
    check(bar.get_ylabel() == "ΔT [K]", f"8 ... the colour bar label is cbar_label ({bar.get_ylabel()!r})")
    _fig, _ax, contours, low, high = draw(12.0)  # all warmed
    levels = np.asarray(contours.levels)
    check(contours.get_cmap().name == "Reds" and levels[0] <= low and levels[-1] >= high, f"8 only warmed: Reds ({contours.get_cmap().name}, {low:+.3f} .. {high:+.3f} K)")
    _fig, _ax, contours, low, high = draw(14.5)  # all cooled
    check(contours.get_cmap().name == "Blues_r" and high <= 0.0, f"8 only cooled: Blues_r ({contours.get_cmap().name}, {low:+.3f} .. {high:+.3f} K)")
    fig = Figure(figsize=(9.0, 5.0), dpi=100)
    FigureCanvasAgg(fig)
    temperature = plots.draw_soil_map(fig, fig.add_subplot(111), _Field(), texts={"temperature": "T"})
    check(temperature.get_cmap().name == "RdYlBu_r", "8 the default quantity is the temperature (RdYlBu_r, as before)")


def main():
    app = run_checks._setup()
    from gui.core import basemap

    basemap.TILE_URL = CLOSED_PORT_URL
    started = time.perf_counter()
    run, result, states = simulate_s1()
    georef = (result.metadata or {}).get("georef")
    check(bool(georef), f"S1 has a georeference ({georef})")
    tile_maths(georef)
    round_trip(georef)
    cached_tiles(georef)
    empty_cache(georef)
    drawing()
    map_values()
    setting()
    windows(run, result, states)
    print(f"      {time.perf_counter() - started:.0f} s in all", flush=True)
    del app
    shutil.rmtree(DATA_DIR, ignore_errors=True)
    if FAILED:
        print(f"\n{len(FAILED)} check(s) failed.")
        return 1
    print("\nall checks passed.")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    os._exit(code)
