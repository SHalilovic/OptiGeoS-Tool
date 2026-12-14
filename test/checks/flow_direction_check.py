# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the flow direction as an azimuth in the Subsurface window (batch P1,
unit U9, items PE-08 / V-24; offscreen, about 20 s).

    python -B test/checks/flow_direction_check.py                  # every part, English
    python -B test/checks/flow_direction_check.py --lang de        # the same in German
    python -B test/checks/flow_direction_check.py --part roundtrip,form

The stored key ``adv_direction_deg`` keeps the mathematical convention (0° = east, counted
counter-clockwise, the direction the water flows to); the window shows and takes the
azimuth (0° = north, clockwise, also where the water flows to) with
:mod:`gui.core.flow_direction`.

Parts:

* ``roundtrip``: every stored direction 0 ... 359.5 step 0.5 -> the azimuth text -> the
  stored text again is the same number (``.12g``); four fixed pairs (math 90 = N, 0 = E,
  180 = W, 270 = S); a decimal comma is read; no "-0".
* ``form``: ``test/stage_checks/S1_simulation.optigeos`` (stored "90") shows "0" and the
  compass point "N", the compass arrow points to 0°; typing 30 stores "60" (compass "NNE"),
  typing 90 stores "0" and the run parameters get the direction [1, 0] (east), "22,5"
  stores "67.5"; the caption, the unit and the (i) say "azimuth".
* ``unchanged``: every system of S1 and ``test/Beispielprojekt.optigeos`` opened and saved
  without an edit: the stored direction text is bit-identical, the saved dict equals the
  stored one (S1: apart from the λ / cᵥ the form fills in from the library for blank cells,
  the rule of batch 3), ``run_cache.inputs_key`` of the project saved the way the project
  window saves it is the stored one, and a second save gives the identical dict.
* ``required``: with groundwater ticked a blank or non-numeric direction is red with
  "Enter the flow direction as an azimuth, 0–360°" and Save emits nothing; unticked it is
  not marked and Save works; a typed 45 is saved as "45".

``--lang de`` runs the same parts with the German interface (the new texts through the
German proposals of the hand-back until the translation file has them).  Exit code 1 on a
failed check.
"""

from __future__ import annotations

import argparse
import copy
import os
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# own folders: the check never reads or changes the user's settings, library or logs
TMP = tempfile.mkdtemp(prefix="optigeos_flow_direction_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs")):
    os.environ[_key] = os.path.join(TMP, _sub)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

from PySide6 import QtWebEngineWidgets  # noqa: E402,F401  (before the QApplication)
from PySide6.QtCore import QCoreApplication, QEvent, QTranslator  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QWidget  # noqa: E402

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import flow_direction, gui_adapter, project, run_cache, settings  # noqa: E402
from gui.core.i18n import apply_language  # noqa: E402
from gui.style import load_style, scale_app_font, set_text_size  # noqa: E402

initialize_database()
settings.load()
APP.setStyle("Fusion")
set_text_size(100)
scale_app_font(APP)
APP.setStyleSheet(load_style("app.qss", "buttons.qss"))

from gui.dialogs.subsurface_dialog import SubsurfaceDialog  # noqa: E402

PARTS = ("roundtrip", "form", "unchanged", "required")
S1 = os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos")
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
FAILED = []
KEEP = []  # pages and dialogs stay alive until the end

# the German proposals of the new texts (hand-back U9) while app_de.qm does not have them
GERMAN = {
    "Flow direction": "Fließrichtung",
    "° (azimuth)": "° (Azimut)",
    "Enter the flow direction as an azimuth, 0–360°": "Fließrichtung als Azimut eingeben, 0–360°",
    "Azimuth of the direction the groundwater flows towards, in degrees clockwise from north: 0° = north, 90° = east, 180° = south, 270° = west. It applies to all BHE systems of the project; the sensor locations and the initial layout in the System configuration follow it.": "Azimut der Richtung, in die das Grundwasser fließt, in Grad im Uhrzeigersinn ab Nord: 0° = Nord, 90° = Ost, 180° = Süd, 270° = West. Er gilt für alle EWS-Anlagen des Projekts; die Sensorpositionen und das Startlayout in der Anlagenkonfiguration folgen ihm.",
    "Include groundwater flow": "Grundwasserströmung berücksichtigen",
    "Off: the calculation runs without groundwater flow.": "Aus: Die Berechnung läuft ohne Grundwasserströmung.",
}


class _Proposals(QTranslator):
    """Translates the new texts of this unit into the German proposals (any context)."""

    def translate(self, context, source, disambiguation=None, n=-1):  # noqa: N802 (Qt API)
        """The proposal of ``source`` (None for every other text: the next translator; an
        empty string would count as a translation)."""
        del context, disambiguation, n
        return GERMAN.get(source)

    def isEmpty(self):  # noqa: N802 (Qt API)
        """Never empty."""
        return False


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==")


def settle(rounds=6):
    for _ in range(rounds):
        APP.processEvents()


class Page(QWidget):
    """A stand-in for the system page that opens the form (its states and name)."""

    def __init__(self, states=None, name="BHE system 1"):
        super().__init__()
        self.array_states = states if states is not None else {}
        self.array_name = name
        KEEP.append(self)


def load(path):
    """The project as the app reads it, not put on the recent-projects list."""
    add_recent, project.add_recent = project.add_recent, lambda _path: None
    try:
        return project.load_project(path)
    finally:
        project.add_recent = add_recent


def plant_states(proj, key):
    """A system's states with the shared subsurface, as the project window gives them."""
    states = dict(proj["arrays"][key])
    shared = project.shared_subsurface(proj)
    if shared:
        states["subsurface"] = project.plant_subsurface(shared, states.get("subsurface"))
    return states


def open_form(states):
    """The Subsurface window of a system, shown (as the system page opens it)."""
    page = Page(states)
    dlg = SubsurfaceDialog(
        page, initial_data=copy.deepcopy(states.get("subsurface") or {}), shared=True
    )
    KEEP.append(dlg)
    dlg.resize(1280, 820)
    dlg.show()
    settle()
    return dlg


def type_direction(dlg, text):
    """Type ``text`` into the direction field (as a user does: textEdited and textChanged)."""
    dlg.inp_adv_dir.setText(text)
    dlg.inp_adv_dir.textEdited.emit(text)
    settle(2)


# --- roundtrip ---------------------------------------------------------------------------
def part_roundtrip():
    section("roundtrip: stored (math) -> azimuth -> stored")
    bad = []
    count = 0
    for k in range(720):
        math_deg = k * 0.5
        stored = f"{math_deg:g}"
        shown = flow_direction.azimuth_text(stored)
        back = flow_direction.stored_text(shown)
        count += 1
        if back is None or float(back) != math_deg or back != f"{math_deg:.12g}" or "-" in shown:
            bad.append((stored, shown, back))
    check(not bad, f"{count} directions 0 ... 359.5 step 0.5 come back unchanged {bad[:5]}")
    pairs = [("90", "0", "N"), ("0", "90", "E"), ("180", "270", "W"), ("270", "180", "S"),
             ("45", "45", "NE"), ("135", "315", "NW")]
    got = [(s, flow_direction.azimuth_text(s), flow_direction.compass(
        float(flow_direction.azimuth_text(s)), "en")) for s, _a, _c in pairs]
    check(got == pairs, f"fixed pairs (stored, azimuth, compass) {got}")
    check(flow_direction.stored_text("22,5") == "67.5" and flow_direction.stored_text("") is None
          and flow_direction.stored_text("abc") is None and flow_direction.azimuth_text("") == "",
          "a decimal comma is read; blank and text give None / ''")
    check(flow_direction.compass(90, "de") == "O" and flow_direction.compass(225, "de") == "SW",
          "German compass points (O = Ost)")


# --- form ----------------------------------------------------------------------------------
def part_form(lang):
    section("form: S1 (stored '90') shows the azimuth")
    proj = load(S1)
    states = plant_states(proj, "1")
    stored = states["subsurface"].get("adv_direction_deg")
    dlg = open_form(states)
    check(stored == "90" and dlg.inp_adv_dir.text() == "0"
          and dlg.lbl_compass.text() == "N" and dlg.compass.azimuth == 0.0,
          f"stored {stored!r} shows {dlg.inp_adv_dir.text()!r} and {dlg.lbl_compass.text()!r} "
          f"(arrow {dlg.compass.azimuth})")
    check(dlg.collect_state()["adv_direction_deg"] == "90", "unedited: the stored text '90' is saved")
    labels = [w.text() for w in dlg.gw_flow.findChildren(type(dlg.lbl_compass))]
    if lang == "de":
        want = ("Fließrichtung", "° (Azimut)")
    else:
        want = ("Flow direction", "° (azimuth)")
    check(all(text in labels for text in want), f"caption and unit {want} are shown")
    note = dlg.btn_dir_info.note()
    check(("Azimut" in note and "Nord" in note) if lang == "de"
          else ("Azimuth" in note and "0° = north" in note and "90° = east" in note),
          f"the (i) explains the azimuth ({note[:60]}…)")
    check(dlg.inp_adv_dir.width() >= dlg.inp_adv_dir.fontMetrics().horizontalAdvance("359.5") + 8,
          f"the field shows '359.5' ({dlg.inp_adv_dir.width()} px)")
    type_direction(dlg, "30")
    check(dlg.collect_state()["adv_direction_deg"] == "60" and dlg.lbl_compass.text() == "NNE"
          and dlg.compass.azimuth == 30.0,
          f"typing 30 stores '60' ({dlg.collect_state()['adv_direction_deg']!r}, "
          f"{dlg.lbl_compass.text()!r})")
    type_direction(dlg, "90")
    state = dlg.collect_state()
    check(state["adv_direction_deg"] == "0", f"typing 90 (east) stores '0' ({state['adv_direction_deg']!r})")
    run_states = dict(states)
    run_states["subsurface"] = {**state, "gw_enabled": True, "adv_velocity": "1e-7"}
    params, _notes = gui_adapter.parameters_from_state(run_states)
    direction = (params.get("soil", {}).get("advection") or {}).get("direction")
    check(direction is not None and [round(float(c), 6) for c in direction] == [1.0, 0.0],
          f"the run gets the direction [1, 0] (east) for the azimuth 90 ({direction})")
    type_direction(dlg, "22,5")
    check(dlg.collect_state()["adv_direction_deg"] == "67.5", "a decimal comma: 22,5 stores '67.5'")
    type_direction(dlg, "0")
    check(dlg.collect_state()["adv_direction_deg"] == "90",
          "typed back to the shown text: the stored text again")
    kept = []
    for text in ("0.0", "450", "-90", "1,5e1"):
        dlg.load_state({**states["subsurface"], "adv_direction_deg": text})
        settle(2)
        kept.append((text, dlg.inp_adv_dir.text(), dlg.collect_state()["adv_direction_deg"]))
    check([(t, back) for t, _shown, back in kept] == [(t, t) for t, _s, _b in kept]
          and [shown for _t, shown, _b in kept] == ["90", "0", "180", "75"],
          f"other stored texts are shown as azimuths and saved back bit-identical {kept}")
    dlg.leave_without_asking()
    dlg.close()


# --- unchanged -----------------------------------------------------------------------------
def _save_like_window(proj, key, state):
    """``proj`` with the form's ``state`` saved in system ``key`` as the project window does
    it (ProjectWindow.share_subsurface: the shared part for all, each its own reference
    depth)."""
    out = copy.deepcopy(proj)
    project.set_shared_subsurface(out, state, int(key))
    shared = project.shared_subsurface(out)
    for other, states in (out.get("arrays") or {}).items():
        if states:
            own = state if other == key else states.get("subsurface")
            states["subsurface"] = project.plant_subsurface(shared, own)
    return out


def _layer_fill_only(stored_layers, saved_layers):
    """True when the two layer tables differ only by λ / cᵥ filled in from the library for
    blank cells (depth and material equal, every filled value the library's)."""
    if len(stored_layers or []) != len(saved_layers or []):
        return False
    for old, new in zip(stored_layers, saved_layers):
        old = list(old) + ["", "", "", ""]
        new = list(new) + ["", "", "", ""]
        if str(old[0]) != str(new[0]) or str(old[1]) != str(new[1]):
            return False
        library = gui_adapter.material_defaults(old[1])
        for position in (2, 3):
            if str(old[position]).strip() == str(new[position]).strip():
                continue
            if str(old[position]).strip():
                return False
            if library[position - 2] is None or float(new[position]) != float(library[position - 2]):
                return False
    return True


def part_unchanged():
    section("unchanged: saved without an edit")
    for path in (S1, EXAMPLE):
        name = os.path.basename(path)
        proj = load(path)
        key0 = run_cache.inputs_key(proj)
        for key, states in (proj.get("arrays") or {}).items():
            if not states:
                continue
            states = plant_states(proj, key)
            stored = copy.deepcopy(states.get("subsurface") or {})
            dlg = open_form(states)
            saved = dlg.collect_state()
            label = f"{name} system {key}"
            check("adv_direction_deg" in stored
                  and saved["adv_direction_deg"] == stored["adv_direction_deg"],
                  f"{label}: the direction text is bit-identical "
                  f"({stored.get('adv_direction_deg')!r} -> {saved['adv_direction_deg']!r}, "
                  f"shown {dlg.inp_adv_dir.text()!r})")
            differs = sorted(k for k in set(stored) | set(saved) if stored.get(k) != saved.get(k))
            if name.startswith("S1"):
                same = differs in ([], ["layers"]) and _layer_fill_only(
                    stored.get("layers"), saved.get("layers"))
                what = "equal apart from the library λ / cᵥ filled in (batch 3)"
            else:
                same = not differs
                what = "identical"
            check(same, f"{label}: the saved dict is {what} {differs}")
            after = _save_like_window(proj, key, saved)
            check(run_cache.inputs_key(after) == key0,
                  f"{label}: run_cache.inputs_key unchanged after the save")
            again = open_form(plant_states(after, key))
            second = again.collect_state()
            check(second == saved, f"{label}: a second save gives the identical dict")
            for form in (dlg, again):
                form.leave_without_asking()
                form.close()
            settle(2)


# --- required ------------------------------------------------------------------------------
def part_required(lang):
    section("required: a direction while groundwater is ticked")
    proj = load(S1)
    states = plant_states(proj, "1")
    dlg = open_form(states)
    emitted = []
    dlg.data_saved.connect(emitted.append)
    dlg.chk_gw.setChecked(True)
    settle(2)
    message = ("Fließrichtung als Azimut eingeben, 0–360°" if lang == "de"
               else "Enter the flow direction as an azimuth, 0–360°")
    for text in ("", "abc", "N"):
        type_direction(dlg, text)
        levels = dlg._mark_subsurface_fields()  # pylint: disable=protected-access
        note = dlg.inp_adv_dir._field_note  # pylint: disable=protected-access
        dlg.save_and_close()
        settle(2)
        check("invalid" in levels and dlg.inp_adv_dir.property("state") == "error"
              and note.text() == message and note.isVisible() and not emitted and dlg.isVisible(),
              f"groundwater on, direction {text!r}: red, '{note.text()}', Save emits nothing")
    dlg.chk_gw.setChecked(False)
    settle(2)
    check(dlg.inp_adv_dir.property("state") in ("", None) and not dlg.gw_flow.isVisible()
          and dlg.lbl_gw_off.isVisible(),
          "groundwater off: the field is not marked, the 'Off' line is shown")
    dlg.chk_gw.setChecked(True)
    type_direction(dlg, "45")
    check(not dlg._mark_direction(), "a typed 45 is fine")  # pylint: disable=protected-access
    dlg.save_and_close()
    settle(2)
    check(len(emitted) == 1 and emitted[0]["adv_direction_deg"] == "45"
          and emitted[0]["gw_enabled"] is True,
          f"Save works and stores '45' ({[e.get('adv_direction_deg') for e in emitted]})")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", default=",".join(PARTS))
    parser.add_argument("--lang", default="en", choices=("en", "de"))
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        parser.error(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
    apply_language(args.lang)
    if args.lang == "de":
        APP.installTranslator(_Proposals(APP))
    # no question box may wait for a click
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    start = time.perf_counter()
    if "roundtrip" in parts:
        part_roundtrip()
    if "form" in parts:
        part_form(args.lang)
    if "unchanged" in parts:
        part_unchanged()
    if "required" in parts:
        part_required(args.lang)
    print(f"\n{time.perf_counter() - start:.1f} s, language {args.lang}")
    print(f"{len(FAILED)} failed" if FAILED else "all checks passed")
    sys.stdout.flush()
    close_windows()
    os._exit(1 if FAILED else 0)


def close_windows():
    """Close and delete every window before the process ends."""
    for widget in QApplication.topLevelWidgets():
        if hasattr(widget, "leave_without_asking"):
            widget.leave_without_asking()
        if hasattr(widget, "_closing_confirmed"):
            widget._closing_confirmed = True  # pylint: disable=protected-access
        widget.close()
        widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    settle(4)
    shutil.rmtree(TMP, ignore_errors=True)  # the temporary data and log folders


if __name__ == "__main__":
    main()
