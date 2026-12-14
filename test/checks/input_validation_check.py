# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the input rules of batch P1 (unit U3; offscreen, about 1 min).

    python -B test/checks/input_validation_check.py                 # every part
    python -B test/checks/input_validation_check.py --part parse,site

One number parser (``gui/core/numbers.py``), one table of input rules
(``gui/core/input_rules.py``) used by the forms, the project summary, the cards of a system
page and the strict input check at the start of every run set-up (``gui_adapter``), and the
flow direction helper (``gui/core/flow_direction.py``).  Items PE-03, PE-03-QGEO, PE-05,
PE-06, PE-07, PE-10, ROB-06, ROB-08, ROB-12, ROB-14, ROB-16, PE-08, V-25.

Parts:

* ``parse``: about 30 values -> ``parse_number`` (value, status), "2,0" -> 2.0 (the testers'
  "lambda = 2,0 runs" is right), "1,5e-7", the Unicode minus, NBSP, "nan", "inf", "1_000",
  "1.234,5", "0, 0", "90°", "1abc", "" ...; ``safe_float`` / ``classify_number`` /
  ``plausibility._number`` / ``groundwater._number`` agree; ``JS_NUMBER_REGEX`` in a
  JavaScript engine (``QJSEngine``, the page's trim and minus replacement) and its Python twin
  ``NUMBER_PATTERN`` give the same verdicts.
* ``site``: qGEO 65 -> error with the mW/m² hint; 0 -> ok; -0.06 -> error; T0 300 -> the
  Kelvin hint; T0 -5 -> error; v 2e-2 -> error; v 3e-4 -> warning (the classes of
  ``backend.validation``, unit U2: "SKIP" while it is missing); a typed negative v -> error,
  a stored one is no error.
* ``adapter``: "sgsdf" in the grout heat capacity -> ValueError naming the field and the
  text (a ``UiText``); blank fluid density -> a set-up error naming the template value;
  volume flow "0" / "-1.2" / "asd" -> error, "1,2" -> 8.55 kg/s for 25 BHEs, blank -> an
  error (a BHE window never saved: the template with a note); a spread "abc" -> error;
  direction "0, 0" with groundwater on -> error.
* ``empty`` (decision 17a, 5 Dec 2026): each field the template once filled (grout c and ρ,
  fluid λ / c / ρ / η, the volume flow per borehole and per borehole field) left blank in a
  saved BHE window (S1) -> a red form mark ("… is empty. Please enter a value (template
  value: …)."), one error of ``check_plant``, a blocked Calculation button (summary), a red
  BHE card and a set-up ValueError naming the field (also ``parameters_from_state(strict)``
  / ``flow_rate_from_state``); the same field filled -> no error and the run takes the typed
  value; both grout fields blank -> one message; a missing key -> an error; a blank freezing
  point -> none; a BHE window never saved -> no finding of its window, "BHE is not
  recorded" in the summary, and the set-up stops with it too (batch P2, decision 17a
  extended: before, it took the template); S2_length (optimization) and
  S3_multi_simulation (joint, system 2) stop the same way.
* ``layout``: BHE-2 moved onto BHE-1 -> a summary issue naming both, a red card and a
  ValueError naming both; two BHEs 3 m apart with d_min 5 under each policy (warn / confirm:
  a warning, block: an error that blocks the summary and the set-up).
* ``demand``: 12 and 8760 zeros -> blocked with the zero-profile text (summary, set-up);
  heating-only and hot-water-only demands -> fine; the demand card is red for zeros.
* ``layers``: depths 31/31/100 and 70/31/100 -> an issue and a set-up message; a valid
  profile unchanged.
* ``direction``: azimuth / math round trip for 0 ... 359.5 step 0.5, the compass points, the
  texts.
* ``stage``: the 11 stage projects and test/Beispielprojekt.optigeos give no error finding,
  and their configurations built by ``gui_adapter`` (as test/stage_checks/run_checks.py does)
  equal those of the committed ``gui_adapter`` (``git show HEAD:``) field by field;
  ``run_cache.inputs_key`` of every test/**/*.optigeos equals that of the committed
  ``run_cache``.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import dataclasses
import glob
import importlib.util
import math
import os
import subprocess
import sys
import tempfile
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
os.chdir(ROOT)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# own folders: the check never reads or changes the user's settings, logs or runs
TMP = tempfile.mkdtemp(prefix="optigeos_input_validation_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ[_key] = os.path.join(TMP, _sub)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")

PARTS = ("parse", "site", "adapter", "empty", "layout", "demand", "layers", "direction", "stage")
STAGE = os.path.join(ROOT, "test", "stage_checks")
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
FAILED = []


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==")


_APP = []


def _app():
    """The QApplication, the database and the settings (once; run_checks' set-up)."""
    if not _APP:
        import run_checks

        _APP.append(run_checks._setup())  # pylint: disable=protected-access
    return _APP[0]


def _load(path):
    import run_checks

    return run_checks._load_project(path)  # pylint: disable=protected-access


def _plant_states(project, key):
    import run_checks

    return run_checks._plant_states(project, key)  # pylint: disable=protected-access


def _s1():
    """System 1 of S1_simulation as the run reads it (the shared subsurface merged in)."""
    return _plant_states(_load(os.path.join(STAGE, "S1_simulation.optigeos")), "1")


def _validation_present():
    try:
        from backend import validation  # noqa: F401  pylint: disable=unused-import
    except ImportError:
        return False
    return True


def _raises(func, *args, **kwargs):
    """The ValueError ``func`` raises, else None."""
    try:
        func(*args, **kwargs)
    except ValueError as exc:
        return exc
    return None


def _build_sim(states, name=""):
    from gui.core import gui_adapter

    return gui_adapter.build_simulation_config_for_array(1, states, years=2, name=name)


# ---------------------------------------------------------------------------
# parse
# ---------------------------------------------------------------------------
PARSE_TABLE = (
    ("2,0", 2.0, ""),
    ("1,5e-7", 1.5e-7, ""),
    ("1.5E-7", 1.5e-7, ""),
    ("\u22123", -3.0, ""),
    (" 4 ", 4.0, ""),
    ("\u00a04\u00a0", 4.0, ""),
    ("\u202f2,5\t", 2.5, ""),
    ("+3", 3.0, ""),
    ("0,065", 0.065, ""),
    (",5", 0.5, ""),
    ("1.", 1.0, ""),
    ("-0", 0.0, ""),
    ("1e3", 1000.0, ""),
    ("nan", None, "invalid"),
    ("NaN", None, "invalid"),
    ("inf", None, "invalid"),
    ("-inf", None, "invalid"),
    ("1e999", None, "invalid"),
    ("1_000", None, "invalid"),
    ("1.234,5", None, "invalid"),
    ("1,2,3", None, "invalid"),
    ("0, 0", None, "invalid"),
    ("[0,0]", None, "invalid"),
    ("90°", None, "invalid"),
    ("1abc", None, "invalid"),
    ("2 W/mK", None, "invalid"),
    ("1 000", None, "invalid"),
    ("e5", None, "invalid"),
    ("--1", None, "invalid"),
    ("sgsdf", None, "invalid"),
    ("", None, "empty"),
    ("   ", None, "empty"),
    (None, None, "empty"),
    (True, None, "invalid"),
    (3, 3.0, ""),
    (2.5, 2.5, ""),
    (float("nan"), None, "invalid"),
    (np.float64(1.25), 1.25, ""),
)


def _js_verdicts(strings):
    """``{text: bool}``: JS_NUMBER_REGEX tested in a JavaScript engine as the map page does
    (trim, U+2212 -> "-"); None when QtQml is not there."""
    try:
        from PySide6.QtQml import QJSEngine, QJSValue
    except ImportError:
        return None
    from gui.core import numbers

    engine = QJSEngine()
    # a QJSValue: a plain str with characters outside ASCII is not converted
    engine.globalObject().setProperty("PATTERN", QJSValue(numbers.JS_NUMBER_REGEX))
    out = {}
    for text in strings:
        engine.globalObject().setProperty("S", QJSValue(text))
        value = engine.evaluate(
            "new RegExp(PATTERN).test(S.replace(/\\u2212/g, '-').trim())"
        )
        if value.isError():
            return None
        out[text] = bool(value.toBool())
    return out


def part_parse():
    section("parse: one number parser (ROB-16)")
    from gui.core import groundwater, gui_adapter, numbers, plausibility
    from gui.widgets.controls import classify_number

    bad = []
    for raw, value, status in PARSE_TABLE:
        got = numbers.parse_number(raw)
        same_value = (got[0] is None and value is None) or (
            got[0] is not None and value is not None and math.isclose(got[0], value, rel_tol=1e-15)
        )
        if got[1] != status or not same_value:
            bad.append(f"{raw!r} -> {got} (expected ({value}, {status!r}))")
    check(not bad, f"parse_number: {len(PARSE_TABLE)} values give the expected (value, status) {bad}")
    check(numbers.parse_number("2,0") == (2.0, ""),
          "'2,0' is 2.0 (a decimal comma is right: the testers' 'lambda = 2,0 runs')")

    # every delegate agrees
    differ = []
    for raw, value, status in PARSE_TABLE:
        expected = numbers.parse_number(raw)[0]
        for name, got in (
            ("safe_float", gui_adapter.safe_float(raw)),
            ("_finite", gui_adapter._finite(raw)),  # pylint: disable=protected-access
            ("plausibility._number", plausibility._number(raw)),  # pylint: disable=protected-access
            ("groundwater._number", groundwater._number(raw)),  # pylint: disable=protected-access
        ):
            if got != expected and not (got is None and expected is None):
                differ.append(f"{name}({raw!r}) = {got}")
        level = classify_number(raw, positive=False)
        if level != status:
            differ.append(f"classify_number({raw!r}) = {level!r}")
    check(not differ, f"safe_float, _finite, plausibility / groundwater._number and "
          f"classify_number agree with parse_number {differ}")
    check(classify_number("0") == "invalid" and classify_number("0", positive=False) == ""
          and classify_number("-1") == "invalid",
          "classify_number: 0 or less invalid with positive (as before)")

    strings = [raw for raw, _v, _s in PARSE_TABLE if isinstance(raw, str)]
    twin = {s: numbers.NUMBER_PATTERN.fullmatch(numbers.clean_text(s)) is not None for s in strings}
    # the pattern says "one number"; the parser also refuses a number too large to be finite
    mismatch = [s for s in strings
                if twin[s] != (numbers.parse_number(s)[1] == "") and s != "1e999"]
    check(not mismatch and twin["1e999"],
          f"the Python twin accepts exactly what parse_number accepts (1e999: overflow) {mismatch}")
    js = _js_verdicts(strings)
    if js is None:
        print("SKIP  JS_NUMBER_REGEX in a JavaScript engine (QtQml not there)")
    else:
        diff = [s for s in strings if js[s] != twin[s]]
        check(not diff, f"JS_NUMBER_REGEX in QJSEngine gives the verdicts of the Python twin "
              f"on {len(strings)} strings {diff}")


# ---------------------------------------------------------------------------
# site
# ---------------------------------------------------------------------------
def part_site():
    section("site: qGEO, T0, groundwater (PE-03, PE-03-QGEO, PE-10)")
    from gui.core import input_rules

    found = input_rules.check_field("subsurface.qgeo", "65")
    check(found is not None and found.is_error and "mW/m²" in found.text and "0.065" in found.text,
          f"qGEO 65 -> error with the mW/m² hint: {found and found.text}")
    check(input_rules.check_field("subsurface.qgeo", "0") is None
          and input_rules.check_field("subsurface.qgeo", "0,065") is None,
          "qGEO 0 and 0,065 -> fine (0: no gradient, no 'unusual' note)")
    found = input_rules.check_field("subsurface.qgeo", "-0.06")
    check(found is not None and found.is_error and found.text == "Must be between 0 and 0.5 W/m²",
          f"qGEO -0.06 -> error: {found and found.text}")
    found = input_rules.check_field("subsurface.qgeo", "0.3")
    check(found is not None and not found.is_error and "Unusual value" in found.text,
          f"qGEO 0.3 -> a warning (typical 0.03-0.15): {found and found.text}")
    found = input_rules.check_field("subsurface.t0", "300")
    check(found is not None and found.is_error and "Kelvin" in found.text and "26.85" in found.text,
          f"T0 300 -> the Kelvin hint: {found and found.text}")
    found = input_rules.check_field("subsurface.t0", "-5")
    check(found is not None and found.is_error and found.text == "Must be between 0 and 40 °C",
          f"T0 -5 -> error: {found and found.text}")
    check(input_rules.check_field("subsurface.t0", "10,5") is None,
          "T0 10,5 -> fine")
    found = input_rules.check_field("subsurface.t0", "")
    check(found is not None and found.is_error and found.text == "Value is missing",
          "T0 blank -> 'Value is missing'")
    found = input_rules.check_field("subsurface.adv_velocity", "-1e-6")
    check(found is not None and found.is_error and "add 180°" in found.text,
          f"a typed negative velocity -> error: {found and found.text}")
    found = input_rules.check_field("subsurface.adv_direction_deg", "0, 0")
    check(found is not None and found.is_error and found.text == "Not a number",
          "direction '0, 0' -> 'Not a number'")
    if _validation_present():
        found = input_rules.check_field("subsurface.adv_velocity", "2e-2")
        check(found is not None and found.is_error, f"v 2e-2 -> error: {found and found.text}")
        found = input_rules.check_field("subsurface.adv_velocity", "3e-4")
        check(found is not None and not found.is_error,
              f"v 3e-4 -> warning: {found and found.text}")
        check(input_rules.check_field("subsurface.adv_velocity", "1e-7") is None,
              "v 1e-7 -> fine")
    else:
        print("SKIP  v 2e-2 / 3e-4 classes (backend.validation missing)")
        found = input_rules.check_field("subsurface.adv_velocity", "2e-2")
        check(found is not None and found.is_error,
              f"v 2e-2 -> error by the hard limit 0.01 m/s: {found and found.text}")

    states = _s1()
    sub = states["subsurface"]
    stored = dict(sub, adv_velocity="-1e-6")
    errors = [f for f in input_rules.subsurface_findings(stored) if f.is_error]
    check(not errors, "a negative velocity stored by an older project is no error (U15 converts)")
    stored = dict(sub, adv_velocity="2e-2")
    errors = [f for f in input_rules.subsurface_findings(stored) if f.is_error]
    check(len(errors) == 1 and errors[0].field == "subsurface.adv_velocity",
          f"a stored v 2e-2 -> an error: {[str(e.text)[:60] for e in errors]}")
    stored = dict(sub, adv_velocity="")
    errors = [f for f in input_rules.subsurface_findings(stored) if f.is_error]
    check([e.kind for e in errors] == ["missing"],
          "groundwater on, velocity blank -> 'Value is missing' (no silent 'groundwater off')")


# ---------------------------------------------------------------------------
# adapter
# ---------------------------------------------------------------------------
def part_adapter():
    section("adapter: no silent template values (PE-05, PE-06, PE-07, ROB-14)")
    from backend.i18n import UiText
    from gui.core import gui_adapter

    base = _s1()
    states = copy.deepcopy(base)
    states["ews"]["grout"]["Wärmekapazität"] = "sgsdf"
    exc = _raises(_build_sim, states)
    text = str(exc) if exc else ""
    check(exc is not None and "Grout heat capacity" in text and "sgsdf" in text
          and "BHE window" in text and isinstance(exc.args[0], UiText),
          f"'sgsdf' in the grout heat capacity -> ValueError (UiText) naming it: {text!r}")
    exc = _raises(gui_adapter.parameters_from_state, states, strict=True)
    check(exc is not None and "Grout heat capacity" in str(exc),
          "parameters_from_state(strict=True) refuses it too (second line)")
    params, _notes = gui_adapter.parameters_from_state(states)
    check(params["bhe"]["volumetric_heat_capacity_grout"] == "3900 kJ/m**3/K",
          "a display build keeps the template's value (not strict)")

    states = copy.deepcopy(base)
    states["ews"]["grout"]["Dichte"] = "dfsdf"
    states["ews"]["fluid"].update({"Wärmeleitfähigkeit": "sdfsdf", "Viskosität": "dsfsd"})
    states["ews"]["thermo"]["volumenstrom"] = "dfsdf"
    exc = _raises(_build_sim, states)
    lines = str(exc).splitlines() if exc else []
    check(exc is not None and len(lines) == 5
          and all(any(name in line for line in lines) for name in
                  ("Grout density", "Fluid thermal conductivity", "Fluid viscosity", "Volume flow")),
          f"every problem on its own line: {lines}")

    # decision 17a (5 Dec 2026): a blank fluid field of a saved BHE window is an error that
    # gives the template value (before: the template value with a run note); part "empty"
    states = copy.deepcopy(base)
    states["ews"]["fluid"]["Dichte"] = ""
    exc = _raises(_build_sim, states)
    want = "Fluid density is empty. Please enter a value (template value: 1026 kg/m³)."
    check(exc is not None and want in str(exc),
          f"blank fluid density -> a set-up error naming the template value: "
          f"{str(exc).splitlines()[-1] if exc else None}")

    for value in ("0", "-1.2", "asd"):
        states = copy.deepcopy(base)
        states["ews"]["thermo"]["volumenstrom"] = value
        exc = _raises(_build_sim, states)
        direct = _raises(gui_adapter.flow_rate_from_state, states, 25)
        check(exc is not None and "Volume flow" in str(exc) and direct is not None,
              f"volume flow {value!r} -> error (set-up and flow_rate_from_state): "
              f"{str(exc).splitlines()[-1] if exc else None}")
    states = copy.deepcopy(base)
    states["ews"]["thermo"]["volumenstrom"] = "1,2"
    flow, _note = gui_adapter.flow_rate_from_state(states, 25)
    check(abs(flow - 8.55) < 1e-9, f"volume flow '1,2' -> {flow:.6f} kg/s for 25 BHEs (8.55)")
    states["ews"]["thermo"]["volumenstrom"] = ""
    exc = _raises(gui_adapter.flow_rate_from_state, states, 25)
    check(exc is not None and str(exc)
          == "Volume flow is empty. Please enter a value (template value: 1.45 m³/h per borehole).",
          f"blank volume flow of a saved BHE window -> an error (decision 17a): {exc}")
    flow, note = gui_adapter.flow_rate_from_state({}, 25)
    check(abs(flow - 10.340094) < 1e-9 and str(note).startswith(
        "No volume flow given – the calculation uses the template value 1.45 m³/h per borehole"),
          f"a BHE window never saved -> the template, with a note: {note}")
    states["ews"]["thermo"].update(flow_option="fest_spreizung", spreizung="abc")
    exc = _raises(_build_sim, states)
    check(exc is not None and "Temperature spread (heating)" in str(exc)
          and _raises(gui_adapter.flow_rate_from_state, states, 25, [1000.0] * 12) is not None,
          "fixed spread 'abc' -> error")
    states["ews"]["thermo"]["spreizung"] = ""
    check(_raises(_build_sim, states) is not None, "fixed spread blank -> error")

    states = copy.deepcopy(base)
    states["subsurface"]["adv_direction_deg"] = "0, 0"
    exc = _raises(_build_sim, states)
    check(exc is not None and "Flow direction" in str(exc),
          f"direction '0, 0' with groundwater on -> error: {str(exc).splitlines()[-1] if exc else None}")
    states["subsurface"]["adv_direction_deg"] = ""
    check(_raises(_build_sim, states) is not None, "direction blank with groundwater on -> error")
    states["subsurface"]["gw_enabled"] = False
    check(_raises(_build_sim, states) is None, "... and fine with groundwater off")


# ---------------------------------------------------------------------------
# empty (decision 17a)
# ---------------------------------------------------------------------------
#: the fields whose blank the template once filled: (section of ews, key, label, hint of the
#: template value, a typed value, the start of the parameter that value gives)
EMPTY_FIELDS = (
    ("grout", "Wärmekapazität", "Grout heat capacity", "c · ρ = 3.9 MJ/(m³·K)", "1200",
     ("bhe", "volumetric_heat_capacity_grout", "1800000.0 ")),
    ("grout", "Dichte", "Grout density", "c · ρ = 3.9 MJ/(m³·K)", "1600",
     ("bhe", "volumetric_heat_capacity_grout", "1600000.0 ")),
    ("fluid", "Wärmeleitfähigkeit", "Fluid thermal conductivity", "0.468 W/(m·K)", "0,5",
     ("fluid", "thermal_conductivity_fluid", "0.5 ")),
    ("fluid", "Wärmekapazität", "Fluid heat capacity", "4019 J/(kg·K)", "3900",
     ("fluid", "specific_heat_capacity_fluid", "3900.0 ")),
    ("fluid", "Dichte", "Fluid density", "1026 kg/m³", "1040",
     ("fluid", "density_fluid", "1040.0 ")),
    ("fluid", "Viskosität", "Fluid viscosity", "3.37 mPa·s", "3,5",
     ("fluid", "viscosity_fluid", "3.5 ")),
    ("thermo", "volumenstrom", "Volume flow", "1.45 m³/h per borehole", "1,5", None),
)


def part_empty():
    section("empty: a blank field the template once filled is an error (decision 17a, ROB-14)")
    from gui.core import gui_adapter, input_rules, plausibility

    base = _s1()
    for part, key, label, hint, typed, param in EMPTY_FIELDS:
        want = f"{label} is empty. Please enter a value (template value: {hint})."
        rule_key = f"ews.{part}.{key}"
        found = input_rules.check_field(rule_key, "")
        check(found is not None and found.is_error and found.kind == "empty"
              and str(found.text) == want, f"form: blank {label} -> red: {found and found.text}")
        states = copy.deepcopy(base)
        states["ews"][part][key] = ""
        errors = input_rules.errors_of(input_rules.check_plant(states, role="sim", soft=False))
        check([(e.kind, str(e.text)) for e in errors] == [("empty", want)],
              f"check_plant: one error {[str(e.text) for e in errors]}")
        _s, rows, blocked = _summary(states)
        check(blocked and any(want in str(r.issue) for r in rows.values()),
              f"... the summary blocks the Calculation button")
        (color, text), page = _card(states, "ews")
        check(color == page.C_RED and text == want, f"... the BHE card is red: {text!r}")
        exc = _raises(_build_sim, states)
        check(exc is not None and f"BHE window – {want}" in str(exc) and label in str(exc),
              f"... the run set-up stops naming the field: {str(exc).splitlines()[-1] if exc else None}")
        if part == "thermo":
            direct = _raises(gui_adapter.flow_rate_from_state, states, 25)
            check(direct is not None and str(direct) == want,
                  f"... flow_rate_from_state stops too (no template flow): {direct}")
            never = plausibility.flow_per_borehole({}, 25)
            check(plausibility.flow_per_borehole(states["ews"], 25) is None
                  and never is not None and abs(never - 1.45) < 0.01,
                  f"... no plausibility note on a template flow (a window never saved: {never})")
        else:
            direct = _raises(gui_adapter.parameters_from_state, states, strict=True)
            check(direct is not None and want in str(direct),
                  f"... parameters_from_state(strict=True) stops too: {direct}")
        states["ews"][part][key] = typed
        check(not input_rules.errors_of(input_rules.check_plant(states, role="sim", soft=False))
              and not _summary(states)[2], f"filled with {typed!r}: no error, not blocked")
        cfg, notes = _build_sim(states)
        if param is None:
            used = any(str(n).startswith("Volume flow 1.5 m³/h per borehole") for n in notes)
            check(used, f"... and runs with it ({[str(n) for n in notes if 'Volume flow' in str(n)]})")
        else:
            value = str(cfg.parameters[param[0]][param[1]])
            check(value.startswith(param[2]), f"... and runs with it ({param[1]} = {value})")

    # the volume flow for the borehole field: the same message
    states = copy.deepcopy(base)
    states["ews"]["thermo"].update(flow_option="pro_anlage", volumenstrom="")
    errors = input_rules.errors_of(input_rules.check_plant(states, role="sim", soft=False))
    want = "Volume flow is empty. Please enter a value (template value: 1.45 m³/h per borehole)."
    check([str(e.text) for e in errors] == [want]
          and str(input_rules.check_field("ews.thermo.volumenstrom_anlage", "").text) == want,
          f"per borehole field, blank -> the same error {[str(e.text) for e in errors]}")

    # the grout pair: one message
    states = copy.deepcopy(base)
    states["ews"]["grout"].update({"Wärmekapazität": "", "Dichte": ""})
    errors = input_rules.errors_of(input_rules.check_plant(states, role="sim", soft=False))
    want = ("Grout heat capacity and density are empty. Please enter both values (template "
            "value: c · ρ = 3.9 MJ/(m³·K)).")
    check([str(e.text) for e in errors] == [want],
          f"both grout fields blank: one error {[str(e.text) for e in errors]}")
    _s, rows, blocked = _summary(states)
    row = rows.get((2, "Grout heat capacity / density"))
    check(blocked and row is not None and row.issue == want, f"... one summary row: {row and row.issue}")

    # a key missing in a saved window counts as blank
    states = copy.deepcopy(base)
    del states["ews"]["fluid"]["Viskosität"]
    errors = input_rules.errors_of(input_rules.check_plant(states, role="sim", soft=False))
    check([e.kind for e in errors] == ["empty"], "a missing fluid key of a saved window: an error")

    # unchanged: the freezing point may stay blank; a BHE window never saved is "not
    # recorded" (batch P2: the set-up refuses it as well, it no longer takes the template)
    states = copy.deepcopy(base)
    states["ews"]["fluid"]["Gefrierpunkt"] = ""
    check(not input_rules.errors_of(input_rules.check_plant(states, role="sim", soft=False))
          and input_rules.check_field("ews.fluid.Gefrierpunkt", "") is None,
          "blank freezing point: no error (it is not used by the calculation)")
    states = copy.deepcopy(base)
    states.pop("ews")
    check(not input_rules.ews_findings(states),
          "a BHE window never saved: no finding of its window")
    _s, rows, blocked = _summary(states)
    row = rows.get((2, "Status"))
    exc = _raises(_build_sim, states)
    check(blocked and row is not None and row.issue == "BHE is not recorded"
          and exc is not None and "– BHE is not recorded" in str(exc).splitlines(),
          "... the summary says 'BHE is not recorded' (blocks); the set-up stops with it too: "
          f"{str(exc).splitlines()[1:] if exc else None}")

    # an optimization and a joint run stop the same way
    import run_checks

    project = _load(os.path.join(STAGE, "S2_length.optigeos"))
    states = _plant_states(project, "1")
    states["ews"]["grout"]["Dichte"] = ""
    from gui.core import gui_adapter as adapter

    exc = _raises(adapter.build_optimization_config_for_array, 1, states, years=2)
    check(exc is not None and "Grout density is empty" in str(exc),
          f"S2_length, blank grout density -> the optimization set-up stops: "
          f"{str(exc).splitlines()[-1] if exc else None}")
    project = _load(os.path.join(STAGE, "S3_multi_simulation.optigeos"))
    plants = run_checks._run_plants(project)  # pylint: disable=protected-access
    plants[1]["states"]["ews"]["fluid"]["Dichte"] = ""
    exc = _raises(adapter.build_multi_system_config, plants)
    name = adapter._plant_label(plants[1].get("name"), int(plants[1]["index"]))  # pylint: disable=protected-access
    check(exc is not None and any(name in line and "Fluid density is empty" in line
                                  for line in str(exc).splitlines()),
          f"S3_multi_simulation, {name} blank fluid density -> the joint set-up stops naming "
          f"it: {str(exc).splitlines()[1:] if exc else None}")


# ---------------------------------------------------------------------------
# layout
# ---------------------------------------------------------------------------
def _summary(states, simulation=True, optimization=False):
    from gui.core.project_summary import blocks_calculation, build_plant_summary

    summary = build_plant_summary({"name": "P", "states": states, "start": "0", "end": "2",
                                   "simulation": simulation, "optimization": optimization})
    rows = {(s.number, r.label): r for s in summary.sections for r in s.rows}
    blocked = any(blocks_calculation(s, r) for s in summary.sections for r in s.rows)
    return summary, rows, blocked


def _card(states, kind):
    from PySide6.QtCore import QCoreApplication, QEvent

    from gui.dialogs.array_dashboard_dialog import ArrayDashboardDialog

    page = ArrayDashboardDialog("EWS-Anlage 1", states, None, array_index=1)
    try:
        return page._button_status(kind), page  # pylint: disable=protected-access
    finally:
        page.deleteLater()
        # delete it now: pages left for the exit crashed the process after the last check
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def part_layout():
    section("layout: overlapping BHEs and BHEs closer than d_min (ROB-06)")
    from gui.core import geo, input_rules, settings

    base = _s1()
    states = copy.deepcopy(base)
    rows = states["config"]["table_data"]
    rows[1] = [rows[1][0], rows[0][1], rows[0][2]] + list(rows[1][3:])
    a, b = str(rows[0][0]), str(rows[1][0])
    _s, srows, blocked = _summary(states)
    row = srows.get((3, "Overlapping BHEs"))
    check(row is not None and blocked and a in row.issue and b in row.issue
          and "overlap" in row.issue,
          f"{b} moved onto {a}: a summary issue naming both: {row and row.issue}")
    exc = _raises(_build_sim, states)
    check(exc is not None and f"{a} and {b} overlap" in str(exc),
          f"... and the set-up refuses it: {str(exc).splitlines()[-1] if exc else None}")
    (color, text), page = _card(states, "config")
    check(color == page.C_RED and "Overlapping BHEs" in text, f"... the card is red: {text}")

    ref = geo._resolve_ref(None)  # pylint: disable=protected-access
    pairs = geo.metres_to_latlon_pairs(np.array([[0.0, 0.0], [3.0, 0.0], [20.0, 0.0]]), ref)
    states = copy.deepcopy(base)
    states["config"]["table_data"] = [
        [f"BHE-{k + 1}", f"{lat:.9f}", f"{lon:.9f}"] for k, (lat, lon) in enumerate(pairs)
    ]
    states["boundary"] = dict(states.get("boundary") or {}, d_min="5")
    for policy, level in (("warn", "warning"), ("confirm", "warning"), ("block", "error")):
        found = [f for f in input_rules.check_plant(states, role="sim", policy=policy)
                 if f.kind == "close"]
        check(len(found) == 1 and found[0].level == level and len(found[0].pairs) == 1
              and abs(found[0].pairs[0][2] - 3.0) < 0.01,
              f"two BHEs 3 m apart, d_min 5, policy {policy!r} -> {level}: "
              f"{found and str(found[0].text)}")
    try:
        for policy in ("confirm", "block"):
            settings.save({"close_bhe_policy": policy})
            _s, srows, blocked = _summary(states)
            row = srows.get((3, "BHE distance"))
            exc = _raises(_build_sim, states)
            # batch P3: no user setting; a stored value is ignored ("confirm" always)
            check(not blocked and row.warning and not row.issue and exc is None,
                  f"stored setting {policy!r} ignored: a warning, the set-up builds: {row.warning}")
        from gui.dialogs.settings_dialog import SettingsDialog

        # batch P3 (ROB-06): the Settings window keeps only language and text size
        dialog = SettingsDialog()
        check(not hasattr(dialog, "cb_close_bhe") and not hasattr(dialog, "close_bhe_section"),
              "Settings: no choice for BHEs closer than d_min (only language and text size)")
    finally:
        settings.save({"close_bhe_policy": "confirm"})
    check(input_rules.close_bhe_policy() == "confirm"
          and settings.DEFAULTS["close_bhe_policy"] == "confirm",
          "the default policy is 'confirm' (ask before calculating)")
    diameter = input_rules.borehole_diameter_m(base)
    check(abs(diameter - 0.152) < 1e-12 and input_rules.borehole_diameter_m({}) == 0.15,
          f"borehole_diameter_m: the BHE window's 152 mm, else the template's 150 mm ({diameter})")


# ---------------------------------------------------------------------------
# demand
# ---------------------------------------------------------------------------
def part_demand():
    section("demand: a load of zeros (ROB-08)")
    from gui.core import gui_adapter, input_rules

    base = _s1()
    for count in (12, 8760):
        states = copy.deepcopy(base)
        states["demand"] = {"source": "ground", "cop": "4", "eer": "",
                            "profile_values": [0.0] * count,
                            "import": {"origin": "table", "kind": "ground"}}
        if count == 12:
            states["demand"].update(profile_heat=[0.0] * 12, profile_cool=[0.0] * 12)
        _s, rows, blocked = _summary(states)
        row = rows.get((4, "Load profile"))
        exc = _raises(_build_sim, states)
        check(blocked and row is not None and row.issue.startswith("The load profile has only zeros")
              and exc is not None and "only zeros" in str(exc)
              and input_rules.load_is_zero(states["demand"]),
              f"{count} zeros -> blocked with the zero-profile text: {row and row.issue[:60]}")
        if count == 12:
            (color, text), page = _card(states, "demand")
            check(color == page.C_RED and text.startswith("The load profile has only zeros"),
                  f"... the demand card is red: {text[:50]}")
    states = copy.deepcopy(base)
    states["demand"] = {"source": "ground", "profile_values": [1000.0] * 6 + [0.0] * 6}
    check(not input_rules.load_is_zero(states["demand"])
          and gui_adapter.missing_profile_text(states["demand"]) == ""
          and not input_rules.demand_findings(states),
          "heating only (cooling all zero) -> a load")
    states["demand"] = {"source": "building", "cop": "4", "eer": "5",
                        "profile_values": [0.0] * 12, "dhw": True, "dhw_total": "12",
                        "dhw_cop": "3"}
    arr, _note = gui_adapter.demand_from_state(states, 2)
    check(not input_rules.load_is_zero(states["demand"])
          and gui_adapter.missing_profile_text(states["demand"]) == "" and float(np.min(arr)) > 0,
          "hot water only -> a load (the set-up reads it)")
    states["demand"]["dhw"] = False
    check(input_rules.load_is_zero(states["demand"]), "... hot water off -> zeros")
    _s, rows, blocked = _summary(base)
    check(not blocked and not rows[(4, "Load profile")].issue, "S1's demand -> fine")


# ---------------------------------------------------------------------------
# layers
# ---------------------------------------------------------------------------
def part_layers():
    section("layers: equal or unsorted bottom depths (ROB-12)")
    from gui.core import gui_adapter

    base = _s1()
    for depths, word in (((31, 31, 100), "both end at 31 m"), ((70, 31, 100), "above the end of layer 1")):
        states = copy.deepcopy(base)
        layers = states["subsurface"]["layers"]
        for row, depth in zip(layers, depths):
            row[0] = str(depth)
        _s, rows, blocked = _summary(states)
        row = rows.get((1, "Layer depths"))
        problems = gui_adapter.soil_layer_problems(layers)
        exc = _raises(_build_sim, states)
        check(blocked and row is not None and word in row.issue and problems
              and exc is not None and word in str(exc),
              f"depths {depths} -> an issue and a set-up message: {row and row.issue}")
    layers = base["subsurface"]["layers"]
    check(gui_adapter.soil_layer_problems(layers) == []
          and [(x.top, x.bottom) for x in gui_adapter.resolve_layers(layers)]
          == [(0.0, 30.0), (30.0, 70.0), (70.0, 120.0)],
          "S1's layers: no problem, the layers unchanged")
    check("Layer 1: the bottom depth must be greater than 0 m."
          in gui_adapter.soil_layer_problems([["0", "Sandstein", "", ""], ["100", "Granit", "", ""]]),
          "a first layer ending at 0 m is a problem (it was dropped silently)")


# ---------------------------------------------------------------------------
# direction
# ---------------------------------------------------------------------------
def part_direction():
    section("direction: azimuth helper (PE-08)")
    from gui.core import flow_direction as fd

    values = [k * 0.5 for k in range(720)]
    bad = [x for x in values if fd.math_of_azimuth(fd.azimuth_of_math(x)) != x
           or not 0.0 <= fd.azimuth_of_math(x) < 360.0]
    check(not bad, f"azimuth / math round trip exact for 0 ... 359.5 step 0.5 {bad[:5]}")
    check(fd.azimuth_of_math(90) == 0.0 and math.copysign(1.0, fd.azimuth_of_math(90)) == 1.0
          and fd.azimuth_of_math(0) == 90.0 and fd.azimuth_of_math(180) == 270.0
          and fd.azimuth_of_math(270) == 180.0 and fd.math_of_azimuth(225) == 225.0,
          "east 0° (math) = azimuth 90°, north = 0° (never -0.0), south = 180°, west = 270°")
    check(fd.azimuth_text("90") == "0" and fd.azimuth_text("45,3") == "44.7"
          and fd.azimuth_text("") == "" and fd.azimuth_text("abc") == "",
          "azimuth_text: '90' -> '0', '45,3' -> '44.7', blank / text -> ''")
    check(fd.stored_text("30") == "60" and fd.stored_text("0") == "90"
          and fd.stored_text("0, 0") is None and fd.stored_text("nan") is None,
          "stored_text: '30' -> '60', '0' -> '90', '0, 0' / 'nan' -> None")
    check([fd.compass(a, "en") for a in (0, 22.5, 90, 180, 225, 340, 348.75, 359)]
          == ["N", "NNE", "E", "S", "SW", "NNW", "N", "N"]
          and [fd.compass(a, "de") for a in (90, 67.5, 135, 112.5)] == ["O", "ONO", "SO", "OSO"]
          and fd.compass("x", "en") == "",
          "compass: 16 points in English and German")


# ---------------------------------------------------------------------------
# stage
# ---------------------------------------------------------------------------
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


def _differences(a, b, path="cfg", out=None, depth=0):
    """Paths where ``a`` and ``b`` differ (numbers exactly, arrays element by element)."""
    out = [] if out is None else out
    if depth > 12 or len(out) > 20:
        return out
    if isinstance(a, np.ndarray) or isinstance(b, np.ndarray):
        try:
            x, y = np.asarray(a), np.asarray(b)
            same = x.shape == y.shape and (
                np.array_equal(x, y, equal_nan=x.dtype.kind in "fc" and y.dtype.kind in "fc"))
        except (TypeError, ValueError):
            same = False
        if not same:
            out.append(path)
        return out
    if dataclasses.is_dataclass(a) and dataclasses.is_dataclass(b):
        if type(a).__name__ != type(b).__name__:
            out.append(path)
            return out
        for f in dataclasses.fields(a):
            _differences(getattr(a, f.name), getattr(b, f.name, None), f"{path}.{f.name}", out,
                         depth + 1)
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        if set(map(str, a)) != set(map(str, b)):
            out.append(f"{path} keys {sorted(set(map(str, a)) ^ set(map(str, b)))}")
        for key in a:
            if key in b:
                _differences(a[key], b[key], f"{path}[{key!r}]", out, depth + 1)
        return out
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(f"{path} len {len(a)} != {len(b)}")
            return out
        for k, (x, y) in enumerate(zip(a, b)):
            _differences(x, y, f"{path}[{k}]", out, depth + 1)
        return out
    if hasattr(a, "geom_type") and hasattr(b, "geom_type"):
        if a.wkb != b.wkb:
            out.append(path)
        return out
    if isinstance(a, float) and isinstance(b, float):
        if not (a == b or (math.isnan(a) and math.isnan(b))):
            out.append(f"{path} {a!r} != {b!r}")
        return out
    if isinstance(a, str) or isinstance(b, str):
        if str(a) != str(b):
            out.append(f"{path} {str(a)[:50]!r} != {str(b)[:50]!r}")
        return out
    if callable(a) and callable(b):
        return out
    try:
        if a != b:
            out.append(f"{path} {a!r} != {b!r}")
    except (TypeError, ValueError):
        if repr(a) != repr(b):
            out.append(path)
    return out


def _build(adapter, project, plants):
    """``(cfg, notes)`` as test/stage_checks/run_checks.py builds them with ``adapter``."""
    import run_checks

    if len(plants) > 1:
        return adapter.build_multi_system_config(plants)
    key = str(plants[0]["index"]) if plants else "1"
    states = _plant_states(project, key)
    if (states.get("options") or {}).get("optimierung"):
        _start, _years, operate, _plants = run_checks._timeline(project, key)  # pylint: disable=protected-access
        return adapter.build_optimization_config_for_array(int(key), states, years=operate)
    start, years, operate, all_plants = run_checks._timeline(project, key)  # pylint: disable=protected-access
    return adapter.build_simulation_config_for_array(
        int(key), states, years=years, start=start, operate_years=operate, plant_years=all_plants)


def _without_aquifer_note(notes):
    """``notes`` without the PE-12a run note (U15, batch P1: groundwater acts on the whole
    borehole length although the layers marked as water-bearing do not cover it).  The note
    is new on purpose; it is the only difference to HEAD in 9 of the 12 projects."""
    return [n for n in notes if not (str(n).startswith("Groundwater flow v = ")
                                     and "acts on the whole borehole length" in str(n))]


def part_stage():
    section("stage: the stage projects are unchanged")
    import run_checks
    from gui.core import input_rules, run_cache

    head = _head_module("gui/core/gui_adapter.py", "_gui_adapter_head")
    paths = sorted(glob.glob(os.path.join(STAGE, "*.optigeos"))) + [EXAMPLE]
    check(len(paths) == 12, f"{len(paths)} projects (11 stage projects and the example)")
    for path in paths:
        name = os.path.splitext(os.path.basename(path))[0]
        project = _load(path)
        plants = run_checks._run_plants(project)  # pylint: disable=protected-access
        errors = []
        for p in plants:
            errors += [str(f.text) for f in input_rules.check_plant(p["states"], role=p["role"])
                       if f.is_error]
        joint = [str(f.text) for f in input_rules.joint_findings(plants) if f.is_error]
        check(not errors and not joint, f"{name}: no error finding {errors + joint}")
        started = time.perf_counter()
        cfg_new, notes_new = _build(sys.modules["gui.core.gui_adapter"], project,
                                    run_checks._run_plants(_load(path)))  # pylint: disable=protected-access
        cfg_old, notes_old = _build(head, _load(path),
                                    run_checks._run_plants(_load(path)))  # pylint: disable=protected-access
        # the PE-12a note (U15) is new on purpose: compare without it
        dropped = len(notes_new) - len(_without_aquifer_note(notes_new))
        notes_new = _without_aquifer_note(notes_new)
        meta = getattr(cfg_new, "metadata", None)
        if isinstance(meta, dict) and isinstance(meta.get("notes"), list):
            meta["notes"] = _without_aquifer_note(meta["notes"])
        diff = _differences(cfg_new, cfg_old)
        diff += _differences([str(n) for n in notes_new], [str(n) for n in notes_old], "notes")
        check(not diff and dropped <= 1, f"{name}: built exactly as before ({len(notes_new)} notes "
              f"+ {dropped} PE-12a note, {time.perf_counter() - started:.1f} s) {diff[:5]}")

    old_cache = _head_module("gui/core/run_cache.py", "_run_cache_head")
    files = sorted(glob.glob(os.path.join(ROOT, "test", "**", "*.optigeos"), recursive=True))
    changed = []
    for path in files:
        project = _load(path)
        if run_cache.inputs_key(project) != old_cache.inputs_key(project):
            changed.append(os.path.relpath(path, ROOT))
    check(files and not changed,
          f"run_cache.inputs_key of {len(files)} test projects unchanged {changed}")
    sub = {"t0": "10", "adv_velocity": "1e-7", "adv_darcy_velocity": "5e-8", "adv_kf": "1e-4",
           "adv_hydraulic_gradient": "0.002"}
    project = {"arrays": {"1": {"subsurface": sub}}, "site": {"subsurface": dict(sub)}}
    plain = {"arrays": {"1": {"subsurface": {"t0": "10", "adv_velocity": "1e-7"}}},
             "site": {"subsurface": {"t0": "10", "adv_velocity": "1e-7"}}}
    check(run_cache.inputs_key(project) == run_cache.inputs_key(plain),
          "k_f, i and q are left out of the run key (information only)")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--part", default=",".join(PARTS))
    args = parser.parse_args()
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        print(f"unknown part(s) {unknown}; parts: {', '.join(PARTS)}")
        sys.stdout.flush()
        os._exit(2)
    started = time.perf_counter()
    _app()
    for name in parts:
        try:
            globals()[f"part_{name}"]()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # report, go on
            import traceback

            traceback.print_exc(file=sys.stdout)
            check(False, f"part {name} raised {type(exc).__name__}: {exc}")
    print(f"\n{len(FAILED)} failed check(s) in {time.perf_counter() - started:.1f} s")
    for what in FAILED:
        print("  FAIL", what)
    sys.stdout.flush()
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
