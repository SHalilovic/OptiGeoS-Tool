# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the pipe distance definition (batch T2, the project partner's EED question; about 10 s).

    python -B test/checks/pipe_spacing_check.py [--png DIR]

The pipe distance is stored as typed together with how it is measured (centre or clear
distance, of opposite or adjacent pipes; ``gui/core/pipe_spacing.py``).  A missing
definition keeps the meaning of every value saved before T2 (Single-U: centres of the two
pipes, Double-U: centres of adjacent pipes), which is the calculation's own.

1. Conversion: 70 mm opposite written four ways (2U, 32 mm pipes) gives one internal value
   (1e-12 mm) and r_c 35.0 mm; a value of the legacy definition passes bit-identically
   (0.1 mm grid, 20-200 mm, 1U and 2U); the other definitions follow the direct formulas;
   1U reads "*_adjacent" as "*_opposite"; unknown codes mean the legacy definition.
2. Validation: 2U DN50 at 70 opposite overlaps (smallest value 70.7, shown 70.8); 2U DN32
   at 70 adjacent in 152 mm is fine; the old "Testdaten" geometry as 2U legacy reaches
   outside (needs 150.8 mm); the bounds are exact for every definition and the rounding
   of the messages goes the safe way.
3. BHE window: S1 state (2U, "70", no key) shows "centre distance of adjacent pipes", saves
   no key and draws r_c 49.5 mm; switched to opposite the value stays "70", r_c is 35.0,
   the key is written and the (i) note lists 49.5; a Single-U name lists two items; a new
   window starts with EED's definition; the autofill of a library type takes its
   definition; type changes keep the code; the validation texts name the bounds; every
   test project re-saved through the window keeps its keys; the library save writes the
   definition and asks before it replaces another one; the cross section is drawn as the
   definition says (pixels at the pipe centres, the diagonal line for "opposite").
4. Library: the shipped JSON carries the definition on every BHE type and no "Testdaten"
   entry; the table shows the definition column; the form's choice follows the typed name;
   ``_pipe_problems`` reads the definition; an own entry round-trips the key through the
   per-user store (temporary data folder).
5. Texts: ``pipe_spacing.describe`` / ``definition_of`` (English UI and the German report
   text), labels and in-sentence texts for every code; ``pipe_spacing`` imports no
   ``gui_adapter``; every new translatable text is a one-line call.

The gui_adapter part (conversion in ``_parameters``, ``inputs_key``, Rb through the core,
summary row, strict set-up message) is checked by ``adapter_t2_check.py``.

``--png DIR`` saves the BHE window and the cross sections there for a look.
Exit code 1 on a failed check.
"""

from __future__ import annotations

import ast
import copy
import glob
import json
import math
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# never the user's own library or logs: a temporary data folder unless one is given
for _env in ("OPTIGEOS_DATA_DIR", "OPTIGEOS_LOG_DIR"):
    if not os.environ.get(_env):
        os.environ[_env] = tempfile.mkdtemp(prefix="pipe_spacing_check_")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QDialog,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

APP = QApplication.instance() or QApplication([])

from gui.core import db_manager as dbm  # noqa: E402
from gui.core import pipe_spacing as ps  # noqa: E402
from gui.dialogs import bhe_dialog, library_dialog  # noqa: E402
from gui.dialogs.bhe_dialog import BHEDialog  # noqa: E402
from gui.dialogs.library_dialog import LibraryDialog  # noqa: E402
from gui.widgets.bhe_section import draw_cross_section  # noqa: E402

FAILED = []
SQRT2 = math.sqrt(2.0)
FIELD = "Mittenabstand U-Rohr"
PNG_DIR = None


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)


class _Box:
    """Message boxes that answer at once (offscreen) and remember what they were asked."""

    StandardButton = QMessageBox.StandardButton
    calls = []
    answer = QMessageBox.StandardButton.Yes

    @staticmethod
    def warning(_parent, _title, text, *_args, **_kwargs):
        _Box.calls.append(("warning", text))
        return QMessageBox.StandardButton.Ok

    @staticmethod
    def information(_parent, _title, text, *_args, **_kwargs):
        _Box.calls.append(("information", text))
        return QMessageBox.StandardButton.Ok

    @staticmethod
    def question(_parent, _title, text, *_args, **_kwargs):
        _Box.calls.append(("question", text))
        return _Box.answer


bhe_dialog.QMessageBox = _Box
library_dialog.QMessageBox = _Box


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _projects():
    return sorted(
        set(glob.glob(os.path.join(ROOT, "test", "*.optigeos")))
        | set(glob.glob(os.path.join(ROOT, "test", "stage_checks", "*.optigeos")))
    )


def _explicit_r_c(value, code, d_p, bhe_type):
    """r_c [mm] straight from the words of the definition (not through pipe_spacing)."""
    centre = value + d_p if code.startswith("clear") else value
    if bhe_type == "1U" or code.endswith("opposite"):
        return centre / 2.0  # the two pipes of a Single-U / opposite corners of the square
    return centre / SQRT2  # adjacent corners: the side of the square


# --- 1 conversion -------------------------------------------------------------------------
def check_conversion():
    d_p = 32.0
    ways = (
        (70.0, ps.CENTRE_OPPOSITE),
        (70.0 / SQRT2, ps.CENTRE_ADJACENT),
        (70.0 - d_p, ps.CLEAR_OPPOSITE),
        (70.0 / SQRT2 - d_p, ps.CLEAR_ADJACENT),
    )
    target = 70.0 / SQRT2
    internals = [ps.internal_distance(v, c, d_p, "2U") for v, c in ways]
    radii = [ps.centre_radius(v, c, d_p, "2U") for v, c in ways]
    check(
        all(abs(x - target) <= 1e-12 for x in internals),
        f"70 mm opposite written four ways: internal {[f'{x:.12f}' for x in internals]} mm",
    )
    check(all(abs(r - 35.0) <= 1e-12 for r in radii), f"... r_c {[f'{r:.12f}' for r in radii]}")
    same = True
    for k in range(200, 2001):
        value = k / 10.0
        for bhe_type in ("1U", "2U"):
            out = ps.internal_distance(value, ps.LEGACY[bhe_type], d_p, bhe_type)
            same &= out is value or (out == value and repr(out) == repr(value))
            out = ps.internal_distance(value, None, d_p, bhe_type)
            same &= out is value or (out == value and repr(out) == repr(value))
    check(same, "legacy definition (and no definition): the value passes bit-identically")
    formulas = True
    for k in range(200, 2001, 7):
        v = k / 10.0
        for bhe_type in ("1U", "2U"):
            for code in ps.definitions_for(bhe_type):
                r_c = _explicit_r_c(v, code, d_p, bhe_type)
                internal = 2.0 * r_c if bhe_type == "1U" else SQRT2 * r_c
                got = ps.internal_distance(v, code, d_p, bhe_type)
                formulas &= abs(got - internal) <= 1e-9
                formulas &= abs(ps.centre_radius(v, code, d_p, bhe_type) - r_c) <= 1e-9
                back = ps.value_for(r_c, code, d_p, bhe_type)
                formulas &= abs(back - v) <= 1e-9
                eq = ps.equivalents(v, code, d_p, bhe_type)
                formulas &= set(eq) == set(ps.definitions_for(bhe_type)) | {"axis"}
                formulas &= abs(eq["axis"] - r_c) <= 1e-9 and abs(eq[code] - v) <= 1e-9
    check(formulas, "every definition: internal value, r_c, value_for and equivalents agree")
    check(
        ps.normalize(ps.CENTRE_ADJACENT, "1U") == ps.CENTRE_OPPOSITE
        and ps.normalize(ps.CLEAR_ADJACENT, "1U") == ps.CLEAR_OPPOSITE
        and ps.normalize(ps.CLEAR_OPPOSITE, "1U") == ps.CLEAR_OPPOSITE,
        "1U: *_adjacent normalizes to *_opposite",
    )
    check(
        ps.normalize(None, "2U") == ps.CENTRE_ADJACENT
        and ps.normalize("bogus", "1U") == ps.CENTRE_OPPOSITE
        and ps.normalize(" Clear_Adjacent ", "2U") == ps.CLEAR_ADJACENT,
        "missing/unknown code = legacy of the type; case and spaces ignored",
    )
    check(
        ps.definitions_for("1U") == (ps.CENTRE_OPPOSITE, ps.CLEAR_OPPOSITE)
        and ps.definitions_for("2U") == ps.DEFINITIONS
        and ps.DEFINITIONS
        == ("centre_opposite", "centre_adjacent", "clear_opposite", "clear_adjacent")
        and ps.KEY == "pipe_distance_definition"
        and ps.LEGACY == {"1U": "centre_opposite", "2U": "centre_adjacent"}
        and ps.DEFAULT_NEW == "centre_opposite",
        "codes, KEY, LEGACY and DEFAULT_NEW as frozen",
    )


# --- 2 validation -------------------------------------------------------------------------
def check_validation():
    problems = ps.geometry_problems(70.0, ps.CENTRE_OPPOSITE, 50.0, 152.0, "2U")
    low = ps.min_value(ps.CENTRE_OPPOSITE, 50.0, "2U")
    check(
        problems == ["overlap"] and round(low, 1) == 70.7 and ps.round_up(low) == 70.8,
        f"2U DN50 at 70 opposite: {problems}, min_value {low:.4f} (shown {ps.round_up(low):g})",
    )
    problems = ps.geometry_problems(70.0, ps.CENTRE_ADJACENT, 32.0, 152.0, "2U")
    check(problems == [], f"2U DN32 at 70 adjacent in 152 mm: {problems}")
    problems = ps.geometry_problems(83.0, ps.LEGACY["2U"], 33.4, 150.0, "2U")
    need = ps.min_borehole_diameter(83.0, ps.LEGACY["2U"], 33.4, "2U")
    check(
        problems == ["outside"] and ps.round_up(need) == 150.8,
        f"old Testdaten geometry as 2U legacy: {problems}, needs {need:.3f} -> "
        f"{ps.round_up(need):g} mm",
    )
    check(
        ps.geometry_problems(83.0, ps.LEGACY["1U"], 33.4, 150.0, "1U") == [],
        "the same geometry as Single-U (S4) is fine",
    )
    bounds = True
    for bhe_type in ("1U", "2U"):
        for code in ps.definitions_for(bhe_type):
            for d_p, d_b in ((32.0, 152.0), (40.0, 152.0), (33.4, 150.0), (50.0, 115.0)):
                lo = ps.min_value(code, d_p, bhe_type)
                hi = ps.max_value(code, d_p, d_b, bhe_type)
                bounds &= "overlap" not in ps.geometry_problems(lo, code, d_p, d_b, bhe_type)
                bounds &= "overlap" in ps.geometry_problems(lo - 1e-6, code, d_p, d_b, bhe_type)
                bounds &= "outside" not in ps.geometry_problems(hi, code, d_p, d_b, bhe_type)
                bounds &= "outside" in ps.geometry_problems(hi + 1e-6, code, d_p, d_b, bhe_type)
                # the shown bounds are safe: a value rounded up does not overlap, one
                # rounded down stays inside
                bounds &= "overlap" not in ps.geometry_problems(
                    ps.round_up(lo), code, d_p, d_b, bhe_type
                )
                bounds &= "outside" not in ps.geometry_problems(
                    ps.round_down(hi), code, d_p, d_b, bhe_type
                )
                mid = (lo + hi) / 2.0
                need = ps.min_borehole_diameter(mid, code, d_p, bhe_type)
                r_c = ps.centre_radius(mid, code, d_p, bhe_type)
                bounds &= abs(need - (2.0 * r_c + d_p)) < 1e-9
                bounds &= "outside" not in ps.geometry_problems(mid, code, d_p, need, bhe_type)
    check(bounds, "min_value / max_value / min_borehole_diameter are exact bounds (all codes)")
    check(
        ps.round_up(70.0) == 70.0
        and ps.round_up(70.01) == 70.1
        and ps.round_up(150.78) == 150.8
        and ps.round_down(84.85) == 84.8
        and ps.round_down(84.0) == 84.0
        and ps.round_down(84.0999999) == 84.0,
        "rounding of the shown bounds: minimum up, maximum down, a value on the step stays",
    )


# --- 3 BHE window -------------------------------------------------------------------------
def _window(ews=None):
    return BHEDialog(None, initial_data=copy.deepcopy(ews) if ews else None)


def _grab(dlg, name):
    if PNG_DIR:
        dlg.resize(1200, 900)
        dlg.show()
        APP.processEvents()
        dlg.grab().save(os.path.join(PNG_DIR, name))
        dlg.hide()


def check_window():
    s1 = _load(os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    ews = s1["arrays"]["1"]["ews"]
    dlg = _window(ews)
    combo = dlg.cb_pipe_def
    check(
        combo.currentData() == ps.CENTRE_ADJACENT
        and combo.currentText() == "Centre distance of adjacent pipes"
        and combo.count() == 4,
        f"S1 (2U, '70', no key): {combo.currentData()} / {combo.currentText()!r}",
    )
    state = dlg.collect_state()
    check(ps.KEY not in state, "S1 saved unchanged: no definition key")
    check(
        abs(dlg.diagram.pipe_centre_radius() - 70.0 / SQRT2) < 1e-9
        and round(dlg.diagram.pipe_centre_radius(), 1) == 49.5,
        f"S1 drawing: r_c {dlg.diagram.pipe_centre_radius():.4f} mm",
    )
    note = dlg.tips_ews[FIELD].note()
    check("99.0" in note and "67.0" in note and "38.0" in note and "49.5" in note,
          "S1 (i) note: opposite 99.0, clear 67.0 / 38.0, axis 49.5 mm")
    check(not dlg.warning_lbl.text(), "S1 geometry valid")
    _grab(dlg, "bhe_s1_adjacent.png")

    combo.setCurrentIndex(combo.findData(ps.CENTRE_OPPOSITE))
    state = dlg.collect_state()
    note = dlg.tips_ews[FIELD].note()
    check(
        dlg.inputs_ews[FIELD].text() == "70"
        and abs(dlg.diagram.pipe_centre_radius() - 35.0) < 1e-12
        and state.get(ps.KEY) == ps.CENTRE_OPPOSITE
        and "49.5" in note
        and "35.0" in note,
        f"switched to opposite: value {dlg.inputs_ews[FIELD].text()!r}, r_c "
        f"{dlg.diagram.pipe_centre_radius():.4f}, key {state.get(ps.KEY)}, note has 49.5",
    )
    check(dlg.diagram.definition == ps.CENTRE_OPPOSITE, "the drawing gets the definition")
    _grab(dlg, "bhe_s1_opposite.png")
    combo.setCurrentIndex(combo.findData(ps.CENTRE_ADJACENT))
    check(ps.KEY not in dlg.collect_state(), "back to the legacy definition: the key is removed")

    # a blank value: no key whatever the definition (the template's value keeps its meaning)
    combo.setCurrentIndex(combo.findData(ps.CLEAR_OPPOSITE))
    dlg.inputs_ews[FIELD].setText("")
    check(ps.KEY not in dlg.collect_state(), "blank pipe distance: no key")
    dlg.inputs_ews[FIELD].setText("70")

    # type changes: 2U clear_adjacent -> Single-U name -> clear_opposite; back keeps the code
    combo.setCurrentIndex(combo.findData(ps.CLEAR_ADJACENT))
    dlg.cb_ews.setEditText("Einfach-U Test")
    items_1u = [combo.itemData(i) for i in range(combo.count())]
    check(
        items_1u == [ps.CENTRE_OPPOSITE, ps.CLEAR_OPPOSITE]
        and combo.currentData() == ps.CLEAR_OPPOSITE,
        f"Single-U name: items {items_1u}, clear_adjacent -> {combo.currentData()}",
    )
    state = dlg.collect_state()
    check(state.get(ps.KEY) == ps.CLEAR_OPPOSITE, "Single-U clear: key clear_opposite")
    combo.setCurrentIndex(combo.findData(ps.CENTRE_OPPOSITE))
    check(ps.KEY not in dlg.collect_state(), "Single-U centre (its legacy): no key")
    dlg.cb_ews.setEditText("Doppel-U Test")
    check(combo.count() == 4 and combo.currentData() == ps.CENTRE_OPPOSITE,
          f"back to a Double-U name: 4 items, code kept ({combo.currentData()})")

    # validation texts of the window (DN50 at 70 opposite: overlap, 70.8 at least)
    dlg.inputs_ews["Außendurchmesser"].setText("50")
    text = dlg.warning_lbl.text()
    check(
        "Pipes overlap (pipe distance at least 70.8 mm with this definition)" in text
        and not dlg.collect_state()["geometry_valid"],
        f"DN50 at 70 opposite: {text!r}",
    )
    dlg.inputs_ews["Außendurchmesser"].setText("32")
    dlg.inputs_ews[FIELD].setText("90")  # r_c 45 + 16 <= 76: inside
    check(not dlg.warning_lbl.text(), "90 mm opposite in 152 mm fits (r_c 45 mm)")
    dlg.inputs_ews[FIELD].setText("130")  # r_c 65 + 16 = 81 > 76
    text = dlg.warning_lbl.text()
    check(
        "Pipes extend outside the borehole (pipe distance at most 120 mm or borehole "
        "diameter at least 162 mm)" in text,
        f"130 mm opposite in 152 mm: {text!r}",
    )
    dlg.inputs_ews["Bohrlochdurchmesser"].setText("60")  # no distance fits 32 mm pipes
    text = dlg.warning_lbl.text()
    check(
        "Pipes extend outside the borehole (borehole diameter at least 162 mm)" in text,
        f"130 mm opposite in 60 mm: {text!r}",
    )
    dlg.deleteLater()

    # a 1U state with a stored "*_adjacent" code reads as the opposite one
    s4 = _load(os.path.join(ROOT, "test", "stage_checks", "S4_sim2.optigeos"))
    ews_1u = copy.deepcopy(s4["arrays"]["1"]["ews"])
    dlg = _window(ews_1u)
    check(
        dlg.cb_pipe_def.count() == 2
        and dlg.cb_pipe_def.currentData() == ps.CENTRE_OPPOSITE
        and ps.KEY not in dlg.collect_state()
        and abs(dlg.diagram.pipe_centre_radius() - 41.5) < 1e-12,
        "S4 (1U, '83', no key): two items, centre_opposite, no key, r_c 41.5 mm",
    )
    note = dlg.tips_ews[FIELD].note()
    check("83.0" in note and "49.6" in note and "41.5" in note,
          "S4 (i) note: centres 83.0, clear 49.6, axis 41.5 mm")
    dlg.deleteLater()
    ews_1u[ps.KEY] = ps.CLEAR_ADJACENT
    dlg = _window(ews_1u)
    check(
        dlg.cb_pipe_def.currentData() == ps.CLEAR_OPPOSITE
        and dlg.collect_state().get(ps.KEY) == ps.CLEAR_OPPOSITE,
        "1U with a stored clear_adjacent: shown and saved as clear_opposite",
    )
    dlg.deleteLater()

    # a new window, the autofill of a library type
    dlg = _window()
    check(dlg.cb_pipe_def.currentData() == ps.DEFAULT_NEW, "a new window: centre_opposite")
    dlg.inputs_ews[FIELD].setText("70")
    check(dlg.collect_state().get(ps.KEY) == ps.CENTRE_OPPOSITE,
          "a new 2U with a typed value saves centre_opposite")
    index = dlg.cb_ews.findText("Double-U PE DN32 SDR-11")
    dlg.cb_ews.setCurrentIndex(index)
    check(
        index > 0
        and dlg.cb_pipe_def.currentData() == ps.CENTRE_ADJACENT
        and dlg.inputs_ews[FIELD].text() in ("70.0", "70")
        and ps.KEY not in dlg.collect_state(),
        f"autofill Double-U PE DN32 SDR-11: {dlg.cb_pipe_def.currentData()}, no key",
    )
    index = dlg.cb_ews.findText("Single-U PE DN32 SDR-11")
    dlg.cb_ews.setCurrentIndex(index)
    check(dlg.cb_pipe_def.count() == 2 and dlg.cb_pipe_def.currentData() == ps.CENTRE_OPPOSITE,
          "autofill Single-U PE DN32 SDR-11: two items, centre_opposite")
    dlg.deleteLater()

    # every test project through the window: the keys stay as they were
    same = []
    for path in _projects():
        project = _load(path)
        for number, states in (project.get("arrays") or {}).items():
            ews = (states or {}).get("ews")
            if not ews:
                continue
            dlg = _window(ews)
            new = dlg.collect_state()
            dlg.deleteLater()
            same.append((os.path.basename(path), number, ps.KEY not in new))
    bad = [f"{p} #{n}" for p, n, ok in same if not ok]
    check(not bad and len(same) >= 19,
          f"{len(same)} stored BHE states re-saved through the window: no definition key {bad}")
    APP.processEvents()


def check_library_save():
    _Box.calls.clear()
    dlg = _window()
    dlg.cb_ews.setEditText("Check 2U EED")
    for field, value in (
        ("Außendurchmesser", "32"),
        ("Wandstärke", "2.9"),
        (FIELD, "70"),
        ("Wärmeleitfähigkeit", "0.42"),
        ("Bohrlochdurchmesser", "152"),
    ):
        dlg.inputs_ews[field].setText(value)
    dlg.cb_pipe_def.setCurrentIndex(dlg.cb_pipe_def.findData(ps.CENTRE_OPPOSITE))
    dlg.save_custom_ews()
    stored = dbm.user_entry("ews_types", "Check 2U EED")
    check(stored is not None and stored.get(ps.KEY) == ps.CENTRE_OPPOSITE,
          f"BHE window library save writes the key: {stored and stored.get(ps.KEY)}")
    _Box.calls.clear()
    dlg.save_custom_ews()
    check(not any(kind == "question" for kind, _t in _Box.calls),
          "saved again unchanged: no replace question")
    dlg.cb_pipe_def.setCurrentIndex(dlg.cb_pipe_def.findData(ps.CLEAR_OPPOSITE))
    _Box.calls.clear()
    dlg.inputs_ews[FIELD].setText("38")
    dlg.save_custom_ews()
    stored = dbm.user_entry("ews_types", "Check 2U EED")
    check(
        any(kind == "question" for kind, _t in _Box.calls)
        and stored.get(ps.KEY) == ps.CLEAR_OPPOSITE
        and float(stored.get("mittenabstand")) == 38.0,
        "another definition: asked, then replaced (clear_opposite, 38)",
    )
    # an own entry saved before T2 (no key) has the legacy meaning of its type
    dbm.add_entries(
        "ews_types",
        [{"name": "Check old 2U", "aussen_durchmesser": 32, "wandstaerke": 2.9,
          "mittenabstand": 70, "waermeleitfaehigkeit": 0.42, "bohrloch_durchmesser": 152}],
    )
    dlg.cb_ews.setEditText("Check old 2U")
    dlg.inputs_ews[FIELD].setText("70")
    dlg.cb_pipe_def.setCurrentIndex(dlg.cb_pipe_def.findData(ps.CENTRE_ADJACENT))
    _Box.calls.clear()
    dlg.save_custom_ews()
    check(not any(kind == "question" for kind, _t in _Box.calls)
          and dbm.user_entry("ews_types", "Check old 2U").get(ps.KEY) == ps.CENTRE_ADJACENT,
          "old own entry without a key = adjacent: same values, no question, key added")
    dlg.deleteLater()


def _pixel(image, x, y):
    return QColor(image.pixel(int(x), int(y)))


def check_drawing():
    size = 300
    grout = QColor("#C89E19")
    inlet, outlet = QColor("#4285F4"), QColor("#FF5252")
    ok_centres, ok_lines = True, True
    for layout in ("1U", "2U-adjacent", "2U-diagonal"):
        bhe_type = "1U" if layout == "1U" else "2U"
        for code in ps.definitions_for(bhe_type):
            value = 70.0 if code.startswith("centre") else 38.0
            image = QImage(size, size, QImage.Format.Format_ARGB32)
            image.fill(Qt.GlobalColor.white)
            painter = QPainter(image)
            draw_cross_section(painter, size, size, 32.0, value, 152.0, layout, code)
            painter.end()
            if PNG_DIR:
                image.save(os.path.join(PNG_DIR, f"section_{layout}_{code}.png"))
            r_c = _explicit_r_c(value, code, 32.0, bhe_type)
            if bhe_type == "1U":
                points = [(-r_c, 0.0), (r_c, 0.0)]
            else:
                h = r_c / SQRT2
                points = [(-h, -h), (h, -h), (-h, h), (h, h)]
            for x, y in points:
                # beside the centre, clear of the diagonal dimension line and its end ticks
                colour = _pixel(image, size / 2 + x + 7, size / 2 + y)
                ok_centres &= colour in (inlet, outlet)
            # the line of opposite pipes of a Double-U crosses the borehole centre
            near = [_pixel(image, size / 2 + dx, size / 2 + dy)
                    for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
            dark = any(c.red() < 120 for c in near)
            if bhe_type == "2U" and code.endswith("opposite"):
                ok_lines &= dark
            else:
                ok_lines &= not dark and _pixel(image, size / 2, size / 2) == grout
    check(ok_centres, "cross section: the pipes sit where the definition puts them (3 layouts)")
    check(ok_lines, "cross section: diagonal line for opposite Double-U pipes, else the row")
    # a call without the definition draws the legacy meaning (as before T2)
    a = QImage(size, size, QImage.Format.Format_ARGB32)
    b = QImage(size, size, QImage.Format.Format_ARGB32)
    for image, code in ((a, None), (b, ps.CENTRE_ADJACENT)):
        image.fill(Qt.GlobalColor.white)
        painter = QPainter(image)
        draw_cross_section(painter, size, size, 32.0, 70.0, 152.0, "2U-adjacent", code)
        painter.end()
    check(a == b, "no definition = the legacy definition of the type")


# --- 4 library ----------------------------------------------------------------------------
def check_library():
    with open(os.path.join(ROOT, "data", "bhe_database.json"), "rb") as f:
        raw = f.read()
    data = json.loads(raw.decode("utf-8"))
    types = data["ews_types"]
    from gui.core.gui_adapter import bhe_type_from_name

    check(
        all(e.get(ps.KEY) == ps.LEGACY[bhe_type_from_name(e["name"])] for e in types)
        and not any("Testdaten" in e["name"] for e in types)
        and len(types) == 10,
        f"shipped JSON: {len(types)} BHE types, each with its legacy definition, no Testdaten",
    )
    check(
        raw.count(b"\r\n") == raw.count(b"\n") and not raw.endswith(b"\n"),
        "shipped JSON: CRLF, no final newline",
    )

    lib = LibraryDialog(None)
    lib.category.setCurrentIndex(lib.category.findData("ews_types"))
    headers = [lib.table.horizontalHeaderItem(i).text() for i in range(lib.table.columnCount())]
    at = headers.index("s [mm]") if "s [mm]" in headers else -1  # batch P3: short header
    row = next(
        (i for i, r in enumerate(lib._rows) if r.get("name") == "Single-U PE DN32 SDR-11"), -1
    )
    cell = lib.table.item(row, at + 1).text() if row >= 0 and at >= 0 else ""
    check(
        at > 0 and headers[at + 1] == "Pipe distance measured as"
        and cell == "Centre distance of opposite pipes",
        f"library table: {headers[at:at + 2]}, Single-U DN32: {cell!r}",
    )
    own = next((r for r in lib._rows if r.get("name") == "Check old 2U"), None)
    if own is not None:
        cell = lib.table.item(lib._rows.index(own), at + 1).text()
        check(cell == "Centre distance of adjacent pipes", f"own 2U entry: {cell!r}")

    # the form's choice follows the typed name and is preset from the entry
    form = QDialog()
    column = QVBoxLayout(form)
    name_edit = QLineEdit("Double-U Check")
    combo = lib._definition_choice(column, name_edit, None)
    first = (combo.count(), combo.currentData())
    name_edit.setText("Einfach-U Check")
    second = (combo.count(), combo.currentData())
    combo2 = lib._definition_choice(column, QLineEdit("Old 2U"), {"name": "Old 2U"})
    check(
        first == (4, ps.CENTRE_OPPOSITE) and second == (2, ps.CENTRE_OPPOSITE)
        and combo2.currentData() == ps.CENTRE_ADJACENT,
        f"library form: new {first}, Single-U name {second}, old 2U entry "
        f"{combo2.currentData()}",
    )

    def values(name, outer, distance, bore, code=None):
        out = {"aussen_durchmesser": outer, "wandstaerke": 3.0, "mittenabstand": distance,
               "waermeleitfaehigkeit": 0.42, "bohrloch_durchmesser": bore}
        if code is not None:
            out[ps.KEY] = code
        return out

    p1 = lib._pipe_problems("Double-U DN50", values("Double-U DN50", 50.0, 70.0, 152.0,
                                                    ps.CENTRE_OPPOSITE))
    p2 = lib._pipe_problems("Double-U DN50", values("Double-U DN50", 50.0, 70.0, 152.0))
    p3 = lib._pipe_problems("Testdaten", values("Testdaten", 33.4, 83.0, 150.0))
    p4 = lib._pipe_problems("Einfach-U", values("Einfach-U", 33.4, 49.6, 150.0,
                                                ps.CLEAR_ADJACENT))
    check(
        len(p1) == 1 and p1[0][0] == "mittenabstand"
        and "at least 70.8 mm with this definition, or the pipes overlap" in p1[0][1],
        f"_pipe_problems DN50 70 opposite: {p1}",
    )
    check(p2 == [], f"_pipe_problems DN50 70 without a key (2U legacy adjacent): {p2}")
    check(
        len(p3) == 1 and p3[0][0] == "bohrloch_durchmesser" and "150.8 mm" in p3[0][1]
        and "Double-U" in p3[0][1],
        f"_pipe_problems old Testdaten as 2U: {p3}",
    )
    check(p4 == [], f"_pipe_problems 1U 49.6 clear (= 83 centre) in 150 mm: {p4}")

    # an own entry through the form path round-trips the key (per-user store)
    editors = {}
    for field, text in (("aussen_durchmesser", "40"), ("wandstaerke", "3.7"),
                        ("mittenabstand", "90"), ("waermeleitfaehigkeit", "0.42"),
                        ("bohrloch_durchmesser", "152")):
        editors[field] = QLineEdit(text)
    _Box.calls.clear()
    saved = lib._apply_entry(form, "ews_types", None, "Check EED DN40", editors,
                             {ps.KEY: ps.CENTRE_OPPOSITE})
    stored = dbm.user_entry("ews_types", "Check EED DN40")
    check(
        saved and stored is not None and stored.get(ps.KEY) == ps.CENTRE_OPPOSITE
        and float(stored.get("mittenabstand")) == 90.0,
        f"library form save: key {stored and stored.get(ps.KEY)}, value "
        f"{stored and stored.get('mittenabstand')} ({_Box.calls})",
    )
    in_db = next((e for e in dbm.load_database()["ews_types"]
                  if e.get("name") == "Check EED DN40"), {})
    check(in_db.get(ps.KEY) == ps.CENTRE_OPPOSITE, "load_database lists it with its key")
    editors["mittenabstand"].setText("50")
    _Box.calls.clear()
    saved = lib._apply_entry(form, "ews_types", stored, "Check EED DN40", editors,
                             {ps.KEY: ps.CENTRE_OPPOSITE})
    check(not saved and any("at least 56.6 mm with this definition" in t for _k, t in _Box.calls),
          f"DN40 at 50 opposite is refused (at least 56.6 mm): {_Box.calls}")
    form.deleteLater()
    lib.deleteLater()


# --- 5 texts ------------------------------------------------------------------------------
_NEW_SOURCES = {
    "gui/core/pipe_spacing.py": [
        "Centre distance of opposite pipes",
        "Centre distance of adjacent pipes",
        "Clear distance of opposite pipes",
        "Clear distance of adjacent pipes",
        "centre distance of opposite pipes",
        "centre distance of adjacent pipes",
        "clear distance of opposite pipes",
        "clear distance of adjacent pipes",
    ],
    "gui/dialogs/bhe_dialog.py": [
        "Pipe distance",
        "How the pipe distance is measured",
        "Distance between the pipes, in mm, measured as chosen under the value: between "
        "the pipe centres or between the outer pipe walls (clear distance), of two opposite "
        "or two adjacent pipes. EED gives the Double-U value as the centre distance of "
        "opposite pipes. Single-U: the two pipes lie opposite each other. Double-U: the four "
        "pipes sit on the corners of a square. The pipes must not overlap and must stay "
        "inside the borehole.",
        "With these values: centres of the two pipes %1 mm apart, clear distance %2 mm; pipe "
        "centres %3 mm from the borehole axis.",
        "With these values: centres of opposite pipes %1 mm apart, of adjacent pipes %2 mm; "
        "clear distance of opposite pipes %3 mm, of adjacent pipes %4 mm; pipe centres %5 mm "
        "from the borehole axis.",
        "Pipes overlap (pipe distance at least %1 mm with this definition)",
        "Pipes extend outside the borehole (pipe distance at most %1 mm or borehole diameter "
        "at least %2 mm)",
        "Pipes extend outside the borehole (borehole diameter at least %1 mm)",
    ],
    "gui/dialogs/library_dialog.py": [
        "Pipe distance [mm]",
        "Pipe distance measured as",
        "%1 must be at least %2 mm with this definition, or the pipes overlap.",
    ],
}
_CALLS = ("tr(", "translate(", "QT_TRANSLATE_NOOP(", "bind(")


def check_texts():
    check(
        ps.describe("70", ps.CENTRE_OPPOSITE, german=True)
        == "70 mm (Mittelpunktabstand gegenüberliegender Rohre)",
        f"describe german: {ps.describe('70', ps.CENTRE_OPPOSITE, german=True)!r}",
    )
    check(
        ps.describe("70", ps.CENTRE_OPPOSITE) == "70 mm (centre distance of opposite pipes)",
        f"describe (English UI): {ps.describe('70', ps.CENTRE_OPPOSITE)!r}",
    )
    check(
        ps.describe("70,50", ps.CLEAR_ADJACENT, german=True)
        == "70,5 mm (lichter Abstand benachbarter Rohre)"
        and ps.describe(" 70.0 ", ps.CENTRE_ADJACENT) == "70 mm (centre distance of adjacent pipes)"
        and ps.describe(83, ps.CENTRE_OPPOSITE, german=True)
        == "83 mm (Mittelpunktabstand gegenüberliegender Rohre)",
        "describe: comma accepted, :g, decimal comma in the German text, numbers too",
    )
    check(
        ps.describe("", ps.CENTRE_OPPOSITE) is None
        and ps.describe(None, ps.CENTRE_OPPOSITE) is None
        and ps.describe("abc", ps.CENTRE_OPPOSITE) is None
        and ps.describe("nan", ps.CENTRE_OPPOSITE) is None,
        "describe: None when blank or not a number",
    )
    check(ps.describe("70", "bogus") == "70 mm", "describe: an unknown code gives the value alone")
    check(
        ps.definition_of({}, "2U") == ps.CENTRE_ADJACENT
        and ps.definition_of(None, "1U") == ps.CENTRE_OPPOSITE
        and ps.definition_of({ps.KEY: ps.CENTRE_ADJACENT}, "1U") == ps.CENTRE_OPPOSITE
        and ps.definition_of({ps.KEY: ps.CLEAR_ADJACENT}, "2U") == ps.CLEAR_ADJACENT
        and ps.definition_of({ps.KEY: "bogus"}, "2U") == ps.CENTRE_ADJACENT,
        "definition_of: stored key normalized, else the legacy definition",
    )
    s5 = _load(os.path.join(ROOT, "test", "stage_checks", "S5_monthly_peaks.optigeos"))
    ews = s5["arrays"]["1"]["ews"]
    text = ps.describe(ews["ews"][FIELD], ps.definition_of(ews, "2U"), german=True)
    check(text == "70 mm (Mittelpunktabstand benachbarter Rohre)", f"S5 report row: {text!r}")
    check(
        set(ps.REPORT_DE) == set(ps.DEFINITIONS)
        and all(ps.label(c) and ps.in_text(c) for c in ps.DEFINITIONS)
        and ps.label("bogus") == "" and ps.in_text(None) == "",
        "labels, in-sentence texts and REPORT_DE for every code",
    )
    tree = ast.parse(open(os.path.join(ROOT, "gui", "core", "pipe_spacing.py"),
                          encoding="utf-8").read())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module or "")
    check(imported == {"__future__", "math", "PySide6.QtCore"},
          f"pipe_spacing imports only {sorted(imported)} (no gui_adapter, Qt only QtCore)")
    missing = []
    for rel, sources in _NEW_SOURCES.items():
        with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
            lines = f.read().splitlines()
        for text in sources:
            literal = json.dumps(text, ensure_ascii=False)
            if not any(literal in line and any(c in line for c in _CALLS) for line in lines):
                missing.append(f"{rel}: {text[:40]}")
    check(not missing, f"new translatable texts are one-line calls {missing}")


def main():
    global PNG_DIR
    if "--png" in sys.argv:
        PNG_DIR = sys.argv[sys.argv.index("--png") + 1]
        os.makedirs(PNG_DIR, exist_ok=True)
    start = time.perf_counter()
    print("1. conversion")
    check_conversion()
    print("2. validation")
    check_validation()
    print("3. BHE window")
    check_window()
    check_library_save()
    check_drawing()
    print("4. library")
    check_library()
    print("5. texts")
    check_texts()
    print(f"{len(FAILED)} failed, {time.perf_counter() - start:.1f} s")
    if not FAILED:
        print("all checks passed")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
