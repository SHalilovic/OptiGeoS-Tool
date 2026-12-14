# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the System configuration's map (batch P1, unit U11; about 1 min).

    python -B test/checks/layout_map_check.py
    python -B test/checks/layout_map_check.py --part tools,basemap

Items PE-18, PE-19 / B-01, PE-08 / V-24 (panels), ROB-16 / PE-10 (page numbers).  The real
``ConfigDialog`` in German on a 4 x 3 grid in a 40 m x 30 m property, its map page loaded
offscreen (QtWebEngine with the bundled Leaflet; no network needed: the tiles may fail).

Parts:

* ``tools`` (PE-19 / B-01): each editor with a tool bar (BHE layout, pilot boreholes, area,
  sensor locations) entered through the window's buttons; with
  ``.og-tools a.og-tool { font-family: Verdana !important }`` injected (a wide font, so the
  check also means something offscreen, where the fallback font is narrow) every visible
  ``a.og-tool`` has ``scrollHeight <= clientHeight + 1``, ``scrollWidth <= clientWidth``
  and ``white-space: nowrap``; the German label "Auswählen / verschieben" is there.
  Control: the old cascade (leaflet.css' ``width: 30px`` winning, ``min-width: 150px``,
  ``height: 30px``, wrapping) injected on top makes that label overflow, so the
  measurement would catch the bug.
* ``basemap`` (PE-18; batch P3: one box with the ticks Map, Grid, Regions): fresh
  settings -> ``layout_map_background`` True, the page starts with the map
  (``OG.basemapOn()``, Map ticked, Grid not, Regions hidden without regions); the BHE
  editor keeps the tiles and draws the grid over them (canvas in the pane "ogGrid",
  z-index 250); ticking Grid and unticking Map while editing saves both settings and turns
  the grid white (z-index 150); a new dialog starts with the map off and the grid on (Map +
  Grid: the grid over the map); the area editor turns the map on
  without saving that.
* ``numbers`` (ROB-16 / PE-10): the page parser reads "1,5" and " 2 ", refuses "1a",
  "0, 0", "1.234,5"; a template spacing "0,5" is taken, "1a" is red; the initial-layout
  panel's velocity "-1e-6" is red with the line "The velocity must be 0 or positive …",
  "1e-6" is taken.
* ``azimuth`` (PE-08 / V-24): groundwater stored as 90° (internal: north) gives the page
  azimuth 0 (sensor panel, initial-layout panel, flow arrow); a sensor payload with
  azimuth 90 is placed and stored with the internal angle 0; the sensor line shows the
  azimuth; a stored negative velocity is shown positive with the direction turned by 180°;
  saving the initial-layout panel with unchanged values changes nothing, with a changed
  velocity clears the Darcy velocity, k_f and i (V-25).

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
# a shown map page needs software rendering offscreen (the GPU process aborts otherwise)
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
TMP = tempfile.mkdtemp(prefix="optigeos_layout_map_check_")
os.environ["OPTIGEOS_DATA_DIR"] = os.path.join(TMP, "data")
os.environ["OPTIGEOS_LOG_DIR"] = os.path.join(TMP, "logs")

import numpy as np  # noqa: E402

PARTS = ("tools", "basemap", "numbers", "azimuth")
FAILED = []
GARCHING = [48.262, 11.668]
READY_JS = "!!(window.OG && OG.enterEdit && !window.__ogOld)"
VERDANA = (
    "(function(){var s=document.createElement('style');s.id='og-verdana';"
    "s.textContent='.og-tools a.og-tool{font-family:Verdana !important}';"
    "document.head.appendChild(s);return true;})()"
)
# the cascade before the fix: leaflet.css' "width: 30px" wins over "width: auto", so every
# button is min-width 150 px wide, 30 px high, and a long label wraps
OLD_CASCADE = (
    "(function(){var s=document.createElement('style');s.id='og-old';"
    "s.textContent='.leaflet-touch .leaflet-bar a.og-tool{width:30px !important;"
    "min-width:150px !important;height:30px !important;white-space:normal !important;}';"
    "document.head.appendChild(s);return true;})()"
)
MEASURE = r"""
(function(){
 var out = [];
 document.querySelectorAll('.og-tools').forEach(function(box){
   if (box.style.display === 'none') return;
   box.querySelectorAll('a.og-tool').forEach(function(a){
     var cs = getComputedStyle(a);
     out.push({text: a.textContent, sw: a.scrollWidth, cw: a.clientWidth, sh: a.scrollHeight,
               ch: a.clientHeight, ws: cs.whiteSpace, ff: cs.fontFamily});
   });
 });
 return JSON.stringify(out);
})()
"""


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return ok


def note(what):
    print("note  " + what)


def wait(ms):
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def js(dlg, code, timeout=5000):
    from PySide6.QtCore import QEventLoop, QTimer

    box = {}
    loop = QEventLoop()

    def done(value):
        box["v"] = value
        loop.quit()

    dlg.map_view_2d.page().runJavaScript(code, 0, done)
    QTimer.singleShot(timeout, loop.quit)
    loop.exec()
    return box.get("v", "<no answer>")


def wait_ready(dlg, seconds=25.0):
    """Wait until the map page answers (a reloaded page: the old one is marked)."""
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        wait(250)
        if js(dlg, READY_JS, 2000) is True:
            return True
    return False


def wait_for(dlg, code, seconds=8.0):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        value = js(dlg, code, 2000)
        if value is True:
            return True
        wait(200)
    return False


def config():
    """A 4 x 3 grid at 6 m in a 40 m x 30 m property around the project location."""
    from gui.core import geo

    xs, ys = [10.0, 16.0, 22.0, 28.0], [10.0, 16.0, 22.0]
    pts = [(x, y) for y in ys for x in xs]
    lonlat = geo.metres_to_lonlat(np.array(pts))
    rows = [[f"BHE-{i + 1}", f"{lat:.9f}", f"{lon:.9f}"] for i, (lon, lat) in enumerate(lonlat)]
    corners = np.array([(0.0, 0.0), (40.0, 0.0), (40.0, 30.0), (0.0, 30.0)])
    ring = [[float(lat), float(lon)] for lon, lat in geo.metres_to_lonlat(corners)]
    return {"depth": "100", "table_data": rows, "area_polygons": [[ring]], "freiflaeche_coords": ring}


def new_dialog(groundwater=None, show=True):
    from PySide6.QtWidgets import QWidget

    from gui.dialogs import config_dialog

    host = QWidget()
    dlg = config_dialog.ConfigDialog(
        host,
        initial_data=config(),
        groundwater=groundwater,
        limits={"d_min": 6.0, "source": "boundary"},
        map_context={"pin": list(GARCHING), "systems": []},
    )
    dlg._check_host = host  # kept alive with the dialog
    if show:
        dlg.resize(1400, 850)
        dlg.show()
    return dlg


def close_dialog(dlg):
    dlg._editing = False
    dlg._closing_confirmed = True
    dlg.close()
    dlg.deleteLater()
    wait(100)


def fake_editing(dlg, kind):
    """Put the dialog into an editor's state without the page (as ``_start_edit`` does)."""
    dlg._table_triggers = dlg.table.editTriggers()
    dlg._editing = kind


def leave_editor(dlg):
    """Leave an editor: the page is drawn again (the old one marked first)."""
    js(dlg, "window.__ogOld = true; 0")
    dlg._exit_layout_edit()
    return wait_ready(dlg)


# ------------------------------------------------------------------ tools (PE-19 / B-01)
def part_tools():
    print("\n1. Tool buttons of the editors (German, Verdana)")
    dlg = new_dialog()
    if not check(wait_ready(dlg), "the map page answers"):
        close_dialog(dlg)
        return
    editors = (
        ("bhe", dlg.start_layout_edit, 4),
        ("pilot", dlg.start_pilot_edit, 1),
        ("area", dlg.start_area_edit, 8),
        ("sensor", dlg.start_sensor_edit, 4),
    )
    for kind, start, count in editors:
        start()
        if not check(wait_for(dlg, f"OG.editing() === {json.dumps(kind)}"), f"{kind}: editor entered"):
            continue
        js(dlg, VERDANA)
        wait(300)
        font = js(dlg, "document.fonts ? document.fonts.check('600 12px Verdana') : null")
        tools = json.loads(js(dlg, MEASURE) or "[]")
        check(len(tools) == count, f"{kind}: {len(tools)} visible tool buttons (expected {count})")
        bad = [
            t for t in tools
            if not (t["sh"] <= t["ch"] + 1 and t["sw"] <= t["cw"] and t["ws"] == "nowrap")
        ]
        check(
            not bad,
            f"{kind}: every label fits its button on one line (Verdana available: {font}; "
            + ", ".join(f"{t['text']!r} {t['sw']}/{t['cw']} x {t['sh']}/{t['ch']}" for t in (bad or tools)[:4])
            + ")",
        )
        if kind == "bhe":
            labels = [t["text"] for t in tools]
            check("Auswählen / verschieben" in labels, f"German labels ({labels})")
            # the active and the "Finish" button keep their colours (the label rule must not
            # outrank .og-tools a.og-active / a.og-done)
            colours = js(
                dlg,
                "JSON.stringify(Array.from(document.querySelectorAll('.og-tools a.og-active, .og-tools a.og-done'))"
                ".filter(function(a){return a.offsetParent !== null;})"
                ".map(function(a){var c = getComputedStyle(a); return [a.className, c.color, c.backgroundColor];}))",
            )
            colours = json.loads(colours) if isinstance(colours, str) else []
            done = [c for c in colours if "og-done" in c[0]]
            active = [c for c in colours if "og-active" in c[0]]
            check(
                bool(done) and all(c[1] == "rgb(255, 255, 255)" for c in done)
                and bool(active) and all(c[1] == "rgb(62, 99, 19)" for c in active),
                f"the active and the Finish button keep their text colours ({colours})",
            )
            js(dlg, OLD_CASCADE)
            wait(200)
            old = json.loads(js(dlg, MEASURE) or "[]")
            first = next((t for t in old if t["text"] == "Auswählen / verschieben"), None)
            check(
                first is not None and first["sh"] > first["ch"] + 1,
                f"control: the old cascade wraps the label ({first})",
            )
            js(dlg, "document.getElementById('og-old').remove(); 0")
        check(leave_editor(dlg), f"{kind}: editor left, the page drawn again")
    close_dialog(dlg)


# ------------------------------------------------------------------ basemap (PE-18)
def part_basemap():
    from gui.core import settings

    print("\n2. Background map in the editors (PE-18)")
    check(settings.get("layout_map_background") is True, "fresh settings: layout_map_background True")
    dlg = new_dialog()
    check(dlg._show_basemap is True, "the dialog starts with the map")
    if not check(wait_ready(dlg), "the map page answers"):
        close_dialog(dlg)
        return
    check(js(dlg, "OG.basemapOn()") is True, "page: C.basemap true")
    # batch P3 (PE-18 / V-16a): one small box with three ticks: Map, Grid, Regions
    box = js(dlg, "JSON.stringify(Array.from(document.querySelectorAll('.og-layers .og-layer-row')).map(function(r){var c=r.querySelector('input');return [r.textContent.trim(), c.getAttribute('data-k'), c.checked, r.style.display !== 'none'];}))")
    box = json.loads(box) if isinstance(box, str) else []
    check(len(box) == 3 and [b[1] for b in box] == ["map", "grid", "cells"]
          and box[0][2] is True and box[1][2] is False and box[2][3] is False
          and box[0][0] in ("Karte", "Map") and box[2][0] in ("Bereiche", "Regions")
          and js(dlg, "document.querySelectorAll('.og-layers select').length") == 0,
          f"layer box: Map ticked, Grid not, Regions hidden without regions, no drop-down ({box})")
    check(js(dlg, "OG.grid.style.display") == "none", "map only: no grid")
    dlg.start_layout_edit()
    check(wait_for(dlg, "OG.editing() === 'bhe'"), "BHE editor entered")
    check(js(dlg, "OG.basemapOn() && OG.map.hasLayer(OG.tiles())") is True, "the BHE editor keeps the tiles")
    grid = js(dlg, "JSON.stringify({pane: OG.grid.parentNode === OG.map.getPane('ogGrid'), shown: OG.grid.style.display, z: OG.map.getPane('ogGrid').style.zIndex, events: OG.map.getPane('ogGrid').style.pointerEvents})")
    grid = json.loads(grid) if isinstance(grid, str) else {}
    check(grid == {"pane": True, "shown": "block", "z": "250", "events": "none"}, f"grid over the map in the pane ogGrid ({grid})")
    # the Grid tick while editing: saved
    js(dlg, "var c=document.querySelector('.og-layers input[data-k=grid]'); c.checked=true; c.dispatchEvent(new Event('change')); 0")
    wait(500)
    check(settings.get("layout_map_grid") is True and dlg._show_grid is True, "Grid ticked while editing: the setting is saved True")
    # the Map tick off while editing: saved
    js(dlg, "var c=document.querySelector('.og-layers input[data-k=map]'); c.checked=false; c.dispatchEvent(new Event('change')); 0")
    wait(500)
    check(settings.get("layout_map_background") is False and dlg._show_basemap is False, "Map unticked while editing: the setting is saved False")
    check(js(dlg, "!OG.basemapOn() && !OG.map.hasLayer(OG.tiles())") is True, "the tiles are gone")
    check(js(dlg, "OG.grid.style.display === 'block' && OG.map.getPane('ogGrid').style.zIndex === '150'") is True, "the grid is white under the overlays")
    check(leave_editor(dlg), "editor left")
    check(js(dlg, "!OG.basemapOn() && OG.gridShown()") is True, "the page drawn again keeps the grid without the map")
    close_dialog(dlg)

    dlg = new_dialog()
    check(dlg._show_basemap is False and dlg._show_grid is True, "a new dialog starts with the map off, the grid on")
    if check(wait_ready(dlg), "the map page answers"):
        check(js(dlg, "!OG.basemapOn() && !document.querySelector('.og-layers input[data-k=map]').checked && document.querySelector('.og-layers input[data-k=grid]').checked") is True, "page: Map unticked, Grid ticked")
        dlg.start_area_edit()
        check(wait_for(dlg, "OG.editing() === 'area'"), "area editor entered")
        check(js(dlg, "OG.basemapOn() && OG.map.hasLayer(OG.tiles())") is True, "the area editor turns the map on")
        wait(300)
        check(settings.get("layout_map_background") is False, "without saving that as the user's choice")
        leave_editor(dlg)
        check(js(dlg, "OG.basemapOn()") is False, "after the area editor: the user's grid again")
        # Map + Grid: the map behind, the grid lines over it
        js(dlg, "var c=document.querySelector('.og-layers input[data-k=map]'); c.checked=true; c.dispatchEvent(new Event('change')); 0")
        wait(300)
        check(js(dlg, "OG.basemapOn() && OG.map.hasLayer(OG.tiles()) && OG.grid.style.display === 'block' && OG.map.getPane('ogGrid').style.zIndex === '250'") is True,
              "Map + Grid: the map behind, the grid over it")
    close_dialog(dlg)
    settings.save({"layout_map_background": True, "layout_map_grid": False})


# ------------------------------------------------------------------ numbers (ROB-16 / PE-10)
def part_numbers():
    print("\n3. Numbers on the page (ROB-16, PE-10)")
    dlg = new_dialog(groundwater={"gw_enabled": True, "adv_direction_deg": "90", "adv_velocity": "1e-6"})
    if not check(wait_ready(dlg), "the map page answers"):
        close_dialog(dlg)
        return
    cases = {"1,5": 1.5, " 2 ": 2.0, "1a": None, "0, 0": None, "1.234,5": None, "−3": -3.0, "1,5e-7": 1.5e-7}
    for text, expected in cases.items():
        # JSON text: PySide hands a JavaScript null over as ""
        got = json.loads(js(dlg, f"JSON.stringify(OG.parseNum({json.dumps(text)}))"))
        check(got == expected or (expected is not None and isinstance(got, (int, float)) and abs(got - expected) < 1e-15), f"parseNum({text!r}) = {got!r}")
    dlg.start_template_edit()
    if check(wait_for(dlg, "OG.editing() === 'template'"), "template editor entered"):
        js(dlg, "OG.setTemplate('rect'); 0")
        def typed(text):
            return js(dlg, "(function(){var i=document.querySelector('.og-tpl-form input[data-key=\"bx\"]');"
                           f"i.value={json.dumps(text)};i.dispatchEvent(new Event('input'));"
                           "return JSON.stringify({bad: i.classList.contains('og-bad'), bx: OG.template.bx});})()")
        got = json.loads(typed("6,5"))
        check(got == {"bad": False, "bx": 6.5}, f"template spacing '6,5' taken ({got})")
        got = json.loads(typed("1a"))
        check(got["bad"] is True and got["bx"] == 6.5, f"template spacing '1a' red, value kept ({got})")
        leave_editor(dlg)
    dlg.start_start_layout()
    if check(wait_for(dlg, "OG.editing() === 'startlayout'"), "initial-layout panel entered"):
        js(dlg, "var g=document.querySelector('.og-sl-gw'); if(!g.checked){g.checked=true;g.dispatchEvent(new Event('change'));} 0")
        def velocity(text):
            return json.loads(js(dlg, "(function(){var i=document.querySelector('.og-sl input[data-key=\"velocity\"]');"
                                      f"i.value={json.dumps(text)};i.dispatchEvent(new Event('input'));"
                                      "var l=document.querySelector('.og-sl-vneg');"
                                      "return JSON.stringify({bad: i.classList.contains('og-bad'), v: OG.startSet.velocity,"
                                      " line: l.style.display, text: l.textContent});})()"))
        got = velocity("-1e-6")
        check(got["bad"] is True and got["line"] == "block" and got["v"] == 1e-6, f"velocity '-1e-6' red with its line ({got})")
        check(got["text"].startswith("The velocity must be 0 or positive") or got["text"].startswith("Die Geschwindigkeit"), f"the line: {got['text']!r}")
        got = velocity("2e-6")
        check(got["bad"] is False and got["line"] == "none" and got["v"] == 2e-6, f"velocity '2e-6' taken ({got})")
        got = velocity("1a")
        check(got["bad"] is True and got["line"] == "none", f"velocity '1a' red ({got})")
        leave_editor(dlg)
    close_dialog(dlg)


# ------------------------------------------------------------------ azimuth (PE-08 / V-24)
def page_config(dlg):
    with open(dlg.current_map_path_2d, encoding="utf-8") as fh:
        html = fh.read()
    match = re.search(r"var C = (\{.*?\});\n", html, re.DOTALL)
    return json.loads(match.group(1).replace("<\\/", "</")) if match else {}


def part_azimuth():
    from PySide6.QtWebEngineCore import QWebEnginePage

    print("\n4. Azimuths in the panels (PE-08 / V-24)")
    gw = {"gw_enabled": True, "adv_direction_deg": "90", "adv_velocity": "1e-6",
          "adv_darcy_velocity": "5e-7", "adv_kf": "1e-4", "adv_hydraulic_gradient": "0.005"}
    dlg = new_dialog(groundwater=dict(gw), show=False)
    saved_run = QWebEnginePage.runJavaScript
    scripts = []
    QWebEnginePage.runJavaScript = lambda page, script, *a: scripts.append(script)
    try:
        dlg.update_maps()
        c = page_config(dlg)
        check(c.get("sensorSet", {}).get("direction") == 0, f"stored 90 (north) -> sensor panel azimuth 0 ({c.get('sensorSet', {}).get('direction')})")
        check(c.get("startSet", {}).get("direction") == 0 and c["startSet"]["velocity"] == 1e-6, f"initial-layout panel azimuth 0, velocity 1e-6 ({c.get('startSet')})")
        check(c.get("flow", {}).get("deg") == 0, "flow arrow azimuth 0")
        check(c.get("numberRegex", "").startswith("^[+-]?"), "the page gets JS_NUMBER_REGEX")
        # a sensor payload with azimuth 90 (east) is placed with the internal angle 0
        captured = {}
        original = dlg._place_sensors

        def spy(values):
            captured.update(values)
            return original(values)

        dlg._place_sensors = spy
        fake_editing(dlg, "sensorset")
        payload = {"req": 1, "spacing": 10, "groundwater": True, "direction": 90, "spread": 15}
        dlg._compute_sensors(json.dumps(payload))
        check(captured.get("direction") == 0.0, f"sensor preview: azimuth 90 -> internal 0 ({captured.get('direction')})")
        result = next((s for s in reversed(scripts) if "OG.sensorResult" in s), "")
        check('"points"' in result and '"error"' not in result, "the preview answers with points")
        fake_editing(dlg, "sensorset")
        dlg._on_sensors_set(json.dumps(dict(payload, save=True)))
        sensors = dlg._sensors or {}
        check(sensors.get("direction_deg") == 0.0 and sensors.get("mode") in ("downstream", "uniform"), f"saved sensors: direction_deg 0 (internal), mode {sensors.get('mode')}")
        check(dlg._gw == (True, 0.0), f"the groundwater direction set: internal 0 ({dlg._gw})")
        changes = dlg.groundwater_changes()
        check(changes == {"adv_direction_deg": "0"}, f"groundwater_changes {changes}")
        if sensors.get("mode") == "downstream":
            line = dlg.lbl_sensors.text()
            check("(90° ± 15°)" in line, f"the sensor line shows the azimuth ({line!r})")
        else:
            note(f"sensors placed {sensors.get('mode')}: the downstream line is not shown")
    finally:
        QWebEnginePage.runJavaScript = saved_run
        close_dialog(dlg)

    # a stored negative velocity: shown as the same flow with a positive velocity
    neg = dict(gw, adv_velocity="-1e-6")
    dlg = new_dialog(groundwater=dict(neg), show=False)
    scripts.clear()
    QWebEnginePage.runJavaScript = lambda page, script, *a: scripts.append(script)
    try:
        dlg.update_maps()
        c = page_config(dlg)
        check(c["startSet"]["velocity"] == 1e-6 and c["startSet"]["direction"] == 180, f"negative v: shown 1e-6 towards 180° (south) ({c['startSet']})")
        check(c["sensorSet"]["direction"] == 180 and c["flow"]["deg"] == 180, "the sensor panel and the arrow too")

        def save_panel(velocity, azimuth):
            values = {"mode": "cells", "n": 12, "dmin": 6.0, "dneigh": None, "groundwater": True,
                      "velocity": velocity, "direction": azimuth}
            internal = dict(values, direction=dlg._math_direction(azimuth))
            fake_editing(dlg, "startlayout")
            dlg._start_preview = {"req": 1, "values": internal, "bhes": [], "warning": "",
                                  "start_layout": {"mode": "cells", "points": [], "cells": []}}
            dlg._on_start_layout_set(json.dumps({"save": True, "req": 1, "values": values}))

        save_panel(1e-6, 180)
        check(dlg._editing is False and dlg._start_layout is not None, "the panel saved (cells)")
        check(dlg.groundwater_changes() == {}, f"unchanged flow: nothing changes ({dlg.groundwater_changes()})")
        save_panel(2e-6, 180)
        changes = dlg.groundwater_changes()
        expected = {"adv_velocity": "2e-06", "adv_direction_deg": "270",
                    "adv_darcy_velocity": "", "adv_kf": "", "adv_hydraulic_gradient": ""}
        check(changes == expected, f"a new velocity: positive, the same direction, q / k_f / i cleared ({changes})")
    finally:
        QWebEnginePage.runJavaScript = saved_run
        close_dialog(dlg)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--part", default=",".join(PARTS))
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    started = time.perf_counter()
    from PySide6 import QtWebEngineWidgets  # noqa: F401  (before the QApplication)
    from PySide6.QtWidgets import QApplication, QMessageBox

    app = QApplication.instance() or QApplication([])
    from database import initialize as initialize_database

    initialize_database()
    from gui.core import settings
    from gui.core.i18n import apply_language

    settings.save({"language": "de", "project_lat": GARCHING[0], "project_lon": GARCHING[1]})
    apply_language("de")
    # no question box may wait for a click
    for name in ("information", "warning", "question", "critical"):
        setattr(QMessageBox, name, staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok))
    QMessageBox.exec = lambda self: 0
    try:
        for name in parts:
            try:
                globals()[f"part_{name}"]()
            except Exception as exc:  # pylint: disable=broad-exception-caught  # report, go on
                import traceback

                traceback.print_exc(file=sys.stdout)
                check(False, f"part {name} raised {type(exc).__name__}: {exc}")
    finally:
        from PySide6.QtCore import QCoreApplication, QEvent

        for widget in QApplication.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        wait(500)
        shutil.rmtree(TMP, ignore_errors=True)
    print(f"\n{len(FAILED)} failed check(s) in {time.perf_counter() - started:.1f} s")
    for what in FAILED:
        print("  FAIL", what)
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
