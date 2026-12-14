# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Headless check of the inputs a run needs (batch P2, unit U6_17a; offscreen, under 1 min).

    python -B test/checks/required_inputs_check.py                 # every part
    python -B test/checks/required_inputs_check.py --part setup,forms

Owner's decision 17a extended (6 Dec 2026): (a) the run set-up itself (``gui_adapter``, so
the app, the stage checks and the screenshot script alike) refuses a Subsurface or BHE
window that was never saved, as the project summary and the Calculation card already did;
(b) Optimization parameters that were never saved stop an optimization (before: the
template's goal and limits); (c) a blank T_min / T_max stops the run (before: the
template's 0 / 38 °C).  A blank T_min / T_max of the Simulation parameters still takes the
value of the Optimization parameters.  One rule source: ``gui.core.input_rules``
(``unsaved_findings``, ``limit_findings``, both in ``check_plant``).

Parts:

* ``setup``: S1_simulation system 1 without its Subsurface / without its BHE window -> the
  simulation set-up stops with "Subsurface is not recorded" / "BHE is not recorded";
  S2_length with empty Optimization parameters -> "Optimization is selected, but not saved";
  S3_multi_simulation system 2 without its BHE window -> the joint set-up stops naming it;
  S1 with T_min blank in both limit forms -> the line "Simulation parameters – Min. fluid
  temperature at the BHE outlet (heat pump inlet) is empty. Please enter a value (template
  value: 0 °C)."; T_min "-2" in the Simulation parameters -> built with -2 °C; T_min "abc"
  in the Optimization parameters -> "Not a number"; S2_length with T_max blank ->
  "Optimization parameters – Max. fluid temperature at the BHE outlet ...".
* ``summary``: S2_length with Optimization parameters never saved -> the section-6 row
  blocks a new calculation, not the results; T_min blank -> section 5 "Fluid limits" row
  "— … 40 °C (optimization constraints)" with the message (a simulation), section 6 row
  "T_min" "—" with the message, blocking (an optimization); a system of a new project -> its
  Subsurface and BHE window "not recorded" and both limits empty; the 11 stage projects and
  test/Beispielprojekt.optigeos -> no error finding (every run plant, the joint findings).
* ``forms``: the Simulation parameters without values in the Optimization parameters and the
  Optimization parameters of a new system -> T_min / T_max red with the message, no
  placeholder, ΔT_max "5 (default)", Save refused; "0" / "38" typed -> saved; with the
  Optimization parameters' values the Simulation parameters' fields stay blank and unmarked;
  the Simulation parameters card is red for saved Simulation parameters without limits.

Exit code 1 on a failed check.
"""

from __future__ import annotations

import argparse
import copy
import glob
import os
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
# own folders: the check never reads or changes the user's settings, logs or runs
TMP = tempfile.mkdtemp(prefix="optigeos_required_inputs_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"),
                   ("NUMBA_CACHE_DIR", "numba")):
    os.environ[_key] = os.path.join(TMP, _sub)
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

PARTS = ("setup", "summary", "forms")
STAGE = os.path.join(ROOT, "test", "stage_checks")
EXAMPLE = os.path.join(ROOT, "test", "Beispielprojekt.optigeos")
T_MIN_EMPTY = ("Simulation parameters – Min. fluid temperature at the BHE outlet (heat pump "
               "inlet) is empty. Please enter a value (template value: 0 °C).")
FAILED = []
KEEP = []  # pages and forms stay alive until the end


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


def _load(name):
    import run_checks

    path = name if os.path.isabs(name) else os.path.join(STAGE, f"{name}.optigeos")
    return run_checks._load_project(path)  # pylint: disable=protected-access


def _states(name, key="1"):
    """System ``key`` of a stage project as the run reads it (a copy of its own)."""
    import run_checks

    states = run_checks._plant_states(_load(name), key)  # pylint: disable=protected-access
    return copy.deepcopy(states)


def _raises(func, *args, **kwargs):
    """The ValueError ``func`` raises, else None."""
    try:
        func(*args, **kwargs)
    except ValueError as exc:
        return exc
    return None


def _sim(states):
    from gui.core import gui_adapter

    return gui_adapter.build_simulation_config_for_array(1, states, years=2, name="P")


def _opt(states):
    from gui.core import gui_adapter

    return gui_adapter.build_optimization_config_for_array(1, states, years=2, name="P")


def _lines(exc):
    return [line.strip() for line in str(exc).splitlines()] if exc is not None else []


def _rows(states, simulation=True, optimization=False):
    from gui.core.project_summary import build_plant_summary

    summary = build_plant_summary({"name": "P", "states": states, "start": "0", "end": "2",
                                   "simulation": simulation, "optimization": optimization})
    return {(s.number, r.label): (s, r) for s in summary.sections for r in s.rows}


# ---------------------------------------------------------------------------
# setup
# ---------------------------------------------------------------------------
def part_setup():
    section("setup: the run set-up refuses windows never saved and blank T_min / T_max")
    import run_checks
    from gui.core import gui_adapter

    for key, want in (("subsurface", "– Subsurface is not recorded"),
                      ("ews", "– BHE is not recorded")):
        states = _states("S1_simulation")
        states.pop(key)
        exc = _raises(_sim, states)
        check(want in _lines(exc),
              f"S1 without '{key}': the simulation set-up stops ({_lines(exc)[1:]})")

    states = _states("S2_length")
    states["optimization"] = {}
    exc = _raises(_opt, states)
    check("– Optimization is selected, but not saved" in _lines(exc),
          f"S2_length, Optimization parameters never saved: the set-up stops ({_lines(exc)[1:]})")

    project = _load("S3_multi_simulation")
    plants = copy.deepcopy(run_checks._run_plants(project))  # pylint: disable=protected-access
    plants[1]["states"].pop("ews")
    label = gui_adapter._plant_label  # pylint: disable=protected-access
    name = label(plants[1].get("name"), int(plants[1]["index"]))
    exc = _raises(gui_adapter.build_multi_system_config, plants)
    check(any(name in line and "BHE is not recorded" in line for line in _lines(exc)),
          f"S3_multi_simulation, {name} without its BHE window: the joint set-up stops naming it "
          f"({_lines(exc)[1:]})")

    states = _states("S1_simulation")
    check(not str((states.get("simparams") or {}).get("T_min") or "").strip()
          and gui_adapter.plant_limits(states, "sim")["source"]["t_min"] == "boundary",
          "S1: T_min blank in the Simulation parameters, taken from the Optimization parameters")
    states["boundary"]["T_min"] = ""
    exc = _raises(_sim, states)
    check(_lines(exc)[1:] == ["– " + T_MIN_EMPTY],
          f"S1, T_min blank in both forms: one line ({_lines(exc)[1:]})")
    states["simparams"]["T_min"] = "-2"
    cfg, _notes = _sim(states)
    check(str(cfg.parameters["constraints"]["T_min"]).startswith("-2"),
          f"... T_min -2 in the Simulation parameters: built with it "
          f"({cfg.parameters['constraints']['T_min']})")
    states = _states("S1_simulation")
    states["boundary"]["T_min"] = "abc"
    exc = _raises(_sim, states)
    check(any(line.startswith("– Optimization parameters – Min. fluid temperature at the BHE "
                              "outlet (heat pump inlet): Not a number") and "abc" in line
              for line in _lines(exc)),
          f"S1, T_min 'abc' in the Optimization parameters: 'Not a number' ({_lines(exc)[1:]})")

    states = _states("S2_length")
    states["boundary"]["T_max"] = ""
    exc = _raises(_opt, states)
    check(any(line.startswith("– Optimization parameters – Max. fluid temperature at the BHE "
                              "outlet (heat pump inlet) is empty. Please enter a value "
                              "(template value: 38 °C)") for line in _lines(exc)),
          f"S2_length, T_max blank: the optimization set-up stops ({_lines(exc)[1:]})")


# ---------------------------------------------------------------------------
# summary
# ---------------------------------------------------------------------------
def part_summary():
    section("summary: the same rules block the Calculation button")
    import run_checks
    from gui.core import input_rules, project
    from gui.core.project_summary import blocks_calculation

    states = _states("S2_length")
    states["optimization"] = {}
    found = _rows(states, simulation=False, optimization=True).get((6, "Status"))
    check(found is not None and found[1].issue == "Optimization is selected, but not saved"
          and blocks_calculation(*found) and not blocks_calculation(*found, run_only=False),
          "Optimization parameters never saved: blocks a new calculation, not the results")

    states = _states("S1_simulation")
    states["boundary"]["T_min"] = ""
    found = _rows(states).get((5, "Fluid limits (borehole outlet)"))
    check(found is not None and found[1].value == "— … 40 °C (optimization constraints)"
          and T_MIN_EMPTY.split(" – ", 1)[1] in found[1].issue and blocks_calculation(*found),
          f"simulation, T_min blank: section 5 '{found and found[1].value}' with the message")
    states = _states("S2_length")
    states["boundary"]["T_min"] = ""
    found = _rows(states, simulation=False, optimization=True).get((6, "T_min"))
    check(found is not None and found[1].value == "—" and "is empty" in found[1].issue
          and found[1].blocking and blocks_calculation(*found)
          and not blocks_calculation(*found, run_only=False),
          f"optimization, T_min blank: section 6 row '—' that blocks ({found and found[1].issue})")

    plant = project.new_project()["arrays"]["1"]
    fields = [f.field for f in input_rules.errors_of(input_rules.check_plant(plant, role="sim"))]
    check(fields[:2] == ["subsurface.unsaved", "ews.unsaved"]
          and "limits.T_min" in fields and "limits.T_max" in fields,
          f"a system of a new project: {fields}")

    paths = sorted(glob.glob(os.path.join(STAGE, "*.optigeos"))) + [EXAMPLE]
    bad = []
    for path in paths:
        proj = _load(path)
        plants = run_checks._run_plants(proj)  # pylint: disable=protected-access
        for p in plants:
            bad += [f"{os.path.basename(path)} {p['index']}: {f.text}"
                    for f in input_rules.check_plant(p["states"], role=p["role"]) if f.is_error]
        bad += [f"{os.path.basename(path)}: {f.text}"
                for f in input_rules.joint_findings(plants) if f.is_error]
    check(len(paths) == 12 and not bad,
          f"{len(paths)} projects (11 stage projects and the example): no error finding {bad[:4]}")


# ---------------------------------------------------------------------------
# forms
# ---------------------------------------------------------------------------
def _settle(rounds=6):
    for _ in range(rounds):
        _app().processEvents()


def _note(edit):
    note = getattr(edit, "_field_note", None)
    return note.text() if note is not None else ""


def part_forms():
    section("forms: a blank T_min / T_max without a value is red and refuses Save")
    from PySide6.QtCore import QCoreApplication, QEvent

    from gui.core import gui_adapter
    from gui.dialogs.array_dashboard_dialog import ArrayDashboardDialog
    from gui.dialogs.optimization_settings_dialog import OptimizationSettingsDialog
    from gui.dialogs.simparams_dialog import SimulationParametersDialog

    _app()
    saved = []
    sim = SimulationParametersDialog(None, initial_data={})
    KEEP.append(sim)
    sim.data_saved.connect(saved.append)
    _settle()
    want_min = T_MIN_EMPTY.split(" – ", 1)[1]
    check(sim.inp_tmin.property("state") == "error" and _note(sim.inp_tmin) == want_min
          and sim.inp_tmax.property("state") == "error" and "38 °C" in _note(sim.inp_tmax),
          f"Simulation parameters, no value anywhere: T_min / T_max red ({_note(sim.inp_tmin)!r})")
    check(sim.inp_tmin.placeholderText() == "" and sim.inp_tmax.placeholderText() == ""
          and sim.inp_dtmax.placeholderText() == "5 (default)",
          f"... no placeholder; ΔT_max {sim.inp_dtmax.placeholderText()!r}")
    sim.save_and_close()
    _settle()
    check(not saved and sim.result() != 1, "... Save is refused")
    sim.inp_tmin.setText("0")
    sim.inp_tmax.setText("38")
    _settle()
    sim.save_and_close()
    _settle()
    check(saved and saved[-1].get("T_min") == "0" and saved[-1].get("T_max") == "38",
          f"... '0' / '38' typed: saved ({saved[-1] if saved else None})")

    states = _states("S1_simulation")
    fallback = SimulationParametersDialog(
        None, initial_data=states.get("simparams") or {},
        limit_context=gui_adapter.simulation_limit_context(states))
    KEEP.append(fallback)
    _settle()
    check(not fallback.inp_tmin.text() and not fallback.inp_tmin.property("state")
          and fallback.inp_tmin.placeholderText() == "-3 (optimization constraints)",
          f"S1: blank, unmarked, placeholder {fallback.inp_tmin.placeholderText()!r}")

    opt = OptimizationSettingsDialog(1, {}, "BHE system 1")
    KEEP.append(opt)
    states = opt.array_states  # an empty dict is replaced by the form's own
    _settle()
    check(opt.inp_tmin.property("state") == "error" and "is empty" in _note(opt.inp_tmin)
          and opt.inp_tmax.property("state") == "error" and "38 °C" in _note(opt.inp_tmax)
          and opt.inp_tmin.placeholderText() == ""
          and opt.inp_dtmax.placeholderText() == "5 (default)",
          f"Optimization parameters of a new system: T_min / T_max red ({_note(opt.inp_tmax)!r})")
    opt.save_and_close()
    _settle()
    check("optimization" not in states and opt.result() != 1, "... Save is refused")
    opt.inp_tmin.setText("0")
    opt.inp_tmax.setText("38")
    _settle()
    opt.save_and_close()
    _settle()
    boundary = states.get("boundary") or {}
    check(states.get("optimization") and boundary.get("T_min") == "0"
          and boundary.get("T_max") == "38", f"... '0' / '38' typed: saved ({boundary})")

    page_states = {"options": {"aktiv": True, "simulation": True, "optimierung": False},
                   "simparams": {"years": 2, "dt": "3600"}}
    page = ArrayDashboardDialog("BHE system 1", page_states, None, array_index=1)
    try:
        page._timeline_years_confirmed = lambda: 2  # pylint: disable=protected-access
        color, text = page._button_status("simparams")  # pylint: disable=protected-access
        check(color == page.C_RED and text.startswith(want_min) and "(+ 1 more)" in text,
              f"Simulation parameters card without limits: red ({text!r})")
        page_states["simparams"].update(T_min="0", T_max="38")
        color, text = page._button_status("simparams")  # pylint: disable=protected-access
        check(color == page.C_GREEN, f"... with '0' / '38': green ({text!r})")
    finally:
        # delete the page now (as input_validation_check does: a page left for the exit
        # can crash the process after the last check)
        page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    for dlg in (sim, fallback, opt):
        dlg.leave_without_asking()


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
