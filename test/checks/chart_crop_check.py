# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the chart toolbar's Crop (batch P1, B-03; a few seconds).

    python -B test/checks/chart_crop_check.py

Before the fix the axes showed the cropped ticks over the old curves: Matplotlib's
``RectangleSelector`` blitted the picture it had saved before the crop over the new
drawing.  The check drags a crop rectangle with ``MouseEvent(...)._process()`` (press,
moves, release) and asserts:

1. a figure with a dense sine (8761 points) and ``chart_toolbar``: after the crop the canvas
   inside the axes box equals a fresh draw (0 differing pixels); the limits equal the
   dragged rectangle; Reset view (``home()``) restores the view before the crop; a control
   with the code before the fix (the saved picture kept, the chart drawn at once) differs,
   so the comparison sees the fault;
2. the same on the ground temperature map panel of the results windows (``SoilMapPanel``,
   a synthetic field, no background map): 0 differing pixels; the view holds the dragged
   rectangle, centred on it (the map keeps its equal aspect, so one side may widen); Reset
   view goes back to the map as drawn;
3. the whole check takes less than 20 s (10 s was tight on a busy machine: 10.0 s
   alone, 12.5 s next to another check).

Exit code 1 on a failed check.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="optigeos_chart_crop_check_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
    os.environ[_key] = os.path.join(TMP, _sub)
    os.makedirs(os.environ[_key], exist_ok=True)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import numpy as np  # noqa: E402

FAILED = []
CLOSED_PORT_URL = "http://127.0.0.1:9/{z}/{x}/{y}.png"


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)


def settle(app, ms=60):
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.005)


def drag(canvas, ax, start, end, steps=4):
    """Press at ``start``, move to ``end`` in ``steps`` and release there (data
    coordinates of ``ax``), as the mouse does."""
    from matplotlib.backend_bases import MouseEvent

    def event(name, point):
        x, y = ax.transData.transform(point)
        MouseEvent(name, canvas, x, y, button=1)._process()

    event("button_press_event", start)
    for k in range(1, steps + 1):
        f = k / steps
        event("motion_notify_event", (start[0] + f * (end[0] - start[0]), start[1] + f * (end[1] - start[1])))
    event("button_release_event", end)


def stale_pixels(app, canvas, ax):
    """The pixels inside ``ax``'s box that differ from a fresh draw of the canvas (after the
    queued drawing ran)."""
    settle(app)
    shown = np.asarray(canvas.buffer_rgba()).copy()
    canvas.draw()
    fresh = np.asarray(canvas.buffer_rgba()).copy()
    height = shown.shape[0]
    box = ax.bbox
    rows = slice(max(0, height - int(np.ceil(box.y1))), min(height, height - int(np.floor(box.y0))))
    cols = slice(max(0, int(np.floor(box.x0))), min(shown.shape[1], int(np.ceil(box.x1))))
    differ = np.abs(shown[rows, cols].astype(int) - fresh[rows, cols].astype(int)).sum(axis=2) > 0
    return int(differ.sum()), int(differ.size)


# ---------------------------------------------------------------------------
# 1 a dense sine
# ---------------------------------------------------------------------------
def _sine_chart(app):
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    from gui.core.chart_toolbar import chart_toolbar

    host = QWidget()
    layout = QVBoxLayout(host)
    figure = Figure(figsize=(6, 3.4), dpi=100)
    canvas = FigureCanvasQTAgg(figure)
    bar = chart_toolbar(canvas, host)
    layout.addWidget(bar)
    layout.addWidget(canvas)
    host.resize(700, 420)
    host.show()
    settle(app)
    ax = figure.add_subplot(111)
    t = np.linspace(49.0, 50.0, 8761)
    ax.plot(t, 5.0 + 3.0 * np.sin(2.0 * np.pi * 24.0 * t) + 2.0 * np.sin(2.0 * np.pi * t), color="k", lw=0.6)
    ax.grid(True, ls="--")
    canvas.draw()
    settle(app)
    return host, canvas, bar, ax


def sine(app):
    print("\n1 a dense sine")
    host, canvas, bar, ax = _sine_chart(app)
    before = (ax.get_xlim(), ax.get_ylim())
    start, end = (49.2, 3.0), (49.5, 7.0)
    bar.crop()
    drag(canvas, ax, start, end)
    stale, total = stale_pixels(app, canvas, ax)
    check(stale == 0, f"1 after the crop the axes equal a fresh draw ({stale} of {total} px differ)")
    xlim, ylim = ax.get_xlim(), ax.get_ylim()
    check(
        np.allclose(xlim, (start[0], end[0]), rtol=0, atol=1e-9) and np.allclose(ylim, (start[1], end[1]), rtol=0, atol=1e-9),
        f"1 the limits are the dragged rectangle (x {xlim[0]:.6f}..{xlim[1]:.6f}, y {ylim[0]:.6f}..{ylim[1]:.6f})",
    )
    check(not bar._cropping and bar._cropper is None, "1 the crop ends after one rectangle")
    bar.home()
    settle(app)
    check(np.allclose(ax.get_xlim(), before[0]) and np.allclose(ax.get_ylim(), before[1]), "1 Reset view restores the view before the crop")
    stale, total = stale_pixels(app, canvas, ax)
    check(stale == 0, f"1 ... and draws it ({stale} px differ)")
    host.close()
    host.deleteLater()

    # control: the code before the fix (the selector's saved picture kept, the chart drawn
    # at once inside the release handler)
    from gui.core.chart_toolbar import ChartToolbar

    fixed_stop, fixed_apply = ChartToolbar._stop_crop, ChartToolbar._apply_crop

    def old_stop(self):
        selector = self._cropper
        kept = getattr(selector, "background", None)
        fixed_stop(self)
        if selector is not None:
            selector.background = kept

    def old_apply(self, start_event, end_event):
        self.canvas.draw_idle = self.canvas.draw
        try:
            fixed_apply(self, start_event, end_event)
        finally:
            del self.canvas.draw_idle

    ChartToolbar._stop_crop, ChartToolbar._apply_crop = old_stop, old_apply
    try:
        host, canvas, bar, ax = _sine_chart(app)
        bar.crop()
        drag(canvas, ax, start, end)
        stale, total = stale_pixels(app, canvas, ax)
        check(stale > 0, f"1 control, the code before the fix: {stale} px differ (> 0: the check sees the fault)")
        host.close()
        host.deleteLater()
    finally:
        ChartToolbar._stop_crop, ChartToolbar._apply_crop = fixed_stop, fixed_apply


# ---------------------------------------------------------------------------
# 2 the ground temperature map panel
# ---------------------------------------------------------------------------
class _Field:
    """A synthetic ground temperature map (as backend.models.results.SoilField)."""

    def __init__(self):
        x = np.linspace(-60.0, 60.0, 121)
        y = np.linspace(-40.0, 40.0, 81)
        self.xv, self.yv = np.meshgrid(x, y)
        self.temp_grid = 10.0 - 3.0 * np.exp(-((self.xv - 5.0) ** 2 + self.yv**2) / 300.0)
        self.positions = np.array([[0.0, 0.0], [6.0, 0.0], [0.0, 6.0], [6.0, 6.0]])
        self.t_soil_base = 10.0
        self.eval_time_index = -1
        self.depth_model = {"length": 100.0}


def soil_map(app):
    from gui.core import basemap
    from gui.dialogs.results_dialog import SoilMapContent, SoilMapPanel

    print("\n2 the ground temperature map panel")
    basemap.TILE_URL = CLOSED_PORT_URL
    basemap.set_background_on(False)  # no tiles: the map alone
    panel = SoilMapPanel()
    panel.resize(900, 600)
    panel.show()
    settle(app, 200)
    panel.set_content(SoilMapContent(field=_Field(), georef=None, areas=[]))
    settle(app, 250)
    ax = panel._ax
    canvas = panel.canvas
    home = tuple(panel._home_view)
    x0, x1, y0, y1 = home
    width, height = x1 - x0, y1 - y0
    start = (x0 + 0.20 * width, y0 + 0.25 * height)
    end = (x0 + 0.55 * width, y0 + 0.70 * height)
    panel.toolbar.crop()
    drag(canvas, ax, start, end)
    stale, total = stale_pixels(app, canvas, ax)
    check(stale == 0, f"2 after the crop the map equals a fresh draw ({stale} of {total} px differ)")
    vx0, vx1 = ax.get_xlim()
    vy0, vy1 = ax.get_ylim()
    tol = 1e-6 * max(width, height)
    inside = vx0 <= start[0] + tol and vx1 >= end[0] - tol and vy0 <= start[1] + tol and vy1 >= end[1] - tol
    centred = abs((vx0 + vx1) - (start[0] + end[0])) / 2 <= tol and abs((vy0 + vy1) - (start[1] + end[1])) / 2 <= tol
    one_side = np.isclose(vx1 - vx0, end[0] - start[0], rtol=1e-6) or np.isclose(vy1 - vy0, end[1] - start[1], rtol=1e-6)
    check(
        inside and centred and one_side and (vx1 - vx0) < 0.5 * width,
        f"2 the view holds the dragged rectangle, centred on it (view x {vx0:.2f}..{vx1:.2f}, y {vy0:.2f}..{vy1:.2f}; "
        f"rectangle x {start[0]:.2f}..{end[0]:.2f}, y {start[1]:.2f}..{end[1]:.2f})",
    )
    panel.toolbar.home()
    settle(app)
    view = (*ax.get_xlim(), *ax.get_ylim())
    check(np.allclose(view, home, rtol=0, atol=tol), "2 Reset view goes back to the map as drawn")
    stale, total = stale_pixels(app, canvas, ax)
    check(stale == 0, f"2 ... and draws it ({stale} px differ)")
    panel.close()
    panel.deleteLater()
    basemap.set_background_on(True)


def main():
    started = time.perf_counter()
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from database import initialize
    from gui.core import settings

    initialize()
    settings.load()
    sine(app)
    soil_map(app)
    seconds = time.perf_counter() - started
    check(seconds < 20.0, f"3 the check took {seconds:.1f} s (< 20 s)")
    if FAILED:
        print(f"\n{len(FAILED)} check(s) failed.")
        return 1
    print("\nall checks passed.")
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    finally:
        sys.stdout.flush()
        shutil.rmtree(TMP, ignore_errors=True)
        os._exit(code)
