# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the error layer (batch P1, PE-01): ``backend.errors.explain``, the run
manager's job fields and the failure box.

    python test/checks/error_messages_check.py              # every part
    python test/checks/error_messages_check.py rules box    # some parts

Parts:

* ``rules``: one synthetic exception per rule of :func:`backend.errors.explain` (raised, so
  it has a traceback): the expected code, a message, a "Please check" hint where the rule
  has one, no "Traceback" and no exception class name in the main text, the technical text
  with the type and the traceback; a cancel gives no report; the texts are UiText (a
  translate hook changes them, their node keeps the English source, context "Backend").
* ``job``: a run with an invalid input through the run manager: ``job.error`` is the plain
  text, ``job.error_code`` "E-INP", ``job.error_technical`` the traceback; the run log
  records the code; ``compute_bridge.job_error_report`` and the runs list (first line and
  code).
* ``box``: ``run_log_ui.show_failure(report=...)`` offscreen (``QMessageBox.exec``
  patched): the main text is plain (the report's text, a lead line above it when given),
  "Show details" holds the traceback; without a report the box is as before.

Runs in its own data and log folders; exit code 1 on a failed check.
"""
from __future__ import annotations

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
TMP = tempfile.mkdtemp(prefix="optigeos_errors_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ.setdefault(_key, os.path.join(TMP, _sub))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import numpy as np  # noqa: E402

PARTS = ("rules", "job", "box")
FAILED = []
# exception class names that must never be in a main text
CLASS_NAMES = ("Error", "Exception", "Traceback", "Cancelled")


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return bool(ok)


def section(title):
    print(f"\n== {title} ==", flush=True)


def raised(exc):
    """``exc`` after it was raised and caught (it has a traceback)."""
    try:
        raise exc
    except BaseException as caught:  # pylint: disable=broad-exception-caught
        return caught


def _plain(text) -> bool:
    return not any(word in str(text) for word in CLASS_NAMES)


# ---------------------------------------------------------------------------
def part_rules():
    section("explain(): one exception per rule")
    from backend import errors
    from backend.i18n import UiText, set_translator, ui_text
    from backend.services.simulation_service import SimulationCancelled
    from optigeos_v2 import cancel

    log = os.path.join(TMP, "logs", "run.log")
    cases = [
        # (rule, exception, context, code, hint expected, words in the message)
        ("1 InputError", errors.InputError(ui_text("Volume flow: must be greater than 0"),
                                           ui_text("the BHE window")), None, "E-INP", True,
         ["Volume flow"]),
        ("1 ModelNumericsError", errors.ModelNumericsError(ui_text("x is NaN")), None, "E-NUM",
         False, ["NaN"]),
        ("1 LayoutError", errors.LayoutError(ui_text("cells")), None, "E-LAY", False, ["cells"]),
        ("1 InternalError", errors.InternalError(ui_text("odd state")), None, "E-INT", False,
         ["odd state"]),
        ("3 ValueError(UiText)", ValueError(ui_text("Time step {h:g} h is not possible: allowed "
                                                    "are {allowed} h and 1 month (730 h).")
                                            .format(h=1.5, allowed="1, 2")), None, "E-INP", False,
         ["1.5 h"]),
        ("3 RuntimeError(UiText)", RuntimeError(ui_text("Draw or import the available area "
                                                        "first.")), None, "E-INP", False,
         ["available area"]),
        ("4 FloatingPointError + velocity",
         FloatingPointError("non-finite field kernel (v = 3e-05 m/s, alpha = 9.3e-07 m2/s)"),
         {"velocity": 3e-5, "alpha": 9.3e-7}, "E-NUM", True, ["3e-05 m/s", "groundwater"]),
        ("4 lu_factor + NaN load", ValueError("array must not contain infs or NaNs"),
         {"velocity": 1e-7, "load_has_nan": True}, "E-NUM", True, ["load profile"]),
        ("4 GA table + L <= 0", AssertionError("re-derived GA table does not match the kernel's"),
         {"min_length": 0.0}, "E-NUM", True, ["length"]),
        ("4 march residual (generic)", RuntimeError("march residual too large at level 3"),
         None, "E-NUM", True, ["invalid numbers"]),
        ("4 OverflowError", OverflowError("math range error"), None, "E-NUM", True,
         ["invalid numbers"]),
        ("4 gV_self", AssertionError("gV_self"), None, "E-NUM", True, ["invalid numbers"]),
        ("5 LinAlgError", np.linalg.LinAlgError("Singular matrix"), None, "E-NUM", True,
         ["same place"]),
        ("6 ZeroDivisionError", ZeroDivisionError("float division by zero"), None, "E-INP", False,
         ["greater than zero"]),
        ("7 pipes outside", ValueError("pipes stick out of the borehole (r_c + r_p > r_b)"), None,
         "E-INP", True, ["pipes do not fit"]),
        ("7 xi", ValueError("xi=0.900 infeasible; must be < 0.500"), None, "E-INP", True,
         ["pipes do not fit"]),
        ("8 cell + d_min", ValueError("A borehole cell disappeared while keeping the minimum "
                                      "distance to a neighbouring borehole (too many boreholes "
                                      "for the area?)."), {"d_min": 6.0}, "E-LAY", False,
         ["6 m", "fewer boreholes"]),
        ("8 cell without d_min", ValueError("Buffer distance is too large; one of the regions "
                                            "has disappeared."), None, "E-LAY", False,
         ["BHE distance"]),
        ("13 a bare 'too large'", ValueError("array is too large for this"), None, "E-INT", True,
         ["internal error"]),
        ("9 infeasible", ValueError("infeasible even at L_max=150.0: R=0.4123"), None, "E-LAY",
         True, ["maximum borehole length"]),
        ("10 depth search", RuntimeError("depth search: no interior argmax depth found for 3 "
                                         "sensor(s) up to z=150 m"), None, "E-NUM", True,
         ["depth"]),
        ("11 MemoryError", MemoryError(), None, "E-MEM", True, ["memory"]),
        ("12 PermissionError", PermissionError(13, "Permission denied", "C:/runs/x/manifest.json"),
         None, "E-IO", True, ["C:/runs/x/manifest.json"]),
        ("12 OSError", OSError("disk full"), None, "E-IO", True, ["file could not"]),
        ("13 KeyError", KeyError("flow_rate_fluid"), {"log": log}, "E-INT", True,
         ["internal error"]),
        ("13 TypeError", TypeError("unsupported operand"), None, "E-INT", True,
         ["internal error"]),
        ("set-up ValueError", ValueError("Anlage 1: the load profile is empty"), {"setup": True},
         "E-INP", False, ["load profile is empty"]),
    ]
    for rule, exc, context, code, hint, words in cases:
        exc = raised(exc)
        report = errors.explain(exc, context)
        if not check(report is not None, f"{rule}: a report"):
            continue
        text = str(report.text())
        message_ok = bool(str(report.message).strip()) and all(
            w.lower() in str(report.message).lower() for w in words)
        hint_ok = bool(report.check) == hint and (not hint or "Please check: " in text)
        tech_ok = (type(exc).__name__ in report.technical and "Traceback" in report.technical)
        check(report.code == code and message_ok and hint_ok and _plain(text) and tech_ok,
              f"{rule}: {report.code} - {' | '.join(text.splitlines())}")
        if rule != "set-up ValueError":
            check(isinstance(report.message, UiText) and isinstance(report.text(), UiText),
                  f"{rule}: the texts are UiText")
    report = errors.explain(raised(KeyError("x")), {"log": log})
    check(log in str(report.check), "13: the hint names the run log")
    report = errors.explain(raised(KeyError("x")))
    check(os.environ["OPTIGEOS_LOG_DIR"] in str(report.check), "13 without a log: the log folder")
    # (2) a cancel gives no report
    check(errors.explain(raised(SimulationCancelled())) is None, "2 SimulationCancelled: None")
    check(errors.explain(raised(cancel.Cancelled())) is None, "2 core Cancelled: None")
    # a numerics error raised by the services (numerics_error) is rule 1 with its cause
    exc = raised(errors.numerics_error({"velocity": 2e-4}, details="non-finite T at L = 50 m"))
    report = errors.explain(exc)
    check(report.code == "E-NUM" and "2e-04" not in report.message and "0.0002 m/s" in report.message
          and "non-finite T" in report.technical, "numerics_error: cause in the message, the "
          "technical text in the details")
    # translatable: a translate hook changes the texts; the node keeps the English source
    set_translator(lambda context, text: "[DE] " + text)
    try:
        report = errors.explain(raised(ZeroDivisionError("x")))
        node = report.message.node or {}
        check(str(report.message).startswith("[DE] ") and node.get("c") == "Backend"
              and str(node.get("t", "")).startswith("A value that must be greater than zero"),
              "the message goes through ui_text (context Backend)")
        report = errors.explain(raised(MemoryError()))
        check(str(report.text()).count("[DE] ") == 3,
              "message, 'Please check' and hint are translated")
    finally:
        set_translator(None)
    # explain never raises
    class Broken(Exception):
        def __str__(self):
            raise RuntimeError("no text")

    report = errors.explain(Broken())
    check(report is not None and report.code == "E-INT", "an exception without a text: E-INT")


# ---------------------------------------------------------------------------
def _s1_bad_flow():
    """S1 for one year, no map, with a flow of -1 kg/s (validation fails at once)."""
    sys.path.insert(0, os.path.join(ROOT, "test", "stage_checks"))
    import run_checks  # pylint: disable=import-outside-toplevel
    from gui.core import gui_adapter

    run_checks._setup()  # pylint: disable=protected-access
    project = run_checks._load_project(  # pylint: disable=protected-access
        os.path.join(ROOT, "test", "stage_checks", "S1_simulation.optigeos"))
    states = run_checks._plant_states(project, "1")  # pylint: disable=protected-access
    states.setdefault("simparams", {})["compute_soil_field"] = False
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        1, states, years=1, start=0, operate_years=1,
        plant_years=[{"index": 1, "start": 0, "end": 1, "operate": 1}])
    key = next(k for k in cfg.parameters["fluid"] if "flow" in k)
    cfg.parameters["fluid"][key] = "-1 kg/s"
    return cfg


def part_job():
    section("the run manager's job fields, the run log and the runs list")
    from PySide6.QtWidgets import QApplication

    from backend.services.run_manager import RunManager, RunStatus
    from gui.core.compute_bridge import ComputeBridge, job_error_report

    app = QApplication.instance() or QApplication([])
    cfg = _s1_bad_flow()
    manager = RunManager(run_store=None, log_dir=os.path.join(TMP, "logs"))
    job_id = manager.submit(cfg, name="S1 bad flow")
    t0 = time.perf_counter()
    while manager.get(job_id).status in (RunStatus.PENDING, RunStatus.RUNNING):
        if time.perf_counter() - t0 > 60:
            break
        time.sleep(0.05)
    manager.shutdown(wait=True)
    job = manager.get(job_id)
    check(job.status == RunStatus.ERROR, f"the job ends as an error ({job.status})")
    error = str(job.error or "")
    check("Volume flow" in error and _plain(error),
          "job.error is the plain text: " + " | ".join(error.splitlines()))
    check(job.error_code == "E-INP", f"job.error_code {job.error_code}")
    check("InputError" in (job.error_technical or "") and "Traceback" in (job.error_technical or ""),
          "job.error_technical: type, message and traceback")
    check(bool(job.traceback), "job.traceback stays")
    text = open(job.log_path, encoding="utf-8").read() if job.log_path else ""
    check("error code: E-INP" in text and "error_code: E-INP" in text and "Traceback" in text,
          "the run log records the code, the message and the traceback")
    report = job_error_report(job)
    check(report is not None and report.code == "E-INP" and report.text() == job.error,
          "compute_bridge.job_error_report gives the job's report")

    class Fields:      # a job with the fields only (e.g. a copy of its state)
        error = "The simulation of the final layout failed."
        error_code = None
        error_technical = None
        traceback = "Traceback (most recent call last): ..."

    report = job_error_report(Fields())
    check(report is not None and report.code == "E-INT" and "Traceback" in report.technical,
          "a report from the job fields alone")

    # the runs list: first line of the message and the code
    from gui.dialogs.runs_dialog import RunsDialog

    bridge = ComputeBridge(run_dir=os.path.join(TMP, "runs"), log_dir=os.path.join(TMP, "logs"))
    failed = []
    bridge.runFailed.connect(lambda jid, msg: failed.append((jid, msg)))
    jid = bridge.submit_simulation(_s1_bad_flow(), name="S1 bad flow")
    t0 = time.perf_counter()
    while not failed and time.perf_counter() - t0 < 60:
        app.processEvents()
        time.sleep(0.02)
    check(bool(failed) and failed[0][0] == jid and _plain(failed[0][1]),
          "runFailed carries the plain message")
    check(bridge.error_report(jid) is not None and bridge.error_report(jid).code == "E-INP",
          "bridge.error_report(job_id)")
    dialog = RunsDialog(bridge)
    dialog.refresh()
    info = ""
    for row in range(dialog.table.rowCount()):
        if dialog.table.item(row, 0).text() == jid:
            info = dialog.table.item(row, 5).text()
    check(info.endswith("(E-INP)") and "\n" not in info and "Volume flow" in info
          and _plain(info.replace("(E-INP)", "")),
          f"runs list: first line (with the first item after a lead line) and code: {info!r}")
    dialog.close()
    bridge.shutdown(wait=True)


# ---------------------------------------------------------------------------
def part_box():
    section("show_failure(report=...) offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    from backend.errors import explain
    from gui.widgets import run_log_ui

    app = QApplication.instance() or QApplication([])
    shown = []

    def fake_exec(box):
        shown.append({"text": box.text(), "details": box.detailedText(),
                      "title": box.windowTitle()})
        return 0

    saved = QMessageBox.exec
    QMessageBox.exec = fake_exec
    try:
        try:
            raise FloatingPointError("non-finite field kernel (v = 3e-05 m/s)")
        except FloatingPointError as exc:
            report = explain(exc, {"velocity": 3e-5})
            tb = run_log_ui.current_traceback()
        run_log_ui.show_failure(None, "Simulation failed", "", details=tb, report=report)
        box = shown[-1]
        check(box["text"] == str(report.text()) and _plain(box["text"]),
              "the main text is the report's plain text: " + " | ".join(box["text"].splitlines()))
        check("Traceback" in box["details"] and "FloatingPointError" in box["details"]
              and box["details"].count("Traceback (most recent call last)") == 1,
              "Show details: the traceback (once)")
        run_log_ui.show_failure(None, "Configuration error",
                                "The optimization could not be prepared.", report=report)
        box = shown[-1]
        check(box["text"].startswith("The optimization could not be prepared.\n\n")
              and box["text"].endswith(str(report.text())), "a lead line above the report")
        run_log_ui.show_failure(None, "No result", "The simulation did not return a result.",
                                warning=True)
        box = shown[-1]
        check(box["text"] == "The simulation did not return a result." and box["details"] == "",
              "without a report: the text as before")
        run_log_ui.show_failure(None, "x", "y", details="tb text")
        check(shown[-1]["details"] == "tb text", "without a report: details as before")
    finally:
        QMessageBox.exec = saved
    del app


def main():
    parts = sys.argv[1:] or list(PARTS)
    unknown = [p for p in parts if p not in PARTS]
    if unknown:
        print(f"unknown part(s): {unknown}; choose from {', '.join(PARTS)}")
        sys.stdout.flush()
        os._exit(2)
    t_all = time.perf_counter()
    for name in PARTS:
        if name not in parts:
            continue
        t0 = time.perf_counter()
        try:
            globals()[f"part_{name}"]()
        except Exception as exc:  # pylint: disable=broad-exception-caught  # a crash fails the part
            import traceback

            traceback.print_exc()
            check(False, f"part {name} crashed: {type(exc).__name__}: {exc}")
        print(f"      part {name}: {time.perf_counter() - t0:.1f} s", flush=True)
    print(f"\n{time.perf_counter() - t_all:.0f} s; "
          + (f"{len(FAILED)} failed" if FAILED else "all checks passed"))
    sys.stdout.flush()
    shutil.rmtree(TMP, ignore_errors=True)
    os._exit(1 if FAILED else 0)


if __name__ == "__main__":
    main()
