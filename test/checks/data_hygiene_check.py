# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the data hygiene of batch T3 (offscreen; about 1-2 min for every part).

    python -B test/checks/data_hygiene_check.py                       # every part
    python -B test/checks/data_hygiene_check.py --part uitext,lang    # some parts

Parts:

* ``uitext``: the language-neutral notes of ``backend.i18n`` (no project): ``ui_text`` /
  ``as_ui_text`` give a ``UiText`` equal to the plain text; ``format`` (named, positional,
  none, a nested UiText, numpy numbers), ``replace`` (Qt's ``%1``), ``+`` on both sides,
  ``ui_join`` and ``strip`` keep the message in the frozen node format; a node sent
  through JSON renders in English and in German; ``str()``, copies, pickling, JSON, hash
  and equality behave like the plain text; what gives a plain text (a filled template, a
  counted replace, a value whose stored form would format differently, ``%``, ``lower``);
  ``encode_note`` / ``decode_note`` / ``render`` / ``in_english`` (a damaged node or a
  translation with a wrong placeholder never raises).
* ``lang``: ``gui.core.groundwater`` (Darcy factor, v from q, the field text, the stored
  key), the report settings ``language`` / ``systems`` (old projects, round trip, other
  keys kept, invalid values, removal), ``gui.core.i18n.translator_for`` / ``note_text``
  and Qt's own German (``qtbase_de.qm``: the standard buttons of a message box say
  "Ja" / "Nein" / "Abbrechen"; English again after a switch).
* ``notes``: the set-up notes of S1, S2_systemdesign, S3_multi_systemdesign, S4_opt1_sim1,
  S5 and the example project built in English and in German: every German note is a
  UiText whose node (through JSON) renders as the English note and as its own text; S5
  run once in German: every run note is a UiText with no German text among its values,
  the manifest holds English, a stored run record (``notes_msg``) reads back in English
  under the English UI and a record without it keeps its texts; ``RunLog.notes`` writes
  English; ``write_parameters_yaml`` takes a UiText.
* ``crs``: the run-folder inputs of S1 (simulation), S2_length (length optimization: area
  frame and positions frame), S2_systemdesign and S3_multi_systemdesign (joint) written by
  ``_record_inputs`` / ``_joint_inputs``: every GeoJSON has the run's UTM CRS (legacy
  ``crs`` member, read by geopandas) and ``optigeos_frame`` with the offset; back in the
  frame (``load_positions_geojson`` / ``load_polygon_geojson``) within 1e-6 m; in WGS 84
  the boreholes match the project table and the property the stored area within 1 mm;
  a writer without a georeference writes no ``crs``; the soil map npz keeps the frame.
* ``paths``: project file paths relative to the project folder (inside: "sub/x.csv";
  outside: absolute; the project in memory unchanged; absolute again after loading; old
  absolute paths load unchanged; a moved folder keeps working); the example project has
  no absolute path, its paths resolve to files equal to its embedded data.
* ``settings``: ``data/settings.json`` holds the defaults (CRLF, no final newline); a fresh
  data folder starts with the defaults; ``geo.PROJECT_REF_LATLON``; the default language.
* ``lint``: ``scripts/lint_subset.py main.py gui`` finds nothing new against the accepted
  baseline ``test/checks/lint_baseline.json`` (batch P3: the 331 findings of batch P2,
  counted per file, message and name without the line number, so moved lines do not count;
  ``--write-lint-baseline`` writes the current findings as the baseline); backend has no
  unused import.
* ``xlsx``: the demand export of 50 years of hourly values (the example's profile with
  1 % noise) in less than 15 s; a 2-year export read back by openpyxl (every cell, the
  header bold and frozen, the column widths, the sheet names) and by the demand import;
  special values (empty, NaN, infinite, bools, numpy numbers, XML characters, control
  characters, other objects, a longer row); a failed export leaves no file.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import glob
import json
import math
import os
import pickle
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
os.chdir(ROOT)
# the lines contain °, ΔT, …: never fail on a console with another code page
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
# own folders: the check never reads or changes the user's settings, logs or runs
TMP = tempfile.mkdtemp(prefix="optigeos_data_hygiene_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PARTS = ("uitext", "lang", "paths", "settings", "xlsx", "notes", "crs", "lint")
#: the accepted lint findings of main.py and gui/ (batch P3; see the part "lint")
LINT_BASELINE = os.path.join(ROOT, "test", "checks", "lint_baseline.json")
#: ``--write-lint-baseline``: the part "lint" writes the current findings as the baseline
WRITE_LINT_BASELINE = []
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
STAGE = os.path.join(ROOT, "test", "stage_checks")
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
    """The QApplication, the database and the settings of the run (once)."""
    if not _APP:
        import run_checks

        _APP.append(run_checks._setup())  # pylint: disable=protected-access
    return _APP[0]


def _load(path):
    """A project as the app reads it, without touching the recent-projects list."""
    import run_checks

    return run_checks._load_project(path)  # pylint: disable=protected-access


# ---------------------------------------------------------------------------
# uitext
# ---------------------------------------------------------------------------
GERMAN = {
    ("Backend", "Time step {h:g} h is not possible"): "Zeitschritt {h:g} h ist nicht möglich",
    ("Backend", "February"): "Februar",
    ("Backend", "January"): "Januar",
    ("Backend", "Peak in {month}"): "Spitze im {month}",
    ("Backend", "{0} of {1}"): "{0} von {1}",
    ("Backend", "A {{literal}} brace"): "Eine {{wörtliche}} Klammer",
    ("Backend", "No layout."): "Keine Anordnung.",
    ("ProjectWindow", "BHE system %1"): "EWS-Anlage %1",
    ("X", "%1 of %2"): "%1 von %2",
    ("Backend", "Area of {n} parts"): "Fläche aus {m} Teilen",   # a wrong placeholder
}


def _german(context, text):
    return GERMAN.get((context, text), "")


def part_uitext():
    section("uitext: language-neutral notes (backend.i18n)")
    from backend import i18n
    from backend.i18n import (ENGLISH, UiText, as_ui_text, decode_note, encode_note,
                              in_english, render, ui_join, ui_text)

    old = i18n._translate  # pylint: disable=protected-access
    try:
        i18n.set_translator(None)
        source = "Time step {h:g} h is not possible"
        bare = ui_text(source)
        check(type(bare) is UiText and bare == source
              and bare.node == {"t": source, "c": "Backend"},
              "ui_text without a hook: the English source, node {t, c}")

        i18n.set_translator(_german)
        filled = ui_text(source).format(h=np.float64(1.5))
        german = "Zeitschritt 1.5 h ist nicht möglich"
        check(type(filled) is UiText and str.__str__(filled) == german
              and filled.node == {"t": source, "c": "Backend", "a": {"h": 1.5}}
              and type(filled.node["a"]["h"]) is float,
              "format(h=numpy 1.5): German text, node with a = {h: 1.5} (a float)")
        stored = json.loads(json.dumps(encode_note(filled)))
        check(render(stored, ENGLISH) == "Time step 1.5 h is not possible"
              and render(stored, _german) == german,
              "the node through JSON renders in English and in German")

        month = ui_text("February")
        nested = ui_text("Peak in {month}").format(month=month)
        check(str.__str__(nested) == "Spitze im Februar" and in_english(nested) == "Peak in February"
              and nested.node["a"]["month"] == {"t": "February", "c": "Backend"},
              "a UiText value is kept as its node and rendered in the target language")
        positional = ui_text("{0} of {1}").format(3, np.int64(7))
        check(positional.node.get("p") == [3, 7] and type(positional.node["p"][1]) is int
              and in_english(positional) == "3 of 7" and str.__str__(positional) == "3 von 7",
              "positional values (numpy int -> int)")
        empty = ui_text("A {{literal}} brace").format()
        check(empty.node.get("p") == [] and in_english(empty) == "A {literal} brace"
              and str.__str__(empty) == "Eine {wörtliche} Klammer",
              "format() without values: p = [] (braces as format() makes them)")

        name = as_ui_text(_german("ProjectWindow", "BHE system %1"), "BHE system %1",
                          "ProjectWindow").replace("%1", "2")
        check(type(name) is UiText and str.__str__(name) == "EWS-Anlage 2"
              and name.node == {"t": "BHE system %1", "c": "ProjectWindow", "r": [["%1", "2"]]}
              and in_english(name) == "BHE system 2",
              "as_ui_text + replace('%1', ...): node {t, c, r}; English 'BHE system 2'")
        two = as_ui_text("%1 von %2", "%1 of %2", "X").replace("%1", "3").replace("%2", month)
        check(len(two.node["r"]) == 2 and in_english(two) == "3 of February"
              and render(two, _german) == "3 von Februar",
              "chained replaces with a UiText value")

        joined = name + ": " + filled
        check(type(joined) is UiText
              and joined.node == {"j": [name.node, ": ", filled.node]}
              and in_english(joined) == "BHE system 2: Time step 1.5 h is not possible"
              and render(joined, _german) == str.__str__(joined),
              "name + ': ' + note: one flat join node, English and German")
        prefixed = "EWS-Anlage 1: " + filled
        check(type(prefixed) is UiText and prefixed.node["j"][0] == "EWS-Anlage 1: "
              and in_english(prefixed) == "EWS-Anlage 1: Time step 1.5 h is not possible",
              "f'{name}: ' + note (a plain prefix stays as it is)")
        listed = ui_join(", ", [ui_text("January"), "x", month])
        plain = ui_join(", ", ["a", "b"])
        check(type(listed) is UiText and in_english(listed) == "January, x, February"
              and str.__str__(listed) == "Januar, x, Februar"
              and type(plain) is str and plain == "a, b",
              "ui_join: a join node with a UiText item; plain texts give a plain str")

        stripped = ui_text("No layout.").rstrip(".")
        check(type(stripped) is UiText and stripped.node["s"] == "rstrip"
              and stripped.node["k"] == "." and in_english(stripped) == "No layout"
              and str.__str__(stripped) == "Keine Anordnung",
              "rstrip('.') keeps the message ({s, k, x})")
        check(ui_text("No layout.").strip() == "Keine Anordnung."
              and type(ui_text("No layout.").strip()) is UiText,
              "a strip that removes nothing returns the note itself")

        check(str(filled) is filled and copy.copy(filled) is filled
              and copy.deepcopy([filled])[0] is filled,
              "str(), copy and deepcopy keep the UiText")
        back = pickle.loads(pickle.dumps(filled))
        check(type(back) is UiText and back == filled and back.node == filled.node,
              "pickle keeps text and node")
        check(json.dumps(filled) == json.dumps(german) and hash(filled) == hash(german)
              and filled == german and {german: 1}[filled] == 1,
              "JSON, hash and equality as the plain text")

        import datetime

        day = datetime.date(2026, 11, 25)
        lost = [
            ("a filled template formatted again", ui_text("{a} and {{b}}").format(a=1).format(b=2)),
            ("a replace with a count", ui_text("x %1 y").replace("%1", "a", 1)),
            ("a value whose stored text would format differently (a date with '%d.%m.%Y')",
             ui_text("on {d:%d.%m.%Y}").format(d=day)),
            ("% formatting", ui_text("%s!") % "a"),
            ("lower()", filled.lower()),
        ]
        for what, value in lost:
            check(type(value) is str, f"plain str (no message) for {what}: {value!r}")
        check(ui_text("{a} and {{b}}").format(a=1).format(b=2) == "1 and 2"
              and ui_text("on {d:%d.%m.%Y}").format(d=day) == "on 25.11.2026",
              "... and their texts are still right")
        check(filled.format(h=2) is filled,
              "formatting a text with nothing to fill in returns the note itself (as str.format)")

        check(encode_note("plain") == "plain" and encode_note(filled) is filled.node
              and encode_note(None) == "", "encode_note: the node, else the text")
        i18n.set_translator(None)
        decoded = decode_note(stored, german)
        check(type(decoded) is UiText and decoded == "Time step 1.5 h is not possible"
              and encode_note(decoded) == stored,
              "decode_note of a node: English under the English UI, stored the same again")
        check(decode_note("Ein alter Hinweis") == "Ein alter Hinweis"
              and decode_note({"t": 5}, "kept") == "kept" and decode_note(None, "t") == "t",
              "decode_note: a text stays; a damaged node gives its stored text")
        bad = {"t": "Area of {n} parts", "c": "Backend", "a": {"n": 3}}
        check(render(bad, _german) == "Area of 3 parts",
              "a translation with a wrong placeholder falls back to the English template")
        check(render({"j": [{"t": None}]}) == "" and render(None) == ""
              and render(UiText("x", None)) == "x" and render(UiText("y", {"j": 1})) == "y"
              and render("text") == "text" and render(12) == "12",
              "render never raises (damaged nodes give their text or '')")
    finally:
        i18n.set_translator(old)


# ---------------------------------------------------------------------------
# lang
# ---------------------------------------------------------------------------
def part_lang():
    section("lang: groundwater helper, report settings, translators, Qt's German")
    from gui.core import groundwater as gw

    check(gw.GROUNDWATER_DARCY_KEY == "adv_darcy_velocity" and gw.WATER_HEAT_CAPACITY == 4.18e6,
          "GROUNDWATER_DARCY_KEY 'adv_darcy_velocity', WATER_HEAT_CAPACITY 4.18e6")
    v = gw.velocity_from_darcy(5.79e-8, 2.421e6)
    check(v is not None and abs(v / 1.0e-7 - 1.0) < 1e-3,
          f"velocity_from_darcy(5.79e-8, 2.421e6) = {v:.6g} (1.0e-7 within 1e-3)")
    f = gw.darcy_factor(2.0517e6)
    check(f is not None and abs(f - 2.037) < 5e-4, f"darcy_factor(2.0517e6) = {f:.5f} (2.037)")
    check(all(gw.darcy_factor(c) is None for c in (0, -1.0, float("nan"), float("inf"), "abc", None)),
          "darcy_factor: None for C <= 0, NaN, inf, text, None")
    check(gw.velocity_from_darcy("abc", 2e6) is None and gw.velocity_from_darcy(1e-7, 0) is None
          and gw.velocity_from_darcy("", 2e6) is None,
          "velocity_from_darcy: None without a number or a heat capacity")
    reverse = gw.velocity_from_darcy("-5,79e-8", 2.421e6)
    check(reverse is not None and reverse < 0 and abs(reverse + v) < 1e-20,
          "a negative q (decimal comma) gives the reversed v")
    check(gw.velocity_text(9.99841e-08) == "9.998e-08" and gw.velocity_text(None) == ""
          and gw.velocity_text("abc") == "" and gw.velocity_text(2e-7) == "2e-07",
          "velocity_text: four significant digits ('9.998e-08'), '' without a number")
    check(gw.darcy_of({"adv_darcy_velocity": "5,79e-8"}) == 5.79e-8
          and gw.darcy_of({"adv_darcy_velocity": ""}) is None and gw.darcy_of({}) is None
          and gw.darcy_of(None) is None and gw.darcy_of({"adv_darcy_velocity": "inf"}) is None,
          "darcy_of: the stored q, None for blank, missing, infinite")

    from gui.core import project as pm

    old = {"report": {"document": "kurzbericht", "parts": {"bericht": ["a"]},
                      "details": {"x": 1}, "template": "t"}}
    first = pm.report_settings(old)
    check(first["language"] is None and first["systems"] is None
          and first["document"] == "kurzbericht",
          "an old project: language None (follow the UI), systems None (default rule)")
    check(pm.set_report_settings(old, language="en", systems=[2]),
          "set_report_settings(language='en', systems=[2]) changes the project")
    second = pm.report_settings(old)
    stored = old["report"]
    check(second["language"] == "en" and second["systems"] == [2]
          and stored["language"] == "en" and stored["systems"] == [2]
          and stored["details"] == {"x": 1} and stored["template"] == "t"
          and second["document"] == "kurzbericht" and second["parts"]["bericht"] == ["a"],
          "read back 'en' and [2]; details, template, document and parts kept")
    check(not pm.set_report_settings(old, language="en", systems=[2]),
          "the same values again: no change")
    pm.set_report_settings(old, systems=["3", 1, 1, "x", True, 0, 2.0])
    check(pm.report_settings(old)["systems"] == [1, 2, 3],
          "systems cast to int, sorted, unique (texts, bools, 0 dropped)")
    check(pm.set_report_settings(old, language=None, systems=None)
          and "language" not in old["report"] and "systems" not in old["report"]
          and pm.report_settings(old)["language"] is None,
          "None removes both keys (follow the UI, default rule)")
    invalid = {"report": {"language": "fr", "systems": "1"}}
    check(pm.report_settings(invalid)["language"] is None
          and pm.report_settings(invalid)["systems"] is None
          and pm.report_settings({})["language"] is None,
          "invalid stored values read as None")
    pm.set_report_settings(old, language="DE")
    check(pm.report_settings(old)["language"] == "de", "'DE' is stored as 'de'")

    from backend import i18n as bi
    from gui.core import i18n as gi

    de = gi.translator_for("de")
    check(de("Backend", "February") == "Februar" and de("Backend", "no such text") == "no such text",
          "translator_for('de'): German from app_de.qm, the source when there is none")
    check(gi.translator_for("en") is bi.ENGLISH and gi.translator_for("de-AT") is de
          and gi.translator_for("de") is de,
          "translator_for: English is the source; 'de-AT' is German; cached")
    old_hook = bi._translate  # pylint: disable=protected-access
    bi.set_translator(None)
    note = bi.ui_text("February")
    check(gi.note_text(note, "de") == "Februar" and gi.note_text(note, "en") == "February"
          and type(gi.note_text(note, "de")) is str and gi.note_text(note.node, "de") == "Februar",
          "note_text in the report language (a UiText and a stored node)")
    check(gi.note_text("Ein alter Hinweis", "en") == "Ein alter Hinweis",
          "note_text: a plain text (a run saved before T3) stays as it is")
    bi.set_translator(old_hook)

    _app()
    from PySide6.QtWidgets import QMessageBox

    def buttons():
        box = QMessageBox()
        std = QMessageBox.StandardButton
        box.setStandardButtons(std.Yes | std.No | std.Cancel)
        texts = [box.button(b).text().replace("&", "") for b in (std.Yes, std.No, std.Cancel)]
        box.deleteLater()
        return texts

    gi.apply_language("de")
    german = buttons()
    check(german == ["Ja", "Nein", "Abbrechen"], f"German UI: standard buttons {german}")
    check(gi.note_text(note) == "Februar", "note_text without a language: the UI language")
    gi.apply_language("en")
    english = buttons()
    check(english == ["Yes", "No", "Cancel"], f"English again: standard buttons {english}")
    check(gi.note_text(note) == "February", "note_text follows the switch")


# ---------------------------------------------------------------------------
# paths
# ---------------------------------------------------------------------------
_ABSOLUTE = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")


def _strings(value, where=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _strings(item, f"{where}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _strings(item, f"{where}[{index}]")
    elif isinstance(value, str):
        yield where, value


def part_paths():
    section("paths: file paths relative to the project file")
    from gui.core import project as pm

    folder = os.path.join(TMP, "paths", "project")
    other = os.path.join(TMP, "paths", "elsewhere")
    os.makedirs(os.path.join(folder, "sub"))
    os.makedirs(other)
    inside = os.path.join(folder, "sub", "x.csv")
    outside = os.path.join(other, "y.csv")
    for path in (inside, outside):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("1\n")

    check(pm.relative_path(inside, folder) == "sub/x.csv"
          and pm.relative_path(os.path.join(folder, "x.csv"), folder) == "x.csv",
          "relative_path: inside the folder, with '/'")
    check(pm.relative_path(outside, folder) == outside
          and pm.relative_path("sub/x.csv", folder) == "sub/x.csv"
          and pm.relative_path("", folder) == "" and pm.relative_path(None, folder) is None,
          "relative_path: another folder, an already relative path, empty values unchanged")
    check(pm.absolute_path("sub/x.csv", folder) == os.path.normpath(inside)
          and pm.absolute_path(outside, folder) == outside
          and pm.absolute_path(r"\\server\share\x.csv", folder) == r"\\server\share\x.csv"
          and pm.absolute_path(r"X:\data\x.csv", folder) == r"X:\data\x.csv",
          "absolute_path: relative joined; absolute, share and drive paths unchanged")
    if os.name == "nt":
        drive = "Q:" if not folder.upper().startswith("Q:") else "R:"
        check(pm.relative_path(drive + r"\x.csv", folder) == drive + r"\x.csv"
              and pm.relative_path(r"\\server\share\x.csv", folder) == r"\\server\share\x.csv",
              "relative_path: another drive and a share stay absolute")

    project = {
        "arrays": {"1": {"demand": {"profile_path": inside}, "subsurface": {"tlog_path": outside}},
                   "2": {}, "3": {}},
        "site": {"subsurface": {"tlog_path": inside}},
        "versions": [{"id": "v1", "snapshot": {
            "arrays": {"1": {"demand": {"profile_path": inside}}},
            "site": {"subsurface": {"tlog_path": outside}}}}],
    }
    check(len(list(pm.path_slots(project))) == 5, "path_slots: plants, site and the version's snapshot")
    before = copy.deepcopy(project)
    add_recent, pm.add_recent = pm.add_recent, lambda _path: None
    try:
        path = pm.save_project(os.path.join(folder, "p.optigeos"), project)
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
        check(raw["arrays"]["1"]["demand"]["profile_path"] == "sub/x.csv"
              and raw["site"]["subsurface"]["tlog_path"] == "sub/x.csv"
              and raw["versions"][0]["snapshot"]["arrays"]["1"]["demand"]["profile_path"] == "sub/x.csv",
              "saved: a file in the project folder is 'sub/x.csv' (plant, site, version)")
        check(raw["arrays"]["1"]["subsurface"]["tlog_path"] == outside
              and raw["versions"][0]["snapshot"]["site"]["subsurface"]["tlog_path"] == outside,
              "saved: a file in another folder stays absolute")
        check(project == before, "the project in memory is unchanged after saving")
        loaded = pm.load_project(path)
        got = [os.path.normcase(c[k]) for c, k in pm.path_slots(loaded)]
        want = [os.path.normcase(os.path.normpath(c[k])) for c, k in pm.path_slots(before)]
        check(got == want, "loaded: every path absolute again (normcase)")

        legacy = os.path.join(folder, "legacy.optigeos")
        with open(legacy, "w", encoding="utf-8") as handle:
            json.dump(before, handle)
        old = pm.load_project(legacy)
        check([c[k] for c, k in pm.path_slots(old)] == [c[k] for c, k in pm.path_slots(before)],
              "an old file with absolute paths loads unchanged")

        moved = os.path.join(TMP, "paths", "moved")
        shutil.copytree(folder, moved)
        again = pm.load_project(os.path.join(moved, "p.optigeos"))
        profile = again["arrays"]["1"]["demand"]["profile_path"]
        check(os.path.normcase(profile) == os.path.normcase(os.path.join(moved, "sub", "x.csv"))
              and os.path.isfile(profile),
              "a moved project folder: the file inside it is found at its new place")

        with open(EXAMPLE, "rb") as handle:
            data = handle.read()
        check(data.count(b"\r\n") == data.count(b"\n") and not data.endswith(b"\n"),
              "example project: CRLF, no final newline")
        found = [(where, text) for where, text in _strings(json.loads(data.decode("utf-8")))
                 if _ABSOLUTE.match(text)]
        check(not found, f"example project: no absolute path ({found[:3]})")
        example = pm.load_project(EXAMPLE)
        slots = list(pm.path_slots(example))
        check(len(slots) == 6 and all(os.path.isfile(c[k]) for c, k in slots),
              f"example project: {len(slots)} paths, each an existing file after loading")
        same = True
        for container, key in slots:
            if key == "profile_path":
                values = np.asarray(container.get("profile_values"), dtype=float)
                with open(container[key], encoding="utf-8") as handle:
                    rows = [line.strip() for line in handle if line.strip()]
                numbers = []
                for row in rows:
                    try:
                        numbers.append(float(row))
                    except ValueError:
                        continue  # a header
                same &= values.shape == (len(numbers),) and np.allclose(values, numbers,
                                                                        rtol=1e-12, atol=1e-9)
            else:
                with open(container[key], encoding="utf-8") as handle:
                    rows = [line.strip().split(",") for line in handle if line.strip()][1:]
                table = np.array([[float(a), float(b)] for a, b in rows])
                embedded = np.array([[float(a), float(b)] for a, b in container.get("tlog") or []])
                same &= embedded.shape == table.shape and np.allclose(embedded, table, atol=1e-12)
        check(same, "example project: the embedded profile values and T-logs equal those files")
    finally:
        pm.add_recent = add_recent


# ---------------------------------------------------------------------------
# settings
# ---------------------------------------------------------------------------
def part_settings():
    section("settings: seed = defaults")
    from gui.core import geo, settings

    seed_path = os.path.join(ROOT, "data", "settings.json")
    with open(seed_path, "rb") as handle:
        data = handle.read()
    seed = json.loads(data.decode("utf-8"))
    check(data.count(b"\r\n") == data.count(b"\n") and not data.endswith(b"\n"),
          "data/settings.json: CRLF, no final newline")
    differ = {k: v for k, v in seed.items()
              if k not in settings.DEFAULTS or settings.DEFAULTS[k] != v}
    check(not differ, f"every key of data/settings.json is a default with the same value {differ}")
    check(settings.DEFAULTS["language"] == "en" and settings.DEFAULTS["project_lat"] == 48.262
          and settings.DEFAULTS["project_lon"] == 11.668,
          "DEFAULTS: language 'en', location 48.262 / 11.668 (Garching)")
    check(geo.PROJECT_REF_LATLON == (settings.DEFAULTS["project_lat"],
                                     settings.DEFAULTS["project_lon"]),
          f"geo.PROJECT_REF_LATLON = {geo.PROJECT_REF_LATLON}")
    check(settings.normalize_language("") == "en" and settings.normalize_language(None) == "en"
          and settings.normalize_language("de_DE") == "de"
          and settings.normalize_language("cs") == "en",
          "normalize_language: empty -> the default 'en', 'de_DE' -> 'de', others -> 'en'")

    fresh = os.path.join(TMP, "fresh_data")
    env = dict(os.environ, OPTIGEOS_DATA_DIR=fresh, PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8")
    code = ("import json, sys; sys.path.insert(0, '.'); from database import initialize; "
            "initialize(); from gui.core import settings; "
            "print('SETTINGS ' + json.dumps(settings.load()))")
    done = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=120)
    line = next((x for x in done.stdout.splitlines() if x.startswith("SETTINGS ")), None)
    loaded = json.loads(line[len("SETTINGS "):]) if line else {}
    differ = {k: (loaded.get(k), v) for k, v in settings.DEFAULTS.items() if loaded.get(k) != v}
    check(done.returncode == 0 and line is not None and not differ,
          f"a fresh data folder starts with the defaults for every key {differ or ''}"
          + (f" ({done.stderr.strip()[-300:]})" if done.returncode else ""))


# ---------------------------------------------------------------------------
# xlsx
# ---------------------------------------------------------------------------
def _same_cell(want, got) -> bool:
    if want is None or (isinstance(want, (float, np.floating)) and not math.isfinite(float(want))):
        return got is None
    if isinstance(want, (bool, np.bool_)):
        return got is bool(want)
    if isinstance(want, (int, np.integer)):
        return isinstance(got, (int, float)) and not isinstance(got, bool) and got == int(want)
    if isinstance(want, (float, np.floating)):
        if not isinstance(got, (int, float)) or isinstance(got, bool):
            return False
        want = float(want)
        return abs(float(got) - want) <= 1e-15 * max(abs(want), abs(float(got)))
    return got == str(want)


def _read_back(path, sheets) -> tuple:
    """``(rows compared, mismatches, sheet names)`` of a workbook read with openpyxl."""
    from openpyxl import load_workbook

    book = load_workbook(path, read_only=True)
    names = list(book.sheetnames)
    compared, bad = 0, []
    for (_name, headers, rows), sheet in zip(sheets, book.worksheets):
        got = list(sheet.iter_rows(values_only=True))
        want = [[str(h) for h in headers]] + [list(r) for r in rows]
        if len(got) != len(want):
            bad.append(f"{sheet.title}: {len(got)} rows, expected {len(want)}")
            continue
        for number, (w, g) in enumerate(zip(want, got), start=1):
            g = list(g) + [None] * max(0, len(w) - len(g))
            for column, (a, b) in enumerate(zip(w, g)):
                if not _same_cell(a, b):
                    bad.append(f"{sheet.title} row {number} column {column + 1}: {a!r} != {b!r}")
            compared += 1
    book.close()
    return compared, bad, names


def part_xlsx():
    section("xlsx: the app's own XLSX writer")
    _app()
    from gui.core import i18n as gi

    gi.apply_language("en")
    from openpyxl import load_workbook

    from gui.core import demand_export, demand_import, xlsx_writer

    folder = os.path.join(TMP, "xlsx")
    os.makedirs(folder)
    with open(EXAMPLE, encoding="utf-8") as handle:
        base = np.asarray(json.load(handle)["arrays"]["1"]["demand"]["profile_values"], dtype=float)
    rng = np.random.default_rng(1)
    values = np.concatenate([base * (1 + 0.01 * rng.standard_normal(base.size)) for _ in range(50)])

    def demand(n_years):
        return {"profile_values": values[: n_years * 8760].tolist(), "source": "building",
                "cop": 4.0, "eer": 5.0}

    t0 = time.perf_counter()
    sheets = demand_export.workbook(demand(50), resolution="hourly", period="all", years=50,
                                    app_version="check")
    t1 = time.perf_counter()
    big = os.path.join(folder, "demand_50_years.xlsx")
    demand_export.write_xlsx(big, sheets)
    t2 = time.perf_counter()
    rows = len(sheets[0][2])
    print(f"      50 years hourly: {rows} rows x {len(sheets[0][1])} columns; rows built in "
          f"{t1 - t0:.2f} s, written in {t2 - t1:.2f} s, {os.path.getsize(big) / 1e6:.1f} MB")
    check(rows == 438000 and t2 - t1 < 15.0,
          f"50-year hourly XLSX written in {t2 - t1:.1f} s (< 15 s; openpyxl took about 50 s)")
    check(not os.path.exists(big + ".part"), "no .part file left after writing")

    sheets2 = demand_export.workbook(demand(2), resolution="hourly", period="all", years=2,
                                     app_version="check")
    small = demand_export.write_xlsx(os.path.join(folder, "demand_2_years.xlsx"), sheets2)
    compared, bad, names = _read_back(small, sheets2)
    check(names == ["Load profile", "Monthly values", "Settings"],
          f"sheet names {names}")
    check(not bad and compared == sum(len(s[2]) + 1 for s in sheets2),
          f"2-year export read back by openpyxl: {compared} rows, every cell equal "
          f"(floats rel. 1e-15, empty for None / NaN) {bad[:3]}")
    book = load_workbook(small)
    styled = all(ws["A1"].font.b and ws.freeze_panes == "A2" for ws in book.worksheets)
    widths = all(
        abs(ws.column_dimensions[xlsx_writer.column_letter(c)].width
            - xlsx_writer.column_width(h)) < 1e-9
        for ws, (_n, headers, _r) in zip(book.worksheets, sheets2)
        for c, h in enumerate(headers, start=1))
    book.close()
    check(styled and widths, "header row bold and frozen, column widths from the headers")
    raw = demand_import.read_table(small)
    profile = sheets2[0]
    expected = np.array([[np.nan if v is None else float(v) for v in row] for row in profile[2]])
    check(raw.sheet == "Load profile" and raw.n_rows == len(profile[2])
          and list(raw.header) == [str(h) for h in profile[1]]
          and raw.data.shape == expected.shape
          and np.allclose(raw.data, expected, rtol=1e-9, atol=0.0, equal_nan=True),
          f"the demand import reads the profile back ({raw.n_rows} rows, rel. 1e-9)")

    from decimal import Decimal

    special = [("Special <&> \"x\"", ["a", "b", "c", "d"], [
        [None, float("nan"), float("inf"), "keep"],
        [True, np.bool_(False), np.int64(7), np.float32(0.5)],
        ["x<y & z", "ctl\x01char", Decimal("1.5"), 1e300],
        [1, 2.5, -3, 4, 5],
    ])]
    path = xlsx_writer.write_workbook(os.path.join(folder, "special.xlsx"), special)
    compared, bad, names = _read_back(path, [(special[0][0], special[0][1], [
        [None, None, None, "keep"],
        [True, False, 7, 0.5],
        ["x<y & z", "ctlchar", "1.5", 1e300],
        [1, 2.5, -3, 4, 5],
    ])])
    check(not bad and compared == 5 and names == ['Special <&> "x"'],
          f"special values: empty, bools, numpy numbers, escaped text, dropped control "
          f"character, another object as text, a row longer than the header {bad[:3]}")

    def failing():
        yield [1, 2]
        raise RuntimeError("stop")

    target = os.path.join(folder, "failed.xlsx")
    try:
        xlsx_writer.write_workbook(target, [("S", ["a", "b"], failing())])
        raised = False
    except RuntimeError:
        raised = True
    check(raised and not os.path.exists(target) and not os.path.exists(target + ".part"),
          "a failed export raises and leaves no file")


# ---------------------------------------------------------------------------
# notes (run by the backend agent, W2)
# ---------------------------------------------------------------------------
NOTE_PROJECTS = ("S1_simulation", "S2_systemdesign", "S3_multi_systemdesign", "S4_opt1_sim1",
                 "S5_monthly_peaks", None)   # None: the example project


def _project_path(name):
    return EXAMPLE if name is None else os.path.join(STAGE, f"{name}.optigeos")


def _build_config(path):
    """``(cfg, set-up notes)`` of a project as the stage checks build it."""
    import run_checks as rc

    from gui.core import gui_adapter

    project = _load(path)
    plants = rc._run_plants(project)  # pylint: disable=protected-access
    if len(plants) > 1:
        cfg, notes = gui_adapter.build_multi_system_config(plants)
    else:
        key = str(plants[0]["index"]) if plants else "1"
        states = rc._plant_states(project, key)  # pylint: disable=protected-access
        options = (project["arrays"].get(key) or {}).get("options") or {}
        start, years, operate, plant_list = rc._timeline(project, key)  # pylint: disable=protected-access
        if options.get("optimierung"):
            cfg, notes = gui_adapter.build_optimization_config_for_array(
                int(key), states, years=operate)
        else:
            cfg, notes = gui_adapter.build_simulation_config_for_array(
                int(key), states, years=years, start=start, operate_years=operate,
                plant_years=plant_list)
    notes = list(notes)
    meta = list((getattr(cfg, "metadata", None) or {}).get("notes") or [])
    if (getattr(cfg, "metadata", None) or {}).get("notes") is not notes:
        notes += [n for n in meta if n not in notes]
    return cfg, notes


def _german_texts() -> set:
    """The German translations of app_de.ts that differ from their source (4+ characters)."""
    out = set()
    tree = ET.parse(os.path.join(ROOT, "translations", "app_de.ts"))
    for message in tree.iter("message"):
        source = message.findtext("source") or ""
        translation = message.find("translation")
        if translation is None or translation.get("type") in ("unfinished", "vanished", "obsolete"):
            continue
        text = translation.text or ""
        if text and text != source and len(text) >= 4:
            out.add(text)
    return out


def _leaves(node):
    """The texts a node holds as values (not its English sources and contexts)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key not in ("t", "c"):
                yield from _leaves(value)
    elif isinstance(node, list):
        for value in node:
            yield from _leaves(value)
    elif isinstance(node, str):
        yield node


def part_notes():
    section("notes: set-up and run notes stored language-neutral")
    _app()
    from backend import i18n as bi
    from backend.adapters import params_builder
    from backend.i18n import ENGLISH, UiText, encode_note, in_english, render
    from backend.io import run_log
    from backend.io.run_store import RunStore
    from backend.services.simulation_service import run_simulation
    from gui.core import i18n as gi
    from gui.core import run_cache

    gi.apply_language("en")
    english = {name: _build_config(_project_path(name))[1] for name in NOTE_PROJECTS}
    gi.apply_language("de")
    german = {name: _build_config(_project_path(name))[1] for name in NOTE_PROJECTS}
    to_german = gi.translator_for("de")
    for name in NOTE_PROJECTS:
        label = name or "Beispielprojekt"
        e, g = english[name], german[name]
        if not check(len(e) == len(g), f"{label}: {len(g)} notes in German, {len(e)} in English"):
            continue
        lost, wrong = [], []
        for en, de in zip(e, g):
            if not (isinstance(de, UiText) and isinstance(de.node, dict)):
                lost.append(str(de))
                continue
            stored = json.loads(json.dumps(encode_note(de)))
            if (render(stored, ENGLISH) != str.__str__(str(en))
                    or render(stored, to_german) != str.__str__(de)):
                wrong.append((str.__str__(de), render(stored, ENGLISH), str(en)))
        for text in lost[:5]:
            print(f"      lost (a plain str): {text[:150]}")
        for de, back, en in wrong[:5]:
            print(f"      wrong: {de[:100]} | renders {back[:100]} | English {en[:100]}")
        check(not lost and not wrong,
              f"{label}: every German set-up note is a UiText rendering as the English note "
              f"and as itself ({len(g)} notes; lost {len(lost)}, wrong {len(wrong)})")

    # S5 run once in German (own run folder)
    store_dir = os.path.join(TMP, "notes_runs")
    cfg, setup = _build_config(_project_path("S5_monthly_peaks"))
    result = run_simulation(cfg, run_store=RunStore(store_dir))
    run_notes = list((result.metadata or {}).get("notes") or [])
    plain = [n for n in run_notes if not (isinstance(n, UiText) and isinstance(n.node, dict))]
    check(run_notes and not plain,
          f"S5 in German: every run note is a UiText ({len(run_notes)} notes; plain {plain[:2]})")
    german_texts = _german_texts()
    leaves = sorted({leaf for n in run_notes if isinstance(n, UiText)
                     for leaf in _leaves(n.node) if leaf in german_texts})
    check(not leaves, f"S5 run notes: no German text among the stored values {leaves[:5]}")
    manifests = glob.glob(os.path.join(store_dir, "*", "manifest.json"))
    manifest = {}
    if manifests:
        with open(manifests[0], encoding="utf-8") as handle:
            manifest = json.load(handle)
    check(manifest.get("notes") == [in_english(n) for n in run_notes]
          and manifest.get("setup_notes") == [in_english(n) for n in
                                              (cfg.metadata or {}).get("notes") or []],
          "the manifest holds the run and set-up notes in English")

    run = run_cache.new_run("simulation")
    run.update(sim=result, array_index=1, array_name="S5",
               sim_notes={"setup": list(setup), "run": list(run_notes)})
    record = json.loads(json.dumps(run_cache.encode_run(run)))
    check(isinstance(record.get("notes_msg"), dict)
          and len(record["notes_msg"].get("setup") or []) == len(setup)
          and len(record["notes_msg"].get("run") or []) == len(run_notes),
          "a stored run record has notes_msg {setup, run} next to the texts")
    gi.apply_language("en")
    back = run_cache.decode_run(copy.deepcopy(record))
    notes = back.get("sim_notes") or {}
    check(notes.get("setup") == [in_english(n) for n in setup]
          and notes.get("run") == [in_english(n) for n in run_notes],
          "the German run read under the English UI shows English notes")
    check(all(isinstance(n, UiText) for n in notes.get("setup") or [])
          and [encode_note(n) for n in notes.get("setup") or []] == record["notes_msg"]["setup"],
          "the read notes keep their message (stored the same way again)")
    older = copy.deepcopy(record)
    older.pop("notes_msg", None)
    kept = run_cache.decode_run(older).get("sim_notes") or {}
    check(kept.get("setup") == record["notes"]["setup"] and kept.get("run") == record["notes"]["run"],
          "a record without notes_msg (saved before T3) keeps its texts")

    gi.apply_language("de")
    log = run_log.RunLog.create("simulation", "notes check", folder=os.path.join(TMP, "notes_logs"))
    log.notes("Set-up notes", setup)
    log.close("done")
    with open(log.path, encoding="utf-8") as handle:
        text = handle.read()
    english_lines = all(f"- {in_english(n)}" in text for n in setup)
    german_lines = [str.__str__(str(n)) for n in setup
                    if str.__str__(str(n)) != in_english(n) and f"- {str.__str__(str(n))}" in text]
    check(english_lines and not german_lines, "RunLog.notes writes the German notes in English")
    yaml_path = os.path.join(TMP, "parameters.yaml")
    try:
        params_builder.write_parameters_yaml({"meta": {"note": bi.ui_text("February")}}, yaml_path)
        import yaml

        with open(yaml_path, encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle)
        ok = loaded == {"meta": {"note": "Februar"}}
    except Exception as exc:  # pylint: disable=broad-exception-caught  # reported as a failure
        ok = False
        print(f"      {type(exc).__name__}: {exc}")
    check(ok, "write_parameters_yaml accepts a UiText value (written as plain text)")
    gi.apply_language("en")


# ---------------------------------------------------------------------------
# crs (run by the backend agent, W2)
# ---------------------------------------------------------------------------
def _epsg(crs_text):
    text = str(crs_text or "")
    if text.upper().startswith("EPSG:"):
        return int(text.split(":", 1)[1])
    from pyproj import CRS

    return CRS.from_user_input(text).to_epsg()


def _expected_inputs(kind, cfg, plants, project):
    """``{relative file: (shape, frame value, georef, table lon/lat or None, area or None)}``."""
    import run_checks as rc

    from backend.services import multi_system_service
    from gui.core import geo, gui_adapter

    def table(states):
        coords = gui_adapter._table_lonlat(states)  # pylint: disable=protected-access
        return np.asarray(coords, dtype=float).reshape(-1, 2) if coords else None

    def area(states):
        try:
            return geo.area_geometry((states or {}).get("config") or {})
        except (ValueError, IndexError, TypeError):
            return None

    out = {}
    if kind == "multi":
        by_index = {p["index"]: p["states"] for p in plants}
        g = cfg.georef
        for s in cfg.systems:
            folder = multi_system_service.plant_folder(s)
            states = by_index.get(int(s.index)) or {}
            if s.positions is not None and s.designs_positions:
                out[f"{folder}/start_layout.geojson"] = ("start", s.positions, g, None, None)
            elif s.positions is not None:
                out[f"{folder}/boreholes.geojson"] = ("points", s.positions, g, table(states), None)
            if s.pilot_positions is not None and len(s.pilot_positions):
                out[f"{folder}/pilots.geojson"] = ("points", s.pilot_positions, g, None, None)
            if s.polygon is not None:
                out[f"{folder}/property.geojson"] = ("polygon", s.polygon, g, None, area(states))
            if s.sensor_xy is not None:
                out[f"{folder}/sensors.geojson"] = ("points", s.sensor_xy, g, None, None)
        return out
    key = str(plants[0]["index"]) if plants else "1"
    states = rc._plant_states(project, key)  # pylint: disable=protected-access
    meta = cfg.metadata or {}
    g = meta.get("georef")
    if kind == "sim":
        out["boreholes.geojson"] = ("points", cfg.positions, g, table(states), None)
        if cfg.compute_soil_field and cfg.map_area is not None:
            out["map_area.geojson"] = ("polygon", cfg.map_area, g, None, None)
        if cfg.boundary_polygon is not None:
            out["property.geojson"] = ("polygon", cfg.boundary_polygon, g, None, area(states))
            if cfg.sensor_xy is not None:
                out["sensors.geojson"] = ("points", cfg.sensor_xy, g, None, None)
        return out
    ga = meta.get("area_georef") or g
    if cfg.polygon is not None:
        out["property.geojson"] = ("polygon", cfg.polygon, ga, None, area(states))
        if cfg.sensor_xy is not None:
            out["sensors.geojson"] = ("points", cfg.sensor_xy, ga, None, None)
    if cfg.fixed_positions is not None:
        out["boreholes.geojson"] = ("points", cfg.fixed_positions, g, table(states), None)
    if cfg.pilot_positions is not None and len(cfg.pilot_positions):
        out["pilots.geojson"] = ("points", cfg.pilot_positions, g, None, None)
    if cfg.start_positions is not None and cfg.fixed_positions is None:
        out["start_layout.geojson"] = ("start", cfg.start_positions, g, None, None)
    return out


def _verify_geojson(path, label, shape, frame, georef, table_ll, area_ll):
    import geopandas as gpd
    from pyproj import Geod
    from shapely import get_coordinates
    from shapely.affinity import translate
    from shapely.ops import unary_union

    from backend.io import loaders

    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    epsg = _epsg(georef["crs"])
    ox, oy = (float(v) for v in georef["offset"])
    member = data.get("optigeos_frame") or {}
    ok = check(data.get("crs") == {"type": "name",
                                   "properties": {"name": f"urn:ogc:def:crs:EPSG::{epsg}"}}
               and member.get("crs") == georef["crs"]
               and np.allclose(member.get("offset_m") or [np.nan, np.nan], [ox, oy], rtol=0, atol=0)
               and member.get("units") == "m",
               f"{label}: crs EPSG:{epsg} and optigeos_frame offset {ox:.3f}, {oy:.3f}")
    gdf = gpd.read_file(path)
    ok &= check(gdf.crs is not None and gdf.crs.to_epsg() == epsg,
                f"{label}: geopandas reads EPSG:{gdf.crs.to_epsg() if gdf.crs else None}")
    if shape in ("points", "start"):
        points = gdf[gdf.geometry.geom_type == "Point"]
        if shape == "start" and "kind" in points.columns:
            points = points[points["kind"] == "start"]
        xy = np.asarray(get_coordinates(points.geometry), dtype=float).reshape(-1, 2)
        want = np.asarray(frame, dtype=float).reshape(-1, 2)
        frame_err = (float(np.max(np.abs(xy - [ox, oy] - want))) if xy.shape == want.shape
                     else float("inf"))
        props = (np.column_stack([points["x"], points["y"]]).astype(float)
                 if {"x", "y"} <= set(points.columns) else None)
        prop_err = (float(np.max(np.abs(props - want))) if props is not None
                    and props.shape == want.shape else float("inf"))
        ok &= check(frame_err <= 1e-6 and prop_err == 0.0,
                    f"{label}: geometry - offset = the run frame ({frame_err:.1e} m), "
                    f"properties x / y exact")
        if shape == "points":
            loaded = loaders.load_positions_geojson(path)
            err = (float(np.max(np.abs(loaded - want))) if loaded.shape == want.shape
                   else float("inf"))
            ok &= check(err <= 1e-6, f"{label}: load_positions_geojson gives the frame ({err:.1e} m)")
        if table_ll is not None:
            wgs = points.to_crs(4326)
            lonlat = np.asarray(get_coordinates(wgs.geometry), dtype=float).reshape(-1, 2)
            if lonlat.shape == table_ll.shape:
                _f, _b, dist = Geod(ellps="WGS84").inv(lonlat[:, 0], lonlat[:, 1],
                                                       table_ll[:, 0], table_ll[:, 1])
                err = float(np.max(np.abs(dist)))
                ok &= check(err <= 1e-3, f"{label}: in WGS 84 the boreholes match the project "
                                         f"table ({err:.1e} m)")
            else:
                print(f"      {label}: {lonlat.shape[0]} points, table {table_ll.shape[0]}: "
                      f"not compared")
        return ok
    geometry = unary_union(list(gdf.geometry))
    back = translate(geometry, -ox, -oy)
    err = float(back.hausdorff_distance(frame))
    ok &= check(err <= 1e-6, f"{label}: geometry - offset = the run frame ({err:.1e} m)")
    loaded = loaders.load_polygon_geojson(path)
    err = float(loaded.hausdorff_distance(frame)) if loaded is not None else float("inf")
    ok &= check(err <= 1e-6, f"{label}: load_polygon_geojson gives the frame ({err:.1e} m)")
    if area_ll is not None and not area_ll.is_empty:
        file_wgs = gpd.GeoSeries([geometry], crs=epsg).to_crs(4326)
        file_m = file_wgs.to_crs(epsg).iloc[0]
        stored_m = gpd.GeoSeries([area_ll], crs=4326).to_crs(epsg).iloc[0]
        err = float(file_m.hausdorff_distance(stored_m))
        ok &= check(err <= 1e-3, f"{label}: in WGS 84 the property is the stored area "
                                 f"(Hausdorff {err:.1e} m)")
    return ok


def part_crs():
    section("crs: positional files of run folders carry their CRS")
    _app()
    import run_checks as rc

    from backend.io import loaders
    from backend.io.run_store import RunRecord, RunStore
    from backend.models.results import SoilField
    from backend.services import multi_system_service, optimization_service, simulation_service
    from gui.core import gui_adapter
    from gui.core import i18n as gi

    gi.apply_language("en")
    store = RunStore(os.path.join(TMP, "crs_runs"))
    for name, kind in (("S1_simulation", "sim"), ("S2_length", "opt"),
                       ("S2_systemdesign", "opt"), ("S3_multi_systemdesign", "multi")):
        project = _load(_project_path(name))
        plants = rc._run_plants(project)  # pylint: disable=protected-access
        if kind == "multi":
            cfg, _notes = gui_adapter.build_multi_system_config(plants)
            record = RunRecord.create(store, "multi_optimization", name)
            multi_system_service._joint_inputs(record, cfg)  # pylint: disable=protected-access
        else:
            cfg, _notes = _build_config(_project_path(name))
            record = RunRecord.create(store, "simulation" if kind == "sim" else "optimization", name)
            service = simulation_service if kind == "sim" else optimization_service
            service._record_inputs(record, cfg)  # pylint: disable=protected-access
        check(record is not None and record.directory and not record.errors,
              f"{name}: run-folder inputs written {getattr(record, 'errors', None) or ''}")
        expected = _expected_inputs(kind, cfg, plants, project)
        found = sorted(os.path.relpath(p, record.directory).replace("\\", "/")
                       for p in glob.glob(os.path.join(record.directory, "**", "*.geojson"),
                                          recursive=True))
        check(found == sorted(expected), f"{name}: GeoJSON files {found}")
        if kind == "opt":
            meta = cfg.metadata or {}
            print(f"      {name}: positions frame {meta.get('georef')}, "
                  f"area frame {meta.get('area_georef')}")
        for rel, (shape, frame, georef, table_ll, area_ll) in sorted(expected.items()):
            if rel not in found:
                continue
            if not check(isinstance(georef, dict) and georef.get("crs"),
                         f"{name}/{rel}: the run has a georeference"):
                continue
            _verify_geojson(os.path.join(record.directory, rel), f"{name}/{rel}", shape,
                            frame, georef, table_ll, area_ll)

    plain_dir = os.path.join(TMP, "crs_plain")
    os.makedirs(plain_dir)
    points = np.array([[0.0, 0.0], [3.0, 4.0]])
    path = os.path.join(plain_dir, "points.geojson")
    loaders.write_positions_geojson(points, path)
    from shapely.geometry import Polygon

    poly_path = os.path.join(plain_dir, "polygon.geojson")
    loaders.write_polygon_geojson(Polygon([(0, 0), (10, 0), (10, 5)]), poly_path)
    members = []
    for written in (path, poly_path):
        with open(written, encoding="utf-8") as handle:
            data = json.load(handle)
        members.append(("crs" not in data, (data.get("optigeos_frame") or {}).get("crs", "x"),
                        (data.get("optigeos_frame") or {}).get("offset_m")))
    check(all(no_crs and crs is None and offset == [0.0, 0.0] for no_crs, crs, offset in members)
          and np.array_equal(loaders.load_positions_geojson(path), points),
          "a writer without a georeference: no crs member, optigeos_frame crs null, offset 0")

    rng = np.random.default_rng(3)
    x, y = np.meshgrid(np.arange(5.0), np.arange(4.0))
    field = SoilField(xv=x, yv=y, temp_grid=rng.normal(10, 1, x.shape), positions=points,
                      t_soil_base=10.0, eval_time_index=-1, depth_model=None)
    georef = {"crs": "EPSG:32632", "offset": [691000.5, 5349000.25]}
    npz = os.path.join(plain_dir, "soil_field.npz")
    simulation_service.write_soil_field_npz(field, npz, georef=georef)
    with np.load(npz) as data:
        keys = set(data.files)
        crs = str(data["georef_crs"]) if "georef_crs" in keys else None
        offset = data["georef_offset"].tolist() if "georef_offset" in keys else None
    bare = os.path.join(plain_dir, "soil_field_bare.npz")
    simulation_service.write_soil_field_npz(field, bare)
    with np.load(bare) as data:
        bare_keys = set(data.files)
    check(crs == "EPSG:32632" and offset == georef["offset"]
          and not {"georef_crs", "georef_offset"} & bare_keys,
          "soil_field.npz with a georeference keeps georef_crs and georef_offset; without none")


# ---------------------------------------------------------------------------
# lint (run by the lint agent, W3)
# ---------------------------------------------------------------------------
def _lint_key(finding) -> str:
    """A finding without its line number: "file|id|detail" (a line-too-long without its
    length, which changes with the line)."""
    detail = "" if finding["id"] == "C0301" else str(finding.get("detail") or "")
    return f"{finding['file']}|{finding['id']}|{detail}"


def part_lint():
    section("lint: the agreed pylint subset")
    from collections import Counter

    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    found = os.path.join(TMP, "lint_gui.json")
    done = subprocess.run([sys.executable, "-B", "scripts/lint_subset.py", "main.py", "gui",
                           "--json", found],
                          cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                          timeout=600)
    lines = done.stdout.strip().splitlines()
    if not os.path.isfile(found):
        check(False, f"lint_subset.py main.py gui: {lines[-1] if lines else done.stderr[-300:]}")
        return
    with open(found, encoding="utf-8") as handle:
        findings = json.load(handle)["findings"]
    current = Counter(_lint_key(f) for f in findings)
    if WRITE_LINT_BASELINE:
        with open(LINT_BASELINE, "w", encoding="utf-8", newline="\n") as handle:
            json.dump({"note": "accepted findings of scripts/lint_subset.py main.py gui (batch "
                               "P3): file|id|detail -> count; test/checks/data_hygiene_check.py "
                               "--part lint fails only on findings beyond these",
                       "total": len(findings), "findings": dict(sorted(current.items()))},
                      handle, ensure_ascii=False, indent=1)
            handle.write("\n")
        print(f"      baseline written: {len(findings)} finding(s) ({LINT_BASELINE})")
    with open(LINT_BASELINE, encoding="utf-8") as handle:
        baseline = Counter(json.load(handle)["findings"])
    new = current - baseline
    shown = {_lint_key(f): f for f in findings}
    for key in sorted(new)[:20]:
        f = shown[key]
        print(f"      new: {f['file']}:{f['line']}: {f['id']} {f['symbol']} ({f['detail']})")
    gone = sum((baseline - current).values())
    check(not new, f"lint_subset.py main.py gui: {lines[-1] if lines else ''}; "
                   f"{sum(new.values())} new against the baseline of {sum(baseline.values())} "
                   f"({gone} fixed)")
    out = os.path.join(TMP, "lint_backend.json")
    subprocess.run([sys.executable, "-B", "scripts/lint_subset.py", "backend", "--json", out],
                   cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", timeout=600)
    unused = []
    if os.path.isfile(out):
        with open(out, encoding="utf-8") as handle:
            unused = [f"{f['file']}:{f['line']} {f['detail']}"
                      for f in json.load(handle)["findings"] if f["id"] == "W0611"]
    check(os.path.isfile(out) and not unused, f"backend: no unused import {unused}")


RUNNERS = {
    "uitext": part_uitext,
    "lang": part_lang,
    "paths": part_paths,
    "settings": part_settings,
    "xlsx": part_xlsx,
    "notes": part_notes,
    "crs": part_crs,
    "lint": part_lint,
}


def main():
    parser = argparse.ArgumentParser(description="T3 data hygiene checks")
    parser.add_argument("--part", default=",".join(PARTS),
                        help=f"comma-separated parts ({', '.join(PARTS)}); default: all")
    parser.add_argument("--write-lint-baseline", action="store_true",
                        help="the part lint writes the current findings as the accepted baseline")
    args = parser.parse_args()
    if args.write_lint_baseline:
        WRITE_LINT_BASELINE.append(True)
    parts = [p.strip() for p in args.part.split(",") if p.strip()]
    unknown = [p for p in parts if p not in RUNNERS]
    if unknown:
        print(f"unknown part(s): {unknown}; choose from {', '.join(PARTS)}")
        return 2
    timings = {}
    for part in parts:
        t0 = time.perf_counter()
        try:
            RUNNERS[part]()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a part that broke
            import traceback

            traceback.print_exc()
            check(False, f"part {part} raised {type(exc).__name__}: {exc}")
        timings[part] = time.perf_counter() - t0
    print("\n" + ", ".join(f"{p} {t:.1f} s" for p, t in timings.items()))
    if FAILED:
        print(f"\n{len(FAILED)} check(s) FAILED:")
        for what in FAILED:
            print("  - " + what)
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(code)
