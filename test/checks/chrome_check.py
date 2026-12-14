# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of the project chrome of batch T2: the read-only Project details, the
status button of the most recent calculation and (``--final``) the wording and the
translations (about 20 s).

    python -B test/checks/chrome_check.py            (items 3 and 4)
    python -B test/checks/chrome_check.py --final    (items 1 to 4)

1. Wording (``--final``): no string literal of ``gui/**/*.py`` (without
   ``_i18n_extract.py``) or ``backend/**/*.py`` says "plant(s)" or "start layout(s)",
   apart from docstrings and other bare string statements, whole identifiers
   (``[A-Za-z_]+``) and the arguments of ``_log.*`` / logging calls; no current source of
   ``translations/app_de.ts`` / ``app_en.ts`` says it; ``docs/manual/pdf/user_manual_en.md``
   ("plant", "start layout"), ``README.md`` and ``KNOWN_ISSUES.md`` ("plant") do not say
   it outside backtick spans and code blocks; ``app_de.ts`` has no unfinished
   translation.
2. Anchors (``--final``): the visible texts other parts quote (the T2 anchor table and
   the Qt texts of the T3 anchor table, SPEC §5: a literal list below; each cell split on
   " / ") are translated so in ``app_de.ts``; the four cards of the system page carry
   their texts (``_card`` calls of ``array_dashboard_dialog.py``).
3. Project details: ``editable=True`` appears only in ``gui/windows/project_window.py``
   (AST).  The project window's button opens the editor (``NewProjectDialog``), the
   button of a system page and ``open_project_details`` of any other widget open the
   read-only ``ProjectDetailsView`` (no line or text edit, the project's values, plain
   text, ``project["meta"]`` unchanged); the tooltips follow ``detailsEditable``, also
   after ``retranslateUi``; ``details_rows`` formats coordinates and blanks.
4. Status button (S1 stage project, a fake live optimization page, the compute bridge
   in a temporary run folder): running / finished texts of the live page; a simulation
   asks before cancelling a running optimization (``leave_guard.ask_stop_calculation``
   with "optimization" / "start_simulation", patched as a module attribute), closes a
   finished live page, starts nothing when the user keeps the optimization (no log, no
   job); its run binds
   ("Simulation finished – show", hidden on a results page, the click opens the
   results); another run, a failed simulation, cleared results and a closed project
   hide it; an optimization binds its run after its live page closed;
   ``_on_run_finished`` with another page shown puts its note in the status bar.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import ast
import copy
import functools
import os
import re
import shutil
import sys
import tempfile
import xml.etree.ElementTree as ET
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="optigeos_chrome_check_")
os.environ.setdefault("OPTIGEOS_DATA_DIR", os.path.join(TMP, "data"))
os.environ.setdefault("OPTIGEOS_LOG_DIR", os.path.join(TMP, "logs"))

FINAL = "--final" in sys.argv[1:]
FAILED = []

# the visible-text anchors of batch T2 (context, English, German; a cell with " / " holds
# several texts in the same order)
ANCHORS = [
    ("ArrayDashboardDialog", "System configuration", "Anlagenkonfiguration"),
    ("ArrayDashboardDialog", "Define the available area and the BHE layout.", "Verfügbare Fläche und EWS-Layout festlegen."),
    ("ArrayDashboardDialog", "Configure borehole heat exchangers (type, heat carrier fluid).", "Erdwärmesonden konfigurieren (Typ, Wärmeträgerfluid)."),
    ("ArrayDashboardDialog", "Manage load profiles.", "Lastprofile verwalten."),
    ("ArrayDashboardDialog", "Photos and plans for the report.", "Fotos und Pläne für den Bericht."),
    ("ConfigDialog", "OptiGeoS - System configuration", "OptiGeoS - Anlagenkonfiguration"),
    ("ConfigDialog", "BHE distance / Property distance", "Sondenabstand / Grenzabstand"),
    ("ConfigDialog", "Initial layout for optimization", "Startanordnung für die Optimierung"),
    ("PageChrome", "Project details", "Projektdetails"),
    ("ProjectWindow", "Simulation finished – show", "Simulation beendet – anzeigen"),
    ("OptimizationSettingsDialog", "Max. depth", "Max. Tiefe"),
    ("NewProjectDialog", "Choose on map…", "Auf der Karte wählen…"),
    ("LocationDialog", "OptiGeoS - Project location / Use this location", "OptiGeoS - Projektstandort / Standort übernehmen"),
    ("SoilMapPanel", "Background map", "Hintergrundkarte"),
    ("PipeSpacing", "Centre distance of opposite pipes", "Mittelpunktabstand gegenüberliegender Rohre"),
    ("BHEDialog", "Pipe distance", "Rohrabstand"),
    ("ThermalDemandDialog", "Import from file / From template", "Aus Datei importieren / Aus Vorlage"),
    ("ReportDialog", "Report / Short report / Recommended variant / Report details… / Chapters", "Bericht / Kurzbericht / Vorzugsvariante / Berichtsangaben… / Kapitel"),
    # batch T3 (SPEC §5, the Qt texts; one row per text of a " · " cell)
    ("LeaveGuard", "Unsaved changes", "Nicht gespeicherte Änderungen"),
    ("LeaveGuard", "Save / Discard / Cancel", "Speichern / Verwerfen / Abbrechen"),
    ("LeaveGuard", "Project not saved", "Projekt nicht gespeichert"),
    ("LeaveGuard", "Save project / Don't save / Cancel", "Projekt speichern / Nicht speichern / Abbrechen"),
    ("LeaveGuard", "Continue without them", "Ohne sie fortfahren"),
    ("LeaveGuard", "Stop calculation / Keep running", "Berechnung abbrechen / Weiterrechnen"),
    ("ProjectWindow", "Cancelling the simulation…", "Simulation wird abgebrochen …"),
    ("ProjectWindow", "Simulation cancelled: no result.", "Simulation abgebrochen: kein Ergebnis."),
    ("SettingsDialog", "Size of the text in all windows.", "Größe der Schrift in allen Fenstern."),
    ("SettingsDialog", "Language of the interface. A report starts in this language; each project's report can choose its own in the report window.", "Sprache der Oberfläche. Ein Bericht beginnt in dieser Sprache; der Bericht eines Projekts kann im Berichtsfenster eine eigene wählen."),
    ("BHEDialog", "Spread – heating / Spread – cooling", "Spreizung – Heizen / Spreizung – Kühlen"),
    ("LocationDialog", "Search for a place, postal code or address", "Ort, Postleitzahl oder Adresse suchen"),
    ("LocationDialog", "The search service is not available. From the offline list: %1", "Der Suchdienst ist nicht erreichbar. Aus der Offline-Ortsliste: %1"),
    ("OptimizationDialog", "Optimization converged / Optimization finished, not converged / Optimization finished, limits exceeded / Optimization cancelled", "Optimierung konvergiert / Optimierung beendet, nicht konvergiert / Optimierung beendet, Grenzwerte überschritten / Optimierung abgebrochen"),
    ("OptimizationDialog", "Details and notes (%1) / Optimization details / Final check", "Details und Hinweise (%1) / Details der Optimierung / Endkontrolle"),
    ("OptimizationDialog", "Iteration limit reached (%1).", "Iterationsgrenze erreicht (%1)."),
    ("SubsurfaceDialog", "Darcy q / optional", "Darcy q / optional"),
    ("SubsurfaceDialog", "v = %1 · q (ρc of water %2, of the ground %3 MJ/(m³·K))", "v = %1 · q (ρc des Wassers %2, des Untergrunds %3 MJ/(m³·K))"),
    ("ReportDialog", "Report language / BHE systems in the report", "Berichtssprache / EWS-Anlagen im Bericht"),
    ("ReportDialog", "%1 · optimized / %1 · simulated", "%1 · optimiert / %1 · simuliert"),
    ("ReportDialog", "Fit width / A4 preview · %1 pages", "Seitenbreite / A4-Vorschau · %1 Seiten"),
    ("ReportDialog", "Updating the preview… / Preparing the preview…", "Vorschau wird aktualisiert … / Vorschau wird erstellt …"),
    ("ReportPrint", "The document could not be loaded. / Timeout while writing the PDF.", "Das Dokument konnte nicht geladen werden. / Zeitüberschreitung beim Erzeugen des PDF."),
]

# the cards of the system page (title, subtitle) that T2 sets
CARDS = [
    ("System configuration", "Define the available area and the BHE layout."),
    ("BHE", "Configure borehole heat exchangers (type, heat carrier fluid)."),
    ("Heating / cooling demand", "Manage load profiles."),
    ("Image documentation", "Photos and plans for the report."),
]

PLANT = re.compile(r"\b[Pp]lants?\b")
START = re.compile(r"\bstart layouts?\b", re.IGNORECASE)
IDENT = re.compile(r"[A-Za-z_]+")
LOGGERS = {"_log", "_internal", "root", "logging", "logger", "_logger"}
LOG_CALLS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        FAILED.append(what)
    return ok


def _rel(path):
    return os.path.relpath(path, ROOT).replace(os.sep, "/")


def _py_files(folder):
    for base, dirs, files in os.walk(os.path.join(ROOT, folder)):
        dirs[:] = [d for d in dirs if d != "__pycache__"]
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.join(base, name)


def _parse(path):
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read(), filename=path)


# ---------------------------------------------------------------- 1 wording (--final)
def _wording_hits(path):
    """``(line, text)`` of the string literals in ``path`` that say "plant" or "start
    layout" (see item 1 of the module docstring for what is left out)."""
    tree = _parse(path)
    skip = set()
    for node in ast.walk(tree):
        # docstrings and other bare string statements are never shown
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))
        # the arguments of _log.* / logging calls
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            owner = node.func.value
            if (
                isinstance(owner, ast.Name)
                and owner.id in LOGGERS
                and node.func.attr in LOG_CALLS
            ):
                for arg in [*node.args, *(kw.value for kw in node.keywords)]:
                    for inner in ast.walk(arg):
                        skip.add(id(inner))
    hits = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        text = node.value
        if id(node) in skip or IDENT.fullmatch(text):
            continue
        if PLANT.search(text) or START.search(text):
            hits.append((node.lineno, text))
    return hits


def _current_messages(path):
    """``(context, source, translation, type)`` of the messages of a .ts file that are
    not vanished or obsolete."""
    out = []
    for context in ET.parse(path).getroot().iter("context"):
        name = context.findtext("name") or ""
        for message in context.iter("message"):
            translation = message.find("translation")
            kind = translation.get("type", "") if translation is not None else ""
            if kind in ("vanished", "obsolete"):
                continue
            text = translation.text if translation is not None else None
            out.append((name, message.findtext("source") or "", text or "", kind))
    return out


def _without_code(text):
    """Markdown without fenced code blocks and inline backtick spans."""
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    return re.sub(r"`[^`\n]*`", " ", text)


def check_wording():
    print("\n1. Wording")
    hits = []
    for folder in ("gui", "backend"):
        for path in _py_files(folder):
            if path.endswith("_i18n_extract.py"):
                continue
            hits += [(_rel(path), line, text) for line, text in _wording_hits(path)]
    for rel, line, text in hits[:200]:
        print(f"      {rel}:{line}: {text!r}")
    check(not hits, f"gui/ and backend/ literals without 'plant' / 'start layout' ({len(hits)} found)")

    ts = {name: os.path.join(ROOT, "translations", name) for name in ("app_de.ts", "app_en.ts")}
    messages = {name: _current_messages(path) for name, path in ts.items()}
    for name, rows in messages.items():
        bad = [(c, s) for c, s, _t, _k in rows if PLANT.search(s) or START.search(s)]
        for context, source in bad[:120]:
            print(f"      {name} [{context}] {source!r}")
        check(not bad, f"{name}: no current source says 'plant' / 'start layout' ({len(bad)} found)")
    unfinished = [(c, s) for c, s, _t, k in messages["app_de.ts"] if k == "unfinished"]
    for context, source in unfinished[:120]:
        print(f"      unfinished [{context}] {source!r}")
    check(not unfinished, f"app_de.ts: no unfinished translation ({len(unfinished)} found)")

    docs = [
        ("docs/manual/pdf/user_manual_en.md", (PLANT, START)),
        ("README.md", (PLANT,)),
        ("KNOWN_ISSUES.md", (PLANT,)),
    ]
    for rel, patterns in docs:
        path = os.path.join(ROOT, *rel.split("/"))
        if not check(os.path.isfile(path), f"{rel} exists"):
            continue
        with open(path, encoding="utf-8") as fh:
            lines = _without_code(fh.read()).splitlines()
        bad = [(i, line) for i, line in enumerate(lines, start=1) if any(p.search(line) for p in patterns)]
        for number, line in bad[:120]:
            print(f"      {rel}:{number}: {line.strip()[:110]}")
        check(not bad, f"{rel}: no 'plant'{' / start layout' if START in patterns else ''} outside code ({len(bad)} lines)")


# ---------------------------------------------------------------- 2 anchors (--final)
def anchor_pairs():
    """``(context, English, German)`` of every anchor text (cells split on " / ")."""
    pairs = []
    for context, english, german in ANCHORS:
        en, de = english.split(" / "), german.split(" / ")
        assert len(en) == len(de), (english, german)
        pairs += [(context, e, d) for e, d in zip(en, de)]
    return pairs


def check_anchors():
    print("\n2. Anchors")
    messages = _current_messages(os.path.join(ROOT, "translations", "app_de.ts"))
    found = {}
    for context, source, translation, kind in messages:
        found.setdefault((context, source), []).append((translation, kind))
    for context, english, german in anchor_pairs():
        got = found.get((context, english), [])
        ok = any(t == german and k != "unfinished" for t, k in got)
        shown = ", ".join(repr(t) for t, _k in got) or "missing"
        check(ok, f"app_de.ts [{context}] {english!r} -> {german!r}" + ("" if ok else f" (is {shown})"))

    path = os.path.join(ROOT, "gui", "dialogs", "array_dashboard_dialog.py")
    calls = []
    for node in ast.walk(_parse(path)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "_card"
            and len(node.args) >= 2
            and all(isinstance(a, ast.Constant) for a in node.args[:2])
        ):
            calls.append((node.args[0].value, node.args[1].value))
    for title, subtitle in CARDS:
        check((title, subtitle) in calls, f"system page card {title!r}: {subtitle!r}")


# ---------------------------------------------------------------- 3 project details
def check_editable_ast():
    print("\n3. Project details")
    places = []
    for path in _py_files("gui"):
        for node in ast.walk(_parse(path)):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "editable" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        places.append(f"{_rel(path)}:{node.lineno}")
    files = {p.rsplit(":", 1)[0] for p in places}
    check(files == {"gui/windows/project_window.py"}, f"editable=True only in the project window ({', '.join(places) or 'none'})")


def check_details(app, pw, project_window, page_chrome):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QLineEdit, QTextEdit
    from gui.dialogs.new_project_dialog import NewProjectDialog
    from gui.dialogs.project_details_view import EMPTY, ProjectDetailsView, details_rows

    editable_tip = "Show and change the project details"
    view_tip = "Show the project details (they are changed in the project window)"
    meta_before = copy.deepcopy(pw.project.get("meta"))
    opened = []

    def fake_exec(dialog):
        opened.append(dialog)
        return 0  # rejected: nothing is applied

    saved = (NewProjectDialog.exec, ProjectDetailsView.exec)
    NewProjectDialog.exec = fake_exec
    ProjectDetailsView.exec = fake_exec
    try:
        button = pw.btn_details
        check(button.property("detailsEditable") is True and button.toolTip() == editable_tip, "project window: editable button and its tooltip")
        button.click()
        check(bool(opened) and type(opened[-1]) is NewProjectDialog, "project window: Project details opens the editor")

        pw.show_array_dashboard(pw._plant_label(1), pw.array1.array_states, 1)
        app.processEvents()
        page = pw._dashboards[1]
        check(page.btn_details.property("detailsEditable") is False and page.btn_details.toolTip() == view_tip, "system page: read-only button and its tooltip")
        page.btn_details.click()
        check(type(opened[-1]) is ProjectDetailsView, "system page: Project details opens the read-only view")
        pw.show_overview()

        page_chrome.open_project_details(pw._body)
        view = opened[-1]
        check(type(view) is ProjectDetailsView, "open_project_details(<any widget>) opens the read-only view")
        check(not view.findChildren(QLineEdit) and not view.findChildren(QTextEdit), "the view has no line or text edit")
        meta = pw.project["meta"]
        expected = {
            "Project name": meta["name"],
            "Project number": meta["project_number"],
            "Customer": meta["customer"],
            "Address": meta["address"],
            "Latitude": f"{float(meta['lat']):.6f}".rstrip("0").rstrip("."),
            "Longitude": f"{float(meta['lon']):.6f}".rstrip("0").rstrip("."),
            "Project description": meta["description"],
        }
        shown = {key: label.text() for key, label in view.value_labels.items()}
        check(shown == expected, f"the view shows the project's values ({shown})")
        desc = view.value_labels["Project description"]
        check(desc.textFormat() == Qt.TextFormat.PlainText and desc.wordWrap(), "the description is plain, wrapped text")
        check(all(lbl.textInteractionFlags() & Qt.TextInteractionFlag.TextSelectableByMouse for lbl in view.value_labels.values()), "the values are selectable")
        check(view.btn_primary.text() == "Close" and view.btn_cancel.isHidden(), "the view has one Close button")
        check(view.windowTitle() == "OptiGeoS - Project details", "the view's window title")
        view.show()
        app.processEvents()
        check(not view.grab().isNull(), "the view renders offscreen")
        view.close()
        check(pw.project.get("meta") == meta_before, "project meta unchanged by the views and the cancelled editor")
    finally:
        NewProjectDialog.exec, ProjectDetailsView.exec = saved

    pw.retranslateUi()
    check(pw.btn_details.text() == "Project details" and pw.btn_details.toolTip() == editable_tip and pw._dashboards[1].btn_details.toolTip() == view_tip, "retranslateUi keeps the tooltips of both kinds")
    check(pw.btn_save.text() == "Save project" and pw.btn_scenarios.text() == "Scenarios", "retranslateUi leaves Save project / Scenarios alone")

    rows = dict(details_rows({"lat": "48,262", "lon": "abc", "name": "  ", "description": None}))
    location = dict(rows["Project location"])
    info = dict(rows["Project information"])
    check(location == {"Latitude": "48.262", "Longitude": EMPTY}, f"details_rows: decimal comma read, not a number -> {EMPTY}")
    check(info["Project name"] == EMPTY and rows["Project description"] == [("", EMPTY)], f"details_rows: blank texts -> {EMPTY}")
    rows = dict(details_rows({"lat": 48.12345678, "lon": float("nan")}))
    check(dict(rows["Project location"]) == {"Latitude": "48.123457", "Longitude": EMPTY}, "details_rows: six decimals, NaN -> blank")
    check([title for title, _r in details_rows(None)] == ["Project information", "Project location", "Project description"], "details_rows(None): the three sections")


# ---------------------------------------------------------------- 4 status button
def check_status(app, pw, project_window):
    from PySide6.QtCore import Signal
    from PySide6.QtWidgets import QDialog, QLabel, QVBoxLayout
    from gui.core import run_cache
    from gui.dialogs.opt_results_dialog import OptResultsDialog
    from gui.dialogs.results_dialog import ResultsDialog

    print("\n4. Status button")

    class FakeLive(QDialog):
        back_requested = Signal()
        run_state_changed = Signal()

        def __init__(self, running=True):
            super().__init__()
            QVBoxLayout(self).addWidget(QLabel("live optimization"))
            self.running = running

        def is_running(self):
            return self.running

    button = pw._calc_button
    check(button.objectName() == "liveRunButton" and not hasattr(pw, "_live_button") and not hasattr(pw, "_sync_live_button"), "the status button: objectName liveRunButton, the old names are gone")

    def state():
        app.processEvents()
        return button.isVisibleTo(pw), button.isEnabled(), button.text()

    def expect(visible, text=None, enabled=True, what=""):
        got = state()
        if not visible:
            ok = not got[0]
        else:
            ok = got == (True, enabled, text)
        check(ok, f"{what}: {'hidden' if not visible else repr(text)} (is {got})")

    check(not state()[0] and pw._latest_calc is None, "a new project window: no calculation, no button")

    live = FakeLive()
    pw._open_live_optimization(live)
    check(pw._latest_calc == {"kind": "optimization", "job_id": None, "run": None}, "an optimization is noted as the latest calculation")
    expect(False, what="live page shown")
    pw.leave_page(live)
    expect(True, "Optimization running – show", what="Back while it runs")
    button.click()
    check(pw.pages.currentWidget() is live, "the button shows the live page again")
    pw.leave_page(live)

    # the simulation's set-up, without a calculation: no log file, no job
    calls = {"log": 0, "submit": 0, "question": 0}

    def fake_log(*_args, **_kwargs):
        calls["log"] += 1
        return None

    def fake_submit(_cfg, name="", log=None):
        calls["submit"] += 1
        return "JOB-RUN"

    def fake_config(*_args, **_kwargs):
        return SimpleNamespace(n_boreholes=3), []

    asked = []

    def fake_question(answer):
        # leave_guard.ask_stop_calculation(parent, kind, action) -> True: stop it
        def ask(_parent, kind, action):
            calls["question"] += 1
            asked.append((kind, action))
            return answer
        return ask

    guard = project_window.leave_guard
    adapter = project_window.gui_adapter
    saved = (project_window.run_log_ui.start_log, adapter.build_simulation_config_for_array, guard.ask_stop_calculation)
    project_window.run_log_ui.start_log = fake_log
    adapter.build_simulation_config_for_array = fake_config
    pw.bridge.submit_simulation = fake_submit
    name = pw._plant_label(1)
    try:
        guard.ask_stop_calculation = fake_question(False)
        pw._run_simulation_for(1, pw.array1, name)
        check(calls == {"log": 0, "submit": 0, "question": 1} and pw._live_page is live, "a running optimization kept: the simulation asks once and starts nothing")
        check(asked == [("optimization", "start_simulation")], f"the stop question names the optimization and the simulation start ({asked})")
        check(pw._latest_calc["kind"] == "optimization", "the optimization stays the latest calculation")

        live.running = False
        live.run_state_changed.emit()
        expect(True, "Optimization finished – show", what="the optimization finished")

        pw._close_live_optimization = lambda *_args, **_kwargs: False
        pw._run_simulation_for(1, pw.array1, name)
        del pw._close_live_optimization
        check(calls == {"log": 0, "submit": 0, "question": 1}, "_close_live_optimization False: no log, no job")

        pw._run_simulation_for(1, pw.array1, name)
        check(calls == {"log": 1, "submit": 1, "question": 1}, "a finished live page: no question, one log, one job")
        check(pw._live_page is None and live not in pw._open, "the finished live page closed")
        check(pw._latest_calc == {"kind": "simulation", "job_id": "JOB-RUN", "run": None}, "the simulation is the latest calculation")
        expect(False, what="simulation running")
    finally:
        project_window.run_log_ui.start_log, adapter.build_simulation_config_for_array, guard.ask_stop_calculation = saved
        del pw.bridge.submit_simulation
        pw._close_progress()
        pw._active_job_id = None
        pw._job_context.clear()

    # a running optimization that the user cancels for the simulation
    live = FakeLive()
    pw._open_live_optimization(live)
    pw.leave_page(live)
    saved = (project_window.run_log_ui.start_log, adapter.build_simulation_config_for_array, guard.ask_stop_calculation)
    project_window.run_log_ui.start_log = fake_log
    adapter.build_simulation_config_for_array = fake_config
    pw.bridge.submit_simulation = fake_submit
    try:
        guard.ask_stop_calculation = fake_question(True)
        pw._run_simulation_for(1, pw.array1, name)
        check(calls == {"log": 2, "submit": 2, "question": 2} and pw._live_page is None, "a running optimization cancelled after the question: the simulation starts")
    finally:
        project_window.run_log_ui.start_log, adapter.build_simulation_config_for_array, guard.ask_stop_calculation = saved
        del pw.bridge.submit_simulation
        pw._close_progress()
        pw._active_job_id = None
        pw._job_context.clear()

    run = run_cache.new_run("simulation", "JOB-RUN", None)
    pw._show_run(run)
    check(pw._latest_calc["run"] is run, "the simulation's run binds")
    expect(True, "Simulation finished – show", what="its run is the shown run")

    results = ResultsDialog(pw, array_name=name, run=pw._last_result)
    pw.open_page(results)
    expect(False, what="a ResultsDialog page shown")
    results.reject()
    expect(True, "Simulation finished – show", what="Back from the results")

    button.click()
    app.processEvents()
    check(isinstance(pw.pages.currentWidget(), OptResultsDialog), "the click opens the results")
    expect(False, what="the results page shown")
    pw.pages.currentWidget().reject()
    expect(True, "Simulation finished – show", what="Back again")

    # a simulation finishing while another page is shown: its note in the status bar
    page = QDialog()
    QVBoxLayout(page).addWidget(QLabel("a form"))
    pw.open_page(page)
    pw._active_job_id = "JOB-NOTE"
    job = SimpleNamespace(result=SimpleNamespace(), log_path=None, cancelled=False, config=None)
    try:
        pw._on_run_finished("JOB-NOTE", job)
        ok = True
    except Exception as exc:  # the NameError of before
        print(f"      {type(exc).__name__}: {exc}")
        ok = False
    check(ok, "_on_run_finished with another page shown raises nothing")
    message = pw.statusBar().currentMessage()
    check(message == "The simulation is finished: Results shows its results.", f"its note in the status bar ({message!r})")
    expect(True, "Simulation finished – show", enabled=False, what="usable only on the overview / a system page")
    page.reject()
    expect(True, "Simulation finished – show", what="the form closed")

    pw._show_run(run_cache.new_run("simulation", "JOB-OTHER", None))
    expect(False, what="another run shown (a scenario)")
    pw._show_run(run)
    expect(True, "Simulation finished – show", what="its run shown again")

    pw._note_calc_started("simulation", "JOB-FAILED")
    pw._show_run(run_cache.new_run("optimization", "JOB-OPT-OLD", None))
    check(pw._latest_calc["run"] is None, "a failed simulation never binds (not to another run either)")
    expect(False, what="a failed or cancelled simulation")

    # an optimization: its run binds while its live page is open, then shows the results
    live = FakeLive()
    pw._open_live_optimization(live)
    pw.leave_page(live)
    live.running = False
    live.run_state_changed.emit()
    opt_run = run_cache.new_run("optimization", "JOB-OPT", None)
    pw._show_run(opt_run)
    check(pw._latest_calc["run"] is opt_run, "the optimization's run binds")
    expect(True, "Optimization finished – show", what="finished, live page open")
    live.reject()
    check(pw._live_page is None, "the live page closed")
    expect(True, "Optimization finished – show", what="live page closed, its run shown")
    opened = []
    saved_open = pw._open_results
    pw._open_results = lambda: opened.append(True)
    try:
        button.click()
    finally:
        pw._open_results = saved_open
    check(opened == [True], "the click opens the optimization's results")

    pw._note_calc_started("optimization")
    joint = run_cache.new_run("multi_optimization", "JOB-JOINT", None)
    pw._show_run(joint)
    check(pw._latest_calc["run"] is joint, "a joint optimization's run binds")
    expect(True, "Optimization finished – show", what="joint optimization, no live page")

    pw._clear_results()
    expect(False, what="results cleared")
    pw.retranslateUi()
    check(button.toolTip() == "Show the most recent calculation", "the button's tooltip")
    expect(False, what="still hidden after retranslateUi")
    pw._reset_project_state()
    check(pw._latest_calc is None, "a closed project forgets the latest calculation")
    expect(False, what="after the project closed")


def run_window_checks():
    from PySide6 import QtWebEngineWidgets  # noqa: F401  (before the QApplication)
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from database import initialize as initialize_database

    initialize_database()
    from gui.core import compute_bridge
    from gui.core import project as project_mod
    import gui.windows.project_window as project_window
    from gui.widgets import page_chrome

    # never the worktree's runs/ (the bridge probes the run folder it is given)
    project_window.ComputeBridge = functools.partial(compute_bridge.ComputeBridge, run_dir=os.path.join(TMP, "runs"))
    project = project_mod.load_project(os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    project.setdefault("meta", {}).update(
        name="Garching campus",
        project_number="P-2026-17",
        customer="Example customer",
        address="Lichtenbergstrasse 4, 85748 Garching",
        lat=48.262,
        lon=11.668,
        description="Three BHE systems next to the lab.\nLine 2 <b>stays plain</b>",
    )
    pw = project_window.ProjectWindow(project, None)
    pw.resize(1400, 900)
    pw.show()
    app.processEvents()
    try:
        check_details(app, pw, project_window, page_chrome)
        check_status(app, pw, project_window)
    finally:
        pw._reset_project_state()
        pw._closing_confirmed = True  # no question on close (batch T3: it would wait)
        pw.close()
        app.processEvents()


def main():
    try:
        if FINAL:
            check_wording()
            check_anchors()
        check_editable_ast()
        run_window_checks()
    finally:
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
