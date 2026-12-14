# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the System configuration of batch T2: the BHE distance check, the
renamed texts, the dashboard card and where the maps of the BHE systems open (about 30 s).

    python -B test/checks/bhe_distance_check.py

1. ``ConfigDialog`` on a 4×3 grid at 6 m (read back from 9 decimals, BHE-1 a pilot) plus
   one BHE 2 m from the property boundary: the captions and buttons read "BHE distance",
   "Property distance", "Initial layout for optimization"; no label, button, info note or
   window title says "plant" / "start layout".  BHE distance 8 m: "17 BHE pair(s) closer
   than 8 m (smallest distance 6.00 m)" under the field, rows 0-11 rose, row 12 yellow,
   row 0's tooltip "Pilot borehole" and "Closer than 8 m to BHE-2 (6.00 m)", the map
   gets the line as a toast (captured ``runJavaScript``); back to 6 m: line hidden, no
   toast.  A larger property distance puts its line in the toast; the Save / Discard
   question of a layout lists the pairs (``_distance_issue_lines``, ``_ask_save``).  The
   page HTML says neither "plant" nor "start layout".  ``S4_opt2`` system 1 shows no
   distance line (tolerance C24).
2. The map page (skipped with a note when Leaflet does not answer within 15 s, e.g.
   offline): ``OG.closeNames()`` = the 12 grid BHEs and ``OG.closeLineCount()`` = 17 at
   8 m, ``OG.closePairs`` agrees with ``geo.close_pairs``; the initial-layout panel has
   an "i" whose note opens on a click; the project pin is drawn.
3. ``ArrayDashboardDialog``: the card of that layout with ``boundary.d_min = "8"`` is
   yellow with "BHE distance not kept: 17 pair(s)" and "Property distance not kept:
   1 BHE(s)"; the four card texts of T2; the demand card turns red on
   ``gui_adapter.dhw_problem``.
4. Where the map opens (the owner's Berlin / Munich case): an empty system with a Berlin
   pin and a system at Garching opens at the other system (source "others", no 52.52
   centre, the far-pin notice with 489 km); with a Garching pin and no systems at the
   pin; ``get_center_coords`` is the start view's centre.
5. ``ProjectWindow`` on ``test/stage_checks/S3_multi_simulation.optigeos`` (patched
   ``ComputeBridge``): ``map_context()`` has 2 systems with points and the project pin,
   ``exclude=1`` leaves system 2; the overview map content holds the pin; the System
   configuration opened from system 1's page gets that context and opens at its own
   area; the editable Project details get ``map_context()`` (``page_chrome``).
6. Overlapping BHEs (batch P1, ROB-06; borehole diameter 0.15 m from ``limits["overlap"]``,
   0.152 m without): the grid plus BHE-14 0.05 m from BHE-6: rows 5 and 13 red (#FECACA)
   with "Overlaps BHE-14 (0.05 m apart)" / "Overlaps BHE-6 (0.05 m apart)", the left column
   says "2 BHEs overlap: move or delete one", and so does the Save question.  On the map
   (skipped when it does not answer): a click in "Add BHE" 0.08 m from BHE-1 adds nothing
   and says "A BHE cannot be placed on BHE-1 (0.08 m apart; the borehole diameter is
   0.15 m)."; 1 m away it adds; BHE-2 dragged 0.05 m next to BHE-3 goes back to where the
   drag started with that message, dragged 3 m from BHE-3 it stays; a "Line" template with a
   spacing of "0,1" m is never placed (its message), with 6 m it has no overlap.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import functools
import json
import os
import re
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# a shown map page needs software rendering offscreen (the GPU process aborts otherwise)
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
TMP = tempfile.mkdtemp(prefix="optigeos_bhe_distance_check_")
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(TMP, "data"))
os.environ.setdefault("OPTIGEOS_LOG_DIR", os.path.join(TMP, "logs"))

import numpy as np  # noqa: E402

FAILED = []
GARCHING = [48.262, 11.668]
BERLIN = [52.52, 13.405]
PLANT = re.compile(r"\b[Pp]lants?\b")
START = re.compile(r"\bstart layouts?\b", re.IGNORECASE)
CLOSE_8 = "17 BHE pair(s) closer than 8 m (smallest distance 6.00 m)"
ROSE, YELLOW = "#fee2e2", "#fef9c3"


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return ok


def note(what):
    print("note  " + what)


def wait(app, ms):
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def grid_config(geo):
    """A 4×3 grid at 6 m (BHE-1 a pilot) and BHE-13 2 m from the east boundary of a
    40 m × 30 m area, around the project location, saved with 9 decimals."""
    from gui.core.gui_adapter import PILOT_FLAG

    xs, ys = [10.0, 16.0, 22.0, 28.0], [10.0, 16.0, 22.0]
    pts = [(x, y) for y in ys for x in xs] + [(38.0, 15.0)]
    lonlat = geo.metres_to_lonlat(np.array(pts))
    rows = [[f"BHE-{i + 1}", f"{lat:.9f}", f"{lon:.9f}"] for i, (lon, lat) in enumerate(lonlat)]
    rows[0].append(PILOT_FLAG)
    corners = np.array([(0.0, 0.0), (40.0, 0.0), (40.0, 30.0), (0.0, 30.0)])
    ring = [[float(lat), float(lon)] for lon, lat in geo.metres_to_lonlat(corners)]
    return {"depth": "100", "table_data": rows, "area_polygons": [[ring]], "freiflaeche_coords": ring}


class Capture:
    """``QWebEnginePage.runJavaScript`` replaced: the scripts are kept, nothing runs."""

    def __init__(self):
        from PySide6.QtWebEngineCore import QWebEnginePage

        self.page_class = QWebEnginePage
        self.saved = QWebEnginePage.runJavaScript
        self.scripts = []

    def __enter__(self):
        scripts = self.scripts

        def fake(page, script, *args):
            scripts.append(script)

        self.page_class.runJavaScript = fake
        return self

    def __exit__(self, *exc):
        self.page_class.runJavaScript = self.saved

    def pushed(self):
        """The data of the last ``OG.setDistances`` script, or None."""
        for script in reversed(self.scripts):
            match = re.search(r"OG\.setDistances\((.*)\); 0$", script, re.DOTALL)
            if match:
                return json.loads(match.group(1).replace("<\\/", "</"))
        return None


def push(dlg, field, text):
    """Type ``text`` into a distance field and push it at once (no 300 ms pause)."""
    field.setText(text)
    dlg._distance_timer.stop()
    with Capture() as cap:
        dlg._push_distances()
    return cap.pushed() or {}


def tint(dlg, row):
    """The background colour of a table row ("" without one)."""
    from PySide6.QtCore import Qt

    brush = dlg.table.item(row, 1).background()
    return brush.color().name() if brush.style() != Qt.BrushStyle.NoBrush else ""


def visible_texts(dlg):
    from PySide6.QtWidgets import QAbstractButton, QLabel

    from gui.widgets.info_tip import InfoTip

    texts = [dlg.windowTitle()]
    texts += [w.text() for w in dlg.findChildren(QLabel)]
    texts += [w.text() for w in dlg.findChildren(QAbstractButton)]
    texts += [w.note() for w in dlg.findChildren(InfoTip)]
    return texts


# ------------------------------------------------------------------ 1 the window
def check_window(app, host, geo, config_dialog):
    from PySide6.QtWidgets import QMessageBox, QPushButton

    print("\n1. System configuration window")
    config = grid_config(geo)
    dlg = config_dialog.ConfigDialog(
        host,
        initial_data=config,
        limits={"d_min": 6.0, "source": "boundary"},
        map_context={"pin": list(GARCHING), "systems": []},
    )
    texts = visible_texts(dlg)
    labels = {t for t in texts if t}
    for text in ("BHE distance", "Property distance", "System configuration"):
        check(text in labels, f"label {text!r}")
    buttons = {b.text() for b in dlg.findChildren(QPushButton)}
    check("Initial layout for optimization" in buttons, "button 'Initial layout for optimization'")
    check(dlg.windowTitle() == "OptiGeoS - System configuration", f"window title {dlg.windowTitle()!r}")
    subtitle = [t for t in texts if t == "Define the available area and the BHE layout."]
    check(bool(subtitle), "page subtitle = the card's subtitle")
    bad = [t for t in texts if PLANT.search(t) or START.search(t)]
    check(not bad, f"no visible text says 'plant' / 'start layout' ({bad[:3]})")
    check("(d_min)" in dlg.tip_dmin.note(), "the BHE distance's (i) names d_min")
    check("half the BHE distance" in dlg.tip_edge.note(), "the property distance's (i): blank = half")
    check(dlg.lbl_close.isHidden() and dlg._close_count == 0, "6 m: no pair line")
    check(dlg._near_count == 1 and "1 BHE(s) closer than 3 m" in dlg.lbl_edge.text(), f"6 m: the boundary line ({dlg.lbl_edge.text()!r})")

    data = push(dlg, dlg.inp_dmin, "8")
    check(dlg.lbl_close.text() == CLOSE_8 and not dlg.lbl_close.isHidden(), f"8 m: {dlg.lbl_close.text()!r}")
    check(all(tint(dlg, r) == ROSE for r in range(12)), "rows 0-11 rose")
    check(tint(dlg, 12) == YELLOW, f"row 12 yellow ({tint(dlg, 12)})")
    tip0 = dlg.table.item(0, 0).toolTip()
    check("Pilot borehole" in tip0 and "Closer than 8 m to BHE-2 (6.00 m)" in tip0, f"row 0 tooltip {tip0!r}")
    check(CLOSE_8 in (data.get("notice") or ""), f"the toast has the pair line ({data.get('notice')!r})")
    check((data.get("dist") or {}).get("dmin") == 8.0, "the map gets the BHE distance 8 m")
    check(dlg._close_text == CLOSE_8 and dlg._close_count == 17, "close count and text kept")
    data = push(dlg, dlg.inp_dmin, "6")
    check(dlg.lbl_close.isHidden() and not data.get("notice"), "back to 6 m: line hidden, no toast")
    check(all(tint(dlg, r) != ROSE for r in range(13)), "back to 6 m: no rose row")

    data = push(dlg, dlg.inp_edge, "9")
    near_line = "5 BHE(s) closer than 9 m to the property boundary"
    check(dlg.lbl_edge.text() == near_line, f"property distance 9 m: {dlg.lbl_edge.text()!r}")
    check(near_line in (data.get("notice") or ""), "the toast has the boundary line")
    data = push(dlg, dlg.inp_edge, "")
    check(not data.get("notice") and dlg._near_count == 1, "property distance blank again: no toast")
    check("half the BHE distance" in dlg.inp_edge.toolTip(), f"blank field tooltip {dlg.inp_edge.toolTip()!r}")

    dlg.inp_dmin.setText("8")
    dlg._distance_timer.stop()
    bhes = [{"name": r[0], "lat": float(r[1]), "lon": float(r[2])} for r in config["table_data"]]
    lines = dlg._distance_issue_lines(bhes)
    check(CLOSE_8 in lines, f"_distance_issue_lines: pair line ({lines})")
    check(any("closer than 4 m to the property boundary" in line for line in lines), "_distance_issue_lines: boundary line")
    check(dlg._distance_issue_lines(bhes, pairs=False) == lines[1:], "pairs=False leaves the pair line out")
    shown = []
    saved_exec = QMessageBox.exec
    QMessageBox.exec = lambda box: shown.append((box.informativeText(), box.icon())) or 0
    try:
        choice = dlg._ask_save("Edit BHE layout", "Save the changes to the BHE layout?", [], bhes=bhes)
    finally:
        QMessageBox.exec = saved_exec
    check(choice == "continue" and shown and CLOSE_8 in shown[0][0], "the Save question lists the pairs")
    check(bool(shown) and shown[0][1] == QMessageBox.Icon.Warning, "with the warning icon")

    # the page itself (built, not loaded): no "plant" / "start layout", the context
    dlg._map_view = None
    with Capture():
        dlg.update_maps()
    with open(dlg.current_map_path_2d, encoding="utf-8") as fh:
        html = fh.read()
    hits = sorted({m.group(0) for m in PLANT.finditer(html)} | {m.group(0) for m in START.finditer(html)})
    check(not hits, f"the page HTML says neither 'plant' nor 'start layout' ({hits})")
    check('"context": {"pin": [48.262, 11.668]' in html, "the page gets the project pin")
    check("fitBounds" in html, "the map opens fitted to the system (bounds)")
    return dlg, config


def check_s4(host, project_mod, settings, config_dialog):
    project = project_mod.load_project(os.path.join(ROOT, "test", "stage_checks", "S4_opt2.optigeos"))
    meta = project.get("meta") or {}
    settings.save({"project_lat": meta["lat"], "project_lon": meta["lon"]})
    states = project["arrays"]["1"]
    dlg = config_dialog.ConfigDialog(
        host,
        initial_data=states["config"],
        limits={"d_min": float(states["boundary"]["d_min"]), "source": "boundary"},
        map_context={"pin": [meta["lat"], meta["lon"]], "systems": []},
    )
    check(dlg._close_count == 0 and dlg.lbl_close.isHidden(), "S4_opt2 #1: no pair line at 8 m")
    check(dlg._near_count == 0 and dlg.lbl_edge.isHidden(), "S4_opt2 #1: no false boundary line (C24)")
    dlg.close()
    dlg.deleteLater()


# ------------------------------------------------------------------ 2 the map page
def js(app, dlg, code, timeout=5000):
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


def check_map(app, dlg, geo, config):
    print("\n2. Map page")
    dlg.inp_dmin.setText("6")
    dlg._distance_timer.stop()
    dlg._map_view = None
    dlg.update_maps()
    dlg.show()
    t0 = time.perf_counter()
    ready = False
    while time.perf_counter() - t0 < 15.0:
        wait(app, 250)
        if js(app, dlg, "!!(window.OG && OG.closeNames)", 2000) is True:
            ready = True
            break
    if not ready:
        note("the map page did not answer within 15 s (offline?): map checks skipped")
        return
    note(f"map page ready after {time.perf_counter() - t0:.1f} s")
    check(js(app, dlg, "OG.closeLineCount()") == 0, "6 m: no pair line on the map")
    dlg.inp_dmin.setText("8")
    dlg._distance_timer.stop()
    dlg._push_distances()
    wait(app, 300)
    names = js(app, dlg, "JSON.stringify(OG.closeNames())")
    expected = sorted(f"BHE-{i + 1}" for i in range(12))
    check(json.loads(names) == expected if isinstance(names, str) else False, f"OG.closeNames() = the 12 grid BHEs ({names})")
    check(js(app, dlg, "OG.closeLineCount()") == 17, "OG.closeLineCount() == 17")
    lls = [[float(r[1]), float(r[2])] for r in config["table_data"]]
    count = js(app, dlg, f"OG.closePairs({json.dumps(lls)}, 8).length")
    pairs = geo.close_pairs([(r[0], float(r[1]), float(r[2])) for r in config["table_data"]], 8.0)
    check(count == len(pairs) == 17, f"OG.closePairs agrees with geo.close_pairs ({count}, {len(pairs)})")
    marked = js(app, dlg, "document.querySelectorAll('.og-bhe.og-close').length")
    check(marked == 12, f"12 markers with the red ring ({marked})")
    tip = js(app, dlg, "OG.bhes[0].marker.getTooltip().getContent()")
    check(isinstance(tip, str) and "Closer than 8 m to BHE-2 (6.00 m)" in tip, f"marker tooltip ({tip!r})")
    has_i = js(app, dlg, "document.querySelectorAll('.og-sl .og-i').length")
    check(has_i == 2, f"initial-layout panel: two (i) ({has_i})")
    hidden = js(app, dlg, "getComputedStyle(document.querySelector('.og-sl .og-i-note')).display")
    js(app, dlg, "document.querySelector('.og-sl .og-i').click(); 0")
    shown = js(app, dlg, "getComputedStyle(document.querySelector('.og-sl .og-i-note')).display")
    check(hidden == "none" and shown == "block", f"its note opens on a click ({hidden} -> {shown})")
    check(js(app, dlg, "OG.pinShown()") is True, "the project pin is drawn")
    dlg.inp_dmin.setText("6")
    dlg._distance_timer.stop()
    dlg._push_distances()
    wait(app, 300)
    check(js(app, dlg, "OG.closeLineCount()") == 0, "back to 6 m: the lines are gone")


# ------------------------------------------------------------------ 6 overlapping BHEs
OVERLAP_RED = "#fecaca"
OVERLAP_LINE = "2 BHEs overlap: move or delete one"


def overlap_config(geo):
    """The grid of :func:`grid_config` plus BHE-14 0.05 m east of BHE-6 (16 m, 16 m)."""
    config = grid_config(geo)
    lon, lat = geo.metres_to_lonlat(np.array([(16.05, 16.0)]))[0]
    config["table_data"].append(["BHE-14", f"{lat:.9f}", f"{lon:.9f}"])
    return config


def latlon(geo, x, y):
    lon, lat = geo.metres_to_lonlat(np.array([(x, y)]))[0]
    return float(lat), float(lon)


def wait_page(app, dlg, seconds=20.0):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        wait(app, 250)
        if js(app, dlg, "!!(window.OG && OG.closeNames && !window.__ogOld)", 2000) is True:
            return True
    return False


def wait_editing(app, dlg, kind, seconds=8.0):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < seconds:
        if js(app, dlg, f"OG.editing && OG.editing() === {json.dumps(kind)}", 2000) is True:
            return True
        wait(app, 200)
    return False


def check_overlap(app, host, geo, config_dialog):
    print("\n6. Overlapping BHEs (ROB-06)")
    dlg = config_dialog.ConfigDialog(host, initial_data={}, map_context={"pin": list(GARCHING), "systems": []})
    check(dlg._overlap_distance() == 0.152, f"no borehole diameter given: 0.152 m ({dlg._overlap_distance()})")
    dlg.close()
    config = overlap_config(geo)
    dlg = config_dialog.ConfigDialog(
        host,
        initial_data=config,
        limits={"d_min": 6.0, "source": "boundary", "overlap": 0.15},
        map_context={"pin": list(GARCHING), "systems": []},
    )
    check(tint(dlg, 5) == OVERLAP_RED and tint(dlg, 13) == OVERLAP_RED, f"rows of BHE-6 and BHE-14 red ({tint(dlg, 5)}, {tint(dlg, 13)})")
    check(tint(dlg, 6) == ROSE and tint(dlg, 0) == "", f"BHE-7 (5.95 m from BHE-14) rose, BHE-1 plain ({tint(dlg, 6)!r}, {tint(dlg, 0)!r})")
    tip5, tip13 = dlg.table.item(5, 0).toolTip(), dlg.table.item(13, 0).toolTip()
    check("Overlaps BHE-14 (0.05 m apart)" in tip5 and "Overlaps BHE-6 (0.05 m apart)" in tip13, f"tooltips {tip5!r} / {tip13!r}")
    check(dlg.lbl_close.text().split("\n")[0] == OVERLAP_LINE and not dlg.lbl_close.isHidden(), f"left column {dlg.lbl_close.text()!r}")
    bhes = [{"name": r[0], "lat": float(r[1]), "lon": float(r[2])} for r in config["table_data"]]
    lines = dlg._distance_issue_lines(bhes)
    check(OVERLAP_LINE in lines, f"the Save question names the overlap ({lines})")
    check(dlg._distances_for_map()["dist"]["overlap"] == 0.15, "the page gets the borehole diameter 0.15 m")

    dlg.show()
    if not wait_page(app, dlg):
        note("the map page did not answer within 20 s: map checks of the overlap skipped")
        dlg._editing = False
        dlg.close()
        return
    dlg.start_layout_edit()
    if check(wait_editing(app, dlg, "bhe"), "BHE editor entered"):
        js(app, dlg, "OG.setMode('add'); 0")
        n0 = js(app, dlg, "OG.bhes.length")
        lat, lon = latlon(geo, 10.08, 10.0)
        js(app, dlg, f"OG.map.fire('click', {{latlng: L.latLng({lat!r}, {lon!r})}}); 0")
        toast = js(app, dlg, "OG.toastText()")
        check(js(app, dlg, "OG.bhes.length") == n0, "a click 0.08 m from BHE-1 adds nothing")
        check(toast == "A BHE cannot be placed on BHE-1 (0.08 m apart; the borehole diameter is 0.15 m).", f"its message {toast!r}")
        lat, lon = latlon(geo, 11.0, 10.0)
        js(app, dlg, f"OG.map.fire('click', {{latlng: L.latLng({lat!r}, {lon!r})}}); 0")
        check(js(app, dlg, "OG.bhes.length") == n0 + 1, "1 m away: added")
        js(app, dlg, "OG.setMode('move'); 0")

        def drag(x, y):
            lat, lon = latlon(geo, x, y)
            script = (
                "(function(){var b=OG.bhes[1], m=b.marker, s=m.getLatLng();"
                "m.fire('dragstart'); m.setLatLng(L.latLng(" + repr(lat) + ", " + repr(lon) + "));"
                "m.fire('drag'); m.fire('dragend');"
                "return JSON.stringify({name: b.name, back: m.getLatLng().equals(s) && b.ll.equals(s),"
                " toast: OG.toastText()});})()"
            )
            return json.loads(js(app, dlg, script))

        got = drag(22.05, 10.0)
        check(got["name"] == "BHE-2" and got["back"], f"BHE-2 dropped 0.05 m next to BHE-3: back where the drag started ({got})")
        check(got["toast"] == "A BHE cannot be placed on BHE-3 (0.05 m apart; the borehole diameter is 0.15 m).", f"its message {got['toast']!r}")
        got = drag(19.0, 10.0)
        check(not got["back"], "dropped 3 m from BHE-3: it stays")
        js(app, dlg, "window.__ogOld = true; 0")
        dlg._exit_layout_edit()
    if wait_page(app, dlg):
        dlg.start_template_edit()
        if check(wait_editing(app, dlg, "template"), "template editor entered"):
            js(app, dlg, "OG.setTemplate('line'); 0")

            def spacing(text):
                return js(app, dlg, "(function(){var i=document.querySelector('.og-tpl-form input[data-key=\"bx\"]');"
                                    f"i.value={json.dumps(text)};i.dispatchEvent(new Event('input'));"
                                    "return OG.templateOverlapCount();})()")

            check(spacing("0,1") > 0, "a line at 0.1 m spacing: overlapping BHEs")
            js(app, dlg, "OG.finishTemplate(); 0")
            toast = js(app, dlg, "OG.toastText()")
            check("closer than the borehole diameter, 0.15 m" in str(toast), f"never placed: {toast!r}")
            wait(app, 300)
            check(dlg._editing == "template", "no question, the template editor stays open")
            check(spacing("6") == 0, "at 6 m: no overlap")
    dlg._editing = False
    dlg.close()


# ------------------------------------------------------------------ 3 the dashboard
def check_dashboard(app, config, gui_adapter):
    from gui.dialogs.array_dashboard_dialog import ArrayDashboardDialog

    print("\n3. System page (dashboard)")
    states = {
        "options": {"aktiv": True, "simulation": True},
        "config": config,
        "boundary": {"d_min": "8", "T_min": "", "T_max": "", "dt_max": ""},
        "demand": {"profile_values": [1000.0] * 12, "dhw": True, "dhw_total": "", "dhw_cop": "3"},
    }
    page = ArrayDashboardDialog("EWS-Anlage 1", states, None, array_index=1)
    card = page.btn_config
    text = card.warning_lbl.text()
    check(card.btn.property("state") == "warn", f"config card yellow ({card.btn.property('state')})")
    check("BHE distance not kept: 17 pair(s)" in text, f"card line {text!r}")
    check("Property distance not kept: 1 BHE(s)" in text, "card line on the property distance")
    states["boundary"]["d_min"] = "6"
    page.refresh()
    check("BHE distance not kept" not in page.btn_config.warning_lbl.text(), "6 m: no pair line on the card")
    problem = gui_adapter.dhw_problem(states["demand"])
    check(bool(problem) and page.btn_last.warning_lbl.text() == problem, "demand card shows dhw_problem")
    check(page.btn_last.btn.property("state") == "error", "demand card red")
    cards = {
        (page.btn_config.title_lbl.text(), page.btn_config.subtitle_lbl.text()),
        (page.btn_ews.title_lbl.text(), page.btn_ews.subtitle_lbl.text()),
        (page.btn_last.title_lbl.text(), page.btn_last.subtitle_lbl.text()),
        (page.btn_bilder.title_lbl.text(), page.btn_bilder.subtitle_lbl.text()),
    }
    expected = {
        ("System configuration", "Define the available area and the BHE layout."),
        ("BHE", "Configure borehole heat exchangers (type, heat carrier fluid)."),
        ("Heating / cooling demand", "Manage load profiles."),
        ("Image documentation", "Photos and plans for the report."),
    }
    check(cards == expected, "the four card texts of T2")
    page.close()
    page.deleteLater()


# ------------------------------------------------------------------ 4 the start view
def check_start_view(host, settings, geo, config_dialog):
    print("\n4. Where the map opens (Berlin / Munich)")
    settings.save({"project_lat": GARCHING[0], "project_lon": GARCHING[1]})
    ring = [[48.2615, 11.6675], [48.2615, 11.6685], [48.2625, 11.6685], [48.2625, 11.6675]]
    other = {
        "number": 2,
        "name": "BHE system 2",
        "line": "#000000",
        "fill": "#CCCCCC",
        "parts": [[ring]],
        "points": [list(p) for p in ring] + [[48.262, 11.668]],
    }
    context = {"pin": list(BERLIN), "systems": [other]}
    dlg = config_dialog.ConfigDialog(host, initial_data={}, map_context=context)
    view = dlg._start_view()
    check(view["source"] == "others", f"Berlin pin, Garching system: source {view['source']!r}")
    check(abs(view["centre"][0] - 52.52) > 1.0, f"not at 52.52 ({view['centre']})")
    check(abs(view["centre"][0] - 48.262) < 0.01 and view["bounds"] is not None, "opens at the other system, fitted")
    km = view.get("pin_km") or 0.0
    check(488.0 < km < 491.0, f"pin 489 km away ({km:.1f})")
    notice = dlg._map_notice or ("", False)
    shown = f"is {km:.0f} km from the other BHE systems: the map opens at their areas."
    check(shown in notice[0] and notice[1], f"far-pin notice {notice[0]!r}")
    lat, lon = dlg.get_center_coords()
    check(abs(lat - view["centre"][0]) < 1e-12 and abs(lon - view["centre"][1]) < 1e-12, "get_center_coords = the start view's centre")
    context = dlg._page_context()
    check(context["pin"] == BERLIN and context["systems"][0]["bhes"] == [[48.262, 11.668]], "page context: pin, the other system's BHE (not its corners)")
    dlg.close()
    dlg = config_dialog.ConfigDialog(host, initial_data={}, map_context={"pin": list(GARCHING), "systems": []})
    view = dlg._start_view()
    check(view["source"] == "pin" and view["centre"] == GARCHING, f"Garching pin, no systems: {view['source']!r} {view['centre']}")
    check(dlg._map_notice is None, "no notice for a pin at the system")
    dlg.close()
    dlg = config_dialog.ConfigDialog(host, initial_data={})
    view = dlg._start_view()
    check(view["source"] == "pin" and view["centre"] == GARCHING, "no context: the configured project location")
    dlg.close()


# ------------------------------------------------------------------ 5 the project window
def check_project_window(app):
    print("\n5. Project window (S3_multi_simulation)")
    from gui.core import compute_bridge
    from gui.core import project as project_mod
    import gui.windows.project_window as project_window
    from gui.widgets import page_chrome
    from gui.dialogs.config_dialog import ConfigDialog

    project_window.ComputeBridge = functools.partial(compute_bridge.ComputeBridge, run_dir=os.path.join(TMP, "runs"))
    project = project_mod.load_project(os.path.join(ROOT, "test", "stage_checks", "S3_multi_simulation.optigeos"))
    pw = project_window.ProjectWindow(project, None)
    pw.resize(1400, 900)
    pw.show()
    app.processEvents()
    try:
        context = pw.map_context()
        systems = context.get("systems") or []
        check(context.get("pin") == GARCHING, f"map_context pin {context.get('pin')}")
        check([s["number"] for s in systems] == [1, 2], f"2 systems ({[s['number'] for s in systems]})")
        check(all(s["points"] and s["parts"] for s in systems), "each with points and its area")
        check(all(s["line"].startswith("#") and s["fill"].startswith("#") for s in systems), "each with its colours")
        check([s["number"] for s in pw.map_context(exclude=1)["systems"]] == [2], "exclude=1 leaves system 2")
        content = pw._map_content()
        check(content[3] is not None and list(content[3][:2]) == GARCHING, "the overview map holds the pin")
        check(content[3] is not None and content[3][2] == "Project location", "with its tooltip")

        pw.show_array_dashboard("EWS-Anlage 1", pw.array1.array_states, 1)
        dashboard = pw._dashboards[1]
        dashboard.open_config_dialog()
        app.processEvents()
        dlg = dashboard.config_dialog
        check(isinstance(dlg, ConfigDialog), "the System configuration opens from system 1's page")
        got = dlg._map_context or {}
        check([s["number"] for s in got.get("systems") or []] == [2] and got.get("pin") == GARCHING, "it gets the context without system 1")
        check(dlg._start_view()["source"] == "own", "and opens at its own area")
        dlg.reject()
        app.processEvents()

        captured = {}

        class FakeDialog:
            def __init__(self, parent=None, title="", meta=None, context=None):
                captured.update(title=title, context=context)
                self.meta = None

            def exec(self):
                return 0

            def deleteLater(self):  # open_project_details deletes the closed form
                pass

        saved = page_chrome.NewProjectDialog
        page_chrome.NewProjectDialog = FakeDialog
        try:
            page_chrome.open_project_details(pw, editable=True)
        finally:
            page_chrome.NewProjectDialog = saved
        check(captured.get("context") == pw.map_context(), "editable Project details get map_context()")
    finally:
        pw._reset_project_state()
        pw._closing_confirmed = True  # no project question in a script (batch T3)
        pw.close()
        pw.deleteLater()  # with its map pages, while the application runs
        app.processEvents()


def main():
    from PySide6 import QtWebEngineWidgets  # noqa: F401  (before the QApplication)
    from PySide6.QtWidgets import QApplication, QWidget

    app = QApplication.instance() or QApplication([])
    from database import initialize as initialize_database

    initialize_database()
    from gui.core import geo, gui_adapter, settings
    from gui.core import project as project_mod
    from gui.dialogs import config_dialog

    host = QWidget()  # the dialogs' parent (owner of their windows)
    try:
        settings.save({"project_lat": GARCHING[0], "project_lon": GARCHING[1]})
        dlg, config = check_window(app, host, geo, config_dialog)
        check_map(app, dlg, geo, config)
        dlg.close()
        check_s4(host, project_mod, settings, config_dialog)
        settings.save({"project_lat": GARCHING[0], "project_lon": GARCHING[1]})
        check_overlap(app, host, geo, config_dialog)
        check_dashboard(app, config, gui_adapter)
        check_start_view(host, settings, geo, config_dialog)
        check_project_window(app)
    finally:
        # every window with a web page is deleted while the application still runs (their
        # pages must not outlive it), then the web engine gets a moment to wind them down
        from PySide6.QtCore import QCoreApplication, QEvent

        for widget in QApplication.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        host.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        wait(app, 500)
        shutil.rmtree(TMP, ignore_errors=True)
    print()
    if FAILED:
        print(f"{len(FAILED)} check(s) failed:")
        for what in FAILED:
            print(f"  - {what}")
        return 1
    print("all checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
