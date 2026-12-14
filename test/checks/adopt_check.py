# OptiGeoS BHE Planning Tool
# Copyright (C) 2026 The OptiGeoS authors (see AUTHORS.md)
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offscreen check of "Adopt into the project" (batch P1, V-04, unit U16; about 1 min).

    python -B test/checks/adopt_check.py
    python -B test/checks/adopt_check.py --part length,pilots

Parts (copies of the stage-check projects in a temporary folder; the question boxes are
answered by patching ``QMessageBox.exec``):

- ``length``: ``S2_length`` optimized as ``test/stage_checks/run_checks.py`` does it (the
  project window's states, ``gui_adapter.build_optimization_config_for_array``,
  ``run_optimization`` with the final simulation), cached as the project window's shown
  run; ``can_adopt`` allows it; the question lists the length change and offers the
  scenario (ticked); after Adopt: the scenario "Before adopting <date>" keeps the inputs
  and the run, the depth is the result's length as the results show it, Simulation is
  ticked and Optimization not, the BHE table is unchanged, the project counts as changed
  and the file is not written; ``can_adopt`` now refuses (the inputs changed).  The
  adopted system simulated as the project window builds it: the same borehole count and
  positions (1 mm) and outlet min / max within 0.05 K of the run's final simulation.
- ``pilots``: ``S2_systemdesign_pilots`` (a system design with 2 pilot BHEs; at most 2
  iterations here: the adoption, not the design, is checked) adopted without the scenario
  (unticked: no new scenario): the BHE table is the result's, the pilot BHEs first with
  their names, coordinates and pilot mark as before, then "BHE-k" rows (no name twice)
  at the result's positions (1 mm, 9 decimals); the question names the positions and
  the outdated initial layout; Cancel changes nothing; a run shown from a scenario is
  refused.

Every ``ProjectWindow`` is closed with ``_closing_confirmed = True``; the compute bridge
writes into a temporary run folder.  Exit code 1 on a failed check.
"""

from __future__ import annotations

import copy
import functools
import json
import os
import shutil
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")
os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu --disable-gpu-compositing")
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
sys.dont_write_bytecode = True
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
TMP = tempfile.mkdtemp(prefix="optigeos_adopt_check_")
for _key, _sub in (("OPTIGEOS_DATA_DIR", "data"), ("OPTIGEOS_LOG_DIR", "logs"), ("NUMBA_CACHE_DIR", "numba")):
    os.environ[_key] = os.path.join(TMP, _sub)
    os.makedirs(os.environ[_key], exist_ok=True)
WORK = os.path.join(TMP, "work")
os.makedirs(WORK, exist_ok=True)
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

import numpy as np  # noqa: E402

PARTS = ("length", "pilots")
FAILED = []
STAGE = os.path.join(ROOT, "test", "stage_checks")
TOL_K = 0.05  # outlet temperatures [K]
TOL_M = 1e-3  # positions [m]


def check(ok, what):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        FAILED.append(what)
    return ok


def settle(seconds=0.0, rounds=4):
    """Process events for at least ``seconds``."""
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance()
    end = time.perf_counter() + seconds
    while True:
        for _ in range(rounds):
            app.processEvents()
        if time.perf_counter() >= end:
            return
        time.sleep(0.02)


def copy_of(name):
    """A copy of the stage-check project ``name`` in the work folder."""
    target = os.path.join(WORK, name + ".optigeos")
    shutil.copyfile(os.path.join(STAGE, name + ".optigeos"), target)
    return target


class BoxAnswer:
    """Patches ``QMessageBox.exec`` while active: records every box and clicks the button
    with the text ``button`` (None: none, as Esc); ``check``: the state its check box gets
    first (None: as it is)."""

    def __init__(self, button, check=None):
        from PySide6.QtWidgets import QMessageBox  # pylint: disable=import-outside-toplevel

        self.cls, self.button, self.check = QMessageBox, button, check
        self.boxes = []
        self._saved = None

    def __enter__(self):
        self._saved = self.cls.exec

        def fake(box):
            box_check = box.checkBox()
            self.boxes.append(
                {
                    "title": box.windowTitle(),
                    "text": box.text(),
                    "info": box.informativeText(),
                    "buttons": [b.text() for b in box.buttons()],
                    "check": box_check.text() if box_check is not None else None,
                    "checked": box_check.isChecked() if box_check is not None else None,
                }
            )
            if box_check is not None and self.check is not None:
                box_check.setChecked(self.check)
            for button in box.buttons():
                if button.text() == self.button:
                    button.click()
                    break
            return 0

        self.cls.exec = fake
        return self

    def __exit__(self, *_exc):
        self.cls.exec = self._saved


def metres_apart(lonlat_a, lonlat_b):
    """The largest distance [m] between the points of two (N, 2) lon/lat arrays (same
    order; an equirectangular approximation, exact enough for millimetres)."""
    a = np.asarray(lonlat_a, dtype=float).reshape(-1, 2)
    b = np.asarray(lonlat_b, dtype=float).reshape(-1, 2)
    if a.shape != b.shape:
        return float("inf")
    lat0 = np.radians(float(np.mean(a[:, 1])))
    dx = (a[:, 0] - b[:, 0]) * 111_320.0 * np.cos(lat0)
    dy = (a[:, 1] - b[:, 1]) * 110_574.0
    return float(np.max(np.hypot(dx, dy))) if len(a) else 0.0


def pair_distances(xy):
    """The distances [m] between all boreholes of an (N, 2) metric layout."""
    xy = np.asarray(xy, dtype=float).reshape(-1, 2)
    return np.hypot(xy[:, None, 0] - xy[None, :, 0], xy[:, None, 1] - xy[None, :, 1])


def table_lonlat(rows):
    """``[[lon, lat], ...]`` of BHE table rows."""
    return [[float(row[2]), float(row[1])] for row in rows]


def open_window(path):
    """A project window of the file ``path`` (shown, 1366 x 800)."""
    from gui.core import project as project_mod  # pylint: disable=import-outside-toplevel
    from gui.windows.project_window import ProjectWindow  # pylint: disable=import-outside-toplevel

    add_recent, project_mod.add_recent = project_mod.add_recent, lambda _path: None
    try:
        project = project_mod.load_project(path)
    finally:
        project_mod.add_recent = add_recent
    pw = ProjectWindow(project, path)
    pw.resize(1366, 800)
    pw.show()
    settle(0.5)
    return pw


def close_window(pw):
    pw._closing_confirmed = True
    pw.close()
    settle(0.2)


def optimize(pw, index=1, maxiter=None):
    """Optimize system ``index`` as ``run_checks._optimize`` does (the window's states, the
    live window's years) and make it the window's shown run, as ``_cache_result`` does."""
    from backend.services.optimization_service import run_optimization  # pylint: disable=import-outside-toplevel
    from gui.core import gui_adapter, run_cache  # pylint: disable=import-outside-toplevel

    panel = pw._panel(index)
    if maxiter is not None:
        panel.array_states.setdefault("optimization", {})["maxiter"] = maxiter
    inputs = pw.run_inputs()
    key = run_cache.inputs_key(inputs)
    _start, operate = pw._array_years(index)
    cfg, _notes = gui_adapter.build_optimization_config_for_array(
        index, panel.array_states, years=operate
    )
    started = time.perf_counter()
    res = run_optimization(cfg)
    print(f"      optimization: {len(np.asarray(res.optimal_positions))} BHEs, "
          f"L = {float(res.optimal_length):.3f} m, {res.n_iterations} iterations, "
          f"{time.perf_counter() - started:.1f} s")
    run = run_cache.new_run("optimization", "JOB-ADOPT-CHECK", inputs, key=key)
    sim = (res.metadata or {}).get("simulation")
    run.update(opt=res, sim=sim, array_index=index, array_name=f"BHE system {index}",
               array_states=run_cache.plant_states(run, index))
    pw._show_run(run)
    return run, res, cfg


def simulate_adopted(pw, index=1):
    """System ``index`` simulated as the project window builds it (``_run_simulation_for``)."""
    from backend.services.simulation_service import run_simulation  # pylint: disable=import-outside-toplevel
    from gui.core import gui_adapter  # pylint: disable=import-outside-toplevel

    plants = pw._plant_end_years()
    start, years, operate = pw._timeline_period(index, plants)
    plant_years = [
        {"index": p["index"], "start": p["start"], "end": p["end"], "operate": p["operate"]}
        for p in plants
    ]
    cfg, _notes = gui_adapter.build_simulation_config_for_array(
        index, pw._panel(index).array_states, years=years, start=start,
        operate_years=operate, plant_years=plant_years, name=f"BHE system {index}",
    )
    started = time.perf_counter()
    sim = run_simulation(cfg)
    print(f"      simulation of the adopted system: {time.perf_counter() - started:.1f} s")
    return sim, cfg


def outlet_range(sim):
    """``(min, max)`` [°C] of a simulation's fluid temperature (the results' design values)."""
    lo = getattr(sim, "min_mean_fluid_temperature", None)
    hi = getattr(sim, "max_mean_fluid_temperature", None)
    if lo is None or hi is None:
        out = np.asarray(sim.outlet_temperature, dtype=float)
        lo, hi = float(out.min()), float(out.max())
    return float(lo), float(hi)


# ---------------------------------------------------------------- length
def part_length():
    print("\nlength (S2_length)")
    from gui.core import gui_adapter, project as project_mod  # pylint: disable=import-outside-toplevel

    path = copy_of("S2_length")
    with open(path, "rb") as handle:
        on_disk = handle.read()
    pw = open_window(path)
    try:
        table_before = copy.deepcopy(pw.array1.array_states["config"].get("table_data"))
        depth_before = pw.array1.array_states["config"].get("depth")
        versions_before = len(pw.project.get("versions") or [])
        run, res, _cfg = optimize(pw)
        ok, reason = pw.can_adopt(run)
        check(ok and reason == "", f"can_adopt: {ok} {reason!r}")
        shown = pw._length_text(res.optimal_length)
        with BoxAnswer("Adopt") as answer:
            adopted = pw.adopt(run)
        box = answer.boxes[0] if answer.boxes else {}
        print(f"      question: {box.get('text')!r} / {box.get('info')!r}")
        check(adopted is True and len(answer.boxes) == 1, "Adopt: adopted after one question")
        check("BHE system 1: borehole length" in box.get("info", "")
              and f"→ {shown} m" in box.get("info", "")
              and "calculation choice becomes Simulation" in box.get("info", "")
              and "borehole positions" not in box.get("info", ""),
              "the question names the length change (no positions: a length optimization)")
        check(box.get("checked") is True and "scenario first" in (box.get("check") or ""),
              f"the scenario check box is ticked ({box.get('check')!r})")
        config = pw.array1.array_states["config"]
        check(config.get("depth") == shown and shown != "",
              f"depth {depth_before!r} -> {config.get('depth')!r} (the result's {float(res.optimal_length):.4f} m)")
        check(config.get("table_data") == table_before, "the BHE table is unchanged (a length optimization)")
        options = pw.array1.array_states.get("options") or {}
        check(options.get("simulation") is True and options.get("optimierung") is False
              and pw.array1.chk_sim.isChecked() and not pw.array1.chk_opt.isChecked(),
              f"Simulation ticked, Optimization not ({options})")
        versions = pw.project.get("versions") or []
        new = versions[versions_before:]
        scenario = new[0] if new else {}
        check(len(new) == 1 and str(scenario.get("name", "")).startswith("Before adopting ")
              and scenario.get("run") and (scenario.get("run") or {}).get("run_id") == run.get("run_id"),
              f"the scenario {scenario.get('name')!r} keeps the run")
        snap = ((scenario.get("snapshot") or {}).get("arrays") or {}).get("1") or {}
        check((snap.get("config") or {}).get("depth") == depth_before
              and ((snap.get("options") or {}).get("optimierung") is True),
              "the scenario keeps the inputs before adopting (depth, Optimization ticked)")
        check(pw.project_changed(), "the project counts as changed")
        with open(path, "rb") as handle:
            check(handle.read() == on_disk, "nothing written to the file")
        ok_after, reason_after = pw.can_adopt(run)
        check(not ok_after and "changed" in reason_after, f"after adopting: refused ({reason_after!r})")
        # loading the scenario undoes it (tried on a copy of the project)
        trial = copy.deepcopy(pw._collect_project())
        loaded = project_mod.apply_version(trial, scenario.get("id"))
        trial_states = trial["arrays"]["1"]
        check(loaded and (trial_states.get("config") or {}).get("depth") == depth_before
              and (trial_states.get("options") or {}).get("optimierung") is True,
              "loading the scenario gives the inputs before adopting")

        sim, sim_cfg = simulate_adopted(pw)
        final = (res.metadata or {}).get("simulation")
        check(final is not None, "the run has its final simulation")
        result_ll = gui_adapter.result_lonlat(res)
        apart = metres_apart(result_ll, table_lonlat(config.get("table_data") or []))
        metric = np.asarray(sim_cfg.positions, dtype=float).reshape(-1, 2)
        optimal = np.asarray(res.optimal_positions, dtype=float).reshape(-1, 2)
        # the two runs may centre their metric frames differently: the distances between
        # the boreholes do not depend on it
        same_layout = metric.shape == optimal.shape and float(
            np.max(np.abs(pair_distances(metric) - pair_distances(optimal)))
        ) <= TOL_M
        check(len(metric) == len(optimal) and apart <= TOL_M and same_layout,
              f"same boreholes: {len(metric)} / {len(optimal)}, positions within {apart * 1000:.3f} mm "
              f"(lon/lat of the table), the simulated layout = the result's ({same_layout})")
        length_used = float(gui_adapter.configured_depth(pw.array1.array_states))
        check(abs(length_used - float(res.optimal_length)) <= 0.005,
              f"the simulated length {length_used} m = the result's {float(res.optimal_length):.4f} m")
        if final is not None:
            lo, hi = outlet_range(sim)
            flo, fhi = outlet_range(final)
            print(f"      outlet min / max: adopted {lo:.3f} / {hi:.3f} °C, final simulation {flo:.3f} / {fhi:.3f} °C")
            check(abs(lo - flo) <= TOL_K and abs(hi - fhi) <= TOL_K,
                  f"outlet min / max within {TOL_K} K ({abs(lo - flo):.4f}, {abs(hi - fhi):.4f})")
    finally:
        close_window(pw)


# ---------------------------------------------------------------- pilots
def part_pilots():
    print("\npilots (S2_systemdesign_pilots)")
    from gui.core import gui_adapter  # pylint: disable=import-outside-toplevel

    path = copy_of("S2_systemdesign_pilots")
    pw = open_window(path)
    try:
        rows_before = copy.deepcopy(pw.array1.array_states["config"].get("table_data") or [])
        pilots_before = [row for row in rows_before if gui_adapter.is_pilot_row(row)]
        versions_before = len(pw.project.get("versions") or [])
        run, res, _cfg = optimize(pw, maxiter=2)
        # Cancel changes nothing
        with BoxAnswer("Cancel") as answer:
            cancelled = pw.adopt(run)
        check(cancelled is False and pw.array1.array_states["config"].get("table_data") == rows_before
              and len(pw.project.get("versions") or []) == versions_before,
              "Cancel: nothing adopted, no scenario")
        info = answer.boxes[0]["info"] if answer.boxes else ""
        n = len(np.asarray(res.optimal_positions))
        check(f"{n} borehole positions of the result" in info and "initial layout becomes outdated" in info,
              f"the question names {n} positions and the outdated initial layout")
        # a run shown from a scenario without loading it
        shown_elsewhere = dict(run, source={"version_id": "v1", "name": "x"})
        ok, reason = pw.can_adopt(shown_elsewhere)
        check(not ok and "scenario" in reason, f"a scenario's run is refused ({reason!r})")
        with BoxAnswer("Adopt", check=False):
            adopted = pw.adopt(run)
        check(adopted is True, "Adopt (without the scenario)")
        check(len(pw.project.get("versions") or []) == versions_before, "unticked: no new scenario")
        rows = pw.array1.array_states["config"].get("table_data") or []
        k = len(pilots_before)
        check(len(rows) == n, f"the BHE table has the result's {n} BHEs ({len(rows)})")
        check(rows[:k] == pilots_before, f"the {k} pilot BHEs first with their names, coordinates and mark: {[r[0] for r in rows[:k]]}")
        others = rows[k:]
        names = [row[0] for row in rows]
        check(all(len(row) == 3 and str(row[0]).startswith("BHE-") for row in others)
              and len(set(names)) == len(names),
              f"then BHE-k rows, no name twice ({names[k:k + 4]} …)")
        check(all(len(str(row[1]).split(".")[1]) == 9 and len(str(row[2]).split(".")[1]) == 9 for row in others),
              "latitude / longitude with 9 decimals")
        result_ll = gui_adapter.result_lonlat(res)
        apart = metres_apart(result_ll[k:], table_lonlat(others))
        pilots_apart = metres_apart(result_ll[:k], table_lonlat(rows[:k]))
        check(apart <= TOL_M and pilots_apart <= TOL_M,
              f"at the result's positions ({apart * 1000:.3f} mm; pilots {pilots_apart * 1000:.3f} mm)")
        check(pw.array1.array_states["config"].get("depth") == pw._length_text(res.optimal_length),
              f"depth = the result's length ({pw.array1.array_states['config'].get('depth')} m)")
        status = gui_adapter.start_layout_status(pw.array1.array_states)
        print(f"      initial layout after adopting: {status.get('state')}")
        check(pw.array1.chk_sim.isChecked() and not pw.array1.chk_opt.isChecked(),
              "Simulation ticked, Optimization not")
        # the map shows the adopted (configured) positions: the run's layout no longer applies
        _location, plants, _legend, _pin = pw._map_content()
        markers = {p[0]: len(p[5]) for p in plants}.get(1)
        check(markers == n, f"the map shows the {n} adopted BHEs ({markers})")
        json.dumps(pw._collect_project(), default=str)  # the project can be written
    finally:
        close_window(pw)


# ---------------------------------------------------------------- main
def start_app():
    from PySide6 import QtWebEngineWidgets  # noqa: F401  pylint: disable=import-outside-toplevel,unused-import
    from PySide6.QtWidgets import QApplication  # pylint: disable=import-outside-toplevel

    app = QApplication.instance() or QApplication(sys.argv[:1])
    from database import initialize  # pylint: disable=import-outside-toplevel
    from gui.core import settings  # pylint: disable=import-outside-toplevel
    from gui.core.i18n import apply_language  # pylint: disable=import-outside-toplevel
    from gui.style import force_light_palette, load_style  # pylint: disable=import-outside-toplevel

    initialize()
    settings.load()
    settings.save({"language": "en"})
    apply_language("en")
    app.setStyle("Fusion")
    force_light_palette(app)
    app.setStyleSheet(load_style("app.qss", "buttons.qss"))
    import gui.windows.project_window as project_window  # pylint: disable=import-outside-toplevel
    from gui.core.compute_bridge import ComputeBridge  # pylint: disable=import-outside-toplevel

    project_window.ComputeBridge = functools.partial(ComputeBridge, run_dir=os.path.join(TMP, "runs"))
    # message boxes of the window (none expected) are recorded, not shown
    box = project_window.QMessageBox
    box.information = staticmethod(lambda *a, **_k: print(f"      (information: {a[2]!r})"))
    box.warning = staticmethod(lambda *a, **_k: print(f"      (warning: {a[2]!r})"))
    return app


def chosen_parts():
    if "--part" not in sys.argv:
        return list(PARTS)
    names = sys.argv[sys.argv.index("--part") + 1].split(",")
    unknown = [n for n in names if n not in PARTS]
    if unknown:
        raise SystemExit(f"unknown part(s): {unknown}; choose from {PARTS}")
    return [n for n in PARTS if n in names]


def main():
    parts = chosen_parts()
    timings = {}
    try:
        start_app()
        runs = {"length": part_length, "pilots": part_pilots}
        for name in parts:
            started = time.perf_counter()
            try:
                runs[name]()
            except Exception as exc:  # pylint: disable=broad-exception-caught  # the next part runs
                import traceback  # pylint: disable=import-outside-toplevel

                traceback.print_exc()
                check(False, f"{name}: raised {type(exc).__name__}: {exc}")
            timings[name] = time.perf_counter() - started
    finally:
        print("\ntimings: " + ", ".join(f"{k} {v:.1f} s" for k, v in timings.items()))
        shutil.rmtree(TMP, ignore_errors=True)
    print()
    if FAILED:
        print(f"{len(FAILED)} check(s) failed:")
        for what in FAILED:
            print(f"  - {what}")
        sys.stdout.flush()
        os._exit(1)
    print("all checks passed")
    sys.stdout.flush()
    os._exit(0)


if __name__ == "__main__":
    main()
