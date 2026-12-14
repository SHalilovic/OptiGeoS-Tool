# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the groundwater and ground-temperature inputs of the Subsurface window
(batch P1, unit U15: PE-03 / PE-03-QGEO / PE-05 / PE-07 / ROB-14 field marks, PE-03b and
V-26b velocity class, PE-10 negative velocity, V-25 k_f and i, PE-03-GRAD heat flux only
(batch P3), PE-12a aquifer note, PE-08 adapter message; offscreen, about 30 s).

    python -B test/checks/subsurface_gw_check.py
    python -B test/checks/subsurface_gw_check.py --part marks,kf

Parts (all by default), on system 1 of ``test/stage_checks/S1_simulation.optigeos`` in the
Subsurface window (a stand-in system page, as the system page opens it):

* ``marks``: qGEO 65 is red with the mW/m² hint ("did you mean 0.065 W/m² (= 65 mW/m²)")
  and Save emits nothing; qGEO 0.2 is yellow (unusual) and not blocking; T0 300 is red with
  the Kelvin hint, a blank T0 red; with groundwater ticked v 3e-4 is yellow with the W2 line
  (the Darcy velocity in m/day, "check the unit") under the field, v 2e-5 yellow (W1, the
  Péclet number), v 2e-2 red ("at most 0.01 m/s"), a typed -1e-6 red ("add 180°"), a blank or
  text v red and Save refused; unticked nothing is marked and Save works.
* ``negative``: a stored v -1e-6 with the direction stored 0 (mathematical, east) loads as
  1e-6 and the azimuth 270 (W) with the note; the form counts as changed (the system page's
  snapshot); the saved state holds 1e-6 / "180" and gives the same flow vector v·d as the
  stored one; after Save the note is gone and the form is not changed; a stored negative
  Darcy q (batch T3) is shown as its magnitude with the converted v (not red); a stored
  negative v without a direction is not converted (red); ``gui_adapter._flow_angle`` keeps
  the +180° of an unconverted project.
* ``kf``: k_f 1e-4 and i 0.002 fill q "2e-07" and v = q · (ρc)_w / (ρc)_ground (four
  digits); the line reads "q = k_f · i = 1e-4 · 0.002 = 2.0e-7 m/s (0.017 m/d) → v = 1.73 ·
  q = 3.46e-7 m/s" (the factor of the layers); the keys hold the typed texts and leave
  ``run_cache.inputs_key`` unchanged; typing v clears q, k_f and i (keys gone); typing q
  clears k_f and i; k_f "abc" is red and blocks Save; a typed negative q is red and v is not
  filled.
* ``gradient`` (batch P3: heat flux only, the gradient input of batch P1 removed): S1 has no
  switch and no gradient field and shows "Temperature gradient (qGEO / λ per layer): … mK/m";
  a stored ``geo_input`` "gradient" / ``gradient_k100`` "3" is ignored: the form shows the
  heat flux and saves neither key, ``parameters_from_state`` gives the heat-flux soil and
  no gradient note, ``soil_profile_of`` the heat flow and no ``gradient``, the input rules
  have no gradient rule, ``run_cache.inputs_key`` leaves the keys out; every plant of every
  test project gives the same soil parameters as the committed ``gui_adapter`` (``git show
  HEAD:``), also with a stored gradient written in.
* ``aquifer`` (batch P2, decision 6: groundwater only in the aquifer layers): S1 at a depth
  of 100 m: layer_gw [F, T, T] gives the advection v · 0.7 and the note "70 of 100 m … v_eff",
  [T, T, T] "1e-07 m/s" and no note, groundwater off / v 0 no note; [F, F, F] gives the
  finding ``subsurface.aquifer`` (an error) and the simulation set-up stops with its text;
  ``aquifer_fraction`` keeps its values; the joint set-up of S3_multi_simulation with
  [F, T, T] has one note "the joint calculation has one velocity" and ``cfg.soil``'s velocity
  v · min(0.75, 0.7); the form shows the plain note under the groundwater block (S1 at its
  120 m: "90 of 120 m"), the red text "No layer is marked as aquifer" with [F, F, F], and
  hides it when every layer is marked or groundwater is off; the profile column is headed
  "Aquifer", its tooltip names v_eff = v · h_aq / L, the line "aquifer (top)" fits in the
  widget.
* ``keys``: ``run_cache.inputs_key`` of every test/**/*.optigeos equals that of the committed
  ``run_cache``; no test project stores a negative velocity; the start-layout reason of a
  changed direction names azimuths (PE-08).

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import glob
import importlib.util
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# own folders: the check never reads or changes the user's settings, library or logs
TMP = tempfile.mkdtemp(prefix="optigeos_subsurface_gw_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ[_key] = os.path.join(TMP, _sub)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

from PySide6 import QtWebEngineWidgets  # noqa: E402,F401  (before the QApplication)
from PySide6.QtCore import QCoreApplication, QEvent, QPoint  # noqa: E402
from PySide6.QtGui import QFontMetrics, QHelpEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox, QToolTip, QWidget  # noqa: E402

APP = QApplication.instance() or QApplication([])

from database import initialize as initialize_database  # noqa: E402
from gui.core import flow_direction, groundwater, gui_adapter, project, run_cache, settings  # noqa: E402
from gui.core.i18n import apply_language  # noqa: E402
from gui.style import load_style, scale_app_font, set_text_size  # noqa: E402

initialize_database()
settings.load()
APP.setStyle("Fusion")
set_text_size(100)
scale_app_font(APP)
APP.setStyleSheet(load_style("app.qss", "buttons.qss"))
apply_language("en")

from gui.dialogs.subsurface_dialog import SubsurfaceDialog  # noqa: E402

PARTS = ("marks", "negative", "kf", "gradient", "aquifer", "keys")
STAGE = os.path.join(ROOT, "test", "stage_checks")
S1 = os.path.join(STAGE, "S1_simulation.optigeos")
FAILED = []
KEEP = []  # pages and dialogs stay alive until the end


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


def s1_states(**changes):
    """System 1 of S1 (a copy) with ``changes`` in its subsurface."""
    states = copy.deepcopy(plant_states(load(S1), "1"))
    states["subsurface"].update(changes)
    return states


def open_form(states):
    """The Subsurface window of a system, shown, with the snapshot the system page takes."""
    page = Page(states)
    dlg = SubsurfaceDialog(
        page, initial_data=copy.deepcopy(states.get("subsurface") or {}), shared=True
    )
    KEEP.append(dlg)
    dlg.resize(1280, 860)
    dlg.show()
    settle()
    dlg.take_snapshot()  # as ArrayDashboardDialog._watch_form does
    return dlg


def close(dlg):
    dlg.leave_without_asking()
    dlg.close()
    settle(2)


def type_into(edit, text):
    """Type ``text`` into ``edit`` as a user does (textChanged and textEdited)."""
    edit.setText(text)
    edit.textEdited.emit(text)
    settle(2)


def mark(edit):
    """``(state, note text, note shown)`` of a field."""
    note = getattr(edit, "_field_note", None)
    state = edit.property("state") or ""
    if note is None:
        return state, "", False
    return state, note.text(), note.isVisible()


def saved_after(dlg):
    """The states ``dlg`` emits on Save ([] when Save is refused); the dialog stays open."""
    emitted = []
    dlg.data_saved.connect(emitted.append)
    dlg.save_and_close()
    settle(2)
    dlg.data_saved.disconnect(emitted.append)
    return emitted


def _sci(value, digits):
    mantissa, exponent = f"{float(value):.{digits}e}".split("e")
    return f"{mantissa}e{int(exponent)}"


# --- marks ---------------------------------------------------------------------------------
def part_marks():
    section("marks: ground temperature and groundwater fields")
    dlg = open_form(s1_states(gw_enabled=True))
    type_into(dlg.inp_qgeo, "65")
    state, note, shown = mark(dlg.inp_qgeo)
    check(state == "error" and shown and "65 W/m²" in note and "0.065 W/m²" in note
          and "65 mW/m²" in note,
          f"qGEO 65: red with the mW/m² hint ({note})")
    check(not saved_after(dlg) and dlg.isVisible(), "qGEO 65: Save emits nothing")
    type_into(dlg.inp_qgeo, "0.2")
    state, note, _shown = mark(dlg.inp_qgeo)
    check(state == "warn" and "Unusual value" in note and "invalid" not in dlg._mark_subsurface_fields(),  # pylint: disable=protected-access
          f"qGEO 0.2: yellow, not blocking ({note})")
    type_into(dlg.inp_qgeo, "0.065")
    check(mark(dlg.inp_qgeo)[0] == "", "qGEO 0.065: no mark")
    type_into(dlg.inp_t0, "300")
    state, note, shown = mark(dlg.inp_t0)
    check(state == "error" and shown and "Kelvin" in note and "26.85" in note,
          f"T0 300: red with the Kelvin hint ({note})")
    type_into(dlg.inp_t0, "")
    check(mark(dlg.inp_t0)[:2] == ("error", "Value is missing"), "T0 blank: red, 'Value is missing'")
    type_into(dlg.inp_t0, "10.5")
    check(mark(dlg.inp_t0)[0] == "", "T0 10.5: no mark")

    cv = dlg._soil_context()["cv_ground"]  # pylint: disable=protected-access
    type_into(dlg.inp_adv_v, "3e-4")
    state, note, shown = mark(dlg.inp_adv_v)
    per_day = f"{3e-4 * cv / groundwater.WATER_HEAT_CAPACITY * 86400.0:.2g}"
    note_y = dlg.inp_adv_v._field_note.mapTo(dlg.gw_flow, QPoint(0, 0)).y()  # pylint: disable=protected-access
    field_y = dlg.inp_adv_v.mapTo(dlg.gw_flow, QPoint(0, 0)).y()
    check(state == "warn" and shown and f"about {per_day} m/day" in note
          and "Please check the unit" in note and note_y > field_y,
          f"v 3e-4: yellow, the W2 line under the field with {per_day} m/day ({note[:60]}…)")
    check("invalid" not in dlg._mark_subsurface_fields(), "v 3e-4: Save is not blocked")  # pylint: disable=protected-access
    type_into(dlg.inp_adv_v, "2e-5")
    state, note, shown = mark(dlg.inp_adv_v)
    check(state == "warn" and shown and "Peclet" in note and "m/day" not in note,
          f"v 2e-5: yellow, the W1 line ({note[:60]}…)")
    type_into(dlg.inp_adv_v, "2e-2")
    state, note, shown = mark(dlg.inp_adv_v)
    check(state == "error" and shown and "at most 0.01 m/s" in note,
          f"v 2e-2: red ({note[:80]}…)")
    type_into(dlg.inp_adv_v, "-1e-6")
    state, note, shown = mark(dlg.inp_adv_v)
    check(state == "error" and shown and "add 180°" in note,
          f"typed v -1e-6: red, '{note}'")
    check(not saved_after(dlg), "typed v -1e-6: Save emits nothing")
    for text, message in (("", "Value is missing"), ("abc", "Not a number")):
        type_into(dlg.inp_adv_v, text)
        state, note, _shown = mark(dlg.inp_adv_v)
        check(state == "error" and note == message and not saved_after(dlg),
              f"groundwater on, v {text!r}: red '{note}', Save emits nothing")
    type_into(dlg.inp_adv_v, "1e-6")
    check(mark(dlg.inp_adv_v) == ("", "", False), "v 1e-6: no mark, no line")
    type_into(dlg.inp_adv_v, "")
    dlg.chk_gw.setChecked(False)
    settle(2)
    check(mark(dlg.inp_adv_v)[0] == "" and not dlg.gw_flow.isVisible(),
          "groundwater off: a blank v is not marked (the fields are hidden)")
    emitted = saved_after(dlg)
    check(len(emitted) == 1 and emitted[0]["gw_enabled"] is False and emitted[0]["adv_velocity"] == "",
          "groundwater off: Save works with a blank v")
    close(dlg)


# --- negative ------------------------------------------------------------------------------
def _flow_vector(states):
    """v · direction of the run parameters (the flow the core gets)."""
    advection = gui_adapter.parameters_from_state(states)[0]["soil"]["advection"]
    speed = float(str(advection["velocity"]).split()[0])
    return [speed * float(c) for c in advection["direction"]]


def part_negative():
    section("negative: a stored negative velocity is shown as the same flow")
    stored = s1_states(gw_enabled=True, adv_velocity="-1e-6", adv_direction_deg="0")
    dlg = open_form(stored)
    note = dlg.lbl_negative.text()
    check(dlg.inp_adv_v.text() == "1e-6" and dlg.inp_adv_dir.text() == "270"
          and dlg.lbl_compass.text() == "W",
          f"stored -1e-6 / 0 (east) shows {dlg.inp_adv_v.text()!r} and the azimuth "
          f"{dlg.inp_adv_dir.text()!r} ({dlg.lbl_compass.text()})")
    check(dlg.lbl_negative.isVisible() and note.startswith("This project stored a negative velocity")
          and "180°" in note and "Saving stores it this way" in note,
          f"the note is shown ({note[:50]}…)")
    check(mark(dlg.inp_adv_v)[0] == "", "the converted velocity is not red")
    check(dlg.form_dirty(), "the form counts as changed (Back asks)")
    state = dlg.collect_state()
    check(state["adv_velocity"] == "1e-6" and state["adv_direction_deg"] == "180",
          f"the state holds '1e-6' and '180' ({state['adv_velocity']!r}, {state['adv_direction_deg']!r})")
    after = copy.deepcopy(stored)
    after["subsurface"] = state
    old, new = _flow_vector(stored), _flow_vector(after)
    check(all(abs(a - b) < 1e-15 for a, b in zip(old, new)),
          f"the same flow v·d: stored {old}, converted {new}")
    emitted = saved_after(dlg)
    check(len(emitted) == 1 and emitted[0]["adv_velocity"] == "1e-6"
          and emitted[0]["adv_direction_deg"] == "180" and not dlg.lbl_negative.isVisible()
          and not dlg.form_dirty(),
          "Save stores the converted values; the note is gone and the form is not changed")
    close(dlg)
    # a negative Darcy q of batch T3 (it allowed "the flow reversed") goes with the converted
    # v: its magnitude, not red with the hint to turn the direction again (review of U15)
    dlg = open_form(s1_states(gw_enabled=True, adv_velocity="-3.453e-07",
                              adv_direction_deg="0", adv_darcy_velocity="-2e-07"))
    state = dlg.collect_state()
    check(dlg.inp_darcy.text() == "2e-07" and mark(dlg.inp_darcy)[0] == ""
          and state.get("adv_darcy_velocity") == "2e-07"
          and state["adv_velocity"] == "3.453e-07" and state["adv_direction_deg"] == "180",
          f"a stored negative q is shown as its magnitude with the converted v "
          f"({dlg.inp_darcy.text()!r}, mark {mark(dlg.inp_darcy)[0]!r})")
    close(dlg)
    dlg = open_form(s1_states(gw_enabled=True, adv_velocity="-1e-6", adv_direction_deg=""))
    check(dlg.inp_adv_v.text() == "-1e-6" and mark(dlg.inp_adv_v)[0] == "error"
          and not dlg.lbl_negative.isVisible(),
          "a stored negative v without a direction is not converted (red, no note)")
    close(dlg)
    dlg = open_form(s1_states(gw_enabled=True, adv_velocity="1e-7", adv_direction_deg="90"))
    check(not dlg.lbl_negative.isVisible() and not dlg.form_dirty()
          and dlg.collect_state()["adv_velocity"] == "1e-7",
          "a positive v: nothing converted, the form is not changed")
    close(dlg)
    angle = gui_adapter._flow_angle(True, "-1e-6", "0")  # pylint: disable=protected-access
    check(angle == 180.0, f"gui_adapter keeps the +180° of an unconverted project ({angle})")


# --- kf ------------------------------------------------------------------------------------
def _key_without(states, keys):
    """``run_cache.inputs_key`` of S1 with ``states``' subsurface saved as the window saves
    it, the subsurface ``keys`` left out first."""
    proj = load(S1)
    sub = {k: v for k, v in states.items() if k not in keys}
    project.set_shared_subsurface(proj, sub, 1)
    shared = project.shared_subsurface(proj)
    for key, plant in (proj.get("arrays") or {}).items():
        if plant:
            own = sub if key == "1" else plant.get("subsurface")
            plant["subsurface"] = project.plant_subsurface(shared, own)
    return run_cache.inputs_key(proj)


def part_kf():
    section("kf: k_f and i fill q and v")
    dlg = open_form(s1_states(gw_enabled=True))
    factor = groundwater.darcy_factor(dlg._heat_capacity())  # pylint: disable=protected-access
    type_into(dlg.inp_kf, "1e-4")
    check(dlg.inp_darcy.text() == "" and not dlg.lbl_kf.isVisible(), "k_f alone: q stays blank")
    type_into(dlg.inp_i, "0.002")
    expected_v = groundwater.velocity_text(2e-7 * factor)
    check(dlg.inp_darcy.text() == "2e-07" and abs(float(dlg.inp_darcy.text()) - 2e-7) < 1e-20,
          f"k_f 1e-4 and i 0.002 fill q {dlg.inp_darcy.text()!r}")
    check(dlg.inp_adv_v.text() == expected_v,
          f"and v = q · {factor:.4g} = {dlg.inp_adv_v.text()!r} (expected {expected_v!r})")
    line = dlg.lbl_kf.text()
    want = (f"q = k_f · i = 1e-4 · 0.002 = 2.0e-7 m/s (0.017 m/d) → v = {factor:.3g} · q = "
            f"{_sci(2e-7 * factor, 2)} m/s")
    check(dlg.lbl_kf.isVisible() and line == want and f"{factor:.3g}" == "1.73",
          f"the line: {line}")
    state = dlg.collect_state()
    check(state.get("adv_kf") == "1e-4" and state.get("adv_hydraulic_gradient") == "0.002"
          and state.get("adv_darcy_velocity") == "2e-07",
          "the keys hold k_f, i and q as shown")
    check(_key_without(state, ()) == _key_without(state, groundwater.GROUNDWATER_INFO_KEYS),
          "run_cache.inputs_key: the same with and without k_f, i and q (information only)")
    check("invalid" not in dlg._mark_subsurface_fields(), "k_f, i and q do not block Save")  # pylint: disable=protected-access
    type_into(dlg.inp_adv_v, "3e-7")
    state = dlg.collect_state()
    check(dlg.inp_kf.text() == dlg.inp_i.text() == dlg.inp_darcy.text() == ""
          and not any(k in state for k in groundwater.GROUNDWATER_INFO_KEYS)
          and not dlg.lbl_kf.isVisible() and state["adv_velocity"] == "3e-7",
          "typing v clears q, k_f and i (and their keys)")
    type_into(dlg.inp_kf, "1e-4")
    type_into(dlg.inp_i, "0.002")
    type_into(dlg.inp_darcy, "1e-7")
    check(dlg.inp_kf.text() == dlg.inp_i.text() == "" and dlg.inp_darcy.text() == "1e-7"
          and dlg.inp_adv_v.text() == groundwater.velocity_text(1e-7 * factor),
          f"typing q clears k_f and i and fills v ({dlg.inp_adv_v.text()})")
    type_into(dlg.inp_kf, "abc")
    state_kf, note, _shown = mark(dlg.inp_kf)
    check(state_kf == "error" and note == "Not a number" and not saved_after(dlg),
          "k_f 'abc': red, Save emits nothing")
    type_into(dlg.inp_kf, "")
    before = dlg.inp_adv_v.text()
    type_into(dlg.inp_darcy, "-1e-7")
    state_q, note, _shown = mark(dlg.inp_darcy)
    check(state_q == "error" and "add 180°" in note and dlg.inp_adv_v.text() == before,
          f"typed q -1e-7: red, v not filled ({dlg.inp_adv_v.text()})")
    close(dlg)


# --- gradient ------------------------------------------------------------------------------
def _head_module(rel, name):
    """The committed version (``git show HEAD:``) of ``rel`` as module ``gui.core.<name>``."""
    source = subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=ROOT, capture_output=True,
                            check=True).stdout.decode("utf-8")
    path = os.path.join(TMP, f"{name}.py")
    with open(path, "w", encoding="utf-8", newline="") as handle:
        handle.write(source)
    spec = importlib.util.spec_from_file_location(f"gui.core.{name}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    # paths from the module's own file: those of the worktree
    if hasattr(module, "_PROJECT_ROOT"):
        module._PROJECT_ROOT = ROOT  # pylint: disable=protected-access
    if hasattr(module, "_DEFAULT_PARAMS"):
        module._DEFAULT_PARAMS = os.path.join(  # pylint: disable=protected-access
            ROOT, "data", "default_parameters.yaml")
    return module


def _test_projects():
    return sorted(glob.glob(os.path.join(ROOT, "test", "**", "*.optigeos"), recursive=True))


def part_gradient():
    section("gradient: heat flux only (batch P3: the gradient input of batch P1 removed)")
    states = s1_states()
    dlg = open_form(states)
    lam = gui_adapter.resolve_layers(states["subsurface"]["layers"])
    want = " / ".join(f"{0.065 / layer.lam * 1000.0:.1f}" for layer in lam)
    check(not hasattr(dlg, "btn_geo_gradient") and not hasattr(dlg, "inp_gradient")
          and dlg.lbl_gradient.text() == f"Temperature gradient (qGEO / λ per layer): {want} mK/m",
          f"S1: no switch, no gradient field; '{dlg.lbl_gradient.text()}'")
    close(dlg)
    # a project saved by a batch P1 build in gradient mode: the keys are ignored
    stored = copy.deepcopy(states)
    stored["subsurface"].update({"geo_input": "gradient", "gradient_k100": "3"})
    dlg = open_form(stored)
    state = dlg.collect_state()
    check(dlg.lbl_gradient.text() == f"Temperature gradient (qGEO / λ per layer): {want} mK/m"
          and "geo_input" not in state and "gradient_k100" not in state
          and state.get("qgeo") == "0.065",
          "a stored gradient: the form shows the heat flux, the saved state drops both keys")
    close(dlg)
    params, notes = gui_adapter.parameters_from_state(stored)
    plain, plain_notes = gui_adapter.parameters_from_state(states)
    check(params["soil"] == plain["soil"] and params["soil"].get("geothermal_profile") is not None
          and not any("K/100 m" in str(n) for n in notes) and len(notes) == len(plain_notes),
          "parameters_from_state: a stored gradient gives the heat-flux soil, no gradient note")
    profile = gui_adapter.soil_profile_of(stored)
    check(profile.get("heat_flow") == 0.065 and "gradient" not in profile,
          f"soil_profile_of: heat_flow {profile.get('heat_flow')}, keys {sorted(profile)}")
    from gui.core import input_rules

    found = input_rules.subsurface_findings({**stored["subsurface"], "gradient_k100": "25"})
    check("subsurface.gradient_k100" not in input_rules.RULES
          and not any("gradient" in str(f.field) for f in found),
          "input rules: no gradient rule, a stored gradient is not checked")
    check(_key_without(stored["subsurface"], ()) == _key_without(states["subsurface"], ()),
          "run_cache.inputs_key leaves the stored gradient keys out")

    # heat-flux projects: the soil parameters of the committed adapter
    head = _head_module("gui/core/gui_adapter.py", "_gui_adapter_head_u15")
    differ = []
    count = 0
    for path in _test_projects():
        proj = load(path)
        for key, plant in (proj.get("arrays") or {}).items():
            if not plant:
                continue
            plant = plant_states(proj, key)
            for depth in (None, 80.0):
                now = gui_adapter.parameters_from_state(plant, soil_depth=depth)[0]["soil"]
                then = head.parameters_from_state(plant, soil_depth=depth)[0]["soil"]
                stale = copy.deepcopy(plant)
                if stale.get("subsurface"):
                    stale["subsurface"].update({"geo_input": "gradient", "gradient_k100": "7"})
                written = gui_adapter.parameters_from_state(stale, soil_depth=depth)[0]["soil"]
                count += 1
                if now != then or written != then:
                    differ.append((os.path.basename(path), key, depth))
    check(count >= 24 and not differ,
          f"{count} plant states of the test projects: the same soil parameters as the "
          f"committed gui_adapter, also with a stored gradient (geo_input 'gradient') {differ}")


# --- aquifer -------------------------------------------------------------------------------
def part_aquifer():
    section("aquifer: groundwater acts only in the aquifer layers (batch P2, decision 6)")
    from gui.core import input_rules

    def groundwater_notes(notes):
        return [str(n) for n in notes if str(n).startswith("Groundwater")]

    notes_of, advections = {}, {}
    for marks in ([False, True, True], [True, True, True]):
        states = s1_states(gw_enabled=True, layer_gw=marks)
        params, notes = gui_adapter.parameters_from_state(states, soil_depth=100.0)
        notes_of[tuple(marks)] = groundwater_notes(notes)
        advections[tuple(marks)] = params["soil"]["advection"]["velocity"]
    some = notes_of[(False, True, True)]
    check(advections[(False, True, True)] == f"{1e-7 * 0.7} m/s"
          and len(some) == 1 and "70 of 100 m" in some[0]
          and "v_eff = v · 70/100 = 7e-08 m/s" in some[0],
          f"[F, T, T] at 100 m: {advections[(False, True, True)]}, {some}")
    check(advections[(True, True, True)] == "1e-07 m/s" and notes_of[(True, True, True)] == [],
          f"[T, T, T]: v and no note ({advections[(True, True, True)]})")
    off = gui_adapter.parameters_from_state(
        s1_states(gw_enabled=False, layer_gw=[False] * 3), soil_depth=100.0)
    zero = gui_adapter.parameters_from_state(
        s1_states(gw_enabled=True, adv_velocity="0", layer_gw=[False] * 3), soil_depth=100.0)
    check(not groundwater_notes(off[1] + zero[1])
          and not input_rules.aquifer_finding(s1_states(gw_enabled=False, layer_gw=[False] * 3)["subsurface"])
          and not input_rules.aquifer_finding(
              s1_states(gw_enabled=True, adv_velocity="0", layer_gw=[False] * 3)["subsurface"]),
          "groundwater off or v 0: no note, no finding")
    # no layer marked: an error that blocks; the simulation set-up stops with its text
    blocked = s1_states(gw_enabled=True, layer_gw=[False] * 3)
    found = [f for f in input_rules.subsurface_findings(blocked["subsurface"], states=blocked,
                                                        soft=False)
             if f.field == "subsurface.aquifer"]
    try:
        gui_adapter.build_simulation_config_for_array(1, blocked, years=2)
        stopped = ""
    except ValueError as exc:
        stopped = str(exc)
    check(len(found) == 1 and found[0].is_error and found[0].kind == "aquifer"
          and found[0].text.startswith("No layer is marked as aquifer.")
          and str(input_rules.aquifer_text()) in stopped,
          f"[F, F, F]: the finding blocks and the set-up stops ({stopped[:90]!r})")
    layers = s1_states()["subsurface"]["layers"]
    fractions = [gui_adapter.aquifer_fraction(layers, [False, True, True], d) for d in (100, 50, 150)]
    check(fractions == [(70.0, 100.0), (20.0, 50.0), (120.0, 150.0)],
          f"aquifer_fraction at 100 / 50 / 150 m (the deepest layer extended): {fractions}")
    # the joint set-up: one velocity for all systems, v · the smallest share, the note once
    import run_checks

    proj = load(os.path.join(STAGE, "S3_multi_simulation.optigeos"))
    shared = project.shared_subsurface(proj)
    shared["layer_gw"] = [False, True, True]
    plants = run_checks._run_plants(proj)  # pylint: disable=protected-access
    velocity = None
    try:
        cfg, joint_notes = gui_adapter.build_multi_system_config(plants)
        joint = [str(n) for n in joint_notes if str(n).startswith("Groundwater")]
        velocity = cfg.soil["advection"]["velocity"]
    except Exception as exc:  # pylint: disable=broad-exception-caught  # reported
        joint = [f"failed: {exc}"]
    check(len(joint) == 1 and "the joint calculation has one velocity" in joint[0]
          and velocity == f"{1e-7 * min(0.75, 0.7)} m/s",
          f"joint set-up of S3_multi_simulation ({len(plants)} systems): {velocity}, {joint}")

    # the form: the plain note under the groundwater block, red without a marked layer
    dlg = open_form(s1_states(gw_enabled=True, layer_gw=[False, True, True]))
    text = dlg.lbl_aquifer.text()
    check(dlg.lbl_aquifer.isVisible() and (dlg.lbl_aquifer.property("state") or "") == ""
          and "90 of 120 m" in text
          and text == str(gui_adapter.aquifer_note(dlg.collect_state(), dlg._own_depth())),  # pylint: disable=protected-access
          f"form: the plain note at the system's 120 m ({text[:70]}…)")
    dlg.profile.toggle_aquifer(1)
    dlg.profile.toggle_aquifer(2)
    settle(2)
    text = dlg.lbl_aquifer.text()
    check(dlg.lbl_aquifer.isVisible() and dlg.lbl_aquifer.property("state") == "error"
          and text == str(input_rules.aquifer_text()),
          f"no layer marked: the red text ({text[:50]}…)")
    for index in range(3):
        dlg.profile.toggle_aquifer(index)
    settle(2)
    check(not dlg.lbl_aquifer.isVisible(), "every layer marked: no note")
    dlg.profile.toggle_aquifer(0)
    dlg.chk_gw.setChecked(False)
    settle(2)
    check(not dlg.lbl_aquifer.isVisible(), "groundwater off: no note")
    dlg.chk_gw.setChecked(True)
    settle(2)
    profile = dlg.profile
    tip = profile.aquifer_tip()
    x = profile._GW_X + 5  # pylint: disable=protected-access
    y = profile.height() // 2
    APP.sendEvent(profile, QHelpEvent(QEvent.Type.ToolTip, QPoint(x, y), profile.mapToGlobal(QPoint(x, y))))
    settle(2)
    shown = QToolTip.text()
    check(tip.startswith("Mark the water-bearing (permeable) layers") and "v_eff = v · h_aq / L" in tip
          and shown == tip and profile.in_aquifer_column(QPoint(x, 20))
          and not profile.in_aquifer_column(QPoint(20, y)),
          f"the 'Aquifer' column has its tooltip ({shown[:40]}…)")
    QToolTip.hideText()
    font = profile.font()
    width = QFontMetrics(font).horizontalAdvance(profile.tr("aquifer (top)"))
    check(profile.tr("Aquifer") == "Aquifer" and width < profile.width() - profile._GW_X,  # pylint: disable=protected-access
          "the header 'Aquifer'; 'aquifer (top)' fits right of the circles")
    image = profile.grab()
    check(not image.isNull(), "the profile paints with the new header and line")
    close(dlg)


# --- keys ----------------------------------------------------------------------------------
def _negative_velocities(proj):
    """Subsurface dicts of ``proj`` (site, systems, saved versions) with a negative v."""
    found = []

    def visit(node, where):
        if isinstance(node, dict):
            if "adv_velocity" in node:
                number = gui_adapter._finite(node.get("adv_velocity"))  # pylint: disable=protected-access
                if number is not None and number < 0:
                    found.append(where)
            for key, value in node.items():
                visit(value, f"{where}/{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                visit(value, f"{where}[{index}]")

    visit(proj, "")
    return found


def part_keys():
    section("keys: stored projects keep their run key")
    head = _head_module("gui/core/run_cache.py", "_run_cache_head_u15")
    differ, negative = [], []
    paths = _test_projects()
    for path in paths:
        proj = load(path)
        if run_cache.inputs_key(proj) != head.inputs_key(proj):
            differ.append(os.path.basename(path))
        negative += [(os.path.basename(path), where) for where in _negative_velocities(proj)]
        extra = copy.deepcopy(proj)
        for sub in [(extra.get("site") or {}).get("subsurface")] + [
            (plant or {}).get("subsurface") for plant in (extra.get("arrays") or {}).values()
        ]:
            if isinstance(sub, dict):
                sub.update({"geo_input": "heat_flux", "gradient_k100": "3", "adv_kf": "1e-4",
                            "adv_hydraulic_gradient": "0.002"})
        if run_cache.inputs_key(extra) != run_cache.inputs_key(proj):
            differ.append(os.path.basename(path) + " (+ keys)")
    check(len(paths) == 12 and not differ,
          f"{len(paths)} test projects: inputs_key equals the committed run_cache's, also with "
          f"geo_input 'heat_flux', a stale gradient, k_f and i written in {differ}")
    check(not negative, f"no test project stores a negative velocity {negative}")
    # PE-08: the reason of an outdated start layout names azimuths
    proj = load(os.path.join(STAGE, "S2_systemdesign.optigeos"))
    states = plant_states(proj, "1")
    saved = (states.get("config") or {}).get("start_layout") or {}
    status = gui_adapter.start_layout_status(states, groundwater=(True, 1e-7, "0"))
    reasons = [str(r) for r in status.get("reasons") or []]
    stored = float(saved.get("direction_deg") or 0.0)
    want = (f"the groundwater direction changed from "
            f"{flow_direction.azimuth_of_math(stored):g}° to 90°")
    check(any(want in r for r in reasons),
          f"start layout stored for {stored:g}° (math): the reason names azimuths {reasons}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", default=",".join(PARTS))
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        parser.error(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
    # no question box may wait for a click
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
    start = time.perf_counter()
    for name, func in (("marks", part_marks), ("negative", part_negative), ("kf", part_kf),
                       ("gradient", part_gradient), ("aquifer", part_aquifer),
                       ("keys", part_keys)):
        if name in parts:
            try:
                func()
            except Exception as exc:  # pylint: disable=broad-exception-caught  # reported
                import traceback

                traceback.print_exc()
                check(False, f"part {name} raised {type(exc).__name__}: {exc}")
    print(f"\n{time.perf_counter() - start:.1f} s")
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
    import shutil

    shutil.rmtree(TMP, ignore_errors=True)  # the temporary data, log and numba folders


if __name__ == "__main__":
    main()
